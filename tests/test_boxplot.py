#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The box plot: quartiles, Tukey whiskers/outliers, row order, refusals, layout, and mutations."""
from __future__ import annotations

import csv
import pathlib
import re
import tempfile

from _harness import ROOT, Suite, call_builder, call_mutated, check_en_clean, check_svg_layout, num, table_rows

EXAMPLE = ROOT / "examples" / "48-boxplot"
DATA = EXAMPLE / "saksbehandlingstid.csv"
PAGE = EXAMPLE / "boksplott.html"

BOX = re.compile(r'<rect class="bx-box" data-group="([^"]*)" x="([-\d.]+)" y="[-\d.]+" width="([-\d.]+)"')
MEDIAN = re.compile(r'<line class="bx-median" x1="([-\d.]+)"')
CAP = re.compile(r'<line class="bx-cap" x1="([-\d.]+)"')
OUTLIER = re.compile(r'<circle class="bx-outlier" data-group="([^"]*)" cx="([-\d.]+)"')
NAME = re.compile(r'<text class="bx-name" x="[-\d.]+" y="[-\d.]+" text-anchor="end">([^<]*)</text>')


def build_args(data: pathlib.Path, out: pathlib.Path, *extra: str, lang: str = "nb") -> list[str]:
    return ["--data", str(data), "--value", "Dager", "--group", "Enhet",
            "--title", "Saksbehandlingstid per enhet",
            "--source", "Syntetisk eksempeldata (saksbehandlingstid.csv)",
            "--requested-by", "Fagavdelingen", "--lang", lang, "--out", str(out), *extra]


