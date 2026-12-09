# Zone 1 (`civil`) AI Pit Boundary Segmentation Shootout Report

> **Note**: Curated copy committed under `docs/reports/`. The full output folder (`blender_soilworks/civil_dual_optical/ai_boundary/`) is gitignored and regenerated locally by the scripts named in the matching pipeline doc. Images here are resized copies stored in `docs/images/`.

> **Evaluation Protocol**: **Zero-leakage held-out benchmark** scored against the user's hand-drawn red ground-truth boundary on `W06 cam1` (`red_gt_mask_w06_cam1.npy`, projected `Z = 0` reference area ≈ **`1327.9 m²`**). None of the AI models ever saw the red drawing or the old manual polygon.
> **Target Physical Edge**: Full top-of-slope excavation rim (including outer sloped dirt embankments and access ramps, excluding the central preserved oak-tree concrete terrace island, unexcavated outer aprons, roads, and buildings).
> **Dual-Cam Fusion**: Visibility-aware 3D `Z = 0` plane fusion across `cam1` + `cam2` (`127.1°` stereo baseline), trusting `cam1` under `cam2`'s oak canopy and letting `cam2` complete foreground edges where `cam1` clips the `1280×720` border.
> **Runpod GPU Cost**: Single self-terminating `NVIDIA A40` pod (`2.20 min @ $0.59/hr ≈ $0.0216`, `Remaining pods: []`).

---

## 1. Gemini Latest Models & Native Segmentation Finding

Before running the shootout, we audited both Google's official Gemini API documentation and live endpoint availability on this project's `GEMINI_API_KEY`:
- **Native Base64 Pixel Segmentation (`box_2d` + PNG `mask`)**: **Not carried forward into Gemini 3.x** (`gemini-3.1` through `gemini-3.8-flash`). Google officially documented native pixel segmentation only on `gemini-2.5-flash` (`thinking_budget=0`), and live probing confirmed **both `gemini-2.5-flash` and `gemini-2.5-pro` now return `404 NOT_FOUND`** (*"no longer available to new users"*) on this API key.
- **Live 2026 Spatial Models Available**: **`gemini-robotics-er-2-preview`** (Google DeepMind's latest embodied/spatial reasoning model) and **`gemini-3.8-flash`** (this repository's configured model) are live and support normalized `[y, x]` spatial pointing, bounding boxes, and rim polygon tracing — tested both standalone (`$0` GPU) and as semantic prompters feeding **`facebook/sam2.1-hiera-large`** on Runpod GPU.

---

## 2. Zero-Leakage Held-Out Leaderboard (`W06` Ground Truth)

| Rank | Contender | Pipeline Type | Dual Score | Dual-Cam `IoU` | Dual-Cam `Dice` | Precision | Recall | Mean Rim Err | P95 Rim Err | Raw `cam1` `IoU` | `W06` Pit Area |
|---:|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| #1 | Old Manual 13-Pt Polygon (Baseline) | Manual | 57.7 | 0.6157 | 0.7621 | 0.839 | 0.698 | 44.4 px | 95 px | 0.6157 | `658 m²` |
| **#2** | **SAM 2.1 + Gemini 3.8 Flash Prompts** | Flash VLM -> GPU | **49.3** | **0.5266** | 0.6899 | 0.789 | 0.613 | 48.4 px | 81 px | 0.4956 | `583 m²` |
| #3 | Gemini 3.8 Flash [Spatial Polygon] | API-Only ($0 GPU) | 49.3 | 0.5246 | 0.6882 | 0.748 | 0.637 | 48.0 px | 97 px | 0.5181 | `790 m²` |
| #4 | Gemini Robotics-ER 2 [Spatial Polygon] | API-Only ($0 GPU) | 45.6 | 0.4875 | 0.6555 | 0.725 | 0.598 | 61.2 px | 118 px | 0.4842 | `698 m²` |
| #5 | SAM 2.1 + Hybrid (ER 2 + MoGe-2) Prompts | Hybrid VLM+3D -> GPU | 42.4 | 0.4487 | 0.6195 | 0.750 | 0.528 | 56.7 px | 110 px | 0.4371 | `430 m²` |
| #6 | SAM 2.1 + Gemini Robotics-ER 2 Prompts | Spatial VLM -> GPU | 42.1 | 0.4449 | 0.6158 | 0.748 | 0.523 | 57.3 px | 116 px | 0.4396 | `425 m²` |
| #7 | SAM 2.1 + MoGe-2 3D Depth Prompts | 3D Depth -> GPU | 39.7 | 0.4162 | 0.5878 | 0.867 | 0.445 | 62.5 px | 125 px | 0.4149 | `357 m²` |

