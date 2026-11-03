from typing import Dict, List, Optional
from pydantic import BaseModel, Field, model_validator

# Why a camera did not contribute to a milestone
EXCLUDED_NO_FOOTAGE = "NO_FOOTAGE"
EXCLUDED_OCCLUDED = "OCCLUDED"
EXCLUDED_NOT_IN_VIEW = "SITE_NOT_IN_VIEW"

# Arbitration verdicts. No verdict names a winning camera: all cameras carry equal weight.
VERDICT_SINGLE_SOURCE = "SINGLE_SOURCE"
VERDICT_AGREEMENT = "CONCURRENT_AGREEMENT"
VERDICT_DISPUTE = "DISPUTE"


# --- Google ADK structured outputs. No defaults: a field the model omits is a validation error. ---

class FrameTimestamp(BaseModel):
    """ADK TimestampReader output: the date-time overlay burned into one frame."""
    visible: bool = Field(description="True only if a date-time overlay is visible in the frame")
    raw_text: str = Field(description="The overlay text exactly as shown, including separators. Empty if not visible.")
    strptime_format: str = Field(description="Python strptime format that parses raw_text, e.g. '%m/%d/%Y %H:%M:%S'. Empty if not visible.")


class MachineryAnalysis(BaseModel):
    """ADK VisionAnalyst output for a 5.5-second video clip."""
    active_machinery: List[str] = Field(description="Machinery visibly operating in the video clip. Empty list if none.")
    idle_equipment: List[str] = Field(description="Machinery visibly stationary in the video clip. Empty list if none.")
    motion_state: str = Field(description="Short description of the motion/activity visible in the video clip")
    worker_count: int = Field(ge=0, description="Number of people visible on the ground. 0 if none are visible.")
    worker_operations: List[str] = Field(default_factory=list, description="Specific operations or activities workers are actively performing during the clip (e.g. tree boxing, surveying, hand clearing, guiding machinery, walking). Empty list if none.")
    tree_boxing_status: str = Field(description="State of any tree protection or root containment visible in the clip. 'None visible' if there is none.")
    ground_scraping_percent: float = Field(ge=0, le=100, description="Percent of the ground surface in view that is visibly stripped of its original surface in this clip")
    gemini_summary: str = Field(description="Two to three sentence forensic summary of what is visible in the clip")
    soil_hauling_detected: bool = Field(description="True only if soil is visibly being hauled or loaded onto trucks")
    hauling_movements: List[str] = Field(default_factory=list, description="Specific hauling or transport movements observed (e.g. dump truck departing site, loader filling dump truck, vehicle transit). Empty list if none.")
    safety_silt_fence_intact: bool = Field(description="True only if a perimeter silt fence is visible and intact")


class ProgressRead(BaseModel):
    """ADK FrameMeasurer output: what the model reads off the current frame by comparing it with the
    camera's earlier frames. The progress percentage is computed from it in code (see FrameMeasurement)."""
    site_in_view: bool = Field(description="True if the construction area itself is visible in this frame. False if the frame shows only its surroundings (for example roads, buildings, landscaping), so there is nothing to measure.")
    share_of_remaining_cleared_percent: float = Field(ge=0, le=100, description="Of the ground that was NOT yet cleared in the BASELINE image (still original surface, vegetation or structures), the percent that is cleared in the CURRENT frame. Cumulative since the baseline, not since last week. 0 for the baseline frame itself and 0 when site_in_view is false.")
    surface_scraped_percent: float = Field(ge=0, le=100, description="Percent of the ground surface in view that is visibly stripped (surface layer removed). 0 when site_in_view is false.")
    boxed_trees_visible: int = Field(ge=0, description="Count of trees with a protective containment or root box visible in THIS frame")
    canopy_occlusion_observed: bool = Field(description="True only if foreground objects (foliage, fences, vehicles) hide roughly a quarter or more of the ground area being measured, so the numbers are unreliable. Small objects at the frame edge that leave most of the ground visible do not count.")
    change_since_previous_week: str = Field(description="One or two sentences on what changed on the ground between the PREVIOUS WEEK image and the CURRENT frame. If there is no such image, say so.")
    change_since_previous_month: str = Field(description="One or two sentences on what changed on the ground between the PREVIOUS MONTH image and the CURRENT frame. If there is no such image, say so.")
    progress_dropped: bool = Field(description="True only if visibly LESS ground is cleared in the CURRENT frame than in the PREVIOUS WEEK image.")
    drop_explanation: str = Field(description="When progress_dropped is true, the visible reason (for example the view shifted, vegetation regrew, a stockpile or vehicle now covers cleared ground, partial occlusion). Empty string otherwise.")
    evidence: str = Field(description="One or two sentences naming the visual evidence behind these numbers")

    @model_validator(mode="after")
    def _drop_needs_reason(self):
        if self.progress_dropped and not self.drop_explanation.strip():
            raise ValueError("progress_dropped is true but drop_explanation is empty")
        return self


