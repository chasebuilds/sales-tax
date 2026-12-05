"""Command line: calc, nexus, certs, calendar, returns, demo."""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path

from . import __version__, demo
from .calc import calculate_all
from .filing import filing_calendar, worksheet
from .html_report import render_html, report_data
from .jurisdictions import AddressError
from .loader import CSV_COLUMNS, RulesError, invoice_to_dict, load_rules, load_sales, parse_date
from .models import Invoice, Ruleset
from .money import ZERO, money, pct
from .nexus import NEXUS, add_months, dashboard, sales_from_results
from .report import (
    DISCLAIMER,
    Table,
    calendar_table,
    certs_tables,
    invoice_detail_tables,
    invoice_table,
    jurisdiction_totals,
    nexus_table,
    render,
    worksheet_tables,
)


def _load(args: argparse.Namespace) -> tuple[Ruleset, list[Invoice]]:
    if args.rules:
        rules = load_rules(args.rules)
    else:
        print("note: no --rules given, using the bundled SYNTHETIC demo tables", file=sys.stderr)
        rules = demo.demo_rules()
    if args.sales:
        sales = load_sales(args.sales)
    elif args.rules:
        sales = []
    else:
        sales = demo.demo_invoices()
    return rules, sales


def _as_of(args: argparse.Namespace, sales: list[Invoice]) -> date:
    if getattr(args, "as_of", None):
        return parse_date(args.as_of, "--as-of")
    return max((i.date for i in sales), default=date.today())


def _emit(args: argparse.Namespace, tables: list[Table]) -> None:
    text = render(tables, args.format)
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
        print(f"wrote {args.output}", file=sys.stderr)
    else:
        sys.stdout.write(text if text.endswith("\n") else text + "\n")


def period_bounds(spec: str) -> tuple[date, date]:
    """'2026-10' month, '2026-Q3' quarter, '2026' year."""
    if m := re.fullmatch(r"(\d{4})-(\d{2})", spec):
        start = date(int(m[1]), int(m[2]), 1)
        return start, add_months(start, 1) - timedelta(days=1)
    if m := re.fullmatch(r"(\d{4})-[Qq]([1-4])", spec):
        start = date(int(m[1]), 3 * (int(m[2]) - 1) + 1, 1)
        return start, add_months(start, 3) - timedelta(days=1)
    if re.fullmatch(r"\d{4}", spec):
        return date(int(spec), 1, 1), date(int(spec), 12, 31)
    raise RulesError(f"--period must look like 2026-10, 2026-Q3 or 2026, got {spec!r}")


def cmd_calc(args: argparse.Namespace) -> int:
    rules, sales = _load(args)
    results = calculate_all(sales, rules)
    if args.invoice:
        hit = [r for r in results if r.invoice.id == args.invoice]
        if not hit:
            print(f"error: invoice {args.invoice} not found", file=sys.stderr)
            return 1
        _emit(args, invoice_detail_tables(hit[0]))
        return 0
    shown = results[-args.limit:] if args.limit else results
    inv = invoice_table(shown)
    if args.limit and len(results) > args.limit:
        inv.notes.insert(0, f"showing the last {args.limit} of {len(results)} invoices")
    _emit(args, [inv, jurisdiction_totals(results)])
    return 0


def cmd_nexus(args: argparse.Namespace) -> int:
    rules, sales = _load(args)
    results = calculate_all(sales, rules)
    as_of = _as_of(args, sales)
    statuses = dashboard(rules, sales_from_results(results), as_of)
    t = nexus_table(statuses)
    t.title = f"Economic nexus as of {as_of.isoformat()}"
    _emit(args, [t])
    if args.html:
        Path(args.html).write_text(render_html(report_data(rules, results, statuses, as_of)), encoding="utf-8")
        print(f"wrote {args.html}", file=sys.stderr)
    return 2 if args.fail_on_nexus and any(s.status == NEXUS for s in statuses) else 0


def cmd_certs(args: argparse.Namespace) -> int:
    rules, sales = _load(args)
    results = calculate_all(sales, rules)
    _emit(args, certs_tables(rules, results, _as_of(args, sales), args.within))
    return 0


def cmd_calendar(args: argparse.Namespace) -> int:
    rules, sales = _load(args)
    as_of = _as_of(args, sales)
    if args.year:
        start, end = date(args.year, 1, 1), date(args.year, 12, 31)
    else:
        start = parse_date(args.start, "--from") if args.start else as_of
        end = parse_date(args.end, "--to") if args.end else start + timedelta(days=365)
    periods = [p for p in filing_calendar(rules, start, end) if args.state in (None, p.state)]
    _emit(args, [calendar_table(periods, as_of)])
    return 0


