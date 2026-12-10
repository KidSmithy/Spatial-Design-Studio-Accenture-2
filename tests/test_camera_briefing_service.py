"""Camera briefing service: merge both camera notes and cache the result."""
from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, patch

from backend.models.schemas import (
    CameraCombinedNote,
    MilestoneCamera,
    MilestoneItem,
    TimelineResponse,
)
from backend.services.camera_briefing_service import camera_briefing_service
from backend.services.llm_client import LlmCallError


def _camera(
    camera_id: str,
    label: str,
    *,
    evidence: str,
    week: str | None = None,
    month: str | None = None,
    status: str = "ACTIVE",
    exclusion_detail: str | None = None,
) -> MilestoneCamera:
    return MilestoneCamera(
        camera_id=camera_id,
        camera_label=label,
        status=status,
        included=status == "ACTIVE",
        evidence=evidence,
        change_since_previous_week=week,
        change_since_previous_month=month,
        exclusion_detail=exclusion_detail,
    )


def _milestone(week: int, date: str, cameras: list[MilestoneCamera]) -> MilestoneItem:
    return MilestoneItem(
        week=week,
        date=date,
        clearance_percent=10.0,
        clearance_min_pct=10.0,
        clearance_max_pct=10.0,
        spread_pct=0.0,
        surface_scraped_pct=5.0,
        trees_boxed=0,
        verdict="CONCURRENT_AGREEMENT",
        notes="Stored provenance.",
        cameras=cameras,
    )


def _timeline(*milestones: MilestoneItem) -> TimelineResponse:
    return TimelineResponse(
        total_weeks=len(milestones),
        start_date=milestones[0].date,
        end_date=milestones[-1].date,
        milestones=list(milestones),
    )


def _two_camera_milestone(week: int, date: str) -> MilestoneItem:
    return _milestone(
        week,
        date,
        [
            _camera("cam1", "Camera 1", evidence=f"Cam 1 evidence {week}.", week=f"Cam 1 week {week}.", month=f"Cam 1 month {week}."),
            _camera("cam2", "Camera 2", evidence=f"Cam 2 evidence {week}.", week=f"Cam 2 week {week}.", month=f"Cam 2 month {week}."),
        ],
    )


def test_brief_merges_every_camera_and_caches():
    prior = _two_camera_milestone(4, "2025-10-29")
    current = _two_camera_milestone(5, "2025-11-05")
    timeline = _timeline(prior, current)

    seen_prompts: list[str] = []

    async def fake_structured(parts, schema, system_instruction, **kwargs):
        seen_prompts.append(parts[0].text)
        return CameraCombinedNote(combined=f"{kwargs['label']} merged")

    with (
        patch("backend.services.camera_briefing_service.zone_service.get_timeline", return_value=timeline),
        patch("backend.services.camera_briefing_service._cache_read", return_value=None),
        patch("backend.services.camera_briefing_service._cache_write", return_value=None),
        patch("backend.services.camera_briefing_service.llm_client.generate_structured", new=AsyncMock(side_effect=fake_structured)) as mocked,
    ):
        result = asyncio.run(
            camera_briefing_service.brief(
                zone="civil",
                current="2025-11-05",
                reference="2025-10-29",
                compare="week",
            )
        )

    assert result.current.week == 5
    assert result.prior is not None and result.prior.week == 4
    assert result.current.combined == "camera_briefing_current merged"
    assert result.prior.combined == "camera_briefing_prior merged"
    assert [c.camera_id for c in result.current.cameras] == ["cam1", "cam2"]
    assert mocked.await_count == 2
    assert any("Cam 1 week 5." in prompt and "Cam 2 week 5." in prompt for prompt in seen_prompts)
    assert any("Cam 1 evidence 4." in prompt and "Cam 2 evidence 4." in prompt for prompt in seen_prompts)


