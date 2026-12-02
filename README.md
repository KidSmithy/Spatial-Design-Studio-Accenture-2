# Spatial Design Studio: Multi-Site Demolition & Clearance Synthesis Platform

Tracks civil construction site-clearance and structural demolition progress across multiple projects and camera feeds using Google ADK & Gemini multimodal vision. Every number comes from a multimodal vision measurement of real frames/video clips, or is derived from footage timestamps. If something cannot be measured, the API returns an error and the UI shows it. Nothing is substituted or smoothed.

## Supported Sites & Workflows

1. **Civil Clearance & Earthworks** (Dual-Camera Fixed Rig)
   - Real-world dual CCTV views (`video1.mp4`, `video2.mp4`) with burned-in clock timestamps.
   - Dual-camera arbitration (`CONCURRENT_AGREEMENT`, `DISPUTE`, `SINGLE_SOURCE`).
2. **Spidle Hall Full Demolition** (Single Elevated Timelapse Rig)
   - Comprehensive multi-week structural teardown (`spidle_hall.mp4`).
   - Time-proportional milestone mapping, keyframe extraction, and demolition progress tracking.
3. **Cambridge Hall Full Demolition** (Single Elevated Timelapse Rig)
   - Multi-month residential hall demolition (`cambridge_hall.mp4`).
   - Independent timeline, weekly keyframe caching, and forensic investigation.

## Features

- **Interactive Site Map**: CAD-style drafting blueprint with clickable demolition footprints, CCTV camera mast cones, and route navigation.
- **Dedicated Site Consoles**: Direct deep-linking via React Router (`/site/:siteId`, `/site/:siteId/insights`, `/site/:siteId/daily-inspection`, `/site/:siteId/baseline`). The older `/site/:siteId/cameras` link redirects to Daily Inspection.
- **Clearance page**: `/clearance` lists every site's zones on one page, reached from the Site Map | Clearance toggle on the site map.
- **3D model viewer** (Spidle Hall and Cambridge Hall): on the Insights page, a rotatable model of the building for the selected week, showing the part still standing, the part removed and, where modelled, the rubble. Cambridge has one model per week. Spidle has 8 dated stage models, so the stage closest to the week's date is shown with a caption giving the model's date; its "estimated demolished" figure is a visual estimate, not a measurement.
- **Model-render slider**: for the same two sites, the before/after slider compares renders of the models (first week or stage against the selected one).
- **Weekly timeline**: stored milestones with progress %, surface scraping %, boxed trees/debris clearance, and per-camera breakdowns.
- **Progress since baseline**: each camera is measured against its initial baseline frame (0% is how it first saw the site, 100% means fully cleared/demolished). Each week includes comparison commentary against previous weeks and previous months.
- **Baseline page**: view site baselines, upload custom reference frames, and rebuild timelines on-demand.
- **KPI ribbon**: overall progress, scraping/clearing velocity, camera agreement / single-source metrics, and project duration.
- **Forensic investigation**: inspect any milestone date to view keyframes, 5.5s dynamic video clips, machinery/people tracking, and multi-agent reasoning.
- **Timestamp & proportional frame lookups**: support for both burned-in OCR clocks and time-proportional footage indexing.

## Stack

| Layer | Technology |
|---|---|
| Frontend | React 18, React Router v7, Vite, Tailwind CSS, Lucide Icons, Three.js (3D model viewer) |
| Backend | FastAPI, Uvicorn, Pydantic v2 |
| Storage | Supabase Postgres (records), Google Cloud Storage (frames, clips, baselines, 3D models) |
| Vision / agents | Google ADK, Gemini (`google-genai`) |
| Video | OpenCV, Pillow, FFmpeg |

## Prerequisites

