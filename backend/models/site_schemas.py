"""API responses for sites, payments, flags, week summaries and the audit trail (backend/routers/sites.py)."""
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class ConfidenceReasonOut(BaseModel):
    code: str
    penalty: int
    message: str
    camera_id: Optional[str] = None


class ConfidenceOut(BaseModel):
    score: int = Field(description="0-100")
    headline: str = Field(description="e.g. 'Camera 2: view obstructed → confidence 65%'")
    reasons: List[ConfidenceReasonOut]


class FlagOut(BaseModel):
    id: int
    site_id: str
    zone_id: Optional[str] = None
    week: Optional[int] = None
    week_date: Optional[str] = Field(None, description="The date of that week's measurement (weekly_progress), "
                                                       "used to place the flag on the dashboard timeline")
    type: str = Field(description="velocity | payment_mismatch | obstruction | site_report | dispute | low_confidence | debris")
    severity: str = Field(description="info | warning | critical")
    message: str
    photo_url: Optional[str] = None
    source: str = Field(description="system | telegram")
    created_by: Optional[int] = None
    created_by_name: Optional[str] = Field(None, description="Name of the Lead RTO who filed an on-site report")
    status: str = Field("open", description="open | acknowledged | disputed | deferred | resolved")
    details: Optional[Dict[str, Any]] = Field(None, description="Structured reason of a system flag: rule, thresholds, measured, not_completed, evidence, payment, action")
    resolved: bool
    status_changed_by: Optional[str] = Field(None, description="Who last changed the status ('system' = automatic)")
    status_changed_at: Optional[str] = None
    dispute_reason: Optional[str] = None
    corrected_value: Optional[float] = Field(None, description="The RTO's figure (%); the AI reading is unchanged")
    deferred_until: Optional[str] = None
    defer_reason: Optional[str] = None
    resolution_note: Optional[str] = None
    resolved_at: Optional[str] = None
    photo_count: int = 0
    created_at: str


class FlagEventOut(BaseModel):
    id: int
    flag_id: int
    site_id: str
    action: str = Field(description="acknowledge | dispute | defer | resolve | reopen | note")
    from_status: Optional[str] = None
    to_status: Optional[str] = None
    reason: Optional[str] = None
    corrected_value: Optional[float] = None
    deferred_until: Optional[str] = None
    actor_name: str
    actor_telegram_id: Optional[int] = None
    source: str = Field(description="telegram | dashboard")
    created_at: str


class IssueOut(BaseModel):
    id: int
    zone_id: str = Field(description="The site (Zone 1-4) the issue was raised for")
    week: int
    week_date: str = Field(description="That week's check date on the dashboard timeline")
    comment: str
    image_url: Optional[str] = Field(None, description="Short-lived signed link to the photo in our storage")
    created_at: str
    source: str = Field(description="telegram | seed")
    seeded: bool = Field(description="The demo issue added by backend/scripts/seed_site_issue.py")


class UploadOut(BaseModel):
    id: int
    site_id: str
    zone_id: Optional[str] = None
    flag_id: Optional[int] = None
    drawing_ref: Optional[str] = None
    note: Optional[str] = None
    url: Optional[str] = Field(None, description="Short-lived link to the photo; null for a note-only update")
    uploaded_by_name: str
    source: str
    created_at: str


class FlagHistoryOut(BaseModel):
    events: List[FlagEventOut] = Field(description="Status changes and notes, oldest first")
    uploads: List[UploadOut] = Field(description="Photos on this flag, oldest first")


class FlagActionIn(BaseModel):
    author: str = Field(min_length=1, max_length=80, description="Name shown to the Lead RTOs")
    reason: Optional[str] = Field(None, max_length=500, description="Reason / note / what was done")
    corrected_value: Optional[float] = Field(None, ge=0, le=100, description="dispute only")
    deferred_until: Optional[str] = Field(None, description="defer only, YYYY-MM-DD")


class FlagActionOut(BaseModel):
    flag: FlagOut
    event: FlagEventOut
    notified: int = Field(description="Lead RTOs messaged on Telegram")


class ZoneOut(BaseModel):
    id: str
    name: str
    camera_id: Optional[str] = None


class RtoReasonOut(BaseModel):
    flag_id: int
    week: Optional[int] = None
    type: str
    severity: str
    status: str
    source: str
    rule: Optional[str] = Field(None, description="spike | completion | slowdown | stall | amount | regression | low_conf | obstruction | site_report")
    why: str = Field(description="The flag's full-sentence reason")
    not_completed: List[Dict[str, Any]] = Field(description="Outstanding site work (kind 'work') and checks not yet done (kind 'verification')")
    evidence: List[Dict[str, Any]] = Field(description="Stored video analysis text and frame for the weeks involved")
    measured: Optional[Dict[str, Any]] = None
    thresholds: Optional[Dict[str, Any]] = None
    payment: Optional[Dict[str, Any]] = None
    action: Optional[str] = None


class RtoCallOut(BaseModel):
    site_id: str
    site_name: str
    call_rto: bool = Field(description="True if any open flag is a warning or critical")
    as_of_week: Optional[int] = None
    as_of_date: Optional[str] = None
    progress_percent: Optional[float] = None
    reasons: List[RtoReasonOut]


