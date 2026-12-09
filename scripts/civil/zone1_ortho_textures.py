"""
Plan 2 — Stage 1: Zone 1 (civil) Dual-Camera Orthomosaic & 4-Tone Soil Strata Baker
-----------------------------------------------------------------------------------
Generates UV-aligned 1024x1024 top-down textures over the exact calibrated world
footprint X in [-26.0, +18.0] m, Y in [-16.0, +28.0] m for milestones W01..W09:
  - blender_soilworks/civil/textures/WXX_dual_ortho_photo.png
      3D perspective back-projection fusing cam1 + cam2 clean plates (cam2 oak
      canopy automatically masked out).
  - blender_soilworks/civil/textures/WXX_soil_strata_map.png
      Huntington-matched 4-tone geotechnical soil strata classification
      (Yellow Sand Subgrade, Terracotta Cut Clay, Dark Earth Topsoil,
      Light Caliche/Aggregate) guided by optical LAB/HSV + metric depth Z.

UV Convention (matches zone1_blender_mcp_lib.py):
  - Image pixel col px=0..1023 -> u=0..1 -> X = x_min..x_max (-26..+18 m)
  - Image pixel row py=0..1023 -> v=1..0 -> Y = y_max..y_min (+28..-16 m)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "scripts" / "civil"))

from benchmark_zone1_dual_depth import canopy_mask_cam2

OPT_ROOT = PROJECT_ROOT / "blender_soilworks" / "civil_dual_optical"
CLEAN_DIR = OPT_ROOT / "clean_plates"
VEH_DIR = OPT_ROOT / "vehicle_masks"
CAL_PATH = OPT_ROOT / "calibration" / "calibrated_cameras.json"
HF_DIR = OPT_ROOT / "heightfields"
MANIFEST_PATH = HF_DIR / "milestones_manifest.json"

OUT_TEX_DIR = PROJECT_ROOT / "blender_soilworks" / "civil" / "textures"
TEX_SIZE = 1024

# Huntington 4-Tone Geotechnical Earthworks Palette (BGR for OpenCV)
PALETTE_BGR = {
    "sand": np.array([63, 208, 244], dtype=np.float32),       # #F4D03F Yellow Sand Subgrade
    "clay": np.array([0, 84, 211], dtype=np.float32),         # #D35400 Terracotta Cut Clay
    "topsoil": np.array([55, 64, 93], dtype=np.float32),      # #5D4037 Dark Earth Topsoil
    "aggregate": np.array([189, 195, 199], dtype=np.float32), # #C7C3BD Light Caliche/Aggregate
}


def project_and_sample(
    Xw: np.ndarray,
    Yw: np.ndarray,
    Zw: np.ndarray,
    cam_cal: dict,
    img_bgr: np.ndarray,
    exclude_mask: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Project (H, W) world 3D surface into camera and bilinear-sample BGR + validity mask."""
    H_img, W_img = img_bgr.shape[:2]
    K = np.array(cam_cal["K"], dtype=np.float64)
    R = np.array(cam_cal["R"], dtype=np.float64)
    t = np.array(cam_cal["t"], dtype=np.float64).reshape(3)

    # Camera coordinates: Xc = R @ Xw + t
    Xc = R[0, 0] * Xw + R[0, 1] * Yw + R[0, 2] * Zw + t[0]
    Yc = R[1, 0] * Xw + R[1, 1] * Yw + R[1, 2] * Zw + t[1]
    Zc = R[2, 0] * Xw + R[2, 1] * Yw + R[2, 2] * Zw + t[2]

    in_front = Zc > 1.0
    Zc_safe = np.where(in_front, Zc, 1.0)
    u = (K[0, 0] * (Xc / Zc_safe) + K[0, 2]).astype(np.float32)
    v = (K[1, 1] * (Yc / Zc_safe) + K[1, 2]).astype(np.float32)

    valid = in_front & (u >= 1.0) & (u <= W_img - 2.0) & (v >= 1.0) & (v <= H_img - 2.0)

    sampled = cv2.remap(
        img_bgr,
        u,
        v,
        interpolation=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(0, 0, 0),
    )

    if exclude_mask is not None:
        excl_u8 = (exclude_mask.astype(np.uint8) * 255)
        excl_s = cv2.remap(
            excl_u8,
            u,
            v,
            interpolation=cv2.INTER_NEAREST,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=255,
        )
        valid &= (excl_s < 128)

    return sampled.astype(np.float32), valid


