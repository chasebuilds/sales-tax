"""Load rule tables and sales from JSON (rules) and JSON or CSV (sales), with validation."""

from __future__ import annotations

import csv
import json
from datetime import date
from itertools import pairwise
from pathlib import Path

from .models import (
    BASES,
    CATEGORIES,
    FREQUENCIES,
    LEVELS,
    PERIODS,
    REGISTER_RULES,
    ROUNDING,
    SHIPPING,
    SOURCING,
    CategoryRule,
    Certificate,
    Customer,
    FilingRule,
    Invoice,
    Jurisdiction,
    Line,
    NexusRule,
    RateEntry,
    Ruleset,
    Seller,
    StateRules,
    ZipRange,
)
from .money import to_decimal


class RulesError(ValueError):
    """Raised when a rule table or sales file is malformed."""


def parse_date(value: object, field: str = "date") -> date:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError as exc:
        raise RulesError(f"{field}: not an ISO date: {value!r}") from exc


def opt_date(value: object, field: str) -> date | None:
    return None if value in (None, "") else parse_date(value, field)


def parse_zip(value: str) -> tuple[int, bool]:
    """Return (nine-digit integer, has_plus4). '00012' -> (120000, False); '00012-3456' -> (123456, True)."""
    s = str(value).strip().replace(" ", "")
    if "-" in s:
        five, four = s.split("-", 1)
    elif len(s) == 9:
        five, four = s[:5], s[5:]
    else:
        five, four = s, ""
    if len(five) != 5 or not five.isdigit() or (four and (len(four) != 4 or not four.isdigit())):
        raise RulesError(f"bad ZIP or ZIP+4: {value!r}")
    return int(five) * 10000 + (int(four) if four else 0), bool(four)


def _choice(value: object, allowed: tuple[str, ...], field: str) -> str:
    if value not in allowed:
        raise RulesError(f"{field}: {value!r} is not one of {', '.join(allowed)}")
    return str(value)


def _levels(values: object, field: str) -> frozenset[str]:
    out = frozenset(values or ())
    bad = out - set(LEVELS)
    if bad:
        raise RulesError(f"{field}: unknown level(s) {sorted(bad)}")
    return out


def _category(name: str, raw: dict, where: str) -> CategoryRule:
    if name not in CATEGORIES:
        raise RulesError(f"{where}: unknown category {name!r} (known: {', '.join(CATEGORIES)})")
    overrides = tuple(
        (_choice(lvl, LEVELS, f"{where}.rates"), to_decimal(rate, f"{where}.rates.{lvl}"))
        for lvl, rate in (raw.get("rates") or {}).items()
    )
    threshold = raw.get("threshold")
    tl = raw.get("threshold_levels")
    return CategoryRule(
        taxable=bool(raw.get("taxable", True)),
        exempt_levels=_levels(raw.get("exempt_levels"), f"{where}.exempt_levels"),
        rate_overrides=overrides,
        threshold=None if threshold is None else to_decimal(threshold, f"{where}.threshold"),
        threshold_mode=_choice(raw.get("threshold_mode", "full"), ("full", "excess"), f"{where}.threshold_mode"),
        threshold_levels=None if tl is None else _levels(tl, f"{where}.threshold_levels"),
    )


def _nexus(raw: dict, where: str) -> NexusRule:
    st = raw.get("sales_threshold")
    tt = raw.get("txn_threshold")
    if st is None and tt is None:
        raise RulesError(f"{where}: needs sales_threshold and/or txn_threshold")
    return NexusRule(
        sales_threshold=None if st is None else to_decimal(st, f"{where}.sales_threshold"),
        txn_threshold=None if tt is None else int(tt),
        operator=_choice(raw.get("operator", "or"), ("or", "and"), f"{where}.operator"),
        basis=_choice(raw.get("basis", "gross"), BASES, f"{where}.basis"),
        include_marketplace=bool(raw.get("include_marketplace", True)),
        period=_choice(raw.get("period", "previous_or_current_year"), PERIODS, f"{where}.period"),
        trigger_on=_choice(raw.get("trigger_on", "meet"), ("meet", "exceed"), f"{where}.trigger_on"),
        register=_choice(raw.get("register", "days_after"), REGISTER_RULES, f"{where}.register"),
        register_days=int(raw.get("register_days", 30)),
        warn_pct=to_decimal(raw.get("warn_pct", "80"), f"{where}.warn_pct"),
    )


