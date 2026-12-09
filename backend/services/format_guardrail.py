"""
Pass/Fail Format Guardrail Checker, Text/Unit Normalizer & Deterministic Headline Builder.

Guarantees uniform formatting across all 4 sites (Demolition: Spidle/Cambridge;
Groundworks: Civil/Huntington) and both modes (week operational vs. month operational):
  - Normalizes m3 -> m³, m2 -> m², ISO YYYY-MM-DD -> '22 Oct 2025', and punctuation.
  - Validates SceneObservation (exact 1 sentence per field, word cap, zero boilerplate/cross-domain leaks).
  - Validates ExecutiveBriefing (exact 3 fixed category slots, 1 sentence <= 22 words each, no money).
  - Builds deterministic, zero-drift headlines for SummaryCard.
"""
from __future__ import annotations

import datetime
import re
from typing import List, Tuple

from pydantic import BaseModel, Field

from backend.models.schemas import (
    ExecutiveBriefing,
    InsightsResponse,
    SITE_WORK_DEMOLITION,
    SceneObservation,
)

# Fixed 3-slot executive bullet contracts. Week and month share the same slots: money is not part
# of the narrative (the Overview monthly payment panel owns the contract figures).
DEMOLITION_SLOTS: Tuple[str, str, str] = ("DEMOLITION", "SITE STATUS", "MONITORING")
GROUNDWORKS_SLOTS: Tuple[str, str, str] = ("EXCAVATION", "SITE STATUS", "MONITORING")

# Banned boilerplate & cross-domain leak patterns (case-insensitive)
_BANNED_BOILERPLATE = (
    "single_source",
    "concurrent_agreement",
    "project rules",
    "arbiter",
    "verdict",
)
_BANNED_ON_DEMOLITION = (
    "surface scraped",
    "subgrade",
    "topsoil",
    "soil strata",
    "concrete slab",
)
_BANNED_ON_GROUNDWORKS = (
    "pre-demolition",
    "standing structure",
    "building demolished",
    "teardown",
)

_ISO_DATE_RE = re.compile(r"\b(20\d{2})-(\d{2})-(\d{2})\b")
# Money must never appear in an executive bullet: the Overview monthly payment panel owns the claim figures.
_MONEY_RE = re.compile(r"(?i)(?:s\$|\bsgd\b|\bcontract (?:sum|value|price)\b|\bmonthly (?:claim|payment)\b|\bearned\b|\bpayable\b)")
_M3_RE = re.compile(r"\bm3\b", re.IGNORECASE)
_M2_RE = re.compile(r"\bm2\b", re.IGNORECASE)
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9])")


