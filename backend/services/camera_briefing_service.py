"""
Combine the observations from every camera at a milestone into one short note.

The Insights card shows one merged paragraph by default and keeps the raw per-camera
notes behind the "Show Cam 2 note" toggle. The merge is done by Gemini so the reader
gets one readable sentence instead of two overlapping camera descriptions.

Only stored data is read. The Gemini call is cached in Supabase (`insight_narratives`)
by a hash of the exact input texts, so switching between weeks is instant after the
first view.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
from typing import List, Optional, Sequence, Tuple

from google.genai import errors as genai_errors
from google.genai import types

from backend.config import settings
from backend.models.schemas import (
    CameraBriefingCamera,
    CameraBriefingResponse,
    CameraBriefingSide,
    CameraCombinedNote,
    MilestoneItem,
)
from backend.services.cloud import supabase_client
from backend.services.insights_service import check_compare
from backend.services.llm_client import LlmCallError, llm_client
from backend.services.zone_service import zone_service

logger = logging.getLogger(__name__)

CACHE_VERSION = "camera_briefing:v1"
TABLE = "insight_narratives"

CAMERA_MERGE_INSTRUCTION = (
    "You merge two fixed-camera observations of the same construction site into one concise note "
    "for a resident technical officer.\n"
    "STRICT RULES:\n"
    "- Use ONLY the supplied camera observations. Do not invent events, machinery, numbers or dates.\n"
    "- Write one or two plain sentences, no bullet points and no headings.\n"
    "- Merge overlapping points; never repeat the same fact twice.\n"
    "- Keep every number, date and unit exactly as supplied (m³, m²).\n"
    "- Do not mention 'Camera 1' or 'Camera 2'; say 'both views' only if it genuinely helps.\n"
    "- If a camera had no usable footage, say briefly that one view was unavailable.\n"
    "- Return JSON that matches the supplied schema."
)

_MISSING_NOTE_PREFIXES = ("no prior", "no frame from a ")
_MISSING_NOTE_EXACT = {"baseline reference.", "baseline reference", "baseline.", "baseline frame."}
_LABEL_PREFIX = re.compile(r"^\[[^\]]+\]:\s*")


class CameraBriefingNotFound(ValueError):
    """The requested milestone does not exist for this zone."""


def _is_baseline(cam) -> bool:
    return bool(getattr(cam, "is_baseline", False) or (cam.camera_id or "").endswith("_baseline"))


def _label(cam) -> str:
    text = re.sub(r"\s*\([^)]*\)", "", cam.camera_label or "").strip()
    return text or cam.camera_id


def _clean(text: Optional[str]) -> str:
    if not text:
        return ""
    return _LABEL_PREFIX.sub("", text).strip()


def _is_missing_placeholder(text: str) -> bool:
    low = text.lower().strip()
    return low in _MISSING_NOTE_EXACT or any(low.startswith(prefix) for prefix in _MISSING_NOTE_PREFIXES)


def _camera_notes(milestone: MilestoneItem, compare: str, current: bool) -> List[CameraBriefingCamera]:
    """The same text the card shows for each camera, including cameras with no footage."""
    notes: List[CameraBriefingCamera] = []
    for cam in milestone.cameras:
        if _is_baseline(cam):
            continue

        label = _label(cam)
        if cam.status != "ACTIVE":
            detail = _clean(cam.exclusion_detail)
            note = "No usable footage for this check" + (f" ({detail})." if detail else ".")
            notes.append(CameraBriefingCamera(
                camera_id=cam.camera_id,
                camera_label=label,
                available=False,
                note=note,
            ))
            continue

        if current:
            preferred = (
                cam.change_since_previous_week if compare == "week" else cam.change_since_previous_month
            )
            note = _clean(preferred)
            if not note or _is_missing_placeholder(note):
                note = _clean(cam.evidence)
        else:
            note = _clean(cam.evidence)

        notes.append(CameraBriefingCamera(
            camera_id=cam.camera_id,
            camera_label=label,
            available=bool(note),
            note=note or "No camera note recorded for this check.",
        ))
    return notes


def _prompt(side: str, milestone: MilestoneItem, cameras: Sequence[CameraBriefingCamera]) -> str:
    lines = [
        f"SITE CHECK: week {milestone.week}, {milestone.date}",
        f"SIDE: {side} check",
        "CAMERA OBSERVATIONS:",
    ]
    for cam in cameras:
        state = "available" if cam.available else "NO USABLE FOOTAGE"
        lines.append(f"- {cam.camera_label} ({state}): {cam.note}")
    lines += [
        "",
        'Return JSON: {"combined": "..."}',
    ]
    return "\n".join(lines)


def _cache_key(side: str, zone: str, compare: str, milestone: MilestoneItem, cameras: Sequence[CameraBriefingCamera]) -> str:
    payload = {
        "version": CACHE_VERSION,
        "model": settings.GEMINI_MODEL,
        "side": side,
        "zone": zone,
        "compare": compare,
        "date": milestone.date,
        "week": milestone.week,
        "cameras": [cam.model_dump() for cam in cameras],
    }
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:24]
    return f"{CACHE_VERSION}:{digest}"


def _cache_read(key: str) -> Optional[CameraCombinedNote]:
    try:
        rows = (
            supabase_client()
            .table(TABLE)
            .select("narrative")
            .eq("cache_key", key)
            .execute()
            .data
        )
        if not rows:
            return None
        return CameraCombinedNote.model_validate(rows[0]["narrative"])
    except Exception as exc:  # noqa: BLE001 - cache must never break the page
        logger.warning("Ignoring unreadable camera-briefing cache %s (%s)", key, exc)
        return None


def _cache_write(key: str, note: CameraCombinedNote) -> None:
    try:
        supabase_client().table(TABLE).upsert(
            {"cache_key": key, "narrative": json.loads(note.model_dump_json())}
        ).execute()
    except Exception as exc:  # noqa: BLE001 - a failed cache write is not fatal
        logger.warning("Could not cache camera briefing %s (%s)", key, exc)


class CameraBriefingService:
    async def _combine(
        self,
        side: str,
        zone: str,
        compare: str,
        milestone: MilestoneItem,
        cameras: Sequence[CameraBriefingCamera],
        refresh: bool,
    ) -> Tuple[Optional[str], bool]:
        """Return (combined note or None, came_from_cache)."""
        key = _cache_key(side, zone, compare, milestone, cameras)

        if not refresh:
            cached = _cache_read(key)
            if cached is not None and _clean(cached.combined):
                return _clean(cached.combined), True

        try:
            result = await llm_client.generate_structured(
                parts=[types.Part.from_text(text=_prompt(side, milestone, cameras))],
                schema=CameraCombinedNote,
                system_instruction=CAMERA_MERGE_INSTRUCTION,
                label=f"camera_briefing_{side}",
            )
        except (LlmCallError, genai_errors.APIError) as exc:
            logger.warning("Camera briefing failed for %s %s (%s)", zone, milestone.date, exc)
            return None, False

        text = _clean(result.combined)
        if not text:
            return None, False

        note = CameraCombinedNote(combined=text)
        _cache_write(key, note)
        return text, False

    async def brief(
        self,
        zone: str,
        current: str,
        reference: Optional[str] = None,
        compare: str = "week",
        refresh: bool = False,
    ) -> CameraBriefingResponse:
        check_compare(compare)
        timeline = zone_service.get_timeline(zone)
        by_date = {m.date: m for m in timeline.milestones}

        current_milestone = by_date.get(current)
        if current_milestone is None:
            raise CameraBriefingNotFound(f"No milestone dated {current} for zone '{zone}'.")

        prior_milestone = by_date.get(reference) if reference else None
        if reference and prior_milestone is None:
            raise CameraBriefingNotFound(f"No milestone dated {reference} for zone '{zone}'.")

        current_cameras = _camera_notes(current_milestone, compare, current=True)
        prior_cameras = _camera_notes(prior_milestone, compare, current=False) if prior_milestone else []

        tasks = [
            self._combine("current", zone, compare, current_milestone, current_cameras, refresh),
        ]
        if prior_milestone is not None:
            tasks.append(self._combine("prior", zone, compare, prior_milestone, prior_cameras, refresh))

        results = await asyncio.gather(*tasks, return_exceptions=True)

        def _result(index: int) -> Tuple[Optional[str], bool]:
            result = results[index]
            if isinstance(result, BaseException):
                logger.warning("Camera briefing task failed (%s)", result)
                return None, False
            return result

        current_combined, current_cached = _result(0)
        prior_combined: Optional[str] = None
        prior_cached = True
        if prior_milestone is not None:
            prior_combined, prior_cached = _result(1)

        current_side = CameraBriefingSide(
            week=current_milestone.week,
            date=current_milestone.date,
            combined=current_combined,
            cameras=current_cameras,
        )
        prior_side = (
            CameraBriefingSide(
                week=prior_milestone.week,
                date=prior_milestone.date,
                combined=prior_combined,
                cameras=prior_cameras,
            )
            if prior_milestone is not None
            else None
        )

        return CameraBriefingResponse(
            current=current_side,
            prior=prior_side,
            model=settings.GEMINI_MODEL,
            cached=current_cached and prior_cached,
        )


camera_briefing_service = CameraBriefingService()
