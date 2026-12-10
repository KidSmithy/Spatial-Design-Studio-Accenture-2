import logging
from typing import Optional

from fastapi import APIRouter, HTTPException
from google.genai import errors as genai_errors

from backend.services.camera_briefing_service import (
    CameraBriefingNotFound,
    camera_briefing_service,
)
from backend.services.llm_client import LlmCallError
from backend.services.narrative_service import narrative_service
from backend.models.schemas import CameraBriefingResponse, InsightsNarrative, InsightsResponse
from backend.services.calendar_service import calendar_service
from backend.services.insights_service import BadCompareMode, NoMilestonesInRange, insights_service

logger = logging.getLogger(__name__)
router = APIRouter()


def _range(start: str, end: str):
    try:
        first, last = calendar_service.parse_date(start), calendar_service.parse_date(end)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if last < first:
        raise HTTPException(status_code=400, detail="end must not be before start")
    return first, last


def _build(first, last, compare: str, zone: str = "spidle"):
    try:
        return insights_service.build(first, last, compare, zone=zone)
    except BadCompareMode as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except NoMilestonesInRange as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/insights", response_model=InsightsResponse, summary="Stats, events and evidence for a week or month")
def get_insights(start: str, end: str, compare: str = "week", zone: str = "spidle"):
    """Derived from the stored weekly measurements; instant, no model call. `compare` is 'week' or 'month' and picks which stored comparison is shown. 422 if no milestone falls in the range."""
    first, last = _range(start, end)
    return _build(first, last, compare, zone=zone)


@router.get("/insights/narrative", response_model=InsightsNarrative, summary="AI briefing for the same period")
async def get_narrative(start: str, end: str, refresh: bool = False, compare: str = "week", zone: str = "spidle"):
    """Written via domain-split direct google-genai calls from stored 3D & camera facts, then cached. 503 if the model call fails."""
    first, last = _range(start, end)
    data = _build(first, last, compare, zone=zone)
    try:
        return await narrative_service.narrate(data, refresh)
    except (LlmCallError, genai_errors.APIError) as exc:
        logger.exception("Insights narrative failed for %s..%s", start, end)
        raise HTTPException(status_code=503, detail=f"AI briefing failed: {exc}")


@router.get(
    "/insights/camera-briefing",
    response_model=CameraBriefingResponse,
    summary="One AI-merged note covering every camera at the selected check",
)
async def get_camera_briefing(
    zone: str,
    current: str,
    reference: Optional[str] = None,
    compare: str = "week",
    refresh: bool = False,
):
    """Merge the stored per-camera observations into one note per side.

    `current` and `reference` are milestone dates (YYYY-MM-DD). The response always
    carries the raw per-camera notes too, so the UI can fall back to them or show
    them behind the Cam 2 toggle. A failed AI call returns `combined: null` rather
    than failing the Insights page.
    """
    try:
        return await camera_briefing_service.brief(
            zone=zone,
            current=current,
            reference=reference,
            compare=compare,
            refresh=refresh,
        )
    except CameraBriefingNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except BadCompareMode as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RuntimeError as exc:
        logger.exception("Camera briefing unavailable for %s at %s", zone, current)
        raise HTTPException(status_code=503, detail=f"Camera briefing unavailable: {exc}")
