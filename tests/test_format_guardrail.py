"""Unit tests for Pass/Fail Format Guardrails, Monthly Financials, Deterministic Headlines & Repair Loop."""
import asyncio
from unittest.mock import AsyncMock, patch

from backend.models.schemas import (
    CategorizedChange,
    ExecutiveBriefing,
    GeometryMetrics,
    InsightMilestone,
    InsightSeriesPoint,
    InsightStats,
    InsightsNarrative,
    InsightsResponse,
    MilestoneItem,
    SITE_WORK_DEMOLITION,
    SITE_WORK_GROUND_WORKS,
    SceneObservation,
)
from backend.services.format_guardrail import (
    build_deterministic_headline,
    check_executive_briefing,
    check_scene_observation,
    normalize_text,
)
from backend.services.insights_service import compute_monthly_financials
from backend.services.narrative_service import narrative_service


def test_normalize_text_units_dates_and_punctuation():
    raw = "Cut volume rose by 260.6 m3 over 512.9 m2 on 2025-10-22"
    out = normalize_text(raw)
    assert out == "Cut volume rose by 260.6 m³ over 512.9 m² on 22 Oct 2025."


def test_scene_observation_guardrail_pass_and_fail():
    good = SceneObservation(
        site_in_view=True,
        canopy_occlusion_observed=False,
        boxed_trees_visible=0,
        evidence="The main brick wing has been demolished into a wide rubble field.",
        change_since_previous_week="Excavators brought down the north facade and upper stories since last week.",
        change_since_previous_month="Nearly the entire superstructure has been removed compared with last month.",
    )
    res = check_scene_observation(good, domain="demolition")
    assert res.passed is True
    assert res.violations == []

    bad = SceneObservation(
        site_in_view=True,
        canopy_occlusion_observed=False,
        boxed_trees_visible=0,
        evidence="First sentence here. Second sentence violates the rule and mentions SINGLE_SOURCE verdict.",
        change_since_previous_week="Surface scraped increased dramatically across the site.",
        change_since_previous_month="One clean sentence describing monthly rubble removal.",
    )
    res_bad = check_scene_observation(bad, domain="demolition")
    assert res_bad.passed is False
    joined = " ".join(res_bad.violations).lower()
    assert "exactly 1 sentence" in joined
    assert "single_source" in joined
    assert "surface scraped" in joined


def test_executive_briefing_guardrail_week_and_month():
    good_week = ExecutiveBriefing(
        headline="Excavation reached 29.2% (+26.2%) on 22 Oct 2025 — 261 m³ cut, 56.2% active pit.",
        key_changes=[
            CategorizedChange(category="EXCAVATION", text="Weekly cut removed 260.6 m³ across the western pit bench."),
            CategorizedChange(category="SITE STATUS", text="Active pit area expanded to 512.9 m² (56.2% of footprint)."),
            CategorizedChange(category="MONITORING", text="Two hydraulic excavators active on site with clear Camera 1 view."),
        ],
    )
    assert check_executive_briefing(good_week, domain="groundworks", compare="week").passed is True

    bad_month = ExecutiveBriefing(
        headline="Month headline.",
        key_changes=[
            CategorizedChange(category="EXCAVATION", text="Monthly cut advanced cleanly."),
            CategorizedChange(category="SITE STATUS", text="Pit area reached 56.2%."),
            CategorizedChange(category="FINANCIAL", text="Monthly claim increased significantly without citing currency."),
        ],
    )
    res = check_executive_briefing(bad_month, domain="groundworks", compare="month")
    assert res.passed is False
    assert any("S$" in v for v in res.violations)


def _milestone(week: int, date: str, pct: float, sec: float) -> MilestoneItem:
    return MilestoneItem(
        week=week,
        date=date,
        clearance_percent=pct,
        clearance_min_pct=pct,
        clearance_max_pct=pct,
        spread_pct=0.0,
        surface_scraped_pct=sec,
        trees_boxed=0,
        verdict="SINGLE_SOURCE",
        notes="",
        cameras=[],
    )


def test_monthly_financials_matches_overview_model():
    start = _milestone(5, "2026-01-29", 28.8, 0.0)
    end = _milestone(9, "2026-02-26", 100.0, 96.2)
    fin = compute_monthly_financials("cambridge", start, end, "2026-02")
    assert fin.contract_total_sgd == 1_200_000
    assert fin.is_simulated is False
    # (100 - 28.8)% * 720,000 + (96.2 - 0)% * 480,000 = 512,640 + 461,760 = 974,400
    assert fin.earned_this_month_sgd == 974_400
    assert fin.cumulative_earned_sgd == 1_181_760
    assert fin.remaining_contract_sgd == 18_240

    # Civil is simulated
    c_fin = compute_monthly_financials("civil", _milestone(1, "2025-10-08", 0.0, 0.0), _milestone(4, "2025-10-29", 64.4, 56.6), "2025-10")
    assert c_fin.is_simulated is True
    assert c_fin.contract_total_sgd == 1_200_000
    assert c_fin.earned_this_month_sgd == round(0.644 * 850_000) + round(0.566 * 350_000)