def test_brief_keeps_offline_camera_slot():
    current = _milestone(
        2,
        "2025-10-15",
        [
            _camera("cam1", "Camera 1", evidence="Trenching on the western lot.", week="Trenching advanced."),
            _camera(
                "cam2",
                "Camera 2",
                evidence="",
                status="NO_FOOTAGE",
                exclusion_detail="2025-10-15 is outside its footage.",
            ),
        ],
    )

    prompts: list[str] = []

    async def fake_structured(parts, schema, system_instruction, **kwargs):
        prompts.append(parts[0].text)
        return CameraCombinedNote(combined="One view was unavailable; trenching advanced.")

    with (
        patch("backend.services.camera_briefing_service.zone_service.get_timeline", return_value=_timeline(current)),
        patch("backend.services.camera_briefing_service._cache_read", return_value=None),
        patch("backend.services.camera_briefing_service._cache_write", return_value=None),
        patch("backend.services.camera_briefing_service.llm_client.generate_structured", new=AsyncMock(side_effect=fake_structured)),
    ):
        result = asyncio.run(camera_briefing_service.brief(zone="civil", current="2025-10-15"))

    assert result.prior is None
    assert len(result.current.cameras) == 2
    assert result.current.cameras[1].available is False
    assert "No usable footage" in result.current.cameras[1].note
    assert "NO USABLE FOOTAGE" in prompts[0]


def test_brief_uses_month_comparison_for_current_side():
    current = _two_camera_milestone(8, "2025-11-26")

    async def fake_structured(parts, schema, system_instruction, **kwargs):
        return CameraCombinedNote(combined="Merged month note.")

    with (
        patch("backend.services.camera_briefing_service.zone_service.get_timeline", return_value=_timeline(current)),
        patch("backend.services.camera_briefing_service._cache_read", return_value=None),
        patch("backend.services.camera_briefing_service._cache_write", return_value=None),
        patch("backend.services.camera_briefing_service.llm_client.generate_structured", new=AsyncMock(side_effect=fake_structured)),
    ):
        result = asyncio.run(camera_briefing_service.brief(zone="civil", current="2025-11-26", compare="month"))

    assert result.current.cameras[0].note == "Cam 1 month 8."
    assert result.current.cameras[1].note == "Cam 2 month 8."


def test_brief_ignores_baseline_placeholder_comparison():
    current = _milestone(
        4,
        "2025-10-29",
        [
            _camera("cam1", "Camera 1", evidence="Excavators benched the pit.", week="Crews deepened the pit."),
            _camera("cam2", "Camera 2", evidence="Initial earthworks exposed subsoil.", week="Baseline frame."),
        ],
    )

    async def fake_structured(parts, schema, system_instruction, **kwargs):
        return CameraCombinedNote(combined="Merged note.")

    with (
        patch("backend.services.camera_briefing_service.zone_service.get_timeline", return_value=_timeline(current)),
        patch("backend.services.camera_briefing_service._cache_read", return_value=None),
        patch("backend.services.camera_briefing_service._cache_write", return_value=None),
        patch("backend.services.camera_briefing_service.llm_client.generate_structured", new=AsyncMock(side_effect=fake_structured)),
    ):
        result = asyncio.run(camera_briefing_service.brief(zone="civil", current="2025-10-29"))

    assert result.current.cameras[1].note == "Initial earthworks exposed subsoil."


def test_brief_returns_raw_notes_when_ai_fails():
    current = _two_camera_milestone(5, "2025-11-05")

    with (
        patch("backend.services.camera_briefing_service.zone_service.get_timeline", return_value=_timeline(current)),
        patch("backend.services.camera_briefing_service._cache_read", return_value=None),
        patch("backend.services.camera_briefing_service._cache_write", return_value=None),
        patch(
            "backend.services.camera_briefing_service.llm_client.generate_structured",
            new=AsyncMock(side_effect=LlmCallError("model unavailable")),
        ),
    ):
        result = asyncio.run(camera_briefing_service.brief(zone="civil", current="2025-11-05"))

    assert result.current.combined is None
    assert len(result.current.cameras) == 2
    assert result.current.cameras[0].note == "Cam 1 week 5."


def test_brief_uses_cache_without_calling_the_model():
    current = _two_camera_milestone(5, "2025-11-05")

    with (
        patch("backend.services.camera_briefing_service.zone_service.get_timeline", return_value=_timeline(current)),
        patch(
            "backend.services.camera_briefing_service._cache_read",
            return_value=CameraCombinedNote(combined="Cached combined note."),
        ),
        patch("backend.services.camera_briefing_service._cache_write", return_value=None),
        patch(
            "backend.services.camera_briefing_service.llm_client.generate_structured",
            new=AsyncMock(),
        ) as mocked,
    ):
        result = asyncio.run(camera_briefing_service.brief(zone="civil", current="2025-11-05"))

    assert result.current.combined == "Cached combined note."
    assert result.cached is True
    mocked.assert_not_awaited()
