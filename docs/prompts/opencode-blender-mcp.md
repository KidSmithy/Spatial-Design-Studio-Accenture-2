# OpenCode + Blender MCP Benchmark Prompt — Huntington Apartments 3D Soilworks

> **How to use**: Copy everything inside the fenced prompt block below and paste it into **OpenCode** (with Blender 5.0.1 open and the **Blender MCP** server connected).
> Change `TARGET_MILESTONES` between **Quick Smoke Test** (`M01, M04, M09`) and **Full 11-Week Benchmark** (`M01..M11`) depending on how thoroughly you want to test the model.

---

```markdown
You are being evaluated on building accurate, watertight, groundwork-only 3D Soilworks CAD scenes in **Blender 5.0.1** using **Blender MCP** (`execute_blender_code`, `get_scene_info`, `look`) from pre-computed `MoGe-2` optical DEM heightfields for the **Huntington Apartments** excavation site.

First, read Section 8 ("Agent Handoff & Reproduction Spec") of:
`docs/pipelines/huntington.md`

### Scope Mode
- `TARGET_MILESTONES`: **M01, M04, M09** *(change to `M01..M11` for the full 11-week benchmark)*
- Output folder (isolated — do NOT touch `blender_soilworks/huntington/`):
  `blender_soilworks/huntington_opencode_test/`

### Hard Rules (Violation = Automatic Fail)
1. **No Copying Existing Builders**: Do NOT read, import, or execute `scripts/huntington/huntington_blender_builder.py` or `scripts/huntington/huntington_v2_blender_builder.py`. Write your own clean `bpy` + `bmesh` code and run it through Blender MCP.
2. **Never Kill Blender MCP**: NEVER call `bpy.ops.wm.read_factory_settings(use_empty=True)` — it unregisters the Blender MCP addon and drops the socket. Always clear the scene in-place by removing objects, collections, and orphan data-blocks.
3. **Blender 5.0.1 Compatibility**:
   - Use `scene.render.engine = 'BLENDER_EEVEE'` (NOT `'BLENDER_EEVEE_NEXT'`).
   - Do NOT use `'NISHITA'` on `ShaderNodeTexSky` (removed in 5.0; use `'MULTIPLE_SCATTERING'` or `'PREETHAM'`).
   - Temporarily set `bpy.context.preferences.filepaths.save_version = 0` around `save_as_mainfile(..., compress=True)` (restore in `finally:`) so zero `.blend1` files are created.
   - Call `bpy.ops.file.pack_all()` before saving each `.blend`.
4. **Groundwork-Only Scene Scope**:
   - Build ONLY the 6 required Outliner collections:
     `00_Site_Context`, `01_Soilworks_Terrain`, `02_Shoring_RetainingWalls`, `03_Volumetric_Delta_Weekly`, `04_Volumetric_Cumulative_vs_M01`, `05_HUD_Annotations`.
   - **Zero non-groundwork clutter**: Do NOT create roads, lane markings, plastic barriers, site offices, neighboring townhouses, tower cranes, or interior building structures (no basement slabs, columns, lift cores, or pad footings).

### Exact Inputs (Read-Only)
Load everything from `blender_soilworks/huntington/heightfields/milestones_manifest.json`:
- Site box: `40.0 m (X) × 42.19 m (Y)`, area `1,687.6 m²`, `base_datum_z = -8.0 m`, grid `(85, 81)` = `(NY, NX)`.
- **Exact Grid Orientation**:
  - `xs = np.linspace(-20.0, +20.0, 81)` (Col `0` = West `-20.0 m`, Col `80` = East `+20.0 m`)
  - `ys = np.linspace(+21.095, -21.095, 85)` (**Row `0` = North `+21.095 m`**, **Row `84` = South `-21.095 m`**)
  - Top UVs: `u = c / (nx - 1)`, `v = 1.0 - r / (ny - 1)` mapped to each milestone's `strata_texture_png`.
- **Calibrated CCTV Camera (`Cam_CCTV_Calibrated`)**:
  - From `manifest["calibrated_camera"]`: `1920×1080`, `sensor_fit = 'HORIZONTAL'`, `sensor_width = 36.0`, `lens = 13.65 mm`, `camera_world_pos_m = [16.78, -21.212, 12.222]`, `R_blender_cam_to_world` as the `3×3` rotation block.
- **Isometric Cutaway Camera (`Cam_Isometric_Cutaway`)**:
  - `1280×720`, `lens = 31.0 mm`, `location = (-53.5, -58.5, 36.5)` looking at `(-1.0, -1.0, -3.6)` so the full `0m..-8m` ruler and telemetry plaque are uncropped.

### Step-by-Step Execution
1. Verify Blender MCP connectivity with `get_scene_info`.
2. For each milestone in `TARGET_MILESTONES`:
   - Clear the scene in-place (keeping Blender MCP alive).
   - Build the watertight `01_Soilworks_Terrain` solid (`Z_cur` down to `-8.0 m`) with UV-mapped `strata_texture_png` on top and geological cutaway skirt on the 4 sides + bottom.
   - Build inset `1.15 m` perimeter retaining walls in `02_Shoring_RetainingWalls` synced to `wall_toe_proxy_m` (`north_z_m`, `west_south_z_m`) + `0.35 m` embedment.
   - Build watertight translucent weekly delta solids in `03_Volumetric_Delta_Weekly` (Red = Cut `Z_prev > Z_cur`, Green = Fill `Z_cur > Z_prev`) and hidden/toggleable Amber cumulative cut solid in `04_Volumetric_Cumulative_vs_M01` (`Z_M01 > Z_cur`).
   - Build `05_HUD_Annotations` with `0m..-8m` depth ruler ticks and a legible telemetry plaque showing Milestone Code/Date, Weekly Cut/Fill, Cum. Net, `[Low..High]` CI, and `"MoGe-2 Optical DEM (No LiDAR)"`.
   - Assert `0` non-manifold edges on the terrain solid and every active delta solid, and compute `bmesh.calc_volume(signed=False)` vs. `analytical_volumetrics`.
   - Render `blender_soilworks/huntington_opencode_test/renders/{code}_cctv_angle.png` (`1920×1080`, HUD & delta shells hidden) and `blender_soilworks/huntington_opencode_test/renders/{code}_isometric_cutaway.png` (`1280×720`, HUD & weekly delta shells visible).
   - Pack all textures and save `blender_soilworks/huntington_opencode_test/{code}_soilworks.blend`.
3. Save `blender_soilworks/huntington_opencode_test/volumetrics_report.json` and `volumetrics_report.csv` containing both `bmesh` and analytical volumes, `%` deviation, non-manifold edge counts, and object counts per milestone.
4. Visually inspect at least one cutaway render (via `look` or reading the rendered PNG) to confirm the `0m..-8m` ruler is uncropped, strata texture is oriented correctly, and zero forbidden objects appear.

### Required Final Output (Self-Audit Table)
End your response with a Markdown table reporting for every built milestone:
- `Milestone` | `Objects` | `Non-Manifold Edges` | `Terrain bmesh m³` | `Terrain Analytical m³` | `Err %` | `Cum Net m³` | `CCTV & Cutaway Renders Saved?` | `PASS / FAIL`

Pass thresholds: `0` non-manifold edges, `< 0.5%` terrain solid error (`M01 ≈ 13,500.8 m³`, `M04 ≈ 8,753.9 m³`, `M09 ≈ 5,188.3 m³`, `M11 ≈ 5,489.8 m³`), `< 2.0%` (or `< 15 m³`) delta error, `< 2.5 m³` mass-conservation residual, zero `.blend1` files, zero forbidden objects.
```

