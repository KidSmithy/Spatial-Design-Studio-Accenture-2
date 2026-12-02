import logging
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend.agents.adk_arbiter import AdkRunError
from backend.agents.adk_assistant import assistants
from backend.services.volumetric_service import VolumetricsNotBuilt, get_volumetrics

logger = logging.getLogger(__name__)
router = APIRouter()


class VolumetricChatRequest(BaseModel):
    question: str
    zone: str = "huntington"


@router.get("/volumetrics", summary="Pure-Python Optical DEM Volumetrics & Benchmark Summary")
def read_volumetrics(zone: str = "huntington"):
    """
    Returns stored optical DEM volumetric metrics, [Low..High] confidence bands,
    Phase 1B 6-model benchmark summary, and GCS /media heatmap URLs strictly from Supabase.
    Raises 503 if the zone's volumetric run has not been built yet.
    """
    return get_volumetrics(zone)


@router.post("/volumetrics/chat", summary="Ask ADK VolumetricAssistant about earthworks m3 & heatmaps")
async def chat_volumetrics(req: VolumetricChatRequest):
    """
    Invokes Flow 3 ADK VolumetricAssistant with 3 read-only Supabase/GCS tools:
    get_volumetric_breakdown, compare_volumetric_progress, show_volumetric_evidence.
    """
    if not req.question.strip():
        raise HTTPException(status_code=400, detail="question must not be empty")
    try:
        return await assistants.ask_volumetrics(req.question, zone_id=req.zone)
    except VolumetricsNotBuilt as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except AdkRunError as exc:
        logger.exception("VolumetricAssistant failed")
        raise HTTPException(status_code=503, detail=f"Volumetric AI failed: {exc}")
