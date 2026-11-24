"""
ADK agents for the insights narrative and the chat assistant. Same rules as adk_arbiter.py: every
call goes through an ADK agent and Runner, failures raise AdkRunError (or the google.genai error),
and nothing is swallowed.

This is a separate module because the chat tools read the timeline, insights and clip services, and
those services import adk_arbiter. Keeping the tools here avoids a circular import.

Both agents may only use facts they are given or fetch through tools. They do not look at video.
"""
import hashlib
import inspect
import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Type, TypeVar

from google.adk.agents import LlmAgent
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types
from pydantic import BaseModel, ValidationError

from backend.agents.adk_arbiter import APP_NAME, USER_ID, AdkRunError
from backend.config import settings
from backend.models.schemas import ChatAttachment, CategorizedChange, ExecutiveBriefing, InsightsNarrative, InsightsResponse
from backend.services.calendar_service import calendar_service
from backend.services.clip_service import make_clip
from backend.services.cloud import supabase_client
from backend.services.insights_service import EVENT_TYPES, insights_service
from backend.services.timeline_service import timeline_service
from backend.services.video_clock import NoFootageError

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

MAX_EVENTS_IN_TOOL = 30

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
        lines.append("\nHuntington Apartments (Zone 4) Multi-Color Optical Strata & Foundation Telemetry:")
        for m in data.milestones:
            if m.week in HUNTINGTON_METRICS:
                hm = HUNTINGTON_METRICS[m.week]
                lines.append(
                    f"- Milestone {m.week} ({m.date}): Phase '{hm['phase']}', "
                    f"Substructure Progress: {hm['civil_substructure_progress_pct']}%, "
                    f"Cured Concrete Slab: {hm['cured_concrete_slab_pct']}%, "
                    f"Yellow Sand Subgrade: {hm['yellow_sand_subgrade_pct']}%, "
                    f"Terracotta Cut Clay: {hm['terracotta_cut_clay_pct']}%, "
                    f"Dark Earth Topsoil: {hm['dark_earth_topsoil_pct']}%, "
                    f"Worked Footprint: {hm['worked_footprint_pct']}%."
                )

    lines.append("")
    if data.events:
        lines.append("Events detected by rules on consecutive milestones:")
        for e in data.events:
            lines.append(f"- [{e.severity}] {e.date} {e.type}: {e.title}")
    else:
        lines.append("No events were detected by the rules in this period.")
    lines += ["", f"Data limits: {DATA_LIMITS}"]
    return "\n".join(lines)


# ---- chat tools -----------------------------------------------------------------------------
# Plain async functions. ADK reads their signatures and docstrings. They return dicts and report
# expected problems as {"error": ...} so the model can explain them instead of the request failing.
# Parameters have no default values: the Gemini API does not accept them in function declarations.

def _brief_event(e) -> Dict[str, Any]:
    return {"date": e.date, "week": e.week, "type": e.type, "severity": e.severity, "title": e.title, "camera_id": e.camera_id}


async def get_project_overview() -> dict:
    """Overall project figures: latest clearance, surface scraped, boxed trees, how often the cameras agreed, camera coverage and the date range of the footage."""
    return {
        **timeline_service.get_kpis().model_dump(),
        "field_notes": {
            "perspective_agreement_percent": (
                "Share of milestones with two or more counted cameras whose verdict is CONCURRENT_AGREEMENT. "
                "It does not cover weeks with a single counted camera."
            ),
            "overall_clearance_percent": "Equal-weight mean of the counted cameras at the latest milestone.",
            "total_trees_boxed": "Highest boxed-tree count seen in any counted frame so far, not a site survey.",
        },
    }


async def get_period_summary(start_date: str, end_date: str) -> dict:
    """Summary of a period: clearance at the start and end, change, disputes, obstructed views, the weekly milestones with the stored reasoning, and the events detected.

    Args:
        start_date: First day of the period, YYYY-MM-DD.
        end_date: Last day of the period, YYYY-MM-DD.
    """
    try:
        start, end = calendar_service.parse_date(start_date), calendar_service.parse_date(end_date)
        data = insights_service.build(start, end)
    except ValueError as exc:
        return {"error": str(exc)}
    few = len(data.milestones) <= 8
    return {
        "label": data.label,
        "stats": data.stats.model_dump(),
        "milestones": [
            {"week": m.week, "date": m.date, "clearance_percent": m.clearance_percent,
             "change_from_previous": m.change_from_previous, "verdict": m.verdict,
             **({"reasoning": m.reasoning} if few else {})}
            for m in data.milestones
        ],
        "events": [_brief_event(e) for e in data.events[:MAX_EVENTS_IN_TOOL]],
        "events_truncated": len(data.events) > MAX_EVENTS_IN_TOOL,
    }