def classify_soil_strata(
    ortho_bgr: np.ndarray,
    Z_hi: np.ndarray,
    pit_hi: np.ndarray,
) -> np.ndarray:
    """
    Classify fused dual-cam orthomosaic + metric depth Z into Huntington's crisp
    4-tone soil strata map (Sand / Clay / Topsoil / Aggregate).
    """
    # Gentle pre-blur on ortho photo to suppress tire tracks and pixel grain
    smooth_bgr = cv2.bilateralFilter(ortho_bgr.astype(np.uint8), 9, 40, 40)
    hsv = cv2.cvtColor(smooth_bgr, cv2.COLOR_BGR2HSV).astype(np.float32)
    lab = cv2.cvtColor(smooth_bgr, cv2.COLOR_BGR2LAB).astype(np.float32)

    H = hsv[:, :, 0]
    S = hsv[:, :, 1]
    V = hsv[:, :, 2]
    L = lab[:, :, 0]
    A = lab[:, :, 1]  # > 128 reddish/terracotta
    B = lab[:, :, 2]  # > 128 warm yellow/sand

    # 4-class integer label map: 0=sand, 1=clay, 2=topsoil, 3=aggregate
    cls = np.zeros(ortho_bgr.shape[:2], dtype=np.uint8)

    gx = cv2.Sobel(Z_hi.astype(np.float32), cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(Z_hi.astype(np.float32), cv2.CV_32F, 0, 1, ksize=3)
    slope = np.hypot(gx, gy)

    # Inside active excavation pit:
    # Default = 0 (Yellow Sand Subgrade #F4D03F) matching Huntington's rich sandy pit floor
    # 1 = Terracotta Cut Clay (#D35400) on sloped benches, mid-depth cuts, and warmer/darker soil patches
    # 2 = Dark Earth Topsoil (#5D4037) on shallow dark earth / stripped topsoil pockets
    # 3 = Light Caliche/Aggregate (#C7C3BD) only on genuinely cool neutral grey gravel/concrete
    is_cool_grey = (B < 131.5) & (np.abs(A - 128.0) < 5.5) & (V > 148)
    is_dark_earth = (V < 105) | (L < 102)
    is_warm_clay = (
        (A > 130.5)
        | ((slope > 0.018) & (Z_hi < -0.06))
        | ((Z_hi < -0.08) & (Z_hi > -0.68) & (V < 185))
        | ((L < 152) & (B > 130.0))
    )

    cls[is_warm_clay] = 1
    cls[is_dark_earth] = 2
    cls[is_cool_grey] = 3

    # Deep pit floor (Z <= -0.80m): predominantly Yellow Sand Subgrade with clay streaks where darker/warmer
    deep = pit_hi & (Z_hi <= -0.80)
    cls[deep] = 0
    cls[deep & ((L < 150) | (A > 131.5) | (slope > 0.022))] = 1
    cls[deep & is_cool_grey & (L > 185)] = 3

    # Mid-bench cut walls: strong Terracotta Cut Clay
    steep_cut = pit_hi & (slope > 0.024) & (Z_hi < -0.08)
    cls[steep_cut] = 1

    # Shallow disturbed topsoil near pit rim (0 > Z > -0.25m)
    shallow_rim = pit_hi & (Z_hi > -0.25) & (L < 125)
    cls[shallow_rim] = 2

    # Undisturbed collar outside pit_mask: clean warm topsoil + light caliche/aggregate apron
    collar = ~pit_hi
    cls[collar] = 3
    cls[collar & ((V < 128) | (L < 125))] = 2
    cls[collar & (B > 136) & (V >= 128)] = 0

    # Clean morphological median filter to produce crisp vector-like strata regions
    cls = cv2.medianBlur(cls, 7)

    lut = np.stack([
        PALETTE_BGR["sand"],
        PALETTE_BGR["clay"],
        PALETTE_BGR["topsoil"],
        PALETTE_BGR["aggregate"],
    ], axis=0)
    out = lut[cls]

    # Subtle 1-pixel anti-aliasing + gentle natural shading from real ortho so benches read with 3D depth
    out = cv2.GaussianBlur(out, (3, 3), 0.7)
    shade = np.clip((L - 148.0) / 140.0, -0.20, 0.12)
    out = np.clip(out * (1.0 + 0.30 * shade[:, :, None]), 0, 255).astype(np.uint8)
    return out


def load_vehicle_tex_mask(code: str, cam: str) -> np.ndarray | None:
    """Load SAM 2.1 vehicle + cast-shadow texture exclusion mask if present (W07-W09)."""
    p = VEH_DIR / f"{code}_{cam}_vehicle_tex_mask.png"
    if not p.exists():
        return None
    m = cv2.imread(str(p), cv2.IMREAD_GRAYSCALE)
    return (m > 127) if m is not None else None


def backfill_double_occluded_with_w06(
    ortho_f32: np.ndarray,
    valid_any: np.ndarray,
    w06_ortho_u8: np.ndarray,
    w06_valid: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """
    Fill double-occluded vehicle footprints using LAB exposure-matched clean soil from W06,
    feathered seamlessly across hole boundaries. Returns (filled_u8, remaining_missing_mask).
    """
    cur_u8 = np.clip(ortho_f32, 0, 255).astype(np.uint8)
    miss = ~valid_any
    can_fill = miss & w06_valid
    if not np.any(can_fill):
        return cur_u8, miss

    cur_lab = cv2.cvtColor(cur_u8, cv2.COLOR_BGR2LAB).astype(np.float32)
    w06_lab = cv2.cvtColor(w06_ortho_u8, cv2.COLOR_BGR2LAB).astype(np.float32)

    out_f = ortho_f32.copy()
    k_ring = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (41, 41))
    k_dil = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))

    n_lbl, labels = cv2.connectedComponents(can_fill.astype(np.uint8), connectivity=8)
    for idx in range(1, n_lbl):
        hole = labels == idx
        ring = (cv2.dilate(hole.astype(np.uint8), k_ring) > 0) & valid_any & w06_valid
        if int(ring.sum()) >= 40:
            matched_lab = w06_lab.copy()
            for ch in range(3):
                mu_c = float(np.mean(cur_lab[:, :, ch][ring]))
                sd_c = float(np.std(cur_lab[:, :, ch][ring]))
                mu_6 = float(np.mean(w06_lab[:, :, ch][ring]))
                sd_6 = float(np.std(w06_lab[:, :, ch][ring]))
                ratio = float(np.clip(sd_c / max(sd_6, 2.0), 0.65, 1.40))
                matched_lab[:, :, ch] = np.clip((w06_lab[:, :, ch] - mu_6) * ratio + mu_c, 0.0, 255.0)
            matched_bgr = cv2.cvtColor(matched_lab.astype(np.uint8), cv2.COLOR_LAB2BGR).astype(np.float32)
        else:
            matched_bgr = w06_ortho_u8.astype(np.float32)

        # Feather 5 px outward from hole into valid ring for an invisible transition
        hole_dil = cv2.dilate(hole.astype(np.uint8), k_dil) > 0
        dist_in = cv2.distanceTransform(hole_dil.astype(np.uint8), cv2.DIST_L2, 5)
        alpha = np.clip(dist_in / 6.0, 0.0, 1.0)
        alpha[hole] = 1.0
        alpha[~hole_dil] = 0.0
        out_f = out_f * (1.0 - alpha[:, :, None]) + matched_bgr * alpha[:, :, None]

    rem_miss = miss & (~w06_valid)
    return np.clip(out_f, 0, 255).astype(np.uint8), rem_miss


