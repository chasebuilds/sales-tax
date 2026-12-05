"""Per-line, per-jurisdiction tax calculation with sourcing, taxability, certificates and rounding."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from . import certs as certmod
from .jurisdictions import Locator
from .models import CategoryRule, Invoice, Jurisdiction, Ruleset, StateRules
from .money import HUNDRED, ZERO, round_cents

# Flags attached to an invoice result.
MARKETPLACE_COLLECTS = "MARKETPLACE_COLLECTS"
NOT_REGISTERED = "NOT_REGISTERED"
EXEMPT = "EXEMPT_CERT_VALID"
CERT_FLAGS = {
    certmod.EXPIRED: "CERT_EXPIRED",
    certmod.MISSING: "CERT_MISSING",
    certmod.NOT_YET_VALID: "CERT_NOT_YET_VALID",
}


@dataclass(frozen=True)
class JurTax:
    jurisdiction: Jurisdiction
    rate: Decimal
    base: Decimal
    raw: Decimal  # unrounded tax

    @property
    def tax(self) -> Decimal:
        return round_cents(self.raw)


@dataclass
class LineResult:
    sku: str
    category: str
    qty: Decimal
    unit_price: Decimal
    amount: Decimal
    taxes: list[JurTax] = field(default_factory=list)
    note: str = ""

    @property
    def taxable_base(self) -> Decimal:
        """Largest base across jurisdictions (a line can be exempt at one level and taxable at another)."""
        return max((t.base for t in self.taxes), key=abs, default=ZERO)

    @property
    def raw_tax(self) -> Decimal:
        return sum((t.raw for t in self.taxes), ZERO)


@dataclass(frozen=True)
class JurTotal:
    jurisdiction: Jurisdiction
    base: Decimal
    tax: Decimal


@dataclass
class InvoiceResult:
    invoice: Invoice
    state: str
    sourcing: str
    rounding: str
    tax_date: date
    jurisdictions: list[Jurisdiction]
    lines: list[LineResult]
    shipping: LineResult | None
    totals: dict[str, JurTotal]
    subtotal: Decimal
    shipping_amount: Decimal
    tax: Decimal
    flags: list[str]
    certificate: str | None
    collected: bool
    taxable_amount: Decimal  # taxable sales base (largest jurisdiction base), even when tax was not collected
    resale: bool  # exempt under a valid resale certificate (not a retail sale)

    @property
    def total(self) -> Decimal:
        return self.subtotal + self.shipping_amount + self.tax

    @property
    def is_return(self) -> bool:
        return self.invoice.kind == "return"

    @property
    def exempt(self) -> bool:
        return EXEMPT in self.flags

    @property
    def marketplace(self) -> bool:
        return self.invoice.channel == "marketplace"


def line_base(amount: Decimal, unit_price: Decimal, qty: Decimal, rule: CategoryRule, level: str, sign: int) -> Decimal:
    """Taxable base of a line for one jurisdiction level."""
    if not rule.taxable or level in rule.exempt_levels:
        return ZERO
    if rule.threshold is not None and (rule.threshold_levels is None or level in rule.threshold_levels):
        if rule.threshold_mode == "full":
            return ZERO if unit_price <= rule.threshold else amount
        return sign * qty * max(ZERO, unit_price - rule.threshold)
    return amount


def _choose_jurisdictions(loc: Locator, inv: Invoice, rules: Ruleset, on: date) -> tuple[str, str, list[Jurisdiction]]:
    dest = loc.lookup(inv.ship_to)
    dest_state = loc.state_of(dest)
    origin = loc.lookup(inv.ship_from or rules.seller.origin)
    intrastate = loc.state_of(origin) == dest_state
    sourcing = rules.state_rules(dest_state).sourcing
    dest_j = loc.jurisdictions(dest, on)
    if not intrastate or sourcing == "destination":
        return dest_state, "destination", dest_j
    origin_j = loc.jurisdictions(origin, on)
    if sourcing == "origin":
        return dest_state, "origin", origin_j
    # hybrid: state, county and city follow the origin, special districts follow the destination
    return dest_state, "hybrid", [j for j in origin_j if j.level != "special"] + [j for j in dest_j if j.level == "special"]


def _rate(j: Jurisdiction, rule: CategoryRule | None, on: date) -> Decimal:
    if rule is not None:
        override = rule.override_for(j.level)
        if override is not None:
            return override
    rate = j.rate_on(on)
    return rate if rate is not None else ZERO


def calculate(inv: Invoice, rules: Ruleset, locator: Locator | None = None) -> InvoiceResult:
    loc = locator or Locator(rules)
    sign = -1 if inv.kind == "return" else 1
    on = inv.original_date if (inv.kind == "return" and inv.original_date) else inv.date
    state, sourcing, jurs = _choose_jurisdictions(loc, inv, rules, on)
    srules: StateRules = rules.state_rules(state)

    lines: list[LineResult] = []
    for ln in inv.lines:
        rule = srules.category(ln.category)
        amount = sign * ln.amount
        lr = LineResult(ln.sku, ln.category, ln.qty, ln.unit_price, amount)
        for j in jurs:
            base = line_base(amount, ln.unit_price, ln.qty, rule, j.level, sign)
            rate = _rate(j, rule, on)
            lr.taxes.append(JurTax(j, rate, base, base * rate / HUNDRED))
        if not rule.taxable:
            lr.note = "exempt category"
        elif rule.threshold is not None and lr.taxable_base == ZERO:
            lr.note = "under per-item threshold"
        elif rule.threshold is not None and rule.threshold_mode == "excess":
            lr.note = "taxed on amount over threshold"
        lines.append(lr)

    subtotal = sum((lr.amount for lr in lines), ZERO)
    ship_amt = sign * inv.shipping if inv.shipping else ZERO
    shipping: LineResult | None = None
    if inv.shipping:
        shipping = LineResult("SHIPPING", "shipping", Decimal(1), inv.shipping, ship_amt)
        mode = srules.shipping
        for j in jurs:
            if mode == "taxable" or (mode == "exempt_if_separate" and not inv.shipping_separate):
                base = ship_amt
            elif mode == "proportional" and subtotal:
                items_base = sum((t.base for lr in lines for t in lr.taxes if t.jurisdiction.id == j.id), ZERO)
                base = ship_amt * items_base / subtotal
            else:
                base = ZERO
            rate = _rate(j, None, on)
            shipping.taxes.append(JurTax(j, rate, base, base * rate / HUNDRED))
        shipping.note = {
            "taxable": "shipping taxable",
            "exempt": "shipping exempt",
            "exempt_if_separate": "exempt when separately stated" if inv.shipping_separate else "bundled, taxable",
            "proportional": "taxable in proportion to taxable items",
        }[mode]

    all_lines = lines + ([shipping] if shipping else [])
    taxable_amount = sum((lr.taxable_base for lr in all_lines), ZERO)

    flags: list[str] = []
    cert_id: str | None = None
    resale = False
    collected = True
    if inv.channel == "marketplace":
        flags.append(MARKETPLACE_COLLECTS)
        collected = False
    elif rules.seller.collect_only_registered and not rules.seller.registered_on(state, on):
        flags.append(NOT_REGISTERED)
        collected = False
    if inv.claim_exempt:
        chk = certmod.check(rules.certificates, inv.customer, state, on)
        cert_id = chk.certificate.id if chk.certificate else None
        if chk.valid:
            flags.append(EXEMPT)
            collected = False
            taxable_amount = ZERO
            resale = chk.certificate is not None and chk.certificate.reason.lower() == "resale"
        else:
            flags.append(CERT_FLAGS[chk.status])

    totals: dict[str, JurTotal] = {}
    if collected:
        for j in jurs:
            pairs = [t for lr in all_lines for t in lr.taxes if t.jurisdiction.id == j.id]
            base = sum((t.base for t in pairs), ZERO)
            if srules.rounding == "line":
                tax = sum((t.tax for t in pairs), ZERO)
            else:
                tax = round_cents(sum((t.raw for t in pairs), ZERO))
            totals[j.id] = JurTotal(j, base, tax)
    else:
        for lr in all_lines:
            lr.taxes = []

    return InvoiceResult(
        invoice=inv,
        state=state,
        sourcing=sourcing,
        rounding=srules.rounding,
        tax_date=on,
        jurisdictions=jurs,
        lines=lines,
        shipping=shipping,
        totals=totals,
        subtotal=subtotal,
        shipping_amount=ship_amt,
        tax=sum((t.tax for t in totals.values()), ZERO),
        flags=flags,
        certificate=cert_id,
        collected=collected,
        taxable_amount=taxable_amount,
        resale=resale,
    )


def calculate_all(invoices: list[Invoice], rules: Ruleset) -> list[InvoiceResult]:
    loc = Locator(rules)
    return [calculate(inv, rules, loc) for inv in sorted(invoices, key=lambda i: (i.date, i.id))]
