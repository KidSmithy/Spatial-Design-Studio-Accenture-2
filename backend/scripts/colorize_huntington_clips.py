"""
Applies the Multi-Color Pixel Classification Engine (HSV + RGB-diff + morphology)
frame-by-frame to all 11 Huntington Apartments (Zone 4) 2.5s milestone clips,
re-encodes to browser-ready H.264 MP4, and uploads to GCS alongside the raw clips.
"""
import datetime
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from backend.config import settings
from backend.services.cloud import gcs_bucket
from backend.services.zone_service import ZoneService


COLORS = {
    "sand": (0, 215, 255),       # Vibrant Golden Yellow
    "clay": (0, 140, 255),       # Rich Terracotta Orange
    "dark_earth": (42, 42, 165), # Dark Brown Earth
    "concrete": (0, 220, 0),     # Vibrant Green (Slab)
    "machinery": (0, 0, 255),    # Red (Machines)
}


def get_ffmpeg() -> str:
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        pass
    raise RuntimeError("ffmpeg executable not found in PATH or imageio-ffmpeg")


def classify_frame(frame: np.ndarray, site_mask_bool: np.ndarray) -> dict:
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    _, S, V = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]

    b, g, r = frame[:, :, 0].astype(int), frame[:, :, 1].astype(int), frame[:, :, 2].astype(int)
    max_rgb_diff = np.maximum(np.abs(r - g), np.maximum(np.abs(g - b), np.abs(r - b)))

    machinery = (S > 175) & site_mask_bool
    concrete = (
        ((S < 40) & (V > 85) & (max_rgb_diff < 22)) |
        ((S < 50) & (V > 60) & (V <= 85) & (max_rgb_diff < 16))
    ) & site_mask_bool & (~machinery)
    sand = (S >= 35) & (V >= 145) & site_mask_bool & (~machinery) & (~concrete)
    clay = (S >= 75) & (V >= 75) & (V < 145) & site_mask_bool & (~machinery) & (~concrete) & (~sand)

    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    concrete = cv2.morphologyEx(concrete.astype(np.uint8), cv2.MORPH_CLOSE, kernel).astype(bool)
    clay = cv2.morphologyEx(clay.astype(np.uint8), cv2.MORPH_CLOSE, kernel).astype(bool)
    sand = cv2.morphologyEx(sand.astype(np.uint8), cv2.MORPH_CLOSE, kernel).astype(bool)

    clay = clay & (~concrete)
    sand = sand & (~concrete) & (~clay)
    dark_earth = site_mask_bool & (~machinery) & (~concrete) & (~sand) & (~clay)

    return {
        "sand": sand,
        "clay": clay,
        "dark_earth": dark_earth,
        "concrete": concrete,
        "machinery": machinery,
    }