class GuardrailResult(BaseModel):
    passed: bool
    violations: List[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Formatting & Normalization Helpers
# ---------------------------------------------------------------------------

def format_date_human(iso: str) -> str:
    """Format '2025-10-22' -> '22 Oct 2025' (matching InsightsView dayMonthYear)."""
    d = datetime.date.fromisoformat(iso[:10])
    return f"{d.day} {d.strftime('%b %Y')}"


def normalize_text(text: str) -> str:
    """Normalize units (m3->m³, m2->m²), ISO dates -> '22 Oct 2025', whitespace, and trailing period."""
    if not text:
        return ""
    s = " ".join(text.strip().split())
    s = _M3_RE.sub("m³", s)
    s = _M2_RE.sub("m²", s)

    def _repl_date(m: re.Match) -> str:
        try:
            return format_date_human(m.group(0))
        except ValueError:
            return m.group(0)

    s = _ISO_DATE_RE.sub(_repl_date, s)
    if s and s[-1] not in ".!?":
        s += "."
    return s


def count_sentences(text: str) -> int:
    s = text.strip()
    if not s:
        return 0
    parts = [p for p in _SENTENCE_SPLIT_RE.split(s) if p.strip()]
    return len(parts)


def expected_slots(domain: str, compare: str = "week") -> Tuple[str, str, str]:
    """The same 3 operational slots for week and month (`compare` kept for call-site symmetry)."""
    return DEMOLITION_SLOTS if domain == "demolition" else GROUNDWORKS_SLOTS


def _find_forbidden(text: str, domain: str) -> List[str]:
    low = text.lower()
    hits = [w for w in _BANNED_BOILERPLATE if w in low]
    if domain == "demolition":
        hits += [w for w in _BANNED_ON_DEMOLITION if w in low]
    else:
        hits += [w for w in _BANNED_ON_GROUNDWORKS if w in low]
    return hits


# ---------------------------------------------------------------------------
# Normalizers & Pass/Fail Checkers
# ---------------------------------------------------------------------------

def normalize_scene_observation(obs: SceneObservation) -> SceneObservation:
    return obs.model_copy(update={
        "evidence": normalize_text(obs.evidence),
        "change_since_previous_week": normalize_text(obs.change_since_previous_week),
        "change_since_previous_month": normalize_text(obs.change_since_previous_month),
    })


def check_scene_observation(
    obs: SceneObservation,
    domain: str,
    is_baseline: bool = False,
    has_week_ref: bool = True,
    has_month_ref: bool = True,
    max_words: int = 32,
) -> GuardrailResult:
    """Pass/Fail format check for weekly camera SceneObservation."""
    violations: List[str] = []
    fields_to_check = [("evidence", obs.evidence, True)]
    if not is_baseline and has_week_ref:
        fields_to_check.append(("change_since_previous_week", obs.change_since_previous_week, True))
    if not is_baseline and has_month_ref:
        fields_to_check.append(("change_since_previous_month", obs.change_since_previous_month, True))

    for name, val, required in fields_to_check:
        s = (val or "").strip()
        if required and len(s.split()) < 4:
            violations.append(f"{name}: too short ({len(s.split())} words); must be 1 concrete sentence.")
            continue
        if count_sentences(s) != 1:
            violations.append(f"{name}: must be exactly 1 sentence (got {count_sentences(s)}).")
        if len(s.split()) > max_words:
            violations.append(f"{name}: exceeds {max_words}-word limit ({len(s.split())} words).")
        for bad in _find_forbidden(s, domain):
            violations.append(f"{name}: contains forbidden term '{bad}' for {domain}.")

    return GuardrailResult(passed=len(violations) == 0, violations=violations)


def normalize_executive_briefing(brief: ExecutiveBriefing) -> ExecutiveBriefing:
    return brief.model_copy(update={
        "headline": normalize_text(brief.headline),
        "key_changes": [
            c.model_copy(update={
                "category": c.category.strip().upper(),
                "text": normalize_text(c.text),
            })
            for c in brief.key_changes
        ],
        "action_items": [normalize_text(a) for a in brief.action_items],
        "disclaimers": [normalize_text(d) for d in brief.disclaimers],
    })


def check_executive_briefing(
    brief: ExecutiveBriefing,
    domain: str,
    compare: str = "week",
    max_words: int = 24,
) -> GuardrailResult:
    """Pass/Fail format check for ExecutiveBriefing (3 fixed slots, 1 sentence each, no money)."""
    violations: List[str] = []
    slots = expected_slots(domain, compare)

    if len(brief.key_changes) != 3:
        violations.append(f"key_changes: must have exactly 3 items (got {len(brief.key_changes)}).")
    else:
        got_cats = tuple(c.category.strip().upper() for c in brief.key_changes)
        if got_cats != slots:
            violations.append(f"key_changes categories must be {list(slots)} in exact order (got {list(got_cats)}).")

    for idx, c in enumerate(brief.key_changes):
        s = (c.text or "").strip()
        if count_sentences(s) != 1:
            violations.append(f"key_changes[{idx}] ({c.category}): must be exactly 1 sentence (got {count_sentences(s)}).")
        if len(s.split()) > max_words:
            violations.append(f"key_changes[{idx}] ({c.category}): exceeds {max_words}-word limit ({len(s.split())} words).")
        for bad in _find_forbidden(s, domain):
            violations.append(f"key_changes[{idx}] ({c.category}): contains forbidden term '{bad}' for {domain}.")
        if _MONEY_RE.search(s):
            violations.append(f"key_changes[{idx}] ({c.category}): must not mention money; the payment panel owns the contract figures.")
    return GuardrailResult(passed=len(violations) == 0, violations=violations)


# ---------------------------------------------------------------------------
# Deterministic Headlines (100% uniform across all 4 zones & Week/Month modes)
# ---------------------------------------------------------------------------

def build_deterministic_headline(data: InsightsResponse) -> str:
    """
    Build a uniform 1-line headline from deterministic 3D geometry:
      "<Domain> reached X.X% (+Y.Y%) on DD MMM YYYY — <metric 1>, <metric 2>." (week)
      "<Domain> reached X.X% (+Y.Y%) in <Month YYYY> — <metric 1>, <metric 2>." (month)
    Money is never part of the headline; the Overview payment panel owns the contract figures.
    """
    s = data.stats
    last_m = data.milestones[-1] if data.milestones else None
    geo = last_m.geometry if last_m else None
    zone = (data.zone or "").strip().lower()
    is_dem = (data.site_work_type == SITE_WORK_DEMOLITION) or zone in ("spidle", "cambridge")

    if is_dem:
        subject = "Demolition"
    elif zone == "huntington":
        subject = "Substructure"
    else:
        subject = "Excavation"

    pct = f"{s.end_clearance_percent:.1f}%"
    if s.clearance_change == 0:
        delta_str = "no change"
    else:
        delta_str = f"{s.clearance_change:+.1f}%"

    # Month mode names the month of the last check; week mode names the day
    if data.compare == "month" and last_m:
        when = f"in {datetime.date.fromisoformat(last_m.date[:10]).strftime('%B %Y')}"
    elif last_m:
        when = f"on {format_date_human(last_m.date)}"
    else:
        when = f"in {data.label}"
    if is_dem:
        removed_txt = f"{round(geo.removed_m3):,} m³ removed" if (geo and geo.removed_m3 is not None) else f"{pct} envelope removed"
        if zone == "spidle":
            if geo and geo.standing_m3 is not None and geo.standing_m3 > 0:
                sec_txt = f"{round(geo.standing_m3):,} m³ standing"
            else:
                sec_txt = "structure fully removed"
        else:
            if geo and geo.rubble_m3 is not None and geo.rubble_m3 > 0:
                sec_txt = f"{round(geo.rubble_m3):,} m³ rubble on site"
            elif s.end_clearance_percent >= 99.0:
                sec_txt = "site cleared of rubble"
            else:
                sec_txt = "no rubble modelled"
        return f"{subject} reached {pct} ({delta_str}) {when} — {removed_txt}, {sec_txt}."

    if zone == "huntington":
        slab = geo.slab_pct if (geo and geo.slab_pct is not None) else s.end_surface_scraped_pct
        cut_txt = (
            f"{round(geo.weekly_cut_m3):,} m³ cut"
            if (geo and geo.weekly_cut_m3 is not None)
            else f"{geo.worked_footprint_pct:.1f}% footprint" if (geo and geo.worked_footprint_pct is not None) else "optical DEM tracked"
        )
        return f"{subject} reached {pct} ({delta_str}) {when} — {slab:.1f}% cured slab, {cut_txt}."

    # Civil (Zone 1)
    cut_txt = f"{round(geo.weekly_cut_m3):,} m³ cut" if (geo and geo.weekly_cut_m3 is not None) else "optical DEM tracked"
    pit_pct = geo.secondary_percent if geo else s.end_surface_scraped_pct
    return f"{subject} reached {pct} ({delta_str}) {when} — {cut_txt}, {pit_pct:.1f}% active pit."
