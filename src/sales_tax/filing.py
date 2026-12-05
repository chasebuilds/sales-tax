"""Filing calendar (frequency, due day, weekend and holiday roll forward) and return worksheets."""

from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from .calc import NOT_REGISTERED, InvoiceResult
from .models import FilingRule, Jurisdiction, Ruleset
from .money import ZERO
from .nexus import add_months


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    d = date(year, month, 1)
    d += timedelta(days=(weekday - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def _last_weekday(year: int, month: int, weekday: int) -> date:
    d = date(year, month, calendar.monthrange(year, month)[1])
    return d - timedelta(days=(d.weekday() - weekday) % 7)


def _observed(d: date) -> date:
    if d.weekday() == 5:
        return d - timedelta(days=1)
    if d.weekday() == 6:
        return d + timedelta(days=1)
    return d


def us_federal_holidays(year: int) -> set[date]:
    """US federal holidays as observed (Saturday moves to Friday, Sunday to Monday)."""
    out: set[date] = set()
    for y in (year, year + 1):
        fixed = [date(y, 1, 1), date(y, 6, 19), date(y, 7, 4), date(y, 11, 11), date(y, 12, 25)]
        floating = [
            _nth_weekday(y, 1, 0, 3),  # Martin Luther King Jr. Day
            _nth_weekday(y, 2, 0, 3),  # Washington's Birthday
            _last_weekday(y, 5, 0),  # Memorial Day
            _nth_weekday(y, 9, 0, 1),  # Labor Day
            _nth_weekday(y, 10, 0, 2),  # Columbus Day
            _nth_weekday(y, 11, 3, 4),  # Thanksgiving
        ]
        out.update(_observed(d) for d in fixed)
        out.update(floating)
    return {d for d in out if d.year == year}


def holidays_for(rule: FilingRule, year: int) -> set[date]:
    base = us_federal_holidays(year) if rule.holidays == "us_federal" else set()
    return base | {d for d in rule.extra_holidays if d.year == year}


def roll_forward(d: date, holidays: set[date]) -> date:
    while d.weekday() >= 5 or d in holidays:
        d += timedelta(days=1)
    return d


@dataclass(frozen=True)
class FilingPeriod:
    state: str
    frequency: str
    start: date
    end: date
    nominal_due: date
    due: date

    @property
    def rolled(self) -> bool:
        return self.due != self.nominal_due

    @property
    def label(self) -> str:
        if self.frequency == "monthly":
            return self.start.strftime("%Y-%m")
        if self.frequency == "quarterly":
            return f"{self.start.year}-Q{(self.start.month - 1) // 3 + 1}"
        return str(self.start.year)


def due_date(rule: FilingRule, period_end: date) -> tuple[date, date]:
    target = add_months(date(period_end.year, period_end.month, 1), rule.due_month_offset)
    nominal = date(target.year, target.month, min(rule.due_day, calendar.monthrange(target.year, target.month)[1]))
    hol = holidays_for(rule, nominal.year) | holidays_for(rule, nominal.year + 1)
    return nominal, roll_forward(nominal, hol)


def periods(state: str, rule: FilingRule, start: date, end: date) -> list[FilingPeriod]:
    """Every filing period that overlaps [start, end]."""
    step = {"monthly": 1, "quarterly": 3, "annual": 12}[rule.frequency]
    if rule.frequency == "monthly":
        cur = date(start.year, start.month, 1)
    elif rule.frequency == "quarterly":
        cur = date(start.year, 3 * ((start.month - 1) // 3) + 1, 1)
    else:
        cur = date(start.year, 1, 1)
    out = []
    while cur <= end:
        nxt = add_months(cur, step)
        pend = nxt - timedelta(days=1)
        nominal, due = due_date(rule, pend)
        out.append(FilingPeriod(state, rule.frequency, cur, pend, nominal, due))
        cur = nxt
    return out


def filing_calendar(rules: Ruleset, start: date, end: date) -> list[FilingPeriod]:
    """Periods for every registered state that has a filing rule, from its registration date on."""
    out: list[FilingPeriod] = []
    for code, since in rules.seller.registrations.items():
        sr = rules.states.get(code)
        if not sr or not sr.filing or since > end:
            continue
        out.extend(periods(code, sr.filing, max(start, since), end))
    return sorted(out, key=lambda p: (p.due, p.state))


@dataclass
class WorksheetRow:
    jurisdiction: Jurisdiction
    base: Decimal = ZERO
    tax: Decimal = ZERO


@dataclass
class Worksheet:
    state: str
    start: date
    end: date
    invoices: int = 0
    gross_sales: Decimal = ZERO
    returns: Decimal = ZERO
    marketplace_sales: Decimal = ZERO
    exempt_sales: Decimal = ZERO
    unregistered_sales: Decimal = ZERO
    taxable_sales: Decimal = ZERO
    rows: dict[str, WorksheetRow] = field(default_factory=dict)
    cert_issues: list[str] = field(default_factory=list)

    @property
    def tax_total(self) -> Decimal:
        return sum((r.tax for r in self.rows.values()), ZERO)

    @property
    def nontaxable_sales(self) -> Decimal:
        net = self.gross_sales + self.returns
        return net - self.marketplace_sales - self.exempt_sales - self.unregistered_sales - self.taxable_sales


def worksheet(results: list[InvoiceResult], state: str, start: date, end: date) -> Worksheet:
    """Totals for one state and period. Returns land in the period of the return date."""
    ws = Worksheet(state, start, end)
    for r in results:
        if r.state != state or not (start <= r.invoice.date <= end):
            continue
        ws.invoices += 1
        amount = r.subtotal + r.shipping_amount
        if r.is_return:
            ws.returns += amount
        else:
            ws.gross_sales += amount
        if r.marketplace:
            ws.marketplace_sales += amount
        elif r.exempt:
            ws.exempt_sales += amount
        elif NOT_REGISTERED in r.flags:
            ws.unregistered_sales += amount
        if r.collected:
            ws.taxable_sales += r.taxable_amount
        if any(f.startswith("CERT_") for f in r.flags):
            ws.cert_issues.append(r.invoice.id)
        for jid, t in r.totals.items():
            row = ws.rows.setdefault(jid, WorksheetRow(t.jurisdiction))
            row.base += t.base
            row.tax += t.tax
    return ws
