"""
The monthly contractor claim for one site, and the Lead RTO's review of it (recommend / question).

The claim is Emma's monthly payment (frontend/src/paymentModel.js, shown in MonthlyClaimPanel):
  End   = last scan in the month
  Start = last scan before the month; if there is none, the first scan of the month
  Value per task = (End % - Start %) / 100 x task price (0 when progress went down)
It is calculated with compute_monthly_financials below, the backend copy of that maths, from the same
weekly scans the dashboard loads (GET /api/timeline), so the bot and the dashboard show the same S$
numbers. Task prices mirror frontend/src/components/monthlyPaymentConfig.js; keep the two in step. Nothing is stored except the RTO's reviews
(claim_reviews, append-only); the RTO recommends, a QS certifies, and nothing here releases money.
"""
import datetime
import re
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Sequence

from backend.services.site_store import SiteStore

# Mirror of frontend/src/components/monthlyPaymentConfig.js: (id, label, scan field, price in S$)
_DEMOLITION_TASKS = (
    ("structure", "Structure clearance", "clearance_percent", 720_000),
    ("debris", "Debris / scraping", "surface_scraped_pct", 480_000),
)
MONTHLY_TASKS_BY_SITE = {
    "spidle": _DEMOLITION_TASKS,
    "cambridge": _DEMOLITION_TASKS,
    "civil": (
        ("clearance", "Site clearance & earthworks", "clearance_percent", 850_000),
        ("scraping", "Surface scraping", "surface_scraped_pct", 350_000),
    ),
    "huntington": (
        ("substructure", "Substructure works", "clearance_percent", 1_400_000),
        ("footprint", "Footprint scraping", "surface_scraped_pct", 200_000),
    ),
}
SIMULATED_PRICE_SITES = frozenset({"civil", "huntington"})


@dataclass
class TaskValuation:
    id: str
    label: str
    field: str
    contract_price_sgd: int
    start_pct: float
    end_pct: float
    progress_pts: float
    earned_sgd: int
    cumulative_sgd: int
    dipped: bool


@dataclass
class MonthlyFinancials:
    month: str
    earned_this_month_sgd: int
    cumulative_earned_sgd: int
    contract_total_sgd: int
    cumulative_earned_pct: float
    is_simulated: bool
    tasks: List[TaskValuation]


def compute_monthly_financials(site_id: str, start, end, month: str) -> MonthlyFinancials:
    """Python mirror of frontend/src/paymentModel.js computeMonthlyPayment."""
    sid = (site_id or "").strip().lower()

    def pct(m, f):
        return round(min(100.0, max(0.0, float(getattr(m, f, 0.0) or 0.0))), 1)

    tasks = []
    for tid, label, f, price in MONTHLY_TASKS_BY_SITE.get(sid, _DEMOLITION_TASKS):
        s, e = pct(start, f), pct(end, f)
        prog = round(e - s, 1)
        tasks.append(TaskValuation(tid, label, f, price, s, e, prog,
                                   0 if prog < 0 else int(round(prog / 100.0 * price)),
                                   int(round(e / 100.0 * price)), prog < 0))
    total = sum(t.contract_price_sgd for t in tasks)
    cum = sum(t.cumulative_sgd for t in tasks)
    return MonthlyFinancials(month, sum(t.earned_sgd for t in tasks), cum, total,
                             round(100.0 * cum / total, 1) if total else 0.0, sid in SIMULATED_PRICE_SITES, tasks)


DECISIONS = ("recommended", "questioned")
BASES = ("site", "camera")          # site: the Lead RTO's corrected figure; camera: the camera's own reading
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
    financials: MonthlyFinancials
    reviews: List[dict] = field(default_factory=list)   # newest first
    # The same claim on the AI's own readings, set only when a Lead RTO site check disputed the start or end scan
    ai_financials: Optional[MonthlyFinancials] = None

    @property
    def ai_total(self) -> Optional[int]:
        return self.ai_financials.earned_this_month_sgd if self.ai_financials else None

    @property
    def total(self) -> int:
        return self.financials.earned_this_month_sgd

    @property
    def review(self) -> Optional[dict]:
        """The current decision for this month (the latest review), or None."""
        return self.reviews[0] if self.reviews else None

    @property
    def basis(self) -> str:
        """The figures the latest decision used ('site' when there is none)."""
        return (self.review or {}).get("basis") or "site"

    def total_for(self, basis: str) -> int:
        """The claim on the site figure, or on the camera's reading (the same when nothing was corrected)."""
        return self.ai_total if basis == "camera" and self.ai_total is not None else self.total

    @property
    def changed_since_review(self) -> bool:
        r = self.review
        return r is not None and abs(float(r["amount_sgd"]) - self.total_for(self.basis)) >= 1


class _AiReading:
    """A scan as the AI read it: a disputed site check replaced clearance_percent and kept the AI's value."""
    def __init__(self, m):
        self._m = m

    def __getattr__(self, name):
        if name == "clearance_percent":
            return self._m.ai_clearance_percent
        return getattr(self._m, name)


def _site_assessed(m) -> bool:
    return getattr(m, "ai_clearance_percent", None) is not None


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
            ai_financials=(compute_monthly_financials(
                site_id, _AiReading(start) if _site_assessed(start) else start,
                _AiReading(end) if _site_assessed(end) else end, month)
                if _site_assessed(start) or _site_assessed(end) else None),
        )

    def review(self, site_id: str, month: str, decision: str, actor_name: str, source: str,
               reason: Optional[str] = None, telegram_user_id: Optional[int] = None,
               basis: Optional[str] = None, created_at: Optional[str] = None) -> Claim:
        """Record a recommend / question decision on the claim as it stands now, on the site figure or the
        camera's reading (basis; default: the basis of the latest decision, else the site figure)."""
        if decision not in DECISIONS:
            raise ClaimError(f"Unknown decision '{decision}'.")
        if basis is not None and basis not in BASES:
            raise ClaimError(f"Unknown basis '{basis}'.")
        if not MONTH_RE.match(month or ""):
            raise ClaimError("Month must look like 2026-12.")
        reason = (reason or "").strip() or None
        if decision == "questioned" and not reason:
            raise ClaimError("Say what is wrong with the claim, so the QS knows what to check.")
        c = self.claim(site_id, month)
        basis = basis or c.basis
        self.store.add_claim_review({
            "site_id": site_id, "month": month, "decision": decision, "reason": reason, "basis": basis,
            "amount_sgd": c.total_for(basis), "period_start": c.start.date, "period_end": c.end.date,
            "actor_telegram_id": telegram_user_id, "actor_name": (actor_name or "").strip() or "Lead RTO",
            "source": source, **({"created_at": created_at} if created_at else {}),
        })
        return self.claim(site_id, month)
