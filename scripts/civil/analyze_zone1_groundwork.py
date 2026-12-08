"""
Phase 1: Read-only Gemini 4 Neon analysis of Zone 1 (civil) dual-camera videos
(video1.mp4 = cam1, video2.mp4 = cam2) to pinpoint the exact synchronized cutoff
where site clearance & groundwork/earthworks end and structural construction begins.

Outputs (all under scratch/zone1_analysis/):
  - coarse_macro_phases.json       : Full-year (Oct 2025 – Nov 2026) macro phase scan
  - transition_video_motion.json   : Video-motion analysis of Nov–Dec 2025 clips
  - daily_classifications.json     : Day-by-day dual-camera phase table (Oct 8 – Jan 15)
  - contact_sheet_*.jpg            : Side-by-side cam1/cam2 annotated boundary grids
  - summary.json                   : Consolidated recommendation & candidate cutoffs

Run from project root:
    venv\\Scripts\\python scripts\\civil\\analyze_zone1_groundwork.py
"""
from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
from dotenv import load_dotenv
from google import genai
from google.genai import types

from backend.config import settings
from backend.services.cloud import supabase_client

MODEL = "gemini-4-neon"
OUT_DIR = Path("scratch/zone1_analysis")
FRAMES_DIR = OUT_DIR / "daily_frames"
PROXIES_DIR = OUT_DIR / "proxies"

# Fine daily inspection range (covers entire groundwork + transition + early structural)
FINE_START = dt.date(2025, 10, 8)
FINE_END = dt.date(2026, 1, 15)

# Video-motion transition clip range
CLIP_START = dt.date(2025, 11, 1)
CLIP_END = dt.date(2025, 12, 31)

BATCH_DAYS = 10  # 10 days per Gemini 4 Neon batch (up to 20 images)


def get_ffmpeg() -> str:
    found = shutil.which("ffmpeg")
    if found:
        return found
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def load_clock_probes() -> Dict[str, List[Tuple[int, dt.datetime]]]:
    """Load verified/cached frame->timestamp probes from Supabase clock_states."""
    sb = supabase_client()
    rows = sb.table("clock_states").select("camera_id, state").in_("camera_id", ["cam1", "cam2"]).execute().data
    result: Dict[str, List[Tuple[int, dt.datetime]]] = {}
    for row in rows:
        cid = row["camera_id"]
        probes = []
        for p in row["state"]["probes"]:
            probes.append((int(p["frame"]), dt.datetime.fromisoformat(p["timestamp"])))
        probes.sort(key=lambda x: x[0])
        result[cid] = probes
    return result


def interpolate_frame(probes: List[Tuple[int, dt.datetime]], target: dt.datetime, max_frame: int) -> Optional[int]:
    """Piecewise-linear interpolation of frame index for a target datetime."""
    if not probes:
        return None
    if target < probes[0][1] - dt.timedelta(hours=12):
        return None
    if target > probes[-1][1] + dt.timedelta(hours=12):
        return None
    if target <= probes[0][1]:
        return probes[0][0]
    if target >= probes[-1][1]:
        return min(probes[-1][0], max_frame)

    for i in range(len(probes) - 1):
        f0, t0 = probes[i]
        f1, t1 = probes[i + 1]
        if t0 <= target <= t1:
            span = (t1 - t0).total_seconds()
            if span <= 0:
                return min(f0, max_frame)
            frac = (target - t0).total_seconds() / span
            return min(max(0, round(f0 + frac * (f1 - f0))), max_frame)
    return None


def make_coarse_proxy(src: Path, dst: Path) -> Path:
    """Create a ~15 MB full-year proxy (1 frame per 5s of source = ~1 frame/day, played at 4 fps, 640px wide)."""
    if dst.exists() and dst.stat().st_size > 100_000:
        return dst
    dst.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        get_ffmpeg(), "-y", "-loglevel", "error",
        "-i", str(src),
        "-vf", "fps=0.2,setpts=N/(4*TB),scale=640:-2",
        "-r", "4", "-an",
        "-c:v", "libx264", "-preset", "fast", "-crf", "26",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        str(dst),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0 or not dst.exists():
        raise RuntimeError(f"ffmpeg proxy failed for {src}: {res.stderr[-400:]}")
    return dst


