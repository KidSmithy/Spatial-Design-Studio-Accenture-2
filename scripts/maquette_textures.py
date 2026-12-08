"""
Procedural UV Texture Generators for the Carved Architectural Earthworks Maquette
---------------------------------------------------------------------------------
Derives natural earth strata colors directly from the project's Multi-Color Pixel
Classification Engine (`classify_frame` in backend/scripts/colorize_huntington_clips.py)
so the 3D maquette's geological cutaway walls and cut-thickness side walls match the
exact measured color distribution of the real CCTV video frames (zero artificial tint).

Generates two glTF-packable PNG textures:
  1. `*_cutaway_earth.png`  (2048x512): Natural stratified earth bands + subtle 1m/2m rule hairlines
                                        for the outer cutaway skirt AND exposed cut/fill thickness walls.
  2. `*_meter_bar.png`      (256x1024): Crisp architectural corner vertical depth meter bar (`0m` to `-8m`
                                        with 1m/2m ticks, highlighted weekly-drop band, and max-depth tick)
                                        mounted persistently on the bounding frame corners so depth stays
                                        legible in Site, Weekly Cut, and Weekly Fill modes.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Dict, Tuple

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND_SCRIPTS = PROJECT_ROOT / "backend" / "scripts"
if str(BACKEND_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(BACKEND_SCRIPTS))

from colorize_huntington_clips import classify_frame  # noqa: E402


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [
            r"C:\Windows\Fonts\consolab.ttf",
            r"C:\Windows\Fonts\seguisb.ttf",
            r"C:\Windows\Fonts\arialbd.ttf",
        ]
        if bold
        else [
            r"C:\Windows\Fonts\consola.ttf",
            r"C:\Windows\Fonts\segoeui.ttf",
            r"C:\Windows\Fonts\arial.ttf",
        ]
    )
    for fp in candidates:
        if Path(fp).exists():
            try:
                return ImageFont.truetype(fp, size)
            except Exception:
                continue
    return ImageFont.load_default()


def extract_pixel_classifier_palette(
    frame_path: Path,
    use_huntington_poly: bool = True,
) -> Dict[str, dict]:
    """
    Runs the project's own HSV + RGB-diff pixel classifier (`classify_frame`) on the
    CCTV video frame to extract the exact real median RGB and pixel share (%) for:
      - dark_earth (topsoil)
      - sand       (khaki-gold subgrade)
      - clay       (muted taupe-brown clay)
      - concrete   (overcast retaining wall / slab grey)
    """
    fallback = {
        "dark_earth": {"rgb": (103, 91, 80), "pct": 10.0},
        "sand": {"rgb": (160, 133, 98), "pct": 35.0},
        "clay": {"rgb": (128, 102, 74), "pct": 35.0},
        "concrete": {"rgb": (140, 132, 128), "pct": 20.0},
        "bedrock": {"rgb": (54, 57, 63), "pct": 0.0},
    }
    if not frame_path.exists():
        return fallback

    img_bgr = cv2.imread(str(frame_path))
    if img_bgr is None:
        return fallback

    h, w = img_bgr.shape[:2]
    if use_huntington_poly and w >= 1200 and abs((w / max(h, 1)) - (16.0 / 9.0)) < 0.25:
        poly_norm = np.array(
            [[0.00, 0.34], [0.42, 0.08], [0.84, 0.20], [0.78, 1.00], [0.31, 1.00], [0.00, 0.48]],
            dtype=np.float32,
        )
        poly_pts = np.int32(poly_norm * np.array([w, h]))
        site_mask = np.zeros((h, w), dtype=np.uint8)
        cv2.fillPoly(site_mask, [poly_pts], 255)
        site_mask_bool = site_mask > 0
    else:
        site_mask_bool = np.ones((h, w), dtype=bool)

    masks = classify_frame(img_bgr, site_mask_bool)
    total = max(1, int(site_mask_bool.sum()))

    out = dict(fallback)
    for key in ("dark_earth", "sand", "clay", "concrete"):
        m = masks[key]
        cnt = int(m.sum())
        if cnt >= 50:
            bgr_med = np.median(img_bgr[m], axis=0)
            rgb = (int(round(bgr_med[2])), int(round(bgr_med[1])), int(round(bgr_med[0])))
            out[key] = {"rgb": rgb, "pct": round(100.0 * cnt / total, 1)}
    return out


def extract_civil_soil_palette(
    ortho_path: Path,
    pit_mask_npy: Path,
) -> Dict[str, dict]:
    """
    Extracts authentic Zone 1 (Civil) pale caliche / beige earth / dark topsoil median RGBs
    strictly inside `pit_mask.npy` (excluding oak canopy & surrounding road), avoiding
    Huntington's high-saturation HSV thresholds.
    """
    fallback = {
        "dark_earth": {"rgb": (116, 105, 103), "pct": 25.0},
        "sand": {"rgb": (215, 201, 190), "pct": 35.0},
        "clay": {"rgb": (181, 166, 157), "pct": 40.0},
        "concrete": {"rgb": (154, 148, 144), "pct": 0.0},
        "bedrock": {"rgb": (54, 57, 63), "pct": 0.0},
    }
    if not ortho_path.exists() or not pit_mask_npy.exists():
        return fallback

    img_bgr = cv2.imread(str(ortho_path))
    if img_bgr is None:
        return fallback
    h, w = img_bgr.shape[:2]
    pit = np.load(str(pit_mask_npy)).astype(np.uint8)
    pit_img = cv2.resize(np.flipud(pit), (w, h), interpolation=cv2.INTER_NEAREST) > 0

    px = img_bgr[pit_img].astype(np.float32)
    if len(px) < 100:
        return fallback
    rgb = px[:, ::-1]
    sat = rgb.max(axis=1) - rgb.min(axis=1)
    mean_v = rgb.mean(axis=1)
    soil = rgb[(mean_v > 45.0) & (mean_v < 238.0) & (sat < 65.0)]
    if len(soil) < 100:
        soil = rgb

    lum = 0.299 * soil[:, 0] + 0.587 * soil[:, 1] + 0.114 * soil[:, 2]

    def _band_med(lo: float, hi: float, fb: Tuple[int, int, int]) -> Tuple[int, int, int]:
        sub = soil[(lum >= np.percentile(lum, lo)) & (lum <= np.percentile(lum, hi))]
        if len(sub) < 20:
            return fb
        m = np.median(sub, axis=0)
        return (int(round(m[0])), int(round(m[1])), int(round(m[2])))

    return {
        "dark_earth": {"rgb": _band_med(10, 25, fallback["dark_earth"]["rgb"]), "pct": 20.0},
        "clay": {"rgb": _band_med(35, 55, fallback["clay"]["rgb"]), "pct": 40.0},
        "sand": {"rgb": _band_med(65, 85, fallback["sand"]["rgb"]), "pct": 40.0},
        "concrete": {"rgb": (154, 148, 144), "pct": 0.0},
        "bedrock": {"rgb": (54, 57, 63), "pct": 0.0},
    }


def prepare_web_jpeg(
    src_path: Path,
    out_path: Path,
    max_dim: int = 1024,
    quality: int = 90,
) -> Path:
    """Compresses a packed photographic texture to web-friendly JPEG-90 (<= max_dim)."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.open(src_path).convert("RGB")
    w, h = img.size
    if max(w, h) > max_dim:
        scale = max_dim / float(max(w, h))
        img = img.resize((int(round(w * scale)), int(round(h * scale))), Image.Resampling.LANCZOS)
    img.save(out_path, format="JPEG", quality=quality, subsampling=0, optimize=True)
    return out_path


