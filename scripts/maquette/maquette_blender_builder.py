"""
Blender 5.0.1 Clean Earthworks Maquette Builder (v3 — Pure Minimalist + Pinhole-Filled Cut/Fill)
------------------------------------------------------------------------------------------------
Builds a clean, glTF-native earthworks model anchored 100% in the real CCTV video-frame color
distribution measured by `classify_frame()` (zero arena cage, zero floating plaque, zero contour lines):

  00_Site_Context             - Clean thin 0m Datum_Curb_* rim + interior DepthRuler_Pole & DepthTick_*
                                (shown in Site/Terrain mode; hidden in Weekly Cut / Fill focus mode)
  01_Soilworks_Terrain        - Watertight carved earth block (`MoGe2_Terrain_MXX`):
                                  * Untinted raw CCTV video frame on pit floor
                                  * `classify_frame()` natural earth strata cutaway skirt + 1m/2m grooves
  02_Shoring_RetainingWalls   - Perimeter concrete shoring walls matched to `classify_frame()` concrete RGB
  03_Volumetric_Delta_Weekly  - Watertight 100% OPAQUE hole-filled & boundary-smoothed earth chunks:
                                  * `Weekly_Cut_Removed_MXX`: untinted M(k-1) CCTV photo top/bottom,
                                    `classify_frame()` natural earth vertical thickness walls
                                  * `Weekly_Fill_Stockpile_MXX`: untinted M(k) CCTV photo top/bottom,
                                    `classify_frame()` natural earth vertical thickness walls
                                (Displayed solo in Three.js alongside the Three.js 3D double-arrow depth bar!)
"""
from __future__ import annotations

from collections import deque
import json
import math
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import bmesh
import bpy
import numpy as np
from mathutils import Euler, Vector

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

PROJECT_ROOT = SCRIPTS_DIR.parents[1]
HUNTINGTON_ROOT = PROJECT_ROOT / "blender_soilworks" / "huntington"
HF_DIR = HUNTINGTON_ROOT / "heightfields"


def clear_scene_clean() -> None:
    if bpy.context.active_object and bpy.context.active_object.mode != "OBJECT":
        try:
            bpy.ops.object.mode_set(mode="OBJECT")
        except Exception:
            pass
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    for col in list(bpy.data.collections):
        bpy.data.collections.remove(col)
    for block in (
        bpy.data.meshes,
        bpy.data.materials,
        bpy.data.lights,
        bpy.data.cameras,
        bpy.data.curves,
        bpy.data.images,
    ):
        for item in list(block):
            if item.users == 0:
                block.remove(item)


def get_or_create_collection(name: str) -> bpy.types.Collection:
    col = bpy.data.collections.get(name)
    if col is None:
        col = bpy.data.collections.new(name)
        bpy.context.scene.collection.children.link(col)
    return col


def link_to_collection(obj: bpy.types.Object, col: bpy.types.Collection) -> None:
    for c in list(obj.users_collection):
        c.objects.unlink(obj)
    col.objects.link(obj)


def _principled(mat: bpy.types.Material):
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is None:
        bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
        out = next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL"), None)
        if out is None:
            out = nt.nodes.new("ShaderNodeOutputMaterial")
        nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return bsdf


def _set_input(bsdf, names: Tuple[str, ...], val) -> None:
    for nm in names:
        if nm in bsdf.inputs:
            bsdf.inputs[nm].default_value = val
            return


def _srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def rgb255_to_linear_rgba(rgb: Tuple[int, int, int], alpha: float = 1.0) -> Tuple[float, float, float, float]:
    return (
        _srgb_to_linear(rgb[0] / 255.0),
        _srgb_to_linear(rgb[1] / 255.0),
        _srgb_to_linear(rgb[2] / 255.0),
        alpha,
    )


def make_pbr_mat(
    name: str,
    rgba: Tuple[float, float, float, float],
    roughness: float = 0.65,
    metallic: float = 0.0,
    emission_rgba: Optional[Tuple[float, float, float, float]] = None,
    emission_strength: float = 0.0,
) -> bpy.types.Material:
    mat = bpy.data.materials.new(name)
    bsdf = _principled(mat)
    _set_input(bsdf, ("Base Color",), rgba)
    _set_input(bsdf, ("Roughness",), roughness)
    _set_input(bsdf, ("Metallic",), metallic)
    if emission_rgba is not None and emission_strength > 0.0:
        _set_input(bsdf, ("Emission Color", "Emission"), emission_rgba)
        _set_input(bsdf, ("Emission Strength",), emission_strength)
    mat.diffuse_color = rgba
    return mat


def make_image_pbr_mat(
    name: str,
    image_path: Path,
    roughness: float = 0.88,
    specular: float = 0.08,
) -> bpy.types.Material:
    mat = bpy.data.materials.new(name)
    bsdf = _principled(mat)
    nt = mat.node_tree

    img = bpy.data.images.load(str(image_path), check_existing=True)
    img.pack()

    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = img
    tex.extension = "EXTEND"
    tex.location = (-380, 140)
    nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])

    _set_input(bsdf, ("Roughness",), roughness)
    _set_input(bsdf, ("Specular IOR Level", "Specular"), specular)
    return mat


def make_box(
    name: str,
    center: Tuple[float, float, float],
    size: Tuple[float, float, float],
    mat: bpy.types.Material,
    col: bpy.types.Collection,
) -> bpy.types.Object:
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co.x = v.co.x * size[0] + center[0]
        v.co.y = v.co.y * size[1] + center[1]
        v.co.z = v.co.z * size[2] + center[2]
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    vol = float(bm.calc_volume(signed=False))
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    obj.data.materials.append(mat)
    obj["volume_m3"] = round(vol, 2)
    link_to_collection(obj, col)
    return obj


# ---------------------------------------------------------------------------
# 1. Minimal Site-Mode Context (Clean 0m Datum Curb + Interior NW Depth Pole)
#    No arena cage, no rails, no corner blades, no plaque!
# ---------------------------------------------------------------------------
def build_minimal_site_context(
    site_w: float,
    site_l: float,
    base_z: float,
    col: bpy.types.Collection,
) -> None:
    hw, hl = site_w / 2.0, site_l / 2.0
    mat_curb = make_pbr_mat("Mat_Maquette_DatumCurb", (0.20, 0.22, 0.25, 1.0), roughness=0.52)
    curb_w = 0.36
    make_box("Datum_Curb_North", (0.0, hl - 0.18, 0.10), (site_w + 0.08, curb_w, 0.20), mat_curb, col)
    make_box("Datum_Curb_South", (0.0, -hl + 0.18, 0.10), (site_w + 0.08, curb_w, 0.20), mat_curb, col)
    make_box("Datum_Curb_West", (-hw + 0.18, 0.0, 0.10), (curb_w, site_l, 0.20), mat_curb, col)
    make_box("Datum_Curb_East", (hw - 0.18, 0.0, 0.10), (curb_w, site_l, 0.20), mat_curb, col)

    # Interior NW depth ruler pole (flush inside inner retaining walls for Site mode & StageViewer)
    mat_ruler = make_pbr_mat(
        "Mat_Ruler_Metal",
        (0.85, 0.72, 0.16, 1.0),
        roughness=0.40,
        emission_rgba=(0.85, 0.72, 0.16, 1.0),
        emission_strength=0.14,
    )
    px = -hw + 2.00
    py = hl - 2.00
    total_h = abs(base_z)
    make_box("DepthRuler_Pole", (px, py, base_z / 2.0), (0.20, 0.20, total_h + 0.2), mat_ruler, col)
    for z_tick in range(0, int(round(total_h)) + 1, 2):
        make_box(f"DepthTick_{z_tick}m", (px + 0.65, py, -float(z_tick)), (1.30, 0.14, 0.12), mat_ruler, col)


