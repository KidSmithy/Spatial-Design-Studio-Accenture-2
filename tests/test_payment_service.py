import pytest

from backend.services.payment_service import SiteTerms, formula_text, payment_table, quantity_for, totals

TERMS = SiteTerms(site_id="s", unit="m2", rate=100.0, area_m2=20_000.0)


def test_quantity_is_payable_percent_of_area():
    assert quantity_for(5.0, TERMS) == 1_000.0


def test_m3_multiplies_by_depth():
    t = SiteTerms(site_id="s", unit="m3", rate=50.0, area_m2=1_000.0, excavation_depth_m=2.0)
    assert quantity_for(10.0, t) == 200.0


def test_missing_area_or_depth_is_not_measured():
    assert quantity_for(5.0, SiteTerms(site_id="s", unit="m2", rate=100.0)) is None
    assert quantity_for(5.0, SiteTerms(site_id="s", unit="m3", rate=100.0, area_m2=1_000.0)) is None
    row = payment_table([(1, "2025-01-01", 5.0)], SiteTerms(site_id="s", unit="m2", rate=100.0))[0]
    assert row.amount is None and "not measured" in formula_text(row)


def test_amount_is_quantity_times_rate():
    rows = payment_table([(1, "d1", 0.0), (2, "d2", 3.0)], TERMS)
    assert rows[1].quantity == 600.0 and rows[1].amount == 60_000.0


def test_dip_and_recovery_is_not_paid_twice():
    rows = payment_table([(1, "d1", 10.0), (2, "d2", 6.0), (3, "d3", 12.0)], TERMS)
    assert [r.delta_percent for r in rows] == [10.0, -4.0, 6.0]
    assert [r.payable_percent for r in rows] == [10.0, 0.0, 2.0]
    assert sum(r.quantity for r in rows) == 0.12 * 20_000


def test_unordered_input_is_sorted_by_week():
    rows = payment_table([(2, "d2", 4.0), (1, "d1", 1.0)], TERMS)
    assert [r.week for r in rows] == [1, 2]


def test_totals():
    rows = payment_table([(1, "d1", 2.0), (2, "d2", 5.0)], TERMS)
    t = totals(rows)
    assert t["quantity"] == 1_000.0 and t["amount"] == 100_000.0 and t["unmeasured_weeks"] == 0


def test_invalid_terms_rejected():
    with pytest.raises(ValueError):
        SiteTerms(site_id="s", unit="ft2", rate=1.0)
    with pytest.raises(ValueError):
        SiteTerms(site_id="s", unit="m2", rate=-1.0)


def test_formula_text():
    row = payment_table([(1, "d1", 5.25)], TERMS)[0]
    assert formula_text(row) == "1,050.00 m² × S$100.00 = S$105,000.00"
