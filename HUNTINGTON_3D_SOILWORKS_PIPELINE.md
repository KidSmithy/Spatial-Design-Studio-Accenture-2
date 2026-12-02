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

1. **Temporal-Median Clean Plates (`scripts/huntington_clean_plates.py`)**:
   - Extracted 11 `1920×1080` clean plates (`M01_clean.png` … `M11_clean.png`) by computing temporal medians across short frame windows around each milestone, cleanly erasing transient excavators, piling rigs, and dump trucks so depth models see unobstructed earthworks.
2. **Exact `0.016 px` Projective Camera Calibration (`scripts/huntington_optical_reconstruct.py`)**:
   - Measured exact straight retaining-wall intersections on the 1080p image plane and solved Zhang's homography decomposition using orthogonal vanishing points (`cos(r1, r2) = 0.0000`).
   - Solved exact focal length `f = 727.94 px` (`13.65 mm` on a 36 mm sensor), pit aspect ratio `1.0547` (**`40.0 m × 42.19 m = 1,687.6 m²`**), and rooftop camera pose `[+16.78, -21.21, +12.22] m` with **`0.016 px`** visible corner RMSE (`calibrated_camera.json`).

---

## 3. Metric Depth Model Selection & Two-Track Benchmark Evaluation

### Why Single-View Depth Needs Anchoring & Rigorous Benchmarking
Unanchored monocular depth models compress concave excavation pits from a fixed oblique rooftop camera toward the surrounding `Z = 0` street plane. Furthermore, naive benchmarks can easily become circular (e.g., scoring a prompted model on the same static road pixels it was given as input, or draping real photos over a flat synthetic mesh).

To prove which 2026 depth stack is genuinely best, we executed a **non-circular Two-Track Benchmark (`scripts/benchmark_6_depth_models.py`)** on **6 metric depth models** extracted via Runpod `NVIDIA A40` / `RTX 4090` (`scripts/runpod_sota_2026_extract.py`):

- **Track 1 — Real Huntington Clean Plates (`M01`–`M11`)**:
  - **Held-Out Static Street Ring (`ΔZ = 0.00 m`)**: `307,041` pixels of unchanging asphalt road & concrete apron.
  - **Blind West-Wall Checkpoint MAE**: Anchored *only* on North retaining-wall `solvePnP` points and tested blindly on the West retaining wall (`M04`–`M09`).
  - **Excavation Monotonicity (`Spearman ρ`) & `M09` Concrete Slab Flatness (`σ_Z`)**.
- **Track 2 — Controlled Procedural-PBR Synthetic Lab (`S04`, `S07`, `S09`)**:
  - Built geometry-matched procedural PBR Blender scenes (`scripts/render_synthetic_depth_gt.py`, explicitly *not* Huntington CAD/LiDAR) with **`0.66 mm` raycast-verified exact float32 Z-buffer ground truth**.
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
3. **Full Benchmark Report & Diagnostic Figures**: [`blender_soilworks/huntington_v2_optical/benchmark_2026/BENCHMARK_EVAL_REPORT.md`](./blender_soilworks/huntington_v2_optical/benchmark_2026/BENCHMARK_EVAL_REPORT.md)

---

## 4. Gemini Multimodal Wall-Toe Anchoring & Heightfield Reconstruction

In `scripts/huntington_moge2_prep.py`:
1. **Calibrated Depth-Ruler ROI Crops**: Projected exact `0.016 px` `solvePnP` vertical plumb lines (`0 m` to `-6 m`) onto zoomed North and West retaining-wall crops (`M04`–`M11`).
2. **Gemini Multimodal Visual Audit**: Used Gemini Vision (`thinking_budget=0`) to read concrete-to-soil toe depths while skipping excavators, haul ramps, and dark wall shadows — eliminating a legacy OpenCV `-5.5 m` shadow outlier on `M04`.
3. **`MoGe-2` Hybrid Heightfields (`85 × 81`)**:
   - Locked `MoGe-2` to the `307,041`-pixel `Z = 0` static street ring.
   - Combined the Gemini `solvePnP` macro wall-toe envelope with `MoGe-2`'s sharp relative interior relief (preserving spoil piles, ramps, and recessed footings).
   - Used **`MoGe-2` world-space surface normals (`|n_world_z| > 0.90`)** + concrete classification on `M08`–`M11` to preserve the buried soil subgrade beneath rising concrete basement slabs.
   - Computed `[Low, Mid, High]` (`±11.5%` to `±14.6%`) CI bands against `Depth Pro`.

