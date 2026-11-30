"""
Stage 4: Huntington Apartments v2 Optical-Depth Blender 5.0.1 Builder (via Blender MCP)
-------------------------------------------------------------------------------------
Builds 11 self-contained v2 .blend files under blender_soilworks/huntington_v2_optical/
driven 100% by the calibrated Runpod dual-model optical heightfields (Z_fused) and
photogrammetrically calibrated solvePnP CCTV camera (Cam_CCTV_Calibrated).

Preserves v1 models in blender_soilworks/huntington/ untouched for direct A/B evaluation.
"""
from __future__ import annotations

import csv
import json
import math
import sys
from pathlib import Path
from typing import List, Optional, Tuple

import bpy
import numpy as np
from mathutils import Euler, Matrix, Vector

SCRIPTS_DIR = Path(r"c:\Users\Rald999\Documents\GitHub\Spatial-Design-Studio-Accenture-2\scripts")
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import huntington_blender_builder as hbb

PROJECT_ROOT = Path(r"c:\Users\Rald999\Documents\GitHub\Spatial-Design-Studio-Accenture-2")
V2_ROOT = PROJECT_ROOT / "blender_soilworks" / "huntington_v2_optical"
HF_DIR = V2_ROOT / "heightfields"
RENDERS_DIR = V2_ROOT / "renders"


def create_calibrated_cctv_camera(cam_cal: dict, col: bpy.types.Collection) -> bpy.types.Object:
    """Creates a Blender camera whose projection matrix matches OpenCV solvePnP (K, R, t) pixel-for-pixel."""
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


def build_v2_hud_annotations(
    milestone: dict,
    vols: dict,
    site_w: float,
    site_l: float,
    col: bpy.types.Collection,
) -> None:
    """Adds depth ruler + wide volumetric plaque displaying optical depth CI bounds."""
    hw, hl = site_w / 2.0, site_l / 2.0
    mat_ruler = hbb.make_simple_pbr_mat("Mat_Ruler_Metal", (0.85, 0.72, 0.16, 1.0), roughness=0.4, emission_rgba=(0.85, 0.72, 0.16, 1.0), emission_strength=0.15)
    mat_text = hbb.make_simple_pbr_mat("Mat_HUD_Text", (0.96, 0.97, 0.99, 1.0), roughness=0.25, emission_rgba=(0.96, 0.97, 0.99, 1.0), emission_strength=0.55)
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
    sign_loc = Vector((-6.0, hl + 5.5, 11.8))
    sign_rot = Euler((math.radians(74), 0.0, math.radians(-42)), "XYZ")

    panel = hbb.make_box_object("HUD_Telemetry_Backing", (0.0, 0.0, 0.0), (38.5, 7.2, 0.28), mat_panel, col)
    panel.location = sign_loc
    panel.rotation_euler = sign_rot

    title_curve = bpy.data.curves.new(name="HUD_Title_Text", type="FONT")
    title_curve.body = (
        f"HUNTINGTON v2 OPTICAL {milestone['code']} ({milestone['date']})  |  {milestone['phase']}\n"
        f"Weekly Cut (Red): {vols['bmesh_weekly_cut_m3']:,.1f} m3  |  Weekly Fill (Green): {vols['bmesh_weekly_fill_m3']:,.1f} m3\n"
        f"Cum. Net: {vols['bmesh_cum_net_excavated_m3']:,.1f} m3 (CI: {ci_lo:,.0f}..{ci_hi:,.0f})  |  DAv2/DPro MAE: {milestone['inter_model_pit_mae_m']:.2f}m"
    )
    title_curve.size = 0.84
    title_curve.space_line = 1.38
    title_curve.align_x = "CENTER"
    title_curve.align_y = "CENTER"
    title_curve.extrude = 0.03
    title_obj = bpy.data.objects.new("HUD_Title_Text", title_curve)
    title_obj.parent = panel
    title_obj.location = (0.0, 0.0, 0.18)
    title_obj.data.materials.append(mat_text)
    hbb.link_to_collection(title_obj, col)


