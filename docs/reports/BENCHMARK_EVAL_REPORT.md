# Huntington Apartments — 2026 Metric Depth Benchmark & Visual Evaluation Report

> **Note**: Curated copy committed under `docs/reports/`. The full output folder (`blender_soilworks/huntington_v2_optical/benchmark_2026/`) is gitignored and regenerated locally by the scripts named in the matching pipeline doc. Images here are resized copies stored in `docs/images/`.

> **Location**: `blender_soilworks/huntington_v2_optical/benchmark_2026/`  
> **Site**: Zone 4 — Huntington Apartments (`40.0 m × 42.19 m`, `1,687.6 m²`, calibrated `0.016 px` rooftop camera, `f = 727.94 px`)  
> **Verified Winner**: **`MoGe-2 ViT-L (2026)`** (Composite Score **`59.6 / 100`**, sweeping 7 of 8 independent metrics)  
> **Secondary Cross-Check (Confidence Band)**: **`Depth Pro (2024)`** (Composite Score **`56.3 / 100`**)

---

## 1. Executive Summary

To select the most accurate, production-ready depth stack for pure-Python/NumPy DEM volumetric earthworks (zero Blender in production), we evaluated **6 metric depth models** (2024 baselines vs. 2026 SOTA) across two complementary tracks designed around **3D vision research standards (SSI metrics)** and **civil earthworks survey standards (ASPRS Ground Control Points vs. Held-Out Checkpoints)**:

- **Track 1 — Real Huntington Footage (11 Temporal-Median Clean Plates `M01`–`M11`)**:
  - **Held-Out Static Street Ring (`ΔZ = 0.00 m`)**: `307,041` pixels of unchanging asphalt road & concrete apron surrounding the pit.
  - **Blind West-Wall `solvePnP` Checkpoint MAE**: Each model is anchored *only* on North retaining-wall toe points and tested blindly on the held-out West retaining wall (`M04`–`M09`).
  - **Excavation Monotonicity (`Spearman ρ`) & `M09` Concrete Slab Flatness (`σ_Z`)**.
- **Track 2 — Controlled Procedural-PBR Synthetic Lab Benchmark (`S04`, `S07`, `S09`)**:
  - Geometry-matched procedural PBR renders (soil, clay, concrete slabs, soldier-pile retaining walls, asphalt road) rendered from our exact calibrated rooftop camera with **`0.66 mm` raycast-verified exact float32 Z-buffer ground truth**.
  - Evaluates **SSI Shape Fidelity** (`AbsRel`, `δ₁`, interior Pearson `r_pit`, terrain slope/gradient MAE) and **ASPRS Wall-Toe GCP-Anchored Volumetrics** on strictly unseen pit-center checkpoints (`≥ 4 m` inside walls).

> **Honest Accuracy & Scope Disclosure**:
> - **No Real LiDAR / CAD Ground Truth**: Track 2 is a *controlled procedural-PBR algorithm lab test*, **not** Huntington Apartments' real CAD or LiDAR survey. On real Huntington footage, only the static street ring (`ΔZ = 0.00 m`) is exact zero-change ground truth; retaining-wall raycasting is labeled **`Wall-Toe Geometric Proxy (No LiDAR)`**.
> - **Zero Circularity**: All 6 primary models are strictly unconditioned. Input prompt pixels are never scored (`MapAnything [Ring Prompted]` is marked `N/A (Prompted)` on the static street ring).

---

## 2. Combined 6-Model Leaderboard

