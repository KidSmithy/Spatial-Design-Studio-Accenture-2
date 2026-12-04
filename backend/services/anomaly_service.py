"""
Anomaly flags for one site: monitoring of what was measured, not prediction.

Pure function: weekly progress + stored payments + site terms in, a list of Flag out. Thresholds are
ANOMALY_* in backend/config.py. Every flag carries a dedupe_key, so recomputing upserts the same row
instead of adding a duplicate, and a flag that no longer applies can be closed.

velocity
  slowdown  a week's gain is below ANOMALY_SLOWDOWN_RATIO of the trailing pace
  stall     ANOMALY_STALL_WEEKS or more weeks in a row with (almost) no gain, before completion
  spike     a single-week gain of ANOMALY_SPIKE_PTS or more: check before paying
payment_mismatch
  amount      an issued / acknowledged / disputed payment's amount differs from what the
              measurements give now
  regression  measured progress is now well below a level that was already counted as payable
  low_conf    a week with a payable amount rests on a low-confidence measurement
obstruction
  a camera was obstructed or out of view that week
low_confidence
  any week at or below ANOMALY_LOW_CONFIDENCE (shown to the Lead RTO; the payment version stays on the dashboard)
"""
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence

from backend.config import settings
from backend.services.payment_service import SiteTerms, payment_table

LOCKED_STATUSES = ("issued", "acknowledged", "disputed")


@dataclass(frozen=True)
class Flag:
    type: str              # velocity | payment_mismatch | obstruction
    severity: str          # info | warning | critical
    week: int
    message: str
    dedupe_key: str
    details: Optional[dict] = None   # the structured reason (backend/services/rto_reason_service.py)

    def as_row(self, site_id: str) -> dict:
        row = {"site_id": site_id, "week": self.week, "type": self.type, "severity": self.severity,
               "message": self.message, "dedupe_key": self.dedupe_key, "source": "system"}
        if self.details is not None:
            row["details"] = self.details
        return row


@dataclass(frozen=True)
class WeekPoint:
    week: int
    date: str
    progress_percent: float
    confidence_score: int
    confidence_reasons: Sequence[dict] = ()


def _money(terms: SiteTerms, amount: float) -> str:
    sym = "S$" if terms.currency == "SGD" else f"{terms.currency} "
    return f"{sym}{amount:,.2f}"


