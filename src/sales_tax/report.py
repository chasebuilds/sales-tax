"""Tables for every command and renderers for text, CSV, JSON and Markdown."""

from __future__ import annotations

import csv
import io
import json
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from . import certs as certmod
from .calc import InvoiceResult
from .filing import FilingPeriod, Worksheet
from .models import Certificate, Ruleset
from .money import ZERO, money, pct, round_cents
from .nexus import NEXUS, NexusStatus

DISCLAIMER = "Portfolio project, not tax advice. Synthetic rates unless you supplied your own tables."


@dataclass
class Table:
    title: str
    columns: list[str]
    rows: list[list[object]]
    notes: list[str] = field(default_factory=list)
    numeric: set[str] = field(default_factory=set)


def cell(v: object) -> str:
    if v is None:
        return ""
    if isinstance(v, Decimal):
        return money(v)
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, bool):
        return "yes" if v else "no"
    return str(v)


def json_cell(v: object) -> object:
    if isinstance(v, Decimal):
        return str(round_cents(v))
    if isinstance(v, date):
        return v.isoformat()
    return v


# ---------- builders ----------

def invoice_table(results: list[InvoiceResult]) -> Table:
    rows = [
        [r.invoice.id, r.invoice.date, r.invoice.kind, r.state, r.sourcing, r.subtotal, r.shipping_amount, r.tax, r.total,
         " ".join(r.flags)]
        for r in results
    ]
    t = Table("Invoices", ["invoice", "date", "kind", "state", "sourcing", "subtotal", "shipping", "tax", "total", "flags"], rows,
              numeric={"subtotal", "shipping", "tax", "total"})
    t.notes.append(f"{len(results)} invoices, tax {money(sum((r.tax for r in results), ZERO))}")
    return t


def invoice_detail_tables(r: InvoiceResult) -> list[Table]:
    rows = []
    for lr in r.lines + ([r.shipping] if r.shipping else []):
        if not lr.taxes:
            rows.append([lr.sku, lr.category, lr.amount, "", "", "", "", lr.note])
        for t in lr.taxes:
            raw = t.raw.quantize(Decimal("0.0001"))
            rows.append([lr.sku, lr.category, lr.amount, t.jurisdiction.name, f"{t.rate}%", t.base, raw, lr.note])
    lines = Table(f"Invoice {r.invoice.id} lines", ["sku", "category", "amount", "jurisdiction", "rate", "base", "unrounded tax", "note"],
                  rows, numeric={"amount", "base", "unrounded tax"})
    tot = Table(f"Invoice {r.invoice.id} tax by jurisdiction", ["jurisdiction", "level", "base", "tax"],
                [[t.jurisdiction.name, t.jurisdiction.level, t.base, t.tax] for t in r.totals.values()],
                numeric={"base", "tax"})
    tot.rows.append(["Total", "", "", r.tax])
    tot.notes = [
        f"state {r.state}, sourcing {r.sourcing}, rounding per {r.rounding}, rates as of {r.tax_date.isoformat()}",
        f"subtotal {money(r.subtotal)} + shipping {money(r.shipping_amount)} + tax {money(r.tax)} = {money(r.total)}",
    ] + ([f"flags: {' '.join(r.flags)}"] if r.flags else [])
    return [lines, tot]


def jurisdiction_totals(results: list[InvoiceResult]) -> Table:
    acc: dict[str, list] = {}
    for r in results:
        for jid, t in r.totals.items():
            row = acc.setdefault(jid, [t.jurisdiction.state, t.jurisdiction.name, t.jurisdiction.level, ZERO, ZERO])
            row[3] += t.base
            row[4] += t.tax
    rows = sorted(acc.values(), key=lambda x: (x[0], ["state", "county", "city", "special"].index(x[2]), x[1]))
    return Table("Tax by jurisdiction", ["state", "jurisdiction", "level", "taxable base", "tax"], rows, numeric={"taxable base", "tax"})


def nexus_action(s: NexusStatus) -> str:
    if s.status == NEXUS and s.register_by:
        late = " (overdue)" if s.register_by < s.as_of else ""
        return f"register by {s.register_by.isoformat()}{late}"
    if s.status == "registered":
        return f"registered {s.registered_since.isoformat()}" if s.registered_since else "registered"
    if s.status == "approaching":
        return "watch"
    return ""


def describe_rule(s: NexusStatus) -> str:
    r = s.rule
    if r is None:
        return "no rule"
    parts = []
    if r.sales_threshold is not None:
        parts.append(f"${money(r.sales_threshold)}")
    if r.txn_threshold is not None:
        parts.append(f"{r.txn_threshold} txns")
    mk = "incl. marketplace" if r.include_marketplace else "excl. marketplace"
    return f" {r.operator.upper()} ".join(parts) + f", {r.basis}, {mk}, {r.period.replace('_', ' ')}"


def nexus_table(statuses: list[NexusStatus]) -> Table:
    rows = [
        [s.state, s.status, describe_rule(s), f"{cell(s.window[0])} to {cell(s.window[1])}" if s.window else "",
         s.dollars, s.count, pct(s.pct_dollars), pct(s.pct_count), pct(s.pct), s.triggered_on, nexus_action(s)]
        for s in statuses
    ]
    return Table("Economic nexus", ["state", "status", "rule", "window", "sales", "txns", "% $", "% txns", "% of threshold",
                                    "triggered", "action"], rows, numeric={"sales", "txns", "% $", "% txns", "% of threshold"})


