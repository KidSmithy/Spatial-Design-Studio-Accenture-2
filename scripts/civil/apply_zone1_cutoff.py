"""
Phase 2: Apply confirmed chronological cutoff date to Zone 1 (civil) dual-camera videos
(cam1 = video1.mp4, cam2 = video2.mp4), upload versioned groundwork videos to GCS
(leaving originals untouched), and synchronize Supabase (clock_states, week_records,
timeline_manifests, insight_narratives).

Usage:
    $env:PYTHONPATH="."; venv\\Scripts\\python -u scripts\\civil\\apply_zone1_cutoff.py --cutoff-date 2025-11-12
    $env:PYTHONPATH="."; venv\\Scripts\\python -u scripts\\civil\\apply_zone1_cutoff.py --cutoff-date 2025-11-12 --dry-run
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
from dotenv import load_dotenv
from google import genai
from google.genai import types

from backend.config import settings
from backend.models.schemas import ManifestCamera, TimelineManifest
from backend.services.cloud import gcs_bucket, supabase_client
from backend.services.video_clock import ClockState, Probe
from backend.services.week_store import make_week_store

READER_MODEL = "gemini-3.8-flash"
OUTPUT_DIR = Path("filtered_videos")
SCRATCH_VIDEOS_DIR = Path(tempfile.gettempdir()) / "spatial-design-studio-scratch" / "videos"

CAMERA_SPECS = [
    {
        "id": "cam1",
        "label": "Camera 1",
        "src_name": "video1.mp4",
        "dst_name": "video1_groundwork.mp4",
        "gcs_dst_key": "source_videos/video1_groundwork.mp4",
        "time_format": "%m/%d/%Y %H:%M:%S",
    },
    {
        "id": "cam2",
        "label": "Camera 2",
        "src_name": "video2.mp4",
        "dst_name": "video2_groundwork.mp4",
        "gcs_dst_key": "source_videos/video2_groundwork.mp4",
        "time_format": "%Y/%m/%d %H:%M:%S",
    },
]


def get_ffmpeg() -> str:
    found = shutil.which("ffmpeg")
    if found:
        return found
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def grab_frame_jpeg(cap: cv2.VideoCapture, frame_idx: int) -> bytes:
    cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
    ok, img = cap.read()
    if not ok or img is None:
        raise RuntimeError(f"Could not read frame {frame_idx}")
    ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
    if not ok:
        raise RuntimeError(f"Could not encode frame {frame_idx}")
    return buf.tobytes()


def read_burned_timestamp(client: genai.Client, jpeg_bytes: bytes, time_format: str) -> Tuple[dt.datetime, str]:
    """Read the burned-in timestamp from a frame and parse it with `time_format`."""
    prompt = (
        f"Read the exact burned-in date-time overlay printed on this camera frame. "
        f"Return JSON: {{\"raw_text\": \"<exact string matching format {time_format}>\"}}. "
        f"Do not invent or round."
    )
    last_err = None
    for attempt in range(4):
        try:
            resp = client.models.generate_content(
                model=READER_MODEL,
                contents=[
                    types.Part.from_bytes(data=jpeg_bytes, mime_type="image/jpeg"),
                    types.Part.from_text(text=prompt),
                ],
                config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.0),
            )
            data = json.loads(resp.text)
            raw = data["raw_text"].strip()
            parsed = dt.datetime.strptime(raw, time_format)
            return parsed, raw
        except Exception as exc:
            last_err = exc
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"Failed to read burned-in timestamp after 4 attempts: {last_err}")


def find_exact_cutoff_frame(
    client: genai.Client,
    src_path: Path,
    clock_state: ClockState,
    cutoff_date: dt.date,
    time_format: str,
) -> Tuple[int, dt.datetime, str, Optional[Tuple[int, dt.datetime, str]]]:
    """
    Binary-search for the exact highest frame index whose burned-in date <= cutoff_date.
    Returns (cutoff_frame, cutoff_dt, cutoff_raw_text, next_frame_info).
    """
    cap = cv2.VideoCapture(str(src_path))
    if not cap.isOpened():
        raise RuntimeError(f"Unable to open {src_path}")

    try:
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        probes = sorted([(p.frame, dt.datetime.fromisoformat(p.timestamp)) for p in clock_state.probes], key=lambda x: x[0])

        # Bracket using existing probes: lo has date <= cutoff_date, hi has date > cutoff_date
        lo_candidates = [p for p in probes if p[1].date() <= cutoff_date and p[0] < total_frames]
        hi_candidates = [p for p in probes if p[1].date() > cutoff_date and p[0] < total_frames]
        lo = lo_candidates[-1][0] if lo_candidates else 0
        hi = hi_candidates[0][0] if hi_candidates else (total_frames - 1)
        lo_desc = lo_candidates[-1][1].isoformat() if lo_candidates else "frame 0"
        hi_desc = hi_candidates[0][1].isoformat() if hi_candidates else f"EOF frame {hi}"
        print(f"  Initial bracket from probes: lo={lo} ({lo_desc}) .. hi={hi} ({hi_desc})")

        cache: Dict[int, Tuple[dt.datetime, str]] = {}

        def get_ts(fidx: int) -> Tuple[dt.datetime, str]:
            if fidx not in cache:
                jpg = grab_frame_jpeg(cap, fidx)
                cache[fidx] = read_burned_timestamp(client, jpg, time_format)
                time.sleep(0.4)
            return cache[fidx]

        # Binary search: maintain invariant date(lo) <= cutoff_date < date(hi)
        while hi - lo > 1:
            mid = (lo + hi) // 2
            mid_dt, mid_raw = get_ts(mid)
            print(f"    probe frame {mid}: {mid_dt.isoformat()} ({'KEEP' if mid_dt.date() <= cutoff_date else 'CUT'})")
            if mid_dt.date() <= cutoff_date:
                lo = mid
            else:
                hi = mid

        # Double-confirm cutoff frame (lo) with a second independent read
        cutoff_dt_1, cutoff_raw_1 = get_ts(lo)
        jpg_confirm = grab_frame_jpeg(cap, lo)
        cutoff_dt_2, _ = read_burned_timestamp(client, jpg_confirm, time_format)
        if cutoff_dt_1 != cutoff_dt_2:
            raise RuntimeError(f"Double-confirm mismatch on frame {lo}: {cutoff_dt_1} vs {cutoff_dt_2}")

        next_info = None
        if hi < total_frames:
            next_dt, next_raw = get_ts(hi)
            next_info = (hi, next_dt, next_raw)

        return lo, cutoff_dt_1, cutoff_raw_1, next_info
    finally:
        cap.release()


def trim_video_frame_accurate(src: Path, dst: Path, end_frame_exclusive: int) -> None:
    """
    Trim frames [0, end_frame_exclusive) frame-accurately into H.264 yuv420p +faststart.
    Frame index i in output matches frame index i in source 1-to-1.
    """
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(f".tmp_{dst.name}")
    cmd = [
        get_ffmpeg(), "-y", "-loglevel", "error",
        "-i", str(src),
        "-frames:v", str(end_frame_exclusive),
        "-an",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        str(tmp),
    ]
    print(f"  Running ffmpeg trim (frames 0..{end_frame_exclusive - 1}) -> {dst} ...")
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0 or not tmp.exists():
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"ffmpeg trim failed for {src}: {res.stderr[-500:]}")

    # Verify exact output frame count
    cap = cv2.VideoCapture(str(tmp))
    actual_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    cap.release()
    if actual_frames != end_frame_exclusive:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"Frame count mismatch: expected {end_frame_exclusive}, got {actual_frames}")

    if dst.exists():
        dst.unlink()
    tmp.replace(dst)
    print(f"  Trimmed {dst.name}: {actual_frames} frames, {dst.stat().st_size / 1e6:.1f} MB")


def upload_to_gcs(local_path: Path, gcs_key: str) -> None:
    print(f"  Uploading {local_path.name} ({local_path.stat().st_size / 1e6:.1f} MB) -> gs://{settings.GCS_BUCKET}/{gcs_key} ...")
    blob = gcs_bucket().blob(gcs_key)
    blob.upload_from_filename(str(local_path), content_type="video/mp4")
    blob.reload()
    print(f"  Uploaded gs://{settings.GCS_BUCKET}/{gcs_key} ({blob.size / 1e6:.1f} MB)")


def main() -> None:
    parser = argparse.ArgumentParser(description="Apply confirmed cutoff date to Zone 1 dual-camera videos & platform.")
    parser.add_argument("--cutoff-date", required=True, help="Last calendar date to keep (YYYY-MM-DD), e.g. 2025-11-12")
    parser.add_argument("--dry-run", action="store_true", help="Find exact cutoff frames without trimming or writing to cloud")
    args = parser.parse_args()

    cutoff_date = dt.date.fromisoformat(args.cutoff_date)
    load_dotenv()
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    sb = supabase_client()

    print(f"=== Applying Zone 1 Cutoff Date: {cutoff_date.isoformat()} (dry_run={args.dry_run}) ===")

    # Load existing clock states
    clock_rows = sb.table("clock_states").select("camera_id, state").in_("camera_id", ["cam1", "cam2"]).execute().data
    clocks_by_id: Dict[str, ClockState] = {
        row["camera_id"]: ClockState.model_validate(row["state"]) for row in clock_rows
    }

    cam_results: Dict[str, Dict] = {}
    for spec in CAMERA_SPECS:
        cid = spec["id"]
        src_path = SCRATCH_VIDEOS_DIR / spec["src_name"]
        if not src_path.exists():
            raise FileNotFoundError(f"Source video missing at {src_path}")

        print(f"\n[{cid}] Resolving exact last frame on {cutoff_date.isoformat()} in {src_path.name}...")
        cutoff_frame, cutoff_dt, cutoff_raw, next_info = find_exact_cutoff_frame(
            client, src_path, clocks_by_id[cid], cutoff_date, spec["time_format"]
        )
        new_frame_count = cutoff_frame + 1
        print(f"  CONFIRMED {cid} last keep frame: {cutoff_frame} -> {cutoff_dt.isoformat()} (raw: {cutoff_raw!r})")
        if next_info:
            print(f"  CONFIRMED {cid} first cut frame: {next_info[0]} -> {next_info[1].isoformat()} (raw: {next_info[2]!r})")

        dst_local = OUTPUT_DIR / spec["dst_name"]
        dst_scratch = SCRATCH_VIDEOS_DIR / spec["dst_name"]

        cam_results[cid] = {
            "spec": spec,
            "cutoff_frame": cutoff_frame,
            "new_frame_count": new_frame_count,
            "cutoff_dt": cutoff_dt,
            "cutoff_raw": cutoff_raw,
            "dst_local": dst_local,
            "dst_scratch": dst_scratch,
        }

        if not args.dry_run:
            trim_video_frame_accurate(src_path, dst_local, new_frame_count)
            dst_scratch.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dst_local, dst_scratch)
            print(f"  Copied trimmed video to scratch: {dst_scratch}")
            upload_to_gcs(dst_local, spec["gcs_dst_key"])

    if args.dry_run:
        print("\n[DRY RUN] Stopping before Supabase updates.")
        return

    # ---------------- Update Supabase clock_states ---------------- #
    print("\n[Supabase] Updating clock_states for cam1 and cam2...")
    now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
    for cid, res in cam_results.items():
        old_state = clocks_by_id[cid]
        new_count = res["new_frame_count"]
        cutoff_frame = res["cutoff_frame"]

        kept_probes = [p for p in old_state.probes if 0 <= p.frame < new_count and p.frame != cutoff_frame]
        kept_probes.append(
            Probe(
                frame=cutoff_frame,
                timestamp=res["cutoff_dt"].isoformat(),
                text=res["cutoff_raw"],
                verified=True,
            )
        )
        kept_probes.sort(key=lambda p: p.frame)
        kept_unreadable = [f for f in old_state.unreadable if 0 <= f < new_count]

        new_state = ClockState(
            camera_id=cid,
            video_path=str(res["dst_scratch"]),
            frame_count=new_count,
            fps=old_state.fps,
            time_format=old_state.time_format,
            probes=kept_probes,
            unreadable=kept_unreadable,
        )
        sb.table("clock_states").upsert({
            "camera_id": cid,
            "state": json.loads(new_state.model_dump_json()),
            "updated_at": now_iso,
        }).execute()
        print(f"  Updated clock_states[{cid}]: frame_count={new_count}, probes={len(kept_probes)}, last={res['cutoff_dt'].isoformat()}")

    # ---------------- Prune Supabase week_records & update timeline_manifests ---------------- #
    print("\n[Supabase] Pruning civil week_records and updating timeline_manifests...")
    store = make_week_store("civil")
    old_manifest = store.load_manifest()
    if old_manifest is None:
        raise RuntimeError("No civil manifest found in Supabase")

    all_weeks = store.list_weeks()
    kept_weeks = [w for w in all_weeks if dt.date.fromisoformat(w.date) <= cutoff_date]
    if not kept_weeks:
        raise RuntimeError(f"No weeks found on or before {cutoff_date}")

    keep_nums = [w.week for w in kept_weeks]
    store.delete_weeks_except(keep_nums)
    print(f"  Kept {len(keep_nums)} weeks ({kept_weeks[0].date} .. {kept_weeks[-1].date}); deleted {len(all_weeks) - len(keep_nums)} post-cutoff weeks.")

    new_cameras = []
    for old_cam in old_manifest.cameras:
        res = cam_results[old_cam.id]
        new_cameras.append(
            ManifestCamera(
                id=old_cam.id,
                label=old_cam.label,
                first_timestamp=old_cam.first_timestamp,
                last_timestamp=res["cutoff_dt"].isoformat(),
            )
        )

    new_end_date = max(res["cutoff_dt"].date() for res in cam_results.values()).isoformat()
    start_d = dt.date.fromisoformat(old_manifest.start_date)
    end_d = dt.date.fromisoformat(new_end_date)
    expected_total_weeks = ((end_d - start_d).days // old_manifest.interval_days) + 1
    new_manifest = TimelineManifest(
        start_date=old_manifest.start_date,
        end_date=new_end_date,
        interval_days=old_manifest.interval_days,
        total_weeks=expected_total_weeks,
        cameras=new_cameras,
    )
    store.save_manifest(new_manifest)
    print(f"  Updated timeline_manifests[civil]: {new_manifest.start_date} .. {new_manifest.end_date}, total_weeks={new_manifest.total_weeks}")

    # ---------------- Clear stale post-cutoff insight_narratives ---------------- #
    print("\n[Supabase] Clearing stale insight_narratives referencing post-cutoff civil dates...")
    narr_rows = sb.table("insight_narratives").select("cache_key").execute().data
    deleted_narr = 0
    for row in narr_rows:
        ck = str(row.get("cache_key", ""))
        # Clear any civil/default narrative that may reference post-cutoff weeks
        if "spidle" not in ck and "cambridge" not in ck and "huntington" not in ck:
            sb.table("insight_narratives").delete().eq("cache_key", ck).execute()
            deleted_narr += 1
    print(f"  Cleared {deleted_narr} cached civil insight_narratives rows.")

    summary = {
        "cutoff_date": cutoff_date.isoformat(),
        "total_weeks_retained": len(kept_weeks),
        "retained_week_range": f"{kept_weeks[0].date} .. {kept_weeks[-1].date}",
        "cameras": {
            cid: {
                "file": str(res["dst_local"]),
                "gcs_key": res["spec"]["gcs_dst_key"],
                "frame_count": res["new_frame_count"],
                "last_timestamp": res["cutoff_dt"].isoformat(),
            }
            for cid, res in cam_results.items()
        },
    }
    Path("scratch/zone1_analysis/phase2_applied.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("\n=== PHASE 2 COMPLETE ===")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