def main() -> None:
    OUT_TEX_DIR.mkdir(parents=True, exist_ok=True)
    cal = json.loads(CAL_PATH.read_text(encoding="utf-8"))
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))

    bounds = cal["site_bounds_m"]
    gs = cal["grid_spec"]
    x_min, x_max = float(bounds["x_min"]), float(bounds["x_max"])
    y_min, y_max = float(bounds["y_min"]), float(bounds["y_max"])
    nx, ny = int(gs["nx"]), int(gs["ny"])

    cam1_cal = cal["cameras"]["cam1"]
    cam2_cal = cal["cameras"]["cam2"]

    pit_mask_master = np.load(HF_DIR / "pit_mask.npy").astype(np.float32)

    # Top-down pixel grid: col px -> x_min..x_max, row py -> y_max..y_min (top of PNG = +Y = v=1)
    xs_hi = np.linspace(x_min, x_max, TEX_SIZE, dtype=np.float64)
    ys_hi = np.linspace(y_max, y_min, TEX_SIZE, dtype=np.float64)
    Xw, Yw = np.meshgrid(xs_hi, ys_hi)

    # Grid index mapping for cv2.remap into (ny, nx) heightfield where row 0 = y_min, col 0 = x_min
    map_c = ((Xw - x_min) / (x_max - x_min) * (nx - 1)).astype(np.float32)
    map_r = ((Yw - y_min) / (y_max - y_min) * (ny - 1)).astype(np.float32)

    master_hi = cv2.remap(pit_mask_master, map_c, map_r, interpolation=cv2.INTER_NEAREST) > 0.5

    w06_ortho_cache: np.ndarray | None = None
    w06_valid_cache: np.ndarray | None = None

    print(f"Baking {len(manifest['milestones'])} dual-cam ortho & 4-tone strata textures ({TEX_SIZE}x{TEX_SIZE}) on {nx}x{ny} grid...")
    for ms in manifest["milestones"]:
        code = ms["code"]
        m_idx = int(ms["milestone_index"])
        Z = np.load(HF_DIR / f"{code}_fused_heightfield.npy").astype(np.float32)
        Z_hi = cv2.remap(Z, map_c, map_r, interpolation=cv2.INTER_LINEAR).astype(np.float64)

        wm_path = HF_DIR / f"pit_mask_{code}.npy"
        if wm_path.exists():
            wm = np.load(wm_path).astype(np.float32)
            pit_hi = cv2.remap(wm, map_c, map_r, interpolation=cv2.INTER_NEAREST) > 0.5
        else:
            pit_hi = master_hi

        img1 = cv2.imread(str(CLEAN_DIR / f"{code}_cam1_clean.png"))
        if img1 is None:
            raise FileNotFoundError(f"Missing clean plate: {CLEAN_DIR / f'{code}_cam1_clean.png'}")
        veh_c1 = load_vehicle_tex_mask(code, "cam1") if m_idx >= 7 else None
        s1, v1 = project_and_sample(Xw, Yw, Z_hi, cam1_cal, img1, exclude_mask=veh_c1)

        cam2_path = CLEAN_DIR / f"{code}_cam2_clean.png"
        used_dual = False
        if cam2_path.exists():
            img2 = cv2.imread(str(cam2_path))
            if img2 is not None:
                c2_excl = canopy_mask_cam2(img2)
                veh_c2 = load_vehicle_tex_mask(code, "cam2") if m_idx >= 7 else None
                if veh_c2 is not None:
                    c2_excl = c2_excl | veh_c2
                s2, v2 = project_and_sample(Xw, Yw, Z_hi, cam2_cal, img2, exclude_mask=c2_excl)
                w1 = np.where(v1, 0.72, 0.0).astype(np.float32)
                w2 = np.where(v2, 0.28, 0.0).astype(np.float32)
                wsum = w1 + w2
                valid_any = wsum > 0
                ortho = np.where(
                    valid_any[:, :, None],
                    (s1 * w1[:, :, None] + s2 * w2[:, :, None]) / np.maximum(wsum[:, :, None], 1e-6),
                    0.0,
                )
                used_dual = True
            else:
                valid_any = v1
                ortho = s1
        else:
            valid_any = v1
            ortho = s1

        # Fill double-occluded vehicle footprints in W07-W09 with LAB exposure-matched W06 clean soil
        if m_idx >= 7 and w06_ortho_cache is not None and w06_valid_cache is not None and (not np.all(valid_any)):
            ortho_u8, rem_miss = backfill_double_occluded_with_w06(
                ortho, valid_any, w06_ortho_cache, w06_valid_cache
            )
            if np.any(rem_miss):
                ortho_u8 = cv2.inpaint(ortho_u8, rem_miss.astype(np.uint8) * 255, 5, cv2.INPAINT_TELEA)
        elif not np.all(valid_any):
            miss = (~valid_any).astype(np.uint8) * 255
            ortho_u8 = np.clip(ortho, 0, 255).astype(np.uint8)
            ortho_u8 = cv2.inpaint(ortho_u8, miss, 5, cv2.INPAINT_TELEA)
        else:
            ortho_u8 = np.clip(ortho, 0, 255).astype(np.uint8)

        if code == "W06":
            w06_ortho_cache = ortho_u8.copy()
            w06_valid_cache = valid_any.copy()

        strata_u8 = classify_soil_strata(ortho_u8, Z_hi, pit_hi)

        p_ortho = OUT_TEX_DIR / f"{code}_dual_ortho_photo.png"
        p_strata = OUT_TEX_DIR / f"{code}_soil_strata_map.png"
        cv2.imwrite(str(p_ortho), ortho_u8)
        cv2.imwrite(str(p_strata), strata_u8)

        cov_pct = 100.0 * float(np.mean(valid_any[master_hi]))
        mode_str = "cam1+cam2" if used_dual else "cam1-only"
        print(f"  {code}: {mode_str:<9s} | master coverage={cov_pct:5.1f}% | saved {p_strata.name} + {p_ortho.name}")

    print("Stage 1 complete!")


if __name__ == "__main__":
    main()
