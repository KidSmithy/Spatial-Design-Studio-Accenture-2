import os
from pathlib import Path
from typing import List

from pydantic import BaseModel
from pydantic_settings import BaseSettings
from dotenv import load_dotenv

# Resolve project paths
BACKEND_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BACKEND_DIR.parent

# Load .env from project root or backend dir
env_path = PROJECT_ROOT / ".env"
if env_path.exists():
    load_dotenv(dotenv_path=env_path)
else:
    load_dotenv()


class CameraConfig(BaseModel):
    """One camera feed. Cameras carry equal weight; order only decides display order."""
    id: str
    label: str
    path: Path


class Settings(BaseSettings):
    APP_NAME: str = "Civil Construction Site Clearance Synthesis Platform"
    APP_VERSION: str = "1.0.0"
    DEBUG: bool = True

    # Filesystem Paths
    PROJECT_ROOT: Path = PROJECT_ROOT
    BACKEND_DIR: Path = BACKEND_DIR
    DATA_DIR: Path = BACKEND_DIR / "data"
    MEDIA_DIR: Path = BACKEND_DIR / "media"
    CLIPS_DIR: Path = BACKEND_DIR / "media" / "clips"
    FRAMES_DIR: Path = BACKEND_DIR / "media" / "frames"
    CLOCKS_DIR: Path = BACKEND_DIR / "data" / "clocks"
    TIMELINE_DIR: Path = BACKEND_DIR / "data" / "timeline"
    BASELINES_DIR: Path = BACKEND_DIR / "media" / "baselines"
    BASELINES_FILE: Path = BACKEND_DIR / "data" / "baselines.json"

    # Camera feeds. Dates, coverage and gaps are read from the footage itself, not set here.
    CAMERAS: List[CameraConfig] = [
        CameraConfig(id="cam1", label="Camera 1", path=PROJECT_ROOT / "video1.mp4"),
        CameraConfig(id="cam2", label="Camera 2", path=PROJECT_ROOT / "video2.mp4"),
    ]

    # Output media
    CLIP_FRAMES: int = 165          # frames per investigation clip (5.5 s at 30 fps)
    JPEG_QUALITY: int = 95
    VIDEO_CODEC: str = "mp4v"

    # Locating a moment in the footage by its burned-in timestamp
    REFERENCE_TIME: str = "12:00"   # time of day sampled for each calendar date (HH:MM)
    LOCATE_TOLERANCE_MINUTES: float = 15.0
    LOCATE_MAX_STEPS: int = 40
    CLOCK_READ_ATTEMPTS: int = 3    # re-reads allowed for a timestamp reading that fails validation
    CLOCK_NEIGHBOUR_TRIES: int = 6  # neighbouring frames tried when a frame cannot be read reliably
    MILESTONE_INTERVAL_DAYS: int = 7
    MONTH_COMPARISON_DAYS: int = 28  # "last month" reference: the latest usable frame at least this many days back
    MAX_BASELINE_UPLOAD_BYTES: int = 20 * 1024 * 1024

    # Agent & AI Engine
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
    GEMINI_MODEL: str = "gemini-3.8-flash"
    DISPARITY_THRESHOLD: float = 15.0

    # Timeline build (backend/build_timeline.py): throttle and retry for model rate limits
    BUILD_MIN_CALL_INTERVAL_SECONDS: float = 3.0
    BUILD_MAX_ATTEMPTS: int = 6
    BUILD_BACKOFF_BASE_SECONDS: float = 2.0
    BUILD_BACKOFF_MAX_SECONDS: float = 60.0

    class Config:
        env_file = ".env"
        extra = "allow"


settings = Settings()

# Ensure media storage directories exist
settings.MEDIA_DIR.mkdir(parents=True, exist_ok=True)
settings.CLIPS_DIR.mkdir(parents=True, exist_ok=True)
settings.FRAMES_DIR.mkdir(parents=True, exist_ok=True)
settings.BASELINES_DIR.mkdir(parents=True, exist_ok=True)