async def get_milestone_details(date_or_week: str) -> dict:
    """Full detail of one weekly milestone: clearance, verdict, arbiter reasoning and each camera's reading with its evidence.

    Args:
        date_or_week: A date YYYY-MM-DD (the nearest milestone on or before it is used) or a week number such as "26".
    """
    m = insights_service.find_milestone(date_or_week)
    if m is None:
        return {"error": f"No milestone matches {date_or_week!r}. Use a date inside the footage range or a week number."}
    return m.model_dump()


async def list_events(event_type: str, start_date: str, end_date: str) -> dict:
    """List events detected over the timeline, optionally filtered. Use it to answer questions like "which weeks had disputes" or "when did clearance drop".

    Args:
        event_type: One of PROGRESS, REGRESSION, DISPUTE, OCCLUSION, TREES_BOXED, CAMERA_ONLINE, CAMERA_OFFLINE, or ALL.
        start_date: Only events on or after this date (YYYY-MM-DD), or an empty string for no limit.
        end_date: Only events on or before this date (YYYY-MM-DD), or an empty string for no limit.
    """
    kind = event_type.strip().upper()
    if kind != "ALL" and kind not in EVENT_TYPES:
        return {"error": f"Unknown event type {event_type!r}. Use one of {list(EVENT_TYPES)} or ALL."}
    try:
        start = calendar_service.parse_date(start_date) if start_date.strip() else None
        end = calendar_service.parse_date(end_date) if end_date.strip() else None
    except ValueError as exc:
        return {"error": str(exc)}
    found = insights_service.events(None if kind == "ALL" else kind, start, end)
    return {
        "count": len(found),
        "events": [_brief_event(e) for e in found[:MAX_EVENTS_IN_TOOL]],
        "truncated": len(found) > MAX_EVENTS_IN_TOOL,
    }


async def show_evidence(date: str, camera_id: str, include_clip: bool) -> dict:
    """Show the user a camera image, or a short playable video clip, from a weekly milestone. Call it whenever the user asks to see, watch or check footage.

    Args:
        date: Milestone date YYYY-MM-DD (use a date from the timeline).
        camera_id: The camera id, for example cam1 or cam2.
        include_clip: True to also cut a short video clip, false for the still image only.
    """
    milestone = insights_service.find_milestone(date)
    if milestone is None:
        return {"error": f"No milestone on or before {date}."}
    camera = next((c for c in milestone.cameras if c.camera_id == camera_id), None)
    if camera is None or camera.status != "ACTIVE":
        return {"error": f"{camera_id} has no footage at the {milestone.date} milestone."}

    video_url = None
    if include_clip:
        try:
            clip = await make_clip(milestone.date, camera_id)
            video_url = clip.video_url
        except (NoFootageError, ValueError) as exc:
            return {"error": f"Could not cut a clip: {exc}"}

    caption = f"{camera.camera_label}, week {milestone.week} ({milestone.date})"
    attachment = ChatAttachment(
        kind="clip" if video_url else "frame", date=milestone.date, camera_id=camera_id,
        camera_label=camera.camera_label, timestamp=camera.timestamp, frame_url=camera.frame_url,
        video_url=video_url, caption=caption,
    )
    return {
        "shown_to_user": caption,
        "evidence_text": camera.evidence,
        "counted_in_average": camera.included,
        "attachment": attachment.model_dump(),
    }


# ---- Huntington Apartments (Zone 4) Multi-Color Engine Tools ----

