"""
Phase 2 — Stage D: Zone 4 (huntington) M06-M11 Same-Week Clean CCTV Texture Inpainting
--------------------------------------------------------------------------------------
Uses the approved v3 SAM 2.1 non-soil texture masks (`M06..M11_nonsoil_tex_mask.png`) to:
  1. Remove machinery, cranes, clutter, North decks, footings, rebar, scaffolding, and
     adjacent cast shadows via same-week spatial `cv2.INPAINT_TELEA` (no temporal carry-over).
  2. On M11's right-side (South-East) poured concrete basement slab region, fill with a
     clean matte concrete-grey tone sampled directly from M11's own video frame (feathered
     seamlessly into the surrounding floor with subtle matte concrete grain).
  3. Orthorectify/unwarp using the exact 0.016 px solvePnP homography (`IMG_CORNERS -> 960x1012`)
     and write directly to `blender_soilworks/huntington/v3_maquette/textures/M06..M11_raw_web.jpg`
     so both Blender GLBs (v8) and Three.js Weekly layers pick them up automatically.
"""
from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "scripts" / "huntington"))

import huntington_optical_reconstruct as opt  # noqa: E402

CLEAN_DIR = PROJECT_ROOT / "blender_soilworks" / "huntington_v2_optical" / "clean_plates"
MASK_DIR = PROJECT_ROOT / "blender_soilworks" / "huntington" / "nonsoil_masks"
OUT_TEX_DIR = PROJECT_ROOT / "blender_soilworks" / "huntington" / "v3_maquette" / "textures"
TARGET_CODES = ("M06", "M07", "M08", "M09", "M10", "M11")


def _sample_m11_concrete_grey_bgr(img_bgr: np.ndarray) -> np.ndarray:
    """Samples the median natural matte concrete-grey BGR from M11's own unshadowed concrete pixels."""
    H, W = img_bgr.shape[:2]
    # Sample across the pit interior (mid-lower frame) where poured concrete is lit naturally
    roi = img_bgr[int(H * 0.42) : int(H * 0.92), int(W * 0.30) : int(W * 0.85)]
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    # Neutral low-saturation grey concrete (neither dark shadow nor bright highlight)
    conc_sel = (hsv[:, :, 1] < 42) & (hsv[:, :, 2] >= 85) & (hsv[:, :, 2] <= 155)
    if np.sum(conc_sel) > 200:
        med = np.median(roi[conc_sel].reshape(-1, 3), axis=0)
    else:
        med = np.array([120.0, 118.0, 116.0], dtype=np.float64)
    return np.clip(med, 88.0, 148.0).astype(np.float32)


def _inpaint_and_unwarp(code: str, H_mat: np.ndarray) -> np.ndarray:
    clean_bgr = cv2.imread(str(CLEAN_DIR / f"{code}_clean.png"))
    mask_u8 = cv2.imread(str(MASK_DIR / f"{code}_nonsoil_tex_mask.png"), cv2.IMREAD_GRAYSCALE)
    if clean_bgr is None or mask_u8 is None:
        raise FileNotFoundError(f"Missing clean plate or tex mask for {code}")

    img_h, img_w = clean_bgr.shape[:2]
    tex_w, tex_h = opt.TEX_W, opt.TEX_H

    # 1. Same-week spatial TELEA inpainting in camera space (downscale 0.5x for fast, artifact-free fill on big holes)
    if np.any(mask_u8 > 127):
        sw, sh = img_w // 2, img_h // 2
        img_s = cv2.resize(clean_bgr, (sw, sh), interpolation=cv2.INTER_AREA)
        msk_s = (cv2.resize(mask_u8, (sw, sh), interpolation=cv2.INTER_NEAREST) > 127).astype(np.uint8) * 255
        inp_s = cv2.inpaint(img_s, msk_s, inpaintRadius=9, flags=cv2.INPAINT_TELEA)
        inp_full = cv2.resize(inp_s, (img_w, img_h), interpolation=cv2.INTER_LINEAR)
        # Soft 5px feathered blend at mask boundary
        alpha = cv2.GaussianBlur((mask_u8 > 127).astype(np.float32), (11, 11), 2.5)[..., None]
        cleaned_cam = np.clip(inp_full.astype(np.float32) * alpha + clean_bgr.astype(np.float32) * (1.0 - alpha), 0, 255).astype(np.uint8)
    else:
        cleaned_cam = clean_bgr.copy()

    # 2. Exact solvePnP homography unwarp to 960x1012 (matches M01..M05_raw_web.jpg 1:1)
    warped = cv2.warpPerspective(
        cleaned_cam, H_mat, (tex_w, tex_h),
        flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0),
    )
    ones = np.full((img_h, img_w), 255, dtype=np.uint8)
    valid = cv2.warpPerspective(
        ones, H_mat, (tex_w, tex_h),
        flags=cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=0,
    )
    miss = (valid < 128).astype(np.uint8) * 255
    if np.any(miss > 0):
        sw2, sh2 = tex_w // 4, tex_h // 4
        rs = cv2.resize(warped, (sw2, sh2), interpolation=cv2.INTER_AREA)
        ms = cv2.resize(miss, (sw2, sh2), interpolation=cv2.INTER_NEAREST)
        inp2 = cv2.resize(
            cv2.inpaint(rs, ms, inpaintRadius=15, flags=cv2.INPAINT_TELEA),
            (tex_w, tex_h), interpolation=cv2.INTER_LINEAR,
        )
        warped = np.where(miss[:, :, None] > 0, inp2, warped)

    # 3. Special M11 right-side (South-East) matte concrete-grey finish matching M11's video frame
    if code == "M11":
        conc_bgr = _sample_m11_concrete_grey_bgr(clean_bgr)
        # Slightly lift out of deep shadow to clean matte concrete grey matching M11's lit poured slab
        conc_bgr = np.clip(conc_bgr * 1.12, 110.0, 145.0)
        # Identify right-side (SE) slab mask in camera space & warp into UV space
        se_cam_mask = np.zeros((img_h, img_w), dtype=np.uint8)
        se_cam_mask[int(img_h * 0.45) :, int(img_w * 0.48) :] = mask_u8[int(img_h * 0.45) :, int(img_w * 0.48) :]
        se_uv = cv2.warpPerspective(
            se_cam_mask, H_mat, (tex_w, tex_h),
            flags=cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=0,
        )
        # Cover the entire right-side (East: NE deck + SE basement slab) & dark shadow zone cleanly
        yy_uv = np.arange(tex_h)[:, None]
        xx_uv = np.arange(tex_w)[None, :]
        right_slab_zone = (xx_uv >= int(tex_w * 0.48)) & (yy_uv >= int(tex_h * 0.14))
        se_uv_bool = (se_uv > 127) | right_slab_zone | ((miss > 0) & (yy_uv >= int(tex_h * 0.45)))
        se_uv_u8 = cv2.morphologyEx(
            se_uv_bool.astype(np.uint8) * 255,
            cv2.MORPH_CLOSE,
            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (21, 21)),
        )
        # Smooth feathered transition + subtle deterministic matte concrete micro-grain
        alpha_se = cv2.GaussianBlur((se_uv_u8 > 127).astype(np.float32), (61, 61), 18.0)[..., None]
        rng = np.random.default_rng(42)
        grain = rng.normal(0.0, 2.2, size=(tex_h, tex_w, 1)).astype(np.float32)
        matte_slab = np.clip(conc_bgr[None, None, :] + grain, 0, 255)
        warped = np.clip(matte_slab * alpha_se + warped.astype(np.float32) * (1.0 - alpha_se), 0, 255).astype(np.uint8)
        print(
            f"  [M11 Concrete Grey] Sampled video RGB={[int(conc_bgr[2]), int(conc_bgr[1]), int(conc_bgr[0])]} "
            f"-> covered {100.0 * float((se_uv_u8 > 127).mean()):.1f}% right/SE UV slab",
            flush=True,
        )

    return warped


