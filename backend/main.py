import sys
from pathlib import Path
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

# Ensure module path resolution for both project root and backend directory runs
BACKEND_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BACKEND_DIR.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from backend.config import settings
from backend.routers import kpi_router, timeline_router, investigate_router, clips_router, insights_router, chat_router, baseline_router
from backend.services.timeline_service import TimelineNotBuilt
from backend.services.week_store import TimelineCacheError


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Ensure media directories exist
    settings.MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    settings.CLIPS_DIR.mkdir(parents=True, exist_ok=True)
    settings.FRAMES_DIR.mkdir(parents=True, exist_ok=True)
    settings.BASELINES_DIR.mkdir(parents=True, exist_ok=True)
    yield


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="Decoupled civil construction site clearance synthesis platform backend",
    lifespan=lifespan
)

@app.exception_handler(TimelineNotBuilt)
async def timeline_not_built_handler(request, exc: TimelineNotBuilt):
    return JSONResponse(status_code=503, content={"detail": str(exc)})


@app.exception_handler(TimelineCacheError)
async def timeline_cache_error_handler(request, exc: TimelineCacheError):
    return JSONResponse(status_code=500, content={"detail": str(exc)})


# Enable CORS for frontend SPA (port 5173 / all origins in development)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount static media for 5.5s MP4 video streaming and JPEG-95 milestone keyframes
app.mount("/media", StaticFiles(directory=str(settings.MEDIA_DIR)), name="media")

# Register REST API routers
app.include_router(kpi_router, prefix="/api", tags=["kpi"])
app.include_router(timeline_router, prefix="/api", tags=["timeline"])
app.include_router(investigate_router, prefix="/api", tags=["investigate"])
app.include_router(clips_router, prefix="/api", tags=["clips"])
app.include_router(insights_router, prefix="/api", tags=["insights"])
app.include_router(chat_router, prefix="/api", tags=["chat"])
app.include_router(baseline_router, prefix="/api", tags=["baseline"])


@app.get("/", summary="Root Health Check")
def read_root():
    return {
        "service": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "status": "ONLINE",
        "endpoints": {
            "kpi": "/api/kpi",
            "timeline": "/api/timeline",
            "investigate": "/api/investigate",
            "media": "/media"
        }
    }


@app.get("/health", summary="Health Probe")
def health_check():
    return {
        "status": "HEALTHY",
        "cameras": {c.id: c.path.exists() for c in settings.CAMERAS},
        "gemini_configured": bool(settings.GEMINI_API_KEY)
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("backend.main:app", host="0.0.0.0", port=8000, reload=True)
