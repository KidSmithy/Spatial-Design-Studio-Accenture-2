"""
Measuring every camera for one date as progress since its baseline, then letting the cameras
cross-check each other once if they disagree.

  1. Each camera's frame is compared with its baseline and its previous-week / previous-month
     frames (reference_frames). A camera with no baseline yet uses this frame as its baseline.
  2. A camera that starts later than the others begins at the other cameras' progress that day
     (its "anchor"), then counts the share of its remaining ground cleared on top of that.
  3. If the counted cameras differ by more than DISPARITY_THRESHOLD, each re-checks once against
     the other's reading. The revised readings replace the first ones; the first ones are kept.

The averaging, spread and verdict stay in AgentService.adjudicate.
"""
import datetime
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable, Dict, List, Sequence, Tuple, TypeVar

from backend.agents.adk_arbiter import site_agents
from backend.config import CameraConfig, settings
from backend.models.schemas import CameraReading, FrameMeasurement, SITE_WORK_GROUND_WORKS, SiteWorkType, WeekRecord
from backend.services.reference_frames import References, select_references

log = logging.getLogger(__name__)
T = TypeVar("T")

# A fall in a camera's share of this many points or less is treated as estimate noise
DROP_TOLERANCE = 2.0
UNEXPLAINED_DROP = "The model reported a lower figure than at this camera's previous reading but gave no visible reason."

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


def _new_baseline_anchor(counted: List[float], weeks: Sequence[WeekRecord], day: datetime.date) -> float:
    """
    Progress a camera's baseline counts as. A camera that starts after the others begins at their
    progress today; if none of them counted today, at the latest site figure already stored; else 0.
    """
    if counted:
        return round(sum(counted) / len(counted), 1)
    earlier = [w for w in weeks if datetime.date.fromisoformat(w.date) < day]
    return max(earlier, key=lambda w: w.date).arbitration.clearance_percent if earlier else 0.0


def _fell_without_reason(m: FrameMeasurement, refs: References) -> bool:
    """A usable reading whose share is clearly below the camera's previous one, with no reason given."""
    return (
        is_usable(m)
        and refs.last_share is not None
        and m.share_of_remaining_cleared_percent < refs.last_share - DROP_TOLERANCE
        and not (m.progress_dropped and m.drop_explanation.strip())
    )


def _drop_question(refs: References, m: FrameMeasurement) -> str:
    return (
        f"Check your estimate. You reported {m.share_of_remaining_cleared_percent}% of the baseline's remaining "
        f"ground as cleared, but at this camera's previous reading ({refs.last_date}) it was {refs.last_share}%. "
        "Look at the images again. If the CURRENT frame truly shows less cleared ground, set progress_dropped to "
        "true and say what you see that explains it. If the earlier figure was too high or this one is too low, "
        "give the corrected figure."
    )


def _peer_note(label: str, m: FrameMeasurement) -> str:
    return (
        f"- {label}: progress since its own baseline {m.clearance_percent}% "
        f"(share of its remaining ground cleared: {m.share_of_remaining_cleared_percent}%). "
        f"Evidence: {m.evidence} Change since previous week: {m.change_since_previous_week}"
    )


async def measure_cameras(
    iso: str,
    day: datetime.date,
    frames: Dict[str, CameraFrame],
    weeks: Sequence[WeekRecord],
    run: Run,
    site_work_type: SiteWorkType = SITE_WORK_GROUND_WORKS,
) -> Tuple[List[CameraReading], bool]:
    """
    Measure each camera's frame for `day`. `weeks` are the stored weeks (only those dated before `day`
    are used). Returns the readings in camera order and whether a discussion round took place.
    """
    readings: List[CameraReading] = []
    refs_by_cam: Dict[str, References] = {}
    anchors: Dict[str, float] = {}
    counted: List[float] = []

    for cam in settings.CAMERAS:
        frame = frames.get(cam.id)
        if frame is None:
            continue
        refs = select_references(weeks, cam.id, day)
        anchor = refs.anchor_percent if refs.baseline else _new_baseline_anchor(counted, weeks, day)
        measurement = await run(
            f"{iso} {cam.id} measure",
            lambda f=frame, r=refs, a=anchor: site_agents.measure_frame(
                f.path, f.camera.label, f.timestamp, r if r.baseline else None, a, site_work_type=site_work_type),
        )
        if refs.baseline is not None and _fell_without_reason(measurement, refs):
            # Cleared ground rarely comes back, so a lower figure with no stated reason is asked about once.
            log.info("%s %s: share fell from %.1f%% to %.1f%% with no reason; asking once more",
                     iso, cam.id, refs.last_share, measurement.share_of_remaining_cleared_percent)
            measurement = await run(
                f"{iso} {cam.id} drop check",
                lambda f=frame, r=refs, a=anchor, m=measurement: site_agents.measure_frame(
                    f.path, f.camera.label, f.timestamp, r, a, None, _drop_question(r, m), site_work_type),
            )
            if _fell_without_reason(measurement, refs):
                measurement = measurement.model_copy(update={
                    "progress_dropped": True, "drop_explanation": UNEXPLAINED_DROP,
                })
        refs_by_cam[cam.id], anchors[cam.id] = refs, anchor

        becomes_baseline = refs.baseline is None and is_usable(measurement)
        readings.append(CameraReading(
            camera_id=cam.id, camera_label=cam.label, timestamp=frame.timestamp, frame_url=frame.url,
            baseline_frame_url=refs.baseline.url if refs.baseline else (frame.url if becomes_baseline else None),
            baseline_anchor_percent=anchor if (refs.baseline or becomes_baseline) else 0.0,
            measurement=measurement, original_measurement=None,
        ))
        if is_usable(measurement):
            counted.append(measurement.clearance_percent)

    included = [r for r in readings if is_usable(r.measurement)]
    revised = False
    if len(included) >= 2:
        values = [r.measurement.clearance_percent for r in included]
        if round(max(values) - min(values), 1) > settings.DISPARITY_THRESHOLD:
            # A camera whose frame is its own baseline has nothing to re-check, so only the others are asked.
            askable = [r for r in included if refs_by_cam[r.camera_id].baseline is not None]
            snapshot = {r.camera_id: r for r in included}
            log.info("%s: cameras differ by %.1f points; running one discussion round", iso, max(values) - min(values))
            for reading in askable:
                peers = "\n".join(
                    _peer_note(other.camera_label, other.measurement)
                    for cid, other in snapshot.items() if cid != reading.camera_id
                )
                frame, refs = frames[reading.camera_id], refs_by_cam[reading.camera_id]
                new = await run(
                    f"{iso} {reading.camera_id} discussion",
                    lambda f=frame, r=refs, a=anchors[reading.camera_id], p=peers: site_agents.measure_frame(
                        f.path, f.camera.label, f.timestamp, r, a, p, None, site_work_type),
                )
                index = readings.index(reading)
                readings[index] = reading.model_copy(update={"measurement": new, "original_measurement": reading.measurement})
                revised = True
    return readings, revised
