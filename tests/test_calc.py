"""Hand-computed invoices: layered rates, rounding modes, sourcing, taxability, shipping, certificates, returns."""

from __future__ import annotations

from decimal import Decimal

import pytest
from conftest import line, make_invoice, make_rules

from sales_tax.calc import (
    CERT_FLAGS,
    EXEMPT,
    MARKETPLACE_COLLECTS,
    NOT_REGISTERED,
    calculate,
    calculate_all,
)
from sales_tax.jurisdictions import AddressError

D = Decimal


def taxes_by_jur(res):
    return {jid: t.tax for jid, t in res.totals.items()}


# ---------- layered rates and rounding ----------


def test_layered_rates_line_rounding_hand_example(rules):
    # 6.625% inside City Y1c. Line 1: 2 x 19.99 = 39.98, line 2: 7.15.
    # Line 1: 1.5992 -> 1.60, 0.49975 -> 0.50, 0.3998 -> 0.40, 0.149925 -> 0.15 (2.65)
    # Line 2: 0.286 -> 0.29, 0.089375 -> 0.09, 0.0715 -> 0.07, 0.0268125 -> 0.03 (0.48)
    inv = make_invoice([line("19.99", qty=2), line("7.15")], ship_to="00200-1000")
    res = calculate(inv, rules)
    assert taxes_by_jur(res) == {"Y": D("1.89"), "Y1": D("0.59"), "Y1c": D("0.47"), "Y1t": D("0.18")}
    assert res.tax == D("3.13")
    assert res.lines[0].taxes[0].raw == D("1.5992")
    assert res.total == res.subtotal + res.shipping_amount + res.tax == D("50.26")


def test_line_vs_invoice_rounding_single_rate():
    lines = [line("0.10"), line("0.10"), line("0.10")]
    per_line = calculate(make_invoice(lines), make_rules())
    per_invoice = calculate(make_invoice(lines), make_rules({"SX": {"rounding": "invoice"}}))
    assert per_line.tax == D("0.03")  # 0.005 -> 0.01, three times
    assert per_invoice.tax == D("0.02")  # 0.015 -> 0.02 once


def test_line_vs_invoice_rounding_layered():
    lines = [line("1.00"), line("1.00"), line("1.00")]
    per_line = calculate(make_invoice(lines, ship_to="00200-1000"), make_rules())
    per_invoice = calculate(make_invoice(lines, ship_to="00200-1000"), make_rules({"SY": {"rounding": "invoice"}}))
    # Per line: Y 0.04 x3, Y1 0.0125 -> 0.01 x3, Y1c 0.01 x3, Y1t 0.00375 -> 0.00 x3 = 0.18
    assert taxes_by_jur(per_line) == {"Y": D("0.12"), "Y1": D("0.03"), "Y1c": D("0.03"), "Y1t": D("0.00")}
    assert per_line.tax == D("0.18")
    # Per invoice: Y 0.12, Y1 0.0375 -> 0.04, Y1c 0.03, Y1t 0.01125 -> 0.01 = 0.20
    assert taxes_by_jur(per_invoice) == {"Y": D("0.12"), "Y1": D("0.04"), "Y1c": D("0.03"), "Y1t": D("0.01")}
    assert per_invoice.tax == D("0.20")


def test_rate_change_effective_date(rules):
    before = calculate(make_invoice([line("100.00")], ship_to="00300-1000", date="2025-06-30"), rules)
    after = calculate(make_invoice([line("100.00")], ship_to="00300-1000", date="2025-07-01"), rules)
    assert before.tax == D("7.00") and after.tax == D("7.50")


def test_special_district_end_date(rules):
    before = calculate(make_invoice([line("100.00")], ship_to="00300-6000", date="2025-12-31"), rules)
    after = calculate(make_invoice([line("100.00")], ship_to="00300-6000", date="2026-01-01"), rules)
    assert before.tax == D("8.00")  # 6.5 + 1 + 0.5
    assert after.tax == D("7.50")
    assert "Z1s" not in after.totals


# ---------- sourcing ----------


