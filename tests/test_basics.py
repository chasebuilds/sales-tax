"""Money helpers, loading and validation, ZIP+4 lookup and effective dates."""

from __future__ import annotations

import copy
import json
from datetime import date
from decimal import Decimal

import pytest
from conftest import BASE, make_rules

from sales_tax.jurisdictions import AddressError, Locator
from sales_tax.loader import (
    RulesError,
    invoice_from_dict,
    invoice_to_dict,
    invoices_from_csv_rows,
    load_sales,
    parse_zip,
    rules_from_dict,
)
from sales_tax.money import money, pct, round_cents, to_decimal

# ---------- money ----------


def test_to_decimal_accepts_str_int_decimal():
    assert to_decimal("1,234.50") == Decimal("1234.50")
    assert to_decimal(3) == Decimal(3)
    assert to_decimal(Decimal("0.1")) == Decimal("0.1")


@pytest.mark.parametrize("bad", [0.1, True])
def test_to_decimal_rejects_float_and_bool(bad):
    with pytest.raises(TypeError):
        to_decimal(bad)


def test_to_decimal_rejects_garbage():
    with pytest.raises(ValueError):
        to_decimal("12a")


@pytest.mark.parametrize(
    ("raw", "want"),
    [("0.005", "0.01"), ("0.015", "0.02"), ("0.0049", "0.00"), ("-0.005", "-0.01"), ("2.675", "2.68"), ("1.5992", "1.60")],
)
def test_round_half_up(raw, want):
    assert round_cents(Decimal(raw)) == Decimal(want)


def test_money_and_pct_format():
    assert money(Decimal("1234.565")) == "1,234.57"
    assert pct(Decimal("94.55")) == "94.6%"
    assert pct(None) == "n/a"


# ---------- loader ----------


@pytest.mark.parametrize(
    ("raw", "want"),
    [("00100", (1000000, False)), ("00100-0042", (1000042, True)), ("001000042", (1000042, True)), (" 00200-5000 ", (2005000, True))],
)
def test_parse_zip(raw, want):
    assert parse_zip(raw) == want


@pytest.mark.parametrize("bad", ["1234", "00100-12", "ABCDE", "00100-12345"])
def test_parse_zip_rejects(bad):
    with pytest.raises(RulesError):
        parse_zip(bad)


def _with(mutate):
    data = copy.deepcopy(BASE)
    mutate(data)
    return data


def test_overlapping_ranges_rejected():
    data = _with(lambda d: d["zip_ranges"].append({"low": "00100-5000", "high": "00100-6000", "jurisdictions": ["X"]}))
    with pytest.raises(RulesError, match="overlap"):
        rules_from_dict(data)


def test_range_with_unknown_jurisdiction_rejected():
    data = _with(lambda d: d["zip_ranges"].append({"low": "00900-0000", "high": "00900-9999", "jurisdictions": ["X", "NOPE"]}))
    with pytest.raises(RulesError, match="unknown jurisdiction"):
        rules_from_dict(data)


def test_range_needs_exactly_one_state_level():
    data = _with(lambda d: d["zip_ranges"].append({"low": "00900-0000", "high": "00900-9999", "jurisdictions": ["Y1", "Y1c"]}))
    with pytest.raises(RulesError, match="state-level"):
        rules_from_dict(data)


def test_bad_sourcing_rejected():
    with pytest.raises(RulesError, match="sourcing"):
        make_rules({"SX": {"sourcing": "sideways"}})


def test_unknown_category_rejected():
    with pytest.raises(RulesError, match="unknown category"):
        make_rules({"SX": {"categories": {"jewelry": {"taxable": False}}}})


def test_nexus_needs_a_threshold():
    with pytest.raises(RulesError, match="threshold"):
        make_rules({"SX": {"nexus": {"period": "current_year"}}})


