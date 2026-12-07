"""
Derives the timeline and KPI responses from the stored manifest and weekly measurements.
This module reads only stored data: it never opens a video or calls a model. Missing, partial or
inconsistent data raises.
"""
import datetime
from typing import Dict, List, Optional, Tuple

from backend.config import settings
from backend.models.schemas import (
    EXCLUDED_NO_FOOTAGE, VERDICT_AGREEMENT,
    CameraCoverage, KpiResponse, MilestoneCamera, MilestoneItem, TimelineManifest, TimelineResponse, WeekRecord,
)
from backend.services.week_store import SupabaseWeekStore, TimelineCacheError, make_week_store

NOT_BUILT = "timeline not built, run `python -m backend.build_timeline`"


class TimelineNotBuilt(RuntimeError):
    """The store does not yet hold every week."""


class TimelineService:
    def __init__(self, store):
        self.store = store

    # ---- storage pass-through ---------------------------------------------------------------

    def load_checked(self) -> Tuple[Optional[TimelineManifest], List[WeekRecord]]:
        """Manifest (None if absent) and stored weeks, checked for consistency with each other and the config."""
        manifest = self.store.load_manifest()
        weeks = self.store.list_weeks()
        if manifest is None:
            if weeks:
                raise TimelineCacheError(f"{self.store.location} has week records but no manifest. Delete it and rebuild.")
            return None, weeks
        if [c.id for c in manifest.cameras] != [c.id for c in settings.CAMERAS]:
            raise TimelineCacheError(
                f"The stored timeline was built for cameras {[c.id for c in manifest.cameras]} but the configured "
                f"cameras are {[c.id for c in settings.CAMERAS]}. Delete {self.store.location} and rebuild."
            )
        start = datetime.date.fromisoformat(manifest.start_date)
        for rec in weeks:
            expected = (start + datetime.timedelta(days=manifest.interval_days * (rec.week - 1))).isoformat()
            if not 1 <= rec.week <= manifest.total_weeks or rec.date != expected:
                raise TimelineCacheError(
                    f"Stored week {rec.week} is dated {rec.date} but the manifest says {expected}. "
                    f"Delete {self.store.location} and rebuild."
                )
        return manifest, weeks

    def save_manifest(self, manifest: TimelineManifest) -> None:
        self.store.save_manifest(manifest)

    def save_week(self, record: WeekRecord) -> None:
        self.store.save_week(record)

    def _load_complete(self) -> Tuple[TimelineManifest, List[WeekRecord]]:
        manifest, weeks = self.load_checked()
        if manifest is None:
            raise TimelineNotBuilt(f"{NOT_BUILT} (no manifest in {self.store.location})")
        if len(weeks) != manifest.total_weeks:
            raise TimelineNotBuilt(
                f"{NOT_BUILT} ({len(weeks)} of {manifest.total_weeks} weeks built in {self.store.location})"
            )
        return manifest, weeks

    # ---- derived responses ------------------------------------------------------------------

    @staticmethod
    def _milestones(manifest: TimelineManifest, weeks: List[WeekRecord]) -> List[MilestoneItem]:
        items: List[MilestoneItem] = []
        trees_so_far = 0
        for rec in sorted(weeks, key=lambda w: w.week):
            arb = rec.arbitration
            readings = {r.camera_id: r for r in rec.readings}
            excluded = {e.camera_id: e for e in arb.excluded_cameras}

            cameras: List[MilestoneCamera] = []
            for cam in manifest.cameras:
                reading = readings.get(cam.id)
                exc = excluded.get(cam.id)
                if reading is None:
                    cameras.append(MilestoneCamera(
                        camera_id=cam.id, camera_label=cam.label, status="NO_FOOTAGE", included=False,
                        exclusion_code=exc.code if exc else EXCLUDED_NO_FOOTAGE,
                        exclusion_detail=exc.detail if exc else None,
                    ))
                    continue
                m = reading.measurement
                included = cam.id in arb.included_cameras
                if included:
                    trees_so_far = max(trees_so_far, m.boxed_trees_visible)
                cameras.append(MilestoneCamera(
                    camera_id=cam.id, camera_label=cam.label, status="ACTIVE", included=included,
                    exclusion_code=exc.code if exc else None,
                    exclusion_detail=exc.detail if exc else None,
                    timestamp=reading.timestamp, frame_url=reading.frame_url,
                    clearance_pct=m.clearance_percent, surface_scraped_pct=m.surface_scraped_percent,
                    boxed_trees_visible=m.boxed_trees_visible, occlusion_observed=m.canopy_occlusion_observed,
                    evidence=m.evidence,
                    baseline_frame_url=reading.baseline_frame_url,
                    baseline_anchor_percent=reading.baseline_anchor_percent,
                    change_since_previous_week=m.change_since_previous_week,
                    change_since_previous_month=m.change_since_previous_month,
                    progress_dropped=m.progress_dropped, drop_explanation=m.drop_explanation or None,
                    original_clearance_pct=reading.original_measurement.clearance_percent if reading.original_measurement else None,
                ))

            used = [readings[cid].measurement for cid in arb.included_cameras]
            items.append(MilestoneItem(
                week=rec.week,
                date=rec.date,
                clearance_percent=arb.clearance_percent,
                clearance_min_pct=arb.clearance_min_pct,
                clearance_max_pct=arb.clearance_max_pct,
                spread_pct=arb.spread_pct,
                surface_scraped_pct=round(sum(m.surface_scraped_percent for m in used) / len(used), 1),
                trees_boxed=trees_so_far,
                verdict=arb.verdict,
                revised_after_discussion=arb.revised_after_discussion,
                notes=arb.reasoning,
                cameras=cameras,
                geometry=rec.geometry,
            ))
        return items

    def get_timeline(self) -> TimelineResponse:
        manifest, weeks = self._load_complete()
        milestones = self._milestones(manifest, weeks)
        return TimelineResponse(
            total_weeks=manifest.total_weeks,
            start_date=manifest.start_date,
            end_date=manifest.end_date,
            milestones=milestones,
            site_work_type=manifest.site_classification.work_type if manifest.site_classification else None,
            site_classification=manifest.site_classification,
        )

    def get_kpis(self) -> KpiResponse:
        manifest, weeks = self._load_complete()
        milestones = self._milestones(manifest, weeks)
        latest = milestones[-1]

        multi = [m for m in milestones if sum(1 for c in m.cameras if c.included) >= 2]
        agreement: Optional[float] = None
        if multi:
            agreement = round(100.0 * sum(1 for m in multi if m.verdict == VERDICT_AGREEMENT) / len(multi), 1)

        coverage: List[CameraCoverage] = []
        for cam in manifest.cameras:
            without = [m.date for m in milestones if next(c for c in m.cameras if c.camera_id == cam.id).status != "ACTIVE"]
            coverage.append(CameraCoverage(
                camera_id=cam.id, camera_label=cam.label,
                first_timestamp=cam.first_timestamp, last_timestamp=cam.last_timestamp,
                milestones_with_footage=len(milestones) - len(without),
                milestones_without_footage=without,
            ))

        start = datetime.date.fromisoformat(manifest.start_date)
        end = datetime.date.fromisoformat(manifest.end_date)
        return KpiResponse(
            overall_clearance_percent=latest.clearance_percent,
            surface_scraping_pct=latest.surface_scraped_pct,
            total_trees_boxed=latest.trees_boxed,
            perspective_agreement_percent=agreement,
            weeks_measured=len(milestones),
            latest_milestone_date=latest.date,
            timeline_start=manifest.start_date,
            timeline_end=manifest.end_date,
            total_project_days=(end - start).days + 1,
            cameras=coverage,
            site_work_type=manifest.site_classification.work_type if manifest.site_classification else None,
        )


timeline_service = TimelineService(make_week_store("civil"))
