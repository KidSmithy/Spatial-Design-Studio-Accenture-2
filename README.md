# Spatial Design Studio: Site Clearance Synthesis Platform

Tracks civil construction site-clearance progress from multiple fixed cameras. Every number comes from a Google ADK
vision measurement of a real frame, or is derived from the footage's own burned-in timestamps. If something cannot
be measured, the API returns an error and the UI shows it. Nothing is substituted or smoothed.

## Features

- **Weekly timeline**: stored milestones with clearance %, surface scraping %, boxed trees and a per-camera breakdown.
- **KPI ribbon**: overall clearance, scraping, trees boxed, camera agreement, project duration.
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
- Source videos `video1.mp4` and `video2.mp4` in the project root (see `CAMERAS` in `backend/config.py`)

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

1. **Build the timeline** (calls the model, resumable, one JSON file per week):

   ```powershell
   python -m backend.build_timeline            # all milestones
   python -m backend.build_timeline --weeks 3  # trial run
   ```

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
| GET | `/media/...` | Keyframes and clips |

Errors are returned as `{"detail": "<message>"}`: 400 (unparseable date), 422 (no footage or no usable reading),
503 (model failure or timeline not built), 500 (other, such as a missing video).

## Configuration

Settings live in `backend/config.py`. The main ones:

| Setting | Purpose |
|---|---|
| `CAMERAS` | Camera id, label and video path |
| `REFERENCE_TIME` | Time of day sampled for each date (default `12:00`) |
| `LOCATE_TOLERANCE_MINUTES` | Max distance from the reference time to count as footage for a date |
| `DISPARITY_THRESHOLD` | Camera spread above which a milestone is a `DISPUTE` |
| `GEMINI_MODEL` | Model used for measurements |
| `BUILD_*` | Throttling and retry behaviour when building the timeline |

## Project layout

```
backend/
  main.py  config.py  build_timeline.py
  agents/        ADK agents and tools
  models/        Pydantic schemas
  routers/       kpi, timeline, investigate
  services/      video clock, footage, video, agent, timeline, storage, calendar
  data/          clock probe cache and stored timeline
frontend/src/    App.jsx, api.js, components/
```

## Notes

- Measurements are noisy (about ±5 points between runs on the same frame) and are reported as measured.
- There is no automated test suite. Behaviour was checked against the real videos and the Gemini API.
- See `PROJECT.md` for the detailed rules, verdict logic and response contracts.