- Python 3.11+
- Node.js 18+
- A Gemini API key
- A Supabase project and a private Google Cloud Storage bucket, with the `gcloud` CLI installed for the one-time login (see "Cloud storage" below)
- Source videos placed directly in the project root directory:
  - `video1.mp4` (Civil Camera 1)
  - `video2.mp4` (Civil Camera 2)
  - `spidle_hall.mp4` (Spidle Hall)
  - `cambridge_hall.mp4` (Cambridge Hall)
  *(Configured under `backend/config.py`)*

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

Copy `.env.example` to `.env` in the project root and fill in all five values:

```
GEMINI_API_KEY=your-key-here
SUPABASE_URL=https://your-project-ref.supabase.co
SUPABASE_SERVICE_KEY=your-supabase-secret-key
GCS_BUCKET=your-bucket-name
GCP_PROJECT_ID=your-gcp-project-id
```

The backend refuses to start if any of the four storage values is missing (see "Cloud storage" below).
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

Open http://localhost:5173.

## Cloud storage (required)

Records (weekly measurements, clocks, uploaded-baseline index, AI briefings) are stored only in Supabase
Postgres. Keyframes, clips and uploaded baseline images are stored only in a private Google Cloud Storage
bucket. There is no local storage mode, and the backend refuses to start if `SUPABASE_URL`,
`SUPABASE_SERVICE_KEY`, `GCS_BUCKET` or `GCP_PROJECT_ID` is missing (the error names what is missing).
The source videos (`*.mp4`) are never uploaded; they stay as local files on the machine that builds timelines.

One-time setup:

1. **Supabase**: create a project and run the table SQL (below) in the SQL Editor. Add `SUPABASE_URL` and
   `SUPABASE_SERVICE_KEY` (the secret key) to `.env`. The key is for the backend only; never put it in the frontend.
2. **Google Cloud Storage**: create a private bucket with public access prevention on, add `GCS_BUCKET` and
   `GCP_PROJECT_ID` to `.env`, then log in once with `gcloud auth application-default login` (no key file).
3. **Copy existing data (once)**: `python -m backend.migrate_to_supabase` reads the old files still in
   `backend/data/` and `backend/media/` and is a dry run that lists what it would send; add `--apply` to send it.
   It is safe to repeat, and never changes or deletes local files. The app itself no longer reads those folders.
4. Restart the backend.

```sql
create table timeline_manifests (zone_id text primary key, manifest jsonb not null, updated_at timestamptz not null default now());
create table week_records (zone_id text not null, week int not null, date date not null, record jsonb not null, updated_at timestamptz not null default now(), primary key (zone_id, week));
create table clock_states (camera_id text primary key, state jsonb not null, updated_at timestamptz not null default now());
create table uploaded_baselines (camera_id text primary key, baseline jsonb not null);
create table insight_narratives (cache_key text primary key, narrative jsonb not null, created_at timestamptz not null default now());
alter table timeline_manifests enable row level security;
alter table week_records enable row level security;
alter table clock_states enable row level security;
alter table uploaded_baselines enable row level security;
alter table insight_narratives enable row level security;
```

Row-level security is on with no policies, so only the backend's secret key can read or write.
OpenCV, ffmpeg and Gemini need real files, so frames and clips are worked on in a scratch folder in the system
temp directory (outside the repository). A file is removed from it right after it is uploaded, and the folder is
emptied when the backend starts. The bucket is the only lasting copy.

### 3D models

The model viewer loads `.glb` files from the same bucket through `/media`, so they must be uploaded there:

| Site | Bucket path | Count |
|---|---|---|
| Cambridge Hall | `models/cambridge/v3/week{N}.glb` | one per dashboard week |
| Spidle Hall | `models/spidle/stage{N}.glb` | 8 stages, dated in `frontend/src/constants/spidleStages.js` |

Inside each model, objects are picked out by the end of their name (`remaining`, `removed`, `rubble`).
The slider images are not in the bucket: they are static files in `frontend/public/model-renders/<site>/`
(`weekNN.jpg` for Cambridge, `stageNN.jpg` for Spidle). Sites with models are listed in
`frontend/src/constants/siteModels.js`.

## API

