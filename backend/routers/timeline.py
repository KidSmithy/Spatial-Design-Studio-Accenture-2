from typing import Optional
from fastapi import APIRouter, HTTPException, Query
from backend.models.schemas import TimelineResponse
from backend.services.zone_service import zone_service

router = APIRouter()


@router.get("/timeline", response_model=TimelineResponse, summary="Get Weekly Project Milestone Timeline")
def get_timeline(zone: Optional[str] = Query("spidle", description="Zone ID: spidle | cambridge")):
    """
    The weekly milestone timeline for the requested demolition zone.
    """
    try:
        return zone_service.get_timeline(zone)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc))
