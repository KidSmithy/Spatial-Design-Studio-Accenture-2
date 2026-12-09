# Huntington Apartments — End-to-End 3D Soilworks, Metric Depth Benchmarking & CAD Reconstruction Pipeline

> **Project**: Zone 4 — Huntington Apartments Civil Substructure (`2025-10-15` to `2026-02-12`, 11 Milestones `M01`–`M11`)  
> **Orchestration**: **Antigravity** + **Blender MCP** (live 3D CAD/mesh generation) + **Runpod GPU** (depth extraction) + **Google ADK** + **Supabase & GCS** (cloud-only production pipeline)  
> **Calibrated Site Footprint**: `40.0 m × 42.19 m` (`1,687.6 m²`), `f = 727.94 px`, `0.016 px` visible corner reprojection RMSE  

---

## 1. End-to-End Architecture Overview

```mermaid
flowchart TD
    VID["11 Temporal-Median Clean Plates (1920x1080)<br/>M01..M11 (Machinery & Trucks Erased)"] --> CAL["Zhang Homography Calibration<br/>40.0m x 42.19m | 0.016 px RMSE"]
    VID --> RP["Runpod A40/4090 Batch<br/>6 Metric Depth Stacks (2024 vs 2026)"]
    RP --> BM["Two-Track Non-Circular Benchmark<br/>Research SSI + ASPRS Checkpoints"]
    BM --> WIN["Winner: MoGe-2 ViT-L (59.6/100)<br/>#2 CI Cross-Check: Depth Pro (56.3/100)"]

    CAL & VID --> GEM["Gemini Multimodal Calibrated-Ruler<br/>solvePnP Wall-Toe Audit (M04..M11)"]
    WIN & GEM --> HF["Anchored 85x81 Metric Heightfields<br/>+ MoGe-2 Concrete-Deck Normal Mask"]

    HF --> MCP["Antigravity + Blender MCP (Live)<br/>11 Watertight 3D .blend CAD Models<br/>(Pure Earthworks + Perimeter Shoring)"]
    HF --> ADK["Pure-Python NumPy DEM Engine<br/>Google ADK Flows 1 & 3 + Supabase & GCS<br/>+ SoilStrataViewer.jsx"]
```

---

## 2. Photogrammetric Camera Calibration & Clean Plates

1. **Temporal-Median Clean Plates (`scripts/huntington/huntington_clean_plates.py`)**:
   - Extracted 11 `1920×1080` clean plates (`M01_clean.png` … `M11_clean.png`) by computing temporal medians across short frame windows around each milestone, cleanly erasing transient excavators, piling rigs, and dump trucks so depth models see unobstructed earthworks.
2. **Exact `0.016 px` Projective Camera Calibration (`scripts/huntington/huntington_optical_reconstruct.py`)**:
   - Measured exact straight retaining-wall intersections on the 1080p image plane and solved Zhang's homography decomposition using orthogonal vanishing points (`cos(r1, r2) = 0.0000`).
   - Solved exact focal length `f = 727.94 px` (`13.65 mm` on a 36 mm sensor), pit aspect ratio `1.0547` (**`40.0 m × 42.19 m = 1,687.6 m²`**), and rooftop camera pose `[+16.78, -21.21, +12.22] m` with **`0.016 px`** visible corner RMSE (`calibrated_camera.json`).

---

## 3. Metric Depth Model Selection & Two-Track Benchmark Evaluation

### Why Single-View Depth Needs Anchoring & Rigorous Benchmarking
Unanchored monocular depth models compress concave excavation pits from a fixed oblique rooftop camera toward the surrounding `Z = 0` street plane. Furthermore, naive benchmarks can easily become circular (e.g., scoring a prompted model on the same static road pixels it was given as input, or draping real photos over a flat synthetic mesh).

To prove which 2026 depth stack is genuinely best, we executed a **non-circular Two-Track Benchmark (`scripts/eval/benchmark_6_depth_models.py`)** on **6 metric depth models** extracted via Runpod `NVIDIA A40` / `RTX 4090` (`scripts/runpod/runpod_sota_2026_extract.py`):

- **Track 1 — Real Huntington Clean Plates (`M01`–`M11`)**:
  - **Held-Out Static Street Ring (`ΔZ = 0.00 m`)**: `307,041` pixels of unchanging asphalt road & concrete apron.
  - **Blind West-Wall Checkpoint MAE**: Anchored *only* on North retaining-wall `solvePnP` points and tested blindly on the West retaining wall (`M04`–`M09`).
  - **Excavation Monotonicity (`Spearman ρ`) & `M09` Concrete Slab Flatness (`σ_Z`)**.
