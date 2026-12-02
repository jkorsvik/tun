#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Data in a dashboard is text, never markup."""
from __future__ import annotations

import pathlib
import re
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _harness  # noqa: E402
import pw_pool  # noqa: E402

PAYLOAD = '<img src=x onerror="window.__injected=(window.__injected||0)+1"><b class="inj">x</b>'
ESC_LINE = re.compile(r'const esc = \(v\) => String\(v \?\? ""\)\.replace\(/\[&<>"\']/g')


def csv_field(s: str) -> str:
    return '"' + s.replace('"', '""') + '"'


def write_data(path: pathlib.Path) -> None:
    head = ["Region", "Produkt", "Belop", "Maaned", "Merknad" + PAYLOAD]
    rows = [[PAYLOAD, "A", "100", "2026-01", "fritekst " + PAYLOAD],
            ["Bergen", "B", "200", "2026-02", "vanlig"],
            ["Oslo", "A", "300", "2026-03", "vanlig"]]
    path.write_text("\n".join(",".join(csv_field(c) for c in r) for r in [head] + rows) + "\n", "utf-8")


def build(data: pathlib.Path, out: pathlib.Path, mode: str) -> bool:
    r = _harness.call_builder("build_dashboard", [
        "--data", str(data), "--title", "Escape test", "--dimension", "Produkt",
        "--measure", "Belop", "--time", "Maaned", "--filters", "Region,Produkt",
        "--source", "test", "--requested-by", "test", "--mode", mode, "--out", str(out)])
    return r.returncode == 0


def poison_data_js(out: pathlib.Path) -> bool:
    data_js = out.parent / "data.js"
    text = data_js.read_text("utf-8")
    new, n = re.subn(r'("source"\s*:\s*)"[^"]*"', lambda m: m.group(1) + '"' + PAYLOAD.replace('"', '\\"') + '"', text, count=1)
    new, k = re.subn(r'("generated"\s*:\s*)"[^"]*"', lambda m: m.group(1) + '"' + PAYLOAD.replace('"', '\\"') + '"', new, count=1)
    data_js.write_text(new, "utf-8")
    return n == 1 and k == 1


def probe(page, path: pathlib.Path) -> dict:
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


def main() -> int:
    s = _harness.Suite()
    if not pw_pool.activate():
        s.chk(False, "Playwright is installed", "uv sync --extra verify && uv run playwright install chromium")
        return s.finish()
    from playwright.sync_api import sync_playwright

    with tempfile.TemporaryDirectory(prefix="tun-escape-") as td, sync_playwright() as p:
        tmp = pathlib.Path(td)
        data = tmp / "data.csv"
        write_data(data)
        bundled, paired, mutant = tmp / "bundled" / "d.html", tmp / "paired" / "d.html", tmp / "mutant.html"
        s.chk(build(data, bundled, "bundled"), "bundled: builds")
        s.chk(build(data, paired, "paired"), "paired: builds")
        s.chk(poison_data_js(paired), "paired: payload written into data.js source and generated")

        mutated, n = ESC_LINE.subn('const esc = (v) => String(v ?? "").replace(/(?!)/g', bundled.read_text("utf-8"))
        mutant.write_text(mutated, "utf-8")
        s.eq("the mutant template has esc() disabled (the control is real)", n, 1)

        browser = p.chromium.launch()
        try:
            page = browser.new_page()
            for name, path in (("bundled", bundled), ("paired", paired)):
                r = probe(page, path)
                s.eq(f"{name}: no payload ran", r["injected"], 0)
                s.eq(f"{name}: no payload was parsed as markup", r["parsed"], 0)
                s.chk("<img" in r["text"], f"{name}: the payload shows as text")
                s.chk(r["header"], f"{name}: a column name with markup is a text header")
                s.chk(r["option"], f"{name}: a filter value with markup is a text option")
                s.eq(f"{name}: all 3 rows are in the table", r["rows"], 3)
                if name == "paired":
                    s.eq("paired: the data.js source line shows its markup as text", r["meta"].count("<img"), 2)
                page.select_option("#controls select[data-col='Region']", value=PAYLOAD)
                page.wait_for_function("document.querySelectorAll('#tbl tbody tr').length === 1", timeout=2500)
                s.eq(f"{name}: filtering on the markup value leaves its 1 row",
                     page.evaluate("document.querySelectorAll('#tbl tbody tr').length"), 1)
            r = probe(page, mutant)
            s.chk(r["injected"] > 0 and r["parsed"] > 0, "mutant: the payload runs without esc()", f"ran {r['injected']}, parsed {r['parsed']}")
        finally:
            browser.close()
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
