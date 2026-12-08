# Huntington Apartments — 11-Week Pure Earthworks & Shoring 3D Models (Blender 5.0.1, `MoGe-2`)

This directory contains **11 self-contained, photogrammetrically calibrated Blender 5.0.1 `.blend` models** (`M01`–`M11`, `2025-10-15` to `2026-02-12`) built live via **Blender MCP** and stripped strictly to **Pure Earthworks + Perimeter Shoring** (zero roads, townhouses, site offices, tower cranes, or interior concrete building slabs/cores/columns):

- **Primary 3D Geometry & Surface Normals**: **`MoGe-2 ViT-L (2026)`** (`Ruicheng/moge-2-vitl-normal` — Phase 1B `#1` overall: `59.6/100`, `0.0138` SSI AbsRel, `0.653 m` held-out static-ring RMSE, `±11.5%` controlled-lab volumetric error).
- **Secondary Confidence-Band Cross-Check (`±%` CI)**: **`Depth Pro (2024)`** (`apple/DepthPro-hf` — Phase 1B `#2` overall: `56.3/100`).
- **Absolute Macro Depth Anchor & Shoring Wall Depths**: **Gemini Multimodal Visual Wall-Toe Audit** reading calibrated `0.016 px` `solvePnP` depth rulers projected directly onto the North & West retaining walls (`M04`–`M11`), syncing both the `MoGe-2` terrain depth envelope and the perimeter shoring retaining walls (`+0.35 m` toe embedment).
- **Site Footprint & Camera Calibration**: `40.0 m × 42.19 m` (`1,687.6 m²`, exact orthogonal retaining-wall homography decomposition, `f = 727.94 px`, `0.016 px` visible corner RMSE, `Cam_CCTV_Calibrated` matching the rooftop camera pixel-for-pixel).

> **Honest Accuracy Disclosure**: Calibration mode is `"moge2_solvepnp_wall_toe_no_lidar"`. No ground-truth site LiDAR or civil CAD survey exists for Huntington Apartments; volumes are optical DEM estimates anchored to `solvePnP` retaining-wall geometry and reported with `[Low..High]` (`±%`) confidence intervals. Full 6-model benchmark details live in [`../huntington_v2_optical/benchmark_2026/BENCHMARK_EVAL_REPORT.md`](../huntington_v2_optical/benchmark_2026/BENCHMARK_EVAL_REPORT.md).

---

## 11-Week Volumetric Summary (`MoGe-2` Optical Earthworks + Shoring)

| Code | Date | Phase | Wall-Toe Proxy (`N / W-S`) | Weekly Cut ($\text{m}^3$) | Weekly Fill ($\text{m}^3$) | Cum. Net Excavated ($\text{m}^3$) | CI Band `[Low..High]` ($\text{m}^3$) | Shoring Walls ($\text{m}^3$) | v1 Parametric Cum. Net ($\text{m}^3$) | Non-Manifold |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `M01` | 2025-10-15 | Initial Bare Site & Surface Setup | `0.0 / 0.0 m` | `0.0` | `0.0` | `0.0` | `[0 .. 0]` | `0.0` | `0.0` | `0` |
| `M02` | 2025-10-27 | Perimeter Shoring & Contiguous Piling | `grade strip` | `805.4` | `1.6` | `803.7` | `[711 .. 896]` | `39.2` | `1,679.7` | `0` |
| `M03` | 2025-11-08 | Initial Bulk Excavation Cut & Haul Ramp | `early cut` | `1,234.8` | `3.3` | `2,035.1` | `[1,801 .. 2,269]` | `103.4` | `2,876.2` | `0` |
| `M04` | 2025-11-20 | Active Deep Bulk Pit Excavation | `-2.50 / -2.05 m` | `2,711.9` | `0.0` | `4,746.9` | `[4,201 .. 5,293]` | `225.1` | `4,939.7` | `0` |
| `M05` | 2025-12-02 | Pit Deepening & Earth Haulage Operations | `-2.40 / -3.45 m` | `1,184.0` | `135.8` | `5,794.9` | `[4,951 .. 6,639]` | `287.5` | `5,757.2` | `0` |
| `M06` | 2025-12-14 | Foundation Cap Piling Across Pit Floor | `-3.05 / -4.80 m` | `929.9` | `202.7` | `6,522.0` | `[5,604 .. 7,440]` | `349.7` | `6,247.1` | `0` |
| `M07` | 2025-12-26 | Subgrade Leveling & Detailed Pit Trimming | `-4.20 / -4.35 m` | `961.2` | `382.7` | `7,101.0` | `[6,284 .. 7,918]` | `356.6` | `5,869.4` | `0` |
| `M08` | 2026-01-07 | Blinding Concrete & Tower Crane Base | `-5.30 / -4.25 m` | `1,051.2` | `117.3` | `8,032.7` | `[7,109 .. 8,956]` | `400.3` | `7,507.5` | `0` |
| `M09` | 2026-01-19 | Basement Slab Rebar Grid Placement | `-6.00 / -4.50 m` | `383.4` | `104.4` | `8,312.5` | `[7,356 .. 9,268]` | `476.8` | `7,867.6` | `0` |
| `M10` | 2026-01-31 | Continuous Concrete Slab Pouring | `-4.65 / -5.70 m` | `692.8` | `795.8` | `8,209.6` | `[7,265 .. 9,153]` | `462.1` | `8,229.9` | `0` |
| `M11` | 2026-02-12 | Ground Substructure & Slab Complete (100%) | `-4.60 / -5.80 m` | `185.5` | `384.5` | `8,011.1` | `[7,090 .. 8,932]` | `467.0` | `8,404.7` | `0` |

---

## Outliner Collections (Pure Earthworks + Shoring Only — 29 Objects Total)

1. `00_Site_Context` — Street-level `Z = 0.0 m` `Datum_Curb_*`, studio 3-point lighting, `Cam_CCTV_Calibrated` (`0.016 px`), `Cam_Isometric_Cutaway` *(all surrounding roads, lane markings, red barriers, site offices, and townhouses removed)*
2. `01_Soilworks_Terrain` — Watertight `bmesh` terrain solid (`MoGe2_Terrain_MXX`) with packed `0.016 px` 4-tone strata texture + geological cutaway skirt
3. `02_Shoring_RetainingWalls` — Perimeter shoring retaining walls **only**, synced to measured Gemini `solvePnP` wall-toe depths *(all tower cranes, slabs, elevated decks, columns, lift cores, footings, and dividing walls removed)*
4. `03_Volumetric_Delta_Weekly` — Translucent Red Weekly Cut & Green Weekly Fill watertight solids *(visible by default)*
5. `04_Volumetric_Cumulative_vs_M01` — Translucent Amber Cumulative Cut watertight solid *(toggleable in Outliner)*
6. `05_HUD_Annotations` — Gold depth ruler (`0m` to `-8m`) + telemetry plaque with `[Low..High]` CI & No-LiDAR notice *(toggleable in Outliner)*

---

## Reproduction Commands

```powershell
# 1. Gemini multimodal calibrated-ruler wall-toe audit + MoGe-2/DepthPro heightfields
.\venv\Scripts\python.exe scripts\huntington\huntington_moge2_prep.py

# 2. Rebuild all 11 groundwork-only .blend files live in Blender 5.0.1 via Blender MCP
#    (uses scripts/huntington/huntington_v2_blender_builder.py -> build_moge2_batch)

# 3. Verify 11/11 mesh integrity, mass conservation, and rebuild contact sheet
.\venv\Scripts\python.exe scripts\huntington\build_verification_contact_sheet.py
```
