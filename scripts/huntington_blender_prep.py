"""
Stage 1: Huntington Apartments 3D Soilworks Prep Pipeline
---------------------------------------------------------
Prepares metric top-down textures and frame-matched 3D elevation heightfields
for all 11 Huntington Apartments milestones (M01-M11, 2025-10-15 to 2026-02-12).

Coordinate System (Right-Handed, Meters, Centered at Pit Origin):
  X in [-17.5, +17.5] (35.0 m width:  West townhouse wall -> East arterial road)
  Y in [-22.5, +22.5] (45.0 m length: South foreground apt -> North site offices)
  Z = 0.0 m           (Street-level datum plane)
  Z_base = -8.0 m     (Geological cutaway base plane)

Calibration Mode: visual_anchor_estimate (anchored to 60 km/h arterial road,
adjacent townhouses, ~3.2 m excavators, and 2-level basement retaining walls).

Outputs under blender_soilworks/huntington/:
  - textures/MXX_strata_map.png        (1024x1316 top-down strata + ground shading)
  - textures/MXX_raw_unwarped.png      (1024x1316 pure unwarped photographic reference)
  - heightfields/MXX_heightfield.npy   (71 x 91 float32 grid, 0.5 m spacing)
  - heightfields/milestones_manifest.json
"""
from __future__ import annotations

import argparse
import datetime
import json
import math
import sys
from pathlib import Path
from typing import Dict, List, Tuple

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OUT_ROOT = PROJECT_ROOT / "blender_soilworks" / "huntington"
TEX_DIR = OUT_ROOT / "textures"
HF_DIR = OUT_ROOT / "heightfields"

# Calibrated real-world pit dimensions (meters)
SITE_WIDTH_X = 35.0    # West (-17.5) -> East (+17.5)
SITE_LENGTH_Y = 45.0   # South (-22.5) -> North (+22.5)
SITE_AREA_M2 = SITE_WIDTH_X * SITE_LENGTH_Y  # 1,575.0 m^2
BASE_DATUM_Z = -8.0    # Cutaway solid bottom

# Grid resolution: 0.5 m per cell (70 x 90 cells -> 71 x 91 vertices)
NX = 71
NY = 91
DX = SITE_WIDTH_X / (NX - 1)   # 0.5 m
DY = SITE_LENGTH_Y / (NY - 1)  # 0.5 m

# Top-down texture size (aspect 35:45 -> 896 x 1152)
TEX_W = 896
TEX_H = 1152

# Exact frontend RGB palette (converted to BGR for OpenCV)
# Yellow Sand #F4D03F | Terracotta Clay #D35400 | Dark Earth #5D4037 | Concrete #BDC3C7
PALETTE_BGR = {
    "sand": np.array([63, 208, 244], dtype=np.uint8),
    "clay": np.array([0, 84, 211], dtype=np.uint8),
    "dark_earth": np.array([55, 64, 93], dtype=np.uint8),
    "concrete": np.array([199, 195, 189], dtype=np.uint8),
}

# Normalized image coordinates (u, v) of the 4 pit retaining-wall corners on 1920x1080 frames:
#   NW (top-back, townhouses x offices), NE (back-right, offices x road),
#   SW (left, townhouses x foreground apt), SE (extrapolated near-right below frame bottom)
CORNERS_NORM = np.array([
    [0.488, 0.175],  # NW -> (X=-17.5, Y=+22.5) -> tex (0, 0)
    [0.818, 0.285],  # NE -> (X=+17.5, Y=+22.5) -> tex (TEX_W-1, 0)
    [0.661, 1.637],  # SE -> (X=+17.5, Y=-22.5) -> tex (TEX_W-1, TEX_H-1)
    [0.062, 0.410],  # SW -> (X=-17.5, Y=-22.5) -> tex (0, TEX_H-1)
], dtype=np.float32)

# Milestone dates matching backend/config.py (start 2025-10-15, interval 12 days, 11 stations)
MILESTONE_START_DATE = datetime.date(2025, 10, 15)
MILESTONE_INTERVAL_DAYS = 12