### Key Scientific Findings (Why Zero-Shot AI Differs from the Red Top-of-Slope Rim)
1. **Top AI Contender**: **`SAM 2.1 + Gemini 3.8 Flash Prompts`** (`Dual Score = 49.3`, `IoU = 0.5266`, `Precision = 0.789`, **`P95 Rim Err = 81 px`** — beating the old manual polygon's `P95 = 95 px` worst-case error!). Notice also that dual-cam fusion improved `SAM 2.1 + Gemini 3.8 Flash` `IoU` from **`0.4956` (single-cam) → `0.5266` (`+3.1 pts`)**.
2. **Closest `$0`-GPU Runner-Up**: **`Gemini 3.8 Flash [Spatial Polygon]`** (`Dual Score = 49.3`, `IoU = 0.5246`, `790 m²`), virtually tying `SAM 2.1` on IoU with zero GPU compute — though visually slightly blockier on curved edges and on `cam2`.
3. **Why Every Zero-Shot AI Had `0.45–0.64` Recall Against Your Red Outline**: Visual inspection of `w06_contenders_comparison_cam1.png` reveals a super clear domain split: **all 6 zero-shot AI methods achieved solid precision (`0.73–0.87`) by locking tightly onto the bright sandy excavated pit floor & sharp inner bench toe** — tracing all the way out to `x = 0` on the far-left and carving the SW peninsula cleanly — **but stopping short of the darker brown outer sloped dirt embankments and upper stepped terrace rim** included in your red ground-truth boundary (which look color-similar to surrounding unexcavated earth in RGB). Note also in Section 5 that `W02` (before the central bench wall was dug) spilled slightly onto the flat concrete terrace next to the oak tree, which monotonic union carried forward into `W03`–`W09`.
4. **How to Close the Remaining Gap (Two Clean Options)**:
   - **Option A — Two-Pass Multi-Region AI Prompting (`Pit Floor` + `Sloped Dirt Embankments/Ramps`)**: Keep zero manual tracing, but explicitly prompt `Gemini 3.8 Flash → SAM 2.1` for **two separate masks** (`1: excavated pit floor` + `2: sloped earthen cut walls & access ramps`) and take their union (plus/or a geotechnically grounded `~2.5–3.5 m` slope-shoulder offset from the SAM 2.1 toe).
   - **Option B — Use `SAM 2.1 + Gemini 3.8 Flash` Directly (Inner Pit Floor Only) OR Hybrid Anchor**: Lock the crisp `SAM 2.1 + Gemini 3.8 Flash` evolving AI boundary as-is for strict inner-pit volumetrics, OR trace the user's exact red outer rim as the Master Site Block while using `SAM 2.1` for weekly active-cut evolution.

---

## 3. Visual Side-by-Side Comparison (`W06 cam1` — Prediction vs. Red Ground Truth)

![W06 AI Contenders Comparison on Cam1](../images/zone1/w06_contenders_comparison_cam1.png)

---

## 4. Dual-Camera Stereo Consistency Check (`W06 cam2` — Top 4 Contenders)

![W06 Top 4 Contenders Reprojected on Cam2](../images/zone1/w06_top_contenders_cam2.png)

---

## 5. Top AI Contender Evolving Per-Week Boundary (`W01`–`W09`, Monotonic Cumulative Mask)

Using **`SAM 2.1 + Gemini 3.8 Flash Prompts`** with monotonic cumulative union (`M_WXX = union(M_W02..M_WXX)`), the grey outline shows the **Master Site Block (`1009 m²`)** while the cyan mask shows the **active excavated pit boundary** evolving week-by-week:

| Week | Monotonic Active Pit Area (`m²`) | % of Master Footprint |
|---|---:|---:|
| `W01` | `0.0 m²` *(pre-excavation bare ground)* | `0.0%` |
| `W02` | `684.6 m²` | `67.9%` |
| `W03` | `689.8 m²` | `68.4%` |
| `W04` | `699.1 m²` | `69.3%` |
| `W05` | `709.2 m²` | `70.3%` |
| `W06` | `868.8 m²` | `86.1%` |
| `W07` | `958.0 m²` | `95.0%` |
| `W08` | `960.0 m²` | `95.2%` |
| `W09` | `1008.9 m²` | `100.0%` |

![Winner 9-Week Evolving AI Pit Boundary](../images/zone1/winner_9week_evolving_boundary.png)

---

## 6. Next Step (Paused for Approval)

No Plan 1 heightfields or Plan 2 Blender models have been overwritten yet. Once you confirm which contender you want locked in (e.g., the `#1` winner above), we will update the Zone 1 pit mask with that exact evolving AI boundary (`Master Site Block` + `Datum_Curb_PitRim_WXX`) and run the ~1-minute local refresh across heightfields, textures, live Blender MCP (`W01`–`W09`), and `.glb` exports (`$0` additional Runpod cost).
