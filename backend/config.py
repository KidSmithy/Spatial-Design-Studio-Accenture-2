from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, List, Optional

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


class ZoneConfig(BaseModel):
    """Configuration for a specific demolition project/zone."""
    id: str
    name: str
    description: str
    video_filename: str
    start_date: str          # YYYY-MM-DD
    end_date: str            # YYYY-MM-DD
    active_start_sec: float  # Start of active demolition footage (skipping title)
    active_end_sec: float    # End of active demolition footage (skipping outro)
    milestone_interval_days: int = 7

    @property
    def video_path(self) -> Path:
        primary = PROJECT_ROOT / self.video_filename
        if primary.exists():
            return primary
        # Fallback to alternate/original YouTube filenames if present
        fallbacks = {
            "cambridge": ["*[Cc]ambridge*.mp4", "*VkA5Fi1W3T4*.mp4"],
            "spidle": ["*[Ss]pidle*.mp4", "*xCbJcuo0Fp4*.mp4"],
            "civil": ["video1.mp4"],
        }
        for pattern in fallbacks.get(self.id, []):
            matches = list(PROJECT_ROOT.glob(pattern))
            if matches:
                return matches[0]
        return primary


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

    # Demolition & Clearance Project Sites
    ZONES: dict[str, ZoneConfig] = {
        "civil": ZoneConfig(
            id="civil",
            name="Civil Clearance & Earthworks",
            description="Civil site clearance and earthworks from dual fixed cameras (October 2025 – October 2026)",
            video_filename="video1.mp4",
            start_date="2025-10-08",
            end_date="2026-10-21",
            active_start_sec=0.0,
            active_end_sec=0.0,
            milestone_interval_days=7,
        ),
        "spidle": ZoneConfig(
            id="spidle",
            name="Spidle Hall Demolition",
            description="Auburn University Human Sciences Spidle Hall full demolition (October – November 2025)",
            video_filename="spidle_hall.mp4",
            start_date="2025-10-01",
            end_date="2025-11-13",
            active_start_sec=5.0,
            active_end_sec=56.5,
            milestone_interval_days=7,
        ),
        "cambridge": ZoneConfig(
            id="cambridge",
            name="Cambridge Hall Demolition",
            description="Auburn University Cambridge Residence Hall demolition (January – March 2026)",
            video_filename="cambridge_hall.mp4",
            start_date="2026-01-01",
            end_date="2026-03-31",
            active_start_sec=5.5,
            active_end_sec=78.5,
            milestone_interval_days=7,
        ),
    }

    def get_zone(self, zone_id: Optional[str] = None) -> ZoneConfig:
        key = (zone_id or "civil").strip().lower()
        if key in self.ZONES:
            return self.ZONES[key]
        return self.ZONES["civil"]

    def get_timeline_dir(self, zone_id: Optional[str] = None) -> Path:
        zone = self.get_zone(zone_id)
        if zone.id == "civil":
            return self.TIMELINE_DIR
        tdir = self.DATA_DIR / f"timeline_{zone.id}"
        tdir.mkdir(parents=True, exist_ok=True)
        return tdir

    def get_clips_dir(self, zone_id: Optional[str] = None) -> Path:
        zone = self.get_zone(zone_id)
        cdir = self.MEDIA_DIR / "clips" / zone.id
        cdir.mkdir(parents=True, exist_ok=True)
        return cdir

    def get_frames_dir(self, zone_id: Optional[str] = None) -> Path:
        zone = self.get_zone(zone_id)
        fdir = self.MEDIA_DIR / "frames" / zone.id
        fdir.mkdir(parents=True, exist_ok=True)
        return fdir

    # Camera feeds. Dates, coverage and gaps are read from the footage itself, not set here.
    CAMERAS: List[CameraConfig] = [
        CameraConfig(id="cam1", label="Camera 1", path=PROJECT_ROOT / "video1.mp4"),
        CameraConfig(id="cam2", label="Camera 2", path=PROJECT_ROOT / "video2.mp4"),
    ]

    def get_cameras(self, zone_id: Optional[str] = None) -> List[CameraConfig]:
        zone = self.get_zone(zone_id)
        if zone.id == "civil":
            return self.CAMERAS
        elif zone.id == "spidle":
            return [
                CameraConfig(
                    id="spidle_cam",
                    label="Spidle Hall Demolition Camera",
                    path=zone.video_path,
                )
            ]
        elif zone.id == "cambridge":
            return [
                CameraConfig(
                    id="cambridge_cam",
                    label="Cambridge Hall Demolition Camera",
                    path=zone.video_path,
                )
            ]
        return self.CAMERAS

    def get_all_cameras(self) -> List[CameraConfig]:
        all_cams: List[CameraConfig] = []
        for zid in self.ZONES:
            for cam in self.get_cameras(zid):
                if not any(existing.id == cam.id for existing in all_cams):
                    all_cams.append(cam)
        return all_cams

    def get_camera_zone(self, camera_id: str) -> Optional[str]:
        for zid in self.ZONES:
            if any(cam.id == camera_id for cam in self.get_cameras(zid)):
                return zid
        return None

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

    # Storage. "local" keeps every record and image on this machine. "supabase" keeps records in
    # Supabase Postgres and images/clips in a Google Cloud Storage bucket (see backend/services/cloud.py).
    STORAGE_BACKEND: str = os.getenv("STORAGE_BACKEND", "local").strip().lower()
    SUPABASE_URL: str = os.getenv("SUPABASE_URL", "")
    SUPABASE_SERVICE_KEY: str = os.getenv("SUPABASE_SERVICE_KEY", "")
    GCS_BUCKET: str = os.getenv("GCS_BUCKET", "")
    GCP_PROJECT_ID: str = os.getenv("GCP_PROJECT_ID", "")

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

if settings.GEMINI_API_KEY:
    os.environ["GEMINI_API_KEY"] = settings.GEMINI_API_KEY
    os.environ["GOOGLE_API_KEY"] = settings.GEMINI_API_KEY

# Ensure media storage directories exist
settings.MEDIA_DIR.mkdir(parents=True, exist_ok=True)
settings.CLIPS_DIR.mkdir(parents=True, exist_ok=True)
settings.FRAMES_DIR.mkdir(parents=True, exist_ok=True)
settings.BASELINES_DIR.mkdir(parents=True, exist_ok=True)
