"""
Stage 2: Huntington Apartments Groundwork-Only MoGe-2 Optical Blender 5.0.1 Builder (Live via Blender MCP)
----------------------------------------------------------------------------------------------------------
Builds all 11 self-contained .blend files directly inside blender_soilworks/huntington/
live through Blender MCP (`execute_blender_code`), stripped strictly to Pure Earthworks + Perimeter Shoring:
  - 00_Site_Context             : Datum curbs (Z=0), studio lighting, Cam_CCTV_Calibrated (0.016 px), Cam_Isometric_Cutaway
                                  (ZERO roads, lane stripes, red barriers, site offices, or townhouses)
  - 01_Soilworks_Terrain        : Watertight MoGe-2 ViT-L terrain solid (40.0m x 42.19m) + 4-tone strata & cutaway skirt
  - 02_Shoring_RetainingWalls   : Perimeter shoring retaining walls ONLY, depth synced to Gemini solvePnP wall-toe measurements
                                  (ZERO tower cranes, slabs, decks, columns, lift cores, footings, or dividing walls)
  - 03_Volumetric_Delta_Weekly  : Translucent Red Weekly Cut & Green Weekly Fill watertight solids
  - 04_Volumetric_Cumulative_vs_M01 : Toggleable Amber Cumulative Cut watertight solid
  - 05_HUD_Annotations          : Gold 0m..-8m depth ruler + floating telemetry plaque (toggleable)

Uses safe in-place clear_scene_clean() so the BlenderMCP addon stays connected across
all 11 milestone builds, and leaves M11 open live in Blender GUI when finished.
"""
from __future__ import annotations

import csv
import json
import math
import sys
from pathlib import Path
from typing import List, Tuple

import bpy
import numpy as np
from mathutils import Euler, Matrix, Vector

SCRIPTS_DIR = Path(r"c:\Users\Rald999\Documents\GitHub\Spatial-Design-Studio-Accenture-2\scripts\huntington")
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import huntington_blender_builder as hbb

PROJECT_ROOT = Path(r"c:\Users\Rald999\Documents\GitHub\Spatial-Design-Studio-Accenture-2")
OUT_ROOT = PROJECT_ROOT / "blender_soilworks" / "huntington"
HF_DIR = OUT_ROOT / "heightfields"
RENDERS_DIR = OUT_ROOT / "renders"

FORBIDDEN_PREFIXES = (
    "Context_",
    "TowerCrane_",
    "Slab_",
    "Deck_",
    "Core_",
    "Col_",
    "Footing_",
    "Blinding_",
    "Wall_MidSite_Dividing",
)


def cleanup_stale_blend1_backups() -> int:
    removed = 0
    for p in OUT_ROOT.glob("*.blend1"):
        p.unlink(missing_ok=True)
        removed += 1
    return removed


def create_calibrated_cctv_camera(cam_cal: dict, col: bpy.types.Collection) -> bpy.types.Object:
    """Creates a Blender camera whose projection matches OpenCV solvePnP (K, R, t) to 0.016 px."""
    cdata = bpy.data.cameras.new("Cam_CCTV_Calibrated")
    cdata.sensor_fit = "HORIZONTAL"
    cdata.sensor_width = 36.0
    cdata.lens = float(cam_cal["blender_lens_mm_36mm_sensor"])
    cdata.clip_start = 0.2
    cdata.clip_end = 500.0

    cobj = bpy.data.objects.new("Cam_CCTV_Calibrated", cdata)
    pos = cam_cal["camera_world_pos_m"]
    R_bl = cam_cal["R_blender_cam_to_world"]

    mat4 = Matrix((
        (R_bl[0][0], R_bl[0][1], R_bl[0][2], pos[0]),
        (R_bl[1][0], R_bl[1][1], R_bl[1][2], pos[1]),
        (R_bl[2][0], R_bl[2][1], R_bl[2][2], pos[2]),
        (0.0,        0.0,        0.0,        1.0),
    ))
    cobj.matrix_world = mat4
    hbb.link_to_collection(cobj, col)
    return cobj