def detect(site_id: str, weeks: Sequence[WeekPoint], payments: Sequence[dict], terms: SiteTerms) -> List[Flag]:
    """`payments` are stored rows with at least week, status, amount."""
    s = settings
    pts = sorted(weeks, key=lambda w: w.week)
    if not pts:
        return []
    table = {p.week: p for p in payment_table([(w.week, w.date, w.progress_percent) for w in pts], terms)}
    flags: List[Flag] = []

    # ---- velocity -------------------------------------------------------------------------
    gains = [table[w.week].delta_percent for w in pts]
    for i, w in enumerate(pts):
        gain = gains[i]
        done = w.progress_percent >= s.ANOMALY_COMPLETE_PCT
        prev = pts[i - 1].progress_percent if i else 0.0
        if i >= s.ANOMALY_TRAILING_WEEKS and not done and prev < s.ANOMALY_COMPLETE_PCT:
            window = gains[i - s.ANOMALY_TRAILING_WEEKS:i]
            pace = sum(max(0.0, g) for g in window) / len(window)
            if pace >= s.ANOMALY_MIN_PACE_PTS and gain < s.ANOMALY_SLOWDOWN_RATIO * pace:
                flags.append(Flag("velocity", "warning", w.week,
                                  f"Progress slowed: {gain:+.1f} pts this week against a "
                                  f"{s.ANOMALY_TRAILING_WEEKS}-week pace of {pace:+.1f} pts/week.",
                                  f"velocity:slowdown:{site_id}:{w.week}"))
        if gain >= s.ANOMALY_SPIKE_PTS:
            flags.append(Flag("velocity", "warning", w.week,
                              f"Progress jumped {gain:+.1f} pts in one week, from {prev:.1f}% "
                              f"to {w.progress_percent:.1f}%. Check the camera frames to confirm it.",
                              f"velocity:spike:{site_id}:{w.week}"))

    # stall: runs of consecutive weeks with gain below epsilon, while not complete
    run_start: Optional[int] = None
    for i, w in enumerate(pts + [None]):
        stalled = (w is not None and i > 0 and gains[i] < s.ANOMALY_STALL_EPSILON_PTS
                   and w.progress_percent < s.ANOMALY_COMPLETE_PCT)
        if stalled and run_start is None:
            run_start = i
        if not stalled and run_start is not None:
            length = i - run_start
            if length >= s.ANOMALY_STALL_WEEKS:
                first, last = pts[run_start], pts[i - 1]
                flags.append(Flag("velocity", "warning", last.week,
                                  f"No measurable progress for {length} weeks (weeks {first.week}-{last.week}, "
                                  f"{first.date} to {last.date}); still at {last.progress_percent:.1f}%.",
                                  f"velocity:stall:{site_id}:{first.week}"))
            run_start = None

    # ---- payments -------------------------------------------------------------------------
    for p in payments:
        row = table.get(p["week"])
        if row is None or p.get("status") not in LOCKED_STATUSES:
            continue
        stored = None if p.get("amount") is None else float(p["amount"])
        now = row.amount
        if (stored is None) != (now is None) or (stored is not None and abs(stored - now) > s.ANOMALY_AMOUNT_TOLERANCE):
            fmt = lambda a: "not measured" if a is None else _money(terms, a)
            flags.append(Flag("payment_mismatch", "critical", p["week"],
                              f"Week {p['week']} was {p['status']} at {fmt(stored)} but the measurements now give {fmt(now)}.",
                              f"payment:amount:{site_id}:{p['week']}"))

    peak_week, peak = pts[0].week, pts[0].progress_percent
    regressed_at: Optional[WeekPoint] = None
    for w in pts:
        if w.progress_percent > peak:
            peak_week, peak = w.week, w.progress_percent
        elif peak - w.progress_percent >= s.ANOMALY_REGRESSION_PTS:
            regressed_at = w
    if regressed_at is not None:
        locked = any(p.get("status") in LOCKED_STATUSES and p["week"] <= peak_week for p in payments)
        flags.append(Flag("payment_mismatch", "critical" if locked else "warning", regressed_at.week,
                          f"Measured progress fell to {regressed_at.progress_percent:.1f}% in week {regressed_at.week}, "
                          f"but {peak:.1f}% (week {peak_week}) was already counted as payable"
                          + (" and paid." if locked else "."),
                          f"payment:regression:{site_id}:{peak_week}"))

    for w in pts:
        row = table[w.week]
        if row.amount and w.confidence_score <= s.ANOMALY_LOW_CONFIDENCE:
            flags.append(Flag("payment_mismatch", "warning", w.week,
                              f"{_money(terms, row.amount)} payable for week {w.week} rests on a "
                              f"{w.confidence_score}% confidence measurement.",
                              f"payment:low_conf:{site_id}:{w.week}"))

    # ---- low_confidence: the AI's own reading is weak, whatever the payment --------------------
    for w in pts:
        if w.confidence_score <= s.ANOMALY_LOW_CONFIDENCE:
            top = max(w.confidence_reasons, key=lambda r: r.get("penalty", 0), default=None)
            why = f" Main reason: {top['message']}." if top else ""
            flags.append(Flag("low_confidence", "warning", w.week,
                              f"AI confidence was {w.confidence_score}% in week {w.week}.{why}",
                              f"low_confidence:{site_id}:{w.week}"))

    # ---- obstruction ----------------------------------------------------------------------
    for w in pts:
        msgs = [r["message"] for r in w.confidence_reasons if r.get("code") in ("OCCLUDED", "SITE_NOT_IN_VIEW")]
        if msgs:
            flags.append(Flag("obstruction", "info", w.week, "; ".join(msgs) + ".",
                              f"obstruction:{site_id}:{w.week}"))

    return sorted(flags, key=lambda f: (f.week, f.type, f.dedupe_key))


def points_from_rows(rows: Sequence[dict]) -> List[WeekPoint]:
    """weekly_progress rows (site-level, zone_id null) -> WeekPoint."""
    return [WeekPoint(week=r["week"], date=str(r["date"]), progress_percent=float(r["progress_percent"]),
                      confidence_score=int(r["confidence_score"]), confidence_reasons=r.get("confidence_reasons") or [])
            for r in rows if r.get("zone_id") is None]


def by_week(flags: Sequence[Flag]) -> Dict[int, List[Flag]]:
    out: Dict[int, List[Flag]] = {}
    for f in flags:
        out.setdefault(f.week, []).append(f)
    return out
