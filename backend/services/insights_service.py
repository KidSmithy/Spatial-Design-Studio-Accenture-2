"""
Period insights derived from the stored weekly measurements. This module reads only stored data: it
never opens a video or calls a model. Events are rules applied to consecutive milestones, so every
event is traceable to numbers and text already in the timeline.
"""
import calendar
import datetime
import re
from typing import List, Optional

from backend.config import settings
from backend.models.schemas import (
    EXCLUDED_NO_FOOTAGE, EXCLUDED_NOT_IN_VIEW, EXCLUDED_OCCLUDED, VERDICT_DISPUTE, VERDICT_SINGLE_SOURCE,
    InsightEvent, InsightFrame, InsightMilestone, InsightSeriesPoint, InsightStats, InsightsResponse,
    MilestoneItem, MonthlyFinancials, MonthlyTaskValuation,
)
from backend.services.zone_service import zone_service

# A change in progress between consecutive milestones that is large enough to call out
JUMP_POINTS = 8.0
SEVERITY_ORDER = {"warning": 0, "notice": 1, "info": 2}
EVENT_TYPES = (
    "PROGRESS", "REGRESSION", "DISPUTE", "OCCLUSION", "TREES_BOXED", "CAMERA_ONLINE", "CAMERA_OFFLINE",
)
COMPARE_MODES = ("week", "month")

# Mirrors frontend/src/components/monthlyPaymentConfig.js so Monthly Insights & AI briefings
# report the exact same S$ contract claim numbers as Overview's MonthlyClaimPanel.
_DEMOLITION_TASKS = (
    ("structure", "Structure clearance", "clearance_percent", 720_000),
    ("debris", "Debris / scraping", "surface_scraped_pct", 480_000),
)
MONTHLY_TASKS_BY_SITE = {
    "spidle": _DEMOLITION_TASKS,
    "cambridge": _DEMOLITION_TASKS,
    "civil": (
        ("clearance", "Site clearance & earthworks", "clearance_percent", 850_000),
        ("scraping", "Active pit footprint", "surface_scraped_pct", 350_000),
    ),
    "huntington": (
        ("substructure", "Substructure works", "clearance_percent", 1_400_000),
        ("footprint", "Cured concrete slab", "surface_scraped_pct", 200_000),
    ),
}
SIMULATED_PRICE_SITES = frozenset({"civil", "huntington"})


def compute_monthly_financials(
    zone: str,
    start_milestone: MilestoneItem,
    end_milestone: MilestoneItem,
    month_key: str,
) -> MonthlyFinancials:
    """Exact Python mirror of frontend/src/paymentModel.js computeMonthlyPayment."""
    zid = (zone or "spidle").strip().lower()
    task_defs = MONTHLY_TASKS_BY_SITE.get(zid, _DEMOLITION_TASKS)
    tasks: List[MonthlyTaskValuation] = []

    def _cap(val: float) -> float:
        return round(min(100.0, max(0.0, float(val))), 1)

    for tid, label, field, price in task_defs:
        s_pct = _cap(getattr(start_milestone, field, 0.0) or 0.0)
        e_pct = _cap(getattr(end_milestone, field, 0.0) or 0.0)
        prog = round(e_pct - s_pct, 1)
        dipped = prog < 0
        earned = 0 if dipped else int(round((prog / 100.0) * price))
        cum = int(round((e_pct / 100.0) * price))
        tasks.append(MonthlyTaskValuation(
            id=tid,
            label=label,
            field=field,
            contract_price_sgd=price,
            start_pct=s_pct,
            end_pct=e_pct,
            progress_pts=prog,
            earned_sgd=earned,
            cumulative_sgd=cum,
            dipped=dipped,
        ))

    earned_month = sum(t.earned_sgd for t in tasks)
    cum_earned = sum(t.cumulative_sgd for t in tasks)
    contract_total = sum(t.contract_price_sgd for t in tasks)
    remaining = max(0, contract_total - cum_earned)
    cum_pct = round(100.0 * cum_earned / contract_total, 1) if contract_total > 0 else 0.0
    y, m_num = map(int, month_key.split("-"))
    month_label = datetime.date(y, m_num, 1).strftime("%B %Y")

    return MonthlyFinancials(
        month=month_key,
        month_label=month_label,
        currency="SGD",
        earned_this_month_sgd=earned_month,
        cumulative_earned_sgd=cum_earned,
        contract_total_sgd=contract_total,
        remaining_contract_sgd=remaining,
        cumulative_earned_pct=cum_pct,
        is_simulated=zid in SIMULATED_PRICE_SITES,
        tasks=tasks,
    )