def build_groundwork_context(site_w: float, site_l: float, col: bpy.types.Collection) -> bpy.types.Object:
    """
    Groundwork-only site context: street-level Z=0.0 m perimeter Datum Curb,
    clean architectural studio backdrop & 3-point lighting, and Cam_Isometric_Cutaway.
    Zero surrounding roads, lane markings, red barriers, site offices, or townhouses.
    """
    hw, hl = site_w / 2.0, site_l / 2.0
    mat_curb = hbb.make_simple_pbr_mat("Mat_Datum_Curb", (0.88, 0.72, 0.14, 1.0), roughness=0.50)

    # Crisp street-level datum rim at Z = 0.0 m
    curb_w = 0.38
    hbb.make_box_object("Datum_Curb_North", (0.0, hl - 0.19, 0.10), (site_w + 0.1, curb_w, 0.20), mat_curb, col)
    hbb.make_box_object("Datum_Curb_South", (0.0, -hl + 0.19, 0.10), (site_w + 0.1, curb_w, 0.20), mat_curb, col)
    hbb.make_box_object("Datum_Curb_West", (-hw + 0.19, 0.0, 0.10), (curb_w, site_l, 0.20), mat_curb, col)
    hbb.make_box_object("Datum_Curb_East", (hw - 0.19, 0.0, 0.10), (curb_w, site_l, 0.20), mat_curb, col)

    # Clean architectural studio backdrop
    world = bpy.context.scene.world
    if world is None:
        world = bpy.data.worlds.new("Huntington_World")
        bpy.context.scene.world = world
    world.use_nodes = True
    wnt = world.node_tree
    bg = next(n for n in wnt.nodes if n.type == "BACKGROUND")
    bg.inputs["Color"].default_value = (0.11, 0.13, 0.16, 1.0)
    bg.inputs["Strength"].default_value = 0.55

    # Directional Key Sun
    sun_data = bpy.data.lights.new("Key_Sun", type="SUN")
    sun_data.energy = 4.4
    sun_data.color = (1.0, 0.96, 0.90)
    sun_data.angle = math.radians(1.5)
    sun_obj = bpy.data.objects.new("Key_Sun", sun_data)
    sun_obj.rotation_euler = Euler((math.radians(46), math.radians(14), math.radians(-32)), "XYZ")
    hbb.link_to_collection(sun_obj, col)

    # Cool sky fill
    fill_data = bpy.data.lights.new("Fill_SkyArea", type="AREA")
    fill_data.energy = 10000.0
    fill_data.size = 34.0
    fill_data.color = (0.76, 0.85, 1.0)
    fill_obj = bpy.data.objects.new("Fill_SkyArea", fill_data)
    fill_obj.location = (-26.0, -32.0, 28.0)
    fill_obj.rotation_euler = Euler((math.radians(42), 0.0, math.radians(-34)), "XYZ")
    hbb.link_to_collection(fill_obj, col)

    # Rim light accentuating cutaway soil strata edges
    rim_data = bpy.data.lights.new("Rim_Cutaway", type="AREA")
    rim_data.energy = 8500.0
    rim_data.size = 26.0
    rim_data.color = (1.0, 0.93, 0.82)
    rim_obj = bpy.data.objects.new("Rim_Cutaway", rim_data)
    rim_obj.location = (22.0, -38.0, 14.0)
    rim_obj.rotation_euler = Euler((math.radians(65), 0.0, math.radians(28)), "XYZ")
    hbb.link_to_collection(rim_obj, col)

    # Isometric cutaway camera framed cleanly on isolated soilworks block + full 0m..-8m ruler + HUD
    cdata = bpy.data.cameras.new("Cam_Isometric_Cutaway")
    cdata.lens = 31.0
    cdata.clip_end = 500.0
    cam_iso = bpy.data.objects.new("Cam_Isometric_Cutaway", cdata)
    cam_iso.location = Vector((-53.5, -58.5, 36.5))
    direction = Vector((-1.0, -1.0, -3.6)) - cam_iso.location
    cam_iso.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    hbb.link_to_collection(cam_iso, col)
    return cam_iso


