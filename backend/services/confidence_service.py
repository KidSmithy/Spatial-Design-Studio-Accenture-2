"""
Confidence meter: a 0-100 score for one measured week, with the reasons behind it.

Pure function of the stored WeekRecord and the site's camera list: no I/O, no model calls. The
score starts at 100 and each issue subtracts its penalty (weights in backend/config.py,
CONFIDENCE_PENALTY_*). Each reason carries its own message, so the dashboard and the Telegram bot
can show exactly why, e.g. "Camera 2: view obstructed (-20)".
"""
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from backend.config import settings
from backend.models.schemas import (
    EXCLUDED_NO_FOOTAGE, EXCLUDED_NOT_IN_VIEW, EXCLUDED_OCCLUDED,
    VERDICT_DISPUTE, VERDICT_SINGLE_SOURCE, WeekRecord,
)


@dataclass(frozen=True)
class ConfidenceReason:
    code: str            # NO_FOOTAGE | SITE_NOT_IN_VIEW | OCCLUDED | SINGLE_SOURCE | DISPUTE | REVISED | PROGRESS_DROP
    penalty: int
    message: str
    camera_id: Optional[str] = None

    def as_dict(self) -> dict:
        return {"code": self.code, "penalty": self.penalty, "message": self.message, "camera_id": self.camera_id}


@dataclass(frozen=True)
class Confidence:
    score: int
    reasons: List[ConfidenceReason] = field(default_factory=list)

    @property
    def headline(self) -> str:
        """One line for a card or a bot message, e.g. 'Camera 2: view obstructed → confidence 65%'."""
        if not self.reasons:
            return f"All cameras clear and in agreement → confidence {self.score}%"
        worst = max(self.reasons, key=lambda r: r.penalty)
        more = len(self.reasons) - 1
        extra = f" (+{more} more)" if more else ""
        return f"{worst.message}{extra} → confidence {self.score}%"


def score_week(record: WeekRecord, cameras: Dict[str, str]) -> Confidence:
    """
    `cameras` maps every camera configured for the site (id -> label), so a camera with no reading
    at all is noticed. Readings for cameras not in the map are still scored, under their own label.
    """
    s = settings
    reasons: List[ConfidenceReason] = []
    arb = record.arbitration
    readings = {r.camera_id: r for r in record.readings}
    excluded = {e.camera_id: e.code for e in arb.excluded_cameras}
    labels = dict(cameras)
    for r in record.readings:
        labels.setdefault(r.camera_id, r.camera_label)

    # Per camera: at most one penalty, for the most serious issue.
    for cam_id, label in labels.items():
        reading = readings.get(cam_id)
        code = excluded.get(cam_id)
        m = reading.measurement if reading else None
        if reading is None or code == EXCLUDED_NO_FOOTAGE:
            reasons.append(ConfidenceReason(EXCLUDED_NO_FOOTAGE, s.CONFIDENCE_PENALTY_NO_FOOTAGE,
                                            f"{label}: no footage this week", cam_id))
        elif code == EXCLUDED_NOT_IN_VIEW or not m.site_in_view:
            reasons.append(ConfidenceReason(EXCLUDED_NOT_IN_VIEW, s.CONFIDENCE_PENALTY_NOT_IN_VIEW,
                                            f"{label}: site out of view", cam_id))
        elif code == EXCLUDED_OCCLUDED or m.canopy_occlusion_observed:
            reasons.append(ConfidenceReason(EXCLUDED_OCCLUDED, s.CONFIDENCE_PENALTY_OCCLUDED,
                                            f"{label}: view obstructed", cam_id))
        elif m.progress_dropped:
            why = f" ({m.drop_explanation.strip()})" if m.drop_explanation.strip() else ""
            reasons.append(ConfidenceReason("PROGRESS_DROP", s.CONFIDENCE_PENALTY_PROGRESS_DROP,
                                            f"{label}: progress dropped since last week{why}", cam_id))

    # Whole-week issues.
    if arb.verdict == VERDICT_SINGLE_SOURCE:
        reasons.append(ConfidenceReason(VERDICT_SINGLE_SOURCE, s.CONFIDENCE_PENALTY_SINGLE_SOURCE,
                                        "Only one camera reading counted (no cross-check)"))
    elif arb.verdict == VERDICT_DISPUTE:
        reasons.append(ConfidenceReason(VERDICT_DISPUTE, s.CONFIDENCE_PENALTY_DISPUTE,
                                        f"Cameras disagree by {arb.spread_pct:.1f} pts "
                                        f"({arb.clearance_min_pct:.1f}-{arb.clearance_max_pct:.1f}%)"))
    if arb.revised_after_discussion:
        reasons.append(ConfidenceReason("REVISED", s.CONFIDENCE_PENALTY_REVISED,
                                        "Readings were revised after the cameras were cross-checked"))

    score = max(0, 100 - sum(r.penalty for r in reasons))
    return Confidence(score=score, reasons=reasons)
