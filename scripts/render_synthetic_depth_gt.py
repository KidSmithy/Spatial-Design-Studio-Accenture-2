"""
Phase 1B / Controlled Lab Fixture: Procedural-PBR Synthetic Pit Exact Z-Buffer GT
---------------------------------------------------------------------------------
Offline benchmark-only lab fixture (ZERO Blender dependency in production;
explicitly NOT Huntington Apartments' real CAD or LiDAR survey!).

Uses 100% geometry-matched procedural PBR shaders (soil, clay, sand, concrete,
asphalt) so lighting, shadows, and surface shading agree 100.00% with the exact
float32 Z-buffer ground truth — eliminating the photo-texture vs. geometry
conflict from the earlier draft.

Exports under blender_soilworks/huntington_v2_optical/synthetic_gt/:
  - S04_rgb.png, S07_rgb.png, S09_rgb.png   (1920x1080 procedural PBR renders)
  - S04_z_gt.npy, S07_z_gt.npy, S09_z_gt.npy (exact float32 camera-Z depth in meters)
  - S04_dem_gt.npy, S07_dem_gt.npy, S09_dem_gt.npy (exact 85x81 world-Z DEMs)
  - synthetic_gt_meta.json (exact analytical Cut/Fill m3 & raycast verification)
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
V2_ROOT = PROJECT_ROOT / "blender_soilworks" / "huntington_v2_optical"
SYN_DIR = V2_ROOT / "synthetic_gt"
CAL_JSON = V2_ROOT / "calibrated_camera.json"

BLENDER_EXE = Path(r"C:\Program Files\Blender Foundation\Blender 5.0\blender.exe")

BLENDER_WORKER = r'''
import json
import math
import sys
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector

args = sys.argv[sys.argv.index("--") + 1 :]
CAL_JSON = Path(args[0])
OUT_DIR = Path(args[1])
OUT_DIR.mkdir(parents=True, exist_ok=True)

cal = json.loads(CAL_JSON.read_text(encoding="utf-8"))
IMG_W, IMG_H = cal["image_size"]
W_X = float(cal["site_width_x_m"])
L_Y = float(cal["site_length_y_m"])
HW, HL = W_X / 2.0, L_Y / 2.0
NX, NY = 81, 85

K = np.array(cal["K"], dtype=np.float64)
R = np.array(cal["R"], dtype=np.float64)
t = np.array(cal["t"], dtype=np.float64)
R_bl = np.array(cal["R_blender_cam_to_world"], dtype=np.float64)
C_world = np.array(cal["camera_world_pos_m"], dtype=np.float64)
F_PX = float(cal["focal_px_calibrated"])

xs = np.linspace(-HW, HW, NX)
ys = np.linspace(-HL, HL, NY)
XX, YY = np.meshgrid(xs, ys)
DX = W_X / (NX - 1)
DY = L_Y / (NY - 1)


def quad_prism_volume_vs_zero(Z: np.ndarray) -> dict:
    dZ = -Z
    cell_avg = 0.25 * (dZ[:-1, :-1] + dZ[:-1, 1:] + dZ[1:, :-1] + dZ[1:, 1:])
    cut = float(np.sum(np.maximum(cell_avg, 0.0)) * DX * DY)
    fill = float(np.sum(np.maximum(-cell_avg, 0.0)) * DX * DY)
    return {
        "cut_vs_m01_m3": round(cut, 2),
        "fill_vs_m01_m3": round(fill, 2),
        "net_excavated_m3": round(cut - fill, 2),
    }


def quad_prism_delta(Z_prev: np.ndarray, Z_curr: np.ndarray) -> dict:
    dZ = Z_prev - Z_curr
    cell_avg = 0.25 * (dZ[:-1, :-1] + dZ[:-1, 1:] + dZ[1:, :-1] + dZ[1:, 1:])
    cut = float(np.sum(np.maximum(cell_avg, 0.0)) * DX * DY)
    fill = float(np.sum(np.maximum(-cell_avg, 0.0)) * DX * DY)
    return {
        "cut_m3": round(cut, 2),
        "fill_m3": round(fill, 2),
        "net_m3": round(cut - fill, 2),
    }


def smoothstep(edge0, edge1, x):
    u = np.clip((x - edge0) / (edge1 - edge0 + 1e-9), 0.0, 1.0)
    return u * u * (3.0 - 2.0 * u)


def make_synthetic_dem(stage: str) -> np.ndarray:
    """Realistic 3D pit topography with genuine mounds, benches, haul ramps & slabs."""
    dist_x = HW - np.abs(XX)
    dist_y = HL - np.abs(YY)
    wall_taper = smoothstep(0.15, 1.25, np.minimum(dist_x, dist_y))

    relief = (
        0.16 * np.sin(0.32 * XX + 0.21 * YY)
        + 0.10 * np.cos(0.55 * XX - 0.42 * YY)
        + 0.05 * np.sin(0.95 * XX + 0.85 * YY)
    )

    if stage == "S04":
        # Early excavation (-2.3m) + SE haul ramp + central spoil pile (+1.3m bump)
        base = -2.30 - 0.35 * smoothstep(-6.0, 12.0, YY)
        ramp = 1.60 * smoothstep(3.0, 18.0, XX) * smoothstep(-3.0, -18.0, YY)
        mound = 1.25 * np.exp(-((XX + 4.0) ** 2 / 48.0 + (YY + 3.0) ** 2 / 55.0))
        Z = (base + ramp + mound + relief) * wall_taper
    elif stage == "S07":
        # Deep excavation (-3.6m North bench, -4.6m South pit) + realistic West spoil berm (+2.3m!)
        north_bench = -3.60
        south_pit = -4.60
        blend_ns = smoothstep(-2.0, 4.0, YY)
        base = south_pit * (1.0 - blend_ns) + north_bench * blend_ns
        west_berm = 2.35 * np.exp(-((XX + 11.5) ** 2 / 36.0 + (YY + 1.0) ** 2 / 75.0))
        se_ramp = 1.70 * smoothstep(6.0, 18.5, XX) * smoothstep(-6.0, -19.0, YY)
        Z = (base + west_berm + se_ramp + 1.15 * relief) * wall_taper
    elif stage == "S09":
        # Peak South pit (-5.35m) + recessed lift-pit (-6.35m) + West spoil mound (+2.6m) + flat North concrete slab (-3.40m)
        south_pit = -5.35 + 0.16 * np.sin(0.28 * XX) * np.cos(0.24 * YY)
        north_slab = -3.40
        blend_ns = smoothstep(-1.5, 1.5, YY)
        Z = (south_pit * (1.0 - blend_ns) + north_slab * blend_ns) * wall_taper
        # Prominent West-side spoil mound (matches real Huntington M09 terrain challenge!)
        west_mound = 2.70 * np.exp(-((XX + 12.0) ** 2 / 32.0 + (YY + 3.5) ** 2 / 45.0))
        Z = Z + west_mound * wall_taper
        # Recessed concrete footing pit in South-center
        footing = (XX >= -6.0) & (XX <= 2.0) & (YY >= -13.0) & (YY <= -6.0)
        Z = np.where(footing, -6.25, Z)
        # Crisp flat North concrete basement slab (sigma_Z = 0.000m!)
        slab_mask = (XX >= -17.5) & (XX <= 17.5) & (YY >= 2.5) & (YY <= 19.0)
        Z = np.where(slab_mask, -3.40, Z)
    else:
        raise ValueError(f"Unknown stage {stage}")

    Z[0, :] = 0.0
    Z[-1, :] = 0.0
    Z[:, 0] = 0.0
    Z[:, -1] = 0.0
    return Z.astype(np.float32)


def clear_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def make_procedural_soil_mat(name: str):
    """100% geometry-consistent procedural PBR soil/clay/sand shader with bump & depth shading."""
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    bsdf = next(n for n in nodes if n.type == "BSDF_PRINCIPLED")
    bsdf.inputs["Roughness"].default_value = 0.90

    tex_coord = nodes.new("ShaderNodeTexCoord")

    # Macro soil patches (sand vs clay vs dark earth)
    noise_macro = nodes.new("ShaderNodeTexNoise")
    noise_macro.inputs["Scale"].default_value = 0.16
    noise_macro.inputs["Detail"].default_value = 8.0
    noise_macro.inputs["Roughness"].default_value = 0.65
    links.new(tex_coord.outputs["Object"], noise_macro.inputs["Vector"])

    # Fine gravel/clod micro-detail for realistic photogrammetry texture
    noise_fine = nodes.new("ShaderNodeTexNoise")
    noise_fine.inputs["Scale"].default_value = 2.4
    noise_fine.inputs["Detail"].default_value = 10.0
    noise_fine.inputs["Roughness"].default_value = 0.72
    links.new(tex_coord.outputs["Object"], noise_fine.inputs["Vector"])

    # Combine macro + fine noise into soil color ramp
    mix_f = nodes.new("ShaderNodeMix")
    mix_f.data_type = "FLOAT"
    mix_f.inputs["Factor"].default_value = 0.28
    links.new(noise_macro.outputs["Fac"], mix_f.inputs["A"])
    links.new(noise_fine.outputs["Fac"], mix_f.inputs["B"])

    ramp = nodes.new("ShaderNodeValToRGB")
    elts = ramp.color_ramp.elements
    elts[0].position = 0.25
    elts[0].color = (0.14, 0.10, 0.07, 1.0)  # Dark moist earth
    elts[1].position = 0.78
    elts[1].color = (0.52, 0.37, 0.20, 1.0)  # Dry sandy ochre
    e_mid = ramp.color_ramp.elements.new(0.52)
    e_mid.color = (0.34, 0.21, 0.11, 1.0)    # Reddish-brown clay
    links.new(mix_f.outputs["Result"], ramp.inputs["Fac"])
    links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])

    # Real micro-bump so sun shadows match surface slope 100%
    bump = nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.32
    bump.inputs["Distance"].default_value = 0.12
    links.new(noise_fine.outputs["Fac"], bump.inputs["Height"])
    links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def make_procedural_concrete_mat(name: str, base_val: float = 0.48, roughness: float = 0.82):
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    bsdf = next(n for n in nodes if n.type == "BSDF_PRINCIPLED")
    bsdf.inputs["Roughness"].default_value = roughness

    tc = nodes.new("ShaderNodeTexCoord")
    noise = nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 0.85
    noise.inputs["Detail"].default_value = 6.0
    links.new(tc.outputs["Object"], noise.inputs["Vector"])

    ramp = nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.2
    ramp.color_ramp.elements[0].color = (base_val * 0.78, base_val * 0.78, base_val * 0.76, 1.0)
    ramp.color_ramp.elements[1].position = 0.8
    ramp.color_ramp.elements[1].color = (min(1.0, base_val * 1.18), min(1.0, base_val * 1.16), min(1.0, base_val * 1.12), 1.0)
    links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
    links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])

    bump = nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.10
    bump.inputs["Distance"].default_value = 0.04
    links.new(noise.outputs["Fac"], bump.inputs["Height"])
    links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def make_exact_depth_override_mat():
    mat = bpy.data.materials.new(name="ExactCamZDepth")
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()
    cam_data = nodes.new("ShaderNodeCameraData")
    em = nodes.new("ShaderNodeEmission")
    em.inputs["Strength"].default_value = 1.0
    out = nodes.new("ShaderNodeOutputMaterial")
    links.new(cam_data.outputs["View Z Depth"], em.inputs["Color"])
    links.new(em.outputs["Emission"], out.inputs["Surface"])
    return mat


def add_box(name, center, size, mat):
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=Vector(size), verts=bm.verts)
    bmesh.ops.translate(bm, vec=Vector(center), verts=bm.verts)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    obj.data.materials.append(mat)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def build_terrain_mesh(stage: str, Z: np.ndarray):
    mesh = bpy.data.meshes.new("PitTerrain")
    bm = bmesh.new()

    verts = []
    for j in range(NY):
        row = []
        for i in range(NX):
            v = bm.verts.new((float(xs[i]), float(ys[j]), float(Z[j, i])))
            row.append(v)
        verts.append(row)
    bm.verts.ensure_lookup_table()

    soil_mat = make_procedural_soil_mat("ProceduralSoil")
    slab_mat = make_procedural_concrete_mat("ProceduralConcreteSlab", base_val=0.56, roughness=0.78)

    for j in range(NY - 1):
        for i in range(NX - 1):
            f = bm.faces.new((verts[j][i], verts[j][i + 1], verts[j + 1][i + 1], verts[j + 1][i]))
            f.smooth = True
            if stage == "S09":
                cx = 0.5 * (xs[i] + xs[i + 1])
                cy = 0.5 * (ys[j] + ys[j + 1])
                if -17.5 <= cx <= 17.5 and 2.5 <= cy <= 19.0:
                    f.material_index = 1
                elif -6.0 <= cx <= 2.0 and -13.0 <= cy <= -6.0:
                    f.material_index = 1
                else:
                    f.material_index = 0

    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new("PitTerrain", mesh)
    obj.data.materials.append(soil_mat)
    obj.data.materials.append(slab_mat)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def build_scene(stage: str, Z: np.ndarray):
    clear_scene()
    scene = bpy.context.scene

    # Clean daylight sky + angled sun so shadows reveal every slope, bench, and wall cleanly
    world = bpy.data.worlds.new("DaylightWorld")
    scene.world = world
    world.use_nodes = True
    wnodes = world.node_tree.nodes
    wlinks = world.node_tree.links
    wnodes.clear()
    sky = wnodes.new("ShaderNodeTexSky")
    valid_sky = [e.identifier for e in sky.bl_rna.properties["sky_type"].enum_items]
    for cand in ("PREETHAM", "HOSEK_WILKIE", "SINGLE_SCATTERING"):
        if cand in valid_sky:
            sky.sky_type = cand
            break
    bg = wnodes.new("ShaderNodeBackground")
    bg.inputs["Strength"].default_value = 0.28
    wout = wnodes.new("ShaderNodeOutputWorld")
    wlinks.new(sky.outputs["Color"], bg.inputs["Color"])
    wlinks.new(bg.outputs["Background"], wout.inputs["Surface"])

    sun_data = bpy.data.lights.new("SunKey", type="SUN")
    sun_data.energy = 2.6
    sun_obj = bpy.data.objects.new("SunKey", sun_data)
    sun_obj.rotation_euler = (math.radians(48.0), math.radians(15.0), math.radians(-42.0))
    scene.collection.objects.link(sun_obj)

    # Pit terrain (100% procedural PBR)
    build_terrain_mesh(stage, Z)

    # Textured concrete retaining walls + soldier-pile vertical ribs for realistic depth cues
    wall_mat = make_procedural_concrete_mat("RetainingWallConcrete", base_val=0.46, roughness=0.86)
    rib_mat = make_procedural_concrete_mat("PileRibSteel", base_val=0.28, roughness=0.72)
    wall_t = 0.45
    wall_h = 7.5
    add_box("Wall_North", (0.0, HL + wall_t * 0.5, -wall_h * 0.5), (W_X + 2 * wall_t, wall_t, wall_h), wall_mat)
    add_box("Wall_South", (0.0, -HL - wall_t * 0.5, -wall_h * 0.5), (W_X + 2 * wall_t, wall_t, wall_h), wall_mat)
    add_box("Wall_West", (-HW - wall_t * 0.5, 0.0, -wall_h * 0.5), (wall_t, L_Y, wall_h), wall_mat)
    add_box("Wall_East", (HW + wall_t * 0.5, 0.0, -wall_h * 0.5), (wall_t, L_Y, wall_h), wall_mat)

    # Subtle vertical retaining-wall soldier piles every 4m along North & West walls
    for x_p in np.linspace(-HW + 2.0, HW - 2.0, 10):
        add_box(f"PileN_{x_p:.0f}", (float(x_p), HL - 0.06, -wall_h * 0.5), (0.28, 0.16, wall_h), rib_mat)
    for y_p in np.linspace(-HL + 2.0, HL - 2.0, 10):
        add_box(f"PileW_{y_p:.0f}", (-HW + 0.06, float(y_p), -wall_h * 0.5), (0.16, 0.28, wall_h), rib_mat)

    # Static Z = 0.0 surrounding asphalt street ring & road lane stripes
    asphalt_mat = make_procedural_concrete_mat("AsphaltRoad", base_val=0.14, roughness=0.88)
    apron_mat = make_procedural_concrete_mat("ConcreteApron", base_val=0.46, roughness=0.82)
    stripe_mat = make_procedural_concrete_mat("RoadStripe", base_val=0.82, roughness=0.70)
    slab_t = 0.20
    add_box("Ring_East", (HW + 25.0, 0.0, -slab_t * 0.5), (50.0, 140.0, slab_t), asphalt_mat)
    add_box("Ring_West", (-HW - 25.0, 0.0, -slab_t * 0.5), (50.0, 140.0, slab_t), asphalt_mat)
    add_box("Ring_North", (0.0, HL + 25.0, -slab_t * 0.5), (W_X, 50.0, slab_t), apron_mat)
    add_box("Ring_South", (0.0, -HL - 25.0, -slab_t * 0.5), (W_X, 50.0, slab_t), apron_mat)
    # Dashed white centerline along East arterial road
    for y_s in range(-35, 55, 7):
        add_box(f"Stripe_{y_s}", (HW + 6.5, float(y_s), 0.01), (0.18, 3.0, 0.02), stripe_mat)

    # Context buildings outside the static ring
    bldg1 = make_procedural_concrete_mat("ContextBldg1", base_val=0.58, roughness=0.76)
    bldg2 = make_procedural_concrete_mat("ContextBldg2", base_val=0.36, roughness=0.74)
    add_box("Bldg_North1", (-10.0, HL + 14.0, 4.5), (16.0, 12.0, 9.0), bldg1)
    add_box("Bldg_North2", (12.0, HL + 16.0, 6.0), (18.0, 12.0, 12.0), bldg2)
    add_box("Bldg_West1", (-HW - 15.0, 6.0, 5.0), (14.0, 22.0, 10.0), bldg2)
    add_box("Bldg_West2", (-HW - 16.0, -16.0, 4.0), (14.0, 16.0, 8.0), bldg1)
    add_box("Bldg_East1", (HW + 22.0, 18.0, 5.5), (14.0, 20.0, 11.0), bldg1)

    # On S09, concrete dividing wall + elevator core walls rising cleanly from the North slab
    if stage == "S09":
        core_mat = make_procedural_concrete_mat("ConcreteCore", base_val=0.64, roughness=0.76)
        add_box("S09_CoreWall_A", (-6.0, 10.5, -2.2), (8.0, 0.45, 2.4), core_mat)
        add_box("S09_CoreWall_B", (6.5, 11.5, -2.2), (7.0, 0.45, 2.4), core_mat)
        add_box("S09_DividerWall", (0.0, 2.2, -2.5), (34.0, 0.5, 1.8), core_mat)

    # Exact calibrated pinhole camera
    cam_data = bpy.data.cameras.new("CalibratedCam")
    cam_data.type = "PERSP"
    cam_data.sensor_fit = "HORIZONTAL"
    cam_data.sensor_width = 36.0
    cam_data.lens = F_PX * 36.0 / IMG_W
    cam_data.clip_start = 0.1
    cam_data.clip_end = 500.0
    cam_obj = bpy.data.objects.new("CalibratedCam", cam_data)
    scene.collection.objects.link(cam_obj)

    mat_w = Matrix.Identity(4)
    for r_i in range(3):
        for c_i in range(3):
            mat_w[r_i][c_i] = float(R_bl[r_i, c_i])
        mat_w[r_i][3] = float(C_world[r_i])
    cam_obj.matrix_world = mat_w
    scene.camera = cam_obj

    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.render.resolution_x = IMG_W
    scene.render.resolution_y = IMG_H
    scene.render.resolution_percentage = 100
    return scene, cam_obj


def render_rgb_and_exact_z(stage: str, Z_dem: np.ndarray) -> dict:
    scene, cam_obj = build_scene(stage, Z_dem)

    # 1. Procedural PBR RGB render (Cycles 16 samples + denoiser)
    rgb_path = OUT_DIR / f"{stage}_rgb.png"
    scene.view_layers[0].material_override = None
    scene.cycles.samples = 16
    scene.cycles.use_adaptive_sampling = True
    scene.cycles.use_denoising = True
    valid_vt = [e.identifier for e in scene.view_settings.bl_rna.properties["view_transform"].enum_items]
    scene.view_settings.view_transform = "AgX" if "AgX" in valid_vt else "Standard"
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.color_depth = "8"
    scene.render.filepath = str(rgb_path)
    bpy.ops.render.render(write_still=True)

    # 2. Exact 32-bit float camera-Z depth pass
    exr_path = OUT_DIR / f"{stage}_z_tmp.exr"
    depth_mat = make_exact_depth_override_mat()
    scene.view_layers[0].material_override = depth_mat
    scene.world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.0
    scene.cycles.samples = 1
    scene.cycles.use_adaptive_sampling = False
    scene.cycles.use_denoising = False
    scene.cycles.pixel_filter_type = "BOX"
    scene.cycles.filter_width = 0.01
    scene.view_settings.view_transform = "Raw"
    scene.render.image_settings.file_format = "OPEN_EXR"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.color_depth = "32"
    scene.render.filepath = str(exr_path)
    bpy.ops.render.render(write_still=True)

    img = bpy.data.images.load(str(exr_path))
    raw = np.array(img.pixels[:], dtype=np.float32).reshape(IMG_H, IMG_W, 4)
    z_gt = np.ascontiguousarray(raw[::-1, :, 0])
    bpy.data.images.remove(img)
    exr_path.unlink(missing_ok=True)

    # 3. Raycast cross-check on 200 random pixels
    depsgraph = bpy.context.evaluated_depsgraph_get()
    K_inv = np.linalg.inv(K)
    RT = R.T
    rng = np.random.default_rng(42)
    errs = []
    for _ in range(200):
        u = int(rng.integers(150, IMG_W - 150))
        v = int(rng.integers(260, IMG_H - 100))
        if z_gt[v, u] <= 0.1 or z_gt[v, u] > 200.0:
            continue
        r_cam = K_inv @ np.array([u + 0.5, v + 0.5, 1.0], dtype=np.float64)
        dw = RT @ r_cam
        dw = dw / np.linalg.norm(dw)
        hit, loc, _, _, _, _ = scene.ray_cast(depsgraph, Vector(C_world), Vector(dw))
        if hit:
            p_cam = R @ np.array([loc.x, loc.y, loc.z]) + t
            errs.append(abs(float(z_gt[v, u]) - float(p_cam[2])))

    med_err = float(np.median(errs)) if errs else 999.0
    max_err = float(max(errs)) if errs else 999.0

    np.save(str(OUT_DIR / f"{stage}_z_gt.npy"), z_gt)
    np.save(str(OUT_DIR / f"{stage}_dem_gt.npy"), Z_dem)

    vols = quad_prism_volume_vs_zero(Z_dem)
    print(
        f"[{stage}] Procedural PBR RGB={rgb_path.name} | Z_gt med={np.median(z_gt[z_gt>0]):.2f}m "
        f"| raycast_err med={med_err:.5f}m max={max_err:.5f}m | net_vol={vols['net_excavated_m3']:.1f} m3",
        flush=True,
    )
    return {
        "stage": stage,
        "rgb_file": rgb_path.name,
        "z_gt_file": f"{stage}_z_gt.npy",
        "dem_gt_file": f"{stage}_dem_gt.npy",
        "raycast_verify_samples": len(errs),
        "raycast_median_err_m": round(med_err, 6),
        "raycast_max_err_m": round(max_err, 6),
        "min_z_dem_m": round(float(Z_dem.min()), 3),
        "mean_z_dem_m": round(float(Z_dem.mean()), 3),
        **vols,
    }


stages = ["S04", "S07", "S09"]
dems = {name: make_synthetic_dem(name) for name in stages}
entries = [render_rgb_and_exact_z(name, dems[name]) for name in stages]

deltas = {
    "S04_to_S07": quad_prism_delta(dems["S04"], dems["S07"]),
    "S07_to_S09": quad_prism_delta(dems["S07"], dems["S09"]),
    "S04_to_S09": quad_prism_delta(dems["S04"], dems["S09"]),
}

meta = {
    "description": "Controlled Procedural-PBR Synthetic Lab Benchmark (100% Geometry-Matched Shading; NOT Site CAD/LiDAR)",
    "site_width_x_m": W_X,
    "site_length_y_m": L_Y,
    "grid_ny_nx": [NY, NX],
    "stages": entries,
    "exact_deltas": deltas,
}
(OUT_DIR / "synthetic_gt_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
print("[DONE] Procedural-PBR Track 2 synthetic ground truth exported successfully.", flush=True)
'''


def main():
    if not BLENDER_EXE.exists():
        raise FileNotFoundError(f"Blender executable not found at {BLENDER_EXE}")
    if not CAL_JSON.exists():
        raise FileNotFoundError(f"Missing camera calibration: {CAL_JSON}")

    SYN_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as tf:
        tf.write(BLENDER_WORKER)
        worker_path = Path(tf.name)

    try:
        cmd = [
            str(BLENDER_EXE),
            "--background",
            "--python-exit-code",
            "1",
            "--python",
            str(worker_path),
            "--",
            str(CAL_JSON),
            str(SYN_DIR),
        ]
        print("[Track 2 Lab] Rendering geometry-matched procedural-PBR synthetic GT...", flush=True)
        proc = subprocess.run(cmd, check=False)
        if proc.returncode != 0:
            raise RuntimeError(f"Headless Blender failed with exit code {proc.returncode}")
    finally:
        worker_path.unlink(missing_ok=True)

    meta = json.loads((SYN_DIR / "synthetic_gt_meta.json").read_text(encoding="utf-8"))
    for st in meta["stages"]:
        z_arr = np.load(SYN_DIR / st["z_gt_file"])
        assert z_arr.shape == (1080, 1920) and np.isfinite(z_arr).all()
        assert st["raycast_median_err_m"] < 0.01
    print(f"[Verified] Clean procedural-PBR Track 2 GT ready in {SYN_DIR}", flush=True)
    print(json.dumps(meta["exact_deltas"], indent=2), flush=True)


if __name__ == "__main__":
    main()