- **Track 2 — Controlled Procedural-PBR Synthetic Lab (`S04`, `S07`, `S09`)**:
  - Built geometry-matched procedural PBR Blender scenes (`scripts/huntington/render_synthetic_depth_gt.py`, explicitly *not* Huntington CAD/LiDAR) with **`0.66 mm` raycast-verified exact float32 Z-buffer ground truth**.
  - Evaluated **Research SSI Shape Fidelity** (`AbsRel`, `δ₁`, interior Pearson `r_pit`, terrain slope MAE) and **ASPRS Wall-Toe GCP-Anchored Volumetrics** on unseen pit-center checkpoints (`≥ 4 m` inside walls).

### 6-Model Leaderboard (Zero Circularity)

| Rank | Model | Score | T2 Shape `r_pit` | T2 SSI `AbsRel` | T2 Slope MAE | T2 Blind Ctr `RMSE_Z` | T2 Anchored Vol Err | T1 Held-Out Ring RMSE | T1 Blind West CP MAE |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **1** | **`MoGe-2 ViT-L (2026)`** | **`59.6`** | **`0.459`** | **`0.0138`** | **`0.191`** | **`0.741 m`** | **`11.5%`** *(S09: `0.3%`)* | **`0.653 m`** | **`1.517 m`** |
| **2** | **`Depth Pro (2024)`** | **`56.3`** | `0.408` | `0.0282` | `0.243` | `0.860 m` | `13.6%` *(S09: `9.0%`)* | `0.959 m` | `1.556 m` |
| **3** | `MapAnything [K-Only] (2026)` | `45.8` | `0.044` | `0.0308` | `0.588` | `1.414 m` | `24.9%` | `0.700 m` | `1.635 m` |
| **4** | `DAv2-Large (2024)` | `38.9` | `0.276` | `0.0279` | `0.292` | `2.589 m` | `66.9%` | `0.778 m` | `1.599 m` |
| **5** | `UniDepthV2-L (2026)` | `36.4` | `0.000` | `1.0000` | `0.119` | `0.847 m` | `11.9%` | `1.488 m` | `2.048 m` |
| **6** | `MapAnything [Ring Prompted]` | `36.1` | `-0.067` | `0.0640` | `0.642` | `1.874 m` | `33.3%` | `N/A (Prompted)` | `1.461 m` |
| **7** | `DA3 Metric-L (2026)` | `32.4` | `0.300` | `0.0262` | `0.303` | `2.964 m` | `82.1%` | `1.098 m` | `2.033 m` |

**Production Stack Locked In**:
1. **Primary 3D Interior Geometry & Surface Normals**: **`MoGe-2 ViT-L (2026)`** (`Ruicheng/moge-2-vitl-normal`)
2. **Secondary Confidence-Band Cross-Check (`±%` CI)**: **`Depth Pro (2024)`** (`apple/DepthPro-hf`)
3. **Full Benchmark Report & Diagnostic Figures**: [`blender_soilworks/huntington_v2_optical/benchmark_2026/BENCHMARK_EVAL_REPORT.md`](../reports/BENCHMARK_EVAL_REPORT.md)

---

## 4. Gemini Multimodal Wall-Toe Anchoring & Heightfield Reconstruction

In `scripts/huntington/huntington_moge2_prep.py`:
1. **Calibrated Depth-Ruler ROI Crops**: Projected exact `0.016 px` `solvePnP` vertical plumb lines (`0 m` to `-6 m`) onto zoomed North and West retaining-wall crops (`M04`–`M11`).
2. **Gemini Multimodal Visual Audit**: Used Gemini Vision (`thinking_budget=0`) to read concrete-to-soil toe depths while skipping excavators, haul ramps, and dark wall shadows — eliminating a legacy OpenCV `-5.5 m` shadow outlier on `M04`.
3. **`MoGe-2` Hybrid Heightfields (`85 × 81`)**:
   - Locked `MoGe-2` to the `307,041`-pixel `Z = 0` static street ring.
   - Combined the Gemini `solvePnP` macro wall-toe envelope with `MoGe-2`'s sharp relative interior relief (preserving spoil piles, ramps, and recessed footings).
   - Used **`MoGe-2` world-space surface normals (`|n_world_z| > 0.90`)** + concrete classification on `M08`–`M11` to preserve the buried soil subgrade beneath rising concrete basement slabs.
   - Computed `[Low, Mid, High]` (`±11.5%` to `±14.6%`) CI bands against `Depth Pro`.