def certs_tables(rules: Ruleset, results: list[InvoiceResult], as_of: date, within: int) -> list[Table]:
    soon = {c.id for c in certmod.expiring(rules.certificates, as_of, within)}

    def row(c: Certificate) -> list[object]:
        st = certmod.status_on(c, as_of)
        return [c.id, c.customer, c.state, c.reason, c.issued, c.expires or "never", st, "yes" if c.id in soon else ""]

    t1 = Table(f"Certificates as of {as_of.isoformat()}",
               ["certificate", "customer", "state", "reason", "issued", "expires", "status", f"expires within {within}d"],
               [row(c) for c in sorted(rules.certificates, key=lambda c: c.id)])
    claims = [r for r in results if r.invoice.claim_exempt]
    issues = [r for r in claims if not r.exempt]
    t2 = Table("Exempt claims with a certificate problem",
               ["invoice", "date", "customer", "state", "problem", "certificate", "tax charged"],
               [[r.invoice.id, r.invoice.date, r.invoice.customer, r.state,
                 next(f for f in r.flags if f.startswith("CERT_")), r.certificate or "", r.tax] for r in issues],
               numeric={"tax charged"})
    t2.notes.append(f"{len(claims)} sales claimed exemption; {len(claims) - len(issues)} had a valid certificate on the sale date; "
                    f"{len(issues)} were taxed and flagged.")
    return [t1, t2]


def calendar_table(periods: list[FilingPeriod], as_of: date | None = None) -> Table:
    rows = []
    for p in periods:
        state = ""
        if as_of:
            state = "past" if p.due < as_of else ("next" if p is next((q for q in periods if q.due >= as_of), None) else "")
        rows.append([p.state, p.frequency, p.label, p.start, p.end, p.nominal_due, p.due, "rolled" if p.rolled else "", state])
    return Table("Filing calendar", ["state", "frequency", "period", "start", "end", "nominal due", "due", "roll", "when"], rows)


def worksheet_tables(ws: Worksheet) -> list[Table]:
    summary = Table(
        f"Return worksheet {ws.state} {ws.start.isoformat()} to {ws.end.isoformat()}",
        ["line", "amount"],
        [
            ["Gross sales", ws.gross_sales],
            ["Returns and credits", ws.returns],
            ["Marketplace-facilitated (marketplace remits)", ws.marketplace_sales],
            ["Exempt with certificate", ws.exempt_sales],
            ["Before registration (not collected)", ws.unregistered_sales],
            ["Non-taxable items and shipping", ws.nontaxable_sales],
            ["Taxable sales", ws.taxable_sales],
            ["Tax due", ws.tax_total],
        ],
        numeric={"amount"},
    )
    summary.notes.append(f"{ws.invoices} invoices in period")
    if ws.cert_issues:
        summary.notes.append(f"certificate problems on: {', '.join(ws.cert_issues[:10])}{' ...' if len(ws.cert_issues) > 10 else ''}")
    order = ["state", "county", "city", "special"]
    rows = sorted(ws.rows.values(), key=lambda r: (order.index(r.jurisdiction.level), r.jurisdiction.name))
    detail = Table("Tax by jurisdiction", ["jurisdiction", "level", "taxable base", "tax"],
                   [[r.jurisdiction.name, r.jurisdiction.level, r.base, r.tax] for r in rows], numeric={"taxable base", "tax"})
    detail.rows.append(["Total", "", "", ws.tax_total])
    return [summary, detail]


# ---------- renderers ----------

def render_text(tables: list[Table]) -> str:
    out: list[str] = []
    for t in tables:
        cells = [[cell(v) for v in row] for row in t.rows]
        widths = [max([len(c)] + [len(r[i]) for r in cells]) for i, c in enumerate(t.columns)]

        def fmt(vals: list[str], tbl: Table = t, w: list[int] = widths) -> str:
            return "  ".join(v.rjust(w[i]) if tbl.columns[i] in tbl.numeric else v.ljust(w[i])
                             for i, v in enumerate(vals)).rstrip()

        out += [t.title, "-" * len(t.title), fmt(t.columns), fmt(["-" * w for w in widths])]
        out += [fmt(r) for r in cells] or ["(none)"]
        out += [f"  {n}" for n in t.notes]
        out.append("")
    return "\n".join(out)


def render_csv(tables: list[Table]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    for i, t in enumerate(tables):
        if i:
            buf.write("\n")
        if len(tables) > 1:
            w.writerow([f"# {t.title}"])
        w.writerow(t.columns)
        for row in t.rows:
            w.writerow([json_cell(v) if isinstance(v, Decimal) else cell(v) for v in row])
    return buf.getvalue()


def render_json(tables: list[Table]) -> str:
    payload = {
        "disclaimer": DISCLAIMER,
        "tables": [
            {"title": t.title, "columns": t.columns, "notes": t.notes,
             "rows": [{c: json_cell(v) for c, v in zip(t.columns, row, strict=False)} for row in t.rows]}
            for t in tables
        ],
    }
    return json.dumps(payload, indent=2)


def _md_escape(s: str) -> str:
    return s.replace("|", "\\|")


def render_md(tables: list[Table]) -> str:
    out: list[str] = []
    for t in tables:
        out += [f"## {t.title}", "", "| " + " | ".join(t.columns) + " |",
                "|" + "|".join("---:" if c in t.numeric else "---" for c in t.columns) + "|"]
        out += ["| " + " | ".join(_md_escape(cell(v)) for v in row) + " |" for row in t.rows]
        if t.notes:
            out.append("")
            out += [f"- {n}" for n in t.notes]
        out.append("")
    out.append(f"_{DISCLAIMER}_")
    return "\n".join(out) + "\n"


RENDERERS = {"text": render_text, "csv": render_csv, "json": render_json, "md": render_md}


def render(tables: list[Table], fmt: str) -> str:
    return RENDERERS[fmt](tables)
