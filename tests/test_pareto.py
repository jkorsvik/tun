#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Pareto: sorted bars, cumulative line, folded tail, refusals, layout, and mutations."""
from __future__ import annotations

import csv
import pathlib
import re
import tempfile

from _harness import ROOT, Suite, call_builder, call_mutated, check_en_clean, check_svg_layout, num, table_rows

EXAMPLE = ROOT / "examples" / "52-pareto"
DATA = EXAMPLE / "henvendelser.csv"
PAGE = EXAMPLE / "arsaker.html"
THRESHOLD = 80.0

BAR = re.compile(r'<rect class="(pa-bar[^"]*)" data-label="([^"]*)" x="([-\d.]+)" y="[-\d.]+" width="([-\d.]+)"')
DOT = re.compile(r'<circle class="pa-dot" data-label="([^"]*)" cx="[-\d.]+" cy="([-\d.]+)"')
NAME = re.compile(r'<text class="pa-name" x="[-\d.]+" y="[-\d.]+" text-anchor="end">([^<]*)</text>')
PCT_TICK = re.compile(r'<text class="pa-pct" x="[-\d.]+" y="([-\d.]+)">(\d+) %</text>')


def build_args(data: pathlib.Path, out: pathlib.Path, *extra: str, lang: str = "nb") -> list[str]:
    return ["--data", str(data), "--label", "Arsak", "--value", "Antall",
            "--title", "Henvendelser per årsak",
            "--source", "Syntetisk eksempeldata (henvendelser.csv)",
            "--requested-by", "Kundesenteret", "--lang", lang, "--out", str(out), *extra]


def main() -> int:
    s = Suite()
    with DATA.open(newline="", encoding="utf-8-sig") as fh:
        rows = sorted(({"label": r["Arsak"], "value": float(r["Antall"])}
                       for r in csv.DictReader(fh, delimiter=";")),
                      key=lambda r: (-r["value"], r["label"]))
    total = sum(r["value"] for r in rows)

    with tempfile.TemporaryDirectory() as raw:
        work = pathlib.Path(raw)
        out = work / "p.html"
        done = call_builder("build_pareto", build_args(DATA, out, "--threshold", f"{THRESHOLD:g}"))
        s.chk(done.returncode == 0, "the builder exits 0", done.stderr[-200:])
        page = out.read_text(encoding="utf-8")

        bars = [(cls, lbl, float(x), float(w)) for cls, lbl, x, w in BAR.findall(page)]
        names = [b[1] for b in bars]
        s.eq("twelve categories plus folded bar", len(bars), 13)
        s.chk(names[-1].startswith("Andre") and bars[-1][0] == "pa-bar pa-folded", "folded bar is last and marked")
        s.eq("twelve largest drawn in order", names[:-1], [r["label"] for r in rows[:12]])

        k = max(b[3] for b in bars) / max(r["value"] for r in rows[:12])
        folded_val = sum(r["value"] for r in rows[12:])
        s.chk(all(abs(b[3] - next(r["value"] for r in rows if r["label"] == b[1]) * k) <= 0.6 for b in bars[:-1]),
              "bars share one linear scale")
        s.chk(abs(bars[-1][3] - folded_val * k) < 0.6, "folded bar shares the same scale")

        ticks = {int(p): float(y) for y, p in PCT_TICK.findall(page)}
        dots = {lbl: float(y) for lbl, y in DOT.findall(page)}
        b0, b100 = ticks[0] - 4, ticks[100] - 4
        running = 0.0
        bad_dots = []
        for r in rows[:12]:
            running += r["value"]
            if abs(dots[r["label"]] - (b0 + (b100 - b0) * (running / total))) > 0.7:
                bad_dots.append(r["label"])
        s.chk(not bad_dots and abs(dots[names[-1]] - b100) < 0.7, "cumulative dots sit at exact shares and end at 100%")

        tbl = table_rows(page)
        s.eq("one table row per bar", len(tbl), len(bars))
        s.chk(abs(sum(num(c[2]) for c in tbl) - 100.0) < 0.001, "shares sum to 100.0")
        s.chk(abs(num(tbl[-1][3]) - 100.0) < 0.051, "cumulative ends at 100.0")

        vital = next((i for i in range(1, len(rows) + 1)
                      if sum(r["value"] for r in rows[:i]) / total * 100 >= THRESHOLD), len(rows))
        summary = re.search(r'<p class="summary">(.*?)</p>', page, re.S).group(1)
        s.chk(f"De {vital} største" in summary, "summary names exact vital-few count")

        far = work / "far.html"
        call_builder("build_pareto", build_args(DATA, far, "--threshold", "99.5"))
        far_vital = next((i for i in range(1, len(rows) + 1)
                          if sum(r["value"] for r in rows[:i]) / total * 100 >= 99.5), len(rows))
        s.chk(far_vital > 12 and f"De {far_vital} største" in far.read_text(encoding="utf-8"),
              "vital-few counts real categories past the fold")

        for name, csv_txt, extra, msg in (
            ("neg", "Arsak;Antall\nAlfa;10\nBeta;-3\n", (), "negative"),
            ("zero", "Arsak;Antall\nAlfa;0\nBeta;0\n", (), "every value"),
            ("one", None, ("--top", "1"), "at least 2"),
            ("thr", None, ("--threshold", "120"), "not a share"),
        ):
            src = DATA if csv_txt is None else work / f"{name}.csv"
            if csv_txt is not None:
                src.write_text(csv_txt, encoding="utf-8")
            r = call_builder("build_pareto", build_args(src, work / f"{name}.html", *extra))
            s.chk(r.returncode != 0 and msg in r.stderr, f"refuses {name}")

        s.chk(out.read_bytes() == PAGE.read_bytes(), "pinned rebuild matches committed example byte for byte")
        s.chk("<script" not in page, "page carries no script")
        out_en = work / "en.html"
        call_builder("build_pareto", build_args(DATA, out_en, lang="en"))
        check_en_clean(s, out_en.read_text(encoding="utf-8"), ("Andre (", "kumulert", "Andel", "Kategori"))
        check_svg_layout(s, PAGE, ".pa-bar", ".pa-name, .pa-val, .pa-pct", clip_sel=".pa-name")

        # Mutations: unsorted bars, wrong share denominator, and dropped folded tail.
        m1 = work / "m1.html"
        call_mutated("build_pareto", [('out.sort(key=lambda r: (-r["value"], r["label"]))', 'out.sort(key=lambda r: r["label"])')],
                     build_args(DATA, m1))
        s.chk(NAME.findall(m1.read_text(encoding="utf-8")) != names[:len(NAME.findall(m1.read_text(encoding="utf-8")))],
              "mutation 1: unsorted bars caught")

        m2 = work / "m2.html"
        call_mutated("build_pareto", [("largest_remainder([r[\"value\"] for r in drawn], total)",
                                       "largest_remainder([r[\"value\"] for r in drawn], total * 0.98)")],
                     build_args(DATA, m2))
        s.chk(abs(sum(num(c[2]) for c in table_rows(m2.read_text(encoding="utf-8"))) - 100.0) > 0.001,
              "mutation 2: unnormalised shares caught")

        m3 = work / "m3.html"
        call_mutated("build_pareto", [("if tail:", "if False:")], build_args(DATA, m3))
        s.eq("mutation 3: dropped tail caught", len(DOT.findall(m3.read_text(encoding="utf-8"))), 12)

    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