---

## 5. Building the 3D CAD / Soilworks Models via Antigravity + Blender MCP

Using **Antigravity's live Blender MCP** (`execute_blender_code`, `get_scene_info`, and `look`), all **11 self-contained Blender 5.0.1 `.blend` models** (`M01`–`M11`) were built directly in `blender_soilworks/huntington/` via `scripts/huntington/huntington_v2_blender_builder.py`:

- **Safe In-Place Scene Reset**: Uses `clear_scene_clean()` (never `read_factory_settings`) so the BlenderMCP addon remains connected across all 11 builds.
- **Groundwork + Perimeter Shoring Only**: Stripped all non-groundwork clutter (roads, lane stripes, red barriers, site offices, townhouses, tower cranes, and interior building concrete slabs/columns/cores/footings), leaving **29 clean objects** across **6 Outliner collections**:
  1. `00_Site_Context` — `Z = 0.0 m` `Datum_Curb_*`, 3-point studio lighting, `Cam_CCTV_Calibrated` (`0.016 px`), `Cam_Isometric_Cutaway`
  2. `01_Soilworks_Terrain` — Watertight `bmesh` terrain solid (`MoGe2_Terrain_MXX`, `40.0 m × 42.19 m`) with packed `0.016 px` 4-tone strata texture + geological cutaway skirt
  3. `02_Shoring_RetainingWalls` — Perimeter shoring retaining walls only, synced to Gemini `solvePnP` wall-toe depths (`+0.35 m` toe embedment)
  4. `03_Volumetric_Delta_Weekly` — Translucent Red Weekly Cut & Green Weekly Fill watertight solids
  5. `04_Volumetric_Cumulative_vs_M01` — Toggleable Amber Cumulative Cut watertight solid
  6. `05_HUD_Annotations` — Gold `0m..-8m` depth ruler + telemetry plaque with `[Low..High]` CI & No-LiDAR notice
- **Automated Verification (`scripts/huntington/build_verification_contact_sheet.py`)**: **`11/11 PASS`** (`0` non-manifold edges on all 44 terrain & delta solids, `0.00%` terrain solid deviation vs. analytical quad-prism integrals, exact mass conservation, refreshed `6,094 KB` 11-week contact sheet in `blender_soilworks/huntington/renders/huntington_11week_verification_grid.png`).

---

## 6. Cloud-Only Production Pipeline (Zero Blender, Supabase + GCS + Google ADK)

To deploy volumetric analytics in Cloud Run without Blender or local disk dependencies:

- **One-Time GCS Input Seeder (`scripts/seed/seed_volumetrics_inputs_to_gcs.py`)**: Uploaded all 53 Huntington DEM inputs (`MoGe-2` & `Depth Pro` `.npy` heightfields, `calibrated_camera.json`, `gemini_wall_toe_anchors.json`, `benchmark_2026_report.json`, clean plates, ruler crops) to `gs://spatial-design-studio-media/volumetrics/huntington/`.
- **Pure-Python / NumPy Service (`backend/services/volumetric_service.py`)**:
  - Pulls inputs strictly from GCS into ephemeral `settings.SCRATCH_DIR`, computes bilinear quad-prism Cut/Fill $\text{m}^3$ (`~1 ms/week`) + `[Low..High]` CI, renders 11 3-panel 2D DEM Cut/Fill Heatmap PNGs (`milestone_01..11_dem_diff.png`), uploads them to GCS (`frames/huntington/`), and persists keyed run & milestone records strictly to Supabase (`insight_narratives` table). Raises `VolumetricsNotBuilt` (`503`) if absent (zero local fallback).
- **Flow 1 (`backend/agents/adk_soilworks.py` + `scripts/eval/run_adk_soilworks_pipeline.py`)**: Cloud-native `SoilworksSurveyorAgent` with 6 strict ADK tools (`get_depth_model_leaderboard`, `inspect_retaining_wall_roi`, `raycast_wall_toe_points`, `run_dem_differencing`, `audit_physical_sanity`, `publish_volumetrics_to_cloud`).
- **Flow 3 (`backend/agents/adk_assistant.py`, `backend/routers/volumetrics.py`, `backend/telegram_bot/qa.py`)**:
  - `GET /api/volumetrics?zone=huntington` & `POST /api/volumetrics/chat` (`VolumetricAssistant` with `get_volumetric_breakdown`, `compare_volumetric_progress`, `show_volumetric_evidence`).
  - Injects volumetric $\text{m}^3$, CI bands, and No-LiDAR disclosure into `InsightsAnalyst` (`facts_for_narrative()`) and Telegram RTO Q&A (`site_context()`).
