"""Filing due dates with weekend and holiday roll forward, calendars, and return worksheets."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from conftest import line, make_invoice, make_rules

from sales_tax.calc import calculate_all
from sales_tax.filing import due_date, filing_calendar, periods, roll_forward, us_federal_holidays, worksheet
from sales_tax.models import FilingRule

D = Decimal


def test_us_federal_holidays_2026_observed():
    want = {date(2026, 1, 1), date(2026, 1, 19), date(2026, 2, 16), date(2026, 5, 25), date(2026, 6, 19), date(2026, 7, 3),
            date(2026, 9, 7), date(2026, 10, 12), date(2026, 11, 11), date(2026, 11, 26), date(2026, 12, 25)}
    assert us_federal_holidays(2026) == want


def test_new_year_on_saturday_observed_in_previous_year():
    assert date(2021, 12, 31) in us_federal_holidays(2021)
    assert date(2022, 1, 1) not in us_federal_holidays(2022)


def test_roll_forward_weekend_and_holiday_chain():
    hol = us_federal_holidays(2026)
    assert roll_forward(date(2026, 12, 19), hol) == date(2026, 12, 21)  # Saturday
    assert roll_forward(date(2026, 9, 5), hol) == date(2026, 9, 8)  # Saturday, Sunday, Labor Day
    assert roll_forward(date(2026, 6, 19), hol) == date(2026, 6, 22)  # Friday holiday
    assert roll_forward(date(2026, 6, 18), hol) == date(2026, 6, 18)  # plain Thursday


@pytest.mark.parametrize(
    ("rule", "period_end", "nominal", "due"),
    [
        (FilingRule("monthly", 20), date(2026, 11, 30), date(2026, 12, 20), date(2026, 12, 21)),
        (FilingRule("monthly", 31), date(2026, 1, 31), date(2026, 2, 28), date(2026, 3, 2)),
        (FilingRule("monthly", 19), date(2026, 5, 31), date(2026, 6, 19), date(2026, 6, 22)),
        (FilingRule("quarterly", 31), date(2026, 3, 31), date(2026, 4, 30), date(2026, 4, 30)),
        (FilingRule("quarterly", 31), date(2026, 9, 30), date(2026, 10, 31), date(2026, 11, 2)),
        (FilingRule("annual", 31), date(2025, 12, 31), date(2026, 1, 31), date(2026, 2, 2)),
        (FilingRule("monthly", 15, due_month_offset=2), date(2026, 1, 31), date(2026, 3, 15), date(2026, 3, 16)),
        (FilingRule("monthly", 3, holidays="none"), date(2026, 6, 30), date(2026, 7, 3), date(2026, 7, 3)),
        (FilingRule("monthly", 3), date(2026, 6, 30), date(2026, 7, 3), date(2026, 7, 6)),
        (FilingRule("monthly", 20, extra_holidays=(date(2026, 12, 21),)), date(2026, 11, 30), date(2026, 12, 20), date(2026, 12, 22)),
    ],
)
def test_due_dates(rule, period_end, nominal, due):
    assert due_date(rule, period_end) == (nominal, due)


def test_periods_monthly_and_quarterly():
    months = periods("SX", FilingRule("monthly", 20), date(2026, 1, 1), date(2026, 12, 31))
    assert len(months) == 12 and months[0].label == "2026-01" and months[-1].end == date(2026, 12, 31)
    qs = periods("SX", FilingRule("quarterly", 20), date(2026, 5, 10), date(2026, 8, 1))
    assert [q.label for q in qs] == ["2026-Q2", "2026-Q3"]
    years = periods("SX", FilingRule("annual", 31), date(2025, 6, 1), date(2026, 2, 1))
    assert [y.label for y in years] == ["2025", "2026"]


def test_rolled_flag():
    p = periods("SX", FilingRule("monthly", 20), date(2026, 11, 1), date(2026, 11, 30))[0]
    assert p.rolled and p.due == date(2026, 12, 21)


def test_filing_calendar_starts_at_registration_and_skips_unfiled_states():
    rules = make_rules({"SX": {"filing": {"frequency": "monthly", "due_day": 20}}},
                       seller={"registrations": {"SX": "2026-03-15", "SZ": "2020-01-01"}})
    cal = filing_calendar(rules, date(2026, 1, 1), date(2026, 6, 30))
    assert [p.label for p in cal] == ["2026-03", "2026-04", "2026-05", "2026-06"]
    assert {p.state for p in cal} == {"SX"}


def test_worksheet_totals_by_hand():
    rules = make_rules(
        {"SX": {"categories": {"saas": {"taxable": False}}}},
        certificates=[{"id": "K1", "customer": "C1", "state": "SX", "reason": "resale", "issued": "2024-01-01"}],
    )
    invs = [
        make_invoice([line("100.00")], id="A", date="2026-03-02", customer="C9", shipping="10.00"),
        make_invoice([line("50.00")], id="B", date="2026-03-03", customer="C9", channel="marketplace"),
        make_invoice([line("40.00")], id="C", date="2026-03-04", customer="C1", claim_exempt=True),
        make_invoice([line("100.00")], id="D", date="2026-03-20", customer="C9", kind="return", original_id="A",
                     original_date="2026-03-02"),
        make_invoice([line("20.00", "saas")], id="E", date="2026-03-21", customer="C9"),
        make_invoice([line("10.00")], id="F", date="2026-03-22", customer="C2", claim_exempt=True),
        make_invoice([line("999.00")], id="G", date="2026-04-01", customer="C9"),
        make_invoice([line("999.00")], id="H", date="2026-03-05", customer="C9", ship_to="00200-1000"),
    ]
    ws = worksheet(calculate_all(invs, rules), "SX", date(2026, 3, 1), date(2026, 3, 31))
    assert ws.invoices == 6
    assert ws.gross_sales == D("230.00")
    assert ws.returns == D("-100.00")
    assert ws.marketplace_sales == D("50.00")
    assert ws.exempt_sales == D("40.00")
    assert ws.taxable_sales == D("20.00")
    assert ws.nontaxable_sales == D("20.00")
    assert ws.rows["X"].base == D("20.00")
    assert ws.tax_total == D("1.00")  # 5.50 - 5.00 + 0.50
    assert ws.cert_issues == ["F"]