class FrameMeasurement(ProgressRead):
    """Stored/served measurement of one frame: the model's reading plus the progress computed in code."""
    clearance_percent: float = Field(ge=0, le=100, description="Progress since the camera's baseline frame: anchor + (100 - anchor) * share_of_remaining_cleared_percent / 100. The baseline frame itself equals its anchor. 0 when site_in_view is false.")


class ArbiterReport(BaseModel):
    """ADK DisputeArbiter output."""
    reasoning: str = Field(description="Two to three sentences explaining the verdict from the supplied measurements")


# --- Arbitration across cameras ---

class ExcludedCamera(BaseModel):
    camera_id: str
    code: str = Field(description="NO_FOOTAGE | OCCLUDED | SITE_NOT_IN_VIEW")
    detail: str


class CameraReading(BaseModel):
    camera_id: str
    camera_label: str
    timestamp: str = Field(description="ISO date-time burned into the frame that was measured")
    frame_url: str
    baseline_frame_url: Optional[str] = Field(description="The camera's baseline frame. Null if the camera has no usable baseline yet.")
    baseline_anchor_percent: float = Field(description="Progress the baseline frame itself counts as: 0 for the first camera, the other cameras' progress on the day a later camera starts")
    measurement: FrameMeasurement
    original_measurement: Optional[FrameMeasurement] = Field(description="The measurement before the cross-camera discussion round. Null if this reading was not revised.")


class Arbitration(BaseModel):
    verdict: str = Field(description="SINGLE_SOURCE | CONCURRENT_AGREEMENT | DISPUTE")
    revised_after_discussion: bool = Field(description="True if the cameras disagreed and were asked to re-check once against each other's reading")
    included_cameras: List[str]
    excluded_cameras: List[ExcludedCamera]
    clearance_percent: float = Field(description="Equal-weight mean of the included cameras")
    clearance_min_pct: float
    clearance_max_pct: float
    spread_pct: float = Field(description="max - min among included cameras")
    reasoning: str = Field(description="Written by the ADK DisputeArbiter agent")


# --- Stored records: one per milestone week. Raw measurements only; milestones and KPIs are
# derived from these at read time and never stored. One record maps to one row if this moves to a
# database (nested objects fit JSONB columns). ---

class WeekRecord(BaseModel):
    week: int
    date: str = Field(description="Milestone calendar date (YYYY-MM-DD)")
    readings: List[CameraReading]
    arbitration: Arbitration


class ManifestCamera(BaseModel):
    id: str
    label: str
    first_timestamp: str
    last_timestamp: str


class TimelineManifest(BaseModel):
    """Describes the timeline being built. Derived from the footage when the build starts."""
    start_date: str
    end_date: str
    interval_days: int
    total_weeks: int
    cameras: List[ManifestCamera]


# --- API responses ---

class MilestoneCamera(BaseModel):
    camera_id: str
    camera_label: str
    status: str = Field(description="ACTIVE | NO_FOOTAGE")
    included: bool = Field(description="True if this camera's reading counted toward the milestone")
    is_baseline: bool = Field(False, description="True for baseline reference image cameras")
    exclusion_code: Optional[str] = None
    exclusion_detail: Optional[str] = None
    timestamp: Optional[str] = None
    frame_url: Optional[str] = None
    clearance_pct: Optional[float] = None
    surface_scraped_pct: Optional[float] = None
    boxed_trees_visible: Optional[int] = None
    occlusion_observed: Optional[bool] = None
    evidence: Optional[str] = None
    baseline_frame_url: Optional[str] = None
    baseline_anchor_percent: Optional[float] = None
    change_since_previous_week: Optional[str] = None
    change_since_previous_month: Optional[str] = None
    progress_dropped: Optional[bool] = None
    drop_explanation: Optional[str] = None
    original_clearance_pct: Optional[float] = Field(None, description="Progress before the discussion round, if this reading was revised")


