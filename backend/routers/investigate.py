import asyncio
import datetime
import logging
from typing import Dict

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool
from google.genai import errors as genai_errors

from backend.agents.adk_arbiter import AdkRunError, site_agents
from backend.config import settings
from backend.models.schemas import (
    EXCLUDED_NO_FOOTAGE, CameraReading, ExcludedCamera, InvestigateCamera, InvestigateRequest,
    InvestigateResponse,
)
from backend.services.agent_service import NoUsableReadingError, agent_service
from backend.services.calendar_service import calendar_service
from backend.services.footage_service import footage_service
from backend.services.video_clock import NoFootageError
from backend.services.video_service import video_service

router = APIRouter()
logger = logging.getLogger(__name__)


@router.post("/investigate", response_model=InvestigateResponse, summary="On-Demand Forensic Daily Seek & Analysis")
async def investigate_date(request: InvestigateRequest):
    """
    On-demand forensic investigation for one calendar date:
    1. Each camera's footage is searched for the frame nearest the reference time, by its burned-in timestamp.
    2. For every camera that has one, a clip is cut and ADK agents measure and analyse the frame.
    3. Readings are combined with equal weight (a reading is dropped only if its own evidence shows an
       obstructed view) and the ADK DisputeArbiter writes the reasoning.

    Errors: 400 unparseable date, 422 no footage / no usable reading, 503 model/ADK failure, 500 anything else.
    """
    try:
        day = calendar_service.parse_date(request.date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    iso_date = day.isoformat()

    try:
        start, end = await footage_service.timeline_range()
        if not start <= day <= end:
            raise NoFootageError(f"{iso_date} is outside the footage, which covers {start.isoformat()} to {end.isoformat()}")

        located, missing = await footage_service.locate_all(day)
        if not located:
            raise NoFootageError(f"No camera has footage near the reference time on {iso_date}: {missing}")

        async def process(camera_id: str):
            camera = next(c for c in settings.CAMERAS if c.id == camera_id)
            found = located[camera_id]
            clip = await run_in_threadpool(video_service.slice_clip, camera, found.frame, found.timestamp)
            stamp = found.timestamp.isoformat()
            measurement, machinery = await asyncio.gather(
                site_agents.measure_frame(clip["keyframe_path"], camera.label, stamp),
                site_agents.analyze_machinery(clip["keyframe_path"], camera.label, stamp, request.query),
            )
            return camera_id, clip, measurement, machinery

        processed = {cid: rest for cid, *rest in await asyncio.gather(*(process(cid) for cid in located))}

        readings = [
            CameraReading(
                camera_id=cam.id, camera_label=cam.label,
                timestamp=located[cam.id].timestamp.isoformat(),
                frame_url=processed[cam.id][0]["keyframe_url"],
                measurement=processed[cam.id][1],
            )
            for cam in settings.CAMERAS if cam.id in processed
        ]
        absent = [
            ExcludedCamera(camera_id=cid, code=EXCLUDED_NO_FOOTAGE, detail=reason) for cid, reason in missing.items()
        ]
        arbitration = await agent_service.adjudicate(iso_date, readings, absent)
        excluded = {e.camera_id: e for e in arbitration.excluded_cameras}

        cameras = []
        for cam in settings.CAMERAS:
            exc = excluded.get(cam.id)
            if cam.id not in processed:
                cameras.append(InvestigateCamera(
                    camera_id=cam.id, camera_label=cam.label, status="NO_FOOTAGE", included=False,
                    exclusion_code=exc.code if exc else EXCLUDED_NO_FOOTAGE,
                    exclusion_detail=exc.detail if exc else missing[cam.id],
                ))
                continue
            clip, measurement, machinery = processed[cam.id]
            cameras.append(InvestigateCamera(
                camera_id=cam.id, camera_label=cam.label, status="ACTIVE",
                included=cam.id in arbitration.included_cameras,
                exclusion_code=exc.code if exc else None,
                exclusion_detail=exc.detail if exc else None,
                timestamp=located[cam.id].timestamp.isoformat(),
                frame_url=clip["keyframe_url"], video_url=clip["video_url"],
                duration_seconds=clip["duration_seconds"], resolution=clip["resolution"],
                measurement=measurement, machinery_analysis=machinery,
            ))

        return InvestigateResponse(
            date=iso_date,
            verdict=arbitration.verdict,
            arbiter_reasoning=arbitration.reasoning,
            clearance_percent=arbitration.clearance_percent,
            clearance_min_pct=arbitration.clearance_min_pct,
            clearance_max_pct=arbitration.clearance_max_pct,
            spread_pct=arbitration.spread_pct,
            cameras=cameras,
        )
    except (NoFootageError, NoUsableReadingError) as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except (AdkRunError, genai_errors.APIError) as exc:
        logger.exception("AI analysis failed for %s", iso_date)
        raise HTTPException(status_code=503, detail=f"AI analysis failed: {exc}")
    except Exception as exc:
        logger.exception("Investigation failed for %s", iso_date)
        raise HTTPException(status_code=500, detail=f"Forensic investigation failed: {exc}")