# ---------------------------------------------------------------------------
# 2. Carved Earth Block (Untinted CCTV Pit Floor + classify_frame() Cutaway Skirt)
# ---------------------------------------------------------------------------
def build_maquette_terrain_solid(
    name: str,
    Z: np.ndarray,
    site_w: float,
    site_l: float,
    base_z: float,
    mat_top_photo: bpy.types.Material,
    mat_cutaway_earth: bpy.types.Material,
    mat_bottom: bpy.types.Material,
    col: bpy.types.Collection,
) -> Tuple[bpy.types.Object, float, int]:
    ny, nx = Z.shape
    xs = np.linspace(-site_w / 2.0, site_w / 2.0, nx)
    ys = np.linspace(site_l / 2.0, -site_l / 2.0, ny)
    depth_span = max(abs(base_z), 1e-4)

    bm = bmesh.new()
    uv_layer = bm.loops.layers.uv.new("UVMap")

    top_verts = [[None] * nx for _ in range(ny)]
    bot_verts = [[None] * nx for _ in range(ny)]
    for r in range(ny):
        for c in range(nx):
            x, y = float(xs[c]), float(ys[r])
            top_verts[r][c] = bm.verts.new((x, y, float(Z[r, c])))
            bot_verts[r][c] = bm.verts.new((x, y, float(base_z)))

    bm.verts.ensure_lookup_table()

    for r in range(ny - 1):
        v0 = 1.0 - r / (ny - 1)
        v1 = 1.0 - (r + 1) / (ny - 1)
        for c in range(nx - 1):
            u0 = c / (nx - 1)
            u1 = (c + 1) / (nx - 1)
            f = bm.faces.new((top_verts[r + 1][c], top_verts[r + 1][c + 1], top_verts[r][c + 1], top_verts[r][c]))
            f.material_index = 0
            f.smooth = True
            for loop, uv in zip(f.loops, [(u0, v1), (u1, v1), (u1, v0), (u0, v0)]):
                loop[uv_layer].uv = uv

    for r in range(ny - 1):
        for c in range(nx - 1):
            f = bm.faces.new((bot_verts[r][c], bot_verts[r][c + 1], bot_verts[r + 1][c + 1], bot_verts[r + 1][c]))
            f.material_index = 2

    def z_to_v(z_val: float) -> float:
        return float(np.clip((z_val - base_z) / depth_span, 0.0, 1.0))

    for c in range(nx - 1):
        u_r, u_l = 1.0 - c / (nx - 1), 1.0 - (c + 1) / (nx - 1)
        vt0, vt1 = z_to_v(float(Z[0, c])), z_to_v(float(Z[0, c + 1]))
        f = bm.faces.new((top_verts[0][c], top_verts[0][c + 1], bot_verts[0][c + 1], bot_verts[0][c]))
        f.material_index = 1
        for loop, uv in zip(f.loops, [(u_r, vt0), (u_l, vt1), (u_l, 0.0), (u_r, 0.0)]):
            loop[uv_layer].uv = uv

    for c in range(nx - 1):
        u0, u1 = c / (nx - 1), (c + 1) / (nx - 1)
        vt0, vt1 = z_to_v(float(Z[ny - 1, c])), z_to_v(float(Z[ny - 1, c + 1]))
        f = bm.faces.new((top_verts[ny - 1][c + 1], top_verts[ny - 1][c], bot_verts[ny - 1][c], bot_verts[ny - 1][c + 1]))
        f.material_index = 1
        for loop, uv in zip(f.loops, [(u1, vt1), (u0, vt0), (u0, 0.0), (u1, 0.0)]):
            loop[uv_layer].uv = uv

    for r in range(ny - 1):
        u0, u1 = r / (ny - 1), (r + 1) / (ny - 1)
        vt0, vt1 = z_to_v(float(Z[r, 0])), z_to_v(float(Z[r + 1, 0]))
        f = bm.faces.new((top_verts[r + 1][0], top_verts[r][0], bot_verts[r][0], bot_verts[r + 1][0]))
        f.material_index = 1
        for loop, uv in zip(f.loops, [(u1, vt1), (u0, vt0), (u0, 0.0), (u1, 0.0)]):
            loop[uv_layer].uv = uv

    for r in range(ny - 1):
        u_r, u_l = 1.0 - r / (ny - 1), 1.0 - (r + 1) / (ny - 1)
        vt0, vt1 = z_to_v(float(Z[r, nx - 1])), z_to_v(float(Z[r + 1, nx - 1]))
        f = bm.faces.new((top_verts[r][nx - 1], top_verts[r + 1][nx - 1], bot_verts[r + 1][nx - 1], bot_verts[r][nx - 1]))
        f.material_index = 1
        for loop, uv in zip(f.loops, [(u_r, vt0), (u_l, vt1), (u_l, 0.0), (u_r, 0.0)]):
            loop[uv_layer].uv = uv

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.edges.ensure_lookup_table()
    non_manifold = sum(1 for e in bm.edges if not e.is_manifold)
    volume_m3 = float(bm.calc_volume(signed=False))

    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()

    obj = bpy.data.objects.new(name, mesh)
    obj.data.materials.append(mat_top_photo)
    obj.data.materials.append(mat_cutaway_earth)
    obj.data.materials.append(mat_bottom)
    obj["volume_m3"] = round(volume_m3, 2)
    obj["non_manifold_edges"] = non_manifold
    link_to_collection(obj, col)
    return obj, volume_m3, non_manifold


# ---------------------------------------------------------------------------
# 3. Missing-Patch Hole Filling, Stray-Island Pruning & Smooth Boundary Cleanup
#    (Pure NumPy + BFS — zero cv2 dependency inside Blender Python!)
# ---------------------------------------------------------------------------
def _connected_components_4(mask: np.ndarray) -> List[List[Tuple[int, int]]]:
    rows, cols = mask.shape
    visited = np.zeros_like(mask, dtype=bool)
    comps: List[List[Tuple[int, int]]] = []
    for r in range(rows):
        for c in range(cols):
            if not mask[r, c] or visited[r, c]:
                continue
            q = deque([(r, c)])
            visited[r, c] = True
            comp: List[Tuple[int, int]] = []
            while q:
                cr, cc = q.popleft()
                comp.append((cr, cc))
                for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                    nr, nc = cr + dr, cc + dc
                    if 0 <= nr < rows and 0 <= nc < cols and mask[nr, nc] and not visited[nr, nc]:
                        visited[nr, nc] = True
                        q.append((nr, nc))
            comps.append(comp)
    return comps


def _remove_diagonal_pinches(mask: np.ndarray, cell_diff: np.ndarray) -> np.ndarray:
    m = mask.copy()
    rows, cols = m.shape
    for _ in range(12):
        changed = False
        for r in range(rows - 1):
            for c in range(cols - 1):
                a, b = m[r, c], m[r, c + 1]
                d, e = m[r + 1, c], m[r + 1, c + 1]
                if a and e and (not b) and (not d):
                    if cell_diff[r, c + 1] >= cell_diff[r + 1, c]:
                        m[r, c + 1] = True
                    else:
                        m[r + 1, c] = True
                    changed = True
                elif b and d and (not a) and (not e):
                    if cell_diff[r, c] >= cell_diff[r + 1, c + 1]:
                        m[r, c] = True
                    else:
                        m[r + 1, c + 1] = True
                    changed = True
        if not changed:
            break
    return m