def build_v2_milestone(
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

    # 1. Clean in-place reset (keeps BlenderMCP alive!)
    hbb.clear_scene_clean()
    scene = bpy.context.scene
    scene.name = f"Huntington_v2_{m_cur['code']}"
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = 1.0
    scene.render.engine = "BLENDER_EEVEE"
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    if hasattr(scene.eevee, "taa_render_samples"):
        scene.eevee.taa_render_samples = 32

    # 2. Create 6 Collections
    col_ctx = hbb.get_or_create_collection("00_Site_Context")
    col_terrain = hbb.get_or_create_collection("01_Soilworks_Terrain")
    col_concrete = hbb.get_or_create_collection("02_Substructure_Concrete")
    col_weekly = hbb.get_or_create_collection("03_Volumetric_Delta_Weekly")
    col_cum = hbb.get_or_create_collection("04_Volumetric_Cumulative_vs_M01")
    col_hud = hbb.get_or_create_collection("05_HUD_Annotations")

    # 3. Context, Lighting & Exact Calibrated solvePnP Camera + Isometric Camera
    _, cam_iso = hbb.build_site_context(site_w, site_l, col_ctx)
    cam_cal_obj = create_calibrated_cctv_camera(cam_cal, col_ctx)
    scene.camera = cam_iso

    # 4. Watertight Optical Terrain Solid (100% from Runpod Z_fused!)
    mat_top = hbb.make_terrain_top_material(
        Path(m_cur["strata_texture_png"]),
        Path(m_cur["raw_unwarped_png"]),
        f"v2_{m_cur['code']}",
    )
    mat_skirt = hbb.make_geological_skirt_material()
    _, terrain_vol_m3, terrain_nm = hbb.build_terrain_solid(
        f"Optical_Terrain_{m_cur['code']}",
        Z_cur, site_w, site_l, base_z, mat_top, mat_skirt, col_terrain,
    )

    # 5. Progressive Interior Retaining Walls & Structural Elements
    concrete_vol_m3 = hbb.build_substructure_concrete(milestone_idx, site_w, site_l, col_concrete)

    # 6. Translucent Volumetric Delta Shells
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
        "method": "v2_optical_dual_model_runpod",
        "bmesh_terrain_solid_m3": round(terrain_vol_m3, 2),
        "bmesh_weekly_cut_m3": round(wk_cut_m3, 2),
        "bmesh_weekly_fill_m3": round(wk_fill_m3, 2),
        "bmesh_weekly_net_excavated_m3": bmesh_wk_net_exc,
        "bmesh_cum_cut_vs_m01_m3": round(cum_cut_m3, 2),
        "bmesh_cum_net_excavated_m3": bmesh_cum_net_exc,
        "bmesh_concrete_m3": concrete_vol_m3,
        "analytical_terrain_solid_m3": an["terrain_solid_m3"],
        "analytical_weekly_cut_m3": an["weekly_cut_m3"],
        "analytical_weekly_fill_m3": an["weekly_fill_m3"],
        "analytical_cum_cut_vs_m01_m3": an["cum_cut_vs_m01_m3"],
        "analytical_cum_net_excavated_m3": an["cum_net_excavated_m3"],
        "cum_net_ci_m3": m_cur["cum_net_ci_m3"],
        "inter_model_pit_mae_m": m_cur["inter_model_pit_mae_m"],
        "inter_model_pit_rmse_m": m_cur["inter_model_pit_rmse_m"],
        "max_depth_below_datum_m": an["max_depth_below_datum_m"],
        "avg_depth_below_datum_m": an["avg_depth_below_datum_m"],
        "non_manifold_edges": {
            "terrain": terrain_nm,
            "weekly_cut": wk_cut_nm,
            "weekly_fill": wk_fill_nm,
            "cum_cut": cum_cut_nm,
        },
    }

    build_v2_hud_annotations(m_cur, vols, site_w, site_l, col_hud)

    # Custom properties
    scene["huntington_version"] = "v2_optical"
    scene["huntington_milestone"] = m_cur["code"]
    scene["huntington_volumetrics_json"] = json.dumps(vols)
    for k in (
        "bmesh_terrain_solid_m3", "bmesh_weekly_cut_m3", "bmesh_weekly_fill_m3",
        "bmesh_cum_net_excavated_m3", "bmesh_concrete_m3", "max_depth_below_datum_m",
    ):
        scene[k] = float(vols[k])

    V2_ROOT.mkdir(parents=True, exist_ok=True)
    RENDERS_DIR.mkdir(parents=True, exist_ok=True)
    bpy.ops.file.pack_all()

    blend_path = V2_ROOT / f"huntington_v2_{m_cur['code']}_{m_cur['date']}.blend"

    if render_views:
        # Render 1: Exact 1920x1080 Calibrated solvePnP CCTV view (for pixel-for-pixel eval overlay!)
        hbb.set_collection_visibility("05_HUD_Annotations", False)
        hbb.set_collection_visibility("03_Volumetric_Delta_Weekly", False)
        scene.camera = cam_cal_obj
        scene.render.resolution_x = 1920
        scene.render.resolution_y = 1080
        cctv_png = RENDERS_DIR / f"{m_cur['code']}_calibrated_cctv.png"
        scene.render.filepath = str(cctv_png)
        bpy.ops.render.render(write_still=True)

        # Render 2: 1280x720 Isometric Cutaway with Weekly Cut/Fill volumetric prisms + HUD
        hbb.set_collection_visibility("05_HUD_Annotations", True)
        hbb.set_collection_visibility("03_Volumetric_Delta_Weekly", True)
        scene.camera = cam_iso
        scene.render.resolution_x = 1280
        scene.render.resolution_y = 720
        iso_png = RENDERS_DIR / f"{m_cur['code']}_isometric_cutaway.png"
        scene.render.filepath = str(iso_png)
        bpy.ops.render.render(write_still=True)

        vols["calibrated_cctv_render"] = str(cctv_png)
        vols["isometric_render"] = str(iso_png)

    if save_blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(blend_path), compress=True)
        vols["blend_file"] = str(blend_path)
        vols["blend_size_kb"] = round(blend_path.stat().st_size / 1024.0, 1)

    return vols


def build_v2_batch(indices: List[int]) -> List[dict]:
    out = []
    for idx in indices:
        r = build_v2_milestone(idx, save_blend=True, render_views=True)
        out.append(r)
        nm = sum(r["non_manifold_edges"].values())
        print(
            f"[v2 {r['code']}] terrain={r['bmesh_terrain_solid_m3']:.1f} (an={r['analytical_terrain_solid_m3']:.1f}) | "
            f"wkCut={r['bmesh_weekly_cut_m3']:.1f} | wkFill={r['bmesh_weekly_fill_m3']:.1f} | "
            f"cumNet={r['bmesh_cum_net_excavated_m3']:.1f} | nm={nm}"
        )
    return out