| Method | Path | Description |
|---|---|---|
| GET | `/api/timeline?zone={id}` | Stored weekly milestones for the specified site |
| GET | `/api/kpi?zone={id}` | KPIs derived from stored milestones for the specified site |
| POST | `/api/investigate` | Live analysis of a date: `{ "date": "YYYY-MM-DD", "query": "...", "zone": "spidle" }` |
| GET | `/api/insights?zone={id}` | Period stats, events, and comparisons (`compare=week\|month`) |
| GET | `/api/insights/narrative?zone={id}` | Period AI executive briefing generated by Gemini ADK |
| GET | `/api/baselines` | Camera baseline images and status |
| POST | `/api/baselines/{camera_id}` | Upload a custom baseline frame |
| DELETE | `/api/baselines/{camera_id}` | Reset to the default baseline frame |
| GET | `/api/rebuild` | Progress of background timeline rebuilds |
| POST | `/api/rebuild` | Trigger a timeline rebuild |
| POST | `/api/rebuild/cancel` | Cancel an in-flight timeline rebuild |
| GET | `/api/clip?date={YYYY-MM-DD}&camera_id={id}` | Cut a playable clip of one camera at that date's reference time (no model call) |
| POST | `/api/chat` | Ask the site assistant: `{ "session_id": "...", "message": "..." }` |
| GET | `/media/...` | Keyframes, video clips, baseline images and 3D models, fetched from the bucket |
| GET | `/health` | Source videos present, Gemini key set, and any missing storage settings |

## Configuration

Settings live in `backend/config.py`. Main options:

| Setting | Purpose |
|---|---|
| `ZONES` | Project sites (Civil, Spidle Hall, Cambridge Hall) with active video bounds and dates |
| `CAMERAS` | Camera id, label, and video path for dual-camera civil site |
| `REFERENCE_TIME` | Time of day sampled for each date (default `12:00`) |
| `LOCATE_TOLERANCE_MINUTES` | Max distance from reference time for timestamped footage |
| `DISPARITY_THRESHOLD` | Camera spread threshold trigger for `DISPUTE` verdict |
| `GEMINI_MODEL` | Gemini model used for ADK vision evaluations |
| `BUILD_*` | Throttling and retry backoff settings for timeline generation |

## Project layout

```
Spatial-Design-Studio-Accenture-2/
├── *.mp4                       # Source footage timelapses (root level, gitignored)
├── .env                        # Gemini key and storage settings (gitignored; copy from .env.example)
├── backend/
│   main.py  config.py  build_timeline.py
│   migrate_to_supabase.py      One-time copy of old local data to Supabase and the bucket
│   agents/                     ADK agents and tools (ForensicVisionAnalyst, Arbiter, etc.)
│   models/                     Pydantic schemas
│   routers/                    kpi, timeline, investigate, insights, clips, chat, baseline
│   services/                   zone_service, video_service, footage_service, timeline_service, etc.
│                               cloud (Supabase and bucket clients), media_store (bucket files), week_store (records)
│   data/                       Old local caches, no longer read by the app (input to migrate_to_supabase only)
└── frontend/
    ├── public/model-renders/   # Model render images for the before/after slider
    ├── src/
    │   ├── App.jsx             # React Router routing setup
    │   ├── routes/             # SiteConsole (per-site tabs), AllClearance (all-sites clearance page)
    │   ├── constants/          # Site zones, sites with 3D models, Spidle stage dates
    │   ├── components/         # SiteMap, Header, KpiRibbon, VelocityCurve, DualViewport, InsightsPage,
    │   │                       # ModelViewer, BeforeAfterSlider, ClearancePage, etc.
    │   └── api.js
    └── package.json
```

## Notes

- Measurements are noisy (about ±5 points between runs on the same frame) and are reported as measured.
- There is no automated test suite. Behaviour was checked against the real videos and the Gemini API.
- See `PROJECT.md` for the detailed rules, verdict logic and response contracts.