def make_transition_clip(src: Path, dst: Path, start_frame: int, end_frame: int) -> Path:
    """Cut a crisp 2 fps (15x subsampled) 960px-wide H.264 clip of the transition window."""
    if dst.exists() and dst.stat().st_size > 100_000:
        return dst
    dst.parent.mkdir(parents=True, exist_ok=True)
    start_sec = start_frame / 30.0
    dur_sec = max(1.0, (end_frame - start_frame) / 30.0)
    cmd = [
        get_ffmpeg(), "-y", "-loglevel", "error",
        "-ss", f"{start_sec:.3f}", "-i", str(src), "-t", f"{dur_sec:.3f}",
        "-vf", "fps=2,setpts=N/(6*TB),scale=960:-2",
        "-r", "6", "-an",
        "-c:v", "libx264", "-preset", "fast", "-crf", "23",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        str(dst),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0 or not dst.exists():
        raise RuntimeError(f"ffmpeg transition clip failed for {src}: {res.stderr[-400:]}")
    return dst


def upload_and_wait(client: genai.Client, path: Path):
    print(f"  Uploading {path.name} ({path.stat().st_size / 1e6:.1f} MB) to Gemini Files API...")
    f = client.files.upload(file=str(path))
    while f.state.name == "PROCESSING":
        time.sleep(3)
        f = client.files.get(name=f.name)
    if f.state.name == "FAILED":
        raise RuntimeError(f"Gemini file processing failed for {path}: {f.error}")
    return f


def run_coarse_macro_scan(client: genai.Client, video_paths: Dict[str, Path]) -> Dict[str, Any]:
    out_file = OUT_DIR / "coarse_macro_phases.json"
    if out_file.exists():
        print(f"[1/3] Reusing cached {out_file}")
        return json.loads(out_file.read_text(encoding="utf-8"))

    print("[1/3] Running coarse full-year macro sweep with Gemini 4 Neon...")
    p1 = make_coarse_proxy(video_paths["cam1"], PROXIES_DIR / "cam1_full_proxy.mp4")
    p2 = make_coarse_proxy(video_paths["cam2"], PROXIES_DIR / "cam2_full_proxy.mp4")

    f1 = upload_and_wait(client, p1)
    f2 = upload_and_wait(client, p2)
    try:
        prompt = """You are a senior civil engineering & construction progress analyst.
You are given TWO full-year time-lapse proxy videos of the SAME construction site (Zone 1) from two fixed cameras:
- Video 1: Camera 1 (elevated view, starts 2025-10-08, ends 2026-11-01).
- Video 2: Camera 2 (roadside/angled view, starts 2025-10-24, ends 2026-11-01).
Note: Both videos have burned-in date/time stamps on the frames.

Analyze the ENTIRE 13-month timeline across both videos and answer in valid JSON:
{
  "chronological_phases": [
    {
      "phase_name": "site_clearance | earthworks_groundwork | transition_drilling_piling | foundation_concrete | vertical_construction | exterior_finishing",
      "approx_start_date": "YYYY-MM-DD (read from burned-in timestamps)",
      "approx_end_date": "YYYY-MM-DD",
      "description": "2-3 sentences of what is visibly happening in cam1 and cam2"
    }
  ],
  "any_late_groundwork_or_clearance_after_construction": boolean,
  "late_groundwork_details": "Explain if any separate site clearance or bulk earthworks recurred later in 2026, or 'None'",
  "estimated_structural_start_window": {
    "earliest_date": "YYYY-MM-DD (first arrival of foundation drilling/piling/cranes)",
    "definite_structural_date": "YYYY-MM-DD (clear rebar/formwork/concrete foundation work)",
    "reasoning": "Why this window marks the end of pure groundwork/site clearance"
  }
}"""
        resp = client.models.generate_content(
            model=MODEL,
            contents=[
                types.Part.from_text(text="VIDEO 1 (Camera 1 - Elevated):"), f1,
                types.Part.from_text(text="VIDEO 2 (Camera 2 - Roadside):"), f2,
                types.Part.from_text(text=prompt),
            ],
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.1,
            ),
        )
        data = json.loads(resp.text)
        out_file.write_text(json.dumps(data, indent=2), encoding="utf-8")
        print(f"  Saved {out_file}")
        return data
    finally:
        for f in (f1, f2):
            try:
                client.files.delete(name=f.name)
            except Exception:
                pass