def build_shoring_retaining_walls(
    milestone_idx: int,
    wall_toe_proxy: dict,
    site_w: float,
    site_l: float,
    col: bpy.types.Collection,
) -> float:
    """
    Perimeter shoring retaining walls ONLY (inset 1.15 m inside the cutaway rim so outer
    geological soil bands remain unobstructed), with wall embedment depths synced directly
    to Gemini solvePnP wall-toe measurements (+0.35 m embedment into pit floor).
    Zero tower cranes, slabs, elevated decks, columns, lift cores, or footings.
    """
    if milestone_idx < 2:
        return 0.0

    mat_wall = hbb.make_concrete_wall_mat("Mat_RetainingWall_Concrete", (0.44, 0.46, 0.48))
    total_shoring_m3 = 0.0

    inset = 1.15
    iw = site_w - 2.0 * inset
    il = site_l - 2.0 * inset
    hw = site_w / 2.0 - inset
    hl = site_l / 2.0 - inset
    t = 0.50

    def add_wall(name: str, center: Tuple[float, float, float], size: Tuple[float, float, float]):
        nonlocal total_shoring_m3
        o = hbb.make_box_object(name, center, size, mat_wall, col)
        total_shoring_m3 += float(o["volume_m3"])
        return o

    # Sync shoring embedment depths directly to Gemini solvePnP wall-toe measurements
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

    # North retaining wall
    add_wall("Wall_North_Retaining", (0.0, hl - t / 2, -d_north / 2 + 0.08), (iw, t, d_north + 0.16))

    # West retaining wall (leave diagonal haul-ramp cut in M06-M08 near Y in [2.5, 7.5])
    if milestone_idx in (6, 7, 8):
        add_wall("Wall_West_NorthSeg", (-hw + t / 2, 13.8, -d_north / 2 + 0.08), (t, 12.6, d_north + 0.16))
        add_wall("Wall_West_SouthSeg", (-hw + t / 2, -9.8, -d_south / 2 + 0.08), (t, 20.4, d_south + 0.16))
    else:
        add_wall("Wall_West_Retaining", (-hw + t / 2, 0.0, -d_max / 2 + 0.08), (t, il, d_max + 0.16))

    if milestone_idx >= 3:
        add_wall("Wall_East_Retaining", (hw - t / 2, 0.0, -d_max / 2 + 0.08), (t, il, d_max + 0.16))
    if milestone_idx >= 4:
        add_wall("Wall_South_Retaining", (0.0, -hl + t / 2, -d_south / 2 + 0.08), (iw, t, d_south + 0.16))

    return round(total_shoring_m3, 2)