class MilestoneItem(BaseModel):
    week: int
    date: str
    clearance_percent: float = Field(description="Progress since each camera's baseline; equal-weight mean of the included cameras")
    clearance_min_pct: float
    clearance_max_pct: float
    spread_pct: float
    surface_scraped_pct: float = Field(description="Equal-weight mean of the included cameras")
    trees_boxed: int = Field(description="Highest boxed-tree count seen in any included frame up to this week")
    verdict: str
    revised_after_discussion: bool = False
    notes: str = Field(description="ADK DisputeArbiter written reasoning")
    cameras: List[MilestoneCamera]


class TimelineResponse(BaseModel):
    total_weeks: int
    start_date: str
    end_date: str
    milestones: List[MilestoneItem]


class CameraCoverage(BaseModel):
    camera_id: str
    camera_label: str
    first_timestamp: str
    last_timestamp: str
    milestones_with_footage: int
    milestones_without_footage: List[str] = Field(description="Milestone dates with no frame near the reference time")


class KpiResponse(BaseModel):
    """Every value is derived from the stored weekly measurements and the footage's own timestamps."""
    overall_clearance_percent: float = Field(description="Equal-weight mean at the latest milestone")
    surface_scraping_pct: float
    total_trees_boxed: int
    perspective_agreement_percent: Optional[float] = Field(
        description="Share of milestones with two or more included cameras whose verdict is CONCURRENT_AGREEMENT. Null if no milestone had two."
    )
    weeks_measured: int
    latest_milestone_date: str
    timeline_start: str
    timeline_end: str
    total_project_days: int
    cameras: List[CameraCoverage]


class InvestigateRequest(BaseModel):
    date: str = Field(..., description="Target investigation date (YYYY-MM-DD)")
    query: str = Field("Inspect excavator activity and tree root trenching", description="Forensic inspection query")
    zone: Optional[str] = Field("spidle", description="Zone ID: spidle | cambridge")


class InvestigateCamera(BaseModel):
    camera_id: str
    camera_label: str
    status: str = Field(description="ACTIVE | NO_FOOTAGE")
    included: bool
    is_baseline: bool = Field(False, description="True for baseline reference image cameras")
    exclusion_code: Optional[str] = None
    exclusion_detail: Optional[str] = None
    timestamp: Optional[str] = None
    frame_url: Optional[str] = None
    video_url: Optional[str] = None
    duration_seconds: Optional[float] = None
    resolution: Optional[str] = None
    measurement: Optional[FrameMeasurement] = None
    machinery_analysis: Optional[MachineryAnalysis] = None
    baseline_frame_url: Optional[str] = None


class InvestigateResponse(BaseModel):
    date: str
    verdict: str
    arbiter_reasoning: str
    clearance_percent: float
    clearance_min_pct: float
    clearance_max_pct: float
    spread_pct: float
    cameras: List[InvestigateCamera]


# --- Clips (no model call: just cut footage around a stored milestone) ---

class ClipResponse(BaseModel):
    date: str
    camera_id: str
    camera_label: str
    timestamp: str = Field(description="ISO date-time burned into the centre frame of the clip")
    frame_url: str
    video_url: str = Field(description="H.264 MP4 that browsers can play")
    duration_seconds: float
    resolution: str


# --- Period insights: derived from the stored weekly measurements ---

class InsightFrame(BaseModel):
    camera_id: str
    camera_label: str
    timestamp: str
    frame_url: str
    included: bool
    is_baseline: bool = Field(False, description="True for baseline reference image cameras")
    evidence: Optional[str] = None
    clearance_percent: Optional[float] = None
    baseline_frame_url: Optional[str] = None
    comparison: Optional[str] = Field(None, description="What changed versus the reference chosen by the Week/Month setting")
    progress_dropped: bool = False
    drop_explanation: Optional[str] = None


class InsightEvent(BaseModel):
    id: str
    type: str = Field(description="PROGRESS | REGRESSION | DISPUTE | OCCLUSION | TREES_BOXED | CAMERA_ONLINE | CAMERA_OFFLINE")
    severity: str = Field(description="info | notice | warning")
    week: int
    date: str
    title: str
    detail: str
    camera_id: Optional[str] = Field(None, description="Camera whose footage best shows the event, for the clip button")
    frames: List[InsightFrame]


class InsightSeriesPoint(BaseModel):
    week: int
    date: str
    clearance_percent: float
    surface_scraped_pct: float
    verdict: str
    in_period: bool = Field(description="False for the milestone just before the period, shown for context")


class InsightStats(BaseModel):
    milestones: int
    start_clearance_percent: float = Field(description="Clearance at the milestone before the period (or the first in it)")
    end_clearance_percent: float
    clearance_change: float
    end_surface_scraped_pct: float
    trees_boxed: int
    disputes: int
    occluded_readings: int
    single_source_milestones: int
    average_spread_pct: float