def _clean_delta_mask_and_heights(
    Z_upper: np.ndarray,
    Z_lower: np.ndarray,
    min_cell_height: float = 0.02,
    max_hole_cells: int = 30,
    min_island_cells: int = 16,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, dict]:
    """
    Cleans missing patches on the weekly Cut/Fill solid without fabricating volume in
    the large opposing Fill/Cut zone:
      1. Morphological 3x3 single-cell notch smoothing (fills 1-cell bay notches & drops 1-cell spikes).
      2. Fills ALL small gap/pinhole connected components <= max_hole_cells (e.g. <= 30 cells).
      3. Prunes tiny detached floating fragments < min_island_cells (e.g. < 16 cells).
      4. Smoothly interpolates positive thickness across newly filled pinhole vertices so
         the solid has continuous, natural thickness with zero zero-height pinches.
    """
    H_vert = np.maximum(Z_upper - Z_lower, 0.0)
    H_cell = 0.25 * (H_vert[:-1, :-1] + H_vert[:-1, 1:] + H_vert[1:, :-1] + H_vert[1:, 1:])
    raw_active = H_cell >= min_cell_height
    if not np.any(raw_active):
        return raw_active, Z_upper.copy(), Z_lower.copy(), {"holes_filled": 0, "islands_pruned": 0}

    active = raw_active.copy()
    nr, nc = active.shape

    # Step 1: Fill small gap/pinhole regions <= max_hole_cells (cleans all 1..16-cell pinholes!)
    holes_filled = 0
    for comp in _connected_components_4(~active):
        if len(comp) <= max_hole_cells:
            for r, c in comp:
                active[r, c] = True
            holes_filled += 1

    # Step 2: Gentle 1-pass majority-of-4-neighbors notch clean (fills 3-sided tiny notches)
    padded = np.pad(active, 1, mode="edge")
    nbr4 = (
        padded[:-2, 1:-1].astype(np.int32)
        + padded[2:, 1:-1].astype(np.int32)
        + padded[1:-1, :-2].astype(np.int32)
        + padded[1:-1, 2:].astype(np.int32)
    )
    active = active | (nbr4 >= 3)

    # Re-fill any tiny enclosed hole created by notch clean
    for comp in _connected_components_4(~active):
        if len(comp) <= max_hole_cells:
            for r, c in comp:
                active[r, c] = True
            holes_filled += 1

    # Step 2b: Morphological opening (2-cell erode then 2-cell dilate) to cleanly remove narrow 1-2 cell
    # wall-edge strips/whiskers without altering the main sculpted body!
    def _erode4(m: np.ndarray) -> np.ndarray:
        p = np.pad(m, 1, mode="constant", constant_values=False)
        return m & p[:-2, 1:-1] & p[2:, 1:-1] & p[1:-1, :-2] & p[1:-1, 2:]

    def _dilate4(m: np.ndarray) -> np.ndarray:
        p = np.pad(m, 1, mode="constant", constant_values=False)
        return m | p[:-2, 1:-1] | p[2:, 1:-1] | p[1:-1, :-2] | p[1:-1, 2:]

    opened = _dilate4(_dilate4(_erode4(_erode4(active))))
    if np.any(opened):
        # Restore outer-perimeter contact where the main body actually reaches the site wall
        active = opened | (active & _dilate4(opened))
        # Re-fill any tiny enclosed hole created by opening
        for comp in _connected_components_4(~active):
            if len(comp) <= max_hole_cells:
                for r, c in comp:
                    active[r, c] = True

    # Step 3: Drop tiny detached floating fragments (< min_island_cells), keeping main body
    islands_pruned = 0
    island_comps = _connected_components_4(active)
    max_island = max((len(c) for c in island_comps), default=0)
    keep_thresh = min(min_island_cells, max(4, max_island // 4))
    for comp in island_comps:
        if len(comp) < keep_thresh:
            for r, c in comp:
                active[r, c] = False
            islands_pruned += 1

    if not np.any(active):
        return active, Z_upper.copy(), Z_lower.copy(), {"holes_filled": holes_filled, "islands_pruned": islands_pruned}

    active = _remove_diagonal_pinches(active, H_cell)

    # Step 4: Smoothly interpolate positive thickness across filled pinhole vertices
    Z_top = np.maximum(Z_upper, Z_lower).copy()
    Z_bot = Z_lower.copy()
    thick = np.maximum(Z_top - Z_bot, 0.0)

    # Vertices touched by any active cell
    vert_active = np.zeros_like(Z_upper, dtype=bool)
    vert_active[:-1, :-1] |= active
    vert_active[:-1, 1:] |= active
    vert_active[1:, :-1] |= active
    vert_active[1:, 1:] |= active

    # Iteratively fill thin/zero vertices inside newly filled holes from valid neighbors
    valid_thick = vert_active & (thick >= 0.05)
    need_fill = vert_active & (~valid_thick)
    if np.any(need_fill) and np.any(valid_thick):
        t_work = thick.copy()
        v_work = valid_thick.copy()
        for _ in range(12):
            if not np.any(need_fill):
                break
            sum_t = np.zeros_like(t_work)
            cnt_t = np.zeros_like(t_work)
            for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)):
                t_sh = np.roll(np.roll(t_work, dr, axis=0), dc, axis=1)
                v_sh = np.roll(np.roll(v_work, dr, axis=0), dc, axis=1)
                sum_t += np.where(v_sh, t_sh, 0.0)
                cnt_t += v_sh.astype(np.float64)
            can_fill = need_fill & (cnt_t > 0)
            if not np.any(can_fill):
                break
            t_work[can_fill] = np.maximum(0.05, sum_t[can_fill] / cnt_t[can_fill])
            v_work[can_fill] = True
            need_fill[can_fill] = False
        Z_bot = np.where(vert_active, Z_top - np.maximum(t_work, 0.04), Z_bot)

    return active, Z_top, Z_bot, {"holes_filled": holes_filled, "islands_pruned": islands_pruned}


def build_solid_earth_delta_block(
    name: str,
    Z_upper: np.ndarray,
    Z_lower: np.ndarray,
    site_w: float,
    site_l: float,
    base_z: float,
    mat_top_photo: bpy.types.Material,
    mat_side_earth: bpy.types.Material,
    col: bpy.types.Collection,
    min_cell_height: float = 0.02,
    z_visual_offset: float = 0.02,
    min_vol_m3: float = 5.0,
) -> Tuple[Optional[bpy.types.Object], float, int, dict]:
    """
    Watertight 100% OPAQUE hole-filled & boundary-smoothed weekly Cut/Fill solid:
      - Zero contour lines, zero arena cage
      - Top & bottom faces (mat 0): 100% untinted raw CCTV video frame
      - Vertical thickness walls (mat 1): `classify_frame()` natural earth strata
    """
    ny, nx = Z_upper.shape
    xs = np.linspace(-site_w / 2.0, site_w / 2.0, nx)
    ys = np.linspace(site_l / 2.0, -site_l / 2.0, ny)
    hw, hl = site_w / 2.0, site_l / 2.0
    depth_span = max(abs(base_z), 1e-4)

    active, Z_top_clean, Z_bot_clean, clean_stats = _clean_delta_mask_and_heights(
        Z_upper, Z_lower, min_cell_height=min_cell_height
    )
    if not np.any(active):
        return None, 0.0, 0, clean_stats

    nr, nc = active.shape
    Z_top_eff = Z_top_clean + z_visual_offset
    Z_bot_eff = Z_bot_clean + z_visual_offset
    Z_top_eff = np.maximum(Z_top_eff, Z_bot_eff + 0.02)

    # Precompute smooth 2D (X, Y) coordinates for interior boundary vertices to remove staircase jagging
    X_grid, Y_grid = np.meshgrid(xs, ys)
    X_smooth = X_grid.copy()
    Y_smooth = Y_grid.copy()

    # Identify boundary edges of the active region and build adjacency for interior boundary vertices
    b_adj: Dict[Tuple[int, int], set] = {}

    def _add_bedge(a: Tuple[int, int], b: Tuple[int, int]):
        b_adj.setdefault(a, set()).add(b)
        b_adj.setdefault(b, set()).add(a)

    for r in range(nr):
        for c in range(nc):
            if not active[r, c]:
                continue
            if r == 0 or not active[r - 1, c]:
                _add_bedge((r, c), (r, c + 1))
            if r == nr - 1 or not active[r + 1, c]:
                _add_bedge((r + 1, c), (r + 1, c + 1))
            if c == 0 or not active[r, c - 1]:
                _add_bedge((r, c), (r + 1, c))
            if c == nc - 1 or not active[r, c + 1]:
                _add_bedge((r, c + 1), (r + 1, c + 1))

    # 2 passes of gentle tangential Laplacian smoothing strictly on non-outer-rim boundary vertices
    for _ in range(2):
        X_next = X_smooth.copy()
        Y_next = Y_smooth.copy()
        for (vr, vc), nbrs in b_adj.items():
            # Keep vertices on the outer site perimeter pinned crisp & straight
            if vr == 0 or vr == ny - 1 or vc == 0 or vc == nx - 1:
                continue
            if len(nbrs) == 2:
                mx = sum(X_smooth[nr_, nc_] for nr_, nc_ in nbrs) / 2.0
                my = sum(Y_smooth[nr_, nc_] for nr_, nc_ in nbrs) / 2.0
                X_next[vr, vc] = 0.55 * X_smooth[vr, vc] + 0.45 * mx
                Y_next[vr, vc] = 0.55 * Y_smooth[vr, vc] + 0.45 * my
        X_smooth, Y_smooth = X_next, Y_next

    bm = bmesh.new()
    uv_layer = bm.loops.layers.uv.new("UVMap")
    top_v: Dict[Tuple[int, int], bmesh.types.BMVert] = {}
    bot_v: Dict[Tuple[int, int], bmesh.types.BMVert] = {}

    def get_tv(r: int, c: int):
        key = (r, c)
        if key not in top_v:
            top_v[key] = bm.verts.new((float(X_smooth[r, c]), float(Y_smooth[r, c]), float(Z_top_eff[r, c])))
        return top_v[key]

    def get_bv(r: int, c: int):
        key = (r, c)
        if key not in bot_v:
            bot_v[key] = bm.verts.new((float(X_smooth[r, c]), float(Y_smooth[r, c]), float(Z_bot_eff[r, c])))
        return bot_v[key]

    def xy_to_uv(r: int, c: int) -> Tuple[float, float]:
        u = float(np.clip((X_smooth[r, c] + hw) / site_w, 0.0, 1.0))
        v = float(np.clip((Y_smooth[r, c] + hl) / site_l, 0.0, 1.0))
        return (u, v)

    def z_to_v(z_val: float) -> float:
        return float(np.clip((z_val - base_z) / depth_span, 0.0, 1.0))

    def add_side_wall(tv0, tv1, bv1, bv0, u_a, u_b):
        f = bm.faces.new((tv0, tv1, bv1, bv0))
        f.material_index = 1
        uvs = [
            (u_a, z_to_v(tv0.co.z)),
            (u_b, z_to_v(tv1.co.z)),
            (u_b, z_to_v(bv1.co.z)),
            (u_a, z_to_v(bv0.co.z)),
        ]
        for loop, uv in zip(f.loops, uvs):
            loop[uv_layer].uv = uv

    for r in range(nr):
        v0 = 1.0 - r / (ny - 1)
        v1 = 1.0 - (r + 1) / (ny - 1)
        for c in range(nc):
            if not active[r, c]:
                continue
            u0 = c / (nx - 1)
            u1 = (c + 1) / (nx - 1)

            f_top = bm.faces.new((get_tv(r + 1, c), get_tv(r + 1, c + 1), get_tv(r, c + 1), get_tv(r, c)))
            f_top.material_index = 0
            f_top.smooth = True
            for loop, uv in zip(f_top.loops, [xy_to_uv(r + 1, c), xy_to_uv(r + 1, c + 1), xy_to_uv(r, c + 1), xy_to_uv(r, c)]):
                loop[uv_layer].uv = uv

            f_bot = bm.faces.new((get_bv(r, c), get_bv(r, c + 1), get_bv(r + 1, c + 1), get_bv(r + 1, c)))
            f_bot.material_index = 0
            f_bot.smooth = True
            for loop, uv in zip(f_bot.loops, [xy_to_uv(r, c), xy_to_uv(r, c + 1), xy_to_uv(r + 1, c + 1), xy_to_uv(r + 1, c)]):
                loop[uv_layer].uv = uv

            if r == 0 or not active[r - 1, c]:
                add_side_wall(get_tv(r, c), get_tv(r, c + 1), get_bv(r, c + 1), get_bv(r, c), u0, u1)
            if r == nr - 1 or not active[r + 1, c]:
                add_side_wall(get_tv(r + 1, c + 1), get_tv(r + 1, c), get_bv(r + 1, c), get_bv(r + 1, c + 1), u1, u0)
            if c == 0 or not active[r, c - 1]:
                add_side_wall(get_tv(r + 1, c), get_tv(r, c), get_bv(r, c), get_bv(r + 1, c), v1, v0)
            if c == nc - 1 or not active[r, c + 1]:
                add_side_wall(get_tv(r, c + 1), get_tv(r + 1, c + 1), get_bv(r + 1, c + 1), get_bv(r, c + 1), v0, v1)

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.edges.ensure_lookup_table()
    non_manifold = sum(1 for e in bm.edges if not e.is_manifold)
    volume_m3 = float(bm.calc_volume(signed=False))

    if volume_m3 < min_vol_m3:
        bm.free()
        return None, 0.0, 0, {**clean_stats, "skipped_below_min_vol": True, "raw_vol_m3": round(volume_m3, 2)}

    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()

    obj = bpy.data.objects.new(name, mesh)
    obj.data.materials.append(mat_top_photo)
    obj.data.materials.append(mat_side_earth)
    obj["volume_m3"] = round(volume_m3, 2)
    obj["non_manifold_edges"] = non_manifold
    link_to_collection(obj, col)
    return obj, volume_m3, non_manifold, clean_stats


