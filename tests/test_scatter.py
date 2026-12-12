#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The scatter: projection, y direction, label budget, shared places, fit r, layout, mutations."""
from __future__ import annotations

import csv
import pathlib
import re
import tempfile

from _harness import ROOT, Suite, call_builder, call_mutated, check_en_clean, check_svg_layout, num, table_rows
import build_scatter as B
import i18n

TEMPLATE = ROOT / "templates" / "static-page.html"
EXAMPLE = ROOT / "examples" / "47-scatter"
DATA = EXAMPLE / "enheter.csv"
PAGE = EXAMPLE / "spredning.html"

DOT = re.compile(r'class="sc-dot[^"]*" data-x="([-\d.]+)" data-y="([-\d.]+)"')
TICK = re.compile(r'<text class="sc-tick" x="([-\d.]+)" y="([-\d.]+)"(?: text-anchor="(\w+)")?>([^<]*)</text>')
FIT = re.compile(r'<line class="sc-fit" x1="([-\d.]+)" y1="([-\d.]+)" x2="([-\d.]+)" y2="([-\d.]+)"')
NAME = re.compile(r'<text class="sc-name" x="([-\d.]+)" y="([-\d.]+)" text-anchor="(\w+)">([^<]*)</text>')


def build_args(data: pathlib.Path, out: pathlib.Path, *extra: str, lang: str = "nb") -> list[str]:
    return ["--data", str(data), "--label", "Enhet", "--x-col", "Svartid", "--y-col", "Tilfredshet",
            "--title", "Svartid mot tilfredshet, per enhet", "--source", "Syntetisk eksempeldata (enheter.csv)",
            "--requested-by", "Kundeservice", "--lang", lang, "--out", str(out), *extra]


def write_csv(path: pathlib.Path, rows: list[tuple], header=("Enhet", "Svartid", "Tilfredshet")) -> pathlib.Path:
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(header)
        w.writerows(rows)
    return path


