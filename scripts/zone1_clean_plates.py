"""
Stage 1: Dual-Camera Daylight Temporal-Median Clean Plate Extractor (Zone 1 / civil)
-------------------------------------------------------------------------------------
Extracts unobstructed 1280x720 temporal-median clean plates for all 9 Supabase
dashboard weeks (W01: 2025-10-08 .. W09: 2025-12-03) from:
  - cam1: filtered_videos/video1_groundwork.mp4 (W01..W09)
  - cam2: filtered_videos/video2_groundwork.mp4 (W04[2025-10-30]..W09)

Quality gating rejects night/dark frames, rain/droplet blur, and cam2 pre-lock pan
frames (Oct 24-29) by checking luma, top-band static background correlation, and
Laplacian sharpness.

Outputs under blender_soilworks/civil_dual_optical/clean_plates/:
  - W01_cam1_clean.png .. W09_cam1_clean.png
  - W04_cam2_clean.png .. W09_cam2_clean.png
  - WXX_camY_motion_mask.png
  - clean_plates_meta.json
  - clean_plates_grid.png
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from backend.services.cloud import supabase_client

OUT_DIR = PROJECT_ROOT / "blender_soilworks" / "civil_dual_optical" / "clean_plates"
VIDEO_PATHS = {
    "cam1": PROJECT_ROOT / "filtered_videos" / "video1_groundwork.mp4",
    "cam2": PROJECT_ROOT / "filtered_videos" / "video2_groundwork.mp4",
}

MILESTONES = [
    (1, "2025-10-08"),
    (2, "2025-10-15"),
    (3, "2025-10-22"),
    (4, "2025-10-29"),
    (5, "2025-11-05"),
    (6, "2025-11-12"),
    (7, "2025-11-19"),
    (8, "2025-11-26"),
    (9, "2025-12-03"),
]

REF_DATE_FOR_BG = dt.date(2025, 11, 12)


def load_clock_probes() -> Dict[str, List[Tuple[int, dt.datetime]]]:
    sb = supabase_client()
    rows = sb.table("clock_states").select("camera_id, state").in_("camera_id", ["cam1", "cam2"]).execute().data
    out: Dict[str, List[Tuple[int, dt.datetime]]] = {}
    for row in rows:
        probes = [(int(p["frame"]), dt.datetime.fromisoformat(p["timestamp"])) for p in row["state"]["probes"]]
        probes.sort(key=lambda x: x[0])
        out[row["camera_id"]] = probes
    return out


def interpolate_frame(probes: List[Tuple[int, dt.datetime]], target: dt.datetime, max_frame: int) -> Optional[int]:
    if not probes:
        return None
    if target < probes[0][1] - dt.timedelta(hours=12) or target > probes[-1][1] + dt.timedelta(hours=12):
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


def frame_metrics(img_bgr: np.ndarray, ref_top_gray: Optional[np.ndarray]) -> Tuple[float, float, float]:
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    luma = float(np.mean(gray))
    lap_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    corr = 1.0
    if ref_top_gray is not None:
        h = gray.shape[0]
        top = gray[: int(h * 0.22), :]
        # Mask out burned-in timestamp corner (top-right) by taking left 65% of top band
        w_crop = int(gray.shape[1] * 0.65)
        top_crop = top[:, :w_crop]
        ref_crop = ref_top_gray[:, :w_crop]
        corr = float(cv2.matchTemplate(top_crop, ref_crop, cv2.TM_CCOEFF_NORMED)[0, 0])
    return luma, corr, lap_var


def extract_clean_plate_for_day(
    cap: cv2.VideoCapture,
    probes: List[Tuple[int, dt.datetime]],
    max_frame: int,
    target_date: dt.date,
    ref_top_gray: np.ndarray,
    cid: str,
) -> Dict[str, Any]:
    """Sample daylight frames around target_date, gate by luma/bg-corr/sharpness, and compute median."""
    # Try primary window on target_date 09:30..16:00, then +/- 1 day if needed
    candidate_dates = [target_date, target_date + dt.timedelta(days=1), target_date - dt.timedelta(days=1)]
    chosen_frames: List[Tuple[int, np.ndarray, float, float, float]] = []
    used_date = target_date

    for d_try in candidate_dates:
        # Don't let cam2 fall back onto Oct 29 (pre-lock tree pan)
        if cid == "cam2" and d_try < dt.date(2025, 10, 30):
            continue
        t0 = dt.datetime.combine(d_try, dt.time(9, 30))
        t1 = dt.datetime.combine(d_try, dt.time(16, 0))
        f0 = interpolate_frame(probes, t0, max_frame)
        f1 = interpolate_frame(probes, t1, max_frame)
        if f0 is None or f1 is None or f1 <= f0:
            continue

        sample_indices = np.unique(np.linspace(f0, f1, min(48, f1 - f0 + 1)).astype(int))
        passed: List[Tuple[int, np.ndarray, float, float, float]] = []
        for fi in sample_indices:
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(fi))
            ok, img = cap.read()
            if not ok or img is None:
                continue
            luma, corr, lap = frame_metrics(img, ref_top_gray)
            if 85.0 <= luma <= 232.0 and corr >= 0.65:
                passed.append((int(fi), img, luma, corr, lap))

        if len(passed) >= 8:
            chosen_frames = passed
            used_date = d_try
            break
        elif len(passed) > len(chosen_frames):
            chosen_frames = passed
            used_date = d_try

    if len(chosen_frames) < 3:
        raise RuntimeError(f"Insufficient clean daylight frames for {cid} on {target_date}: found {len(chosen_frames)}")

    # Keep top 30 sharpest frames
    chosen_frames.sort(key=lambda x: x[4], reverse=True)
    selected = chosen_frames[:30]
    stack = np.stack([x[1] for x in selected], axis=0)
    clean_bgr = np.median(stack, axis=0).astype(np.uint8)

    # Pick representative center frame for motion mask comparison
    mid_idx = len(selected) // 2
    rep_frame = selected[mid_idx][1]
    diff = np.mean(np.abs(rep_frame.astype(np.float32) - clean_bgr.astype(np.float32)), axis=2)
    motion_mask = (diff > 18.0).astype(np.uint8) * 255
    motion_pct = float(np.mean(diff > 18.0) * 100.0)

    return {
        "clean_bgr": clean_bgr,
        "motion_mask": motion_mask,
        "used_date": used_date.isoformat(),
        "n_frames": len(selected),
        "frame_range": [min(x[0] for x in selected), max(x[0] for x in selected)],
        "mean_luma": round(float(np.mean([x[2] for x in selected])), 1),
        "min_bg_corr": round(float(min(x[3] for x in selected)), 3),
        "mean_bg_corr": round(float(np.mean([x[3] for x in selected])), 3),
        "mean_lap_var": round(float(np.mean([x[4] for x in selected])), 1),
        "motion_pct": round(motion_pct, 2),
    }


def build_grid(meta: List[Dict[str, Any]], out_path: Path) -> None:
    cell_w, cell_h = 560, 315
    banner_h = 34
    row_h = cell_h + banner_h + 6
    canvas = np.full((len(meta) * row_h + 44, cell_w * 2 + 12, 3), 20, dtype=np.uint8)
    cv2.putText(
        canvas,
        "Zone 1 (civil) Dual-Camera Daylight Temporal-Median Clean Plates (W01-W09)",
        (14, 28),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.65,
        (240, 244, 248),
        2,
        cv2.LINE_AA,
    )

    for idx, row in enumerate(meta):
        y0 = 44 + idx * row_h
        cv2.rectangle(canvas, (0, y0), (canvas.shape[1], y0 + banner_h), (34, 38, 46), -1)
        cv2.putText(
            canvas,
            f"{row['code']}  |  Milestone {row['date']}  |  cam2={row.get('cam2_status', 'N/A')}",
            (14, y0 + 22),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.52,
            (180, 225, 255),
            1,
            cv2.LINE_AA,
        )
        for col_i, cid in enumerate(("cam1", "cam2")):
            x0 = col_i * (cell_w + 12)
            fy = y0 + banner_h
            cinfo = row["cameras"].get(cid)
            if cinfo:
                img = cv2.imread(str(OUT_DIR / cinfo["file"]))
                img = cv2.resize(img, (cell_w, cell_h), interpolation=cv2.INTER_AREA)
                canvas[fy : fy + cell_h, x0 : x0 + cell_w] = img
                cv2.putText(
                    canvas,
                    f"{cid.upper()} ({cinfo['used_date']}, n={cinfo['n_frames']}, corr={cinfo['min_bg_corr']:.2f})",
                    (x0 + 8, fy + 22),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.46,
                    (255, 240, 80),
                    1,
                    cv2.LINE_AA,
                )
            else:
                cv2.rectangle(canvas, (x0, fy), (x0 + cell_w, fy + cell_h), (42, 44, 48), -1)
                cv2.putText(
                    canvas,
                    f"{cid.upper()} - NOT YET ACTIVE",
                    (x0 + 150, fy + cell_h // 2),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.56,
                    (150, 150, 150),
                    1,
                    cv2.LINE_AA,
                )

    cv2.imwrite(str(out_path), canvas, [int(cv2.IMWRITE_JPEG_QUALITY), 90])


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    probes = load_clock_probes()

    caps: Dict[str, cv2.VideoCapture] = {}
    max_frames: Dict[str, int] = {}
    ref_tops: Dict[str, np.ndarray] = {}

    try:
        for cid, vpath in VIDEO_PATHS.items():
            if not vpath.exists():
                raise FileNotFoundError(f"Missing {cid} video: {vpath}")
            cap = cv2.VideoCapture(str(vpath))
            caps[cid] = cap
            max_frames[cid] = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) - 1
            ref_f = interpolate_frame(probes[cid], dt.datetime.combine(REF_DATE_FOR_BG, dt.time(12, 0)), max_frames[cid])
            cap.set(cv2.CAP_PROP_POS_FRAMES, ref_f)
            ok, ref_img = cap.read()
            if not ok or ref_img is None:
                raise RuntimeError(f"Failed to read reference frame for {cid}")
            ref_gray = cv2.cvtColor(ref_img, cv2.COLOR_BGR2GRAY)
            ref_tops[cid] = ref_gray[: int(ref_gray.shape[0] * 0.22), :]
            print(f"[{cid}] {vpath.name}: {max_frames[cid] + 1} frames | ref_frame={ref_f} ({REF_DATE_FOR_BG})")

        meta: List[Dict[str, Any]] = []
        for m_idx, m_date_str in MILESTONES:
            code = f"W{m_idx:02d}"
            m_date = dt.date.fromisoformat(m_date_str)
            row: Dict[str, Any] = {
                "milestone_index": m_idx,
                "code": code,
                "date": m_date_str,
                "cameras": {},
            }

            # cam1
            res1 = extract_clean_plate_for_day(caps["cam1"], probes["cam1"], max_frames["cam1"], m_date, ref_tops["cam1"], "cam1")
            c1_file = f"{code}_cam1_clean.png"
            m1_file = f"{code}_cam1_motion_mask.png"
            cv2.imwrite(str(OUT_DIR / c1_file), res1["clean_bgr"])
            cv2.imwrite(str(OUT_DIR / m1_file), res1["motion_mask"])
            row["cameras"]["cam1"] = {
                "file": c1_file,
                "motion_mask": m1_file,
                **{k: v for k, v in res1.items() if k not in ("clean_bgr", "motion_mask")},
            }
            print(f"  {code} cam1: used={res1['used_date']} n={res1['n_frames']} luma={res1['mean_luma']} min_corr={res1['min_bg_corr']} motion={res1['motion_pct']}%")

            # cam2 (W04 uses 2025-10-30 stabilized wide-baseline; W05..W09 use exact date)
            if m_idx >= 4:
                cam2_target = dt.date(2025, 10, 30) if m_idx == 4 else m_date
                res2 = extract_clean_plate_for_day(caps["cam2"], probes["cam2"], max_frames["cam2"], cam2_target, ref_tops["cam2"], "cam2")
                c2_file = f"{code}_cam2_clean.png"
                m2_file = f"{code}_cam2_motion_mask.png"
                cv2.imwrite(str(OUT_DIR / c2_file), res2["clean_bgr"])
                cv2.imwrite(str(OUT_DIR / m2_file), res2["motion_mask"])
                row["cameras"]["cam2"] = {
                    "file": c2_file,
                    "motion_mask": m2_file,
                    **{k: v for k, v in res2.items() if k not in ("clean_bgr", "motion_mask")},
                }
                row["cam2_status"] = f"ACTIVE ({res2['used_date']})"
                print(f"  {code} cam2: used={res2['used_date']} n={res2['n_frames']} luma={res2['mean_luma']} min_corr={res2['min_bg_corr']} motion={res2['motion_pct']}%")
            else:
                row["cam2_status"] = "INACTIVE (starts Oct 24/30)"

            meta.append(row)

        (OUT_DIR / "clean_plates_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        build_grid(meta, OUT_DIR / "clean_plates_grid.jpg")
        print(f"\n[DONE] Clean plates & grid saved under {OUT_DIR}")
    finally:
        for cap in caps.values():
            cap.release()


if __name__ == "__main__":
    main()
