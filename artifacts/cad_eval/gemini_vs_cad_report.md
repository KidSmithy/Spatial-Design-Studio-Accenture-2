# Gemini vs. Blender CAD Models — Demolition Percentage Comparison & Evaluation Report

> Generated on `2026-12-03` by `scripts/eval/eval_gemini_vs_cad.py`.
> Sources: Stored Supabase `week_records` (Gemini) vs. GCS watertight `.stl` meshes & `manifest.csv` (Cambridge v3 & Spidle).

---

## 1. Executive Scorecard

| Site & Evaluation Slice | n | MAE (pts) | RMSE (pts) | Signed Bias (`Gemini − CAD`) | Max `|Δ|` | Pearson `r` | Spearman `ρ` | STL Conservation Err |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Cambridge — All Weeks (`W01–W14`)** | `14` | **`4.51`** | `8.59` | `-4.51` | `-20.24` (W04 (2026-01-22)) | `0.9869` | `0.9987` | `0.0%` |
| **Cambridge — Active Window (`W04–W07`)** | `4` | **`15.77`** | `16.07` | **`-15.77`** | `-20.24` (W04 (2026-01-22)) | `0.9989` | `0.9487` | IoU-wt MAE: `15.86` |
| **Spidle — Strict Matched (`±1 day`)** | `5` | **`2.8`** | `4.65` | `+2.00` | `+10.00` (S05 (2025-10-21 vs W04)) | `0.9932` | `0.9747` | `0.0001%` |
| **Spidle — All 8 Stages (Linear Interp.)** | `8` | `2.95` | `3.96` | `+2.84` | `+7.71` (S02 (2025-10-11)) | `0.9969` | `1.0` | *(secondary ref)* |

**Headline Takeaways:**
- **Plateau Inflation**: On Cambridge, 10 of 14 weeks are flat `0%` or `100%`, making the overall MAE look small (`4.51 pts`). Inside the actual demolition window (`W04–W07`), Gemini systematically **underestimates** by **`-15.77 pts`** (`MAE = 15.77 pts`), even though rank ordering is strong (`r = 0.9989`).
- **STL Geometric Integrity**: Direct signed-tetrahedron volume integration across every watertight `.stl` confirms near-zero mesh drift (max conservation error: `0.0%` on Cambridge, `0.0001%` on Spidle).
- **Rubble vs. Standing Envelope Mismatch**: On Cambridge, `|Gemini − CAD|` correlates with STL rubble volume (`r = 0.6095`). The CAD model defines `100% = no standing structure` (excluding rubble heaps up to `3,640 m³`), while Gemini penalizes unremoved rubble piles.
- **Spidle Provenance Caveat**: On Spidle's 5 strict-matched dates (`±1 day`), Gemini agrees within **`2.8 pts`** (`Max |Δ| = 10.0 pts`). However, Spidle's `manifest.csv` notes its envelope `m³` was scaled from visual frame estimates rather than camera-solved photogrammetry, so Cambridge v3 (`mean silhouette IoU = 0.9186`) is the stronger geometric benchmark.

![Parity Scatter](charts/parity_scatter.png)

---

## 2. Cambridge Hall — Side-by-Side Comparison (`W01–W14`)