def build_shoring_walls(
    milestone_idx: int,
    wall_toe_proxy: dict,
    site_w: float,
    site_l: float,
    concrete_rgb: Tuple[int, int, int],
    col: bpy.types.Collection,
) -> float:
    if milestone_idx < 2:
        return 0.0
    mat_wall = make_pbr_mat("Mat_Maquette_ShoringConcrete", rgb255_to_linear_rgba(concrete_rgb), roughness=0.84)
    inset = 1.15
    iw, il = site_w - 2.0 * inset, site_l - 2.0 * inset
    hw, hl = site_w / 2.0 - inset, site_l / 2.0 - inset
    t = 0.50

    if milestone_idx == 2:
        d_north, d_south = 0.85, 0.85
    elif milestone_idx == 3:
        d_north, d_south = 1.60, 1.50
    else:
        n_meas = abs(float(wall_toe_proxy.get("north_z_m", -2.5)))
        ws_meas = abs(float(wall_toe_proxy.get("west_south_z_m", -2.5)))
        d_north = min(7.2, max(1.2, n_meas + 0.35))
        d_south = min(7.2, max(1.2, ws_meas + 0.35))
    d_max = max(d_north, d_south)

    total = 0.0
    walls: List[Tuple[str, Tuple[float, float, float], Tuple[float, float, float]]] = [
        ("Wall_North_Retaining", (0.0, hl - t / 2, -d_north / 2 + 0.08), (iw, t, d_north + 0.16)),
    ]
    # West retaining wall (leave diagonal haul-ramp gap in M06-M08 matching huntington_v2_blender_builder.py)
    if milestone_idx in (6, 7, 8):
        walls.append(("Wall_West_NorthSeg", (-hw + t / 2, 13.8, -d_north / 2 + 0.08), (t, 12.6, d_north + 0.16)))
        walls.append(("Wall_West_SouthSeg", (-hw + t / 2, -9.8, -d_south / 2 + 0.08), (t, 20.4, d_south + 0.16)))
    else:
        walls.append(("Wall_West_Retaining", (-hw + t / 2, 0.0, -d_max / 2 + 0.08), (t, il, d_max + 0.16)))
    if milestone_idx >= 3:
        walls.append(("Wall_East_Retaining", (hw - t / 2, 0.0, -d_max / 2 + 0.08), (t, il, d_max + 0.16)))
    if milestone_idx >= 4:
        walls.append(("Wall_South_Retaining", (0.0, -hl + t / 2, -d_south / 2 + 0.08), (iw, t, d_south + 0.16)))

    for nm, ctr, sz in walls:
        o = make_box(nm, ctr, sz, mat_wall, col)
        total += float(o["volume_m3"])
    return round(total, 2)


def setup_overcast_studio_and_cameras(col_studio: bpy.types.Collection) -> Dict[str, bpy.types.Object]:
    scene = bpy.context.scene
    for candidate in ("BLENDER_EEVEE", "BLENDER_EEVEE_NEXT", "CYCLES"):
        try:
            scene.render.engine = candidate
            break
        except TypeError:
            continue
    scene.render.resolution_x = 1280
    scene.render.resolution_y = 720
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    if hasattr(scene, "eevee"):
        for attr, val in (("taa_render_samples", 48), ("taa_samples", 24)):
            if hasattr(scene.eevee, attr):
                setattr(scene.eevee, attr, val)
    try:
        scene.view_settings.view_transform = "Standard"
        scene.view_settings.look = "None"
    except Exception:
        pass
    scene.view_settings.exposure = -0.15

    world = scene.world or bpy.data.worlds.new("Maquette_Overcast_World")
    scene.world = world
    world.use_nodes = True
    bg = next((n for n in world.node_tree.nodes if n.type == "BACKGROUND"), None)
    if bg:
        bg.inputs["Color"].default_value = (0.92, 0.93, 0.94, 1.0)
        bg.inputs["Strength"].default_value = 0.78

    sun_d = bpy.data.lights.new("Overcast_Sun", type="SUN")
    sun_d.energy = 2.0
    sun_d.color = (1.0, 1.0, 1.0)
    sun_d.angle = math.radians(12.0)
    sun_o = bpy.data.objects.new("Overcast_Sun", sun_d)
    sun_o.rotation_euler = Euler((math.radians(46), math.radians(10), math.radians(-32)), "XYZ")
    link_to_collection(sun_o, col_studio)

    fill_d = bpy.data.lights.new("Overcast_SkyFill", type="AREA")
    fill_d.energy = 3800.0
    fill_d.size = 44.0
    fill_d.color = (0.96, 0.98, 1.0)
    fill_o = bpy.data.objects.new("Overcast_SkyFill", fill_d)
    fill_o.location = (-36.0, -44.0, 30.0)
    fill_o.rotation_euler = (Vector((0.0, 0.0, -3.5)) - fill_o.location).to_track_quat("-Z", "Y").to_euler()
    link_to_collection(fill_o, col_studio)

    cd = bpy.data.cameras.new("Cam_Maquette_Hero")
    cd.lens = 35.0
    cd.clip_start = 0.2
    cd.clip_end = 500.0
    co = bpy.data.objects.new("Cam_Maquette_Hero", cd)
    co.location = Vector((-46.0, -54.0, 34.0))
    co.rotation_euler = (Vector((0.0, -1.0, -3.4)) - co.location).to_track_quat("-Z", "Y").to_euler()
    link_to_collection(co, col_studio)
    scene.camera = co
    return {"hero": co}


