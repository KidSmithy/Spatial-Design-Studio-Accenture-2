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
| Cambridge Hall | `models/cambridge/v3/week{N}.glb` | one per dashboard week |
| Spidle Hall | `models/spidle/stage{N}.glb` | 8 stages, dated in `frontend/src/constants/spidleStages.js` |

Inside each model, objects are picked out by the end of their name (`remaining`, `removed`, `rubble`).
The slider images are not in the bucket: they are static files in `frontend/public/model-renders/<site>/`
(`weekNN.jpg` for Cambridge, `stageNN.jpg` for Spidle). Sites with models are listed in
`frontend/src/constants/siteModels.js`.

## Telegram bot (Lead RTO on site)

A private-chat bot for the **Lead RTO only**, with three jobs:

- **Progress**: a quick summary of the sites still in progress (finished sites are left out of `/sites`),
  per site and zone, with AI confidence.
- **Flags**: the open flags from Supabase. The RTO can **acknowledge**, **dispute** (the AI reading is wrong,
  with a reason and a corrected %), **defer** (can't be fixed yet, with a date and reason) or **resolve** (a
  note and at least one photo). Photos are only kept on flags.
- **Finance**: the monthly contractor claim (Emma's monthly payment: each task's progress over the month ×
  its price, from `frontend/src/components/monthlyPaymentConfig.js`), which the RTO **recommends** for
  certification or **questions** with a reason. A QS certifies; nothing releases money.

Everything is written to Supabase and shows on the dashboard: flags on **Insights → Progress over this
period** (a square marker above the week, red open / amber in progress / green resolved, and the list
"Flagged on site this period" with who changed the status and their note), plus the **Flags** tab
(history, photos); claim decisions on the Overview's monthly payment panel. Actions taken on the
dashboard are messaged back to the Lead RTOs on Telegram.

### Setup

1. **Database**: run every file in `supabase/migrations/` in name order in the Supabase SQL Editor.
   `20261202000001_lead_rto_flag_workflow.sql` adds the Lead RTO whitelist, flag statuses and history, the
   photo table, the private `site-photos` Storage bucket and the Gemini usage log;
   `20261207000001_claim_reviews.sql` adds the claim decisions (append-only).
2. **Settings in `.env`** (never commit it):

   | Variable | What it is | Where to get it |
   |---|---|---|
   | `TELEGRAM_BOT_TOKEN` | The bot's token | Telegram: message @BotFather, `/newbot` (or `/token` for an existing bot) |
   | `TELEGRAM_WEBHOOK_SECRET` | Any long random string | Make one up; only needed when hosted |
   | `LEAD_RTO_TELEGRAM_IDS` | Comma-separated Telegram user ids added to the whitelist on first use | The bot replies with your id when you message it |
   | `GEMINI_API_KEY` | Key for typed questions | https://aistudio.google.com/apikey (the project needs billing credit) |
   | `BOT_QA_MODEL` | Optional; default `gemini-3.5-flash-lite` (the cheap model) | |
   | `BOT_QA_FALLBACK_MODELS` | Optional, comma-separated; default none | |
   | `PUBLIC_BASE_URL` | Only when hosted: the backend's public https address | Your host, e.g. Render |

3. **Whitelist**: ids in `LEAD_RTO_TELEGRAM_IDS` are added automatically. To add someone else, insert a
   row in `lead_rtos` (Supabase Table Editor): `telegram_user_id`, `name`, and `site_ids` (empty = every
   site). Set `active` to false to remove access; their history stays.
4. **Run it**:

   ```powershell
   python -m backend.telegram_bot.run_polling          # local: long polling, no public URL needed
   python -m backend.telegram_bot.set_webhook          # hosted: point Telegram at PUBLIC_BASE_URL
   python -m backend.telegram_bot.set_webhook --info   # what Telegram has; --delete removes it
   ```

   Only one copy can run at a time (a hosted webhook or one PC polling).

There is no made-up data: every flag comes from the measured weeks (system flags) or from a Lead RTO
(`/flag`). Two rows left over from an earlier demo seeding (`dedupe_key` starting `demo:`) are never
shown. A flag is shown only when its week is one of the dashboard timeline's weekly checks (matched by
date); Civil's `weekly_progress` has weeks 10–56 that the timeline does not, so their flags are hidden
until that data is confirmed.

### Demo reset (showcase)

Save the state before a demo and put it back afterwards, so a live demo (resolve a flag, recommend a
claim) can be repeated and the proof-of-concept data stays as it was:

```powershell
python -m backend.scripts.demo_checkpoint save       # before the demo
python -m backend.scripts.demo_checkpoint restore    # after it: lists what will change, then asks
```

Restoring puts every flag back as saved and removes the flag history, claim reviews, photos and
reported flags added since. `audit_log` is kept. Needs `20261208000001_demo_checkpoints.sql`.

### How to test each flow