- **Frontend (`frontend/src/components/SoilStrataViewer.jsx`)**: Added the **`DEM Cut/Fill Map`** view tab (streaming GCS heatmaps via `/media/...` with lightbox) and a 4-card **Optical DEM Earthworks Volumetrics** strip.

---

## 7. Final 11-Week Volumetric Summary (`MoGe-2` + `solvePnP`)

| Code | Date | Phase | Wall-Toe (`N / W-S`) | Weekly Cut ($\text{m}^3$) | Weekly Fill ($\text{m}^3$) | Cum. Net ($\text{m}^3$) | CI Band `[Low..High]` ($\text{m}^3$) |
|---|---|---|---:|---:|---:|---:|---:|
| `M01` | 2025-10-15 | Initial Bare Site & Surface Setup | `0.0 / 0.0 m` | `0.0` | `0.0` | `0.0` | `[0 .. 0]` |
| `M02` | 2025-10-27 | Perimeter Shoring & Contiguous Piling | `grade strip` | `805.3` | `1.5` | `803.7` | `[711 .. 896]` |
| `M03` | 2025-11-08 | Initial Bulk Excavation Cut & Haul Ramp | `early cut` | `1,234.1` | `2.7` | `2,035.1` | `[1,801 .. 2,269]` |
| `M04` | 2025-11-20 | Active Deep Bulk Pit Excavation | `-2.50 / -2.05 m` | `2,711.8` | `0.0` | `4,746.9` | `[4,201 .. 5,293]` |
| `M05` | 2025-12-02 | Pit Deepening & Earth Haulage Operations | `-2.40 / -3.45 m` | `1,182.4` | `134.4` | `5,794.9` | `[4,951 .. 6,639]` |
| `M06` | 2025-12-14 | Foundation Cap Piling Across Pit Floor | `-3.05 / -4.80 m` | `921.8` | `194.8` | `6,522.0` | `[5,604 .. 7,440]` |
| `M07` | 2025-12-26 | Subgrade Leveling & Detailed Pit Trimming | `-4.20 / -4.35 m` | `959.2` | `380.2` | `7,101.0` | `[6,284 .. 7,918]` |
| `M08` | 2026-01-07 | Blinding Concrete & Tower Crane Base | `-5.30 / -4.25 m` | `1,043.8` | `112.2` | `8,032.7` | `[7,109 .. 8,956]` |
| `M09` | 2026-01-19 | Basement Slab Rebar Grid Placement | `-6.00 / -4.50 m` | `380.9` | `101.1` | `8,312.5` | `[7,356 .. 9,268]` |
| `M10` | 2026-01-31 | Continuous Concrete Slab Pouring | `-4.65 / -5.70 m` | `690.5` | `793.7` | `8,209.2` | `[7,265 .. 9,153]` |
| `M11` | 2026-02-12 | Ground Substructure & Slab Complete (100%) | `-4.60 / -5.80 m` | `172.1` | `370.4` | `8,011.0` | `[7,090 .. 8,932]` |

> **Accuracy & No-LiDAR Disclosure**: All figures carry `"calibration_mode": "moge2_solvepnp_wall_toe_no_lidar"`. No ground-truth site LiDAR or civil CAD survey exists for Huntington Apartments; volumes are optical DEM estimates anchored to `0.016 px` `solvePnP` retaining-wall geometry and reported with `[Low..High]` (`±11.5%`–`±14.6%`) confidence bands.

---

## 8. Agent Handoff & Reproduction Spec (For OpenCode / External AI Models)

This section provides the exact, self-contained specification for an external AI coding agent (such as **OpenCode** connected to **Blender MCP**) to independently build and verify the Huntington 3D Soilworks CAD scenes from the pre-computed `MoGe-2` optical DEMs — without relying on our existing builder scripts or overwriting production outputs.

### 8.1 Strict Anti-Cheat & Isolation Rules

1. **Do NOT import, call, or copy** `scripts/huntington/huntington_blender_builder.py` or `scripts/huntington/huntington_v2_blender_builder.py`. Write fresh Blender Python (`bpy` + `bmesh`) code executed through the Blender MCP tool (`execute_blender_code`).
2. **Do NOT modify or overwrite** `blender_soilworks/huntington/` (production outputs). Write all generated `.blend` files, renders, and reports into an isolated directory:
   - `blender_soilworks/huntington_opencode_test/`
   - `blender_soilworks/huntington_opencode_test/renders/`
   - `blender_soilworks/huntington_opencode_test/volumetrics_report.json`
   - `blender_soilworks/huntington_opencode_test/volumetrics_report.csv`

