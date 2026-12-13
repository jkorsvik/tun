#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The dumbbell chart: positions, stems, gap, percent change, sort orders, refusals, layout, and mutations."""
from __future__ import annotations

import contextlib
import csv
import io
import json
import os
import pathlib
import re
import shutil
import tempfile
import zipfile

from _harness import (
    ROOT,
    Suite,
    _load_tool,
    call_builder,
    call_mutated,
    check_en_clean,
    check_svg_layout,
    has_playwright,
    num,
    table_rows,
)

EXAMPLE = ROOT / "examples" / "64-dumbbell"
DATA = EXAMPLE / "endring.csv"
PAGE = EXAMPLE / "manual.html"

BEFORE_DOT = re.compile(r'<circle class="db-before" data-label="([^"]*)" cx="([-\d.]+)" cy="([-\d.]+)" r="([-\d.]+)"')
AFTER_DOT = re.compile(r'<circle class="db-after (db-(?:up|down|flat))" data-label="([^"]*)" cx="([-\d.]+)" cy="([-\d.]+)" r="([-\d.]+)"')
STEM = re.compile(r'<line class="db-stem (db-(?:up|down|flat))" data-label="([^"]*)" x1="([-\d.]+)" y1="([-\d.]+)" x2="([-\d.]+)" y2="([-\d.]+)"')
TRACK = re.compile(r'<line class="db-track" ')
NAME = re.compile(r'<text class="db-name" x="[-\d.]+" y="[-\d.]+" text-anchor="end">([^<]*)</text>')
NUM = re.compile(r'<text class="db-num" x="[-\d.]+" y="[-\d.]+" text-anchor="end">([^<]*)</text>')
TICK = re.compile(r'<text class="db-tick" x="([-\d.]+)" y="[-\d.]+" text-anchor="middle">([^<]*)</text>')


def build_args(data: pathlib.Path, out: pathlib.Path, *extra: str,
               lang: str = "nb", before_lbl: str = "Før", after_lbl: str = "Etter",
               unit: str = "poeng") -> list[str]:
    argv = [
        "--data", str(data), "--label", "Enhet", "--before", "Foer", "--after", "Etter",
        "--title", "Tjenestescore før og etter omlegging",
        "--source", "Syntetisk eksempeldata (endring.csv)",
        "--requested-by", "Tjenesteutvikling", "--lang", lang, "--out", str(out),
    ]
    if before_lbl:
        argv += ["--before-label", before_lbl]
    if after_lbl:
        argv += ["--after-label", after_lbl]
    if unit:
        argv += ["--unit", unit]
    return [*argv, *extra]


def strip_unit(cell: str, unit: str) -> float:
    cleaned = cell.replace(f"\u00a0{unit}", "").replace(f" {unit}", "") if unit else cell
    return num(cleaned)


