from fastapi import APIRouter, HTTPException

from backend.models.schemas import ClipResponse
from backend.services.clip_service import UnknownCamera, make_clip
from backend.services.video_clock import NoFootageError

router = APIRouter()


@router.get("/clip", response_model=ClipResponse, summary="Cut a playable clip of one camera at a date's reference time")
async def get_clip(date: str, camera_id: str):
    """
    Cuts (or reuses) a short H.264 clip centred on the frame nearest the reference time on `date`.
    No model call. Errors: 400 bad date, 404 unknown camera, 422 no footage near that time, 500 cutting failed.
    """
    try:
        return await make_clip(date, camera_id)
    except UnknownCamera as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except NoFootageError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Could not cut the clip: {exc}")
