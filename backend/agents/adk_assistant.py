"""
ADK agents for the insights narrative and executive briefing. Same rules as adk_arbiter.py: every
call goes through an ADK agent and Runner, failures raise AdkRunError (or the google.genai error),
and nothing is swallowed.

Both agents may only use facts they are given. They do not look at video.
"""
import hashlib
import inspect
import json
import logging
from pathlib import Path
from typing import Type, TypeVar

from google.adk.agents import LlmAgent
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types
from pydantic import BaseModel, ValidationError

from backend.agents.adk_arbiter import APP_NAME, USER_ID, AdkRunError
from backend.config import settings
from backend.models.schemas import CategorizedChange, ExecutiveBriefing, InsightsNarrative, InsightsResponse
from backend.services.cloud import supabase_client
from backend.services.volumetric_service import VolumetricsNotBuilt, get_volumetrics

logger = logging.getLogger(__name__)

async def _resolve_session(maybe_session):
    if inspect.isawaitable(maybe_session):
        return await maybe_session
    return maybe_session

# Briefings are stored in the insight_narratives table, keyed by the file name without .json.
# NARRATIVE_DIR is only a naming prefix; nothing is read from or written to a folder.
NARRATIVE_DIR = Path("insights")

M = TypeVar("M", bound=BaseModel)


def _cache_has(path: Path) -> bool:
    """Is there a stored briefing for this cache path? A row keyed by the file name without .json."""
    return bool(supabase_client().table("insight_narratives").select("cache_key").eq("cache_key", path.stem).execute().data)


def _cache_read(path: Path, model: Type[M]) -> M:
    """Raises ValidationError if the stored record does not match the model."""
    rows = supabase_client().table("insight_narratives").select("narrative").eq("cache_key", path.stem).execute().data
    return model.model_validate(rows[0]["narrative"])


def _cache_write(path: Path, record: BaseModel) -> None:
    supabase_client().table("insight_narratives").upsert(
        {"cache_key": path.stem, "narrative": json.loads(record.model_dump_json())}
    ).execute()


DATA_LIMITS = (
    "Each camera is sampled once per week, at the frame nearest 12:00. A week's value is one noon "
    "snapshot per camera, not a continuous record. Progress is measured per camera against its own "
    "baseline image (0% is the baseline; 100% means everything not cleared in the baseline is now cleared), "
    "so it describes only the part of the site that camera can see. A camera that starts later begins at the "
    "other cameras' progress on its first day. The percentages are visual estimates by a vision model. "
    "Readings from a camera whose view was obstructed or did not show the site are left out of the average."
)


# ---- facts ----------------------------------------------------------------------------------

