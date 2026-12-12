#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The calendar heatmap: weekday alignment, missing-day hatch, legend bands, refusals, and mutations."""
from __future__ import annotations

import csv
import datetime as dt
import pathlib
import re
import tempfile

from _harness import ROOT, Suite, call_builder, call_mutated, check_en_clean

EXAMPLE = ROOT / "examples" / "50-calendar"
DATA = EXAMPLE / "hendelser.csv"
PAGE = EXAMPLE / "kalender.html"
CLAMP = "40"

CELL = re.compile(r'<rect class="cl-cell (cal-b(\d+)|cl-none)" data-day="([\d-]+)" x="([-\d.]+)" y="([-\d.]+)"')
LEGEND = re.compile(r'<span class="sw (cal-b\d+|sw-none)" aria-hidden="true"></span><span class="rg">([^<]*)</span>')


def build_args(data: pathlib.Path, out: pathlib.Path, *extra: str, lang: str = "nb") -> list[str]:
    return ["--data", str(data), "--date", "Dato", "--value", "Antall",
            "--title", "Hendelser per dag, 2026",
            "--source", "Syntetisk eksempeldata (hendelser.csv)",
            "--requested-by", "Driftsavdelingen", "--lang", lang, "--out", str(out), *extra]


def legend_edges(page: str) -> list[tuple[int, float, float | None]]:
    out = []
    for cls, text in LEGEND.findall(page):
        if cls == "sw-none":
            continue
        band = int(cls.split("-b")[1])
        clean = text.replace("\u00a0", "").replace("\u2009", "").replace(",", ".").strip()
        if clean.startswith("\u2265"):
            out.append((band, float(clean[1:]), None))
        else:
            lo, hi = clean.split("\u2013")
            out.append((band, float(lo), float(hi)))
    return out


def own_band(value: float, edges: list[tuple[int, float, float | None]]) -> int:
    for band, _lo, hi in edges:
        if hi is None or value < hi:
            return band
    return edges[-1][0]


