"""
Phase 1: Zone 4 (Huntington) M09-M11 South Open-Groundwork Bounding Box Review
------------------------------------------------------------------------------
Non-destructive visual comparison of 3 candidate bounding boxes (A, B, C) for
Weeks 9, 10, and 11 (M09, M10, M11) — zero Blender builds, zero GCS uploads.

Candidates:
  A - Raw Healed SAM 2.1:
      sam2_hybrid_MXX & master_pit -> 5x5 close -> largest CC -> interior hole fill.
  B - Architectural Cleaned Polygon:
      Candidate A + concave equipment/crane bite bridging (<35 m2) + morphological
      opening to trim narrow slivers + approxPolyDP(eps=0.80m) straight CAD walls.
  C - Locked Transfer-Wall South Pit (M10-M11 Consistent):
      Clean architectural M09 (NE concrete deck excluded) + clean straight-edge
      South pit locked to M10's concrete transfer wall (Y <= -2.5m, full West
      retaining wall restored) for BOTH M10 and M11.

Outputs (strictly inside blender_soilworks/huntington/ai_boundary/):
  - zone4_m09_m11_bbox_candidates.png  (3x3 CCTV overlay: Z=0m yellow + Z=-4.5m cyan)
  - zone4_m09_m11_bbox_topdown.png     (3x3 metric top-down footprint vs M04-M08 master)
  - zone4_m09_m11_bbox_candidates.json (exact polygons & metrics)
  - zone4_m09_m11_bbox_candidates.npz  (boolean masks ready for Phase 2)
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Tuple

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[2]
HUNT_ROOT = PROJECT_ROOT / "blender_soilworks" / "huntington"
AI_DIR = HUNT_ROOT / "ai_boundary"
NPZ_PATH = AI_DIR / "zone4_world_masks.npz"
MASTER_MASK_PATH = AI_DIR / "pit_mask_b2_patched.npy"
CAL_PATH = PROJECT_ROOT / "blender_soilworks" / "huntington_v2_optical" / "calibrated_camera.json"
CLEAN_DIR = PROJECT_ROOT / "blender_soilworks" / "huntington_v2_optical" / "clean_plates"


def _remove_diagonal_pinches(mask: np.ndarray, allowed: np.ndarray) -> np.ndarray:
    m = (mask & allowed).copy()
    rows, cols = m.shape
    for _ in range(12):
        changed = False
        for r in range(rows - 1):
            for c in range(cols - 1):
                a, b = m[r, c], m[r, c + 1]
                d, e = m[r + 1, c], m[r + 1, c + 1]
                if a and e and (not b) and (not d):
                    if allowed[r, c + 1]:
                        m[r, c + 1] = True
                    else:
                        m[r + 1, c + 1] = False
                    changed = True
                elif b and d and (not a) and (not e):
                    if allowed[r, c]:
                        m[r, c] = True
                    else:
                        m[r + 1, c] = False
                    changed = True
        if not changed:
            break
    return m & allowed


def _fill_interior_holes(mask: np.ndarray) -> np.ndarray:
    u8 = mask.astype(np.uint8) * 255
    inv = cv2.bitwise_not(u8)
    n_lbl, labels, stats, _ = cv2.connectedComponentsWithStats(inv, connectivity=4)
    h, w = u8.shape
    for idx in range(1, n_lbl):
        l = stats[idx, cv2.CC_STAT_LEFT]
        t = stats[idx, cv2.CC_STAT_TOP]
        r = l + stats[idx, cv2.CC_STAT_WIDTH]
        b = t + stats[idx, cv2.CC_STAT_HEIGHT]
        if l == 0 or t == 0 or r >= w or b >= h:
            continue
        u8[labels == idx] = 255
    return u8 > 127


def _largest_cc4(mask: np.ndarray) -> np.ndarray:
    u8 = mask.astype(np.uint8) * 255
    n_lbl, labels, stats, _ = cv2.connectedComponentsWithStats(u8, connectivity=4)
    if n_lbl <= 1:
        return mask.copy()
    best = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    return labels == best


def _finalize_topology(mask: np.ndarray, allowed: np.ndarray) -> np.ndarray:
    m = _largest_cc4(mask & allowed)
    m = _fill_interior_holes(m) & allowed
    m = _remove_diagonal_pinches(m, allowed)
    m = _largest_cc4(m)
    m = _fill_interior_holes(m) & allowed
    return m


def _bridge_concave_bites(mask: np.ndarray, cell_area: float, max_bite_m2: float = 35.0) -> np.ndarray:
    u8 = mask.astype(np.uint8) * 255
    cnts, _ = cv2.findContours(u8, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not cnts:
        return mask
    cnt = max(cnts, key=cv2.contourArea)
    hull = cv2.convexHull(cnt)
    hull_u8 = np.zeros_like(u8)
    cv2.fillPoly(hull_u8, [hull], 255)
    diff = (hull_u8 > 127) & (~mask)
    n_lbl, labels, stats, _ = cv2.connectedComponentsWithStats(diff.astype(np.uint8) * 255, connectivity=4)
    out = mask.copy()
    for idx in range(1, n_lbl):
        if float(stats[idx, cv2.CC_STAT_AREA]) * cell_area < max_bite_m2:
            out[labels == idx] = True
    return out


def _rasterize_simplified_poly(mask: np.ndarray, eps_px: float = 1.6) -> np.ndarray:
    u8 = mask.astype(np.uint8) * 255
    cnts, _ = cv2.findContours(u8, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not cnts:
        return mask
    cnt = max(cnts, key=cv2.contourArea)
    approx = cv2.approxPolyDP(cnt.astype(np.float32), eps_px, closed=True)
    out = np.zeros_like(u8)
    cv2.fillPoly(out, [np.round(approx).astype(np.int32)], 255)
    return out > 127


def _mask_to_world_poly(mask: np.ndarray, xs: np.ndarray, ys: np.ndarray, eps_m: float = 0.80) -> List[List[float]]:
    u8 = mask.astype(np.uint8) * 255
    cnts, _ = cv2.findContours(u8, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not cnts:
        return []
    cnt = max(cnts, key=cv2.contourArea).reshape(-1, 2)
    dx = abs(float(xs[1] - xs[0]))
    eps_px = max(1.0, eps_m / dx)
    approx = cv2.approxPolyDP(cnt.astype(np.float32), eps_px, closed=True).reshape(-1, 2)
    pts: List[List[float]] = []
    for cx_i, cy_i in approx:
        ix = int(np.clip(round(cx_i), 0, len(xs) - 1))
        iy = int(np.clip(round(cy_i), 0, len(ys) - 1))
        pts.append([round(float(xs[ix]), 3), round(float(ys[iy]), 3)])
    return pts


def build_candidate_a(raw: np.ndarray, allowed: np.ndarray) -> np.ndarray:
    u8 = cv2.morphologyEx((raw & allowed).astype(np.uint8) * 255, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
    return _finalize_topology(u8 > 127, allowed)


def build_candidate_b(raw: np.ndarray, allowed: np.ndarray, cell_area: float) -> np.ndarray:
    m = build_candidate_a(raw, allowed)
    # Trim narrow 2-cell slivers (e.g. M09 NW skinny strip) via gentle opening
    u8 = cv2.morphologyEx(m.astype(np.uint8) * 255, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
    m = _largest_cc4(u8 > 127)
    m = _bridge_concave_bites(m, cell_area, max_bite_m2=35.0)
    m = _rasterize_simplified_poly(m, eps_px=1.6)
    return _finalize_topology(m, allowed)


def build_candidate_c(
    code: str,
    raw_m09: np.ndarray,
    allowed: np.ndarray,
    GY: np.ndarray,
    cell_area: float,
) -> np.ndarray:
    if code == "M09":
        return build_candidate_b(raw_m09, allowed, cell_area)
    # M10 & M11: locked clean South groundwork pit strictly south of the concrete transfer wall (Y <= -2.5m)
    south_locked = allowed & (GY <= -2.5)
    south_locked = _bridge_concave_bites(south_locked, cell_area, max_bite_m2=25.0)
    south_locked = _rasterize_simplified_poly(south_locked, eps_px=1.5)
    return _finalize_topology(south_locked, allowed)


def _draw_dashed_poly(img: np.ndarray, pts: np.ndarray, color: Tuple[int, int, int], thickness: int = 2, dash: int = 12) -> None:
    n = len(pts)
    for i in range(n):
        p0 = pts[i].astype(np.float64)
        p1 = pts[(i + 1) % n].astype(np.float64)
        dist = float(np.linalg.norm(p1 - p0))
        if dist < 1.0:
            continue
        steps = max(1, int(dist / dash))
        for s in range(0, steps, 2):
            t0 = s / steps
            t1 = min(1.0, (s + 1) / steps)
            a = tuple(np.round(p0 + (p1 - p0) * t0).astype(int))
            b = tuple(np.round(p0 + (p1 - p0) * t1).astype(int))
            cv2.line(img, a, b, color, thickness, cv2.LINE_AA)


def main() -> int:
    npz = np.load(str(NPZ_PATH))
    master_mask = np.load(str(MASTER_MASK_PATH)).astype(bool)
    cal = json.loads(CAL_PATH.read_text(encoding="utf-8"))
    K = np.array(cal["K"], dtype=np.float64)
    R = np.array(cal["R"], dtype=np.float64)
    t = np.array(cal["t"], dtype=np.float64)
    rvec, _ = cv2.Rodrigues(R)

    xs = npz["xs"].astype(np.float64)
    ys = npz["ys"].astype(np.float64)
    vis_z0 = npz["vis_z0"].astype(bool)
    allowed = master_mask & vis_z0
    GX, GY = np.meshgrid(xs, ys)
    dx = abs(float(xs[1] - xs[0]))
    dy = abs(float(ys[1] - ys[0]))
    cell_area = dx * dy

    weeks = ["M09", "M10", "M11"]
    raw_masks = {w: npz[f"sam2_hybrid_{w}"].astype(bool) for w in weeks}

    candidates: Dict[str, Dict[str, np.ndarray]] = {"A": {}, "B": {}, "C": {}}
    cand_labels = {
        "A": "A: Raw Healed SAM 2.1",
        "B": "B: Architectural Cleaned",
        "C": "C: Locked South Transfer-Wall (M10-M11)",
    }

    for w in weeks:
        candidates["A"][w] = build_candidate_a(raw_masks[w], allowed)
        candidates["B"][w] = build_candidate_b(raw_masks[w], allowed, cell_area)
        candidates["C"][w] = build_candidate_c(w, raw_masks["M09"], allowed, GY, cell_area)

    # Assertions + JSON/NPZ export
    meta_out: Dict[str, dict] = {}
    npz_out: Dict[str, np.ndarray] = {"xs": xs, "ys": ys, "master_mask": allowed}

    for cid in ("A", "B", "C"):
        meta_out[cid] = {"label": cand_labels[cid], "weeks": {}}
        for w in weeks:
            m = candidates[cid][w]
            assert np.all(m <= allowed), f"{cid}/{w} leaked outside master_mask & vis_z0"
            n_cc, _, _, _ = cv2.connectedComponentsWithStats(m.astype(np.uint8) * 255, connectivity=4)
            assert n_cc == 2, f"{cid}/{w} expected 1 component, got {n_cc - 1}"
            poly_xy = _mask_to_world_poly(m, xs, ys, eps_m=0.80)
            area_m2 = round(float(m.sum()) * cell_area, 1)
            meta_out[cid]["weeks"][w] = {
                "area_m2": area_m2,
                "active_verts": int(m.sum()),
                "poly_verts": len(poly_xy),
                "x_range_m": [round(float(GX[m].min()), 1), round(float(GX[m].max()), 1)],
                "y_range_m": [round(float(GY[m].min()), 1), round(float(GY[m].max()), 1)],
                "pit_rim_world_xy_m": poly_xy,
            }
            npz_out[f"{cid}_{w}"] = m
            print(
                f"[{cid}] {w}: area={area_m2:6.1f} m2 | verts={int(m.sum()):4d} | poly={len(poly_xy):2d} vtx | "
                f"X=[{GX[m].min():+5.1f},{GX[m].max():+5.1f}] Y=[{GY[m].min():+5.1f},{GY[m].max():+5.1f}]"
            )

    (AI_DIR / "zone4_m09_m11_bbox_candidates.json").write_text(json.dumps(meta_out, indent=2), encoding="utf-8")
    np.savez_compressed(str(AI_DIR / "zone4_m09_m11_bbox_candidates.npz"), **npz_out)

    # 1. Build 3x3 CCTV Overlay Comparison Sheet
    clean_imgs = {w: cv2.imread(str(CLEAN_DIR / f"{w}_clean.png")) for w in weeks}
    cctv_rows = []
    for cid in ("A", "B", "C"):
        row_panels = []
        for w in weeks:
            img = clean_imgs[w].copy()
            info = meta_out[cid]["weeks"][w]
            poly_xy = info["pit_rim_world_xy_m"]
            pts_z0 = np.array([[p[0], p[1], 0.0] for p in poly_xy], dtype=np.float64)
            pts_zf = np.array([[p[0], p[1], -4.5] for p in poly_xy], dtype=np.float64)
            uv0, _ = cv2.projectPoints(pts_z0, rvec, t.reshape(3, 1), K, np.zeros((4, 1)))
            uvf, _ = cv2.projectPoints(pts_zf, rvec, t.reshape(3, 1), K, np.zeros((4, 1)))
            uv0 = np.round(uv0.reshape(-1, 2)).astype(np.int32)
            uvf = np.round(uvf.reshape(-1, 2)).astype(np.int32)

            ov = img.copy()
            cv2.fillPoly(ov, [uv0], (0, 215, 255))
            out = cv2.addWeighted(ov, 0.28, img, 0.72, 0)
            cv2.polylines(out, [uv0], True, (0, 235, 255), 4, cv2.LINE_AA)
            _draw_dashed_poly(out, uvf, (255, 230, 60), thickness=3, dash=14)

            cv2.rectangle(out, (0, 0), (1920, 88), (16, 18, 24), -1)
            cv2.putText(
                out,
                f"{cand_labels[cid]}  |  {w}  |  {info['area_m2']:.0f} m2 ({info['poly_verts']} vtx)  |  Y:[{info['y_range_m'][0]:.1f}..{info['y_range_m'][1]:.1f}m]",
                (24, 58),
                cv2.FONT_HERSHEY_SIMPLEX,
                1.05,
                (240, 245, 250),
                2,
                cv2.LINE_AA,
            )
            row_panels.append(cv2.resize(out, (640, 360)))
        cctv_rows.append(np.hstack(row_panels))

    cctv_grid = np.vstack(cctv_rows)
    cctv_path = AI_DIR / "zone4_m09_m11_bbox_candidates.png"
    cv2.imwrite(str(cctv_path), cctv_grid)

    # 2. Build 3x3 Metric Top-Down Comparison Sheet
    scale = 4
    ny, nx = allowed.shape
    W_p, H_p = nx * scale, ny * scale
    td_rows = []
    for cid in ("A", "B", "C"):
        row_panels = []
        for w in weeks:
            card = np.full((H_p + 54, W_p, 3), 24, dtype=np.uint8)
            bg = np.full((H_p, W_p, 3), 38, dtype=np.uint8)
            m_up = cv2.resize(allowed.astype(np.uint8) * 255, (W_p, H_p), interpolation=cv2.INTER_NEAREST) > 127
            c_up = cv2.resize(candidates[cid][w].astype(np.uint8) * 255, (W_p, H_p), interpolation=cv2.INTER_NEAREST) > 127
            bg[m_up] = (78, 82, 90)      # Excluded North concrete deck (muted grey)
            bg[c_up] = (55, 175, 225)    # Active South open groundwork pit (warm gold-amber)
            cnts, _ = cv2.findContours(c_up.astype(np.uint8) * 255, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
            cv2.drawContours(bg, cnts, -1, (0, 235, 255), 2)
            card[54:, :] = bg
            info = meta_out[cid]["weeks"][w]
            cv2.putText(card, f"{cid} | {w} ({info['area_m2']:.0f} m2)", (10, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.56, (240, 245, 250), 1, cv2.LINE_AA)
            cv2.putText(card, f"Y: [{info['y_range_m'][0]:.1f}..{info['y_range_m'][1]:.1f}m] | {info['poly_verts']} vtx", (10, 45), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (180, 200, 220), 1, cv2.LINE_AA)
            row_panels.append(card)
        td_rows.append(np.hstack(row_panels))

    td_grid = np.vstack(td_rows)
    td_path = AI_DIR / "zone4_m09_m11_bbox_topdown.png"
    cv2.imwrite(str(td_path), td_grid)

    print(f"\n[DONE] Saved CCTV sheet    -> {cctv_path}")
    print(f"[DONE] Saved Top-Down sheet -> {td_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
