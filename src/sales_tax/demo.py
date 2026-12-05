"""Bundled SYNTHETIC demo data. Every state, jurisdiction, ZIP range, rate, threshold, customer and sale here
is fictional. None of it is a real tax rate or rule. Do not use it to file anything."""

from __future__ import annotations

import random
from datetime import date, timedelta

from .loader import invoice_from_dict, rules_from_dict
from .models import Invoice, Ruleset

NOTICE = (
    "SYNTHETIC DATA: fictional states (State A to State E), fictional jurisdictions, rates and thresholds. "
    "Not real tax rates or rules."
)


def _j(jid: str, name: str, level: str, state: str, *rates: tuple[str, str], ends: str | None = None) -> dict:
    out = {"id": jid, "name": name, "level": level, "state": state, "rates": [{"from": f, "rate": r} for f, r in rates]}
    if ends:
        out["ends"] = ends
    return out


def demo_rules_dict() -> dict:
    return {
        "meta": {"synthetic": True, "notice": NOTICE},
        "jurisdictions": [
            _j("A", "State A", "state", "XA", ("2023-01-01", "4.00"), ("2026-07-01", "4.25")),
            _j("A1", "County A1", "county", "XA", ("2023-01-01", "1.25")),
            _j("A2", "County A2", "county", "XA", ("2023-01-01", "0.75")),
            _j("A1x", "City A1x", "city", "XA", ("2023-01-01", "1.00")),
            _j("A2y", "City A2y", "city", "XA", ("2025-04-01", "0.50")),
            _j("A1x-T", "A1x Transit District", "special", "XA", ("2023-01-01", "0.375")),
            _j("B", "State B", "state", "XB", ("2023-01-01", "6.00")),
            _j("B1", "County B1", "county", "XB", ("2023-01-01", "0.50")),
            _j("B1m", "City B1m", "city", "XB", ("2023-01-01", "1.50")),
            _j("C", "State C", "state", "XC", ("2023-01-01", "5.00")),
            _j("C1", "County C1", "county", "XC", ("2023-01-01", "1.00")),
            _j("C1p", "City C1p", "city", "XC", ("2023-01-01", "0.75")),
            _j("C-R", "C1 Library District", "special", "XC", ("2023-01-01", "0.25"), ends="2026-10-01"),
            _j("D", "State D", "state", "XD", ("2023-01-01", "6.50")),
            _j("E", "State E", "state", "XE", ("2023-01-01", "4.50")),
            _j("E1", "County E1", "county", "XE", ("2023-01-01", "2.00")),
        ],
        "zip_ranges": [
            {"low": "00010-0000", "high": "00010-4999", "jurisdictions": ["A", "A1", "A1x", "A1x-T"]},
            {"low": "00010-5000", "high": "00010-9999", "jurisdictions": ["A", "A1"]},
            {"low": "00011-0000", "high": "00011-9999", "jurisdictions": ["A", "A2", "A2y"]},
            {"low": "00020-0000", "high": "00020-9999", "jurisdictions": ["B", "B1", "B1m"]},
            {"low": "00021-0000", "high": "00021-9999", "jurisdictions": ["B", "B1"]},
            {"low": "00030-0000", "high": "00030-9999", "jurisdictions": ["C", "C1", "C1p"]},
            {"low": "00031-0000", "high": "00031-9999", "jurisdictions": ["C", "C1", "C1p", "C-R"]},
            {"low": "00040-0000", "high": "00040-9999", "jurisdictions": ["D"]},
            {"low": "00050-0000", "high": "00050-9999", "jurisdictions": ["E", "E1"]},
        ],
        "states": {
            "XA": {
                "name": "State A", "sourcing": "origin", "rounding": "line", "shipping": "exempt_if_separate",
                "categories": {
                    "clothing": {"threshold": "110.00", "threshold_mode": "full"},
                    "grocery": {"exempt_levels": ["state"]},
                    "saas": {"taxable": False},
                },
                "nexus": {"sales_threshold": "100000", "txn_threshold": 200, "operator": "or", "basis": "gross",
                          "period": "previous_or_current_year", "register": "days_after", "register_days": 30},
                "filing": {"frequency": "monthly", "due_day": 20},
            },
            "XB": {
                "name": "State B", "sourcing": "destination", "rounding": "invoice", "shipping": "taxable",
                "categories": {
                    "clothing": {"threshold": "175.00", "threshold_mode": "excess"},
                    "grocery": {"taxable": False},
                    "digital": {"taxable": False},
                },
                "nexus": {"sales_threshold": "100000", "txn_threshold": 100, "operator": "and", "basis": "retail",
                          "include_marketplace": False, "period": "current_year", "register": "first_of_next_month"},
                "filing": {"frequency": "quarterly", "due_day": 20},
            },
            "XC": {
                "name": "State C", "sourcing": "hybrid", "rounding": "line", "shipping": "proportional",
                "categories": {"grocery": {"rates": {"state": "1.50"}}, "saas": {"taxable": False}},
                "nexus": {"sales_threshold": "70000", "operator": "or", "basis": "gross", "include_marketplace": True,
                          "period": "rolling_12_months", "register": "first_of_next_quarter"},
                "filing": {"frequency": "monthly", "due_day": 20},
            },
            "XD": {
                "name": "State D", "sourcing": "destination", "rounding": "invoice", "shipping": "exempt",
                "nexus": {"sales_threshold": "100000", "txn_threshold": 200, "operator": "or", "basis": "gross",
                          "include_marketplace": False, "period": "previous_four_quarters", "register": "days_after",
                          "register_days": 60},
                "filing": {"frequency": "quarterly", "due_day": 31},
            },
            "XE": {
                "name": "State E", "sourcing": "destination", "rounding": "line", "shipping": "taxable",
                "categories": {"grocery": {"taxable": False}},
                "nexus": {"sales_threshold": "25000", "basis": "taxable", "period": "previous_year",
                          "trigger_on": "exceed", "register": "days_after", "register_days": 90},
                "filing": {"frequency": "annual", "due_day": 31},
            },
        },
        "seller": {
            "name": "Synthetic Supply Co. (fictional)",
            "origin": "00010-1200",
            "registrations": {"XA": "2023-01-01", "XB": "2024-03-01"},
        },
        "customers": [{"id": f"C{i:02d}", "name": f"Customer {i:02d} (fictional)"} for i in range(1, 41)],
        "certificates": [
            {"id": "CERT-001", "customer": "C03", "state": "XA", "reason": "resale", "issued": "2023-06-01", "expires": "2027-06-30"},
            {"id": "CERT-002", "customer": "C07", "state": "XB", "reason": "nonprofit", "issued": "2024-01-01", "expires": "2025-12-31"},
            {"id": "CERT-003", "customer": "C11", "state": "XA", "reason": "government", "issued": "2025-02-01"},
            {"id": "CERT-004", "customer": "C15", "state": "XC", "reason": "resale", "issued": "2026-01-15", "expires": "2026-12-31"},
            {"id": "CERT-005", "customer": "C23", "state": "XB", "reason": "resale", "issued": "2024-05-01", "expires": "2027-04-30"},
        ],
    }


