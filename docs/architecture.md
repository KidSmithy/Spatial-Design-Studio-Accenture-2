# Architecture

Tracks construction progress for four sites from fixed-camera footage and 3D/optical geometry. Every number shown
is either measured from a real frame or derived from stored geometry or footage timestamps. When something cannot
be measured, the API returns an error and the UI shows it; nothing is substituted.

> Last checked against the code: `backend/main.py`, `backend/routers/`, `backend/services/` and `backend/config.py`.

## Sites (zones)

Defined in `ZONES` in `backend/config.py`. Zone ids are used in every `?zone=` query parameter.

| Zone id | Site | Type | Source footage |
|---|---|---|---|
| `civil` | Civil Clearance & Earthworks (Zone 1) | Groundworks, dual camera | `video1_groundwork.mp4` + second camera |
| `spidle` | Spidle Hall Demolition | Demolition, single camera | `spidle_hall.mp4` |
| `cambridge` | Cambridge Hall Demolition | Demolition, single camera | `cambridge_hall.mp4` |
| `huntington` | Huntington Apartments Civil Substructure (Zone 4) | Groundworks, optical DEM | `huntington.mp4` |

## Architecture
```
[Browser] ──(5173)──► [React 18 + Vite + Tailwind SPA]
                         │ Vite proxy: /api, /media
                         ▼ (8000)
                      [FastAPI backend: backend/main.py]
   /api/kpi, /api/timeline, /api/insights, /api/sites/...   read stored weekly records (no model call)
   /api/insights/narrative, /api/volumetrics/chat           Gemini calls
   /api/baselines, /api/rebuild                             baseline images and timeline rebuilds
   /api/clip                                                playable clip of one camera (no model call)
   /media/...                                               keyframes, clips, baselines and 3D models from the bucket
   /telegram/webhook/{secret}                               Telegram bot updates
        │
        ├── Supabase Postgres   weekly records, clocks, baselines index, sites, payments, flags, audit log
        ├── Google Cloud Storage  keyframes, clips, baseline images, .glb models
        ├── OpenCV / ffmpeg      keyframes and clips at native resolution (scratch folder, outside the repo)
        └── Gemini (google-genai, direct calls)
              backend/services/llm_client.py   the single wrapper for structured and free-text Gemini calls
              vision_service.py                timestamp reading and per-frame scene observations
              narrative_service.py             period briefings from stored facts
```

There is no ADK agent layer. Decisions that affect progress numbers and verdicts are deterministic code
(`agent_service.py`, `geometry_service.py`, `confidence_service.py`, `payment_service.py`). The model only reads
timestamps, describes frames and writes text; it never supplies a percentage that the code could compute.
Replies from the model go through `format_guardrail.py` with one automatic repair pass.

## Rules
- **No frame-rate or frames-per-day assumptions.** The videos are irregular time-lapses. A frame is located by
  reading its burned-in timestamp (`backend/services/video_clock.py`): bracket, interpolate, read, repeat. Probes
  are cached in the Supabase `clock_states` table (one row per camera). A reading is accepted only if it parses with the camera's
  format and does not go backwards relative to neighbouring probes; rejected readings are logged and re-read, an
  unreadable frame is skipped for a neighbour, and every chosen frame is confirmed by a second read.
- **Dates and gaps come from the footage.** The timeline range and the weekly milestone dates are derived from each
  camera's first and last timestamps. A camera with no frame within `LOCATE_TOLERANCE_MINUTES` of the reference
  time (`REFERENCE_TIME`) on a date has no footage for that date.
- **All cameras carry equal weight.** A reading is excluded only for its own evidence: `NO_FOOTAGE`, `OCCLUDED`
  (foreground objects hide about a quarter or more of the ground) or `SITE_NOT_IN_VIEW`. The rest are averaged.
  Verdicts: `SINGLE_SOURCE` (one reading left), `CONCURRENT_AGREEMENT`, `DISPUTE` (spread above
  `DISPARITY_THRESHOLD`; the mean and the min-max range are both reported). If every camera is excluded the
  milestone is an error.
- **Cameras and zones are configured in `backend/config.py`** (`ZONES`, and `CameraConfig` per camera: id, label, video path).
- **Measurements are noisy** (about ±5 points between runs on the same frame). They are reported as measured, never smoothed.

## Errors
| Status | Meaning |
|---|---|
| 400 | Date could not be parsed |
| 422 | No footage for the date, or no usable camera reading |
| 503 | Model call failure, or `/api/timeline` / `/api/kpi` before the timeline is fully built |
| 500 | Anything else (for example a missing source video) |

All error bodies are `{"detail": "<message>"}`.

## Building the timeline
```
python -m backend.build_timeline --site all          # every zone
python -m backend.build_timeline --site spidle       # one zone: civil | spidle | cambridge | huntington
python -m backend.build_timeline --site spidle --weeks 3   # trial run
```
Model calls are throttled (`BUILD_MIN_CALL_INTERVAL_SECONDS`). 429 / RESOURCE_EXHAUSTED and transient 503 are
retried with exponential backoff and jitter (`BUILD_MAX_ATTEMPTS`); every other error stops the run. Each finished week
is saved before the next starts. Records are rows in Supabase, behind the week store in
`backend/services/week_store.py` (`week_records` / `timeline_manifests`); clocks, uploaded baselines and AI briefings are Supabase
tables too, and frames/clips live only in a Google Cloud Storage bucket, handled by `backend/services/media_store.py`
with a temporary scratch folder outside the repository. Progress is measured against each camera's baseline (its first
usable frame, or an image uploaded on the Baseline page), so rebuild after changing a baseline. The Baseline page in the
UI runs the same rebuild (`POST /api/rebuild`). See the README, "Cloud storage".

## API
The endpoint list, with parameters, is in the README ("API"). FastAPI also serves interactive docs at `/docs` while the
backend is running. Response models are in `backend/models/schemas.py`.

## Code layout
```
backend/
  main.py  config.py  build_timeline.py
  models/schemas.py             Pydantic models and verdict / exclusion constants
  routers/                      kpi, timeline, clips, insights, baseline, sites, volumetrics, telegram
  services/
    llm_client.py               every Gemini call goes through here
    vision_service.py           timestamp reading and scene observations
    narrative_service.py        AI briefings
    format_guardrail.py         checks and repairs model text
    video_clock.py              timestamp-based frame locator and probe cache
    footage_service.py          timeline range, milestone dates, per-camera locate
    video_service.py  clip_service.py   keyframes and clips
    zone_service.py             per-zone calibration, extraction and timeline measurement
    agent_service.py            combining readings, verdict rules (deterministic)
    geometry_service.py  volumetric_service.py   3D / optical DEM metrics
    confidence_service.py  anomaly_service.py  flag_service.py  payment_service.py
    summary_service.py  insights_service.py  timeline_service.py
    week_store.py  site_store.py  baseline_store.py  media_store.py  cloud.py
    calendar_service.py  reference_frames.py  rebuild_job.py  progress_service.py
  telegram_bot/                 site query and flag bot
  scripts/                      one-off seeding and ingest scripts
frontend/src/                   App.jsx  api.js  routes/  components/  constants/
tests/                          unit tests for the services listed above
```

## Verification
Automated unit tests live in `tests/` (see the README, "Running tests"). They cover the deterministic services:
anomaly detection, bot logic, confidence, domain insights, format guardrail, geometry, payments and the sites API.
Anything that calls Gemini or reads the real videos is checked by hand against the real footage.