@pytest.mark.parametrize(
    ("sourcing", "want"),
    [("destination", ["Y", "Y1"]), ("origin", ["Y", "Y1", "Y1c", "Y1t"]), ("hybrid", ["Y", "Y1", "Y1c"])],
)
def test_intrastate_sourcing_from_city_to_county(sourcing, want):
    # Seller ships from inside City Y1c (00200-0100) to unincorporated County Y1 (00200-6000).
    res = calculate(make_invoice([line("100.00")], ship_to="00200-6000"), make_rules({"SY": {"sourcing": sourcing}}))
    assert [j.id for j in res.jurisdictions] == want
    assert res.sourcing == sourcing


@pytest.mark.parametrize(
    ("sourcing", "want"),
    [("destination", ["Y", "Y1", "Y1c", "Y1t"]), ("origin", ["Y", "Y1"]), ("hybrid", ["Y", "Y1", "Y1t"])],
)
def test_intrastate_sourcing_from_county_to_city(sourcing, want):
    rules = make_rules({"SY": {"sourcing": sourcing}}, seller={"origin": "00200-6000"})
    res = calculate(make_invoice([line("100.00")], ship_to="00200-1000"), rules)
    assert [j.id for j in res.jurisdictions] == want


def test_hybrid_tax_amount(rules):
    res = calculate(make_invoice([line("100.00")], ship_to="00200-6000"), make_rules({"SY": {"sourcing": "hybrid"}}))
    assert res.tax == D("6.25")  # 4 + 1.25 + 1 from origin, no special district at destination


def test_interstate_sale_into_origin_state_uses_destination():
    res = calculate(make_invoice([line("100.00")], ship_to="00300-1000"), make_rules({"SZ": {"sourcing": "origin"}}))
    assert res.sourcing == "destination"
    assert [j.id for j in res.jurisdictions] == ["Z", "Z1"]


def test_explicit_ship_from_overrides_seller_origin():
    rules = make_rules({"SZ": {"sourcing": "origin"}})
    res = calculate(make_invoice([line("100.00")], ship_to="00300-1000", ship_from="00300-6000"), rules)
    assert res.sourcing == "origin"
    assert [j.id for j in res.jurisdictions] == ["Z", "Z1", "Z1s"]


def test_ambiguous_five_digit_ship_to_raises(rules):
    with pytest.raises(AddressError):
        calculate(make_invoice([line("1.00")], ship_to="00200"), rules)


# ---------- taxability ----------


@pytest.mark.parametrize(
    ("price", "qty", "tax"),
    [("110.00", 1, "0.00"), ("110.01", 1, "5.50"), ("60.00", 2, "0.00"), ("120.00", 1, "6.00")],
)
def test_clothing_full_threshold_is_per_item(price, qty, tax):
    rules = make_rules({"SX": {"categories": {"clothing": {"threshold": "110.00", "threshold_mode": "full"}}}})
    res = calculate(make_invoice([line(price, "clothing", qty)]), rules)
    assert res.tax == D(tax)


@pytest.mark.parametrize(("price", "qty", "tax"), [("200.00", 2, "2.50"), ("150.00", 1, "0.00"), ("175.01", 1, "0.00")])
def test_clothing_excess_threshold(price, qty, tax):
    rules = make_rules({"SX": {"categories": {"clothing": {"threshold": "175.00", "threshold_mode": "excess"}}}})
    res = calculate(make_invoice([line(price, "clothing", qty)]), rules)
    assert res.tax == D(tax)  # 200 over 175 by 25 x 2 = 50 x 5% = 2.50; 0.01 x 5% rounds to 0.00


def test_clothing_threshold_only_at_state_level():
    rules = make_rules({"SY": {"categories": {"clothing": {"threshold": "110.00", "threshold_levels": ["state"]}}}})
    res = calculate(make_invoice([line("50.00", "clothing")], ship_to="00200-1000"), rules)
    # state exempt; 0.625 -> 0.63, 0.50, 0.1875 -> 0.19
    assert taxes_by_jur(res) == {"Y": D("0.00"), "Y1": D("0.63"), "Y1c": D("0.50"), "Y1t": D("0.19")}