| Week | Date | Gemini % (Stored) | Blender CAD Envelope % | Direct STL Solid % | `Δ` (`Gemini − CAD`) | Rubble (STL m³) | Silhouette IoU | Gemini Scraped % | Divergence Driver |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **W01** | `2026-01-01` | `0.0%` | `0.00%` | `0.00%` | `+0.00` | — | `0.876` | `0%` | Exact agreement (plateau) |
| **W02** | `2026-01-08` | `0.0%` | `0.00%` | `0.00%` | `+0.00` | — | `0.900` | `0%` | Exact agreement (plateau) |
| **W03** | `2026-01-15` | `0.0%` | `0.00%` | `0.00%` | `+0.00` | — | `0.964` | `0%` | Exact agreement (plateau) |
| **W04** | `2026-01-22` | `8.0%` | `28.24%` | `28.80%` | **`-20.24`** | `584` | `0.958` | `0%` | Hidden-wing CAD assumption (~18% camera-visible vs 28.2% CAD) + early teardown |
| **W05** | `2026-01-29` | `12.0%` | `28.24%` | `28.80%` | **`-16.24`** | `317` | `0.958` | `0%` | Hidden-wing CAD assumption (~18% camera-visible vs 28.2% CAD) + early teardown |
| **W06** | `2026-02-05` | `68.0%` | `83.03%` | `84.27%` | **`-15.03`** | `3,640` | `0.882` | `12%` | Heavy rubble on site (3,640 m³ STL) penalized by Gemini; CAD excludes rubble |
| **W07** | `2026-02-12` | `88.0%` | `99.58%` | `99.39%` | **`-11.58`** | `2,431` | `0.892` | `40%` | Heavy rubble on site (2,431 m³ STL) penalized by Gemini; CAD excludes rubble |
| **W08** | `2026-02-19` | `100.0%` | `100.00%` | `100.00%` | `+0.00` | `343` | — | `60%` | Exact agreement (plateau) |
| **W09** | `2026-02-26` | `100.0%` | `100.00%` | `100.00%` | `+0.00` | `137` | — | `80%` | Exact agreement (plateau) |
| **W10** | `2026-03-05` | `100.0%` | `100.00%` | `100.00%` | `+0.00` | — | — | `95%` | Exact agreement (plateau) |
| **W11** | `2026-03-12` | `100.0%` | `100.00%` | `100.00%` | `+0.00` | — | — | `100%` | Exact agreement (plateau) |
| **W12** | `2026-03-19` | `100.0%` | `100.00%` | `100.00%` | `+0.00` | — | — | `95%` | Exact agreement (plateau) |
| **W13** | `2026-03-26` | `100.0%` | `100.00%` | `100.00%` | `+0.00` | — | — | `100%` | Exact agreement (plateau) |
| **W14** | `2026-03-31` | `100.0%` | `100.00%` | `100.00%` | `+0.00` | — | — | `95%` | Exact agreement (plateau) |

![Cambridge Comparison](charts/cambridge_comparison.png)

### 2b. Cambridge Visual Side-by-Side: Camera Frame vs. Blender CAD Render (`W01–W14`)

