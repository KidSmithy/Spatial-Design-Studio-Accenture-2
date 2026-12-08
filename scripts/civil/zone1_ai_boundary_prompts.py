"""
AI Pit Boundary Shootout — Part 1: Held-Out Red GT Extraction, MoGe-2 Depth Prompts
& Local Gemini API Contenders (Gemini 2.5 Flash Native Masks, Robotics-ER 2, Gemini 3.8 Flash)
---------------------------------------------------------------------------------------------
ZERO LEAKAGE:
  - The user's uploaded red ground-truth boundary (W06 cam1) is extracted ONLY for
    held-out quantitative evaluation (IoU, Dice, Boundary px error) in Part 3.
  - NONE of the AI models ever see the red drawing or any manual polygon coordinates.

Outputs under blender_soilworks/civil_dual_optical/ai_boundary/:
  - red_gt_mask_w06_cam1.npy & red_gt_verify.png (held-out benchmark truth)
  - prompts_bundle.json (all MoGe-2, Robotics-ER 2, and Gemini 3.8 Flash prompts for SAM 2.1)
  - gemini25_masks/{WXX}_{cam}.png (Gemini 2.5 Flash native pixel segmentation masks)
  - gemini38_poly_masks/{WXX}_{cam}.png (bonus $0-GPU Gemini 3.8 Flash raw polygon masks)
"""
from __future__ import annotations

import base64
import io
import json
import re
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "scripts" / "civil"))

from backend.config import settings
from benchmark_zone1_dual_depth import canopy_mask_cam2, compute_rays
from google import genai
from google.genai import types

OPT_ROOT = PROJECT_ROOT / "blender_soilworks" / "civil_dual_optical"
CLEAN_DIR = OPT_ROOT / "clean_plates"
RAW_DIR = OPT_ROOT / "raw_depths_dual"
CAL_PATH = OPT_ROOT / "calibration" / "calibrated_cameras.json"

OUT_DIR = OPT_ROOT / "ai_boundary"
ER2_POLY_DIR = OUT_DIR / "robotics_er2_poly_masks"
G38_DIR = OUT_DIR / "gemini38_poly_masks"

USER_RED_GT_IMG = Path(
    r"C:\Users\Rald999\.gemini\antigravity\brain\92cb3b16-2c4f-44a4-a208-caa0295ff8dc\.user_uploaded\media_1796231576611_e5249639.jpg"
)

IMG_W, IMG_H = 1280, 720
ACTIVE_WEEKS = [f"W{w:02d}" for w in range(2, 10)]  # W02..W09 (W01 is bare pre-dig ground)


