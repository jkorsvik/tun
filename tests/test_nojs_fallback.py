#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""No-JS fallback (Quick Look canary) for single-file and cube dashboards, with canary-deletion mutation."""
from __future__ import annotations

import csv
import pathlib
import re
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
DATA = ROOT / "examples" / "01-hello-dashboard" / "salgsdata.csv"
sys.path.insert(0, str(ROOT / "tests"))
from _harness import Suite, call_builder  # noqa: E402

ARGS = ["--title", "Salg per region og produkt 2026", "--dimension", "Produkt", "--measure", "Belop",
        "--time", "Maaned", "--filters", "Region,Produkt,Kanal",
        "--source", "Eksempeldata (syntetisk)", "--requested-by", "Prosjekteier"]
CUBE_ARGS = ["--dims", "region,kategori", "--time", "dato", "--time-grain", "month",
             "--measures", "belop:sum:kr,antall:sum", "--title", "Liten terning", "--requested-by", "Test"]
CUBE_CSV = "region,kategori,kanal,dato,belop,antall\nOslo,Mat,Nett,2026-01-05,120.5,3\nOslo,Reise,Nett,2026-01-19,80.0,1\nBergen,Mat,Filial,2026-02-02,45.25,2\nBergen,Reise,Filial,2026-02-16,300.0,5\n"
CANARY_RE = re.compile(r'<script>document\.documentElement\.className\+=" js"</script>')


def digits(text: str) -> str:
    return re.sub(r"\D", "", text)


def main() -> int:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("  ✗ playwright is not installed")
        return 1

    s = Suite()
    with DATA.open(encoding="utf-8") as fh:
        csv_rows = list(csv.DictReader(fh))
    rows_n = len(csv_rows)
    total = sum(float(r["Belop"].replace(",", ".")) for r in csv_rows)
    dims_n = len({r["Produkt"] for r in csv_rows})

    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        dash = tmp / "dash.html"
        s.chk(call_builder("build_dashboard", ["--data", str(DATA), *ARGS, "--out", str(dash)]).returncode == 0 and dash.is_file(),
              "dashboard builds")

        cube_data, cube = tmp / "cube.csv", tmp / "cube.html"
        cube_data.write_text(CUBE_CSV, "utf-8")
        s.chk(call_builder("build_cube_dashboard", ["--data", str(cube_data), *CUBE_ARGS, "--out", str(cube)]).returncode == 0 and cube.is_file(),
              "cube builds")

        dash_mut, cube_mut = tmp / "dash-mut.html", tmp / "cube-mut.html"
        dash_mut.write_text(CANARY_RE.sub("", dash.read_text("utf-8"), count=1), "utf-8")
        cube_mut.write_text(CANARY_RE.sub("", cube.read_text("utf-8"), count=1), "utf-8")

        with sync_playwright() as p:
            browser = p.chromium.launch()

            # 1. No-JS context shared across both pages
            nctx = browser.new_context(java_script_enabled=False, viewport={"width": 390, "height": 900})
            pg = nctx.new_page()
            pg.goto(dash.resolve().as_uri())
            got = pg.evaluate("""() => {
                const vis = el => el && getComputedStyle(el).display !== 'none';
                return {
                    static_shown: vis(document.getElementById('nojs')),
                    js_any: vis(document.getElementById('kpis')) || vis(document.querySelector('.grid')) || vis(document.querySelector('.table-wrap')),
                    empty_cards: [...document.querySelectorAll('main>section.card')].filter(s => getComputedStyle(s).display !== 'none').length,
                    facts: [...document.querySelectorAll('#nojs dd')].map(d => d.textContent),
                    rows: document.querySelectorAll('#nojs tbody tr').length,
                    overflow: document.documentElement.scrollWidth > window.innerWidth + 1,
                    min_font: Math.min(...[...document.querySelectorAll('#nojs *')].map(e => parseFloat(getComputedStyle(e).fontSize))),
                    text: document.body.innerText.length,
                };
            }""")
            s.chk(got["static_shown"] and not got["js_any"] and got["empty_cards"] == 0,
                  "dash no-JS: static view shown, empty JS containers hidden")
            s.chk(len(got["facts"]) >= 3 and digits(got["facts"][0]) == digits(f"{round(total, 1):.1f}")
                  and digits(got["facts"][1]) == str(rows_n) and digits(got["facts"][2]) == str(dims_n),
                  "dash no-JS: total, rows, and distinct dims match CSV")
            s.chk(got["rows"] > 0 and not got["overflow"] and got["min_font"] >= 13.99 and got["text"] > 400,
                  "dash no-JS: static rows present, no overflow at 390 px, >= 14 px font")

            pg.goto(cube.resolve().as_uri())
            cgot = pg.evaluate("""() => {
                const vis = el => el && getComputedStyle(el).display !== 'none';
                return {
                    static_shown: vis(document.getElementById('nojs')),
                    js_any: vis(document.getElementById('boot')) || vis(document.getElementById('app')),
                    facts: [...document.querySelectorAll('#nojs dd')].map(d => d.textContent.trim()),
                    dims: [...document.querySelectorAll('#nojs li')].map(l => l.textContent),
                    overflow: document.documentElement.scrollWidth > window.innerWidth + 1,
                    min_font: Math.min(...[...document.querySelectorAll('#nojs *')].map(e => parseFloat(getComputedStyle(e).fontSize))),
                };
            }""")
            s.chk(cgot["static_shown"] and not cgot["js_any"], "cube no-JS: static view shown, boot/app hidden")
            s.eq("cube no-JS: facts", cgot["facts"], ["4", "8", "3", "50%"])
            s.eq("cube no-JS: dimensions", cgot["dims"], ["region", "kategori", "dato"])
            s.chk(not cgot["overflow"] and cgot["min_font"] >= 13.99, "cube no-JS: no overflow & >= 14 px font")
            nctx.close()

            # 2. Live JS + canary-removed mutations
            lctx = browser.new_context(viewport={"width": 1280, "height": 900})
            lpg = lctx.new_page()
            errs: list[str] = []
            lpg.on("pageerror", lambda e: errs.append(str(e)))
            lpg.goto(dash.resolve().as_uri())
            lpg.wait_for_selector("#kpis .kpi")
            dlive = lpg.evaluate("() => ({s: getComputedStyle(document.getElementById('nojs')).display !== 'none', k: document.querySelectorAll('#kpis .kpi').length, r: document.querySelectorAll('#tbl tbody tr').length})")
            s.chk(not dlive["s"] and dlive["k"] == 4 and dlive["r"] > 0 and not errs, "dash with JS: live view replaces static")

            lpg.goto(cube.resolve().as_uri())
            lpg.wait_for_function("() => !document.getElementById('app').hidden", timeout=5000)
            clive = lpg.evaluate("() => ({s: getComputedStyle(document.getElementById('nojs')).display !== 'none', a: !document.getElementById('app').hidden})")
            s.chk(not clive["s"] and clive["a"] and not errs, "cube with JS: live view replaces static")

            for name, mut in (("dash", dash_mut), ("cube", cube_mut)):
                lpg.set_viewport_size({"width": 390, "height": 900})
                lpg.goto(mut.resolve().as_uri())
                lpg.wait_for_timeout(50)
                m = lpg.evaluate("() => ({c: document.documentElement.classList.contains('js'), s: getComputedStyle(document.getElementById('nojs')).display !== 'none'})")
                s.chk(not m["c"] and m["s"], f"{name} mutation: removing canary falls back to static view")
            lctx.close()
            browser.close()
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
