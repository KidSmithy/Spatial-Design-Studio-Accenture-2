"""
Generate Zone 4 (Huntington) v7 Un-Blurred 1.35x Sculpted MoGe-2 Progressive Shaving Series
------------------------------------------------------------------------------------------
Replaces the Gaussian-blurred / damped (0.45x / 0.70x / 0.85x) early relief in v6 with
un-blurred, un-damped MoGe-2 optical relative relief (3x3 median de-speckle only + 1.35x
zero-mean local relief sharpening), while preserving:
  1. Strict downward-only progressive shaving (Z_k <= Z_{k-1}, zero convex fill/mounds)
  2. Flat Z = 0.0 m Week 1 (M01) baseline & flat 0.0 m outer 40.0 m x 42.19 m tabletop
  3. Localized untouched 0.0 m ground patches around concave dig pockets in M02-M03
  4. Frozen sculpted M08 North pit floor in M09-M11 while only the approved T2 South pit shaves
  5. Mean-matched audited excavation volumes (~8,297 m3 cumulative, within +/-3% of v6)

Outputs North-up (row 0 = North, shape 85x81, float64) arrays into:
  blender_soilworks/huntington/heightfields/huntington_v7_sculpted_series.npz
consumed identically by both `maquette_blender_builder.py` and `export_strata_layers_pack.py`.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2
import numpy as np

SCRIPTS_HUNT = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPTS_HUNT.parents[1]
sys.path.insert(0, str(SCRIPTS_HUNT))

import huntington_moge2_prep as prep  # noqa: E402

HUNT_ROOT = PROJECT_ROOT / "blender_soilworks" / "huntington"
HF_DIR = HUNT_ROOT / "heightfields"
AI_DIR = HUNT_ROOT / "ai_boundary"
ANCHORS_JSON = HUNT_ROOT / "wall_toe_verification" / "gemini_wall_toe_anchors.json"
RAW_2026_DIR = PROJECT_ROOT / "blender_soilworks" / "huntington_v2_optical" / "raw_depths_2026"
OUT_NPZ = HF_DIR / "huntington_v7_sculpted_series.npz"

RELIEF_GAIN = 1.35
MIN_Z_CLAMP = -7.65


def _trim_vertex_mask(mask: np.ndarray, vis_z0: np.ndarray | None, border: int = 3) -> np.ndarray:
    out = mask.astype(bool).copy()
    if vis_z0 is not None and vis_z0.shape == out.shape:
        out &= vis_z0.astype(bool)
    if border > 0:
        b = int(border)
        out[:b, :] = False
        out[-b:, :] = False
        out[:, :b] = False
        out[:, -b:] = False
    return out


def _backproject_masked_dem(
    depth_m: np.ndarray,
    rays,
    site_w: float,
    site_l: float,
    exclude_mask: np.ndarray | None = None,
) -> tuple[np.ndarray, int]:
    """
    Back-projects MoGe-2 calibrated depth onto the (NY, NX) site grid while strictly
    excluding non-soil object pixels BEFORE projection, then spatially inpainting any
    empty DEM cells purely from surrounding unmasked cells of the SAME week.
    """
    d_in = depth_m.astype(np.float32).copy()
    if exclude_mask is not None:
        d_in[exclude_mask] = np.nan

    dwx, dwy, dwz, C = rays
    d = d_in[::2, ::2]
    rx, ry, rz = dwx[::2, ::2], dwy[::2, ::2], dwz[::2, ::2]
    valid = np.isfinite(d) & (d > 2.0) & (d < 160.0)
    Xw = C[0] + d * rx
    Yw = C[1] + d * ry
    Zw = C[2] + d * rz

    hw, hl = site_w / 2.0, site_l / 2.0
    nx, ny = prep.NX, prep.NY
    in_site = valid & (Xw >= -hw) & (Xw <= hw) & (Yw >= -hl) & (Yw <= hl) & (Zw >= -14.0) & (Zw <= 8.0)

    ix = np.clip(((Xw[in_site] + hw) / site_w * (nx - 1)).round().astype(np.int32), 0, nx - 1)
    iy = np.clip(((Yw[in_site] + hl) / site_l * (ny - 1)).round().astype(np.int32), 0, ny - 1)
    zv = Zw[in_site].astype(np.float64)

    flat_idx = iy * nx + ix
    sums = np.bincount(flat_idx, weights=zv, minlength=ny * nx)
    cnts = np.bincount(flat_idx, minlength=ny * nx)

    dem = np.full(ny * nx, np.nan, dtype=np.float32)
    has = cnts > 0
    dem[has] = (sums[has] / cnts[has]).astype(np.float32)
    dem = dem.reshape(ny, nx)

    miss = (~np.isfinite(dem)).astype(np.uint8)
    n_miss = int(miss.sum())
    if n_miss > 0:
        fill_val = float(np.nanmedian(dem)) if np.any(np.isfinite(dem)) else 0.0
        dem_inp = cv2.inpaint(
            np.where(np.isfinite(dem), dem, fill_val).astype(np.float32),
            miss * 255,
            5,
            cv2.INPAINT_TELEA,
        )
        # Light 3x3 smoothing strictly on the spatially inpainted cells so seams blend cleanly
        dem_smooth = cv2.GaussianBlur(dem_inp, (3, 3), 0.8)
        dem = np.where(miss > 0, dem_smooth, dem_inp)
    return dem, n_miss


def generate_v7_series(nonsoil_mask_dir: Path | None = None) -> Path:
    cal = json.loads(prep.CAL_JSON.read_text(encoding="utf-8"))
    anchors = json.loads(ANCHORS_JSON.read_text(encoding="utf-8"))
    manifest = json.loads((HF_DIR / "milestones_manifest.json").read_text(encoding="utf-8"))

    img_w, img_h = int(cal["image_size"][0]), int(cal["image_size"][1])
    site_w, site_l = float(cal["site_width_x_m"]), float(cal["site_length_y_m"])
    K = np.array(cal["K"], dtype=np.float64)
    R = np.array(cal["R"], dtype=np.float64)
    t = np.array(cal["t"], dtype=np.float64)

    d_plane, Xw_0, Yw_0, rays = prep.compute_plane_rays(K, R, t, img_w, img_h)
    ring_mask = prep.build_static_ring_mask(Xw_0, Yw_0, d_plane, site_w, site_l)
    ring_sub = np.flatnonzero(ring_mask)[::4]
    y_ring = d_plane.ravel()[ring_sub].astype(np.float64)

    raw_dems: dict[str, np.ndarray] = {}
    masked_stats: dict[str, dict] = {}
    for m_idx in range(1, 12):
        code = f"M{m_idx:02d}"
        m2_raw = np.load(RAW_2026_DIR / f"{code}_sota2026.npz")["moge2_depth"].astype(np.float32)

        excl_mask = None
        if nonsoil_mask_dir is not None and m_idx >= 6:
            mp = nonsoil_mask_dir / f"{code}_nonsoil_depth_mask.png"
            if mp.exists():
                m_u8 = cv2.imread(str(mp), cv2.IMREAD_GRAYSCALE)
                if m_u8 is not None and m_u8.shape == m2_raw.shape:
                    excl_mask = m_u8 > 127

        xm = m2_raw.ravel()[ring_sub].astype(np.float64)
        okm = np.isfinite(xm) & (xm > 0.5) & (xm < 250.0)
        if excl_mask is not None:
            okm &= (~excl_mask.ravel()[ring_sub])
        am, bm, _ = prep.robust_affine_fit(xm[okm], y_ring[okm])
        m2_cal = np.clip(am * m2_raw + bm, 1.0, 200.0)

        if excl_mask is not None:
            dem, n_miss = _backproject_masked_dem(m2_cal, rays, site_w, site_l, exclude_mask=excl_mask)
            raw_dems[code] = dem
            masked_stats[code] = {
                "mask_px_pct": round(100.0 * float(excl_mask.mean()), 2),
                "dem_cells_inpainted": n_miss,
            }
            print(f"  [v8 mask] {code}: excluded {masked_stats[code]['mask_px_pct']:.1f}% depth px -> inpainted {n_miss} DEM cells")
        else:
            raw_dems[code] = prep.backproject_to_dem(m2_cal, rays, site_w, site_l)

    nx, ny = prep.NX, prep.NY
    hw, hl = site_w / 2.0, site_l / 2.0
    xs = np.linspace(-hw, hw, nx)
    ys_su = np.linspace(-hl, hl, ny)
    _, YY = np.meshgrid(xs, ys_su)
    cell_area = (site_w / (nx - 1)) * (site_l / (ny - 1))

    m04_n = float(anchors["M04"]["north_z_m"])
    m04_s = float(anchors["M04"]["west_south_z_m"])
    north_z_seq = {"M01": 0.0, "M02": round(0.28 * m04_n, 3), "M03": round(0.62 * m04_n, 3)}
    south_z_seq = {"M01": 0.0, "M02": round(0.22 * m04_s, 3), "M03": round(0.55 * m04_s, 3)}
    for m_idx in range(4, 12):
        c = f"M{m_idx:02d}"
        north_z_seq[c] = float(anchors[c]["north_z_m"])
        south_z_seq[c] = float(anchors[c]["west_south_z_m"])
    for m_idx in range(5, 10):
        cp, cc = f"M{m_idx-1:02d}", f"M{m_idx:02d}"
        if not anchors[cc]["concrete_deck_visible"]:
            north_z_seq[cc] = min(north_z_seq[cc], north_z_seq[cp] + 0.15)
        south_z_seq[cc] = min(south_z_seq[cc], south_z_seq[cp] + 0.15)

    pit_mask = np.load(AI_DIR / "pit_mask_b2_patched.npy").astype(bool)
    vis_z0 = np.load(AI_DIR / "zone4_world_masks.npz")["vis_z0"].astype(bool)
    cands = np.load(AI_DIR / "zone4_m09_m11_bbox_candidates.npz")

    master_v = _trim_vertex_mask(pit_mask, vis_z0, border=3)
    t2_by_code = {
        f"M{k:02d}": _trim_vertex_mask(cands[f"C_M{k:02d}"], vis_z0, border=3) & master_v
        for k in (9, 10, 11)
    }

    milestones = sorted(manifest["milestones"], key=lambda e: int(e["milestone_index"]))
    dem_m01 = raw_dems["M01"]
    Z_prev = np.zeros((ny, nx), dtype=np.float64)
    out_arrays: dict[str, np.ndarray] = {}
    summary = []

    print("Code | std_m | p95-p05 | avg_m | min_m | cum_vol_m3 | pct_0m | mono_viol")
    for entry in milestones:
        idx = int(entry["milestone_index"])
        code = entry["code"]
        Z6_raw = np.flipud(np.load(entry["heightfield_npy"]).astype(np.float64))

        if idx == 1:
            Z_cur = np.zeros((ny, nx), dtype=np.float64)
        else:
            act = t2_by_code[code] if idx >= 9 else master_v
            act_su = np.flipud(act)

            blend_ns = np.clip((YY + 4.0) / 10.0, 0.0, 1.0)
            blend_ns = blend_ns * blend_ns * (3.0 - 2.0 * blend_ns)
            z_env_su = south_z_seq[code] * (1.0 - blend_ns) + north_z_seq[code] * blend_ns

            # Un-blurred, un-damped MoGe-2 relative relief (3x3 median removes single-cell ray holes only)
            rel_raw = raw_dems[code] - dem_m01
            rel_clean = cv2.medianBlur(rel_raw.astype(np.float32), 3).astype(np.float64)
            rel_zm = rel_clean - float(np.mean(rel_clean[act_su]))
            rel_sharp = np.clip(rel_zm * RELIEF_GAIN, -2.5, 2.8)

            z_v7_pre = z_env_su + rel_sharp
            v6_raw_su = np.flipud(Z6_raw)
            mean_shift = float(np.mean(v6_raw_su[act_su]) - np.mean(z_v7_pre[act_su]))
            if idx in (2, 3):
                mean_shift = float(np.clip(mean_shift, -0.35, 0.35))
            Z7_raw_su = np.clip(z_v7_pre + mean_shift, MIN_Z_CLAMP, 0.0)
            Z7_raw = np.flipud(Z7_raw_su)

            Z_cur = Z_prev.copy()
            Z_cur[act] = np.minimum(Z_prev[act], Z7_raw[act])
            Z_cur[~master_v] = 0.0

        # Strict assertions
        mono_viol = int(np.sum(Z_cur > Z_prev + 1e-12))
        assert mono_viol == 0, f"Monotonic violation on {code}: {mono_viol}"
        assert float(np.max(np.abs(Z_cur[~master_v]))) == 0.0, f"Non-zero tabletop outside pit on {code}"
        if idx >= 9:
            frozen_cur = master_v & ~t2_by_code[code]
            frozen_diff = float(np.max(np.abs(Z_cur[frozen_cur] - Z_prev[frozen_cur])))
            assert frozen_diff == 0.0, f"Frozen zone moved on {code}: {frozen_diff}"
            north_perm = master_v & ~(t2_by_code["M09"] | t2_by_code["M10"] | t2_by_code["M11"])
            north_diff = float(np.max(np.abs(Z_cur[north_perm] - out_arrays["M08"][north_perm])))
            assert north_diff == 0.0, f"Permanent North pit moved on {code}: {north_diff}"

        out_arrays[code] = Z_cur
        vals = Z_cur[master_v]
        span = float(np.percentile(vals, 95) - np.percentile(vals, 5))
        vol = float(np.sum(-vals) * cell_area)
        pct0 = 100.0 * float(np.mean(vals > -0.05))
        summary.append({
            "code": code,
            "std_m": round(float(vals.std()), 3),
            "p95_p05_m": round(span, 3),
            "avg_m": round(float(vals.mean()), 3),
            "min_m": round(float(vals.min()), 3),
            "cum_vol_m3": round(vol, 1),
            "pct_0m": round(pct0, 1),
        })
        print(f"{code:4s} | {vals.std():5.2f} | {span:7.2f} | {vals.mean():+5.2f} | {vals.min():+5.2f} | {vol:10.1f} | {pct0:5.1f}% | {mono_viol}")
        Z_prev = Z_cur

    meta = {
        "version": "v8_nonsoil_clean_1.35x" if nonsoil_mask_dir is not None else "v7_sculpted_1.35x",
        "orientation": "north_up_row0_is_north",
        "relief_gain": RELIEF_GAIN,
        "min_z_clamp": MIN_Z_CLAMP,
        "nonsoil_masked": masked_stats,
        "milestones": summary,
    }
    np.savez_compressed(
        OUT_NPZ,
        **out_arrays,
        meta_json=np.array(json.dumps(meta)),
    )
    print(f"\nWrote deterministic {meta['version']} sculpted series: {OUT_NPZ} ({OUT_NPZ.stat().st_size / 1024:.1f} KB)")
    return OUT_NPZ


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--nonsoil-mask-dir",
        type=Path,
        default=None,
        help="Optional directory containing M06..M11_nonsoil_depth_mask.png for v8 clean back-projection",
    )
    args = ap.parse_args()
    generate_v7_series(nonsoil_mask_dir=args.nonsoil_mask_dir)
