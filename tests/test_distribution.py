#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The distribution page: bucket sums, edge recounting, median/p90 stats, refusals, and mutations."""
from __future__ import annotations

import csv
import math
import pathlib
import re
import statistics
import tempfile

from _harness import ROOT, Suite, call_builder, call_mutated, check_en_clean, num

DATA, PAGE = ROOT / "examples" / "38-distribution" / "saksbehandlingstid.csv", ROOT / "examples" / "38-distribution" / "behandlingstid.html"
EN_FIXTURE = ROOT / "tests" / "fixtures" / "i18n-distribution-en.csv"
STAT_PATS = (("n", r"(\d[\d\u00a0]*)\s+(?:saker|cases)"), ("median", r"median\s+([\d,.\u00a0]+)"),
             ("mean", r"(?:middel|mean)\s+([\d,.\u00a0]+)"), ("p90", r"p90\s+([\d,.\u00a0]+)"), ("max", r"(?:største|largest)\s+([\d,.\u00a0]+)"))

build_args = lambda data, out, *extra: [
    "--data", str(data), "--measure-col", "Dager", "--group-col", "Enhet", "--title", "Saksbehandlingstid per enhet",
    "--source", "Syntetisk eksempeldata (saksbehandlingstid.csv)", "--requested-by", "Fagavdelingen", "--out", str(out), *extra]
parse_panels = lambda page: [{k: num(re.search(pat, m.group(1)).group(1)) for k, pat in STAT_PATS}
                             for m in re.finditer(r'class="ds-stat"[^>]*>([^<]*)<', page)]


def parse_table(page: str) -> dict:
    groups = [(m.group(1), int(num(m.group(2)))) for m in re.finditer(r'<th scope="col" class="num">([^<]+?)\s*\(([^)]+)\)</th>', re.search(r"<thead>.*?</thead>", page, re.S).group(0))]
    edges, cells = [], []
    for row in re.finditer(r"<tr>(.*?)</tr>", re.search(r"<tbody>.*?</tbody>", page, re.S).group(0), re.S):
        pieces = re.findall(r'<th scope="row">([^<]+)</th>|<td class="num">([^<]+)</td>', row.group(1))
        lo, _, hi = pieces[0][0].partition("\u2013")
        if not edges:
            edges.append(num(lo))
        edges.append(num(hi)); cells.append([int(num(p[1])) for p in pieces[1:]])
    totals = [int(num(v)) for v in re.findall(r'<td class="num">([^<]+)</td>', re.search(r"<tfoot>.*?</tfoot>", page, re.S).group(0))]
    return {"groups": groups, "edges": edges, "cells": cells, "totals": totals}


def count_into(values: list[float], edges: list[float]) -> list[int]:
    w, counts = edges[1] - edges[0], [0] * (len(edges) - 1)
    for v in values:
        counts[min(max(math.floor((v - edges[0]) / w), 0), len(edges) - 2)] += 1
    return counts


def stats_match(page: str, by_unit: dict[str, list[float]]) -> bool:
    lines, names = parse_panels(page), [n for n in by_unit if n in page]
    if len(lines) != len(names):
        return False
    for line, name in zip(lines, names):
        vals = sorted(by_unit[name])
        p90 = vals[min(max(math.ceil(0.9 * len(vals)) - 1, 0), len(vals) - 1)]
        if line["n"] != len(vals) or abs(line["median"] - statistics.median(vals)) > 0.05 or abs(line["mean"] - statistics.fmean(vals)) > 0.05 or line["p90"] != p90 or line["max"] != max(vals):
            return False
    return True


def bars_carry_counts(page: str) -> bool:
    rects = re.findall(r'<rect class="ds-bar"[^>]*y="([\d.]+)"[^>]*>.*?</rect>', page, re.S)
    labels = re.findall(r'<text class="ds-count"[^>]*y="([\d.]+)"[^>]*>([^<]+)</text>', page)
    return len(rects) == len(labels) and all(abs(float(ry) - (float(ly) + 5)) < 0.6 for ry, (ly, _) in zip(rects, labels))


def withheld_named(page: str, group: str, count: int) -> bool:
    m, head = re.search(r'<div class="withheld">.*?</div>', page, re.S), re.search(r"<thead>.*?</thead>", page, re.S).group(0)
    return bool(m and group in m.group(0) and str(count) in m.group(0) and group not in head)


