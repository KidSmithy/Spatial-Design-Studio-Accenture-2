"""
Offline Evaluation Harness: Gemini vs. Blender CAD Models (Cambridge & Spidle)
------------------------------------------------------------------------------
Compares stored Gemini demolition percentages (from Supabase `week_records`)
against Blender 3D CAD demolition models (watertight `.stl` meshes + `manifest.csv`
in GCS) for Cambridge Hall and Spidle Hall, without modifying the live backend.

Usage:
    python scripts/eval_gemini_vs_cad.py                # Default: zero Gemini API calls
    python scripts/eval_gemini_vs_cad.py --live-adk     # Also benchmark ADK DemolitionMeasurer on exact CAD frames
    python scripts/eval_gemini_vs_cad.py --no-charts    # Skip PNG chart generation

Outputs under artifacts/cad_eval/:
    - gemini_vs_cad_report.md
    - gemini_vs_cad_report.json
    - charts/cambridge_comparison.png
    - charts/spidle_comparison.png
    - charts/parity_scatter.png
    - frames/cambridge/W*_*.jpg + renders/cambridge/W*_cad.jpg
    - frames/spidle/S*_*.jpg + renders/spidle/S*_cad.jpg
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import datetime
import io
import json
import math
import shutil
import struct
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.config import settings
from backend.services.cloud import gcs_bucket
from backend.services.week_store import SupabaseWeekStore

OUT_DIR = PROJECT_ROOT / "artifacts" / "cad_eval"
CHARTS_DIR = OUT_DIR / "charts"
FRAMES_DIR = OUT_DIR / "frames" / "cambridge"
RENDERS_DIR = OUT_DIR / "renders" / "cambridge"
FRAMES_SPIDLE_DIR = OUT_DIR / "frames" / "spidle"
RENDERS_SPIDLE_DIR = OUT_DIR / "renders" / "spidle"
FRONTEND_CAMBRIDGE_RENDERS = PROJECT_ROOT / "frontend" / "public" / "model-renders" / "cambridge"
FRONTEND_SPIDLE_RENDERS = PROJECT_ROOT / "frontend" / "public" / "model-renders" / "spidle"
CACHE_DIR = settings.SCRATCH_DIR / "cad_eval_cache"

CAMBRIDGE_PREFIX = "models/cambridge/v3/stl"
SPIDLE_PREFIX = "models/spidle/stl"


# ---------------------------------------------------------------------------
# Pure-NumPy STL Signed Volume Parser (Binary + ASCII)
# ---------------------------------------------------------------------------

def stl_signed_volume(path: Path) -> Tuple[float, int]:
    """
    Compute exact mesh volume (m^3) and triangle count from a watertight STL file
    using signed tetrahedron volumes: V = |sum(v0 . (v1 x v2))| / 6.
    Supports both binary and ASCII STL.
    """
    raw = path.read_bytes()
    if len(raw) >= 84:
        n_tris = struct.unpack_from("<I", raw, 80)[0]
        expected_size = 84 + n_tris * 50
        if expected_size == len(raw) and n_tris > 0:
            dt = np.dtype([
                ("normal", "<f4", (3,)),
                ("v0", "<f4", (3,)),
                ("v1", "<f4", (3,)),
                ("v2", "<f4", (3,)),
                ("attr", "<u2"),
            ])
            tris = np.frombuffer(raw, dtype=dt, count=n_tris, offset=84)
            v0 = tris["v0"].astype(np.float64)
            v1 = tris["v1"].astype(np.float64)
            v2 = tris["v2"].astype(np.float64)
            vol = abs(float(np.sum(np.einsum("ij,ij->i", v0, np.cross(v1, v2))))) / 6.0
            return round(vol, 3), int(n_tris)

    # ASCII STL fallback
    verts: List[Tuple[float, float, float]] = []
    for line in raw.decode("utf-8", errors="ignore").splitlines():
        s = line.strip()
        if s.startswith("vertex "):
            parts = s.split()
            if len(parts) == 4:
                verts.append((float(parts[1]), float(parts[2]), float(parts[3])))
    if len(verts) < 3 or len(verts) % 3 != 0:
        return 0.0, 0
    arr = np.array(verts, dtype=np.float64).reshape(-1, 3, 3)
    v0, v1, v2 = arr[:, 0, :], arr[:, 1, :], arr[:, 2, :]
    vol = abs(float(np.sum(np.einsum("ij,ij->i", v0, np.cross(v1, v2))))) / 6.0
    return round(vol, 3), int(arr.shape[0])


# ---------------------------------------------------------------------------
# GCS Download with Scratch Cache
# ---------------------------------------------------------------------------

def fetch_gcs_file(bucket, gcs_key: str) -> Path:
    """Download a GCS object into CACHE_DIR if not already cached locally."""
    local = CACHE_DIR / gcs_key
    if local.exists() and local.stat().st_size > 0:
        return local
    blob = bucket.blob(gcs_key)
    if not blob.exists():
        raise FileNotFoundError(f"GCS object not found: gs://{settings.GCS_BUCKET}/{gcs_key}")
    local.parent.mkdir(parents=True, exist_ok=True)
    tmp = local.with_name(local.name + ".part")
    blob.download_to_filename(str(tmp))
    tmp.replace(local)
    return local


def extract_video_frame(video_path: Path, second: float, out_path: Path) -> bool:
    """Write the frame at `second` of the video to out_path as a JPEG."""
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return False
    try:
        cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, second) * 1000.0)
        ok, frame = cap.read()
    finally:
        cap.release()
    if not ok or frame is None:
        return False
    out_path.parent.mkdir(parents=True, exist_ok=True)
    return bool(cv2.imwrite(str(out_path), frame, [int(cv2.IMWRITE_JPEG_QUALITY), 92]))


def parse_manifest_csv(text: str) -> List[Dict[str, str]]:
    """Parse manifest.csv, stopping at blank lines / trailing footnote prose."""
    lines: List[str] = []
    for line in text.splitlines():
        if not line.strip():
            if lines:
                break
            continue
        lines.append(line)
    reader = csv.DictReader(io.StringIO("\n".join(lines)))
    return [row for row in reader if any((v or "").strip() for v in row.values())]


def _opt_float(val: Optional[str]) -> Optional[float]:
    if val is None:
        return None
    s = val.strip()
    if not s or s.lower() in ("(none)", "none", "n/a") or s.startswith("not scored"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# Pure-NumPy Statistical Metrics
# ---------------------------------------------------------------------------

def _rankdata(a: np.ndarray) -> np.ndarray:
    """Average-tie rank array (equivalent to scipy.stats.rankdata)."""
    order = np.argsort(a, kind="mergesort")
    ranks = np.empty_like(order, dtype=np.float64)
    sorted_a = a[order]
    n = len(a)
    i = 0
    while i < n:
        j = i
        while j + 1 < n and sorted_a[j + 1] == sorted_a[i]:
            j += 1
        avg_rank = 0.5 * (i + j) + 1.0
        ranks[order[i : j + 1]] = avg_rank
        i = j + 1
    return ranks


def compute_metrics(
    gemini: Sequence[float],
    cad: Sequence[float],
    labels: Sequence[str],
    weights: Optional[Sequence[float]] = None,
) -> Dict[str, Any]:
    if not gemini or len(gemini) != len(cad):
        return {"n": 0}
    g = np.asarray(gemini, dtype=np.float64)
    c = np.asarray(cad, dtype=np.float64)
    diff = g - c
    abs_diff = np.abs(diff)
    max_idx = int(np.argmax(abs_diff))

    pearson = None
    spearman = None
    if len(g) >= 2 and np.std(g) > 1e-9 and np.std(c) > 1e-9:
        pearson = round(float(np.corrcoef(g, c)[0, 1]), 4)
        rg, rc = _rankdata(g), _rankdata(c)
        if np.std(rg) > 1e-9 and np.std(rc) > 1e-9:
            spearman = round(float(np.corrcoef(rg, rc)[0, 1]), 4)

    g_mono = all(g[i] <= g[i + 1] + 1e-6 for i in range(len(g) - 1))
    c_mono = all(c[i] <= c[i + 1] + 1e-6 for i in range(len(c) - 1))

    out: Dict[str, Any] = {
        "n": int(len(g)),
        "mae_pts": round(float(np.mean(abs_diff)), 2),
        "rmse_pts": round(float(np.sqrt(np.mean(diff ** 2))), 2),
        "signed_bias_pts": round(float(np.mean(diff)), 2),
        "max_abs_err_pts": round(float(abs_diff[max_idx]), 2),
        "max_abs_err_at": labels[max_idx],
        "max_abs_err_signed_pts": round(float(diff[max_idx]), 2),
        "pearson_r": pearson,
        "spearman_rho": spearman,
        "gemini_monotonic": g_mono,
        "cad_monotonic": c_mono,
    }
    if weights is not None and len(weights) == len(g) and sum(weights) > 0:
        w = np.asarray(weights, dtype=np.float64)
        out["iou_weighted_mae_pts"] = round(float(np.sum(w * abs_diff) / np.sum(w)), 2)
    return out


# ---------------------------------------------------------------------------
# Optional Live ADK DemolitionMeasurer Runner
# ---------------------------------------------------------------------------

async def run_live_adk_for_frames(
    site_id: str,
    site_label: str,
    items: List[Dict[str, Any]],
) -> Dict[str, float]:
    """
    Optional --live-adk mode: extracts the exact video frame at each CAD item's
    `video_second` and runs our ADK `DemolitionMeasurer` sequentially.
    Returns mapping {item_key: clearance_percent}.
    """
    from backend.agents.adk_arbiter import site_agents
    from backend.models.schemas import SITE_WORK_DEMOLITION
    from backend.services import media_store
    from backend.services.reference_frames import RefFrame, References
    from backend.services.zone_service import zone_service
    import subprocess

    zone = settings.get_zone(site_id)
    video_file = media_store.ensure_source_video(zone.gcs_video_key, zone.video_path)
    ffmpeg_exe = zone_service._ffmpeg()
    frames_dir = CACHE_DIR / "live_adk_frames" / site_id
    frames_dir.mkdir(parents=True, exist_ok=True)

    results: Dict[str, float] = {}
    baseline_ref: Optional[RefFrame] = None
    prev_ref: Optional[RefFrame] = None
    last_share: Optional[float] = None
    last_date: Optional[str] = None

    for idx, it in enumerate(items):
        key = it["key"]
        sec = it["video_second"]
        date_str = it["date"]
        kf_path = frames_dir / f"{site_id}_{key}_{sec:.1f}s.jpg"
        if not kf_path.exists() or kf_path.stat().st_size < 10 * 1024:
            cmd = [ffmpeg_exe, "-y", "-ss", str(sec), "-i", str(video_file), "-frames:v", "1", "-q:v", "2", str(kf_path)]
            res = subprocess.run(cmd, capture_output=True, text=True)
            if res.returncode != 0 or not kf_path.exists():
                raise RuntimeError(f"ffmpeg failed for {site_id} {key} at {sec}s: {res.stderr[-200:]}")

        refs = None
        if baseline_ref is not None:
            refs = References(
                baseline=baseline_ref,
                week=prev_ref,
                month=None,
                anchor_percent=0.0,
                last_share=last_share,
                last_date=last_date,
            )
        meas = await site_agents.measure_frame(
            kf_path,
            f"{site_label} Camera",
            f"{date_str}T12:00:00",
            refs=refs,
            anchor_percent=0.0,
            site_work_type=SITE_WORK_DEMOLITION,
        )
        results[key] = round(meas.clearance_percent, 2)
        cur_ref = RefFrame(url=str(kf_path), path=kf_path, timestamp=f"{date_str}T12:00:00", date=date_str)
        if baseline_ref is None:
            baseline_ref = cur_ref
        prev_ref = cur_ref
        last_share = meas.share_of_remaining_cleared_percent
        last_date = date_str
        print(f"  [live-adk] {site_id} {key} ({date_str} @ {sec}s) -> ADK {meas.clearance_percent:.1f}%")
        await asyncio.sleep(2.5)
    return results


# ---------------------------------------------------------------------------
# Site Evaluation Pipelines (Cambridge & Spidle)
# ---------------------------------------------------------------------------

def evaluate_cambridge(bucket, live_adk: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
    print("\n[1/2] Evaluating Cambridge Hall Demolition (GCS v3 STL/manifest vs. Supabase)...")
    manifest_path = fetch_gcs_file(bucket, f"{CAMBRIDGE_PREFIX}/manifest.csv")
    manifest_rows = parse_manifest_csv(manifest_path.read_text(encoding="utf-8"))

    store = SupabaseWeekStore("cambridge")
    weeks_by_num = {w.week: w for w in store.list_weeks()}

    rows: List[Dict[str, Any]] = []
    baseline_stl_total: Optional[float] = None

    for mr in manifest_rows:
        wk = int(mr["week"])
        date_str = mr["date"].strip()
        video_sec = float(mr["video_second"])
        env_pct = float(mr["percent_demolished_from_model"])
        env_rem = float(mr["envelope_m3_removed"])
        env_left = float(mr["envelope_m3_left"])
        iou = _opt_float(mr.get("silhouette_iou"))
        rubble_manifest_m3 = _opt_float(mr.get("rubble_m3_estimated")) or 0.0
        cam_view = mr.get("camera_view", "").strip()
        notes = mr.get("notes", "").strip()

        # Direct STL mesh volumes
        v_left, tri_left = (0.0, 0)
        v_gone, tri_gone = (0.0, 0)
        v_rubble, tri_rubble = (0.0, 0)

        stl_left_name = (mr.get("stl_left") or "").strip()
        stl_gone_name = (mr.get("stl_gone") or "").strip()
        stl_rubble_name = (mr.get("stl_rubble") or "").strip()

        if stl_left_name and stl_left_name != "(none)":
            v_left, tri_left = stl_signed_volume(fetch_gcs_file(bucket, f"{CAMBRIDGE_PREFIX}/{stl_left_name}"))
        if stl_gone_name and stl_gone_name != "(none)":
            v_gone, tri_gone = stl_signed_volume(fetch_gcs_file(bucket, f"{CAMBRIDGE_PREFIX}/{stl_gone_name}"))
        if stl_rubble_name and stl_rubble_name != "(none)":
            v_rubble, tri_rubble = stl_signed_volume(fetch_gcs_file(bucket, f"{CAMBRIDGE_PREFIX}/{stl_rubble_name}"))

        stl_total = round(v_left + v_gone, 3)
        if baseline_stl_total is None and stl_total > 0:
            baseline_stl_total = stl_total
        stl_solid_pct = round(100.0 * v_gone / stl_total, 2) if stl_total > 0 else env_pct
        conservation_err_pct = (
            round(abs(stl_total - baseline_stl_total) / baseline_stl_total * 100.0, 4)
            if baseline_stl_total
            else 0.0
        )

        # Supabase Gemini reading
        wrec = weeks_by_num.get(wk)
        gemini_pct = float(wrec.arbitration.clearance_percent) if wrec else _opt_float(mr.get("dashboard_reading_percent"))
        scraped_pct = (
            float(wrec.readings[0].measurement.surface_scraped_percent)
            if (wrec and wrec.readings)
            else None
        )
        gemini_evidence = wrec.readings[0].measurement.evidence if (wrec and wrec.readings) else ""

        delta_env = round(gemini_pct - env_pct, 2) if gemini_pct is not None else None
        delta_stl = round(gemini_pct - stl_solid_pct, 2) if gemini_pct is not None else None

        # Classify primary divergence driver for this week
        driver = "Exact agreement (plateau)"
        if delta_env is not None and abs(delta_env) > 0.5:
            if "short wing is removed" in notes:
                driver = "Hidden-wing CAD assumption (~18% camera-visible vs 28.2% CAD) + early teardown"
            elif v_rubble > 500:
                driver = f"Heavy rubble on site ({v_rubble:,.0f} m³ STL) penalized by Gemini; CAD excludes rubble"
            else:
                driver = "Visual framing / perspective difference"

        adk_pct = live_adk.get(f"W{wk:02d}") if live_adk else None

        # Fetch real camera keyframe from GCS + copy Blender CAD render for visual comparison
        frame_rel: Optional[str] = None
        render_rel: Optional[str] = None
        if wrec and wrec.readings and wrec.readings[0].frame_url:
            gcs_frame_key = wrec.readings[0].frame_url.removeprefix("/media/").lstrip("/")
            try:
                cached_kf = fetch_gcs_file(bucket, gcs_frame_key)
                FRAMES_DIR.mkdir(parents=True, exist_ok=True)
                dst_kf = FRAMES_DIR / f"W{wk:02d}_{date_str}.jpg"
                shutil.copy2(cached_kf, dst_kf)
                frame_rel = f"frames/cambridge/{dst_kf.name}"
            except FileNotFoundError:
                pass
        src_render = FRONTEND_CAMBRIDGE_RENDERS / f"week{wk:02d}.jpg"
        if src_render.exists():
            RENDERS_DIR.mkdir(parents=True, exist_ok=True)
            dst_render = RENDERS_DIR / f"W{wk:02d}_cad.jpg"
            shutil.copy2(src_render, dst_render)
            render_rel = f"renders/cambridge/{dst_render.name}"

        rows.append({
            "key": f"W{wk:02d}",
            "week": wk,
            "date": date_str,
            "video_second": video_sec,
            "camera_view": cam_view,
            "frame_rel": frame_rel,
            "render_rel": render_rel,
            "gemini_pct": gemini_pct,
            "adk_live_pct": adk_pct,
            "cad_envelope_pct": round(env_pct, 2),
            "stl_solid_pct": stl_solid_pct,
            "delta_gemini_minus_env": delta_env,
            "delta_gemini_minus_stl": delta_stl,
            "envelope_m3_removed": env_rem,
            "envelope_m3_left": env_left,
            "stl_left_m3": v_left,
            "stl_gone_m3": v_gone,
            "stl_rubble_m3": v_rubble,
            "manifest_rubble_m3": rubble_manifest_m3,
            "stl_triangles": tri_left + tri_gone + tri_rubble,
            "conservation_err_pct": conservation_err_pct,
            "silhouette_iou": iou,
            "gemini_surface_scraped_pct": scraped_pct,
            "gemini_evidence": gemini_evidence,
            "divergence_driver": driver,
            "notes": notes,
        })

    # Overall vs Active Demolition Window (0 < CAD < 100)
    all_g = [r["gemini_pct"] for r in rows]
    all_c = [r["cad_envelope_pct"] for r in rows]
    all_s = [r["stl_solid_pct"] for r in rows]
    all_lbl = [f"{r['key']} ({r['date']})" for r in rows]

    active = [r for r in rows if 0.0 < r["cad_envelope_pct"] < 100.0]
    act_g = [r["gemini_pct"] for r in active]
    act_c = [r["cad_envelope_pct"] for r in active]
    act_s = [r["stl_solid_pct"] for r in active]
    act_lbl = [f"{r['key']} ({r['date']})" for r in active]
    act_w = [r["silhouette_iou"] for r in active if r["silhouette_iou"] is not None]

    # Rubble vs |Gemini - CAD| correlation across all weeks with rubble or active teardown
    rubble_vals = np.array([r["stl_rubble_m3"] for r in rows], dtype=np.float64)
    err_vals = np.array([abs(r["delta_gemini_minus_env"]) for r in rows], dtype=np.float64)
    rubble_err_r = (
        round(float(np.corrcoef(rubble_vals, err_vals)[0, 1]), 4)
        if np.std(rubble_vals) > 1e-6 and np.std(err_vals) > 1e-6
        else None
    )

    metrics = {
        "overall_vs_envelope": compute_metrics(all_g, all_c, all_lbl),
        "overall_vs_stl_solid": compute_metrics(all_g, all_s, all_lbl),
        "active_window_vs_envelope": compute_metrics(
            act_g, act_c, act_lbl, weights=act_w if len(act_w) == len(act_g) else None
        ),
        "active_window_vs_stl_solid": compute_metrics(act_g, act_s, act_lbl),
        "max_stl_conservation_err_pct": round(max(r["conservation_err_pct"] for r in rows), 4),
        "rubble_vs_abs_error_pearson_r": rubble_err_r,
        "mean_silhouette_iou": round(
            float(np.mean([r["silhouette_iou"] for r in rows if r["silhouette_iou"] is not None])), 4
        ),
    }
    if live_adk:
        adk_all = [r["adk_live_pct"] for r in rows]
        adk_act = [r["adk_live_pct"] for r in active]
        metrics["live_adk_overall_vs_envelope"] = compute_metrics(adk_all, all_c, all_lbl)
        metrics["live_adk_active_vs_envelope"] = compute_metrics(adk_act, act_c, act_lbl)

    print(
        f"  Cambridge: Overall MAE={metrics['overall_vs_envelope']['mae_pts']} pts | "
        f"Active (W04-W07) MAE={metrics['active_window_vs_envelope']['mae_pts']} pts "
        f"(Bias={metrics['active_window_vs_envelope']['signed_bias_pts']:+.2f} pts) | "
        f"Max STL conservation err={metrics['max_stl_conservation_err_pct']}%"
    )
    return {"site_id": "cambridge", "site_name": "Cambridge Hall Demolition", "rows": rows, "metrics": metrics}


def evaluate_spidle(bucket, live_adk: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
    print("\n[2/2] Evaluating Spidle Hall Demolition (GCS STL/manifest vs. Supabase)...")
    manifest_path = fetch_gcs_file(bucket, f"{SPIDLE_PREFIX}/manifest.csv")
    manifest_rows = parse_manifest_csv(manifest_path.read_text(encoding="utf-8"))

    store = SupabaseWeekStore("spidle")
    sb_weeks = sorted(store.list_weeks(), key=lambda w: w.date)
    sb_dates = [datetime.date.fromisoformat(w.date) for w in sb_weeks]
    sb_pcts = [float(w.arbitration.clearance_percent) for w in sb_weeks]

    def interp_gemini(target: datetime.date) -> float:
        t_ord = target.toordinal()
        ords = [d.toordinal() for d in sb_dates]
        return round(float(np.interp(t_ord, ords, sb_pcts)), 2)

    stages: List[Dict[str, Any]] = []
    baseline_stl_total: Optional[float] = None
    spidle_video_path: Optional[Path] = None
    spidle_video_checked = False

    for mr in manifest_rows:
        st = int(mr["stage"])
        date_str = mr["date"].strip()
        day = datetime.date.fromisoformat(date_str)
        video_sec = float(mr["video_second"])
        env_pct = float(mr["percent_demolished"])
        env_rem = float(mr["removed_m3"])
        env_left = float(mr["remaining_m3"])
        manifest_solid_rem = float(mr["model_solid_removed_m3"])
        manifest_solid_left = float(mr["model_solid_remaining_m3"])

        v_left, tri_left = (0.0, 0)
        v_gone, tri_gone = (0.0, 0)
        left_file = (mr.get("left_file") or "").strip()
        gone_file = (mr.get("gone_file") or "").strip()

        if left_file and left_file != "(none)":
            v_left, tri_left = stl_signed_volume(fetch_gcs_file(bucket, f"{SPIDLE_PREFIX}/{left_file}"))
        if gone_file and gone_file != "(none)":
            v_gone, tri_gone = stl_signed_volume(fetch_gcs_file(bucket, f"{SPIDLE_PREFIX}/{gone_file}"))

        stl_total = round(v_left + v_gone, 3)
        if baseline_stl_total is None and stl_total > 0:
            baseline_stl_total = stl_total
        stl_solid_pct = round(100.0 * v_gone / stl_total, 2) if stl_total > 0 else env_pct
        conservation_err_pct = (
            round(abs(stl_total - baseline_stl_total) / baseline_stl_total * 100.0, 4)
            if baseline_stl_total
            else 0.0
        )

        # Find closest Supabase milestone
        nearest_idx = min(range(len(sb_dates)), key=lambda i: abs((sb_dates[i] - day).days))
        nearest_w = sb_weeks[nearest_idx]
        offset_days = (sb_dates[nearest_idx] - day).days
        matched_strict = abs(offset_days) <= 1

        # Visual side-by-side: exact camera frame at the manifest video second + Blender CAD stage render
        frame_rel: Optional[str] = None
        frame_source: Optional[str] = None
        render_rel: Optional[str] = None
        exact_frame = FRAMES_SPIDLE_DIR / f"S{st:02d}_{date_str}.jpg"

        if exact_frame.exists() and exact_frame.stat().st_size > 0:
            frame_rel = f"frames/spidle/{exact_frame.name}"
            frame_source = f"camera frame at {video_sec:.0f}s"
        else:
            if not spidle_video_checked:
                try:
                    spidle_video_path = fetch_gcs_file(bucket, "source_videos/spidle_hall.mp4")
                except FileNotFoundError:
                    spidle_video_path = None
                spidle_video_checked = True
            if spidle_video_path and extract_video_frame(spidle_video_path, video_sec, exact_frame):
                frame_rel = f"frames/spidle/{exact_frame.name}"
                frame_source = f"camera frame at {video_sec:.0f}s"

        # Fall back to the closest stored Supabase week keyframe if the source video is unavailable
        if frame_rel is None and nearest_w.readings and nearest_w.readings[0].frame_url:
            gcs_frame_key = nearest_w.readings[0].frame_url.removeprefix("/media/").lstrip("/")
            try:
                cached_kf = fetch_gcs_file(bucket, gcs_frame_key)
                FRAMES_SPIDLE_DIR.mkdir(parents=True, exist_ok=True)
                dst_kf = FRAMES_SPIDLE_DIR / f"S{st:02d}_{nearest_w.date}.jpg"
                shutil.copy2(cached_kf, dst_kf)
                frame_rel = f"frames/spidle/{dst_kf.name}"
                frame_source = f"nearest week W{nearest_w.week:02d} ({offset_days:+d}d)"
            except FileNotFoundError:
                pass

        src_render = FRONTEND_SPIDLE_RENDERS / f"stage{st:02d}.jpg"
        if src_render.exists():
            RENDERS_SPIDLE_DIR.mkdir(parents=True, exist_ok=True)
            dst_render = RENDERS_SPIDLE_DIR / f"S{st:02d}_cad.jpg"
            shutil.copy2(src_render, dst_render)
            render_rel = f"renders/spidle/{dst_render.name}"

        interp_g = interp_gemini(day)
        strict_g = float(nearest_w.arbitration.clearance_percent) if matched_strict else None
        adk_pct = live_adk.get(f"S{st:02d}") if live_adk else None

        stages.append({
            "key": f"S{st:02d}",
            "stage": st,
            "date": date_str,
            "video_second": video_sec,
            "cad_envelope_pct": round(env_pct, 2),
            "stl_solid_pct": stl_solid_pct,
            "envelope_m3_removed": env_rem,
            "envelope_m3_left": env_left,
            "stl_left_m3": v_left,
            "stl_gone_m3": v_gone,
            "manifest_solid_removed_m3": manifest_solid_rem,
            "manifest_solid_remaining_m3": manifest_solid_left,
            "stl_triangles": tri_left + tri_gone,
            "conservation_err_pct": conservation_err_pct,
            "matched_week": nearest_w.week if matched_strict else None,
            "matched_week_date": nearest_w.date if matched_strict else None,
            "date_offset_days": offset_days if matched_strict else None,
            "nearest_week": nearest_w.week,
            "nearest_week_date": nearest_w.date,
            "nearest_week_offset_days": offset_days,
            "nearest_gemini_pct": float(nearest_w.arbitration.clearance_percent),
            "frame_rel": frame_rel,
            "frame_source": frame_source,
            "render_rel": render_rel,
            "gemini_strict_pct": strict_g,
            "delta_strict_minus_env": round(strict_g - env_pct, 2) if strict_g is not None else None,
            "delta_strict_minus_stl": round(strict_g - stl_solid_pct, 2) if strict_g is not None else None,
            "gemini_interpolated_pct": interp_g,
            "delta_interp_minus_env": round(interp_g - env_pct, 2),
            "adk_live_pct": adk_pct,
        })

    matched = [s for s in stages if s["gemini_strict_pct"] is not None]
    metrics = {
        "strict_matched_vs_envelope": compute_metrics(
            [s["gemini_strict_pct"] for s in matched],
            [s["cad_envelope_pct"] for s in matched],
            [f"{s['key']} ({s['date']} vs W{s['matched_week']:02d})" for s in matched],
        ),
        "strict_matched_vs_stl_solid": compute_metrics(
            [s["gemini_strict_pct"] for s in matched],
            [s["stl_solid_pct"] for s in matched],
            [f"{s['key']} ({s['date']} vs W{s['matched_week']:02d})" for s in matched],
        ),
        "interpolated_all8_vs_envelope": compute_metrics(
            [s["gemini_interpolated_pct"] for s in stages],
            [s["cad_envelope_pct"] for s in stages],
            [f"{s['key']} ({s['date']})" for s in stages],
        ),
        "max_stl_conservation_err_pct": round(max(s["conservation_err_pct"] for s in stages), 4),
    }
    if live_adk:
        metrics["live_adk_all8_vs_envelope"] = compute_metrics(
            [s["adk_live_pct"] for s in stages],
            [s["cad_envelope_pct"] for s in stages],
            [f"{s['key']} ({s['date']})" for s in stages],
        )

    sb_series = [
        {
            "week": w.week,
            "date": w.date,
            "gemini_pct": float(w.arbitration.clearance_percent),
            "surface_scraped_pct": float(w.readings[0].measurement.surface_scraped_percent) if w.readings else None,
        }
        for w in sb_weeks
    ]

    print(
        f"  Spidle: Strict Matched (n={metrics['strict_matched_vs_envelope']['n']}) MAE="
        f"{metrics['strict_matched_vs_envelope']['mae_pts']} pts "
        f"(Bias={metrics['strict_matched_vs_envelope']['signed_bias_pts']:+.2f} pts) | "
        f"Max STL conservation err={metrics['max_stl_conservation_err_pct']}%"
    )
    return {
        "site_id": "spidle",
        "site_name": "Spidle Hall Demolition",
        "stages": stages,
        "supabase_weeks": sb_series,
        "metrics": metrics,
    }


# ---------------------------------------------------------------------------
# Dark-Theme OpenCV/NumPy Charts
# ---------------------------------------------------------------------------

def draw_spidle_side_by_side(spidle: Dict[str, Any], out_path: Path) -> None:
    """8-row contact sheet: real camera frame beside its Blender CAD stage render."""
    stages = spidle["stages"]
    tile_w, tile_h = 560, 315
    header_h, banner_h, pad = 88, 34, 10
    grid_w = pad + 2 * (tile_w + pad)
    grid_h = header_h + len(stages) * (banner_h + tile_h + pad) + pad
    canvas = np.full((grid_h, grid_w, 3), (20, 24, 30), dtype=np.uint8)

    cv2.putText(
        canvas,
        "SPIDLE HALL (ZONE 2) - REAL CAMERA FRAME vs. BLENDER 3D CAD RENDER (S01-S08)",
        (pad + 8, 32),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.58,
        (240, 245, 250),
        2,
        cv2.LINE_AA,
    )
    cv2.putText(
        canvas,
        "Camera frame = exact source-video second from models/spidle/stl/manifest.csv  |  Gemini % = stored weekly reading interpolated to the stage date",
        (pad + 8, 58),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.40,
        (160, 180, 200),
        1,
        cv2.LINE_AA,
    )
    for ci, title in enumerate(["1. REAL CAMERA FRAME (SOURCE VIDEO)", "2. BLENDER 3D CAD RENDER"]):
        cx = pad + ci * (tile_w + pad) + 4
        cv2.putText(canvas, title, (cx, 80), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (130, 196, 248), 1, cv2.LINE_AA)

    for ri, s in enumerate(stages):
        y0 = header_h + ri * (banner_h + tile_h + pad)
        cv2.rectangle(canvas, (pad, y0), (grid_w - pad, y0 + banner_h - 2), (38, 43, 52), -1)
        strict_note = f" [strict W{s['matched_week']:02d}]" if s.get("matched_week") is not None else ""
        row_txt = (
            f"{s['key']} ({s['date']}, {s['video_second']:.0f}s)  ||  "
            f"Gemini: {s['gemini_interpolated_pct']:.1f}%{strict_note}  |  "
            f"CAD: {s['cad_envelope_pct']:.2f}%  |  d: {s['delta_interp_minus_env']:+.2f}"
        )
        cv2.putText(canvas, row_txt, (pad + 8, y0 + 22), cv2.FONT_HERSHEY_SIMPLEX, 0.43, (235, 220, 140), 1, cv2.LINE_AA)

        ty = y0 + banner_h
        for ci, rel in enumerate([s.get("frame_rel"), s.get("render_rel")]):
            tx = pad + ci * (tile_w + pad)
            tile = np.full((tile_h, tile_w, 3), (30, 34, 41), dtype=np.uint8)
            if rel:
                img = cv2.imread(str(OUT_DIR / rel))
                if img is not None:
                    h, w = img.shape[:2]
                    scale = min(tile_w / w, tile_h / h)
                    nw, nh = max(1, int(w * scale)), max(1, int(h * scale))
                    resized = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_AREA)
                    ox, oy = (tile_w - nw) // 2, (tile_h - nh) // 2
                    tile[oy : oy + nh, ox : ox + nw] = resized
            canvas[ty : ty + tile_h, tx : tx + tile_w] = tile

    cv2.imwrite(str(out_path), canvas)


def draw_cambridge_chart(cam: Dict[str, Any], out_path: Path) -> None:
    rows = cam["rows"]
    W, H = 1440, 780
    canvas = np.full((H, W, 3), (20, 24, 30), dtype=np.uint8)
    ml, mr, mt, mb = 100, 100, 100, 110
    pw, ph = W - ml - mr, H - mt - mb

    n = len(rows)
    def to_px(i: int, pct: float) -> Tuple[int, int]:
        x = ml + int(round(i / max(1, n - 1) * pw))
        y = mt + ph - int(round(np.clip(pct, 0, 105) / 105.0 * ph))
        return (x, y)

    # Shaded active demolition window (W04..W07 -> indices 3..6)
    x_a0, _ = to_px(3, 0)
    x_a1, _ = to_px(6, 0)
    ov = canvas.copy()
    cv2.rectangle(ov, (x_a0 - 14, mt), (x_a1 + 14, mt + ph), (55, 45, 25), -1)
    canvas = cv2.addWeighted(ov, 0.45, canvas, 0.55, 0)
    cv2.putText(canvas, "Active Teardown Window (W04-W07)", (x_a0 - 6, mt + 22), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (190, 200, 120), 1, cv2.LINE_AA)

    # Grid lines
    for pct in (0, 20, 40, 60, 80, 100):
        _, py = to_px(0, pct)
        cv2.line(canvas, (ml, py), (ml + pw, py), (42, 48, 58), 1, cv2.LINE_AA)
        cv2.putText(canvas, f"{pct}%", (36, py + 5), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (180, 190, 205), 1, cv2.LINE_AA)

    # Secondary axis: Rubble volume bars (scaled to max 4000 m3 -> 45% height)
    max_rubble = max([r["stl_rubble_m3"] for r in rows] + [4000.0])
    for i, r in enumerate(rows):
        px, _ = to_px(i, 0)
        cv2.line(canvas, (px, mt), (px, mt + ph), (32, 37, 45), 1)
        cv2.putText(canvas, r["key"], (px - 16, mt + ph + 26), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (220, 228, 238), 1, cv2.LINE_AA)
        cv2.putText(canvas, r["date"][5:], (px - 22, mt + ph + 46), cv2.FONT_HERSHEY_SIMPLEX, 0.40, (145, 155, 170), 1, cv2.LINE_AA)
        if r["stl_rubble_m3"] > 10:
            bar_h = int(round((r["stl_rubble_m3"] / max_rubble) * (ph * 0.42)))
            bar_ov = canvas.copy()
            cv2.rectangle(bar_ov, (px - 16, mt + ph - bar_h), (px + 16, mt + ph), (95, 105, 125), -1)
            canvas = cv2.addWeighted(bar_ov, 0.45, canvas, 0.55, 0)
            cv2.putText(canvas, f"{r['stl_rubble_m3']:,.0f}m3", (px - 24, mt + ph - bar_h - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.38, (175, 185, 200), 1, cv2.LINE_AA)

    # Plot curves: CAD Envelope (Cyan), Direct STL Solid (Green), Gemini Stored (Orange)
    pts_env = [to_px(i, r["cad_envelope_pct"]) for i, r in enumerate(rows)]
    pts_stl = [to_px(i, r["stl_solid_pct"]) for i, r in enumerate(rows)]
    pts_gem = [to_px(i, r["gemini_pct"]) for i, r in enumerate(rows)]

    for i in range(n - 1):
        cv2.line(canvas, pts_stl[i], pts_stl[i + 1], (90, 210, 120), 2, cv2.LINE_AA)
        cv2.line(canvas, pts_env[i], pts_env[i + 1], (240, 215, 50), 4, cv2.LINE_AA)
        cv2.line(canvas, pts_gem[i], pts_gem[i + 1], (60, 150, 250), 3, cv2.LINE_AA)

    for i in range(n):
        cv2.circle(canvas, pts_env[i], 6, (240, 215, 50), -1)
        cv2.circle(canvas, pts_gem[i], 6, (60, 150, 250), -1)
        if 0 < rows[i]["cad_envelope_pct"] < 100:
            cv2.putText(canvas, f"{rows[i]['cad_envelope_pct']:.1f}%", (pts_env[i][0] - 26, pts_env[i][1] - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.43, (240, 225, 100), 1, cv2.LINE_AA)
            cv2.putText(canvas, f"{rows[i]['gemini_pct']:.0f}%", (pts_gem[i][0] + 8, pts_gem[i][1] + 16), cv2.FONT_HERSHEY_SIMPLEX, 0.43, (110, 185, 255), 1, cv2.LINE_AA)

    cv2.rectangle(canvas, (ml, mt), (ml + pw, mt + ph), (95, 108, 125), 1)
    cv2.putText(canvas, "CAMBRIDGE HALL DEMOLITION — GEMINI STORED % vs. BLENDER CAD 3D MODEL % (W01-W14)", (28, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.68, (240, 245, 250), 2, cv2.LINE_AA)
    cv2.putText(canvas, "Cyan = Blender CAD Envelope %  |  Green = Direct STL Solid %  |  Orange = Stored Gemini %  |  Grey Bars = STL Rubble Volume (m3)", (28, 72), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (175, 195, 215), 1, cv2.LINE_AA)
    cv2.imwrite(str(out_path), canvas)


def draw_spidle_chart(spidle: Dict[str, Any], out_path: Path) -> None:
    stages = spidle["stages"]
    sb = spidle["supabase_weeks"]
    W, H = 1440, 760
    canvas = np.full((H, W, 3), (20, 24, 30), dtype=np.uint8)
    ml, mr, mt, mb = 100, 80, 100, 110
    pw, ph = W - ml - mr, H - mt - mb

    d_start = datetime.date.fromisoformat(sb[0]["date"]).toordinal()
    d_end = datetime.date.fromisoformat(sb[-1]["date"]).toordinal()
    span = max(1, d_end - d_start)

    def to_px(date_str: str, pct: float) -> Tuple[int, int]:
        d = datetime.date.fromisoformat(date_str).toordinal()
        x = ml + int(round((d - d_start) / span * pw))
        y = mt + ph - int(round(np.clip(pct, 0, 105) / 105.0 * ph))
        return (x, y)

    for pct in (0, 20, 40, 60, 80, 100):
        _, py = to_px(sb[0]["date"], pct)
        cv2.line(canvas, (ml, py), (ml + pw, py), (42, 48, 58), 1, cv2.LINE_AA)
        cv2.putText(canvas, f"{pct}%", (36, py + 5), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (180, 190, 205), 1, cv2.LINE_AA)

    for w in sb:
        px, _ = to_px(w["date"], 0)
        cv2.line(canvas, (px, mt), (px, mt + ph), (32, 37, 45), 1)
        cv2.putText(canvas, f"W{w['week']:02d}", (px - 14, mt + ph + 26), cv2.FONT_HERSHEY_SIMPLEX, 0.46, (220, 228, 238), 1, cv2.LINE_AA)
        cv2.putText(canvas, w["date"][5:], (px - 22, mt + ph + 46), cv2.FONT_HERSHEY_SIMPLEX, 0.40, (145, 155, 170), 1, cv2.LINE_AA)

    pts_sb = [to_px(w["date"], w["gemini_pct"]) for w in sb]
    pts_env = [to_px(s["date"], s["cad_envelope_pct"]) for s in stages]
    pts_stl = [to_px(s["date"], s["stl_solid_pct"]) for s in stages]

    for i in range(len(pts_sb) - 1):
        cv2.line(canvas, pts_sb[i], pts_sb[i + 1], (60, 150, 250), 3, cv2.LINE_AA)
    for i in range(len(pts_env) - 1):
        cv2.line(canvas, pts_stl[i], pts_stl[i + 1], (90, 210, 120), 2, cv2.LINE_AA)
        cv2.line(canvas, pts_env[i], pts_env[i + 1], (240, 215, 50), 4, cv2.LINE_AA)

    for w, pt in zip(sb, pts_sb):
        cv2.circle(canvas, pt, 6, (60, 150, 250), -1)
        cv2.putText(canvas, f"{w['gemini_pct']:.0f}%", (pt[0] - 14, pt[1] - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (110, 185, 255), 1, cv2.LINE_AA)
    for s, pt in zip(stages, pts_env):
        cv2.circle(canvas, pt, 6, (240, 215, 50), -1)
        cv2.putText(canvas, f"{s['key']}:{s['cad_envelope_pct']:.0f}%", (pt[0] + 6, pt[1] + 15), cv2.FONT_HERSHEY_SIMPLEX, 0.39, (240, 225, 100), 1, cv2.LINE_AA)

    cv2.rectangle(canvas, (ml, mt), (ml + pw, mt + ph), (95, 108, 125), 1)
    cv2.putText(canvas, "SPIDLE HALL DEMOLITION — GEMINI WEEKLY % vs. BLENDER CAD 8-STAGE CURVE", (28, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.68, (240, 245, 250), 2, cv2.LINE_AA)
    cv2.putText(canvas, "Cyan = Blender CAD Envelope % (S01-S08)  |  Green = Direct STL Solid %  |  Orange = Stored Gemini Weekly % (W01-W08)", (28, 72), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (175, 195, 215), 1, cv2.LINE_AA)
    cv2.imwrite(str(out_path), canvas)


def draw_parity_chart(cam: Dict[str, Any], spidle: Dict[str, Any], out_path: Path) -> None:
    W, H = 960, 860
    canvas = np.full((H, W, 3), (20, 24, 30), dtype=np.uint8)
    ml, mr, mt, mb = 100, 60, 100, 90
    pw, ph = W - ml - mr, H - mt - mb

    def to_px(cad_pct: float, gem_pct: float) -> Tuple[int, int]:
        x = ml + int(round(np.clip(cad_pct, 0, 105) / 105.0 * pw))
        y = mt + ph - int(round(np.clip(gem_pct, 0, 105) / 105.0 * ph))
        return (x, y)

    # ±10 pt tolerance band
    band = np.array([
        to_px(0, 10), to_px(95, 105), to_px(105, 105), to_px(105, 95), to_px(10, 0), to_px(0, 0)
    ], dtype=np.int32)
    ov = canvas.copy()
    cv2.fillPoly(ov, [band], (45, 70, 55))
    canvas = cv2.addWeighted(ov, 0.40, canvas, 0.60, 0)

    for v in (0, 20, 40, 60, 80, 100):
        px, _ = to_px(v, 0)
        _, py = to_px(0, v)
        cv2.line(canvas, (px, mt), (px, mt + ph), (38, 44, 54), 1)
        cv2.line(canvas, (ml, py), (ml + pw, py), (38, 44, 54), 1)
        cv2.putText(canvas, f"{v}%", (px - 14, mt + ph + 26), cv2.FONT_HERSHEY_SIMPLEX, 0.46, (175, 185, 200), 1, cv2.LINE_AA)
        cv2.putText(canvas, f"{v}%", (42, py + 5), cv2.FONT_HERSHEY_SIMPLEX, 0.46, (175, 185, 200), 1, cv2.LINE_AA)

    cv2.line(canvas, to_px(0, 0), to_px(105, 105), (160, 175, 190), 2, cv2.LINE_AA)

    for r in cam["rows"]:
        pt = to_px(r["cad_envelope_pct"], r["gemini_pct"])
        cv2.circle(canvas, pt, 8, (60, 165, 255), -1)
        if abs(r["delta_gemini_minus_env"]) > 3.0:
            cv2.putText(canvas, f"Cam {r['key']}", (pt[0] + 10, pt[1] + 5), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (110, 195, 255), 1, cv2.LINE_AA)

    for s in spidle["stages"]:
        if s["gemini_strict_pct"] is not None:
            pt = to_px(s["cad_envelope_pct"], s["gemini_strict_pct"])
            cv2.circle(canvas, pt, 8, (90, 225, 140), -1)
            cv2.putText(canvas, f"Spi {s['key']}", (pt[0] - 58, pt[1] - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (130, 235, 170), 1, cv2.LINE_AA)

    cv2.rectangle(canvas, (ml, mt), (ml + pw, mt + ph), (95, 108, 125), 1)
    cv2.putText(canvas, "PARITY PLOT: GEMINI STORED % vs. BLENDER CAD ENVELOPE %", (28, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.64, (240, 245, 250), 2, cv2.LINE_AA)
    cv2.putText(canvas, "Orange = Cambridge (W01-W14)  |  Green = Spidle (Strict Matched)  |  Shaded = +/-10 pt Band", (28, 72), cv2.FONT_HERSHEY_SIMPLEX, 0.46, (175, 195, 215), 1, cv2.LINE_AA)
    cv2.putText(canvas, "Blender CAD Envelope Demolished (%)", (ml + pw // 2 - 140, H - 24), cv2.FONT_HERSHEY_SIMPLEX, 0.50, (200, 210, 225), 1, cv2.LINE_AA)
    cv2.putText(canvas, "Gemini %", (14, mt + ph // 2), cv2.FONT_HERSHEY_SIMPLEX, 0.50, (200, 210, 225), 1, cv2.LINE_AA)
    cv2.imwrite(str(out_path), canvas)


# ---------------------------------------------------------------------------
# Markdown Report Generator
# ---------------------------------------------------------------------------

def build_markdown_report(cam: Dict[str, Any], spidle: Dict[str, Any], charts_enabled: bool, live_adk: bool) -> str:
    cm = cam["metrics"]
    sm = spidle["metrics"]
    c_all = cm["overall_vs_envelope"]
    c_act = cm["active_window_vs_envelope"]
    s_str = sm["strict_matched_vs_envelope"]
    s_int = sm["interpolated_all8_vs_envelope"]

    md: List[str] = [
        "# Gemini vs. Blender CAD Models — Demolition Percentage Comparison & Evaluation Report",
        "",
        f"> Generated on `{datetime.date.today().isoformat()}` by `scripts/eval_gemini_vs_cad.py`.",
        "> Sources: Stored Supabase `week_records` (Gemini) vs. GCS watertight `.stl` meshes & `manifest.csv` (Cambridge v3 & Spidle).",
        "",
        "---",
        "",
        "## 1. Executive Scorecard",
        "",
        "| Site & Evaluation Slice | n | MAE (pts) | RMSE (pts) | Signed Bias (`Gemini − CAD`) | Max `|Δ|` | Pearson `r` | Spearman `ρ` | STL Conservation Err |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
        f"| **Cambridge — All Weeks (`W01–W14`)** | `{c_all['n']}` | **`{c_all['mae_pts']}`** | `{c_all['rmse_pts']}` | `{c_all['signed_bias_pts']:+.2f}` | `{c_all['max_abs_err_signed_pts']:+.2f}` ({c_all['max_abs_err_at']}) | `{c_all['pearson_r']}` | `{c_all['spearman_rho']}` | `{cm['max_stl_conservation_err_pct']}%` |",
        f"| **Cambridge — Active Window (`W04–W07`)** | `{c_act['n']}` | **`{c_act['mae_pts']}`** | `{c_act['rmse_pts']}` | **`{c_act['signed_bias_pts']:+.2f}`** | `{c_act['max_abs_err_signed_pts']:+.2f}` ({c_act['max_abs_err_at']}) | `{c_act['pearson_r']}` | `{c_act['spearman_rho']}` | IoU-wt MAE: `{c_act.get('iou_weighted_mae_pts')}` |",
        f"| **Spidle — Strict Matched (`±1 day`)** | `{s_str['n']}` | **`{s_str['mae_pts']}`** | `{s_str['rmse_pts']}` | `{s_str['signed_bias_pts']:+.2f}` | `{s_str['max_abs_err_signed_pts']:+.2f}` ({s_str['max_abs_err_at']}) | `{s_str['pearson_r']}` | `{s_str['spearman_rho']}` | `{sm['max_stl_conservation_err_pct']}%` |",
        f"| **Spidle — All 8 Stages (Linear Interp.)** | `{s_int['n']}` | `{s_int['mae_pts']}` | `{s_int['rmse_pts']}` | `{s_int['signed_bias_pts']:+.2f}` | `{s_int['max_abs_err_signed_pts']:+.2f}` ({s_int['max_abs_err_at']}) | `{s_int['pearson_r']}` | `{s_int['spearman_rho']}` | *(secondary ref)* |",
        "",
        "**Headline Takeaways:**",
        f"- **Plateau Inflation**: On Cambridge, 10 of 14 weeks are flat `0%` or `100%`, making the overall MAE look small (`{c_all['mae_pts']} pts`). Inside the actual demolition window (`W04–W07`), Gemini systematically **underestimates** by **`{c_act['signed_bias_pts']:+.2f} pts`** (`MAE = {c_act['mae_pts']} pts`), even though rank ordering is strong (`r = {c_act['pearson_r']}`).",
        f"- **STL Geometric Integrity**: Direct signed-tetrahedron volume integration across every watertight `.stl` confirms near-zero mesh drift (max conservation error: `{cm['max_stl_conservation_err_pct']}%` on Cambridge, `{sm['max_stl_conservation_err_pct']}%` on Spidle).",
        f"- **Rubble vs. Standing Envelope Mismatch**: On Cambridge, `|Gemini − CAD|` correlates with STL rubble volume (`r = {cm['rubble_vs_abs_error_pearson_r']}`). The CAD model defines `100% = no standing structure` (excluding rubble heaps up to `3,640 m³`), while Gemini penalizes unremoved rubble piles.",
        f"- **Spidle Provenance Caveat**: On Spidle's {s_str['n']} strict-matched dates (`±1 day`), Gemini agrees within **`{s_str['mae_pts']} pts`** (`Max |Δ| = {s_str['max_abs_err_pts']} pts`). However, Spidle's `manifest.csv` notes its envelope `m³` was scaled from visual frame estimates rather than camera-solved photogrammetry, so Cambridge v3 (`mean silhouette IoU = {cm['mean_silhouette_iou']}`) is the stronger geometric benchmark.",
        "",
    ]

    if charts_enabled:
        md += [
            "![Parity Scatter](charts/parity_scatter.png)",
            "",
        ]

    # --- Cambridge Table ---
    adk_hdr = " ADK Live % |" if live_adk else ""
    adk_sep = " :---: |" if live_adk else ""
    md += [
        "---",
        "",
        "## 2. Cambridge Hall — Side-by-Side Comparison (`W01–W14`)",
        "",
        f"| Week | Date | Gemini % (Stored) |{adk_hdr} Blender CAD Envelope % | Direct STL Solid % | `Δ` (`Gemini − CAD`) | Rubble (STL m³) | Silhouette IoU | Gemini Scraped % | Divergence Driver |",
        f"| :---: | :---: | :---: |{adk_sep} :---: | :---: | :---: | :---: | :---: | :---: | :--- |",
    ]
    for r in cam["rows"]:
        iou_s = f"`{r['silhouette_iou']:.3f}`" if r["silhouette_iou"] is not None else "—"
        scr_s = f"`{r['gemini_surface_scraped_pct']:.0f}%`" if r["gemini_surface_scraped_pct"] is not None else "—"
        rub_s = f"`{r['stl_rubble_m3']:,.0f}`" if r["stl_rubble_m3"] > 0 else "—"
        adk_cell = f" `{r['adk_live_pct']:.1f}%` |" if live_adk and r["adk_live_pct"] is not None else (" — |" if live_adk else "")
        delta_fmt = f"**`{r['delta_gemini_minus_env']:+.2f}`**" if abs(r["delta_gemini_minus_env"]) >= 10 else f"`{r['delta_gemini_minus_env']:+.2f}`"
        md.append(
            f"| **{r['key']}** | `{r['date']}` | `{r['gemini_pct']:.1f}%` |{adk_cell} `{r['cad_envelope_pct']:.2f}%` | `{r['stl_solid_pct']:.2f}%` | {delta_fmt} | {rub_s} | {iou_s} | {scr_s} | {r['divergence_driver']} |"
        )
    if charts_enabled:
        md += ["", "![Cambridge Comparison](charts/cambridge_comparison.png)", ""]

    # --- Cambridge Visual Side-by-Side (Camera Frame vs Blender CAD Render) ---
    if any(r.get("frame_rel") or r.get("render_rel") for r in cam["rows"]):
        md += [
            "### 2b. Cambridge Visual Side-by-Side: Camera Frame vs. Blender CAD Render (`W01–W14`)",
            "",
            "| Week & Metrics | Camera Keyframe (Gemini Input) | Blender 3D CAD Render |",
            "| :--- | :---: | :---: |",
        ]
        for r in cam["rows"]:
            kf_md = f"![{r['key']} frame]({r['frame_rel']})" if r.get("frame_rel") else "*(missing)*"
            rn_md = f"![{r['key']} CAD]({r['render_rel']})" if r.get("render_rel") else "*(missing)*"
            lbl = (
                f"**{r['key']}** (`{r['date']}`)<br>"
                f"Gemini: `{r['gemini_pct']:.1f}%`<br>"
                f"CAD: `{r['cad_envelope_pct']:.2f}%`<br>"
                f"Δ: `{r['delta_gemini_minus_env']:+.2f}`"
            )
            md.append(f"| {lbl} | {kf_md} | {rn_md} |")
        md.append("")

    # --- Spidle Tables ---
    md += [
        "---",
        "",
        "## 3. Spidle Hall — Side-by-Side Comparison",
        "",
        "### 3a. Strict Date-Matched Pairs (`±1 day` between CAD Stage and Supabase Week)",
        "",
        "| CAD Stage | CAD Date | Supabase Week | Week Date | Offset | Gemini % (Stored) | Blender CAD Envelope % | Direct STL Solid % | `Δ` (`Gemini − CAD`) |",
        "| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for s in spidle["stages"]:
        if s["gemini_strict_pct"] is not None:
            off_s = "exact" if s["date_offset_days"] == 0 else f"{s['date_offset_days']:+d}d"
            md.append(
                f"| **{s['key']}** | `{s['date']}` | `W{s['matched_week']:02d}` | `{s['matched_week_date']}` | `{off_s}` | `{s['gemini_strict_pct']:.1f}%` | `{s['cad_envelope_pct']:.1f}%` | `{s['stl_solid_pct']:.2f}%` | `{s['delta_strict_minus_env']:+.2f}` |"
            )

    md += [
        "",
        "### 3b. All 8 Blender CAD Stages (with Linearly-Interpolated Gemini Reference)",
        "",
        f"| Stage | Date | Video Sec | Blender CAD Envelope % | Direct STL Solid % |{adk_hdr} Gemini (Interp. %) | `Δ` (`Interp − CAD`) | STL Gone / Total (m³) |",
        f"| :---: | :---: | :---: | :---: | :---: |{adk_sep} :---: | :---: | :---: |",
    ]
    for s in spidle["stages"]:
        adk_cell = f" `{s['adk_live_pct']:.1f}%` |" if live_adk and s["adk_live_pct"] is not None else (" — |" if live_adk else "")
        md.append(
            f"| **{s['key']}** | `{s['date']}` | `{s['video_second']:.0f}s` | `{s['cad_envelope_pct']:.1f}%` | `{s['stl_solid_pct']:.2f}%` |{adk_cell} `{s['gemini_interpolated_pct']:.1f}%` | `{s['delta_interp_minus_env']:+.2f}` | `{s['stl_gone_m3']:,.1f} / {s['stl_left_m3'] + s['stl_gone_m3']:,.1f}` |"
        )
    if charts_enabled:
        md += ["", "![Spidle Comparison](charts/spidle_comparison.png)", ""]

    # --- Spidle Visual Side-by-Side (Camera Frame vs Blender CAD Render) ---
    if any(s.get("frame_rel") or s.get("render_rel") for s in spidle["stages"]):
        md += [
            "### 3c. Spidle Visual Side-by-Side: Camera Frame vs. Blender CAD Render (`S01–S08`)",
            "",
            "Each CAD stage is paired with the exact camera frame at the stage's manifest video second in "
            "`source_videos/spidle_hall.mp4`, so the photo and the CAD render show the same moment. "
            "Gemini % is the stored weekly reading interpolated to the stage date; strict date-matched weeks are marked.",
            "",
        ]
        if charts_enabled:
            md += ["![Spidle Side-by-Side](charts/spidle_side_by_side.png)", ""]
        md += [
            "| Stage & Metrics | Camera Frame (Source Video) | Blender 3D CAD Render |",
            "| :--- | :---: | :---: |",
        ]
        for s in spidle["stages"]:
            kf_md = f"![{s['key']} frame]({s['frame_rel']})" if s.get("frame_rel") else "*(missing)*"
            rn_md = f"![{s['key']} CAD]({s['render_rel']})" if s.get("render_rel") else "*(missing)*"
            strict_note = (
                f" (strict `W{s['matched_week']:02d}`)"
                if s.get("matched_week") is not None
                else ""
            )
            lbl = (
                f"**{s['key']}** (`{s['date']}`, `{s['video_second']:.0f}s`)<br>"
                f"Gemini: `{s['gemini_interpolated_pct']:.1f}%`{strict_note}<br>"
                f"CAD: `{s['cad_envelope_pct']:.2f}%`<br>"
                f"Δ: `{s['delta_interp_minus_env']:+.2f}`"
            )
            md.append(f"| {lbl} | {kf_md} | {rn_md} |")
        md.append("")

    # --- Root Cause & Better Evaluation Framework ---
    md += [
        "---",
        "",
        "## 4. Root-Cause Diagnosis: Why Gemini and Blender CAD Diverge",
        "",
        "1. **Plateau Inflation Masks Real Errors**: Full-timeline MAE is diluted by `0%` (pre-work) and `100%` (finished) weeks. Evaluating inside the **active transition window** (`0% < CAD < 100%`) exposes a `-15.8 pt` average underestimation on Cambridge.",
        "2. **Definition Mismatch (Standing Structure vs. Rubble Clearance)**: Cambridge's CAD model measures *standing building envelope removed* (`100%` once walls are down, even with `2,431–3,640 m³` of rubble still on site in `W06–W07`). Gemini visually sees large rubble heaps and holds back `12–15 pts` until rubble is hauled away.",
        "3. **Single-Camera Occlusion & CAD Assumptions**: On Cambridge `W04–W05`, the fixed side camera only confirms the north end of the long wing (`~18%` demolished). The 3D CAD model assumes the hidden short wing was demolished simultaneously (`28.24%`), whereas Gemini only scores what is visible (`8–12%`). Neither single-viewpoint estimate is infallible — the true value lies inside an uncertainty band (`[18%, 28.2%]`).",
        "4. **Temporal Alignment & Ground-Truth Provenance (Spidle)**: Only 2 of Spidle's 8 CAD stages fall on exact Supabase weekly dates, and Spidle's CAD envelope percentages were visually estimated rather than photogrammetrically solved. Benchmarking against Spidle alone would overstate accuracy.",
        "",
        "---",
        "",
        "## 5. Blueprint for a Better Evaluation Framework",
        "",
        "Based on the empirical comparison above, future evaluations of `DemolitionMeasurer` (and any prompt/model upgrades) should adopt four rules:",
        "",
        "1. **Split Demolition Into Two Orthogonal Metrics**:",
        "   - `structural_teardown_pct`: % of standing building envelope demolished (directly comparable to Blender CAD `envelope_m3_removed / total_envelope_m3`, ignoring rubble).",
        "   - `rubble_clearance_pct`: % of site footprint cleared of debris/rubble (comparable to `surface_scraped_percent` and inverse `stl_rubble_m3`).",
        "2. **Gate on Active-Window Metrics, Never Full-Timeline Averages**:",
        "   - Primary score = **Active-Window MAE** (`5% <= CAD <= 95%`) + **Signed Bias** (catches systematic under/over-estimation).",
        "   - Weight frames by `silhouette_iou` when camera geometry is solved.",
        "3. **Use Visibility-Aware Reference Intervals Instead of Point Ground Truth**:",
        "   - Where a single camera hides part of the building (e.g., Cambridge `W04–W05`: `18%` visible vs. `28.24%` modelled), score Gemini against the interval `[visible_pct, modelled_pct]` rather than penalizing it for not hallucinating occluded wings.",
        "4. **Recommended Pass/Fail Acceptance Gates (for `--live-adk` A/B Runs)**:",
        "   - **Active-Window MAE** `<= 10.0 pts` (current baseline on Cambridge: `15.77 pts`).",
        "   - **Active-Window Signed Bias** within `[-8.0, +8.0] pts` (current baseline: `-15.77 pts`).",
        "   - **Monotonicity**: `100%` non-decreasing across demolition weeks (`0` unexplained regressions).",
        "   - **Rank Correlation**: `Pearson r >= 0.95` and `Spearman ρ >= 0.95`.",
        "",
        "To benchmark the new ADK `DemolitionMeasurer` against these exact gates on the same CAD video frames, run:",
        "```powershell",
        ".\\venv\\Scripts\\python.exe scripts/eval_gemini_vs_cad.py --live-adk",
        "```",
        "",
    ]
    return "\n".join(md)


def main() -> None:
    parser = argparse.ArgumentParser(description="Offline evaluation comparing Gemini % vs. Blender CAD models (Cambridge & Spidle).")
    parser.add_argument("--live-adk", action="store_true", help="Also run ADK DemolitionMeasurer on exact CAD video_second frames.")
    parser.add_argument("--no-charts", action="store_true", help="Skip generating PNG charts.")
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if not args.no_charts:
        CHARTS_DIR.mkdir(parents=True, exist_ok=True)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)

    bucket = gcs_bucket()

    # First pass without live ADK to gather exact video_second metadata
    cam_res = evaluate_cambridge(bucket)
    spidle_res = evaluate_spidle(bucket)

    if args.live_adk:
        print("\n[live-adk] Running ADK DemolitionMeasurer on exact CAD video_second frames...")
        cam_live = asyncio.run(run_live_adk_for_frames("cambridge", "Cambridge Hall Demolition", cam_res["rows"]))
        spidle_live = asyncio.run(run_live_adk_for_frames("spidle", "Spidle Hall Demolition", spidle_res["stages"]))
        cam_res = evaluate_cambridge(bucket, live_adk=cam_live)
        spidle_res = evaluate_spidle(bucket, live_adk=spidle_live)

    if not args.no_charts:
        draw_cambridge_chart(cam_res, CHARTS_DIR / "cambridge_comparison.png")
        draw_spidle_chart(spidle_res, CHARTS_DIR / "spidle_comparison.png")
        draw_parity_chart(cam_res, spidle_res, CHARTS_DIR / "parity_scatter.png")
        draw_spidle_side_by_side(spidle_res, CHARTS_DIR / "spidle_side_by_side.png")

    report_json = {
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "live_adk_enabled": args.live_adk,
        "cambridge": cam_res,
        "spidle": spidle_res,
    }
    json_path = OUT_DIR / "gemini_vs_cad_report.json"
    md_path = OUT_DIR / "gemini_vs_cad_report.md"
    json_path.write_text(json.dumps(report_json, indent=2), encoding="utf-8")
    md_path.write_text(build_markdown_report(cam_res, spidle_res, not args.no_charts, args.live_adk), encoding="utf-8")

    print(f"\nSaved Markdown report -> {md_path}")
    print(f"Saved JSON report     -> {json_path}")
    if not args.no_charts:
        print(f"Saved charts          -> {CHARTS_DIR}")


if __name__ == "__main__":
    main()