def build_huntington_maquette(
    milestone_idx: int = 5,
    tex_dir: Optional[Path] = None,
    palette_json_path: Optional[Path] = None,
    save_blend_path: Optional[Path] = None,
    export_glb_path: Optional[Path] = None,
    render_dir: Optional[Path] = None,
) -> dict:
    manifest = json.loads((HF_DIR / "milestones_manifest.json").read_text(encoding="utf-8"))
    dims = manifest["site_dimensions_m"]
    site_w, site_l, base_z = float(dims["width_x"]), float(dims["length_y"]), float(dims["base_datum_z"])

    m_cur = next(m for m in manifest["milestones"] if m["milestone_index"] == milestone_idx)
    m_prev = next(m for m in manifest["milestones"] if m["milestone_index"] == max(1, milestone_idx - 1))

    Z_cur = np.load(m_cur["heightfield_npy"]).astype(np.float64)
    Z_prev = np.load(m_prev["heightfield_npy"]).astype(np.float64)
    code, prev_code = m_cur["code"], m_prev["code"]

    tex_root = Path(tex_dir) if tex_dir else (HUNTINGTON_ROOT / "v3_maquette" / "textures")
    cutaway_tex = tex_root / f"{code}_cutaway_earth.jpg"
    if not cutaway_tex.exists():
        cutaway_tex = tex_root / f"{code}_cutaway_earth.png"
    if not cutaway_tex.exists():
        raise FileNotFoundError(f"Missing pre-generated cutaway texture: {cutaway_tex}")

    cur_raw = tex_root / f"{code}_raw_web.jpg"
    if not cur_raw.exists():
        cur_raw = Path(m_cur["raw_unwarped_png"])
    prev_raw = tex_root / f"{prev_code}_raw_web.jpg"
    if not prev_raw.exists():
        prev_raw = Path(m_prev["raw_unwarped_png"])

    pal_path = Path(palette_json_path) if palette_json_path else (tex_root / f"{code}_palette.json")
    concrete_rgb = (140, 132, 128)
    if pal_path.exists():
        pal_data = json.loads(pal_path.read_text(encoding="utf-8"))
        if "concrete" in pal_data and "rgb" in pal_data["concrete"]:
            concrete_rgb = tuple(pal_data["concrete"]["rgb"])

    clear_scene_clean()
    scene = bpy.context.scene
    scene.name = f"Huntington_Maquette_{code}_v3"
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = 1.0

    col_studio = get_or_create_collection("00_Studio")
    col_ctx = get_or_create_collection("00_Site_Context")
    col_terrain = get_or_create_collection("01_Soilworks_Terrain")
    col_shoring = get_or_create_collection("02_Shoring_RetainingWalls")
    col_weekly = get_or_create_collection("03_Volumetric_Delta_Weekly")

    cams = setup_overcast_studio_and_cameras(col_studio)

    # 1. Minimal Site-mode context only (thin 0m curb + interior NW pole — ZERO arena cage!)
    build_minimal_site_context(site_w, site_l, base_z, col_ctx)

    # 2. Carved Earth Block (100% untinted CCTV floor + classify_frame() earth cutaway skirt)
    # Dedicated material names on Cut/Fill sharing packed JPEG datablocks (zero duplicate texture bytes!)
    mat_cur_photo = make_image_pbr_mat("Mat_Maquette_PitFloor_Photo", cur_raw)
    mat_cutaway_earth = make_image_pbr_mat("Mat_Maquette_Cutaway_Earth", cutaway_tex, roughness=0.84, specular=0.08)
    mat_bottom = make_pbr_mat("Mat_Maquette_BaseBottom", (0.14, 0.16, 0.19, 1.0), roughness=0.90)

    _, terrain_vol, terrain_nm = build_maquette_terrain_solid(
        f"MoGe2_Terrain_{code}", Z_cur, site_w, site_l, base_z, mat_cur_photo, mat_cutaway_earth, mat_bottom, col_terrain
    )

    # 3. Shoring Walls matched to classify_frame() concrete RGB
    shoring_vol = build_shoring_walls(milestone_idx, m_cur["wall_toe_proxy_m"], site_w, site_l, concrete_rgb, col_shoring)

    # 4. Clean Hole-Filled, Boundary-Smoothed 100% Opaque Weekly Cut & Fill Solids (No Contours!)
    wk_cut_obj, wk_cut_vol, wk_cut_nm, cut_clean = None, 0.0, 0, {"holes_filled": 0, "islands_pruned": 0}
    wk_fill_obj, wk_fill_vol, wk_fill_nm, fill_clean = None, 0.0, 0, {"holes_filled": 0, "islands_pruned": 0}
    if milestone_idx > 1:
        mat_cut_top = make_image_pbr_mat("Mat_Maquette_Cut_Top", prev_raw)
        mat_cut_side = make_image_pbr_mat("Mat_Maquette_Cut_Side", cutaway_tex, roughness=0.84, specular=0.08)
        mat_fill_top = make_image_pbr_mat("Mat_Maquette_Fill_Top", cur_raw)
        mat_fill_side = make_image_pbr_mat("Mat_Maquette_Fill_Side", cutaway_tex, roughness=0.84, specular=0.08)
        wk_cut_obj, wk_cut_vol, wk_cut_nm, cut_clean = build_solid_earth_delta_block(
            f"Weekly_Cut_Removed_{code}", Z_prev, Z_cur, site_w, site_l, base_z, mat_cut_top, mat_cut_side, col_weekly,
            min_vol_m3=5.0,
        )
        wk_fill_obj, wk_fill_vol, wk_fill_nm, fill_clean = build_solid_earth_delta_block(
            f"Weekly_Fill_Stockpile_{code}", Z_cur, Z_prev, site_w, site_l, base_z, mat_fill_top, mat_fill_side, col_weekly,
            min_vol_m3=5.0,
        )

    bpy.ops.file.pack_all()

    if save_blend_path is not None:
        save_blend_path = Path(save_blend_path)
        save_blend_path.parent.mkdir(parents=True, exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=str(save_blend_path), compress=True)

    exported_count = 0
    if export_glb_path is not None:
        export_glb_path = Path(export_glb_path)
        export_glb_path.parent.mkdir(parents=True, exist_ok=True)
        bpy.ops.object.select_all(action="DESELECT")
        keep_cols = ("00_Site_Context", "01_Soilworks_Terrain", "02_Shoring_RetainingWalls", "03_Volumetric_Delta_Weekly")
        for o in bpy.context.scene.objects:
            if o.type == "MESH" and any(c.name in keep_cols for c in o.users_collection):
                o.select_set(True)
                exported_count += 1
        bpy.ops.export_scene.gltf(
            filepath=str(export_glb_path),
            export_format="GLB",
            use_selection=True,
            export_apply=True,
        )

    renders = {}
    if render_dir is not None:
        render_dir = Path(render_dir)
        render_dir.mkdir(parents=True, exist_ok=True)

        def set_mode(show_site: bool, show_cut: bool, show_fill: bool):
            for o in list(col_ctx.objects) + list(col_terrain.objects) + list(col_shoring.objects):
                o.hide_render = not show_site
                o.hide_viewport = not show_site
            for o in col_weekly.objects:
                if o.name.startswith("Weekly_Cut"):
                    o.hide_render = not show_cut
                    o.hide_viewport = not show_cut
                elif o.name.startswith("Weekly_Fill"):
                    o.hide_render = not show_fill
                    o.hide_viewport = not show_fill

        # Leave live Blender GUI showing clean hole-filled Weekly Cut chunk!
        set_mode(show_site=False, show_cut=True, show_fill=False)
        scene.camera = cams["hero"]
        p_cut = render_dir / f"maquette_{code}_v3_blender_cut.png"
        scene.render.filepath = str(p_cut)
        bpy.ops.render.render(write_still=True)
        renders["blender_cut"] = str(p_cut)

    an = m_cur.get("analytical_volumetrics", {})
    return {
        "zone": "huntington",
        "milestone_index": milestone_idx,
        "code": code,
        "terrain_vol_m3": round(terrain_vol, 2),
        "terrain_non_manifold": terrain_nm,
        "shoring_vol_m3": shoring_vol,
        "weekly_cut_vol_m3": round(wk_cut_vol, 2),
        "weekly_cut_analytical_m3": an.get("weekly_cut_m3", 0.0),
        "weekly_cut_non_manifold": wk_cut_nm,
        "weekly_cut_clean": cut_clean,
        "weekly_fill_vol_m3": round(wk_fill_vol, 2),
        "weekly_fill_analytical_m3": an.get("weekly_fill_m3", 0.0),
        "weekly_fill_non_manifold": wk_fill_nm,
        "weekly_fill_clean": fill_clean,
        "has_cut": wk_cut_obj is not None,
        "has_fill": wk_fill_obj is not None,
        "glb_objects_exported": exported_count,
        "renders": renders,
    }


# ---------------------------------------------------------------------------
# 5. Zone 1 (Civil) Carved L-Pit Minimalist v3 Maquette Builder
# ---------------------------------------------------------------------------
CIVIL_OPT_ROOT = PROJECT_ROOT / "blender_soilworks" / "civil_dual_optical"
CIVIL_HF_DIR = CIVIL_OPT_ROOT / "heightfields"
CIVIL_CAL_PATH = CIVIL_OPT_ROOT / "calibration" / "calibrated_cameras.json"
CIVIL_TEX_ROOT = PROJECT_ROOT / "blender_soilworks" / "civil" / "textures"
CIVIL_BASE_Z = -4.5


def _build_civil_collar_cells(pit_mask: np.ndarray, dilate_iters: int = 3) -> np.ndarray:
    """Matches zone1_blender_mcp_lib.build_pit_collar_cell_mask (3-cell collar around L-pit)."""
    cells = pit_mask[:-1, :-1] | pit_mask[:-1, 1:] | pit_mask[1:, :-1] | pit_mask[1:, 1:]
    m = cells.copy()
    for _ in range(dilate_iters):
        p = np.pad(m, 1, mode="constant", constant_values=False)
        m = (
            p[:-2, :-2] | p[:-2, 1:-1] | p[:-2, 2:]
            | p[1:-1, :-2] | p[1:-1, 1:-1] | p[1:-1, 2:]
            | p[2:, :-2] | p[2:, 1:-1] | p[2:, 2:]
        )
    # Remove diagonal pinches on collar
    m = _remove_diagonal_pinches(m, m.astype(np.float64))
    return m


