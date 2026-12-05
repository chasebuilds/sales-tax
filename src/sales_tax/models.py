"""Plain data classes for rate tables, rules, sellers, certificates and invoices."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from .money import ZERO

LEVELS = ("state", "county", "city", "special")
SOURCING = ("destination", "origin", "hybrid")
ROUNDING = ("line", "invoice")
SHIPPING = ("taxable", "exempt", "exempt_if_separate", "proportional")
CATEGORIES = ("general", "clothing", "grocery", "digital", "saas")
PERIODS = (
    "previous_or_current_year",
    "previous_year",
    "current_year",
    "rolling_12_months",
    "previous_four_quarters",
)
BASES = ("gross", "retail", "taxable")
REGISTER_RULES = ("same_day", "days_after", "first_of_next_month", "first_of_next_quarter")
FREQUENCIES = ("monthly", "quarterly", "annual")


@dataclass(frozen=True)
class RateEntry:
    start: date
    rate: Decimal  # percent, e.g. Decimal("4.00") means 4%


@dataclass(frozen=True)
class Jurisdiction:
    id: str
    name: str
    level: str
    state: str
    rates: tuple[RateEntry, ...]
    ends: date | None = None

    def rate_on(self, on: date) -> Decimal | None:
        """Rate in effect on a date, or None when the jurisdiction is not active yet or has ended."""
        if self.ends is not None and on >= self.ends:
            return None
        live = [r for r in self.rates if r.start <= on]
        return max(live, key=lambda r: r.start).rate if live else None


@dataclass(frozen=True)
class ZipRange:
    low: int  # nine-digit ZIP+4 as an integer, inclusive
    high: int
    jurisdictions: tuple[str, ...]


@dataclass(frozen=True)
class CategoryRule:
    taxable: bool = True
    exempt_levels: frozenset[str] = frozenset()
    rate_overrides: tuple[tuple[str, Decimal], ...] = ()  # (level, percent)
    threshold: Decimal | None = None  # per-item price threshold (clothing style)
    threshold_mode: str = "full"  # full: item at or under threshold exempt; excess: tax only the part over
    threshold_levels: frozenset[str] | None = None  # None means every level

    def override_for(self, level: str) -> Decimal | None:
        for lvl, rate in self.rate_overrides:
            if lvl == level:
                return rate
        return None


@dataclass(frozen=True)
class NexusRule:
    sales_threshold: Decimal | None = None
    txn_threshold: int | None = None
    operator: str = "or"  # or / and
    basis: str = "gross"  # gross / retail / taxable
    include_marketplace: bool = True
    period: str = "previous_or_current_year"
    trigger_on: str = "meet"  # meet (>=) / exceed (>)
    register: str = "days_after"
    register_days: int = 30
    warn_pct: Decimal = Decimal("80")


@dataclass(frozen=True)
class FilingRule:
    frequency: str = "monthly"
    due_day: int = 20
    due_month_offset: int = 1  # months after the period ends
    holidays: str = "us_federal"  # us_federal / none
    extra_holidays: tuple[date, ...] = ()


@dataclass(frozen=True)
class StateRules:
    code: str
    name: str = ""
    sourcing: str = "destination"
    rounding: str = "line"
    shipping: str = "taxable"
    categories: dict[str, CategoryRule] = field(default_factory=dict)
    nexus: NexusRule | None = None
    filing: FilingRule | None = None

    def category(self, name: str) -> CategoryRule:
        return self.categories.get(name) or self.categories.get("general") or CategoryRule()


@dataclass(frozen=True)
class Seller:
    name: str
    origin: str  # ZIP+4 of the default ship-from location
    registrations: dict[str, date] = field(default_factory=dict)
    collect_only_registered: bool = True

    def registered_on(self, state: str, on: date) -> bool:
        start = self.registrations.get(state)
        return start is not None and start <= on


@dataclass(frozen=True)
class Customer:
    id: str
    name: str


@dataclass(frozen=True)
class Certificate:
    id: str
    customer: str
    state: str
    reason: str
    issued: date
    expires: date | None = None


@dataclass(frozen=True)
class Line:
    sku: str
    category: str
    qty: Decimal
    unit_price: Decimal

    @property
    def amount(self) -> Decimal:
        return self.qty * self.unit_price


@dataclass(frozen=True)
class Invoice:
    id: str
    date: date
    customer: str
    ship_to: str
    lines: tuple[Line, ...]
    ship_from: str | None = None
    shipping: Decimal = ZERO
    shipping_separate: bool = True
    channel: str = "direct"  # direct / marketplace
    claim_exempt: bool = False
    kind: str = "sale"  # sale / return
    original_id: str | None = None
    original_date: date | None = None

    @property
    def subtotal(self) -> Decimal:
        return sum((ln.amount for ln in self.lines), ZERO)


@dataclass
class Ruleset:
    jurisdictions: dict[str, Jurisdiction]
    zip_ranges: list[ZipRange]
    states: dict[str, StateRules]
    seller: Seller
    customers: dict[str, Customer] = field(default_factory=dict)
    certificates: list[Certificate] = field(default_factory=list)
    meta: dict = field(default_factory=dict)

    def state_rules(self, code: str) -> StateRules:
        return self.states.get(code) or StateRules(code=code, name=code)