class InsightMilestone(BaseModel):
    week: int
    date: str
    clearance_percent: float
    change_from_previous: Optional[float] = None
    reference_label: str = Field("previous week", description="What the comparison is against, set by the Week/Month setting")
    change_vs_reference: Optional[float] = Field(None, description="Progress change versus that reference. Null if no milestone that far back exists.")
    revised_after_discussion: bool = False
    verdict: str
    reasoning: str = Field(description="Arbiter reasoning stored with the milestone")
    frames: List[InsightFrame]


class InsightsResponse(BaseModel):
    start: str
    end: str
    label: str
    stats: InsightStats
    series: List[InsightSeriesPoint]
    events: List[InsightEvent]
    milestones: List[InsightMilestone]


class CategorizedChange(BaseModel):
    category: str = Field(description="Short uppercase category e.g. EXCAVATION, CLEARING, OPERATIONS, MONITORING")
    text: str = Field(description="Direct, one-sentence description of the physical change or status")


class ExecutiveBriefing(BaseModel):
    """Secondary ADK executive summary pass output."""
    headline: str = Field(description="Punchy headline with progress and source count e.g. Site progress rose to 5.0% (+2.0 pts) on 2025-10-29 (Single camera source: Cam 1)")
    key_changes: List[CategorizedChange] = Field(description="Two to four categorized direct bullet points of physical on-site changes")
    action_items: List[str] = Field(default_factory=list, description="Zero to three high-priority action checks for the site team")
    disclaimers: List[str] = Field(default_factory=list, description="Short technical caveats or limitations of this period's data")


class InsightsNarrative(BaseModel):
    """ADK InsightsAnalyst output with optional executive briefing."""
    headline: str = Field(description="One sentence stating the main finding for the period")
    summary: str = Field(description="Three to five sentences explaining what happened, using only the supplied facts")
    key_findings: List[str] = Field(description="Two to five short bullet points, each tied to a date or number from the facts")
    recommendations: List[str] = Field(description="Zero to three practical next checks for the site team, grounded in the facts")
    caveats: List[str] = Field(description="Limits of the data that affect how far the findings can be trusted. May be empty.")
    executive: Optional[ExecutiveBriefing] = Field(default=None, description="Condensed executive briefing derived from the narrative")


# --- Chat ---

class ChatRequest(BaseModel):
    session_id: str = Field(..., min_length=8, max_length=80, description="Client-generated id that keeps the conversation together")
    message: str = Field(..., min_length=1, max_length=2000)


class ChatAttachment(BaseModel):
    kind: str = Field(description="frame | clip")
    date: str
    camera_id: str
    camera_label: str
    timestamp: str
    frame_url: str
    video_url: Optional[str] = None
    caption: str


class ChatResponse(BaseModel):
    reply: str
    attachments: List[ChatAttachment]


# --- Baselines and rebuild (managed from the Baseline page) ---

class BaselineInfo(BaseModel):
    camera_id: str
    camera_label: str
    source: str = Field(description="UPLOADED | FOOTAGE | NONE. FOOTAGE means the first usable frame of the stored timeline.")
    image_url: Optional[str] = None
    anchor_percent: Optional[float] = Field(None, description="Progress the baseline counts as")
    taken_at: Optional[str] = Field(None, description="Burned-in time of a footage baseline, or the upload time")
    week: Optional[int] = Field(None, description="Week of the stored timeline whose frame is the baseline (FOOTAGE only)")
    original_name: Optional[str] = None
    width: Optional[int] = None
    height: Optional[int] = None
    rebuild_needed: bool = Field(False, description="True if the stored timeline was not measured against this baseline")


class BaselinesResponse(BaseModel):
    timeline_built: bool
    timeline_error: Optional[str] = Field(None, description="Set when the stored weeks cannot be read (for example an older format); a rebuild fixes it")
    cameras: List[BaselineInfo]


class RebuildWeek(BaseModel):
    week: int
    date: str
    clearance_percent: float
    verdict: str
    revised_after_discussion: bool
    drops: int = Field(description="Cameras that reported a drop in progress this week")


class RebuildStatus(BaseModel):
    state: str = Field(description="IDLE | RUNNING | SUCCEEDED | FAILED | CANCELLED")
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    total_weeks: int = 0
    weeks_done: int = 0
    recent: List[RebuildWeek] = Field(default_factory=list, description="The last few finished weeks, newest first")
    error: Optional[str] = None
    trial_weeks: Optional[int] = Field(None, description="Set when only the first N weeks were requested")
