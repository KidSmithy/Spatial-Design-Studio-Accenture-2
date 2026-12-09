# Original User Request

> **Superseded.** This document describes an earlier design of the project and no longer matches the code. It is kept for history only. For the current design see [docs/architecture.md](../architecture.md).

## Initial Request — 2026-10-29T05:02:04Z

Build an end-to-end, decoupled civil construction site clearance synthesis platform for a Lead Resident Technical Officer (RTO). The system processes two 1-year time-lapse video feeds (video1.mp4 and video2.mp4, Oct 2025 – Oct 2026) to track vegetation removal, tree containment boxing (TREEMOVER.COM), and surface asphalt scraping, reconcile multi-camera parallax and canopy occlusions, handle missing camera dates, and provide on-demand forensic daily investigations with embedded 5.5-second MP4 video playback.

Working directory: c:\Users\Rald999\Documents\GitHub\Spatial-Design-Studio-Accenture-2
Integrity mode: development

## Requirements

### R1. Decoupled Full-Stack Architecture
Split the codebase into two clean root directories:
- backend/: A FastAPI application serving REST endpoints (/api/kpi, /api/timeline, /api/investigate) and static media streaming (/media), integrated with Google ADK and OpenCV.
- frontend/: A modern, responsive React (Vite) + Tailwind CSS single-page application running at port 5173 with proxying to the backend at port 8000.

### R2. Date-Anchored Calendar Alignment & Missing Feed Handling
Frames must be indexed by true calendar dates (YYYY-MM-DD) parsed from on-screen OCR timestamps across the 1-year project timeline (October 2025 to October 2026):
- On concurrent dates: Run dual-perspective cross-camera reconciliation.
- On dates where Camera 2 is missing/offline (specifically the initial tree-boxing period of Oct 9–24, 2025, and subsequent gap days): The system must explicitly badge Camera 2 as FEED_OFFLINE_MISSING and designate Camera 1 as the authoritative ground truth without crashing or hallucinating.

### R3. Native 1280x720 Resolution Preservation (Zero Recompression Blur)
All milestone extractions and video clips must preserve 100% native 1280x720 resolution at high JPEG quality (95) to ensure fine details (such as the TREEMOVER.COM text, tree containment rings, timestamps, and perimeter silt fences) remain completely sharp for Gemini multimodal vision.

### R4. Google ADK Agentic Engine & Multi-Camera Parallax Arbiter
The backend must orchestrate an agent workflow using Google ADK and Gemini 3.8 Flash (GEMINI_API_KEY from .env):
- Cam1Analyst & Cam2Analyst: Extract zone-by-zone clearance %, tree boxing status, and surface scraping conditions.
- DisputeArbiter: Triggered whenever |Cam1 - Cam2| > 15% or visual occlusion is reported, adjudicating ground truth in favor of Cam 1's unobstructed elevated viewpoint when Cam 2 is occluded by roadside tree canopy foliage.

### R5. On-Demand Forensic Daily Seek with Embedded Video Player
Provide an on-demand investigation feature where the RTO selects any calendar date (e.g. 2025-10-14):
- The backend uses OpenCV to cut a 5.5-second MP4 video slice representing that day's shift (approx 5.5 seconds of video per real-world day).
- Gemini 3.8 Flash analyzes dynamic motion (active vs idle machinery, soil hauling, worker presence).
- The React frontend displays an embedded looping HTML5 video player alongside Gemini's forensic inspection findings.

---

## Acceptance Criteria

### Backend Verification
- [ ] backend/requirements.txt installs cleanly and uvicorn main:app --port 8000 boots without errors.
- [ ] GET /api/kpi returns a valid JSON response containing overall clearance %, total trees boxed, perspective agreement %, and active gap count.
- [ ] GET /api/timeline returns the sorted 52-week milestone list with ACTIVE vs FEED_OFFLINE_MISSING camera statuses.
- [ ] POST /api/investigate with { "date": "2025-10-14" } generates a valid 5.5-second MP4 video in backend/media/clips/ and returns a 200 JSON payload with dynamic machinery analysis and the video URL.
- [ ] Automated unit tests (python -m unittest backend/tests/test_backend.py) pass 100%.

### Frontend Verification
- [ ] frontend/ builds cleanly with npm run build with zero JSX or linting errors.
- [ ] The web interface displays:
  - Executive KPI Ribbon with clearance %, tree protection counters, and gap indicators.
  - Interactive 1-Year Clearance Velocity Curve (SVG / chart from Oct 2025 to Oct 2026).
  - Dual-Camera Viewport showing side-by-side Cam 1 vs Cam 2 frames with parallax arbiter badges.
  - On-Demand Forensic Daily Seeker with a date picker, query box, and playable HTML5 video player.
- [ ] Dates where Cam 2 was offline (Oct 9–24, 2025) visibly display the FEED_OFFLINE_MISSING badge in the UI.


## Follow-up — 2026-10-29T05:05:49Z

Note for the team: Python 3.12 is available at C:\Python312\python.exe, and Node.js v22.17.1 / npm 10.9.2 are in PATH. The user is also setting up a local venv with Python 3.12. Proceed with Phase 0 and milestone decomposition.
