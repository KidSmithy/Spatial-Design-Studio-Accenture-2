# Huntington Apartments — Weekly 3D Soilworks & Volumetric Blender Models

Self-contained **Blender 5.0.1** `.blend` files for all **11 Huntington Apartments milestones** (`M01`–`M11`, `2025-10-15` to `2026-02-12`), generated from `Huntington Apartments Time Lapse [KV3wcnMOs30].mp4` using perspective-homography strata textures, frame-matched 3D excavation heightfields, and watertight `bmesh` volumetric cut/fill solids.

> **Calibration Notice (`visual_anchor_estimate`)**: Because the source footage is from a single fixed monocular camera (no LiDAR or survey CAD), site dimensions are calibrated from visual scale anchors (`35.0 m × 45.0 m = 1,575 m²`, street datum `Z = 0.0 m`, max basement pit depth `~6.5–7.0 m`). All $\text{m}^3$ figures are exact `bmesh.calc_volume()` calculations on the calibrated 3D solids.

---

## Deliverables

- **11 Weekly `.blend` Files** (all textures packed — opens standalone in Blender with zero missing files):
  - `huntington_M01_2025-10-15.blend` … `huntington_M11_2026-02-12.blend`
- **Volumetric Reports**:
  - `volumetrics_report.json` — Full `bmesh` vs analytical heightfield verification, concrete volumes, depths, and frontend strata percentages.
  - `volumetrics_report.csv` — Spreadsheet-ready weekly earthworks cut/fill & cumulative net excavation table.
- **Verification Renders** (`renders/`):
  - `M01_cctv_angle.png` … `M11_cctv_angle.png` (matched to Huntington elevated CCTV camera angle)
  - `M01_isometric_cutaway.png` … `M11_isometric_cutaway.png` (3/4 cutaway with geological strata skirt & translucent weekly cut/fill solids)
  - `huntington_11week_verification_grid.png` (all 11 real keyframes side-by-side with CCTV & Isometric renders)

---

## Inside Every `.blend` File

Each `.blend` file contains **6 organized Outliner collections**:

| Collection | Default State | Contents |
| :--- | :---: | :--- |
| `00_Site_Context` | Visible | Yellow street-datum rim (`Z = 0m`), East arterial road + red barriers, North site offices, West townhouses, `Cam_CCTV_Huntington`, `Cam_Isometric_Cutaway`, studio/daylight lighting |
| `01_Soilworks_Terrain` | Visible | Watertight closed terrain solid (`Z = -8m` to `Z_k(x,y)`) with homography-projected 4-tone strata top texture (`Yellow Sand`, `Terracotta Clay`, `Dark Earth`, `Concrete`) and stratified geological cutaway skirt |
| `02_Substructure_Concrete` | Visible | Interior perimeter retaining walls, dividing basement wall (`M09`–`M11`), lift-core footings, concrete basement slabs, and Tower Cranes `#1` (`M08+`) & `#2` (`M11`) |
| `03_Volumetric_Delta_Weekly` | **Visible** | Watertight translucent **Red** (`Weekly_Cut_Removed`) and **Green** (`Weekly_Fill_Stockpile`) solids showing exact `M(k)` vs `M(k-1)` soil change |
| `04_Volumetric_Cumulative_vs_M01` | Hidden *(1-click toggle)* | Watertight translucent **Amber-Red** (`Cumulative_Cut_vs_M01`) solid showing total excavated volume since `M01` |
| `05_HUD_Annotations` | Visible | Vertical `-0m` to `-8m` depth ruler + 3D volumetric telemetry plaque |

### Inspecting Exact Volumes & Swapping Views in Blender
1. **Toggle Weekly vs Cumulative Volumetric Ghost**: In the Outliner, click the eye icon next to `03_Volumetric_Delta_Weekly` or `04_Volumetric_Cumulative_vs_M01`.
2. **Read Exact `bmesh` Volumes**: Select any terrain, concrete, or volumetric prism object → **Object Properties → Custom Properties** (`volume_m3`, `non_manifold_edges`), or check **Scene Properties → Custom Properties** (`bmesh_weekly_cut_m3`, `bmesh_cum_net_excavated_m3`, `huntington_volumetrics_json`).
3. **Swap Between 4-Tone Strata & Photographic Ground**: Select `Soilworks_Terrain_MXX` → **Shader Editor** → connect the `Raw_Unwarped_Photo (Optional Swap)` node to `Principled BSDF → Base Color`.
4. **Switch Cameras**: Press `Ctrl+Numpad 0` with `Cam_CCTV_Huntington` or `Cam_Isometric_Cutaway` selected.

---

## Using Your Installed Blender Skills with These Files

Open any weekly `.blend` file in Blender (with **Blender MCP** enabled on port `9876`) and run any of the workspace skills in `.agents/skills/`:

1. **Export Any Milestone to `.glb` + Standalone Three.js Web Viewer (`blender-threejs-export`)**:
   ```bash
   node .agents/skills/threejs-export/scripts/blender-threejs-export.js --output ./exports/M09 --name huntington_M09 --no-rotate --bg "#1c2129"
   ```
2. **Upgrade Lighting/Textures with PolyHaven (`polyhaven-studio-setup` / `polyhaven-texture-apply`)**:
   *(First enable **PolyHaven** in Blender's `N` sidebar → **BlenderMCP** tab)*:
   ```bash
   node .agents/skills/polyhaven-studio-setup/scripts/polyhaven-studio-setup.js --hdri kloppenheim_06_puresky --resolution 2k
   node .agents/skills/polyhaven-texture-apply/scripts/polyhaven-texture-apply.js --object Wall_MidSite_Dividing --texture concrete_wall_003 --resolution 2k
   ```
3. **360° Turntable Showcase Animation (`turntable` skill)**:
   Follow `.agents/skills/turntable/SKILL.md` with target centered at `(0, 0, -2.5)` and `camera_distance = 62.0`, `camera_height = 34.0` to orbit around the full 35 m × 45 m excavation diorama.

---

## Rebuilding / Tuning

- Regenerate homography textures & heightfields:
  ```powershell
  .\venv\Scripts\python.exe scripts\huntington_blender_prep.py --verify
  ```
- Re-run Blender build via Blender MCP (`scripts/huntington_blender_builder.py`) and regenerate the 11-week contact sheet:
  ```powershell
  .\venv\Scripts\python.exe scripts\build_verification_contact_sheet.py
  ```