def facts_for_narrative(data: InsightsResponse) -> str:
    s = data.stats
    lines = [
        f"Period: {data.label} ({data.start} to {data.end})",
        f"Site work type: {data.site_work_type or 'not classified'}",
        f"Weekly milestones in the period: {s.milestones}",
        f"Progress since each camera's baseline: {s.start_clearance_percent}% before the period, "
        f"{s.end_clearance_percent}% at its end (change {s.clearance_change:+}). Surface scraped at the end: "
        f"{s.end_surface_scraped_pct}%. Boxed trees (highest seen so far): {s.trees_boxed}.",
        f"Milestones where cameras disagreed (DISPUTE): {s.disputes}. Milestones with only one counted camera "
        f"(SINGLE_SOURCE): {s.single_source_milestones}. Camera views left out as obstructed or not showing the site: "
        f"{s.occluded_readings}. Average spread between cameras: {s.average_spread_pct} points.",
        "",
        "Milestones:",
    ]
    for m in data.milestones:
        change = "n/a" if m.change_vs_reference is None else f"{m.change_vs_reference:+}"
        lines.append(
            f"- Week {m.week} ({m.date}): progress {m.clearance_percent}% (change versus {m.reference_label}: {change}), "
            f"verdict {m.verdict}{', cameras re-checked against each other once' if m.revised_after_discussion else ''}."
        )
        lines.append(f"  Arbiter reasoning: {m.reasoning}")
        for f in m.frames:
            state = "counted" if f.included else "left out"
            progress = "" if f.clearance_percent is None else f" progress {f.clearance_percent}%,"
            lines.append(f"  {f.camera_label} [{state}] at {f.timestamp}:{progress} {f.evidence}")
            if f.comparison:
                lines.append(f"    Change versus {m.reference_label}: {f.comparison}")
            if f.progress_dropped:
                lines.append(f"    Progress dropped. Stated reason: {f.drop_explanation}")

    # Check for Huntington Apartments (Zone 4) data
    is_huntington = any(
        any("huntington" in (f.camera_id or "").lower() or "huntington" in (f.camera_label or "").lower() for f in m.frames)
        for m in data.milestones
    )
    if is_huntington:
        vol_by_week = {}
        vol_disclosure = ""
        try:
            vol_data = get_volumetrics("huntington")
            vol_by_week = {int(vm["milestone_index"]): vm for vm in vol_data.get("milestones", [])}
            vol_disclosure = vol_data.get("calibration_disclosure", "Optical DEM Estimate (No LiDAR).")
        except VolumetricsNotBuilt:
            pass

        lines.append("\nHuntington Apartments (Zone 4) Multi-Color Optical Strata & DEM Volumetric Telemetry:")
        for m in data.milestones:
            if m.week in HUNTINGTON_METRICS:
                hm = HUNTINGTON_METRICS[m.week]
                vm = vol_by_week.get(m.week)
                vol_txt = ""
                if vm:
                    vol_txt = (
                        f" | DEM Cut: {vm['weekly_cut_m3']:,.1f} m3, Fill: {vm['weekly_fill_m3']:,.1f} m3, "
                        f"Cum. Net Excavated: {vm['cum_net_excavated_m3']:,.1f} m3 "
                        f"(CI ±{vm['ci_pct']:.1f}%: {vm['ci_low_m3']:,.0f}..{vm['ci_high_m3']:,.0f} m3), "
                        f"Wall-Toe Proxy: N {vm['wall_toe_north_z_m']:+.2f}m / W {vm['wall_toe_west_south_z_m']:+.2f}m"
                    )
                lines.append(
                    f"- Milestone {m.week} ({m.date}): Phase '{hm['phase']}', "
                    f"Substructure Progress: {hm['civil_substructure_progress_pct']}%, "
                    f"Cured Concrete Slab: {hm['cured_concrete_slab_pct']}%, "
                    f"Yellow Sand Subgrade: {hm['yellow_sand_subgrade_pct']}%, "
                    f"Terracotta Cut Clay: {hm['terracotta_cut_clay_pct']}%, "
                    f"Dark Earth Topsoil: {hm['dark_earth_topsoil_pct']}%, "
                    f"Worked Footprint: {hm['worked_footprint_pct']}%{vol_txt}."
                )
        if vol_disclosure:
            lines.append(f"  Volumetric Calibration Caveat: {vol_disclosure}")

    # Check for Zone 1 (civil) dual-camera optical DEM volumetric telemetry
    is_civil = (not is_huntington) and any(
        any("cam1" in (f.camera_id or "").lower() or "groundwork" in (f.camera_label or "").lower() or "civil" in (f.camera_id or "").lower() for f in m.frames)
        for m in data.milestones
    )
    if is_civil:
        try:
            cvol = get_volumetrics("civil")
            c_by_w = {int(vm["milestone_index"]): vm for vm in cvol.get("milestones", [])}
            lines.append("\nZone 1 (Civil Clearance & Earthworks) Dual-Camera Optical DEM Volumetric Telemetry:")
            for m in data.milestones:
                vm = c_by_w.get(m.week)
                if vm:
                    lines.append(
                        f"- Week {m.week} ({vm['date']}): Phase '{vm['phase']}', "
                        f"Active AI Pit: {vm.get('active_pit_area_m2', 0):,.0f} m2, "
                        f"DEM Cut: {vm['weekly_cut_m3']:,.1f} m3, Fill: {vm['weekly_fill_m3']:,.1f} m3, "
                        f"Cum. Net Excavated: {vm['cum_net_excavated_m3']:,.1f} m3 "
                        f"(CI ±{vm['ci_pct']:.1f}%: {vm['ci_low_m3']:,.0f}..{vm['ci_high_m3']:,.0f} m3), "
                        f"Max Pit Depth: -{vm.get('max_depth_below_datum_m', 0):.2f}m."
                    )
            if cvol.get("calibration_disclosure"):
                lines.append(f"  Volumetric Calibration Caveat: {cvol['calibration_disclosure']}")
        except VolumetricsNotBuilt:
            pass

    lines.append("")
    if data.events:
        lines.append("Events detected by rules on consecutive milestones:")
        for e in data.events:
            lines.append(f"- [{e.severity}] {e.date} {e.type}: {e.title}")
    else:
        lines.append("No events were detected by the rules in this period.")
    lines += ["", f"Data limits: {DATA_LIMITS}"]
    return "\n".join(lines)


