"""Renderers, the HTML report, the CLI, the synthetic demo and repo hygiene."""

from __future__ import annotations

import csv
import io
import json
import re
from datetime import date
from pathlib import Path

import pytest
from conftest import line, make_invoice, make_rules

from sales_tax import demo
from sales_tax.calc import calculate_all
from sales_tax.cli import main, period_bounds
from sales_tax.html_report import render_html, report_data
from sales_tax.loader import RulesError
from sales_tax.nexus import dashboard, sales_from_results
from sales_tax.report import Table, invoice_detail_tables, render

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def demo_run():
    rules = demo.demo_rules()
    results = calculate_all(demo.demo_invoices(), rules)
    statuses = dashboard(rules, sales_from_results(results), demo.demo_as_of())
    return rules, results, statuses


# ---------- renderers ----------

TABLE = Table("T", ["name", "amount"], [["a|b", __import__("decimal").Decimal("1234.5")]], notes=["n1"], numeric={"amount"})


def test_render_text_aligns_numbers():
    out = render([TABLE], "text")
    assert "T\n-" in out and "1,234.50" in out and "n1" in out


def test_render_csv_parses():
    rows = list(csv.reader(io.StringIO(render([TABLE], "csv"))))
    assert rows == [["name", "amount"], ["a|b", "1234.50"]]


def test_render_json_parses():
    data = json.loads(render([TABLE], "json"))
    assert data["tables"][0]["rows"] == [{"name": "a|b", "amount": "1234.50"}]
    assert "not tax advice" in data["disclaimer"]


def test_render_md_escapes_pipes():
    out = render([TABLE], "md")
    assert "| name | amount |" in out and "a\\|b" in out and "|---|---:|" in out


def test_invoice_detail_tables(rules):
    res = calculate_all([make_invoice([line("19.99", qty=2), line("7.15")], ship_to="00200-1000")], rules)[0]
    lines, totals = invoice_detail_tables(res)
    assert len(lines.rows) == 8  # 2 lines x 4 jurisdictions
    assert totals.rows[-1] == ["Total", "", "", res.tax]


# ---------- HTML ----------


def test_html_report_is_self_contained(demo_run):
    rules, results, statuses = demo_run
    html = render_html(report_data(rules, results, statuses, demo.demo_as_of()))
    assert html.startswith("<!doctype html>")
    assert not re.search(r"""(src|href)\s*=\s*["']?(https?:)?//""", html)
    assert "@import" not in html and "fonts.googleapis" not in html
    assert "prefers-reduced-motion" in html and 'data-theme="dark"' in html and "prefers-color-scheme: dark" in html
    assert "Synthetic" in html or "SYNTHETIC" in html


def test_html_escapes_script_close():
    html = render_html({"x": "</script><b>"})
    assert "</script><b>" not in html


def test_report_data_matches_dashboard(demo_run):
    rules, results, statuses = demo_run
    data = report_data(rules, results, statuses, demo.demo_as_of())
    assert [n["state"] for n in data["nexus"]] == [s.state for s in statuses]
    assert data["synthetic"] is True and data["invoices"] == len(results)


# ---------- synthetic demo ----------


def test_demo_data_is_labeled_synthetic():
    d = demo.demo_rules_dict()
    assert d["meta"]["synthetic"] is True
    assert all(j["state"] in {"XA", "XB", "XC", "XD", "XE"} for j in d["jurisdictions"])  # X-prefixed, not real USPS codes
    assert all(j["name"].split()[0] in {"State", "County", "City", "A1x", "C1"} for j in d["jurisdictions"])
    assert all(z["low"].startswith("000") for z in d["zip_ranges"])  # unassigned ZIP prefix, not a real place


def test_demo_nexus_story(demo_run):
    _, _, statuses = demo_run
    by = {s.state: s for s in statuses}
    assert by["XC"].status == "nexus" and by["XC"].register_by is not None and by["XC"].register_by < demo.demo_as_of()
    assert by["XD"].status == "approaching"
    assert by["XE"].status == "below"
    assert by["XA"].status == by["XB"].status == "registered"


def test_demo_is_deterministic():
    assert demo.demo_invoices_dicts()[:50] == demo.demo_invoices_dicts()[:50]


# ---------- CLI ----------


def test_cli_demo_writes_files_and_html(tmp_path, capsys):
    assert main(["demo", "--out", str(tmp_path), "--html", str(tmp_path / "r.html")]) == 0
    out = capsys.readouterr().out
    assert "SYNTHETIC" in out and "Nexus as of 2026-11-30" in out
    assert (tmp_path / "rules.json").exists() and (tmp_path / "sales.json").exists() and (tmp_path / "r.html").exists()


@pytest.fixture(scope="module")
def demo_files(tmp_path_factory):
    d = tmp_path_factory.mktemp("demo")
    assert main(["demo", "--out", str(d)]) == 0
    return ["--rules", str(d / "rules.json"), "--sales", str(d / "sales.json")]


def test_cli_calc_detail(demo_files, capsys):
    assert main(["calc", *demo_files, "--invoice", "INV-00001"]) == 0
    out = capsys.readouterr().out
    assert "INV-00001 tax by jurisdiction" in out and "Total" in out


def test_cli_calc_missing_invoice(demo_files, capsys):
    assert main(["calc", *demo_files, "--invoice", "NOPE"]) == 1