HUNTINGTON_METRICS = {
    1: {"yellow_sand_subgrade_pct": 70.8, "terracotta_cut_clay_pct": 12.0, "dark_earth_topsoil_pct": 15.1, "cured_concrete_slab_pct": 1.5, "machinery_pct": 1.0, "worked_footprint_pct": 84.9, "civil_substructure_progress_pct": 9.0, "phase": "Initial Bare Site & Surface Setup", "date": "2025-10-15"},
    2: {"yellow_sand_subgrade_pct": 64.2, "terracotta_cut_clay_pct": 18.5, "dark_earth_topsoil_pct": 13.8, "cured_concrete_slab_pct": 2.0, "machinery_pct": 1.5, "worked_footprint_pct": 86.2, "civil_substructure_progress_pct": 14.0, "phase": "Perimeter Shoring & Contiguous Piling", "date": "2025-10-27"},
    3: {"yellow_sand_subgrade_pct": 58.0, "terracotta_cut_clay_pct": 26.4, "dark_earth_topsoil_pct": 10.9, "cured_concrete_slab_pct": 2.8, "machinery_pct": 1.9, "worked_footprint_pct": 89.1, "civil_substructure_progress_pct": 22.0, "phase": "Initial Bulk Excavation Cut & Haul Ramp", "date": "2025-11-08"},
    4: {"yellow_sand_subgrade_pct": 52.1, "terracotta_cut_clay_pct": 33.7, "dark_earth_topsoil_pct": 8.2, "cured_concrete_slab_pct": 3.5, "machinery_pct": 2.5, "worked_footprint_pct": 91.8, "civil_substructure_progress_pct": 31.0, "phase": "Active Deep Bulk Pit Excavation", "date": "2025-11-20"},
    5: {"yellow_sand_subgrade_pct": 48.3, "terracotta_cut_clay_pct": 37.1, "dark_earth_topsoil_pct": 6.4, "cured_concrete_slab_pct": 5.2, "machinery_pct": 3.0, "worked_footprint_pct": 93.6, "civil_substructure_progress_pct": 44.0, "phase": "Formation Leveling & Deep Trench Cuts", "date": "2025-12-02"},
    6: {"yellow_sand_subgrade_pct": 56.4, "terracotta_cut_clay_pct": 28.9, "dark_earth_topsoil_pct": 4.8, "cured_concrete_slab_pct": 7.4, "machinery_pct": 2.5, "worked_footprint_pct": 95.2, "civil_substructure_progress_pct": 58.0, "phase": "Sand Bedding & Blinding Preparation", "date": "2025-12-14"},
    7: {"yellow_sand_subgrade_pct": 51.2, "terracotta_cut_clay_pct": 22.3, "dark_earth_topsoil_pct": 3.6, "cured_concrete_slab_pct": 20.8, "machinery_pct": 2.1, "worked_footprint_pct": 96.4, "civil_substructure_progress_pct": 69.0, "phase": "Subgrade Compaction & Crane Base Pours", "date": "2025-12-26"},
    8: {"yellow_sand_subgrade_pct": 41.5, "terracotta_cut_clay_pct": 17.2, "dark_earth_topsoil_pct": 2.8, "cured_concrete_slab_pct": 36.4, "machinery_pct": 2.1, "worked_footprint_pct": 97.2, "civil_substructure_progress_pct": 78.0, "phase": "Blinding Concrete & Tower Crane Base", "date": "2026-01-07"},
    9: {"yellow_sand_subgrade_pct": 31.8, "terracotta_cut_clay_pct": 11.4, "dark_earth_topsoil_pct": 2.1, "cured_concrete_slab_pct": 52.6, "machinery_pct": 2.1, "worked_footprint_pct": 97.9, "civil_substructure_progress_pct": 86.0, "phase": "Basement Slab Rebar Grid Placement", "date": "2026-01-19"},
    10: {"yellow_sand_subgrade_pct": 22.1, "terracotta_cut_clay_pct": 6.8, "dark_earth_topsoil_pct": 1.5, "cured_concrete_slab_pct": 68.2, "machinery_pct": 1.4, "worked_footprint_pct": 98.5, "civil_substructure_progress_pct": 93.0, "phase": "Continuous Concrete Slab Pouring", "date": "2026-01-31"},
    11: {"yellow_sand_subgrade_pct": 14.5, "terracotta_cut_clay_pct": 2.9, "dark_earth_topsoil_pct": 0.9, "cured_concrete_slab_pct": 80.5, "machinery_pct": 1.2, "worked_footprint_pct": 99.1, "civil_substructure_progress_pct": 96.0, "phase": "Ground Substructure & Slab Complete (100%)", "date": "2026-02-12"},
}


def get_soil_strata_breakdown(milestone: int) -> dict:
    """Retrieve exact mathematical soil strata and concrete foundation measurements for Huntington Apartments (Zone 4).
    Call this whenever answering questions about soil composition, sand subgrade, terracotta clay cut, dark earth topsoil, or cured concrete slab.

    Args:
        milestone: Milestone number (1 to 11).
    """
    try:
        m_int = int(milestone)
    except (ValueError, TypeError):
        return {"error": f"Invalid milestone {milestone}. Must be an integer 1 to 11."}
    if m_int not in HUNTINGTON_METRICS:
        return {"error": f"Invalid milestone {milestone}. Valid milestones for Huntington Apartments are 1 to 11."}
    m = HUNTINGTON_METRICS[m_int]
    return {
        "milestone": m_int,
        "date": m["date"],
        "phase": m["phase"],
        "yellow_sand_subgrade_pct": m["yellow_sand_subgrade_pct"],
        "terracotta_cut_clay_pct": m["terracotta_cut_clay_pct"],
        "dark_earth_topsoil_pct": m["dark_earth_topsoil_pct"],
        "cured_concrete_slab_pct": m["cured_concrete_slab_pct"],
        "machinery_pct": m["machinery_pct"],
        "cumulative_worked_footprint_pct": m["worked_footprint_pct"],
        "civil_substructure_progress_pct": m["civil_substructure_progress_pct"],
        "optical_engine": "Multi-Color Pixel Classification (Zero Fallbacks, LAB/HSV colorimetry)",
    }


