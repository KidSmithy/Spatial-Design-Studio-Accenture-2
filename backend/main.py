import sys
from pathlib import Path
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse

# Ensure module path resolution for both project root and backend directory runs
BACKEND_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BACKEND_DIR.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from backend.config import settings
from backend.routers import kpi_router, timeline_router, clips_router, insights_router, baseline_router, sites_router, telegram_router, volumetrics_router
from starlette.background import BackgroundTask

from backend.services import media_store
from backend.services.cloud import missing_settings, require_settings
from backend.services.timeline_service import TimelineNotBuilt
from backend.services.volumetric_service import VolumetricsNotBuilt
from backend.services.week_store import TimelineCacheError


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Supabase and Google Cloud Storage are required: refuse to start if a setting is missing
    require_settings()
    # The scratch folder only holds temporary working copies; start it empty
    media_store.clear_scratch()
    # Hosted mode: run the Telegram bot inside this server, fed by POST /telegram/webhook/{secret}.
    # Locally the bot runs on its own with `python -m backend.telegram_bot.run_polling` instead.
    app.state.telegram_app = None
    if settings.TELEGRAM_BOT_TOKEN and settings.TELEGRAM_WEBHOOK_SECRET and settings.PUBLIC_BASE_URL:
        from backend.telegram_bot.app import BotRuntime
        app.state.telegram_app = BotRuntime(settings.TELEGRAM_BOT_TOKEN, webhook=True)
        await app.state.telegram_app.start()
    yield
    if app.state.telegram_app is not None:
        await app.state.telegram_app.stop()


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


@app.exception_handler(VolumetricsNotBuilt)
async def volumetrics_not_built_handler(request, exc: VolumetricsNotBuilt):
    return JSONResponse(status_code=503, content={"detail": str(exc)})


# Enable CORS for frontend SPA (port 5173 / all origins in development)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serve 5.5s MP4 clips and JPEG-95 milestone keyframes from the bucket. The file is downloaded to the
# scratch folder, sent, and removed again once the response has been sent.
@app.get("/media/{file_path:path}", include_in_schema=False)
def serve_media(file_path: str):
    root = settings.SCRATCH_DIR.resolve()
    target = (root / file_path).resolve()
    if root not in target.parents:
        raise HTTPException(status_code=404, detail="Not found")
    if not media_store.ensure_local(target):
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(target, background=BackgroundTask(target.unlink, missing_ok=True))

# Register REST API routers
app.include_router(kpi_router, prefix="/api", tags=["kpi"])
app.include_router(timeline_router, prefix="/api", tags=["timeline"])
app.include_router(clips_router, prefix="/api", tags=["clips"])
app.include_router(insights_router, prefix="/api", tags=["insights"])
app.include_router(baseline_router, prefix="/api", tags=["baseline"])
app.include_router(sites_router, prefix="/api", tags=["sites"])
app.include_router(volumetrics_router, prefix="/api", tags=["volumetrics"])
app.include_router(telegram_router, tags=["telegram"])


@app.get("/", summary="Root Health Check")
def read_root():
    return {
        "service": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "status": "ONLINE",
        "endpoints": {
            "kpi": "/api/kpi",
            "timeline": "/api/timeline",
            "media": "/media"
        }
    }


@app.get("/health", summary="Health Probe")
def health_check():
    from backend.services.cloud import gcs_bucket
    def camera_status(c):
        if c.path.exists():
            return "local"
        try:
            return "in_gcs" if c.gcs_key and gcs_bucket().blob(c.gcs_key).exists() else "missing"
        except Exception:
            return "unknown"

    return {
        "status": "HEALTHY",
        "cameras": {c.id: camera_status(c) for c in settings.get_all_cameras()},
        "gemini_configured": bool(settings.GEMINI_API_KEY),
        "cloud_settings_missing": missing_settings(),
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("backend.main:app", host="0.0.0.0", port=8000, reload=True)