def test_cli_calc_limit_json(demo_files, capsys):
    assert main(["calc", *demo_files, "--limit", "5", "--format", "json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert len(data["tables"][0]["rows"]) == 5 and data["tables"][1]["title"] == "Tax by jurisdiction"


def test_cli_nexus_json_and_fail_flag(demo_files, capsys, tmp_path):
    assert main(["nexus", *demo_files, "--format", "json", "--html", str(tmp_path / "n.html")]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["tables"][0]["rows"][0]["state"] == "XC"
    assert main(["nexus", *demo_files, "--fail-on-nexus"]) == 2
    assert main(["nexus", *demo_files, "--fail-on-nexus", "--as-of", "2025-06-30"]) == 0


def test_cli_certs_md(demo_files, capsys):
    assert main(["certs", *demo_files, "--format", "md", "--within", "60"]) == 0
    out = capsys.readouterr().out
    assert "CERT-004" in out and "CERT_EXPIRED" in out and "CERT_MISSING" in out


def test_cli_calendar_year_csv(demo_files, capsys):
    assert main(["calendar", *demo_files, "--year", "2027", "--format", "csv", "--state", "XB"]) == 0
    rows = list(csv.reader(io.StringIO(capsys.readouterr().out)))
    assert [r[2] for r in rows[1:]] == ["2027-Q1", "2027-Q2", "2027-Q3", "2027-Q4"]


def test_cli_returns_worksheet(demo_files, capsys, tmp_path):
    out_file = tmp_path / "ws.txt"
    assert main(["returns", *demo_files, "--state", "XB", "--period", "2026-Q3", "--output", str(out_file)]) == 0
    text = out_file.read_text(encoding="utf-8")
    assert "Return worksheet XB 2026-07-01 to 2026-09-30" in text and "Tax due" in text


def test_cli_returns_needs_period(demo_files, capsys):
    assert main(["returns", *demo_files, "--state", "XB"]) == 1


def test_cli_bad_period_is_an_error(demo_files, capsys):
    assert main(["returns", *demo_files, "--state", "XB", "--period", "Q3"]) == 1
    assert "error" in capsys.readouterr().err


def test_cli_defaults_to_demo_with_note(capsys):
    assert main(["certs"]) == 0
    assert "SYNTHETIC demo" in capsys.readouterr().err


def test_cli_csv_sales(tmp_path, capsys):
    rules_path = tmp_path / "rules.json"
    rules_path.write_text(json.dumps(demo.demo_rules_dict()), encoding="utf-8")
    sales = tmp_path / "s.csv"
    sales.write_text(
        "invoice_id,date,customer,ship_to,sku,category,qty,unit_price\n"
        "Q1,2026-03-02,C01,00040-1234,MUG,general,2,10.00\n",
        encoding="utf-8",
    )
    assert main(["calc", "--rules", str(rules_path), "--sales", str(sales), "--format", "csv"]) == 0
    rows = list(csv.reader(io.StringIO(capsys.readouterr().out)))
    assert rows[2][0] == "Q1" and rows[2][9] == "NOT_REGISTERED"  # State D: not registered in the demo


def test_period_bounds():
    assert period_bounds("2026-02") == (date(2026, 2, 1), date(2026, 2, 28))
    assert period_bounds("2026-q4") == (date(2026, 10, 1), date(2026, 12, 31))
    assert period_bounds("2026") == (date(2026, 1, 1), date(2026, 12, 31))
    with pytest.raises(RulesError):
        period_bounds("26-1")


def test_unregistered_rules_without_sales(tmp_path, capsys):
    p = tmp_path / "rules.json"
    p.write_text(json.dumps(demo.demo_rules_dict()), encoding="utf-8")
    assert main(["calendar", "--rules", str(p), "--from", "2026-12-01", "--to", "2026-12-31"]) == 0
    assert "XA" in capsys.readouterr().out


def test_make_rules_helper_is_independent():
    a = make_rules({"SX": {"rounding": "invoice"}})
    assert make_rules().states["SX"].rounding == "line" and a.states["SX"].rounding == "invoice"


# ---------- hygiene ----------

TEXT_SUFFIXES = {".py", ".md", ".toml", ".yml", ".yaml", ".json", ".html", ".txt", ".csv", ".cfg", ".gitattributes", ".gitignore"}


def _text_files():
    for p in ROOT.rglob("*"):
        rel = p.relative_to(ROOT).parts
        if not p.is_file():
            continue
        if any(part in {"venv", ".venv", "node_modules", "__pycache__"} or part.endswith(".egg-info") for part in rel):
            continue
        if any(part.startswith(".") and part != ".github" for part in rel[:-1]):
            continue
        if p.suffix in TEXT_SUFFIXES or p.name in {"LICENSE", ".gitattributes", ".gitignore"}:
            yield p


def test_no_em_dash_anywhere():
    bad = chr(0x2014)
    hits = [str(p.relative_to(ROOT)) for p in _text_files() if bad in p.read_text(encoding="utf-8", errors="replace")]
    assert hits == []
    assert len(list(_text_files())) > 10


def test_example_report_has_no_external_resources():
    page = ROOT / "docs" / "example-report.html"
    if not page.exists():
        pytest.skip("docs/example-report.html not generated yet")
    html = page.read_text(encoding="utf-8")
    assert not re.search(r"""(src|href)\s*=\s*["']?(https?:)?//""", html)


@pytest.mark.parametrize(("invoice", "tax"), [("H1", "3.13"), ("H2", "0.02"), ("H3", "8.48"), ("H4", "6.63"), ("H5", "-1.32")])
def test_readme_handcheck_examples(invoice, tax, capsys):
    ex = ROOT / "examples"
    args = ["calc", "--rules", str(ex / "handcheck-rules.json"), "--sales", str(ex / "handcheck-sales.csv"),
            "--invoice", invoice, "--format", "json"]
    assert main(args) == 0
    totals = json.loads(capsys.readouterr().out)["tables"][1]["rows"]
    assert totals[-1]["tax"] == tax