def main() -> None:
    OUT_TEX_DIR.mkdir(parents=True, exist_ok=True)
    dst_pts = np.array(
        [[0, 0], [opt.TEX_W - 1, 0], [opt.TEX_W - 1, opt.TEX_H - 1], [0, opt.TEX_H - 1]],
        dtype=np.float32,
    )
    H_mat = cv2.getPerspectiveTransform(opt.IMG_CORNERS.astype(np.float32), dst_pts)

    tiles = []
    for code in TARGET_CODES:
        warped_bgr = _inpaint_and_unwarp(code, H_mat)
        out_jpg = OUT_TEX_DIR / f"{code}_raw_web.jpg"
        rgb = cv2.cvtColor(warped_bgr, cv2.COLOR_BGR2RGB)
        Image.fromarray(rgb, mode="RGB").save(out_jpg, format="JPEG", quality=90, subsampling=0, optimize=True)
        print(f"  [TEX v8] Wrote {out_jpg.name} ({out_jpg.stat().st_size / 1024:.1f} KB)", flush=True)
        tiles.append((code, warped_bgr))

    # Build 2x3 visual audit grid
    tw, th = 360, 380
    hdr = 30
    canvas = np.full((42 + 2 * (th + hdr), 3 * tw + 16, 3), 24, dtype=np.uint8)
    cv2.putText(
        canvas,
        "Zone 4 v8 Clean Orthorectified Pit Textures (M06-M11 | Same-Week Inpaint + M11 Concrete-Grey Right Side)",
        (12, 27), cv2.FONT_HERSHEY_SIMPLEX, 0.54, (240, 244, 248), 1, cv2.LINE_AA,
    )
    for i, (code, bgr) in enumerate(tiles):
        r, c = divmod(i, 3)
        x0 = c * (tw + 8)
        y0 = 42 + r * (th + hdr)
        cv2.rectangle(canvas, (x0, y0), (x0 + tw, y0 + hdr), (36, 40, 48), -1)
        label = f"{code} (M11 SE concrete grey)" if code == "M11" else f"{code} (same-week TELEA)"
        cv2.putText(canvas, label, (x0 + 8, y0 + 20), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (185, 225, 255), 1, cv2.LINE_AA)
        canvas[y0 + hdr : y0 + hdr + th, x0 : x0 + tw] = cv2.resize(bgr, (tw, th), interpolation=cv2.INTER_AREA)

    grid_out = MASK_DIR / "zone4_v8_clean_textures_grid.png"
    cv2.imwrite(str(grid_out), canvas)
    print(f"[DONE] Saved clean textures audit grid: {grid_out}")


if __name__ == "__main__":
    main()
