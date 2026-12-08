from __future__ import annotations

"""
Zone Service: Handles temporal calibration, video keyframe/clip extraction,
and multimodal timeline measurement for single-camera demolition zones.
"""
import datetime
import json
import logging
import math
import shutil
import subprocess
from datetime import timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

import cv2
from google import genai
from google.genai import types

from backend.config import ZoneConfig, settings
from backend.services import media_store
from backend.models.schemas import (
    Arbitration, CameraCoverage, CameraReading, ExcludedCamera,
    FrameMeasurement, KpiResponse, ManifestCamera, MilestoneCamera,
    MilestoneItem, ProgressRead, TimelineManifest, TimelineResponse,
    VERDICT_SINGLE_SOURCE, WeekRecord,
)
from backend.services.baseline_store import baseline_store
from backend.services.geometry_service import is_demolition_zone
from backend.services.week_store import make_week_store

log = logging.getLogger("zone_service")


class ZoneService:
    def __init__(self):
        self._stores: Dict[str, Any] = {}
        self._client: Optional[genai.Client] = None

    def _get_client(self) -> genai.Client:
        if self._client is None:
            self._client = genai.Client(api_key=settings.GEMINI_API_KEY)
        return self._client

    def get_store(self, zone_id: str):
        zone = settings.get_zone(zone_id)
        if zone.id not in self._stores:
            self._stores[zone.id] = make_week_store(zone.id)
        return self._stores[zone.id]

    @staticmethod
    def _ffmpeg() -> str:
        found = shutil.which("ffmpeg")
        if found:
            return found
        try:
            import imageio_ffmpeg
            return imageio_ffmpeg.get_ffmpeg_exe()
        except ImportError:
            pass
        raise RuntimeError("ffmpeg executable not found in PATH or imageio-ffmpeg")

    def get_milestone_dates(self, zone: ZoneConfig) -> List[datetime.date]:
        start = datetime.date.fromisoformat(zone.start_date)
        end = datetime.date.fromisoformat(zone.end_date)
        step = timedelta(days=zone.milestone_interval_days)
        dates: List[datetime.date] = []
        cur = start
        while cur <= end:
            dates.append(cur)
            cur += step
        if dates[-1] != end:
            dates.append(end)
        return dates

    def date_to_second(self, zone: ZoneConfig, day: datetime.date) -> float:
        start = datetime.date.fromisoformat(zone.start_date)
        end = datetime.date.fromisoformat(zone.end_date)
        total_days = max(1, (end - start).days)
        offset_days = (day - start).days
        frac = max(0.0, min(1.0, offset_days / total_days))
        second = zone.active_start_sec + frac * (zone.active_end_sec - zone.active_start_sec)
        return round(second, 3)

    def extract_keyframe(self, zone: ZoneConfig, day: datetime.date) -> Path:
        """Extract one JPEG frame at the calibrated second for `day`."""
        frames_dir = settings.get_frames_dir(zone.id)
        day_str = day.isoformat()
        out_path = frames_dir / f"{zone.id}_{day_str}.jpg"
        media_store.ensure_local(out_path)
        if out_path.exists() and out_path.stat().st_size > 20 * 1024:
            return out_path

        sec = self.date_to_second(zone, day)
        video_file = media_store.ensure_source_video(zone.gcs_video_key, zone.video_path)
        ffmpeg_exe = self._ffmpeg()
        cmd = [
            ffmpeg_exe, "-y", "-ss", str(sec), "-i", str(video_file),
            "-frames:v", "1", "-q:v", "2", str(out_path)
        ]
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0 or not out_path.exists():
            raise RuntimeError(f"ffmpeg could not extract frame for {zone.id} on {day_str}: {result.stderr.strip()[-300:]}")
        media_store.upload(out_path)
        return out_path

    def slice_clip(self, zone: ZoneConfig, day: datetime.date) -> Dict[str, Any]:
        """Cut a 2.5-second web-compatible H.264 clip centered around `day`."""
        clips_dir = settings.get_clips_dir(zone.id)
        day_str = day.isoformat()
        clip_name = f"{zone.id}_{day_str}_web.mp4"
        clip_path = clips_dir / clip_name

        keyframe_path = self.extract_keyframe(zone, day)
        video_url = f"/media/clips/{zone.id}/{clip_name}"
        keyframe_url = f"/media/frames/{zone.id}/{keyframe_path.name}"

        base = {
            "clip_path": clip_path,
            "video_url": video_url,
            "keyframe_path": keyframe_path,
            "keyframe_url": keyframe_url,
            "resolution": "1280x720",
            "duration_seconds": 2.5,
        }

        media_store.ensure_local(clip_path)
        if clip_path.exists() and clip_path.stat().st_size > 50 * 1024:
            return {**base, "cached": True}

        sec = self.date_to_second(zone, day)
        start_sec = max(0.0, sec - 1.25)
        video_file = media_store.ensure_source_video(zone.gcs_video_key, zone.video_path)
        ffmpeg_exe = self._ffmpeg()
        temp_path = clips_dir / f"tmp_{clip_name}"

        cmd = [
            ffmpeg_exe, "-y", "-ss", str(start_sec), "-i", str(video_file),
            "-t", "2.5", "-vf", "scale=min(1280\\,iw):-2",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "26",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an",
            str(temp_path),
        ]
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0 or not temp_path.exists():
            temp_path.unlink(missing_ok=True)
            raise RuntimeError(f"ffmpeg failed to slice clip: {result.stderr.strip()[-300:]}")

        if clip_path.exists():
            clip_path.unlink()
        temp_path.rename(clip_path)
        media_store.upload(clip_path)

        return {**base, "cached": False}

    # ---------------- Timeline & KPIs ---------------- #

    def get_timeline(self, zone_id: str, apply_checks: bool = True) -> TimelineResponse:
        """The weekly timeline. With apply_checks (default), the Lead RTO's site checks are laid over it:
        a standing dispute replaces that week's progress figure (see site_check_service)."""
        timeline = self._build_timeline(zone_id)
        if not apply_checks:
            return timeline
        from backend.services.site_check_service import apply_site_checks
        return apply_site_checks(settings.get_zone(zone_id).id, timeline)

    def _build_timeline(self, zone_id: str) -> TimelineResponse:
        zone = settings.get_zone(zone_id)
        if zone.id == "civil":
            from backend.services.timeline_service import timeline_service
            return timeline_service.get_timeline()

        store = self.get_store(zone.id)
        manifest = store.load_manifest()
        weeks = store.list_weeks()

        if manifest is None or not weeks:
            raise RuntimeError(f"Timeline for zone '{zone.id}' is not built yet. Run build_timeline first.")

        milestones: List[MilestoneItem] = []
        up_baseline = baseline_store.get(f"{zone.id}_cam")
        custom_baseline_url = up_baseline.url if up_baseline else None
        custom_baseline_anchor = up_baseline.anchor_percent if up_baseline else None

        for rec in sorted(weeks, key=lambda w: w.week):
            arb = rec.arbitration
            r = rec.readings[0] if rec.readings else None
            m = r.measurement if r else None

            # Provide Dual Viewport representation:
            # Camera 1: Day 1 Baseline image (Pre-demolition)
            # Camera 2: Active Milestone image (Current demolition state)
            base_url = (
                custom_baseline_url
                if custom_baseline_url
                else (r.baseline_frame_url if (r and r.baseline_frame_url) else (r.frame_url if r else ""))
            )
            base_anchor = (
                custom_baseline_anchor
                if custom_baseline_anchor is not None
                else (r.baseline_anchor_percent if (r and r.baseline_anchor_percent is not None) else 0.0)
            )

            cameras = [
                MilestoneCamera(
                    camera_id=f"{zone.id}_baseline",
                    camera_label=f"Baseline Reference (Day 1)",
                    status="ACTIVE",
                    included=True,
                    is_baseline=True,
                    timestamp=f"{zone.start_date}T12:00:00",
                    frame_url=base_url,
                    clearance_pct=base_anchor,
                    surface_scraped_pct=0.0,
                    boxed_trees_visible=0,
                    occlusion_observed=False,
                    evidence=(
                        f"Baseline pre-demolition condition of {zone.name} on {zone.start_date}."
                        if is_demolition_zone(zone.id)
                        else f"Baseline initial site condition of {zone.name} on {zone.start_date}."
                    ),
                    baseline_frame_url=base_url,
                    baseline_anchor_percent=base_anchor,
                    change_since_previous_week="Baseline reference.",
                    change_since_previous_month="Baseline reference.",
                    progress_dropped=False,
                    drop_explanation=None,
                ),
                MilestoneCamera(
                    camera_id=f"{zone.id}_cam",
                    camera_label=f"{zone.name} (Current)",
                    status="ACTIVE",
                    included=True,
                    is_baseline=False,
                    timestamp=r.timestamp if r else f"{rec.date}T12:00:00",
                    frame_url=r.frame_url if r else "",
                    clearance_pct=m.clearance_percent if m else arb.clearance_percent,
                    surface_scraped_pct=m.surface_scraped_percent if m else 0.0,
                    boxed_trees_visible=m.boxed_trees_visible if m else 0,
                    occlusion_observed=m.canopy_occlusion_observed if m else False,
                    evidence=m.evidence if m else "",
                    baseline_frame_url=r.baseline_frame_url if r else None,
                    baseline_anchor_percent=0.0,
                    change_since_previous_week=m.change_since_previous_week if m else None,
                    change_since_previous_month=m.change_since_previous_month if m else None,
                    progress_dropped=m.progress_dropped if m else False,
                    drop_explanation=m.drop_explanation if m else None,
                ),
            ]

            milestones.append(
                MilestoneItem(
                    week=rec.week,
                    date=rec.date,
                    clearance_percent=arb.clearance_percent,
                    clearance_min_pct=arb.clearance_min_pct,
                    clearance_max_pct=arb.clearance_max_pct,
                    spread_pct=0.0,
                    surface_scraped_pct=m.surface_scraped_percent if m else 0.0,
                    trees_boxed=m.boxed_trees_visible if m else 0,
                    verdict=VERDICT_SINGLE_SOURCE,
                    revised_after_discussion=False,
                    notes=arb.reasoning,
                    cameras=cameras,
                    geometry=rec.geometry,
                )
            )

        return TimelineResponse(
            total_weeks=manifest.total_weeks,
            start_date=manifest.start_date,
            end_date=manifest.end_date,
            milestones=milestones,
            site_work_type=manifest.site_classification.work_type if manifest.site_classification else None,
            site_classification=manifest.site_classification,
        )

    def get_kpis(self, zone_id: str) -> KpiResponse:
        zone = settings.get_zone(zone_id)
        if zone.id == "civil":
            from backend.services.timeline_service import timeline_service
            return timeline_service.get_kpis()

        timeline = self.get_timeline(zone.id)
        latest = timeline.milestones[-1]

        coverage = [
            CameraCoverage(
                camera_id=f"{zone.id}_baseline",
                camera_label=f"Baseline Reference (Day 1)",
                first_timestamp=f"{zone.start_date}T12:00:00",
                last_timestamp=f"{zone.start_date}T12:00:00",
                milestones_with_footage=len(timeline.milestones),
                milestones_without_footage=[],
            ),
            CameraCoverage(
                camera_id=f"{zone.id}_cam",
                camera_label=f"{zone.name} (Current)",
                first_timestamp=f"{zone.start_date}T12:00:00",
                last_timestamp=f"{zone.end_date}T12:00:00",
                milestones_with_footage=len(timeline.milestones),
                milestones_without_footage=[],
            ),
        ]

        start = datetime.date.fromisoformat(timeline.start_date)
        end = datetime.date.fromisoformat(timeline.end_date)
        return KpiResponse(
            overall_clearance_percent=latest.clearance_percent,
            surface_scraping_pct=latest.surface_scraped_pct,
            total_trees_boxed=latest.trees_boxed,
            perspective_agreement_percent=None,
            weeks_measured=len(timeline.milestones),
            latest_milestone_date=latest.date,
            timeline_start=timeline.start_date,
            timeline_end=timeline.end_date,
            total_project_days=(end - start).days + 1,
            cameras=coverage,
            site_work_type=timeline.site_work_type,
        )


zone_service = ZoneService()
