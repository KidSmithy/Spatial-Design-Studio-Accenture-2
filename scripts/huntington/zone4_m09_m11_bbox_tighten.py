"""
Zone 4 (Huntington) M09-M11 Tightened Bounding Box Review (T1 / T2 / T3)
------------------------------------------------------------------------
Takes approved Candidate C (M09, M10, M11) and generates 3 progressively tighter
inward-inset ground-pit footprints (pulling inside the North concrete transfer
wall, West/East retaining walls, and trimming M09's NW extension) for visual
approval before rebuilding M09-M11 GLBs.

Outputs (strictly inside blender_soilworks/huntington/ai_boundary/):
  - zone4_m09_m11_bbox_tight_candidates.png
  - zone4_m09_m11_bbox_tight_candidates.npz
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Tuple

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[2]
AI_DIR = PROJECT_ROOT / "blender_soilworks" / "huntington" / "ai_boundary"
CAND_NPZ = AI_DIR / "zone4_m09_m11_bbox_candidates.npz"
CAL_PATH = PROJECT_ROOT / "blender_soilworks" / "huntington_v2_optical" / "calibrated_camera.json"
CLEAN_DIR = PROJECT_ROOT / "blender_soilworks" / "huntington_v2_optical" / "clean_plates"


def _largest_cc4(mask: np.ndarray) -> np.ndarray:
    u8 = mask.astype(np.uint8) * 255
    n_lbl, labels, stats, _ = cv2.connectedComponentsWithStats(u8, connectivity=4)
    if n_lbl <= 1:
        return mask.copy()
    best = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    return labels == best


def _mask_to_world_poly(mask: np.ndarray, xs: np.ndarray, ys: np.ndarray, eps_m: float = 0.80) -> List[List[float]]:
    u8 = mask.astype(np.uint8) * 255
    cnts, _ = cv2.findContours(u8, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not cnts:
        return []
    cnt = max(cnts, key=cv2.contourArea).reshape(-1, 2)
    dx = abs(float(xs[1] - xs[0]))
    approx = cv2.approxPolyDP(cnt.astype(np.float32), max(1.0, eps_m / dx), closed=True).reshape(-1, 2)
    pts: List[List[float]] = []
    for cx_i, cy_i in approx:
        ix = int(np.clip(round(cx_i), 0, len(xs) - 1))
        iy = int(np.clip(round(cy_i), 0, len(ys) - 1))
        pts.append([round(float(xs[ix]), 3), round(float(ys[iy]), 3)])
    return pts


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


def tighten_mask(
    base_mask: np.ndarray,
    GX: np.ndarray,
    GY: np.ndarray,
    inset_m: float,
    north_cap_y: float,
    dx: float,
) -> np.ndarray:
    m = base_mask & (GY <= north_cap_y)
    # Uniformly erode inward on ALL 4 sides (North, South, East, West)
    cells = max(1, int(round(inset_m / dx)))
    k = 2 * cells + 1
    eroded = cv2.erode(m.astype(np.uint8) * 255, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))) > 127
    return _largest_cc4(eroded & m)


def main() -> int:
    cnpz = np.load(str(CAND_NPZ))
    xs = cnpz["xs"].astype(np.float64)
    ys = cnpz["ys"].astype(np.float64)
    GX, GY = np.meshgrid(xs, ys)
    dx = abs(float(xs[1] - xs[0]))
    dy = abs(float(ys[1] - ys[0]))
    cell_area = dx * dy

    cal = json.loads(CAL_PATH.read_text(encoding="utf-8"))
    K = np.array(cal["K"], dtype=np.float64)
    R = np.array(cal["R"], dtype=np.float64)
    t = np.array(cal["t"], dtype=np.float64)
    rvec, _ = cv2.Rodrigues(R)

    weeks = ["M09", "M10", "M11"]
    levels = [
        ("T3", "T3: 4.5m all-sides inset", 4.5, {"M09": -1.0, "M10": -5.0, "M11": -5.0}),
        ("T4", "T4: 6.5m all-sides inset", 6.5, {"M09": -3.0, "M10": -6.5, "M11": -6.5}),
        ("T5", "T5: 8.5m all-sides inset", 8.5, {"M09": -5.0, "M10": -8.0, "M11": -8.0}),
    ]

    clean_imgs = {w: cv2.imread(str(CLEAN_DIR / f"{w}_clean.png")) for w in weeks}
    npz_out: Dict[str, np.ndarray] = {"xs": xs, "ys": ys}
    rows = []

    for tid, label, inset_m, caps in levels:
        panels = []
        for w in weeks:
            base = cnpz[f"C_{w}"].astype(bool)
            m = tighten_mask(base, GX, GY, inset_m=inset_m, north_cap_y=caps[w], dx=dx)
            npz_out[f"{tid}_{w}"] = m
            area = round(float(m.sum()) * cell_area, 1)
            poly_xy = _mask_to_world_poly(m, xs, ys, eps_m=0.80)
            print(
                f"[{tid}] {w}: area={area:5.1f} m2 | verts={int(m.sum()):4d} | poly={len(poly_xy):2d} vtx | "
                f"X=[{GX[m].min():+5.1f},{GX[m].max():+5.1f}] Y=[{GY[m].min():+5.1f},{GY[m].max():+5.1f}]"
            )

            img = clean_imgs[w].copy()
            pts_zf = np.array([[p[0], p[1], -4.5] for p in poly_xy], dtype=np.float64)
            uvf, _ = cv2.projectPoints(pts_zf, rvec, t.reshape(3, 1), K, np.zeros((4, 1)))
            uvf = np.round(uvf.reshape(-1, 2)).astype(np.int32)

            ov = img.copy()
            cv2.fillPoly(ov, [uvf], (0, 215, 255))
            out = cv2.addWeighted(ov, 0.34, img, 0.66, 0)
            cv2.polylines(out, [uvf], True, (0, 240, 255), 4, cv2.LINE_AA)

            cv2.rectangle(out, (0, 0), (1920, 88), (16, 18, 24), -1)
            cv2.putText(
                out,
                f"{label} | {w} | {area:.0f} m2 | X:[{GX[m].min():.0f}..{GX[m].max():.0f}] Y:[{GY[m].min():.0f}..{GY[m].max():.1f}]",
                (24, 58),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.98,
                (240, 245, 250),
                2,
                cv2.LINE_AA,
            )
            panels.append(cv2.resize(out, (640, 360)))
        rows.append(np.hstack(panels))

    grid = np.vstack(rows)
    out_png = AI_DIR / "zone4_m09_m11_bbox_tight_candidates.png"
    cv2.imwrite(str(out_png), grid)
    np.savez_compressed(str(AI_DIR / "zone4_m09_m11_bbox_tight_candidates.npz"), **npz_out)
    print(f"[DONE] Saved -> {out_png}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