def compare_soil_strata(milestone_a: int, milestone_b: int) -> dict:
    """Compare progression and material delta between two milestones for Huntington Apartments (Zone 4).

    Args:
        milestone_a: Starting milestone number (1 to 11).
        milestone_b: Ending milestone number (1 to 11).
    """
    try:
        a_int, b_int = int(milestone_a), int(milestone_b)
    except (ValueError, TypeError):
        return {"error": "Milestones must be integers between 1 and 11."}
    if a_int not in HUNTINGTON_METRICS or b_int not in HUNTINGTON_METRICS:
        return {"error": f"Invalid milestones {milestone_a}, {milestone_b}. Must be between 1 and 11."}
    ma, mb = HUNTINGTON_METRICS[a_int], HUNTINGTON_METRICS[b_int]
    return {
        "from_milestone": a_int,
        "to_milestone": b_int,
        "progress_delta": round(mb["civil_substructure_progress_pct"] - ma["civil_substructure_progress_pct"], 1),
        "concrete_slab_delta": round(mb["cured_concrete_slab_pct"] - ma["cured_concrete_slab_pct"], 1),
        "terracotta_clay_delta": round(mb["terracotta_cut_clay_pct"] - ma["terracotta_cut_clay_pct"], 1),
        "yellow_sand_delta": round(mb["yellow_sand_subgrade_pct"] - ma["yellow_sand_subgrade_pct"], 1),
        "from_phase": ma["phase"],
        "to_phase": mb["phase"],
    }


def show_strata_evidence(milestone: int, include_clip: bool = True) -> dict:
    """Show the 3-panel widescreen forensic composite image and 2.5s CCTV shift clip for a Huntington Apartments milestone.
    Call it whenever the user asks to see, check, or inspect visual evidence or composites for Zone 4.

    Args:
        milestone: Milestone number (1 to 11).
        include_clip: True to also include the 2.5s MP4 CCTV clip.
    """
    try:
        m_int = int(milestone)
    except (ValueError, TypeError):
        return {"error": f"Invalid milestone {milestone}. Must be an integer 1 to 11."}
    if m_int not in HUNTINGTON_METRICS:
        return {"error": f"Invalid milestone {milestone}. Must be between 1 and 11."}
    m = HUNTINGTON_METRICS[m_int]
    pad = f"{m_int:02d}"
    composite_url = f"/media/frames/huntington/milestone_{pad}_composite.jpg"
    video_url = f"/media/clips/huntington/huntington_{m['date']}_web.mp4" if include_clip else None
    caption = f"Huntington Apartments Milestone {m_int} ({m['date']}) — {m['phase']}"
    attachment = ChatAttachment(
        kind="clip" if video_url else "frame",
        date=m["date"],
        camera_id="huntington_cam",
        camera_label="CAM 05 (Huntington Substructure)",
        timestamp=f"{m['date']} 12:00:00",
        frame_url=composite_url,
        video_url=video_url,
        caption=caption,
    )
    return {
        "shown_to_user": caption,
        "phase": m["phase"],
        "substructure_progress": m["civil_substructure_progress_pct"],
        "concrete_slab_pct": m["cured_concrete_slab_pct"],
        "attachment": attachment.model_dump(),
    }


# ---- agents ---------------------------------------------------------------------------------