def _filing(raw: dict, where: str) -> FilingRule:
    due_day = int(raw.get("due_day", 20))
    if not 1 <= due_day <= 31:
        raise RulesError(f"{where}.due_day must be 1..31")
    return FilingRule(
        frequency=_choice(raw.get("frequency", "monthly"), FREQUENCIES, f"{where}.frequency"),
        due_day=due_day,
        due_month_offset=int(raw.get("due_month_offset", 1)),
        holidays=_choice(raw.get("holidays", "us_federal"), ("us_federal", "none"), f"{where}.holidays"),
        extra_holidays=tuple(parse_date(d, f"{where}.extra_holidays") for d in raw.get("extra_holidays", [])),
    )


def rules_from_dict(data: dict) -> Ruleset:
    jurisdictions: dict[str, Jurisdiction] = {}
    for i, j in enumerate(data.get("jurisdictions", [])):
        where = f"jurisdictions[{i}]"
        if j["id"] in jurisdictions:
            raise RulesError(f"{where}: duplicate id {j['id']!r}")
        rates = tuple(
            sorted(
                (RateEntry(parse_date(r["from"], f"{where}.rates"), to_decimal(r["rate"], f"{where}.rate"))
                 for r in j.get("rates", [])),
                key=lambda r: r.start,
            )
        )
        if not rates:
            raise RulesError(f"{where}: needs at least one rate entry")
        jurisdictions[j["id"]] = Jurisdiction(
            id=j["id"],
            name=j.get("name", j["id"]),
            level=_choice(j.get("level"), LEVELS, f"{where}.level"),
            state=j["state"],
            rates=rates,
            ends=opt_date(j.get("ends"), f"{where}.ends"),
        )

    ranges: list[ZipRange] = []
    for i, z in enumerate(data.get("zip_ranges", [])):
        where = f"zip_ranges[{i}]"
        low, _ = parse_zip(z["low"])
        high, high4 = parse_zip(z["high"])
        if not high4:
            high += 9999
        if high < low:
            raise RulesError(f"{where}: high is below low")
        ids = tuple(z["jurisdictions"])
        for jid in ids:
            if jid not in jurisdictions:
                raise RulesError(f"{where}: unknown jurisdiction {jid!r}")
        levels = [jurisdictions[jid].level for jid in ids]
        if levels.count("state") != 1:
            raise RulesError(f"{where}: needs exactly one state-level jurisdiction")
        if len({jurisdictions[jid].state for jid in ids}) != 1:
            raise RulesError(f"{where}: jurisdictions from more than one state")
        ranges.append(ZipRange(low, high, ids))
    ranges.sort(key=lambda r: r.low)
    for a, b in pairwise(ranges):
        if b.low <= a.high:
            raise RulesError(f"zip_ranges overlap at {b.low:09d}")

    states: dict[str, StateRules] = {}
    for code, s in (data.get("states") or {}).items():
        where = f"states.{code}"
        cats = {name: _category(name, raw, f"{where}.categories.{name}") for name, raw in (s.get("categories") or {}).items()}
        states[code] = StateRules(
            code=code,
            name=s.get("name", code),
            sourcing=_choice(s.get("sourcing", "destination"), SOURCING, f"{where}.sourcing"),
            rounding=_choice(s.get("rounding", "line"), ROUNDING, f"{where}.rounding"),
            shipping=_choice(s.get("shipping", "taxable"), SHIPPING, f"{where}.shipping"),
            categories=cats,
            nexus=_nexus(s["nexus"], f"{where}.nexus") if s.get("nexus") else None,
            filing=_filing(s["filing"], f"{where}.filing") if s.get("filing") else None,
        )

    sraw = data.get("seller") or {}
    if "origin" not in sraw:
        raise RulesError("seller.origin (ZIP+4 of the ship-from location) is required")
    parse_zip(sraw["origin"])
    seller = Seller(
        name=sraw.get("name", "Seller"),
        origin=sraw["origin"],
        registrations={k: parse_date(v, f"seller.registrations.{k}") for k, v in (sraw.get("registrations") or {}).items()},
        collect_only_registered=bool(sraw.get("collect_only_registered", True)),
    )
    customers = {c["id"]: Customer(c["id"], c.get("name", c["id"])) for c in data.get("customers", [])}
    certs = [
        Certificate(
            id=c["id"],
            customer=c["customer"],
            state=c["state"],
            reason=c.get("reason", "unspecified"),
            issued=parse_date(c["issued"], f"certificates.{c['id']}.issued"),
            expires=opt_date(c.get("expires"), f"certificates.{c['id']}.expires"),
        )
        for c in data.get("certificates", [])
    ]
    return Ruleset(jurisdictions, ranges, states, seller, customers, certs, dict(data.get("meta") or {}))


