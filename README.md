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
- **Dedicated Site Consoles**: Direct deep-linking via React Router (`/site/:siteId`, `/site/:siteId/insights`, `/site/:siteId/daily-inspection`, `/site/:siteId/baseline`, `/site/:siteId/flags`). The older `/site/:siteId/cameras` link redirects to Daily Inspection.
- **Clearance page**: `/clearance` lists every site's zones on one page, reached from the Site Map | Clearance toggle on the site map.
- **3D model viewer** (Spidle Hall and Cambridge Hall): on the Insights page, a rotatable model of the building for the selected week, showing the part still standing, the part removed and, where modelled, the rubble. Cambridge has one model per week. Spidle has 8 dated stage models, so the stage closest to the week's date is shown with a caption giving the model's date; its "estimated demolished" figure is a visual estimate, not a measurement. Spidle weeks 1 to 4 also show the rubble on site, with an estimate of how much of the debris made so far is still there.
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

Inside each model, objects are picked out by the end of their name (`remaining`, `removed`, `rubble`).

Spidle weeks 1 to 4 use their own files: the stage model shown that week plus the rubble measured on that week's
stored frame. The viewer adds a line with how much rubble is on site, as a share of the debris made so far
(0.33 m3 of loose debris per m3 of building removed). It is an estimate, good to about a third either way. Later
weeks still use the stage models, which have no rubble. The slider for weeks 1 to 4 uses renders of these
models (`weekNN.jpg`, week 1 against the selected week); later weeks use the stage renders.
The slider images are not in the bucket: they are static files in `frontend/public/model-renders/<site>/`
(`weekNN.jpg` for Cambridge; `stageNN.jpg` for Spidle, plus `week01.jpg` to `week04.jpg`). Sites with models are listed in
`frontend/src/constants/siteModels.js`.

## Why an RTO is called (Spidle Hall)

For the sites in `RTO_REASON_SITES` (`backend/config.py`, currently `spidle`) every system flag states its
reason from the stored video analysis (`weekly_progress.raw`). No model is called. The rules are in
`backend/services/rto_reason_service.py`:

- **spike** (`velocity:spike:<site>:<week>`): a one-week gain of `ANOMALY_SPIKE_PTS` or more. The flag gives
  both percentages, the payable amount and its status, the analysis text of the week, and the checks nobody
  has done yet.
- **completion** (`rto:completion:<site>`, type `payment_mismatch`): the site is measured complete
  (`ANOMALY_COMPLETE_PCT`) or its end date is reached, while the latest analysis still shows work outstanding:
  structure below complete, or ground cleared below `RTO_GROUND_CLEARED_PCT`. The flag lists each outstanding
  item with its reading and holds the payment of the week completion was claimed. It is critical if that
  payment is already issued.
- The other `anomaly_service` rules still apply and carry the evidence of their week.

Each flag has a full-sentence `message` and a structured `details` (rule, thresholds, measured,
not_completed, evidence, payment, action). `details` is stored once
`supabase/migrations/20261203000001_flag_details.sql` has been run; until then `/api/sites/{id}/rto-call`
computes it from the stored weeks.

```bash
python -m backend.scripts.rto_reasons            # dry run for spidle: prints the flags and reasons
python -m backend.scripts.rto_reasons --apply    # writes them to Supabase
```

A refresh never undoes a person: a flag a person resolved stays resolved, a flag a person acknowledged,
disputed or deferred keeps that status and only its reason text is updated, and only flags this backend
computes (keys starting `velocity:`, `payment:`, `obstruction:`, `rto:`) are closed when they stop applying.

## Telegram bot (site query and flag bot for RTOs)

A private-chat bot that RTOs use to query site data from their phone: progress, confidence with reasons,
quantity × rate = amount, and flags. It also carries the flag conversation: an RTO can resolve, reopen or
comment on a flag in Telegram or on the dashboard's **Flags** tab, and the site's other RTOs get a private
message about it (with an "Open flag" button). Both sides show the same thread, stored in `flag_updates`;
the dashboard refreshes every 15 s. It does not work in groups or channels; if it is added to one, it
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
to file an on-site report (attach a photo with the command as its caption; it shows in the dashboard's
Flags tab; the site's other RTOs are told). In `/flags`, tap a flag to open it, then ✅ Resolve, ↩️ Reopen
or 💬 Note: the bot asks for a short note and takes your next message as it. Typed forms:
`/resolve <n> [note]`, `/reopen <n> [note]`, `/note <n> <text>`. `/flags done` lists recently resolved
flags. A flag a person resolved stays resolved when system flags are recomputed. Lead RTO: `/pending`, `/approve`. The site can be left out: the bot uses the site you last
asked about, or your only site. Or just ask in plain words, e.g. "how much did spidle progress in week 4?"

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
| GET | `/api/sites` | All sites: latest week, confidence, open flags, total payable |
| GET | `/api/sites/{id}/payments` | Week-by-week payment table (quantity × rate = amount), status, confidence, anomaly flags, totals |
| GET | `/api/sites/{id}/flags` | Open flags (`?include_resolved=true` for all): velocity, payment mismatch, obstruction, site reports, disputes |
| POST | `/api/sites/{id}/flags/refresh` | Recompute the site's system flags from stored data |
| GET | `/api/sites/{id}/rto-call` | Whether an RTO is needed and exactly why: every open flag with its rule, what is not completed, the video analysis evidence and the payment in question |
| POST | `/api/sites/{id}/flags/{flag}/{resolve\|reopen\|comment}` | Act on a flag from the dashboard: `{ "author": "name", "note": "..." }`; the site's RTOs are messaged on Telegram |
| GET | `/api/sites/{id}/flags/{flag}/updates` | One flag's conversation (Telegram and dashboard), oldest first |
| GET | `/api/sites/{id}/flag-updates` | Recent flag activity on the site, newest first |
| GET | `/api/sites/{id}/weeks/{week}/summary` | One week: period, progress (Δ), confidence + reasons, payment, flags, per-camera evidence |
| GET | `/api/sites/{id}/audit` | The site's Telegram audit trail, newest first |
| POST | `/telegram/webhook/{secret}` | Telegram updates (secret in path and `X-Telegram-Bot-Api-Secret-Token` header) |
| GET | `/media/...` | Keyframes, video clips, baseline images and 3D models, fetched from the bucket |
| GET | `/health` | Where each source video is (local, in the bucket, or missing), Gemini key set, and any missing storage settings |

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
│   agents/                     ADK agents and tools (ForensicVisionAnalyst, Arbiter, etc.)
│   models/                     Pydantic schemas
│   routers/                    kpi, timeline, investigate, insights, clips, chat, baseline, sites, telegram
│   services/                   zone_service, video_service, footage_service, timeline_service, etc.
│                               cloud (Supabase and bucket clients), media_store (bucket files), week_store (records)
│   telegram_bot/               Telegram bot (polling runner, webhook setup)
│   scripts/                    One-off data scripts (seeding and ingesting into Supabase)
├── supabase/migrations/        # Table SQL, run in name order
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
