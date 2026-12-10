from typing import Dict, List, Literal, Optional
from pydantic import BaseModel, Field, model_validator

SITE_WORK_DEMOLITION = "site_demolition"
SITE_WORK_GROUND_WORKS = "ground_works"
SITE_WORK_UNCLEAR = "unclear"
SiteWorkType = Literal["site_demolition", "ground_works", "unclear"]

# Why a camera did not contribute to a milestone
EXCLUDED_NO_FOOTAGE = "NO_FOOTAGE"
EXCLUDED_OCCLUDED = "OCCLUDED"
EXCLUDED_NOT_IN_VIEW = "SITE_NOT_IN_VIEW"

# Arbitration verdicts. No verdict names a winning camera: all cameras carry equal weight.
VERDICT_SINGLE_SOURCE = "SINGLE_SOURCE"
VERDICT_AGREEMENT = "CONCURRENT_AGREEMENT"
VERDICT_DISPUTE = "DISPUTE"


# --- Direct google-genai structured outputs. No defaults: a field the model omits is a validation error. ---

class FrameTimestamp(BaseModel):
    """TimestampReader output: the date-time overlay burned into one frame."""
    visible: bool = Field(description="True only if a date-time overlay is visible in the frame")
    raw_text: str = Field(description="The overlay text exactly as shown, including separators. Empty if not visible.")
    strptime_format: str = Field(description="Python strptime format that parses raw_text, e.g. '%m/%d/%Y %H:%M:%S'. Empty if not visible.")


class SiteTypeClassification(BaseModel):
    """Site domain classification: whether the footage shows site demolition or ground works."""
    work_type: SiteWorkType = Field(description="'site_demolition' if the main work is tearing down existing buildings or structures; 'ground_works' if it is land/vegetation clearing, surface scraping, earthworks, excavation, piling or foundation/slab work; 'unclear' only if the work area is not visible in any sample frame.")
    confidence: Literal["high", "medium", "low"] = Field(description="Confidence based on visual clarity across the sample frames")
    primary_subject: str = Field(description="Short phrase naming the main physical subject changing across the frames")
    evidence: str = Field(description="Two to three sentences citing visual changes across the site")


class SceneObservation(BaseModel):
    """Lightweight vision output grounded in deterministic 3D/Blender/DEM numbers.
    Never invents progress percentages; checks camera health and describes visible site changes."""
    site_in_view: bool = Field(description="True if the construction or demolition area itself is visible in this frame.")
    canopy_occlusion_observed: bool = Field(description="True only if foreground objects (foliage, fences, vehicles) hide roughly a quarter or more of the active work area.")
    boxed_trees_visible: int = Field(ge=0, description="Count of trees with a protective containment or root box visible in THIS frame (0 for demolition sites or if none).")
    evidence: str = Field(description="One to two sentences describing the current physical state visible in this camera frame, consistent with the supplied 3D measurements.")
    change_since_previous_week: str = Field(description="One to two sentences on what physically changed on site between the PREVIOUS WEEK frame and the CURRENT frame.")
    change_since_previous_month: str = Field(description="One to two sentences on what physically changed on site between the PREVIOUS MONTH frame and the CURRENT frame.")


