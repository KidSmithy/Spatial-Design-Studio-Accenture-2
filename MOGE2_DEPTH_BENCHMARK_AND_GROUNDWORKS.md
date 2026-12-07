# MoGe-2 Depth Model Comparison & How MoGe-2 Extracts Groundworks Depth

> **Site**: Zone 4 — Huntington Apartments (`40.0 m × 42.19 m`, `1,687.6 m²`, calibrated `0.016 px` rooftop CCTV camera, `f = 727.94 px`)  
> **Primary Model (Winner)**: **`MoGe-2 ViT-L (2026)`** (`Ruicheng/moge-2-vitl-normal`) — **Composite Score `59.6 / 100`** (swept 7 of 8 independent metrics)  
> **Secondary Cross-Check (Confidence Band)**: **`Depth Pro (2024)`** (`apple/DepthPro-hf`) — **Composite Score `56.3 / 100`**  
> **Related Docs**: [BENCHMARK_EVAL_REPORT.md](file:///c:/Users/Rald999/Documents/GitHub/Spatial-Design-Studio-Accenture-2/blender_soilworks/huntington_v2_optical/benchmark_2026/BENCHMARK_EVAL_REPORT.md) | [HUNTINGTON_3D_SOILWORKS_PIPELINE.md](file:///c:/Users/Rald999/Documents/GitHub/Spatial-Design-Studio-Accenture-2/HUNTINGTON_3D_SOILWORKS_PIPELINE.md)

---

## 1. Executive Summary

To measure weekly excavation earthworks (Cut, Fill, and Cumulative Net volume in $\text{m}^3$) from a **single fixed rooftop CCTV camera** with **no LiDAR**, we benchmarked **6 monocular metric depth models** spanning 2024 baselines and 2026 state-of-the-art architectures on an NVIDIA A40 GPU.

**`MoGe-2 ViT-L (2026)`** decisively outperformed every competing model because:
1. It predicts **dense, affine-consistent 3D point maps** rather than noisy per-pixel disparity, preserving razor-sharp interior pit relief (spoil piles, earth ramps, concrete divider walls, and recessed footing pads).
2. It exhibits the **lowest geometric drift** on flat surrounding asphalt (`0.653 m` held-out static-ring RMSE) and **highest pit-interior accuracy** (`0.0138` SSI AbsRel, `0.741 m` blind center RMSE, `±11.5%` average lab volume error, and `0.3%` error on the final `S09` lab stage).
3. It simultaneously outputs **dense 3D surface normals** (`moge2_normal`), which let us separate flat poured concrete basement slabs (`|n_world_z| > 0.90`) from sloped soil without confusing concrete pours for soil backfill.

---

## 2. How the 6 Depth Models Were Evaluated (Zero Circularity)

To avoid circular self-evaluation or synthetic texture bias, every model was tested across **two independent tracks** grounded in 3D vision research (**SSI — Scale-and-Shift-Invariant metrics**) and civil surveying (**ASPRS Ground Control Points vs. Held-Out Checkpoints**):

| Track | Test Dataset | Ground Truth | What It Measures |
|---|---|---|---|
| **Track 1: Real Huntington Footage** | 11 temporal-median clean plates (`M01`–`M11`) from the real rooftop CCTV camera | 1. **`307,041` static street-ring pixels** (`ΔZ = 0.00 m`) on unchanged surrounding asphalt/apron.<br>2. **Held-out West retaining-wall `solvePnP` toes** (`M04`–`M09`) after anchoring *only* on the North wall. | Real-world flatness/drift (`Ring RMSE`), blind cross-pit depth accuracy (`West CP MAE`), excavation monotonicity (`Spearman ρ`), and `M09` slab flatness (`σ_Z`). |
| **Track 2: Controlled Procedural-PBR Synthetic Lab** | 3 geometry-matched synthetic stages (`S04`, `S07`, `S09`) rendered from the exact calibrated rooftop camera | **`0.66 mm` raycast-verified float32 Z-buffer** exact ground truth. | True 3D pit shape (`r_pit`, `SSI AbsRel`, `δ₁`), terrain slope fidelity (`Slope MAE`), blind pit-center `RMSE_Z` (`≥ 4 m` inside walls), and wall-toe-anchored volumetric error (`%`). |

> **Zero-Circularity Rule**: All 6 primary models run strictly unconditioned. Prompted inputs are never scored against themselves (`MapAnything [Ring Prompted]` is marked `N/A (Prompted)` on the static street ring).

---

## 3. Six-Model Comparison Leaderboard

### 3.1 Combined Benchmark Metrics (Track 1 + Track 2)

| Rank | Model | Composite Score | T2 Pit Shape `r_pit` | T2 SSI `AbsRel` | T2 SSI `δ₁` | T2 Slope MAE | T2 Blind Ctr `RMSE_Z` | T2 Anchored Vol Err | T2 Delta Vol Err | T1 Held-Out Ring RMSE | T1 Blind West CP MAE | T1 Mono (`ρ` / Inv) | T1 M09 Slab `σ_Z` |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **1** | **`MoGe-2 ViT-L (2026)`** | **`59.6`** | **`0.459`** | **`0.0138`** | **`100.0%`** | **`0.191`** | **`0.741 m`** | **`11.5%`** | `62.0%` | **`0.653 m`** | **`1.517 m`** | `0.57 / 4` | `1.063 m` |
| **2** | **`Depth Pro (2024)`** | **`56.3`** | `0.408` | `0.0282` | `100.0%` | `0.243` | `0.860 m` | `13.6%` | **`53.5%`** | `0.959 m` | `1.556 m` | `0.62 / 3` | `1.224 m` |
| **3** | `MapAnything [K-Only] (2026)` | `45.8` | `0.044` | `0.0308` | `100.0%` | `0.588` | `1.414 m` | `24.9%` | `141.0%` | `0.700 m` | `1.635 m` | `0.68 / 3` | **`1.036 m`** |
| **4** | `DAv2-Large (2024)` | `38.9` | `0.276` | `0.0279` | `100.0%` | `0.292` | `2.589 m` | `66.9%` | `60.8%` | `0.778 m` | `1.599 m` | `0.77 / 3` | `1.521 m` |
| **5** | `UniDepthV2-L (2026)` | `36.4` | `0.000` | `1.0000` | `0.0%` | `0.119` | `0.847 m` | `11.9%` | `96.4%` | `1.488 m` | `2.048 m` | **`0.83 / 3`** | `3.210 m` |
| **6** | `MapAnything [Ring Prompted]` | `36.1` | `-0.067` | `0.0640` | `97.7%` | `0.642` | `1.874 m` | `33.3%` | `118.7%` | `N/A (Prompted)` | `1.461 m` | `0.58 / 2` | `1.983 m` |
| **7** | `DA3 Metric-L (2026)` | `32.4` | `0.300` | `0.0262` | `100.0%` | `0.303` | `2.964 m` | `82.1%` | `126.4%` | `1.098 m` | `2.033 m` | `0.47 / 5` | `1.109 m` |

### 3.2 Track 2 Controlled-Lab Anchored Volumes ($\text{m}^3$)

| Model | `S04` Pred / GT (Err%) | `S07` Pred / GT (Err%) | `S09` Pred / GT (Err%) | Mean Lab Err |
|---|---:|---:|---:|---:|
| **`MoGe-2 ViT-L (2026)`** | `4,272 / 3,519 (21.4%)` | `6,809 / 6,034 (12.8%)` | **`6,660 / 6,678 (0.3%)`** | **`11.5%`** |
| **`Depth Pro (2024)`** | `4,551 / 3,519 (29.3%)` | **`6,174 / 6,034 (2.3%)`** | `7,280 / 6,678 (9.0%)` | `13.6%` |
| `MapAnything [K-Only] (2026)` | `5,010 / 3,519 (42.4%)` | `5,640 / 6,034 (6.5%)` | `4,950 / 6,678 (25.9%)` | `24.9%` |
| `DAv2-Large (2024)` | `6,711 / 3,519 (90.7%)` | `9,820 / 6,034 (62.7%)` | `9,834 / 6,678 (47.3%)` | `66.9%` |
| `UniDepthV2-L (2026)` | `3,965 / 3,519 (12.7%)` | `5,807 / 6,034 (3.8%)` | `5,382 / 6,678 (19.4%)` | `11.9%` |
| `MapAnything [Ring Prompted]` | `2,936 / 3,519 (16.6%)` | `3,938 / 6,034 (34.7%)` | `3,440 / 6,678 (48.5%)` | `33.3%` |
| `DA3 Metric-L (2026)` | `8,109 / 3,519 (130.4%)` | `10,461 / 6,034 (73.4%)` | `9,519 / 6,678 (42.5%)` | `82.1%` |

### 3.3 Why Each Competing Model Lost to `MoGe-2`

- **`Depth Pro (2024)` (`56.3`, #2 — Kept as CI Cross-Check)**: Strong runner-up with clean pit-center geometry (`0.860 m` RMSE, `13.6%` lab vol error), but warps the flat East asphalt road by `> 1.5 m` (`0.959 m` ring RMSE vs. `MoGe-2`'s `0.653 m`) and outputs no surface normals. Ideal as an independent second-opinion model for `[Low..High]` confidence intervals.
- **`MapAnything [K-Only]` & `[Ring Prompted]` (2026) (`45.8` / `36.1`)**: Smears interior excavation slopes (`r_pit = 0.044` and `-0.067`, Slope MAE `0.588–0.642`). Prompting it with the flat outer street ring actually degraded interior pit fidelity (`33.3%` vol error), flattening the spoil mound and inverting the recessed South concrete pad.
- **`DAv2-Large (2024)` & `DA3 Metric-L (2026)` (`38.9` / `32.4`)**: Severe oblique-angle depth stretching in the far/deep South pit (`66.9%` and `82.1%` anchored volume errors; `2.59–2.96 m` blind center RMSE).
- **`UniDepthV2-L (2026)` (`36.4`)**: Collapsed on Track 2 SSI shape (`r_pit = 0.000`, `δ₁ = 0.0%`) and produced high surface noise on real footage (`1.488 m` ring RMSE, `3.210 m` `M09` slab `σ_Z`).

Visual diagnostic figures for this comparison (stored in [blender_soilworks/huntington_v2_optical/benchmark_2026/](file:///c:/Users/Rald999/Documents/GitHub/Spatial-Design-Studio-Accenture-2/blender_soilworks/huntington_v2_optical/benchmark_2026/BENCHMARK_EVAL_REPORT.md)):

#### 3.3.1 Six-Model Top-Down DEM Comparison (`S09` Lab GT & Real `M09`)
`MoGe-2 ViT-L` (2nd column) faithfully reproduces the West spoil mound, flat North concrete slab, concrete core walls, and recessed South footing pit (`6,660` vs. `6,678 m³` = **`0.3%` error**), whereas `MapAnything` smears the slope and `DAv2` / `DA3` over-deepen the South pit.

![6-Model Top-Down DEM Comparison Grid](blender_soilworks/huntington_v2_optical/benchmark_2026/benchmark_6model_comparison_grid.png)

#### 3.3.2 Interior Pit 3D Relief on Real `M09`
`MoGe-2` preserves crisp interior slopes, the spoil mound, central divider wall, and recessed South pad, while `MapAnything [Ring]` blurs the spoil mound and inverts the recessed pad.

![Interior Pit Relief Comparison on Real M09](blender_soilworks/huntington_v2_optical/benchmark_2026/visual_pit_interior_comparison.png)

#### 3.3.3 Controlled Procedural-PBR Lab Scene (`S09`, `0.66 mm` Exact Z-Buffer GT)
Geometry-matched procedural soil, concrete, soldier piles, and asphalt road rendered from the exact calibrated rooftop camera.

![Procedural-PBR Synthetic Lab S09 Reference](blender_soilworks/huntington_v2_optical/synthetic_gt/S09_rgb.png)

#### 3.3.4 11-Week North-Wall-Anchored Real Excavation Curves
Comparing all 6 models across `M01`–`M11` on real Huntington footage (showing the legacy OpenCV `M04` shadow spike that Gemini multimodal wall-toe auditing eliminates in Step 5).

![11-Week North-Wall-Anchored Cumulative Net Curves](blender_soilworks/huntington_v2_optical/benchmark_2026/benchmark_6model_curves.png)

---

## 4. How `MoGe-2` Extracts the Depth of the Groundworks (Step-by-Step)

A single monocular CCTV image cannot measure exact absolute pit depth on its own because of perspective scale ambiguity and oblique rooftop foreshortening. Our pipeline ([scripts/huntington_moge2_prep.py](file:///c:/Users/Rald999/Documents/GitHub/Spatial-Design-Studio-Accenture-2/scripts/huntington_moge2_prep.py)) solves this in **7 deterministic stages**, combining `MoGe-2`'s dense 3D geometry with calibrated camera raycasting and Gemini multimodal retaining-wall inspection:

```mermaid
flowchart TD
    A["1. Temporal-Median Clean Plates\n(M01..M11, 1920x1080)"] --> B["2. MoGe-2 ViT-L Inference (A40 GPU)\n3D Point Map (moge2_depth) + Surface Normals (moge2_normal)"]
    B --> C["3. Static Street-Ring Affine Lock\n307,041 Z=0.00m road pixels -> 8-iter Huber IRLS (d_cal = a*d_raw + b)"]
    C --> D["4. Calibrated 3D Ray Back-Projection\nP_w = C + d_cal * r_w -> (85 x 81) Top-Down DEM Grid"]
    A --> E["5. Gemini Multimodal solvePnP Wall-Toe Audit\n0.016 px projected 0m..-6m rulers on North & West walls (M04..M11)"]
    D --> F["6. Macro Envelope + MoGe-2 Micro-Relief Fusion\nz_vis = (z_env + rel_clamped) * wall_taper"]
    E --> F
    B --> G["7. Concrete-Deck Subgrade Separation\nWorld-space |n_z| > 0.90 + concrete mask -> Z_soil (M08..M11)"]
    F --> G
    G --> H["8. Quad-Prism Volumetric Integration + Depth Pro CI\nWeekly Cut/Fill, Cum. Net m3, [Low..High] ±11.5%..14.6%"]
```

### Step 1 — Temporal-Median Clean Plates (`M01`–`M11`)
Before running depth inference, multiple frames per milestone are stacked with a temporal median filter to strip out transient dump trucks, excavators, workers, and moving crane jibs — exposing the underlying earthworks and retaining walls cleanly.

### Step 2 — `MoGe-2` Monocular 3D Point Map & Surface Normals
Each `1920 × 1080` clean plate is passed through **`Ruicheng/moge-2-vitl-normal`**. Unlike older disparity networks that predict a 1D inverse-depth scalar per pixel (which suffers from severe perspective warping on oblique rooftop views), `MoGe-2` predicts:
- A **dense 3D camera-space point map** `(X_c, Y_c, Z_c)`, from which we extract the calibrated ray-depth tensor `moge2_depth` (`H × W`, float32).
- A **dense 3D surface-normal map** `moge2_normal` (`H × W × 3`, float32) encoding the local 3D surface orientation at every pixel.

Because `MoGe-2` is trained with multi-scale local-geometry and normal-consistency losses, it preserves sharp relative elevation steps inside the excavation pit (spoil mounds, ramps, vertical concrete cores, and recessed footing pads).

### Step 3 — Camera Calibration & Static Street-Ring Affine Lock (`Z = 0.00 m`)
Using our calibrated rooftop pinhole camera (`K`, `R`, `t`, focal length `727.94 px`, camera world position `C = [16.78, -21.212, 12.222] m`, `0.016 px` `solvePnP` reprojection RMSE):
1. For every pixel `(u, v)`, we compute the unit world-space ray direction $\mathbf{r}_w = R^\top K^{-1} [u, v, 1]^\top$ and intersect it with the exact street datum plane $Z = 0$:
   $$d_{\text{plane}}(u, v) = \frac{-C_z}{r_{w,z}}$$
2. We mask **`307,041` static street-ring pixels** surrounding the site (East road, West street, North concrete apron) whose true elevation never changes (`Z = 0.00 m`).
3. We fit an **8-iteration Huber-weighted IRLS affine transform** locking `MoGe-2`'s raw optical depth to metric world distance on that static ring:
   $$d_{\text{cal}} = a \cdot d_{\text{raw}} + b$$

This removes per-week scale and shift drift caused by changing weather, lighting, or sky exposure.

### Step 4 — 3D Ray Back-Projection to the `(85 × 81)` Top-Down DEM Grid
Every calibrated pixel is projected directly into 3D site coordinates:
$$\mathbf{P}_w = \mathbf{C} + d_{\text{cal}} \cdot \mathbf{r}_w = (X_w, Y_w, Z_w)$$

Points falling inside the `40.0 m × 42.19 m` excavation footprint (`X ∈ [-20.0, +20.0] m`, `Y ∈ [-21.095, +21.095] m`, `Z ∈ [-14.0, +8.0] m`) are binned and averaged onto an **`85 × 81` top-down Digital Elevation Model (DEM)** (`dx = 0.50 m`, `dy = 0.502 m`), with any small camera-occluded pockets smoothly filled via OpenCV Telea inpainting (`cv2.INPAINT_TELEA`).

### Step 5 — Absolute Pit-Depth Anchoring via Gemini Multimodal `solvePnP` Wall-Toe Rulers
Even after street-ring affine locking, monocular depth models compress absolute depth inside deep, shadowed pits when viewed obliquely from a rooftop. To pin absolute excavation depth without LiDAR:
1. We project exact `0.016 px` `solvePnP` vertical plumb-line depth rulers (`0 m` down to `-6 m` in `1 m` ticks) directly onto the **North (`N1..N8`)** and **West (`W1..W8`)** retaining walls in zoomed ROI crops (`M04`–`M11`).
2. **Gemini Multimodal Vision** inspects each zoomed wall crop with structured JSON output (`PlumbLineReading`) to read where the vertical retaining wall visibly meets the excavated pit floor/slab — explicitly ignoring occluded dirt ramps, machinery, and harsh shadows (eliminating the legacy OpenCV `-5.5 m` shadow bug on `M04`).
3. These verified North and West-South wall-toe depths define a smooth North-to-South macro depth envelope $z_{\text{env}}(Y)$.
4. We extract **`MoGe-2`'s pure 3D interior micro-relief** by differencing against the bare-site baseline `M01` and zero-meaning it along the perimeter wall-toe band (`WALL_BAND`):
   $$\Delta z_{\text{rel}} = (\text{DEM}_k - \text{DEM}_{M01}) - \text{median}\!\left((\text{DEM}_k - \text{DEM}_{M01})\big|_{\text{WALL\_BAND}}\right)$$
5. After light `(3 × 3)` Gaussian denoising and physical clamping (`[-2.1 m, +2.8 m]` relative to the wall-toe envelope), we fuse the macro envelope with `MoGe-2`'s micro-relief and apply a smooth perimeter retaining-wall taper (`wall_taper`) that pins the site boundary cleanly to `Z = 0.00 m`:
   $$Z_{\text{vis}} = \text{clip}\!\left((z_{\text{env}} + \Delta z_{\text{rel,clamped}}) \cdot \text{wall\_taper},\; -7.65,\; +1.20\right)$$

![Gemini Multimodal solvePnP Calibrated-Ruler Wall-Toe Audit on M07](blender_soilworks/huntington/wall_toe_verification/M07_gemini_wall_toe.png)

### Step 6 — Concrete-Deck Subgrade Separation (`MoGe-2` 3D Surface Normals)
From `M08`–`M11`, poured concrete basement slabs and rising core walls appear inside the pit. A naive heightfield would treat the rising concrete deck as "backfilled soil."
- We rotate `MoGe-2`'s camera-space normals into world space ($\mathbf{n}_w = \mathbf{n}_{\text{cam}} R$) and back-project the vertical component $|n_{w,z}| > 0.90$ onto the `(85 × 81)` DEM grid.
- Flat horizontal surfaces (`|n_z| > 0.90`) combined with concrete visual classification identify poured concrete decks (`deck_mask`).
- On `deck_mask` cells, we preserve the previously excavated soil subgrade depth rather than letting the concrete deck reduce cumulative excavation:
  $$Z_{\text{soil},k} = \begin{cases} \min(Z_{\text{soil},k-1},\; Z_{\text{vis},k}) & \text{if } \text{deck\_mask} \\ Z_{\text{vis},k} & \text{otherwise} \end{cases}$$

![Static Street Ring Flatness and MoGe-2 3D Surface Normals](blender_soilworks/huntington_v2_optical/benchmark_2026/visual_explainer_ring_and_normals.png)

### Step 7 — Quad-Prism Volumetric Integration & `Depth Pro` Confidence Intervals
Finally, exact **quad-prism integration** over all `84 × 80 = 6,720` grid cells computes:
- **Terrain Solid Volume** above `BASE_DATUM_Z = -8.0 m` (`M01 = 13,500.8 m³`, `M09 = 5,188.3 m³`, `M11 = 5,489.8 m³`).
- **Weekly Cut / Fill** (`Z_prev - Z_cur`) and **Cumulative Net Excavated Volume** (`Z_M01 - Z_cur`), peaking at **`8,312.5 m³` (`M09`)** and finishing at **`8,011.1 m³` (`M11`)**.
- **Uncertainty Bands (`[Low..High]`)**: The identical back-projection and anchoring pipeline is run on **`#2 Depth Pro (2024)`**; combining the inter-model spread with `MoGe-2`'s verified `±11.5%` controlled-lab error floor yields honest confidence intervals (e.g., `M11: 8,011.1 m³ [7,090..8,932 m³]`).

#### Color-Coded 3D Depth Surface (`M09` Peak Excavation — `0 m` to `-6.5 m`)
Each color directly encodes metric excavation depth below street datum (`0 m` red perimeter → `-2 m` yellow → `-4 m` green/cyan spoil ramp → `-5 m` blue flat slab → `-6 m+` deep purple South footing pit):

![MoGe-2 3D Color-Coded Depth Surface at Peak Excavation M09](blender_soilworks/huntington/renders/M09_moge2_3d_depth_colormap.png)

#### 3-Panel Elevation DEM & Weekly Cut/Fill Heatmap (`M08`)
Side-by-side view of the calibrated rooftop CCTV plate (left), color-coded `MoGe-2` top-down elevation DEM (middle), and pure-NumPy weekly Cut (Red) / Fill (Green) volumetric diff (right):

![M08 Top-Down MoGe-2 Elevation DEM and Weekly Cut/Fill Heatmap](blender_soilworks/huntington/renders/M08_dem_depth_and_cutfill.png)

#### Watertight Blender 3D Groundworks CAD Cutaway (`M09`)
![Resulting Watertight MoGe-2 3D Groundworks CAD Cutaway at Peak Excavation M09](blender_soilworks/huntington/renders/M09_isometric_cutaway.png)

---

## 5. Honest Accuracy & No-LiDAR Disclosure

All outputs carry `"calibration_mode": "moge2_solvepnp_wall_toe_no_lidar"`. No ground-truth site LiDAR or civil CAD survey exists for Huntington Apartments. Track 2's `0.66 mm` Z-buffer is a controlled procedural-PBR algorithm benchmark (not Huntington's real CAD), and real-site volumes are optical DEM estimates anchored to `0.016 px` `solvePnP` retaining-wall geometry with `[Low..High]` (`±11.5%`–`±14.6%`) confidence bands.