def _smooth_active_xy_grid(active: np.ndarray, xs: np.ndarray, ys: np.ndarray, passes: int = 2) -> Tuple[np.ndarray, np.ndarray]:
    """2D tangential Laplacian smoothing on interior boundary vertices of any active cell mask."""
    ny, nx = len(ys), len(xs)
    nr, nc = active.shape
    X_grid, Y_grid = np.meshgrid(xs, ys)
    X_s, Y_s = X_grid.copy(), Y_grid.copy()

    b_adj: Dict[Tuple[int, int], set] = {}

    def _add(a, b):
        b_adj.setdefault(a, set()).add(b)
        b_adj.setdefault(b, set()).add(a)

    for r in range(nr):
        for c in range(nc):
            if not active[r, c]:
                continue
            if r == 0 or not active[r - 1, c]:
                _add((r, c), (r, c + 1))
            if r == nr - 1 or not active[r + 1, c]:
                _add((r + 1, c), (r + 1, c + 1))
            if c == 0 or not active[r, c - 1]:
                _add((r, c), (r + 1, c))
            if c == nc - 1 or not active[r, c + 1]:
                _add((r, c + 1), (r + 1, c + 1))

    for _ in range(passes):
        Xn, Yn = X_s.copy(), Y_s.copy()
        for (vr, vc), nbrs in b_adj.items():
            if vr == 0 or vr == ny - 1 or vc == 0 or vc == nx - 1:
                continue
            if len(nbrs) == 2:
                mx = sum(X_s[a, b] for a, b in nbrs) / 2.0
                my = sum(Y_s[a, b] for a, b in nbrs) / 2.0
                Xn[vr, vc] = 0.55 * X_s[vr, vc] + 0.45 * mx
                Yn[vr, vc] = 0.55 * Y_s[vr, vc] + 0.45 * my
        X_s, Y_s = Xn, Yn
    return X_s, Y_s


def _build_civil_polygon_curb(
    name: str,
    pts_xy: List[List[float]],
    width: float,
    height: float,
    z_base: float,
    mat: bpy.types.Material,
    col: bpy.types.Collection,
) -> Optional[bpy.types.Object]:
    if len(pts_xy) < 3:
        return None
    bm = bmesh.new()
    n = len(pts_xy)
    hw = width * 0.5
    z_top = z_base + height
    for i in range(n):
        p0 = Vector((float(pts_xy[i][0]), float(pts_xy[i][1]), 0.0))
        p1 = Vector((float(pts_xy[(i + 1) % n][0]), float(pts_xy[(i + 1) % n][1]), 0.0))
        d = p1 - p0
        if d.length < 1e-4:
            continue
        perp = Vector((-d.y, d.x, 0.0)).normalized() * hw
        v0 = bm.verts.new((p0.x - perp.x, p0.y - perp.y, z_base))
        v1 = bm.verts.new((p1.x - perp.x, p1.y - perp.y, z_base))
        v2 = bm.verts.new((p1.x + perp.x, p1.y + perp.y, z_base))
        v3 = bm.verts.new((p0.x + perp.x, p0.y + perp.y, z_base))
        t0 = bm.verts.new((p0.x - perp.x, p0.y - perp.y, z_top))
        t1 = bm.verts.new((p1.x - perp.x, p1.y - perp.y, z_top))
        t2 = bm.verts.new((p1.x + perp.x, p1.y + perp.y, z_top))
        t3 = bm.verts.new((p0.x + perp.x, p0.y + perp.y, z_top))
        for quad in (
            (t0, t1, t2, t3),
            (v3, v2, v1, v0),
            (v0, v1, t1, t0),
            (v2, v3, t3, t2),
            (v1, v2, t2, t1),
            (v3, v0, t0, t3),
        ):
            bm.faces.new(quad)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    obj.data.materials.append(mat)
    link_to_collection(obj, col)
    return obj


def _build_civil_masked_terrain_solid(
    name: str,
    Z: np.ndarray,
    active_cells: np.ndarray,
    xs: np.ndarray,
    ys: np.ndarray,
    base_z: float,
    mat_top_photo: bpy.types.Material,
    mat_cutaway_earth: bpy.types.Material,
    mat_bottom: bpy.types.Material,
    col: bpy.types.Collection,
) -> Tuple[bpy.types.Object, float, int]:
    """
    Watertight carved L-pit solid for Zone 1 (Civil) with ascending ys = linspace(-16, 30, ny)
    AND proper glTF UVs on BOTH top pit floor AND every exposed L-pit outer cutaway wall!
    """
    nr, nc = active_cells.shape
    X_s, Y_s = _smooth_active_xy_grid(active_cells, xs, ys, passes=3)
    x0_min, x_span = float(xs[0]), max(float(xs[-1] - xs[0]), 1e-4)
    y0_min, y_span = float(ys[0]), max(float(ys[-1] - ys[0]), 1e-4)
    depth_span = max(abs(base_z), 1e-4)

    bm = bmesh.new()
    uv_layer = bm.loops.layers.uv.new("UVMap")
    top_v: Dict[Tuple[int, int], bmesh.types.BMVert] = {}
    bot_v: Dict[Tuple[int, int], bmesh.types.BMVert] = {}

    def get_tv(r: int, c: int):
        k = (r, c)
        if k not in top_v:
            top_v[k] = bm.verts.new((float(X_s[r, c]), float(Y_s[r, c]), float(Z[r, c])))
        return top_v[k]

    def get_bv(r: int, c: int):
        k = (r, c)
        if k not in bot_v:
            bot_v[k] = bm.verts.new((float(X_s[r, c]), float(Y_s[r, c]), float(base_z)))
        return bot_v[k]

    def uv_top(r: int, c: int) -> Tuple[float, float]:
        return (
            float(np.clip((X_s[r, c] - x0_min) / x_span, 0.0, 1.0)),
            float(np.clip((Y_s[r, c] - y0_min) / y_span, 0.0, 1.0)),
        )

    def z_to_v(z_val: float) -> float:
        return float(np.clip((z_val - base_z) / depth_span, 0.0, 1.0))

    def add_skirt(tv0, tv1, bv1, bv0, u_a, u_b):
        f = bm.faces.new((tv0, tv1, bv1, bv0))
        f.material_index = 1
        for loop, uv in zip(
            f.loops,
            [(u_a, z_to_v(tv0.co.z)), (u_b, z_to_v(tv1.co.z)), (u_b, 0.0), (u_a, 0.0)],
        ):
            loop[uv_layer].uv = uv

    for r in range(nr):
        v_r0, v_r1 = r / max(nr, 1), (r + 1) / max(nr, 1)
        for c in range(nc):
            if not active_cells[r, c]:
                continue
            u_c0, u_c1 = c / max(nc, 1), (c + 1) / max(nc, 1)

            # Top (+Z normal, ascending ys)
            f_top = bm.faces.new((get_tv(r, c), get_tv(r, c + 1), get_tv(r + 1, c + 1), get_tv(r + 1, c)))
            f_top.material_index = 0
            f_top.smooth = True
            for loop, uv in zip(f_top.loops, [uv_top(r, c), uv_top(r, c + 1), uv_top(r + 1, c + 1), uv_top(r + 1, c)]):
                loop[uv_layer].uv = uv

            # Bottom (-Z normal)
            f_bot = bm.faces.new((get_bv(r + 1, c), get_bv(r + 1, c + 1), get_bv(r, c + 1), get_bv(r, c)))
            f_bot.material_index = 2

            # Cutaway outer side walls with glTF UVs!
            if r == 0 or not active_cells[r - 1, c]:
                add_skirt(get_tv(r, c + 1), get_tv(r, c), get_bv(r, c), get_bv(r, c + 1), u_c1, u_c0)
            if r == nr - 1 or not active_cells[r + 1, c]:
                add_skirt(get_tv(r + 1, c), get_tv(r + 1, c + 1), get_bv(r + 1, c + 1), get_bv(r + 1, c), u_c0, u_c1)
            if c == 0 or not active_cells[r, c - 1]:
                add_skirt(get_tv(r, c), get_tv(r + 1, c), get_bv(r + 1, c), get_bv(r, c), v_r0, v_r1)
            if c == nc - 1 or not active_cells[r, c + 1]:
                add_skirt(get_tv(r + 1, c + 1), get_tv(r, c + 1), get_bv(r, c + 1), get_bv(r + 1, c + 1), v_r1, v_r0)

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.edges.ensure_lookup_table()
    non_manifold = sum(1 for e in bm.edges if not e.is_manifold)
    vol_m3 = float(bm.calc_volume(signed=False))

    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()

    obj = bpy.data.objects.new(name, mesh)
    obj.data.materials.append(mat_top_photo)
    obj.data.materials.append(mat_cutaway_earth)
    obj.data.materials.append(mat_bottom)
    obj["volume_m3"] = round(vol_m3, 2)
    obj["non_manifold_edges"] = non_manifold
    link_to_collection(obj, col)
    return obj, vol_m3, non_manifold


