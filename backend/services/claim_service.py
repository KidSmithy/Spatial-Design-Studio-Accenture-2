"""
The monthly contractor claim for one site, and the Lead RTO's review of it (recommend / question).

The claim is Emma's monthly payment (frontend/src/paymentModel.js, shown in MonthlyClaimPanel):
  End   = last scan in the month
  Start = last scan before the month; if there is none, the first scan of the month
  Value per task = (End % - Start %) / 100 x task price (0 when progress went down)
It is calculated with insights_service.compute_monthly_financials, the backend copy of that maths, from
the same weekly scans the dashboard loads (GET /api/timeline), so the bot, the dashboard and the
monthly insights all show the same S$ numbers. Nothing is stored except the RTO's reviews
(claim_reviews, append-only); the RTO recommends, a QS certifies, and nothing here releases money.
"""
import datetime
import re
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Sequence

from backend.services.insights_service import compute_monthly_financials
from backend.services.site_store import SiteStore

DECISIONS = ("recommended", "questioned")
MONTH_RE = re.compile(r"^\d{4}-\d{2}$")


class ClaimError(ValueError):
    """A refusal with a user-facing message (unknown month, no scans, missing reason)."""


@dataclass
class Claim:
    site_id: str
    month: str                      # 'YYYY-MM'
    months: List[str]               # every month with scans, oldest first
    start: object                   # milestone: .week, .date, .clearance_percent, .surface_scraped_pct
    end: object
    start_is_previous_month: bool
    scans_in_month: int
    in_progress: bool               # latest month whose last scan is before the month's last day
    financials: object              # MonthlyFinancials
    reviews: List[dict] = field(default_factory=list)   # newest first

    @property
    def total(self) -> int:
        return self.financials.earned_this_month_sgd

    @property
    def review(self) -> Optional[dict]:
        """The current decision for this month (the latest review), or None."""
        return self.reviews[0] if self.reviews else None

    @property
    def changed_since_review(self) -> bool:
        r = self.review
        return r is not None and abs(float(r["amount_sgd"]) - self.total) >= 1


def _last_day(month: str) -> str:
    y, m = map(int, month.split("-"))
    nxt = datetime.date(y + (m == 12), m % 12 + 1, 1)
    return (nxt - datetime.timedelta(days=1)).isoformat()


def _scans_from_timeline(site_id: str) -> Sequence[object]:
    from backend.services.zone_service import zone_service      # heavy (cv2, Gemini); loaded on first use
    return zone_service.get_timeline(site_id).milestones


class ClaimService:
    def __init__(self, store: SiteStore, scans: Callable[[str], Sequence[object]] = _scans_from_timeline):
        self.store = store
        self.scans = scans

    def claim(self, site_id: str, month: Optional[str] = None) -> Claim:
        """The claim for `month` ('YYYY-MM'), or for the latest month with scans."""
        scans = sorted((m for m in self.scans(site_id) if re.match(r"^\d{4}-\d{2}-\d{2}", str(m.date or ""))),
                       key=lambda m: m.date)
        months = sorted({m.date[:7] for m in scans})
        if not months:
            raise ClaimError("This site has no weekly scans yet, so there is no monthly claim.")
        if month is not None and month not in months:
            raise ClaimError(f"No scans in {month}. Months with scans: {', '.join(months)}.")
        month = month or months[-1]
        in_month = [m for m in scans if m.date[:7] == month]
        before = [m for m in scans if m.date < in_month[0].date]
        start, end = (before[-1] if before else in_month[0]), in_month[-1]
        return Claim(
            site_id=site_id, month=month, months=months, start=start, end=end,
            start_is_previous_month=bool(before), scans_in_month=len(in_month),
            in_progress=month == months[-1] and end.date < _last_day(month),
            financials=compute_monthly_financials(site_id, start, end, month),
            reviews=self.store.list_claim_reviews(site_id, month),
        )

    def review(self, site_id: str, month: str, decision: str, actor_name: str, source: str,
               reason: Optional[str] = None, telegram_user_id: Optional[int] = None) -> Claim:
        """Record a recommend / question decision on the claim as it stands now."""
        if decision not in DECISIONS:
            raise ClaimError(f"Unknown decision '{decision}'.")
        if not MONTH_RE.match(month or ""):
            raise ClaimError("Month must look like 2026-12.")
        reason = (reason or "").strip() or None
        if decision == "questioned" and not reason:
            raise ClaimError("Say what is wrong with the claim, so the QS knows what to check.")
        c = self.claim(site_id, month)
        self.store.add_claim_review({
            "site_id": site_id, "month": month, "decision": decision, "reason": reason,
            "amount_sgd": c.total, "period_start": c.start.date, "period_end": c.end.date,
            "actor_telegram_id": telegram_user_id, "actor_name": (actor_name or "").strip() or "Lead RTO",
            "source": source,
        })
        return self.claim(site_id, month)