### 8.2 Exact Read-Only Input Paths & Data Schema

All pre-computed `MoGe-2` inputs live under the workspace root:

| Input | Path | Format & Key Fields |
|---|---|---|
| **Master Manifest** | `blender_soilworks/huntington/heightfields/milestones_manifest.json` | JSON containing `site_dimensions_m`, `calibrated_camera`, and `milestones[0..10]` |
| **Heightfields (`M01`–`M11`)** | `blender_soilworks/huntington/heightfields/M{01..11}_moge2_heightfield.npy` | `np.float32`, shape `(85, 81)` = `(NY, NX)`, meters relative to datum `Z = 0.0 m` |
| **Strata Textures (`M01`–`M11`)** | `blender_soilworks/huntington/textures/M{01..11}_strata_map.png` | `960 × 1012` perspective-unwarped top-down soil strata color map |
| **Raw Unwarped (`M01`–`M11`)** | `blender_soilworks/huntington/textures/M{01..11}_raw_unwarped.png` | `960 × 1012` perspective-unwarped CCTV surface texture |
| **Clean CCTV Plates** | `blender_soilworks/huntington_v2_optical/clean_plates/M{01..11}_clean.png` | `1920 × 1080` original site photos (for visual alignment verification) |
| **Camera Calibration** | `blender_soilworks/huntington_v2_optical/calibrated_camera.json` | Also embedded verbatim under `milestones_manifest.json["calibrated_camera"]` |

**Exact Coordinate & Grid Orientation (Critical — Prevents North/South Flip):**
- `site_dimensions_m`: `width_x = 40.0`, `length_y = 42.19`, `area_m2 = 1687.6`, `base_datum_z = -8.0`, `grid_ny_nx = [85, 81]`.
- Grid mapping for `Z[r, c]` (`r ∈ 0..84`, `c ∈ 0..80`):
  - `xs = np.linspace(-20.0, +20.0, 81)` — Col `0` = West (`-20.0 m`), Col `80` = East (`+20.0 m`).
  - `ys = np.linspace(+21.095, -21.095, 85)` — **Row `0` = North (`+21.095 m`)**, **Row `84` = South (`-21.095 m`)**.
- Top-surface UV mapping (1:1 with `M{k}_strata_map.png`):
  - `u = c / (nx - 1)`
  - `v = 1.0 - r / (ny - 1)`

**Key Fields Inside Each `milestones[i]` Entry:**
- `milestone_index` (`1..11`), `code` (`"M01".."M11"`), `date`, `phase`
- `heightfield_npy`, `strata_texture_png`, `raw_unwarped_png`, `clean_plate_png`
- `analytical_volumetrics`: `terrain_solid_m3`, `weekly_cut_m3`, `weekly_fill_m3`, `weekly_net_excavated_m3`, `cum_cut_vs_m01_m3`, `cum_fill_vs_m01_m3`, `cum_net_excavated_m3`, `avg_depth_below_datum_m`, `max_depth_below_datum_m`
- `cum_net_ci_m3`: `[low_m3, mid_m3, high_m3]`, `cum_net_ci_pct`
- `wall_toe_proxy_m`: `{"north_z_m": float, "west_south_z_m": float, "concrete_deck_visible": bool}`

### 8.3 Blender 5.0.1 + Blender MCP Critical Guardrails

1. **NEVER call `bpy.ops.wm.read_factory_settings(use_empty=True)`** — it disables the BlenderMCP addon and kills the live MCP socket mid-run. Clear the scene in-place by unlinking/removing objects, collections, and orphan data-blocks (`bpy.data.meshes`, `materials`, `lights`, `cameras`, `curves`, `images`).
2. **Render Engine**: Use `scene.render.engine = 'BLENDER_EEVEE'` (Blender 5.0.1 removed `'BLENDER_EEVEE_NEXT'`).
3. **World Sky Shader**: `ShaderNodeTexSky` removed `'NISHITA'` in Blender 5.0. Use `'MULTIPLE_SCATTERING'` or `'PREETHAM'` (or a clean studio world shader).
4. **Prevent `.blend1` Backup Clutter**: Wrap `bpy.ops.wm.save_as_mainfile(filepath=..., compress=True)` with `prefs.filepaths.save_version = 0` and restore the original value in a `finally:` block.
5. **Pack Textures**: Call `bpy.ops.file.pack_all()` before saving so every `.blend` is self-contained.
6. **Calibrated CCTV Camera (`Cam_CCTV_Calibrated`)**:
   - Resolution: `1920 × 1080`, `sensor_fit = 'HORIZONTAL'`, `sensor_width = 36.0`, `lens = 13.65` mm (`calibrated_camera["blender_lens_mm_36mm_sensor"]`).
   - World transform: Build a `4 × 4` `mathutils.Matrix` with `R_blender_cam_to_world` (upper-left `3 × 3`) and `camera_world_pos_m = [16.78, -21.212, 12.222]` (translation column).
