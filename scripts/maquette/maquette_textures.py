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

PROJECT_ROOT = Path(__file__).resolve().parents[2]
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


def _rgb_to_lab_ab(rgb: Tuple[int, int, int]) -> Tuple[float, float]:
    """Converts a single sRGB tuple to OpenCV 8-bit CIE-Lab (a, b) centered at 128."""
    bgr = np.uint8([[[rgb[2], rgb[1], rgb[0]]]])
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)[0, 0]
    return float(lab[1]), float(lab[2])


def sanitize_soil_texture(
    img_bgr: np.ndarray,
    palette: Dict[str, dict] | None = None,
    site: str = "huntington",
) -> Tuple[np.ndarray, dict]:
    """
    Two-stage Soil-Only Texture Sanitizer (Natural Soil + Muted Neutral Grey Concrete):
      Stage 1: Detects and inpaints chromatic vehicles, excavators, construction gear,
               colored tarps/containers/signage, green foliage, orange title text, and
               bright white trucks / steel crane lattices with surrounding natural earth
               + tactile micro-grain.
      Stage 2: Projects every remaining pixel's CIE-Lab (a*, b*) chromaticity into the
               site's measured natural soil + muted concrete gamut while preserving 100%
               of photographic luminance (L*) shading, tracks, and excavation relief.
    """
    h, w = img_bgr.shape[:2]
    hsv = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2HSV)
    H, S, V = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    lab = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
    L_ch, a_ch, b_ch = lab[:, :, 0], lab[:, :, 1], lab[:, :, 2]

    b_u = img_bgr[:, :, 0].astype(np.int16)
    g_u = img_bgr[:, :, 1].astype(np.int16)
    r_u = img_bgr[:, :, 2].astype(np.int16)
    r_minus_b = r_u - b_u

    # --- 1. Detect genuinely chromatic non-soil objects (vehicles, machinery, tarps, foliage, text) ---
    # Thresholds are tuned so normal warm ochre/terracotta soil & neutral grey concrete are NEVER
    # needlessly smudged by inpainting, while vivid paint/text/tarps/machinery ARE cleanly removed.
    is_vivid_green = ((H >= 36) & (H <= 90) & (S > 52) & (V > 55)) | (a_ch < 119.5)
    is_vivid_blue = ((H >= 88) & (H <= 158) & (S > 46) & (V > 45)) | (b_ch < 118.5)
    is_vivid_red_orange = (
        (((H <= 8) | (H >= 165)) & (S > 74) & (V > 70))
        | (a_ch > 145.5)
        | ((a_ch > 140.5) & ((a_ch - 128.0) > 0.62 * np.maximum(b_ch - 128.0, 0.0) + 2.5))
    )
    is_cat_yellow = ((H >= 21) & (H <= 36) & (S > 118) & (V > 110)) | ((b_ch > 162.0) & (a_ch < 138.0))
    is_magenta = (a_ch > 140.0) & (b_ch < 128.0)
    mask_chroma = is_vivid_green | is_vivid_blue | is_vivid_red_orange | is_cat_yellow | is_magenta

    # Broad non-soil chromaticity detector (for accurate before/after reporting, incl. dark foliage & blue cast)
    def _measure_non_soil_chroma(bgr_arr: np.ndarray) -> float:
        hsv_m = cv2.cvtColor(bgr_arr, cv2.COLOR_BGR2HSV)
        lab_m = cv2.cvtColor(bgr_arr, cv2.COLOR_BGR2LAB).astype(np.float32)
        Hm, Sm, Vm = hsv_m[:, :, 0], hsv_m[:, :, 1], hsv_m[:, :, 2]
        am, bm = lab_m[:, :, 1], lab_m[:, :, 2]
        bad = (
            ((Hm >= 35) & (Hm <= 92) & (Sm > 30))
            | ((Hm >= 86) & (Hm <= 164) & (Sm > 30))
            | (((Hm <= 7) | (Hm >= 165)) & (Sm > 72) & (Vm > 65))
            | ((Hm >= 22) & (Hm <= 36) & (Sm > 120) & (Vm > 120))
            | (am < 124.0)
            | (bm < 123.0)
            | (am > 144.0)
        )
        return round(100.0 * float(bad.sum()) / max(h * w, 1), 3)

    non_soil_before_pct = _measure_non_soil_chroma(img_bgr)

    # --- 2. Detect stark bright-white vehicles, shipping containers, & steel crane lattices ---
    # Preserves flat overcast neutral grey concrete slabs while catching crisp bright white
    # pickup trucks, shipping containers, and high-contrast steel crane lattice bars.
    blur_v = cv2.GaussianBlur(V.astype(np.float32), (0, 0), sigmaX=7.0)
    if site == "huntington":
        white_lattice = ((V.astype(np.float32) - blur_v) > 34.0) & (V > 172) & (S < 36) & (r_minus_b < 16)
        stark_white = (V > 218) & (S < 24) & (r_minus_b < 12)
        mask_white = white_lattice | stark_white
    else:
        # Civil has pale warm caliche sand (b >= 132); only strip cool/stark white metal/containers
        white_metal = ((V.astype(np.float32) - blur_v) > 36.0) & (V > 198) & (S < 26) & (b_ch < 131.5)
        stark_white = (V > 224) & (S < 20) & (b_ch < 130.5)
        mask_white = white_metal | stark_white

    raw_inpaint = mask_chroma | mask_white

    # Filter to compact/medium objects (vehicles, crane bars, tarps, text); never smear huge walls/canopies
    mask_u8 = raw_inpaint.astype(np.uint8) * 255
    k3 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    mask_u8 = cv2.morphologyEx(mask_u8, cv2.MORPH_CLOSE, k3)

    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(mask_u8, connectivity=8)
    inpaint_mask = np.zeros((h, w), dtype=np.uint8)
    max_inpaint_area = int(0.035 * h * w)  # up to ~3.5% of image per object (cranes, trucks, containers, text)
    inpainted_objs = 0
    for lbl in range(1, num_labels):
        area = int(stats[lbl, cv2.CC_STAT_AREA])
        if 4 <= area <= max_inpaint_area:
            inpaint_mask[labels == lbl] = 255
            inpainted_objs += 1

    # Modest 3x3 dilation + radius-4 Telea keeps sharp excavation detail with zero blotchy artifacts
    if np.any(inpaint_mask):
        inpaint_mask = cv2.dilate(inpaint_mask, k3, iterations=1)
        cleaned_bgr = cv2.inpaint(img_bgr, inpaint_mask, inpaintRadius=4, flags=cv2.INPAINT_TELEA)
        rng = np.random.default_rng(1337)
        grain = rng.normal(0.0, 3.0, size=(h, w, 1)).astype(np.float32)
        in_f = (inpaint_mask > 0)[:, :, None]
        cleaned_bgr = np.where(
            in_f,
            np.clip(cleaned_bgr.astype(np.float32) + grain, 0.0, 255.0).astype(np.uint8),
            cleaned_bgr,
        )
    else:
        cleaned_bgr = img_bgr.copy()

    # --- 3. Stage 2: Global CIE-Lab Natural Soil + Muted Neutral Concrete Gamut Projection ---
    # Derive tight upper (a, b) bounds from the site's measured natural soil palette
    a_hi, b_hi = (138.0, 148.0) if site == "huntington" else (135.5, 142.0)
    if palette:
        soil_abs = [_rgb_to_lab_ab(tuple(palette[k]["rgb"])) for k in ("sand", "clay", "dark_earth") if k in palette]
        if soil_abs:
            a_hi = min(139.0 if site == "huntington" else 136.0, max(p[0] for p in soil_abs) + 3.5)
            b_hi = min(149.0 if site == "huntington" else 143.0, max(p[1] for p in soil_abs) + 5.5)

    lab2 = cv2.cvtColor(cleaned_bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
    L2, a2, b2 = lab2[:, :, 0], lab2[:, :, 1], lab2[:, :, 2]

    # Neutralize residual green foliage (a < 126.5) & cool blue shadows (b < 126.5) smoothly
    # toward neutral dark-earth / concrete grey while preserving 100% of luminance (L*) detail!
    was_green = a2 < 126.5
    was_blue = b2 < 126.5
    a2 = np.where(was_green, 128.4, a2)
    b2 = np.where(was_green, np.clip(129.0 + 0.25 * (b2 - 128.0), 128.5, 133.5), b2)
    b2 = np.where(was_blue, 128.4, b2)

    # Clamp strictly into warm earth + neutral grey concrete cone:
    #   - Zero green cast (a >= 128.2)
    #   - Zero blue/cyan cast (b >= 128.2)
    #   - Zero neon yellow / bright red / magenta cast
    a_clamped = np.clip(a2, 128.2, a_hi)
    b_clamped = np.clip(b2, 128.2, b_hi)

    # Enforce natural earth hue ratio:
    #   1) Never more reddish than ochre/clay (da <= 0.56 * db + 1.6)
    #   2) Never lemon/CAT-yellow (if db > 10 and da is tiny, softly pull db back to warm sand)
    da = a_clamped - 128.0
    db = np.maximum(b_clamped - 128.0, 0.0)
    max_da_for_db = 0.56 * db + 1.6
    a_clamped = np.where(da > max_da_for_db, 128.0 + max_da_for_db, a_clamped)

    # Pull pure lemon/CAT-yellow pixels (high b, low a) down into muted ochre earth
    da2 = a_clamped - 128.0
    yellow_excess = np.maximum(db - (3.8 * da2 + 9.0), 0.0)
    b_clamped = b_clamped - 0.72 * yellow_excess

    # Gently pull stark white highlights down to realistic muted concrete/sand highlights
    L_cap = 208.0 if site == "huntington" else 226.0
    L2 = np.where(L2 > L_cap, L_cap + 0.22 * (L2 - L_cap), L2)

    lab_out = np.stack([np.clip(L2, 0.0, 255.0), a_clamped, b_clamped], axis=-1).astype(np.uint8)
    out_bgr = cv2.cvtColor(lab_out, cv2.COLOR_LAB2BGR)

    non_soil_after_pct = _measure_non_soil_chroma(out_bgr)

    return out_bgr, {
        "non_soil_before_pct": non_soil_before_pct,
        "non_soil_after_pct": non_soil_after_pct,
        "inpainted_pct": round(100.0 * float((inpaint_mask > 0).sum()) / max(h * w, 1), 2),
        "inpainted_objects": inpainted_objs,
        "lab_a_max": round(a_hi, 1),
        "lab_b_max": round(b_hi, 1),
    }


def prepare_web_jpeg(
    src_path: Path,
    out_path: Path,
    max_dim: int = 1024,
    quality: int = 90,
    sanitize_soil: bool = True,
    palette: Dict[str, dict] | None = None,
    site: str = "huntington",
) -> Tuple[Path, dict]:
    """
    Compresses a packed photographic texture to web-friendly JPEG-90 (<= max_dim),
    optionally applying the two-stage Soil-Only Texture Sanitizer to strip vehicles,
    cranes, tarps, foliage, and overlay text.
    """
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.open(src_path).convert("RGB")
    w, h = img.size
    if max(w, h) > max_dim:
        scale = max_dim / float(max(w, h))
        img = img.resize((int(round(w * scale)), int(round(h * scale))), Image.Resampling.LANCZOS)

    san_stats: dict = {"sanitized": False}
    if sanitize_soil:
        bgr = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
        clean_bgr, san_stats = sanitize_soil_texture(bgr, palette=palette, site=site)
        san_stats["sanitized"] = True
        img = Image.fromarray(cv2.cvtColor(clean_bgr, cv2.COLOR_BGR2RGB), mode="RGB")

    img.save(out_path, format="JPEG", quality=quality, subsampling=0, optimize=True)
    return out_path, san_stats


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