def _build_civil_solid_delta_block(
    name: str,
    Z_upper: np.ndarray,
    Z_lower: np.ndarray,
    pit_cells: np.ndarray,
    xs: np.ndarray,
    ys: np.ndarray,
    base_z: float,
    mat_top_photo: bpy.types.Material,
    mat_side_earth: bpy.types.Material,
    col: bpy.types.Collection,
    min_cell_height: float = 0.02,
    z_visual_offset: float = 0.02,
    min_vol_m3: float = 5.0,
) -> Tuple[Optional[bpy.types.Object], float, int, dict]:
    """
    Watertight 100% OPAQUE hole-filled & boundary-smoothed Civil Cut/Fill earth chunk
    strictly inside `pit_cells` (ascending ys, untinted ortho top + Zone 1 earth sides).
    """
    # Mask heights outside pit_cells so only genuine in-pit excavation/fill is meshed
    Z_u_in = Z_upper.copy()
    Z_l_in = Z_lower.copy()
    vert_in_pit = np.zeros_like(Z_upper, dtype=bool)
    vert_in_pit[:-1, :-1] |= pit_cells
    vert_in_pit[:-1, 1:] |= pit_cells
    vert_in_pit[1:, :-1] |= pit_cells
    vert_in_pit[1:, 1:] |= pit_cells
    Z_l_in = np.where(vert_in_pit, Z_l_in, Z_u_in)

    active, Z_top_clean, Z_bot_clean, clean_stats = _clean_delta_mask_and_heights(
        Z_u_in, Z_l_in, min_cell_height=min_cell_height, max_hole_cells=25, min_island_cells=16
    )
    active &= pit_cells
    if not np.any(active):
        return None, 0.0, 0, clean_stats

    active = _remove_diagonal_pinches(active, np.maximum(Z_top_clean[:-1, :-1] - Z_bot_clean[:-1, :-1], 0.0))
    nr, nc = active.shape
    X_s, Y_s = _smooth_active_xy_grid(active, xs, ys, passes=2)

    x0_min, x_span = float(xs[0]), max(float(xs[-1] - xs[0]), 1e-4)
    y0_min, y_span = float(ys[0]), max(float(ys[-1] - ys[0]), 1e-4)
    depth_span = max(abs(base_z), 1e-4)

    Z_top_eff = Z_top_clean + z_visual_offset
    Z_bot_eff = Z_bot_clean + z_visual_offset
    Z_top_eff = np.maximum(Z_top_eff, Z_bot_eff + 0.02)

    bm = bmesh.new()
    uv_layer = bm.loops.layers.uv.new("UVMap")
    top_v: Dict[Tuple[int, int], bmesh.types.BMVert] = {}
    bot_v: Dict[Tuple[int, int], bmesh.types.BMVert] = {}

    def get_tv(r: int, c: int):
        k = (r, c)
        if k not in top_v:
            top_v[k] = bm.verts.new((float(X_s[r, c]), float(Y_s[r, c]), float(Z_top_eff[r, c])))
        return top_v[k]

    def get_bv(r: int, c: int):
        k = (r, c)
        if k not in bot_v:
            bot_v[k] = bm.verts.new((float(X_s[r, c]), float(Y_s[r, c]), float(Z_bot_eff[r, c])))
        return bot_v[k]

    def uv_top(r: int, c: int) -> Tuple[float, float]:
        return (
            float(np.clip((X_s[r, c] - x0_min) / x_span, 0.0, 1.0)),
            float(np.clip((Y_s[r, c] - y0_min) / y_span, 0.0, 1.0)),
        )

    def z_to_v(z_val: float) -> float:
        return float(np.clip((z_val - base_z) / depth_span, 0.0, 1.0))

    def add_side(tv0, tv1, bv1, bv0, u_a, u_b):
        f = bm.faces.new((tv0, tv1, bv1, bv0))
        f.material_index = 1
        for loop, uv in zip(
            f.loops,
            [(u_a, z_to_v(tv0.co.z)), (u_b, z_to_v(tv1.co.z)), (u_b, z_to_v(bv1.co.z)), (u_a, z_to_v(bv0.co.z))],
        ):
            loop[uv_layer].uv = uv

    for r in range(nr):
        v_r0, v_r1 = r / max(nr, 1), (r + 1) / max(nr, 1)
        for c in range(nc):
            if not active[r, c]:
                continue
            u_c0, u_c1 = c / max(nc, 1), (c + 1) / max(nc, 1)

            f_top = bm.faces.new((get_tv(r, c), get_tv(r, c + 1), get_tv(r + 1, c + 1), get_tv(r + 1, c)))
            f_top.material_index = 0
            f_top.smooth = True
            for loop, uv in zip(f_top.loops, [uv_top(r, c), uv_top(r, c + 1), uv_top(r + 1, c + 1), uv_top(r + 1, c)]):
                loop[uv_layer].uv = uv

            f_bot = bm.faces.new((get_bv(r + 1, c), get_bv(r + 1, c + 1), get_bv(r, c + 1), get_bv(r, c)))
            f_bot.material_index = 0
            f_bot.smooth = True
            for loop, uv in zip(f_bot.loops, [uv_top(r + 1, c), uv_top(r + 1, c + 1), uv_top(r, c + 1), uv_top(r, c)]):
                loop[uv_layer].uv = uv

            if r == 0 or not active[r - 1, c]:
                add_side(get_tv(r, c + 1), get_tv(r, c), get_bv(r, c), get_bv(r, c + 1), u_c1, u_c0)
            if r == nr - 1 or not active[r + 1, c]:
                add_side(get_tv(r + 1, c), get_tv(r + 1, c + 1), get_bv(r + 1, c + 1), get_bv(r + 1, c), u_c0, u_c1)
            if c == 0 or not active[r, c - 1]:
                add_side(get_tv(r, c), get_tv(r + 1, c), get_bv(r + 1, c), get_bv(r, c), v_r0, v_r1)
            if c == nc - 1 or not active[r, c + 1]:
                add_side(get_tv(r + 1, c + 1), get_tv(r, c + 1), get_bv(r, c + 1), get_bv(r + 1, c + 1), v_r1, v_r0)

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.edges.ensure_lookup_table()
    non_manifold = sum(1 for e in bm.edges if not e.is_manifold)
    vol_m3 = float(bm.calc_volume(signed=False))

    if vol_m3 < min_vol_m3:
        bm.free()
        return None, 0.0, 0, {**clean_stats, "skipped_below_min_vol": True, "raw_vol_m3": round(vol_m3, 2)}

    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()

    obj = bpy.data.objects.new(name, mesh)
    obj.data.materials.append(mat_top_photo)
    obj.data.materials.append(mat_side_earth)
    obj["volume_m3"] = round(vol_m3, 2)
    obj["non_manifold_edges"] = non_manifold
    link_to_collection(obj, col)
    return obj, vol_m3, non_manifold, clean_stats