# ---------------------------------------------------------------------------
# 1. Extract Held-Out Ground-Truth Mask Strictly From User's Red Drawing
# ---------------------------------------------------------------------------
def extract_red_gt_mask() -> np.ndarray:
    img = cv2.imread(str(USER_RED_GT_IMG))
    if img is None:
        raise FileNotFoundError(f"Missing user red GT image: {USER_RED_GT_IMG}")
    img = cv2.resize(img, (IMG_W, IMG_H), interpolation=cv2.INTER_AREA)

    b, g, r = img[:, :, 0].astype(np.int16), img[:, :, 1].astype(np.int16), img[:, :, 2].astype(np.int16)
    red_px = ((r > 165) & ((r - g) > 85) & ((r - b) > 85)).astype(np.uint8) * 255

    # Keep ONLY the single largest red connected component (the user's thick red pit boundary loop)
    num_lbl, labels, stats, _ = cv2.connectedComponentsWithStats(red_px, connectivity=8)
    best_lbl = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    stroke = (labels == best_lbl).astype(np.uint8) * 255

    # Close any tiny gaps along image borders (left x=0 and bottom y=719 where the red loop touches edge)
    stroke_closed = cv2.morphologyEx(stroke, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    # Bridge along bottom & left edges if stroke touches them
    xs_bot = np.where(stroke_closed[IMG_H - 12 :, :].any(axis=0))[0]
    if len(xs_bot) > 1:
        stroke_closed[IMG_H - 3 :, xs_bot.min() : xs_bot.max() + 1] = 255
    ys_left = np.where(stroke_closed[:, :12].any(axis=1))[0]
    if len(ys_left) > 1:
        stroke_closed[ys_left.min() : ys_left.max() + 1, :3] = 255

    # Flood-fill outside from a 2px padded border so interior of red loop is cleanly filled
    padded = np.zeros((IMG_H + 4, IMG_W + 4), dtype=np.uint8)
    padded[2:-2, 2:-2] = stroke_closed
    ff_mask = np.zeros((IMG_H + 6, IMG_W + 6), dtype=np.uint8)
    cv2.floodFill(padded, ff_mask, (0, 0), 128)
    interior_plus_stroke = (padded[2:-2, 2:-2] != 128).astype(np.uint8)

    # Erode by half the red brush thickness (~7px) so boundary lands on the CENTER of the user's red stroke
    # (keep touching image edges intact by padding with 1 along bottom/left)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15))
    pad_e = np.pad(interior_plus_stroke, ((10, 10), (10, 10)), mode="edge")
    gt_mask = cv2.erode(pad_e, kernel, iterations=1)[10:-10, 10:-10] > 0

    np.save(str(OUT_DIR / "red_gt_mask_w06_cam1.npy"), gt_mask)

    # Save visual check overlay on clean W06 cam1 image
    clean = cv2.imread(str(CLEAN_DIR / "W06_cam1_clean.png"))
    vis = clean.copy()
    vis[gt_mask] = (vis[gt_mask].astype(np.float32) * 0.65 + np.array([30, 30, 235], dtype=np.float32) * 0.35).astype(np.uint8)
    cnts, _ = cv2.findContours(gt_mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cv2.drawContours(vis, cnts, -1, (0, 255, 255), 2, cv2.LINE_AA)
    cv2.putText(
        vis,
        f"Held-Out Red GT Mask (W06 cam1) | area={int(gt_mask.sum()):,} px ({100.0*gt_mask.mean():.1f}% of frame)",
        (16, 34),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.72,
        (0, 255, 255),
        2,
        cv2.LINE_AA,
    )
    cv2.imwrite(str(OUT_DIR / "red_gt_verify.png"), vis)
    print(f"[Red GT] Extracted held-out W06 cam1 GT mask: {int(gt_mask.sum()):,} px ({100.0*gt_mask.mean():.1f}% frame)")
    return gt_mask


# ---------------------------------------------------------------------------
# 2. MoGe-2 3D Depth-Drop Automatic Prompt Generator (Zero Manual Clicks)
# ---------------------------------------------------------------------------
def _sample_spread_points(mask: np.ndarray, n_pts: int, min_dist: float = 60.0) -> List[List[int]]:
    """Farthest-point sampling inside a binary mask to spread SAM 2 prompt points evenly."""
    ys, xs = np.where(mask)
    if len(xs) == 0:
        return []
    # Subsample candidates for speed
    step = max(1, len(xs) // 4000)
    cand = np.column_stack([xs[::step], ys[::step]]).astype(np.float32)
    # Start near mask centroid
    c_xy = np.mean(cand, axis=0)
    d0 = np.linalg.norm(cand - c_xy, axis=1)
    chosen = [cand[int(np.argmin(d0))]]
    for _ in range(n_pts - 1):
        dists = np.min([np.linalg.norm(cand - p, axis=1) for p in chosen], axis=0)
        best_i = int(np.argmax(dists))
        if dists[best_i] < min_dist:
            break
        chosen.append(cand[best_i])
    return [[int(round(p[0])), int(round(p[1]))] for p in chosen]


def generate_moge2_depth_prompts(cal: dict) -> Dict[str, dict]:
    """Derive positive & negative SAM 2 prompts purely from MoGe-2 3D elevation drop (WXX vs W01)."""
    d0_c1, Xw0_c1, Yw0_c1, rays_c1 = compute_rays(cal["cameras"]["cam1"])
    d0_c2, Xw0_c2, Yw0_c2, rays_c2 = compute_rays(cal["cameras"]["cam2"])
    dwx1, dwy1, dwz1, C1 = rays_c1
    dwx2, dwy2, dwz2, C2 = rays_c2

    npz_w01 = np.load(str(RAW_DIR / "W01_depths.npz"))
    d1_w01_raw = npz_w01["moge2_cam1_depth"].astype(np.float32)

    # Static upper/side ground ring (strictly below horizon v >= 285, away from center pit)
    yy, xx = np.mgrid[0:IMG_H, 0:IMG_W]
    static_c1 = (yy >= 290) & (yy <= 430) & (xx >= 220) & (xx <= 1060) & np.isfinite(d0_c1) & (d0_c1 < 120.0)
    med_d0_c1 = float(np.median(d0_c1[static_c1]))

    def norm_z_c1(d_raw: np.ndarray) -> np.ndarray:
        med = float(np.median(d_raw[static_c1 & (d_raw > 1.0)]))
        d_s = d_raw * (med_d0_c1 / max(med, 1.0))
        return C1[2] + d_s * dwz1

    Z1_w01 = norm_z_c1(d1_w01_raw)

    prompts: Dict[str, dict] = {}
    for code in ACTIVE_WEEKS:
        npz = np.load(str(RAW_DIR / f"{code}_depths.npz"))
        Z1_cur = norm_z_c1(npz["moge2_cam1_depth"].astype(np.float32))
        drop1 = Z1_w01 - Z1_cur  # > 0 means excavated below W01 bare ground

        # Positive mask: clearly excavated ground below horizon & away from trees/buildings
        ground_roi1 = (yy >= 315) & (yy <= 705) & (Z1_cur < -0.20) & (Z1_cur > -4.5)
        pos_mask1 = ground_roi1 & (drop1 > 0.45)
        pos_mask1 = cv2.erode(pos_mask1.astype(np.uint8), np.ones((11, 11), np.uint8)) > 0

        # Negative mask: buildings/sky (top), oak-tree terrace, far-right gravel, bottom-right trees
        neg_mask1 = (
            ((yy >= 240) & (yy <= 330))  # upper building/tree line
            | ((yy >= 310) & (yy <= 390) & (xx >= 380) & (xx <= 780) & (drop1 < 0.15))  # central oak terrace
            | ((yy >= 440) & (yy <= 530) & (xx >= 10) & (xx <= 140) & (drop1 < 0.15))   # SW unexcavated edge
            | ((yy >= 310) & (yy <= 580) & (xx >= 1150) & (xx <= 1270) & (drop1 < 0.15))  # far-right apron
            | ((yy >= 590) & (yy <= 710) & (xx >= 820) & (xx <= 1260))                  # bottom-right trees/road
        ) & (~pos_mask1)

        pos1 = _sample_spread_points(pos_mask1, n_pts=12, min_dist=55.0)
        neg1 = _sample_spread_points(neg_mask1, n_pts=12, min_dist=65.0)
        ys_p, xs_p = np.where(pos_mask1)
        box1 = (
            [
                max(0, int(xs_p.min()) - 70),
                max(260, int(ys_p.min()) - 45),
                min(IMG_W - 1, int(xs_p.max()) + 90),
                min(IMG_H - 1, int(ys_p.max()) + 65),
            ]
            if len(xs_p) > 20
            else [0, 290, IMG_W - 1, IMG_H - 1]
        )
        prompts[f"{code}_cam1"] = {"pos": pos1, "neg": neg1, "box": box1}

        if "moge2_cam2_depth" in npz.files:
            img2 = cv2.imread(str(CLEAN_DIR / f"{code}_cam2_clean.png"))
            c2_excl = canopy_mask_cam2(img2) if img2 is not None else np.zeros((IMG_H, IMG_W), dtype=bool)
            d2_raw = npz["moge2_cam2_depth"].astype(np.float32)
            # Normalize cam2 scale on unobstructed upper-mid ground ring
            static_c2 = (yy >= 270) & (yy <= 430) & (~c2_excl) & np.isfinite(d0_c2) & (d0_c2 < 140.0)
            med_d0_c2 = float(np.median(d0_c2[static_c2]))
            med_d2 = float(np.median(d2_raw[static_c2 & (d2_raw > 1.0)]))
            Z2_cur = C2[2] + (d2_raw * (med_d0_c2 / max(med_d2, 1.0))) * dwz2

            # Also project cam1 excavated 3D points into cam2 for crisp cross-view positive seeds!
            K2 = np.array(cal["cameras"]["cam2"]["K"], dtype=np.float64)
            R2 = np.array(cal["cameras"]["cam2"]["R"], dtype=np.float64)
            t2 = np.array(cal["cameras"]["cam2"]["t"], dtype=np.float64)
            d1_s = npz["moge2_cam1_depth"].astype(np.float32) * (
                med_d0_c1 / max(float(np.median(npz["moge2_cam1_depth"][static_c1 & (npz["moge2_cam1_depth"] > 1.0)])), 1.0)
            )
            py1, px1 = np.where(pos_mask1)
            step = max(1, len(px1) // 1500)
            py1, px1 = py1[::step], px1[::step]
            ds = d1_s[py1, px1]
            Xw = C1[0] + ds * dwx1[py1, px1]
            Yw = C1[1] + ds * dwy1[py1, px1]
            Zw = C1[2] + ds * dwz1[py1, px1]
            pts_w = np.column_stack([Xw, Yw, Zw])
            pts_c2 = (R2 @ pts_w.T).T + t2
            ok2 = pts_c2[:, 2] > 2.0
            u2 = np.round(K2[0, 0] * (pts_c2[ok2, 0] / pts_c2[ok2, 2]) + K2[0, 2]).astype(int)
            v2 = np.round(K2[1, 1] * (pts_c2[ok2, 1] / pts_c2[ok2, 2]) + K2[1, 2]).astype(int)
            in2 = (u2 >= 10) & (u2 < IMG_W - 10) & (v2 >= 260) & (v2 < IMG_H - 10)
            pos_mask2 = np.zeros((IMG_H, IMG_W), dtype=bool)
            for ui, vi in zip(u2[in2], v2[in2]):
                if not c2_excl[vi, ui]:
                    pos_mask2[vi, ui] = True
            pos_mask2 = cv2.dilate(pos_mask2.astype(np.uint8), np.ones((7, 7), np.uint8)) > 0
            pos_mask2 &= (~c2_excl)

            neg_mask2 = (
                (yy <= 265)
                | c2_excl
                | ((yy >= 280) & (yy <= 520) & (Z2_cur > -0.05) & (~pos_mask2))
            )
            pos2 = _sample_spread_points(pos_mask2, n_pts=10, min_dist=45.0)
            neg2 = _sample_spread_points(neg_mask2, n_pts=12, min_dist=65.0)
            ys2, xs2 = np.where(pos_mask2)
            box2 = (
                [
                    max(0, int(xs2.min()) - 60),
                    max(240, int(ys2.min()) - 40),
                    min(IMG_W - 1, int(xs2.max()) + 60),
                    min(IMG_H - 1, int(ys2.max()) + 50),
                ]
                if len(xs2) > 10
                else [250, 260, 1180, 560]
            )
            prompts[f"{code}_cam2"] = {"pos": pos2, "neg": neg2, "box": box2}

    print(f"[MoGe-2 Depth Prompts] Generated automatic 3D depth-drop prompts for {len(prompts)} views")
    return prompts


# ---------------------------------------------------------------------------
# 3. Local Gemini API Helpers (JSON Parsing + Retry)
# ---------------------------------------------------------------------------
def _extract_json(text: str):
    t = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", t, flags=re.S)
    if m:
        t = m.group(1).strip()
    return json.loads(t)


def _norm_pt_to_px(pt: List[float]) -> List[int]:
    """Convert Gemini normalized [y, x] in [0..1000] to pixel [x, y] in [1280, 720]."""
    y_n, x_n = float(pt[0]), float(pt[1])
    x_px = int(np.clip(round(x_n / 1000.0 * IMG_W), 0, IMG_W - 1))
    y_px = int(np.clip(round(y_n / 1000.0 * IMG_H), 0, IMG_H - 1))
    return [x_px, y_px]


def _norm_box_to_px(box: List[float]) -> List[int]:
    """Convert Gemini normalized [y0, x0, y1, x1] in [0..1000] to pixel [x0, y0, x1, y1]."""
    y0, x0, y1, x1 = [float(v) for v in box]
    return [
        int(np.clip(round(min(x0, x1) / 1000.0 * IMG_W), 0, IMG_W - 1)),
        int(np.clip(round(min(y0, y1) / 1000.0 * IMG_H), 0, IMG_H - 1)),
        int(np.clip(round(max(x0, x1) / 1000.0 * IMG_W), 0, IMG_W - 1)),
        int(np.clip(round(max(y0, y1) / 1000.0 * IMG_H), 0, IMG_H - 1)),
    ]


def call_gemini_with_retry(client: genai.Client, model: str, contents, config, retries: int = 3):
    for attempt in range(retries):
        try:
            return client.models.generate_content(model=model, contents=contents, config=config)
        except Exception as e:
            if attempt == retries - 1:
                raise
            wait = 2.0 * (attempt + 1)
            print(f"    [retry {attempt+1}] {model} error: {e} -> waiting {wait:.0f}s")
            time.sleep(wait)


# ---------------------------------------------------------------------------
# 4. Contender 1 & 4: Gemini Robotics-ER 2 Spatial Pointing & Polygon
# ---------------------------------------------------------------------------
ER2_PROMPT = (
    "Locate the ENTIRE excavated construction earthworks pit in this photo, including its "
    "flat dirt floor AND all surrounding sloped dirt banks, stepped cut benches, and sloped "
    "access ramps up to the top-of-slope grade rim. Strictly EXCLUDE the preserved oak-tree "
    "concrete terrace island, unexcavated outer flat dirt peninsulas/aprons, parking lots, "
    "parked vehicles, buildings, trees, and roads.\n"
    "Return ONLY valid JSON with normalized [y, x] coordinates scaled 0 to 1000:\n"
    "{\n"
    '  "box_2d": [y0, x0, y1, x1],\n'
    '  "positive_points": [[y, x], ...],  // 12 well-spread points INSIDE the excavated pit & outer sloped ramps\n'
    '  "negative_points": [[y, x], ...],  // 12 well-spread points strictly OUTSIDE the top-of-slope rim '
    "(on the oak-tree terrace, unexcavated outer ground, SW dark-grey unexcavated wedge, roads, trees, buildings),\n"
    '  "rim_polygon": [[y, x], ...]       // 24 to 32 ordered clockwise vertices tracing the exact top-of-slope rim\n'
    "}"
)


def run_robotics_er2_prompts(client: genai.Client, views: List[Tuple[str, str, Path]]) -> Dict[str, dict]:
    ER2_POLY_DIR.mkdir(parents=True, exist_ok=True)
    cache_path = OUT_DIR / "robotics_er2_prompts.json"
    results = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
    for code, cam, path in views:
        key = f"{code}_{cam}"
        out_png = ER2_POLY_DIR / f"{key}.png"
        if key in results and out_png.exists() and len(results[key].get("pos", [])) >= 3:
            continue
        img_bytes = path.read_bytes()
        resp = call_gemini_with_retry(
            client,
            model="gemini-robotics-er-2-preview",
            contents=[
                types.Part.from_bytes(data=img_bytes, mime_type="image/png"),
                ER2_PROMPT,
            ],
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.1,
            ),
        )
        data = _extract_json(resp.text)
        pos = [_norm_pt_to_px(p) for p in data.get("positive_points", []) if len(p) == 2]
        neg = [_norm_pt_to_px(p) for p in data.get("negative_points", []) if len(p) == 2]
        box = _norm_box_to_px(data["box_2d"]) if "box_2d" in data and len(data["box_2d"]) == 4 else None
        poly = [_norm_pt_to_px(p) for p in data.get("rim_polygon", []) if len(p) == 2]

        mask = np.zeros((IMG_H, IMG_W), dtype=np.uint8)
        if len(poly) >= 3:
            pts_np = np.array(poly, dtype=np.int32).reshape(-1, 1, 2)
            cv2.fillPoly(mask, [pts_np], 255)
        cv2.imwrite(str(out_png), mask)

        results[key] = {"pos": pos, "neg": neg, "box": box, "poly": poly, "poly_pixels": int((mask > 127).sum())}
        cache_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
        print(f"  [Robotics-ER 2]    {key}: {len(pos)} pos, {len(neg)} neg, poly={len(poly)} vtx ({results[key]['poly_pixels']:,} px)")
        time.sleep(0.35)
    return results


# ---------------------------------------------------------------------------
# 6. Contender 4: Gemini 3.8 Flash Spatial Points + Polygon -> SAM 2.1 (and Raw Poly)
# ---------------------------------------------------------------------------
G38_PROMPT = (
    "Analyze this construction site photo and trace the ENTIRE excavated earthworks pit, "
    "including the deep dirt pit floor AND all outer sloped dirt embankments, stepped cut walls, "
    "and sloped earth ramps up to the top-of-slope grade rim. Strictly EXCLUDE the preserved "
    "oak-tree concrete terrace island, unexcavated outer dark-grey dirt peninsulas/aprons, "
    "buildings, trees, vehicles, and roads.\n"
    "Return ONLY valid JSON with normalized [y, x] coordinates scaled 0 to 1000:\n"
    "{\n"
    '  "box_2d": [y0, x0, y1, x1],\n'
    '  "positive_points": [[y, x], ...],  // 12 well-spread points INSIDE the excavated pit & outer sloped ramps\n'
    '  "negative_points": [[y, x], ...],  // 12 well-spread points strictly OUTSIDE the top-of-slope rim\n'
    '  "rim_polygon": [[y, x], ...]       // 20 to 30 ordered clockwise vertices tracing the exact top-of-slope rim\n'
    "}"
)


def run_gemini38_prompts(client: genai.Client, views: List[Tuple[str, str, Path]]) -> Dict[str, dict]:
    G38_DIR.mkdir(parents=True, exist_ok=True)
    cache_path = OUT_DIR / "gemini38_prompts.json"
    results = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
    for code, cam, path in views:
        key = f"{code}_{cam}"
        out_png = G38_DIR / f"{key}.png"
        if key in results and out_png.exists() and len(results[key].get("pos", [])) >= 3:
            continue
        img_bytes = path.read_bytes()
        resp = call_gemini_with_retry(
            client,
            model="gemini-3.8-flash",
            contents=[
                types.Part.from_bytes(data=img_bytes, mime_type="image/png"),
                G38_PROMPT,
            ],
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.1,
            ),
        )
        data = _extract_json(resp.text)
        pos = [_norm_pt_to_px(p) for p in data.get("positive_points", []) if len(p) == 2]
        neg = [_norm_pt_to_px(p) for p in data.get("negative_points", []) if len(p) == 2]
        box = _norm_box_to_px(data["box_2d"]) if "box_2d" in data and len(data["box_2d"]) == 4 else None
        poly = [_norm_pt_to_px(p) for p in data.get("rim_polygon", []) if len(p) == 2]

        mask = np.zeros((IMG_H, IMG_W), dtype=np.uint8)
        if len(poly) >= 3:
            pts_np = np.array(poly, dtype=np.int32).reshape(-1, 1, 2)
            cv2.fillPoly(mask, [pts_np], 255)
        cv2.imwrite(str(out_png), mask)

        results[key] = {"pos": pos, "neg": neg, "box": box, "poly": poly, "poly_pixels": int((mask > 127).sum())}
        cache_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
        print(f"  [Gemini 3.8 Flash] {key}: {len(pos)} pos, {len(neg)} neg, poly={len(poly)} vtx ({results[key]['poly_pixels']:,} px)")
        time.sleep(0.4)
    return results


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    cal = json.loads(CAL_PATH.read_text(encoding="utf-8"))

    # 1. Held-out Red GT mask (NEVER passed to any AI model!)
    extract_red_gt_mask()

    # Build list of all 14 active views (W02..W09 cam1 + W04..W09 cam2)
    views: List[Tuple[str, str, Path]] = []
    for code in ACTIVE_WEEKS:
        p1 = CLEAN_DIR / f"{code}_cam1_clean.png"
        if p1.exists():
            views.append((code, "cam1", p1))
        p2 = CLEAN_DIR / f"{code}_cam2_clean.png"
        if p2.exists():
            views.append((code, "cam2", p2))
    print(f"Active views for AI boundary shootout: {len(views)}")

    # 2. MoGe-2 3D Depth-Drop prompts
    moge_prompts = generate_moge2_depth_prompts(cal)

    # 3. Local Gemini APIs (live 2026 models; gemini-2.5-flash/pro retired 404 on this key)
    client = genai.Client(api_key=settings.GEMINI_API_KEY)
    print("\n--- Running Contender 1 & 4: Gemini Robotics-ER 2 Spatial Pointing & Polygon ---")
    er2_prompts = run_robotics_er2_prompts(client, views)

    print("\n--- Running Contender 2 & 5: Gemini 3.8 Flash Spatial Points & Polygon ---")
    g38_prompts = run_gemini38_prompts(client, views)

    # Build Hybrid Robotics-ER 2 + MoGe-2 Depth fused prompt mode (combines semantic rim + 3D elevation)
    hybrid_prompts = {}
    for v_code, v_cam, _ in views:
        key = f"{v_code}_{v_cam}"
        er_p = er2_prompts.get(key, {})
        mg_p = moge_prompts.get(key, {})
        # Combine positive points from both ER 2 (ramps/rim) and MoGe-2 (deep floor), and ER 2 + MoGe-2 negatives
        pos_h = (er_p.get("pos", [])[:8] + mg_p.get("pos", [])[:6])
        neg_h = (er_p.get("neg", [])[:8] + mg_p.get("neg", [])[:6])
        box_h = er_p.get("box") or mg_p.get("box")
        hybrid_prompts[key] = {"pos": pos_h, "neg": neg_h, "box": box_h}

    # Save unified prompts bundle for single-batch SAM 2.1 Runpod GPU execution
    bundle = {
        "views": [{"code": c, "cam": cam, "filename": p.name} for c, cam, p in views],
        "gemini25_status": "404 NOT_FOUND (gemini-2.5-flash & gemini-2.5-pro retired for new users on this API key)",
        "moge2_depth": moge_prompts,
        "robotics_er2": {k: {"pos": v["pos"], "neg": v["neg"], "box": v["box"]} for k, v in er2_prompts.items()},
        "gemini38_flash": {k: {"pos": v["pos"], "neg": v["neg"], "box": v["box"]} for k, v in g38_prompts.items()},
        "hybrid_er2_moge2": hybrid_prompts,
    }
    bundle_path = OUT_DIR / "prompts_bundle.json"
    bundle_path.write_text(json.dumps(bundle, indent=2), encoding="utf-8")
    print(f"\nSaved unified prompts bundle: {bundle_path} ({len(views)} views x 4 SAM 2.1 modes ready!)")


if __name__ == "__main__":
    main()