| Week & Metrics | Camera Keyframe (Gemini Input) | Blender 3D CAD Render |
| :--- | :---: | :---: |
| **W01** (`2026-01-01`)<br>Gemini: `0.0%`<br>CAD: `0.00%`<br>Δ: `+0.00` | ![W01 frame](frames/cambridge/W01_2026-01-01.jpg) | ![W01 CAD](renders/cambridge/W01_cad.jpg) |
| **W02** (`2026-01-08`)<br>Gemini: `0.0%`<br>CAD: `0.00%`<br>Δ: `+0.00` | ![W02 frame](frames/cambridge/W02_2026-01-08.jpg) | ![W02 CAD](renders/cambridge/W02_cad.jpg) |
| **W03** (`2026-01-15`)<br>Gemini: `0.0%`<br>CAD: `0.00%`<br>Δ: `+0.00` | ![W03 frame](frames/cambridge/W03_2026-01-15.jpg) | ![W03 CAD](renders/cambridge/W03_cad.jpg) |
| **W04** (`2026-01-22`)<br>Gemini: `8.0%`<br>CAD: `28.24%`<br>Δ: `-20.24` | ![W04 frame](frames/cambridge/W04_2026-01-22.jpg) | ![W04 CAD](renders/cambridge/W04_cad.jpg) |
| **W05** (`2026-01-29`)<br>Gemini: `12.0%`<br>CAD: `28.24%`<br>Δ: `-16.24` | ![W05 frame](frames/cambridge/W05_2026-01-29.jpg) | ![W05 CAD](renders/cambridge/W05_cad.jpg) |
| **W06** (`2026-02-05`)<br>Gemini: `68.0%`<br>CAD: `83.03%`<br>Δ: `-15.03` | ![W06 frame](frames/cambridge/W06_2026-02-05.jpg) | ![W06 CAD](renders/cambridge/W06_cad.jpg) |
| **W07** (`2026-02-12`)<br>Gemini: `88.0%`<br>CAD: `99.58%`<br>Δ: `-11.58` | ![W07 frame](frames/cambridge/W07_2026-02-12.jpg) | ![W07 CAD](renders/cambridge/W07_cad.jpg) |
| **W08** (`2026-02-19`)<br>Gemini: `100.0%`<br>CAD: `100.00%`<br>Δ: `+0.00` | ![W08 frame](frames/cambridge/W08_2026-02-19.jpg) | ![W08 CAD](renders/cambridge/W08_cad.jpg) |
| **W09** (`2026-02-26`)<br>Gemini: `100.0%`<br>CAD: `100.00%`<br>Δ: `+0.00` | ![W09 frame](frames/cambridge/W09_2026-02-26.jpg) | ![W09 CAD](renders/cambridge/W09_cad.jpg) |
| **W10** (`2026-03-05`)<br>Gemini: `100.0%`<br>CAD: `100.00%`<br>Δ: `+0.00` | ![W10 frame](frames/cambridge/W10_2026-03-05.jpg) | ![W10 CAD](renders/cambridge/W10_cad.jpg) |
| **W11** (`2026-03-12`)<br>Gemini: `100.0%`<br>CAD: `100.00%`<br>Δ: `+0.00` | ![W11 frame](frames/cambridge/W11_2026-03-12.jpg) | ![W11 CAD](renders/cambridge/W11_cad.jpg) |
| **W12** (`2026-03-19`)<br>Gemini: `100.0%`<br>CAD: `100.00%`<br>Δ: `+0.00` | ![W12 frame](frames/cambridge/W12_2026-03-19.jpg) | ![W12 CAD](renders/cambridge/W12_cad.jpg) |
| **W13** (`2026-03-26`)<br>Gemini: `100.0%`<br>CAD: `100.00%`<br>Δ: `+0.00` | ![W13 frame](frames/cambridge/W13_2026-03-26.jpg) | ![W13 CAD](renders/cambridge/W13_cad.jpg) |
| **W14** (`2026-03-31`)<br>Gemini: `100.0%`<br>CAD: `100.00%`<br>Δ: `+0.00` | ![W14 frame](frames/cambridge/W14_2026-03-31.jpg) | ![W14 CAD](renders/cambridge/W14_cad.jpg) |

---

## 3. Spidle Hall — Side-by-Side Comparison

### 3a. Strict Date-Matched Pairs (`±1 day` between CAD Stage and Supabase Week)

| CAD Stage | CAD Date | Supabase Week | Week Date | Offset | Gemini % (Stored) | Blender CAD Envelope % | Direct STL Solid % | `Δ` (`Gemini − CAD`) |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **S01** | `2025-10-07` | `W02` | `2025-10-08` | `+1d` | `0.0%` | `0.0%` | `0.00%` | `+0.00` |
| **S03** | `2025-10-16` | `W03` | `2025-10-15` | `-1d` | `25.0%` | `27.0%` | `27.24%` | `-2.00` |
| **S05** | `2025-10-21` | `W04` | `2025-10-22` | `+1d` | `68.0%` | `58.0%` | `58.12%` | `+10.00` |
| **S06** | `2025-10-22` | `W04` | `2025-10-22` | `exact` | `68.0%` | `68.0%` | `67.62%` | `+0.00` |
| **S08** | `2025-10-29` | `W05` | `2025-10-29` | `exact` | `95.0%` | `93.0%` | `91.92%` | `+2.00` |

### 3b. All 8 Blender CAD Stages (with Linearly-Interpolated Gemini Reference)

