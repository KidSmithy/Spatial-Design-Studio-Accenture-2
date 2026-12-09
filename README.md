# Spatial Design Studio: Multi-Site Demolition & Clearance Synthesis Platform

Tracks civil construction site-clearance and structural demolition progress across multiple projects and camera feeds using Gemini multimodal vision and 3D/optical geometry. Every number comes from a vision measurement of real frames, from stored geometry, or is derived from footage timestamps. If something cannot be measured, the API returns an error and the UI shows it. Nothing is substituted or smoothed.

## Supported Sites & Workflows

1. **Civil Clearance & Earthworks** (Dual-Camera Fixed Rig)
   - Real-world dual CCTV views (`video1_groundwork.mp4`, `video2_groundwork.mp4`, trimmed from `video1.mp4` and `video2.mp4` by `scripts/civil/apply_zone1_cutoff.py`) with burned-in clock timestamps.
   - Dual-camera arbitration (`CONCURRENT_AGREEMENT`, `DISPUTE`, `SINGLE_SOURCE`).
   - 3D pipeline: [`docs/pipelines/zone1.md`](docs/pipelines/zone1.md).
2. **Spidle Hall Full Demolition** (Single Elevated Timelapse Rig)
   - Comprehensive multi-week structural teardown (`spidle_hall.mp4`).
   - Time-proportional milestone mapping, keyframe extraction, and demolition progress tracking.
3. **Cambridge Hall Full Demolition** (Single Elevated Timelapse Rig)
   - Multi-month residential hall demolition (`cambridge_hall.mp4`).
   - Independent timeline and weekly keyframe caching.
4. **Huntington Apartments Civil Substructure** (Single Rooftop Camera, Groundworks)
   - Excavation and substructure progress from `huntington.mp4`, with optical DEM volumetrics (MoGe-2).
   - See [`docs/pipelines/huntington.md`](docs/pipelines/huntington.md) for the 3D pipeline and
     [`docs/pipelines/depth-benchmark.md`](docs/pipelines/depth-benchmark.md) for the depth-model benchmark.

## Features

- **Interactive Site Map**: CAD-style drafting blueprint with clickable demolition footprints, CCTV camera mast cones, and route navigation.
- **Dedicated Site Consoles**: Direct deep-linking via React Router (`/site/:siteId`, `/site/:siteId/insights`, `/site/:siteId/daily-inspection`, `/site/:siteId/baseline`). `/site/:siteId/clearance` redirects to the site overview and `/site/:siteId/cameras` to Daily Inspection.
- **Clearance page**: `/clearance` lists every site's zones on one page, reached from the Site Map | Clearance toggle on the site map.
- **3D model viewer** (all four sites): on the Insights page, a rotatable model of the site for the selected week.
  - **Cambridge Hall**: one model per week, showing the part still standing, the part removed and, where modelled, the rubble.
  - **Spidle Hall**: 8 dated stage models, so the stage closest to the week's date is shown with a caption giving the model's date; its "estimated demolished" figure is a visual estimate, not a measurement. Weeks 1 to 4 also show the rubble on site, with an estimate of how much of the debris made so far is still there.
  - **Civil (Zone 1) and Huntington (Zone 4)**: one Blender earthworks model per week (9 and 11), each labelled as an optical estimate with no LiDAR. The viewer has a section cut and an exploded view of the weekly excavation layers, built in the browser from the strata packs in `frontend/public/strata-layers/`.
- **Side-by-side comparison**: the Cambridge, Civil, Huntington and Spidle stage viewers show two models next to each other, the selected period against the first week or the previous week or month (`CompareToggle`).
- **Optical volumetrics** (Civil and Huntington): cut, fill and net volumes with confidence intervals, soil-layer figures for Huntington, and Gemini Q&A about them (`/api/volumetrics`).
- **Weekly timeline**: stored milestones with progress %, surface scraping %, boxed trees/debris clearance, and per-camera breakdowns.
- **Progress since baseline**: each camera is measured against its initial baseline frame (0% is how it first saw the site, 100% means fully cleared/demolished). Each week includes comparison commentary against previous weeks and previous months.
- **Baseline page**: view site baselines, upload custom reference frames, and rebuild timelines on-demand.
- **KPI ribbon**: overall progress, scraping/clearing velocity, camera agreement / single-source metrics, and project duration.
- **Daily Inspection**: pick a day and play each camera's stored frame and a clip cut at that day's reference time (`/api/clip`, no model call).
- **Timestamp & proportional frame lookups**: support for both burned-in OCR clocks and time-proportional footage indexing.
- **Monthly payment**: the Overview shows a monthly contractor claim per site, calculated in the browser from the weekly scans (`frontend/src/paymentModel.js`) with task prices in `frontend/src/components/monthlyPaymentConfig.js`. The RTO recommends; a QS certifies.
- **Payments, confidence and flags (API and Telegram)**: the backend also computes a quantity × rate payment table, confidence scores and flags, served by the API and the Telegram bot (see below). The dashboard does not show these yet.

