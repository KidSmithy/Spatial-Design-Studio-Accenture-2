from __future__ import annotations

import os
import tempfile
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

# USE_SYSTEM_CERTS=1 makes every HTTPS client (Supabase, Telegram, Google) trust the operating
# system's certificate store instead of the bundled one. Needed on networks that inspect TLS
# (antivirus, company proxy), where the bundled list fails with CERTIFICATE_VERIFY_FAILED.
if os.getenv("USE_SYSTEM_CERTS", "").strip().lower() in ("1", "true", "yes"):
    import truststore
    truststore.inject_into_ssl()


class CameraConfig(BaseModel):
    """One camera feed. Cameras carry equal weight; order only decides display order."""
    id: str
    label: str
    path: Path
    gcs_key: str = ""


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
    # Payment defaults, used only the first time a site is written to the Supabase `sites` table
    # (backend/scripts/seed_supabase.py). After that the table is the source of truth and can be edited.
    use_case: str = "clearance"          # clearance | earthworks
    payment_unit: str = "m2"             # m2 (area cleared) | m3 (volume excavated, needs a depth)
    placeholder_area_m2: float           # NOT surveyed: a demo figure until a real area is entered
    placeholder_zone_count: int          # the site is split into this many equal placeholder zones

    @property
    def gcs_video_key(self) -> str:
        """GCS key for the source video, e.g. 'source_videos/spidle_hall.mp4'."""
        return f"source_videos/{self.video_filename}"

    @property
    def video_path(self) -> Path:
        return Path(tempfile.gettempdir()) / "spatial-design-studio-scratch" / "videos" / self.video_filename


