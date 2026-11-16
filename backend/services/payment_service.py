"""
Payments: quantity x rate = amount payable, per site and week.

Pure functions, no I/O. The quantity comes from measured progress:
  m2 (clearance):  payable % of the site x site area (m2)
  m3 (earthworks): payable % of the site x site area (m2) x excavation depth (m)

"Payable %" is new progress above the highest level already reached, so a measurement that dips
(the cameras are noisy, about +/-5 pts) and then recovers is not paid twice. A week whose progress
is below that level has 0 payable. If the area (or, for m3, the depth) is not configured the
quantity and amount are None ("not measured"), never a guess.
"""
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import List, Optional, Sequence, Tuple

UNITS = ("m2", "m3")
UNIT_LABEL = {"m2": "m²", "m3": "m³"}


@dataclass(frozen=True)
class SiteTerms:
    site_id: str
    unit: str                              # m2 | m3
    rate: float                            # per unit
    currency: str = "SGD"
    area_m2: Optional[float] = None
    area_is_placeholder: bool = True
    excavation_depth_m: Optional[float] = None

    def __post_init__(self):
        if self.unit not in UNITS:
            raise ValueError(f"payment unit must be one of {UNITS}, got {self.unit!r}")
        if self.rate < 0:
            raise ValueError("rate cannot be negative")

    @property
    def missing(self) -> Optional[str]:
        """What stops a quantity being computed, or None if nothing does."""
        if not self.area_m2:
            return "site area not configured"
        if self.unit == "m3" and not self.excavation_depth_m:
            return "excavation depth not configured (needed for m³)"
        return None


@dataclass(frozen=True)
class WeekPayment:
    week: int
    date: str
    progress_percent: float
    delta_percent: float             # versus previous week, as measured (can be negative)
    payable_percent: float           # new progress above the previous high-water mark (>= 0)
    quantity: Optional[float]        # None = not measurable
    unit: str
    rate: float
    amount: Optional[float]
    currency: str


def _money(x: float) -> float:
    return float(Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def quantity_for(payable_percent: float, terms: SiteTerms) -> Optional[float]:
    if terms.missing:
        return None
    q = payable_percent / 100.0 * terms.area_m2
    if terms.unit == "m3":
        q *= terms.excavation_depth_m
    return round(q, 2)


def payment_table(progress: Sequence[Tuple[int, str, float]], terms: SiteTerms) -> List[WeekPayment]:
    """`progress` is (week, date, progress_percent) per measured week, in any order."""
    rows: List[WeekPayment] = []
    previous = 0.0      # progress before week 1 is the baseline: 0%
    high_water = 0.0
    for week, date, pct in sorted(progress, key=lambda p: p[0]):
        payable = max(0.0, pct - high_water)
        high_water = max(high_water, pct)
        qty = quantity_for(payable, terms)
        rows.append(WeekPayment(
            week=week, date=date,
            progress_percent=round(pct, 2),
            delta_percent=round(pct - previous, 2),
            payable_percent=round(payable, 2),
            quantity=qty, unit=terms.unit, rate=terms.rate,
            amount=None if qty is None else _money(qty * terms.rate),
            currency=terms.currency,
        ))
        previous = pct
    return rows


def totals(rows: Sequence[WeekPayment]) -> dict:
    """Sums over the measurable weeks; `unmeasured_weeks` counts the rest."""
    measured = [r for r in rows if r.quantity is not None]
    return {
        "weeks": len(rows),
        "unmeasured_weeks": len(rows) - len(measured),
        "quantity": round(sum(r.quantity for r in measured), 2) if measured else None,
        "amount": _money(sum(r.amount for r in measured)) if measured else None,
        "unit": rows[0].unit if rows else None,
        "currency": rows[0].currency if rows else None,
    }


def formula_text(row: WeekPayment, terms: Optional[SiteTerms] = None) -> str:
    """'1,050.00 m² × S$100.00 = S$105,000.00', or a 'not measured' line."""
    if row.quantity is None:
        why = terms.missing if terms and terms.missing else "quantity could not be computed"
        return f"not measured ({why})"
    sym = "S$" if row.currency == "SGD" else f"{row.currency} "
    return f"{row.quantity:,.2f} {UNIT_LABEL[row.unit]} × {sym}{row.rate:,.2f} = {sym}{row.amount:,.2f}"