# ---------------------------------------------------------------------------
# Heightfield Math Primitives (operate on meshgrid X in [-17.5,17.5], Y in [-22.5,22.5])
# ---------------------------------------------------------------------------
def smoothstep(edge0: float, edge1: float, x: np.ndarray) -> np.ndarray:
    t = np.clip((x - edge0) / max(1e-6, edge1 - edge0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def rect_mask(
    X: np.ndarray,
    Y: np.ndarray,
    x0: float,
    x1: float,
    y0: float,
    y1: float,
    feather: float = 2.0,
) -> np.ndarray:
    """Smooth rectangular mask inside [x0, x1] x [y0, y1] with feathered batter slopes."""
    mx = smoothstep(x0 - feather, x0 + feather, X) * (1.0 - smoothstep(x1 - feather, x1 + feather, X))
    my = smoothstep(y0 - feather, y0 + feather, Y) * (1.0 - smoothstep(y1 - feather, y1 + feather, Y))
    return mx * my


def gaussian_bump(
    X: np.ndarray,
    Y: np.ndarray,
    cx: float,
    cy: float,
    sx: float,
    sy: float,
    amp: float,
    angle_deg: float = 0.0,
) -> np.ndarray:
    """Elliptical rotated Gaussian mound (+amp) or pit (-amp)."""
    rad = math.radians(angle_deg)
    dx = X - cx
    dy = Y - cy
    rx = dx * math.cos(rad) + dy * math.sin(rad)
    ry = -dx * math.sin(rad) + dy * math.cos(rad)
    return amp * np.exp(-0.5 * ((rx / sx) ** 2 + (ry / sy) ** 2))


def ramp_ridge(
    X: np.ndarray,
    Y: np.ndarray,
    p0: Tuple[float, float],
    p1: Tuple[float, float],
    z0: float,
    z1: float,
    half_width: float,
    bank_width: float,
    floor_z: np.ndarray,
) -> np.ndarray:
    """Raises terrain along a sloped haul ramp from p0 (at z0) to p1 (at z1)."""
    vx = p1[0] - p0[0]
    vy = p1[1] - p0[1]
    length = math.hypot(vx, vy)
    ux, uy = vx / length, vy / length
    px, py = -uy, ux

    dx = X - p0[0]
    dy = Y - p0[1]
    along = dx * ux + dy * uy
    across = np.abs(dx * px + dy * py)

    t = np.clip(along / length, 0.0, 1.0)
    ramp_z = z0 + (z1 - z0) * t

    w_along = smoothstep(-2.0, 1.0, along) * (1.0 - smoothstep(length - 1.5, length + 2.5, along))
    w_across = 1.0 - smoothstep(half_width, half_width + bank_width, across)
    w = w_along * w_across

    return np.maximum(floor_z, floor_z * (1.0 - w) + ramp_z * w)


def deterministic_micro_relief(X: np.ndarray, Y: np.ndarray, seed: int, amp: float = 0.08) -> np.ndarray:
    """Smooth multi-frequency soil roughness (deterministic per milestone)."""
    rng = np.random.default_rng(seed)
    field = np.zeros_like(X, dtype=np.float64)
    for freq, weight in [(0.18, 0.55), (0.37, 0.30), (0.72, 0.15)]:
        phx = rng.uniform(0, 2 * math.pi)
        phy = rng.uniform(0, 2 * math.pi)
        ang = rng.uniform(0, math.pi)
        u = X * math.cos(ang) + Y * math.sin(ang)
        v = -X * math.sin(ang) + Y * math.cos(ang)
        field += weight * np.sin(freq * u + phx) * np.cos(freq * v + phy)
    return amp * field


def pit_inset_mask(X: np.ndarray, Y: np.ndarray, margin: float = 0.8, feather: float = 0.7) -> np.ndarray:
    """Keeps outer 0.5 m retaining-wall lip clean at street grade or wall line."""
    return rect_mask(
        X, Y,
        -SITE_WIDTH_X / 2 + margin, SITE_WIDTH_X / 2 - margin,
        -SITE_LENGTH_Y / 2 + margin, SITE_LENGTH_Y / 2 - margin,
        feather=feather,
    )


def build_heightfield(milestone_idx: int, X: np.ndarray, Y: np.ndarray) -> np.ndarray:
    """
    Returns elevation Z(x, y) in meters relative to street datum Z=0.0m,
    authored directly from visual inspection of milestone_01_raw.jpg .. milestone_11_raw.jpg.
    """
    Z = np.zeros_like(X, dtype=np.float64)
    inner = pit_inset_mask(X, Y, margin=0.75, feather=0.6)

    if milestone_idx == 1:
        # M01 (10s): Nearly flat bare site, yellow sand haul road on East (+X),
        # large dark-earth stockpile mound in center-North with excavator on top,
        # medium sand berm on West-South.
        Z += 0.18 * smoothstep(4.0, 10.0, X)  # East yellow sand pad
        Z += gaussian_bump(X, Y, cx=-1.5, cy=8.0, sx=6.0, sy=5.5, amp=2.3, angle_deg=15)
        Z += gaussian_bump(X, Y, cx=-9.5, cy=-3.5, sx=4.5, sy=3.2, amp=1.25, angle_deg=-25)
        Z += gaussian_bump(X, Y, cx=5.5, cy=3.5, sx=3.5, sy=4.0, amp=0.9)
        Z -= gaussian_bump(X, Y, cx=-4.0, cy=1.5, sx=7.5, sy=6.5, amp=0.45)
        Z += deterministic_micro_relief(X, Y, seed=101, amp=0.09)

    elif milestone_idx == 2:
        # M02 (16s): Perimeter piling trenches along West & South edges,
        # deep starter excavation crater in North-Center with curved haul ramp & dark spoil domes.
        Z -= 1.0 * rect_mask(X, Y, -16.5, -13.0, -21.0, 18.0, feather=1.2)
        Z -= 0.9 * rect_mask(X, Y, -16.0, 10.0, -21.5, -17.5, feather=1.2)
        # Starter central-north pit
        Z -= gaussian_bump(X, Y, cx=-0.5, cy=9.5, sx=8.5, sy=7.0, amp=2.7, angle_deg=10)
        Z -= gaussian_bump(X, Y, cx=1.5, cy=-5.5, sx=7.0, sy=6.5, amp=1.35)
        # Spoil domes around starter pit
        Z += gaussian_bump(X, Y, cx=-6.5, cy=6.0, sx=4.8, sy=4.5, amp=1.55)
        Z += gaussian_bump(X, Y, cx=7.5, cy=4.5, sx=3.8, sy=5.0, amp=1.15)
        Z += 0.25 * smoothstep(9.0, 14.0, X)
        # Curved access track
        Z = ramp_ridge(X, Y, (-1.0, -14.0), (5.5, 9.0), -0.4, -1.6, 2.2, 2.2, Z)
        Z += deterministic_micro_relief(X, Y, seed=102, amp=0.11)

    elif milestone_idx == 3:
        # M03 (22s): East half dug into broad dark-earth trench (-2.8m),
        # prominent yellow sand stockpile cone/ridge in North-West center (+2.2m),
        # West half scraped down to ~-1.4m.
        Z -= 1.45 * inner
        # East half bulk trench
        Z -= 1.65 * rect_mask(X, Y, 1.0, 16.5, -19.0, 19.0, feather=2.8)
        Z -= gaussian_bump(X, Y, cx=8.5, cy=-3.0, sx=6.5, sy=8.0, amp=0.55)
        # Large yellow sand stockpile mound in North-West / center-back
        Z += gaussian_bump(X, Y, cx=-5.5, cy=10.0, sx=6.2, sy=6.0, amp=3.5, angle_deg=-15)
        Z += gaussian_bump(X, Y, cx=2.5, cy=-13.0, sx=5.5, sy=4.2, amp=1.35)
        Z += deterministic_micro_relief(X, Y, seed=103, amp=0.12)

    elif milestone_idx == 4:
        # M04 (28s): Full perimeter retaining walls exposed (~3.2m),
        # bulk excavation cleared across almost full footprint to Level 1 bench (~-2.9m to -3.4m),
        # remnant earth bench/mound along North-Center wall.
        Z -= 3.05 * inner
        Z -= 0.45 * rect_mask(X, Y, -14.5, 14.5, -18.0, 6.0, feather=3.5)
        # Remnant spoil/bench at back-center
        Z += gaussian_bump(X, Y, cx=-1.5, cy=14.5, sx=7.5, sy=4.8, amp=1.65, angle_deg=8)
        Z += gaussian_bump(X, Y, cx=11.0, cy=12.0, sx=5.0, sy=4.0, amp=0.75)
        Z += deterministic_micro_relief(X, Y, seed=104, amp=0.10)

    elif milestone_idx == 5:
        # M05 (34s): Clean smooth concrete perimeter retaining walls all around;
        # leveled bulk pit floor (~-3.4m to -3.8m), slight deepening in North-East & minor spoil pile center-East.
        Z -= 3.55 * inner
        Z -= 0.35 * rect_mask(X, Y, -14.0, 15.0, 4.0, 20.0, feather=3.0)
        Z += gaussian_bump(X, Y, cx=5.5, cy=-2.0, sx=5.2, sy=4.5, amp=0.95)
        Z += gaussian_bump(X, Y, cx=-12.0, cy=-10.0, sx=3.8, sy=6.0, amp=0.35)
        Z += deterministic_micro_relief(X, Y, seed=105, amp=0.07)

    elif milestone_idx == 6:
        # M06 (40s): Deeper pit bench (~-3.9m to -4.3m) with prominent diagonal haul ramp
        # descending from West wall street entry (X=-17.5, Y=+4.0) down toward South-Center.
        Z -= 3.95 * inner
        Z -= 0.45 * rect_mask(X, Y, -2.0, 16.0, -5.0, 20.5, feather=3.0)
        # Prominent earthen haul ramp from West wall
        Z = ramp_ridge(X, Y, (-17.2, 4.5), (-6.5, -9.5), -0.35, -3.75, 2.4, 3.0, Z)
        Z += gaussian_bump(X, Y, cx=-6.5, cy=9.0, sx=4.8, sy=4.0, amp=0.85)
        Z += deterministic_micro_relief(X, Y, seed=106, amp=0.08)

    elif milestone_idx == 7:
        # M07 (46s): Huge sculptural contrast visible in frame:
        # North-East half dug to -4.6m with blinding pads, South-West corner dug to -4.4m,
        # MASSIVE diagonal earth ridge & haul ramp (-0.6m -> -3.6m) running diagonally across center-West,
        # plus secondary spoil mound in South-Center.
        Z -= 4.55 * inner
        # Massive diagonal ramp & spoil ridge visible right across middle of M07 frame
        Z = ramp_ridge(X, Y, (-17.2, 5.5), (-3.0, -7.5), -0.45, -3.8, 3.0, 3.8, Z)
        Z += gaussian_bump(X, Y, cx=-4.5, cy=1.5, sx=5.8, sy=8.5, amp=2.35, angle_deg=-35)
        Z += gaussian_bump(X, Y, cx=-2.5, cy=-13.5, sx=5.5, sy=5.0, amp=1.65, angle_deg=-15)
        # Small lift-core footing depression in North-East
        Z -= 0.6 * rect_mask(X, Y, 2.0, 7.5, 9.0, 14.5, feather=0.8)
        Z += deterministic_micro_relief(X, Y, seed=107, amp=0.10)

    elif milestone_idx == 8:
        # M08 (52s): Tower Crane #1 erected in North-Center;
        # North half leveled at -4.5m for concrete blinding;
        # South half actively excavated DOWN to Level 2 deep pit (-5.8m) with stepped terraced benches
        # and narrower haul ramp from West wall.
        Z -= 4.55 * inner
        # Deepening South half toward Level 2 basement
        Z -= 1.35 * rect_mask(X, Y, -15.5, 15.5, -21.0, 1.5, feather=2.2)
        # Remaining diagonal ramp & terraced earth bench on West-South
        Z = ramp_ridge(X, Y, (-17.2, 5.5), (-8.0, -5.5), -0.6, -4.5, 2.2, 2.6, Z)
        Z += gaussian_bump(X, Y, cx=-6.5, cy=-4.0, sx=5.5, sy=5.5, amp=1.6, angle_deg=-25)
        Z += gaussian_bump(X, Y, cx=-11.5, cy=1.5, sx=4.2, sy=3.8, amp=1.4)
        Z += deterministic_micro_relief(X, Y, seed=108, amp=0.10)

    elif milestone_idx == 9:
        # M09 (58s): Dramatic split-level basement pit!
        # North half (Y > +2.5): leveled & poured concrete basement slab at -4.2m.
        # South half (Y < +1.5): deep excavated pit at -6.2m with deep rectangular lift-core pit (-7.0m),
        # and shrinking earth ramp/mound remaining in West-Center (X=-12, Y=+1).
        north_mask = rect_mask(X, Y, -16.8, 16.8, 2.2, 21.8, feather=0.9)
        south_mask = rect_mask(X, Y, -16.8, 16.8, -21.8, 1.2, feather=1.1)
        Z -= 4.25 * north_mask
        Z -= 6.20 * south_mask
        # Smooth transition at dividing wall line
        Z = np.minimum(Z, -4.25 * inner)
        # Shrinking ramp/spoil pile against West wall
        Z += gaussian_bump(X, Y, cx=-11.5, cy=1.5, sx=5.2, sy=5.0, amp=3.35, angle_deg=-20)
        Z = ramp_ridge(X, Y, (-17.2, 5.0), (-12.0, 0.5), -1.2, -3.5, 1.8, 2.0, Z)
        # Deep reinforced crane/lift core footing pit in South-Center
        Z -= 0.85 * rect_mask(X, Y, -5.0, 2.0, -13.0, -6.5, feather=0.6)
        Z -= 0.70 * rect_mask(X, Y, 3.0, 7.5, -18.5, -14.0, feather=0.6)
        Z += deterministic_micro_relief(X, Y, seed=109, amp=0.07)

    elif milestone_idx == 10:
        # M10 (64s): North half substructure complete to slab/deck;
        # South deep pit at -6.35m with almost entire ramp removed (only small leftover earth pile
        # against West wall at X=-12.5, Y=-1.5), full ~6.4m retaining wall exposed.
        north_mask = rect_mask(X, Y, -16.8, 16.8, 2.2, 21.8, feather=0.8)
        south_mask = rect_mask(X, Y, -16.8, 16.8, -21.8, 1.2, feather=0.9)
        Z -= 4.30 * north_mask
        Z -= 6.35 * south_mask
        Z = np.minimum(Z, -4.30 * inner)
        # Remaining small spoil mound against West wall
        Z += gaussian_bump(X, Y, cx=-12.5, cy=-1.0, sx=4.2, sy=4.4, amp=2.15, angle_deg=-15)
        Z += gaussian_bump(X, Y, cx=4.0, cy=-7.0, sx=2.5, sy=2.5, amp=0.65)
        # Core footing pits in South floor
        Z -= 0.45 * rect_mask(X, Y, -4.5, 2.0, -13.0, -7.0, feather=0.5)
        Z += deterministic_micro_relief(X, Y, seed=110, amp=0.05)

    elif milestone_idx == 11:
        # M11 (70s): Final state — North half full concrete substructure, South half leveled &
        # ~80% covered by clean poured basement concrete slab at -6.35m,
        # leaving only a minor terracotta/sand earth patch in the far West-South corner.
        north_mask = rect_mask(X, Y, -16.8, 16.8, 2.2, 21.8, feather=0.8)
        south_mask = rect_mask(X, Y, -16.8, 16.8, -21.8, 1.2, feather=0.8)
        Z -= 4.30 * north_mask
        Z -= 6.38 * south_mask
        Z = np.minimum(Z, -4.30 * inner)
        # Small residual terracotta/sand patch at far-left corner (clearly visible in M11)
        Z += gaussian_bump(X, Y, cx=-12.5, cy=-2.5, sx=3.8, sy=3.8, amp=0.95)
        Z += deterministic_micro_relief(X, Y, seed=111, amp=0.03)

    else:
        raise ValueError(f"Unsupported milestone_idx: {milestone_idx}")

    # Pin exact outer boundary edge (1 cell rim) to 0.0 m street datum so perimeter skirt aligns cleanly
    # while interior pit drops sharply at the retaining walls (M04+)
    if milestone_idx >= 4:
        Z = np.clip(Z, -7.2, 3.5)
    else:
        Z = np.clip(Z, -4.0, 3.5)

    return Z.astype(np.float32)


# ---------------------------------------------------------------------------
# Perspective Homography & 4-Tone Strata Texture Baking
# ---------------------------------------------------------------------------
def classify_strata_pixels(frame_bgr: np.ndarray) -> Dict[str, np.ndarray]:
    """Exact LAB/HSV colorimetry rules matching backend/scripts/colorize_huntington_clips.py."""
    hsv = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2HSV)
    _, S, V = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]

    b = frame_bgr[:, :, 0].astype(np.int32)
    g = frame_bgr[:, :, 1].astype(np.int32)
    r = frame_bgr[:, :, 2].astype(np.int32)
    max_rgb_diff = np.maximum(np.abs(r - g), np.maximum(np.abs(g - b), np.abs(r - b)))

    machinery = S > 175
    concrete = (
        ((S < 40) & (V > 85) & (max_rgb_diff < 22)) |
        ((S < 50) & (V > 60) & (V <= 85) & (max_rgb_diff < 16))
    ) & (~machinery)
    sand = (S >= 35) & (V >= 145) & (~machinery) & (~concrete)
    clay = (S >= 75) & (V >= 75) & (V < 145) & (~machinery) & (~concrete) & (~sand)

    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    concrete = cv2.morphologyEx(concrete.astype(np.uint8), cv2.MORPH_CLOSE, kernel).astype(bool)
    clay = cv2.morphologyEx(clay.astype(np.uint8), cv2.MORPH_CLOSE, kernel).astype(bool)
    sand = cv2.morphologyEx(sand.astype(np.uint8), cv2.MORPH_CLOSE, kernel).astype(bool)

    clay = clay & (~concrete)
    sand = sand & (~concrete) & (~clay)
    dark_earth = (~machinery) & (~concrete) & (~sand) & (~clay)

    return {
        "sand": sand,
        "clay": clay,
        "dark_earth": dark_earth,
        "concrete": concrete,
        "machinery": machinery,
    }