## Stack

| Layer | Technology |
|---|---|
| Frontend | React 18, React Router v7, Vite, Tailwind CSS, Lucide Icons, Three.js (3D model viewer) |
| Backend | FastAPI, Uvicorn, Pydantic v2 |
| Storage | Supabase Postgres (records), Google Cloud Storage (frames, clips, baselines, 3D models) |
| Vision | Gemini (`google-genai`, direct calls through `backend/services/llm_client.py`) |
| Video | OpenCV, Pillow, FFmpeg |

## Prerequisites

- Python 3.11+
- Node.js 18+
- A Gemini API key
- A Supabase project and a private Google Cloud Storage bucket, with the `gcloud` CLI installed for the one-time login (see "Cloud storage" below)
- Source videos, which are never committed (`*.mp4` is gitignored). The backend looks for each file in its scratch folder
  (`<system temp>/spatial-design-studio-scratch/videos/`) and downloads it from the bucket's `source_videos/` folder if it is missing.
  Upload them to the bucket once, under these names *(configured in `backend/config.py`)*:
  - `source_videos/video1_groundwork.mp4` and `source_videos/video2_groundwork.mp4` (Civil cameras 1 and 2)
  - `source_videos/spidle_hall.mp4` (Spidle Hall)
  - `source_videos/cambridge_hall.mp4` (Cambridge Hall)
  - `source_videos/huntington.mp4` (Huntington Apartments)
  `GET /health` reports whether each video is local, in the bucket, or missing.

## Setup

```powershell
# Backend
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Frontend
cd frontend
npm install
```

Copy `.env.example` to `.env` in the project root and fill it in. These five are the minimum to start the backend:

```
GEMINI_API_KEY=your-key-here
SUPABASE_URL=https://your-project-ref.supabase.co
SUPABASE_SERVICE_KEY=your-supabase-secret-key
GCS_BUCKET=your-bucket-name
GCP_PROJECT_ID=your-gcp-project-id
```

The backend refuses to start if any of the four storage values is missing (see "Cloud storage" below).
The Telegram bot and payment settings in `.env.example` are optional and are described in their own sections.
Do not commit `.env`.

## Running

1. **Build the timelines** (calls Gemini vision, cached per week):

   ```powershell
   # Build all sites
   python -m backend.build_timeline --site all

   # Or build a specific site
   python -m backend.build_timeline --site civil
   python -m backend.build_timeline --site spidle
   python -m backend.build_timeline --site cambridge
   python -m backend.build_timeline --site huntington
   # Trial run for specific milestone count
   python -m backend.build_timeline --site spidle --weeks 3
   ```

2. **Start the backend** (port 8000):

   ```powershell
   uvicorn backend.main:app --reload --port 8000
   ```

3. **Start the frontend** (port 5173):

   ```powershell
   cd frontend
   npm run dev
   ```

4. **Optional: warm the Zone 1 camera notes** (one Gemini call per week/month, cached in Supabase):

   ```powershell
   python scripts/civil/precompute_zone1_camera_briefings.py
   ```

Open http://localhost:5173.

## Cloud storage (required)

Records (weekly measurements, clocks, uploaded-baseline index, AI briefings) are stored only in Supabase
Postgres. Keyframes, clips and uploaded baseline images are stored only in a private Google Cloud Storage
bucket. There is no local storage mode, and the backend refuses to start if `SUPABASE_URL`,
`SUPABASE_SERVICE_KEY`, `GCS_BUCKET` or `GCP_PROJECT_ID` is missing (the error names what is missing).
Source videos are kept in the bucket under `source_videos/` and downloaded to the scratch folder on demand (see "Prerequisites").

One-time setup:

1. **Supabase**: create a project and run every file in `supabase/migrations/` (in name order) in the SQL Editor. Add `SUPABASE_URL` and
   `SUPABASE_SERVICE_KEY` (the secret key) to `.env`. The key is for the backend only; never put it in the frontend.
2. **Google Cloud Storage**: create a private bucket with public access prevention on, add `GCS_BUCKET` and
   `GCP_PROJECT_ID` to `.env`, then log in once with `gcloud auth application-default login` (no key file).
