# Spatial Design Studio: Site Clearance Synthesis Platform

Tracks civil construction site-clearance progress from multiple fixed cameras. Every number comes from a Google ADK
vision measurement of a real frame, or is derived from the footage's own burned-in timestamps. If something cannot
be measured, the API returns an error and the UI shows it. Nothing is substituted or smoothed.

## Features

- **Weekly timeline**: stored milestones with progress %, surface scraping %, boxed trees and a per-camera breakdown.
- **Progress since baseline**: each camera is measured against its own baseline frame (0% is how it first saw the site,
  100% means everything not cleared then is now cleared). Each week also gets a written comparison with the previous
  week and the previous month, and any drop in progress comes with an explanation.
- **Baseline page**: view each camera's baseline, upload a different one, and rebuild the timeline from the browser.
- **KPI ribbon**: overall progress, scraping, trees boxed, camera agreement, project duration.
- **Live investigation**: pick any date and get keyframes, clips, machinery/people analysis and an arbiter's reasoning.
- **Multi-camera verdicts**: `SINGLE_SOURCE`, `CONCURRENT_AGREEMENT` or `DISPUTE`, with mean and min-max range.
- **Timestamp-based frame lookup**: frames are found by reading the date-time overlay, with no frame-rate assumptions.

## Stack

| Layer | Technology |
|---|---|
| Frontend | React 18, Vite, Tailwind CSS |
| Backend | FastAPI, Uvicorn, Pydantic |
| Vision / agents | Google ADK, Gemini (`google-genai`) |
| Video | OpenCV, Pillow |

## Prerequisites

- Python 3.11+
- Node.js 18+
- A Gemini API key
- Source videos placed directly in the project root directory:
  - `video1.mp4` (Camera 1)
  - `video2.mp4` (Camera 2)
  *(Configured under `CAMERAS` in `backend/config.py`)*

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

Create a `.env` file in the project root:

```
GEMINI_API_KEY=your-key-here
```

Do not commit `.env`.

## Running

1. **Build the timeline** (calls the model, one JSON file per week):

   ```powershell
   python -m backend.build_timeline                  # build all milestones; resumes if interrupted
   python -m backend.build_timeline --weeks 3        # trial run of the first 3 milestones
   python -m backend.build_timeline --fresh          # measure every week again and replace the stored timeline
   python -m backend.build_timeline --fresh --weeks 6  # same, first 6 weeks only (trial)
   ```

   `--fresh` is the one to use after changing a baseline, the prompts or the model. It writes the new weeks to
   `backend/data/timeline_rebuild/` and swaps them in only when every week succeeds, so a failed or cancelled run
   leaves the current timeline untouched. The previous timeline is kept as `backend/data/timeline_backup/` (one
   generation). With `--weeks`, only that many weeks are swapped in, and the dashboard reports the timeline as
   incomplete until a full build is done. Uploaded baselines, saved frames and the clock cache are not touched.

   You can also rebuild from the browser: open the **Baseline** tab, then **Rebuild all weeks**. It runs the same
   `--fresh` rebuild in the background with a progress bar and a Cancel button.

2. **Start the backend** (port 8000):

   ```powershell
   uvicorn backend.main:app --reload --port 8000
   ```

3. **Start the frontend** (port 5173, proxies `/api` and `/media` to the backend):

   ```powershell
   cd frontend
   npm run dev
   ```

Open http://localhost:5173.

`GET /api/timeline` and `GET /api/kpi` return 503 until the timeline is fully built.

## API

| Method | Path | Description |
|---|---|---|
| GET | `/api/timeline` | Stored weekly milestones (no model calls) |
| GET | `/api/kpi` | KPIs derived from stored milestones (no model calls) |
| POST | `/api/investigate` | Live analysis of a date: `{ "date": "YYYY-MM-DD", "query": "..." }` |
| GET | `/api/insights`, `/api/insights/narrative` | Period stats, events and AI briefing. `compare=week\|month` picks the comparison shown |
| GET | `/api/baselines` | Each camera's baseline image and whether a rebuild is needed |
| POST | `/api/baselines/{camera_id}` | Upload a baseline: image as the raw request body, `?anchor_percent=0` |
| DELETE | `/api/baselines/{camera_id}` | Remove an uploaded baseline (back to the first usable frame in the footage) |
| GET | `/api/rebuild` | Progress of the timeline rebuild |
| POST | `/api/rebuild` | Start a full rebuild in the background (`?weeks=N` for a trial) |
| POST | `/api/rebuild/cancel` | Stop a running rebuild; the current timeline is left as it was |
| GET | `/media/...` | Keyframes, clips and baseline images |

Errors are returned as `{"detail": "<message>"}`: 400 (unparseable date), 422 (no footage or no usable reading),
503 (model failure or timeline not built), 500 (other, such as a missing video).

## Configuration

Settings live in `backend/config.py`. The main ones:

| Setting | Purpose |
|---|---|
| `CAMERAS` | Camera id, label and video path |
| `REFERENCE_TIME` | Time of day sampled for each date (default `12:00`) |
| `LOCATE_TOLERANCE_MINUTES` | Max distance from the reference time to count as footage for a date |
| `DISPARITY_THRESHOLD` | Camera spread above which a milestone is a `DISPUTE`, and above which the cameras re-check once against each other |
| `MONTH_COMPARISON_DAYS` | How far back the "previous month" comparison frame must be (default 28) |
| `GEMINI_MODEL` | Model used for measurements |
| `BUILD_*` | Throttling and retry behaviour when building the timeline |

## Project layout

```
Spatial-Design-Studio-Accenture-2/
├── video1.mp4          # Source video for Camera 1 (root level)
├── video2.mp4          # Source video for Camera 2 (root level)
├── .env                # Gemini API key
├── backend/
│   main.py  config.py  build_timeline.py
│   agents/             ADK agents and tools
│   models/             Pydantic schemas
│   routers/            kpi, timeline, investigate, insights, clips, chat, baseline
│   services/           video clock, footage, video, agent, progress, reference frames, baselines, rebuild job, timeline, storage, calendar
│   data/               clock probe cache, stored timeline (plus timeline_backup after a rebuild), uploaded-baseline index
└── frontend/src/       App.jsx, api.js, components/
```

## Notes

- Measurements are noisy (about ±5 points between runs on the same frame) and are reported as measured.
- There is no automated test suite. Behaviour was checked against the real videos and the Gemini API.
- See `PROJECT.md` for the detailed rules, verdict logic and response contracts.
