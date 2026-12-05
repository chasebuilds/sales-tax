"""Small fictional rule set used by the tests, sized so every number can be checked by hand.

State X (SX): one 5% state rate.
State Y (SY): 4% state + 1.25% county + 1% city + 0.375% transit district = 6.625% inside the city.
State Z (SZ): 6% state (6.5% from 2025-07-01) + 1% county, plus a 0.5% special district in part of the county
              that ends on 2026-01-01.
The seller ships from inside City Y1c (00200-0100) and is registered in all three states from 2020-01-01.
"""

from __future__ import annotations

import copy

import pytest

from sales_tax.loader import invoice_from_dict, rules_from_dict

BASE = {
    "meta": {"synthetic": True},
    "jurisdictions": [
        {"id": "X", "name": "State X", "level": "state", "state": "SX", "rates": [{"from": "2020-01-01", "rate": "5.00"}]},
        {"id": "Y", "name": "State Y", "level": "state", "state": "SY", "rates": [{"from": "2020-01-01", "rate": "4.00"}]},
        {"id": "Y1", "name": "County Y1", "level": "county", "state": "SY", "rates": [{"from": "2020-01-01", "rate": "1.25"}]},
        {"id": "Y1c", "name": "City Y1c", "level": "city", "state": "SY", "rates": [{"from": "2020-01-01", "rate": "1.00"}]},
        {"id": "Y1t", "name": "Y1 Transit", "level": "special", "state": "SY", "rates": [{"from": "2020-01-01", "rate": "0.375"}]},
        {"id": "Z", "name": "State Z", "level": "state", "state": "SZ",
         "rates": [{"from": "2020-01-01", "rate": "6.00"}, {"from": "2025-07-01", "rate": "6.50"}]},
        {"id": "Z1", "name": "County Z1", "level": "county", "state": "SZ", "rates": [{"from": "2020-01-01", "rate": "1.00"}]},
        {"id": "Z1s", "name": "Z1 Stadium District", "level": "special", "state": "SZ",
         "rates": [{"from": "2020-01-01", "rate": "0.50"}], "ends": "2026-01-01"},
    ],
    "zip_ranges": [
        {"low": "00100-0000", "high": "00100-9999", "jurisdictions": ["X"]},
        {"low": "00200-0000", "high": "00200-4999", "jurisdictions": ["Y", "Y1", "Y1c", "Y1t"]},
        {"low": "00200-5000", "high": "00200-9999", "jurisdictions": ["Y", "Y1"]},
        {"low": "00300-0000", "high": "00300-4999", "jurisdictions": ["Z", "Z1"]},
        {"low": "00300-5000", "high": "00300-9999", "jurisdictions": ["Z", "Z1", "Z1s"]},
    ],
    "states": {
        "SX": {"name": "State X", "sourcing": "destination", "rounding": "line", "shipping": "taxable"},
        "SY": {"name": "State Y", "sourcing": "destination", "rounding": "line", "shipping": "taxable"},
        "SZ": {"name": "State Z", "sourcing": "destination", "rounding": "invoice", "shipping": "taxable"},
    },
    "seller": {"name": "Test Seller (fictional)", "origin": "00200-0100",
               "registrations": {"SX": "2020-01-01", "SY": "2020-01-01", "SZ": "2020-01-01"}},
    "customers": [{"id": "C1", "name": "Customer 1"}, {"id": "C2", "name": "Customer 2"}],
    "certificates": [],
}


def make_rules(states: dict | None = None, **top):
    data = copy.deepcopy(BASE)
    for code, patch in (states or {}).items():
        data["states"].setdefault(code, {}).update(patch)
    for key, value in top.items():
        if key == "seller":
            data["seller"].update(value)
        else:
            data[key] = value
    return rules_from_dict(data)


def make_invoice(lines, **kw):
    raw = {"id": kw.pop("id", "T1"), "date": kw.pop("date", "2025-03-10"), "customer": kw.pop("customer", "C1"),
           "ship_to": kw.pop("ship_to", "00100-0001"), "lines": lines}
    raw.update(kw)
    return invoice_from_dict(raw)


def line(price, category="general", qty=1, sku="SKU"):
    return {"sku": sku, "category": category, "qty": str(qty), "unit_price": price}


@pytest.fixture
def rules():
    return make_rules()