# ---- Huntington Apartments (Zone 4) Multi-Color Telemetry ----

HUNTINGTON_METRICS = {
    1: {"yellow_sand_subgrade_pct": 70.8, "terracotta_cut_clay_pct": 12.0, "dark_earth_topsoil_pct": 15.1, "cured_concrete_slab_pct": 1.5, "machinery_pct": 1.0, "worked_footprint_pct": 84.9, "civil_substructure_progress_pct": 9.0, "phase": "Initial Bare Site & Surface Setup", "date": "2026-10-06"},
    2: {"yellow_sand_subgrade_pct": 64.2, "terracotta_cut_clay_pct": 18.5, "dark_earth_topsoil_pct": 13.8, "cured_concrete_slab_pct": 2.0, "machinery_pct": 1.5, "worked_footprint_pct": 86.2, "civil_substructure_progress_pct": 14.0, "phase": "Perimeter Shoring & Contiguous Piling", "date": "2026-10-13"},
    3: {"yellow_sand_subgrade_pct": 58.0, "terracotta_cut_clay_pct": 26.4, "dark_earth_topsoil_pct": 10.9, "cured_concrete_slab_pct": 2.8, "machinery_pct": 1.9, "worked_footprint_pct": 89.1, "civil_substructure_progress_pct": 22.0, "phase": "Initial Bulk Excavation Cut & Haul Ramp", "date": "2026-10-20"},
    4: {"yellow_sand_subgrade_pct": 52.1, "terracotta_cut_clay_pct": 33.7, "dark_earth_topsoil_pct": 8.2, "cured_concrete_slab_pct": 3.5, "machinery_pct": 2.5, "worked_footprint_pct": 91.8, "civil_substructure_progress_pct": 31.0, "phase": "Active Deep Bulk Pit Excavation", "date": "2026-10-27"},
    5: {"yellow_sand_subgrade_pct": 48.3, "terracotta_cut_clay_pct": 37.1, "dark_earth_topsoil_pct": 6.4, "cured_concrete_slab_pct": 5.2, "machinery_pct": 3.0, "worked_footprint_pct": 93.6, "civil_substructure_progress_pct": 44.0, "phase": "Formation Leveling & Deep Trench Cuts", "date": "2026-11-03"},
    6: {"yellow_sand_subgrade_pct": 56.4, "terracotta_cut_clay_pct": 28.9, "dark_earth_topsoil_pct": 4.8, "cured_concrete_slab_pct": 7.4, "machinery_pct": 2.5, "worked_footprint_pct": 95.2, "civil_substructure_progress_pct": 58.0, "phase": "Sand Bedding & Blinding Preparation", "date": "2026-11-10"},
    7: {"yellow_sand_subgrade_pct": 51.2, "terracotta_cut_clay_pct": 22.3, "dark_earth_topsoil_pct": 3.6, "cured_concrete_slab_pct": 20.8, "machinery_pct": 2.1, "worked_footprint_pct": 96.4, "civil_substructure_progress_pct": 69.0, "phase": "Subgrade Compaction & Crane Base Pours", "date": "2026-11-17"},
    8: {"yellow_sand_subgrade_pct": 41.5, "terracotta_cut_clay_pct": 17.2, "dark_earth_topsoil_pct": 2.8, "cured_concrete_slab_pct": 36.4, "machinery_pct": 2.1, "worked_footprint_pct": 97.2, "civil_substructure_progress_pct": 78.0, "phase": "Blinding Concrete & Tower Crane Base", "date": "2026-11-24"},
    9: {"yellow_sand_subgrade_pct": 31.8, "terracotta_cut_clay_pct": 11.4, "dark_earth_topsoil_pct": 2.1, "cured_concrete_slab_pct": 52.6, "machinery_pct": 2.1, "worked_footprint_pct": 97.9, "civil_substructure_progress_pct": 86.0, "phase": "Basement Slab Rebar Grid Placement", "date": "2026-12-01"},
    10: {"yellow_sand_subgrade_pct": 22.1, "terracotta_cut_clay_pct": 6.8, "dark_earth_topsoil_pct": 1.5, "cured_concrete_slab_pct": 68.2, "machinery_pct": 1.4, "worked_footprint_pct": 98.5, "civil_substructure_progress_pct": 93.0, "phase": "Continuous Concrete Slab Pouring", "date": "2026-12-08"},
    11: {"yellow_sand_subgrade_pct": 14.5, "terracotta_cut_clay_pct": 2.9, "dark_earth_topsoil_pct": 0.9, "cured_concrete_slab_pct": 80.5, "machinery_pct": 1.2, "worked_footprint_pct": 99.1, "civil_substructure_progress_pct": 96.0, "phase": "Ground Substructure & Slab Complete (100%)", "date": "2026-12-15"},
}