class Settings(BaseSettings):
    APP_NAME: str = "Civil Construction Site Clearance Synthesis Platform"
    APP_VERSION: str = "1.0.0"
    DEBUG: bool = True

    # Filesystem Paths
    PROJECT_ROOT: Path = PROJECT_ROOT
    BACKEND_DIR: Path = BACKEND_DIR
    # Temporary working copies of keyframes, clips and baseline images. Outside the repository;
    # the bucket is the only lasting copy (see backend/services/media_store.py).
    SCRATCH_DIR: Path = Path(tempfile.gettempdir()) / "spatial-design-studio-scratch"
    CLIPS_DIR: Path = SCRATCH_DIR / "clips"
    FRAMES_DIR: Path = SCRATCH_DIR / "frames"
    BASELINES_DIR: Path = SCRATCH_DIR / "baselines"
    VIDEOS_DIR: Path = SCRATCH_DIR / "videos"

    # Demolition & Clearance Project Sites
    ZONES: dict[str, ZoneConfig] = {
        "civil": ZoneConfig(
            id="civil",
            name="Civil Clearance & Earthworks",
            description="Civil site clearance, earthworks & piling from dual fixed cameras (October 8 – December 4, 2025)",
            video_filename="video1_groundwork.mp4",
            start_date="2025-10-08",
            end_date="2025-12-04",
            active_start_sec=0.0,
            active_end_sec=0.0,
            milestone_interval_days=7,
            placeholder_area_m2=21_000.0,
            placeholder_zone_count=6,
        ),
        "spidle": ZoneConfig(
            id="spidle",
            name="Spidle Hall Demolition",
            description="The client's Human Sciences Spidle Hall full demolition (October – November 2025)",
            video_filename="spidle_hall.mp4",
            start_date="2025-10-01",
            end_date="2025-11-13",
            active_start_sec=5.0,
            active_end_sec=56.5,
            milestone_interval_days=7,
            placeholder_area_m2=3_000.0,
            placeholder_zone_count=5,
        ),
        "cambridge": ZoneConfig(
            id="cambridge",
            name="Cambridge Hall Demolition",
            description="The client's Cambridge Residence Hall demolition (January – March 2026)",
            video_filename="cambridge_hall.mp4",
            start_date="2026-01-01",
            end_date="2026-03-31",
            active_start_sec=5.5,
            active_end_sec=85.0,
            milestone_interval_days=7,
            placeholder_area_m2=5_000.0,
            placeholder_zone_count=5,
        ),
        "huntington": ZoneConfig(
            id="huntington",
            name="Huntington Apartments Civil Substructure",
            description="Huntington Apartments civil excavation, 3-tone soil strata progression, and concrete foundation slab (October 6 – December 15, 2026)",
            video_filename="huntington.mp4",
            start_date="2026-10-06",
            end_date="2026-12-15",
            active_start_sec=10.0,
            active_end_sec=70.0,
            milestone_interval_days=7,
            use_case="earthworks",
            payment_unit="m3",           # volume excavated: needs excavation_depth_m on the site row
            placeholder_area_m2=4_000.0,
            placeholder_zone_count=4,
        ),
    }

    def get_zone(self, zone_id: Optional[str] = None) -> ZoneConfig:
        key = (zone_id or "civil").strip().lower()
        if key in self.ZONES:
            return self.ZONES[key]
        return self.ZONES["civil"]

    def get_clips_dir(self, zone_id: Optional[str] = None) -> Path:
        zone = self.get_zone(zone_id)
        cdir = self.CLIPS_DIR / zone.id
        cdir.mkdir(parents=True, exist_ok=True)
        return cdir

    def get_frames_dir(self, zone_id: Optional[str] = None) -> Path:
        zone = self.get_zone(zone_id)
        fdir = self.FRAMES_DIR / zone.id
        fdir.mkdir(parents=True, exist_ok=True)
        return fdir

    # Camera feeds. Dates, coverage and gaps are read from the footage itself, not set here.
    CAMERAS: List[CameraConfig] = [
        CameraConfig(
            id="cam1",
            label="Camera 1",
            path=Path(tempfile.gettempdir()) / "spatial-design-studio-scratch" / "videos" / "video1_groundwork.mp4",
            gcs_key="source_videos/video1_groundwork.mp4",
        ),
        CameraConfig(
            id="cam2",
            label="Camera 2",
            path=Path(tempfile.gettempdir()) / "spatial-design-studio-scratch" / "videos" / "video2_groundwork.mp4",
            gcs_key="source_videos/video2_groundwork.mp4",
        ),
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
                    gcs_key=zone.gcs_video_key,
                )
            ]
        elif zone.id == "cambridge":
            return [
                CameraConfig(
                    id="cambridge_cam",
                    label="Cambridge Hall Demolition Camera",
                    path=zone.video_path,
                    gcs_key=zone.gcs_video_key,
                )
            ]
        elif zone.id == "huntington":
            return [
                CameraConfig(
                    id="huntington_cam",
                    label="Huntington Substructure Camera",
                    path=zone.video_path,
                    gcs_key=zone.gcs_video_key,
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

    # Storage: records in Supabase Postgres, images and clips in a Google Cloud Storage bucket.
    # All four are required (checked by backend/services/cloud.py).
    SUPABASE_URL: str = os.getenv("SUPABASE_URL", "")
    SUPABASE_SERVICE_KEY: str = os.getenv("SUPABASE_SERVICE_KEY", "")
    GCS_BUCKET: str = os.getenv("GCS_BUCKET", "")
    GCP_PROJECT_ID: str = os.getenv("GCP_PROJECT_ID", "")

    # Payments: quantity x rate = amount payable. The rate here is only the default for a new site;
    # each site's own rate lives in the Supabase `sites` table.
    DEFAULT_RATE_PER_UNIT: float = float(os.getenv("DEFAULT_RATE_PER_UNIT", "100"))
    DEFAULT_CURRENCY: str = "SGD"

    # Confidence meter (backend/services/confidence_service.py): starts at 100, each issue subtracts
    # its penalty, floored at 0. A camera is penalised once, for its most serious issue.
    CONFIDENCE_PENALTY_NO_FOOTAGE: int = 25      # a configured camera has no frame this week
    CONFIDENCE_PENALTY_NOT_IN_VIEW: int = 25     # the camera's frame does not show the site
    CONFIDENCE_PENALTY_OCCLUDED: int = 20        # foreground objects hide a quarter or more of the ground
    CONFIDENCE_PENALTY_SINGLE_SOURCE: int = 15   # only one camera reading counted
    CONFIDENCE_PENALTY_DISPUTE: int = 25         # cameras disagree by more than DISPARITY_THRESHOLD
    CONFIDENCE_PENALTY_REVISED: int = 5          # cameras disagreed and were re-checked against each other
    CONFIDENCE_PENALTY_PROGRESS_DROP: int = 10   # a camera reported less cleared ground than last week

    # Telegram bot (backend/telegram_bot/). Secrets come from .env only.
    TELEGRAM_BOT_TOKEN: str = os.getenv("TELEGRAM_BOT_TOKEN", "")
    TELEGRAM_WEBHOOK_SECRET: str = os.getenv("TELEGRAM_WEBHOOK_SECRET", "")
    PUBLIC_BASE_URL: str = os.getenv("PUBLIC_BASE_URL", "")
    LEAD_RTO_TELEGRAM_IDS: str = os.getenv("LEAD_RTO_TELEGRAM_IDS", "")  # comma-separated user ids
    # Demo: the day the bot treats as today (YYYY-MM-DD), e.g. 2026-12-15 so the Lead RTO is on site in Zone 4's
    # Week 11. Photos and reports sent from Telegram are dated to this day (keeping the time sent). Empty = real date.
    DEMO_TODAY: str = os.getenv("DEMO_TODAY", "")
    # Demo: anyone who opens the bot (e.g. from its QR code) is added as a Lead RTO on first use. They can act on
    # flags and claims like any Lead RTO. Off (false) = only the lead_rtos whitelist and LEAD_RTO_TELEGRAM_IDS.
    BOT_OPEN_ACCESS: bool = os.getenv("BOT_OPEN_ACCESS", "false").strip().lower() in ("1", "true", "yes", "on")
    # Free-text answers (backend/telegram_bot/qa.py): the cheap model first, and these only if it fails.
    BOT_QA_MODEL: str = os.getenv("BOT_QA_MODEL", "gemini-3.5-flash-lite")
    BOT_QA_FALLBACK_MODELS: List[str] = [m for m in os.getenv("BOT_QA_FALLBACK_MODELS", "").split(",") if m.strip()]
    BOT_QA_MAX_OUTPUT_TOKENS: int = 300     # caps the answer length (and its cost)
    BOT_QA_MAX_WEEKS: int = 12              # weeks of data sent, plus any week the question names
    BOT_QA_TIMEOUT_SECONDS: int = 25        # per model attempt

    # Anomaly flags (backend/services/anomaly_service.py). Monitoring of what was measured, not prediction.
    ANOMALY_TRAILING_WEEKS: int = 3           # pace = mean weekly gain over this many previous weeks
    ANOMALY_SLOWDOWN_RATIO: float = 0.5       # flag a week whose gain is below this share of the pace...
    ANOMALY_MIN_PACE_PTS: float = 2.0         # ...but only when the pace was at least this many pts/week
    ANOMALY_STALL_WEEKS: int = 4              # flag this many weeks in a row with (almost) no gain...
    ANOMALY_STALL_EPSILON_PTS: float = 0.5    # ..."almost no gain" = below this many pts
    ANOMALY_COMPLETE_PCT: float = 99.0        # at or above this, a site is finished: no slowdown/stall flags
    ANOMALY_SPIKE_PTS: float = 30.0           # a single-week gain this large is flagged for checking before payment
    ANOMALY_REGRESSION_PTS: float = 5.0       # measured progress this far below what was already counted payable (noise is ~±5)
    ANOMALY_LOW_CONFIDENCE: int = 60          # a payable week at or below this confidence is flagged
    ANOMALY_AMOUNT_TOLERANCE: float = 1.0     # issued amount vs recomputed amount, in currency units

    # Why an RTO is called (backend/services/rto_reason_service.py). Sites listed here get system flags
    # that state their reason and what is not completed, taken from the stored video analysis.
    RTO_REASON_SITES: List[str] = ["spidle", "cambridge"]
    RTO_GROUND_CLEARED_PCT: float = 95.0      # ground in view cleared at or above this counts as finished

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

# Ensure the scratch directories exist
settings.SCRATCH_DIR.mkdir(parents=True, exist_ok=True)
settings.CLIPS_DIR.mkdir(parents=True, exist_ok=True)
settings.FRAMES_DIR.mkdir(parents=True, exist_ok=True)
settings.BASELINES_DIR.mkdir(parents=True, exist_ok=True)
settings.VIDEOS_DIR.mkdir(parents=True, exist_ok=True)
