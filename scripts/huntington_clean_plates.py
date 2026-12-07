"""
Stage 1: Temporal-Median Clean Plate Extractor (Huntington Apartments M01-M11)
------------------------------------------------------------------------------
For each milestone timestamp (10.0s .. 70.0s, step 6.0s), samples 45 frames
across a +/- 1.5s window (3.0s span) and computes the pixel-wise temporal median.
This removes transient dump trucks, slewing excavator booms, passing cars,
and walking workers before neural metric depth estimation.

Outputs under blender_soilworks/huntington_v2_optical/clean_plates/:
  - M01_clean.png .. M11_clean.png        (1920x1080 temporal-median clean plate)
  - M01_motion_mask.png .. M11_motion_mask.png (transient motion difference mask)
  - clean_plates_meta.json
"""
from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
VIDEO_PATH = PROJECT_ROOT / "Huntington Apartments Time Lapse [KV3wcnMOs30].mp4"
OUT_ROOT = PROJECT_ROOT / "blender_soilworks" / "huntington_v2_optical"
CLEAN_DIR = OUT_ROOT / "clean_plates"

MILESTONE_TIMESTAMPS = [10.0 + 6.0 * i for i in range(11)]  # 10.0, 16.0, ..., 70.0
HALF_WINDOW_SEC = 1.5
N_SAMPLES = 35  # 35 frames across 3.0s -> fast & super clean temporal median


def extract_clean_plate(cap: cv2.VideoCapture, fps: float, total_frames: int, center_sec: float):
    t_start = max(0.0, center_sec - HALF_WINDOW_SEC)
    t_end = min((total_frames - 1) / fps, center_sec + HALF_WINDOW_SEC)
    frame_indices = np.unique(np.round(np.linspace(t_start * fps, t_end * fps, N_SAMPLES)).astype(int))
    frame_indices = np.clip(frame_indices, 0, total_frames - 1)

    frames = []
    center_frame = None
    center_idx = int(round(center_sec * fps))
    best_dist = 10**9

    for fi in frame_indices:
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(fi))
        ret, frame = cap.read()
        if not ret or frame is None:
            continue
        frames.append(frame)
        if abs(int(fi) - center_idx) < best_dist:
            best_dist = abs(int(fi) - center_idx)
            center_frame = frame

    if len(frames) < 5:
        raise RuntimeError(f"Too few frames extracted at {center_sec}s: {len(frames)}")

    stack = np.stack(frames, axis=0)  # (N, H, W, 3) uint8
    clean_plate = np.median(stack, axis=0).astype(np.uint8)

    # Compute motion energy map vs center frame (identifies removed trucks/excavators)
    diff = np.mean(np.abs(center_frame.astype(np.float32) - clean_plate.astype(np.float32)), axis=2)
    motion_mask = (diff > 18.0).astype(np.uint8) * 255
    motion_pct = float(np.mean(diff > 18.0) * 100.0)
    return clean_plate, motion_mask, len(frames), motion_pct


def main():
    if not VIDEO_PATH.exists():
        raise FileNotFoundError(f"Missing video: {VIDEO_PATH}")

    CLEAN_DIR.mkdir(parents=True, exist_ok=True)
    cap = cv2.VideoCapture(str(VIDEO_PATH))
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    print(f"Video: {VIDEO_PATH.name} | {w}x{h} @ {fps:.2f} fps ({total_frames} frames)")

    meta = []
    for idx, sec in enumerate(MILESTONE_TIMESTAMPS, start=1):
        clean_bgr, motion_mask, n_used, motion_pct = extract_clean_plate(cap, fps, total_frames, sec)
        clean_path = CLEAN_DIR / f"M{idx:02d}_clean.png"
        mask_path = CLEAN_DIR / f"M{idx:02d}_motion_mask.png"
        cv2.imwrite(str(clean_path), clean_bgr)
        cv2.imwrite(str(mask_path), motion_mask)
        print(f"  M{idx:02d} @ {sec:4.1f}s | {n_used} frames -> {clean_path.name} | moving pixels removed: {motion_pct:4.1f}%")
        meta.append({
            "milestone_index": idx,
            "code": f"M{idx:02d}",
            "timestamp_sec": sec,
            "frames_aggregated": n_used,
            "moving_pixels_removed_pct": round(motion_pct, 2),
            "clean_plate": str(clean_path),
            "motion_mask": str(mask_path),
        })

    cap.release()
    meta_path = CLEAN_DIR / "clean_plates_meta.json"
    meta_path.write_text(json.dumps({"resolution": [w, h], "fps": fps, "milestones": meta}, indent=2), encoding="utf-8")
    print(f"\nSaved {len(meta)} clean plates & metadata -> {meta_path}")


if __name__ == "__main__":
    main()