def run_transition_motion_scan(
    client: genai.Client,
    video_paths: Dict[str, Path],
    probes: Dict[str, List[Tuple[int, dt.datetime]]],
    frame_counts: Dict[str, int],
) -> Dict[str, Any]:
    out_file = OUT_DIR / "transition_video_motion.json"
    if out_file.exists():
        print(f"[2/3] Reusing cached {out_file}")
        return json.loads(out_file.read_text(encoding="utf-8"))

    print("[2/3] Running transition-window video-motion analysis (Nov 1 – Dec 31, 2025) with Gemini 4 Neon...")
    t_start = dt.datetime.combine(CLIP_START, dt.time(8, 0))
    t_end = dt.datetime.combine(CLIP_END, dt.time(19, 0))

    clips = {}
    for cid in ("cam1", "cam2"):
        sf = interpolate_frame(probes[cid], t_start, frame_counts[cid] - 1) or 0
        ef = interpolate_frame(probes[cid], t_end, frame_counts[cid] - 1) or (frame_counts[cid] - 1)
        clips[cid] = make_transition_clip(video_paths[cid], PROXIES_DIR / f"{cid}_nov_dec_2025.mp4", sf, ef)

    f1 = upload_and_wait(client, clips["cam1"])
    f2 = upload_and_wait(client, clips["cam2"])
    try:
        prompt = """You are a senior civil engineering site inspector reviewing TWO synchronized time-lapse videos
covering November 1, 2025 through December 31, 2025 from Camera 1 (elevated) and Camera 2 (roadside).
Every frame has a burned-in date-time stamp.

Our goal is to find the EXACT date where **site clearance & groundwork/earthworks** END and **structural construction** BEGINS:
- KEEP (Groundwork & Site Clearance): tree/vegetation clearing, boxed tree moving, topsoil stripping, scraping, trenching, pit excavation, slope grading, soil hauling.
- REMOVE (Structural Construction): foundation drilling/piling rigs boring shafts, mobile/tower cranes hoisting structural elements, rebar cages/mats, formwork, concrete pours, piers/footings, building erection.

Watch the motion and machinery carefully across both videos and return valid JSON:
{
  "key_transition_events": [
    {
      "date": "YYYY-MM-DD (exact date read from burned-in timestamp)",
      "event": "Concise title of the transition milestone",
      "category": "site_clearance | earthworks_groundwork | transition_drilling_piling | structural_construction",
      "cam1_observation": "What is visibly happening in Camera 1",
      "cam2_observation": "What is visibly happening in Camera 2"
    }
  ],
  "strict_cutoff_before_drilling_piling": {
    "last_keep_date": "YYYY-MM-DD (last full day of pure clearance/earthworks before drilling rig / crane structural work starts)",
    "first_remove_date": "YYYY-MM-DD",
    "reasoning": "Exact visual evidence from both cameras"
  },
  "cutoff_before_rebar_concrete": {
    "last_keep_date": "YYYY-MM-DD (last full day before rebar/formwork/concrete pours appear)",
    "first_remove_date": "YYYY-MM-DD",
    "reasoning": "Exact visual evidence from both cameras"
  },
  "recommended_cutoff_date": "YYYY-MM-DD",
  "recommendation_rationale": "2-4 sentences explaining why this exact date best satisfies keeping groundwork/site clearance and removing structural construction"
}"""
        resp = client.models.generate_content(
            model=MODEL,
            contents=[
                types.Part.from_text(text="CAMERA 1 (Nov 1 – Dec 31, 2025):"), f1,
                types.Part.from_text(text="CAMERA 2 (Nov 1 – Dec 31, 2025):"), f2,
                types.Part.from_text(text=prompt),
            ],
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.1,
            ),
        )
        data = json.loads(resp.text)
        out_file.write_text(json.dumps(data, indent=2), encoding="utf-8")
        print(f"  Saved {out_file}")
        return data
    finally:
        for f in (f1, f2):
            try:
                client.files.delete(name=f.name)
            except Exception:
                pass