| Flow | In Telegram | Then check |
|---|---|---|
| Access | Message the bot from an account that isn't whitelisted | Reply: "⛔ Not authorised" with that account's id |
| Sites in progress | `/sites` | Only unfinished sites are listed, with progress and week; finished ones are counted at the bottom |
| Menu → site → flag | `/start` → **🚩 3. Flags** → tap Zone 1 → tap a flag | The flag card with what to do next. Each site (Zone 1–4) is one area; there are no sub-zones |
| Acknowledge | On a flag, tap **👍 Acknowledge** | Dashboard → Flags: status *Acknowledged*, a history line marked Telegram |
| Dispute | Tap **❌ Dispute**, type the reason, then type a % (or tap *No corrected value*) | Dashboard shows *Disputed*, the reason and the RTO's figure; the AI reading is unchanged |
| Defer | Tap **⏸ Defer**, tap **+10 days** (or type `15 Dec`), type the reason | Dashboard shows *Deferred till …* |
| Resolve | Tap **✅ Resolve**, send a photo, type what was done (or put it in the photo's caption) | Dashboard: *Resolved*, the note, the photo in the flag's gallery. Without a photo the bot refuses |
| Photo or note on a flag | Tap **📷 Photo / note**, send photos (caption = note; `DWG-104` in it is saved as the drawing number) | Photos appear under the flag on the dashboard. A photo sent without a flag is not saved; the bot explains how to attach it |
| Monthly claim | `/finance huntington` (or **💰 Monthly claim** on a site) | The same per-task amounts and total as the Overview's monthly payment panel; ‹ › for other months |
| Recommend | On the claim, tap **✅ Recommend** → **Yes, recommend** | Overview → monthly payment: *Recommended by …*; the other Lead RTOs get a message |
| Question | Tap **❓ Question**, type what is wrong | Overview shows *Questioned* with the reason. If new scans change the amount later, both places say so |
| Dashboard → Telegram (claim) | On the Overview's monthly payment panel, tap **Recommend for certification** or **Question** | Every Lead RTO for that site gets a message with an **Open claim** button |
| New issue | `/flag debris at gate`, or a photo with that as its caption | A new open flag on the site last opened |
| Dashboard → Telegram | On the dashboard, enter your name, open a flag and acknowledge or add a note | Every whitelisted Lead RTO for that site gets a Telegram message with an **Open flag** button |
| Question | Type `what changed between week 54 and week 56?` (after opening Civil) | A short answer from Civil's data only; one row in `ai_queries` with the token counts |

Status rules: open → acknowledged → disputed / deferred → resolved. Disputed and deferred flags can go back
to acknowledged; only the dashboard can reopen a resolved flag. Recomputing the system flags never
resets a status a person set. Every change is a row in `flag_events` (append-only), and every message in
or out of the bot is in `audit_log`.

**Typed questions** use only the selected site's data (the site named in the question, else the one last
opened in the bot), the cheap model, the last 12 weeks plus any week the question names, and a 300-token
answer cap. Anything not in the data is answered "not measured". Each call is logged in `ai_queries`
(model, tokens in/out, time, errors), so cost can be checked with
`select date(created_at), sum(total_tokens) from ai_queries group by 1;`.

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
| GET | `/api/sites` | All sites: latest week, confidence, open flags, total payable |
| GET | `/api/sites/{id}/payments` | Week-by-week payment table (quantity × rate = amount), status, confidence, anomaly flags, totals |
| GET | `/api/sites/{id}/flags` | Open flags (`?include_resolved=true` for all): velocity, payment mismatch, obstruction, site reports, disputes |
| POST | `/api/sites/{id}/flags/refresh` | Recompute the site's system flags from stored data |
| GET | `/api/sites/{id}/zones` | The site's zones (with the camera that measures each, if any) |
| POST | `/api/sites/{id}/flags/{flag}/{action}` | `acknowledge`, `dispute`, `defer`, `resolve`, `reopen` or `note`: `{ "author", "reason", "corrected_value", "deferred_until" }`; the Lead RTOs are messaged on Telegram |
| GET | `/api/sites/{id}/flags/{flag}/history` | A flag's status changes, notes and photos (with short-lived links), oldest first |
| GET | `/api/sites/{id}/flag-events` | Recent flag activity on the site, newest first |
| GET | `/api/sites/{id}/uploads` | Photos and notes from site (`zone_id`, `general_only=true` for site updates) |
| GET | `/api/sites/{id}/claim` | The monthly contractor claim (`?month=YYYY-MM`, default the latest) with the Lead RTO's decisions |
| POST | `/api/sites/{id}/claim/{month}/review` | Recommend or question the claim: `{ "author", "decision": "recommended" \| "questioned", "reason" }`; the Lead RTOs are messaged on Telegram |
| POST | `/api/sites/{id}/uploads` | Add a photo from the dashboard (form: `file`, `author`, optional `flag_id`, `zone_id`, `drawing_ref`, `note`) |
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