def build_civil_maquette(
    milestone_idx: int = 4,
    tex_dir: Optional[Path] = None,
    save_blend_path: Optional[Path] = None,
    export_glb_path: Optional[Path] = None,
    render_dir: Optional[Path] = None,
) -> dict:
    """
    Builds a clean minimalist v3 Zone 1 (Civil) carved L-pit maquette mirroring Zone 4's
    vetted design (zero arena cage, zero plaque, zero contour lines; untinted dual-ortho
    photography + Zone 1 pit_mask caliche/beige earth cutaway; hole-filled Cut/Fill solids).
    """
    manifest = json.loads((CIVIL_HF_DIR / "milestones_manifest.json").read_text(encoding="utf-8"))
    cal = json.loads(CIVIL_CAL_PATH.read_text(encoding="utf-8"))
    bounds = manifest["site_bounds_m"]
    gs = manifest["grid_spec"]

    xs = np.linspace(float(bounds["x_min"]), float(bounds["x_max"]), int(gs["nx"]), dtype=np.float64)
    ys = np.linspace(float(bounds["y_min"]), float(bounds["y_max"]), int(gs["ny"]), dtype=np.float64)
    pit_mask = np.load(CIVIL_HF_DIR / "pit_mask.npy").astype(bool)
    active_collar_cells = _build_civil_collar_cells(pit_mask, dilate_iters=3)
    pit_cells = pit_mask[:-1, :-1] | pit_mask[:-1, 1:] | pit_mask[1:, :-1] | pit_mask[1:, 1:]

    m_cur = next(m for m in manifest["milestones"] if m["milestone_index"] == milestone_idx)
    m_prev = next(m for m in manifest["milestones"] if m["milestone_index"] == max(1, milestone_idx - 1))
    code, prev_code = m_cur["code"], m_prev["code"]

    Z_cur = np.load(CIVIL_HF_DIR / f"{code}_fused_heightfield.npy").astype(np.float64)
    Z_prev = np.load(CIVIL_HF_DIR / f"{prev_code}_fused_heightfield.npy").astype(np.float64)

    tex_root = Path(tex_dir) if tex_dir else (PROJECT_ROOT / "blender_soilworks" / "civil" / "v3_maquette" / "textures")
    cutaway_tex = tex_root / f"{code}_cutaway_earth.jpg"
    if not cutaway_tex.exists():
        cutaway_tex = tex_root / f"{code}_cutaway_earth.png"
    cur_ortho = tex_root / f"{code}_ortho_web.jpg"
    if not cur_ortho.exists():
        cur_ortho = CIVIL_TEX_ROOT / f"{code}_dual_ortho_photo.png"
    prev_ortho = tex_root / f"{prev_code}_ortho_web.jpg"
    if not prev_ortho.exists():
        prev_ortho = CIVIL_TEX_ROOT / f"{prev_code}_dual_ortho_photo.png"
    if not cutaway_tex.exists():
        raise FileNotFoundError(f"Missing pre-generated Civil cutaway texture: {cutaway_tex}")

    clear_scene_clean()
    scene = bpy.context.scene
    scene.name = f"Civil_Maquette_{code}_v3"
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = 1.0

    col_studio = get_or_create_collection("00_Studio")
    col_ctx = get_or_create_collection("00_Site_Context")
    col_ter = get_or_create_collection("01_Soilworks_Terrain")
    col_rim = get_or_create_collection("02_Bench_Rim_Markers")
    col_wk = get_or_create_collection("03_Volumetric_Delta_Weekly")

    ar, ac = np.where(active_collar_cells)
    cx, cy = float(np.mean(xs[ac])), float(np.mean(ys[ar]))
    south_r = int(np.min(ar))
    south_cs = ac[ar == south_r]
    ruler_x, ruler_y = float(xs[int(np.min(south_cs))]) - 0.65, float(ys[south_r]) - 0.65

    cams = setup_overcast_studio_and_cameras(col_studio)
    cams["hero"].location = Vector((cx - 32.0, cy - 42.0, 26.0))
    cams["hero"].rotation_euler = (Vector((cx, cy, -1.8)) - cams["hero"].location).to_track_quat("-Z", "Y").to_euler()

    # Dedicated materials sharing packed JPEG datablocks
    mat_cur_photo = make_image_pbr_mat("Mat_Maquette_PitFloor_Photo", cur_ortho)
    mat_cutaway_earth = make_image_pbr_mat("Mat_Maquette_Cutaway_Earth", cutaway_tex, roughness=0.84, specular=0.08)
    mat_bottom = make_pbr_mat("Mat_Maquette_BaseBottom", (0.14, 0.16, 0.19, 1.0), roughness=0.90)

    mat_master_curb = make_pbr_mat("Mat_Maquette_DatumCurb", (0.22, 0.24, 0.27, 1.0), roughness=0.52)
    mat_ai_rim = make_pbr_mat("Mat_Datum_Gold", (0.88, 0.72, 0.24, 1.0), roughness=0.34, metallic=0.40, emission_rgba=(0.88, 0.72, 0.24, 1.0), emission_strength=0.12)

    # 1. Carved L-Pit Terrain Solid
    _, ter_vol, ter_nm = _build_civil_masked_terrain_solid(
        f"MoGe2_Terrain_{code}",
        Z_cur,
        active_collar_cells,
        xs,
        ys,
        CIVIL_BASE_Z,
        mat_cur_photo,
        mat_cutaway_earth,
        mat_bottom,
        col_ter,
    )

    # 2. Minimal Site-Mode Context (Master Curb + Evolving Gold AI Rim + Depth Pole)
    master_pts = cal.get("pit_rim_world_xy_m", [])
    _build_civil_polygon_curb("Datum_Curb_MasterBlock", master_pts, width=0.22, height=0.22, z_base=-0.08, mat=mat_master_curb, col=col_ctx)

    w_rim_pts = cal.get("weekly_pit_rims_world_xy_m", {}).get(code, [])
    _build_civil_polygon_curb(f"Datum_Curb_PitRim_{code}", w_rim_pts, width=0.26, height=0.48, z_base=-0.30, mat=mat_ai_rim, col=col_rim)

    make_box("DepthRuler_Pole", (ruler_x, ruler_y, CIVIL_BASE_Z * 0.5), (0.20, 0.20, abs(CIVIL_BASE_Z)), mat_ai_rim, col_ctx)
    for d in range(0, 5):
        make_box(f"DepthTick_{d}m", (ruler_x - 0.50, ruler_y, -float(d)), (0.95, 0.14, 0.10), mat_ai_rim, col_ctx)

    # 3. Clean Hole-Filled, Boundary-Smoothed 100% Opaque Weekly Cut & Fill Solids
    wk_cut_obj, wk_cut_vol, wk_cut_nm, cut_clean = None, 0.0, 0, {"holes_filled": 0, "islands_pruned": 0}
    wk_fill_obj, wk_fill_vol, wk_fill_nm, fill_clean = None, 0.0, 0, {"holes_filled": 0, "islands_pruned": 0}
    if milestone_idx > 1:
        mat_cut_top = make_image_pbr_mat("Mat_Maquette_Cut_Top", prev_ortho)
        mat_cut_side = make_image_pbr_mat("Mat_Maquette_Cut_Side", cutaway_tex, roughness=0.84, specular=0.08)
        mat_fill_top = make_image_pbr_mat("Mat_Maquette_Fill_Top", cur_ortho)
        mat_fill_side = make_image_pbr_mat("Mat_Maquette_Fill_Side", cutaway_tex, roughness=0.84, specular=0.08)
        wk_cut_obj, wk_cut_vol, wk_cut_nm, cut_clean = _build_civil_solid_delta_block(
            f"Weekly_Cut_Removed_{code}", Z_prev, Z_cur, pit_cells, xs, ys, CIVIL_BASE_Z, mat_cut_top, mat_cut_side, col_wk,
            min_vol_m3=5.0,
        )
        wk_fill_obj, wk_fill_vol, wk_fill_nm, fill_clean = _build_civil_solid_delta_block(
            f"Weekly_Fill_Stockpile_{code}", Z_cur, Z_prev, pit_cells, xs, ys, CIVIL_BASE_Z, mat_fill_top, mat_fill_side, col_wk,
            min_vol_m3=5.0,
        )

    bpy.ops.file.pack_all()

    if save_blend_path is not None:
        save_blend_path = Path(save_blend_path)
        save_blend_path.parent.mkdir(parents=True, exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=str(save_blend_path), compress=True)

    exported_count = 0
    if export_glb_path is not None:
        export_glb_path = Path(export_glb_path)
        export_glb_path.parent.mkdir(parents=True, exist_ok=True)
        bpy.ops.object.select_all(action="DESELECT")
        keep_cols = ("00_Site_Context", "01_Soilworks_Terrain", "02_Bench_Rim_Markers", "03_Volumetric_Delta_Weekly")
        for o in bpy.context.scene.objects:
            if o.type == "MESH" and any(c.name in keep_cols for c in o.users_collection):
                o.select_set(True)
                exported_count += 1
        bpy.ops.export_scene.gltf(
            filepath=str(export_glb_path),
            export_format="GLB",
            use_selection=True,
            export_apply=True,
        )

    renders = {}
    if render_dir is not None:
        render_dir = Path(render_dir)
        render_dir.mkdir(parents=True, exist_ok=True)
        # Leave live Blender GUI showing clean Weekly Cut focus!
        for o in list(col_ctx.objects) + list(col_ter.objects) + list(col_rim.objects):
            o.hide_render = True
            o.hide_viewport = True
        for o in col_wk.objects:
            is_cut = o.name.startswith("Weekly_Cut")
            o.hide_render = not is_cut
            o.hide_viewport = not is_cut
        p_cut = render_dir / f"civil_{code}_v3_blender_cut.png"
        scene.render.filepath = str(p_cut)
        bpy.ops.render.render(write_still=True)
        renders["blender_cut"] = str(p_cut)

    return {
        "zone": "civil",
        "milestone_index": milestone_idx,
        "code": code,
        "terrain_vol_m3": round(ter_vol, 2),
        "terrain_non_manifold": ter_nm,
        "weekly_cut_vol_m3": round(wk_cut_vol, 2),
        "weekly_cut_analytical_m3": m_cur["weekly_cut_m3"],
        "weekly_cut_non_manifold": wk_cut_nm,
        "weekly_cut_clean": cut_clean,
        "weekly_fill_vol_m3": round(wk_fill_vol, 2),
        "weekly_fill_analytical_m3": m_cur["weekly_fill_m3"],
        "weekly_fill_non_manifold": wk_fill_nm,
        "weekly_fill_clean": fill_clean,
        "has_cut": wk_cut_obj is not None,
        "has_fill": wk_fill_obj is not None,
        "glb_objects_exported": exported_count,
        "renders": renders,
    }