def colorize_clip(
    ffmpeg_exe: str,
    src_video: Path,
    out_web_mp4: Path,
    center_sec: float,
    duration: float = 2.5,
) -> None:
    start_sec = max(0.0, center_sec - duration / 2.0)
    raw_slice = out_web_mp4.with_name(out_web_mp4.stem + "_rawslice.mp4")

    # 1. Slice 2.5s at max 1280px wide first for fast, accurate frame extraction
    slice_cmd = [
        ffmpeg_exe, "-y", "-ss", str(start_sec), "-i", str(src_video),
        "-t", str(duration), "-vf", "scale=min(1280\\,iw):-2",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18",
        "-an", str(raw_slice),
    ]
    res = subprocess.run(slice_cmd, capture_output=True, text=True)
    if res.returncode != 0 or not raw_slice.exists():
        raise RuntimeError(f"ffmpeg slice failed at {center_sec}s: {res.stderr[-300:]}")

    # 2. Process frame-by-frame with Multi-Color Pixel Classification Engine
    cap = cv2.VideoCapture(str(raw_slice))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

    poly_pts_norm = np.array([
        [0.00, 0.34],
        [0.42, 0.08],
        [0.84, 0.20],
        [0.78, 1.00],
        [0.31, 1.00],
        [0.00, 0.48],
    ], dtype=np.float32)
    poly_pts = np.int32(poly_pts_norm * np.array([w, h]))
    site_mask = np.zeros((h, w), dtype=np.uint8)
    cv2.fillPoly(site_mask, [poly_pts], 255)
    site_mask_bool = site_mask > 0
    total_site_pixels = max(1, int(np.sum(site_mask_bool)))

    raw_colored = out_web_mp4.with_name(out_web_mp4.stem + "_uncompressed.mp4")
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(str(raw_colored), fourcc, fps, (w, h))

    frame_count = 0
    while True:
        ret, frame = cap.read()
        if not ret:
            break
        masks = classify_frame(frame, site_mask_bool)

        overlay = np.zeros_like(frame)
        overlay[masks["dark_earth"]] = COLORS["dark_earth"]
        overlay[masks["clay"]] = COLORS["clay"]
        overlay[masks["sand"]] = COLORS["sand"]
        overlay[masks["concrete"]] = COLORS["concrete"]
        overlay[masks["machinery"]] = COLORS["machinery"]

        vis = frame.copy()
        has_color = overlay.sum(axis=2) > 0
        vis[has_color] = cv2.addWeighted(overlay, 0.55, frame, 0.45, 0)[has_color]
        cv2.polylines(vis, [poly_pts], True, (255, 255, 0), 2)

        # Live telemetry HUD bar at bottom
        sand_pct = (np.sum(masks["sand"]) / total_site_pixels) * 100.0
        clay_pct = (np.sum(masks["clay"]) / total_site_pixels) * 100.0
        slab_pct = (np.sum(masks["concrete"]) / total_site_pixels) * 100.0

        hud = vis.copy()
        cv2.rectangle(hud, (0, h - 40), (w, h), (15, 15, 15), -1)
        vis = cv2.addWeighted(hud, 0.78, vis, 0.22, 0)
        txt = f"Multi-Color Pixel Engine (Live) | Sand: {sand_pct:.1f}% | Clay: {clay_pct:.1f}% | Slab: {slab_pct:.1f}%"
        cv2.putText(vis, txt, (16, h - 14), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 255), 1, cv2.LINE_AA)

        writer.write(vis)
        frame_count += 1

    cap.release()
    writer.release()

    # 3. Re-encode to browser-compatible H.264 (+faststart)
    enc_cmd = [
        ffmpeg_exe, "-y", "-i", str(raw_colored),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "24",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an",
        str(out_web_mp4),
    ]
    res2 = subprocess.run(enc_cmd, capture_output=True, text=True)
    raw_slice.unlink(missing_ok=True)
    raw_colored.unlink(missing_ok=True)
    if res2.returncode != 0 or not out_web_mp4.exists():
        raise RuntimeError(f"ffmpeg encode failed at {center_sec}s: {res2.stderr[-300:]}")
    print(f"  [Colorized] {frame_count} frames -> {out_web_mp4.name} ({out_web_mp4.stat().st_size // 1024} KB)")


def main():
    video_path = PROJECT_ROOT / "Huntington Apartments Time Lapse [KV3wcnMOs30].mp4"
    report_path = PROJECT_ROOT / "scratch" / "soil_strata_results" / "report.json"
    if not video_path.exists():
        raise FileNotFoundError(f"Missing video: {video_path}")
    if not report_path.exists():
        raise FileNotFoundError(f"Missing report: {report_path}")

    milestones_data = json.loads(report_path.read_text(encoding="utf-8"))["milestones"]
    zone = settings.get_zone("huntington")
    dates = ZoneService().get_milestone_dates(zone)

    ffmpeg_exe = get_ffmpeg()
    bucket = gcs_bucket()
    temp_dir = Path(tempfile.gettempdir()) / "huntington_colored_clips"
    temp_dir.mkdir(parents=True, exist_ok=True)

    print("=" * 70)
    print("Colorizing 11 Huntington Shift Clips with Multi-Color Pixel Engine")
    print("=" * 70)

    for m, day in zip(milestones_data, dates):
        day_str = day.isoformat()
        sec = m["timestamp_sec"]
        m_idx = m["milestone_index"]
        out_mp4 = temp_dir / f"huntington_{day_str}_colored_web.mp4"
        gcs_key = f"clips/huntington/huntington_{day_str}_colored_web.mp4"

        print(f"\nM{m_idx:02d} ({day_str} @ {sec}s) — {m['phase']}")
        colorize_clip(ffmpeg_exe, video_path, out_mp4, center_sec=sec, duration=2.5)

        blob = bucket.blob(gcs_key)
        blob.upload_from_filename(str(out_mp4), content_type="video/mp4")
        print(f"  [GCS uploaded] {gcs_key}")

    print("\nAll 11 Multi-Color Classified Shift Clips uploaded to GCS successfully!")


if __name__ == "__main__":
    main()
