import logging
from typing import List, Optional

from fastapi import APIRouter, HTTPException, Request

from backend.config import settings
from backend.models.schemas import BaselineInfo, BaselinesResponse, RebuildStatus
from backend.services.baseline_store import BaselineError, baseline_store
from backend.services.rebuild_job import RebuildBusy, RebuildNotReady, rebuild_job
from backend.services.reference_frames import usable_readings
from backend.services.timeline_service import timeline_service
from backend.services.week_store import TimelineCacheError

logger = logging.getLogger(__name__)
router = APIRouter()


def _guard_idle() -> None:
    if rebuild_job.status().state == "RUNNING":
        raise HTTPException(status_code=409, detail="A rebuild is running. Wait for it to finish or cancel it first.")


@router.get("/baselines", response_model=BaselinesResponse, summary="Each camera's baseline image")
def get_baselines():
    """
    The baseline each camera is measured against: an uploaded image if there is one, otherwise the camera's
    first usable frame in the stored timeline. `rebuild_needed` is true when the stored weeks were measured
    against a different baseline than the one now set.
    """
    # Weeks saved before baselines existed no longer validate; the page must still open so a rebuild can be started.
    timeline_error: Optional[str] = None
    try:
        _, weeks = timeline_service.load_checked()
    except TimelineCacheError as exc:
        weeks = []
        if "validation error" in str(exc):
            timeline_error = (
                "The stored weeks were saved before baselines existed and can no longer be read. "
                "Rebuild the timeline to replace them."
            )
        else:
            timeline_error = str(exc)
    uploaded = baseline_store.all()
    cameras: List[BaselineInfo] = []
    for cam in settings.CAMERAS:
        usable = usable_readings(weeks, cam.id)
        first = usable[0] if usable else None
        in_timeline = first[1].baseline_frame_url if first else None
        in_timeline_anchor = first[1].baseline_anchor_percent if first else None
        up = uploaded.get(cam.id)
        if up is not None:
            needed = bool(weeks) and (in_timeline != up.url or abs((in_timeline_anchor or 0.0) - up.anchor_percent) > 0.05)
            cameras.append(BaselineInfo(
                camera_id=cam.id, camera_label=cam.label, source="UPLOADED", image_url=up.url,
                anchor_percent=up.anchor_percent, taken_at=up.uploaded_at, original_name=up.original_name,
                width=up.width, height=up.height, rebuild_needed=needed,
            ))
        elif first is not None:
            rec, reading = first
            cameras.append(BaselineInfo(
                camera_id=cam.id, camera_label=cam.label, source="FOOTAGE", image_url=reading.frame_url,
                anchor_percent=reading.baseline_anchor_percent, taken_at=reading.timestamp, week=rec.week,
                # An upload that was removed after the last build still shapes the stored weeks.
                rebuild_needed=bool(in_timeline and in_timeline.startswith("/media/baselines/")),
            ))
        else:
            cameras.append(BaselineInfo(camera_id=cam.id, camera_label=cam.label, source="NONE"))
    return BaselinesResponse(timeline_built=bool(weeks), timeline_error=timeline_error, cameras=cameras)


@router.post("/baselines/{camera_id}", response_model=BaselineInfo, summary="Upload a baseline image for a camera")
async def upload_baseline(camera_id: str, request: Request, anchor_percent: float = 0.0, filename: Optional[str] = None):
    """
    Send the image file as the raw request body (JPEG, PNG or WebP). `anchor_percent` is how much of the
    site this image already counts as cleared (0 for an untouched site). Run a rebuild afterwards.
    """
    _guard_idle()
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > settings.MAX_BASELINE_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail=f"The image is larger than {settings.MAX_BASELINE_UPLOAD_BYTES // (1024 * 1024)} MB.")
    data = await request.body()
    try:
        baseline_store.save(camera_id, data, anchor_percent, filename or "upload")
    except BaselineError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return next(c for c in get_baselines().cameras if c.camera_id == camera_id)


@router.delete("/baselines/{camera_id}", response_model=BaselineInfo, summary="Remove an uploaded baseline")
def delete_baseline(camera_id: str):
    """Goes back to the camera's first usable frame in the footage. Run a rebuild afterwards."""
    _guard_idle()
    if camera_id not in {c.id for c in settings.CAMERAS}:
        raise HTTPException(status_code=404, detail=f"Unknown camera '{camera_id}'.")
    if not baseline_store.remove(camera_id):
        raise HTTPException(status_code=404, detail=f"Camera '{camera_id}' has no uploaded baseline.")
    return next(c for c in get_baselines().cameras if c.camera_id == camera_id)


@router.get("/rebuild", response_model=RebuildStatus, summary="Progress of the timeline rebuild")
def rebuild_status():
    return rebuild_job.status()


@router.post("/rebuild", response_model=RebuildStatus, summary="Measure every week again")
async def start_rebuild(weeks: Optional[int] = None):
    """
    Starts a full rebuild in the background (or only the first `weeks` milestones, for a trial). The current
    timeline stays live and is replaced only when every week has been measured; it is then kept as
    `timeline_backup`. 409 if one is already running.
    """
    try:
        return rebuild_job.start(weeks)
    except RebuildBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except RebuildNotReady as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/rebuild/cancel", response_model=RebuildStatus, summary="Stop a running rebuild")
async def cancel_rebuild():
    """The current timeline is left as it was."""
    if not rebuild_job.cancel():
        raise HTTPException(status_code=409, detail="No rebuild is running.")
    return rebuild_job.status()
