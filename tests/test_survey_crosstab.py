#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Survey cross-tab tests: respondent pairing, totals, all-or-nothing floor, long-format refusal, browser."""
from __future__ import annotations

import pathlib
import re
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from _harness import Suite, call_builder  # noqa: E402


def matrix_of(page: str) -> list[list[int]]:
    body = page.split("<tbody>")[1].split("</tbody>")[0]
    return [[int(c.replace("\u00a0", "").replace(" ", "")) for c in re.findall(r"<td[^>]*>([^<]*)</td>", tr)[:-1]]
            for tr in re.findall(r"<tr>(.*?)</tr>", body, re.S)]


def write_wide(path: pathlib.Path, grid: list[list[int]]) -> pathlib.Path:
    rows = [f"Nord,A{a},B{b}" for a, line in enumerate(grid) for b, cnt in enumerate(line) for _ in range(cnt)]
    path.write_text("Enhet,Q1,Q2\n" + "\n".join(rows) + "\n", "utf-8")
    return path


def build(tmp: pathlib.Path, data: pathlib.Path, name: str, extra: list[str]) -> tuple[pathlib.Path, str, int]:
    target = tmp / f"{name}.html"
    r = call_builder("build_survey_dashboard", [
        "--data", str(data), "--title", "Test", "--segments", "Enhet",
        "--source", "synthetic test data", "--requested-by", "Test", "--out", str(target), *extra])
    return target, r.stdout + r.stderr, r.returncode


def main() -> int:
    s = Suite()
    with tempfile.TemporaryDirectory(prefix="tun-crosstab-") as td:
        tmp = pathlib.Path(td)
        grid = [[6, 7, 5], [8, 6, 9], [7, 5, 6]]
        thick = write_wide(tmp / "thick.csv", grid)
        page, log, code = build(tmp, thick, "thick", ["--wide", "--questions", "Q1,Q2", "--cross", "Q1|Q2"])
        s.chk(code == 0, "wide file with --cross builds", log[-200:])
        html = page.read_text("utf-8")
        s.eq("printed table matches respondent matrix", matrix_of(html), grid)
        norm = html.replace("\u00a0", " ")
        total = sum(sum(r) for r in grid)
        col_totals = [sum(r[j] for r in grid) for j in range(3)]
        s.chk(f'<td class="t">{total}</td>' in norm and all(f'<td class="t">{v}</td>' in norm for v in col_totals),
              "grand total & column totals reconcile")

        thin = write_wide(tmp / "thin.csv", [[6, 7, 5], [8, 2, 9], [7, 5, 6]])
        page2, log2, code2 = build(tmp, thin, "thin", ["--wide", "--questions", "Q1,Q2", "--cross", "Q1|Q2"])
        html2 = page2.read_text("utf-8")
        s.chk(code2 == 0 and "<tbody>" not in html2 and "cross_dropped" not in html2 and "Ikke vist" in html2,
              "single cell under floor drops entire table with explanation")
        s.chk("1 of 2" not in log2 and "0 of 1 shown" in log2, "build log counts dropped table")

        long_csv = tmp / "long.csv"
        long_csv.write_text("Enhet,Sporsmal,Svar\nNord,Q1,A0\nNord,Q2,B0\n", "utf-8")
        _, log3, code3 = build(tmp, long_csv, "long", ["--cross", "Q1|Q2"])
        s.chk(code3 != 0 and "needs --wide" in log3, "long-format --cross refused")

        page_en, _, code4 = build(tmp, thick, "en", ["--wide", "--questions", "Q1,Q2", "--cross", "Q1|Q2", "--lang", "en"])
        en = page_en.read_text("utf-8")
        s.chk(code4 == 0 and "Cross-tab" in en and "Total" in en and "Krysstabell" in html and "Krysstabell" not in en,
              "nb and en cross-tab strings translated cleanly")

        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            s.chk(False, "playwright installed")
            return s.finish()

        expected = 3 * 3 + 3 + 3 + 1
        with sync_playwright() as p:
            for eng in ("chromium", "webkit"):
                errs: list[str] = []
                browser = getattr(p, eng).launch()
                pg = browser.new_page(viewport={"width": 1366, "height": 1100})
                pg.on("pageerror", lambda e, eng=eng: errs.append(f"{eng}: {e}"))
                pg.goto(page.resolve().as_uri())
                pg.wait_for_selector("#cross section")
                vis0, note0, marks0 = pg.locator("#cross section:visible").count(), pg.locator("#cross-note").is_visible(), pg.locator("#cross table td").count()
                pg.select_option("#s0", label="Nord")
                vis_f, note_f = pg.locator("#cross section:visible").count(), pg.locator("#cross-note").is_visible()
                pg.click("#reset")
                vis_r = pg.locator("#cross section:visible").count()
                browser.close()
                s.chk(not errs and vis0 == 1 and marks0 == expected and not note0
                      and vis_f == 0 and note_f and vis_r == 1,
                      f"{eng}: cross-tab renders, hides with note on filter, and restores on reset")
    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
