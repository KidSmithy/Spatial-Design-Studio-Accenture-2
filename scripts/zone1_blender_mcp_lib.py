"""
Plan 2 — Stages 2 & 3: Zone 1 (civil) Live Blender MCP CAD Builder & GLB Exporter
---------------------------------------------------------------------------------
Importable bpy/bmesh library driven directly inside the user's live Blender GUI
through Blender MCP (`execute_blender_code`, `get_scene_info`, `look`).

Strict Blender MCP conventions:
  - Uses safe in-place `clear_scene_clean()` (NEVER `read_factory_settings`) so
    the Blender MCP addon socket remains alive across all 9 milestones.
  - Looks up shader nodes strictly by `n.type == "BSDF_PRINCIPLED"` (never name).
  - Resolves render engine dynamically via `try/except TypeError`.
  - Pure bpy / bmesh / mathutils / numpy / stdlib (zero cv2/scipy dependencies).
  - Exact calibrated world coordinates:
      X in [-26.0, +18.0] m (nx=81, dx=0.55 m), row 0 = y_min = -16.0 m
      Y in [-16.0, +28.0] m (ny=81, dy=0.55 m), row 80 = y_max = +28.0 m
  - ModelViewer.jsx-compatible Outliner collections & object name prefixes:
      00_Site_Context                 -> Datum_Curb_PitRim, lights, Cam1/Cam2/Iso
      01_Soilworks_Terrain            -> MoGe2_Terrain_WXX (watertight carved L-pit)
      02_Bench_Rim_Markers            -> Rim_Terrace_Boundary
      03_Volumetric_Delta_Weekly      -> Weekly_Cut_Removed_WXX, Weekly_Fill_Stockpile_WXX
      04_Volumetric_Cumulative_vs_W01 -> Cumulative_Cut_vs_W01_WXX
      05_HUD_Annotations              -> DepthRuler_Pole, DepthTick_*, DepthLabel_*, HUD_*
"""
from __future__ import annotations

import csv
import json
import math
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OPT_ROOT = PROJECT_ROOT / "blender_soilworks" / "civil_dual_optical"
CAL_PATH = OPT_ROOT / "calibration" / "calibrated_cameras.json"
HF_DIR = OPT_ROOT / "heightfields"
MANIFEST_PATH = HF_DIR / "milestones_manifest.json"

OUT_ROOT = PROJECT_ROOT / "blender_soilworks" / "civil"
TEX_DIR = OUT_ROOT / "textures"
RENDER_DIR = OUT_ROOT / "renders"
GLB_DIR = OUT_ROOT / "glb"
STATE_DIR = OUT_ROOT / "_build_state"

BASE_DATUM_Z = -4.5  # Deep geological cutaway base below ~2.1 m max Zone 1 pit depth
COLLAR_DILATE_CELLS = 3  # ~1.65 m flat Z=0.0 m datum collar around carved L-pit


# ---------------------------------------------------------------------------
# Safe In-Place Scene Reset (Keeps Live Blender MCP Socket Connected!)
# ---------------------------------------------------------------------------
def clear_scene_clean() -> None:
    """Safely purge scene data in-place without resetting addons or MCP socket."""
    if bpy.context.active_object and bpy.context.active_object.mode != "OBJECT":
        try:
            bpy.ops.object.mode_set(mode="OBJECT")
        except Exception:
            pass

    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)

    for col in list(bpy.data.collections):
        bpy.data.collections.remove(col)

    for block_list in (
        bpy.data.meshes,
        bpy.data.cameras,
        bpy.data.lights,
        bpy.data.curves,
        bpy.data.materials,
        bpy.data.images,
    ):
        for datablock in list(block_list):
            if datablock.users == 0:
                block_list.remove(datablock)
            else:
                try:
                    block_list.remove(datablock)
                except Exception:
                    pass

    # Clear custom properties on scene
    scene = bpy.context.scene
    for k in list(scene.keys()):
        if not k.startswith("_"):
            del scene[k]


def ensure_collection(name: str) -> bpy.types.Collection:
    col = bpy.data.collections.get(name)
    if col is None:
        col = bpy.data.collections.new(name)
        bpy.context.scene.collection.children.link(col)
    return col


def link_to_collection(obj: bpy.types.Object, col: bpy.types.Collection) -> None:
    for c in list(obj.users_collection):
        c.objects.unlink(obj)
    col.objects.link(obj)


def _get_principled(mat: bpy.types.Material) -> bpy.types.ShaderNode:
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


def _set_input(node: bpy.types.ShaderNode, names: Tuple[str, ...], value) -> None:
    for nm in names:
        if nm in node.inputs:
            node.inputs[nm].default_value = value
            return


# ---------------------------------------------------------------------------
# Render Engine, World & Studio Lighting
# ---------------------------------------------------------------------------
def configure_render_and_world(scene: bpy.types.Scene) -> str:
    chosen_engine = scene.render.engine
    for candidate in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE", "CYCLES"):
        try:
            scene.render.engine = candidate
            chosen_engine = candidate
            break
        except TypeError:
            continue

    scene.render.resolution_x = 1280
    scene.render.resolution_y = 720
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"

    if hasattr(scene, "eevee"):
        for attr, val in (("taa_render_samples", 32), ("taa_samples", 16)):
            if hasattr(scene.eevee, attr):
                setattr(scene.eevee, attr, val)

    try:
        scene.view_settings.view_transform = "AgX"
        scene.view_settings.look = "None"
    except Exception:
        try:
            scene.view_settings.view_transform = "Standard"
        except Exception:
            pass
    scene.view_settings.exposure = 0.0

    # Clean dark architectural studio slate background (matches Huntington M06_isometric_cutaway)
    if scene.world is None:
        scene.world = bpy.data.worlds.new("Studio_World")
    world = scene.world
    world.use_nodes = True
    nt = world.node_tree
    bg = next((n for n in nt.nodes if n.type == "BACKGROUND"), None)
    if bg is not None:
        bg.inputs[0].default_value = (0.042, 0.052, 0.065, 1.0)
        bg.inputs[1].default_value = 0.95

    return chosen_engine


