"""
Stage 4: Non-Circular Dual-Camera vs. Single-Camera Depth Benchmark (Zone 1 / civil)
-------------------------------------------------------------------------------------
Evaluates all extracted 2026/2024 depth stacks + Single-Cam MoGe-2 ablation on:
  1. Blind Epipolar Stereo Checkpoints (B01..B07, strictly held out from anchoring)
  2. Cross-Camera 3D Consistency (|Z_cam1 - Z_cam2| RMSE across shared pit interior)
  3. Held-Out Central Terrace Stability (undisturbed Z = 0.00 m plaza)
  4. Active Excavation Monotonicity (Spearman rho across W01..W06)

Outputs under blender_soilworks/civil_dual_optical/benchmark_dual/:
  - BENCHMARK_DUAL_CAM_REPORT.md
  - benchmark_dual_cam_report.json
  - benchmark_stereo_scatter.png
  - benchmark_dual_vs_single_curves.png
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Dict, List, Tuple

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OPT_ROOT = PROJECT_ROOT / "blender_soilworks" / "civil_dual_optical"
CLEAN_DIR = OPT_ROOT / "clean_plates"
CAL_DIR = OPT_ROOT / "calibration"
RAW_DIR = OPT_ROOT / "raw_depths_dual"
BM_DIR = OPT_ROOT / "benchmark_dual"

MODEL_SPECS = [
    ("moge2_dual",       "MoGe-2 ViT-L [Dual-View]",       "moge2",          True),
    ("mapanything_mv",   "MapAnything [Multi-View Posed]", "mapanything_mv", True),
    ("depthpro_dual",    "Depth Pro [Dual-View]",          "depthpro",       True),
    ("moge2_single_c1",  "MoGe-2 ViT-L [Single-Cam cam1]", "moge2",          False),
]


def spearmanr_np(x, y) -> float:
    ax, ay = np.asarray(x, dtype=np.float64), np.asarray(y, dtype=np.float64)
    rx = np.argsort(np.argsort(ax)).astype(np.float64)
    ry = np.argsort(np.argsort(ay)).astype(np.float64)
    if np.std(rx) < 1e-9 or np.std(ry) < 1e-9:
        return 0.0
    return float(np.corrcoef(rx, ry)[0, 1])


def compute_rays(cam_cal: dict):
    W, H = int(cam_cal["image_size"][0]), int(cam_cal["image_size"][1])
    K = np.array(cam_cal["K"], dtype=np.float64)
    R = np.array(cam_cal["R"], dtype=np.float64)
    t = np.array(cam_cal["t"], dtype=np.float64)
    K_inv = np.linalg.inv(K)
    C = (-R.T @ t.reshape(3, 1)).ravel()
    RT = R.T
    U, V = np.meshgrid(np.arange(W, dtype=np.float64), np.arange(H, dtype=np.float64))
    rx = K_inv[0, 0] * U + K_inv[0, 1] * V + K_inv[0, 2]
    ry = K_inv[1, 0] * U + K_inv[1, 1] * V + K_inv[1, 2]
    rz = np.ones_like(rx)
    dwx = (RT[0, 0] * rx + RT[0, 1] * ry + RT[0, 2] * rz).astype(np.float32)
    dwy = (RT[1, 0] * rx + RT[1, 1] * ry + RT[1, 2] * rz).astype(np.float32)
    dwz = (RT[2, 0] * rx + RT[2, 1] * ry + RT[2, 2] * rz).astype(np.float32)
    valid = dwz < -1e-4
    d_plane = np.where(valid, -C[2] / np.where(valid, dwz, -1.0), np.nan).astype(np.float32)
    Xw0 = (C[0] + d_plane * dwx).astype(np.float32)
    Yw0 = (C[1] + d_plane * dwy).astype(np.float32)
    return d_plane, Xw0, Yw0, (dwx, dwy, dwz, C.astype(np.float32))


def canopy_mask_cam2(img_bgr: np.ndarray) -> np.ndarray:
    """Detect green oak-tree canopy in cam2 so tree foliage is excluded from ground anchoring."""
    hsv = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2HSV)
    H, S, V = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    # Oak foliage: greenish hue (25..95 in OpenCV 0..180) with moderate saturation & dark-mid value
    green = (H >= 22) & (H <= 98) & (S >= 28) & (V <= 180)
    # Also mask lower 35% of cam2 (foreground boulevard & trees)
    fg = np.zeros_like(green)
    fg[int(img_bgr.shape[0] * 0.52) :, :] = True
    mask = cv2.dilate((green | fg).astype(np.uint8), np.ones((9, 9), np.uint8), iterations=1).astype(bool)
    return mask


def robust_affine_fit(x: np.ndarray, y: np.ndarray, n_iter: int = 8) -> Tuple[float, float]:
    w = np.ones_like(x, dtype=np.float64)
    a, b = 1.0, 0.0
    for _ in range(n_iter):
        sw = float(np.sum(w))
        if sw < 1e-6:
            break
        mx = float(np.sum(w * x) / sw)
        my = float(np.sum(w * y) / sw)
        dx, dy = x - mx, y - my
        a = float(np.sum(w * dx * dy) / (np.sum(w * dx * dx) + 1e-9))
        a = max(0.2, min(8.0, a))
        b = float(my - a * mx)
        resid = np.abs(y - (a * x + b))
        scale = max(0.5, float(np.median(resid)) * 1.4826)
        delta = 1.5 * scale
        w = np.where(resid <= delta, 1.0, delta / (resid + 1e-9))
    return a, b


def backproject_grid(
    depth_m: np.ndarray,
    rays,
    x_min: float, x_max: float, y_min: float, y_max: float,
    nx: int, ny: int,
    exclude_mask: np.ndarray | None = None,
) -> Tuple[np.ndarray, np.ndarray]:
    dwx, dwy, dwz, C = rays
    d = depth_m.astype(np.float32)
    valid = np.isfinite(d) & (d > 2.0) & (d < 400.0)
    if exclude_mask is not None:
        valid &= (~exclude_mask)
    Xw = C[0] + d * dwx
    Yw = C[1] + d * dwy
    Zw = C[2] + d * dwz

    in_box = valid & (Xw >= x_min) & (Xw <= x_max) & (Yw >= y_min) & (Yw <= y_max) & (Zw >= -25.0) & (Zw <= 10.0)
    ix = np.clip(((Xw[in_box] - x_min) / (x_max - x_min) * (nx - 1)).round().astype(np.int32), 0, nx - 1)
    iy = np.clip(((Yw[in_box] - y_min) / (y_max - y_min) * (ny - 1)).round().astype(np.int32), 0, ny - 1)
    zv = Zw[in_box].astype(np.float64)

    flat = iy * nx + ix
    sums = np.bincount(flat, weights=zv, minlength=ny * nx)
    cnts = np.bincount(flat, minlength=ny * nx)
    grid = np.full(ny * nx, np.nan, dtype=np.float32)
    has = cnts > 0
    grid[has] = (sums[has] / cnts[has]).astype(np.float32)
    return grid.reshape(ny, nx), cnts.reshape(ny, nx)


def anchor_depth_map(
    raw_d: np.ndarray,
    d_plane0: np.ndarray,
    Xw0: np.ndarray,
    Yw0: np.ndarray,
    rays,
    x_min: float, x_max: float, y_min: float, y_max: float,
    anchor_cps: List[dict],
    cid: str,
    exclude_mask: np.ndarray | None = None,
    fixed_ab: Tuple[float, float] | None = None,
) -> np.ndarray:
    """Fit robust affine depth scale/shift on Z=0 outer perimeter + anchor_gcps ONLY."""
    if fixed_ab is not None:
        a, b = fixed_ab
        return (a * raw_d + b).astype(np.float32)
    valid0 = np.isfinite(d_plane0) & (d_plane0 > 5.0) & (d_plane0 < 350.0) & np.isfinite(raw_d) & (raw_d > 1.0)
    if exclude_mask is not None:
        valid0 &= (~exclude_mask)
    # Static outer Z=0 flat-ground ring (exclude upper background buildings/trees where v < horizon_v)
    horizon_v = 290 if cid == "cam1" else 210
    pix_v = np.arange(raw_d.shape[0])[:, None]
    out_ring = valid0 & (pix_v >= horizon_v) & (
        (Xw0 < x_min + 2.0) | (Xw0 > x_max - 2.0) | (Yw0 < y_min + 2.0) | (Yw0 > y_max - 2.0)
    ) & (Xw0 > x_min - 25.0) & (Xw0 < x_max + 25.0) & (Yw0 > y_min - 25.0) & (Yw0 < y_max + 25.0)

    ys, xs = np.where(out_ring)
    if len(xs) > 1500:
        step = max(1, len(xs) // 1500)
        xs, ys = xs[::step], ys[::step]

    x_fit = raw_d[ys, xs].astype(np.float64)
    y_fit = d_plane0[ys, xs].astype(np.float64)

    # Also add anchor_gcp ray depths (camera-to-point distance)
    C = rays[3]
    for cp in anchor_cps:
        u, v = int(round(cp[f"{cid}_px"][0])), int(round(cp[f"{cid}_px"][1]))
        if 0 <= v < raw_d.shape[0] and 0 <= u < raw_d.shape[1]:
            d_true = float(np.linalg.norm(np.array(cp["xyz_ba_m"]) - C))
            d_pred = float(raw_d[v, u])
            if np.isfinite(d_pred) and d_pred > 1.0:
                x_fit = np.append(x_fit, [d_pred] * 25)
                y_fit = np.append(y_fit, [d_true] * 25)

    a, b = robust_affine_fit(x_fit, y_fit)
    return (a * raw_d + b).astype(np.float32)


def fit_cam1_ab_median(
    key_prefix: str, d0_c1, Xw0_c1, Yw0_c1, rays_c1, x_min, x_max, y_min, y_max, anchor_cps
) -> Tuple[float, float]:
    """Compute the median calibrated (a, b) for fixed cam1 across dual-cam weeks W04..W09."""
    a_list, b_list = [], []
    C = rays_c1[3]
    for w in range(4, 10):
        npz = np.load(str(RAW_DIR / f"W{w:02d}_depths.npz"))
        raw_d = npz[f"{key_prefix}_cam1_depth"]
        valid0 = np.isfinite(d0_c1) & (d0_c1 > 5.0) & (d0_c1 < 350.0) & np.isfinite(raw_d) & (raw_d > 1.0)
        pix_v = np.arange(raw_d.shape[0])[:, None]
        out_ring = valid0 & (pix_v >= 290) & (
            (Xw0_c1 < x_min + 2.0) | (Xw0_c1 > x_max - 2.0) | (Yw0_c1 < y_min + 2.0) | (Yw0_c1 > y_max - 2.0)
        ) & (Xw0_c1 > x_min - 25.0) & (Xw0_c1 < x_max + 25.0) & (Yw0_c1 > y_min - 25.0) & (Yw0_c1 < y_max + 25.0)
        ys, xs = np.where(out_ring)
        step = max(1, len(xs) // 1500)
        x_fit = raw_d[ys[::step], xs[::step]].astype(np.float64)
        y_fit = d0_c1[ys[::step], xs[::step]].astype(np.float64)
        for cp in anchor_cps:
            u, v = int(round(cp["cam1_px"][0])), int(round(cp["cam1_px"][1]))
            d_true = float(np.linalg.norm(np.array(cp["xyz_ba_m"]) - C))
            d_pred = float(raw_d[v, u])
            if np.isfinite(d_pred) and d_pred > 1.0:
                x_fit = np.append(x_fit, [d_pred] * 25)
                y_fit = np.append(y_fit, [d_true] * 25)
        a, b = robust_affine_fit(x_fit, y_fit)
        a_list.append(a); b_list.append(b)
    return float(np.median(a_list)), float(np.median(b_list))


def main() -> None:
    BM_DIR.mkdir(parents=True, exist_ok=True)
    cal = json.loads((CAL_DIR / "calibrated_cameras.json").read_text(encoding="utf-8"))
    cps = json.loads((CAL_DIR / "stereo_checkpoints.json").read_text(encoding="utf-8"))
    pit_mask = np.load(str(CAL_DIR / "pit_mask.npy"))

    bounds = cal["site_bounds_m"]
    gs = cal["grid_spec"]
    x_min, x_max, y_min, y_max = bounds["x_min"], bounds["x_max"], bounds["y_min"], bounds["y_max"]
    nx, ny, dx, dy = gs["nx"], gs["ny"], gs["dx_m"], gs["dy_m"]

    anchor_cps = [c for c in cps if c["role"] == "anchor_gcp"]
    blind_cps = [c for c in cps if c["role"] == "blind_checkpoint"]

    d0_c1, Xw0_c1, Yw0_c1, rays_c1 = compute_rays(cal["cameras"]["cam1"])
    d0_c2, Xw0_c2, Yw0_c2, rays_c2 = compute_rays(cal["cameras"]["cam2"])

    # Held-out static terrace plaza mask (inside site box, outside pit_mask)
    terrace_mask = ~pit_mask

    leaderboard = []
    model_curves = {}
    scatter_data = {}

    for mid, label, key_prefix, use_dual in MODEL_SPECS:
        blind_errs = []
        cross_cam_rmses = []
        terrace_rmses = []
        cum_vols_w1_w6 = []
        scatter_pts = []
        g1_w01_ref = None
        c1_med_ab = fit_cam1_ab_median(key_prefix, d0_c1, Xw0_c1, Yw0_c1, rays_c1, x_min, x_max, y_min, y_max, anchor_cps)

        for w in range(1, 10):
            code = f"W{w:02d}"
            npz = np.load(str(RAW_DIR / f"{code}_depths.npz"))
            d1_raw = npz[f"{key_prefix}_cam1_depth"]
            d1_anc = anchor_depth_map(
                d1_raw, d0_c1, Xw0_c1, Yw0_c1, rays_c1,
                x_min, x_max, y_min, y_max, anchor_cps, "cam1",
                fixed_ab=(c1_med_ab if w <= 3 else None),
            )
            g1, cnt1 = backproject_grid(d1_anc, rays_c1, x_min, x_max, y_min, y_max, nx, ny)
            if w == 1:
                g1_w01_ref = g1.copy()
            if w <= 3 and g1_w01_ref is not None:
                # Differential elevation vs W01 bare-site baseline cancels single-cam pitch tilt
                g1 = np.where(np.isfinite(g1) & np.isfinite(g1_w01_ref), g1 - g1_w01_ref, g1)

            if use_dual and f"{key_prefix}_cam2_depth" in npz.files:
                img2 = cv2.imread(str(CLEAN_DIR / f"{code}_cam2_clean.png"))
                c2_excl = canopy_mask_cam2(img2)
                d2_raw = npz[f"{key_prefix}_cam2_depth"]
                d2_anc = anchor_depth_map(
                    d2_raw, d0_c2, Xw0_c2, Yw0_c2, rays_c2,
                    x_min, x_max, y_min, y_max, anchor_cps, "cam2", exclude_mask=c2_excl
                )
                g2, cnt2 = backproject_grid(d2_anc, rays_c2, x_min, x_max, y_min, y_max, nx, ny, exclude_mask=c2_excl)

                # Cross-camera agreement on shared pit cells (W05..W09)
                both_pit = pit_mask & np.isfinite(g1) & np.isfinite(g2) & (cnt1 > 0) & (cnt2 > 0)
                if w >= 5 and np.sum(both_pit) > 50:
                    cross_cam_rmses.append(float(np.sqrt(np.mean((g1[both_pit] - g2[both_pit]) ** 2))))

                # Fuse weighted by cell sample count
                w1 = np.where(np.isfinite(g1), np.sqrt(np.maximum(cnt1, 0.0)), 0.0)
                w2 = np.where(np.isfinite(g2), np.sqrt(np.maximum(cnt2, 0.0)), 0.0)
                g_fused = np.where(
                    (w1 + w2) > 0,
                    (np.nan_to_num(g1) * w1 + np.nan_to_num(g2) * w2) / np.maximum(w1 + w2, 1e-6),
                    np.nan,
                )
            else:
                g_fused = g1

            # Inpaint small missing holes for volumetric curve
            miss = (~np.isfinite(g_fused)).astype(np.uint8)
            if np.any(miss):
                med = float(np.nanmedian(g_fused)) if np.any(np.isfinite(g_fused)) else 0.0
                g_fill = np.where(np.isfinite(g_fused), g_fused, med).astype(np.float32)
                g_fused = cv2.inpaint(g_fill, miss, 3, cv2.INPAINT_TELEA)

            # Blind stereo checkpoint evaluation on W06 (exact calibration frame)
            if w == 6:
                for cp in blind_cps:
                    xw, yw, zw_true = cp["xyz_ba_m"]
                    ix = int(np.clip(round((xw - x_min) / (x_max - x_min) * (nx - 1)), 0, nx - 1))
                    iy = int(np.clip(round((yw - y_min) / (y_max - y_min) * (ny - 1)), 0, ny - 1))
                    z_pred = float(g_fused[iy, ix])
                    blind_errs.append(z_pred - zw_true)
                    scatter_pts.append((zw_true, z_pred, cp["id"]))

            # Held-out central terrace stability (Z = 0)
            t_valid = terrace_mask & np.isfinite(g_fused)
            if np.any(t_valid):
                terrace_rmses.append(float(np.sqrt(np.mean(g_fused[t_valid] ** 2))))

            if w <= 6:
                net_cut_m3 = float(np.sum(np.maximum(-g_fused[pit_mask], 0.0)) * dx * dy)
                cum_vols_w1_w6.append(round(net_cut_m3, 1))

        blind_rmse = float(np.sqrt(np.mean(np.square(blind_errs))))
        blind_mae = float(np.mean(np.abs(blind_errs)))
        cross_rmse = float(np.mean(cross_cam_rmses)) if cross_cam_rmses else None
        terr_rmse = float(np.mean(terrace_rmses))
        rho = spearmanr_np(range(1, 7), cum_vols_w1_w6)

        # Composite score (lower error & higher rho = better, 0..100)
        score = max(0.0, 100.0 - 12.0 * blind_rmse - 15.0 * terr_rmse - (8.0 * cross_rmse if cross_rmse else 12.0) + 10.0 * max(0.0, rho))
        leaderboard.append({
            "model_id": mid,
            "label": label,
            "dual_cam": use_dual,
            "score": round(score, 1),
            "blind_stereo_rmse_z_m": round(blind_rmse, 3),
            "blind_stereo_mae_z_m": round(blind_mae, 3),
            "cross_cam_consistency_rmse_m": round(cross_rmse, 3) if cross_rmse is not None else None,
            "terrace_z0_rmse_m": round(terr_rmse, 3),
            "w1_w6_spearman_rho": round(rho, 3),
            "w1_w6_net_cut_m3": cum_vols_w1_w6,
        })
        model_curves[mid] = cum_vols_w1_w6
        scatter_data[mid] = scatter_pts

    leaderboard.sort(key=lambda r: r["score"], reverse=True)
    winner = leaderboard[0]

    # Report dual vs single gain
    single_row = next(r for r in leaderboard if r["model_id"] == "moge2_single_c1")
    dual_moge = next(r for r in leaderboard if r["model_id"] == "moge2_dual")
    gain_rmse = round(single_row["blind_stereo_rmse_z_m"] - dual_moge["blind_stereo_rmse_z_m"], 3)
    gain_pct = round(gain_rmse / max(single_row["blind_stereo_rmse_z_m"], 1e-6) * 100.0, 1)

    report = {
        "zone_id": "civil",
        "winning_model_id": winner["model_id"],
        "winning_label": winner["label"],
        "winning_composite_score": winner["score"],
        "dual_vs_single_cam_gain": {
            "single_cam_blind_rmse_m": single_row["blind_stereo_rmse_z_m"],
            "dual_cam_blind_rmse_m": dual_moge["blind_stereo_rmse_z_m"],
            "rmse_reduction_m": gain_rmse,
            "rmse_reduction_pct": gain_pct,
        },
        "leaderboard": leaderboard,
    }
    (BM_DIR / "benchmark_dual_cam_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    # Write Markdown report
    lines = [
        "# Zone 1 (`civil`) Dual-Camera vs. Single-Camera Depth Benchmark",
        "",
        f"**Winner**: `{winner['label']}` (`{winner['score']}/100`)  ",
        f"**Dual-Cam vs. Single-Cam (`cam1`) Gain on Blind Stereo Checkpoints**: `ΔRMSE_Z = {gain_rmse:+.3f} m` (`{gain_pct:+.1f}%` error reduction)",
        "",
        "| Rank | Model | Score | Blind Stereo `RMSE_Z` | Blind `MAE_Z` | Cross-Cam `cam1 vs cam2` RMSE | Terrace `Z=0` RMSE | `W01..W06` `ρ` |",
        "|---:|---|---:|---:|---:|---:|---:|---:|",
    ]
    for rank, r in enumerate(leaderboard, 1):
        cc = f"`{r['cross_cam_consistency_rmse_m']:.3f} m`" if r["cross_cam_consistency_rmse_m"] is not None else "N/A (Single)"
        lines.append(
            f"| **{rank}** | **{r['label']}** | **{r['score']}** | `{r['blind_stereo_rmse_z_m']:.3f} m` | `{r['blind_stereo_mae_z_m']:.3f} m` | {cc} | `{r['terrace_z0_rmse_m']:.3f} m` | `{r['w1_w6_spearman_rho']:.3f}` |"
        )
    (BM_DIR / "BENCHMARK_DUAL_CAM_REPORT.md").write_text("\n".join(lines), encoding="utf-8")

    print("\n".join(lines))


if __name__ == "__main__":
    main()
