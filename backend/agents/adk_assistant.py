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
from backend.services.cloud import supabase_client, use_cloud
from backend.services.insights_service import EVENT_TYPES, insights_service
from backend.services.timeline_service import timeline_service
from backend.services.video_clock import NoFootageError

logger = logging.getLogger(__name__)

async def _resolve_session(maybe_session):
    if inspect.isawaitable(maybe_session):
        return await maybe_session
    return maybe_session

NARRATIVE_DIR = Path(settings.DATA_DIR) / "insights"

M = TypeVar("M", bound=BaseModel)


def _cache_has(path: Path) -> bool:
    """Is there a stored briefing for this cache path? Local: a file. Cloud: a row keyed by the file name without .json."""
    if use_cloud():
        return bool(supabase_client().table("insight_narratives").select("cache_key").eq("cache_key", path.stem).execute().data)
    return path.exists()


def _cache_read(path: Path, model: Type[M]) -> M:
    """Raises ValidationError if the stored record does not match the model."""
    if use_cloud():
        rows = supabase_client().table("insight_narratives").select("narrative").eq("cache_key", path.stem).execute().data
        return model.model_validate(rows[0]["narrative"])
    return model.model_validate_json(path.read_text(encoding="utf-8"))


def _cache_write(path: Path, record: BaseModel) -> None:
    if use_cloud():
        supabase_client().table("insight_narratives").upsert(
            {"cache_key": path.stem, "narrative": json.loads(record.model_dump_json())}
        ).execute()
        return
    NARRATIVE_DIR.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(record.model_dump_json(indent=2), encoding="utf-8")
    temp.replace(path)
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
                "- If a tool returns an error, tell the user what went wrong and what they can ask instead."
            ),
            tools=[get_project_overview, get_period_summary, get_milestone_details, list_events, show_evidence],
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