CATALOG = [
    ("TEE-01", "clothing", "18.00"), ("JACKET-01", "clothing", "189.00"), ("BOOTS-01", "clothing", "129.00"),
    ("MUG-01", "general", "14.50"), ("LAMP-01", "general", "64.99"), ("DESK-01", "general", "249.00"),
    ("SNACK-01", "grocery", "6.25"), ("COFFEE-01", "grocery", "12.80"),
    ("EBOOK-01", "digital", "9.99"), ("FONT-01", "digital", "39.00"),
    ("APP-SUB-01", "saas", "29.00"),
]

ZIPS = {
    "XA": ["00010-0420", "00010-6100", "00011-2300"],
    "XB": ["00020-1000", "00021-4400"],
    "XC": ["00030-0500", "00031-7000"],
    "XD": ["00040-1234"],
    "XE": ["00050-0001"],
}

EXEMPT_CUSTOMERS = {"C03": "XA", "C07": "XB", "C11": "XA", "C15": "XC", "C19": "XD", "C23": "XB"}


def _monthly_volume(state: str, month_index: int) -> int:
    """Invoices per month; month_index 0 is 2024-01. XC grows so it crosses its threshold in 2026."""
    if state == "XA":
        return 32
    if state == "XB":
        return 22
    if state == "XC":
        return 4 + month_index
    if state == "XD":
        return 22
    return 4


def demo_invoices_dicts(start: date = date(2024, 1, 1), end: date = date(2026, 11, 30), seed: int = 2026) -> list[dict]:
    rng = random.Random(seed)
    invoices: list[dict] = []
    n = 0
    month = date(start.year, start.month, 1)
    mi = 0
    while month <= end:
        days = ((month.replace(day=28) + timedelta(days=4)).replace(day=1) - month).days
        for state in ("XA", "XB", "XC", "XD", "XE"):
            for _ in range(_monthly_volume(state, mi)):
                d = month + timedelta(days=rng.randrange(days))
                if d > end:
                    continue
                n += 1
                cust = f"C{rng.randint(1, 40):02d}"
                if cust in EXEMPT_CUSTOMERS and EXEMPT_CUSTOMERS[cust] != state:
                    cust = "C01"
                lines = []
                for _ in range(rng.choice((1, 1, 2, 2, 3))):
                    sku, cat, price = rng.choice(CATALOG)
                    lines.append({"sku": sku, "category": cat, "qty": str(rng.choice((1, 1, 1, 2, 3))), "unit_price": price})
                inv = {
                    "id": f"INV-{n:05d}",
                    "date": d.isoformat(),
                    "customer": cust,
                    "ship_to": rng.choice(ZIPS[state]),
                    "lines": lines,
                    "shipping": rng.choice(("0.00", "5.99", "9.50", "12.00")),
                    "shipping_separate": rng.random() > 0.15,
                    "channel": "marketplace" if rng.random() < (0.3 if state in ("XC", "XD") else 0.1) else "direct",
                }
                if cust in EXEMPT_CUSTOMERS:
                    inv["claim_exempt"] = True
                invoices.append(inv)
                if rng.random() < 0.03:
                    rd = d + timedelta(days=rng.randint(3, 25))
                    if rd <= end:
                        n += 1
                        first = lines[0]
                        invoices.append({
                            "id": f"RET-{n:05d}", "date": rd.isoformat(), "customer": cust, "ship_to": inv["ship_to"],
                            "lines": [{**first, "qty": "1"}], "channel": inv["channel"],
                            "claim_exempt": inv.get("claim_exempt", False), "kind": "return",
                            "original_id": inv["id"], "original_date": inv["date"],
                        })
        month = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
        mi += 1
    invoices.sort(key=lambda i: (i["date"], i["id"]))
    return invoices


def demo_rules() -> Ruleset:
    return rules_from_dict(demo_rules_dict())


def demo_invoices() -> list[Invoice]:
    return [invoice_from_dict(i) for i in demo_invoices_dicts()]


def demo_as_of() -> date:
    return date(2026, 11, 30)


__all__ = ["NOTICE", "demo_as_of", "demo_invoices", "demo_invoices_dicts", "demo_rules", "demo_rules_dict"]