| Stage | Date | Video Sec | Blender CAD Envelope % | Direct STL Solid % | Gemini (Interp. %) | `Δ` (`Interp − CAD`) | STL Gone / Total (m³) |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **S01** | `2025-10-07` | `13s` | `0.0%` | `0.00%` | `0.0%` | `+0.00` | `0.0 / 1,844.2` |
| **S02** | `2025-10-11` | `18s` | `3.0%` | `3.99%` | `10.7%` | `+7.71` | `73.6 / 1,844.2` |
| **S03** | `2025-10-16` | `23s` | `27.0%` | `27.24%` | `31.1%` | `+4.14` | `502.4 / 1,844.2` |
| **S04** | `2025-10-18` | `26s` | `38.0%` | `38.59%` | `43.4%` | `+5.43` | `711.6 / 1,844.2` |
| **S05** | `2025-10-21` | `29s` | `58.0%` | `58.12%` | `61.9%` | `+3.86` | `1,071.7 / 1,844.2` |
| **S06** | `2025-10-22` | `31s` | `68.0%` | `67.62%` | `68.0%` | `+0.00` | `1,247.1 / 1,844.2` |
| **S07** | `2025-10-25` | `34s` | `80.0%` | `79.21%` | `79.6%` | `-0.43` | `1,460.7 / 1,844.2` |
| **S08** | `2025-10-29` | `39s` | `93.0%` | `91.92%` | `95.0%` | `+2.00` | `1,695.1 / 1,844.2` |

![Spidle Comparison](charts/spidle_comparison.png)

### 3c. Spidle Visual Side-by-Side: Camera Frame vs. Blender CAD Render (`S01–S08`)

Each CAD stage is paired with the exact camera frame at the stage's manifest video second in `source_videos/spidle_hall.mp4`, so the photo and the CAD render show the same moment. Gemini % is the stored weekly reading interpolated to the stage date; strict date-matched weeks are marked.

![Spidle Side-by-Side](charts/spidle_side_by_side.png)

| Stage & Metrics | Camera Frame (Source Video) | Blender 3D CAD Render |
| :--- | :---: | :---: |
| **S01** (`2025-10-07`, `13s`)<br>Gemini: `0.0%` (strict `W02`)<br>CAD: `0.00%`<br>Δ: `+0.00` | ![S01 frame](frames/spidle/S01_2025-10-07.jpg) | ![S01 CAD](renders/spidle/S01_cad.jpg) |
| **S02** (`2025-10-11`, `18s`)<br>Gemini: `10.7%`<br>CAD: `3.00%`<br>Δ: `+7.71` | ![S02 frame](frames/spidle/S02_2025-10-11.jpg) | ![S02 CAD](renders/spidle/S02_cad.jpg) |
| **S03** (`2025-10-16`, `23s`)<br>Gemini: `31.1%` (strict `W03`)<br>CAD: `27.00%`<br>Δ: `+4.14` | ![S03 frame](frames/spidle/S03_2025-10-16.jpg) | ![S03 CAD](renders/spidle/S03_cad.jpg) |
| **S04** (`2025-10-18`, `26s`)<br>Gemini: `43.4%`<br>CAD: `38.00%`<br>Δ: `+5.43` | ![S04 frame](frames/spidle/S04_2025-10-18.jpg) | ![S04 CAD](renders/spidle/S04_cad.jpg) |
| **S05** (`2025-10-21`, `29s`)<br>Gemini: `61.9%` (strict `W04`)<br>CAD: `58.00%`<br>Δ: `+3.86` | ![S05 frame](frames/spidle/S05_2025-10-21.jpg) | ![S05 CAD](renders/spidle/S05_cad.jpg) |
| **S06** (`2025-10-22`, `31s`)<br>Gemini: `68.0%` (strict `W04`)<br>CAD: `68.00%`<br>Δ: `+0.00` | ![S06 frame](frames/spidle/S06_2025-10-22.jpg) | ![S06 CAD](renders/spidle/S06_cad.jpg) |
| **S07** (`2025-10-25`, `34s`)<br>Gemini: `79.6%`<br>CAD: `80.00%`<br>Δ: `-0.43` | ![S07 frame](frames/spidle/S07_2025-10-25.jpg) | ![S07 CAD](renders/spidle/S07_cad.jpg) |
| **S08** (`2025-10-29`, `39s`)<br>Gemini: `95.0%` (strict `W05`)<br>CAD: `93.00%`<br>Δ: `+2.00` | ![S08 frame](frames/spidle/S08_2025-10-29.jpg) | ![S08 CAD](renders/spidle/S08_cad.jpg) |

