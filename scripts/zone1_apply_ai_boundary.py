"""
Plan 1 Rebuild — Step 1: Apply #5 SAM 2.1 + Hybrid (ER 2 + MoGe-2) Evolving AI Boundary
---------------------------------------------------------------------------------------
Replaces the legacy manual 13-point polygon in `calibrated_cameras.json` with the
verified #5 SAM 2.1 + Hybrid (Gemini Robotics-ER 2 + MoGe-2 3D Depth) dual-camera
fused world-space boundary (W01..W09 monotonic cumulative masks), while keeping all
solved stereo camera poses (K, R, t, C1, C2, scale_factor) 100% unchanged.

Outputs:
  - calibration/calibrated_cameras.json (updated site_bounds_m, grid_spec, pit_rim_world_xy_m,
    weekly_pit_rims_world_xy_m, ai_boundary_method)
  - calibration/pit_mask.npy (Master Site Block = W09 monotonic union)
  - calibration/pit_mask_W01.npy .. pit_mask_W09.npy (evolving active excavation masks)
  - calibration/calib_cam1_overlay.png & calib_cam2_overlay.png (updated visual verification)
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import List

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OPT_ROOT = PROJECT_ROOT / "blender_soilworks" / "civil_dual_optical"
CLEAN_DIR = OPT_ROOT / "clean_plates"
CAL_DIR = OPT_ROOT / "calibration"
CAL_PATH = CAL_DIR / "calibrated_cameras.json"
MASK_NPZ = OPT_ROOT / "ai_boundary" / "fused_world_masks" / "sam2_hybrid_world_masks.npz"

IMG_W, IMG_H = 1280, 720


def mask_to_world_polygon(mask_bool: np.ndarray, xs: np.ndarray, ys: np.ndarray, eps_m: float = 0.70) -> List[List[float]]:
    """Extract clean simplified outer contour in world (X, Y) meters from a boolean grid mask."""
    u8 = mask_bool.astype(np.uint8) * 255
    cnts, _ = cv2.findContours(u8, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not cnts:
        return []
    cnt = max(cnts, key=cv2.contourArea).reshape(-1, 2)
    dx = float(xs[1] - xs[0])
    eps_px = max(1.0, eps_m / dx)
    approx = cv2.approxPolyDP(cnt.astype(np.float32), eps_px, closed=True).reshape(-1, 2)
    pts_xy = []
    for cx_i, cy_i in approx:
        ix = int(np.clip(round(cx_i), 0, len(xs) - 1))
        iy = int(np.clip(round(cy_i), 0, len(ys) - 1))
        pts_xy.append([round(float(xs[ix]), 3), round(float(ys[iy]), 3)])
    return pts_xy


def draw_calib_overlay(
    img_path: Path,
    cam_cal: dict,
    master_poly_xy: List[List[float]],
    w06_poly_xy: List[List[float]],
    out_path: Path,
    title: str,
) -> None:
    img = cv2.imread(str(img_path))
    if img is None:
        return
    K = np.array(cam_cal["K"], dtype=np.float64)
    R = np.array(cam_cal["R"], dtype=np.float64)
    t = np.array(cam_cal["t"], dtype=np.float64).reshape(3, 1)
    rvec, _ = cv2.Rodrigues(R)

    def proj_poly(poly_xy):
        pts3 = np.array([[p[0], p[1], 0.0] for p in poly_xy], dtype=np.float64)
        p2, _ = cv2.projectPoints(pts3, rvec, t, K, None)
        return np.round(p2.reshape(-1, 2)).astype(np.int32)

    vis = img.copy()
    # Shaded Master Site Block (W09) in soft gold-yellow + crisp yellow border
    if len(master_poly_xy) >= 3:
        mp = proj_poly(master_poly_xy)
        ov = vis.copy()
        cv2.fillPoly(ov, [mp.reshape(-1, 1, 2)], (40, 215, 255))
        vis = cv2.addWeighted(vis, 0.78, ov, 0.22, 0.0)
        cv2.polylines(vis, [mp.reshape(-1, 1, 2)], True, (0, 230, 255), 3, cv2.LINE_AA)

    # W06 active rim in crisp emerald green
    if len(w06_poly_xy) >= 3:
        wp = proj_poly(w06_poly_xy)
        cv2.polylines(vis, [wp.reshape(-1, 1, 2)], True, (60, 240, 90), 2, cv2.LINE_AA)

    cv2.rectangle(vis, (0, 0), (IMG_W, 46), (22, 26, 32), -1)
    cv2.putText(vis, title, (16, 31), cv2.FONT_HERSHEY_SIMPLEX, 0.72, (240, 246, 252), 2, cv2.LINE_AA)
    cv2.imwrite(str(out_path), vis)


def main() -> None:
    cal = json.loads(CAL_PATH.read_text(encoding="utf-8"))
    npz = np.load(str(MASK_NPZ))

    wx_min = float(npz["wx_min"])
    wx_max = float(npz["wx_max"])
    wy_min = float(npz["wy_min"])
    wy_max = float(npz["wy_max"])
    res = float(npz["res"])

    master_hi = npz["mono_W09"].astype(bool)
    ny_hi, nx_hi = master_hi.shape
    xs_hi = np.linspace(wx_min, wx_max, nx_hi, dtype=np.float64)
    ys_hi = np.linspace(wy_min, wy_max, ny_hi, dtype=np.float64)

    # Derive tight, clean site_bounds_m (+2.5 m margin around Master Site Block, snapped to 2 m)
    ry, rx = np.where(master_hi)
    x_min = float(math.floor((xs_hi[rx].min() - 2.5) / 2.0) * 2.0)
    x_max = float(math.ceil((xs_hi[rx].max() + 2.5) / 2.0) * 2.0)
    y_min = float(math.floor((ys_hi[ry].min() - 2.5) / 2.0) * 2.0)
    y_max = float(math.ceil((ys_hi[ry].max() + 2.5) / 2.0) * 2.0)

    site_w = round(x_max - x_min, 2)
    site_l = round(y_max - y_min, 2)
    nx = int(round(site_w / 0.55)) + 1
    ny = int(round(site_l / 0.55)) + 1
    dx_m = round(site_w / (nx - 1), 4)
    dy_m = round(site_l / (ny - 1), 4)

    gx = np.linspace(x_min, x_max, nx, dtype=np.float64)
    gy = np.linspace(y_min, y_max, ny, dtype=np.float64)
    GX, GY = np.meshgrid(gx, gy)
    map_c = ((GX - wx_min) / (wx_max - wx_min) * (nx_hi - 1)).astype(np.float32)
    map_r = ((GY - wy_min) / (wy_max - wy_min) * (ny_hi - 1)).astype(np.float32)

    def resample_mask(m_hi: np.ndarray) -> np.ndarray:
        return cv2.remap(
            m_hi.astype(np.uint8) * 255,
            map_c,
            map_r,
            interpolation=cv2.INTER_NEAREST,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=0,
        ) > 127

    master_mask = resample_mask(master_hi)
    np.save(str(CAL_DIR / "pit_mask.npy"), master_mask)
    master_area_m2 = round(float(master_mask.sum()) * dx_m * dy_m, 1)

    weekly_rims = {}
    weekly_areas = {}
    # W01: bare pre-excavation site (0 m2 active pit)
    np.save(str(CAL_DIR / "pit_mask_W01.npy"), np.zeros((ny, nx), dtype=bool))
    weekly_areas["W01"] = 0.0
    weekly_rims["W01"] = []

    for w in range(2, 10):
        code = f"W{w:02d}"
        m_w = resample_mask(npz[f"mono_{code}"].astype(bool)) & master_mask
        np.save(str(CAL_DIR / f"pit_mask_{code}.npy"), m_w)
        weekly_areas[code] = round(float(m_w.sum()) * dx_m * dy_m, 1)
        weekly_rims[code] = mask_to_world_polygon(m_w, gx, gy, eps_m=0.75)

    master_poly_xy = mask_to_world_polygon(master_mask, gx, gy, eps_m=0.75)

    cal["ai_boundary_method"] = "sam2.1_hiera_large_hybrid_robotics_er2_moge2_dual_cam_monotonic"
    cal["site_bounds_m"] = {
        "x_min": x_min,
        "x_max": x_max,
        "y_min": y_min,
        "y_max": y_max,
        "width_x_m": site_w,
        "length_y_m": site_l,
        "area_m2": round(site_w * site_l, 1),
        "pit_area_m2": master_area_m2,
        "weekly_pit_areas_m2": weekly_areas,
    }
    cal["grid_spec"] = {
        "nx": nx,
        "ny": ny,
        "dx_m": dx_m,
        "dy_m": dy_m,
    }
    cal["pit_rim_world_xy_m"] = master_poly_xy
    cal["weekly_pit_rims_world_xy_m"] = weekly_rims

    CAL_PATH.write_text(json.dumps(cal, indent=2), encoding="utf-8")

    # Render updated cam1 & cam2 calibration overlays
    draw_calib_overlay(
        CLEAN_DIR / "W06_cam1_clean.png",
        cal["cameras"]["cam1"],
        master_poly_xy,
        weekly_rims["W06"],
        CAL_DIR / "calib_cam1_overlay.png",
        f"Cam1 AI Pit Boundary (#5 SAM 2.1 Hybrid) | Yellow=Master W09 ({master_area_m2:.0f} m2) | Green=W06 ({weekly_areas['W06']:.0f} m2)",
    )
    draw_calib_overlay(
        CLEAN_DIR / "W06_cam2_clean.png",
        cal["cameras"]["cam2"],
        master_poly_xy,
        weekly_rims["W06"],
        CAL_DIR / "calib_cam2_overlay.png",
        f"Cam2 AI Pit Boundary (#5 SAM 2.1 Hybrid) | Yellow=Master W09 ({master_area_m2:.0f} m2) | Green=W06 ({weekly_areas['W06']:.0f} m2)",
    )

    print(f"Updated {CAL_PATH}")
    print(f"  Grid: {nx}x{ny} ({dx_m}m x {dy_m}m) | X=[{x_min}, {x_max}] Y=[{y_min}, {y_max}]")
    print(f"  Master Site Block (W09): {master_area_m2:.1f} m2 ({len(master_poly_xy)} vertices)")
    for k, v in weekly_areas.items():
        print(f"    {k}: {v:6.1f} m2 ({len(weekly_rims[k]):2d} vertices)")


if __name__ == "__main__":
    main()
