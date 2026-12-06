"""
Flow 1: Cloud-Native Google ADK SoilworksSurveyorAgent (Zero Blender)
--------------------------------------------------------------------
An offline Google ADK LlmAgent equipped with 6 pure-Python deterministic geometry,
wall-ROI, DEM-differencing, physical-QA, and Supabase/GCS publish tools.
All inputs are pulled strictly from GCS; all outputs are published strictly to
Supabase (`insight_narratives`) and GCS (`frames/huntington/milestone_XX_dem_diff.png`).
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Dict, List

from google.adk.agents import LlmAgent
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from backend.agents.adk_arbiter import APP_NAME, USER_ID, AdkRunError
from backend.config import settings
from backend.services import volumetric_service

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 6 Strict Google ADK Function Tools (Zero Default Parameter Values!)
# ---------------------------------------------------------------------------
def get_depth_model_leaderboard(zone_id: str) -> dict:
    """
    Loads the Phase 1B 6-model depth benchmark leaderboard from GCS for `zone_id`
    (e.g. 'huntington') so the surveyor can verify the winning primary & CI models.
    """
    try:
        return volumetric_service.load_benchmark_leaderboard(zone_id)
    except Exception as exc:
        return {"error": str(exc)}


def inspect_retaining_wall_roi(zone_id: str, milestone: int, wall: str) -> dict:
    """
    Inspects the calibrated solvePnP depth-ruler ROI crop in GCS and returns Gemini
    wall-toe depth readings for `milestone` (1..11) and `wall` ('north' or 'west').
    """
    try:
        return volumetric_service.inspect_wall_roi(zone_id, milestone, wall)
    except Exception as exc:
        return {"error": str(exc)}


def raycast_wall_toe_points(zone_id: str, milestone: int, wall: str, uv_points_json: str) -> dict:
    """
    Runs 0.016 px solvePnP vertical ray-plane intersection on a JSON list of [u, v]
    pixel coordinates (e.g. '[[1100, 260], [1250, 285]]') for `wall` ('north' or 'west').
    """
    try:
        pts = json.loads(uv_points_json)
        if not isinstance(pts, list):
            return {"error": "uv_points_json must decode to a JSON list of [u, v] pairs."}
        return volumetric_service.raycast_wall_toe(zone_id, milestone, wall, pts)
    except Exception as exc:
        return {"error": str(exc)}


def run_dem_differencing(zone_id: str, primary_model: str, secondary_model: str) -> dict:
    """
    Pulls anchored DEM heightfields for `primary_model` (e.g. 'moge2') and `secondary_model`
    (e.g. 'depthpro') from GCS, computes bilinear quad-prism Cut/Fill m3 + [Low..High] CI,
    and renders 11 3-panel 2D DEM Cut/Fill Heatmap PNGs into ephemeral scratch storage.
    """
    try:
        return volumetric_service.run_dem_differencing_from_gcs(
            zone_id=zone_id,
            primary_model=primary_model,
            secondary_model=secondary_model,
        )
    except Exception as exc:
        return {"error": str(exc)}


def audit_physical_sanity(zone_id: str, milestone: int) -> dict:
    """
    Checks mass conservation, excavation monotonicity, concrete-deck separation, and
    confidence interval spread on the staged DEM result for `milestone` (1..11).
    """
    try:
        return volumetric_service.audit_staged_milestone(zone_id, milestone)
    except Exception as exc:
        return {"error": str(exc)}


def publish_volumetrics_to_cloud(zone_id: str, confirm_sync: bool) -> dict:
    """
    Uploads all staged 2D DEM Cut/Fill Heatmap PNGs to GCS (`frames/{zone_id}/`)
    and upserts the run & milestone records into Supabase (`insight_narratives`).
    Pass confirm_sync=True only after physical sanity audits pass.
    """
    try:
        return volumetric_service.publish_staged_to_cloud(zone_id, confirm_sync)
    except Exception as exc:
        return {"error": str(exc)}


SURVEYOR_INSTRUCTION = """You are SoilworksSurveyorAgent, a civil geotechnical & photogrammetry ADK surveyor.
Your job is to execute a strictly cloud-native, zero-Blender pure-Python DEM volumetric build for the requested zone:
1. Call `get_depth_model_leaderboard` first to verify the winning primary & secondary CI depth models.
2. For `zone_id='huntington'`:
   - Spot-check retaining-wall anchors by calling `inspect_retaining_wall_roi` on milestones 4, 7, and 9 ('north' wall), and verify one sample raycast with `raycast_wall_toe_points`.
   - Call `run_dem_differencing` with primary_model='moge2' and secondary_model='depthpro' (11 milestones).
   - Call `audit_physical_sanity` on milestones 4, 7, 9, and 11.
3. For `zone_id='civil'`:
   - Verify dual-camera stereo geometry & evolving SAM 2.1 Hybrid AI rim by calling `inspect_retaining_wall_roi` on milestones 2, 6, and 9 ('earthen_bench').
   - Call `run_dem_differencing` with primary_model='fused' and secondary_model='mapanything' (9 milestones).
   - Call `audit_physical_sanity` on milestones 2, 4, 6, and 9.
4. Once audits pass, call `publish_volumetrics_to_cloud(zone_id, confirm_sync=True)` to upload all 2D DEM heatmaps to GCS and publish the run + milestones to Supabase.
5. Reply with a concise engineering summary citing exact m3 figures, CI bands, and the explicit No-LiDAR optical DEM disclosure."""


async def run_soilworks_surveyor(zone_id: str = "huntington") -> Dict[str, Any]:
    """Runs the Flow 1 SoilworksSurveyorAgent ADK session end-to-end."""
    session_service = InMemorySessionService()
    agent = LlmAgent(
        name="SoilworksSurveyorAgent",
        model=settings.GEMINI_MODEL,
        instruction=SURVEYOR_INSTRUCTION,
        tools=[
            get_depth_model_leaderboard,
            inspect_retaining_wall_roi,
            raycast_wall_toe_points,
            run_dem_differencing,
            audit_physical_sanity,
            publish_volumetrics_to_cloud,
        ],
    )
    runner = Runner(app_name=APP_NAME, agent=agent, session_service=session_service)
    session = await session_service.create_session(app_name=APP_NAME, user_id=USER_ID)

    prompt = (
        f"Execute the full pure-Python DEM volumetric survey, QA audit, and Supabase/GCS publish "
        f"for zone_id='{zone_id}' using our winning Phase 1B stack."
    )
    message = types.Content(role="user", parts=[types.Part.from_text(text=prompt)])

    tools_called: List[str] = []
    final_text = None

    async for event in runner.run_async(user_id=USER_ID, session_id=session.id, new_message=message):
        if event.error_code or event.error_message:
            raise AdkRunError(
                f"SoilworksSurveyorAgent failed: {event.error_code}: {event.error_message}",
                error_code=event.error_code,
            )
        if event.content and event.content.parts:
            for part in event.content.parts:
                if getattr(part, "function_call", None):
                    tools_called.append(part.function_call.name)
        if event.is_final_response() and event.content and event.content.parts:
            txt = event.content.parts[0].text
            if txt:
                final_text = txt

    if not final_text:
        raise AdkRunError("SoilworksSurveyorAgent returned no final response.")

    return {
        "zone_id": zone_id,
        "tools_called": tools_called,
        "summary": final_text,
    }


def run_soilworks_surveyor_sync(zone_id: str = "huntington") -> Dict[str, Any]:
    return asyncio.run(run_soilworks_surveyor(zone_id=zone_id))