def _bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "y")


def invoice_from_dict(raw: dict) -> Invoice:
    iid = raw["id"]
    lines = tuple(
        Line(
            sku=str(ln.get("sku", "")),
            category=_choice(ln.get("category", "general"), CATEGORIES, f"invoice {iid} category"),
            qty=to_decimal(ln.get("qty", 1), f"invoice {iid} qty"),
            unit_price=to_decimal(ln["unit_price"], f"invoice {iid} unit_price"),
        )
        for ln in raw.get("lines", [])
    )
    if not lines:
        raise RulesError(f"invoice {iid}: no lines")
    for ln in lines:
        if ln.qty <= 0 or ln.unit_price < 0:
            raise RulesError(f"invoice {iid}: qty must be positive and price non-negative (use kind=return for returns)")
    return Invoice(
        id=iid,
        date=parse_date(raw["date"], f"invoice {iid} date"),
        customer=str(raw.get("customer", "")),
        ship_to=str(raw["ship_to"]),
        lines=lines,
        ship_from=raw.get("ship_from") or None,
        shipping=to_decimal(raw.get("shipping", "0") or "0", f"invoice {iid} shipping"),
        shipping_separate=_bool(raw.get("shipping_separate", True)),
        channel=_choice(raw.get("channel", "direct") or "direct", ("direct", "marketplace"), f"invoice {iid} channel"),
        claim_exempt=_bool(raw.get("claim_exempt", False)),
        kind=_choice(raw.get("kind", "sale") or "sale", ("sale", "return"), f"invoice {iid} kind"),
        original_id=raw.get("original_id") or None,
        original_date=opt_date(raw.get("original_date"), f"invoice {iid} original_date"),
    )


CSV_COLUMNS = (
    "invoice_id", "date", "customer", "ship_to", "ship_from", "channel", "claim_exempt", "shipping",
    "shipping_separate", "kind", "original_id", "original_date", "sku", "category", "qty", "unit_price",
)


def invoices_from_csv_rows(rows: list[dict[str, str]]) -> list[Invoice]:
    """One row per line item; invoice-level columns are read from the first row of each invoice_id."""
    grouped: dict[str, dict] = {}
    for row in rows:
        iid = row["invoice_id"]
        inv = grouped.get(iid)
        if inv is None:
            inv = grouped[iid] = {
                "id": iid,
                **{k: row.get(k, "") for k in CSV_COLUMNS[1:12]},
                "lines": [],
            }
        inv["lines"].append({k: row.get(k, "") for k in ("sku", "category", "qty", "unit_price")})
    return [invoice_from_dict(v) for v in grouped.values()]


def load_rules(path: str | Path) -> Ruleset:
    return rules_from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


def load_sales(path: str | Path) -> list[Invoice]:
    p = Path(path)
    if p.suffix.lower() == ".csv":
        with p.open(newline="", encoding="utf-8") as fh:
            return invoices_from_csv_rows(list(csv.DictReader(fh)))
    data = json.loads(p.read_text(encoding="utf-8"))
    items = data["invoices"] if isinstance(data, dict) else data
    return [invoice_from_dict(i) for i in items]


def invoice_to_dict(inv: Invoice) -> dict:
    out: dict = {
        "id": inv.id,
        "date": inv.date.isoformat(),
        "customer": inv.customer,
        "ship_to": inv.ship_to,
        "lines": [
            {"sku": ln.sku, "category": ln.category, "qty": str(ln.qty), "unit_price": str(ln.unit_price)}
            for ln in inv.lines
        ],
    }
    if inv.ship_from:
        out["ship_from"] = inv.ship_from
    if inv.shipping:
        out["shipping"] = str(inv.shipping)
        out["shipping_separate"] = inv.shipping_separate
    if inv.channel != "direct":
        out["channel"] = inv.channel
    if inv.claim_exempt:
        out["claim_exempt"] = True
    if inv.kind != "sale":
        out["kind"] = inv.kind
        out["original_id"] = inv.original_id
        out["original_date"] = inv.original_date.isoformat() if inv.original_date else None
    return out


__all__ = [
    "RulesError",
    "invoice_from_dict",
    "invoice_to_dict",
    "invoices_from_csv_rows",
    "load_rules",
    "load_sales",
    "parse_date",
    "parse_zip",
    "rules_from_dict",
]