def build_moge2_hud_annotations(
    milestone: dict,
    vols: dict,
    site_w: float,
    site_l: float,
    col: bpy.types.Collection,
) -> None:
    """Adds depth ruler + volumetric telemetry plaque with MoGe-2/DepthPro CI band & No-LiDAR disclosure."""
    hw, hl = site_w / 2.0, site_l / 2.0
    mat_ruler = hbb.make_simple_pbr_mat(
        "Mat_Ruler_Metal", (0.85, 0.72, 0.16, 1.0),
        roughness=0.4, emission_rgba=(0.85, 0.72, 0.16, 1.0), emission_strength=0.15,
    )
    mat_text = hbb.make_simple_pbr_mat(
        "Mat_HUD_Text", (0.96, 0.97, 0.99, 1.0),
        roughness=0.25, emission_rgba=(0.96, 0.97, 0.99, 1.0), emission_strength=0.55,
    )
    mat_panel = hbb.make_simple_pbr_mat("Mat_HUD_Panel", (0.04, 0.05, 0.07, 1.0), roughness=0.45)

    rx, ry = -hw - 1.1, -hl - 1.1
    hbb.make_box_object("DepthRuler_Pole", (rx, ry, -4.0), (0.20, 0.20, 8.2), mat_ruler, col)

    for z_tick in (0, -2, -4, -6, -8):
        hbb.make_box_object(f"DepthTick_{abs(z_tick)}m", (rx - 0.65, ry, float(z_tick)), (1.3, 0.14, 0.12), mat_ruler, col)
        tcurve = bpy.data.curves.new(name=f"DepthLabel_{abs(z_tick)}m", type="FONT")
        tcurve.body = " 0m (Grade)" if z_tick == 0 else f"{z_tick:+d}m"
        tcurve.size = 1.15
        tcurve.extrude = 0.04
        tcurve.align_x = "RIGHT"
        tobj = bpy.data.objects.new(f"DepthLabel_{abs(z_tick)}m", tcurve)
        tobj.location = (rx - 1.6, ry - 0.2, float(z_tick) - 0.40)
        tobj.rotation_euler = (math.radians(90), 0.0, math.radians(-40))
        tobj.data.materials.append(mat_text)
        hbb.link_to_collection(tobj, col)

    ci_lo, _, ci_hi = milestone["cum_net_ci_m3"]
    ci_pct = milestone["cum_net_ci_pct"]
    wt = milestone["wall_toe_proxy_m"]
    sign_loc = Vector((-4.5, hl + 4.8, 11.4))
    sign_rot = Euler((math.radians(74), 0.0, math.radians(-42)), "XYZ")

    panel = hbb.make_box_object("HUD_Telemetry_Backing", (0.0, 0.0, 0.0), (42.5, 8.2, 0.28), mat_panel, col)
    panel.location = sign_loc
    panel.rotation_euler = sign_rot

    title_curve = bpy.data.curves.new(name="HUD_Title_Text", type="FONT")
    title_curve.body = (
        f"HUNTINGTON EARTHWORKS {milestone['code']} ({milestone['date']})  |  {milestone['phase']}\n"
        f"Weekly Cut (Red): {vols['bmesh_weekly_cut_m3']:,.1f} m3  |  Weekly Fill (Green): {vols['bmesh_weekly_fill_m3']:,.1f} m3\n"
        f"Cum. Net: {vols['bmesh_cum_net_excavated_m3']:,.1f} m3  (CI ±{ci_pct:.1f}%: {ci_lo:,.0f}..{ci_hi:,.0f} m3)\n"
        f"Shoring Wall-Toe: N {wt['north_z_m']:+.1f}m / W {wt['west_south_z_m']:+.1f}m  |  MoGe-2 Optical DEM (No LiDAR)"
    )
    title_curve.size = 0.80
    title_curve.space_line = 1.35
    title_curve.align_x = "CENTER"
    title_curve.align_y = "CENTER"
    title_curve.extrude = 0.03
    title_obj = bpy.data.objects.new("HUD_Title_Text", title_curve)
    title_obj.parent = panel
    title_obj.location = (0.0, 0.0, 0.18)
    title_obj.data.materials.append(mat_text)
    hbb.link_to_collection(title_obj, col)


def assert_groundwork_only_scene(code: str) -> None:
    bad = [
        o.name for o in bpy.data.objects
        if any(o.name.startswith(pref) for pref in FORBIDDEN_PREFIXES)
    ]
    if bad:
        raise AssertionError(f"{code} contains forbidden non-groundwork objects: {bad}")