def extract_daily_frames(
    video_paths: Dict[str, Path],
    probes: Dict[str, List[Tuple[int, dt.datetime]]],
    frame_counts: Dict[str, int],
) -> List[Dict[str, Any]]:
    """Extract midday (~12:00) frames for every day from FINE_START to FINE_END for both cameras."""
    FRAMES_DIR.mkdir(parents=True, exist_ok=True)
    caps = {cid: cv2.VideoCapture(str(p)) for cid, p in video_paths.items()}
    days: List[Dict[str, Any]] = []
    cur = FINE_START
    try:
        while cur <= FINE_END:
            iso = cur.isoformat()
            target = dt.datetime.combine(cur, dt.time(12, 0))
            entry: Dict[str, Any] = {"date": iso, "frames": {}}
            for cid in ("cam1", "cam2"):
                fidx = interpolate_frame(probes[cid], target, frame_counts[cid] - 1)
                if fidx is None:
                    continue
                jpg_path = FRAMES_DIR / f"{cid}_{iso}.jpg"
                if not jpg_path.exists():
                    cap = caps[cid]
                    cap.set(cv2.CAP_PROP_POS_FRAMES, fidx)
                    ok, img = cap.read()
                    if ok and img is not None:
                        # Save 800px-wide crisp JPEG (preserves burned-in timestamp & machinery detail)
                        h, w = img.shape[:2]
                        if w > 800:
                            img = cv2.resize(img, (800, int(h * 800 / w)), interpolation=cv2.INTER_AREA)
                        cv2.imwrite(str(jpg_path), img, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
                if jpg_path.exists():
                    entry["frames"][cid] = {"frame": fidx, "path": str(jpg_path)}
            days.append(entry)
            cur += dt.timedelta(days=1)
    finally:
        for cap in caps.values():
            cap.release()
    return days


def run_daily_classifications(client: genai.Client, days: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out_file = OUT_DIR / "daily_classifications.json"
    if out_file.exists():
        print(f"[3/3] Reusing cached {out_file}")
        return json.loads(out_file.read_text(encoding="utf-8"))

    print(f"[3/3] Running day-by-day dual-camera classification ({len(days)} days) with Gemini 4 Neon...")
    all_results: List[Dict[str, Any]] = []

    for start_idx in range(0, len(days), BATCH_DAYS):
        batch = days[start_idx : start_idx + BATCH_DAYS]
        b_start, b_end = batch[0]["date"], batch[-1]["date"]
        print(f"  Batch {start_idx // BATCH_DAYS + 1}: {b_start} -> {b_end} ({len(batch)} days)...")

        parts: List[Any] = []
        date_list = []
        for d in batch:
            date_list.append(d["date"])
            for cid in ("cam1", "cam2"):
                if cid in d["frames"]:
                    p = Path(d["frames"][cid]["path"])
                    parts.append(types.Part.from_text(text=f"DATE {d['date']} | {cid.upper()} (frame {d['frames'][cid]['frame']}):"))
                    parts.append(types.Part.from_bytes(data=p.read_bytes(), mime_type="image/jpeg"))

        prompt = f"""You are a civil engineering site inspector classifying daily midday frames from Zone 1 (Camera 1 elevated, Camera 2 roadside) for dates: {', '.join(date_list)}.

For EACH date in order, classify the site work into exactly one phase:
- "site_clearance": active tree/vegetation clearing, boxed tree moving, topsoil stripping, surface scraping.
- "earthworks_groundwork": trenching, bulk pit excavation, stepped slope grading, soil hauling/earthmoving, dewatering (NO structural piling/drilling rigs, NO rebar/formwork/concrete).
- "transition_drilling_piling": foundation drilling/piling rig, caisson boring, or mobile crane operating in the excavated pit (with or without ongoing earthwork), before major concrete/rebar structures.
- "structural_construction": rebar placement, formwork, concrete pours/piers/footings/slabs, cranes hoisting structural materials, or vertical building erection.

Return a JSON array with one object per date in exact chronological order:
[
  {{
    "date": "YYYY-MM-DD",
    "phase": "site_clearance | earthworks_groundwork | transition_drilling_piling | structural_construction",
    "keep_as_groundwork": boolean (true ONLY for site_clearance and earthworks_groundwork; false for transition_drilling_piling and structural_construction),
    "visible_machinery": ["list of visible machinery e.g. excavator, bulldozer, dump truck, drilling rig, mobile crane, concrete pump"],
    "structural_elements_visible": ["none or list e.g. drilling rig, mobile crane, rebar cages, formwork, concrete piers, slab"],
    "summary": "1-2 concise sentences describing what is visible across cam1 and cam2",
    "confidence": 0.0-1.0
  }}
]"""
        parts.append(types.Part.from_text(text=prompt))

        resp = client.models.generate_content(
            model=MODEL,
            contents=parts,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.1,
            ),
        )
        batch_data = json.loads(resp.text)
        # Attach frame indices for traceability
        by_date = {d["date"]: d for d in batch}
        for item in batch_data:
            d = by_date.get(item["date"], {})
            item["cam1_frame"] = d.get("frames", {}).get("cam1", {}).get("frame")
            item["cam2_frame"] = d.get("frames", {}).get("cam2", {}).get("frame")
        all_results.extend(batch_data)
        time.sleep(1.5)

    out_file.write_text(json.dumps(all_results, indent=2), encoding="utf-8")
    print(f"  Saved {out_file}")
    return all_results


def build_contact_sheet(
    days_subset: List[Dict[str, Any]],
    classifications_by_date: Dict[str, Dict[str, Any]],
    out_path: Path,
    title: str,
) -> Path:
    """Build a crisp side-by-side (cam1 | cam2) contact sheet with date and Gemini phase banners."""
    cell_w, cell_h = 560, 315
    banner_h = 42
    row_h = cell_h + banner_h + 6
    header_h = 52
    cols_w = cell_w * 2 + 12

    n = len(days_subset)
    canvas = np.full((header_h + n * row_h + 10, cols_w, 3), 24, dtype=np.uint8)

    cv2.putText(canvas, title, (16, 34), cv2.FONT_HERSHEY_SIMPLEX, 0.78, (245, 245, 245), 2, cv2.LINE_AA)

    phase_colors = {
        "site_clearance": (60, 175, 80),           # green
        "earthworks_groundwork": (45, 165, 230),   # amber-orange (BGR)
        "transition_drilling_piling": (0, 140, 255), # orange
        "structural_construction": (65, 65, 230),  # red
    }

    for idx, d in enumerate(days_subset):
        y0 = header_h + idx * row_h
        iso = d["date"]
        cls = classifications_by_date.get(iso, {})
        phase = cls.get("phase", "unknown")
        keep = cls.get("keep_as_groundwork", False)
        mach = ", ".join(cls.get("visible_machinery", [])[:4])
        color = phase_colors.get(phase, (160, 160, 160))

        # Banner bar
        cv2.rectangle(canvas, (0, y0), (cols_w, y0 + banner_h), (38, 38, 42), -1)
        cv2.rectangle(canvas, (0, y0), (10, y0 + banner_h), color, -1)
        tag = "KEEP" if keep else "CUT "
        label = f"{iso}  |  [{tag}] {phase.upper()}  |  {mach[:70]}"
        cv2.putText(canvas, label, (18, y0 + 27), cv2.FONT_HERSHEY_SIMPLEX, 0.56, (240, 240, 240), 1, cv2.LINE_AA)

        for col_i, cid in enumerate(("cam1", "cam2")):
            x0 = col_i * (cell_w + 12)
            fy = y0 + banner_h
            finfo = d["frames"].get(cid)
            if finfo and Path(finfo["path"]).exists():
                img = cv2.imread(finfo["path"])
                img = cv2.resize(img, (cell_w, cell_h), interpolation=cv2.INTER_AREA)
                canvas[fy : fy + cell_h, x0 : x0 + cell_w] = img
                cv2.putText(
                    canvas, f"{cid.upper()} f={finfo['frame']}",
                    (x0 + 8, fy + 22), cv2.FONT_HERSHEY_SIMPLEX, 0.52, (255, 255, 0), 1, cv2.LINE_AA,
                )
            else:
                cv2.rectangle(canvas, (x0, fy), (x0 + cell_w, fy + cell_h), (45, 45, 48), -1)
                cv2.putText(
                    canvas, f"{cid.upper()} - NO FOOTAGE",
                    (x0 + 160, fy + cell_h // 2), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (150, 150, 150), 1, cv2.LINE_AA,
                )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_path), canvas, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
    return out_path


def main() -> None:
    load_dotenv()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

    video_paths = {
        "cam1": Path(tempfile.gettempdir()) / "spatial-design-studio-scratch" / "videos" / "video1.mp4",
        "cam2": Path(tempfile.gettempdir()) / "spatial-design-studio-scratch" / "videos" / "video2.mp4",
    }
    frame_counts = {}
    for cid, p in video_paths.items():
        if not p.exists():
            raise FileNotFoundError(f"Missing local video for {cid}: {p}")
        cap = cv2.VideoCapture(str(p))
        frame_counts[cid] = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        cap.release()
        print(f"Found {cid}: {p} ({frame_counts[cid]} frames)")

    probes = load_clock_probes()
    macro = run_coarse_macro_scan(client, video_paths)
    motion = run_transition_motion_scan(client, video_paths, probes, frame_counts)
    days = extract_daily_frames(video_paths, probes, frame_counts)
    daily = run_daily_classifications(client, days)

    cls_by_date = {r["date"]: r for r in daily}

    # Build 3 visual contact sheets covering key phases & transition boundary
    # Sheet 1: Early clearance & earthworks (sampled every 3 days, Oct 8 – Nov 7)
    early_days = [d for i, d in enumerate(days) if d["date"] <= "2025-11-08" and i % 3 == 0]
    build_contact_sheet(
        early_days, cls_by_date,
        OUT_DIR / "contact_sheet_1_clearance_earthworks.jpg",
        "Zone 1 (Cam1 + Cam2) — Early Site Clearance & Earthworks (Oct 8 – Nov 8, 2025)",
    )

    # Sheet 2: Transition boundary Part A (EVERY day, Nov 9 – Nov 26)
    trans_a = [d for d in days if "2025-11-09" <= d["date"] <= "2025-11-26"]
    build_contact_sheet(
        trans_a, cls_by_date,
        OUT_DIR / "contact_sheet_2_boundary_nov.jpg",
        "Zone 1 (Cam1 + Cam2) — Daily Transition Boundary: Nov 9 – Nov 26, 2025",
    )

    # Sheet 3: Transition boundary Part B (every 2 days, Nov 27 – Dec 22)
    trans_b_all = [d for d in days if "2025-11-27" <= d["date"] <= "2025-12-22"]
    trans_b = [d for i, d in enumerate(trans_b_all) if i % 2 == 0]
    build_contact_sheet(
        trans_b, cls_by_date,
        OUT_DIR / "contact_sheet_3_boundary_dec.jpg",
        "Zone 1 (Cam1 + Cam2) — Transition to Structural Construction: Nov 27 – Dec 22, 2025",
    )

    # Summarize phase transitions from daily classifications
    transitions = []
    prev_phase = None
    for r in daily:
        if r["phase"] != prev_phase:
            transitions.append({"date": r["date"], "from": prev_phase, "to": r["phase"], "summary": r["summary"]})
            prev_phase = r["phase"]

    summary = {
        "model": MODEL,
        "macro_any_late_groundwork": macro.get("any_late_groundwork_or_clearance_after_construction"),
        "macro_estimated_window": macro.get("estimated_structural_start_window"),
        "motion_recommended_cutoff": motion.get("recommended_cutoff_date"),
        "motion_strict_before_drilling": motion.get("strict_cutoff_before_drilling_piling"),
        "motion_before_rebar_concrete": motion.get("cutoff_before_rebar_concrete"),
        "daily_phase_transitions": transitions,
    }
    (OUT_DIR / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("\n=== PHASE 1 COMPLETE ===")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
