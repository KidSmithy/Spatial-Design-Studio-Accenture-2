from fastapi import APIRouter
from backend.models.schemas import TimelineResponse
from backend.services.timeline_service import timeline_service

router = APIRouter()


@router.get("/timeline", response_model=TimelineResponse, summary="Get Weekly Project Milestone Timeline")
def get_timeline():
    """
    The weekly milestone timeline, read from the measured cache. Returns 503 if the cache has not
    been fully built (python -m backend.build_timeline). Never generates data during a request.
    """
    return timeline_service.get_timeline()