def own_quantile(ordered: list[float], p: float) -> float:
    if len(ordered) == 1:
        return ordered[0]
    pos = (len(ordered) - 1) * p
    lo, hi = int(pos // 1), int(-(-pos // 1))
    return ordered[lo] if lo == hi else ordered[lo] + (pos - lo) * (ordered[hi] - ordered[lo])


def own_box(values: list[float]) -> dict:
    ordered = sorted(values)
    q1, mid, q3 = (own_quantile(ordered, p) for p in (0.25, 0.5, 0.75))
    iqr = q3 - q1
    inside = [v for v in ordered if q1 - 1.5 * iqr <= v <= q3 + 1.5 * iqr]
    return {"n": len(ordered), "q1": q1, "median": mid, "q3": q3, "low": inside[0], "high": inside[-1],
            "outliers": [v for v in ordered if v < q1 - 1.5 * iqr or v > q3 + 1.5 * iqr]}


def write_csv(path: pathlib.Path, rows: list[tuple[str, object]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["Enhet", "Dager"])
        w.writerows(rows)


def main() -> int:
    s = Suite()
    with DATA.open(newline="", encoding="utf-8-sig") as fh:
        groups: dict[str, list[float]] = {}
        for row in csv.DictReader(fh, delimiter=";"):
            groups.setdefault(row["Enhet"], []).append(float(row["Dager"]))
    boxes = {name: own_box(vals) for name, vals in groups.items()}

    with tempfile.TemporaryDirectory() as raw:
        work = pathlib.Path(raw)
        out = work / "bx.html"
        done = call_builder("build_boxplot", build_args(DATA, out))
        s.chk(done.returncode == 0, "the builder exits 0", done.stderr[-200:])
        page = out.read_text(encoding="utf-8")

        drawn = {name: (float(x), float(w)) for name, x, w in BOX.findall(page)}
        s.eq("one box per group", sorted(drawn), sorted(groups))
        wide = {n: boxes[n]["q3"] - boxes[n]["q1"] for n in boxes}
        scale = [drawn[n][1] / wide[n] for n in drawn if wide[n] > 0]
        s.chk(bool(scale) and max(scale) - min(scale) < 0.01, "shared linear IQR scale")
        k = sum(scale) / len(scale)
        s.chk(all(abs(drawn[n][1] - wide[n] * k) <= 0.6 for n in drawn), "each box matches its IQR")
        starts = [drawn[n][0] - boxes[n]["q1"] * k for n in drawn]
        s.chk(max(starts) - min(starts) < 0.6, "left edge sits at Q1 on shared axis")

        medians = [float(v) for v in MEDIAN.findall(page)]
        want_med = sorted(drawn[n][0] + (boxes[n]["median"] - boxes[n]["q1"]) * k for n in drawn)
        s.eq("one median line per group", len(medians), len(groups))
        s.chk(max(abs(a - b) for a, b in zip(sorted(medians), want_med)) < 0.6, "medians sit at exact median")

        caps = [float(v) for v in CAP.findall(page)]
        want_caps = sorted([drawn[n][0] + (boxes[n]["low"] - boxes[n]["q1"]) * k for n in drawn]
                           + [drawn[n][0] + (boxes[n]["high"] - boxes[n]["q1"]) * k for n in drawn])
        s.eq("two whisker caps per group", len(caps), 2 * len(groups))
        s.chk(max(abs(a - b) for a, b in zip(sorted(caps), want_caps)) < 0.6, "caps sit at Tukey fences")

        outliers = OUTLIER.findall(page)
        s.eq("every outlier beyond 1.5 IQR drawn", len(outliers), sum(len(boxes[n]["outliers"]) for n in boxes))
        per_group: dict[str, int] = {}
        for g, _ in outliers:
            per_group[g] = per_group.get(g, 0) + 1
        s.chk(all(per_group.get(n, 0) == len(boxes[n]["outliers"]) for n in boxes), "outliers match groups")
        s.chk("minste og største verdi" in page, "page states Tukey rule vs min/max")

        shown = NAME.findall(page)
        s.eq("sorted by median by default", shown, sorted(groups, key=lambda n: (boxes[n]["median"], n)))
        s.chk("sortert etter median" in page, "page states median order")
        by_name = work / "name.html"
        call_builder("build_boxplot", build_args(DATA, by_name, "--order", "name"))
        named = NAME.findall(by_name.read_text(encoding="utf-8"))
        s.chk(named == sorted(groups) and named != shown, "--order name sorts by group name")

        trows = table_rows(page)
        s.eq("one table row per group", len(trows), len(groups))
        bad = [
            f"{n}:{r}" for r, n in zip(trows, shown)
            if r[0] != n or int(r[1]) != boxes[n]["n"] or int(r[7]) != len(boxes[n]["outliers"])
            or any(abs(num(r[i]) - boxes[n][key]) > 0.005
                   for i, key in enumerate(("low", "q1", "median", "q3", "high"), 2))
        ]
        s.chk(not bad, "table matches all five numbers and outlier count", str(bad[:3]))

        for tag, data_rows, msg in (
            ("thin", [("Alfa", 5), ("Alfa", 6), ("Beta", 7), ("Beta", 8), ("Beta", 9)], "fewer than 3"),
            ("many", [(f"G{i // 4}", i % 9 + 1) for i in range(120)], "ceiling"),
            ("words", [(f"G{i}", "x") for i in range(9)], "not numeric"),
        ):
            src = work / f"{tag}.csv"
            write_csv(src, data_rows)
            r = call_builder("build_boxplot", build_args(src, work / f"{tag}.html"))
            s.chk(r.returncode != 0 and msg in r.stderr, f"refuses {tag}")

        s.chk(out.read_bytes() == PAGE.read_bytes(), "pinned rebuild matches committed example byte for byte")
        s.chk("<script" not in page, "page carries no script")
        out_en = work / "en.html"
        call_builder("build_boxplot", build_args(DATA, out_en, lang="en"))
        check_en_clean(s, out_en.read_text(encoding="utf-8"), ("En boks", "Kvartilene", "Tallene bak"))
        check_svg_layout(s, PAGE, ".bx-box", ".bx-name")

        # Mutations: min/max whiskers, snapped quantiles, and ignored row order.
        m1 = work / "m1.html"
        call_mutated("build_boxplot", [
            ("inside = [v for v in ordered if low_fence <= v <= high_fence]", "inside = ordered"),
            ("outliers = [v for v in ordered if v < low_fence or v > high_fence]", "outliers = []"),
        ], build_args(DATA, m1))
        s.chk(not OUTLIER.findall(m1.read_text(encoding="utf-8")), "mutation 1: min-max whiskers caught")

        m2 = work / "m2.html"
        call_mutated("build_boxplot", [
            ("return ordered[low] + (position - low) * (ordered[high] - ordered[low])", "return ordered[low]"),
        ], build_args(DATA, m2))
        mp2 = m2.read_text(encoding="utf-8")
        s.chk(any(abs(num(r[4]) - boxes[n]["median"]) > 0.005 for r, n in zip(table_rows(mp2), NAME.findall(mp2))),
              "mutation 2: snapped quantile caught")

        m3 = work / "m3.html"
        call_mutated("build_boxplot", [
            ('order = (sorted(boxes, key=lambda name: (boxes[name]["median"], name))',
             'order = (sorted(boxes, key=lambda name: (name, name))'),
        ], build_args(DATA, m3))
        s.eq("mutation 3: ignored row order caught", NAME.findall(m3.read_text(encoding="utf-8")), sorted(groups))

    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
