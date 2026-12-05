"""Economic nexus tracker: thresholds, measurement periods, trigger dates and registration due dates."""

from __future__ import annotations

import calendar
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from .calc import InvoiceResult
from .models import NexusRule, Ruleset
from .money import HUNDRED, ZERO

REGISTERED = "registered"
NEXUS = "nexus"
APPROACHING = "approaching"
BELOW = "below"
NO_RULE = "no_rule"


@dataclass(frozen=True)
class NexusSale:
    date: date
    state: str
    amount: Decimal  # sale total before tax (items plus shipping)
    taxable_amount: Decimal = ZERO
    retail: bool = True  # False for sales for resale
    marketplace: bool = False


def sales_from_results(results: list[InvoiceResult]) -> list[NexusSale]:
    """Turn calculated invoices into nexus sales. Returns are left out (thresholds count sales)."""
    return [
        NexusSale(
            date=r.invoice.date,
            state=r.state,
            amount=r.subtotal + r.shipping_amount,
            taxable_amount=r.taxable_amount,
            retail=not r.resale,
            marketplace=r.marketplace,
        )
        for r in results
        if not r.is_return
    ]


def add_months(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def quarter_start(d: date) -> date:
    return date(d.year, 3 * ((d.month - 1) // 3) + 1, 1)


def windows(period: str, on: date) -> list[tuple[date, date]]:
    """Measurement window(s) that apply when testing on a date (inclusive bounds)."""
    if period == "current_year":
        return [(date(on.year, 1, 1), on)]
    if period == "previous_year":
        return [(date(on.year - 1, 1, 1), date(on.year - 1, 12, 31))]
    if period == "previous_or_current_year":
        return windows("previous_year", on) + windows("current_year", on)
    if period == "rolling_12_months":
        return [(add_months(on, -12) + timedelta(days=1), on)]
    if period == "previous_four_quarters":
        qs = quarter_start(on)
        return [(add_months(qs, -12), qs - timedelta(days=1))]
    raise ValueError(f"unknown period {period!r}")


def register_by(rule: NexusRule, triggered: date) -> date:
    if rule.register == "same_day":
        return triggered
    if rule.register == "days_after":
        return triggered + timedelta(days=rule.register_days)
    if rule.register == "first_of_next_month":
        return add_months(date(triggered.year, triggered.month, 1), 1)
    if rule.register == "first_of_next_quarter":
        return add_months(quarter_start(triggered), 3)
    raise ValueError(f"unknown register rule {rule.register!r}")


class _Series:
    """Prefix sums over one state's counted sales for fast window totals."""

    def __init__(self, sales: list[NexusSale], rule: NexusRule):
        kept = [s for s in sales if rule.include_marketplace or not s.marketplace]
        if rule.basis == "retail":
            kept = [s for s in kept if s.retail]
        elif rule.basis == "taxable":
            kept = [s for s in kept if s.taxable_amount > 0]
        kept.sort(key=lambda s: s.date)
        self.dates = [s.date for s in kept]
        self.cum = [ZERO]
        for s in kept:
            self.cum.append(self.cum[-1] + (s.taxable_amount if rule.basis == "taxable" else s.amount))

    def total(self, start: date, end: date) -> tuple[Decimal, int]:
        i, k = bisect_left(self.dates, start), bisect_right(self.dates, end)
        return self.cum[k] - self.cum[i], k - i


def _hit(value: Decimal | int, threshold: Decimal | int | None, trigger_on: str) -> bool | None:
    if threshold is None:
        return None
    return value > threshold if trigger_on == "exceed" else value >= threshold


def meets(rule: NexusRule, dollars: Decimal, count: int) -> bool:
    hits = (_hit(dollars, rule.sales_threshold, rule.trigger_on), _hit(count, rule.txn_threshold, rule.trigger_on))
    tests = [t for t in hits if t is not None]
    return all(tests) if rule.operator == "and" else any(tests)


def percent_of(rule: NexusRule, dollars: Decimal, count: int) -> tuple[Decimal | None, Decimal | None, Decimal]:
    pd = None if not rule.sales_threshold else dollars / rule.sales_threshold * HUNDRED
    pc = None if not rule.txn_threshold else Decimal(count) / Decimal(rule.txn_threshold) * HUNDRED
    parts = [p for p in (pd, pc) if p is not None]
    combined = min(parts) if rule.operator == "and" else max(parts)
    return pd, pc, combined


def first_trigger(rule: NexusRule, sales: list[NexusSale], as_of: date) -> tuple[date, date, date] | None:
    """First date on which the test is met, with the window that met it. None if never met by as_of."""
    series = _Series(sales, rule)
    if not series.dates:
        return None
    first = series.dates[0]
    candidates = {d for d in series.dates if d <= as_of}
    for year in range(first.year, as_of.year + 1):
        for month in (1, 4, 7, 10):
            d = date(year, month, 1)
            if first <= d <= as_of:
                candidates.add(d)
    for d in sorted(candidates):
        for start, end in windows(rule.period, d):
            dollars, count = series.total(start, end)
            if meets(rule, dollars, count):
                return d, start, end
    return None


@dataclass(frozen=True)
class NexusStatus:
    state: str
    name: str
    rule: NexusRule | None
    as_of: date
    window: tuple[date, date] | None
    dollars: Decimal
    count: int
    pct_dollars: Decimal | None
    pct_count: Decimal | None
    pct: Decimal
    triggered_on: date | None
    trigger_window: tuple[date, date] | None
    register_by: date | None
    registered_since: date | None
    status: str


def evaluate(state: str, rule: NexusRule | None, sales: list[NexusSale], as_of: date, name: str = "",
             registered_since: date | None = None) -> NexusStatus:
    mine = [s for s in sales if s.state == state and s.date <= as_of]
    reg = registered_since if registered_since and registered_since <= as_of else None
    if rule is None:
        total = sum((s.amount for s in mine), ZERO)
        return NexusStatus(state, name or state, None, as_of, None, total, len(mine), None, None, ZERO,
                           None, None, None, reg, REGISTERED if reg else NO_RULE)
    series = _Series(mine, rule)
    best: tuple[Decimal, tuple[date, date], Decimal, int] | None = None
    for start, end in windows(rule.period, as_of):
        dollars, count = series.total(start, end)
        combined = percent_of(rule, dollars, count)[2]
        if best is None or combined > best[0]:
            best = (combined, (start, end), dollars, count)
    assert best is not None
    _, window, dollars, count = best
    pd, pc, combined = percent_of(rule, dollars, count)
    trig = first_trigger(rule, mine, as_of)
    if reg:
        status = REGISTERED
    elif trig:
        status = NEXUS
    elif combined >= rule.warn_pct:
        status = APPROACHING
    else:
        status = BELOW
    return NexusStatus(
        state=state, name=name or state, rule=rule, as_of=as_of, window=window, dollars=dollars, count=count,
        pct_dollars=pd, pct_count=pc, pct=combined,
        triggered_on=trig[0] if trig else None,
        trigger_window=(trig[1], trig[2]) if trig else None,
        register_by=register_by(rule, trig[0]) if trig else None,
        registered_since=reg, status=status,
    )


ORDER = {NEXUS: 0, APPROACHING: 1, REGISTERED: 2, BELOW: 3, NO_RULE: 4}


def dashboard(rules: Ruleset, sales: list[NexusSale], as_of: date) -> list[NexusStatus]:
    """One status per state that has a rule, a registration or a sale; most urgent first."""
    codes = set(rules.states) | set(rules.seller.registrations) | {s.state for s in sales}
    out = []
    for code in codes:
        sr = rules.states.get(code)
        out.append(evaluate(code, sr.nexus if sr else None, sales, as_of, sr.name if sr else code,
                            rules.seller.registrations.get(code)))
    return sorted(out, key=lambda s: (ORDER[s.status], -s.pct, s.state))