---

## 4. Root-Cause Diagnosis: Why Gemini and Blender CAD Diverge

1. **Plateau Inflation Masks Real Errors**: Full-timeline MAE is diluted by `0%` (pre-work) and `100%` (finished) weeks. Evaluating inside the **active transition window** (`0% < CAD < 100%`) exposes a `-15.8 pt` average underestimation on Cambridge.
2. **Definition Mismatch (Standing Structure vs. Rubble Clearance)**: Cambridge's CAD model measures *standing building envelope removed* (`100%` once walls are down, even with `2,431–3,640 m³` of rubble still on site in `W06–W07`). Gemini visually sees large rubble heaps and holds back `12–15 pts` until rubble is hauled away.
3. **Single-Camera Occlusion & CAD Assumptions**: On Cambridge `W04–W05`, the fixed side camera only confirms the north end of the long wing (`~18%` demolished). The 3D CAD model assumes the hidden short wing was demolished simultaneously (`28.24%`), whereas Gemini only scores what is visible (`8–12%`). Neither single-viewpoint estimate is infallible — the true value lies inside an uncertainty band (`[18%, 28.2%]`).
4. **Temporal Alignment & Ground-Truth Provenance (Spidle)**: Only 2 of Spidle's 8 CAD stages fall on exact Supabase weekly dates, and Spidle's CAD envelope percentages were visually estimated rather than photogrammetrically solved. Benchmarking against Spidle alone would overstate accuracy.

---

## 5. Blueprint for a Better Evaluation Framework

Based on the empirical comparison above, future evaluations of `DemolitionMeasurer` (and any prompt/model upgrades) should adopt four rules:

1. **Split Demolition Into Two Orthogonal Metrics**:
   - `structural_teardown_pct`: % of standing building envelope demolished (directly comparable to Blender CAD `envelope_m3_removed / total_envelope_m3`, ignoring rubble).
   - `rubble_clearance_pct`: % of site footprint cleared of debris/rubble (comparable to `surface_scraped_percent` and inverse `stl_rubble_m3`).
2. **Gate on Active-Window Metrics, Never Full-Timeline Averages**:
   - Primary score = **Active-Window MAE** (`5% <= CAD <= 95%`) + **Signed Bias** (catches systematic under/over-estimation).
   - Weight frames by `silhouette_iou` when camera geometry is solved.
3. **Use Visibility-Aware Reference Intervals Instead of Point Ground Truth**:
   - Where a single camera hides part of the building (e.g., Cambridge `W04–W05`: `18%` visible vs. `28.24%` modelled), score Gemini against the interval `[visible_pct, modelled_pct]` rather than penalizing it for not hallucinating occluded wings.
4. **Recommended Pass/Fail Acceptance Gates (for `--live-adk` A/B Runs)**:
   - **Active-Window MAE** `<= 10.0 pts` (current baseline on Cambridge: `15.77 pts`).
   - **Active-Window Signed Bias** within `[-8.0, +8.0] pts` (current baseline: `-15.77 pts`).
   - **Monotonicity**: `100%` non-decreasing across demolition weeks (`0` unexplained regressions).
   - **Rank Correlation**: `Pearson r >= 0.95` and `Spearman ρ >= 0.95`.

To benchmark the new ADK `DemolitionMeasurer` against these exact gates on the same CAD video frames, run:
```powershell
.\venv\Scripts\python.exe scripts/eval/eval_gemini_vs_cad.py --live-adk
```