class NoMilestonesInRange(ValueError):
    """No weekly milestone falls inside the requested dates."""


class BadCompareMode(ValueError):
    """compare must be 'week' or 'month'."""


def check_compare(compare: str) -> str:
    if compare not in COMPARE_MODES:
        raise BadCompareMode(f"compare must be one of {', '.join(COMPARE_MODES)}, not '{compare}'.")
    return compare


def _reference(milestones: List[MilestoneItem], index: int, compare: str) -> Optional[MilestoneItem]:
    """The milestone a given one is compared with: the one before it (week) or the latest one a month or more back."""
    if compare == "week":
        return milestones[index - 1] if index > 0 else None
    limit = datetime.date.fromisoformat(milestones[index].date) - datetime.timedelta(days=settings.MONTH_COMPARISON_DAYS)
    older = [m for m in milestones[:index] if datetime.date.fromisoformat(m.date) <= limit]
    return older[-1] if older else None


def _reference_label(ref: Optional[MilestoneItem], compare: str) -> str:
    if compare == "week":
        return "previous week"
    return f"a month earlier ({ref.date})" if ref else "a month earlier (no milestone that far back)"


def _frames(m: MilestoneItem, compare: str = "week") -> List[InsightFrame]:
    return [
        InsightFrame(
            camera_id=c.camera_id, camera_label=c.camera_label, timestamp=c.timestamp, frame_url=c.frame_url,
            included=c.included, evidence=c.evidence, clearance_percent=c.clearance_pct,
            baseline_frame_url=c.baseline_frame_url,
            comparison=c.change_since_previous_week if compare == "week" else c.change_since_previous_month,
            progress_dropped=bool(c.progress_dropped), drop_explanation=c.drop_explanation,
            is_baseline=bool(getattr(c, "is_baseline", False) or c.camera_id.endswith("_baseline")),
        )
        for c in m.cameras if c.status == "ACTIVE"
    ]


def _best_camera(m: MilestoneItem) -> Optional[str]:
    """The camera whose reading counted, prioritizing active cameras over baseline reference."""
    counted = [c for c in m.cameras if c.included and not getattr(c, "is_baseline", False) and not c.camera_id.endswith("_baseline")]
    active = [c for c in m.cameras if c.status == "ACTIVE" and not getattr(c, "is_baseline", False) and not c.camera_id.endswith("_baseline")]
    chosen = counted or active
    return chosen[0].camera_id if chosen else (m.cameras[0].camera_id if m.cameras else None)


def _event(m: MilestoneItem, kind: str, severity: str, title: str, detail: str, camera_id: Optional[str], compare: str = "week") -> InsightEvent:
    return InsightEvent(
        id=f"{kind}-{m.week}-{camera_id or 'all'}", type=kind, severity=severity, week=m.week, date=m.date,
        title=title, detail=detail, camera_id=camera_id, frames=_frames(m, compare),
    )


def _drop_reasons(m: MilestoneItem) -> str:
    """The stated reasons cameras gave for a drop in progress, one per camera."""
    return " ".join(
        f"{c.camera_label}: {c.drop_explanation}" for c in m.cameras if c.progress_dropped and c.drop_explanation
    )


