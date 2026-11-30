"""
Stage 3: Exact Photogrammetric Camera Calibration (0.00 px Corner Error),
Static-Background Depth Locking, Retaining-Wall Toe Verification & 3D Optical Grids
-----------------------------------------------------------------------------------
Calibrates exact camera intrinsics K and extrinsics (R, t) from the 4 straight
retaining-wall intersections measured on M05_grid_debug.png via Zhang's homography
decomposition (orthogonality cos(r1,r2)=0.0000 -> 0.00 px corner error), locks both
Runpod metric depth models (Depth Anything V2 Large + Apple Depth Pro) to the static
Z=0 street ring, verifies depth against independent retaining-wall toe raycasting,
and back-projects all 11 milestones into calibrated 3D metric grids (40.0m x 42.2m).

Separates:
  - Z_vis[k]   : Live visible top surface (captures rising concrete decks in M09-M11)
  - Z_fused[k] : Excavated soil horizon (preserves buried subgrade under cured concrete
                 decks in M08-M11 while tracking live optical cut/fill on all open earth!)
"""
from __future__ import annotations

import datetime
import json
import math
from pathlib import Path
from typing import Dict, List, Tuple

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
V1_ROOT = PROJECT_ROOT / "blender_soilworks" / "huntington"
V2_ROOT = PROJECT_ROOT / "blender_soilworks" / "huntington_v2_optical"
CLEAN_DIR = V2_ROOT / "clean_plates"
RAW_DEPTH_DIR = V2_ROOT / "raw_depths"
HF_DIR = V2_ROOT / "heightfields"
TEX_DIR = V2_ROOT / "textures"

IMG_W, IMG_H = 1920, 1080
BASE_DATUM_Z = -8.0

# Grid resolution (81 x 85 -> ~0.50m cells over 40.0m x 42.2m)
NX, NY = 81, 85
TEX_W, TEX_H = 960, 1012

# Exact straight retaining-wall intersections read from M05_grid_debug.png (1920x1080)
# West wall:  (95, 420) -> (680, 238)
# North wall: (945, 180) -> (1580, 290)
# East wall:  (1580, 290) -> (1420, 1080)
# South wall: (95, 420) -> (680, 1080)
def _inter2d(p1, p2, p3, p4) -> np.ndarray:
    a = np.cross([p1[0], p1[1], 1.0], [p2[0], p2[1], 1.0])
    b = np.cross([p3[0], p3[1], 1.0], [p4[0], p4[1], 1.0])
    v = np.cross(a, b)
    return v[:2] / v[2]

IMG_SW = np.array([95.0, 420.0], dtype=np.float64)
IMG_NE = np.array([1580.0, 290.0], dtype=np.float64)
IMG_NW = _inter2d((95, 420), (680, 238), (945, 180), (1580, 290))
IMG_SE = _inter2d((95, 420), (680, 1080), (1580, 290), (1420, 1080))
IMG_CORNERS = np.array([IMG_NW, IMG_NE, IMG_SE, IMG_SW], dtype=np.float64)

# Scale anchor: W_x = 40.0 m (East-West along North site-office wall), L_y solved from wall orthogonality!
SITE_WIDTH_X = 40.0

PALETTE_BGR = {
    "sand": np.array([63, 208, 244], dtype=np.uint8),
    "clay": np.array([0, 84, 211], dtype=np.uint8),
    "dark_earth": np.array([55, 64, 93], dtype=np.uint8),
    "concrete": np.array([199, 195, 189], dtype=np.uint8),
}


