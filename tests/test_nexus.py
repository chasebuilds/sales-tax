"""Economic nexus triggers across every measurement period, with hand-built sales histories."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from conftest import line, make_invoice, make_rules

from sales_tax.calc import calculate_all
from sales_tax.models import NexusRule
from sales_tax.nexus import (
    APPROACHING,
    BELOW,
    NEXUS,
    REGISTERED,
    NexusSale,
    add_months,
    dashboard,
    evaluate,
    first_trigger,
    meets,
    percent_of,
    register_by,
    sales_from_results,
    windows,
)

D = Decimal


def sale(d: str, amount: str, state: str = "SQ", **kw) -> NexusSale:
    return NexusSale(date.fromisoformat(d), state, D(amount), kw.pop("taxable", D(amount)), **kw)


def rule(**kw) -> NexusRule:
    kw.setdefault("sales_threshold", D("100000"))
    return NexusRule(**kw)


def trig(r: NexusRule, sales, as_of="2027-12-31"):
    hit = first_trigger(r, sales, date.fromisoformat(as_of))
    return hit[0].isoformat() if hit else None


# ---------- windows ----------


def test_windows_each_period_type():
    on = date(2026, 5, 10)
    assert windows("current_year", on) == [(date(2026, 1, 1), on)]
    assert windows("previous_year", on) == [(date(2025, 1, 1), date(2025, 12, 31))]
    assert windows("previous_or_current_year", on) == [(date(2025, 1, 1), date(2025, 12, 31)), (date(2026, 1, 1), on)]
    assert windows("rolling_12_months", on) == [(date(2025, 5, 11), on)]
    assert windows("previous_four_quarters", on) == [(date(2025, 4, 1), date(2026, 3, 31))]


def test_rolling_window_on_leap_day():
    assert windows("rolling_12_months", date(2024, 2, 29)) == [(date(2023, 3, 1), date(2024, 2, 29))]


def test_previous_four_quarters_on_quarter_start():
    assert windows("previous_four_quarters", date(2026, 1, 1)) == [(date(2025, 1, 1), date(2025, 12, 31))]


def test_unknown_period_raises():
    with pytest.raises(ValueError):
        windows("fortnight", date(2026, 1, 1))


def test_add_months_clamps_day():
    assert add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert add_months(date(2026, 11, 15), 3) == date(2027, 2, 15)


# ---------- current year ----------


def test_current_year_trigger_on_crossing_sale():
    sales = [sale("2026-01-10", "30000"), sale("2026-03-05", "30000"), sale("2026-06-01", "30000"), sale("2026-07-01", "30000")]
    assert trig(rule(period="current_year"), sales) == "2026-07-01"


def test_current_year_resets_each_january():
    sales = [sale("2025-09-01", "60000"), sale("2026-02-01", "60000")]
    assert trig(rule(period="current_year"), sales) is None


@pytest.mark.parametrize(("trigger_on", "want"), [("meet", "2026-03-01"), ("exceed", None)])
def test_meet_versus_exceed(trigger_on, want):
    sales = [sale("2026-01-01", "50000"), sale("2026-03-01", "50000")]
    assert trig(rule(period="current_year", trigger_on=trigger_on), sales) == want


# ---------- previous year ----------


def test_previous_year_triggers_on_january_first():
    sales = [sale("2025-02-01", "60000"), sale("2025-11-01", "60000")]
    r = rule(period="previous_year")
    assert trig(r, sales) == "2026-01-01"
    assert trig(r, sales, as_of="2025-12-31") is None


def test_previous_year_ignores_two_years_back():
    sales = [sale("2024-05-01", "150000")]
    r = rule(period="previous_year")
    assert trig(r, sales) == "2025-01-01"
    st = evaluate("SQ", r, sales, date(2026, 6, 1))
    assert st.dollars == 0 and st.triggered_on == date(2025, 1, 1)


# ---------- previous or current year ----------


def test_previous_or_current_triggers_mid_year_from_current():
    sales = [sale("2026-04-01", "70000"), sale("2026-08-15", "40000")]
    assert trig(rule(period="previous_or_current_year"), sales) == "2026-08-15"


def test_previous_or_current_triggers_january_from_previous():
    sales = [sale("2025-06-01", "60000"), sale("2025-12-30", "50000")]
    # current-year test already met on 2025-12-30
    assert trig(rule(period="previous_or_current_year"), sales) == "2025-12-30"
    sales_split = [sale("2025-06-01", "60000"), sale("2025-12-30", "39999")]
    assert trig(rule(period="previous_or_current_year"), sales_split) is None


# ---------- rolling 12 months ----------


def test_rolling_twelve_months_monthly_sales():
    sales = [sale(f"2025-{m:02d}-15", "10000") for m in range(1, 13)]
    assert trig(rule(period="rolling_12_months"), sales) == "2025-10-15"


def test_rolling_twelve_months_old_sale_falls_out():
    inside = [sale("2024-01-10", "60000"), sale("2025-01-09", "50000")]
    outside = [sale("2024-01-10", "60000"), sale("2025-01-10", "50000")]
    r = rule(period="rolling_12_months")
    assert trig(r, inside) == "2025-01-09"
    assert trig(r, outside) is None


def test_rolling_crosses_calendar_years_where_calendar_rules_do_not():
    sales = [sale("2025-08-01", "60000"), sale("2026-02-01", "60000")]
    assert trig(rule(period="rolling_12_months"), sales) == "2026-02-01"
    assert trig(rule(period="current_year"), sales) is None


# ---------- previous four quarters ----------


def test_previous_four_quarters_triggers_on_next_quarter_start():
    sales = [sale(d, "30000") for d in ("2025-04-15", "2025-07-15", "2025-10-15", "2026-01-15")]
    r = rule(period="previous_four_quarters")
    # On 2026-01-01 the window is calendar 2025: 90,000. On 2026-04-01 it is 2025-Q2..2026-Q1: 120,000.
    assert trig(r, sales) == "2026-04-01"
    assert trig(r, sales, as_of="2026-03-31") is None


def test_previous_four_quarters_ignores_current_quarter():
    sales = [sale("2026-04-02", "150000")]
    assert trig(rule(period="previous_four_quarters"), sales) == "2026-07-01"


# ---------- thresholds, operators, bases ----------


def test_transaction_count_or_rule():
    sales = [sale(f"2026-01-{d:02d}", "10") for d in range(1, 31)] * 7  # 210 tiny sales in January
    r = rule(period="current_year", txn_threshold=200)
    assert trig(r, sales) == "2026-01-29"  # 7 per day, 203 reached on the 29th


def test_and_rule_needs_both():
    r = rule(period="current_year", sales_threshold=D("100000"), txn_threshold=3, operator="and")
    sales = [sale("2026-01-05", "100000"), sale("2026-02-05", "1"), sale("2026-03-05", "1")]
    assert trig(r, sales) == "2026-03-05"
    assert trig(r, sales[:2]) is None


def test_retail_basis_excludes_resale():
    sales = [sale("2026-01-05", "80000", retail=False), sale("2026-02-05", "50000")]
    assert trig(rule(period="current_year", basis="gross"), sales) == "2026-02-05"
    assert trig(rule(period="current_year", basis="retail"), sales) is None


def test_taxable_basis_uses_taxable_amount():
    sales = [sale("2026-01-05", "80000", taxable=D("20000")), sale("2026-02-05", "50000", taxable=D("0"))]
    st = evaluate("SQ", rule(period="current_year", basis="taxable", txn_threshold=5), sales, date(2026, 3, 1))
    assert st.dollars == D("20000") and st.count == 1


def test_marketplace_exclusion():
    sales = [sale("2026-01-05", "80000", marketplace=True), sale("2026-02-05", "50000")]
    assert trig(rule(period="current_year", include_marketplace=True), sales) == "2026-02-05"
    assert trig(rule(period="current_year", include_marketplace=False), sales) is None


def test_meets_and_percent_of():
    r_or = rule(sales_threshold=D("100"), txn_threshold=10, operator="or")
    r_and = rule(sales_threshold=D("100"), txn_threshold=10, operator="and")
    assert meets(r_or, D("100"), 0) and not meets(r_and, D("100"), 9)
    assert percent_of(r_or, D("50"), 8) == (D("50"), D("80"), D("80"))
    assert percent_of(r_and, D("50"), 8)[2] == D("50")


@pytest.mark.parametrize(
    ("how", "days", "triggered", "want"),
    [("same_day", 0, "2026-08-06", "2026-08-06"), ("days_after", 30, "2026-08-06", "2026-09-05"),
     ("first_of_next_month", 0, "2026-12-15", "2027-01-01"), ("first_of_next_quarter", 0, "2026-08-06", "2026-10-01"),
     ("first_of_next_quarter", 0, "2026-11-15", "2027-01-01")],
)
def test_register_by_rules(how, days, triggered, want):
    r = rule(register=how, register_days=days)
    assert register_by(r, date.fromisoformat(triggered)) == date.fromisoformat(want)


# ---------- statuses and dashboard ----------


def test_status_levels():
    r = rule(period="current_year")
    on = date(2026, 6, 30)
    assert evaluate("SQ", r, [sale("2026-02-01", "85000")], on).status == APPROACHING
    assert evaluate("SQ", r, [sale("2026-02-01", "40000")], on).status == BELOW
    hit = evaluate("SQ", r, [sale("2026-02-01", "100000")], on)
    assert hit.status == NEXUS and hit.register_by == date(2026, 3, 3)
    reg = evaluate("SQ", r, [sale("2026-02-01", "100000")], on, registered_since=date(2024, 1, 1))
    assert reg.status == REGISTERED and reg.triggered_on == date(2026, 2, 1)


def test_future_registration_does_not_count():
    st = evaluate("SQ", rule(period="current_year"), [sale("2026-02-01", "100000")], date(2026, 6, 30),
                  registered_since=date(2026, 9, 1))
    assert st.status == NEXUS


def test_sales_after_as_of_ignored():
    st = evaluate("SQ", rule(period="current_year"), [sale("2026-08-01", "200000")], date(2026, 6, 30))
    assert st.status == BELOW and st.dollars == 0


def test_dashboard_from_invoices_skips_returns():
    rules = make_rules({"SX": {"nexus": {"sales_threshold": "150", "period": "current_year"}}},
                       seller={"registrations": {"SY": "2020-01-01"}})
    invs = [
        make_invoice([line("100.00")], id="A", date="2026-01-10"),
        make_invoice([line("60.00")], id="B", date="2026-02-10"),
        make_invoice([line("60.00")], id="R", date="2026-02-11", kind="return"),
    ]
    results = calculate_all(invs, rules)
    ns = sales_from_results(results)
    assert len(ns) == 2 and all(s.state == "SX" for s in ns)
    board = {s.state: s for s in dashboard(rules, ns, date(2026, 3, 1))}
    assert board["SX"].status == NEXUS and board["SX"].triggered_on == date(2026, 2, 10)
    assert board["SY"].status == REGISTERED
    assert dashboard(rules, ns, date(2026, 3, 1))[0].state == "SX"  # most urgent first
