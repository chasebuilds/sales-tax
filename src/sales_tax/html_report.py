"""Self-contained frosted-glass HTML report: nexus heat table, tax by jurisdiction, filing calendar, certificates."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from . import certs as certmod
from .calc import InvoiceResult
from .filing import filing_calendar
from .models import Ruleset
from .money import ZERO, round_cents
from .nexus import NexusStatus
from .report import describe_rule, nexus_action


def _f(v: Decimal | None) -> float | None:
    return None if v is None else float(round_cents(v))


def report_data(rules: Ruleset, results: list[InvoiceResult], statuses: list[NexusStatus], as_of: date) -> dict:
    jur: dict[str, dict] = {}
    by_month: dict[str, Decimal] = defaultdict(lambda: ZERO)
    by_state: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for r in results:
        for jid, t in r.totals.items():
            row = jur.setdefault(jid, {"state": t.jurisdiction.state, "name": t.jurisdiction.name, "level": t.jurisdiction.level,
                                       "base": ZERO, "tax": ZERO})
            row["base"] += t.base
            row["tax"] += t.tax
        by_month[r.invoice.date.strftime("%Y-%m")] += r.tax
        by_state[r.state] += r.tax
    order = ["state", "county", "city", "special"]
    jrows = sorted(jur.values(), key=lambda x: (x["state"], order.index(x["level"]), x["name"]))
    months = sorted(by_month)[-12:]
    cal = [p for p in filing_calendar(rules, as_of - timedelta(days=62), as_of + timedelta(days=400))
           if as_of - timedelta(days=40) <= p.due <= as_of + timedelta(days=370)]
    soon = {c.id for c in certmod.expiring(rules.certificates, as_of, 60)}
    claims = [r for r in results if r.invoice.claim_exempt]
    issues = [r for r in claims if not r.exempt]
    return {
        "seller": rules.seller.name,
        "asOf": as_of.isoformat(),
        "notice": rules.meta.get("notice", ""),
        "synthetic": bool(rules.meta.get("synthetic")),
        "invoices": len(results),
        "returns": sum(1 for r in results if r.is_return),
        "first": min((r.invoice.date for r in results), default=as_of).isoformat(),
        "taxTotal": _f(sum((r.tax for r in results), ZERO)),
        "nexus": [
            {"state": s.state, "name": s.name, "status": s.status, "rule": describe_rule(s),
             "window": [s.window[0].isoformat(), s.window[1].isoformat()] if s.window else None,
             "dollars": _f(s.dollars), "count": s.count, "pd": _f(s.pct_dollars), "pc": _f(s.pct_count), "pct": _f(s.pct),
             "triggered": s.triggered_on.isoformat() if s.triggered_on else None,
             "registerBy": s.register_by.isoformat() if s.register_by else None,
             "overdue": bool(s.register_by and s.status == "nexus" and s.register_by < as_of),
             "action": nexus_action(s), "warn": _f(s.rule.warn_pct) if s.rule else None}
            for s in statuses
        ],
        "jur": [{**j, "base": _f(j["base"]), "tax": _f(j["tax"])} for j in jrows],
        "byState": [{"state": k, "tax": _f(v)} for k, v in sorted(by_state.items())],
        "months": [{"m": m, "tax": _f(by_month[m])} for m in months],
        "calendar": [{"state": p.state, "freq": p.frequency, "label": p.label, "start": p.start.isoformat(), "end": p.end.isoformat(),
                      "nominal": p.nominal_due.isoformat(), "due": p.due.isoformat(), "rolled": p.rolled} for p in cal],
        "certs": [{"id": c.id, "customer": c.customer, "state": c.state, "reason": c.reason, "issued": c.issued.isoformat(),
                   "expires": c.expires.isoformat() if c.expires else None, "status": certmod.status_on(c, as_of),
                   "soon": c.id in soon} for c in sorted(rules.certificates, key=lambda c: c.id)],
        "claims": len(claims),
        "issues": [{"id": r.invoice.id, "date": r.invoice.date.isoformat(), "customer": r.invoice.customer, "state": r.state,
                    "flag": " + ".join(r.flags), "tax": _f(r.tax)} for r in issues[-12:]],
        "issueCount": len(issues),
    }


def render_html(data: dict) -> str:
    blob = json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
    return TEMPLATE.replace("__DATA__", blob)


TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Sales Tax Report</title>
<style>
:root {
  --wall: #cdb9a3; --wall-2: #e9ddcf; --wood: #6b4a33; --wood-2: #8a6447; --floor: #b89a80; --glow: #fff6e6; --leaf: #6f7f52; --sofa-1: #4a3a30; --sofa-2: #2c221c; --paper: #fbf7ef;
  --ink: #2a2019; --ink-2: rgba(42, 32, 25, .66); --ink-3: rgba(42, 32, 25, .42);
  --glass: rgba(255, 250, 244, .20); --glass-edge: rgba(255, 255, 255, .55); --card: rgba(255, 252, 248, .52); --card-hi: rgba(255, 255, 255, .78); --solidcard: rgba(255, 252, 248, .86);
  --shadow: rgba(70, 40, 20, .22);
  --me: #e2583a; --good: #1f8a66; --good-bg: rgba(31, 154, 114, .14); --bad: #c0412a; --bad-bg: rgba(226, 88, 58, .14); --warn: #9a5f0c; --warn-bg: rgba(200, 130, 20, .15);
  --solid: #2a2019; --solid-fg: #fbf5ee; --orb-hi: #fff; --orb-lo: #3f6532;
  --f-ui: "Onest", "Segoe UI", system-ui, -apple-system, sans-serif; --f-num: "Geist Mono", "Cascadia Mono", ui-monospace, Consolas, monospace;
  --r-lg: 28px; --r-md: 18px; --r-pill: 999px;
}
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) {
  --wall: #2a1f19; --wall-2: #3b2c22; --wood: #1d140e; --wood-2: #33241a; --floor: #241a14; --glow: #ffb867; --leaf: #2f3a24; --paper: #5a4a3c;
  --ink: #f6ece2; --ink-2: rgba(246, 236, 226, .70); --ink-3: rgba(246, 236, 226, .44);
  --glass: rgba(34, 24, 18, .32); --glass-edge: rgba(255, 255, 255, .14); --card: rgba(48, 36, 28, .55); --card-hi: rgba(70, 54, 42, .75); --solidcard: rgba(40, 30, 23, .9);
  --shadow: rgba(0, 0, 0, .45); --me: #ff7a55; --good: #4fd1a1; --good-bg: rgba(79, 209, 161, .14); --bad: #ff8a6a; --bad-bg: rgba(255, 122, 85, .16); --warn: #f0b45a; --warn-bg: rgba(240, 180, 90, .15);
  --solid: #f6ece2; --solid-fg: #2a2019; color-scheme: dark } }
:root[data-theme="dark"] {
  --wall: #2a1f19; --wall-2: #3b2c22; --wood: #1d140e; --wood-2: #33241a; --floor: #241a14; --glow: #ffb867; --leaf: #2f3a24; --paper: #5a4a3c;
  --ink: #f6ece2; --ink-2: rgba(246, 236, 226, .70); --ink-3: rgba(246, 236, 226, .44);
  --glass: rgba(34, 24, 18, .32); --glass-edge: rgba(255, 255, 255, .14); --card: rgba(48, 36, 28, .55); --card-hi: rgba(70, 54, 42, .75); --solidcard: rgba(40, 30, 23, .9);
  --shadow: rgba(0, 0, 0, .45); --me: #ff7a55; --good: #4fd1a1; --good-bg: rgba(79, 209, 161, .14); --bad: #ff8a6a; --bad-bg: rgba(255, 122, 85, .16); --warn: #f0b45a; --warn-bg: rgba(240, 180, 90, .15);
  --solid: #f6ece2; --solid-fg: #2a2019; color-scheme: dark }

* { box-sizing: border-box }
html, body { min-height: 100%; margin: 0 }
body { background: var(--wall); color: var(--ink); font-family: var(--f-ui); font-size: 14px; line-height: 1.5; -webkit-font-smoothing: antialiased }
.num { font-family: var(--f-num); font-variant-numeric: tabular-nums; letter-spacing: -.02em }

.room { position: fixed; inset: 0; z-index: 0; overflow: hidden;
  background: radial-gradient(60% 50% at 78% 18%, var(--glow), transparent 70%), linear-gradient(180deg, var(--wall-2) 0%, var(--wall) 62%, var(--floor) 62.2%, var(--floor) 100%) }
.room i { position: absolute; display: block }
.room .panel { left: 0; top: 0; width: 13%; height: 70%; background: repeating-linear-gradient(90deg, var(--wood) 0 18px, var(--wood-2) 18px 22px) }
.room .shelf { right: 6%; top: 8%; width: 30%; height: 46%; border-radius: 6px; background: linear-gradient(180deg, var(--wood-2), var(--wood)); box-shadow: inset 0 -14px 0 rgba(0,0,0,.18) }
.room .window { right: 9%; top: 11%; width: 24%; height: 34%; border-radius: 4px; background: linear-gradient(160deg, var(--glow), var(--wall-2)); opacity: .9 }
.room .receipt { left: 30%; top: 6%; width: 110px; height: 230px; transform: rotate(-4deg); border-radius: 3px 3px 0 0;
  background: repeating-linear-gradient(180deg, transparent 0 16px, rgba(0,0,0,.12) 16px 18px) 14px 30px / 70px 170px no-repeat, var(--paper);
  box-shadow: 0 18px 30px -12px var(--shadow); clip-path: polygon(0 0, 100% 0, 100% 96%, 90% 100%, 80% 96%, 70% 100%, 60% 96%, 50% 100%, 40% 96%, 30% 100%, 20% 96%, 10% 100%, 0 96%) }
.room .lamp { left: 18%; top: 18%; width: 160px; height: 160px; border-radius: 50%; background: radial-gradient(circle, var(--glow) 0%, transparent 65%) }
.room .sofa { left: -4%; bottom: 8%; width: 34%; height: 22%; border-radius: 40px 40px 12px 12px; background: linear-gradient(180deg, var(--sofa-1), var(--sofa-2)) }
.room .plant { right: 2%; bottom: 14%; width: 120px; height: 240px; border-radius: 60px 60px 20px 20px; background: radial-gradient(ellipse at 50% 30%, var(--leaf), transparent 70%) }
.room .table { left: 40%; bottom: 4%; width: 26%; height: 9%; border-radius: 50%; background: radial-gradient(ellipse, var(--wood-2), var(--wood) 70%, transparent 72%) }

.glass { background: var(--glass); -webkit-backdrop-filter: blur(26px) saturate(150%); backdrop-filter: blur(26px) saturate(150%);
  border: 1px solid var(--glass-edge); box-shadow: inset 0 1px 0 var(--glass-edge), 0 24px 60px -20px var(--shadow) }
.card { background: var(--card); border: 1px solid var(--glass-edge); border-radius: var(--r-md); box-shadow: inset 0 1px 0 var(--glass-edge);
  transition: transform .25s cubic-bezier(.2,.8,.2,1), background .25s }
.card.lift:hover { transform: translateY(-4px); background: var(--card-hi) }
.card.solid-read { background: var(--solidcard) }

.app { position: relative; z-index: 1; max-width: 1180px; margin: 0 auto; display: flex; flex-direction: column; gap: 14px; padding: 18px 16px 110px }
.bar { display: flex; align-items: center; gap: 12px; padding: 7px 8px; border-radius: var(--r-pill) }
.who { display: flex; align-items: center; gap: 10px; font-weight: 600; font-size: 13px; white-space: nowrap }
.who b { width: 30px; height: 30px; border-radius: 50%; display: grid; place-items: center; background: var(--solid); color: var(--solid-fg); font-size: 11px; letter-spacing: .04em }
.mid { flex: 1; min-width: 0; display: flex; align-items: center; gap: 8px; max-width: 460px; margin: 0 auto; padding: 7px 14px; border-radius: var(--r-pill); background: var(--card); font-size: 13px; color: var(--ink-2); overflow: hidden; white-space: nowrap; text-overflow: ellipsis }
.mid .orb { flex: none; width: 14px; height: 14px; border-radius: 50%; background: radial-gradient(circle at 35% 35%, var(--orb-hi), var(--me) 55%, var(--orb-lo)) }
.chip { font-size: 12px; padding: 6px 12px; border-radius: var(--r-pill); background: var(--card); white-space: nowrap; color: var(--ink-2) }
.theme { font: inherit; font-size: 12px; font-weight: 600; color: var(--ink); background: var(--card); border: 1px solid var(--glass-edge); padding: 6px 12px; border-radius: var(--r-pill); cursor: pointer; white-space: nowrap }
.theme:hover { background: var(--card-hi) }

.stage { border-radius: var(--r-lg); padding: clamp(18px, 3vw, 30px); min-height: 60vh }
.head { display: flex; flex-wrap: wrap; align-items: flex-end; justify-content: space-between; gap: 12px; margin-bottom: 20px }
h1 { margin: 0; font-size: clamp(24px, 3.4vw, 32px); font-weight: 600; letter-spacing: -.025em; text-wrap: balance }
.sub { margin: 4px 0 0; color: var(--ink-2); max-width: 70ch }
.tag { font-family: var(--f-num); font-size: 11px; padding: 7px 12px; border-radius: var(--r-pill); background: var(--solid); color: var(--solid-fg); white-space: nowrap }
.banner { font-size: 12.5px; padding: 9px 14px; border-radius: 14px; background: var(--warn-bg); color: var(--ink); border: 1px solid var(--glass-edge) }
.banner b { color: var(--warn) }

.view { animation: unfrost .45s cubic-bezier(.2,.8,.2,1) both; display: flex; flex-direction: column; gap: 14px }
@keyframes unfrost { from { filter: blur(14px); opacity: .25; transform: scale(.985) } to { filter: none; opacity: 1; transform: none } }

.tiles { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px }
.tile { padding: 16px 18px; display: flex; flex-direction: column; gap: 6px; min-width: 0 }
.tile .lbl { font-size: 12px; color: var(--ink-2); display: flex; align-items: center; gap: 6px }
.tile .big { font-size: 28px; font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap }
.tile .big small { font-size: 15px; opacity: .55 }
.tile.solid { background: var(--solid); color: var(--solid-fg); border-color: transparent }
.tile.solid .lbl, .tile.solid .note { color: inherit; opacity: .78 }
.note { font-size: 12px; color: var(--ink-2) }
.pill { display: inline-flex; align-items: center; gap: 4px; font-size: 11px; font-weight: 600; padding: 2px 8px; border-radius: var(--r-pill); width: fit-content; white-space: nowrap }
.pill.good { background: var(--good-bg); color: var(--good) }
.pill.bad { background: var(--bad-bg); color: var(--bad) }
.pill.warn { background: var(--warn-bg); color: var(--warn) }
.pill.flat { background: var(--card); color: var(--ink-2) }

.grid2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 340px), 1fr)); gap: 14px }
.panel-card { padding: 18px 20px; min-width: 0 }
.panel-card h2 { margin: 0 0 10px; font-size: 15px; font-weight: 600; display: flex; align-items: center; gap: 6px; flex-wrap: wrap }
.panel-card p { margin: 0 0 10px; max-width: 70ch }
.legend { display: flex; gap: 14px; font-size: 12px; color: var(--ink-2); flex-wrap: wrap; margin-bottom: 10px }
.legend span { display: inline-flex; align-items: center; gap: 6px }
.legend .sw { width: 14px; height: 8px; border-radius: 3px; background: var(--c) }
.legend .tk { width: 2px; height: 12px; border-radius: 1px; background: var(--ink) }

.fc { display: grid; grid-template-columns: minmax(110px, 200px) minmax(0, 1fr) auto; column-gap: 14px; row-gap: 4px; align-items: center }
.fc .row { display: contents }
.fc .name { font-size: 13px; padding: 4px 0; min-width: 0 }
.fc .name small { display: block; font-size: 11px; color: var(--ink-3) }
.fc .row:hover .name, .fc .row:focus-visible .name { color: var(--me) }
.fc .row:focus-visible { outline: none }
.ftrack { position: relative; height: 26px; border-radius: 6px }
.fc .row:hover .ftrack, .fc .row:focus-visible .ftrack { background: var(--card) }
.ftrack::before { content: ""; position: absolute; inset: 11px 0 auto; height: 4px; background: var(--ink-3); opacity: .25; border-radius: 4px }
.ftrack .fill { position: absolute; left: 0; top: 7px; height: 12px; border-radius: 0 4px 4px 0; background: var(--c) }
.ftrack .base { position: absolute; top: 2px; width: 3px; height: 22px; margin-left: -1.5px; border-radius: 2px; background: var(--ink); box-shadow: 0 0 0 2px var(--card-hi) }
.fc .val { font-size: 12px; white-space: nowrap; text-align: right }
.axis { position: relative; height: 16px; font-size: 10.5px; color: var(--ink-3); margin-top: 4px }
.axis span { position: absolute; transform: translateX(-50%) }

.cols { display: flex; align-items: flex-end; gap: 6px; height: 150px; padding-top: 8px }
.cols .c { flex: 1; display: flex; flex-direction: column; align-items: center; gap: 4px; min-width: 0; height: 100% ; justify-content: flex-end }
.cols .b { width: 100%; max-width: 34px; border-radius: 6px 6px 2px 2px; background: var(--me); opacity: .85 }
.cols .c:hover .b { opacity: 1 }
.cols .m { font-size: 10px; color: var(--ink-3) }

table { width: 100%; border-collapse: collapse; font-size: 13px }
th { text-align: left; font-weight: 500; color: var(--ink-2); font-size: 12px; padding: 0 10px 10px; white-space: nowrap }
td { padding: 9px 10px; border-top: 1px solid var(--glass-edge); vertical-align: top }
tbody tr:hover td { background: var(--card) }
td.n, th.n { text-align: right; white-space: nowrap }
tr.total td { font-weight: 600 }
.scroll { overflow-x: auto }
.scroll table { min-width: 520px }
td.heat { text-align: right; font-family: var(--f-num); font-variant-numeric: tabular-nums; border-radius: 6px;
  background: color-mix(in srgb, var(--hc) var(--h), transparent) }
.nw { white-space: nowrap }
.hint { font-size: 11.5px; color: var(--ink-3); margin-top: 12px }
.steps { margin: 0; padding-left: 20px; display: flex; flex-direction: column; gap: 6px; max-width: 72ch }

[data-tip] { cursor: help }
.i { flex: none; display: inline-grid; place-items: center; width: 15px; height: 15px; border-radius: 50%; font-size: 10px; font-weight: 700; line-height: 1;
  border: 1px solid currentColor; opacity: .7; font-family: var(--f-ui) }
.i:hover, .i:focus-visible { opacity: 1 }
.tip { position: fixed; z-index: 30; left: 0; top: 0; max-width: min(300px, calc(100vw - 24px)); padding: 11px 13px; border-radius: 14px;
  background: var(--solid); color: var(--solid-fg); font-size: 12.5px; line-height: 1.5; box-shadow: 0 14px 34px -10px var(--shadow);
  pointer-events: none; opacity: 0; transform: translateY(4px); transition: opacity .15s, transform .15s }
.tip.on { opacity: 1; transform: none }
.tip .t { display: block; font-weight: 600; margin-bottom: 3px }

.dock { position: fixed; z-index: 5; left: 50%; transform: translateX(-50%); bottom: 16px;
  display: flex; gap: 4px; padding: 6px; border-radius: var(--r-pill); max-width: calc(100vw - 24px); overflow-x: auto }
.dock button { font: inherit; font-size: 13px; font-weight: 500; color: var(--ink-2); background: transparent; border: 0; padding: 9px 15px; border-radius: var(--r-pill); cursor: pointer; transition: background .2s, color .2s; white-space: nowrap }
.dock button:hover { color: var(--ink) }
.dock button[aria-current="page"] { background: var(--card-hi); color: var(--ink); box-shadow: 0 4px 14px -6px var(--shadow) }
button:focus-visible, [tabindex]:focus-visible { outline: 2px solid var(--me); outline-offset: 2px }

@media (prefers-reduced-motion: reduce) { .view { animation: none } .card, .tip, .dock button { transition: none } }
@media (max-width: 860px) { .tiles { grid-template-columns: repeat(2, minmax(0, 1fr)) } .bar .chip { display: none } }
@media (max-width: 520px) {
  .who span { display: none }
  .fc { grid-template-columns: minmax(0, 1fr) auto }
  .fc .name { grid-column: 1 / -1; margin-top: 6px }
  .tile .big { font-size: 22px }
  .dock button { padding: 9px 10px; font-size: 12.5px }
}
</style>
</head>
<body>
<div class="room" aria-hidden="true"><i class="panel"></i><i class="shelf"></i><i class="window"></i><i class="receipt"></i><i class="lamp"></i><i class="sofa"></i><i class="plant"></i><i class="table"></i></div>

<div class="app">
  <header class="bar glass">
    <div class="who" data-tip="who" tabindex="0"><b>ST</b><span id="seller">Seller</span></div>
    <div class="mid"><span class="orb" aria-hidden="true"></span><span id="midline">Sales tax and economic nexus</span></div>
    <span class="chip num" data-tip="data" tabindex="0" id="chip">as of</span>
    <button type="button" class="theme" id="theme" aria-label="Switch light or dark theme">Dark</button>
  </header>
  <main class="stage glass" id="stage"></main>
</div>

<nav class="dock glass" aria-label="Views">
  <button type="button" data-view="overview">Overview</button>
  <button type="button" data-view="nexus">Nexus</button>
  <button type="button" data-view="tax">Tax by jurisdiction</button>
  <button type="button" data-view="calendar">Filing calendar</button>
  <button type="button" data-view="certs">Certificates</button>
</nav>
<div class="tip" id="tip" role="tooltip"></div>

<script>
const D = __DATA__;
const TIPS = {
  who: `<span class="t">Seller</span>The business this report is for. In the bundled demo it is fictional.`,
  data: `<span class="t">Data</span>Every number comes from the rate, rule and sales tables given to the tool. The demo tables are synthetic.`,
  pct: `<span class="t">% of threshold</span>Sales or transactions in the measurement window divided by the state threshold. For an AND rule the lower of the two counts; for an OR rule the higher.`,
  warn: `<span class="t">Watch line</span>The dark tick is the warn level (80% by default). Bars past it are flagged as approaching.`,
  window: `<span class="t">Measurement window</span>The period the state looks at: previous or current calendar year, a rolling 12 months, or the previous four calendar quarters.`,
  roll: `<span class="t">Roll forward</span>When a due date lands on a weekend or holiday it moves to the next business day.`,
  round: `<span class="t">Rounding</span>Each state rounds half up either per line (each line and jurisdiction) or once per invoice per jurisdiction.`,
  cert: `<span class="t">Certificates</span>An exempt sale needs a certificate valid on the sale date. Expired or missing ones mean the sale was taxed and flagged.`
};
const stage = document.getElementById("stage"), tip = document.getElementById("tip");
const esc = s => String(s == null ? "" : s).replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
const info = k => `<span class="i" data-tip="${k}" tabindex="0" aria-label="What does this mean?">?</span>`;
const usd = v => v == null ? "n/a" : "$" + Number(v).toLocaleString("en-US", {minimumFractionDigits: 2, maximumFractionDigits: 2});
const pc = v => v == null ? "n/a" : Number(v).toFixed(1) + "%";
const STATUS = {nexus: ["bad", "Nexus, not registered"], approaching: ["warn", "Approaching"], registered: ["good", "Registered"], below: ["flat", "Below"], no_rule: ["flat", "No rule"]};
const pill = s => `<span class="pill ${STATUS[s][0]}">${STATUS[s][1]}</span>`;
const heatColor = v => v >= 100 ? "var(--bad)" : v >= 80 ? "var(--warn)" : "var(--good)";
const heat = v => v == null ? `<td class="n" style="color:var(--ink-3)">n/a</td>` :
  `<td class="heat" style="--hc:${heatColor(v)};--h:${Math.round(Math.min(v, 150) / 150 * 55 + 8)}%">${pc(v)}</td>`;

document.getElementById("seller").textContent = D.seller;
document.getElementById("chip").textContent = `${D.first} to ${D.asOf}`;
document.getElementById("midline").textContent = D.synthetic ? "Synthetic demo data, fictional rates" : "Sales tax and economic nexus";

function bars(rows) {
  return `<div class="fc">${rows.map(r => `<div class="row" tabindex="0" data-tip="n:${esc(r.state)}" aria-label="${esc(r.name)} ${pc(r.pct)}">
      <div class="name">${esc(r.name)}<small>${esc(r.state)}, ${esc(STATUS[r.status][1])}</small></div>
      <div class="ftrack"><i class="fill" style="width:${Math.min(r.pct, 150) / 1.5}%;--c:${heatColor(r.pct)}"></i>${r.warn == null ? "" : `<i class="base" style="left:${r.warn / 1.5}%"></i>`}<i class="base" style="left:${100 / 1.5}%;opacity:.35"></i></div>
      <div class="val num">${pc(r.pct)}</div></div>`).join("")}
    <div></div><div class="axis">${[0, 50, 100, 150].map(t => `<span class="num" style="left:${t / 1.5}%">${t}%</span>`).join("")}</div><div></div></div>`;
}

function overview() {
  const urgent = D.nexus.filter(n => n.status === "nexus"), near = D.nexus.filter(n => n.status === "approaching");
  const nextDue = D.calendar.find(p => p.due >= D.asOf);
  const maxM = Math.max(...D.months.map(m => m.tax), 1);
  return `<div class="head"><div><h1>Sales tax and nexus, as of ${esc(D.asOf)}</h1>
    <p class="sub">${D.invoices.toLocaleString()} invoices (${D.returns} returns) calculated per line and per jurisdiction. Nexus is checked against each state's own threshold and measurement window.</p></div><span class="tag">${esc(D.asOf)}</span></div>
  ${D.synthetic ? `<div class="banner"><b>Synthetic data.</b> ${esc(D.notice.replace(/^SYNTHETIC DATA:\s*/, ""))} Not tax advice.</div>` : ""}
  <div class="tiles">
    <div class="card lift tile solid"><span class="lbl">Tax collected</span><span class="big num">${usd(D.taxTotal)}</span><span class="note">all registered states, net of returns</span></div>
    <div class="card lift tile"><span class="lbl">Nexus, not registered</span><span class="big num">${urgent.length}</span>${urgent.length ? `<span class="pill bad">${urgent.map(n => esc(n.state)).join(", ")}</span>` : `<span class="pill good">none</span>`}</div>
    <div class="card lift tile"><span class="lbl">Approaching ${info("warn")}</span><span class="big num">${near.length}</span>${near.length ? `<span class="pill warn">${near.map(n => esc(n.state) + " " + pc(n.pct)).join(", ")}</span>` : `<span class="pill flat">none</span>`}</div>
    <div class="card lift tile"><span class="lbl">Next return due</span><span class="big num">${nextDue ? esc(nextDue.due) : "n/a"}</span><span class="pill flat">${nextDue ? esc(nextDue.state + " " + nextDue.label) : ""}</span></div>
  </div>
  <div class="grid2">
    <section class="card panel-card"><h2>Percent of nexus threshold ${info("pct")}</h2>
      <div class="legend"><span><i class="sw" style="--c:var(--good)"></i>Below 80%</span><span><i class="sw" style="--c:var(--warn)"></i>80 to 100%</span><span><i class="sw" style="--c:var(--bad)"></i>Over</span><span><i class="tk"></i>Warn line</span></div>
      ${bars(D.nexus.filter(n => n.status !== "no_rule"))}<p class="hint">Hover or tap a row for detail.</p></section>
    <section class="card panel-card"><h2>Tax collected, last 12 months</h2>
      <div class="cols">${D.months.map(m => `<div class="c" data-tip="m:${m.m}" tabindex="0"><div class="b" style="height:${(m.tax / maxM * 100).toFixed(1)}%"></div><span class="m num">${m.m.slice(2)}</span></div>`).join("")}</div>
      <p class="hint">By invoice date. Returns reduce the month they are dated in.</p></section>
  </div>`;
}

function nexus() {
  return `<div class="head"><div><h1>Economic nexus heat table</h1><p class="sub">Each state's rule as configured: dollar and/or transaction threshold, AND or OR, which sales count, and the measurement window.</p></div></div>
  <section class="card panel-card solid-read"><h2>States ${info("pct")} ${info("window")}</h2><div class="scroll"><table>
    <thead><tr><th>State</th><th>Status</th><th>Rule</th><th>Window</th><th class="n">Sales</th><th class="n">Txns</th><th class="n">% $</th><th class="n">% txns</th><th class="n">% threshold</th><th>Triggered</th><th>Action</th></tr></thead>
    <tbody>${D.nexus.map(n => `<tr><td class="nw"><b>${esc(n.state)}</b><br><span class="note">${esc(n.name)}</span></td><td>${pill(n.status)}</td><td>${esc(n.rule)}</td>
      <td class="num nw" style="font-size:12px">${n.window ? esc(n.window[0]) + "<br>to " + esc(n.window[1]) : ""}</td><td class="n num">${usd(n.dollars)}</td><td class="n num">${n.count}</td>
      ${heat(n.pd)}${heat(n.pc)}${heat(n.pct)}<td class="num nw">${esc(n.triggered || "")}</td>
      <td>${n.overdue ? `<span class="pill bad">${esc(n.action)}</span>` : esc(n.action)}</td></tr>`).join("")}</tbody></table></div>
    <p class="hint">Triggered is the first date the test was met. Registration due follows the state's rule (days after, first of next month, or next quarter).</p></section>`;
}

function tax() {
  const max = Math.max(...D.jur.map(j => j.tax), 1);
  const tot = D.jur.reduce((a, j) => a + j.tax, 0);
  return `<div class="head"><div><h1>Tax by jurisdiction</h1><p class="sub">State, county, city and special district tax collected, from the per-line calculation. Rates change on their effective dates.</p></div><span class="tag num">${usd(tot)}</span></div>
  <section class="card panel-card solid-read"><h2>Jurisdictions ${info("round")}</h2><div class="scroll"><table>
    <thead><tr><th>State</th><th>Jurisdiction</th><th>Level</th><th class="n">Taxable base</th><th class="n">Tax</th></tr></thead>
    <tbody>${D.jur.map(j => `<tr><td>${esc(j.state)}</td><td>${esc(j.name)}</td><td>${esc(j.level)}</td><td class="n num">${usd(j.base)}</td><td class="n num">${usd(j.tax)}</td></tr>`).join("")}
    <tr class="total"><td colspan="4">Total</td><td class="n num">${usd(tot)}</td></tr></tbody></table></div>
    <p class="hint">Origin-sourced states tax in-state sales at the ship-from location, so districts that exist only at customer addresses may not appear.</p></section>
  <section class="card panel-card"><h2>Share of tax</h2>
    <div class="fc">${D.jur.map(j => `<div class="row"><div class="name">${esc(j.name)}<small>${esc(j.state)}, ${esc(j.level)}</small></div>
      <div class="ftrack"><i class="fill" style="width:${(j.tax / max * 100).toFixed(1)}%;--c:${j.level === "state" ? "var(--me)" : j.level === "special" ? "var(--warn)" : "var(--good)"}"></i></div>
      <div class="val num">${usd(j.tax)}</div></div>`).join("")}</div>
    <div class="legend" style="margin-top:12px"><span><i class="sw" style="--c:var(--me)"></i>State</span><span><i class="sw" style="--c:var(--good)"></i>County or city</span><span><i class="sw" style="--c:var(--warn)"></i>Special district</span></div></section>`;
}

function calendarView() {
  return `<div class="head"><div><h1>Filing calendar</h1><p class="sub">Registered states only. Due dates follow each state's frequency and due day, rolled forward past weekends and US federal holidays.</p></div></div>
  <section class="card panel-card solid-read"><h2>Returns due ${info("roll")}</h2><div class="scroll"><table>
    <thead><tr><th>State</th><th>Frequency</th><th>Period</th><th>Covers</th><th>Nominal due</th><th>Due</th><th></th></tr></thead>
    <tbody>${D.calendar.map(p => `<tr><td>${esc(p.state)}</td><td>${esc(p.freq)}</td><td class="num">${esc(p.label)}</td><td class="num">${esc(p.start)} to ${esc(p.end)}</td>
      <td class="num">${esc(p.nominal)}</td><td class="num"><b>${esc(p.due)}</b></td>
      <td>${p.due < D.asOf ? `<span class="pill flat">past</span>` : ""} ${p.rolled ? `<span class="pill warn">rolled</span>` : ""}</td></tr>`).join("")}</tbody></table></div></section>`;
}

function certs() {
  const cls = {valid: "good", expired: "bad", not_yet_valid: "warn"};
  return `<div class="head"><div><h1>Exemption certificates</h1><p class="sub">${D.claims} sales claimed an exemption. ${D.issueCount} had no certificate valid on the sale date and were taxed and flagged.</p></div></div>
  <section class="card panel-card solid-read"><h2>On file ${info("cert")}</h2><div class="scroll"><table>
    <thead><tr><th>Certificate</th><th>Customer</th><th>State</th><th>Reason</th><th>Expires</th><th>Status</th></tr></thead>
    <tbody>${D.certs.map(c => `<tr><td class="num nw">${esc(c.id)}</td><td>${esc(c.customer)}</td><td>${esc(c.state)}</td><td>${esc(c.reason)}</td><td class="num nw">${esc(c.expires || "never")}</td>
      <td><span class="pill ${cls[c.status]}">${esc(c.status.replace(/_/g, " "))}</span>${c.soon ? ` <span class="pill warn">expires within 60d</span>` : ""}</td></tr>`).join("")}</tbody></table></div></section>
  <section class="card panel-card solid-read"><h2>Latest flagged claims</h2><div class="scroll"><table>
    <thead><tr><th>Invoice</th><th>Date</th><th>Customer</th><th>State</th><th>Problem</th><th class="n">Tax charged</th></tr></thead>
    <tbody>${D.issues.map(i => `<tr><td class="num nw">${esc(i.id)}</td><td class="num nw">${esc(i.date)}</td><td>${esc(i.customer)}</td><td>${esc(i.state)}</td><td><span class="pill bad">${esc(i.flag)}</span></td><td class="n num">${usd(i.tax)}</td></tr>`).join("")}</tbody></table></div>
    <p class="hint">Tax charged is zero when the seller was not registered in that state on the sale date (NOT_REGISTERED).</p></section>`;
}

function tipHTML(el) {
  const k = el.dataset.tip || "";
  if (k.startsWith("n:")) {
    const n = D.nexus.find(x => x.state === k.slice(2));
    return n ? `<span class="t">${esc(n.name)}</span>${esc(n.rule)}<br>Window ${n.window ? esc(n.window[0] + " to " + n.window[1]) : "n/a"}<br>Sales ${usd(n.dollars)}, ${n.count} txns<br>${pc(n.pct)} of threshold${n.triggered ? "<br>Triggered " + esc(n.triggered) : ""}${n.action ? "<br>" + esc(n.action) : ""}` : "";
  }
  if (k.startsWith("m:")) { const m = D.months.find(x => x.m === k.slice(2)); return m ? `<span class="t">${esc(m.m)}</span>Tax ${usd(m.tax)}` : "" }
  return TIPS[k] || "";
}
let tipFor = null;
function showTip(el) {
  const html = tipHTML(el);
  if (!html) return hideTip();
  tipFor = el; tip.innerHTML = html; tip.classList.add("on");
  const r = (el.classList.contains("row") ? el.querySelector(".ftrack") : el).getBoundingClientRect();
  const t = tip.getBoundingClientRect(), pad = 12;
  const left = Math.max(pad, Math.min(r.left + r.width / 2 - t.width / 2, innerWidth - t.width - pad));
  let top = r.top - t.height - 10;
  if (top < pad) top = Math.min(r.bottom + 10, innerHeight - t.height - pad);
  tip.style.left = left + "px"; tip.style.top = Math.max(pad, top) + "px";
}
function hideTip() { tipFor = null; tip.classList.remove("on") }
document.addEventListener("pointerover", e => {
  if (e.pointerType !== "mouse") return;
  const el = e.target.closest("[data-tip]");
  if (el && el !== tipFor) showTip(el); else if (!el && tipFor) hideTip();
});
document.addEventListener("click", e => {
  const el = e.target.closest("[data-tip]");
  if (el) { el === tipFor && e.pointerType !== "mouse" ? hideTip() : showTip(el) } else hideTip();
});
document.addEventListener("focusin", e => { const el = e.target.closest("[data-tip]"); if (el && e.target === el) showTip(el) });
document.addEventListener("focusout", hideTip);
document.addEventListener("keydown", e => { if (e.key === "Escape") hideTip() });
addEventListener("scroll", hideTip, {passive: true});

const root = document.documentElement, themeBtn = document.getElementById("theme");
const isDark = () => root.dataset.theme ? root.dataset.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
function syncTheme() { themeBtn.textContent = isDark() ? "Light" : "Dark" }
themeBtn.addEventListener("click", () => { root.dataset.theme = isDark() ? "light" : "dark"; syncTheme() });
const qTheme = new URLSearchParams(location.search).get("theme");
if (qTheme === "dark" || qTheme === "light") root.dataset.theme = qTheme;
syncTheme();

const VIEWS = {overview, nexus, tax, calendar: calendarView, certs};
function show(name, keepHash) {
  hideTip();
  const cur = VIEWS[name] ? name : "overview";
  stage.innerHTML = `<div class="view">${VIEWS[cur]()}</div>`;
  document.querySelectorAll(".dock button").forEach(b => b.dataset.view === cur ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current"));
  if (!keepHash) { try { history.replaceState(null, "", location.search + "#" + cur) } catch (_) {} scrollTo({top: 0}) }
}
document.querySelectorAll(".dock button").forEach(b => b.addEventListener("click", () => show(b.dataset.view)));
addEventListener("hashchange", () => show(location.hash.slice(1), true));
show(location.hash.slice(1), true);
</script>
</body>
</html>
"""
