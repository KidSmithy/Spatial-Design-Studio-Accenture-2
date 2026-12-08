"""
Zone 4 (Huntington) AI Pit Boundary — Part 1: Option A ($0 GPU) & SAM 2.1 Prompt Bundle
---------------------------------------------------------------------------------------
Generates per-week (M02..M11) excavation boundary masks & prompts on Huntington's
1920x1080 CCTV clean plates using:
  1. MoGe-2 3D Depth Prompts (`moge2_depth`) — projects calibrated M02..M11 heightfields
     (Z < -0.35 m) into 1920x1080 with strict in-frame clipping (4..1915, 4..1075).
  2. Gemini 3.8 Flash Spatial Polygon & Points (`gemini38_flash`) — traces the exact
     stepped pit perimeter inside the concrete shoring walls, excluding the NW driveway
     notch, SW concrete pier/fence, vertical concrete wall faces, and surrounding streets.
  3. Hybrid Prompt Bundle (`hybrid_g38_moge2`) — combines Gemini 3.8 Flash semantic
     pos/neg prompts with MoGe-2 3D depth interior seeds for Option B (SAM 2.1 on Runpod).

Outputs under blender_soilworks/huntington/ai_boundary/:
  - prompts_bundle.json
  - gemini38_poly_masks/M02.png .. M11.png
  - moge2_depth_masks/M02.png .. M11.png
  - option_a_masks/M02.png .. M11.png (Gemini 3.8 Flash Polygon ∩ MoGe-2 Depth + In-Frame)
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path
from typing import Dict, List, Tuple

import cv2
import numpy as np

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from backend.config import settings
from google import genai
from google.genai import types

HUNT_ROOT = PROJECT_ROOT / "blender_soilworks" / "huntington"
HF_DIR = HUNT_ROOT / "heightfields"
CLEAN_DIR = PROJECT_ROOT / "blender_soilworks" / "huntington_v2_optical" / "clean_plates"
MANIFEST_PATH = HF_DIR / "milestones_manifest.json"

OUT_DIR = HUNT_ROOT / "ai_boundary"
G38_DIR = OUT_DIR / "gemini38_poly_masks"
MOGE_DIR = OUT_DIR / "moge2_depth_masks"
OPTA_DIR = OUT_DIR / "option_a_masks"

IMG_W, IMG_H = 1920, 1080
ACTIVE_WEEKS = [f"M{w:02d}" for w in range(2, 12)]  # M02..M11 (M01 is pre-excavation bare ground)


def _sample_spread_points(mask_bool: np.ndarray, n_pts: int = 10, min_dist: float = 70.0) -> List[List[int]]:
    ys, xs = np.where(mask_bool)
    if len(xs) == 0:
        return []
    # Prefer interior points furthest from mask edges via distance transform
    dist = cv2.distanceTransform(mask_bool.astype(np.uint8), cv2.DIST_L2, 5)
    vals = dist[ys, xs]
    order = np.argsort(-vals)
    chosen: List[List[int]] = []
    for idx in order:
        px, py = int(xs[idx]), int(ys[idx])
        if all((px - cx) ** 2 + (py - cy) ** 2 >= min_dist ** 2 for cx, cy in chosen):
            chosen.append([px, py])
            if len(chosen) >= n_pts:
                break
    return chosen


def _extract_json(text: str):
    t = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", t, flags=re.S)
    if m:
        t = m.group(1).strip()
    return json.loads(t)


def _norm_pt_to_px(pt: List[float]) -> List[int]:
    y_n, x_n = float(pt[0]), float(pt[1])
    return [
        int(np.clip(round(x_n / 1000.0 * IMG_W), 0, IMG_W - 1)),
        int(np.clip(round(y_n / 1000.0 * IMG_H), 0, IMG_H - 1)),
    ]


def _norm_box_to_px(box: List[float]) -> List[int]:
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
            wait = 2.5 * (attempt + 1)
            print(f"    [retry {attempt+1}] {model} error: {e} -> waiting {wait:.1f}s", flush=True)
            time.sleep(wait)


def build_moge2_depth_masks_and_prompts(manifest: dict) -> Tuple[Dict[str, dict], Dict[str, np.ndarray]]:
    MOGE_DIR.mkdir(parents=True, exist_ok=True)
    cal = manifest["calibrated_camera"]
    K = np.array(cal["K"], dtype=np.float64)
    R = np.array(cal["R"], dtype=np.float64)
    t = np.array(cal["t"], dtype=np.float64).reshape(3, 1)
    rvec, _ = cv2.Rodrigues(R)

    dims = manifest["site_dimensions_m"]
    site_w, site_l = float(dims["width_x"]), float(dims["length_y"])
    ny, nx = int(dims["grid_ny_nx"][0]), int(dims["grid_ny_nx"][1])
    xs = np.linspace(-site_w / 2.0, site_w / 2.0, nx)
    ys = np.linspace(site_l / 2.0, -site_l / 2.0, ny)
    GX, GY = np.meshgrid(xs, ys)

    prompts: Dict[str, dict] = {}
    masks_2d: Dict[str, np.ndarray] = {}

    for code in ACTIVE_WEEKS:
        Z = np.load(HF_DIR / f"{code}_moge2_heightfield.npy").astype(np.float64)
        # Excavated cells below -0.25m (or -0.15m on early M02)
        z_thresh = -0.15 if code == "M02" else -0.30
        exc = Z < z_thresh

        # Project excavated 3D surface points (X, Y, Z) to 1920x1080 image
        pts3 = np.stack([GX[exc], GY[exc], Z[exc]], axis=1)
        mask_u8 = np.zeros((IMG_H, IMG_W), dtype=np.uint8)
        if len(pts3) > 10:
            p2, _ = cv2.projectPoints(pts3, rvec, t, K, None)
            p2 = np.round(p2.reshape(-1, 2)).astype(np.int32)
            valid = (p2[:, 0] >= 4) & (p2[:, 0] <= IMG_W - 5) & (p2[:, 1] >= 4) & (p2[:, 1] <= IMG_H - 5)
            for ux, vy in p2[valid]:
                cv2.circle(mask_u8, (int(ux), int(vy)), 18, 255, -1)
            mask_u8 = cv2.morphologyEx(mask_u8, cv2.MORPH_CLOSE, np.ones((25, 25), np.uint8))

        cv2.imwrite(str(MOGE_DIR / f"{code}.png"), mask_u8)
        m_bool = mask_u8 > 127
        masks_2d[code] = m_bool

        # Build negative mask outside site (top sky/buildings, east road, far-left houses)
        yy, xx = np.meshgrid(np.arange(IMG_H), np.arange(IMG_W), indexing="ij")
        dil = cv2.dilate(mask_u8, np.ones((85, 85), np.uint8)) > 127
        neg_bool = (~dil) & ((yy < 260) | (xx > 1580) | (xx < 220))

        pos = _sample_spread_points(m_bool, n_pts=10, min_dist=95.0)
        neg = _sample_spread_points(neg_bool, n_pts=10, min_dist=130.0)
        ys_m, xs_m = np.where(m_bool)
        box = (
            [
                max(0, int(xs_m.min()) - 40),
                max(0, int(ys_m.min()) - 40),
                min(IMG_W - 1, int(xs_m.max()) + 40),
                min(IMG_H - 1, int(ys_m.max()) + 40),
            ]
            if len(xs_m) > 20
            else [100, 170, 1580, 1075]
        )
        prompts[code] = {"pos": pos, "neg": neg, "box": box}
        print(f"  [MoGe-2 Depth]     {code}: {len(pos)} pos, {len(neg)} neg, {int(m_bool.sum()):,} px", flush=True)

    return prompts, masks_2d


G38_HUNTINGTON_PROMPT = (
    "Analyze this construction site CCTV photo (Huntington Apartments basement excavation). "
    "Trace the EXACT excavated pit floor & interior excavation footprint strictly INSIDE the "
    "concrete shoring/retaining walls, following the real stepped perimeter:\n"
    "- INCLUDE: the entire excavated dirt/soil pit floor, interior sloped dirt haul ramps, and "
    "basement slab/foundation work inside the concrete retaining walls.\n"
    "- STRICTLY EXCLUDE: the vertical grey concrete retaining wall faces themselves, the paved "
    "residential driveway/apron in the upper-left NW step-in notch outside the retaining wall, "
    "the lower-left SW concrete pier & neighboring yard/fence, surrounding townhouses, white site "
    "office cabins at the top, and the multi-lane asphalt road with red barriers on the right.\n"
    "Return ONLY valid JSON with normalized [y, x] coordinates scaled 0 to 1000:\n"
    "{\n"
    '  "box_2d": [y0, x0, y1, x1],\n'
    '  "positive_points": [[y, x], ...],  // 12 well-spread points strictly INSIDE the excavated pit floor\n'
    '  "negative_points": [[y, x], ...],  // 12 well-spread points strictly OUTSIDE the pit floor '
    "(on the NW driveway notch, vertical concrete wall faces, SW pier/yard, townhouses, site cabins, East road),\n"
    '  "rim_polygon": [[y, x], ...]       // 20 to 30 ordered clockwise vertices tracing the exact inner pit perimeter at the wall toe\n'
    "}"
)


def run_gemini38_prompts(client: genai.Client) -> Tuple[Dict[str, dict], Dict[str, np.ndarray]]:
    G38_DIR.mkdir(parents=True, exist_ok=True)
    cache_path = OUT_DIR / "gemini38_prompts.json"
    results = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
    masks_2d: Dict[str, np.ndarray] = {}

    model_name = "gemini-3.8-flash"
    for code in ACTIVE_WEEKS:
        img_path = CLEAN_DIR / f"{code}_clean.png"
        out_png = G38_DIR / f"{code}.png"
        if code in results and out_png.exists() and len(results[code].get("pos", [])) >= 3:
            m = cv2.imread(str(out_png), cv2.IMREAD_GRAYSCALE)
            masks_2d[code] = m > 127
            print(f"  [Gemini 3.8 Cache] {code}: poly={len(results[code]['poly'])} vtx ({int(masks_2d[code].sum()):,} px)", flush=True)
            continue

        img_bytes = img_path.read_bytes()
        resp = call_gemini_with_retry(
            client,
            model=model_name,
            contents=[
                types.Part.from_bytes(data=img_bytes, mime_type="image/png"),
                G38_HUNTINGTON_PROMPT,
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
        masks_2d[code] = mask > 127

        results[code] = {
            "pos": pos,
            "neg": neg,
            "box": box,
            "poly": poly,
            "poly_pixels": int(masks_2d[code].sum()),
        }
        cache_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
        print(
            f"  [Gemini 3.8 Flash] {code}: {len(pos)} pos, {len(neg)} neg, "
            f"poly={len(poly)} vtx ({results[code]['poly_pixels']:,} px)",
            flush=True,
        )
        time.sleep(0.35)

    return results, masks_2d


def main() -> None:
    t0 = time.time()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    OPTA_DIR.mkdir(parents=True, exist_ok=True)

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    print("=== Step 1: MoGe-2 3D Depth Prompts (M02..M11) ===", flush=True)
    moge_prompts, moge_masks = build_moge2_depth_masks_and_prompts(manifest)

    print("\n=== Step 2: Gemini 3.8 Flash Spatial Polygon & Prompts (M02..M11) ===", flush=True)
    client = genai.Client(api_key=settings.GEMINI_API_KEY)
    g38_prompts, g38_masks = run_gemini38_prompts(client)

    # Option A ($0 GPU): Gemini 3.8 Flash Polygon ∩ lightly dilated MoGe-2 3D Depth mask
    print("\n=== Step 3: Building Option A Masks (Gemini 3.8 Polygon ∩ MoGe-2 Depth) ===", flush=True)
    hybrid_prompts: Dict[str, dict] = {}
    views = []
    for code in ACTIVE_WEEKS:
        views.append({"code": code, "filename": f"{code}_clean.png"})
        g_m = g38_masks[code]
        m_m = cv2.dilate(moge_masks[code].astype(np.uint8) * 255, np.ones((41, 41), np.uint8)) > 127
        # Intersect semantic polygon with 3D depth-excavated zone (fallback to g_m if early M02 depth is sparse)
        opt_a = (g_m & m_m) if (g_m & m_m).sum() > 0.35 * g_m.sum() else g_m
        cv2.imwrite(str(OPTA_DIR / f"{code}.png"), opt_a.astype(np.uint8) * 255)

        # Build Hybrid prompt set for SAM 2.1 (Option B): Gemini 3.8 pos/neg + MoGe-2 interior pos seeds + Gemini box
        gp = g38_prompts[code]
        mp = moge_prompts[code]
        # Keep only MoGe-2 positive points that fall inside Gemini's bounding box (removes outliers)
        b = gp.get("box") or mp.get("box")
        m_pos_in = [p for p in mp["pos"] if b[0] <= p[0] <= b[2] and b[1] <= p[1] <= b[3]][:6]
        hybrid_prompts[code] = {
            "pos": gp["pos"] + m_pos_in,
            "neg": gp["neg"],
            "box": b,
        }
        print(
            f"  [Option A]         {code}: g38={int(g_m.sum()):,} px -> opt_a={int(opt_a.sum()):,} px "
            f"| hybrid_pos={len(hybrid_prompts[code]['pos'])}",
            flush=True,
        )

    bundle = {
        "views": views,
        "moge2_depth": moge_prompts,
        "gemini38_flash": g38_prompts,
        "hybrid_g38_moge2": hybrid_prompts,
        "elapsed_sec": round(time.time() - t0, 2),
    }
    (OUT_DIR / "prompts_bundle.json").write_text(json.dumps(bundle, indent=2), encoding="utf-8")
    print(f"\nSaved {OUT_DIR / 'prompts_bundle.json'} in {bundle['elapsed_sec']:.1f}s", flush=True)


if __name__ == "__main__":
    main()