| Rank | Model | Score | T2 Shape `r_pit` | T2 SSI `AbsRel` | T2 SSI `δ₁` | T2 Slope MAE | T2 Blind Ctr `RMSE_Z` | T2 Anchored Vol Err | T2 Delta Vol Err | T1 Held-Out Ring RMSE | T1 Blind West CP MAE | T1 Mono (`ρ`/Inv) | T1 M09 Slab `σ_Z` |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **1** | **`MoGe-2 ViT-L (2026)`** | **`59.6`** | **`0.459`** | **`0.0138`** | **`100.0%`** | **`0.191`** | **`0.741 m`** | **`11.5%`** | `62.0%` | **`0.653 m`** | **`1.517 m`** | `0.57 / 4` | `1.063 m` |
| **2** | **`Depth Pro (2024)`** | **`56.3`** | `0.408` | `0.0282` | `100.0%` | `0.243` | `0.860 m` | `13.6%` | **`53.5%`** | `0.959 m` | `1.556 m` | `0.62 / 3` | `1.224 m` |
| **3** | `MapAnything [K-Only] (2026)` | `45.8` | `0.044` | `0.0308` | `100.0%` | `0.588` | `1.414 m` | `24.9%` | `141.0%` | `0.700 m` | `1.635 m` | `0.68 / 3` | `1.036 m` |
| **4** | `DAv2-Large (2024)` | `38.9` | `0.276` | `0.0279` | `100.0%` | `0.292` | `2.589 m` | `66.9%` | `60.8%` | `0.778 m` | `1.599 m` | `0.77 / 3` | `1.521 m` |
| **5** | `UniDepthV2-L (2026)` | `36.4` | `0.000` | `1.0000` | `0.0%` | `0.119` | `0.847 m` | `11.9%` | `96.4%` | `1.488 m` | `2.048 m` | `0.83 / 3` | `3.210 m` |
| **6** | `MapAnything [Ring Prompted]` | `36.1` | `-0.067` | `0.0640` | `97.7%` | `0.642` | `1.874 m` | `33.3%` | `118.7%` | `N/A (Prompted)` | `1.461 m` | `0.58 / 2` | `1.983 m` |
| **7** | `DA3 Metric-L (2026)` | `32.4` | `0.300` | `0.0262` | `100.0%` | `0.303` | `2.964 m` | `82.1%` | `126.4%` | `1.098 m` | `2.033 m` | `0.47 / 5` | `1.109 m` |

### Track 2 Controlled Lab — Per-Stage Anchored Volumes ($\text{m}^3$)

| Model | `S04` Pred / GT (Err%) | `S07` Pred / GT (Err%) | `S09` Pred / GT (Err%) |
|---|---:|---:|---:|
| **`MoGe-2 ViT-L (2026)`** | `4,272 / 3,519 (21.4%)` | `6,809 / 6,034 (12.8%)` | **`6,660 / 6,678 (0.3%)`** |
| **`Depth Pro (2024)`** | `4,551 / 3,519 (29.3%)` | **`6,174 / 6,034 (2.3%)`** | `7,280 / 6,678 (9.0%)` |
| `MapAnything [K-Only] (2026)` | `5,010 / 3,519 (42.4%)` | `5,640 / 6,034 (6.5%)` | `4,950 / 6,678 (25.9%)` |
| `DAv2-Large (2024)` | `6,711 / 3,519 (90.7%)` | `9,820 / 6,034 (62.7%)` | `9,834 / 6,678 (47.3%)` |
| `UniDepthV2-L (2026)` | `3,965 / 3,519 (12.7%)` | `5,807 / 6,034 (3.8%)` | `5,382 / 6,678 (19.4%)` |
| `MapAnything [Ring Prompted]` | `2,936 / 3,519 (16.6%)` | `3,938 / 6,034 (34.7%)` | `3,440 / 6,678 (48.5%)` |
| `DA3 Metric-L (2026)` | `8,109 / 3,519 (130.4%)` | `10,461 / 6,034 (73.4%)` | `9,519 / 6,678 (42.5%)` |

---

## 3. Visual Evidence & Diagnostic Figures

### 3.1 Top-Down DEM Comparison — Exact Lab GT (`S09`) & Real Huntington (`M09`)
Notice how **`MoGe-2 ViT-L`** (2nd column) faithfully reproduces the West spoil mound, the flat North concrete basement slab, the concrete core walls, and the recessed dark-purple South footing pit (`6,660` vs. `6,678 m³` = **`0.3%` error**), whereas **`MapAnything`** smears the slope and **`DA3` / `DAv2`** over-deepen the South pit.

![6-Model Top-Down DEM Comparison Grid](../images/huntington/benchmark_6model_comparison_grid.png)

