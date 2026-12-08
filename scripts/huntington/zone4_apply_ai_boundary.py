"""
Zone 4 (Huntington) — Apply & Patch Option B2 (SAM 2.1 + Hybrid G38+MoGe-2) AI Boundary
---------------------------------------------------------------------------------------
Heals all transient occlusion missing patches in Option B2's cached world masks
(`zone4_world_masks.npz`, $0 extra GPU cost):
  1. Regional Temporal Merge:
       - Core open-pit consensus: M04..M08 (>= 3 of 5 weeks) -> tight NW notch & SW pier
       - Pre-crane clean NE merge: M03..M05 (>= 2 of 3 weeks) strictly in NE (X >= 0, Y >= 4)
         -> 100% heals the M07..M11 white tower-crane bite without inflating NW driveway!
  2. Edge-Bite & Pinhole Healing:
       - 5x5 elliptical morphological close + largest connected component + full interior hole fill
       - Convex-hull wall-chord bridge for small concave bites < 20.0 m2 (heals South foreground
         hose coils & equipment shadows while preserving large true stepped NW/SW geometry)
  3. Final Strict In-Frame Clip & Stepped Architectural Polygon:
       - Re-applies strict vis_z0 clip (exact 0 off-screen SE blind cells)
       - Removes diagonal pinches and extracts `pit_rim_world_xy_m` via approxPolyDP(eps=0.80m)

Outputs (non-destructive — zero .blend, .glb, GCS, or frontend files modified):
  - blender_soilworks/huntington/ai_boundary/pit_mask_b2_patched.npy
  - blender_soilworks/huntington/ai_boundary/zone4_ai_boundary.json
  - blender_soilworks/huntington/ai_boundary/zone4_b2_patch_before_after.png
  - blender_soilworks/huntington/ai_boundary/zone4_b2_patched_cctv_verify.png
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import List, Tuple

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[2]
HUNT_ROOT = PROJECT_ROOT / "blender_soilworks" / "huntington"
HF_DIR = HUNT_ROOT / "heightfields"
CLEAN_DIR = PROJECT_ROOT / "blender_soilworks" / "huntington_v2_optical" / "clean_plates"
MANIFEST_PATH = HF_DIR / "milestones_manifest.json"
AI_DIR = HUNT_ROOT / "ai_boundary"
NPZ_PATH = AI_DIR / "zone4_world_masks.npz"
ARTIFACT_DIR = Path(r"C:\Users\Rald999\.gemini\antigravity\brain\b9fe6d51-e22f-44ea-8808-e8a87cfb3665")

IMG_W, IMG_H = 1920, 1080


def _remove_diagonal_pinches(mask: np.ndarray) -> np.ndarray:
    m = mask.copy()
    rows, cols = m.shape
    for _ in range(12):
        changed = False
        for r in range(rows - 1):
            for c in range(cols - 1):
                a, b = m[r, c], m[r, c + 1]
                d, e = m[r + 1, c], m[r + 1, c + 1]
                if a and e and (not b) and (not d):
                    m[r, c + 1] = True
                    changed = True
                elif b and d and (not a) and (not e):
                    m[r, c] = True
                    changed = True
        if not changed:
            break
    return m


def _fill_all_interior_holes(mask_bool: np.ndarray) -> Tuple[np.ndarray, int]:
    u8 = mask_bool.astype(np.uint8) * 255
    inv = cv2.bitwise_not(u8)
    n_lbl, labels, stats, _ = cv2.connectedComponentsWithStats(inv, connectivity=4)
    h, w = u8.shape
    filled = 0
    for idx in range(1, n_lbl):
        left, top = stats[idx, cv2.CC_STAT_LEFT], stats[idx, cv2.CC_STAT_TOP]
        right = left + stats[idx, cv2.CC_STAT_WIDTH]
        bot = top + stats[idx, cv2.CC_STAT_HEIGHT]
        if left == 0 or top == 0 or right >= w or bot >= h:
            continue
        u8[labels == idx] = 255
        filled += 1
    return u8 > 127, filled


def _bridge_small_concave_bites(
    mask_bool: np.ndarray,
    cell_area_m2: float,
    max_bite_m2: float = 20.0,
    protect_mask: np.ndarray | None = None,
) -> Tuple[np.ndarray, int]:
    """Fill small concave edge bites (< max_bite_m2) against the convex hull, preserving macro notches."""
    u8 = mask_bool.astype(np.uint8) * 255
    cnts, _ = cv2.findContours(u8, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not cnts:
        return mask_bool, 0
    cnt = max(cnts, key=cv2.contourArea)
    hull = cv2.convexHull(cnt)
    hull_u8 = np.zeros_like(u8)
    cv2.fillPoly(hull_u8, [hull], 255)
    diff = (hull_u8 > 127) & (~mask_bool)
    if protect_mask is not None:
        diff &= ~protect_mask

    n_lbl, labels, stats, _ = cv2.connectedComponentsWithStats(diff.astype(np.uint8) * 255, connectivity=4)
    out = mask_bool.copy()
    bridged = 0
    for idx in range(1, n_lbl):
        area_m2 = float(stats[idx, cv2.CC_STAT_AREA]) * cell_area_m2
        if area_m2 < max_bite_m2:
            out[labels == idx] = True
            bridged += 1
    return out, bridged


def mask_to_world_polygon(mask_bool: np.ndarray, xs: np.ndarray, ys: np.ndarray, eps_m: float = 0.80) -> List[List[float]]:
    u8 = mask_bool.astype(np.uint8) * 255
    cnts, _ = cv2.findContours(u8, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not cnts:
        return []
    cnt = max(cnts, key=cv2.contourArea).reshape(-1, 2)
    dx = abs(float(xs[1] - xs[0]))
    eps_px = max(1.0, eps_m / dx)
    approx = cv2.approxPolyDP(cnt.astype(np.float32), eps_px, closed=True).reshape(-1, 2)
    pts_xy: List[List[float]] = []
    for cx_i, cy_i in approx:
        ix = int(np.clip(round(cx_i), 0, len(xs) - 1))
        iy = int(np.clip(round(cy_i), 0, len(ys) - 1))
        pts_xy.append([round(float(xs[ix]), 3), round(float(ys[iy]), 3)])
    return pts_xy


def main() -> int:
    npz = np.load(str(NPZ_PATH))
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))

    xs = npz["xs"].astype(np.float64)
    ys = npz["ys"].astype(np.float64)
    vis_z0 = npz["vis_z0"].astype(bool)
    blind_z0 = ~vis_z0

    dx_m = abs(float(xs[1] - xs[0]))
    dy_m = abs(float(ys[1] - ys[0]))
    cell_area = dx_m * dy_m
    GX, GY = np.meshgrid(xs, ys)

    nw_probe = (GX <= -11.0) & (GY >= 11.5)
    crane_zone = (GX >= 4.0) & (GX <= 16.0) & (GY >= 10.0)

    raw_b2_consensus = npz["sam2_hybrid_consensus"].astype(bool)

    # Step 1: Regional Temporal Merge
    # Core open-pit consensus (M04..M08, vote >= 3/5) preserves tight NW notch & SW pier
    open_stack = np.stack([npz[f"sam2_hybrid_M{w:02d}"].astype(bool) for w in range(4, 9)], axis=0)
    core_mask = open_stack.sum(axis=0) >= 3

    # Pre-crane clean NE merge (M03..M05, vote >= 2/3) strictly inside NE quadrant (X >= 0, Y >= 4)
    precrane_stack = np.stack([npz[f"sam2_hybrid_M{w:02d}"].astype(bool) for w in (3, 4, 5)], axis=0)
    precrane_ne = (precrane_stack.sum(axis=0) >= 2) & (GX >= 0.0) & (GY >= 4.0)

    merged = core_mask | precrane_ne

    # Step 2: Morphological Close + Largest Component + Interior Hole Fill + Small Bite Bridge
    u8 = merged.astype(np.uint8) * 255
    u8 = cv2.morphologyEx(u8, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
    n_lbl, labels, stats, _ = cv2.connectedComponentsWithStats(u8, connectivity=8)
    best_lbl = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    healed = labels == best_lbl
    healed, holes_filled = _fill_all_interior_holes(healed)
    nw_protect = (GX <= -10.0) & (GY >= 8.0)
    healed, bites_bridged = _bridge_small_concave_bites(healed, cell_area, max_bite_m2=20.0, protect_mask=nw_protect)

    # Step 3: Strict Final In-Frame Clip & Pinch Removal
    patched = healed & vis_z0
    # Re-ensure single connected component after clipping
    n2, l2, s2, _ = cv2.connectedComponentsWithStats(patched.astype(np.uint8) * 255, connectivity=4)
    best2 = 1 + int(np.argmax(s2[1:, cv2.CC_STAT_AREA]))
    patched = l2 == best2
    patched = _remove_diagonal_pinches(patched) & vis_z0
    patched, holes_filled_post = _fill_all_interior_holes(patched)

    # Verify topology
    n_final, _, _, _ = cv2.connectedComponentsWithStats(patched.astype(np.uint8) * 255, connectivity=4)
    _, remaining_holes = _fill_all_interior_holes(patched)
    se_blind_cells = int((patched & blind_z0).sum())
    crane_cov_pct = round(100.0 * float((patched & crane_zone).sum()) / max(1, int(crane_zone.sum())), 1)
    nw_leak_pct = round(100.0 * float((patched & nw_probe).sum()) / max(1, int(nw_probe.sum())), 1)

    master_area_m2 = round(float(patched.sum()) * cell_area, 1)
    raw_b2_area_m2 = round(float(raw_b2_consensus.sum()) * cell_area, 1)
    added_mask = patched & (~raw_b2_consensus)
    added_cells = int(added_mask.sum())

    pit_rim_xy = mask_to_world_polygon(patched, xs, ys, eps_m=0.80)

    # Non-destructive volumetric impact preview (M02..M11: Legacy Rect vs Patched Option B2)
    vol_preview = []
    Z_prev = np.load(HF_DIR / "M01_moge2_heightfield.npy").astype(np.float64)
    for w in range(2, 12):
        code = f"M{w:02d}"
        Z_cur = np.load(HF_DIR / f"{code}_moge2_heightfield.npy").astype(np.float64)
        dz = Z_prev - Z_cur
        leg_cut = float(np.maximum(dz, 0.0).sum() * cell_area)
        leg_fill = float(np.maximum(-dz, 0.0).sum() * cell_area)
        b2_cut = float(np.maximum(dz[patched], 0.0).sum() * cell_area)
        b2_fill = float(np.maximum(-dz[patched], 0.0).sum() * cell_area)
        vol_preview.append({
            "code": code,
            "legacy_cut_m3": round(leg_cut, 1),
            "patched_b2_cut_m3": round(b2_cut, 1),
            "legacy_fill_m3": round(leg_fill, 1),
            "patched_b2_fill_m3": round(b2_fill, 1),
        })
        Z_prev = Z_cur

    # Save outputs
    np.save(str(AI_DIR / "pit_mask_b2_patched.npy"), patched)
    cfg = {
        "zone": "huntington",
        "ai_boundary_method": "option_b2_sam2.1_hiera_large_hybrid_g38_moge2_patched",
        "raw_b2_area_m2": raw_b2_area_m2,
        "master_area_m2": master_area_m2,
        "patched_cells_added": added_cells,
        "patched_area_added_m2": round(added_cells * cell_area, 1),
        "holes_filled": holes_filled + holes_filled_post,
        "small_bites_bridged": bites_bridged,
        "se_blind_cells": se_blind_cells,
        "crane_zone_cov_pct": crane_cov_pct,
        "nw_driveway_leak_pct": nw_leak_pct,
        "num_components": n_final - 1,
        "remaining_interior_holes": remaining_holes,
        "pit_rim_world_xy_m": pit_rim_xy,
        "volumetric_impact_preview": vol_preview,
    }
    (AI_DIR / "zone4_ai_boundary.json").write_text(json.dumps(cfg, indent=2), encoding="utf-8")

    # -----------------------------------------------------------------------
    # Visual 1: Before / Patch Diff / Final Patched Master Block + Collar
    # -----------------------------------------------------------------------
    scale = 7
    ny, nx = patched.shape
    W_p, H_p = nx * scale, ny * scale

    def _make_world_card(title: str, sub: str, draw_fn) -> np.ndarray:
        card = np.full((H_p + 64, W_p, 3), 22, dtype=np.uint8)
        bg = np.full((H_p, W_p, 3), 38, dtype=np.uint8)
        b_up = cv2.resize(blind_z0.astype(np.uint8) * 255, (W_p, H_p), interpolation=cv2.INTER_NEAREST) > 127
        bg[b_up] = (45, 35, 95)
        nw_up = cv2.resize(nw_probe.astype(np.uint8) * 255, (W_p, H_p), interpolation=cv2.INTER_NEAREST) > 127
        bg[nw_up] = (80, 68, 56)
        draw_fn(bg)
        cv2.putText(bg, "NW Notch", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.52, (215, 225, 235), 1, cv2.LINE_AA)
        cv2.putText(bg, "SE Blind", (W_p - 100, H_p - 14), cv2.FONT_HERSHEY_SIMPLEX, 0.52, (160, 160, 255), 1, cv2.LINE_AA)
        card[64:, :] = bg
        cv2.putText(card, title, (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.56, (248, 250, 252), 2, cv2.LINE_AA)
        cv2.putText(card, sub, (10, 49), cv2.FONT_HERSHEY_SIMPLEX, 0.44, (195, 212, 228), 1, cv2.LINE_AA)
        return card

    def _draw_raw(bg):
        m_up = cv2.resize(raw_b2_consensus.astype(np.uint8) * 255, (W_p, H_p), interpolation=cv2.INTER_NEAREST) > 127
        bg[m_up] = (0.45 * bg[m_up].astype(np.float32) + 0.55 * np.array([245, 90, 210], dtype=np.float32)).astype(np.uint8)
        cnts, _ = cv2.findContours(m_up.astype(np.uint8) * 255, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(bg, cnts, -1, (245, 90, 210), 2, cv2.LINE_AA)

    def _draw_diff(bg):
        _draw_raw(bg)
        a_up = cv2.resize(added_mask.astype(np.uint8) * 255, (W_p, H_p), interpolation=cv2.INTER_NEAREST) > 127
        bg[a_up] = (255, 235, 30)  # bright cyan-yellow patch highlight

    def _draw_final(bg):
        # 3-cell Blender collar preview
        collar = cv2.dilate(patched.astype(np.uint8) * 255, np.ones((7, 7), np.uint8)) > 127
        c_up = cv2.resize(collar.astype(np.uint8) * 255, (W_p, H_p), interpolation=cv2.INTER_NEAREST) > 127
        bg[c_up] = (72, 82, 92)
        m_up = cv2.resize(patched.astype(np.uint8) * 255, (W_p, H_p), interpolation=cv2.INTER_NEAREST) > 127
        bg[m_up] = (0.42 * bg[m_up].astype(np.float32) + 0.58 * np.array([60, 225, 110], dtype=np.float32)).astype(np.uint8)
        # Draw simplified gold stepped polygon
        poly_px = []
        for wx, wy in pit_rim_xy:
            ix = int(round((wx - xs[0]) / (xs[-1] - xs[0]) * (W_p - 1)))
            iy = int(round((wy - ys[0]) / (ys[-1] - ys[0]) * (H_p - 1)))
            poly_px.append([ix, iy])
        if len(poly_px) >= 3:
            cv2.polylines(bg, [np.array(poly_px, dtype=np.int32).reshape(-1, 1, 2)], True, (30, 215, 255), 3, cv2.LINE_AA)

    c1 = _make_world_card("1. Raw Option B2 Consensus", f"Area: {raw_b2_area_m2:.0f} m2 | Crane bite in NE", _draw_raw)
    c2 = _make_world_card("2. Patched Missing Regions (Cyan)", f"+{added_cells} cells (+{cfg['patched_area_added_m2']:.0f} m2) | {bites_bridged} bites bridged", _draw_diff)
    c3 = _make_world_card("3. Final Patched Master + Rim", f"Area: {master_area_m2:.0f} m2 | Crane={crane_cov_pct}% | Blind={se_blind_cells}", _draw_final)
    before_after = np.hstack([c1, c2, c3])
    p_ba = AI_DIR / "zone4_b2_patch_before_after.png"
    cv2.imwrite(str(p_ba), before_after)
    shutil.copy2(p_ba, ARTIFACT_DIR / p_ba.name)

    # -----------------------------------------------------------------------
    # Visual 2: 2x2 CCTV Verification Overlay (M04, M05, M08, M11)
    # -----------------------------------------------------------------------
    cal = manifest["calibrated_camera"]
    K = np.array(cal["K"], dtype=np.float64)
    R = np.array(cal["R"], dtype=np.float64)
    t = np.array(cal["t"], dtype=np.float64).reshape(3, 1)
    rvec, _ = cv2.Rodrigues(R)

    cctv_panels = []
    for code in ("M04", "M05", "M08", "M11"):
        img = cv2.imread(str(CLEAN_DIR / f"{code}_clean.png"))
        Z = np.load(HF_DIR / f"{code}_moge2_heightfield.npy").astype(np.float64)
        # Project patched master block polygon at Z_surface (sampled along polygon) for accurate pit-floor lock
        pts3 = []
        for wx, wy in pit_rim_xy:
            ix = int(np.clip(round((wx - xs[0]) / (xs[-1] - xs[0]) * (nx - 1)), 0, nx - 1))
            iy = int(np.clip(round((wy - ys[0]) / (ys[-1] - ys[0]) * (ny - 1)), 0, ny - 1))
            pts3.append([wx, wy, float(Z[iy, ix])])
        p2, _ = cv2.projectPoints(np.array(pts3, dtype=np.float64), rvec, t, K, None)
        poly_i = np.round(p2.reshape(-1, 2)).astype(np.int32).reshape(-1, 1, 2)

        vis = img.copy()
        ov = vis.copy()
        cv2.fillPoly(ov, [poly_i], (40, 220, 120))
        vis = cv2.addWeighted(vis, 0.76, ov, 0.24, 0.0)
        cv2.polylines(vis, [poly_i], True, (0, 225, 255), 5, cv2.LINE_AA)
        cv2.rectangle(vis, (0, 0), (IMG_W, 64), (18, 22, 28), -1)
        cv2.putText(
            vis,
            f"Zone 4 Patched Option B2 Master Rim ({master_area_m2:.0f} m2, {len(pit_rim_xy)} vtx) -> {code}",
            (18, 42),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.88,
            (245, 250, 255),
            2,
            cv2.LINE_AA,
        )
        cctv_panels.append(cv2.resize(vis, (960, 540), interpolation=cv2.INTER_AREA))

    cctv_grid = np.vstack([np.hstack([cctv_panels[0], cctv_panels[1]]), np.hstack([cctv_panels[2], cctv_panels[3]])])
    p_cctv = AI_DIR / "zone4_b2_patched_cctv_verify.png"
    cv2.imwrite(str(p_cctv), cctv_grid)
    shutil.copy2(p_cctv, ARTIFACT_DIR / p_cctv.name)

    print(json.dumps(cfg, indent=2))

    # Automated Assertions
    assert se_blind_cells == 0, f"Expected 0 SE blind cells, got {se_blind_cells}"
    assert crane_cov_pct >= 95.0, f"Expected crane_cov >= 95%, got {crane_cov_pct}%"
    assert nw_leak_pct <= 45.0, f"Expected nw_leak <= 45%, got {nw_leak_pct}%"
    assert remaining_holes == 0, f"Expected 0 interior holes, got {remaining_holes}"
    assert (n_final - 1) == 1, f"Expected 1 connected component, got {n_final - 1}"
    print("\nALL AUTOMATED ASSERTIONS PASSED!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