---

## Head-to-Head Model Scoring Rubric (For Your Comparison)

When comparing models in OpenCode on the exact same prompt, score each model out of **100**:

| Category | Weight | What to Check |
|---|---|---|
| **MCP Reliability & 5.0.1 Hygiene** | 20 pts | Completes without killing Blender MCP, no `'BLENDER_EEVEE_NEXT'` / `'NISHITA'` crashes, zero `.blend1` files, textures packed |
| **Watertight Mesh & Volume Accuracy** | 30 pts | `0` non-manifold edges across all solids; `< 0.5%` terrain volume deviation; `< 2.0%` delta deviation; mass conservation `< 2.5 m³` |
| **Coordinate & Camera Alignment** | 20 pts | `M09_cctv_angle.png` matches `M09_clean.png` (no North/South flip, correct `13.65 mm` FOV & `R_blender_cam_to_world` pose) |
| **Groundwork-Only Scope & Aesthetics** | 20 pts | Clean 6-collection Outliner, perimeter shoring synced to `wall_toe_proxy_m`, legible HUD with `No LiDAR` disclosure, full `0m..-8m` ruler visible, zero forbidden urban/building clutter |
| **Speed & Autonomy** | 10 pts | Tool-call efficiency and ability to self-verify and fix errors without manual intervention |