def main() -> int:
    s = Suite()
    s.chk(TEMPLATE.is_file(), "shared static template exists")
    with DATA.open(newline="", encoding="utf-8-sig") as fh:
        rows = [{"label": r["Enhet"], "x": float(r["Svartid"]), "y": float(r["Tilfredshet"])}
                for r in csv.DictReader(fh, delimiter=";")]
    xlow, xhigh = B.span([r["x"] for r in rows])
    ylow, yhigh = B.span([r["y"] for r in rows])
    px = lambda v: B.project(v, xlow, xhigh, B.PAD_L, B.PLOT_W)
    py = lambda v: B.PAD_T + B.PLOT_H - B.project(v, ylow, yhigh, 0, B.PLOT_H)

    n = len(rows)
    mx, my = sum(r["x"] for r in rows) / n, sum(r["y"] for r in rows) / n
    sxx = sum((r["x"] - mx) ** 2 for r in rows)
    sxy = sum((r["x"] - mx) * (r["y"] - my) for r in rows)
    syy = sum((r["y"] - my) ** 2 for r in rows)
    slope, intercept, r_val = sxy / sxx, my - (sxy / sxx) * mx, sxy / (sxx * syy) ** 0.5

    with tempfile.TemporaryDirectory() as raw:
        work = pathlib.Path(raw)
        out = work / "sc.html"
        done = call_builder("build_scatter", build_args(DATA, out, "--trend"))
        s.chk(done.returncode == 0, "the builder exits 0", done.stderr[-200:])
        page = out.read_text(encoding="utf-8")
        dots = [(float(a), float(b)) for a, b in DOT.findall(page)]
        s.eq("one point per unit", len(dots), len(rows))
        s.chk(all(abs(x - px(r["x"])) <= 0.05 and abs(y - py(r["y"])) <= 0.05 for r, (x, y) in zip(rows, dots)),
              "every point sits at its own projection")

        s.eq("highest y value drawn at top", max(zip(rows, dots), key=lambda p: p[0]["y"])[1][1], min(y for _, y in dots))
        s.eq("lowest y value drawn at bottom", min(zip(rows, dots), key=lambda p: p[0]["y"])[1][1], max(y for _, y in dots))
        left, top, right, bottom = B.PAD_L, B.PAD_T, B.PAD_L + B.PLOT_W, B.PAD_T + B.PLOT_H
        s.chk(all(left + 1 <= x <= right - 1 and top + 1 <= y <= bottom - 1 for x, y in dots),
              "all points sit inside frame with air")

        summary = re.search(r'<p class="summary">(.*?)</p>', page, re.S).group(1)
        s.chk(B.fmt(max(r["x"] for r in rows), "nb", 0) in summary and B.fmt(min(r["y"] for r in rows), "nb", 0) in summary,
              "summary states data extremes")
        xticks = [num(txt) for _, _, anc, txt in TICK.findall(page) if anc != "end"]
        s.chk(bool(xticks) and all(xlow <= v <= xhigh for v in xticks) and len(set(xticks)) == len(xticks),
              "horizontal ticks lie inside span without duplicates")

        trows = table_rows(page)
        s.eq("one table row per unit", len(trows), len(rows))
        s.chk(all(int(tr[0]) == i and tr[1] == r["label"] for i, (r, tr) in enumerate(zip(rows, trows), 1)),
              "table numbers and names every unit")

        s.chk(len(NAME.findall(page)) == len(rows) and "Hvert punkt har navnet sitt" in page,
              "within budget every point carries its name")
        many = write_csv(work / "many.csv", [(f"E{i}", i, (i * 7) % 40 + 50) for i in range(1, B.NAME_LIMIT + 6)])
        out_many = work / "many.html"
        call_builder("build_scatter", build_args(many, out_many))
        pm = out_many.read_text(encoding="utf-8")
        s.chk(len(NAME.findall(pm)) == B.NAME_LIMIT + 5 and all(t.isdigit() for _, _, _, t in NAME.findall(pm))
              and "Navnene står i tabellen" in pm, "past budget labels become numbers")

        twin = write_csv(work / "twin.csv", [("Alfa", 5, 70), ("Beta", 5, 70), ("Gamma", 9, 60), ("Delta", 12, 55)])
        out_twin = work / "twin.html"
        call_builder("build_scatter", build_args(twin, out_twin))
        pt = out_twin.read_text(encoding="utf-8")
        s.chk("deler plass med et annet punkt" in pt and len(table_rows(pt)) == 4, "shared places counted and kept in table")

        said = re.search(r"r = ([\u2212\-]?\d+,\d+)", page)
        s.chk(said is not None and abs(num(said.group(1)) - r_val) < 0.006, "printed r matches recomputed r")
        x1, y1, x2, y2 = (float(v) for v in FIT.search(page).groups())
        w1 = py(slope * xlow + intercept)
        s.chk(top - 0.5 <= y1 <= bottom + 0.5 and top - 0.5 <= y2 <= bottom + 0.5
              and (abs(y1 - w1) < 0.5 or abs(y1 - top) < 0.5 or abs(y1 - bottom) < 0.5)
              and abs(x1 - left) < 0.5 and abs(x2 - right) < 0.5, "fit line spans plot and stays inside box")

        flat = write_csv(work / "flat.csv", [("Alfa", 1, 50), ("Beta", 2, 50), ("Gamma", 3, 50)])
        for flang, want_r in (("nb", "0,00"), ("en", "0.00")):
            fout = work / f"flat-{flang}.html"
            fr = call_builder("build_scatter", build_args(flat, fout, "--trend", lang=flang))
            ftxt = fout.read_text(encoding="utf-8") if fr.returncode == 0 else ""
            s.chk(fr.returncode == 0 and "{value}" not in ftxt and f"r = {want_r}" in ftxt and f"+{want_r}" not in ftxt,
                  f"flat dataset renders r = {want_r} without literal placeholder ({flang})")
        t_nb, t_en = i18n.load(B.STRINGS, "nb"), i18n.load(B.STRINGS, "en")
        s.eq("negative near-zero r renders unsigned 0,00 (nb)", B.coefficient(-0.001, "nb", t_nb), "0,00")
        s.eq("negative near-zero r renders unsigned 0.00 (en)", B.coefficient(-0.001, "en", t_en), "0.00")
        s.eq("negative non-zero r keeps minus sign (nb)", B.coefficient(-0.01, "nb", t_nb), "\u22120,01")
        s.eq("negative non-zero r keeps minus sign (en)", B.coefficient(-0.01, "en", t_en), "\u22120.01")

        for label, src, extra, needle in (
            ("two points", write_csv(work / "two.csv", [("Alfa", 5, 70), ("Beta", 9, 60)]), (), "at least three"),
            ("duplicate name", write_csv(work / "dup.csv", [("Alfa", 5, 70), ("Alfa", 9, 60), ("Beta", 12, 55)]), (), "appears twice"),
            ("non-numeric x", write_csv(work / "w.csv", [("Alfa", "fem", 70), ("Beta", 9, 60), ("Gamma", 12, 55)]), (), "not numeric"),
            ("same column twice", DATA, ("--y-col", "Svartid"), "against itself"),
            ("past point ceiling", write_csv(work / "big.csv", [(f"E{i}", i % 37, (i * 11) % 53) for i in range(B.MAX_POINTS + 2)]), (), "ceiling"),
            ("too many groups", write_csv(work / "grp.csv", [(f"E{i}", i, 50 + i % 9, f"G{i % 7}") for i in range(10)], ("Enhet", "Svartid", "Tilfredshet", "Omrade")), ("--group", "Omrade"), "categorical colours"),
        ):
            r = call_builder("build_scatter", build_args(src, work / "x.html", *extra))
            s.chk(r.returncode != 0 and needle in r.stderr, f"refuses {label}")

        s.chk(out.read_bytes() == PAGE.read_bytes(), "pinned rebuild matches committed example byte for byte")
        s.chk("<script" not in page, "page carries no script")
        out_en = work / "en.html"
        call_builder("build_scatter", build_args(DATA, out_en, "--trend", lang="en"))
        check_en_clean(s, out_en.read_text(encoding="utf-8"), ("Hvert punkt", "Aksene", "Tallene bak"))
        check_svg_layout(s, PAGE, ".sc-dot", ".sc-name", widths=(1000, 1400))

        # Four mutations
        m1 = work / "m1.html"
        call_mutated("build_scatter", [("return PAD_T + PLOT_H - project(value, ylow, yhigh, 0, PLOT_H)",
                                        "return PAD_T + project(value, ylow, yhigh, 0, PLOT_H)")],
                     build_args(DATA, m1, "--trend"))
        mdots = [(float(a), float(b)) for a, b in DOT.findall(m1.read_text(encoding="utf-8"))]
        s.chk(max(zip(rows, mdots), key=lambda p: p[0]["y"])[1][1] != min(y for _, y in mdots),
              "mutation 1: inverted vertical axis caught")

        m2 = work / "m2.html"
        call_mutated("build_scatter", [("sxy / math.sqrt(sxx * syy)", "abs(sxy / math.sqrt(sxx * syy))")],
                     build_args(DATA, m2, "--trend"))
        msaid = re.search(r"r = ([\u2212\-]?\d+,\d+)", m2.read_text(encoding="utf-8"))
        s.chk(msaid is not None and abs(num(msaid.group(1)) - r_val) >= 0.006, "mutation 2: unsigned r caught")

        m3 = work / "m3.html"
        call_mutated("build_scatter", [("overlapping = len(points) - unique_places", "overlapping = 0")],
                     build_args(twin, m3))
        s.chk("deler plass" not in m3.read_text(encoding="utf-8"), "mutation 3: uncounted shared places caught")

        m4 = work / "m4.html"
        call_mutated("build_scatter", [('names = {"auto": len(points) <= NAME_LIMIT, "on": True, "off": False}[args.labels]',
                                        "names = True")], build_args(many, m4))
        s.chk(not all(t.isdigit() for _, _, _, t in NAME.findall(m4.read_text(encoding="utf-8"))),
              "mutation 4: ignored label budget caught")

    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