def cmd_returns(args: argparse.Namespace) -> int:
    rules, sales = _load(args)
    if args.period:
        start, end = period_bounds(args.period)
    elif args.start and args.end:
        start, end = parse_date(args.start, "--from"), parse_date(args.end, "--to")
    else:
        print("error: give --period or both --from and --to", file=sys.stderr)
        return 1
    results = calculate_all(sales, rules)
    _emit(args, worksheet_tables(worksheet(results, args.state, start, end)))
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    rules = demo.demo_rules()
    sales = demo.demo_invoices()
    results = calculate_all(sales, rules)
    as_of = demo.demo_as_of()
    statuses = dashboard(rules, sales_from_results(results), as_of)
    print(demo.NOTICE)
    print(f"{len(sales)} synthetic invoices, {sum(1 for s in sales if s.kind == 'return')} returns, "
          f"tax collected {money(sum((r.tax for r in results), ZERO))}")
    print(f"Nexus as of {as_of.isoformat()}:")
    for s in statuses:
        extra = f", register by {s.register_by.isoformat()}" if s.status == NEXUS and s.register_by else ""
        print(f"  {s.state} {s.status:<11} {pct(s.pct):>7} of threshold{extra}")
    nxt = [p for p in filing_calendar(rules, as_of, as_of + timedelta(days=120)) if p.due >= as_of][:4]
    print("Next returns due:")
    for p in nxt:
        print(f"  {p.state} {p.label:<8} due {p.due.isoformat()}{' (rolled)' if p.rolled else ''}")
    if args.out:
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "rules.json").write_text(json.dumps(demo.demo_rules_dict(), indent=2) + "\n", encoding="utf-8")
        (out / "sales.json").write_text(json.dumps({"invoices": [invoice_to_dict(i) for i in sales]}, indent=1) + "\n", encoding="utf-8")
        print(f"wrote {out / 'rules.json'} and {out / 'sales.json'}")
    if args.html:
        Path(args.html).write_text(render_html(report_data(rules, results, statuses, as_of)), encoding="utf-8")
        print(f"wrote {args.html}")
    print(DISCLAIMER)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="sales-tax", description=f"US sales tax calculator and economic nexus tracker. {DISCLAIMER}")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    def common(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--rules", help="rules JSON (rates, ZIP ranges, state rules, seller, certificates)")
        sp.add_argument("--sales", help="sales JSON or CSV (one row per line item: " + ",".join(CSV_COLUMNS) + ")")
        sp.add_argument("--format", choices=("text", "csv", "json", "md"), default="text")
        sp.add_argument("--output", "-o", help="write to a file instead of stdout")

    sp = sub.add_parser("calc", help="tax per invoice, line and jurisdiction")
    common(sp)
    sp.add_argument("--invoice", help="show the line-by-jurisdiction detail of one invoice")
    sp.add_argument("--limit", type=int, default=0, help="only list the last N invoices")
    sp.set_defaults(func=cmd_calc)

    sp = sub.add_parser("nexus", help="economic nexus dashboard")
    common(sp)
    sp.add_argument("--as-of", help="evaluate on this date (default: last sale date)")
    sp.add_argument("--html", help="also write the glass HTML report here")
    sp.add_argument("--fail-on-nexus", action="store_true", help="exit 2 when a state has nexus and no registration")
    sp.set_defaults(func=cmd_nexus)

    sp = sub.add_parser("certs", help="exemption certificate status and flagged exempt claims")
    common(sp)
    sp.add_argument("--as-of")
    sp.add_argument("--within", type=int, default=60, help="flag certificates expiring within N days")
    sp.set_defaults(func=cmd_certs)

    sp = sub.add_parser("calendar", help="filing due dates for registered states")
    common(sp)
    sp.add_argument("--as-of")
    sp.add_argument("--year", type=int)
    sp.add_argument("--from", dest="start")
    sp.add_argument("--to", dest="end")
    sp.add_argument("--state")
    sp.set_defaults(func=cmd_calendar)

    sp = sub.add_parser("returns", help="return worksheet for one state and period")
    common(sp)
    sp.add_argument("--state", required=True)
    sp.add_argument("--period", help="2026-10, 2026-Q3 or 2026")
    sp.add_argument("--from", dest="start")
    sp.add_argument("--to", dest="end")
    sp.set_defaults(func=cmd_returns)

    sp = sub.add_parser("demo", help="run everything on the bundled synthetic data")
    sp.add_argument("--out", help="write the demo rules.json and sales.json to this folder")
    sp.add_argument("--html", help="write the glass HTML report here")
    sp.set_defaults(func=cmd_demo)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (RulesError, AddressError, ValueError, TypeError, KeyError, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
