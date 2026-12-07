import logging
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from google.genai import errors as genai_errors

from backend.services.llm_client import LlmCallError
from backend.services.narrative_service import narrative_service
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


@router.post("/volumetrics/chat", summary="Ask direct Gemini Volumetric Q&A about earthworks m3 & heatmaps")
async def chat_volumetrics(req: VolumetricChatRequest):
    """
    Answers earthworks volumetric questions directly from Supabase Optical DEM telemetry
    using google-genai (zero ADK) and attaches matching GCS 2D DEM heatmaps.
    """
    if not req.question.strip():
        raise HTTPException(status_code=400, detail="question must not be empty")
    try:
        return await narrative_service.ask_volumetrics(req.question, zone_id=req.zone)
    except VolumetricsNotBuilt as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except (LlmCallError, genai_errors.APIError) as exc:
        logger.exception("Volumetric Q&A failed")
        raise HTTPException(status_code=503, detail=f"Volumetric AI failed: {exc}")