def test_deterministic_headlines_week_and_month():
    spidle_geo = GeometryMetrics(
        source="blender_stl_cad",
        primary_label="Demolished (3D STL)",
        secondary_label="Site cleared",
        progress_percent=67.6,
        secondary_percent=67.6,
        standing_m3=597.1,
        removed_m3=1247.1,
        rubble_m3=0.0,
    )
    spidle_week = InsightsResponse(
        start="2025-10-22",
        end="2025-10-22",
        label="Week 4 (2025-10-22)",
        site_work_type=SITE_WORK_DEMOLITION,
        zone="spidle",
        compare="week",
        stats=InsightStats(
            milestones=1, start_clearance_percent=22.6, end_clearance_percent=67.6, clearance_change=45.0,
            end_surface_scraped_pct=67.6, trees_boxed=0, disputes=0, occluded_readings=0,
            single_source_milestones=1, average_spread_pct=0.0,
        ),
        series=[InsightSeriesPoint(week=4, date="2025-10-22", clearance_percent=67.6, surface_scraped_pct=67.6, verdict="SINGLE_SOURCE", in_period=True)],
        events=[],
        milestones=[InsightMilestone(week=4, date="2025-10-22", clearance_percent=67.6, verdict="SINGLE_SOURCE", reasoning="", frames=[], geometry=spidle_geo)],
    )
    h_wk = build_deterministic_headline(spidle_week)
    assert h_wk == "Demolition reached 67.6% (+45.0%) on 22 Oct 2025 — 1,247 m³ removed, 597 m³ standing."
    assert h_wk.count("67.6%") == 1

    fin = compute_monthly_financials("spidle", _milestone(1, "2025-10-01", 0.0, 0.0), _milestone(5, "2025-10-29", 91.9, 91.9), "2025-10")
    spidle_month = spidle_week.model_copy(update={
        "compare": "month",
        "monthly_financials": fin,
        "stats": spidle_week.stats.model_copy(update={"end_clearance_percent": 91.9, "clearance_change": 91.9}),
    })
    h_mo = build_deterministic_headline(spidle_month)
    assert "October 2025" in h_mo
    assert f"S${fin.earned_this_month_sgd:,} earned this month" in h_mo


def test_narrative_guardrail_triggers_one_shot_repair():
    fin = compute_monthly_financials("civil", _milestone(1, "2025-10-08", 0.0, 0.0), _milestone(4, "2025-10-29", 64.4, 56.6), "2025-10")
    resp = InsightsResponse(
        start="2025-10-01", end="2025-10-31", label="October 2025",
        site_work_type=SITE_WORK_GROUND_WORKS, zone="civil", compare="month",
        monthly_financials=fin,
        stats=InsightStats(
            milestones=4, start_clearance_percent=0.0, end_clearance_percent=64.4, clearance_change=64.4,
            end_surface_scraped_pct=56.6, trees_boxed=1, disputes=0, occluded_readings=0,
            single_source_milestones=4, average_spread_pct=0.0,
        ),
        series=[InsightSeriesPoint(week=4, date="2025-10-29", clearance_percent=64.4, surface_scraped_pct=56.6, verdict="SINGLE_SOURCE", in_period=True)],
        events=[],
        milestones=[InsightMilestone(week=4, date="2025-10-29", clearance_percent=64.4, verdict="SINGLE_SOURCE", reasoning="", frames=[])],
    )

    exec_calls = []

    async def fake_structured(parts, schema, system_instruction, label="", **kwargs):
        if schema is InsightsNarrative:
            return InsightsNarrative(
                headline="Ignored LLM headline", summary="Monthly earthworks advanced.",
                key_findings=["Cut reached 642 m3."], recommendations=[], caveats=[],
            )
        exec_calls.append(label)
        if len(exec_calls) == 1:
            # First attempt fails guardrail (wrong categories + missing S$)
            return ExecutiveBriefing(
                headline="Bad",
                key_changes=[CategorizedChange(category="WRONG", text="Missing financial slot.")],
            )
        # Second attempt (repair pass) passes guardrail
        return ExecutiveBriefing(
            headline="Repaired",
            key_changes=[
                CategorizedChange(category="EXCAVATION", text="Bulk excavation reached 64.4% in October 2025."),
                CategorizedChange(category="SITE STATUS", text="Active pit footprint expanded to 56.6% of site area."),
                CategorizedChange(category="FINANCIAL", text=f"Monthly claim totals S${fin.earned_this_month_sgd:,} of S$1,200,000 contract."),
            ],
        )

    with (
        patch("backend.services.narrative_service._cache_has", return_value=False),
        patch("backend.services.narrative_service._cache_write", return_value=None),
        patch("backend.services.narrative_service.get_volumetrics", return_value={"milestones": []}),
        patch("backend.services.narrative_service.llm_client.generate_structured", new=AsyncMock(side_effect=fake_structured)),
    ):
        out = asyncio.run(narrative_service.narrate(resp, refresh=True))

    assert len(exec_calls) == 2
    assert exec_calls[1].endswith("_repair")
    assert [c.category for c in out.executive.key_changes] == ["EXCAVATION", "SITE STATUS", "FINANCIAL"]
    assert f"S${fin.earned_this_month_sgd:,}" in out.headline
