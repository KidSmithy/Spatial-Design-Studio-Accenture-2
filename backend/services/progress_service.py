"""
Camera frame description helper for multi-camera sites (Zone 1: Civil).

Deterministic 3D/Optical DEM geometry (`GeometryMetrics`) supplies the authoritative
progress percentage. Each active camera makes ONE lightweight direct `google-genai` vision
call (via `vision_service`) to check visibility/occlusion and write grounded scene notes.
No ADK, no drop-check re-ask loop, and no cross-camera discussion round.
"""
import datetime
from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable, Dict, List, Optional, Sequence, Tuple, TypeVar

from backend.config import CameraConfig, settings
from backend.models.schemas import (
    CameraReading,
    FrameMeasurement,
    GeometryMetrics,
    SITE_WORK_DEMOLITION,
    SITE_WORK_GROUND_WORKS,
    SiteWorkType,
    WeekRecord,
)
from backend.services.reference_frames import select_references
from backend.services.vision_service import vision_service

T = TypeVar("T")

# Runs one model call. The timeline build supplies one that throttles and retries rate limits.
Run = Callable[[str, Callable[[], Awaitable[T]]], Awaitable[T]]


@dataclass(frozen=True)
class CameraFrame:
    camera: CameraConfig
    path: Path
    timestamp: str   # ISO date-time burned into the frame
    url: str


def is_usable(m: FrameMeasurement) -> bool:
    return m.site_in_view and not m.canopy_occlusion_observed


async def measure_cameras(
    iso: str,
    day: datetime.date,
    frames: Dict[str, CameraFrame],
    weeks: Sequence[WeekRecord],
    run: Run,
    site_work_type: SiteWorkType = SITE_WORK_GROUND_WORKS,
    geometry: Optional[GeometryMetrics] = None,
    prev_geometry: Optional[GeometryMetrics] = None,
) -> Tuple[List[CameraReading], bool]:
    """
    Describe each active camera's frame for `day` grounded in deterministic `geometry`.
    Returns the readings in camera order and `False` (no discussion round needed).
    """
    if geometry is None:
        raise ValueError("measure_cameras requires deterministic GeometryMetrics")

    readings: List[CameraReading] = []
    describer = (
        vision_service.describe_demolition_frame
        if site_work_type == SITE_WORK_DEMOLITION
        else vision_service.describe_groundworks_frame
    )

    for cam in settings.CAMERAS:
        frame = frames.get(cam.id)
        if frame is None:
            continue
        refs = select_references(weeks, cam.id, day)
        has_baseline = refs.baseline is not None
        anchor = refs.anchor_percent if has_baseline else geometry.progress_percent

        measurement = await run(
            f"{iso} {cam.id} describe",
            lambda f=frame, r=refs: describer(
                f.path,
                f.camera.label,
                f.timestamp,
                geo=geometry,
                prev_geo=prev_geometry,
                refs=r if r.baseline else None,
            ),
        )

        becomes_baseline = not has_baseline and is_usable(measurement)
        readings.append(CameraReading(
            camera_id=cam.id,
            camera_label=cam.label,
            timestamp=frame.timestamp,
            frame_url=frame.url,
            baseline_frame_url=refs.baseline.url if has_baseline else (frame.url if becomes_baseline else None),
            baseline_anchor_percent=anchor if (has_baseline or becomes_baseline) else 0.0,
            measurement=measurement,
            original_measurement=None,
        ))

    return readings, False