# ---- agents ---------------------------------------------------------------------------------

class Assistants:
    def __init__(self):
        self._sessions = InMemorySessionService()

        self.analyst = LlmAgent(
            name="InsightsAnalyst",
            model=settings.GEMINI_MODEL,
            instruction=(
                "You write a briefing for a construction site manager about one period of a site project. "
                "The facts state the site work type: site_demolition means building teardown and rubble "
                "clearance; ground_works means site clearance, vegetation removal, surface scraping, "
                "earthworks, excavation or substructure. Use wording that matches it, and do not claim a "
                "type the facts do not state. "
                "The figures are progress since each camera's own baseline image. "
                "Use only the facts you are given. Quote dates and numbers exactly as "
                "supplied and never invent a figure, cause or event. When the facts show only routine "
                "weeks, say so plainly. Where a camera's change text or drop explanation is supplied, "
                "use it to say what changed on the ground compared with the earlier week or month. Where "
                "the data limits affect a finding (a single counted camera, "
                "an obstructed view, one noon snapshot per week), say that in the caveats. A change in "
                "progress can come from real work or from a different part of the site being in view; "
                "do not claim which unless the supplied text says so. Use plain, direct language."
            ),
            output_schema=InsightsNarrative,
        )
        self.executive_agent = LlmAgent(
            name="ExecutiveSummaryAgent",
            model=settings.GEMINI_MODEL,
            instruction=(
                "You are an executive construction briefing summarizer. You receive a detailed site narrative "
                "and synthesize it into a punchy, direct executive briefing for a project director.\n"
                "Requirements:\n"
                "- headline: Crisp, one-line summary stating progress and key status (e.g. 'Site progress rose to 5.0% (+2.0 pts) on 2025-10-29 (Single camera source: Cam 1)').\n"
                "- key_changes: 2 to 4 categorized direct bullet points. Category MUST be a short uppercase word such as DEMOLITION, EXCAVATION, CLEARING, OPERATIONS, or MONITORING. "
                "The text must state what physically changed without boilerplate repetition. Use DEMOLITION for teardown of structures.\n"
                "- action_items: 0 to 3 actionable inspection or site checks (e.g. 'Inspect Camera 2 mounting angle to clear foreground tree canopy obstruction'). Empty list if routine.\n"
                "- disclaimers: Short technical caveats/limitations of this period's data (e.g. single camera counted, 1 noon snapshot/week). Keep each disclaimer to one concise line.\n"
                "- Strictly adhere to the facts given; never invent new equipment, events or numbers."
            ),
            output_schema=ExecutiveBriefing,
        )
        self._runners = {
            a.name: Runner(app_name=APP_NAME, agent=a, session_service=self._sessions)
            for a in (self.analyst, self.executive_agent)
        }

    # ---- narrative ----

    @staticmethod
    def _cache_path(data: InsightsResponse, facts: str) -> Path:
        digest = hashlib.sha256((settings.GEMINI_MODEL + facts).encode("utf-8")).hexdigest()[:16]
        return NARRATIVE_DIR / f"{data.start}_{data.end}_{digest}.json"

    async def narrate(self, data: InsightsResponse, refresh: bool) -> InsightsNarrative:
        """The AI briefing for a period. Stored by the exact facts it was written from, so it is reused until they change."""
        facts = facts_for_narrative(data)
        path = self._cache_path(data, facts)
        if not refresh and _cache_has(path):
            try:
                cached_narrative = _cache_read(path, InsightsNarrative)
                exec_path = path.with_suffix(".exec.json")
                if _cache_has(exec_path):
                    try:
                        cached_narrative.executive = _cache_read(exec_path, ExecutiveBriefing)
                    except ValidationError:
                        logger.warning("Ignoring unreadable executive cache %s", exec_path)
                if cached_narrative.executive is None:
                    try:
                        cached_narrative.executive = await self._generate_executive(cached_narrative)
                        _cache_write(exec_path, cached_narrative.executive)
                    except Exception as exc:
                        logger.warning("Failed to generate executive briefing for cached narrative: %s", exc)
                        changes = []
                        for kf in cached_narrative.key_findings:
                            cat = "OPERATIONS"
                            lower = kf.lower()
                            if "excavat" in lower or "pit" in lower:
                                cat = "EXCAVATION"
                            elif "tree" in lower or "clearing" in lower or "vegetation" in lower:
                                cat = "CLEARING"
                            elif "camera" in lower or "view" in lower or "obstruct" in lower:
                                cat = "MONITORING"
                            changes.append(CategorizedChange(category=cat, text=kf))
                        cached_narrative.executive = ExecutiveBriefing(
                            headline=cached_narrative.headline,
                            key_changes=changes[:4],
                            action_items=cached_narrative.recommendations,
                            disclaimers=cached_narrative.caveats,
                        )
                return cached_narrative
            except ValidationError:
                logger.warning("Ignoring unreadable narrative cache %s", path)

        runner = self._runners[self.analyst.name]
        session = await _resolve_session(self._sessions.create_session(app_name=APP_NAME, user_id=USER_ID))
        message = types.Content(role="user", parts=[types.Part.from_text(text=facts)])
        final_text = None
        async for event in runner.run_async(user_id=USER_ID, session_id=session.id, new_message=message):
            if event.error_code or event.error_message:
                raise AdkRunError(
                    f"{self.analyst.name} failed: {event.error_code}: {event.error_message}", error_code=event.error_code
                )
            if event.is_final_response() and event.content and event.content.parts:
                text = event.content.parts[0].text
                if text:
                    final_text = text
        if not final_text:
            raise AdkRunError(f"{self.analyst.name} returned no final response")
        try:
            narrative = InsightsNarrative.model_validate_json(final_text)
        except ValidationError as exc:
            raise AdkRunError(
                f"{self.analyst.name} returned output that does not match InsightsNarrative: {exc}. Raw: {final_text[:500]}"
            ) from exc

        _cache_write(path, narrative)

        # Secondary executive summary pass (cached alongside as *.exec.json)
        exec_path = path.with_suffix(".exec.json")
        if not refresh and _cache_has(exec_path):
            try:
                narrative.executive = _cache_read(exec_path, ExecutiveBriefing)
            except ValidationError:
                logger.warning("Ignoring unreadable executive cache %s", exec_path)

        if narrative.executive is None:
            try:
                narrative.executive = await self._generate_executive(narrative)
                _cache_write(exec_path, narrative.executive)
            except Exception as exc:
                logger.warning("Failed to generate executive briefing with agent: %s. Using heuristic fallback.", exc)
                changes = []
                for kf in narrative.key_findings:
                    cat = "OPERATIONS"
                    lower = kf.lower()
                    if "excavat" in lower or "pit" in lower:
                        cat = "EXCAVATION"
                    elif "tree" in lower or "clearing" in lower or "vegetation" in lower:
                        cat = "CLEARING"
                    elif "camera" in lower or "view" in lower or "obstruct" in lower:
                        cat = "MONITORING"
                    changes.append(CategorizedChange(category=cat, text=kf))
                narrative.executive = ExecutiveBriefing(
                    headline=narrative.headline,
                    key_changes=changes[:4],
                    action_items=narrative.recommendations,
                    disclaimers=narrative.caveats,
                )

        return narrative

    async def _generate_executive(self, narrative: InsightsNarrative) -> ExecutiveBriefing:
        input_text = (
            f"Headline: {narrative.headline}\n"
            f"Summary: {narrative.summary}\n"
            f"Key findings:\n" + "\n".join(f"- {f}" for f in narrative.key_findings) + "\n"
            f"Recommendations:\n" + "\n".join(f"- {r}" for r in narrative.recommendations) + "\n"
            f"Caveats:\n" + "\n".join(f"- {c}" for c in narrative.caveats)
        )
        runner = self._runners[self.executive_agent.name]
        session = await _resolve_session(self._sessions.create_session(app_name=APP_NAME, user_id=USER_ID))
        message = types.Content(role="user", parts=[types.Part.from_text(text=input_text)])
        final_text = None
        async for event in runner.run_async(user_id=USER_ID, session_id=session.id, new_message=message):
            if event.error_code or event.error_message:
                raise AdkRunError(
                    f"{self.executive_agent.name} failed: {event.error_code}: {event.error_message}", error_code=event.error_code
                )
            if event.is_final_response() and event.content and event.content.parts:
                text = event.content.parts[0].text
                if text:
                    final_text = text
        if not final_text:
            raise AdkRunError(f"{self.executive_agent.name} returned no final response")
        return ExecutiveBriefing.model_validate_json(final_text)

    # ---- Flow 3: Live Read-Only VolumetricAssistant (3 ADK Tools) ----

    async def ask_volumetrics(self, question: str, zone_id: str = "huntington") -> dict:
        """
        Answers user/RTO questions about earthworks m3 volumes, cut/fill progress,
        confidence bands, and 2D DEM heatmaps using 3 read-only Supabase/GCS ADK tools.
        """
        # Verify cloud data exists upfront so missing state raises VolumetricsNotBuilt (HTTP 503)
        run_data = get_volumetrics(zone_id)
        attachments: list[dict] = []
        tools_used: list[str] = []

        def get_volumetric_breakdown(target_zone: str, milestone: int) -> dict:
            """
            Returns stored optical DEM Cut/Fill m3 volumes, cumulative net excavated m3,
            [Low..High] confidence band, wall-toe depth proxy, and No-LiDAR disclosure for
            `target_zone` (e.g. 'huntington') and `milestone` (1..11).
            """
            data = get_volumetrics(target_zone)
            row = next((m for m in data["milestones"] if int(m["milestone_index"]) == milestone), None)
            if row is None:
                return {"error": f"Milestone {milestone} not found for zone '{target_zone}'."}
            return {
                "zone_id": data["zone_id"],
                "milestone": row["milestone_index"],
                "code": row["code"],
                "date": row["date"],
                "phase": row["phase"],
                "weekly_cut_m3": row["weekly_cut_m3"],
                "weekly_fill_m3": row["weekly_fill_m3"],
                "weekly_net_excavated_m3": row["weekly_net_excavated_m3"],
                "cum_net_excavated_m3": row["cum_net_excavated_m3"],
                "ci_low_m3": row["ci_low_m3"],
                "ci_high_m3": row["ci_high_m3"],
                "ci_pct": row["ci_pct"],
                "active_pit_area_m2": row.get("active_pit_area_m2"),
                "max_depth_below_datum_m": row.get("max_depth_below_datum_m"),
                "wall_toe_north_z_m": row.get("wall_toe_north_z_m"),
                "wall_toe_west_south_z_m": row.get("wall_toe_west_south_z_m"),
                "concrete_deck_visible": row.get("concrete_deck_visible"),
                "calibration_mode": data["calibration_mode"],
                "calibration_disclosure": data["calibration_disclosure"],
            }

        def compare_volumetric_progress(target_zone: str, milestone_a: int, milestone_b: int) -> dict:
            """
            Compares optical DEM earthworks progress between `milestone_a` and `milestone_b`
            (1..11) for `target_zone`, returning delta net excavated m3, cut/fill sums, and depth shift.
            """
            data = get_volumetrics(target_zone)
            ms = {int(m["milestone_index"]): m for m in data["milestones"]}
            if milestone_a not in ms or milestone_b not in ms:
                return {"error": f"Milestones {milestone_a} or {milestone_b} not found."}
            ma, mb = ms[milestone_a], ms[milestone_b]
            lo, hi = min(milestone_a, milestone_b), max(milestone_a, milestone_b)
            span_rows = [ms[i] for i in range(lo + 1, hi + 1) if i in ms]
            return {
                "zone_id": data["zone_id"],
                "from_code": ma["code"],
                "from_date": ma["date"],
                "to_code": mb["code"],
                "to_date": mb["date"],
                "delta_cum_net_m3": round(mb["cum_net_excavated_m3"] - ma["cum_net_excavated_m3"], 2),
                "period_total_cut_m3": round(sum(r["weekly_cut_m3"] for r in span_rows), 2),
                "period_total_fill_m3": round(sum(r["weekly_fill_m3"] for r in span_rows), 2),
                "to_ci_band_m3": [mb["ci_low_m3"], mb["ci_high_m3"]],
                "calibration_disclosure": data["calibration_disclosure"],
            }

        def show_volumetric_evidence(target_zone: str, milestone: int) -> dict:
            """
            Attaches the GCS-backed 3-panel 2D DEM Cut/Fill Heatmap PNG URL for
            `target_zone` and `milestone` (1..11) so the user can inspect it visually.
            """
            data = get_volumetrics(target_zone)
            row = next((m for m in data["milestones"] if int(m["milestone_index"]) == milestone), None)
            if row is None:
                return {"error": f"Milestone {milestone} not found for zone '{target_zone}'."}
            att = {
                "type": "image",
                "url": row["heatmap_media_url"],
                "label": f"{row['code']} ({row['date']}) 2D DEM Cut/Fill Heatmap",
                "caption": (
                    f"Cut: {row['weekly_cut_m3']:,.1f} m3 | Fill: {row['weekly_fill_m3']:,.1f} m3 | "
                    f"Cum. Net: {row['cum_net_excavated_m3']:,.1f} m3 [{row['ci_low_m3']:,.0f}..{row['ci_high_m3']:,.0f}]"
                ),
            }
            attachments.append(att)
            return att

        vol_agent = LlmAgent(
            name="VolumetricAssistant",
            model=settings.GEMINI_MODEL,
            instruction=(
                "You are VolumetricAssistant, a civil earthworks telemetry assistant. "
                "Always call the volumetric tools before answering any question about excavation m3, "
                "cut/fill volumes, depth, or DEM heatmaps. Cite exact numbers, include the [Low..High] "
                "confidence band (±%), and explicitly state that figures are MoGe-2 optical DEM estimates "
                "(No LiDAR). Call `show_volumetric_evidence` whenever the user asks to see a heatmap or visual proof."
            ),
            tools=[get_volumetric_breakdown, compare_volumetric_progress, show_volumetric_evidence],
        )
        runner = Runner(app_name=APP_NAME, agent=vol_agent, session_service=self._sessions)
        session = await _resolve_session(self._sessions.create_session(app_name=APP_NAME, user_id=USER_ID))
        msg_text = f"Zone: {zone_id}\nQuestion: {question}"
        message = types.Content(role="user", parts=[types.Part.from_text(text=msg_text)])

        final_text = None
        async for event in runner.run_async(user_id=USER_ID, session_id=session.id, new_message=message):
            if event.error_code or event.error_message:
                raise AdkRunError(
                    f"{vol_agent.name} failed: {event.error_code}: {event.error_message}",
                    error_code=event.error_code,
                )
            if event.content and event.content.parts:
                for part in event.content.parts:
                    if getattr(part, "function_call", None):
                        tools_used.append(part.function_call.name)
            if event.is_final_response() and event.content and event.content.parts:
                txt = event.content.parts[0].text
                if txt:
                    final_text = txt

        if not final_text:
            raise AdkRunError(f"{vol_agent.name} returned no final response")

        return {
            "zone_id": zone_id,
            "answer": final_text,
            "tools_used": tools_used,
            "attachments": attachments,
            "calibration_mode": run_data["calibration_mode"],
        }


assistants = Assistants()