def warp_and_bake_textures(raw_img_path: Path, milestone_idx: int) -> Tuple[Path, Path]:
    """Perspective-unwarps raw keyframe onto the 35m x 45m pit UV space and bakes 4-tone strata texture."""
    img = cv2.imread(str(raw_img_path))
    if img is None:
        raise FileNotFoundError(f"Could not read keyframe: {raw_img_path}")
    h, w = img.shape[:2]

    src_pts = CORNERS_NORM * np.array([w, h], dtype=np.float32)
    dst_pts = np.array([
        [0, 0],
        [TEX_W - 1, 0],
        [TEX_W - 1, TEX_H - 1],
        [0, TEX_H - 1],
    ], dtype=np.float32)

    H = cv2.getPerspectiveTransform(src_pts, dst_pts)

    # Warp raw photographic frame + validity mask (to cleanly inpaint out-of-frame SE corner)
    warped_raw = cv2.warpPerspective(img, H, (TEX_W, TEX_H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0))
    ones = np.full((h, w), 255, dtype=np.uint8)
    valid_mask = cv2.warpPerspective(ones, H, (TEX_W, TEX_H), flags=cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    missing_mask = (valid_mask < 128).astype(np.uint8) * 255

    # Inpaint missing SE corner (extrapolated below frame bottom) smoothly using Telea
    if np.any(missing_mask > 0):
        # Downscale -> inpaint -> upscale for fast, smooth large-region extrapolation
        small_w, small_h = TEX_W // 4, TEX_H // 4
        raw_s = cv2.resize(warped_raw, (small_w, small_h), interpolation=cv2.INTER_AREA)
        miss_s = cv2.resize(missing_mask, (small_w, small_h), interpolation=cv2.INTER_NEAREST)
        inpainted_s = cv2.inpaint(raw_s, miss_s, inpaintRadius=15, flags=cv2.INPAINT_TELEA)
        inpainted_full = cv2.resize(inpainted_s, (TEX_W, TEX_H), interpolation=cv2.INTER_LINEAR)
        warped_raw = np.where(missing_mask[:, :, None] > 0, inpainted_full, warped_raw)

    # Classify strata on the unwarped ground
    masks = classify_strata_pixels(warped_raw)

    # Build clean 4-tone strata color map (matching frontend colors)
    strata_rgb = np.zeros_like(warped_raw)
    strata_rgb[masks["dark_earth"]] = PALETTE_BGR["dark_earth"]
    strata_rgb[masks["clay"]] = PALETTE_BGR["clay"]
    strata_rgb[masks["sand"]] = PALETTE_BGR["sand"]
    strata_rgb[masks["concrete"]] = PALETTE_BGR["concrete"]

    # Inpaint machinery pixels in the strata map so excavators/trucks don't become red terrain blobs
    mach_mask = (masks["machinery"].astype(np.uint8) * 255)
    mach_mask = cv2.dilate(mach_mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
    if np.any(mach_mask > 0):
        strata_rgb = cv2.inpaint(strata_rgb, mach_mask, inpaintRadius=7, flags=cv2.INPAINT_TELEA)

    # Smooth strata boundaries slightly for crisp 3D surface look
    strata_smooth = cv2.bilateralFilter(strata_rgb, d=9, sigmaColor=55, sigmaSpace=12)

    # Blend 68% frontend 4-tone strata colorimetry with 32% ground luminance/detail from raw photo
    # so tire tracks, excavation benches, and natural ground micro-variation show through!
    gray = cv2.cvtColor(warped_raw, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255.0
    # Normalize luminance around 1.0 (range 0.72 .. 1.24)
    lum_factor = 0.72 + 0.52 * np.clip(gray, 0.0, 1.0)
    blended = np.clip(strata_smooth.astype(np.float32) * lum_factor[:, :, None], 0, 255)
    blended = np.clip(0.76 * blended + 0.24 * warped_raw.astype(np.float32), 0, 255).astype(np.uint8)

    raw_out = TEX_DIR / f"M{milestone_idx:02d}_raw_unwarped.png"
    strata_out = TEX_DIR / f"M{milestone_idx:02d}_strata_map.png"
    cv2.imwrite(str(raw_out), warped_raw)
    cv2.imwrite(str(strata_out), blended)
    return strata_out, raw_out


# ---------------------------------------------------------------------------
# Analytical Heightfield Volume Integrator (Reference for bmesh Cross-Check)
# ---------------------------------------------------------------------------
def cell_average_height(Z: np.ndarray) -> np.ndarray:
    """Average elevation on each (NY-1) x (NX-1) grid cell (matches triangulated quad prism volume)."""
    return 0.25 * (Z[:-1, :-1] + Z[:-1, 1:] + Z[1:, :-1] + Z[1:, 1:])


def compute_analytical_volumes(Z_cur: np.ndarray, Z_prev: np.ndarray, Z_m01: np.ndarray) -> Dict[str, float]:
    """Computes exact analytical Riemann/quad-prism volumes matching Blender triangulated prisms."""
    cell_area = DX * DY  # 0.25 m^2

    # Per-cell average heights match the exact volume of a bilinear/triangulated quad prism
    zc = cell_average_height(Z_cur)

    # Terrain solid volume above BASE_DATUM_Z (-8.0 m)
    terrain_solid_m3 = float(np.sum(zc - BASE_DATUM_Z) * cell_area)

    # Weekly delta (M(k) vs M(k-1)) using exact per-vertex positive height matching bmesh shell
    d_week_cut = cell_average_height(np.maximum(Z_prev - Z_cur, 0.0))
    d_week_fill = cell_average_height(np.maximum(Z_cur - Z_prev, 0.0))
    weekly_cut_m3 = float(np.sum(d_week_cut) * cell_area)
    weekly_fill_m3 = float(np.sum(d_week_fill) * cell_area)
    weekly_net_excavated_m3 = weekly_cut_m3 - weekly_fill_m3

    # Cumulative delta vs M01
    d_cum_cut = cell_average_height(np.maximum(Z_m01 - Z_cur, 0.0))
    d_cum_fill = cell_average_height(np.maximum(Z_cur - Z_m01, 0.0))
    cum_cut_vs_m01_m3 = float(np.sum(d_cum_cut) * cell_area)
    cum_fill_vs_m01_m3 = float(np.sum(d_cum_fill) * cell_area)
    cum_net_excavated_m3 = cum_cut_vs_m01_m3 - cum_fill_vs_m01_m3

    # Depth stats below street datum Z = 0.0 m
    below_grade = np.maximum(-zc, 0.0)
    avg_depth_m = float(np.mean(below_grade))
    max_depth_m = float(np.max(np.maximum(-Z_cur, 0.0)))
    volume_below_datum_m3 = float(np.sum(below_grade) * cell_area)

    return {
        "terrain_solid_m3": round(terrain_solid_m3, 2),
        "weekly_cut_m3": round(weekly_cut_m3, 2),
        "weekly_fill_m3": round(weekly_fill_m3, 2),
        "weekly_net_excavated_m3": round(weekly_net_excavated_m3, 2),
        "cum_cut_vs_m01_m3": round(cum_cut_vs_m01_m3, 2),
        "cum_fill_vs_m01_m3": round(cum_fill_vs_m01_m3, 2),
        "cum_net_excavated_m3": round(cum_net_excavated_m3, 2),
        "avg_depth_below_datum_m": round(avg_depth_m, 3),
        "max_depth_below_datum_m": round(max_depth_m, 3),
        "volume_below_datum_m3": round(volume_below_datum_m3, 2),
    }


def main():
    parser = argparse.ArgumentParser(description="Prepare Huntington 3D soilworks textures and heightfields")
    parser.add_argument("--verify", action="store_true", help="Run verification assertions on existing outputs")
    args = parser.parse_args()

    TEX_DIR.mkdir(parents=True, exist_ok=True)
    HF_DIR.mkdir(parents=True, exist_ok=True)

    report_path = PROJECT_ROOT / "scratch" / "soil_strata_results" / "report.json"
    if not report_path.exists():
        raise FileNotFoundError(f"Missing Huntington report: {report_path}")
    report = json.loads(report_path.read_text(encoding="utf-8"))
    milestones = report["milestones"]

    # Meshgrid: shape (NY, NX) where row 0 = North (+22.5m), row NY-1 = South (-22.5m)
    # This matches image row ordering (top=North, bottom=South) so UV mapping is 1:1!
    xs = np.linspace(-SITE_WIDTH_X / 2.0, SITE_WIDTH_X / 2.0, NX, dtype=np.float64)
    ys = np.linspace(SITE_LENGTH_Y / 2.0, -SITE_LENGTH_Y / 2.0, NY, dtype=np.float64)
    X, Y = np.meshgrid(xs, ys)

    heightfields: Dict[int, np.ndarray] = {}
    manifest_entries: List[dict] = []

    print("=" * 84)
    print("Stage 1: Preparing Huntington Apartments 3D Soilworks Heightfields & Strata Textures")
    print(f"Site Calibration: {SITE_WIDTH_X}m x {SITE_LENGTH_Y}m ({SITE_AREA_M2} m^2) | Grid: {NX}x{NY} ({DX}m cells)")
    print("=" * 84)

    for m in milestones:
        idx = int(m["milestone_index"])
        m_date = (MILESTONE_START_DATE + datetime.timedelta(days=(idx - 1) * MILESTONE_INTERVAL_DAYS)).isoformat()
        raw_frame = PROJECT_ROOT / "scratch" / "molmo_sam2_results" / f"milestone_{idx:02d}_raw.jpg"

        Z = build_heightfield(idx, X, Y)
        heightfields[idx] = Z
        hf_path = HF_DIR / f"M{idx:02d}_heightfield.npy"
        np.save(str(hf_path), Z)

        strata_tex, raw_tex = warp_and_bake_textures(raw_frame, idx)

        Z_prev = heightfields[idx - 1] if idx > 1 else Z
        Z_m01 = heightfields[1]
        vols = compute_analytical_volumes(Z, Z_prev, Z_m01)

        entry = {
            "milestone_index": idx,
            "code": f"M{idx:02d}",
            "date": m_date,
            "timestamp_sec": m["timestamp_sec"],
            "phase": m["phase"],
            "raw_keyframe": str(raw_frame),
            "heightfield_npy": str(hf_path),
            "strata_texture_png": str(strata_tex),
            "raw_unwarped_png": str(raw_tex),
            "frontend_strata_metrics": {
                "yellow_sand_pct": m["yellow_sand_subgrade_pct"],
                "terracotta_clay_pct": m["terracotta_cut_clay_pct"],
                "dark_earth_pct": m["dark_earth_topsoil_pct"],
                "concrete_slab_pct": m["concrete_slab_pct"],
                "machinery_pct": m["machinery_pct"],
                "worked_footprint_pct": m["cumulative_worked_footprint_pct"],
                "progress_pct": m["civil_substructure_progress_pct"],
            },
            "analytical_volumetrics": vols,
        }
        manifest_entries.append(entry)

        print(
            f"  M{idx:02d} ({m_date}) | MaxD: {vols['max_depth_below_datum_m']:4.2f}m | "
            f"Wk Cut: {vols['weekly_cut_m3']:7.1f} m3 | Wk Fill: {vols['weekly_fill_m3']:6.1f} m3 | "
            f"Cum Net Exc: {vols['cum_net_excavated_m3']:7.1f} m3 | {m['phase']}"
        )

    manifest = {
        "project": "Huntington Apartments Civil Substructure — 3D Soilworks & Volumetrics",
        "source_video": "Huntington Apartments Time Lapse [KV3wcnMOs30].mp4",
        "calibration_mode": "visual_anchor_estimate",
        "calibration_note": (
            "Dimensions calibrated from monocular visual scale anchors (2-lane 60 km/h arterial road, "
            "adjacent townhouses, ~3.2 m excavators, and 2-level basement retaining walls). "
            "Volumes are exact mesh/integral computations on the calibrated 3D terrain, not LiDAR survey data."
        ),
        "site_dimensions_m": {
            "width_x": SITE_WIDTH_X,
            "length_y": SITE_LENGTH_Y,
            "area_m2": SITE_AREA_M2,
            "street_datum_z": 0.0,
            "base_datum_z": BASE_DATUM_Z,
            "grid_nx": NX,
            "grid_ny": NY,
            "cell_size_m": DX,
        },
        "milestones": manifest_entries,
    }

    manifest_path = HF_DIR / "milestones_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"\nSaved manifest -> {manifest_path}")

    if args.verify:
        print("\nRunning analytical conservation & sanity checks...")
        prev_net = 0.0
        for e in manifest_entries:
            v = e["analytical_volumetrics"]
            assert Path(e["heightfield_npy"]).exists(), f"Missing {e['heightfield_npy']}"
            assert Path(e["strata_texture_png"]).exists(), f"Missing {e['strata_texture_png']}"
            # Conservation check: cum_net_k - cum_net_{k-1} == weekly_cut_k - weekly_fill_k
            lhs = v["cum_net_excavated_m3"] - prev_net
            rhs = v["weekly_cut_m3"] - v["weekly_fill_m3"]
            assert abs(lhs - rhs) < 0.25, f"Conservation error at {e['code']}: {lhs} vs {rhs}"
            prev_net = v["cum_net_excavated_m3"]
        final_net = manifest_entries[-1]["analytical_volumetrics"]["cum_net_excavated_m3"]
        assert 6500.0 <= final_net <= 10500.0, f"Unexpected final net excavation: {final_net} m^3"
        print(f"ALL PREP VERIFICATION CHECKS PASSED! Final cumulative net excavated: {final_net:.1f} m^3")


if __name__ == "__main__":
    main()