def test_filing_due_day_range():
    with pytest.raises(RulesError, match="due_day"):
        make_rules({"SX": {"filing": {"frequency": "monthly", "due_day": 40}}})


def test_invoice_rejects_negative_qty():
    with pytest.raises(RulesError, match="positive"):
        invoice_from_dict({"id": "N", "date": "2025-01-01", "ship_to": "00100", "lines": [{"qty": "-1", "unit_price": "5"}]})


def test_invoice_rejects_float_price():
    with pytest.raises(TypeError):
        invoice_from_dict({"id": "N", "date": "2025-01-01", "ship_to": "00100", "lines": [{"qty": 1, "unit_price": 5.5}]})


def test_csv_rows_group_into_invoices():
    rows = [
        {"invoice_id": "A", "date": "2025-01-02", "customer": "C1", "ship_to": "00100-0001", "shipping": "4.00",
         "claim_exempt": "no", "sku": "S1", "category": "general", "qty": "2", "unit_price": "10.00"},
        {"invoice_id": "A", "date": "", "sku": "S2", "category": "clothing", "qty": "1", "unit_price": "30.00"},
        {"invoice_id": "B", "date": "2025-01-03", "customer": "C2", "ship_to": "00100-0002", "claim_exempt": "yes",
         "sku": "S3", "category": "general", "qty": "1", "unit_price": "1.00"},
    ]
    a, b = invoices_from_csv_rows(rows)
    assert a.id == "A" and len(a.lines) == 2 and a.subtotal == Decimal("50.00") and a.shipping == Decimal("4.00")
    assert not a.claim_exempt and b.claim_exempt


def test_invoice_dict_round_trip(tmp_path):
    inv = invoice_from_dict({"id": "R", "date": "2025-02-01", "customer": "C1", "ship_to": "00100-0001", "shipping": "3.50",
                             "shipping_separate": False, "channel": "marketplace", "kind": "return", "original_id": "Q",
                             "original_date": "2025-01-15",
                             "lines": [{"sku": "S", "category": "digital", "qty": "1", "unit_price": "9.99"}]})
    p = tmp_path / "sales.json"
    p.write_text(json.dumps({"invoices": [invoice_to_dict(inv)]}), encoding="utf-8")
    assert load_sales(p) == [inv]


# ---------- ZIP+4 lookup and effective dates ----------


def test_lookup_zip4_ranges_and_boundaries(rules):
    loc = Locator(rules)
    assert loc.lookup("00200-0000").jurisdictions == ("Y", "Y1", "Y1c", "Y1t")
    assert loc.lookup("00200-4999").jurisdictions == ("Y", "Y1", "Y1c", "Y1t")
    assert loc.lookup("00200-5000").jurisdictions == ("Y", "Y1")
    assert loc.state_for("00300-7777") == "SZ"


def test_lookup_uncovered_address_raises(rules):
    with pytest.raises(AddressError):
        Locator(rules).lookup("00999-0000")


def test_five_digit_zip_spanning_ranges_is_ambiguous(rules):
    with pytest.raises(AddressError, match="ZIP\\+4"):
        Locator(rules).lookup("00200")


def test_five_digit_zip_with_one_range_is_fine(rules):
    assert Locator(rules).lookup("00100").jurisdictions == ("X",)


def test_rate_on_effective_dates(rules):
    z = rules.jurisdictions["Z"]
    assert z.rate_on(date(2019, 12, 31)) is None
    assert z.rate_on(date(2025, 6, 30)) == Decimal("6.00")
    assert z.rate_on(date(2025, 7, 1)) == Decimal("6.50")


def test_ended_jurisdiction_drops_out(rules):
    loc = Locator(rules)
    rng = loc.lookup("00300-6000")
    assert [j.id for j in loc.jurisdictions(rng, date(2025, 12, 31))] == ["Z", "Z1", "Z1s"]
    assert [j.id for j in loc.jurisdictions(rng, date(2026, 1, 1))] == ["Z", "Z1"]