def main() -> int:
    s = Suite()
    mod = _load_tool("build_dumbbell")
    with DATA.open(newline="", encoding="utf-8-sig") as fh:
        rows = [
            {"label": r["Enhet"], "before": float(r["Foer"]), "after": float(r["Etter"]),
             "change": float(r["Etter"]) - float(r["Foer"])}
            for r in csv.DictReader(fh, delimiter=";")
        ]

    with tempfile.TemporaryDirectory() as raw:
        work = pathlib.Path(raw)
        out = work / "d.html"
        done = call_builder("build_dumbbell", build_args(DATA, out))
        s.chk(done.returncode == 0, "the builder exits 0", done.stderr[-200:])
        page = out.read_text(encoding="utf-8")

        # 1. Independently re-derive SVG geometry from endring.csv off the printed ticks
        before_dots = {lbl: (float(cx), float(cy), float(r)) for lbl, cx, cy, r in BEFORE_DOT.findall(page)}
        after_dots = {lbl: (cls, float(cx), float(cy), float(r)) for cls, lbl, cx, cy, r in AFTER_DOT.findall(page)}
        stems = {lbl: (cls, float(x1), float(y1), float(x2), float(y2)) for cls, lbl, x1, y1, x2, y2 in STEM.findall(page)}
        names = NAME.findall(page)

        s.eq("one before dot per unit", sorted(before_dots), sorted(r["label"] for r in rows))
        s.eq("one after dot per unit", sorted(after_dots), sorted(before_dots))
        s.eq("one stem per unit", sorted(stems), sorted(before_dots))
        s.eq("a name and guide track per row", (len(names), len(TRACK.findall(page))), (len(rows), len(rows)))

        tick_pairs = [(float(x), num(v)) for x, v in TICK.findall(page)]
        s.eq("five axis ticks printed", len(tick_pairs), 5)
        slope = (tick_pairs[-1][1] - tick_pairs[0][1]) / (tick_pairs[-1][0] - tick_pairs[0][0])
        intercept = tick_pairs[0][1] - slope * tick_pairs[0][0]
        s.chk(all(abs(intercept + slope * x - v) < 0.05 for x, v in tick_pairs), "axis ticks are evenly spaced")
        s.chk(all(abs(before_dots[r["label"]][0] - (r["before"] - intercept) / slope) <= 0.6 for r in rows),
              "every before dot cx matches endring.csv")
        s.chk(all(abs(after_dots[r["label"]][1] - (r["after"] - intercept) / slope) <= 0.6 for r in rows),
              "every after dot cx matches endring.csv")
        s.chk(all(abs(stems[r["label"]][1] - before_dots[r["label"]][0]) <= 0.05
                  and abs(stems[r["label"]][3] - after_dots[r["label"]][1]) <= 0.05
                  and abs(stems[r["label"]][2] - before_dots[r["label"]][1]) <= 0.05
                  and abs(stems[r["label"]][4] - after_dots[r["label"]][2]) <= 0.05 for r in rows),
              "every stem connects exact before and after dots")

        expected_state = lambda r: "db-up" if r["change"] > 0 else ("db-down" if r["change"] < 0 else "db-flat")
        s.chk(all(after_dots[r["label"]][0] == expected_state(r) and stems[r["label"]][0] == expected_state(r)
                  for r in rows), "up/down/flat classes match each unit's direction")

        # 2. Printed right-aligned SVG figures, summary sentence, and backing table
        figs = dict(zip(names, NUM.findall(page)))
        bad_figs = []
        for r in rows:
            parts = figs[r["label"]].split("\u00b7")
            b_txt, a_txt = parts[0].split("\u2192")
            g_txt = parts[1].strip()
            if (abs(num(b_txt) - r["before"]) > 0.051 or abs(num(a_txt) - r["after"]) > 0.051
                    or abs(num(g_txt) - r["change"]) > 0.051):
                bad_figs.append(r["label"])
        s.chk(not bad_figs, "every printed SVG figure matches before, after and signed change", str(bad_figs))
        s.chk(any(f.split("\u00b7")[-1].strip().startswith("+") for f in figs.values())
              and any(f.split("\u00b7")[-1].strip().startswith("\u2212") for f in figs.values()),
              "both + and Unicode minus signs appear on SVG changes")

        tbl = table_rows(page)
        s.eq("one table row per unit", len(tbl), len(rows))
        tbl_map = {c[0]: c for c in tbl}
        bad_tbl = []
        for r in rows:
            c = tbl_map[r["label"]]
            want_pct = (r["change"] / abs(r["before"])) * 100.0
            if (abs(strip_unit(c[1], "poeng") - r["before"]) > 0.051
                    or abs(strip_unit(c[2], "poeng") - r["after"]) > 0.051
                    or abs(strip_unit(c[3], "poeng") - r["change"]) > 0.051
                    or abs(num(c[4]) - want_pct) > 0.06):
                bad_tbl.append(r["label"])
        s.chk(not bad_tbl, "backing table matches before, after, change and percent change", str(bad_tbl))

        up_n = sum(1 for r in rows if r["change"] > 0)
        down_n = sum(1 for r in rows if r["change"] < 0)
        flat_n = sum(1 for r in rows if r["change"] == 0)
        best = min(rows, key=lambda r: (-r["change"], r["label"]))
        worst = min(rows, key=lambda r: (r["change"], r["label"]))
        summary = re.search(r'<p class="summary">(.*?)</p>', page, re.S).group(1)
        s.chk(f"{up_n} gikk opp, {down_n} gikk ned og {flat_n} sto stille" in summary,
              "summary reports exact up, down and unchanged counts", summary)
        s.chk(best["label"] in summary and worst["label"] in summary,
              "summary names both largest gain and largest drop", summary)

        # 3. All five --order modes + explicit rule stated on the page
        expected_orders = {
            "change": ([r["label"] for r in sorted(rows, key=lambda r: (-r["change"], r["label"]))], "størst oppgang øverst"),
            "abs-change": ([r["label"] for r in sorted(rows, key=lambda r: (-abs(r["change"]), -r["change"], r["label"]))], "størst utslag øverst"),
            "after": ([r["label"] for r in sorted(rows, key=lambda r: (-r["after"], r["label"]))], "sortert etter Etter, høyest øverst"),
            "before": ([r["label"] for r in sorted(rows, key=lambda r: (-r["before"], r["label"]))], "sortert etter Før, høyest øverst"),
            "name": ([r["label"] for r in sorted(rows, key=lambda r: r["label"])], "sortert etter navn"),
        }
        for mode, (want_labels, want_note) in expected_orders.items():
            o_path = work / f"ord-{mode}.html"
            r_ord = call_builder("build_dumbbell", build_args(DATA, o_path, "--order", mode))
            s.chk(r_ord.returncode == 0, f"--order {mode} exits 0", r_ord.stderr[-160:])
            o_txt = o_path.read_text(encoding="utf-8")
            s.eq(f"--order {mode} row order", [c[0] for c in table_rows(o_txt)], want_labels)
            s.chk(want_note in o_txt, f"--order {mode} states sort rule on page")

        # 4. Custom labels, custom unit, zero-before -> em-dash, negative values,
        #    JSON integer 0 keys/values, sub-epsilon flat rounding, and numeric guards
        edge_csv = work / "edge.csv"
        edge_csv.write_text("Enhet;Foer;Etter\nNullstart;0;12.5\nNegativ;-10;5\nLik;40;40\n", encoding="utf-8")
        edge_out = work / "edge.html"
        r_edge = call_builder(
            "build_dumbbell",
            build_args(edge_csv, edge_out, before_lbl="Q1 2025", after_lbl="Q1 2026", unit="dager"),
        )
        s.chk(r_edge.returncode == 0, "edge dataset builds cleanly", r_edge.stderr[-200:])
        edge_txt = edge_out.read_text(encoding="utf-8")
        edge_tbl = {c[0]: c for c in table_rows(edge_txt)}
        s.eq("before == 0 prints em-dash in percent change", edge_tbl["Nullstart"][4], "\u2014")
        s.chk("Q1 2025" in edge_txt and "Q1 2026" in edge_txt and "dager" in edge_txt,
              "custom --before-label, --after-label and --unit appear on page")
        s.chk('<line class="db-axis"' in edge_txt, "dataset spanning zero draws zero axis line")

        # JSON with integer 0 label and 0 / 0.0 numeric values
        zero_json = work / "zeros.json"
        zero_json.write_text(json.dumps([
            {"Enhet": 0, "Foer": 0, "Etter": 12.5},
            {"Enhet": "NullNull", "Foer": 0.0, "Etter": 0},
        ]), encoding="utf-8")
        zero_out = work / "zeros.html"
        r_zero = call_builder("build_dumbbell", build_args(zero_json, zero_out))
        s.chk(r_zero.returncode == 0, "JSON with integer 0 label and 0/0.0 values builds cleanly", r_zero.stderr[-200:])
        zero_tbl = {c[0]: c for c in table_rows(zero_out.read_text(encoding="utf-8"))}
        s.eq("JSON integer 0 label and 0 values preserved", sorted(zero_tbl), ["0", "NullNull"])
        s.eq("JSON zero-before prints em-dash", (zero_tbl["0"][4], zero_tbl["NullNull"][4]), ("\u2014", "\u2014"))

        # XLSX with integer 0 label and 0 / 0.0 numeric values
        zero_xlsx = work / "zeros.xlsx"
        with zipfile.ZipFile(zero_xlsx, "w") as zf:
            zf.writestr("xl/workbook.xml", '<workbook xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Sheet1" r:id="rId1"/></sheets></workbook>')
            zf.writestr("xl/_rels/workbook.xml.rels", '<Relationships><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>')
            zf.writestr(
                "xl/worksheets/sheet1.xml",
                '<worksheet><sheetData>'
                '<row r="1"><c r="A1" t="inlineStr"><is><t>Enhet</t></is></c>'
                '<c r="B1" t="inlineStr"><is><t>Foer</t></is></c>'
                '<c r="C1" t="inlineStr"><is><t>Etter</t></is></c></row>'
                '<row r="2"><c r="A2"><v>0</v></c><c r="B2"><v>0</v></c><c r="C2"><v>12.5</v></c></row>'
                '<row r="3"><c r="A3" t="inlineStr"><is><t>NullXlsx</t></is></c>'
                '<c r="B3"><v>0.0</v></c><c r="C3"><v>0</v></c></row>'
                '</sheetData></worksheet>',
            )
        xlsx_out = work / "zeros-xlsx.html"
        r_xlsx = call_builder("build_dumbbell", build_args(zero_xlsx, xlsx_out))
        s.chk(r_xlsx.returncode == 0, "XLSX with integer 0 label and 0/0.0 values builds cleanly", r_xlsx.stderr[-200:])
        xlsx_tbl = {c[0]: c for c in table_rows(xlsx_out.read_text(encoding="utf-8"))}
        s.eq("XLSX integer 0 label and 0 values preserved", sorted(xlsx_tbl), ["0", "NullXlsx"])

        # Rounding-vs-direction consistency: 50.00 -> 50.004 at dec=2 must be flat (no "Størst oppgang" for 0,00)
        tiny_csv = work / "tiny.csv"
        tiny_csv.write_text("Enhet;Foer;Etter\nNestenOpp;50.00;50.004\nNestenNed;50.00;49.996\nRef;40.25;40.25\n", encoding="utf-8")
        tiny_out = work / "tiny.html"
        r_tiny = call_builder("build_dumbbell", build_args(tiny_csv, tiny_out))
        s.chk(r_tiny.returncode == 0, "sub-epsilon change dataset builds cleanly", r_tiny.stderr[-200:])
        tiny_txt = tiny_out.read_text(encoding="utf-8")
        tiny_after = {lbl: cls for cls, lbl, _cx, _cy, _r in AFTER_DOT.findall(tiny_txt)}
        tiny_stems = {lbl: cls for cls, lbl, _x1, _y1, _x2, _y2 in STEM.findall(tiny_txt)}
        tiny_summary = re.search(r'<p class="summary">(.*?)</p>', tiny_txt, re.S).group(1)
        tiny_tbl = {c[0]: c for c in table_rows(tiny_txt)}
        s.eq("50.00 -> 50.004 at dec=2 prints 0,00 in table", tiny_tbl["NestenOpp"][3], "0,00\u00a0poeng")
        s.eq("50.00 -> 50.004 and 49.996 classified as db-flat",
             (tiny_after["NestenOpp"], tiny_stems["NestenOpp"], tiny_after["NestenNed"], tiny_stems["NestenNed"]),
             ("db-flat", "db-flat", "db-flat", "db-flat"))
        s.chk("0 gikk opp, 0 gikk ned og 3 sto stille" in tiny_summary
              and "Størst oppgang" not in tiny_summary and "Størst nedgang" not in tiny_summary,
              "summary never claims Størst oppgang/nedgang for printed 0,00", tiny_summary)

        # Direct numeric-overflow guards in pct_text and axis_bounds
        s.eq("pct_text(1e-308, 1e2) returns dash cleanly",
             mod.pct_text(1e-308, 1e2, "nb", "\u2014"), "\u2014")
        s.eq("pct_text(2e-12, 1e12) returns dash cleanly (no giant %)",
             mod.pct_text(2e-12, 1e12, "nb", "\u2014"), "\u2014")
        ab_err = io.StringIO()
        ab_code = None
        try:
            with contextlib.redirect_stderr(ab_err):
                mod.axis_bounds([-1e308, 1e308], 0)
        except SystemExit as exc:
            ab_code = exc.code
        s.chk(ab_code == 2 and "safe numeric range" in ab_err.getvalue(),
              "axis_bounds([-1e308, 1e308]) exits 2 cleanly without OverflowError",
              f"code={ab_code}, err={ab_err.getvalue().strip()}")

        # Subnormal before value in CLI prints dash cleanly (never +inf % or 308-digit %)
        sub_csv = work / "subnormal.csv"
        sub_csv.write_text("Enhet;Foer;Etter\nLiten;1e-308;100\n", encoding="utf-8")
        sub_out = work / "subnormal.html"
        r_sub = call_builder("build_dumbbell", build_args(sub_csv, sub_out))
        s.chk(r_sub.returncode == 0, "subnormal before value builds cleanly", r_sub.stderr[-200:])
        sub_tbl = {c[0]: c for c in table_rows(sub_out.read_text(encoding="utf-8"))}
        s.eq("subnormal before value prints em-dash in percent column", sub_tbl["Liten"][4], "\u2014")

        # 5. Hostile HTML escaping
        evil_csv = work / "evil.csv"
        evil_csv.write_text('Enhet;Foer;Etter\n"<script>x&1</script>";10;25\n"A & B < C";30;20\n', encoding="utf-8")
        evil_out = work / "evil.html"
        r_evil = call_builder(
            "build_dumbbell",
            [
                "--data", str(evil_csv), "--label", "Enhet", "--before", "Foer", "--after", "Etter",
                "--before-label", "<b>F</b>", "--after-label", "<i>E</i>", "--unit", "<u&>",
                "--title", "<script>alert(1)</script> & title", "--out", str(evil_out),
            ],
        )
        s.chk(r_evil.returncode == 0, "hostile labels build cleanly", r_evil.stderr[-200:])
        evil_txt = evil_out.read_text(encoding="utf-8")
        s.chk("<script" not in evil_txt.lower() and "&lt;script&gt;x&amp;1&lt;/script&gt;" in evil_txt
              and "&lt;b&gt;F&lt;/b&gt;" in evil_txt and "&lt;u&amp;&gt;" in evil_txt,
              "hostile HTML/script tokens are escaped everywhere")

        # 6. Pinned byte-identity, script-free, dark-theme CSS rules, and NB/EN cleanliness
        s.chk(out.read_bytes() == PAGE.read_bytes(), "pinned rebuild matches committed manual.html byte for byte")
        s.chk("<script" not in page.lower(), "page carries no script")
        s.chk(':root:not([data-theme]){--db-down:#E6B84C}' in page
              and '@media screen{:root[data-theme="dark"]{--db-down:#E6B84C}}' in page
              and ':root[data-theme="dark"] header{color:var(--ink)}' in page
              and "@media print{" in page and ".db-before{fill:#fff}" in page
              and "header{color:var(--ink)}" not in mod.SHAPE_CSS,
              "dark scheme, centralised data-theme=dark header, and print rules are wired")
        out_en = work / "en.html"
        r_en = call_builder("build_dumbbell", build_args(DATA, out_en, lang="en", before_lbl="Before", after_lbl="After", unit="pts"))
        s.chk(r_en.returncode == 0, "English build exits 0", r_en.stderr[-200:])
        check_en_clean(s, out_en.read_text(encoding="utf-8"),
                       ("Endring", "Enhet", "gikk opp", "gikk ned", "sto stille", "oppgang", "nedgang"))

        # 7. Refusals (all must exit 2)
        refusals: list[tuple[str, bytes | str, tuple[str, ...], str]] = [
            ("missing-col", "Enhet;Foer;Annet\nAlfa;10;20\n", (), "not a column"),
            ("duplicate-label", "Enhet;Foer;Etter\nAlfa;10;20\nAlfa;15;25\n", (), "duplicate"),
            ("missing-before", "Enhet;Foer;Etter\nAlfa;;20\n", (), "not a finite"),
            ("missing-after", "Enhet;Foer;Etter\nAlfa;10;\n", (), "not a finite"),
            ("non-numeric", "Enhet;Foer;Etter\nAlfa;høy;20\n", (), "not a finite"),
            ("nan", "Enhet;Foer;Etter\nAlfa;NaN;20\n", (), "not a finite"),
            ("inf", "Enhet;Foer;Etter\nAlfa;10;inf\n", (), "not a finite"),
            ("extreme-range", "Enhet;Foer;Etter\nEkstrem;-1e308;1e308\n", (), "ceiling"),
            ("empty-rows", "Enhet;Foer;Etter\n", (), "no rows"),
            ("empty-label", "Enhet;Foer;Etter\n;10;20\n", (), "missing unit label"),
            ("empty-label-mid", "Enhet;Foer;Etter\nAlfa;10;20\n;15;25\n", (), "missing unit label"),
            ("nul-label-csv", b"Enhet;Foer;Etter\nAlfa\x00;10;20\n", (), "NUL"),
            ("nul-label-json", '[{"Enhet": "Alfa\\u0000", "Foer": 10, "Etter": 20}]', (), "NUL"),
            ("nul-num-json", '[{"Enhet": "Alfa", "Foer": "10\\u0000", "Etter": 20}]', (), "NUL"),
            ("too-many-rows", "Enhet;Foer;Etter\n" + "\n".join(f"E{i};10;20" for i in range(31)) + "\n", (), "ceiling"),
            ("long-label", "Enhet;Foer;Etter\n" + "x" * 35 + ";10;20\n", (), "characters"),
            ("non-utf8", b"Enhet;Foer;Etter\n\xff\xfe;10;20\n", (), "could not read"),
            ("extra-cols", "Enhet,Foer,Etter\nAlfa,10,20\nGamma,10,20,99\n", (), "malformed CSV"),
            ("missing-cols", "Enhet,Foer,Etter\nAlfa,10,20\nGamma,10\n", (), "malformed CSV"),
            ("corrupt-json", "{not valid json", (), "could not read"),
        ]
        for tag, payload, extra, needle in refusals:
            ext = ".json" if tag.endswith("-json") else ".csv"
            src = work / f"{tag}{ext}"
            if isinstance(payload, bytes):
                src.write_bytes(payload)
            else:
                src.write_text(payload, encoding="utf-8")
            r_bad = call_builder("build_dumbbell", build_args(src, work / f"{tag}.html", *extra))
            s.chk(r_bad.returncode == 2 and needle in r_bad.stderr,
                  f"refuses {tag} (exit 2)", f"rc={r_bad.returncode}, err={r_bad.stderr.strip()[:120]}")

        # 8. Browser checks (skipped cleanly under TUN_NO_BROWSER=1)
        if os.environ.get("TUN_NO_BROWSER") != "1" and has_playwright():
            import pw_pool
            import verify_a11y
            import verify_viewports

            pw_pool.activate()
            from playwright.sync_api import sync_playwright
            check_svg_layout(s, PAGE, ".db-after", ".db-name, .db-num, .db-head, .db-tick",
                             clip_sel=".db-name, .db-num, .db-head")

            # Stress fixture: 34-char wide labels (W*34 + Norwegian 34-char) + long --unit
            stress_csv = work / "stress.csv"
            stress_csv.write_text(
                "Enhet;Foer;Etter\n"
                + "W" * 34 + ";54.5;71.7\n"
                + "Økonomi-, plan- og byggesakskontor;63.8;75.9\n"
                + "HELSE- OG OMSORGSTJENESTEN NORDØST;83.9;73.7\n",
                encoding="utf-8",
            )
            stress_out = work / "stress.html"
            r_stress = call_builder(
                "build_dumbbell",
                build_args(stress_csv, stress_out, before_lbl="Før (2025)", after_lbl="Etter (2026)", unit="prosentpoeng"),
            )
            s.chk(r_stress.returncode == 0, "34-char wide-label stress fixture builds cleanly", r_stress.stderr[-200:])
            check_svg_layout(s, stress_out, ".db-after", ".db-name, .db-num, .db-head, .db-tick",
                             clip_sel=".db-name, .db-num, .db-head")

            # Check SVG viewBox clipping on both PAGE and stress_out, plus @media print .db-before fill
            with sync_playwright() as pw:
                browser = pw.chromium.launch()
                for lbl, target in (("manual.html", PAGE), ("stress.html", stress_out)):
                    ctx = browser.new_context(viewport={"width": 1400, "height": 1000})
                    view = ctx.new_page()
                    view.goto(target.resolve().as_uri())
                    view.wait_for_selector(".db-after")
                    vb_clipped = view.evaluate(
                        "() => { const svg = document.querySelector('figure svg');"
                        " const vb = svg.viewBox.baseVal;"
                        " return [...svg.querySelectorAll('.db-name, .db-num, .db-head, .db-tick')]"
                        " .filter(e => { const b = e.getBBox();"
                        " return b.x < vb.x - 0.5 || b.x + b.width > vb.x + vb.width + 0.5; })"
                        " .map(e => ({t: e.textContent.trim(), x: b_x(e)}));"
                        " function b_x(e){ const b = e.getBBox(); return [b.x, b.x + b.width]; } }"
                    )
                    s.chk(not vb_clipped, f"{lbl}: no SVG text clips outside viewBox", str(vb_clipped[:3]))
                    ctx.close()

                # Print media check: .db-before must resolve to rgb(255, 255, 255) in print (light & dark)
                for scheme in ("light", "dark"):
                    ctx = browser.new_context(viewport={"width": 1200, "height": 900}, color_scheme=scheme)
                    view = ctx.new_page()
                    view.goto(PAGE.resolve().as_uri())
                    view.wait_for_selector(".db-before")
                    view.emulate_media(media="print")
                    fill_val = view.evaluate("() => getComputedStyle(document.querySelector('.db-before')).fill")
                    s.eq(f"print media ({scheme} scheme): .db-before resolves to white", fill_val, "rgb(255, 255, 255)")
                    ctx.close()
                browser.close()

            for mode_lbl, dark, theme in (
                ("light", False, ""),
                ("dark scheme", True, ""),
                ("data-theme=dark", False, "dark"),
            ):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc = verify_a11y.check(PAGE, ("chromium",), quiet=False, dark=dark, theme=theme, cvd=True)
                cvd_out = buf.getvalue()
                s.chk(rc == 0 and "3 series colour(s) checked (3 pair(s)), 0 finding(s)" in cvd_out,
                      f"verify_a11y --cvd passes in {mode_lbl}", cvd_out.strip())

            vp_copy = work / "manual-vp.html"
            shutil.copyfile(PAGE, vp_copy)
            vp_buf = io.StringIO()
            with contextlib.redirect_stdout(vp_buf):
                vp_rc = verify_viewports.check(vp_copy, work / "vp-shots", quiet=True,
                                               engines=("chromium",), no_screenshots=True)
            s.chk(vp_rc == 0, "verify_viewports passes across all 6 viewports", vp_buf.getvalue().strip())

        # 9. Mutation controls (5 distinct load-bearing faults)
        m1 = work / "m1.html"
        call_mutated("build_dumbbell", [('cx="{x1:.2f}"', 'cx="{x2:.2f}"')], build_args(DATA, m1))
        m1_dots = {lbl: float(cx) for lbl, cx, _cy, _r in BEFORE_DOT.findall(m1.read_text(encoding="utf-8"))}
        s.chk(any(abs(m1_dots[r["label"]] - (r["before"] - intercept) / slope) > 0.6
                  for r in rows if r["before"] != r["after"]),
              "mutation 1: misplaced before dot caught")

        m2 = work / "m2.html"
        call_mutated("build_dumbbell", [('("\\u2212" if value < 0 else "+")', '""')], build_args(DATA, m2))
        s.chk(not any("\u2212" in f.split("\u00b7")[-1] for f in NUM.findall(m2.read_text(encoding="utf-8"))),
              "mutation 2: unsigned gap caught")

        m3 = work / "m3.html"
        call_mutated("build_dumbbell", [("return sorted(rows, key=keys[order])", "return list(rows)")],
                     build_args(DATA, m3, "--order", "name"))
        s.chk([c[0] for c in table_rows(m3.read_text(encoding="utf-8"))] != expected_orders["name"][0],
              "mutation 3: ignored --order caught")

        dup_src = work / "duplicate-label.csv"
        r_m4 = call_mutated("build_dumbbell", [("if label in seen:", "if False:")],
                            build_args(dup_src, work / "m4.html"))
        s.chk(r_m4.returncode == 0, "mutation 4: disabled duplicate-label guard breaks refusal")

        m5 = work / "m5.html"
        call_mutated("build_dumbbell", [('if abs(before) <= 1e-12:\n        return dash', 'if abs(before) <= 1e-12:\n        return "0 %"')], build_args(edge_csv, m5))
        m5_tbl = {c[0]: c for c in table_rows(m5.read_text(encoding="utf-8"))}
        s.chk(m5_tbl["Nullstart"][4] != "\u2014", "mutation 5: broken zero-before em-dash caught")

    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