def main() -> int:
    s = Suite()
    with DATA.open(newline="", encoding="utf-8-sig") as fh:
        values = {dt.date.fromisoformat(r["Dato"]): float(r["Antall"]) for r in csv.DictReader(fh, delimiter=";")}
    first, last = min(values), max(values)
    days = (last - first).days + 1
    missing = {first + dt.timedelta(days=i) for i in range(days)} - set(values)

    with tempfile.TemporaryDirectory() as raw:
        work = pathlib.Path(raw)
        out = work / "cal.html"
        done = call_builder("build_calendar", build_args(DATA, out, "--clamp", CLAMP))
        s.chk(done.returncode == 0, "the builder exits 0", done.stderr[-200:])
        page = out.read_text(encoding="utf-8")

        cells = {day: (cls, int(b) if b else None, float(x), float(y)) for cls, b, day, x, y in CELL.findall(page)}
        hatched = {dt.date.fromisoformat(d) for d, (cls, *_) in cells.items() if cls == "cl-none"}
        s.eq(f"one cell per day ({days})", len(cells), days)
        s.chk(hatched == missing and len(hatched) == 12, "missing days hatched and non-vacuous")

        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as pw:
                browser = pw.chromium.launch()
                ctx = browser.new_context(viewport={"width": 1200, "height": 900})
                view = ctx.new_page()
                view.goto(PAGE.resolve().as_uri())
                view.wait_for_selector(".cl-cell")
                measured = view.evaluate(
                    """() => ({
                         labels: [...document.querySelectorAll('.cl-wd')].map(e => {
                           const r = e.getBoundingClientRect();
                           return {t: e.textContent, y: r.y + r.height / 2, size: parseFloat(getComputedStyle(e).fontSize)}; }),
                         cells: [...document.querySelectorAll('.cl-cell')].map(e => {
                           const r = e.getBoundingClientRect();
                           return {d: e.dataset.day, x: r.x, y: r.y + r.height / 2}; }) })"""
                )
                s.eq("seven weekday rows", len(measured["labels"]), 7)
                s.chk(all(lbl["size"] >= 14 for lbl in measured["labels"]), "every weekday label >= 14 px")
                s.chk(all(abs(c["y"] - measured["labels"][dt.date.fromisoformat(c["d"]).weekday()]["y"]) <= 3
                          for c in measured["cells"]), "every cell sits on its own weekday row")
                by_col: dict[float, list[dt.date]] = {}
                for c in measured["cells"]:
                    by_col.setdefault(c["x"], []).append(dt.date.fromisoformat(c["d"]))
                s.chk(len(by_col) > 50, "the year spans > 50 week columns")
                bad_cols = [
                    x for x, ds in by_col.items()
                    if any(d.weekday() == 0 for d in ds)
                    and any(d < min(m for m in ds if m.weekday() == 0) for d in ds)
                ]
                s.chk(not bad_cols and first in by_col[min(by_col)] and first.weekday() == 3,
                      "columns start on Monday and first column holds 2026-01-01 (Thursday)")
                ctx.close()
                browser.close()
        except ImportError:
            s.chk(False, "playwright is installed")

        edges = legend_edges(page)
        s.chk(len(edges) >= 3 and edges[-1][2] is None and any(v >= edges[-1][1] for v in values.values()),
              "legend prints bands with >= minimum on top band")
        s.chk(all(b == own_band(values[dt.date.fromisoformat(d)], edges)
                  for d, (cls, b, *_) in cells.items() if cls != "cl-none"),
              "every shaded cell matches legend band edges")

        zero_days = {d for d, v in values.items() if v == 0}
        s.chk(bool(zero_days) and {cells[d.isoformat()][1] for d in zero_days} == {edges[0][0]}
              and not (zero_days & missing), "zero-value days take lowest band and are never hatched")

        swatches = [cls for cls, _ in LEGEND.findall(page)]
        light_fills = dict(re.findall(r"^\.cal-b(\d+)\{fill:(#[0-9a-f]{6})\}", page, re.M))
        s.chk(swatches[-1] == "sw-none" and len(set(swatches[:-1])) == len(swatches) - 1
              and len(set(light_fills.values())) == len(light_fills),
              "distinct swatch and fill per band plus hatch last")

        for tag, txt, msg in (
            ("twice", "Dato;Antall\n2026-03-01;5\n2026-03-01;7\n", "appears 2 times"),
            ("dotted", "Dato;Antall\n03.04.2026;5\n", "not a date"),
            ("words", "Dato;Antall\n2026-03-01;noe\n", "not numeric"),
            ("span", "Dato;Antall\n2024-01-01;1\n2026-12-31;2\n", "past the"),
        ):
            src = work / f"{tag}.csv"
            src.write_text(txt, encoding="utf-8")
            r = call_builder("build_calendar", build_args(src, work / f"{tag}.html"))
            s.chk(r.returncode != 0 and msg in r.stderr, f"refuses {tag}")

        r_empty = call_builder("build_calendar", build_args(DATA, work / "empty.html", "--from", "2025-01-01", "--to", "2025-03-31"))
        s.chk(r_empty.returncode != 0 and "no rows fall between" in r_empty.stderr and "Traceback" not in r_empty.stderr,
              "refuses --from/--to range with zero data rows cleanly")
        gap_csv = work / "gap.csv"
        gap_csv.write_text("Dato;Antall\n2026-01-10;5\n2026-05-10;8\n", encoding="utf-8")
        r_gap = call_builder("build_calendar", build_args(gap_csv, work / "gap.html", "--from", "2026-03-01", "--to", "2026-03-31"))
        s.chk(r_gap.returncode != 0 and "no rows fall between" in r_gap.stderr and "Traceback" not in r_gap.stderr,
              "refuses --from/--to interior gap with zero data rows cleanly")

        s.chk(out.read_bytes() == PAGE.read_bytes(), "pinned rebuild matches committed example byte for byte")
        s.chk("<script" not in page, "page carries no script")
        out_en = work / "en.html"
        call_builder("build_calendar", build_args(DATA, out_en, "--clamp", CLAMP, lang="en"))
        check_en_clean(s, out_en.read_text(encoding="utf-8"), ("Ukedag", "ingen data", "Skalaen", "Gjennomsnitt", "Høyeste"))

        # Mutations: missing day shaded instead of hatched, Sunday-start week, and collapsed single shade.
        m1 = work / "m1.html"
        call_mutated("build_calendar", [('<rect class="cl-cell cl-none" data-day="{day.isoformat()}"',
                                         '<rect class="cl-cell cal-b0" data-day="{day.isoformat()}"')],
                     build_args(DATA, m1, "--clamp", CLAMP))
        s.chk(not [d for c, _, d, *_ in CELL.findall(m1.read_text(encoding="utf-8")) if c == "cl-none"],
              "mutation 1: missing day shaded caught")

        m2 = work / "m2.html"
        call_mutated("build_calendar", [("row = day.weekday()", "row = (day.weekday() + 6) % 7")],
                     build_args(DATA, m2, "--clamp", CLAMP))
        s.chk(any(abs(float(y) - cells[d][3]) > 1 for *_, d, _x, y in CELL.findall(m2.read_text(encoding="utf-8"))),
              "mutation 2: Sunday week shift caught")

        m3 = work / "m3.html"
        call_mutated("build_calendar", [("band = bands[band_of(val, edges)]", "band = bands[0]")],
                     build_args(DATA, m3, "--clamp", CLAMP))
        s.eq("mutation 3: collapsed single shade caught",
             {b for _c, b, *_ in CELL.findall(m3.read_text(encoding="utf-8")) if b}, {"0"})

    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
