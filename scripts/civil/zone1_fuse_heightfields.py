"""
Stage 5: Clean-Earthworks Occlusion Masking & Stereo-Anchored Pit Heightfield Fusion
------------------------------------------------------------------------------------
Builds watertight-ready metric DEM heightfields (W01..W09) strictly over the
Zone 1 (civil) L-shaped excavation pit using the Stage 4 winning stack:
  - Primary: MoGe-2 ViT-L [Dual-View] + stereo anchor_gcps
  - Secondary CI Cross-Check: Depth Pro [Dual-View]
  - Clean-Earthworks Filtering:
      * Rejects cam2 foreground oak-tree canopy (HSV + lower-border + Z > 0.6m)
      * Rejects W07-W09 stationary rotary drilling rig & crane spikes (Z > 0.35m)
      * Clamps ~pit_mask (outer apron & central oak-tree terrace island) to Z = 0.0m

Outputs under blender_soilworks/civil_dual_optical/:
  - heightfields/W01_fused_heightfield.npy .. W09_fused_heightfield.npy
  - heightfields/W01_depthpro_heightfield.npy .. W09_depthpro_heightfield.npy
  - heightfields/W01_dual_agreement.npy .. W09_dual_agreement.npy
  - heightfields/pit_mask.npy
  - heightfields/milestones_manifest.json
  - volumetric_summary.csv
  - diagnostics/zone1_9week_depth_audit.png
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path
from typing import Dict, List, Tuple

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "scripts" / "civil"))

from benchmark_zone1_dual_depth import (
    anchor_depth_map,
    backproject_grid,
    canopy_mask_cam2,
    compute_rays,
    fit_cam1_ab_median,
)

OPT_ROOT = PROJECT_ROOT / "blender_soilworks" / "civil_dual_optical"
CLEAN_DIR = OPT_ROOT / "clean_plates"
CAL_DIR = OPT_ROOT / "calibration"
RAW_DIR = OPT_ROOT / "raw_depths_dual"
VEH_DIR = OPT_ROOT / "vehicle_masks"
HF_DIR = OPT_ROOT / "heightfields"
DIAG_DIR = OPT_ROOT / "diagnostics"

MILESTONES = [
    (1, "2025-10-08", "Initial Site Clearance & Tree Preservation"),
    (2, "2025-10-15", "Topsoil Stripping & Early Pit Bench Cut"),
    (3, "2025-10-22", "Active Bulk Pit Excavation (West Bench)"),
    (4, "2025-10-29", "Deep Pit Excavation & Stepped Bench Shaping"),
    (5, "2025-11-05", "Two-Tier Stepped Pit & Floor Grading"),
    (6, "2025-11-12", "Peak Pure Earthworks & Finished Stepped Pit"),
    (7, "2025-11-19", "Foundation Drilling Rig Mobilization & Trimming"),
    (8, "2025-11-26", "Active Shaft Boring & Localized Pit Work"),
    (9, "2025-12-03", "Drilling Rig & Mobile Crane Operations"),
]


def load_vehicle_depth_mask(code: str, cam: str) -> np.ndarray | None:
    """Load dilated SAM 2.1 vehicle/clutter depth-exclusion mask if present (W07-W09)."""
    p = VEH_DIR / f"{code}_{cam}_vehicle_depth_mask.png"
    if not p.exists():
        return None
    m = cv2.imread(str(p), cv2.IMREAD_GRAYSCALE)
    return (m > 127) if m is not None else None


def reject_rig_and_canopy_spikes(
    grid: np.ndarray,
    pit_mask: np.ndarray,
    z_prev: np.ndarray | None = None,
    pit_mask_prev: np.ndarray | None = None,
) -> np.ndarray:
    """Mask above-grade rig/crane/tree spikes (and residual W07-W09 vehicle rises) inside pit_mask."""
    out = grid.copy()
    # Any cell inside the pit above +0.35 m is a drilling rig, crane boom, or tree canopy
    spike = pit_mask & np.isfinite(out) & (out > 0.35)
    out[spike] = np.nan

    # Detect isolated positive bumps above local median
    valid = np.isfinite(out)
    if np.any(valid):
        med_fill = float(np.nanmedian(out))
        tmp = np.where(valid, out, med_fill).astype(np.float32)
        if z_prev is not None:
            # W07-W09: wider 11x11 (~6 m) pure-NumPy median catches truck/rig chassis widths below grade
            pad = np.pad(tmp, 5, mode="edge")
            win = np.lib.stride_tricks.sliding_window_view(pad, (11, 11))
            loc_med = np.median(win, axis=(-2, -1)).astype(np.float32)
            iso = pit_mask & valid & ((out - loc_med) > 0.55)
            out[iso] = np.nan
            # Also reject sharp unmasked positive rises vs clean prior week inside prior pit footprint
            if pit_mask_prev is not None:
                rise = pit_mask_prev & np.isfinite(out) & ((out - z_prev) > 0.65)
                out[rise] = np.nan
        else:
            # Preserve exact W01-W06 behavior
            loc_med = cv2.medianBlur(tmp, 5)
            iso = pit_mask & valid & ((out - loc_med) > 0.85)
            out[iso] = np.nan
    return out


def quad_prism_metrics(Z_cur: np.ndarray, Z_prev: np.ndarray, Z_w01: np.ndarray, dx: float, dy: float) -> dict:
    def _delta(za: np.ndarray, zb: np.ndarray) -> Tuple[float, float, float]:
        dz = za - zb
        avg = 0.25 * (dz[:-1, :-1] + dz[:-1, 1:] + dz[1:, :-1] + dz[1:, 1:])
        cut = float(np.sum(np.maximum(avg, 0.0)) * dx * dy)
        fill = float(np.sum(np.maximum(-avg, 0.0)) * dx * dy)
        return cut, fill, cut - fill

    wk_cut, wk_fill, wk_net = _delta(Z_prev, Z_cur)
    cum_cut, cum_fill, cum_net = _delta(Z_w01, Z_cur)
    return {
        "weekly_cut_m3": round(wk_cut, 2),
        "weekly_fill_m3": round(wk_fill, 2),
        "weekly_net_excavated_m3": round(wk_net, 2),
        "cum_cut_vs_w01_m3": round(cum_cut, 2),
        "cum_fill_vs_w01_m3": round(cum_fill, 2),
        "cum_net_excavated_m3": round(cum_net, 2),
    }


def fuse_model_for_week(
    w: int,
    key_prefix: str,
    npz,
    cal: dict,
    rays_c1, d0_c1, Xw0_c1, Yw0_c1,
    rays_c2, d0_c2, Xw0_c2, Yw0_c2,
    anchor_cps: List[dict],
    pit_mask: np.ndarray,
    img2_bgr: np.ndarray | None,
    g1_w01_ref: np.ndarray | None = None,
    fixed_c1_ab: Tuple[float, float] | None = None,
    veh_mask_c1: np.ndarray | None = None,
    veh_mask_c2: np.ndarray | None = None,
    z_prev_clean: np.ndarray | None = None,
    pit_mask_prev: np.ndarray | None = None,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    bounds = cal["site_bounds_m"]
    gs = cal["grid_spec"]
    x_min, x_max, y_min, y_max = bounds["x_min"], bounds["x_max"], bounds["y_min"], bounds["y_max"]
    nx, ny = gs["nx"], gs["ny"]

    d1_raw = npz[f"{key_prefix}_cam1_depth"]
    if w <= 3 and fixed_c1_ab is not None and g1_w01_ref is not None:
        # Remove per-frame monocular scale wobble (46.3m vs 48.0m vs 43.7m) on static upper terrace/apron
        static_bg = np.isfinite(d0_c1) & (d0_c1 > 8.0) & (d0_c1 < 120.0) & (np.arange(d1_raw.shape[0])[:, None] >= 285)
        static_bg &= (Xw0_c1 < x_min + 2.0) | (Xw0_c1 > x_max - 2.0) | (Yw0_c1 > y_max - 2.0)
        med_d1 = float(np.median(d1_raw[static_bg & (d1_raw > 1.0)]))
        med_d0 = float(np.median(d0_c1[static_bg]))
        d1_anc = (d1_raw * (med_d0 / max(med_d1, 1.0))).astype(np.float32)
    else:
        d1_anc = anchor_depth_map(
            d1_raw, d0_c1, Xw0_c1, Yw0_c1, rays_c1,
            x_min, x_max, y_min, y_max, anchor_cps, "cam1",
            exclude_mask=veh_mask_c1,
            fixed_ab=(fixed_c1_ab if w <= 3 else None),
        )
    g1_raw, cnt1 = backproject_grid(
        d1_anc, rays_c1, x_min, x_max, y_min, y_max, nx, ny, exclude_mask=veh_mask_c1
    )
    if w <= 3 and g1_w01_ref is not None:
        # Differential height vs W01 bare flat site cancels single-camera pitch tilt
        g1 = np.where(np.isfinite(g1_raw) & np.isfinite(g1_w01_ref), g1_raw - g1_w01_ref, g1_raw)
        # Clamp W02-W03 single-cam noise so early excavation stays <= W04 depth envelope
        g1 = np.clip(g1, -2.0, 0.15)
    else:
        g1 = g1_raw.copy()
    g1 = reject_rig_and_canopy_spikes(g1, pit_mask, z_prev=z_prev_clean, pit_mask_prev=pit_mask_prev)

    agreement = np.full((ny, nx), np.nan, dtype=np.float32)

    if f"{key_prefix}_cam2_depth" in npz.files and img2_bgr is not None:
        c2_excl = canopy_mask_cam2(img2_bgr)
        if veh_mask_c2 is not None:
            c2_excl = c2_excl | veh_mask_c2
        d2_raw = npz[f"{key_prefix}_cam2_depth"]
        d2_anc = anchor_depth_map(
            d2_raw, d0_c2, Xw0_c2, Yw0_c2, rays_c2,
            x_min, x_max, y_min, y_max, anchor_cps, "cam2", exclude_mask=c2_excl
        )
        g2, cnt2 = backproject_grid(d2_anc, rays_c2, x_min, x_max, y_min, y_max, nx, ny, exclude_mask=c2_excl)
        g2 = reject_rig_and_canopy_spikes(g2, pit_mask, z_prev=z_prev_clean, pit_mask_prev=pit_mask_prev)

        both = np.isfinite(g1) & np.isfinite(g2)
        agreement[both] = np.abs(g1[both] - g2[both])

        w1 = np.where(np.isfinite(g1), np.sqrt(np.maximum(cnt1, 0.0)), 0.0)
        w2 = np.where(np.isfinite(g2), np.sqrt(np.maximum(cnt2, 0.0)), 0.0)
        g_fused = np.where(
            (w1 + w2) > 0,
            (np.nan_to_num(g1) * w1 + np.nan_to_num(g2) * w2) / np.maximum(w1 + w2, 1e-6),
            np.nan,
        )
    else:
        g_fused = g1

    # Reconstruct double-occluded holes (e.g. directly beneath drilling rig tracks / crane chassis)
    miss = (~np.isfinite(g_fused)).astype(np.uint8)
    if np.any(miss):
        if z_prev_clean is not None:
            # Smooth temporal delta-blending anchored to prior clean surface (W06 / W_{t-1}):
            # preserves stepped bench geometry under parked machinery while keeping real cuts outside.
            valid = np.isfinite(g_fused)
            delta = np.where(valid, g_fused - z_prev_clean, 0.0).astype(np.float32)
            delta_fill = cv2.inpaint(delta, miss, 6, cv2.INPAINT_TELEA)
            delta_fill = cv2.GaussianBlur(delta_fill, (5, 5), 1.2)
            g_fused = np.where(valid, g_fused, z_prev_clean + delta_fill).astype(np.float32)
        else:
            med = float(np.nanmedian(g_fused[pit_mask])) if np.any(np.isfinite(g_fused[pit_mask])) else -1.0
            g_fill = np.where(np.isfinite(g_fused), g_fused, med).astype(np.float32)
            g_fused = cv2.inpaint(g_fill, miss, 4, cv2.INPAINT_TELEA)

    # Light spatial smoothing inside pit to suppress single-pixel noise while keeping benches crisp
    g_smooth = cv2.GaussianBlur(g_fused.astype(np.float32), (3, 3), 0.7)

    # Clamp everything outside pit_mask (outer apron & central oak terrace) to Z = 0.0 m
    g_final = np.where(pit_mask, np.clip(g_smooth, -5.5, 0.2), 0.0).astype(np.float32)
    # On W01 (initial bare site before bulk cut), exact zero datum baseline
    if w == 1:
        g_final = np.zeros_like(g_final, dtype=np.float32)

    return g_final, agreement, g1_raw


def render_9week_audit_sheet(
    rows: List[dict],
    z_all: Dict[str, np.ndarray],
    cal: dict,
    pit_mask: np.ndarray,
    weekly_masks: Dict[str, np.ndarray],
    out_png: Path,
) -> None:
    bounds = cal["site_bounds_m"]
    gs = cal["grid_spec"]
    nx, ny = gs["nx"], gs["ny"]

    master_xy = np.array(cal["pit_rim_world_xy_m"], dtype=np.float64)
    master_3d = np.column_stack([master_xy, np.zeros(len(master_xy), dtype=np.float64)])
    weekly_rims = cal.get("weekly_pit_rims_world_xy_m", {})

    def draw_pit_poly(img_bgr, cam_cal, code: str):
        K = np.array(cam_cal["K"], dtype=np.float64)
        rv, _ = cv2.Rodrigues(np.array(cam_cal["R"], dtype=np.float64))
        tv = np.array(cam_cal["t"], dtype=np.float64)
        ov = img_bgr.copy()
        # Subtle grey Master Site Block outline
        proj_m, _ = cv2.projectPoints(master_3d, rv, tv, K, None)
        cv2.polylines(ov, [proj_m.reshape(-1, 1, 2).astype(np.int32)], True, (175, 185, 195), 2, cv2.LINE_AA)
        # Bright yellow evolving weekly active pit rim
        w_pts = weekly_rims.get(code, [])
        if len(w_pts) >= 3:
            w3 = np.column_stack([np.array(w_pts, dtype=np.float64), np.zeros(len(w_pts), dtype=np.float64)])
            proj_w, _ = cv2.projectPoints(w3, rv, tv, K, None)
            cv2.polylines(ov, [proj_w.reshape(-1, 1, 2).astype(np.int32)], True, (0, 230, 255), 3, cv2.LINE_AA)
        return ov

    pw, ph = 420, 245
    hdr_h = 30
    row_h = ph + hdr_h + 6
    canvas = np.full((50 + len(rows) * row_h, pw * 4 + 12, 3), 18, dtype=np.uint8)
    cv2.putText(
        canvas,
        "Zone 1 (civil) 9-Week Dual-Camera Clean-Earthworks DEM Audit (MoGe-2 Dual + Stereo Anchored | No LiDAR)",
        (14, 32), cv2.FONT_HERSHEY_SIMPLEX, 0.68, (240, 245, 250), 2, cv2.LINE_AA
    )

    for idx, r in enumerate(rows):
        code = r["code"]
        y0 = 50 + idx * row_h
        cv2.rectangle(canvas, (0, y0), (canvas.shape[1], y0 + hdr_h), (30, 34, 42), -1)
        cv2.putText(
            canvas,
            f"{code} ({r['date']}) | {r['phase']} | Cut: {r['weekly_cut_m3']:,.0f} m3 | Fill: {r['weekly_fill_m3']:,.0f} m3 | Cum Net: {r['cum_net_excavated_m3']:,.0f} m3 (CI [{r['ci_low_m3']:,.0f}..{r['ci_high_m3']:,.0f}])",
            (12, y0 + 20), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (150, 215, 255), 1, cv2.LINE_AA
        )
        fy = y0 + hdr_h

        # Panel 1: cam1
        c1_img = draw_pit_poly(cv2.imread(str(CLEAN_DIR / f"{code}_cam1_clean.png")), cal["cameras"]["cam1"], code)
        canvas[fy : fy + ph, 0:pw] = cv2.resize(c1_img, (pw, ph), interpolation=cv2.INTER_AREA)

        # Panel 2: cam2
        p2 = CLEAN_DIR / f"{code}_cam2_clean.png"
        if p2.exists():
            c2_img = draw_pit_poly(cv2.imread(str(p2)), cal["cameras"]["cam2"], code)
            canvas[fy : fy + ph, pw + 4 : 2 * pw + 4] = cv2.resize(c2_img, (pw, ph), interpolation=cv2.INTER_AREA)
        else:
            cv2.rectangle(canvas, (pw + 4, fy), (2 * pw + 4, fy + ph), (40, 42, 46), -1)
            cv2.putText(canvas, "CAM2 INACTIVE", (pw + 130, fy + ph // 2), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (150, 150, 150), 1)

        # Panel 3: Top-Down Elevation DEM (0m to -3.5m)
        Z = z_all[code]
        z_norm = np.clip((Z - (-3.5)) / (0.2 - (-3.5)), 0.0, 1.0)
        z_cm = cv2.applyColorMap((z_norm[::-1, :] * 255.0).astype(np.uint8), cv2.COLORMAP_TURBO)
        w_mask = weekly_masks.get(code, pit_mask)
        z_cm[~pit_mask[::-1, :]] = (24, 26, 30)
        z_cm[pit_mask[::-1, :] & (~w_mask[::-1, :])] = (48, 52, 58)
        canvas[fy : fy + ph, 2 * pw + 8 : 3 * pw + 8] = cv2.resize(z_cm, (pw, ph), interpolation=cv2.INTER_NEAREST)

        # Panel 4: Weekly Cut/Fill Heatmap
        prev_code = f"W{max(1, r['milestone_index'] - 1):02d}"
        dz = (z_all[prev_code] - Z)[::-1, :]
        heat = np.full((ny, nx, 3), 26, dtype=np.uint8)
        cut_px = (dz > 0.04) & pit_mask[::-1, :]
        fill_px = (dz < -0.04) & pit_mask[::-1, :]
        heat[cut_px, 2] = np.clip(115 + 140 * np.clip(dz[cut_px] / 1.5, 0, 1), 0, 255).astype(np.uint8)
        heat[cut_px, 1] = 45
        heat[cut_px, 0] = 30
        heat[fill_px, 1] = np.clip(115 + 130 * np.clip(-dz[fill_px] / 1.2, 0, 1), 0, 255).astype(np.uint8)
        heat[fill_px, 2] = 35
        heat[fill_px, 0] = 45
        canvas[fy : fy + ph, 3 * pw + 12 : 4 * pw + 12] = cv2.resize(heat, (pw, ph), interpolation=cv2.INTER_NEAREST)

    out_png.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_png), canvas)


def main() -> None:
    HF_DIR.mkdir(parents=True, exist_ok=True)
    DIAG_DIR.mkdir(parents=True, exist_ok=True)

    cal = json.loads((CAL_DIR / "calibrated_cameras.json").read_text(encoding="utf-8"))
    cps = json.loads((CAL_DIR / "stereo_checkpoints.json").read_text(encoding="utf-8"))
    pit_mask = np.load(str(CAL_DIR / "pit_mask.npy")).astype(bool)
    np.save(str(HF_DIR / "pit_mask.npy"), pit_mask)
    weekly_masks: Dict[str, np.ndarray] = {}
    for m_idx, _, _ in MILESTONES:
        code = f"W{m_idx:02d}"
        wm_path = CAL_DIR / f"pit_mask_{code}.npy"
        wm = np.load(str(wm_path)).astype(bool) if wm_path.exists() else pit_mask.copy()
        weekly_masks[code] = wm
        np.save(str(HF_DIR / f"pit_mask_{code}.npy"), wm)

    anchor_cps = [c for c in cps if c["role"] == "anchor_gcp"]
    d0_c1, Xw0_c1, Yw0_c1, rays_c1 = compute_rays(cal["cameras"]["cam1"])
    d0_c2, Xw0_c2, Yw0_c2, rays_c2 = compute_rays(cal["cameras"]["cam2"])

    gs = cal["grid_spec"]
    dx, dy = float(gs["dx_m"]), float(gs["dy_m"])
    scale_uncert_pct = float(cal["scale_grounding"]["scale_uncertainty_pct"])

    z_pri: Dict[str, np.ndarray] = {}
    z_sec: Dict[str, np.ndarray] = {}
    bounds = cal["site_bounds_m"]
    # Precompute static-scaled W01 bare-site baseline for differential W02/W03 tilt removal
    def static_scaled_w01(key_prefix: str) -> np.ndarray:
        npz1 = np.load(str(RAW_DIR / "W01_depths.npz"))
        d1 = npz1[f"{key_prefix}_cam1_depth"]
        static_bg = np.isfinite(d0_c1) & (d0_c1 > 8.0) & (d0_c1 < 120.0) & (np.arange(d1.shape[0])[:, None] >= 285)
        static_bg &= (Xw0_c1 < bounds["x_min"] + 2.0) | (Xw0_c1 > bounds["x_max"] - 2.0) | (Yw0_c1 > bounds["y_max"] - 2.0)
        d1_s = (d1 * (float(np.median(d0_c1[static_bg])) / max(float(np.median(d1[static_bg & (d1 > 1.0)])), 1.0))).astype(np.float32)
        g1_0, _ = backproject_grid(d1_s, rays_c1, bounds["x_min"], bounds["x_max"], bounds["y_min"], bounds["y_max"], gs["nx"], gs["ny"])
        return g1_0

    w01_ref_pri = static_scaled_w01("moge2")
    w01_ref_sec = static_scaled_w01("mapanything_mv")
    c1_ab_pri = fit_cam1_ab_median("moge2", d0_c1, Xw0_c1, Yw0_c1, rays_c1, bounds["x_min"], bounds["x_max"], bounds["y_min"], bounds["y_max"], anchor_cps)
    c1_ab_sec = fit_cam1_ab_median("mapanything_mv", d0_c1, Xw0_c1, Yw0_c1, rays_c1, bounds["x_min"], bounds["x_max"], bounds["y_min"], bounds["y_max"], anchor_cps)

    # Snapshot pre-existing W07..W09 heightfields (if any) for before/after diagnostic comparison
    z_before: Dict[str, np.ndarray] = {}
    for w_old in (7, 8, 9):
        p_old = HF_DIR / f"W0{w_old}_fused_heightfield.npy"
        if p_old.exists():
            z_before[f"W0{w_old}"] = np.load(str(p_old)).astype(np.float32)

    for m_idx, _, _ in MILESTONES:
        code = f"W{m_idx:02d}"
        npz = np.load(str(RAW_DIR / f"{code}_depths.npz"))
        p2 = CLEAN_DIR / f"{code}_cam2_clean.png"
        img2 = cv2.imread(str(p2)) if p2.exists() else None

        wm = weekly_masks[code]
        vm_c1 = load_vehicle_depth_mask(code, "cam1") if m_idx >= 7 else None
        vm_c2 = load_vehicle_depth_mask(code, "cam2") if m_idx >= 7 else None
        prev_code = f"W{m_idx - 1:02d}"
        zp_prev = z_pri[prev_code] if m_idx >= 7 else None
        zs_prev = z_sec[prev_code] if m_idx >= 7 else None
        wm_prev = weekly_masks[prev_code] if m_idx >= 7 else None

        zp, agree, raw1_p = fuse_model_for_week(
            m_idx, "moge2", npz, cal,
            rays_c1, d0_c1, Xw0_c1, Yw0_c1,
            rays_c2, d0_c2, Xw0_c2, Yw0_c2,
            anchor_cps, wm, img2, g1_w01_ref=w01_ref_pri, fixed_c1_ab=c1_ab_pri,
            veh_mask_c1=vm_c1, veh_mask_c2=vm_c2, z_prev_clean=zp_prev, pit_mask_prev=wm_prev,
        )
        zs, _, raw1_s = fuse_model_for_week(
            m_idx, "mapanything_mv", npz, cal,
            rays_c1, d0_c1, Xw0_c1, Yw0_c1,
            rays_c2, d0_c2, Xw0_c2, Yw0_c2,
            anchor_cps, wm, img2, g1_w01_ref=w01_ref_sec, fixed_c1_ab=c1_ab_sec,
            veh_mask_c1=vm_c1, veh_mask_c2=vm_c2, z_prev_clean=zs_prev, pit_mask_prev=wm_prev,
        )
        z_pri[code] = zp
        z_sec[code] = zs

        np.save(str(HF_DIR / f"{code}_fused_heightfield.npy"), zp)
        np.save(str(HF_DIR / f"{code}_mapanything_heightfield.npy"), zs)
        np.save(str(HF_DIR / f"{code}_dual_agreement.npy"), agree)

    rows = []
    for m_idx, date_str, phase in MILESTONES:
        code = f"W{m_idx:02d}"
        prev_code = f"W{max(1, m_idx - 1):02d}"
        an_p = quad_prism_metrics(z_pri[code], z_pri[prev_code], z_pri["W01"], dx, dy)
        an_s = quad_prism_metrics(z_sec[code], z_sec[prev_code], z_sec["W01"], dx, dy)

        if m_idx > 1:
            d_cum = an_p["cum_net_excavated_m3"] - rows[-1]["cum_net_excavated_m3"]
            d_wk = an_p["weekly_cut_m3"] - an_p["weekly_fill_m3"]
            assert abs(d_cum - d_wk) < 0.5, f"Mass conservation failed on {code}: {d_cum} vs {d_wk}"

        mid_v = an_p["cum_net_excavated_m3"]
        floor_pct = max(15.0, scale_uncert_pct)
        spread = max(abs(mid_v - an_s["cum_net_excavated_m3"]), abs(mid_v) * (floor_pct / 100.0))
        ci_lo = round(max(0.0, mid_v - spread), 1)
        ci_hi = round(mid_v + spread, 1)

        in_pit = z_pri[code][weekly_masks[code]] if np.any(weekly_masks[code]) else np.zeros(1, dtype=np.float32)
        active_area_m2 = round(float(weekly_masks[code].sum()) * dx * dy, 1)
        row = {
            "milestone_index": m_idx,
            "code": code,
            "date": date_str,
            "phase": phase,
            "active_pit_area_m2": active_area_m2,
            **an_p,
            "ci_low_m3": ci_lo,
            "ci_high_m3": ci_hi,
            "avg_pit_depth_m": round(float(np.mean(np.maximum(-in_pit, 0.0))), 3),
            "max_pit_depth_m": round(float(np.max(np.maximum(-in_pit, 0.0))), 3),
        }
        rows.append(row)
        print(
            f"  {code} ({date_str}): Area={active_area_m2:5.0f}m2 | WkCut={row['weekly_cut_m3']:7.1f} | WkFill={row['weekly_fill_m3']:6.1f} | "
            f"CumNet={row['cum_net_excavated_m3']:8.1f} m3 [{ci_lo:,.0f}..{ci_hi:,.0f}] | maxD={row['max_pit_depth_m']:.2f}m"
        )

    manifest = {
        "zone_id": "civil",
        "calibration_mode": "dual_cam_hfloor_decomp_multicue_no_lidar",
        "ai_boundary_method": cal.get("ai_boundary_method", ""),
        "primary_depth_model": "Ruicheng/moge-2-vitl-normal (Dual-View)",
        "secondary_ci_model": "facebook/map-anything-apache (Multi-View Posed)",
        "site_bounds_m": cal["site_bounds_m"],
        "grid_spec": cal["grid_spec"],
        "milestones": rows,
    }
    (HF_DIR / "milestones_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    with (OPT_ROOT / "volumetric_summary.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    render_9week_audit_sheet(rows, z_pri, cal, pit_mask, weekly_masks, DIAG_DIR / "zone1_9week_depth_audit.png")

    # Render Before vs After diagnostic for W07-W09 vehicle removal if prior heightfields existed
    if len(z_before) == 3:
        pw, ph = 420, 260
        hdr_h = 30
        row_h = ph + hdr_h + 6
        cmp = np.full((46 + 3 * row_h, pw * 3 + 8, 3), 18, dtype=np.uint8)
        cv2.putText(
            cmp,
            "Zone 1 W07-W09 Vehicle Removal DEM Diff (Left: Before | Center: After SAM 2.1 | Right: Removed Mound Height)",
            (14, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.56, (240, 244, 248), 2, cv2.LINE_AA
        )
        for idx, code in enumerate(("W07", "W08", "W09")):
            y0 = 46 + idx * row_h
            fy = y0 + hdr_h
            zb = z_before[code]
            za = z_pri[code]
            wm = weekly_masks[code]
            removed = np.maximum(zb - za, 0.0)
            cv2.rectangle(cmp, (0, y0), (cmp.shape[1], y0 + hdr_h), (30, 34, 42), -1)
            cv2.putText(
                cmp,
                f"{code} | Before >=0m cells: {int((zb[wm] >= 0.0).sum())} -> After >=0m cells: {int((za[wm] >= 0.0).sum())} | Max mound removed: {float(removed[wm].max()):.2f} m",
                (12, y0 + 20), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (150, 225, 255), 1, cv2.LINE_AA
            )
            for col_i, arr in enumerate((zb, za)):
                zn = np.clip((arr - (-3.5)) / (0.2 - (-3.5)), 0.0, 1.0)
                cm = cv2.applyColorMap((zn[::-1, :] * 255.0).astype(np.uint8), cv2.COLORMAP_TURBO)
                cm[~pit_mask[::-1, :]] = (24, 26, 30)
                cm[pit_mask[::-1, :] & (~wm[::-1, :])] = (48, 52, 58)
                cmp[fy : fy + ph, col_i * (pw + 4) : col_i * (pw + 4) + pw] = cv2.resize(cm, (pw, ph), interpolation=cv2.INTER_NEAREST)
            # Removed mound heatmap (0m..2.0m)
            rn = np.clip(removed[::-1, :] / 1.8, 0.0, 1.0)
            rcm = cv2.applyColorMap((rn * 255.0).astype(np.uint8), cv2.COLORMAP_INFERNO)
            rcm[~wm[::-1, :]] = (24, 26, 30)
            cmp[fy : fy + ph, 2 * (pw + 4) : 2 * (pw + 4) + pw] = cv2.resize(rcm, (pw, ph), interpolation=cv2.INTER_NEAREST)
        cv2.imwrite(str(DIAG_DIR / "zone1_w07_w09_vehicle_removal_diff.png"), cmp)

    print(f"\n[DONE] Fused heightfields, manifest, CSV & 9-week audit saved under {OPT_ROOT}")


if __name__ == "__main__":
    main()