def generate_natural_cutaway_texture(
    out_path: Path,
    reference_frame_path: Path,
    base_z_m: float = -8.0,
    curr_avg_depth_m: float = 3.35,
    step_major_m: float = 2.0,
    width_px: int = 2048,
    height_px: int = 512,
    palette: Dict[str, dict] | None = None,
) -> Tuple[Path, Dict[str, dict]]:
    """
    Generates a true-color natural earth strata cutaway texture using either the passed
    site palette or `extract_pixel_classifier_palette()` on the CCTV video frame:
      - V=1.0 (y=0)       -> Z = 0.0 m (grade)
      - V=0.0 (y=H-1)     -> Z = base_z_m (e.g. -8.0 m or -4.5 m)
      - Clean architectural 1m/2m hairline elevation rules across the face.
    """
    out_path.parent.mkdir(parents=True, exist_ok=True)
    pal = palette if palette is not None else extract_pixel_classifier_palette(reference_frame_path)
    total_depth = abs(float(base_z_m))

    rng = np.random.default_rng(42)
    y_norm = np.linspace(0.0, 1.0, height_px, dtype=np.float32)
    x_norm = np.linspace(0.0, 1.0, width_px, dtype=np.float32)

    wave = (
        0.012 * np.sin(2.0 * np.pi * x_norm * 2.0)[None, :]
        + 0.006 * np.sin(2.0 * np.pi * x_norm * 5.0 + 1.1)[None, :]
    )
    depth_m = np.clip((y_norm[:, None] + wave) * total_depth, 0.0, total_depth)

    scale_f = total_depth / 8.0
    c_top = np.array(pal["dark_earth"]["rgb"], dtype=np.float32)
    c_sand = np.array(pal["sand"]["rgb"], dtype=np.float32)
    c_clay = np.array(pal["clay"]["rgb"], dtype=np.float32)
    c_base = np.array(pal["bedrock"]["rgb"], dtype=np.float32)

    stops = [
        (0.00 * scale_f, c_top),
        (0.65 * scale_f, c_top),
        (0.90 * scale_f, c_sand),
        (3.30 * scale_f, c_sand),
        (3.65 * scale_f, c_clay),
        (6.45 * scale_f, c_clay),
        (6.75 * scale_f, c_base),
        (total_depth,    c_base),
    ]

    rgb = np.zeros((height_px, width_px, 3), dtype=np.float32)
    for i in range(len(stops) - 1):
        d0, col0 = stops[i]
        d1, col1 = stops[i + 1]
        mask = (depth_m >= d0) & (depth_m <= d1 if i == len(stops) - 2 else depth_m < d1)
        if np.any(mask):
            span = max(d1 - d0, 1e-5)
            t = np.clip((depth_m[mask] - d0) / span, 0.0, 1.0)[:, None]
            rgb[mask] = col0[None, :] * (1.0 - t) + col1[None, :] * t

    # Fine tactile natural earth grain
    h_streaks = rng.normal(0.0, 2.6, size=(height_px, 1, 1)).astype(np.float32)
    fine_noise = rng.normal(0.0, 2.2, size=(height_px, width_px, 1)).astype(np.float32)
    rgb = np.clip(rgb + h_streaks + fine_noise, 0, 255).astype(np.uint8)

    img = Image.fromarray(rgb, mode="RGB").convert("RGBA")
    overlay = Image.new("RGBA", (width_px, height_px), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    def z_to_y(d_m: float) -> int:
        return int(round(np.clip(d_m / total_depth, 0.0, 1.0) * (height_px - 1)))

    # Crisp subtle architectural elevation rules every 1m (stronger at 2m)
    max_int_m = int(round(total_depth))
    for d in range(1, max_int_m):
        y = z_to_y(float(d))
        is_major = (d % int(step_major_m) == 0)
        draw.line(
            [(0, y), (width_px, y)],
            fill=(248, 250, 252, 110) if is_major else (248, 250, 252, 48),
            width=2 if is_major else 1,
        )

    # Subtle dashed avg-depth reference line
    if curr_avg_depth_m > 0.1:
        yc = z_to_y(curr_avg_depth_m)
        for x0 in range(12, width_px - 12, 26):
            draw.line([(x0, yc), (min(x0 + 13, width_px - 12), yc)], fill=(254, 240, 138, 155), width=2)

    draw.rectangle([0, 0, width_px, 5], fill=(20, 24, 30, 160))
    draw.rectangle([0, height_px - 6, width_px, height_px], fill=(20, 24, 30, 190))

    final = Image.alpha_composite(img, overlay).convert("RGB")
    if out_path.suffix.lower() in (".jpg", ".jpeg"):
        final.save(out_path, format="JPEG", quality=90, subsampling=0, optimize=True)
    else:
        final.save(out_path, format="PNG")
    return out_path, pal

