# Zone 1 (`civil`) — End-to-End Dual-Camera 3D Soilworks, AI Pit Boundary & Volumetric Pipeline

> **Project**: Zone 1 — Civil Clearance & Earthworks (`2025-10-08` to `2025-12-03`, 9 Milestones `W01`–`W09`)  
> **Cameras**: Dual fixed wide-baseline CCTV cameras (`cam1`: `video1_groundwork.mp4`, `cam2`: `video2_groundwork.mp4`, `1280×720`)  
> **Orchestration**: **Antigravity** + **Runpod GPU** (multi-view depth + `SAM 2.1`) + **Gemini 3.8 Flash / Robotics-ER 2** (spatial prompting) + **Live Blender MCP** (watertight 3D CAD & `.glb` export)  
> **Calibrated Stereo Geometry**: `88.01 m` baseline, `127.1°` convergence angle, `±2.2%` scale IQR (`No LiDAR`)  
> **Evolving AI Pit Footprint**: `0.0 → 912.7 m²` (`103 × 85` grid, `0.55 m` cells) via **`#5 SAM 2.1 + Hybrid (Robotics-ER 2 + MoGe-2)`**

---

## 1. End-to-End Architecture Overview

```mermaid
flowchart TD
    VID["15 Daylight Temporal-Median Clean Plates (1280x720)<br/>W01..W09 cam1 + W04..W09 cam2"] --> CAL["Exact H_floor Stereo Calibration + BA<br/>88.01m Baseline | 127.1 deg | ±2.2% Scale IQR"]
    VID --> RP1["Runpod NVIDIA A40 Batch (~$0.041)<br/>MoGe-2 ViT-L | MapAnything MV | Depth Pro"]
    RP1 --> BM1["Non-Circular Dual vs Single-Cam Benchmark<br/>Winner: MoGe-2 Dual-View (+30.4% RMSE_Z Gain)<br/>Secondary CI: MapAnything Multi-View Posed"]

    VID & RP1 --> AI["AI Pit Boundary Shootout (Zero-Leakage)<br/>Gemini Robotics-ER 2 + Gemini 3.8 Flash<br/>+ Runpod SAM 2.1 Hiera-Large (~$0.022)"]
    AI --> MASK["Selected: #5 SAM 2.1 + Hybrid (ER 2 + MoGe-2)<br/>Visibility-Aware Dual-Cam Fusion<br/>Master Block 912.7 m2 + Evolving W01..W09 Masks"]

    CAL & BM1 & MASK --> HF["Clean-Earthworks Evolving Heightfields (103x85)<br/>Canopy + W07-W09 SAM 2.1 Vehicle/Clutter Masking<br/>W01->W09 (0.0 -> 1,169.8 m3, peak 1,233.9 m3)"]
    HF --> MCP["Plan 2: Live Blender MCP (Blender 5.0)<br/>Watertight .blend CAD + 4-Tone Strata + week1..9.glb"]
    MCP --> CLOUD["Plan 3 (Next): GCS + Supabase + Google ADK<br/>+ ModelViewer.jsx & DEM Cut/Fill Map"]
```

---

## 2. Stage 1 — Daylight Temporal-Median Clean Plates

