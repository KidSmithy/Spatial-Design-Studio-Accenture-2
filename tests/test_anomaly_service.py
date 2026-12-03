from backend.config import settings as s
from backend.services.anomaly_service import WeekPoint, detect
from backend.services.payment_service import SiteTerms

TERMS = SiteTerms(site_id="x", unit="m2", rate=100.0, area_m2=10_000.0)


def pts(*progress, conf=100, reasons=()):
    return [WeekPoint(week=i + 1, date=f"2025-01-{i + 1:02d}", progress_percent=p, confidence_score=conf,
                      confidence_reasons=reasons) for i, p in enumerate(progress)]


def kinds(flags):
    return [f.dedupe_key.split(":")[1] if f.type != "obstruction" else "obstruction" for f in flags]


def test_steady_progress_has_no_flags():
    assert detect("x", pts(0, 10, 20, 30, 40, 50), [], TERMS) == []


def test_sharp_slowdown_against_trailing_pace():
    flags = detect("x", pts(0, 10, 20, 30, 31), [], TERMS)
    slow = [f for f in flags if "slowdown" in f.dedupe_key]
    assert len(slow) == 1 and slow[0].week == 5 and "+1.0 pts" in slow[0].message


def test_no_slowdown_when_pace_already_low_or_site_complete():
    assert not [f for f in detect("x", pts(0, 1, 2, 3, 3), [], TERMS) if "slowdown" in f.dedupe_key]
    assert not [f for f in detect("x", pts(0, 40, 80, 100, 100), [], TERMS) if "slowdown" in f.dedupe_key]


def test_stall_is_one_flag_covering_the_whole_run():
    flags = [f for f in detect("x", pts(0, 5, 8, 8, 8, 8, 8, 8), [], TERMS) if "stall" in f.dedupe_key]
    assert len(flags) == 1
    assert flags[0].week == 8 and "5 weeks (weeks 4-8" in flags[0].message


def test_short_pause_is_not_a_stall():
    assert not [f for f in detect("x", pts(0, 5, 5, 5, 9), [], TERMS) if "stall" in f.dedupe_key]


def test_no_stall_after_completion():
    assert not [f for f in detect("x", pts(0, 50, 100, 100, 100, 100, 100), [], TERMS) if "stall" in f.dedupe_key]


def test_spike_states_the_jump_without_money():
    f = next(f for f in detect("x", pts(0, 5, 61), [], TERMS) if "spike" in f.dedupe_key)
    assert f.week == 3 and "+56.0 pts" in f.message and "from 5.0% to 61.0%" in f.message
    assert "S$" not in f.message and "pay" not in f.message.lower()


def test_issued_amount_that_no_longer_matches_is_critical():
    pays = [{"week": 2, "status": "issued", "amount": 50_000.0}]   # measurements now give 10% x 10,000 x 100 = 100,000
    f = next(f for f in detect("x", pts(0, 10), pays, TERMS) if "amount" in f.dedupe_key)
    assert f.severity == "critical" and "S$50,000.00" in f.message and "S$100,000.00" in f.message


def test_draft_amount_is_not_compared():
    assert not [f for f in detect("x", pts(0, 10), [{"week": 2, "status": "draft", "amount": 1.0}], TERMS)
                if "amount" in f.dedupe_key]


def test_regression_below_paid_level():
    pays = [{"week": 2, "status": "acknowledged", "amount": 200_000.0}]
    f = next(f for f in detect("x", pts(0, 20, 12), pays, TERMS) if "regression" in f.dedupe_key)
    assert f.severity == "critical" and "12.0%" in f.message and "20.0%" in f.message


def test_small_dip_within_noise_is_not_regression():
    assert not [f for f in detect("x", pts(0, 20, 17), [], TERMS) if "regression" in f.dedupe_key]


def test_low_confidence_payable_week():
    flags = detect("x", pts(0, 10, conf=s.ANOMALY_LOW_CONFIDENCE), [], TERMS)
    assert [f.week for f in flags if f.dedupe_key.startswith("payment:low_conf")] == [2]   # only the payable week
    low = [f for f in flags if f.type == "low_confidence"]                                  # every low week, for the RTO
    assert [f.week for f in low] == [1, 2] and f"{s.ANOMALY_LOW_CONFIDENCE}%" in low[0].message


def test_obstruction_from_confidence_reasons():
    r = ({"code": "OCCLUDED", "message": "Camera 2: view obstructed", "penalty": 20},)
    f = next(f for f in detect("x", pts(0, 1, reasons=r), [], TERMS) if f.type == "obstruction")
    assert f.severity == "info" and "Camera 2" in f.message


def test_dedupe_keys_are_unique_and_stable():
    p = pts(0, 10, 20, 30, 31, 31, 31, 31, 31)
    a, b = detect("x", p, [], TERMS), detect("x", p, [], TERMS)
    keys = [f.dedupe_key for f in a]
    assert len(keys) == len(set(keys)) and keys == [f.dedupe_key for f in b]