class InsightsService:
    # ---- events over the whole timeline -----------------------------------------------------

    def _all_events(self, milestones: List[MilestoneItem], compare: str = "week") -> List[InsightEvent]:
        events: List[InsightEvent] = []
        for i, m in enumerate(milestones):
            prev = milestones[i - 1] if i > 0 else None

            if prev is not None:
                delta = m.clearance_percent - prev.clearance_percent
                if delta >= JUMP_POINTS:
                    events.append(_event(
                        m, "PROGRESS", "notice",
                        f"Progress rose {delta:.0f} points to {m.clearance_percent:.0f}%", m.notes, _best_camera(m), compare,
                    ))
                elif delta <= -JUMP_POINTS:
                    reasons = _drop_reasons(m)
                    events.append(_event(
                        m, "REGRESSION", "warning",
                        f"Progress fell {abs(delta):.0f} points to {m.clearance_percent:.0f}%",
                        f"{reasons} {m.notes}".strip() if reasons else m.notes, _best_camera(m), compare,
                    ))

            if m.verdict == VERDICT_DISPUTE:
                events.append(_event(
                    m, "DISPUTE", "warning",
                    f"Cameras disagreed: {m.clearance_min_pct:.0f}% to {m.clearance_max_pct:.0f}% (spread {m.spread_pct:.0f})",
                    m.notes, _best_camera(m), compare,
                ))

            for cam in m.cameras:
                if cam.exclusion_code == EXCLUDED_OCCLUDED:
                    events.append(_event(
                        m, "OCCLUSION", "info", f"{cam.camera_label} view obstructed",
                        cam.exclusion_detail or "", cam.camera_id,
                    ))
                elif cam.exclusion_code == EXCLUDED_NOT_IN_VIEW:
                    events.append(_event(
                        m, "OCCLUSION", "notice", f"{cam.camera_label} not showing the site",
                        cam.exclusion_detail or "", cam.camera_id,
                    ))

                if prev is not None:
                    before = next((c for c in prev.cameras if c.camera_id == cam.camera_id), None)
                    if before is not None and before.status != "ACTIVE" and cam.status == "ACTIVE":
                        events.append(_event(
                            m, "CAMERA_ONLINE", "notice", f"{cam.camera_label} footage begins",
                            f"{cam.camera_label} has its first usable footage at this milestone.", cam.camera_id,
                        ))
                    elif before is not None and before.status == "ACTIVE" and cam.status != "ACTIVE":
                        events.append(_event(
                            m, "CAMERA_OFFLINE", "warning", f"{cam.camera_label} has no footage",
                            cam.exclusion_detail or f"{cam.camera_label} had footage the week before.", None,
                        ))

            before_trees = prev.trees_boxed if prev is not None else 0
            if m.trees_boxed > before_trees:
                events.append(_event(
                    m, "TREES_BOXED", "notice",
                    f"Boxed trees rose from {before_trees} to {m.trees_boxed}",
                    "Highest boxed-tree count seen in any counted frame up to this milestone.", _best_camera(m),
                ))

        events.sort(key=lambda e: (e.date, SEVERITY_ORDER[e.severity], e.type))
        if compare != "week":
            by_week = {m.week: m for m in milestones}
            for e in events:
                e.frames = _frames(by_week[e.week], compare)
        return events

    def events(
        self, event_type: Optional[str] = None, start: Optional[datetime.date] = None, end: Optional[datetime.date] = None,
        compare: str = "week", zone: str = "spidle",
    ) -> List[InsightEvent]:
        milestones = zone_service.get_timeline(zone).milestones
        found = self._all_events(milestones, check_compare(compare))
        if event_type:
            found = [e for e in found if e.type == event_type]
        if start:
            found = [e for e in found if datetime.date.fromisoformat(e.date) >= start]
        if end:
            found = [e for e in found if datetime.date.fromisoformat(e.date) <= end]
        return found

    # ---- one milestone ----------------------------------------------------------------------

    def find_milestone(self, key: str, zone: str = "spidle") -> Optional[MilestoneItem]:
        """A milestone by date (YYYY-MM-DD, the nearest one on or before it) or by week number ('26', 'week 26')."""
        milestones = zone_service.get_timeline(zone).milestones
        key = key.strip().lower()
        try:
            day = datetime.date.fromisoformat(key)
        except ValueError:
            digits = re.search(r"\d+", key)
            if not digits:
                return None
            number = int(digits.group())
            return next((m for m in milestones if m.week == number), None)
        earlier = [m for m in milestones if datetime.date.fromisoformat(m.date) <= day]
        return earlier[-1] if earlier else None

    # ---- a period ---------------------------------------------------------------------------

    @staticmethod
    def _label(start: datetime.date, end: datetime.date, milestones: List[MilestoneItem]) -> str:
        last_day = calendar.monthrange(start.year, start.month)[1]
        if start.day == 1 and end == start.replace(day=last_day):
            return start.strftime("%B %Y")
        if len(milestones) == 1:
            return f"Week {milestones[0].week} ({milestones[0].date})"
        return f"{start.isoformat()} to {end.isoformat()}"

    def build(self, start: datetime.date, end: datetime.date, compare: str = "week", zone: str = "spidle") -> InsightsResponse:
        check_compare(compare)
        timeline = zone_service.get_timeline(zone)
        all_milestones = timeline.milestones
        indices = [i for i, m in enumerate(all_milestones) if start <= datetime.date.fromisoformat(m.date) <= end]
        if not indices:
            first, last = all_milestones[0].date, all_milestones[-1].date
            raise NoMilestonesInRange(
                f"No weekly milestone falls between {start.isoformat()} and {end.isoformat()}. "
                f"The timeline runs from {first} to {last}."
            )

        in_period = [all_milestones[i] for i in indices]
        before = all_milestones[indices[0] - 1] if indices[0] > 0 else None
        base = before.clearance_percent if before else in_period[0].clearance_percent

        excluded_views = [
            c for m in in_period for c in m.cameras
            if c.exclusion_code in (EXCLUDED_OCCLUDED, EXCLUDED_NOT_IN_VIEW)
        ]
        stats = InsightStats(
            milestones=len(in_period),
            start_clearance_percent=base,
            end_clearance_percent=in_period[-1].clearance_percent,
            clearance_change=round(in_period[-1].clearance_percent - base, 1),
            end_surface_scraped_pct=in_period[-1].surface_scraped_pct,
            trees_boxed=in_period[-1].trees_boxed,
            disputes=sum(1 for m in in_period if m.verdict == VERDICT_DISPUTE),
            occluded_readings=len(excluded_views),
            single_source_milestones=sum(1 for m in in_period if m.verdict == VERDICT_SINGLE_SOURCE),
            average_spread_pct=round(sum(m.spread_pct for m in in_period) / len(in_period), 1),
        )

        def point(m: MilestoneItem, inside: bool) -> InsightSeriesPoint:
            return InsightSeriesPoint(
                week=m.week, date=m.date, clearance_percent=m.clearance_percent,
                surface_scraped_pct=m.surface_scraped_pct, verdict=m.verdict, in_period=inside,
            )

        series = ([point(before, False)] if before else []) + [point(m, True) for m in in_period]

        milestone_cards: List[InsightMilestone] = []
        for i in indices:
            m = all_milestones[i]
            prev = all_milestones[i - 1] if i > 0 else None
            ref = _reference(all_milestones, i, compare)
            milestone_cards.append(InsightMilestone(
                week=m.week, date=m.date, clearance_percent=m.clearance_percent,
                change_from_previous=round(m.clearance_percent - prev.clearance_percent, 1) if prev else None,
                reference_label=_reference_label(ref, compare),
                change_vs_reference=round(m.clearance_percent - ref.clearance_percent, 1) if ref else None,
                revised_after_discussion=m.revised_after_discussion,
                verdict=m.verdict, reasoning=m.notes, frames=_frames(m, compare),
                geometry=m.geometry,
            ))

        monthly_fin = None
        if compare == "month":
            fin_start = before if before is not None else in_period[0]
            fin_end = in_period[-1]
            monthly_fin = compute_monthly_financials(zone, fin_start, fin_end, fin_end.date[:7])

        return InsightsResponse(
            start=start.isoformat(), end=end.isoformat(), label=self._label(start, end, in_period),
            stats=stats, series=series, events=self.events(start=start, end=end, compare=compare, zone=zone),
            milestones=milestone_cards, site_work_type=timeline.site_work_type, zone=zone,
            compare=compare, monthly_financials=monthly_fin,
        )


insights_service = InsightsService()