In [`scripts/civil/zone1_clean_plates.py`](../../scripts/civil/zone1_clean_plates.py):
- Extracted **15 quality-gated `1280×720` daylight temporal-median clean plates** (`n = 30` frames per milestone, `min_bg_corr >= 0.676`) from `filtered_videos/video1_groundwork.mp4` and `filtered_videos/video2_groundwork.mp4` using Supabase `clock_states` probes:
  - `W01` (`2025-10-08`) – `W03` (`2025-10-22`): `cam1`-only (locked into the shared dual-camera 3D frame).
  - `W04` (`2025-10-29`): pairs `cam1` with `cam2` from `2025-10-30` midday (skipping `cam2`'s Oct 29 zoom-on-trees glitch).
  - `W05` (`2025-11-05`) – `W09` (`2025-12-03`): synchronized `cam1 + cam2` pairs.
- Erased transient dump trucks, excavators, and loaders while rejecting night/rain frames (`blender_soilworks/civil_dual_optical/clean_plates/`).

![Zone 1 9-Week Dual-Camera Clean Plates](../images/zone1/clean_plates_grid.jpg)

---

## 3. Stage 2 — Closed-Form `H_floor` Stereo Calibration

In [`scripts/civil/zone1_dual_calibrate.py`](../../scripts/civil/zone1_dual_calibrate.py):
- Solved closed-form pit-floor homography `H_floor` across **9 synchronized stationary machinery bases (`F01`–`F09`, Nov 14–Dec 03)**, decomposed via `cv2.decomposeHomographyMat` (disambiguated using the `1203` crane boom tip `B10`), and refined with pure-NumPy Levenberg-Marquardt bundle adjustment enforcing a shared horizontal plane normal across `F01`–`F09` and the `G01`–`G03` terrace grade rim.
- Grounded metric scale via `MoGe-2` / `MapAnything` ray-distance consensus (`scale_factor = 88.0096`, `±2.2%` IQR):
  - **`cam1`**: `f = 1174.03 px` (`33.02 mm` on 36 mm sensor), `C1 = [+1.78, -31.35, +10.32] m`, `reproj_rmse = 4.016 px`
  - **`cam2`**: `f = 1180.00 px` (`33.19 mm` on 36 mm sensor), `C2 = [-43.79, +43.93, +11.37] m`, `reproj_rmse = 7.288 px`
  - **Stereo Baseline**: `88.01 m` at **`127.1°` convergence angle** (`calibrated_cameras.json`).

| Camera 1 (`cam1`) — `#5 SAM 2.1 + Hybrid` Boundary | Camera 2 (`cam2`) — `127.1°` Stereo Reprojection |
|---|---|
| ![Cam1 AI Pit Boundary Overlay](../images/zone1/calib_cam1_overlay.png) | ![Cam2 AI Pit Boundary Overlay](../images/zone1/calib_cam2_overlay.png) |

---

## 4. Stages 3 & 4 — Runpod Multi-View Depth Extraction & Non-Circular Benchmark

Ran [`scripts/runpod/runpod_zone1_multiview_extract.py`](../../scripts/runpod/runpod_zone1_multiview_extract.py) on a single self-terminating Runpod `NVIDIA A40` pod (`4.19 min @ $0.59/hr ≈ $0.0412`, `151.4 MB` downloaded across `W01_depths.npz`–`W09_depths.npz`, verified `Remaining pods: []`), then evaluated all stacks + a single-camera ablation in [`scripts/civil/benchmark_zone1_dual_depth.py`](../../scripts/civil/benchmark_zone1_dual_depth.py) on the final `103 × 85` grid:

| Rank | Model | Score | Blind Stereo `RMSE_Z` | Blind `MAE_Z` | Cross-Cam `cam1 vs cam2` RMSE | Terrace `Z=0` RMSE | `W01..W06` `ρ` |
|---:|---|---:|---:|---:|---:|---:|---:|
| **1** | **`MoGe-2 ViT-L [Dual-View]`** | **`61.5`** | **`1.161 m`** | **`1.122 m`** | **`1.890 m`** | **`1.258 m`** | **`0.943`** |
| **2** | `MoGe-2 ViT-L [Single-Cam cam1]` *(Ablation)* | `56.0` | `1.667 m` | `1.643 m` | N/A (Single) | `1.428 m` | `0.943` |
| **3** | **`MapAnything [Multi-View Posed]`** | `45.2` | **`0.446 m`** | **`0.393 m`** | `2.523 m` | `2.464 m` | `0.771` |
| **4** | `Depth Pro [Dual-View]` | `0.0` | `2.588 m` | `2.175 m` | `6.943 m` | `3.811 m` | `0.029` |

**Proven Dual-Camera Gain**: Adding `cam2` reduced blind epipolar stereo checkpoint `RMSE_Z` by **`0.506 m` (`+30.4%` error reduction)** over single-camera `MoGe-2` (`1.667 m` → `1.161 m`). `MapAnything [Multi-View Posed]` (`0.446 m` blind RMSE) serves as our secondary confidence-interval cross-check model.

---

## 5. Stage 5 — AI Pit Boundary Segmentation Shootout (`SAM 2.1` + Latest Gemini Models)

Unlike Huntington (a 4-sided rectangle bounded by straight concrete shoring walls), Zone 1 is an irregular, curved/benched earthen pit with sloped ramps and an excluded central oak-tree terrace island. We benchmarked **6 live AI boundary methods** against the legacy manual 13-point polygon on a **zero-leakage held-out ground-truth outline** (`W06 cam1`, never shown to any AI model):

### Gemini API Native Segmentation Audit
- **Native Base64 Pixel Segmentation (`box_2d` + PNG `mask`)** was **not carried forward into Gemini 3.x** (`gemini-3.1`–`gemini-3.8-flash`). Live probing confirmed both `gemini-2.5-flash` and `gemini-2.5-pro` return **`404 NOT_FOUND`** (*"no longer available to new users"*) on this API key.
- **Live 2026 Spatial Models**: **`gemini-robotics-er-2-preview`** and **`gemini-3.8-flash`** are live and support normalized `[y, x]` spatial pointing, bounding boxes, and rim polygon tracing — evaluated both standalone (`$0` GPU) and as semantic prompters feeding **`facebook/sam2.1-hiera-large`** on a single self-terminating Runpod `NVIDIA A40` batch (`scripts/runpod/runpod_zone1_sam2_extract.py`, `2.20 min ≈ $0.0216`, `Remaining pods: []`).

### Zero-Leakage Held-Out Leaderboard (`W06` Ground Truth, Visibility-Aware Dual-Cam 3D Fusion)

| Rank | Contender | Pipeline Type | Dual Score | Dual-Cam `IoU` | Dual-Cam `Dice` | Precision | Recall | Mean Rim Err | P95 Rim Err | `W06` Area |
|---:|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| #1 | Old Manual 13-Pt Polygon (Baseline) | Manual | 57.7 | 0.6157 | 0.7621 | 0.839 | 0.698 | 44.4 px | 95 px | `658 m²` |
| #2 | `SAM 2.1 + Gemini 3.8 Flash Prompts` | Flash VLM → GPU | 49.3 | 0.5266 | 0.6899 | 0.789 | 0.613 | 48.4 px | **81 px** | `583 m²` |
| #3 | `Gemini 3.8 Flash [Spatial Polygon]` | API-Only (`$0` GPU) | 49.3 | 0.5246 | 0.6882 | 0.748 | 0.637 | 48.0 px | 97 px | `790 m²` |
| #4 | `Gemini Robotics-ER 2 [Spatial Polygon]` | API-Only (`$0` GPU) | 45.6 | 0.4875 | 0.6555 | 0.725 | 0.598 | 61.2 px | 118 px | `698 m²` |
| **#5** | **`SAM 2.1 + Hybrid (ER 2 + MoGe-2) Prompts`** *(Selected)* | Hybrid VLM+3D → GPU | **42.4** | **0.4487** | **0.6195** | 0.750 | 0.528 | 56.7 px | 110 px | `430 m²` |
| #6 | `SAM 2.1 + Gemini Robotics-ER 2 Prompts` | Spatial VLM → GPU | 42.1 | 0.4449 | 0.6158 | 0.748 | 0.523 | 57.3 px | 116 px | `425 m²` |
| #7 | `SAM 2.1 + MoGe-2 3D Depth Prompts` | 3D Depth → GPU | 39.7 | 0.4162 | 0.5878 | **0.867** | 0.445 | 62.5 px | 125 px | `357 m²` |

**Selected Production Boundary**: **`#5 SAM 2.1 + Hybrid (Gemini Robotics-ER 2 + MoGe-2 3D Depth)`** applied via [`scripts/civil/zone1_apply_ai_boundary.py`](../../scripts/civil/zone1_apply_ai_boundary.py) using visibility-aware dual-cam 3D fusion (`cam1` trusted under `cam2`'s oak canopy; `cam2` completing foreground edges near `cam1`'s frame border) and monotonic cumulative weekly union (`M_WXX = union(M_W02..M_WXX)`):
- **Zero concrete-terrace spill** (unlike `#2`'s early `W02` terrace bleed), clean far-left bank to `x = 0`, clean SW peninsula carve, and full East sloped ramp capture.
- **Master Site Block (`W09`)**: **`912.7 m²`** (`25` vertices, `103 × 85` grid spanning `X ∈ [-28.0, +28.0] m`, `Y ∈ [-16.0, +30.0] m`).
- Full report & visual overlays: [`blender_soilworks/civil_dual_optical/ai_boundary/AI_PIT_BOUNDARY_BENCHMARK.md`](../reports/AI_PIT_BOUNDARY_BENCHMARK.md).

![W06 AI Pit Boundary Contenders Comparison on Cam1](../images/zone1/w06_contenders_comparison_cam1.png)

![W06 Top 4 AI Contenders Reprojected on Cam2](../images/zone1/w06_top_contenders_cam2.png)

---

## 6. Stage 6 — Clean-Earthworks Evolving-Mask Heightfields, `W07`–`W09` SAM 2.1 Vehicle Removal & 9-Week Volumetric Summary

In [`scripts/civil/zone1_vehicle_prompts.py`](../../scripts/civil/zone1_vehicle_prompts.py) and [`scripts/runpod/runpod_zone1_vehicle_sam2.py`](../../scripts/runpod/runpod_zone1_vehicle_sam2.py):
- Detected **42 stationary machinery, vehicle, and site-clutter instances** across all 6 `W07`–`W09` clean plates (`cam1` & `cam2`: rotary drilling rig + full vertical mast, Grove mobile crane + boom, pickup trucks, telehandler, boom lift, skid-steer, red generator/trailer, grey site container, and steel beam rack) with `gemini-robotics-er-2-preview`, then generated pixel-accurate masks on a single self-terminating Runpod `NVIDIA GeForce RTX 4090` batch running `facebook/sam2.1-hiera-large` (`1.84 min ≈ $0.0272`, `Remaining pods: []`), plus adjacent cast-shadow detection and `9×9` depth safety dilation.

![Zone 1 W07-W09 SAM 2.1 Vehicle and Clutter Masks](../images/zone1/vehicle_masks_verify_grid.png)

In [`scripts/civil/zone1_fuse_heightfields.py`](../../scripts/civil/zone1_fuse_heightfields.py):
- Fused **`MoGe-2 ViT-L [Dual-View]`** (primary) + **`MapAnything [Multi-View Posed]`** (secondary CI cross-check), rejecting `cam2` foreground oak canopy and excluding `W07`–`W09` SAM 2.1 vehicle/clutter masks **before** depth anchoring and 3D back-projection (so the unobstructed opposite camera at `127.1°` fills mast/boom shadows with real ground depth, while double-occluded track/chassis footprints use smooth temporal delta-blending anchored to prior clean `W06`/`W_{t-1}`), removing `W01`–`W03` single-cam pitch tilt differentially against `W01`, and clamping `~pit_mask_WXX` cleanly to `Z = 0.0 m`.
- Eliminated up to **`2.31 m` phantom crane/rig mounds** in `W07`–`W09` (`W07` spurious fill cut by `76%`, from `185.5 m³` → `44.6 m³`) with exact mass conservation (`|ΔCum_Net − (WkCut − WkFill)| < 0.5 m³`):

| Code | Date | Phase | Active Pit Area | Weekly Cut ($\text{m}^3$) | Weekly Fill ($\text{m}^3$) | Cum. Net ($\text{m}^3$) | CI Band `[Low..High]` ($\text{m}^3$) | Max Pit Depth |
|---|---|---|---:|---:|---:|---:|---:|---:|
| `W01` | 2025-10-08 | Initial Site Clearance & Tree Preservation | `0 m²` | `0.0` | `0.0` | `0.0` | `[0 .. 0]` | `0.00 m` |
| `W02` | 2025-10-15 | Topsoil Stripping & Early Pit Bench Cut | `139 m²` | `30.8` | `0.7` | `30.1` | `[26 .. 35]` | `0.74 m` |
| `W03` | 2025-10-22 | Active Bulk Pit Excavation (West Bench) | `513 m²` | `260.6` | `0.1` | `290.7` | `[240 .. 342]` | `2.00 m` |
| `W04` | 2025-10-29 | Deep Pit Excavation & Stepped Bench Shaping | `517 m²` | `387.5` | `36.0` | `642.2` | `[0 .. 1,300]` | `2.31 m` |
| `W05` | 2025-11-05 | Two-Tier Stepped Pit & Floor Grading | `596 m²` | `102.7` | `18.9` | `725.9` | `[516 .. 936]` | `2.37 m` |
| `W06` | 2025-11-12 | Peak Pure Earthworks & Finished Stepped Pit | `678 m²` | `277.8` | `20.8` | `982.9` | `[734 .. 1,232]` | `2.74 m` |
| `W07` | 2025-11-19 | Foundation Drilling Rig Mobilization & Trimming | `831 m²` | `284.1` | `44.6` | `1,222.4` | `[668 .. 1,776]` | `3.14 m` |
| `W08` | 2025-11-26 | Active Shaft Boring & Localized Pit Work | `845 m²` | `71.5` | `60.0` | `1,233.9` | `[804 .. 1,664]` | `2.99 m` |
| `W09` | 2025-12-03 | Drilling Rig & Mobile Crane Operations | `913 m²` | `88.0` | `152.0` | `1,169.8` | `[957 .. 1,383]` | `2.68 m` |

![Zone 1 W07-W09 Vehicle Removal Before vs After DEM Diff](../images/zone1/zone1_w07_w09_vehicle_removal_diff.png)

> **Accuracy & No-LiDAR Disclosure**: All figures carry `"calibration_mode": "dual_cam_hfloor_decomp_multicue_no_lidar"`. No ground-truth site LiDAR or civil CAD survey exists for Zone 1; volumes are dual-camera optical DEM estimates grounded to `88.01 m` stereo geometry (`±2.2%` scale IQR) and reported with `[Low..High]` confidence bands against `MapAnything [Multi-View Posed]`.

### 9-Week Clean-Earthworks DEM Audit (`cam1` | `cam2` | Top-Down DEM | Weekly Cut/Fill)

![Zone 1 9-Week Dual-Camera Clean-Earthworks DEM Audit](../images/zone1/zone1_9week_depth_audit.png)

### `MoGe-2` Vertical Excavation Depth (`Z`: `0.0 m` → `-2.4 m`) Overlaid on Real Frames

![Zone 1 9-Week MoGe-2 Vertical Excavation Depth Overlay](../images/zone1/zone1_moge2_image_overlay_9weeks.jpg)

---

## 7. Plan 2 (Live Blender MCP) & Plan 3 (Cloud / Frontend) Status

- **Plan 2 — Live Blender MCP 3D CAD & `.glb` Export (COMPLETE — `9/9 PASS`)** (`scripts/civil/zone1_ortho_textures.py`, `scripts/civil/zone1_blender_mcp_lib.py`, `scripts/civil/zone1_verify_and_grid.py`):
  - Built **100% live via Blender MCP** (`execute_blender_code`, `get_scene_info`, `look` on Blender 5.0 EEVEE — zero headless CLI) directly onto the **`#5 SAM 2.1 + Hybrid` `103 × 85` Master Site Block (`912.7 m²`) + evolving weekly gold pit rim (`0 → 913 m²`)**.
  - Verified **`9/9 PASS`**: **`0` non-manifold edges**, **`0.013%–0.019%` terrain volume deviation**, **`≤ 0.01 m³` mass-conservation error**, vehicle-free 4-tone soil strata + packed dual-cam orthomosaic textures (`W07`–`W09` cross-camera mask-aware projection + LAB exposure-matched `W06` backfill), 24 dual-camera/isometric PNGs, 9 cutaway web JPEGs (`week01.jpg`–`week09.jpg`), and 9 `glTF v2` binaries (`week1.glb`–`week9.glb`, `888 KB`–`1,676 KB`, `ModelViewer.jsx`-compatible naming).

| `W06` Isometric Cutaway (`678 m²` Active, `982.9 m³`) | `W09` Isometric Cutaway (`913 m²` Active, `1,169.8 m³`, Vehicle-Free) |
|---|---|
| ![Zone 1 W06 Live Blender MCP Isometric Cutaway](../images/zone1/W06_isometric_cutaway.png) | ![Zone 1 W09 Live Blender MCP Isometric Cutaway](../images/zone1/W09_isometric_cutaway.png) |

![Zone 1 9-Week Live Blender MCP Verification Grid](../images/zone1/zone1_9week_verification_grid.png)
- **Plan 3 — Cloud Production Pipeline & Frontend Updates (COMPLETE & VERIFIED)**:
  - **One-Time GCS Seeder (`scripts/seed/seed_zone1_cloud_assets.py`)**: Uploaded all `55` Zone 1 assets (`models/civil/week1..9.glb` + `volumetrics/civil/*`) to `gs://spatial-design-studio-media/` and staged cutaway JPEGs in `frontend/public/model-renders/civil/`.
  - **Multi-Zone Pure-NumPy Service & ADK Flows 1 & 3 (`backend/services/volumetric_service.py`, `backend/agents/adk_soilworks.py`, `backend/agents/adk_assistant.py`, `backend/telegram_bot/qa.py`)**: Ran `scripts/eval/run_adk_soilworks_pipeline.py --zone civil` from a cleared `SCRATCH_DIR` (zero local fallback), publishing `9` 3-panel 2D DEM Cut/Fill Heatmaps (`frames/civil/milestone_01..09_dem_diff.png`) to GCS and `10` rows (`volumetrics_run:civil` + `volumetrics_milestone:civil:01..09`) to Supabase. Verified live `GET /api/volumetrics?zone=civil`, Flow 3 `VolumetricAssistant` chat + heatmap attachment, and zero regression on `huntington` (`11` milestones, `8,011.0 m³`).
  - **Frontend (`siteModels.js`, `ModelViewer.jsx`, `CivilVolumetricsPanel.jsx`, `UnifiedMilestoneVerification.jsx`)**: Enabled interactive 3D `week1.glb`–`week9.glb` viewing (`Terrain / Active AI Rim / Weekly Cut / Weekly Fill` toggles) and the 4-card Dual-Cam Optical DEM Volumetrics strip + 2D DEM Cut/Fill Heatmap lightbox (`npm run build` passed in `30.01s`). The cumulative weekly-layer stack and the section cut now live on the Overview tab (`ZoneOverviewCards.jsx` → `ModelViewer` with `stackOnly`): every week's excavation stacked into one block, with explode and the E–W / N–S / Depth section plane; the Insights week model keeps the per-week Site / Cut / Fill views only.
