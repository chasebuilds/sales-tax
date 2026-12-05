# sales-tax

US sales tax calculator and economic nexus tracker for small online sellers. It is driven entirely by rate and rule tables that you supply, uses `Decimal` for every amount, and has no runtime dependencies beyond the Python standard library.

> **Read this first.** This is a portfolio project. It is **not tax advice**, it has **not been reviewed by a tax professional**, and it ships **only fictional rates**: the bundled states ("State A" to "State E"), counties, cities, districts, ZIP ranges, rates, thresholds, customers and sales are all made up. It is not affiliated with Avalara, TaxJar, Vertex, the Streamlined Sales Tax project or any state. To use it for anything real you must load your own verified tables and check the results with someone qualified.

![Overview, light theme](docs/overview-light.png)

## What it does

| Area | What you get |
|---|---|
| Rate model | Jurisdictions layered by level (state, county, city, special district), each with dated rate changes and an optional end date. A ZIP+4 range table maps addresses to the set of jurisdictions. |
| Sourcing | Per state: `destination`, `origin` (intrastate sales taxed at the ship-from location, interstate at the destination), or `hybrid` (intrastate state, county and city at origin, special districts at destination). |
| Taxability | Per state and category (`general`, `clothing`, `grocery`, `digital`, `saas`): exempt, exempt at some levels only, reduced rate at a level, per-item price thresholds (`full`: item at or under the threshold is exempt; `excess`: only the part over it is taxed). |
| Shipping | Per state: `taxable`, `exempt`, `exempt_if_separate` (bundled shipping is taxable), `proportional` (taxed in the share of taxable items). |
| Certificates | Per customer, state, reason, issue and expiry dates. An exempt claim needs a certificate valid on the sale date; otherwise the sale is taxed and flagged `CERT_EXPIRED`, `CERT_MISSING` or `CERT_NOT_YET_VALID`. |
| Calculation | Tax per line and jurisdiction, half-up rounding per line or per invoice (per state), returns and credits that reverse tax at the original sale date's rates, marketplace sales left to the marketplace, no collection before registration. |
| Nexus | Per state dollar and/or transaction thresholds joined by AND or OR, which sales count (gross, retail only, or taxable only; marketplace in or out), meet or exceed, measurement period (previous or current calendar year, either one, rolling 12 months, previous four quarters), the first date the test was met, and when registration is due. Dashboard of % of threshold. |
| Filing | Per registered state frequency (monthly, quarterly, annual), due day and month offset, roll forward past weekends and US federal holidays (plus your own dates), and a return worksheet per state and period. |
| Output | Text, CSV, JSON, Markdown, and a self-contained frosted-glass HTML report (nexus heat table, tax by jurisdiction, filing calendar, certificates) with light and dark themes. |

## Install

Python 3.11 or newer. No runtime dependencies.

```bash
python -m venv .venv
. .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
sales-tax demo --html report.html
```