def setup_studio_lighting(col: bpy.types.Collection, center_xy: Tuple[float, float]) -> None:
    cx, cy = center_xy

    # Warm crisp architectural key sun
    sun_data = bpy.data.lights.new("Key_Sun", type="SUN")
    sun_data.energy = 3.2
    sun_data.color = (1.0, 0.96, 0.90)
    sun_data.angle = math.radians(2.2)
    sun_obj = bpy.data.objects.new("Key_Sun", sun_data)
    sun_obj.location = (cx + 22.0, cy - 18.0, 32.0)
    sun_obj.rotation_euler = (math.radians(48), math.radians(14), math.radians(38))
    link_to_collection(sun_obj, col)

    # Cool sky fill area light overhead
    fill_data = bpy.data.lights.new("Fill_SkyArea", type="AREA")
    fill_data.energy = 1400.0
    fill_data.color = (0.78, 0.87, 1.0)
    fill_data.shape = "RECTANGLE"
    fill_data.size = 40.0
    fill_data.size_y = 40.0
    fill_obj = bpy.data.objects.new("Fill_SkyArea", fill_data)
    fill_obj.location = (cx - 12.0, cy + 16.0, 34.0)
    direction = Vector((cx, cy, -1.0)) - fill_obj.location
    fill_obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    link_to_collection(fill_obj, col)

    # Soft cutaway rim lights illuminating exposed geological side walls from SE & NW
    rim_data = bpy.data.lights.new("Rim_Cutaway", type="AREA")
    rim_data.energy = 2600.0
    rim_data.color = (1.0, 0.94, 0.86)
    rim_data.shape = "RECTANGLE"
    rim_data.size = 32.0
    rim_data.size_y = 14.0
    rim_obj = bpy.data.objects.new("Rim_Cutaway", rim_data)
    rim_obj.location = (cx + 30.0, cy - 36.0, 10.0)
    direction = Vector((cx, cy, -2.5)) - rim_obj.location
    rim_obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    link_to_collection(rim_obj, col)

    rim2_data = bpy.data.lights.new("Rim_Cutaway_NW", type="AREA")
    rim2_data.energy = 2200.0
    rim2_data.color = (0.86, 0.92, 1.0)
    rim2_data.shape = "RECTANGLE"
    rim2_data.size = 32.0
    rim2_data.size_y = 14.0
    rim2_obj = bpy.data.objects.new("Rim_Cutaway_NW", rim2_data)
    rim2_obj.location = (cx - 34.0, cy + 32.0, 10.0)
    direction2 = Vector((cx, cy, -2.5)) - rim2_obj.location
    rim2_obj.rotation_euler = direction2.to_track_quat("-Z", "Y").to_euler()
    link_to_collection(rim2_obj, col)


# ---------------------------------------------------------------------------
# Materials (Blender 5.0 Safe — Shader Node Lookup By Type)
# ---------------------------------------------------------------------------
def make_soil_top_material(code: str, strata_path: Path, ortho_path: Path) -> bpy.types.Material:
    mat = bpy.data.materials.new(f"Mat_Soilworks_Top_{code}")
    bsdf = _get_principled(mat)
    nt = mat.node_tree

    # Active Image Texture: 4-Tone Geotechnical Soil Strata Map
    tex_strata = nt.nodes.new("ShaderNodeTexImage")
    tex_strata.label = "Active: 4-Tone Soil Strata Map"
    tex_strata.location = (-460, 260)
    img_strata = bpy.data.images.load(str(strata_path), check_existing=False)
    img_strata.pack()
    tex_strata.image = img_strata
    tex_strata.extension = "EXTEND"

    # Secondary Packed Image Texture: Dual-Cam Photogrammetric Orthomosaic (1-click swap)
    tex_ortho = nt.nodes.new("ShaderNodeTexImage")
    tex_ortho.label = "Swap: Dual-Cam Ortho Photo"
    tex_ortho.location = (-460, -60)
    img_ortho = bpy.data.images.load(str(ortho_path), check_existing=False)
    img_ortho.use_fake_user = True
    img_ortho.pack()
    tex_ortho.image = img_ortho
    tex_ortho.extension = "EXTEND"

    nt.links.new(tex_strata.outputs["Color"], bsdf.inputs["Base Color"])
    _set_input(bsdf, ("Roughness",), 0.86)
    _set_input(bsdf, ("Specular IOR Level", "Specular"), 0.18)
    mat.diffuse_color = (0.76, 0.62, 0.34, 1.0)
    return mat


