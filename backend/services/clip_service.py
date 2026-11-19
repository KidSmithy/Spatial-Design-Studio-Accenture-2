"""
Cuts a short, browser-playable clip of one camera at a calendar date's reference time. No model call.
Used by the clip endpoint and by the chat assistant, so both show exactly the same footage.
"""
import datetime
from fastapi.concurrency import run_in_threadpool

from backend.config import settings
from backend.services import media_store
from backend.models.schemas import ClipResponse
from backend.services.calendar_service import calendar_service
from backend.services.footage_service import footage_service
from backend.services.video_clock import NoFootageError
from backend.services.video_service import video_service


class UnknownCamera(ValueError):
    """The camera id is not one of the configured cameras."""


async def make_clip(date_text: str, camera_id: str) -> ClipResponse:
    """Raises ValueError (bad date), UnknownCamera, or NoFootageError (that camera has nothing near the reference time)."""
    day = calendar_service.parse_date(date_text)

    # Check for zone-specific cameras (e.g. spidle_cam, cambridge_cam)
    from backend.services.zone_service import zone_service
    for zid, zcfg in settings.ZONES.items():
        if zid in camera_id.lower():
            clip_data = zone_service.slice_clip(zcfg, day)
            return ClipResponse(
                date=day.isoformat(),
                camera_id=camera_id,
                camera_label=f"{zcfg.name} Camera",
                timestamp=f"{day.isoformat()}T12:00:00",
                frame_url=clip_data["keyframe_url"],
                video_url=clip_data["video_url"],
                duration_seconds=clip_data["duration_seconds"],
                resolution=clip_data["resolution"],
            )

    camera = next((c for c in settings.CAMERAS if c.id == camera_id), None)
    if camera is None:
        raise UnknownCamera(f"Unknown camera {camera_id!r}. Cameras: {[c.id for c in settings.CAMERAS]}")

    clean_date = day.strftime("%Y%m%d")
    existing_clips = await run_in_threadpool(media_store.find, settings.CLIPS_DIR, f"{camera.id}_{clean_date}*_web.mp4")
    if existing_clips:
        clip_path = existing_clips[0]
        keyframe_name = clip_path.stem.replace("_web", "") + ".jpg"
        keyframe_path = settings.FRAMES_DIR / keyframe_name
        timestamp_part = clip_path.stem.replace(f"{camera.id}_", "").replace("_web", "")
        try:
            ts = datetime.datetime.strptime(timestamp_part, "%Y%m%d_%H%M%S").isoformat()
        except Exception:
            ts = f"{day.isoformat()}T12:00:00"
        return ClipResponse(
            date=day.isoformat(),
            camera_id=camera.id,
            camera_label=camera.label,
            timestamp=ts,
            frame_url=f"/media/frames/{keyframe_path.name}" if await run_in_threadpool(media_store.exists, keyframe_path) else f"/media/clips/{clip_path.name}",
            video_url=f"/media/clips/{clip_path.name}",
            duration_seconds=5.5,
            resolution="1280x720",
        )

    located, missing = await footage_service.locate_all(day)
    if camera_id not in located:
        raise NoFootageError(missing.get(camera_id, f"{camera.label} has no footage near the reference time on {day}"))

    found = located[camera_id]
    clip = await run_in_threadpool(video_service.slice_clip, camera, found.frame, found.timestamp)
    return ClipResponse(
        date=day.isoformat(), camera_id=camera.id, camera_label=camera.label,
        timestamp=found.timestamp.isoformat(), frame_url=clip["keyframe_url"], video_url=clip["video_url"],
        duration_seconds=clip["duration_seconds"], resolution=clip["resolution"],
    )