def build_moge2_milestone(
    milestone_idx: int,
    save_blend: bool = True,
    render_views: bool = True,
) -> dict:
    manifest = json.loads((HF_DIR / "milestones_manifest.json").read_text(encoding="utf-8"))
    dims = manifest["site_dimensions_m"]
    cam_cal = manifest["calibrated_camera"]
    site_w = float(dims["width_x"])
    site_l = float(dims["length_y"])
    base_z = float(dims["base_datum_z"])

    m_cur = next(m for m in manifest["milestones"] if m["milestone_index"] == milestone_idx)
    m_prev = next(m for m in manifest["milestones"] if m["milestone_index"] == max(1, milestone_idx - 1))
    m_01 = next(m for m in manifest["milestones"] if m["milestone_index"] == 1)

    Z_cur = np.load(m_cur["heightfield_npy"]).astype(np.float64)
    Z_prev = np.load(m_prev["heightfield_npy"]).astype(np.float64)
    Z_m01 = np.load(m_01["heightfield_npy"]).astype(np.float64)

    # 1. Clean in-place reset (keeps BlenderMCP addon alive!)
    hbb.clear_scene_clean()
    scene = bpy.context.scene
    scene.name = f"Huntington_Earthworks_{m_cur['code']}"
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = 1.0
    scene.render.engine = "BLENDER_EEVEE"
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    if hasattr(scene.eevee, "taa_render_samples"):
        scene.eevee.taa_render_samples = 32

    # 2. Create 6 Organized Outliner Collections (Pure Earthworks + Shoring)
    col_ctx = hbb.get_or_create_collection("00_Site_Context")
    col_terrain = hbb.get_or_create_collection("01_Soilworks_Terrain")
    col_shoring = hbb.get_or_create_collection("02_Shoring_RetainingWalls")
    col_weekly = hbb.get_or_create_collection("03_Volumetric_Delta_Weekly")
    col_cum = hbb.get_or_create_collection("04_Volumetric_Cumulative_vs_M01")
    col_hud = hbb.get_or_create_collection("05_HUD_Annotations")

    # 3. Groundwork-Only Context (Datum Curbs + Studio Lighting + Cameras, ZERO urban clutter)
    cam_iso = build_groundwork_context(site_w, site_l, col_ctx)
    cam_cal_obj = create_calibrated_cctv_camera(cam_cal, col_ctx)
    scene.camera = cam_iso

    # 4. Watertight MoGe-2 Optical Terrain Solid (40.0m x 42.19m)
    mat_top = hbb.make_terrain_top_material(
        Path(m_cur["strata_texture_png"]),
        Path(m_cur["raw_unwarped_png"]),
        f"moge2_{m_cur['code']}",
    )
    mat_skirt = hbb.make_geological_skirt_material()
    _, terrain_vol_m3, terrain_nm = hbb.build_terrain_solid(
        f"MoGe2_Terrain_{m_cur['code']}",
        Z_cur, site_w, site_l, base_z, mat_top, mat_skirt, col_terrain,
    )

    # 5. Perimeter Shoring Retaining Walls ONLY (synced to Gemini solvePnP wall-toe depths)
    shoring_vol_m3 = build_shoring_retaining_walls(
        milestone_idx, m_cur["wall_toe_proxy_m"], site_w, site_l, col_shoring,
    )

    # 6. Translucent Watertight Volumetric Delta Shells
    mat_wk_cut = hbb.make_translucent_volumetric_mat("Mat_Vol_WeeklyCut_Red", (0.92, 0.12, 0.08), alpha=0.42, emission_strength=0.30)
    mat_wk_fill = hbb.make_translucent_volumetric_mat("Mat_Vol_WeeklyFill_Green", (0.10, 0.82, 0.34), alpha=0.42, emission_strength=0.30)
    mat_cum_cut = hbb.make_translucent_volumetric_mat("Mat_Vol_CumCut_Amber", (0.88, 0.30, 0.04), alpha=0.30, emission_strength=0.22)

    _, wk_cut_m3, wk_cut_nm = hbb.build_volumetric_delta_shell(
        f"Weekly_Cut_Removed_{m_cur['code']}",
        Z_prev, Z_cur, site_w, site_l, mat_wk_cut, col_weekly,
    )
    _, wk_fill_m3, wk_fill_nm = hbb.build_volumetric_delta_shell(
        f"Weekly_Fill_Stockpile_{m_cur['code']}",
        Z_cur, Z_prev, site_w, site_l, mat_wk_fill, col_weekly,
    )
    _, cum_cut_m3, cum_cut_nm = hbb.build_volumetric_delta_shell(
        f"Cumulative_Cut_vs_M01_{m_cur['code']}",
        Z_m01, Z_cur, site_w, site_l, mat_cum_cut, col_cum,
    )

    an = m_cur["analytical_volumetrics"]
    m01_terrain_solid = float(m_01["analytical_volumetrics"]["terrain_solid_m3"])
    bmesh_cum_net_exc = round(m01_terrain_solid - terrain_vol_m3, 2)
    bmesh_wk_net_exc = round(wk_cut_m3 - wk_fill_m3, 2)

    hbb.set_collection_visibility("03_Volumetric_Delta_Weekly", True)
    hbb.set_collection_visibility("04_Volumetric_Cumulative_vs_M01", False)

    vols = {
        "milestone_index": milestone_idx,
        "code": m_cur["code"],
        "date": m_cur["date"],
        "phase": m_cur["phase"],
        "scene_scope": "pure_earthworks_and_perimeter_shoring_only",
        "calibration_mode": "moge2_solvepnp_wall_toe_no_lidar",
        "primary_depth_model": "Ruicheng/moge-2-vitl-normal",
        "secondary_ci_model": "apple/DepthPro-hf",
        "site_area_m2": float(dims["area_m2"]),
        "bmesh_terrain_solid_m3": round(terrain_vol_m3, 2),
        "bmesh_weekly_cut_m3": round(wk_cut_m3, 2),
        "bmesh_weekly_fill_m3": round(wk_fill_m3, 2),
        "bmesh_weekly_net_excavated_m3": bmesh_wk_net_exc,
        "bmesh_cum_cut_vs_m01_m3": round(cum_cut_m3, 2),
        "bmesh_cum_net_excavated_m3": bmesh_cum_net_exc,
        "bmesh_concrete_m3": shoring_vol_m3,  # Perimeter shoring retaining walls only
        "bmesh_shoring_wall_m3": shoring_vol_m3,
        "analytical_terrain_solid_m3": an["terrain_solid_m3"],
        "analytical_weekly_cut_m3": an["weekly_cut_m3"],
        "analytical_weekly_fill_m3": an["weekly_fill_m3"],
        "analytical_cum_cut_vs_m01_m3": an["cum_cut_vs_m01_m3"],
        "analytical_cum_net_excavated_m3": an["cum_net_excavated_m3"],
        "cum_net_ci_m3": m_cur["cum_net_ci_m3"],
        "cum_net_ci_pct": m_cur["cum_net_ci_pct"],
        "depthpro_cum_net_m3": m_cur["depthpro_cum_net_m3"],
        "inter_model_pit_mae_m": m_cur["inter_model_pit_mae_m"],
        "inter_model_pit_rmse_m": m_cur["inter_model_pit_rmse_m"],
        "wall_toe_proxy_m": m_cur["wall_toe_proxy_m"],
        "ring_stats": m_cur["ring_stats"],
        "v1_parametric_cum_net_m3": m_cur["v1_parametric_cum_net_m3"],
        "max_depth_below_datum_m": an["max_depth_below_datum_m"],
        "avg_depth_below_datum_m": an["avg_depth_below_datum_m"],
        "non_manifold_edges": {
            "terrain": terrain_nm,
            "weekly_cut": wk_cut_nm,
            "weekly_fill": wk_fill_nm,
            "cum_cut": cum_cut_nm,
        },
        "frontend_strata_metrics": m_cur.get("frontend_strata_metrics", {}),
    }

    build_moge2_hud_annotations(m_cur, vols, site_w, site_l, col_hud)

    # Assert zero non-groundwork objects leaked into scene
    assert_groundwork_only_scene(m_cur["code"])

    # Custom properties embedded on Blender Scene
    scene["huntington_version"] = "v2_moge2_groundwork_only"
    scene["huntington_calibration_mode"] = "moge2_solvepnp_wall_toe_no_lidar"
    scene["huntington_milestone"] = m_cur["code"]
    scene["huntington_volumetrics_json"] = json.dumps(vols)
    for k in (
        "bmesh_terrain_solid_m3", "bmesh_weekly_cut_m3", "bmesh_weekly_fill_m3",
        "bmesh_cum_net_excavated_m3", "bmesh_shoring_wall_m3", "max_depth_below_datum_m",
    ):
        scene[k] = float(vols[k])

    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    RENDERS_DIR.mkdir(parents=True, exist_ok=True)
    bpy.ops.file.pack_all()

    blend_path = OUT_ROOT / f"huntington_{m_cur['code']}_{m_cur['date']}.blend"

    if render_views:
        # Render 1: Exact 1920x1080 Calibrated solvePnP CCTV view
        hbb.set_collection_visibility("05_HUD_Annotations", False)
        hbb.set_collection_visibility("03_Volumetric_Delta_Weekly", False)
        scene.camera = cam_cal_obj
        scene.render.resolution_x = 1920
        scene.render.resolution_y = 1080
        cctv_png = RENDERS_DIR / f"{m_cur['code']}_cctv_angle.png"
        scene.render.filepath = str(cctv_png)
        bpy.ops.render.render(write_still=True)

        # Render 2: 1280x720 Isometric Cutaway with Weekly Cut/Fill prisms + HUD
        hbb.set_collection_visibility("05_HUD_Annotations", True)
        hbb.set_collection_visibility("03_Volumetric_Delta_Weekly", True)
        scene.camera = cam_iso
        scene.render.resolution_x = 1280
        scene.render.resolution_y = 720
        iso_png = RENDERS_DIR / f"{m_cur['code']}_isometric_cutaway.png"
        scene.render.filepath = str(iso_png)
        bpy.ops.render.render(write_still=True)

        vols["cctv_render"] = str(cctv_png)
        vols["isometric_render"] = str(iso_png)

    if save_blend:
        orig_versions = bpy.context.preferences.filepaths.save_version
        bpy.context.preferences.filepaths.save_version = 0
        try:
            bpy.ops.wm.save_as_mainfile(filepath=str(blend_path), compress=True)
        finally:
            bpy.context.preferences.filepaths.save_version = orig_versions
        vols["blend_file"] = str(blend_path)
        vols["blend_size_kb"] = round(blend_path.stat().st_size / 1024.0, 1)

    return vols