3. **Copy existing data (once)**: `python -m backend.migrate_to_supabase` reads the old files still in
   `backend/data/` and `backend/media/` and is a dry run that lists what it would send; add `--apply` to send it.
   It is safe to repeat, and never changes or deletes local files. The app itself no longer reads those folders.
4. Restart the backend.

### Sites, payments and confidence

`sites`, `zones`, `cameras`, `weekly_progress` and `payments` are filled from the measured weeks already in
`week_records`:

```powershell
python -m backend.scripts.seed_supabase          # dry run: prints every week's progress, confidence and payment
python -m backend.scripts.seed_supabase --apply  # writes; safe to repeat
```

- **Payment** = quantity × rate. Quantity is new progress above the highest level already reached × site area
  (m², or × excavation depth for m³), so a noisy dip and recovery is not paid twice. Each site's unit, rate,
  area and depth are columns of the `sites` table; edit them there and re-run the seed.
- **Site areas are placeholders** (civil 21,000 m², Spidle 3,000 m², Cambridge 5,000 m², split into equal
  zones) until real surveyed figures are entered; `area_is_placeholder` stays true until then.
- **Confidence** starts at 100 and drops for each camera with no footage, the site out of view or the view
  obstructed, for a single-camera or disputed verdict, and for revised readings or a reported drop in progress
  (weights: `CONFIDENCE_PENALTY_*` in `backend/config.py`). Every deduction is stored with its reason.
- Payments already issued, acknowledged or disputed are never recomputed.
- `audit_log` is append-only: a trigger rejects every UPDATE, DELETE and TRUNCATE.

The table SQL is in [`supabase/migrations/`](supabase/migrations/). Run the files in name order in the SQL Editor.

Row-level security is on with no policies, so only the backend's secret key can read or write.
OpenCV, ffmpeg and Gemini need real files, so frames and clips are worked on in a scratch folder in the system
temp directory (outside the repository). A file is removed from it right after it is uploaded, and the folder is
emptied when the backend starts. The bucket is the only lasting copy.

### 3D models

The model viewer loads `.glb` files from the same bucket through `/media`, so they must be uploaded there:

| Site | Bucket path | Count |
|---|---|---|
| Cambridge Hall | `models/cambridge/v6/week{N}.glb` | one per dashboard week, with photoreal surfaces; weeks 4 to 9 include rubble |
| Spidle Hall | `models/spidle/v3/stage{N}.glb` | 8 stages with photoreal surfaces, dated in `frontend/src/constants/spidleStages.js` |
| Spidle Hall, weeks 1 to 4 | `models/spidle/v3/week{N}.glb` | 4, the stage model of that week plus rubble; figures in `SPIDLE_WEEK_MODELS` in the same file |
| Civil (Zone 1) | `models/civil/v3/week{N}.glb` | 9 (W01 to W09), v3 maquette from the Blender pipeline |
| Huntington (Zone 4) | `models/huntington/v6/week{N}.glb` | 11 (M01 to M11), v3 maquette from the Blender pipeline |

The Civil and Huntington models are built and uploaded with `scripts/maquette/batch_build_maquette_glbs.py`
(`--site civil|huntington|all`, then `--upload-only --gcs-prefix-version <version>`). The script's default prefix is `v3`,
while the frontend reads `huntington/v6`, so pass `--gcs-prefix-version v6` for Huntington. This needs Blender 5.0 and the
local pipeline data (see [`docs/pipelines/`](docs/pipelines/)).

The section-cut and exploded-layer views also need the strata packs in `frontend/public/strata-layers/<zone>/`
(`heightfields.json` and `weekN.jpg`). They are committed, and are regenerated with
`scripts/maquette/export_strata_layers_pack.py --site all`.

Inside each model, objects are picked out by the end of their name (`remaining`, `removed`, `rubble`).

Spidle weeks 1 to 4 use their own files: the stage model shown that week plus the rubble measured on that week's
stored frame. The viewer adds a line with how much rubble is on site, as a share of the debris made so far
(0.33 m3 of loose debris per m3 of building removed). It is an estimate, good to about a third either way. Later
weeks still use the stage models, which have no rubble. The model renders that earlier versions used for a before/after
slider are no longer in the repo (`frontend/public/model-renders/` is gitignored). Sites with models are listed in
`frontend/src/constants/siteModels.js`.

## Telegram bot (site query and flag bot for RTOs)