def test_grocery_exempt_at_state_taxable_locally():
    rules = make_rules({"SY": {"categories": {"grocery": {"exempt_levels": ["state"]}}}})
    res = calculate(make_invoice([line("20.00", "grocery")], ship_to="00200-1000"), rules)
    assert res.tax == D("0.53")  # 0 + 0.25 + 0.20 + 0.075 -> 0.08


def test_grocery_reduced_state_rate():
    rules = make_rules({"SY": {"categories": {"grocery": {"rates": {"state": "1.50"}}}}})
    res = calculate(make_invoice([line("20.00", "grocery")], ship_to="00200-1000"), rules)
    assert res.tax == D("0.83")  # 0.30 + 0.25 + 0.20 + 0.08


def test_exempt_category_has_zero_tax_and_note():
    rules = make_rules({"SX": {"categories": {"saas": {"taxable": False}}}})
    res = calculate(make_invoice([line("100.00", "saas")]), rules)
    assert res.tax == D("0.00") and res.collected and res.lines[0].note == "exempt category"


def test_unlisted_category_falls_back_to_taxable(rules):
    assert calculate(make_invoice([line("10.00", "digital")]), rules).tax == D("0.50")


def test_unlisted_category_uses_general_rule_when_given():
    rules = make_rules({"SX": {"categories": {"general": {"taxable": False}}}})
    assert calculate(make_invoice([line("10.00", "digital")]), rules).tax == D("0.00")


# ---------- shipping ----------


@pytest.mark.parametrize(
    ("mode", "separate", "tax"),
    [("taxable", True, "5.50"), ("exempt", True, "5.00"), ("exempt_if_separate", True, "5.00"),
     ("exempt_if_separate", False, "5.50"), ("proportional", True, "5.50")],
)
def test_shipping_modes(mode, separate, tax):
    rules = make_rules({"SX": {"shipping": mode}})
    res = calculate(make_invoice([line("100.00")], shipping="10.00", shipping_separate=separate), rules)
    assert res.tax == D(tax)
    assert res.shipping_amount == D("10.00")


def test_proportional_shipping_with_mixed_items():
    rules = make_rules({"SX": {"shipping": "proportional", "categories": {"saas": {"taxable": False}}}})
    res = calculate(make_invoice([line("50.00"), line("50.00", "saas")], shipping="10.00"), rules)
    assert res.shipping.taxes[0].base == D("5.00")
    assert res.tax == D("2.75")  # 2.50 on items + 0.25 on half the shipping


def test_proportional_shipping_with_all_exempt_items():
    rules = make_rules({"SX": {"shipping": "proportional", "categories": {"saas": {"taxable": False}}}})
    assert calculate(make_invoice([line("50.00", "saas")], shipping="10.00"), rules).tax == D("0.00")


# ---------- collection rules ----------


def test_marketplace_sale_not_collected_but_taxable_amount_kept(rules):
    res = calculate(make_invoice([line("100.00")], channel="marketplace"), rules)
    assert res.tax == 0 and not res.collected and MARKETPLACE_COLLECTS in res.flags
    assert res.taxable_amount == D("100.00")


def test_unregistered_state_not_collected_until_registration():
    rules = make_rules(seller={"registrations": {"SY": "2020-01-01", "SX": "2026-01-01"}})
    before = calculate(make_invoice([line("100.00")], date="2025-12-31"), rules)
    after = calculate(make_invoice([line("100.00")], date="2026-01-01"), rules)
    assert NOT_REGISTERED in before.flags and before.tax == 0
    assert after.tax == D("5.00") and after.flags == []


def test_collect_everywhere_option():
    rules = make_rules(seller={"registrations": {}, "collect_only_registered": False})
    assert calculate(make_invoice([line("100.00")]), rules).tax == D("5.00")


# ---------- exemption certificates ----------

CERTS = [
    {"id": "K1", "customer": "C1", "state": "SX", "reason": "resale", "issued": "2024-01-01", "expires": "2025-06-30"},
    {"id": "K2", "customer": "C2", "state": "SY", "reason": "nonprofit", "issued": "2024-01-01"},
]