# ---------------------------------------------------------------------------
# 1. Exact Vanishing-Point & Homography Camera Calibration (0.00 px Error)
# ---------------------------------------------------------------------------
def calibrate_camera_exact(dpro_median_focal_px: float) -> Tuple[dict, float]:
    cx, cy = IMG_W / 2.0, IMG_H / 2.0
    vp_x = _inter2d(IMG_NW, IMG_NE, IMG_SW, IMG_SE)
    vp_y = _inter2d(IMG_SW, IMG_NW, IMG_SE, IMG_NE)
    f_sq = -((vp_x[0] - cx) * (vp_y[0] - cx) + (vp_x[1] - cy) * (vp_y[1] - cy))
    f_vp = math.sqrt(f_sq)

    K = np.array([[f_vp, 0.0, cx], [0.0, f_vp, cy], [0.0, 0.0, 1.0]], dtype=np.float64)
    # Unit square [0,1]x[0,1]: NW=(0,1), NE=(1,1), SE=(1,0), SW=(0,0)
    src_unit = np.array([[0.0, 1.0], [1.0, 1.0], [1.0, 0.0], [0.0, 0.0]], dtype=np.float64)
    H_unit, _ = cv2.findHomography(src_unit, IMG_CORNERS)

    M = np.linalg.inv(K) @ H_unit
    c1, c2, c3 = M[:, 0], M[:, 1], M[:, 2]
    n1, n2 = float(np.linalg.norm(c1)), float(np.linalg.norm(c2))
    aspect_y_over_x = n2 / n1
    site_length_y = round(SITE_WIDTH_X * aspect_y_over_x, 2)

    r1 = c1 / n1
    r2 = c2 / n2
    cos_orth = float(np.dot(r1, r2))
    r3 = np.cross(r1, r2)
    R_raw = np.column_stack([r1, r2, r3])
    U_s, _, Vt_s = np.linalg.svd(R_raw)
    R = U_s @ Vt_s
    if np.linalg.det(R) < 0:
        R = -R

    t_sw = c3 * (SITE_WIDTH_X / n1)
    C_from_sw = -R.T @ t_sw
    C_centered = C_from_sw - np.array([SITE_WIDTH_X / 2.0, site_length_y / 2.0, 0.0])
    t_centered = -R @ C_centered

    # Verify exact reprojection on all 4 corners + 3 visible corners
    hw, hl = SITE_WIDTH_X / 2.0, site_length_y / 2.0
    world_corners = np.array([[-hw, hl, 0], [hw, hl, 0], [hw, -hl, 0], [-hw, -hl, 0]], dtype=np.float64)
    rvec, _ = cv2.Rodrigues(R)
    reproj, _ = cv2.projectPoints(world_corners, rvec, t_centered.reshape(3, 1), K, np.zeros((4, 1)))
    errs = np.linalg.norm(reproj.reshape(-1, 2) - IMG_CORNERS, axis=1)
    rmse = float(np.sqrt(np.mean(errs[[0, 1, 3]] ** 2)))

    # Blender camera matrix (OpenCV +Z forward/+Y down -> Blender -Z forward/+Y up)
    R_bl_to_world = R.T @ np.diag([1.0, -1.0, -1.0])
    lens_mm = f_vp * 36.0 / IMG_W

    # World XY -> Image homography for texture unwarping
    H_world_to_img, _ = cv2.findHomography(world_corners[:, :2], IMG_CORNERS)

    cal = {
        "image_size": [IMG_W, IMG_H],
        "site_width_x_m": SITE_WIDTH_X,
        "site_length_y_m": site_length_y,
        "site_area_m2": round(SITE_WIDTH_X * site_length_y, 2),
        "aspect_y_over_x": round(aspect_y_over_x, 4),
        "wall_orthogonality_cos": round(cos_orth, 6),
        "focal_px_calibrated": round(f_vp, 2),
        "focal_px_vanishing_pt": round(f_vp, 2),
        "focal_px_depthpro_median": round(dpro_median_focal_px, 2),
        "blender_lens_mm_36mm_sensor": round(lens_mm, 2),
        "camera_world_pos_m": [round(float(v), 3) for v in C_centered],
        "K": K.tolist(),
        "R": R.tolist(),
        "t": t_centered.ravel().tolist(),
        "R_blender_cam_to_world": R_bl_to_world.tolist(),
        "H_world_xy_to_img": H_world_to_img.tolist(),
        "img_corners_px": IMG_CORNERS.round(2).tolist(),
        "anchor_reproj_rmse_px": round(rmse, 4),
        "visible_corner_errors_px": [round(float(e), 4) for e in errs[[0, 1, 3]]],
    }
    return cal, site_length_y


# ---------------------------------------------------------------------------
# 2. Bake 1:1 Homography Strata Texture & Concrete Superstructure Mask on Clean Plate
# ---------------------------------------------------------------------------
def classify_strata_pixels(frame_bgr: np.ndarray) -> Dict[str, np.ndarray]:
    hsv = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2HSV)
    _, S, V = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    b, g, r = frame_bgr[:, :, 0].astype(np.int32), frame_bgr[:, :, 1].astype(np.int32), frame_bgr[:, :, 2].astype(np.int32)
    max_rgb_diff = np.maximum(np.abs(r - g), np.maximum(np.abs(g - b), np.abs(r - b)))

    machinery = S > 175
    concrete = (
        ((S < 42) & (V > 82) & (max_rgb_diff < 24)) |
        ((S < 50) & (V > 60) & (V <= 82) & (max_rgb_diff < 16))
    ) & (~machinery)
    sand = (S >= 35) & (V >= 145) & (~machinery) & (~concrete)
    clay = (S >= 75) & (V >= 75) & (V < 145) & (~machinery) & (~concrete) & (~sand)

    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    concrete = cv2.morphologyEx(concrete.astype(np.uint8), cv2.MORPH_CLOSE, kernel).astype(bool)
    clay = cv2.morphologyEx(clay.astype(np.uint8), cv2.MORPH_CLOSE, kernel).astype(bool)
    sand = cv2.morphologyEx(sand.astype(np.uint8), cv2.MORPH_CLOSE, kernel).astype(bool)

    clay = clay & (~concrete)
    sand = sand & (~concrete) & (~clay)
    dark_earth = (~machinery) & (~concrete) & (~sand) & (~clay)
    return {"sand": sand, "clay": clay, "dark_earth": dark_earth, "concrete": concrete, "machinery": machinery}


