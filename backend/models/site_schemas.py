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
    type: str = Field(description="velocity | payment_mismatch | obstruction | site_report | dispute")
    severity: str = Field(description="info | warning | critical")
    message: str
    photo_url: Optional[str] = None
    source: str = Field(description="system | telegram")
    created_by: Optional[int] = None
    created_by_name: Optional[str] = Field(None, description="Telegram name of whoever filed an on-site report")
    status: Optional[str] = Field(None, description="open | acknowledged | disputed | deferred | resolved, where the table has the column")
    details: Optional[Dict[str, Any]] = Field(None, description="Structured reason of a system flag: rule, thresholds, measured, not_completed, evidence, payment, action")
    resolved: bool
    resolved_by_name: Optional[str] = Field(None, description="Who resolved it; null if closed automatically")
    resolved_at: Optional[str] = None
    resolution_note: Optional[str] = None
    created_at: str


class FlagUpdateOut(BaseModel):
    id: int
    flag_id: int
    site_id: str
    action: str = Field(description="comment | resolved | reopened")
    note: Optional[str] = None
    author_name: str
    telegram_user_id: Optional[int] = None
    source: str = Field(description="telegram | dashboard")
    created_at: str


class FlagActionIn(BaseModel):
    author: str = Field(min_length=1, max_length=80, description="Name shown to the other RTOs")
    note: Optional[str] = Field(None, max_length=500)


class FlagActionOut(BaseModel):
    flag: FlagOut
    update: FlagUpdateOut
    notified: int = Field(description="RTOs messaged on Telegram")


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