7. **Isometric Cutaway Camera (`Cam_Isometric_Cutaway`)**:
   - Resolution: `1280 × 720`, `lens = 31.0` mm, `location = (-53.5, -58.5, 36.5)`, aimed via `track_to` at `(-1.0, -1.0, -3.6)` so the entire `0m..-8m` depth ruler and telemetry plaque stay cleanly in frame.

### 8.4 Groundwork-Only Scene Contract (6 Outliner Collections)

Every milestone `.blend` must contain **pure earthworks + perimeter shoring only**:

| Collection | Required Contents |
|---|---|
| `00_Site_Context` | `Datum_Curb_*` boundary markers at `Z = 0.0 m`, 3-point studio lighting, `Cam_CCTV_Calibrated`, `Cam_Isometric_Cutaway` |
| `01_Soilworks_Terrain` | Single closed watertight `bmesh` terrain solid from `Z_cur(r, c)` down to `base_datum_z = -8.0 m` (strata UV top + geological cutaway skirt) |
| `02_Shoring_RetainingWalls` | Perimeter retaining walls inset `1.15 m` from site boundary, bottom synced to `wall_toe_proxy_m` (`north_z_m` / `west_south_z_m`) + `0.35 m` embedment |
| `03_Volumetric_Delta_Weekly` | Watertight translucent **Red** Weekly Cut solid (`Z_prev > Z_cur`) and **Green** Weekly Fill solid (`Z_cur > Z_prev`), visible in cutaway view |
| `04_Volumetric_Cumulative_vs_M01` | Watertight translucent **Amber** Cumulative Cut solid (`Z_M01 > Z_cur`), hidden/toggleable by default |
| `05_HUD_Annotations` | `0m..-8m` depth ruler ticks + telemetry plaque showing Milestone Code/Date, Weekly Cut/Fill, Cum. Net, `[Low..High]` CI, and `"MoGe-2 Optical DEM (No LiDAR)"` |

**Strictly Forbidden Objects (Zero Tolerance):** No roads, lane markings, red plastic barriers, site offices, neighboring townhouses, tower cranes, or interior building structures (no basement slabs, columns, lift cores, or pad footings).

### 8.5 Quantitative Pass / Fail Acceptance Checklist

An external agent's build passes only if **every** check below succeeds:

| Check | Pass Criterion |
|---|---|
| **Manifold Integrity** | `sum(1 for e in bm.edges if not e.is_manifold) == 0` on `01_Soilworks_Terrain` and every active delta solid |
| **Terrain Solid Volume** | `|bmesh_vol - analytical_vol| / analytical_vol < 0.5%` (`M01 = 13,500.8 m³`, `M04 = 8,753.9 m³`, `M09 = 5,188.3 m³`, `M11 = 5,489.8 m³`) |
| **Delta Solid Volume** | `|bmesh_vol - analytical_vol| / analytical_vol < 2.0%` (or `< 15 m³` on near-zero shells) |
| **Mass Conservation** | `|(cum_net_k - cum_net_{k-1}) - (wk_cut_k - wk_fill_k)| < 2.5 m³` for all `k = 2..11` |
| **Reference Milestones** | `M04` cum. net `≈ 4,746.9 m³`, `M09` peak `≈ 8,312.5 m³`, `M11` final `≈ 8,011.1 m³ [7,090..8,932 m³]` |
| **Dual Renders** | `M{k}_cctv_angle.png` (`1920×1080`, HUD & delta shells hidden) and `M{k}_isometric_cutaway.png` (`1280×720`, HUD & weekly shells visible, full `0m..-8m` ruler uncropped) |
| **Scene Hygiene** | Zero forbidden non-groundwork objects; zero `.blend1` files; all textures packed; Blender MCP socket still responsive after completion |