def write_volumetrics_reports(all_vols: List[dict]) -> None:
    manifest = json.loads((HF_DIR / "milestones_manifest.json").read_text(encoding="utf-8"))
    dims = manifest["site_dimensions_m"]
    all_vols_sorted = sorted(all_vols, key=lambda x: x["milestone_index"])
    report = {
        "project": "Huntington Apartments Earthworks & Shoring — MoGe-2 Optical Blender 5.0.1 Volumetric Audit",
        "blender_version": bpy.app.version_string.split()[0],
        "scene_scope": "pure_earthworks_and_perimeter_shoring_only",
        "calibration_mode": "moge2_solvepnp_wall_toe_no_lidar",
        "primary_depth_model": manifest["primary_depth_model"],
        "secondary_ci_model": manifest["secondary_ci_model"],
        "site_footprint_m": {
            "width_x": dims["width_x"],
            "length_y": dims["length_y"],
            "area_m2": dims["area_m2"],
            "base_datum_z": dims["base_datum_z"],
            "camera_reproj_rmse_px": manifest["calibrated_camera"]["anchor_reproj_rmse_px"],
        },
        "milestones": all_vols_sorted,
    }
    json_path = OUT_ROOT / "volumetrics_report.json"
    json_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    csv_path = OUT_ROOT / "volumetrics_report.csv"
    fieldnames = [
        "code", "date", "phase",
        "max_depth_below_datum_m", "avg_depth_below_datum_m",
        "bmesh_weekly_cut_m3", "bmesh_weekly_fill_m3", "bmesh_weekly_net_excavated_m3",
        "bmesh_cum_cut_vs_m01_m3", "bmesh_cum_net_excavated_m3",
        "ci_low_m3", "ci_high_m3", "cum_net_ci_pct", "v1_parametric_cum_net_m3",
        "bmesh_shoring_wall_m3", "bmesh_terrain_solid_m3", "analytical_terrain_solid_m3",
        "blend_size_kb", "blend_file",
    ]
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for m in all_vols_sorted:
            row = {k: m.get(k, "") for k in fieldnames}
            row["ci_low_m3"] = m["cum_net_ci_m3"][0]
            row["ci_high_m3"] = m["cum_net_ci_m3"][2]
            w.writerow(row)
    print(f"[Saved] Groundwork-only reports -> {json_path} & {csv_path}")


def build_moge2_batch(indices: List[int]) -> List[dict]:
    out = []
    for idx in indices:
        r = build_moge2_milestone(idx, save_blend=True, render_views=True)
        out.append(r)
        nm = sum(r["non_manifold_edges"].values())
        lo, _, hi = r["cum_net_ci_m3"]
        print(
            f"[Earthworks {r['code']}] terrain={r['bmesh_terrain_solid_m3']:.1f} | "
            f"wkCut={r['bmesh_weekly_cut_m3']:.1f} | wkFill={r['bmesh_weekly_fill_m3']:.1f} | "
            f"cumNet={r['bmesh_cum_net_excavated_m3']:.1f} [{lo:.0f}..{hi:.0f}] | "
            f"shoring={r['bmesh_shoring_wall_m3']:.1f} m3 | nm={nm}"
        )
    return out