def make_geological_skirt_material() -> bpy.types.Material:
    """Stratified 4-band geological soil cutaway wall shader (0.0m down to -4.5m)."""
    mat = bpy.data.materials.new("Mat_Soilworks_Cutaway_Skirt")
    bsdf = _get_principled(mat)
    nt = mat.node_tree

    geom = nt.nodes.new("ShaderNodeNewGeometry")
    geom.location = (-980, 120)
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    sep.location = (-780, 180)

    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.location = (-780, -40)
    noise.inputs["Scale"].default_value = 0.22
    noise.inputs["Detail"].default_value = 3.0

    mul_noise = nt.nodes.new("ShaderNodeMath")
    mul_noise.operation = "MULTIPLY"
    mul_noise.location = (-580, -40)
    mul_noise.inputs[1].default_value = 0.22

    add_z = nt.nodes.new("ShaderNodeMath")
    add_z.operation = "ADD"
    add_z.location = (-400, 140)

    map_range = nt.nodes.new("ShaderNodeMapRange")
    map_range.location = (-220, 140)
    map_range.clamp = True
    map_range.inputs["From Min"].default_value = BASE_DATUM_Z
    map_range.inputs["From Max"].default_value = 0.0
    map_range.inputs["To Min"].default_value = 0.0
    map_range.inputs["To Max"].default_value = 1.0

    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.location = (-20, 180)
    ramp.color_ramp.interpolation = "CONSTANT"
    elems = ramp.color_ramp.elements
    # Set the 2 default stops FIRST before calling .new() (which re-sorts elems by position!)
    # 0.0 (bottom -4.5m) -> Deep Slate Bedrock
    elems[0].position = 0.0
    elems[0].color = (0.14, 0.16, 0.19, 1.0)
    # 0.88 (-0.54m) -> Dark Earth Topsoil
    elems[1].position = 0.88
    elems[1].color = (0.16, 0.095, 0.062, 1.0)
    # 0.22 (-3.5m) -> Terracotta Cut Clay
    e1 = elems.new(0.22)
    e1.color = (0.64, 0.22, 0.045, 1.0)
    # 0.60 (-1.8m) -> Yellow Sand Subgrade
    e2 = elems.new(0.60)
    e2.color = (0.86, 0.66, 0.19, 1.0)
    # 0.96 (-0.18m) -> Light Caliche/Aggregate Lip
    e3 = elems.new(0.96)
    e3.color = (0.56, 0.55, 0.53, 1.0)

    nt.links.new(geom.outputs["Position"], sep.inputs["Vector"])
    nt.links.new(geom.outputs["Position"], noise.inputs["Vector"])
    nt.links.new(noise.outputs["Fac"], mul_noise.inputs[0])
    nt.links.new(sep.outputs["Z"], add_z.inputs[0])
    nt.links.new(mul_noise.outputs["Value"], add_z.inputs[1])
    nt.links.new(add_z.outputs["Value"], map_range.inputs["Value"])
    nt.links.new(map_range.outputs["Result"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    if "Emission Color" in bsdf.inputs:
        nt.links.new(ramp.outputs["Color"], bsdf.inputs["Emission Color"])
        _set_input(bsdf, ("Emission Strength",), 0.12)

    _set_input(bsdf, ("Roughness",), 0.90)
    _set_input(bsdf, ("Specular IOR Level", "Specular"), 0.14)
    mat.diffuse_color = (0.62, 0.34, 0.14, 1.0)
    return mat


def make_translucent_vol_material(
    name: str,
    rgba: Tuple[float, float, float, float],
    emission_strength: float = 0.18,
) -> bpy.types.Material:
    mat = bpy.data.materials.new(name)
    bsdf = _get_principled(mat)
    r, g, b, a = rgba
    _set_input(bsdf, ("Base Color",), (r, g, b, 1.0))
    _set_input(bsdf, ("Alpha",), a)
    _set_input(bsdf, ("Roughness",), 0.25)
    _set_input(bsdf, ("Specular IOR Level", "Specular"), 0.45)
    _set_input(bsdf, ("Emission Color", "Emission"), (r, g, b, 1.0))
    _set_input(bsdf, ("Emission Strength",), emission_strength)

    if hasattr(mat, "blend_method"):
        try:
            mat.blend_method = "BLEND"
        except Exception:
            pass
    if hasattr(mat, "surface_render_method"):
        try:
            mat.surface_render_method = "BLENDED"
        except Exception:
            pass
    mat.use_backface_culling = False
    mat.diffuse_color = (r, g, b, a)
    return mat


def make_solid_material(
    name: str,
    rgb: Tuple[float, float, float],
    metallic: float = 0.0,
    roughness: float = 0.4,
    emission: float = 0.0,
    alpha: float = 1.0,
) -> bpy.types.Material:
    mat = bpy.data.materials.new(name)
    bsdf = _get_principled(mat)
    _set_input(bsdf, ("Base Color",), (*rgb, 1.0))
    _set_input(bsdf, ("Metallic",), metallic)
    _set_input(bsdf, ("Roughness",), roughness)
    _set_input(bsdf, ("Alpha",), alpha)
    if emission > 0.0:
        _set_input(bsdf, ("Emission Color", "Emission"), (*rgb, 1.0))
        _set_input(bsdf, ("Emission Strength",), emission)
    if alpha < 1.0 and hasattr(mat, "surface_render_method"):
        try:
            mat.surface_render_method = "BLENDED"
        except Exception:
            pass
    mat.diffuse_color = (*rgb, alpha)
    return mat


# ---------------------------------------------------------------------------
# Pure-NumPy Morphological Helpers (Zero OpenCV Dependency Inside Blender)
# ---------------------------------------------------------------------------
def _dilate_bool_3x3(mask: np.ndarray, iterations: int) -> np.ndarray:
    m = mask.astype(bool).copy()
    for _ in range(iterations):
        p = np.pad(m, 1, mode="constant", constant_values=False)
        out = np.zeros_like(m)
        for dr in range(3):
            for dc in range(3):
                out |= p[dr : dr + m.shape[0], dc : dc + m.shape[1]]
        m = out
    return m


def _remove_diagonal_pinches(mask: np.ndarray, priority: Optional[np.ndarray] = None) -> np.ndarray:
    m = mask.copy()
    rows, cols = m.shape
    for _ in range(16):
        changed = False
        for r in range(rows - 1):
            for c in range(cols - 1):
                a, b = m[r, c], m[r, c + 1]
                d, e = m[r + 1, c], m[r + 1, c + 1]
                if a and e and (not b) and (not d):
                    if priority is not None and priority[r, c + 1] < priority[r + 1, c]:
                        m[r + 1, c] = True
                    else:
                        m[r, c + 1] = True
                    changed = True
                elif b and d and (not a) and (not e):
                    if priority is not None and priority[r, c] < priority[r + 1, c + 1]:
                        m[r + 1, c + 1] = True
                    else:
                        m[r, c] = True
                    changed = True
        if not changed:
            break
    return m


def _keep_largest_4cc(mask: np.ndarray) -> np.ndarray:
    rows, cols = mask.shape
    visited = np.zeros_like(mask, dtype=bool)
    best_comp: List[Tuple[int, int]] = []
    for r in range(rows):
        for c in range(cols):
            if mask[r, c] and not visited[r, c]:
                stack = [(r, c)]
                visited[r, c] = True
                comp = []
                while stack:
                    cr, cc = stack.pop()
                    comp.append((cr, cc))
                    for nr, nc in ((cr - 1, cc), (cr + 1, cc), (cr, cc - 1), (cr, cc + 1)):
                        if 0 <= nr < rows and 0 <= nc < cols and mask[nr, nc] and not visited[nr, nc]:
                            visited[nr, nc] = True
                            stack.append((nr, nc))
                if len(comp) > len(best_comp):
                    best_comp = comp
    out = np.zeros_like(mask, dtype=bool)
    for r, c in best_comp:
        out[r, c] = True
    return out


def build_pit_collar_cell_mask(pit_mask: np.ndarray) -> np.ndarray:
    """Convert (ny, nx) pit vertex mask into clean 4-connected (ny-1, nx-1) carved L-pit cell mask."""
    cell_pit = pit_mask[:-1, :-1] | pit_mask[:-1, 1:] | pit_mask[1:, :-1] | pit_mask[1:, 1:]
    dilated = _dilate_bool_3x3(cell_pit, COLLAR_DILATE_CELLS)
    dilated = _keep_largest_4cc(dilated)
    dilated = _remove_diagonal_pinches(dilated)
    return dilated


# ---------------------------------------------------------------------------
# Watertight Masked Terrain Solid & Delta Shells
# ---------------------------------------------------------------------------
def build_masked_terrain_solid(
    name: str,
    Z: np.ndarray,
    active_cells: np.ndarray,
    xs: np.ndarray,
    ys: np.ndarray,
    mat_top: bpy.types.Material,
    mat_skirt: bpy.types.Material,
    col: bpy.types.Collection,
) -> Tuple[bpy.types.Object, float, float, int]:
    """
    Build a 100% watertight carved L-pit terrain solid strictly over `active_cells`.
    - Top surface (mat 0): UV-mapped 1:1 to [0..1] over the full site grid.
    - Bottom datum (mat 1): Z = BASE_DATUM_Z.
    - Vertical cutaway skirt walls (mat 1): emitted on every active/inactive cell boundary.
    Returns (obj, bmesh_vol_m3, analytical_vol_m3, non_manifold_edges).
    """
    ny, nx = Z.shape
    nr, nc = active_cells.shape
    dx = float(xs[1] - xs[0])
    dy = float(ys[1] - ys[0])

    bm = bmesh.new()
    uv_layer = bm.loops.layers.uv.new("UVMap")
    top_v: Dict[Tuple[int, int], bmesh.types.BMVert] = {}
    bot_v: Dict[Tuple[int, int], bmesh.types.BMVert] = {}

    # Smooth ONLY the outer boundary vertices in XY (moving top & bottom together)
    # so the geological cutaway walls form crisp architectural lines instead of grid stair-steps.
    # Never touches pit vertices (Z < -0.001) and keeps every side wall strictly vertical & watertight.
    boundary_keys = set()
    adj_b: Dict[Tuple[int, int], set] = {}

    def _add_bedge(k0: Tuple[int, int], k1: Tuple[int, int]) -> None:
        boundary_keys.add(k0)
        boundary_keys.add(k1)
        adj_b.setdefault(k0, set()).add(k1)
        adj_b.setdefault(k1, set()).add(k0)

    for r in range(nr):
        for c in range(nc):
            if not active_cells[r, c]:
                continue
            if r == 0 or not active_cells[r - 1, c]:
                _add_bedge((r, c), (r, c + 1))
            if r == nr - 1 or not active_cells[r + 1, c]:
                _add_bedge((r + 1, c + 1), (r + 1, c))
            if c == 0 or not active_cells[r, c - 1]:
                _add_bedge((r + 1, c), (r, c))
            if c == nc - 1 or not active_cells[r, c + 1]:
                _add_bedge((r, c + 1), (r + 1, c + 1))

    xy_pos: Dict[Tuple[int, int], Tuple[float, float]] = {
        k: (float(xs[k[1]]), float(ys[k[0]])) for k in boundary_keys
    }
    for _ in range(8):
        nxt: Dict[Tuple[int, int], Tuple[float, float]] = {}
        for k, (px, py) in xy_pos.items():
            nbs = list(adj_b.get(k, ()))
            if len(nbs) == 2 and abs(float(Z[k[0], k[1]])) < 1e-4:
                x0, y0 = xy_pos[nbs[0]]
                x1, y1 = xy_pos[nbs[1]]
                nxt[k] = (0.5 * px + 0.25 * (x0 + x1), 0.5 * py + 0.25 * (y0 + y1))
            else:
                nxt[k] = (px, py)
        xy_pos = nxt

    def get_xy(r: int, c: int) -> Tuple[float, float]:
        pos = xy_pos.get((r, c))
        return pos if pos is not None else (float(xs[c]), float(ys[r]))

    def get_tv(r: int, c: int) -> bmesh.types.BMVert:
        key = (r, c)
        v = top_v.get(key)
        if v is None:
            px, py = get_xy(r, c)
            v = bm.verts.new((px, py, float(Z[r, c])))
            top_v[key] = v
        return v

    def get_bv(r: int, c: int) -> bmesh.types.BMVert:
        key = (r, c)
        v = bot_v.get(key)
        if v is None:
            px, py = get_xy(r, c)
            v = bm.verts.new((px, py, float(BASE_DATUM_Z)))
            bot_v[key] = v
        return v

    x_span = float(xs[-1] - xs[0])
    y_span = float(ys[-1] - ys[0])

    def uv_of(r: int, c: int) -> Tuple[float, float]:
        px, py = get_xy(r, c)
        return ((px - float(xs[0])) / x_span, (py - float(ys[0])) / y_span)

    def quad_area_xy(p0, p1, p2, p3) -> float:
        a1 = 0.5 * abs((p1[0] - p0[0]) * (p2[1] - p0[1]) - (p2[0] - p0[0]) * (p1[1] - p0[1]))
        a2 = 0.5 * abs((p2[0] - p0[0]) * (p3[1] - p0[1]) - (p3[0] - p0[0]) * (p2[1] - p0[1]))
        return a1 + a2

    analytical_vol = 0.0
    for r in range(nr):
        for c in range(nc):
            if not active_cells[r, c]:
                continue

            p00 = get_xy(r, c)
            p01 = get_xy(r, c + 1)
            p11 = get_xy(r + 1, c + 1)
            p10 = get_xy(r + 1, c)
            cell_area = quad_area_xy(p00, p01, p11, p10)
            z_avg = 0.25 * (float(Z[r, c]) + float(Z[r, c + 1]) + float(Z[r + 1, c]) + float(Z[r + 1, c + 1]))
            analytical_vol += (z_avg - BASE_DATUM_Z) * cell_area

            # Top quad (+Z normal: CCW in XY when xs grows +X and ys grows +Y)
            f_top = bm.faces.new((
                get_tv(r, c),
                get_tv(r, c + 1),
                get_tv(r + 1, c + 1),
                get_tv(r + 1, c),
            ))
            f_top.material_index = 0
            f_top.smooth = True
            uvs = (uv_of(r, c), uv_of(r, c + 1), uv_of(r + 1, c + 1), uv_of(r + 1, c))
            for loop, uv in zip(f_top.loops, uvs):
                loop[uv_layer].uv = uv

            # Bottom datum quad (-Z normal)
            f_bot = bm.faces.new((
                get_bv(r + 1, c),
                get_bv(r + 1, c + 1),
                get_bv(r, c + 1),
                get_bv(r, c),
            ))
            f_bot.material_index = 1
            f_bot.smooth = False

            # Exposed geological cutaway side walls along active/inactive borders
            # South edge (r == 0 or inactive south neighbor): outward normal -Y
            if r == 0 or not active_cells[r - 1, c]:
                f = bm.faces.new((get_tv(r, c), get_bv(r, c), get_bv(r, c + 1), get_tv(r, c + 1)))
                f.material_index = 1
            # North edge: outward normal +Y
            if r == nr - 1 or not active_cells[r + 1, c]:
                f = bm.faces.new((get_tv(r + 1, c + 1), get_bv(r + 1, c + 1), get_bv(r + 1, c), get_tv(r + 1, c)))
                f.material_index = 1
            # West edge: outward normal -X
            if c == 0 or not active_cells[r, c - 1]:
                f = bm.faces.new((get_tv(r + 1, c), get_bv(r + 1, c), get_bv(r, c), get_tv(r, c)))
                f.material_index = 1
            # East edge: outward normal +X
            if c == nc - 1 or not active_cells[r, c + 1]:
                f = bm.faces.new((get_tv(r, c + 1), get_bv(r, c + 1), get_bv(r + 1, c + 1), get_tv(r + 1, c + 1)))
                f.material_index = 1

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.edges.ensure_lookup_table()
    non_manifold = sum(1 for e in bm.edges if not e.is_manifold)
    volume_m3 = float(bm.calc_volume(signed=False))

    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()

    obj = bpy.data.objects.new(name, mesh)
    obj.data.materials.append(mat_top)
    obj.data.materials.append(mat_skirt)
    obj["volume_m3"] = round(volume_m3, 2)
    obj["analytical_volume_m3"] = round(analytical_vol, 2)
    obj["non_manifold_edges"] = int(non_manifold)
    link_to_collection(obj, col)
    return obj, volume_m3, analytical_vol, non_manifold


def build_masked_delta_shell(
    name: str,
    Z_upper: np.ndarray,
    Z_lower: np.ndarray,
    pit_cell_mask: np.ndarray,
    xs: np.ndarray,
    ys: np.ndarray,
    mat: bpy.types.Material,
    col: bpy.types.Collection,
    min_cell_height: float = 0.02,
    z_visual_offset: float = 0.025,
) -> Tuple[Optional[bpy.types.Object], float, int]:
    """
    Build a watertight translucent volumetric delta shell strictly where
    Z_upper > Z_lower inside the carved L-pit mask (0 non-manifold edges).
    """
    H_vert = np.maximum(Z_upper - Z_lower, 0.0)
    H_cell = 0.25 * (H_vert[:-1, :-1] + H_vert[:-1, 1:] + H_vert[1:, :-1] + H_vert[1:, 1:])

    active = pit_cell_mask & (H_cell >= min_cell_height)
    if not np.any(active):
        return None, 0.0, 0

    active = _remove_diagonal_pinches(active, H_cell)
    nr, nc = active.shape

    Z_top_eff = np.maximum(Z_upper, Z_lower) + z_visual_offset
    Z_bot_eff = Z_lower + z_visual_offset
    Z_top_eff = np.maximum(Z_top_eff, Z_bot_eff + 0.002)

    bm = bmesh.new()
    top_v: Dict[Tuple[int, int], bmesh.types.BMVert] = {}
    bot_v: Dict[Tuple[int, int], bmesh.types.BMVert] = {}

    def get_tv(r: int, c: int) -> bmesh.types.BMVert:
        key = (r, c)
        v = top_v.get(key)
        if v is None:
            v = bm.verts.new((float(xs[c]), float(ys[r]), float(Z_top_eff[r, c])))
            top_v[key] = v
        return v

    def get_bv(r: int, c: int) -> bmesh.types.BMVert:
        key = (r, c)
        v = bot_v.get(key)
        if v is None:
            v = bm.verts.new((float(xs[c]), float(ys[r]), float(Z_bot_eff[r, c])))
            bot_v[key] = v
        return v

    for r in range(nr):
        for c in range(nc):
            if not active[r, c]:
                continue

            f_top = bm.faces.new((get_tv(r, c), get_tv(r, c + 1), get_tv(r + 1, c + 1), get_tv(r + 1, c)))
            f_top.smooth = True

            f_bot = bm.faces.new((get_bv(r + 1, c), get_bv(r + 1, c + 1), get_bv(r, c + 1), get_bv(r, c)))
            f_bot.smooth = True

            if r == 0 or not active[r - 1, c]:
                bm.faces.new((get_tv(r, c), get_bv(r, c), get_bv(r, c + 1), get_tv(r, c + 1)))
            if r == nr - 1 or not active[r + 1, c]:
                bm.faces.new((get_tv(r + 1, c + 1), get_bv(r + 1, c + 1), get_bv(r + 1, c), get_tv(r + 1, c)))
            if c == 0 or not active[r, c - 1]:
                bm.faces.new((get_tv(r + 1, c), get_bv(r + 1, c), get_bv(r, c), get_tv(r, c)))
            if c == nc - 1 or not active[r, c + 1]:
                bm.faces.new((get_tv(r, c + 1), get_bv(r, c + 1), get_bv(r + 1, c + 1), get_tv(r + 1, c + 1)))

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.edges.ensure_lookup_table()
    non_manifold = sum(1 for e in bm.edges if not e.is_manifold)
    volume_m3 = float(bm.calc_volume(signed=False))

    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()

    obj = bpy.data.objects.new(name, mesh)
    obj.data.materials.append(mat)
    obj["volume_m3"] = round(volume_m3, 2)
    obj["non_manifold_edges"] = int(non_manifold)
    link_to_collection(obj, col)
    return obj, volume_m3, non_manifold


# ---------------------------------------------------------------------------
# Pit Rim Datum Curb, Terrace Rim Accents, Depth Ruler & HUD Plaque
# ---------------------------------------------------------------------------
def build_polygon_curb(
    name: str,
    pts_xy: List[List[float]],
    width: float,
    height: float,
    z_base: float,
    closed: bool,
    mat: bpy.types.Material,
    col: bpy.types.Collection,
) -> bpy.types.Object:
    """Build a crisp watertight extruded rectangular curb along a 2D polyline/polygon."""
    bm = bmesh.new()
    n = len(pts_xy)
    half_w = width * 0.5
    segs = n if closed else n - 1
    for i in range(segs):
        p0 = Vector((pts_xy[i][0], pts_xy[i][1], 0.0))
        p1 = Vector((pts_xy[(i + 1) % n][0], pts_xy[(i + 1) % n][1], 0.0))
        d = p1 - p0
        seg_len = d.length
        if seg_len < 1e-4:
            continue
        t = d / seg_len
        nrm = Vector((-t.y, t.x, 0.0)) * half_w
        # Extend slightly at joints so corners miter cleanly without gaps
        ext = t * half_w
        a = p0 - ext
        b = p1 + ext
        c0 = bm.verts.new((a.x - nrm.x, a.y - nrm.y, z_base))
        c1 = bm.verts.new((a.x + nrm.x, a.y + nrm.y, z_base))
        c2 = bm.verts.new((b.x + nrm.x, b.y + nrm.y, z_base))
        c3 = bm.verts.new((b.x - nrm.x, b.y - nrm.y, z_base))
        t0 = bm.verts.new((a.x - nrm.x, a.y - nrm.y, z_base + height))
        t1 = bm.verts.new((a.x + nrm.x, a.y + nrm.y, z_base + height))
        t2 = bm.verts.new((b.x + nrm.x, b.y + nrm.y, z_base + height))
        t3 = bm.verts.new((b.x - nrm.x, b.y - nrm.y, z_base + height))
        bm.faces.new((t0, t1, t2, t3))
        bm.faces.new((c3, c2, c1, c0))
        bm.faces.new((c0, c1, t1, t0))
        bm.faces.new((c1, c2, t2, t1))
        bm.faces.new((c2, c3, t3, t2))
        bm.faces.new((c3, c0, t0, t3))

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    obj.data.materials.append(mat)
    link_to_collection(obj, col)
    return obj


def _make_box(
    name: str,
    center: Tuple[float, float, float],
    size: Tuple[float, float, float],
    mat: bpy.types.Material,
    col: bpy.types.Collection,
) -> bpy.types.Object:
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    sx, sy, sz = size
    cx, cy, cz = center
    for v in bm.verts:
        v.co.x = v.co.x * sx + cx
        v.co.y = v.co.y * sy + cy
        v.co.z = v.co.z * sz + cz
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    obj.data.materials.append(mat)
    link_to_collection(obj, col)
    return obj


def build_depth_ruler(
    ruler_xy: Tuple[float, float],
    cam_iso: bpy.types.Object,
    mat_gold: bpy.types.Material,
    mat_text: bpy.types.Material,
    col: bpy.types.Collection,
) -> None:
    """Build 0m..-4m gold depth ruler pole, ticks, and camera-facing labels."""
    rx, ry = ruler_xy
    # Vertical pole from Z = 0.0 down to Z = -4.5m
    _make_box(
        "DepthRuler_Pole",
        center=(rx, ry, BASE_DATUM_Z * 0.5),
        size=(0.24, 0.24, abs(BASE_DATUM_Z)),
        mat=mat_gold,
        col=col,
    )

    # Camera-facing orientation for 3D font labels
    cam_rot = cam_iso.matrix_world.to_quaternion()

    for d_m in (0, -1, -2, -3, -4):
        lbl = "0m (Grade)" if d_m == 0 else f"{d_m}m"
        tag = f"{abs(d_m)}m" if d_m == 0 else f"m{abs(d_m)}m"
        _make_box(
            f"DepthTick_{tag}",
            center=(rx - 0.55, ry, float(d_m)),
            size=(0.95, 0.14, 0.12),
            mat=mat_gold,
            col=col,
        )

        fcurve = bpy.data.curves.new(f"DepthLabel_{tag}", type="FONT")
        fcurve.body = lbl
        fcurve.size = 0.78
        fcurve.align_x = "RIGHT"
        fcurve.align_y = "CENTER"
        fcurve.extrude = 0.03
        tobj = bpy.data.objects.new(f"DepthLabel_{tag}", fcurve)
        tobj.location = (rx - 1.30, ry, float(d_m))
        tobj.rotation_mode = "QUATERNION"
        tobj.rotation_quaternion = cam_rot
        tobj.data.materials.append(mat_text)
        if hasattr(tobj, "visible_shadow"):
            tobj.visible_shadow = False
        link_to_collection(tobj, col)


def build_hud_plaque(
    ms: dict,
    cam_iso: bpy.types.Object,
    scale_iqr_pct: float,
    mat_panel: bpy.types.Material,
    mat_text: bpy.types.Material,
    col: bpy.types.Collection,
) -> None:
    """Build camera-aligned floating volumetric telemetry plaque in upper-left of isometric frame."""
    code = ms["code"]
    date = ms["date"]
    phase = ms["phase"]
    wk_cut = ms["weekly_cut_m3"]
    wk_fill = ms["weekly_fill_m3"]
    cum_net = ms["cum_net_excavated_m3"]
    ci_lo = ms["ci_low_m3"]
    ci_hi = ms["ci_high_m3"]
    max_d = ms["max_pit_depth_m"]
    act_area = float(ms.get("active_pit_area_m2", 0.0))

    lines = [
        f"ZONE 1 (CIVIL) {code} ({date})  |  {phase}",
        f"Active Pit: {act_area:,.0f} m2  |  Weekly Cut (Red): {wk_cut:,.1f} m3  |  Fill (Green): {wk_fill:,.1f} m3",
        f"Cum. Net: {cum_net:,.1f} m3  (CI: {ci_lo:,.0f}..{ci_hi:,.0f} m3 | Max Depth: -{max_d:.2f} m)",
        f"Dual-Cam MoGe-2 + SAM 2.1 Hybrid AI Rim  |  Scale IQR ±{scale_iqr_pct:.1f}% (No LiDAR)",
    ]

    # Position plaque cleanly in upper-left sky of 16:9 frame (dist = 18m in front of camera)
    dist = 18.0
    cam_mat = cam_iso.matrix_world
    cam_rot = cam_mat.to_quaternion()

    local_center = Vector((-3.60, 3.65, -dist))
    world_center = cam_mat @ local_center

    # Backing plaque (shadow-disabled so it never casts a shadow onto the pit)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    pw, ph, pd = 9.2, 1.72, 0.04
    for v in bm.verts:
        v.co.x *= pw
        v.co.y *= ph
        v.co.z *= pd
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new("HUD_Telemetry_Plaque")
    bm.to_mesh(mesh)
    bm.free()
    plaque = bpy.data.objects.new("HUD_Telemetry_Plaque", mesh)
    plaque.location = world_center
    plaque.rotation_mode = "QUATERNION"
    plaque.rotation_quaternion = cam_rot
    plaque.data.materials.append(mat_panel)
    if hasattr(plaque, "visible_shadow"):
        plaque.visible_shadow = False
    link_to_collection(plaque, col)

    # Telemetry Text slightly in front of plaque (+0.06 in camera local Z)
    fcurve = bpy.data.curves.new("HUD_Telemetry_Text", type="FONT")
    fcurve.body = "\n".join(lines)
    fcurve.size = 0.215
    fcurve.space_line = 1.42
    fcurve.align_x = "CENTER"
    fcurve.align_y = "CENTER"
    fcurve.extrude = 0.006
    tobj = bpy.data.objects.new("HUD_Telemetry_Text", fcurve)
    tobj.location = cam_mat @ (local_center + Vector((0.0, 0.0, 0.06)))
    tobj.rotation_mode = "QUATERNION"
    tobj.rotation_quaternion = cam_rot
    tobj.data.materials.append(mat_text)
    if hasattr(tobj, "visible_shadow"):
        tobj.visible_shadow = False
    link_to_collection(tobj, col)


# ---------------------------------------------------------------------------
# Cameras (Calibrated Cam1, Calibrated Cam2, Isometric Cutaway)
# ---------------------------------------------------------------------------
def build_calibrated_camera(name: str, cam_cal: dict, col: bpy.types.Collection) -> bpy.types.Object:
    cam_data = bpy.data.cameras.new(name)
    cam_data.lens = float(cam_cal["blender_lens_mm_36mm_sensor"])
    cam_data.sensor_width = 36.0
    cam_data.sensor_fit = "HORIZONTAL"
    cam_data.clip_start = 0.5
    cam_data.clip_end = 500.0

    cam_obj = bpy.data.objects.new(name, cam_data)
    pos = cam_cal["camera_world_pos_m"]
    R_b = cam_cal["R_blender_cam_to_world"]

    mat4 = Matrix((
        (R_b[0][0], R_b[0][1], R_b[0][2], pos[0]),
        (R_b[1][0], R_b[1][1], R_b[1][2], pos[1]),
        (R_b[2][0], R_b[2][1], R_b[2][2], pos[2]),
        (0.0, 0.0, 0.0, 1.0),
    ))
    cam_obj.matrix_world = mat4
    link_to_collection(cam_obj, col)
    return cam_obj


def build_isometric_camera(
    center_xy: Tuple[float, float],
    col: bpy.types.Collection,
) -> bpy.types.Object:
    cx, cy = center_xy
    cam_data = bpy.data.cameras.new("Cam_Isometric_Cutaway")
    cam_data.lens = 40.0
    cam_data.sensor_width = 36.0
    cam_data.sensor_fit = "HORIZONTAL"
    cam_data.clip_start = 0.5
    cam_data.clip_end = 500.0

    cam_obj = bpy.data.objects.new("Cam_Isometric_Cutaway", cam_data)
    # Elevated SE vantage cleanly framing expanded 56m x 46m Master Block + HUD + Depth Ruler
    cam_pos = Vector((cx + 44.0, cy - 54.0, 39.0))
    target = Vector((cx - 3.5, cy + 4.5, -1.6))
    direction = target - cam_pos
    rot_quat = direction.to_track_quat("-Z", "Y")
    cam_obj.location = cam_pos
    cam_obj.rotation_mode = "QUATERNION"
    cam_obj.rotation_quaternion = rot_quat
    link_to_collection(cam_obj, col)
    bpy.context.view_layer.update()
    return cam_obj


# ---------------------------------------------------------------------------
# Live GLB Export Inside Blender MCP
# ---------------------------------------------------------------------------
def export_current_scene_glb(week_num: int) -> Path:
    """Export only the web-viewer earthworks collections/objects to weekN.glb."""
    GLB_DIR.mkdir(parents=True, exist_ok=True)
    out_path = GLB_DIR / f"week{week_num}.glb"
    keep_prefixes = ("01_", "02_", "03_", "04_")

    # Temporarily unhide cumulative cut so glTF exporter includes it cleanly
    restored_vis: List[Tuple[bpy.types.Object, bool, bool]] = []
    bpy.ops.object.select_all(action="DESELECT")
    n_selected = 0
    for obj in bpy.context.scene.objects:
        if obj.type != "MESH":
            continue
        in_keep = any(c.name.startswith(keep_prefixes) for c in obj.users_collection)
        is_curb = obj.name.startswith("Datum_Curb")
        is_ruler = obj.name == "DepthRuler_Pole" or obj.name.startswith("DepthTick_")
        if in_keep or is_curb or is_ruler:
            if obj.hide_viewport or obj.hide_render:
                restored_vis.append((obj, obj.hide_viewport, obj.hide_render))
                obj.hide_viewport = False
                obj.hide_render = False
            obj.select_set(True)
            n_selected += 1

    if n_selected == 0:
        raise RuntimeError(f"No exportable earthworks meshes found for week {week_num}")

    bpy.ops.export_scene.gltf(
        filepath=str(out_path),
        export_format="GLB",
        use_selection=True,
        export_apply=True,
    )

    for obj, hv, hr in restored_vis:
        obj.hide_viewport = hv
        obj.hide_render = hr
    bpy.ops.object.select_all(action="DESELECT")
    return out_path


# ---------------------------------------------------------------------------
# Main Per-Week Live MCP Entrypoint
# ---------------------------------------------------------------------------
def build_and_export_week(week_code: str, render_images: bool = True, export_glb: bool = True) -> dict:
    """
    Build one Zone 1 milestone (e.g. 'W06') live inside the active Blender MCP session:
      1. Safe in-place `clear_scene_clean()`
      2. Watertight carved L-pit solid + weekly Cut/Fill + cumulative Cut shells
      3. Calibrated Cam1 + Cam2 + Isometric camera + Depth Ruler + HUD plaque
      4. Save compressed .blend + render Cam1/Cam2/Isometric PNGs + export weekN.glb
      5. Persist per-week stats JSON under _build_state/WXX.json for final report
    """
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    RENDER_DIR.mkdir(parents=True, exist_ok=True)
    GLB_DIR.mkdir(parents=True, exist_ok=True)
    STATE_DIR.mkdir(parents=True, exist_ok=True)

    cal = json.loads(CAL_PATH.read_text(encoding="utf-8"))
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    milestones = manifest["milestones"]

    ms_idx = next((i for i, m in enumerate(milestones) if m["code"] == week_code), None)
    if ms_idx is None:
        raise ValueError(f"Unknown week_code: {week_code}")
    ms = milestones[ms_idx]
    week_num = int(ms["milestone_index"])
    date_str = ms["date"]

    bounds = cal["site_bounds_m"]
    gs = cal["grid_spec"]
    x_min, x_max = float(bounds["x_min"]), float(bounds["x_max"])
    y_min, y_max = float(bounds["y_min"]), float(bounds["y_max"])
    nx, ny = int(gs["nx"]), int(gs["ny"])
    xs = np.linspace(x_min, x_max, nx, dtype=np.float64)
    ys = np.linspace(y_min, y_max, ny, dtype=np.float64)

    pit_mask = np.load(HF_DIR / "pit_mask.npy").astype(bool)
    active_collar_cells = build_pit_collar_cell_mask(pit_mask)
    pit_cells = pit_mask[:-1, :-1] | pit_mask[:-1, 1:] | pit_mask[1:, :-1] | pit_mask[1:, 1:]

    Z_cur = np.load(HF_DIR / f"{week_code}_fused_heightfield.npy").astype(np.float64)
    Z_w01 = np.load(HF_DIR / "W01_fused_heightfield.npy").astype(np.float64)
    if ms_idx > 0:
        prev_code = milestones[ms_idx - 1]["code"]
        Z_prev = np.load(HF_DIR / f"{prev_code}_fused_heightfield.npy").astype(np.float64)
    else:
        Z_prev = Z_cur.copy()

    # Compute centroid of active carved L-pit
    ar, ac = np.where(active_collar_cells)
    cx = float(np.mean(xs[ac]))
    cy = float(np.mean(ys[ar]))

    # Find exposed southernmost collar edge point for flush depth-ruler placement
    south_r = int(np.min(ar))
    south_cs = ac[ar == south_r]
    ruler_xy = (float(xs[int(np.min(south_cs))]) - 0.65, float(ys[south_r]) - 0.65)

    # 1. Reset scene cleanly
    clear_scene_clean()
    scene = bpy.context.scene
    engine_name = configure_render_and_world(scene)

    # 2. Create 6 clean Outliner collections
    col_ctx = ensure_collection("00_Site_Context")
    col_ter = ensure_collection("01_Soilworks_Terrain")
    col_rim = ensure_collection("02_Bench_Rim_Markers")
    col_wk = ensure_collection("03_Volumetric_Delta_Weekly")
    col_cum = ensure_collection("04_Volumetric_Cumulative_vs_W01")
    col_hud = ensure_collection("05_HUD_Annotations")

    # 3. Lighting & Cameras
    setup_studio_lighting(col_ctx, (cx, cy))
    cam1 = build_calibrated_camera("Cam1_Elevated_Calibrated", cal["cameras"]["cam1"], col_ctx)
    cam2 = build_calibrated_camera("Cam2_Roadside_Calibrated", cal["cameras"]["cam2"], col_ctx)
    cam_iso = build_isometric_camera((cx, cy), col_ctx)
    scene.camera = cam_iso

    # 4. Materials
    strata_path = TEX_DIR / f"{week_code}_soil_strata_map.png"
    ortho_path = TEX_DIR / f"{week_code}_dual_ortho_photo.png"
    mat_top = make_soil_top_material(week_code, strata_path, ortho_path)
    mat_skirt = make_geological_skirt_material()
    mat_cut = make_translucent_vol_material("Mat_Weekly_Cut_Red", (0.90, 0.14, 0.10, 0.48))
    mat_fill = make_translucent_vol_material("Mat_Weekly_Fill_Green", (0.14, 0.78, 0.34, 0.48))
    mat_cum = make_translucent_vol_material("Mat_Cum_Cut_Amber", (0.95, 0.62, 0.08, 0.36))
    mat_gold = make_solid_material("Mat_Datum_Gold", (0.92, 0.75, 0.28), metallic=0.45, roughness=0.30, emission=0.14)
    mat_rim_accent = make_solid_material("Mat_Terrace_Rim", (0.74, 0.77, 0.80), metallic=0.10, roughness=0.55)
    mat_hud_bg = make_solid_material("Mat_HUD_Panel", (0.10, 0.12, 0.15), roughness=0.85, alpha=0.82)
    mat_hud_txt = make_solid_material("Mat_HUD_Text", (0.96, 0.97, 0.99), roughness=0.40, emission=0.90)

    # 5. Watertight Carved L-Pit Terrain Solid
    ter_obj, ter_vol, ter_ana_vol, ter_nm = build_masked_terrain_solid(
        f"MoGe2_Terrain_{week_code}",
        Z_cur,
        active_collar_cells,
        xs,
        ys,
        mat_top,
        mat_skirt,
        col_ter,
    )

    # 6. Master Site Block Outline + Evolving Per-Week Gold Active Pit Rim (#5 SAM 2.1 Hybrid)
    master_rim_pts = cal["pit_rim_world_xy_m"]
    if len(master_rim_pts) >= 3:
        build_polygon_curb(
            "Datum_Curb_MasterBlock",
            master_rim_pts,
            width=0.22,
            height=0.24,
            z_base=-0.10,
            closed=True,
            mat=mat_rim_accent,
            col=col_ctx,
        )

    weekly_rims = cal.get("weekly_pit_rims_world_xy_m", {})
    w_rim_pts = weekly_rims.get(week_code, [])
    if len(w_rim_pts) >= 3:
        build_polygon_curb(
            f"Datum_Curb_PitRim_{week_code}",
            w_rim_pts,
            width=0.28,
            height=0.56,
            z_base=-0.36,
            closed=True,
            mat=mat_gold,
            col=col_rim,
        )

    # 7. Watertight Weekly Cut / Fill & Cumulative Cut Shells
    wk_cut_obj, wk_cut_bvol, wk_cut_nm = build_masked_delta_shell(
        f"Weekly_Cut_Removed_{week_code}", Z_prev, Z_cur, pit_cells, xs, ys, mat_cut, col_wk
    )
    wk_fill_obj, wk_fill_bvol, wk_fill_nm = build_masked_delta_shell(
        f"Weekly_Fill_Stockpile_{week_code}", Z_cur, Z_prev, pit_cells, xs, ys, mat_fill, col_wk
    )
    cum_cut_obj, cum_cut_bvol, cum_cut_nm = build_masked_delta_shell(
        f"Cumulative_Cut_vs_W01_{week_code}", Z_w01, Z_cur, pit_cells, xs, ys, mat_cum, col_cum, z_visual_offset=0.045
    )
    if cum_cut_obj is not None:
        cum_cut_obj.hide_viewport = True
        cum_cut_obj.hide_render = True

    # 8. Depth Ruler & HUD Telemetry Plaque
    scale_iqr_pct = float(cal["scale_grounding"]["scale_uncertainty_pct"])
    build_depth_ruler(ruler_xy, cam_iso, mat_gold, mat_hud_txt, col_hud)
    build_hud_plaque(ms, cam_iso, scale_iqr_pct, mat_hud_bg, mat_hud_txt, col_hud)

    # 9. Embed Scene Metadata & Save Compressed .blend
    ter_vol_dev_pct = abs(ter_vol - ter_ana_vol) / max(ter_ana_vol, 1.0) * 100.0
    stats = {
        "milestone_index": week_num,
        "code": week_code,
        "date": date_str,
        "phase": ms["phase"],
        "render_engine": engine_name,
        "calibration_mode": cal["calibration_mode"],
        "ai_boundary_method": cal.get("ai_boundary_method", ""),
        "pit_area_m2": float(bounds["pit_area_m2"]),
        "active_pit_area_m2": float(ms.get("active_pit_area_m2", bounds["pit_area_m2"])),
        "base_datum_z_m": BASE_DATUM_Z,
        "terrain_bmesh_vol_m3": round(ter_vol, 2),
        "terrain_analytical_vol_m3": round(ter_ana_vol, 2),
        "terrain_vol_dev_pct": round(ter_vol_dev_pct, 4),
        "terrain_non_manifold_edges": int(ter_nm),
        "weekly_cut_analytical_m3": float(ms["weekly_cut_m3"]),
        "weekly_cut_bmesh_m3": round(wk_cut_bvol, 2),
        "weekly_cut_non_manifold_edges": int(wk_cut_nm),
        "weekly_fill_analytical_m3": float(ms["weekly_fill_m3"]),
        "weekly_fill_bmesh_m3": round(wk_fill_bvol, 2),
        "weekly_fill_non_manifold_edges": int(wk_fill_nm),
        "cum_cut_analytical_m3": float(ms["cum_cut_vs_w01_m3"]),
        "cum_cut_bmesh_m3": round(cum_cut_bvol, 2),
        "cum_cut_non_manifold_edges": int(cum_cut_nm),
        "cum_net_excavated_m3": float(ms["cum_net_excavated_m3"]),
        "ci_low_m3": float(ms["ci_low_m3"]),
        "ci_high_m3": float(ms["ci_high_m3"]),
        "avg_pit_depth_m": float(ms["avg_pit_depth_m"]),
        "max_pit_depth_m": float(ms["max_pit_depth_m"]),
        "total_non_manifold_edges": int(ter_nm + wk_cut_nm + wk_fill_nm + cum_cut_nm),
    }

    scene["zone_id"] = "civil"
    scene["milestone_code"] = week_code
    scene["milestone_date"] = date_str
    scene["cum_net_excavated_m3"] = float(ms["cum_net_excavated_m3"])
    scene["calibration_mode"] = cal["calibration_mode"]
    scene["volumetrics_json"] = json.dumps(stats)

    bpy.ops.file.pack_all()
    blend_path = OUT_ROOT / f"civil_{week_code}_{date_str}.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(blend_path), compress=True)
    stats["blend_path"] = str(blend_path)

    # 10. Render Verification Views
    renders: Dict[str, str] = {}
    if render_images:
        # 10a. Isometric Cutaway (HUD + Weekly Cut/Fill visible)
        scene.camera = cam_iso
        p_iso = RENDER_DIR / f"{week_code}_isometric_cutaway.png"
        scene.render.filepath = str(p_iso)
        bpy.ops.render.render(write_still=True)
        renders["isometric"] = str(p_iso)

        # Hide HUD & weekly deltas for pure terrain-vs-photo CCTV camera checks
        hud_hidden = []
        for c_hide in (col_hud, col_wk):
            for o in c_hide.objects:
                hud_hidden.append((o, o.hide_render))
                o.hide_render = True

        # 10b. Calibrated Cam1 View
        scene.camera = cam1
        p_c1 = RENDER_DIR / f"{week_code}_cam1_angle.png"
        scene.render.filepath = str(p_c1)
        bpy.ops.render.render(write_still=True)
        renders["cam1"] = str(p_c1)

        # 10c. Calibrated Cam2 View (W04..W09 when cam2 is active)
        if week_num >= 4:
            scene.camera = cam2
            p_c2 = RENDER_DIR / f"{week_code}_cam2_angle.png"
            scene.render.filepath = str(p_c2)
            bpy.ops.render.render(write_still=True)
            renders["cam2"] = str(p_c2)

        # Restore HUD & weekly deltas and reset active camera to Isometric
        for o, hr in hud_hidden:
            o.hide_render = hr
        scene.camera = cam_iso

    stats["renders"] = renders

    # 11. Export Web-Ready GLB Directly From Live Blender MCP
    if export_glb:
        glb_path = export_current_scene_glb(week_num)
        stats["glb_path"] = str(glb_path)
        stats["glb_size_kb"] = round(glb_path.stat().st_size / 1024.0, 1)

    (STATE_DIR / f"{week_code}.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")
    return stats


def write_volumetrics_report() -> dict:
    """Aggregate all per-week build states into volumetrics_report.json and .csv."""
    rows = []
    for w in range(1, 10):
        p = STATE_DIR / f"W{w:02d}.json"
        if p.exists():
            rows.append(json.loads(p.read_text(encoding="utf-8")))

    report = {
        "zone_id": "civil",
        "calibration_mode": "dual_cam_hfloor_decomp_multicue_no_lidar",
        "primary_depth_model": "Ruicheng/moge-2-vitl-normal (Dual-View)",
        "secondary_ci_model": "facebook/map-anything-apache (Multi-View Posed)",
        "n_milestones": len(rows),
        "milestones": rows,
    }
    json_path = OUT_ROOT / "volumetrics_report.json"
    json_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    csv_path = OUT_ROOT / "volumetrics_report.csv"
    if rows:
        fieldnames = [
            "milestone_index",
            "code",
            "date",
            "phase",
            "active_pit_area_m2",
            "terrain_bmesh_vol_m3",
            "terrain_analytical_vol_m3",
            "terrain_vol_dev_pct",
            "weekly_cut_analytical_m3",
            "weekly_cut_bmesh_m3",
            "weekly_fill_analytical_m3",
            "weekly_fill_bmesh_m3",
            "cum_cut_analytical_m3",
            "cum_cut_bmesh_m3",
            "cum_net_excavated_m3",
            "ci_low_m3",
            "ci_high_m3",
            "avg_pit_depth_m",
            "max_pit_depth_m",
            "total_non_manifold_edges",
            "glb_size_kb",
        ]
        with csv_path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for r in rows:
                writer.writerow({k: r.get(k, "") for k in fieldnames})

    return report