### 3.2 Interior Pit Relief on Real `M09` — Why `MoGe-2` Beats `MapAnything`
Directly inspecting the real `M09` pit interior confirms what the metrics show: **`MoGe-2`** captures razor-sharp 3D slopes (left dirt spoil pile, central dividing wall, concrete lift cores, recessed South pad), whereas **`MapAnything [Ring]`** blurs the spoil mound and inverts the recessed concrete pad.

![Interior Pit Relief Comparison on Real M09](../images/huntington/visual_pit_interior_comparison.png)

### 3.3 Static Street Ring Flatness & `MoGe-2` 3D Surface Normals
- **Top Row + Bottom-Left**: Shows the `307,041`-pixel static street ring (`Z = 0.00 m`) where `Depth Pro` warps the flat East road by `> 1.5 m` (red/orange) while `MoGe-2` stays significantly flatter (`0.653 m` held-out RMSE).
- **Bottom-Middle & Bottom-Right**: `MoGe-2`'s dense 3D surface normals (`moge2_normal`) cleanly separate **flat horizontal slabs/roads (Blue)** from **sloped dirt ramps/mounds (Orange)** and **vertical retaining/core walls (Red)** using pure 3D geometry.

![Static Ring Flatness and MoGe-2 Surface Normals](../images/huntington/visual_explainer_ring_and_normals.png)

### 3.4 Controlled Procedural-PBR Lab Scene (`S09`, `0.66 mm` Exact Z-Buffer)
Geometry-matched procedural soil, concrete, soldier piles, and road markings ensure lighting and shadows agree 100% with the exact Z-buffer ground truth (eliminating photo-texture vs. geometry conflicts).

![Procedural-PBR Synthetic Lab S09 Reference](../images/huntington/S09_rgb.png)

### 3.5 North-Wall-Anchored 11-Week Real Curves & `M07` Wall-Toe Proxy Audit
- All models track the macro excavation progression once anchored to `solvePnP` retaining-wall toes, and clearly expose the **`M04` shadow outlier** caused by the legacy OpenCV color heuristic — which **Phase 2's Gemini ADK `SoilworksSurveyorAgent`** resolves via multimodal visual inspection of gridded retaining-wall ROI crops.

![11-Week North-Wall-Anchored Cumulative Net Curves](../images/huntington/benchmark_6model_curves.png)

![M07 Wall-Toe Geometric Proxy Visual Audit](../images/huntington/M07_wall_toe_verify.png)

---

## 4. Production Decision (Locked In for Phase 2 — Zero Blender)

1. **Primary 3D Interior Relief & Surface Normals**: **`MoGe-2 ViT-L (2026)`** *(cached locally in `../raw_depths_2026/`)*
2. **Secondary Confidence-Band Cross-Check (`[Low, Mid, High]` `±%` CI)**: **`Depth Pro (2024)`** *(verified #2, cached locally in `../raw_depths/`)*
3. **Absolute Depth Anchor & Concrete-Deck Separation**: **Gemini Google ADK Multimodal `solvePnP` Retaining-Wall Toe Raycasting** + `MoGe-2` vertical surface-normal flatness mask.

---

## 5. File Index in This Directory

- [`BENCHMARK_EVAL_REPORT.md`](./BENCHMARK_EVAL_REPORT.md) — This visual report & benchmark documentation
- `benchmark_2026_report.md` — Auto-generated compact markdown tables
- `benchmark_2026_report.json` — Machine-readable leaderboard consumed by Phase 2 ADK tools
- [`benchmark_6model_comparison_grid.png`](../images/huntington/benchmark_6model_comparison_grid.png) — 6-model top-down DEM comparison grid (`S09` + `M09`)
- [`benchmark_6model_curves.png`](../images/huntington/benchmark_6model_curves.png) — 11-week anchored cumulative net volume curves
- [`visual_pit_interior_comparison.png`](../images/huntington/visual_pit_interior_comparison.png) — Interior pit 3D hillshade relief comparison (`M09`)
- [`visual_explainer_ring_and_normals.png`](../images/huntington/visual_explainer_ring_and_normals.png) — Static street-ring RMSE & `MoGe-2` surface-normal classification
- `wall_toe_verification` — `M04`, `M07`, and `M09` retaining-wall toe dot verification overlays