def main() -> int:
    s = Suite()
    with DATA.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    by_unit: dict[str, list[float]] = {}
    for r in rows:
        by_unit.setdefault(r["Enhet"], []).append(float(r["Dager"]))

    with tempfile.TemporaryDirectory() as raw:
        work, out = pathlib.Path(raw), pathlib.Path(raw) / "nb.html"
        done = call_builder("build_distribution", build_args(DATA, out))
        s.chk(done.returncode == 0, "builder exits 0", done.stderr[-200:])
        page = out.read_text("utf-8"); tab = parse_table(page)
        names = [g[0] for g in tab["groups"] if g[0] not in ("Totalt", "Total")]
        cols = [list(c) for c in zip(*tab["cells"])]

        s.eq("four groups drawn", len(names), 4)
        s.chk("<script" not in page and "ds-median" in page, "script-free and median line drawn")
        s.chk(all(sum(c) == len(by_unit[n]) for c, n in zip(cols[:len(names)], names)) and sum(sum(c) for c in cols[:len(names)]) == len(rows) and tab["totals"] == [len(by_unit[n]) for n in names] + [len(rows)], "bucket counts sum to group and grand totals")
        s.eq("counts match recount from printed edges", cols[:len(names)], [count_into(by_unit[n], tab["edges"]) for n in names])
        s.chk(len({round(b - a, 6) for a, b in zip(tab["edges"], tab["edges"][1:])}) == 1 and all(b > a for a, b in zip(tab["edges"], tab["edges"][1:])) and tab["edges"][-1] >= max(float(r["Dager"]) for r in rows), "edges uniform, increasing, and cover max")
        svg_panels = [[int(num(m.group(2))) for m in re.finditer(r'<rect class="ds-bar"[^>]*><title>([^<]+):\s*([\d\u00a0]+)</title>', blk)] for blk in re.split(r'(?=<text class="ds-panel")', page)[1:]]
        s.eq("SVG bars match non-zero table cells", svg_panels, [[c for c in col if c] for col in cols[:len(names)]])
        s.chk(bars_carry_counts(page) and stats_match(page, by_unit), "bar count labels and median/mean/p90/max exact")

        edge_csv, edge_out = work / "edges.csv", work / "edge.html"
        edge_csv.write_text("Sak,Enhet,Dager\n" + "\n".join(f"S-{i},Enhet nord,{v}" for i, v in enumerate((0, 5, 5, 10, 15, 15), 1)) + "\n", "utf-8")
        call_builder("build_distribution", build_args(edge_csv, edge_out, "--buckets", "3"))
        etab = parse_table(edge_out.read_text("utf-8"))
        s.eq("boundary values land in upper bucket with closed top", (etab["edges"], [c[0] for c in etab["cells"]]), ([0.0, 5.0, 10.0, 15.0], [1, 2, 3]))

        flat_csv, flat_out = work / "flat.csv", work / "flat.html"
        flat_csv.write_text("Sak,Enhet,Dager\n" + "\n".join(f"S-{i},Enhet nord,7" for i in range(4)) + "\n", "utf-8")
        call_builder("build_distribution", build_args(flat_csv, flat_out)); fp = flat_out.read_text("utf-8")
        s.chk(len(parse_table(fp)["edges"]) == 2 and "Alle 4 sakene har samme verdi" in fp, "constant-value group draws single bucket and states it")

        bad_csv, empty_csv, emp2 = work / "bad.csv", work / "empty.csv", work / "empty2.html"
        bad_csv.write_text("Sak,Enhet,Dager\nS-1,Enhet nord,3\nS-2,Enhet nord,vet ikke\n", "utf-8")
        r_bad = call_builder("build_distribution", build_args(bad_csv, work / "bad.html"))
        s.chk(r_bad.returncode == 2 and "bad.csv:3" in r_bad.stderr and "not skipped" in r_bad.stderr, "non-numeric measure refused with file and line")
        empty_csv.write_text("Sak,Enhet,Dager\nS-1,Enhet nord,3\nS-2,Enhet nord,\n", "utf-8")
        r_emp = call_builder("build_distribution", build_args(empty_csv, work / "empty.html"))
        s.chk(r_emp.returncode == 2 and "--drop-missing" in r_emp.stderr, "empty measure refused naming --drop-missing")
        call_builder("build_distribution", build_args(empty_csv, emp2, "--drop-missing"))
        s.chk("1 rader er holdt utenfor" in emp2.read_text("utf-8"), "--drop-missing discloses dropped count")

        floor_out = work / "floor.html"; call_builder("build_distribution", build_args(DATA, floor_out, "--min-group", "5"))
        fl_p = floor_out.read_text("utf-8")
        s.chk(withheld_named(fl_p, "Enhet test", 3) and parse_table(fl_p)["totals"] == [180, 150, 90, 420] and "3 saker" in fl_p, "group below --min-group withheld and disclosed")
        s.chk(out.read_bytes() == PAGE.read_bytes(), "pinned rebuild matches committed example byte for byte")

        en_out = work / "en.html"
        call_builder("build_distribution", ["--data", str(EN_FIXTURE), "--measure-col", "Days", "--group-col", "Unit", "--title", "Handling time", "--source", "Made-up example data", "--requested-by", "The case team", "--lang", "en", "--out", str(en_out)])
        en_p = en_out.read_text("utf-8")
        check_en_clean(s, en_p, ("middel", "største", "Intervall", "Saker per"))
        s.chk(not any(c in en_p for c in "æøåÆØÅ"), "English fixture page has no æøåÆØÅ")

        # Three mutations
        m1, m2, m3 = work / "m1.html", work / "m2.html", work / "m3.html"
        call_mutated("build_distribution", [("index = max(0, math.ceil(0.9 * len(ordered)) - 1)", "index = len(ordered) - 1")], build_args(DATA, m1))
        s.chk(not stats_match(m1.read_text("utf-8"), by_unit), "mutation 1: wrong p90 caught")
        call_mutated("build_distribution", [('<text class="ds-count"', '<text class="ds-none"')], build_args(DATA, m2))
        s.chk(not bars_carry_counts(m2.read_text("utf-8")), "mutation 2: missing bar count labels caught")
        call_mutated("build_distribution", [("if args.group_col and args.min_group and len(values) < args.min_group:", "if False:")], build_args(DATA, m3, "--min-group", "5"))
        s.chk(not withheld_named(m3.read_text("utf-8"), "Enhet test", 3), "mutation 3: ignored --min-group caught")
    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
