#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Cube CSV export: button target, BOM, provenance header, sums, locale decimals, filter, no-JS, mutation."""
from __future__ import annotations

import pathlib
import re
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[1]
DATA = REPO / "examples" / "01-hello-dashboard" / "salgsdata.csv"
DIMS, TIME = "Region,Produkt,Kanal", "Maaned"
NUM_NB = re.compile(r"^-?\d+(,\d{1,2})?$")
NUM_EN = re.compile(r"^-?\d+(\.\d{1,2})?$")

sys.path.insert(0, str(REPO / "tests"))
from _harness import Suite, call_builder  # noqa: E402


def split_csv(line: str, sep: str) -> list[str]:
    out, cell, quoted, i = [], "", False, 0
    while i < len(line):
        c = line[i]
        if quoted:
            if c == '"' and i + 1 < len(line) and line[i + 1] == '"':
                cell += '"'
                i += 2
            elif c == '"':
                quoted = False
                i += 1
            else:
                cell += c
                i += 1
        elif c == '"':
            quoted = True
            i += 1
        elif c == sep:
            out.append(cell)
            cell = ""
            i += 1
        else:
            cell += c
            i += 1
    return [*out, cell]


def lines_of(text: str) -> list[list[str]]:
    body = text.lstrip("\ufeff").splitlines()
    sep = ";" if ";" in body[4] else ","
    return [[split_csv(ln, sep)] if ln == "" else split_csv(ln, sep) for ln in body]


def build(out: pathlib.Path, lang: str = "nb") -> None:
    r = call_builder("build_cube_dashboard", [
        "--data", str(DATA), "--title", "Salg per region, produkt og kanal",
        "--dims", DIMS, "--measure", "Belop", "--time", TIME,
        "--source", "Eksempeldata (syntetisk) - salgsdata.csv",
        "--requested-by", "Analyseteamet", "--lang", lang, "--out", str(out)])
    if r.returncode != 0:
        raise SystemExit(f"build failed: {r.stderr}")


def main() -> int:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("FAIL: Playwright is not installed")
        return 1

    s = Suite()
    num = lambda cell: float(cell.replace(" ", "").replace("\u00a0", "").replace(",", "."))

    with tempfile.TemporaryDirectory(prefix="tun-cube-csv-") as td:
        tmp = pathlib.Path(td)
        nb, en = tmp / "cube.html", tmp / "cube-en.html"
        build(nb)
        build(en, lang="en")

        tpl_src = (REPO / "templates" / "cube-dashboard.html").read_text("utf-8")
        s.chk('return String(n).replace(".", "{{T:dec}}");' in tpl_src, "template csvNumber anchor present")
        mut_html = tmp / "mut.html"
        nb_src = nb.read_text("utf-8")
        mut_src = nb_src.replace('return String(n).replace(".", ",");', 'return n.toLocaleString("nb-NO");')
        s.chk(mut_src != nb_src, "mutation applied to built formatter")
        mut_html.write_text(mut_src, "utf-8")

        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(accept_downloads=True)

            def read_now() -> tuple[str, str]:
                with page.expect_download(timeout=15000) as info:
                    page.click("#csv")
                d = info.value
                return d.suggested_filename, pathlib.Path(d.path()).read_text("utf-8")

            def take(url: pathlib.Path) -> tuple[str, str]:
                page.goto(url.as_uri())
                page.wait_for_selector("#csv", state="visible", timeout=15000)
                return read_now()

            name_nb, text_nb = take(nb)
            box = page.locator("#csv").bounding_box()
            s.chk(page.locator("#csv").inner_text().strip() != "" and bool(box) and box["height"] >= 44,
                  "export button visible, labelled, and >= 44 px tall")
            page.emulate_media(media="print")
            s.chk(page.locator("#csv").is_hidden(), "print hides export button")
            page.emulate_media(media="screen")

            s.chk(name_nb.startswith("kube-") and bool(re.search(r"\d{4}-\d{2}-\d{2}\.csv$", name_nb))
                  and text_nb.startswith("\ufeff"), "filename & UTF-8 BOM")
            rows_nb = lines_of(text_nb)
            s.chk(rows_nb[0][0].startswith("#") and "salgsdata.csv" in rows_nb[0][0]
                  and "Bygget" in rows_nb[1][0] and "Analyseteamet" in rows_nb[1][0]
                  and "Utvalg" in rows_nb[2][0] and "alle" in rows_nb[2][0]
                  and rows_nb[3] == [[""]], "provenance header block & blank separator")

            head, table = rows_nb[4], rows_nb[5:]
            s.chk(len(head) == 5 and head[0] == "Dimensjon" and head[2] == "Belop", "5-column header")
            all_dims = [*DIMS.split(","), TIME]
            for dim in all_dims:
                got = [r[1] for r in table if r[0] == dim]
                s.chk(set(got) == set(page.evaluate("d => META.labels[d]", dim)) and len(got) == len(set(got)),
                      f"dimension {dim} exports unique complete values")
            s.chk(sum(1 for r in table if r[1] == "" and r[0] in ("Totalt", "Total")) == 1 and table[-1][0] == "Totalt",
                  "single trailing Totalt row")

            total_page, rows_page = page.evaluate("[window.__TOTAL__, window.__ROWS__]")
            total_csv = num(table[-1][3])
            s.chk(abs(total_csv - total_page) <= max(0.01, abs(total_page) * 1e-9) and num(table[-1][4]) == rows_page,
                  "Totalt row matches page total and row count")
            for dim in all_dims:
                s.chk(abs(sum(num(r[3]) for r in table if r[0] == dim) - total_page) <= max(0.01, abs(total_page) * 1e-9),
                      f"{dim} sums to KPI total")
            s.chk(all(NUM_NB.match(r[3]) for r in table) and not any("." in r[3] for r in table if len(r[3]) > 4),
                  "nb values use decimal comma without thousands separator")

            page.locator('.chips[data-dim="Region"] .chip').first.click()
            _, text_f = read_now()
            rows_f = lines_of(text_f)
            table_f = rows_f[5:]
            s.chk(len([r for r in table_f if r[0] == "Region"]) == 1
                  and "Region = " in rows_f[2][0] and "alle" not in rows_f[2][0].split(";")[0]
                  and num(table_f[-1][3]) < total_csv, "chip filter narrows exported rows, header, and total")

            name_en, text_en = take(en)
            rows_en = lines_of(text_en)
            s.chk(name_en.startswith("cube-") and ";" not in rows_en[4] and rows_en[4][0] == "Dimension"
                  and all(NUM_EN.match(r[3]) for r in rows_en[5:]), "en export uses comma separator & decimal point")

            _, text_m = take(mut_html)
            s.chk(any(not NUM_NB.match(r[3]) for r in lines_of(text_m)[5:]),
                  "mutation: toLocaleString thousands grouping caught by number check")

            nojs = browser.new_context(java_script_enabled=False)
            np = nojs.new_page()
            np.goto(nb.as_uri())
            nojs_txt = np.locator("#nojs").inner_text()
            s.chk(np.locator("#app").is_hidden() and "dimensjoner" in nojs_txt.lower() and bool(re.search(r"\d", nojs_txt)),
                  "no-JS hides app and shows static cube facts")
            nojs.close()
            browser.close()
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