---

## 5. Building the 3D CAD / Soilworks Models via Antigravity + Blender MCP

Using **Antigravity's live Blender MCP** (`execute_blender_code`, `get_scene_info`, and `look`), all **11 self-contained Blender 5.0.1 `.blend` models** (`M01`–`M11`) were built directly in `blender_soilworks/huntington/` via `scripts/huntington_v2_blender_builder.py`:

- **Safe In-Place Scene Reset**: Uses `clear_scene_clean()` (never `read_factory_settings`) so the BlenderMCP addon remains connected across all 11 builds.
- **Groundwork + Perimeter Shoring Only**: Stripped all non-groundwork clutter (roads, lane stripes, red barriers, site offices, townhouses, tower cranes, and interior building concrete slabs/columns/cores/footings), leaving **29 clean objects** across **6 Outliner collections**:
  1. `00_Site_Context` — `Z = 0.0 m` `Datum_Curb_*`, 3-point studio lighting, `Cam_CCTV_Calibrated` (`0.016 px`), `Cam_Isometric_Cutaway`
  2. `01_Soilworks_Terrain` — Watertight `bmesh` terrain solid (`MoGe2_Terrain_MXX`, `40.0 m × 42.19 m`) with packed `0.016 px` 4-tone strata texture + geological cutaway skirt
  3. `02_Shoring_RetainingWalls` — Perimeter shoring retaining walls only, synced to Gemini `solvePnP` wall-toe depths (`+0.35 m` toe embedment)
  4. `03_Volumetric_Delta_Weekly` — Translucent Red Weekly Cut & Green Weekly Fill watertight solids
  5. `04_Volumetric_Cumulative_vs_M01` — Toggleable Amber Cumulative Cut watertight solid
  6. `05_HUD_Annotations` — Gold `0m..-8m` depth ruler + telemetry plaque with `[Low..High]` CI & No-LiDAR notice
- **Automated Verification (`scripts/build_verification_contact_sheet.py`)**: **`11/11 PASS`** (`0` non-manifold edges on all 44 terrain & delta solids, `0.00%` terrain solid deviation vs. analytical quad-prism integrals, exact mass conservation, refreshed `6,094 KB` 11-week contact sheet in `blender_soilworks/huntington/renders/huntington_11week_verification_grid.png`).

---

## 6. Cloud-Only Production Pipeline (Zero Blender, Supabase + GCS + Google ADK)

To deploy volumetric analytics in Cloud Run without Blender or local disk dependencies:

- **One-Time GCS Input Seeder (`scripts/seed_volumetrics_inputs_to_gcs.py`)**: Uploaded all 53 Huntington DEM inputs (`MoGe-2` & `Depth Pro` `.npy` heightfields, `calibrated_camera.json`, `gemini_wall_toe_anchors.json`, `benchmark_2026_report.json`, clean plates, ruler crops) to `gs://spatial-design-studio-media/volumetrics/huntington/`.
- **Pure-Python / NumPy Service (`backend/services/volumetric_service.py`)**:
  - Pulls inputs strictly from GCS into ephemeral `settings.SCRATCH_DIR`, computes bilinear quad-prism Cut/Fill $\text{m}^3$ (`~1 ms/week`) + `[Low..High]` CI, renders 11 3-panel 2D DEM Cut/Fill Heatmap PNGs (`milestone_01..11_dem_diff.png`), uploads them to GCS (`frames/huntington/`), and persists keyed run & milestone records strictly to Supabase (`insight_narratives` table). Raises `VolumetricsNotBuilt` (`503`) if absent (zero local fallback).
- **Flow 1 (`backend/agents/adk_soilworks.py` + `scripts/run_adk_soilworks_pipeline.py`)**: Cloud-native `SoilworksSurveyorAgent` with 6 strict ADK tools (`get_depth_model_leaderboard`, `inspect_retaining_wall_roi`, `raycast_wall_toe_points`, `run_dem_differencing`, `audit_physical_sanity`, `publish_volumetrics_to_cloud`).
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
