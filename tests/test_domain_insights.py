"""Verify zero google-adk imports remain in backend/ and domain-split insights routing works."""
import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, patch

from backend.models.schemas import (
    CategorizedChange,
    ExecutiveBriefing,
    GeometryMetrics,
    InsightFrame,
    InsightMilestone,
    InsightSeriesPoint,
    InsightStats,
    InsightsNarrative,
    InsightsResponse,
    SITE_WORK_DEMOLITION,
    SITE_WORK_GROUND_WORKS,
)
from backend.services.narrative_service import (
    DEMOLITION_MONTHLY_NARRATIVE_INSTRUCTION,
    DEMOLITION_WEEKLY_NARRATIVE_INSTRUCTION,
    GROUNDWORKS_MONTHLY_NARRATIVE_INSTRUCTION,
    GROUNDWORKS_WEEKLY_NARRATIVE_INSTRUCTION,
    facts_for_demolition,
    facts_for_groundworks,
    narrative_service,
)


def test_zero_google_adk_in_backend():
    backend_root = Path(__file__).resolve().parent.parent / "backend"
    assert not (backend_root / "agents").exists(), "Legacy backend/agents directory should be deleted"
    offenders = []
    for py_file in backend_root.rglob("*.py"):
        text = py_file.read_text(encoding="utf-8", errors="ignore")
        if "google.adk" in text or "from backend.agents" in text:
            offenders.append(str(py_file))
    assert offenders == [], f"Unexpected ADK references found: {offenders}"


def _sample_insights(zone: str, work_type: str, geo: GeometryMetrics) -> InsightsResponse:
    return InsightsResponse(
        start="2026-02-05",
        end="2026-02-05",
        label="Week 6 (2026-02-05)",
        site_work_type=work_type,
        zone=zone,
        stats=InsightStats(
            milestones=1,
            start_clearance_percent=28.8,
            end_clearance_percent=geo.progress_percent,
            clearance_change=round(geo.progress_percent - 28.8, 1),
            end_surface_scraped_pct=geo.secondary_percent,
            trees_boxed=0,
            disputes=0,
            occluded_readings=0,
            single_source_milestones=1,
            average_spread_pct=0.0,
        ),
        series=[
            InsightSeriesPoint(week=6, date="2026-02-05", clearance_percent=geo.progress_percent, surface_scraped_pct=geo.secondary_percent, verdict="SINGLE_SOURCE", in_period=True)
        ],
        events=[],
        milestones=[
            InsightMilestone(
                week=6,
                date="2026-02-05",
                clearance_percent=geo.progress_percent,
                change_from_previous=55.5,
                reference_label="previous week",
                change_vs_reference=55.5,
                verdict="SINGLE_SOURCE",
                reasoning="Measured from 3D geometry.",
                frames=[
                    InsightFrame(
                        camera_id=f"{zone}_cam",
                        camera_label=f"{zone} cam",
                        timestamp="2026-02-05T12:00:00",
                        frame_url="/media/frames/test.jpg",
                        included=True,
                        evidence="Heavy activity observed.",
                        clearance_percent=geo.progress_percent,
                        comparison="Major structural change.",
                    )
                ],
                geometry=geo,
            )
        ],
    )


def test_domain_split_narrative_routing():
    dem_geo = GeometryMetrics(
        source="blender_stl_cad",
        primary_label="Demolished (3D STL)",
        secondary_label="Rubble cleared",
        progress_percent=84.3,
        secondary_percent=0.0,
        standing_m3=900.0,
        removed_m3=4800.0,
        rubble_m3=3640.0,
    )
    gw_geo = GeometryMetrics(
        source="dual_cam_optical_dem",
        primary_label="Excavated (3D DEM)",
        secondary_label="Active pit area",
        progress_percent=29.2,
        secondary_percent=56.2,
        weekly_cut_m3=260.6,
        weekly_fill_m3=0.1,
        cum_net_excavated_m3=290.7,
        active_pit_area_m2=512.9,
        site_area_m2=912.7,
        ci_pct=17.6,
    )

    dem_resp = _sample_insights("cambridge", SITE_WORK_DEMOLITION, dem_geo)
    gw_resp = _sample_insights("civil", SITE_WORK_GROUND_WORKS, gw_geo)

    assert "3D STL Structural Teardown" in facts_for_demolition(dem_resp)
    assert "3,640.0 m³" in facts_for_demolition(dem_resp)
    assert "Civil Groundworks / Soilworks" in facts_for_groundworks(gw_resp)
    assert "290.7 m³" in facts_for_groundworks(gw_resp)

    seen_instructions = []

    async def fake_structured(parts, schema, system_instruction, **kwargs):
        seen_instructions.append(system_instruction)
        if schema is InsightsNarrative:
            return InsightsNarrative(
                headline="Test headline.",
                summary="Test summary.",
                key_findings=["Finding 1."],
                recommendations=[],
                caveats=[],
            )
        is_dem = "demolition" in system_instruction.lower()
        is_month = "FINANCIAL" in system_instruction
        c1 = "DEMOLITION" if is_dem else "EXCAVATION"
        c3 = "FINANCIAL" if is_month else "MONITORING"
        t3 = "Monthly claim totals S$500,000 with S$700,000 remaining." if is_month else "Single camera unobstructed."
        return ExecutiveBriefing(
            headline="Exec headline.",
            key_changes=[
                CategorizedChange(category=c1, text="Primary physical work advanced cleanly."),
                CategorizedChange(category="SITE STATUS", text="Site footprint matches 3D geometry."),
                CategorizedChange(category=c3, text=t3),
            ],
            action_items=[],
            disclaimers=[],
        )

    with (
        patch("backend.services.narrative_service._cache_has", return_value=False),
        patch("backend.services.narrative_service._cache_write", return_value=None),
        patch("backend.services.narrative_service.get_volumetrics", side_effect=Exception("skip")),
        patch("backend.services.narrative_service.llm_client.generate_structured", new=AsyncMock(side_effect=fake_structured)),
    ):
        out_dem = asyncio.run(narrative_service.narrate(dem_resp, refresh=True))
        assert out_dem.executive is not None
        assert DEMOLITION_WEEKLY_NARRATIVE_INSTRUCTION in seen_instructions

        seen_instructions.clear()
        dem_month = dem_resp.model_copy(update={"compare": "month"})
        asyncio.run(narrative_service.narrate(dem_month, refresh=True))
        assert DEMOLITION_MONTHLY_NARRATIVE_INSTRUCTION in seen_instructions

        seen_instructions.clear()
        with patch("backend.services.narrative_service.get_volumetrics", return_value={"milestones": []}):
            out_gw = asyncio.run(narrative_service.narrate(gw_resp, refresh=True))
        assert out_gw.executive is not None
        assert GROUNDWORKS_WEEKLY_NARRATIVE_INSTRUCTION in seen_instructions

        seen_instructions.clear()
        gw_month = gw_resp.model_copy(update={"compare": "month"})
        with patch("backend.services.narrative_service.get_volumetrics", return_value={"milestones": []}):
            asyncio.run(narrative_service.narrate(gw_month, refresh=True))
        assert GROUNDWORKS_MONTHLY_NARRATIVE_INSTRUCTION in seen_instructions
