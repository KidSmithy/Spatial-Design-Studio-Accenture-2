from backend.services.payment_service import SiteTerms
from backend.services.rto_reason_service import detect_with_reasons
from backend.services.summary_service import SummaryService
from tests.fakes import FakeStore

SITE = {"id": "spidle", "name": "Spidle Hall Demolition", "use_case": "clearance", "payment_unit": "m2",
        "rate_per_unit": 100, "currency": "SGD", "area_m2": 3000, "area_is_placeholder": True,
        "start_date": "2025-10-01", "end_date": "2025-11-13"}
TERMS = SiteTerms(site_id="spidle", unit="m2", rate=100.0, area_m2=3000.0)


def row(week, date, pct, ground, evidence="walls down", change="more rubble"):
    raw = {"arbitration": {"verdict": "SINGLE_SOURCE", "included_cameras": ["spidle_cam"]},
           "readings": [{"camera_id": "spidle_cam", "camera_label": "Spidle Camera", "timestamp": f"{date}T12:00:00",
                         "frame_url": f"/media/frames/spidle/spidle_{date}.jpg",
                         "measurement": {"clearance_percent": pct, "surface_scraped_percent": ground,
                                         "evidence": evidence, "change_since_previous_week": change}}]}
    return {"site_id": "spidle", "zone_id": None, "week": week, "date": date, "progress_percent": pct,
            "delta_percent": 0, "quantity": 0, "unit": "m2", "confidence_score": 85, "confidence_reasons": [],
            "verdict": "SINGLE_SOURCE", "summary": f"w{week}", "raw": raw}


# The stored Spidle weeks: progress and ground-cleared readings of the video analysis.
SPIDLE = [row(1, "2025-10-01", 0, 0), row(2, "2025-10-08", 0, 35), row(3, "2025-10-15", 25, 35),
          row(4, "2025-10-22", 68, 45, change="front-eastern wing collapsed"), row(5, "2025-10-29", 95, 35),
          row(6, "2025-11-05", 100, 88), row(7, "2025-11-12", 100, 88),
          row(8, "2025-11-13", 100, 85, evidence="clearing rubble piles")]


def by_rule(flags):
    return {f.details["rule"]: f for f in flags}


def test_spidle_gives_a_spike_and_a_completion_flag_and_nothing_else():
    flags = detect_with_reasons(SITE, SPIDLE, [], TERMS)
    assert [f.dedupe_key for f in flags] == ["velocity:spike:spidle:4", "rto:completion:spidle"]


def test_spike_states_the_numbers_the_evidence_and_what_is_not_checked():
    f = by_rule(detect_with_reasons(SITE, SPIDLE, [], TERMS))["spike"]
    assert "+43.0 pts" in f.message and "25.0% (week 3" in f.message and "S$129,000.00 payable (draft)" in f.message
    assert '"front-eastern wing collapsed"' in f.message
    d = f.details
    assert d["measured"]["gain_pts"] == 43.0 and d["thresholds"]["spike_pts"] == 30.0
    assert [e["week"] for e in d["evidence"]] == [3, 4] and d["evidence"][1]["frame_url"].endswith("2025-10-22.jpg")
    assert [i["kind"] for i in d["not_completed"]] == ["verification", "verification"]
    assert d["payment"] == {"week": 4, "amount": 129000.0, "quantity": 1290.0, "unit": "m2", "status": "draft"}


def test_completion_names_the_outstanding_ground_and_the_payment_it_holds():
    f = by_rule(detect_with_reasons(SITE, SPIDLE, [], TERMS))["completion"]
    assert f.type == "payment_mismatch" and f.severity == "warning" and f.week == 6
    assert "100.0% complete since week 6" in f.message and "85.0% against the 95% needed" in f.message
    assert "88.0%, 88.0%, 85.0%" in f.message and '"clearing rubble piles"' in f.message
    assert "before S$15,000.00 for week 6 (draft) is issued" in f.message
    work = [i for i in f.details["not_completed"] if i["kind"] == "work"]
    assert len(work) == 1 and work[0]["measured_percent"] == 85.0 and work[0]["required_percent"] == 95.0
    assert f.details["measured"]["as_of_week"] == 8 and f.details["measured"]["end_date_reached"] is True


def test_completion_is_critical_when_the_final_payment_is_already_issued():
    f = by_rule(detect_with_reasons(SITE, SPIDLE, [{"week": 6, "status": "issued", "amount": 15000.0}], TERMS))["completion"]
    assert f.severity == "critical" and "already issued" in f.message


def test_no_completion_flag_once_the_ground_is_cleared():
    rows = SPIDLE[:7] + [row(8, "2025-11-13", 100, 96)]
    assert "completion" not in by_rule(detect_with_reasons(SITE, rows, [], TERMS))


def test_no_completion_flag_while_work_is_still_in_progress_before_the_end_date():
    assert "completion" not in by_rule(detect_with_reasons(SITE, SPIDLE[:5], [], TERMS))


def test_unfinished_at_the_end_date_lists_the_remaining_structure():
    rows = SPIDLE[:5] + [row(6, "2025-11-13", 95, 60)]
    f = by_rule(detect_with_reasons(SITE, rows, [], TERMS))["completion"]
    assert f.week == 6 and "end date (2025-11-13) is reached" in f.message
    items = {i["item"]: i for i in f.details["not_completed"] if i["kind"] == "work"}
    assert items["Structure demolished"]["outstanding"] == "5.0% still to do (about 150 m²)."
    assert items["Ground surface cleared (in camera view)"]["measured_percent"] == 60.0