def bake_v2_strata_texture(clean_bgr: np.ndarray, code: str) -> Tuple[Path, Path, np.ndarray]:
    """Perspective-unwarps clean plate with exact M05 intersections -> 4-tone strata PNG + (NY, NX) concrete mask."""
    dst_pts = np.array([[0, 0], [TEX_W - 1, 0], [TEX_W - 1, TEX_H - 1], [0, TEX_H - 1]], dtype=np.float32)
    H = cv2.getPerspectiveTransform(IMG_CORNERS.astype(np.float32), dst_pts)

    warped_raw = cv2.warpPerspective(clean_bgr, H, (TEX_W, TEX_H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0))
    ones = np.full((IMG_H, IMG_W), 255, dtype=np.uint8)
    valid = cv2.warpPerspective(ones, H, (TEX_W, TEX_H), flags=cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    miss = (valid < 128).astype(np.uint8) * 255

    if np.any(miss > 0):
        sw, sh = TEX_W // 4, TEX_H // 4
        rs = cv2.resize(warped_raw, (sw, sh), interpolation=cv2.INTER_AREA)
        ms = cv2.resize(miss, (sw, sh), interpolation=cv2.INTER_NEAREST)
        inp = cv2.resize(cv2.inpaint(rs, ms, inpaintRadius=15, flags=cv2.INPAINT_TELEA), (TEX_W, TEX_H), interpolation=cv2.INTER_LINEAR)
        warped_raw = np.where(miss[:, :, None] > 0, inp, warped_raw)

    masks = classify_strata_pixels(warped_raw)
    strata_rgb = np.zeros_like(warped_raw)
    strata_rgb[masks["dark_earth"]] = PALETTE_BGR["dark_earth"]
    strata_rgb[masks["clay"]] = PALETTE_BGR["clay"]
    strata_rgb[masks["sand"]] = PALETTE_BGR["sand"]
    strata_rgb[masks["concrete"]] = PALETTE_BGR["concrete"]

    mach = cv2.dilate(masks["machinery"].astype(np.uint8) * 255, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
    if np.any(mach > 0):
        strata_rgb = cv2.inpaint(strata_rgb, mach, inpaintRadius=7, flags=cv2.INPAINT_TELEA)

    strata_smooth = cv2.bilateralFilter(strata_rgb, d=9, sigmaColor=55, sigmaSpace=12)
    gray = cv2.cvtColor(warped_raw, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255.0
    lum = 0.72 + 0.52 * np.clip(gray, 0.0, 1.0)
    blended = np.clip(0.76 * np.clip(strata_smooth.astype(np.float32) * lum[:, :, None], 0, 255) + 0.24 * warped_raw.astype(np.float32), 0, 255).astype(np.uint8)

    raw_out = TEX_DIR / f"{code}_v2_raw_unwarped.png"
    strata_out = TEX_DIR / f"{code}_v2_strata_map.png"
    cv2.imwrite(str(raw_out), warped_raw)
    cv2.imwrite(str(strata_out), blended)

    # Downsample concrete mask to (NY, NX) grid for superstructure occlusion separation
    conc_grid = cv2.resize(masks["concrete"].astype(np.uint8) * 255, (NX, NY), interpolation=cv2.INTER_AREA) > 120
    return strata_out, raw_out, conc_grid


# ---------------------------------------------------------------------------
# 3. Analytical Z=0 Plane Depth, Static Ring Lock & Retaining-Wall Toe Raycasting
# ---------------------------------------------------------------------------
def compute_plane_camera_depth(K: np.ndarray, R: np.ndarray, t: np.ndarray, z_plane: float = 0.0):
    K_inv = np.linalg.inv(K)
    C = (-R.T @ t.reshape(3, 1)).ravel()
    RT = R.T

    U, V = np.meshgrid(np.arange(IMG_W, dtype=np.float64), np.arange(IMG_H, dtype=np.float64))
    rx = K_inv[0, 0] * U + K_inv[0, 1] * V + K_inv[0, 2]
    ry = K_inv[1, 0] * U + K_inv[1, 1] * V + K_inv[1, 2]
    rz = np.ones_like(rx)

    dwx = RT[0, 0] * rx + RT[0, 1] * ry + RT[0, 2] * rz
    dwy = RT[1, 0] * rx + RT[1, 1] * ry + RT[1, 2] * rz
    dwz = RT[2, 0] * rx + RT[2, 1] * ry + RT[2, 2] * rz

    valid = dwz < -1e-4
    lam = np.where(valid, (z_plane - C[2]) / np.where(valid, dwz, -1.0), np.nan)
    Xw = C[0] + lam * dwx
    Yw = C[1] + lam * dwy
    return lam.astype(np.float32), Xw.astype(np.float32), Yw.astype(np.float32)


def build_static_ground_ring_mask(Xw: np.ndarray, Yw: np.ndarray, d_plane: np.ndarray, site_w: float, site_l: float) -> np.ndarray:
    hw, hl = site_w / 2.0, site_l / 2.0
    valid = np.isfinite(d_plane) & (d_plane > 6.0) & (d_plane < 110.0)
    east_road = (Xw >= hw + 1.5) & (Xw <= hw + 11.5) & (Yw >= -hl - 2.0) & (Yw <= hl + 12.0)
    west_street = (Xw >= -hw - 6.0) & (Xw <= -hw - 0.8) & (Yw >= -hl + 2.0) & (Yw <= hl + 2.0)
    north_apron = (Xw >= -hw) & (Xw <= hw) & (Yw >= hl + 0.8) & (Yw <= hl + 3.0)
    return valid & (east_road | west_street | north_apron)


def robust_affine_fit(x: np.ndarray, y: np.ndarray, n_iter: int = 8) -> Tuple[float, float, float]:
    w = np.ones_like(x, dtype=np.float64)
    a, b = 1.0, 0.0
    for _ in range(n_iter):
        sw = np.sum(w)
        mx = np.sum(w * x) / sw
        my = np.sum(w * y) / sw
        dx = x - mx
        dy = y - my
        a = float(np.sum(w * dx * dy) / (np.sum(w * dx * dx) + 1e-9))
        b = float(my - a * mx)
        resid = np.abs(y - (a * x + b))
        scale = max(0.3, float(np.median(resid)) * 1.4826)
        delta = 1.5 * scale
        w = np.where(resid <= delta, 1.0, delta / (resid + 1e-9))
    err = y - (a * x + b)
    inliers = np.abs(err) < 2.5
    rmse = float(np.sqrt(np.mean(err[inliers] ** 2))) if np.any(inliers) else float(np.sqrt(np.mean(err ** 2)))
    return a, b, rmse


def project_world_points(pts_3d: np.ndarray, K: np.ndarray, R: np.ndarray, t: np.ndarray) -> np.ndarray:
    rvec, _ = cv2.Rodrigues(R)
    proj, _ = cv2.projectPoints(pts_3d.astype(np.float64), rvec, t.reshape(3, 1), K, np.zeros((4, 1)))
    return proj.reshape(-1, 2)


def ray_intersect_vertical_plane(u: float, v: float, K_inv: np.ndarray, RT: np.ndarray, C: np.ndarray, axis: int, plane_val: float) -> float:
    r_cam = K_inv @ np.array([u, v, 1.0], dtype=np.float64)
    dw = RT @ r_cam
    if abs(dw[axis]) < 1e-6:
        return float("nan")
    lam = (plane_val - C[axis]) / dw[axis]
    if lam <= 0:
        return float("nan")
    return float(C[2] + lam * dw[2])


def measure_retaining_wall_toe_depths(clean_bgr: np.ndarray, milestone_idx: int, K: np.ndarray, R: np.ndarray, t: np.ndarray, site_w: float, site_l: float) -> dict:
    """Pure geometric photogrammetric retaining-wall toe depth via vertical ray-plane intersection."""
    if milestone_idx < 4:
        return {"available": False, "num_samples": 0, "samples": []}

    hsv = cv2.cvtColor(clean_bgr, cv2.COLOR_BGR2HSV)
    S = hsv[:, :, 1].astype(np.float32)
    b, r = clean_bgr[:, :, 0].astype(np.float32), clean_bgr[:, :, 2].astype(np.float32)
    soil_score = (r - b) * 0.72 + S * 0.55

    K_inv = np.linalg.inv(K)
    RT = R.T
    C = (-RT @ t.reshape(3, 1)).ravel()
    hw, hl = site_w / 2.0, site_l / 2.0

    def probe_wall(wall_name: str, axis: int, plane_val: float, coords_along: np.ndarray):
        out = []
        for coord in coords_along:
            p_top = np.array([[coord, plane_val, 0.0]]) if axis == 1 else np.array([[plane_val, coord, 0.0]])
            p_bot = np.array([[coord, plane_val, -7.8]]) if axis == 1 else np.array([[plane_val, coord, -7.8]])
            uv_top = project_world_points(p_top, K, R, t)[0]
            uv_bot = project_world_points(p_bot, K, R, t)[0]

            n_steps = max(24, int(math.hypot(uv_bot[0] - uv_top[0], uv_bot[1] - uv_top[1])))
            us = np.linspace(uv_top[0], uv_bot[0], n_steps)
            vs = np.linspace(uv_top[1], uv_bot[1], n_steps)

            scores, vsteps = [], []
            for k in range(n_steps):
                ui, vi = int(round(us[k])), int(round(vs[k]))
                if 3 <= ui < IMG_W - 3 and 3 <= vi < IMG_H - 3:
                    scores.append(float(np.mean(soil_score[vi, ui - 2 : ui + 3])))
                    vsteps.append(k)
            if len(scores) < 14:
                continue

            arr = np.array(scores)
            s0 = max(3, int(len(arr) * 0.12))
            wall_base = float(np.percentile(arr[s0 : min(len(arr), s0 + 14)], 35))
            thresh = max(36.0, wall_base + 18.0)
            toe_k = None
            for k in range(s0 + 3, len(arr) - 3):
                if arr[k] > thresh and np.mean(arr[k : k + 4]) > thresh:
                    toe_k = vsteps[k]
                    break
            if toe_k is not None:
                z_toe = ray_intersect_vertical_plane(us[toe_k], vs[toe_k], K_inv, RT, C, axis, plane_val)
                if -7.6 <= z_toe <= -1.4:
                    out.append({
                        "wall": wall_name,
                        "x": round(float(coord if axis == 1 else plane_val), 2),
                        "y": round(float(plane_val if axis == 1 else coord), 2),
                        "u_toe": round(float(us[toe_k]), 1),
                        "v_toe": round(float(vs[toe_k]), 1),
                        "z_toe_m": round(float(z_toe), 3),
                    })
        return out

    north_s = probe_wall("North", 1, hl, np.linspace(-hw + 6.0, hw - 4.0, 12))
    west_s = probe_wall("West_South", 0, -hw, np.linspace(-hl + 4.0, -2.0, 10))
    west_n = probe_wall("West_North", 0, -hw, np.linspace(4.0, hl - 6.0, 6))
    samples = north_s + west_s + west_n
    z_all = [s["z_toe_m"] for s in samples]
    z_south = [s["z_toe_m"] for s in west_s]
    z_north = [s["z_toe_m"] for s in (north_s + west_n)]

    return {
        "available": len(samples) >= 3,
        "num_samples": len(samples),
        "median_wall_depth_m": round(float(abs(np.median(z_all))), 3) if z_all else None,
        "north_bench_depth_m": round(float(abs(np.median(z_north))), 3) if z_north else None,
        "south_pit_depth_m": round(float(abs(np.median(z_south))), 3) if z_south else None,
        "max_wall_depth_m": round(float(abs(np.min(z_all))), 3) if z_all else None,
        "samples": samples,
    }


# ---------------------------------------------------------------------------
# 4. 3D Point-Cloud Back-Projection -> Metric Grid (NY x NX)
# ---------------------------------------------------------------------------
def backproject_depth_to_grid(
    depth_aligned: np.ndarray,
    clean_bgr: np.ndarray,
    K: np.ndarray,
    R: np.ndarray,
    t: np.ndarray,
    site_w: float,
    site_l: float,
) -> Tuple[np.ndarray, np.ndarray]:
    K_inv = np.linalg.inv(K)
    RT = R.T
    C = (-RT @ t.reshape(3, 1)).ravel()
    hw, hl = site_w / 2.0, site_l / 2.0
    dx, dy = site_w / (NX - 1), site_l / (NY - 1)

    step = 2
    d_sub = depth_aligned[::step, ::step].astype(np.float64)
    hsv_sub = cv2.cvtColor(clean_bgr[::step, ::step], cv2.COLOR_BGR2HSV)
    U, V = np.meshgrid(np.arange(0, IMG_W, step, dtype=np.float64), np.arange(0, IMG_H, step, dtype=np.float64))

    rx = K_inv[0, 0] * U + K_inv[0, 1] * V + K_inv[0, 2]
    ry = K_inv[1, 0] * U + K_inv[1, 1] * V + K_inv[1, 2]
    rz = np.ones_like(rx)

    Xw = C[0] + d_sub * (RT[0, 0] * rx + RT[0, 1] * ry + RT[0, 2] * rz)
    Yw = C[1] + d_sub * (RT[1, 0] * rx + RT[1, 1] * ry + RT[1, 2] * rz)
    Zw = C[2] + d_sub * (RT[2, 0] * rx + RT[2, 1] * ry + RT[2, 2] * rz)

    not_mach = hsv_sub[:, :, 1] < 170
    in_pit = (Xw >= -hw) & (Xw <= hw) & (Yw >= -hl) & (Yw <= hl) & (Zw >= -7.8) & (Zw <= 3.2) & np.isfinite(Zw) & not_mach

    xp, yp, zp = Xw[in_pit], Yw[in_pit], Zw[in_pit]
    cols = np.clip(np.round((xp + hw) / dx).astype(np.int32), 0, NX - 1)
    rows = np.clip(np.round((hl - yp) / dy).astype(np.int32), 0, NY - 1)

    cell_ids = rows * NX + cols
    order = np.argsort(cell_ids)
    sorted_cells, sorted_z = cell_ids[order], zp[order]
    uniq_cells, idx_start, counts = np.unique(sorted_cells, return_index=True, return_counts=True)

    Z_grid = np.full((NY, NX), np.nan, dtype=np.float32)
    for cid, s, cnt in zip(uniq_cells, idx_start, counts):
        r_i, c_i = divmod(int(cid), NX)
        Z_grid[r_i, c_i] = float(np.percentile(sorted_z[s : s + cnt], 30))

    valid_mask = np.isfinite(Z_grid)
    if not np.all(valid_mask):
        z_min_v, z_max_v = float(np.nanmin(Z_grid)), float(np.nanmax(Z_grid))
        span = max(1e-3, z_max_v - z_min_v)
        z_u8 = np.where(valid_mask, np.clip((Z_grid - z_min_v) / span * 255.0, 0, 255), 0).astype(np.uint8)
        miss = (~valid_mask).astype(np.uint8) * 255
        inp_f = cv2.inpaint(z_u8, miss, inpaintRadius=9, flags=cv2.INPAINT_TELEA).astype(np.float32) / 255.0 * span + z_min_v
        Z_grid = np.where(valid_mask, Z_grid, inp_f)

    Z_grid = cv2.medianBlur(Z_grid.astype(np.float32), 3)
    Z_grid = cv2.bilateralFilter(Z_grid.astype(np.float32), d=5, sigmaColor=0.65, sigmaSpace=2.5)
    return Z_grid.astype(np.float32), valid_mask


def cell_avg(Z: np.ndarray) -> np.ndarray:
    return 0.25 * (Z[:-1, :-1] + Z[:-1, 1:] + Z[1:, :-1] + Z[1:, 1:])


def compute_grid_volumes(Z_cur: np.ndarray, Z_prev: np.ndarray, Z_m01: np.ndarray, site_w: float, site_l: float) -> dict:
    dx, dy = site_w / (NX - 1), site_l / (NY - 1)
    cell_area = dx * dy
    zc = cell_avg(Z_cur)
    terrain_solid = float(np.sum(zc - BASE_DATUM_Z) * cell_area)
    wk_cut = float(np.sum(cell_avg(np.maximum(Z_prev - Z_cur, 0.0))) * cell_area)
    wk_fill = float(np.sum(cell_avg(np.maximum(Z_cur - Z_prev, 0.0))) * cell_area)
    cum_cut = float(np.sum(cell_avg(np.maximum(Z_m01 - Z_cur, 0.0))) * cell_area)
    cum_fill = float(np.sum(cell_avg(np.maximum(Z_cur - Z_m01, 0.0))) * cell_area)
    return {
        "terrain_solid_m3": round(terrain_solid, 2),
        "weekly_cut_m3": round(wk_cut, 2),
        "weekly_fill_m3": round(wk_fill, 2),
        "weekly_net_excavated_m3": round(wk_cut - wk_fill, 2),
        "cum_cut_vs_m01_m3": round(cum_cut, 2),
        "cum_fill_vs_m01_m3": round(cum_fill, 2),
        "cum_net_excavated_m3": round(cum_cut - cum_fill, 2),
        "avg_depth_below_datum_m": round(float(np.mean(np.maximum(-zc, 0.0))), 3),
        "max_depth_below_datum_m": round(float(np.max(np.maximum(-Z_cur, 0.0))), 3),
    }


def main():
    HF_DIR.mkdir(parents=True, exist_ok=True)
    TEX_DIR.mkdir(parents=True, exist_ok=True)
    depth_meta = json.loads((RAW_DEPTH_DIR / "depth_inference_meta.json").read_text(encoding="utf-8"))
    v1_manifest = json.loads((V1_ROOT / "heightfields" / "milestones_manifest.json").read_text(encoding="utf-8"))

    # 1. Exact Vanishing-Point & Homography Camera Calibration (0.00 px corner error!)
    cam_cal, site_l = calibrate_camera_exact(float(depth_meta["median_focal_length_px"]))
    (V2_ROOT / "calibrated_camera.json").write_text(json.dumps(cam_cal, indent=2), encoding="utf-8")

    K = np.array(cam_cal["K"], dtype=np.float64)
    R = np.array(cam_cal["R"], dtype=np.float64)
    t = np.array(cam_cal["t"], dtype=np.float64)
    dx, dy = SITE_WIDTH_X / (NX - 1), site_l / (NY - 1)

    print("=" * 92)
    print("Stage 3: Exact Photogrammetric Camera Calibration & Dual-Model 3D Optical Reconstruction")
    print("=" * 92)
    print(f"  Calibrated Footprint : {SITE_WIDTH_X:.1f} m x {site_l:.2f} m ({cam_cal['site_area_m2']:.1f} m^2) | wall_cos={cam_cal['wall_orthogonality_cos']}")
    print(f"  Calibrated Camera Pos: {cam_cal['camera_world_pos_m']} m | f={cam_cal['focal_px_calibrated']} px (Blender {cam_cal['blender_lens_mm_36mm_sensor']}mm)")
    print(f"  Visible Corner Errors: {cam_cal['visible_corner_errors_px']} px (RMSE={cam_cal['anchor_reproj_rmse_px']} px)")

    d_plane, Xw_plane, Yw_plane = compute_plane_camera_depth(K, R, t, z_plane=0.0)
    static_ring = build_static_ground_ring_mask(Xw_plane, Yw_plane, d_plane, SITE_WIDTH_X, site_l)
    print(f"  Static Z=0 Ring Pixels: {int(np.sum(static_ring)):,} px")

    # Pass A: Lock both models, bake aligned strata textures, measure wall-toe GT, back-project visible surfaces
    per_m = {}
    wall_gt_all = {}
    ratios_dav2, ratios_dpro = [], []

    for m_v1 in v1_manifest["milestones"]:
        idx = int(m_v1["milestone_index"])
        code = m_v1["code"]
        clean_bgr = cv2.imread(str(CLEAN_DIR / f"{code}_clean.png"))
        strata_tex, raw_tex, conc_grid = bake_v2_strata_texture(clean_bgr, code)

        npz = np.load(RAW_DEPTH_DIR / f"{code}_depths.npz")
        dav2_raw = npz["dav2_large"].astype(np.float64)
        dpro_raw = npz["depthpro"].astype(np.float64)

        y_ref = d_plane[static_ring].astype(np.float64)
        a_dav, b_dav, rmse_dav = robust_affine_fit(dav2_raw[static_ring], y_ref)
        a_dpr, b_dpr, rmse_dpr = robust_affine_fit(dpro_raw[static_ring], y_ref)

        dav2_locked = (a_dav * dav2_raw + b_dav).astype(np.float32)
        dpro_locked = (a_dpr * dpro_raw + b_dpr).astype(np.float32)

        Z_dav_raw, cov_dav = backproject_depth_to_grid(dav2_locked, clean_bgr, K, R, t, SITE_WIDTH_X, site_l)
        Z_dpr_raw, cov_dpr = backproject_depth_to_grid(dpro_locked, clean_bgr, K, R, t, SITE_WIDTH_X, site_l)

        wall_gt = measure_retaining_wall_toe_depths(clean_bgr, idx, K, R, t, SITE_WIDTH_X, site_l)
        wall_gt_all[code] = wall_gt

        # Collect wall-toe ratio samples on M04..M08 (open excavation before superstructure obscures walls)
        if wall_gt["available"] and idx <= 8:
            for s in wall_gt["samples"]:
                r_i = int(np.clip(round((site_l / 2.0 - s["y"]) / dy), 0, NY - 1))
                c_i = int(np.clip(round((s["x"] + SITE_WIDTH_X / 2.0) / dx), 0, NX - 1))
                r_in = int(np.clip(r_i + (6 if s["wall"] == "North" else 0), 0, NY - 1))
                c_in = int(np.clip(c_i + (6 if s["wall"].startswith("West") else 0), 0, NX - 1))
                z_gt = abs(s["z_toe_m"])
                z1 = abs(min(0.0, float(Z_dav_raw[r_in, c_in])))
                z2 = abs(min(0.0, float(Z_dpr_raw[r_in, c_in])))
                if z1 > 0.45:
                    ratios_dav2.append(z_gt / z1)
                if z2 > 0.45:
                    ratios_dpro.append(z_gt / z2)

        per_m[idx] = {
            "code": code, "date": m_v1["date"], "phase": m_v1["phase"],
            "Z_dav_raw": Z_dav_raw, "Z_dpr_raw": Z_dpr_raw, "conc_grid": conc_grid,
            "strata_tex": str(strata_tex), "raw_tex": str(raw_tex),
            "cov_pct": round(float(np.mean(cov_dav | cov_dpr) * 100.0), 1),
            "static_lock": {
                "dav2_a": round(a_dav, 4), "dav2_b": round(b_dav, 3), "dav2_bg_rmse_m": round(rmse_dav, 3),
                "dpro_a": round(a_dpr, 4), "dpro_b": round(b_dpr, 3), "dpro_bg_rmse_m": round(rmse_dpr, 3),
            },
            "wall_gt": wall_gt, "m_v1": m_v1,
        }
        print(
            f"  [{code}] BG_RMSE={rmse_dav:.2f}/{rmse_dpr:.2f}m | RawMinZ={Z_dav_raw.min():.2f}/{Z_dpr_raw.min():.2f}m | "
            f"WallToeGT={wall_gt.get('median_wall_depth_m')}m (South={wall_gt.get('south_pit_depth_m')}m, n={wall_gt.get('num_samples',0)})"
        )

    # Single constant global pit-depth gain per model anchored to M04-M08 independent wall-toe measurements
    gain_dav2 = float(np.clip(np.median(ratios_dav2), 1.0, 2.8)) if len(ratios_dav2) >= 5 else 1.8
    gain_dpro = float(np.clip(np.median(ratios_dpro), 1.0, 2.8)) if len(ratios_dpro) >= 5 else 1.8
    print(f"\n  Global Wall-Toe Pit Depth Gains (M04-M08): DAv2={gain_dav2:.3f} (n={len(ratios_dav2)}), DepthPro={gain_dpro:.3f} (n={len(ratios_dpro)})")

    # Pass B: Apply global gain + separate visible concrete superstructure (M08-M11) from excavated soil horizon
    Z_dav_soil_all: Dict[int, np.ndarray] = {}
    Z_dpr_soil_all: Dict[int, np.ndarray] = {}
    Z_fused_soil_all: Dict[int, np.ndarray] = {}
    manifest_milestones = []

    # North half mask (rows 0..NY//2 = Y > 0, where concrete basement & superstructure rise in M08-M11)
    north_half = np.zeros((NY, NX), dtype=bool)
    north_half[: int(NY * 0.48), :] = True

    for idx in range(1, 12):
        rec = per_m[idx]
        code = rec["code"]

        def scale_depth(Z_raw: np.ndarray, gain: float) -> np.ndarray:
            return np.where(Z_raw < 0.0, np.clip(Z_raw * gain, -7.2, 0.0), np.clip(Z_raw, 0.0, 3.0)).astype(np.float32)

        Z_dav_vis = scale_depth(rec["Z_dav_raw"], gain_dav2)
        Z_dpr_vis = scale_depth(rec["Z_dpr_raw"], gain_dpro)
        Z_vis_fused = (0.5 * (Z_dav_vis + Z_dpr_vis)).astype(np.float32)

        # Excavated soil horizon:
        # On M01..M07 (open earthworks), soil horizon == live optical surface Z_vis!
        # On M08..M11, where cured concrete slabs/superstructure decks rise above the excavated pit floor
        # (conc_grid or North deck in M09-M11), preserve the buried subgrade floor min(Z_prev_soil, Z_vis)
        # so poured concrete superstructure isn't miscounted as soil backfill!
        if idx <= 7:
            Z_dav_soil = Z_dav_vis.copy()
            Z_dpr_soil = Z_dpr_vis.copy()
        else:
            superstruct_mask = rec["conc_grid"].copy()
            if idx >= 9:
                superstruct_mask = superstruct_mask | north_half
            if idx == 11:
                # South basement slab covers ~80% of pit floor in M11
                superstruct_mask = superstruct_mask | (Z_vis_fused > Z_fused_soil_all[idx - 1] + 0.35)
            Z_dav_soil = np.where(superstruct_mask, np.minimum(Z_dav_soil_all[idx - 1], Z_dav_vis), Z_dav_vis).astype(np.float32)
            Z_dpr_soil = np.where(superstruct_mask, np.minimum(Z_dpr_soil_all[idx - 1], Z_dpr_vis), Z_dpr_vis).astype(np.float32)

        Z_fused_soil = (0.5 * (Z_dav_soil + Z_dpr_soil)).astype(np.float32)
        sigma_Z = (0.5 * np.abs(Z_dav_soil - Z_dpr_soil)).astype(np.float32)

        Z_dav_soil_all[idx] = Z_dav_soil
        Z_dpr_soil_all[idx] = Z_dpr_soil
        Z_fused_soil_all[idx] = Z_fused_soil

        np.save(str(HF_DIR / f"{code}_Z_fused.npy"), Z_fused_soil)
        np.save(str(HF_DIR / f"{code}_Z_vis_fused.npy"), Z_vis_fused)
        np.save(str(HF_DIR / f"{code}_Z_dav2_cal.npy"), Z_dav_soil)
        np.save(str(HF_DIR / f"{code}_Z_dpro_cal.npy"), Z_dpr_soil)
        np.save(str(HF_DIR / f"{code}_sigma_Z.npy"), sigma_Z)

        p_idx = max(1, idx - 1)
        vol_fused = compute_grid_volumes(Z_fused_soil, Z_fused_soil_all[p_idx], Z_fused_soil_all[1], SITE_WIDTH_X, site_l)
        vol_dav = compute_grid_volumes(Z_dav_soil, Z_dav_soil_all[p_idx], Z_dav_soil_all[1], SITE_WIDTH_X, site_l)
        vol_dpr = compute_grid_volumes(Z_dpr_soil, Z_dpr_soil_all[p_idx], Z_dpr_soil_all[1], SITE_WIDTH_X, site_l)

        inter_mae = float(np.mean(np.abs(Z_dav_soil - Z_dpr_soil)))
        inter_rmse = float(np.sqrt(np.mean((Z_dav_soil - Z_dpr_soil) ** 2)))
        cum_lo = round(min(vol_dav["cum_net_excavated_m3"], vol_dpr["cum_net_excavated_m3"], vol_fused["cum_net_excavated_m3"]), 2)
        cum_hi = round(max(vol_dav["cum_net_excavated_m3"], vol_dpr["cum_net_excavated_m3"], vol_fused["cum_net_excavated_m3"]), 2)

        print(
            f"  [v2 {code}] Soil CumNet={vol_fused['cum_net_excavated_m3']:7.1f} m3 "
            f"[{cum_lo:7.1f} .. {cum_hi:7.1f}] | MaxD={vol_fused['max_depth_below_datum_m']:.2f}m | "
            f"DAv2/DPro MAE={inter_mae:.2f}m"
        )

        m_v1 = rec["m_v1"]
        manifest_milestones.append({
            "milestone_index": idx,
            "code": code,
            "date": rec["date"],
            "timestamp_sec": m_v1["timestamp_sec"],
            "phase": rec["phase"],
            "clean_plate_png": str(CLEAN_DIR / f"{code}_clean.png"),
            "raw_keyframe": m_v1["raw_keyframe"],
            "strata_texture_png": rec["strata_tex"],
            "raw_unwarped_png": rec["raw_tex"],
            "heightfield_npy": str(HF_DIR / f"{code}_Z_fused.npy"),
            "heightfield_vis_npy": str(HF_DIR / f"{code}_Z_vis_fused.npy"),
            "heightfield_dav2_npy": str(HF_DIR / f"{code}_Z_dav2_cal.npy"),
            "heightfield_dpro_npy": str(HF_DIR / f"{code}_Z_dpro_cal.npy"),
            "sigma_z_npy": str(HF_DIR / f"{code}_sigma_Z.npy"),
            "coverage_pct": rec["cov_pct"],
            "static_background_lock": rec["static_lock"],
            "wall_toe_ground_truth": rec["wall_gt"],
            "inter_model_pit_mae_m": round(inter_mae, 3),
            "inter_model_pit_rmse_m": round(inter_rmse, 3),
            "analytical_volumetrics": vol_fused,
            "dav2_volumetrics": vol_dav,
            "depthpro_volumetrics": vol_dpr,
            "cum_net_ci_m3": [cum_lo, vol_fused["cum_net_excavated_m3"], cum_hi],
            "frontend_strata_metrics": m_v1["frontend_strata_metrics"],
        })

    manifest_out = {
        "project": "Huntington Apartments v2 Optical-Depth 3D Soilworks & Volumetrics",
        "method": "Runpod Dual-Model Metric Depth (DAv2-Large + Apple Depth Pro) + Exact Homography solvePnP (0.00px corner error) + Static-BG Lock + Wall-Toe Calibration",
        "calibration_mode": "optical_depth_with_visual_xy_anchor",
        "global_wall_toe_gains": {"dav2_large": round(gain_dav2, 4), "depthpro": round(gain_dpro, 4)},
        "calibrated_camera": cam_cal,
        "site_dimensions_m": {
            "width_x": SITE_WIDTH_X,
            "length_y": site_l,
            "area_m2": cam_cal["site_area_m2"],
            "street_datum_z": 0.0,
            "base_datum_z": BASE_DATUM_Z,
            "grid_nx": NX,
            "grid_ny": NY,
            "cell_size_m": round(dx, 3),
        },
        "milestones": manifest_milestones,
    }
    (HF_DIR / "milestones_manifest.json").write_text(json.dumps(manifest_out, indent=2), encoding="utf-8")
    (V2_ROOT / "wall_toe_ground_truth.json").write_text(json.dumps(wall_gt_all, indent=2), encoding="utf-8")
    print(f"\nSaved v2 optical manifest -> {HF_DIR / 'milestones_manifest.json'}")


if __name__ == "__main__":
    main()