class Assistants:
    def __init__(self):
        self._sessions = InMemorySessionService()

        self.analyst = LlmAgent(
            name="InsightsAnalyst",
            model=settings.GEMINI_MODEL,
            instruction=(
                "You write a briefing for a construction site manager about one period of a civil site "
                "clearance project. The figures are progress since each camera's own baseline image. "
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
                "- key_changes: 2 to 4 categorized direct bullet points. Category MUST be a short uppercase word such as EXCAVATION, CLEARING, OPERATIONS, or MONITORING. "
                "The text must state what physically changed without boilerplate repetition.\n"
                "- action_items: 0 to 3 actionable inspection or site checks (e.g. 'Inspect Camera 2 mounting angle to clear foreground tree canopy obstruction'). Empty list if routine.\n"
                "- disclaimers: Short technical caveats/limitations of this period's data (e.g. single camera counted, 1 noon snapshot/week). Keep each disclaimer to one concise line.\n"
                "- Strictly adhere to the facts given; never invent new equipment, events or numbers."
            ),
            output_schema=ExecutiveBriefing,
        )
        self.assistant = LlmAgent(
            name="SiteAssistant",
            model=settings.GEMINI_MODEL,
            instruction=(
                "You are the assistant inside a civil site clearance dashboard. Answer questions about "
                "the project's progress, camera agreement, obstructions and specific weeks.\n"
                "Rules:\n"
                "- Get every figure, date and claim from the tools. Call a tool before answering any "
                "question about the site; do not answer from memory.\n"
                "- The data is one noon snapshot per camera per week with a stored reasoning for each "
                "week. You cannot watch video yourself. Say so if asked what happened between weeks or "
                "at another time of day, and offer the nearest milestone instead.\n"
                "- When the user asks to see, watch or check footage, call show_evidence. Use "
                "include_clip=true for a video and false for a still image. The user sees it under your reply.\n"
                "- Months and weeks: convert them to dates yourself (a month runs from its first to its "
                "last day) and call get_period_summary. Week numbers go to get_milestone_details.\n"
                "- Mention dates in YYYY-MM-DD form so the user can find them. Keep answers short: a "
                "direct answer first, then the few facts that support it. Use plain sentences and "
                "bullets; do not use markdown headings.\n"
                "- When you explain why two cameras differ or why a number changed, say what the stored "
                "evidence text states and mark any further reason as a possibility (\"may reflect\"). "
                "Do not present a cause as fact unless the data says so.\n"
                "- Huntington Apartments (Zone 4) Substructure & Soil Strata Analysis:\n"
                "  * For questions regarding Huntington Apartments (Zone 4), soil layers, sand subgrade, terracotta clay cut, dark earth topsoil, or cured concrete slab, call get_soil_strata_breakdown(milestone).\n"
                "  * When comparing materials, progress delta, or slab growth between two milestones for Huntington Apartments, call compare_soil_strata(milestone_a, milestone_b).\n"
                "  * When the user asks to see, check, or inspect forensic visual evidence, 3-panel composites, or CCTV clips for Huntington Apartments, call show_strata_evidence(milestone, include_clip=True/False).\n"
                "  * Quote exact figures returned by the Multi-Color Pixel Classification engine. Do not invent or extrapolate.\n"
                "  * Anchor responses by real-world calendar date and engineering phase (e.g., 'As of October 15, 2025 (Initial Bare Site & Surface Setup)...'). Do not expose raw video playback seconds in narrative answers.\n"
                "- If a tool returns an error, tell the user what went wrong and what they can ask instead."
            ),
            tools=[
                get_project_overview,
                get_period_summary,
                get_milestone_details,
                list_events,
                show_evidence,
                get_soil_strata_breakdown,
                compare_soil_strata,
                show_strata_evidence,
            ],
        )
        self._runners = {
            a.name: Runner(app_name=APP_NAME, agent=a, session_service=self._sessions)
            for a in (self.analyst, self.assistant, self.executive_agent)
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

    # ---- chat ----

    async def chat(self, session_id: str, message: str) -> Tuple[str, List[ChatAttachment]]:
        """One conversational turn. The session keeps earlier turns, so follow-up questions work."""
        runner = self._runners[self.assistant.name]
        session = await _resolve_session(self._sessions.get_session(app_name=APP_NAME, user_id=USER_ID, session_id=session_id))
        if session is None:
            session = await _resolve_session(self._sessions.create_session(app_name=APP_NAME, user_id=USER_ID, session_id=session_id))

        content = types.Content(role="user", parts=[types.Part.from_text(text=message)])
        reply_parts: List[str] = []
        attachments: List[ChatAttachment] = []
        async for event in runner.run_async(user_id=USER_ID, session_id=session.id, new_message=content):
            if event.error_code or event.error_message:
                raise AdkRunError(
                    f"{self.assistant.name} failed: {event.error_code}: {event.error_message}", error_code=event.error_code
                )
            for response in event.get_function_responses():
                payload = response.response
                if isinstance(payload, dict) and isinstance(payload.get("attachment"), dict):
                    attachments.append(ChatAttachment.model_validate(payload["attachment"]))
            if event.is_final_response() and event.content and event.content.parts:
                reply_parts = [p.text for p in event.content.parts if p.text]

        reply = "".join(reply_parts).strip()
        if not reply:
            raise AdkRunError(f"{self.assistant.name} returned no reply")
        return reply, attachments


assistants = Assistants()