class GeometryMetrics(BaseModel):
    """Deterministic 3D/Blender STL or Optical DEM measurement attached to a milestone."""
    source: str = Field(description="blender_stl_cad | dual_cam_optical_dem | moge2_optical_dem_strata")
    primary_label: str = Field(description="Human label for primary % metric, e.g. 'Demolished (3D STL)' or 'Excavated (3D DEM)'")
    secondary_label: str = Field(description="Human label for secondary metric, e.g. 'Rubble clearance' or 'Active pit area'")
    progress_percent: float = Field(ge=0, le=100)
    secondary_percent: float = Field(default=0.0, ge=0, le=100)
    # Demolition STL metrics (Zones 2 & 3)
    standing_m3: Optional[float] = None
    removed_m3: Optional[float] = None
    rubble_m3: Optional[float] = None
    silhouette_iou: Optional[float] = None
    # Groundworks / Optical DEM metrics (Zones 1 & 4)
    weekly_cut_m3: Optional[float] = None
    weekly_fill_m3: Optional[float] = None
    cum_net_excavated_m3: Optional[float] = None
    active_pit_area_m2: Optional[float] = None
    site_area_m2: Optional[float] = None
    max_depth_below_datum_m: Optional[float] = None
    ci_pct: Optional[float] = None
    # Huntington strata extras (Zone 4)
    slab_pct: Optional[float] = None
    worked_footprint_pct: Optional[float] = None
    wall_toe_north_z_m: Optional[float] = None
    wall_toe_west_south_z_m: Optional[float] = None
    disclosure: Optional[str] = None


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
    clearance_percent: float = Field(description="Authoritative weekly progress % (from 3D geometry or equal-weight camera mean)")
    clearance_min_pct: float
    clearance_max_pct: float
    spread_pct: float = Field(description="max - min among included cameras")
    reasoning: str = Field(description="Deterministic summary of 3D geometry provenance and camera status")


# --- Stored records: one per milestone week. Raw measurements only; milestones and KPIs are
# derived from these at read time and never stored. One record maps to one row if this moves to a
# database (nested objects fit JSONB columns). ---

class WeekRecord(BaseModel):
    week: int
    date: str = Field(description="Milestone calendar date (YYYY-MM-DD)")
    readings: List[CameraReading]
    arbitration: Arbitration
    geometry: Optional[GeometryMetrics] = None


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
    site_classification: Optional[SiteTypeClassification] = None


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
    notes: str = Field(description="Deterministic provenance summary or legacy arbiter reasoning")
    cameras: List[MilestoneCamera]
    geometry: Optional[GeometryMetrics] = None
    # Lead RTO site check (backend/services/site_check_service.py). When a dispute stands for this week,
    # clearance_percent is the RTO's site assessment and ai_clearance_percent keeps the AI's reading.
    ai_clearance_percent: Optional[float] = Field(None, description="The AI's reading, set only when a Lead RTO site assessment replaces it")
    site_check: Optional[Dict] = Field(None, description="Latest Lead RTO site check of this week (verified / disputed)")


class TimelineResponse(BaseModel):
    total_weeks: int
    start_date: str
    end_date: str
    milestones: List[MilestoneItem]
    site_work_type: Optional[SiteWorkType] = None
    site_classification: Optional[SiteTypeClassification] = None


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
    site_work_type: Optional[SiteWorkType] = None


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
    reasoning: str = Field(description="Provenance summary stored with the milestone")
    frames: List[InsightFrame]
    geometry: Optional[GeometryMetrics] = None


class InsightsResponse(BaseModel):
    start: str
    end: str
    label: str
    stats: InsightStats
    series: List[InsightSeriesPoint]
    events: List[InsightEvent]
    milestones: List[InsightMilestone]
    site_work_type: Optional[SiteWorkType] = None
    zone: Optional[str] = None
    compare: str = "week"


class CameraBriefingCamera(BaseModel):
    """One camera's note for a camera-briefing side, including unavailable cameras."""
    camera_id: str
    camera_label: str
    available: bool = Field(description="False when the camera had no usable footage for this check")
    note: str = Field(description="The raw observation used to build the combined note")


class CameraBriefingSide(BaseModel):
    """The combined and per-camera notes for one side of the Week/Month comparison."""
    week: int
    date: str
    combined: Optional[str] = Field(None, description="One AI-merged note covering every available camera, or null if generation failed")
    cameras: List[CameraBriefingCamera] = Field(default_factory=list)


class CameraBriefingResponse(BaseModel):
    current: CameraBriefingSide
    prior: Optional[CameraBriefingSide] = None
    model: str
    cached: bool = Field(False, description="True when every returned combined note came from the cache")


class CameraCombinedNote(BaseModel):
    """Structured Gemini output for merging two camera observations into one note."""
    combined: str = Field(description="One or two sentences merging both camera observations into a single site note")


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