@pytest.fixture
def cert_rules():
    return make_rules(certificates=CERTS)


def test_valid_certificate_exempts_sale(cert_rules):
    res = calculate(make_invoice([line("100.00")], claim_exempt=True, date="2025-03-10"), cert_rules)
    assert res.tax == 0 and EXEMPT in res.flags and res.certificate == "K1"
    assert res.resale and res.taxable_amount == 0


def test_certificate_valid_on_expiry_day(cert_rules):
    res = calculate(make_invoice([line("100.00")], claim_exempt=True, date="2025-06-30"), cert_rules)
    assert res.exempt


def test_expired_certificate_taxes_and_flags(cert_rules):
    res = calculate(make_invoice([line("100.00")], claim_exempt=True, date="2025-07-01"), cert_rules)
    assert res.tax == D("5.00") and CERT_FLAGS["expired"] in res.flags and res.certificate == "K1"


def test_not_yet_valid_certificate(cert_rules):
    res = calculate(make_invoice([line("100.00")], claim_exempt=True, date="2023-12-31"), cert_rules)
    assert res.tax == D("5.00") and "CERT_NOT_YET_VALID" in res.flags


def test_missing_certificate(cert_rules):
    res = calculate(make_invoice([line("100.00")], claim_exempt=True, customer="C2"), cert_rules)
    assert res.tax == D("5.00") and "CERT_MISSING" in res.flags  # C2 holds a certificate for SY only


def test_nonprofit_certificate_is_exempt_but_retail(cert_rules):
    res = calculate(make_invoice([line("100.00")], claim_exempt=True, customer="C2", ship_to="00200-1000"), cert_rules)
    assert res.exempt and not res.resale


def test_certificate_ignored_when_not_claimed(cert_rules):
    assert calculate(make_invoice([line("100.00")], date="2025-03-10"), cert_rules).tax == D("5.00")


# ---------- returns ----------


def test_full_return_reverses_tax(rules):
    lines = [line("19.99", qty=2), line("7.15")]
    sale = calculate(make_invoice(lines, date="2025-03-10"), rules)
    ret = calculate(make_invoice(lines, id="R1", date="2025-03-20", kind="return", original_id="T1",
                                 original_date="2025-03-10"), rules)
    assert sale.tax == D("2.36")  # 1.999 -> 2.00, 0.3575 -> 0.36
    assert ret.tax == D("-2.36") and ret.subtotal == D("-47.13") and ret.total == -sale.total


def test_return_uses_original_sale_date_rates(rules):
    common = {"ship_to": "00300-1000", "kind": "return", "date": "2025-07-15"}
    with_original = calculate(make_invoice([line("100.00")], original_date="2025-06-30", **common), rules)
    without = calculate(make_invoice([line("100.00")], **common), rules)
    assert with_original.tax == D("-7.00")
    assert without.tax == D("-7.50")


def test_negative_rounding_is_symmetric():
    rules = make_rules({"SX": {"rounding": "invoice"}})
    lines = [line("0.10"), line("0.10"), line("0.10")]
    assert calculate(make_invoice(lines, kind="return"), rules).tax == D("-0.02")


def test_partial_return_of_layered_sale(rules):
    ret = calculate(make_invoice([line("19.99")], ship_to="00200-1000", kind="return", original_date="2025-03-10"), rules)
    # 0.7996 -> 0.80, 0.249875 -> 0.25, 0.1999 -> 0.20, 0.0749625 -> 0.07
    assert taxes_by_jur(ret) == {"Y": D("-0.80"), "Y1": D("-0.25"), "Y1c": D("-0.20"), "Y1t": D("-0.07")}


def test_calculate_all_sorts_by_date(rules):
    a = make_invoice([line("1.00")], id="B", date="2025-02-01")
    b = make_invoice([line("1.00")], id="A", date="2025-01-01")
    assert [r.invoice.id for r in calculate_all([a, b], rules)] == ["A", "B"]


def test_return_without_shipping_has_no_negative_zero(rules):
    ret = calculate(make_invoice([line("1.00")], kind="return"), rules)
    assert str(ret.shipping_amount) == "0"