The PyPI name `sales-tax` returned 404 when checked on 2026-12-05 (https://pypi.org/pypi/sales-tax/json), so the distribution name is `sales-tax`. It has not been published.

## Commands

Every command except `demo` takes `--rules rules.json --sales sales.json|sales.csv`, plus `--format text|csv|json|md` and `--output FILE`. Without `--rules` the bundled synthetic demo is used and a note goes to stderr.

| Command | What it prints |
|---|---|
| `sales-tax calc [--invoice ID] [--limit N]` | Invoices with subtotal, shipping, tax, flags, and tax by jurisdiction. `--invoice` shows each line by jurisdiction with the unrounded tax. |
| `sales-tax nexus [--as-of DATE] [--html FILE] [--fail-on-nexus]` | Nexus dashboard. `--fail-on-nexus` exits 2 when a state has nexus and no registration (for scheduled checks). |
| `sales-tax certs [--as-of DATE] [--within DAYS]` | Certificate status, ones expiring soon, and every exempt claim that was taxed because of a certificate problem. |
| `sales-tax calendar [--year Y \| --from D --to D] [--state S]` | Filing periods with nominal and rolled due dates. |
| `sales-tax returns --state S --period 2026-10\|2026-Q3\|2026` | Return worksheet: gross, returns, marketplace, exempt, non-taxable, taxable, tax by jurisdiction. |
| `sales-tax demo [--out DIR] [--html FILE]` | Runs everything on the synthetic demo; `--out` writes its `rules.json` and `sales.json` so you can see the formats. |

## Input formats

**Rules JSON** (see `examples/handcheck-rules.json` or run `sales-tax demo --out demo-data`):

```json
{
  "jurisdictions": [{"id": "Y", "name": "State Y", "level": "state", "state": "SY",
                     "rates": [{"from": "2020-01-01", "rate": "4.00"}], "ends": null}],
  "zip_ranges": [{"low": "00200-0000", "high": "00200-4999", "jurisdictions": ["Y", "Y1", "Y1c", "Y1t"]}],
  "states": {"SY": {"sourcing": "destination", "rounding": "line", "shipping": "taxable",
                    "categories": {"clothing": {"threshold": "110.00", "threshold_mode": "full"},
                                   "grocery": {"exempt_levels": ["state"]}},
                    "nexus": {"sales_threshold": "100000", "txn_threshold": 200, "operator": "or",
                              "basis": "gross", "include_marketplace": true,
                              "period": "previous_or_current_year", "register": "days_after", "register_days": 30},
                    "filing": {"frequency": "monthly", "due_day": 20}}},
  "seller": {"name": "...", "origin": "00200-0100", "registrations": {"SY": "2020-01-01"}},
  "certificates": [{"id": "K1", "customer": "C2", "state": "SY", "reason": "resale",
                    "issued": "2024-01-01", "expires": "2025-06-30"}]
}
```

Rates are percents as strings. Amounts must be strings or integers: floats are refused so binary rounding never sneaks in. ZIP ranges may not overlap, and each range needs exactly one state-level jurisdiction. A 5-digit ZIP is accepted only when it does not span ranges with different jurisdictions; otherwise the tool asks for the ZIP+4.

**Sales CSV**, one row per line item (invoice-level columns are read from the first row of each invoice):

```
invoice_id,date,customer,ship_to,ship_from,channel,claim_exempt,shipping,shipping_separate,kind,original_id,original_date,sku,category,qty,unit_price
```

`channel` is `direct` or `marketplace`; `kind` is `sale` or `return`. A return lists positive quantities and prices; the tool negates them and uses `original_date` for rates, sourcing and certificate checks.

## Hand-checked examples

`examples/handcheck-rules.json` and `examples/handcheck-sales.csv` are tiny fictional tables. These results were worked by hand and are pinned in the tests (`tests/test_output_cli.py`, `tests/test_calc.py`). Inside City Y1c the layers are 4% + 1.25% + 1% + 0.375% = 6.625%.

| Invoice | Setup | By hand | Tool |
|---|---|---|---|
| H1 | 2 x 19.99 and 1 x 7.15, per-line rounding | Line 1: 1.5992 to 1.60, 0.49975 to 0.50, 0.3998 to 0.40, 0.149925 to 0.15. Line 2: 0.286 to 0.29, 0.089375 to 0.09, 0.0715 to 0.07, 0.0268125 to 0.03. Sum 3.13 | 3.13 |
| H2 | three 0.10 items at 5%, per-invoice rounding | 0.015 to 0.02 (per line it would be 0.01 x 3 = 0.03) | 0.02 |
| H3 | two 60.00 shirts, a 120.00 coat (clothing exempt at or under 110 per item), 20.00 grocery exempt at state level only | State 120 x 4% = 4.80; county 1.50 + 0.25; city 1.20 + 0.20; transit 0.45 + 0.075 to 0.08. Sum 8.48 | 8.48 |
| H4 | exempt claim on 2025-07-02, certificate expired 2025-06-30 | Taxed in full: 100 x 6.625% = 6.625, per jurisdiction 4.00 + 1.25 + 1.00 + 0.375 to 0.38 = 6.63, flagged `CERT_EXPIRED` | 6.63, `CERT_EXPIRED` |
| H5 | return of one 19.99 lamp from H1 | -0.7996 to -0.80, -0.249875 to -0.25, -0.1999 to -0.20, -0.0749625 to -0.07 = -1.32 | -1.32 |

```
$ sales-tax calc --rules examples/handcheck-rules.json --sales examples/handcheck-sales.csv --invoice H3
...
Invoice H3 tax by jurisdiction
jurisdiction  level      base   tax
State Y       state    120.00  4.80
County Y1     county   140.00  1.75
City Y1c      city     140.00  1.40
Y1 Transit    special  140.00  0.53
Total                          8.48
```

Other hand-built cases in the tests: origin vs destination vs hybrid sourcing in both directions, an interstate sale into an origin state, excess-over-threshold clothing (200 over 175 by 25, x 2 = 50, x 5% = 2.50), proportional shipping (half the items taxable so half the shipping is taxed), a rate change on 2025-07-01, a special district that ends, returns at the original date's rate, symmetric negative rounding, and a return worksheet with sales, a return, a marketplace sale, an exempt sale, a non-taxable SaaS line and a missing certificate.

## Nexus tracker

The test is run on every candidate date (each sale date, each 1 January and each quarter start) up to `--as-of`, using the window(s) for that date:

| Period | Window tested on date d | Can first trigger on |
|---|---|---|
| `current_year` | 1 Jan of d's year to d | a sale date |
| `previous_year` | the whole previous calendar year | 1 January |
| `previous_or_current_year` | both of the above; either one meeting the test counts | either |
| `rolling_12_months` | the 12 months ending on d | a sale date |
| `previous_four_quarters` | the four complete calendar quarters before d's quarter | a quarter start |

Each period has hand-built sales histories in `tests/test_nexus.py`, including a rolling window where a sale one day older drops out, a leap-day window, AND vs OR, meet vs exceed, retail-only and taxable-only bases, and marketplace exclusion. Once triggered, a state stays flagged (the tool does not model losing nexus).

Demo result (synthetic data, as of 2026-11-30):

| State | Status | Rule (fictional) | % of threshold | Triggered | Action |
|---|---|---|---:|---|---|
| XC | nexus | $70,000, gross incl. marketplace, rolling 12 months | 104.6% | 2026-08-06 | register by 2026-10-01 (overdue) |
| XD | approaching | $100,000 OR 200 txns, marketplace excluded, previous four quarters | 94.5% (by count) | | watch |
| XA | registered | $100,000 OR 200 txns, previous or current year | 192.0% | 2024-07-11 | registered 2023-01-01 |
| XB | registered | $100,000 AND 100 txns, retail only, current year | 39.8% (AND takes the lower) | | registered 2024-03-01 |
| XE | below | over $25,000 taxable sales, previous year | 40.0% | | |

![Nexus heat table](docs/nexus.png)

## HTML report

`sales-tax demo --html report.html` (or `sales-tax nexus --html report.html` on your own data) writes one self-contained file: no external scripts, fonts, stylesheets or images. It has five views (overview, nexus heat table, tax by jurisdiction, filing calendar, certificates), a light and dark theme toggle (also `?theme=dark` in the URL), hover and keyboard tooltips, and it honours `prefers-reduced-motion`. A generated copy is in `docs/example-report.html`.

| | |
|---|---|
| ![Dark overview](docs/overview-dark.png) | ![Tax by jurisdiction](docs/tax-by-jurisdiction.png) |
| ![Filing calendar, dark](docs/filing-calendar-dark.png) | ![Certificates](docs/certificates.png) |

Screenshots were taken with headless Microsoft Edge (`--force-prefers-reduced-motion`, 1280 px wide).

## How real rules generally work (background)

The shipped data is fictional, but the model follows the general shape of real US rules:

- After the 2018 *Wayfair* decision, states can require remote sellers to collect once they pass an economic threshold. California's Department of Tax and Fee Administration describes a test where a remote seller must register once sales into California exceed $500,000 in the preceding or current calendar year, counting sales by the retailer and related persons, with collection required from 1 April 2019 and not retroactively (https://www.cdtfa.ca.gov/industry/wayfair.htm). That is the shape of the `previous_or_current_year` period with `trigger_on: exceed`. Other states use different amounts, transaction counts, AND or OR, and other windows, which is why every one of those is a setting here.
- The Streamlined Sales Tax project is a group of states working toward simpler, more uniform sales and use tax systems. Its site lists 23 full member states and one associate member and publishes rate and boundary files and taxability matrices (https://www.streamlinedsalestax.org/). The range-table and per-category design here is modelled loosely on that idea of separate boundary, rate and taxability tables; the tool does not read the real files.

No other sources were used. Nothing here should be read as a statement of any state's current law.

## Evaluation / limits

What is checked: 170+ tests, including every hand-computed invoice above, all five measurement periods with hand-built histories, due-date roll forward against a computed 2026 federal holiday list, CLI round trips in every output format, and a repo scan for stray characters. CI runs ruff and pytest on Ubuntu and Windows with Python 3.11 and 3.14.

What it does not do, honestly:

- **No real data.** No real rates, boundaries, thresholds or taxability rules ship with it, and none were verified. Real ZIP+4 boundaries do not follow jurisdiction lines cleanly; production systems geocode addresses to rooftop level.
- **Simplified taxability.** Five categories only. No sales tax holidays, use tax, local-only exemptions by product code, caps (for example single-article caps), tax-on-tax, excise taxes, or category-specific shipping rules. Proportional shipping uses each jurisdiction's general rate.
- **Rounding** is half up per line-and-jurisdiction or per invoice-and-jurisdiction. Some states round on the combined rate, use bracket tables, or allow a choice; those are not modelled.
- **Thresholds.** Nexus never ends once triggered; physical presence, affiliate and click-through nexus are not modelled; returns do not reduce threshold totals; "related persons" are not aggregated; registration-due rules are three simple forms.
- **Filing.** Only US federal holidays are computed (with Saturday to Friday and Sunday to Monday observance); state holidays must be added by hand. No prepayments, vendor discounts, electronic filing deadlines that differ from paper, or accelerated filers.
- **Certificates** are checked by customer, state and date only, not by reason validity, entity type or the goods bought.
- **Marketplace** sales are left entirely to the marketplace; mixed cases are not handled.
- The demo sales are random but seeded, so the demo numbers are stable across runs and Python versions tested (3.11 and 3.14).

## Development

```bash
pip install -e ".[dev]"
ruff check .
pytest -q
```

Layout: `src/sales_tax/` (`calc.py` per-line engine, `nexus.py` tracker, `filing.py` calendar and worksheets, `certs.py`, `jurisdictions.py`, `loader.py`, `report.py` renderers, `html_report.py`, `demo.py` synthetic data, `cli.py`), `tests/`, `examples/`, `docs/`.

## Related projects

- [receipt-cat](https://github.com/chasebuilds/receipt-cat): bank and card transaction categorizer without an LLM
- [ap-match](https://github.com/chasebuilds/ap-match): offline accounts-payable controls

## License

MIT, copyright (c) 2026 chasebuilds. See `LICENSE`.
