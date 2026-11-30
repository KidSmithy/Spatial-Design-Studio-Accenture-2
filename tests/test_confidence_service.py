from typing import List, Optional

from backend.config import settings as s
from backend.models.schemas import Arbitration, CameraReading, ExcludedCamera, FrameMeasurement, WeekRecord
from backend.services.confidence_service import score_week

CAMS = {"cam1": "Camera 1", "cam2": "Camera 2"}


def measurement(pct=10.0, in_view=True, occluded=False, dropped=False) -> FrameMeasurement:
    return FrameMeasurement(
        site_in_view=in_view, share_of_remaining_cleared_percent=pct, surface_scraped_percent=0,
        boxed_trees_visible=0, canopy_occlusion_observed=occluded, change_since_previous_week="",
        change_since_previous_month="", progress_dropped=dropped,
        drop_explanation="vehicle covers cleared ground" if dropped else "", evidence="", clearance_percent=pct,
    )


def reading(cam: str, **kw) -> CameraReading:
    return CameraReading(camera_id=cam, camera_label=CAMS.get(cam, cam), timestamp="2025-01-01T12:00:00",
                         frame_url="/f.jpg", baseline_frame_url=None, baseline_anchor_percent=0.0,
                         measurement=measurement(**kw), original_measurement=None)


def week(readings: List[CameraReading], verdict: str, included: List[str],
         excluded: Optional[List[ExcludedCamera]] = None, spread=0.0, revised=False) -> WeekRecord:
    return WeekRecord(week=1, date="2025-01-01", readings=readings, arbitration=Arbitration(
        verdict=verdict, revised_after_discussion=revised, included_cameras=included,
        excluded_cameras=excluded or [], clearance_percent=10.0, clearance_min_pct=10.0,
        clearance_max_pct=10.0 + spread, spread_pct=spread, reasoning=""))


def test_two_cameras_agreeing_is_100():
    c = score_week(week([reading("cam1"), reading("cam2")], "CONCURRENT_AGREEMENT", ["cam1", "cam2"]), CAMS)
    assert c.score == 100 and c.reasons == []
    assert "confidence 100%" in c.headline


def test_obstructed_camera_lowers_score_and_says_why():
    rec = week([reading("cam1"), reading("cam2", occluded=True)], "SINGLE_SOURCE", ["cam1"],
               [ExcludedCamera(camera_id="cam2", code="OCCLUDED", detail="")])
    c = score_week(rec, CAMS)
    assert c.score == 100 - s.CONFIDENCE_PENALTY_OCCLUDED - s.CONFIDENCE_PENALTY_SINGLE_SOURCE
    assert c.headline.startswith("Camera 2: view obstructed")
    assert {r.code for r in c.reasons} == {"OCCLUDED", "SINGLE_SOURCE"}


def test_missing_reading_counts_as_no_footage():
    c = score_week(week([reading("cam1")], "SINGLE_SOURCE", ["cam1"]), CAMS)
    assert any(r.code == "NO_FOOTAGE" and r.camera_id == "cam2" for r in c.reasons)


def test_site_not_in_view():
    rec = week([reading("cam1"), reading("cam2", in_view=False)], "SINGLE_SOURCE", ["cam1"],
               [ExcludedCamera(camera_id="cam2", code="SITE_NOT_IN_VIEW", detail="")])
    assert any(r.code == "SITE_NOT_IN_VIEW" for r in score_week(rec, CAMS).reasons)


def test_one_penalty_per_camera():
    rec = week([reading("cam1"), reading("cam2", in_view=False, occluded=True, dropped=True)], "SINGLE_SOURCE",
               ["cam1"], [ExcludedCamera(camera_id="cam2", code="SITE_NOT_IN_VIEW", detail="")])
    assert sum(1 for r in score_week(rec, CAMS).reasons if r.camera_id == "cam2") == 1


def test_dispute_and_revision():
    rec = week([reading("cam1"), reading("cam2")], "DISPUTE", ["cam1", "cam2"], spread=20.0, revised=True)
    c = score_week(rec, CAMS)
    assert c.score == 100 - s.CONFIDENCE_PENALTY_DISPUTE - s.CONFIDENCE_PENALTY_REVISED
    assert "20.0 pts" in next(r.message for r in c.reasons if r.code == "DISPUTE")


def test_progress_drop_names_the_reason():
    rec = week([reading("cam1", dropped=True), reading("cam2")], "CONCURRENT_AGREEMENT", ["cam1", "cam2"])
    r = score_week(rec, CAMS).reasons
    assert r[0].code == "PROGRESS_DROP" and "vehicle covers" in r[0].message


def test_single_camera_site():
    c = score_week(week([reading("solo")], "SINGLE_SOURCE", ["solo"]), {"solo": "Solo cam"})
    assert c.score == 100 - s.CONFIDENCE_PENALTY_SINGLE_SOURCE


def test_score_never_below_zero():
    cams = {f"c{i}": f"C{i}" for i in range(10)}
    assert score_week(week([reading("c0")], "SINGLE_SOURCE", ["c0"]), cams).score == 0
