# Project: Civil Construction Site Clearance Synthesis Platform

Tracks site-clearance progress from multiple fixed cameras. Every number shown comes from a Google ADK
vision measurement of a real frame, or is derived from the footage's own timestamps. When something cannot
be measured, the API returns an error and the UI shows it; nothing is substituted.

## Architecture
```
[Browser] ──(5173)──► [React 18 + Vite + Tailwind SPA]
                         │ Vite proxy: /api, /media
                         ▼ (8000)
                      [FastAPI backend]
   GET  /api/timeline    stored weekly milestones (no model calls)
   GET  /api/kpi         KPIs derived from the stored milestones (no model calls)
   POST /api/investigate live analysis of any date (model calls)
   /media                keyframes and clips
        │
        ├── VideoClock (per camera)   finds frames by the timestamp burned into the picture
        ├── OpenCV                    keyframes and clips at native resolution
        └── Google ADK (backend/agents/adk_arbiter.py, the only module that calls a model)
              ├── TimestampReader        reads the date-time overlay of a frame
              ├── FrameMeasurer          clearance %, scraping %, boxed trees, site in view, view obstructed
              ├── ForensicVisionAnalyst  machinery, people, summary (investigations only)
              └── DisputeArbiter         writes the reasoning for a verdict
```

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
- **Cameras are configured in `backend/config.py` (`CAMERAS`)**: id, label, video path.
- **Measurements are noisy** (about ±5 points between runs on the same frame). They are reported as measured, never smoothed.

## Errors
| Status | Meaning |
|---|---|
| 400 | Date could not be parsed |
| 422 | No footage for the date, or no usable camera reading |
| 503 | Model/ADK failure, or `/api/timeline` / `/api/kpi` before the timeline is fully built |
| 500 | Anything else (for example a missing source video) |

All error bodies are `{"detail": "<message>"}`.

## Building the timeline
```
python -m backend.build_timeline            # all milestones (resumable)
python -m backend.build_timeline --weeks 3  # trial run
python -m backend.build_timeline --fresh    # measure every week again, write only when all succeed
```
`--fresh` holds the new weeks in memory and writes them to Supabase only if every week succeeds; it then deletes the
old week rows that were not rewritten. If any week fails, the stored rows are left untouched (the measurements of that run are lost, so the
model calls are repeated next time). The Baseline page in the UI runs the same rebuild.
Progress is measured against each camera's baseline (its first usable frame, or an image uploaded on the Baseline page),
so rebuild after changing a baseline.
Model calls are throttled (`BUILD_MIN_CALL_INTERVAL_SECONDS`). 429 / RESOURCE_EXHAUSTED and transient 503 are
retried with exponential backoff and jitter (`BUILD_MAX_ATTEMPTS`); every other error stops the run. Each finished week
is saved before the next starts (except during `--fresh`, see above). Records are rows in Supabase, behind the
`SupabaseWeekStore` class (`week_records` / `timeline_manifests`); clocks, uploaded baselines and AI briefings are Supabase
tables too, and frames/clips live only in a Google Cloud Storage bucket, handled by `backend/services/media_store.py`
with a temporary scratch folder outside the repository. See the README, "Cloud storage".

## Interface Contracts

#### GET `/api/kpi`
`overall_clearance_percent`, `surface_scraping_pct`, `total_trees_boxed` (highest count visible in any one included frame, a
lower bound), `perspective_agreement_percent` (null if no milestone had two usable cameras), `weeks_measured`,
`latest_milestone_date`, `timeline_start`, `timeline_end`, `total_project_days`, and `cameras[]`:
`camera_id`, `camera_label`, `first_timestamp`, `last_timestamp`, `milestones_with_footage`, `milestones_without_footage[]`.

#### GET `/api/timeline`
`total_weeks`, `start_date`, `end_date`, and `milestones[]`: `week`, `date`, `clearance_percent` (mean),
`clearance_min_pct`, `clearance_max_pct`, `spread_pct`, `surface_scraped_pct`, `trees_boxed`, `verdict`, `notes`, and
`cameras[]`: `camera_id`, `camera_label`, `status` (ACTIVE | NO_FOOTAGE), `included`, `exclusion_code`,
`exclusion_detail`, `timestamp`, `frame_url`, `clearance_pct`, `surface_scraped_pct`, `boxed_trees_visible`,
`occlusion_observed`, `evidence`.

#### POST `/api/investigate`
Request `{ "date": "YYYY-MM-DD", "query": "..." }`. Response: `date`, `verdict`, `arbiter_reasoning`,
`clearance_percent`, `clearance_min_pct`, `clearance_max_pct`, `spread_pct`, and `cameras[]`: the same status and
exclusion fields as above plus `video_url`, `duration_seconds`, `resolution`, `measurement` and `machinery_analysis`.

## Code layout
```
backend/
  main.py  config.py  build_timeline.py
  agents/adk_arbiter.py        all ADK agents
  agents/adk_tools.py          ROI and timestamp crop helpers
  models/schemas.py
  routers/{kpi,timeline,investigate}.py
  services/
    video_clock.py             timestamp-based frame locator and probe cache
    footage_service.py         timeline range, milestone dates, per-camera locate
    video_service.py           keyframes and clips
    agent_service.py           combining readings, verdict rules
    timeline_service.py        timeline and KPIs from stored weeks
    week_store.py              storage for weeks and manifest
    calendar_service.py        date parsing, reference moment
  data/clocks/  data/timeline/
frontend/src/  App.jsx  api.js  components/{Header,KpiRibbon,VelocityCurve,DualViewport,ForensicSeeker,ErrorBox}.jsx
```

## Verification
There is no automated test suite. Behaviour was checked against the real videos and the real Gemini API: timestamp
reading on frames read by eye, the failure statuses above on a running server, stored frames and timestamps against
the images, and the UI in a browser with the backend up, building, and stopped.
