#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Consolidated escaping, script-context, JSON-to-dashboard, and verify-dialog suite.

Merges the former test_dashboard_escapes_data, test_script_context_escaping,
test_json_to_dashboard, and test_verify_dialog suites into one in-process, pooled-browser
pass while preserving every security assertion and mutation control.
"""
from __future__ import annotations

import contextlib
import csv
import io
import json
import pathlib
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _harness  # noqa: E402
import pw_pool  # noqa: E402

ROOT = _harness.ROOT
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))
import verify_dashboard  # noqa: E402

HTML_PAYLOAD = '<img src=x onerror="window.__injected=(window.__injected||0)+1"><b class="inj">x</b>'
SCRIPT_PAYLOAD = "</script><img src=x onerror=alert(1)>"
DIALOG_ONLY = '<svg onload="alert(1)"></svg>'
ESC_LINE = re.compile(r'const esc = \(v\) => String\(v \?\? ""\)\.replace\(/\[&<>"\']/g')
SALES_DATA = ROOT / "examples" / "01-hello-dashboard" / "salgsdata.csv"
EX_JSON = ROOT / "examples" / "30-json-to-dashboard"


def write_csv(path: pathlib.Path, head: list[str], rows: list[list[str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(head)
        w.writerows(rows)


def run_verify_inproc(path: pathlib.Path) -> tuple[int, str]:
    buf, saved_argv = io.StringIO(), sys.argv[:]
    sys.argv = ["verify_dashboard.py", str(path)]
    try:
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            try:
                rc = verify_dashboard.main()
            except SystemExit as exc:
                rc = 0 if exc.code in (None, 0) else (exc.code if isinstance(exc.code, int) else 1)
    finally:
        sys.argv = saved_argv
    return (rc or 0), buf.getvalue()


def test_script_context(s: _harness.Suite, tmp: pathlib.Path) -> None:
    print("\n1. Script-context escaping across dashboard, survey, and cube builders")
    write_csv(tmp / "sc-clean.csv", ["Region", "Produkt", "Belop", "Maaned"], [["Oslo", "A", "100", "2026-01"]])
    write_csv(tmp / "sc-cell.csv", ["Region", "Produkt", "Belop", "Maaned"], [[SCRIPT_PAYLOAD, "A", "100", "2026-01"]])
    write_csv(tmp / "sc-col.csv", ["Region", "Produkt", "Belop", "Maaned", SCRIPT_PAYLOAD], [["Oslo", "A", "100", "2026-01", "x"]])
    dash = ["--title", "T", "--dimension", "Produkt", "--measure", "Belop", "--time", "Maaned",
            "--filters", "Region,Produkt", "--requested-by", "r"]

    def build_and_check(label: str, builder: str, args: list[str], out: pathlib.Path) -> None:
        r = _harness.call_builder(builder, [*args, "--out", str(out)])
        s.chk(r.returncode == 0 and out.is_file(), f"{label}: builds", r.stderr[-250:])

    def verdict(label: str, clean: pathlib.Path, hostile: pathlib.Path) -> None:
        good, bad = clean.read_text("utf-8"), hostile.read_text("utf-8")
        s.eq(f"{label}: same </script> count as benign build", bad.count("</script>"), good.count("</script>"))
        s.chk("<img" not in bad and "\\u003c/script" in bad, f"{label}: payload escaped as \\u003c/script")

    build_and_check("dash clean", "build_dashboard", ["--data", str(tmp / "sc-clean.csv"), *dash, "--source", "s"], tmp / "d-clean.html")
    build_and_check("dash cell", "build_dashboard", ["--data", str(tmp / "sc-cell.csv"), *dash, "--source", "s"], tmp / "d-cell.html")
    build_and_check("dash source", "build_dashboard", ["--data", str(tmp / "sc-clean.csv"), *dash, "--source", SCRIPT_PAYLOAD], tmp / "d-src.html")
    build_and_check("dash col", "build_dashboard",
                    ["--data", str(tmp / "sc-col.csv"), "--title", "T", "--dimension", "Produkt", "--measure", "Belop",
                     "--time", "Maaned", "--filters", "Region,Produkt," + SCRIPT_PAYLOAD, "--requested-by", "r", "--source", "s"],
                    tmp / "d-col.html")
    for lbl, p in (("dash cell", tmp / "d-cell.html"), ("dash source", tmp / "d-src.html"), ("dash col", tmp / "d-col.html")):
        verdict(lbl, tmp / "d-clean.html", p)

    write_csv(tmp / "sv-clean.csv", ["Enhet", "Sporsmal", "Svar"], [["Oslo", "Q", "3 Verken"]])
    write_csv(tmp / "sv-evil.csv", ["Enhet", "Sporsmal", "Svar"], [[SCRIPT_PAYLOAD, "Q", "3 Verken"]])
    surv = ["--title", "S", "--segments", "Enhet", "--question-col", "Sporsmal", "--answer-col", "Svar"]
    build_and_check("survey clean", "build_survey_dashboard", ["--data", str(tmp / "sv-clean.csv"), *surv], tmp / "sv-clean.html")
    build_and_check("survey evil", "build_survey_dashboard", ["--data", str(tmp / "sv-evil.csv"), *surv], tmp / "sv-evil.html")
    verdict("survey cell", tmp / "sv-clean.html", tmp / "sv-evil.html")

    write_csv(tmp / "cb-clean.csv", ["Team", "Maaned", "Belop"], [["A", "2026-01", "10"], ["B", "2026-02", "20"]])
    write_csv(tmp / "cb-evil.csv", [SCRIPT_PAYLOAD, "Maaned", "Belop"], [["A", "2026-01", "10"], ["B", "2026-02", "20"]])
    cube = ["--time", "Maaned", "--time-grain", "month", "--measures", "Belop:sum", "--title", "T", "--requested-by", "r"]
    build_and_check("cube clean", "build_cube_dashboard", ["--data", str(tmp / "cb-clean.csv"), "--dims", "Team", *cube], tmp / "cb-clean.html")
    build_and_check("cube evil", "build_cube_dashboard", ["--data", str(tmp / "cb-evil.csv"), "--dims", SCRIPT_PAYLOAD, *cube], tmp / "cb-evil.html")
    verdict("cube dim", tmp / "cb-clean.html", tmp / "cb-evil.html")

    write_csv(tmp / "chars.csv", ["Region", "Produkt", "Belop", "Maaned"], [["A & B > C\u2028D", "Tromsø", "100", "2026-01"]])
    build_and_check("chars", "build_dashboard", ["--data", str(tmp / "chars.csv"), *dash, "--source", "s"], tmp / "d-chars.html")
    chars = (tmp / "d-chars.html").read_text("utf-8")
    s.chk("\\u0026" in chars and "\\u003e" in chars and "\\u2028" in chars, "chars: &, >, U+2028 escaped")
    start = chars.index("window.DASHBOARD_DATA=") + len("window.DASHBOARD_DATA=")
    rows, _ = json.JSONDecoder().raw_decode(chars[start:])
    s.chk(any(r.get("Produkt") == "Tromsø" and r.get("Region") == "A & B > C\u2028D" for r in rows),
          "chars: benign non-ASCII and escaped cell round-trip")


def test_json_to_dashboard(s: _harness.Suite, tmp: pathlib.Path) -> None:
    print("\n2. Example 30: JSON, CSV, HTML agreement and two-line order guard")
    payload = json.loads((EX_JSON / "ordrer.json").read_text("utf-8"))
    records = payload["records"]
    total = sum(r["amountNok"] for r in records)
    s.eq("JSON total count & amount", (payload["total"], len(records), total), (len(records), 27, 3_363_390))
    csv_rows = (EX_JSON / "salg.csv").read_text("utf-8").strip().splitlines()
    s.eq("CSV header, rows, sum, months",
         (csv_rows[0], len(csv_rows), sum(int(r.split(",")[-1]) for r in csv_rows[1:]),
          sorted({r.split(",")[0] for r in csv_rows[1:]})),
         ("Maaned,Region,Produkt,Kanal,Belop", len(records) + 1, total, ["2026-01", "2026-02", "2026-03"]))
    html = (EX_JSON / "ordrer.html").read_text("utf-8")
    flat = re.sub(r"[ \u00a0]", "", html)
    s.chk(str(total) in flat and ('"rows":27' in flat or "27 rader" in html)
          and "ordrer.json" in html and "Prosjekteier" in html,
          "ordrer.html carries total, row count, source, and provenance")
    sub = tmp / "ex30"
    sub.mkdir()
    broken = json.loads(json.dumps(payload))
    broken["records"][0]["lines"].append({"product": "Rapportør", "canal": "Web"})
    (sub / "ordrer.json").write_text(json.dumps(broken), "utf-8")
    (sub / "flatten.py").write_text((EX_JSON / "flatten.py").read_text("utf-8"), "utf-8")
    r = subprocess.run([sys.executable, str(sub / "flatten.py")], capture_output=True, text=True)
    s.chk(r.returncode != 0 and records[0]["id"] in (r.stdout + r.stderr),
          "a two-line order stops flatten.py and names the order")


def test_browser_escaping_and_dialogs(s: _harness.Suite, tmp: pathlib.Path) -> None:
    print("\n3. Browser innerHTML escaping (+ esc() mutation) & verify_dashboard dialog/balance checks")
    if not pw_pool.activate():
        s.chk(False, "Playwright is installed", "uv sync --extra verify && uv run playwright install chromium")
        return
    from playwright.sync_api import sync_playwright

    # 3a. innerHTML escaping (bundled, paired with poisoned data.js, and esc()-disabled mutant)
    data = tmp / "esc.csv"
    write_csv(data, ["Region", "Produkt", "Belop", "Maaned", "Merknad" + HTML_PAYLOAD], [
        [HTML_PAYLOAD, "A", "100", "2026-01", "fritekst " + HTML_PAYLOAD],
        ["Bergen", "B", "200", "2026-02", "vanlig"],
        ["Oslo", "A", "300", "2026-03", "vanlig"],
    ])
    bundled, paired, mutant = tmp / "bundled" / "d.html", tmp / "paired" / "d.html", tmp / "mutant.html"
    for mode, out in (("bundled", bundled), ("paired", paired)):
        r = _harness.call_builder("build_dashboard", [
            "--data", str(data), "--title", "Escape test", "--dimension", "Produkt",
            "--measure", "Belop", "--time", "Maaned", "--filters", "Region,Produkt",
            "--source", "test", "--requested-by", "test", "--mode", mode, "--out", str(out),
        ])
        s.chk(r.returncode == 0, f"{mode}: builds")
    djs = paired.parent / "data.js"
    txt = djs.read_text("utf-8")
    txt, n1 = re.subn(r'("source"\s*:\s*)"[^"]*"', lambda m: m.group(1) + '"' + HTML_PAYLOAD.replace('"', '\\"') + '"', txt, count=1)
    txt, n2 = re.subn(r'("generated"\s*:\s*)"[^"]*"', lambda m: m.group(1) + '"' + HTML_PAYLOAD.replace('"', '\\"') + '"', txt, count=1)
    djs.write_text(txt, "utf-8")
    s.chk(n1 == 1 and n2 == 1, "paired: poisoned data.js source and generated")

    mut_html, n_esc = ESC_LINE.subn('const esc = (v) => String(v ?? "").replace(/(?!)/g', bundled.read_text("utf-8"))
    mutant.write_text(mut_html, "utf-8")
    s.eq("mutant: esc() disabled cleanly", n_esc, 1)

    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_page()

            def probe(path: pathlib.Path) -> dict:
                page.goto(path.as_uri(), wait_until="load")
                page.wait_for_selector("#tbl tbody tr")
                return page.evaluate("""() => ({
                  injected: window.__injected || 0,
                  parsed: document.querySelectorAll('b.inj').length,
                  text: document.body.innerText,
                  header: [...document.querySelectorAll('#tbl th')].some(th => th.textContent.includes('<img')),
                  option: [...document.querySelectorAll('#controls option')].some(o => o.textContent.includes('<img')),
                  rows: document.querySelectorAll('#tbl tbody tr').length,
                  meta: (document.getElementById('meta') || {}).textContent || '',
                })""")

            for name, path in (("bundled", bundled), ("paired", paired)):
                r = probe(path)
                s.chk(r["injected"] == 0 and r["parsed"] == 0 and "<img" in r["text"]
                      and r["header"] and r["option"] and r["rows"] == 3,
                      f"{name}: hostile markup rendered as plain text (0 injected, 3 rows)", str(r))
                if name == "paired":
                    s.eq("paired: data.js source/generated markup stays text", r["meta"].count("<img"), 2)
                page.select_option("#controls select[data-col='Region']", value=HTML_PAYLOAD)
                page.wait_for_function("document.querySelectorAll('#tbl tbody tr').length === 1", timeout=2500)
                s.eq(f"{name}: filter on hostile value leaves 1 row",
                     page.evaluate("document.querySelectorAll('#tbl tbody tr').length"), 1)
            rm = probe(mutant)
            s.chk(rm["injected"] > 0 and rm["parsed"] > 0, "mutant: payload runs when esc() is disabled")
        finally:
            browser.close()

    # 3b. verify_dashboard dialog & script-balance gate (in-process with pooled Chromium)
    clean = tmp / "vd-clean.html"
    r_clean = _harness.call_builder("build_dashboard", [
        "--data", str(SALES_DATA), "--title", "Salg per region og produkt 2026",
        "--dimension", "Produkt", "--measure", "Belop", "--time", "Maaned",
        "--filters", "Region,Produkt,Kanal", "--source", "Eksempeldata (syntetisk) - salgsdata.csv",
        "--requested-by", "Prosjekteier", "--out", str(clean),
    ])
    s.chk(r_clean.returncode == 0 and clean.is_file(), "dialog clean: builds")
    clean_html = clean.read_text("utf-8")
    rc0, out0 = run_verify_inproc(clean)
    s.chk(rc0 == 0 and "✓ PASS" in out0 and "✓ script-balance" in out0 and "✓ dialog" in out0,
          "dialog clean: verify_dashboard passes with balanced scripts and no dialog")

    # Inject raw </script><img onerror=alert(1)> into window.DASHBOARD_DATA
    marker = "window.DASHBOARD_DATA="
    start = clean_html.index(marker) + len(marker)
    end = clean_html.index("</script>", start)
    block = clean_html[start:end]
    rows, _ = json.JSONDecoder().raw_decode(block)
    hostile = json.dumps(SCRIPT_PAYLOAD, ensure_ascii=False)
    injected_html = None
    for row in rows:
        for val in row.values():
            if isinstance(val, str) and val:
                for dumped in (json.dumps(val, ensure_ascii=False), json.dumps(val)):
                    if dumped in block:
                        injected_html = clean_html[:start] + block.replace(dumped, hostile, 1) + clean_html[end:]
                        break
            if injected_html:
                break
        if injected_html:
            break
    assert injected_html is not None
    injected = tmp / "vd-injected.html"
    injected.write_text(injected_html, "utf-8")
    s.eq("dialog surgery adds 1 </script>", injected_html.count("</script>") - clean_html.count("</script>"), 1)
    rc1, out1 = run_verify_inproc(injected)
    s.chk(rc1 != 0 and "✗ script-balance" in out1 and "had no open script" in out1
          and "injected dialog: 1" in out1 and "✓ PASS" not in out1,
          "dialog surgery: fails script-balance and dialog checks")

    dialog = tmp / "vd-dialog.html"
    dialog.write_text(clean_html.replace("</body>", DIALOG_ONLY + "\n</body>", 1), "utf-8")
    rc2, out2 = run_verify_inproc(dialog)
    s.chk(rc2 != 0 and "✓ script-balance" in out2 and "injected dialog: 1" in out2 and "✓ PASS" not in out2,
          "dialog-only: balanced scripts still fail on injected dialog")


def main() -> int:
    s = _harness.Suite()
    with tempfile.TemporaryDirectory(prefix="tun-esc-dlg-") as td:
        tmp = pathlib.Path(td)
        test_script_context(s, tmp)
        test_json_to_dashboard(s, tmp)
        test_browser_escaping_and_dialogs(s, tmp)
    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