class LatestWeek(BaseModel):
    week: int
    date: str
    progress_percent: float
    delta_percent: float
    confidence: ConfidenceOut


class SiteOut(BaseModel):
    id: str
    name: str
    description: Optional[str] = None
    use_case: str
    payment_unit: str
    rate_per_unit: float
    currency: str
    area_m2: Optional[float] = None
    area_is_placeholder: bool
    excavation_depth_m: Optional[float] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    weeks_measured: int
    latest: Optional[LatestWeek] = None
    open_flags: Dict[str, int] = Field(description="Open flag count per severity")
    total_amount: Optional[float] = Field(None, description="Sum of all measurable weekly amounts")


class PaymentRowOut(BaseModel):
    week: int
    date: str
    progress_percent: float
    delta_percent: float
    quantity: Optional[float] = Field(description="Payable m²/m³ this week; null = not measured")
    unit: str
    rate: float
    amount: Optional[float]
    currency: str
    formula: str = Field(description="e.g. '630.00 m² × S$100.00 = S$63,000.00'")
    status: str = Field(description="draft | issued | acknowledged | disputed")
    issued_at: Optional[str] = None
    acknowledged_by: Optional[int] = None
    acknowledged_by_name: Optional[str] = None
    acknowledged_at: Optional[str] = None
    confidence: ConfidenceOut
    anomaly: bool = Field(description="True if an open velocity or payment_mismatch flag is on this week")
    flags: List[FlagOut]


class PaymentTotals(BaseModel):
    weeks: int
    unmeasured_weeks: int
    quantity: Optional[float]
    amount: Optional[float]
    by_status: Dict[str, float] = Field(description="Amount per payment status")
    unit: str
    currency: str


class PaymentsResponse(BaseModel):
    site_id: str
    unit: str
    rate_per_unit: float
    currency: str
    area_m2: Optional[float]
    area_is_placeholder: bool
    rows: List[PaymentRowOut]
    totals: PaymentTotals


class CameraEvidence(BaseModel):
    camera_id: str
    camera_label: str
    included: bool
    clearance_percent: Optional[float] = None
    evidence: Optional[str] = None
    change_since_previous_week: Optional[str] = None
    frame_url: Optional[str] = None


class WeekSummaryResponse(BaseModel):
    site_id: str
    site_name: str
    week: int
    date: str
    period_start: str = Field(description="Day after the previous milestone (or the milestone itself for week 1)")
    period_end: str
    progress_percent: float
    delta_percent: float
    verdict: str
    summary: str
    arbiter_reasoning: str
    confidence: ConfidenceOut
    payment: PaymentRowOut
    flags: List[FlagOut]
    cameras: List[CameraEvidence]


class AuditEntryOut(BaseModel):
    id: int
    site_id: Optional[str] = None
    telegram_user_id: Optional[int] = None
    chat_id: Optional[int] = None
    direction: str
    command: Optional[str] = None
    text: Optional[str] = None
    payload: Dict[str, Any]
    created_at: str


# ---- monthly claim (Emma's monthly payment) and the Lead RTO's review of it -----------------------

class ClaimTaskOut(BaseModel):
    id: str
    label: str
    contract_price_sgd: int
    start_pct: float
    end_pct: float
    progress_pts: float
    earned_sgd: int
    dipped: bool


class ClaimReviewOut(BaseModel):
    id: int
    month: str
    decision: str = Field(description="recommended | questioned")
    reason: Optional[str] = None
    basis: str = Field("site", description="site: the Lead RTO's corrected figure | camera: the camera's reading")
    amount_sgd: float = Field(description="The claim total, on that basis, when the review was made")
    actor_name: str
    source: str = Field(description="telegram | dashboard")
    created_at: str


class ClaimOut(BaseModel):
    site_id: str
    month: str
    months: List[str]
    period_start: str
    period_end: str
    start_week: int
    end_week: int
    in_progress: bool
    total_sgd: int
    is_simulated: bool
    ai_total_sgd: Optional[int] = Field(None, description="The total on the AI's readings, when a Lead RTO "
                                                           "site check disputed a scan in this claim")
    basis: str = Field("site", description="The figures the latest decision used: site | camera")
    tasks: List[ClaimTaskOut]
    review: Optional[ClaimReviewOut] = Field(None, description="The current decision (latest review)")
    changed_since_review: bool = Field(description="New scans changed the total since the latest review")
    reviews: List[ClaimReviewOut] = Field(description="Newest first")


class ClaimReviewIn(BaseModel):
    author: str = Field(min_length=1, max_length=80, description="Name shown to the Lead RTOs")
    decision: str = Field(pattern="^(recommended|questioned)$")
    reason: Optional[str] = Field(None, max_length=500, description="Required when questioned")
    basis: Optional[str] = Field(None, pattern="^(site|camera)$",
                                 description="Which figures the decision uses; default: the latest decision's, else site")


class ClaimReviewResult(BaseModel):
    claim: ClaimOut
    notified: int = Field(description="Lead RTOs messaged on Telegram")