A private-chat bot that RTOs use to query site data from their phone: progress, confidence with reasons,
quantity × rate = amount, and flags. It also carries the flag conversation: an RTO can resolve, reopen or
comment on a flag in Telegram (or through the flag endpoints in the API), and the site's other RTOs get a private
message about it (with an "Open flag" button). Both sides show the same thread, stored in `flag_updates`.
The dashboard has no Flags page at the moment. It does not work in groups or channels; if it is added to one, it
says so and leaves. Answers come only from the stored measurements, and anything the data does not
cover is "not measured". Every question and answer is written to the append-only `audit_log` table as a
query log. Settings in `.env`: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET`, `LEAD_RTO_TELEGRAM_IDS`
(and `GEMINI_API_KEY` for plain-text questions).

```powershell
python -m backend.telegram_bot.run_polling          # local: long polling, no public URL needed
python -m backend.telegram_bot.set_webhook          # hosted: point Telegram at PUBLIC_BASE_URL
python -m backend.telegram_bot.set_webhook --info   # what Telegram has; --delete removes it
```

Access: everyone sends `/start` to the bot. Ids in `LEAD_RTO_TELEGRAM_IDS` become lead RTO at once;
others wait until the lead RTO runs `/approve <user_id> <rto|lead_rto> <site,site|all>`. RTOs only see
the sites they were approved for.

Commands (also shown in Telegram's command menu): `/sites`, `/status [site]`, `/week [n] [site]`,
`/compare <a> <b> [site]`, `/payment [week] [site]`, `/flags [week] [site]`, and `/flag <zone> <message>`
to file an on-site report (attach a photo with the command as its caption; the site's other RTOs are told). In `/flags`, tap a flag to open it, then ✅ Resolve, ↩️ Reopen
or 💬 Note: the bot asks for a short note and takes your next message as it. Typed forms:
`/resolve <n> [note]`, `/reopen <n> [note]`, `/note <n> <text>`. `/flags done` lists recently resolved
flags. A flag a person resolved stays resolved when system flags are recomputed. Lead RTO: `/pending`, `/approve`. The site can be left out: the bot uses the site you last
asked about, or your only site. Or just ask in plain words, e.g. "how much did spidle progress in week 4?"

## API

| Method | Path | Description |
|---|---|---|
| GET | `/api/timeline?zone={id}` | Stored weekly milestones for the specified site |
| GET | `/api/kpi?zone={id}` | KPIs derived from stored milestones for the specified site |
| GET | `/api/insights?zone={id}` | Period stats, events, and comparisons (`compare=week\|month`) |
| GET | `/api/insights/narrative?zone={id}` | Period AI executive briefing generated by Gemini |
| GET | `/api/insights/camera-briefing?zone={id}&current={date}&reference={date}` | One AI-merged note covering every camera for the current and previous check, with the raw per-camera notes; cached in `insight_narratives` |
| GET | `/api/volumetrics?zone={id}` | Optical DEM volumetrics and benchmark summary (default `huntington`) |
| POST | `/api/volumetrics/chat` | Gemini Q&A about earthworks volumes |
| GET | `/api/baselines` | Camera baseline images and status |
| POST | `/api/baselines/{camera_id}` | Upload a custom baseline frame |
| DELETE | `/api/baselines/{camera_id}` | Reset to the default baseline frame |
| GET | `/api/rebuild` | Progress of background timeline rebuilds |
| POST | `/api/rebuild` | Trigger a timeline rebuild |
| POST | `/api/rebuild/cancel` | Cancel an in-flight timeline rebuild |
| GET | `/api/sites` | All sites: latest week, confidence, open flags, total payable |
| GET | `/api/sites/{id}/payments` | Week-by-week payment table (quantity × rate = amount), status, confidence, anomaly flags, totals |
| GET | `/api/sites/{id}/flags` | Open flags (`?include_resolved=true` for all): velocity, payment mismatch, obstruction, site reports, disputes |
| POST | `/api/sites/{id}/flags/refresh` | Recompute the site's system flags from stored data |
| POST | `/api/sites/{id}/flags/{flag}/{resolve\|reopen\|comment}` | Act on a flag: `{ "author": "name", "note": "..." }`; the site's RTOs are messaged on Telegram |
| GET | `/api/sites/{id}/flags/{flag}/updates` | One flag's conversation (Telegram and API), oldest first |
| GET | `/api/sites/{id}/flag-updates` | Recent flag activity on the site, newest first |
| GET | `/api/sites/{id}/weeks/{week}/summary` | One week: period, progress (Δ), confidence + reasons, payment, flags, per-camera evidence |
| GET | `/api/sites/{id}/audit` | The site's Telegram audit trail, newest first |
| POST | `/telegram/webhook/{secret}` | Telegram updates (secret in path and `X-Telegram-Bot-Api-Secret-Token` header) |
| GET | `/api/clip?date={YYYY-MM-DD}&camera_id={id}` | Cut a playable clip of one camera at that date's reference time (no model call) |
| GET | `/media/...` | Keyframes, video clips, baseline images and 3D models, fetched from the bucket |
| GET | `/health` | Where each source video is (local, in the bucket, or missing), Gemini key set, and any missing storage settings |

## Configuration

Settings live in `backend/config.py`. Main options:

| Setting | Purpose |
|---|---|
| `ZONES` | Project sites (`civil`, `spidle`, `cambridge`, `huntington`) with active video bounds and dates |
| `CAMERAS` | Camera id, label, and video path for dual-camera civil site |
| `REFERENCE_TIME` | Time of day sampled for each date (default `12:00`) |
| `LOCATE_TOLERANCE_MINUTES` | Max distance from reference time for timestamped footage |
| `DISPARITY_THRESHOLD` | Camera spread threshold trigger for `DISPUTE` verdict |
| `GEMINI_MODEL` | Gemini model used for vision calls |
| `BUILD_*` | Throttling and retry backoff settings for timeline generation |

## Project layout

```
Spatial-Design-Studio-Accenture-2/
├── README.md                   # This file
├── docs/                       # Architecture, 3D pipeline docs, reports, images, archive (see docs/README.md)
├── *.mp4                       # Source footage (gitignored; the backend reads them from the bucket)
├── .env                        # Gemini key and storage settings (gitignored; copy from .env.example)
├── backend/
│   main.py  config.py  build_timeline.py
│   models/                     Pydantic schemas
│   routers/                    kpi, timeline, clips, insights, baseline, sites, volumetrics, telegram
│   services/                   zone_service, video_service, footage_service, timeline_service, etc.
│                               cloud (Supabase and bucket clients), media_store (bucket files), week_store (records)
│   telegram_bot/               Telegram bot (polling runner, webhook setup)
│   scripts/                    One-off data scripts (seeding and ingesting into Supabase)
├── scripts/                    Pipeline scripts, grouped by area (run from the repo root)
│   civil/ huntington/          Zone 1 and Zone 4: clean plates, calibration, AI boundaries, GLB export
│   maquette/                   v3 maquette GLB builder and strata-pack export (needs Blender 5.0)
│   runpod/                     GPU extraction jobs (depth, SAM 2.1)
│   eval/ seed/                 Benchmarks and evaluations; uploads of pipeline outputs to the bucket
│   tools/                      check_doc_links.py
├── blender_soilworks/          # Local Blender / optical pipeline data (gitignored, regenerable)
├── tests/                      # Unit tests for the deterministic services
├── supabase/migrations/        # Table SQL, run in name order
└── frontend/
    ├── public/strata-layers/   # Weekly strata packs for the section-cut and exploded views (committed)
    ├── src/
    │   ├── App.jsx             # React Router routing setup
    │   ├── routes/             # SiteConsole (per-site tabs), AllClearance (all-sites clearance page)
    │   ├── constants/          # Site zones, sites with 3D models, Spidle stage dates
    │   ├── utils/              # Three.js helpers: clippingSection, weeklyLayers, depthArrowBar
    │   ├── components/         # SiteMap, Header, KpiRibbon, VelocityCurve, DualViewport, InsightsView,
    │   │                       # ModelViewer, *StageViewer (per site), CompareToggle, ClearancePage, etc.
    │   └── api.js
    └── package.json
```

## Notes

- Measurements are noisy (about ±5 points between runs on the same frame) and are reported as measured.
- Unit tests cover the deterministic services (see "Running tests"). Anything that calls Gemini or reads the real videos was checked by hand against the real footage.
- See [`docs/architecture.md`](docs/architecture.md) for the detailed rules, verdict logic and code layout.

## Running tests

The unit tests are in `tests/` and use an in-memory stand-in for Supabase (`tests/fakes.py`), so they need no keys or network.

```powershell
pip install -r requirements-dev.txt
python -m pytest tests
```

## Documentation

All project documentation is indexed in [`docs/README.md`](docs/README.md): architecture, the 3D soilworks
pipelines for Zone 1 and Huntington, the depth-model benchmark, curated reports, and archived earlier designs.
Check that doc links resolve with `python scripts/tools/check_doc_links.py`.