def test_refresh_stores_details_and_rto_call_reports_them():
    store = FakeStore(sites=[SITE], progress=SPIDLE, payments=[
        {"site_id": "spidle", "week": r["week"], "quantity": 0, "unit": "m2", "rate": 100, "amount": 0,
         "currency": "SGD", "status": "draft"} for r in SPIDLE])
    svc = SummaryService(store)
    assert svc.refresh_flags("spidle")["open"] == 2
    call = svc.rto_call("spidle")
    assert call["call_rto"] is True and call["as_of_week"] == 8
    assert [r["rule"] for r in call["reasons"]] == ["spike", "completion"]
    assert call["reasons"][1]["not_completed"][0]["item"] == "Ground surface cleared (in camera view)"


def test_a_status_set_by_a_person_survives_a_refresh_and_foreign_flags_are_left_alone():
    store = FakeStore(sites=[SITE], progress=SPIDLE, flags=[
        {"id": 8, "site_id": "spidle", "week": 4, "type": "velocity", "severity": "warning", "message": "old text",
         "source": "system", "dedupe_key": "velocity:spike:spidle:4", "resolved": False, "status": "deferred",
         "status_changed_by": "lead", "created_at": "2026-01-01"},
        {"id": 9, "site_id": "spidle", "week": 8, "type": "debris", "severity": "warning", "message": "bot flag",
         "source": "system", "dedupe_key": "demo:spidle:9", "resolved": False, "status": "open", "created_at": "2026-01-01"},
        {"id": 10, "site_id": "spidle", "week": 2, "type": "velocity", "severity": "warning", "message": "gone",
         "source": "system", "dedupe_key": "velocity:stall:spidle:2", "resolved": False, "status": "open", "created_at": "2026-01-01"}])
    SummaryService(store).refresh_flags("spidle")
    spike, foreign, stale = (store.get_flag(i) for i in (8, 9, 10))
    assert spike["status"] == "deferred" and spike["message"].startswith("Progress jumped +43.0 pts")
    assert foreign["resolved"] is False and foreign["status"] == "open"
    assert stale["resolved"] is True and stale["status"] == "resolved"


# Cambridge: three flat weeks, a first gain, a flat week, then a jump.
CAMBRIDGE_SITE = {**SITE, "id": "cambridge", "name": "Cambridge Hall Demolition", "end_date": "2026-03-31"}
CAMBRIDGE_TERMS = SiteTerms(site_id="cambridge", unit="m2", rate=100.0, area_m2=5000.0)
CAMBRIDGE = [dict(row(w, d, p, g, change=c), site_id="cambridge") for w, d, p, g, c in [
    (1, "2026-01-01", 0, 0, "baseline"), (2, "2026-01-08", 0, 0, "no change"), (3, "2026-01-15", 0, 0, "no change"),
    (4, "2026-01-22", 28.8, 10, "left wing down"), (5, "2026-01-29", 28.8, 10, "no new demolition seen"),
    (6, "2026-02-05", 84.3, 30, "central and western sections leveled")]]


def test_cambridge_gives_a_slowdown_and_a_spike():
    flags = detect_with_reasons(CAMBRIDGE_SITE, CAMBRIDGE, [], CAMBRIDGE_TERMS)
    assert [f.dedupe_key for f in flags] == ["velocity:slowdown:cambridge:5", "velocity:spike:cambridge:6"]


def test_slowdown_states_the_pace_the_evidence_and_what_is_not_completed():
    f = by_rule(detect_with_reasons(CAMBRIDGE_SITE, CAMBRIDGE, [], CAMBRIDGE_TERMS))["slowdown"]
    d = f.details
    assert d["measured"]["gain_pts"] == 0.0 and d["measured"]["pace_pts_per_week"] == 9.6
    assert [w["week"] for w in d["measured"]["pace_weeks"]] == [2, 3, 4]
    assert d["thresholds"]["slowdown_ratio"] == 0.5
    assert "+0.0 pts in week 5" in f.message and "+9.6 pts/week over weeks 2-4" in f.message
    assert 'Video analysis, week 5: "no new demolition seen"' in f.message
    kinds = [(i["kind"], i["item"]) for i in d["not_completed"]]
    assert kinds == [("work", "Structure demolished"), ("verification", "Reason for the slower week"),
                     ("verification", "Independent check of the reading")]
    assert d["not_completed"][0]["outstanding"].startswith("71.2% still to do")
    assert [e["week"] for e in d["evidence"]] == [4, 5]
    assert d["payment"]["week"] == 5 and d["action"].startswith("Confirm on site why work slowed")


def test_a_low_confidence_week_is_named_by_its_rule_and_carries_its_evidence():
    rows = [dict(r) for r in SPIDLE[:3]]
    rows[2]["confidence_score"] = 55
    f = by_rule(detect_with_reasons(SITE, rows, [], TERMS))["low_confidence"]
    assert f.dedupe_key == "low_confidence:spidle:3" and [e["week"] for e in f.details["evidence"]] == [3]
