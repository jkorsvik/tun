#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The bullet chart: value, target, signed gap, direction flip, refusals, layout, and mutations."""
from __future__ import annotations

import csv
import pathlib
import re
import tempfile

from _harness import ROOT, Suite, call_builder, call_mutated, check_en_clean, check_svg_layout, num, table_rows

EXAMPLE = ROOT / "examples" / "51-bullet"
DATA = EXAMPLE / "dekning.csv"
PAGE = EXAMPLE / "dekning.html"
NOTE = "styremøtet 12.05.2026"

TRACK = re.compile(r'<rect class="bl-track" x="([-\d.]+)" y="[-\d.]+" width="([-\d.]+)"')
BAR = re.compile(r'<rect class="(bl-bar[^"]*)" data-label="([^"]*)" x="([-\d.]+)" y="[-\d.]+" width="([-\d.]+)"')
TARGET = re.compile(r'<line class="bl-target" data-label="([^"]*)" x1="([-\d.]+)"')
NUM = re.compile(r'<text class="bl-num" x="[-\d.]+" y="[-\d.]+" text-anchor="end">([^<]*)</text>')
NAME = re.compile(r'<text class="bl-name" x="[-\d.]+" y="[-\d.]+" text-anchor="end">([^<]*)</text>')
TICK = re.compile(r'<text class="bl-tick" x="[-\d.]+" y="[-\d.]+" text-anchor="middle">([^<]*)</text>')


def build_args(data: pathlib.Path, out: pathlib.Path, *extra: str,
               lang: str = "nb", direction: str = "up") -> list[str]:
    return ["--data", str(data), "--label", "Enhet", "--value", "Dekning", "--target", "Maal",
            "--direction", direction, "--target-note", NOTE, "--title", "Dekning mot mål per enhet",
            "--source", "Syntetisk eksempeldata (dekning.csv)", "--requested-by", "Fagavdelingen",
            "--lang", lang, "--out", str(out), *extra]


def main() -> int:
    s = Suite()
    with DATA.open(newline="", encoding="utf-8-sig") as fh:
        rows = [{"label": r["Enhet"], "value": float(r["Dekning"]), "target": float(r["Maal"])}
                for r in csv.DictReader(fh, delimiter=";")]

    with tempfile.TemporaryDirectory() as raw:
        work = pathlib.Path(raw)
        out = work / "b.html"
        done = call_builder("build_bullet", build_args(DATA, out))
        s.chk(done.returncode == 0, "the builder exits 0", done.stderr[-200:])
        page = out.read_text(encoding="utf-8")

        bars = {name: (float(x), float(w)) for _cls, name, x, w in BAR.findall(page)}
        marks = {name: float(x) for name, x in TARGET.findall(page)}
        names = NAME.findall(page)
        s.eq("a bar per unit", sorted(bars), sorted(r["label"] for r in rows))
        s.eq("a target mark per unit", sorted(marks), sorted(bars))
        s.eq("a name and track per row", (len(names), len(TRACK.findall(page))), (len(rows), len(rows)))

        tick_values = [num(v) for v in TICK.findall(page)]
        tick_x = [float(x) for x in re.findall(r'<text class="bl-tick" x="([-\d.]+)"', page)]
        b = (tick_values[-1] - tick_values[0]) / (tick_x[-1] - tick_x[0])
        a = tick_values[0] - b * tick_x[0]
        s.chk(all(abs(a + b * x - v) < 0.2 for x, v in zip(tick_x, tick_values)), "ticks evenly spaced")
        s.chk(all(abs(marks[r["label"]] - (r["target"] - a) / b) <= 0.7 for r in rows), "marks at target")
        s.chk(all(abs(a + b * (bars[r["label"]][0] + bars[r["label"]][1]) - r["value"]) <= 0.5 for r in rows),
              "bars end at value")
        s.chk(min(tick_values) == 0 and all(v >= 0 for v in tick_values) and "starter på null" in page,
              "positive axis starts at zero and states rule")

        gaps = dict(zip(names, NUM.findall(page)))
        s.chk(all(abs(num(gaps[r["label"]].split("\u00b7")[-1]) - (r["value"] - r["target"])) <= 0.051
                  for r in rows), "every gap is value minus target")
        s.chk(any("\u2212" in f.split("\u00b7")[-1] for f in gaps.values())
              and any(f.split("\u00b7")[-1].strip().startswith("+") for f in gaps.values()),
              "both gap signs appear")

        tbl = table_rows(page)
        states = {c[0]: c[4] for c in tbl}
        behind = {r["label"] for r in rows if r["value"] < r["target"]}
        ahead = {r["label"] for r in rows if r["value"] > r["target"]}
        s.chk(all(states[n] == "bak målet" for n in behind)
              and all(states[n] == "foran målet" for n in ahead)
              and all(states[n] == "på målet" for n in set(states) - behind - ahead),
              "state words match behind/ahead/at")
        s.eq("rows sorted furthest behind first", [c[0] for c in tbl],
             [r["label"] for r in sorted(rows, key=lambda r: (r["value"] - r["target"], r["label"]))])

        by_name = work / "name.html"
        call_builder("build_bullet", build_args(DATA, by_name, "--order", "name"))
        s.eq("--order name sorts by name", [c[0] for c in table_rows(by_name.read_text(encoding="utf-8"))],
             sorted(r["label"] for r in rows))

        down = work / "down.html"
        call_builder("build_bullet", build_args(DATA, down, direction="down"))
        down_behind = {c[0] for c in table_rows(down.read_text(encoding="utf-8")) if c[4] == "bak målet"}
        s.chk(down_behind == ahead and down_behind != behind, "--direction down flips verdict")

        for tag, txt, msg in (
            ("notarget", "Enhet;Dekning;Maal\nAlfa;90;90\nBeta;80;\n", "no target"),
            ("words", "Enhet;Dekning;Maal\nAlfa;høy;90\n", "not numeric"),
            ("many", "Enhet;Dekning;Maal\n" + "\n".join(f"E{i};85;90" for i in range(31)) + "\n", "ceiling"),
            ("long", "Enhet;Dekning;Maal\n" + "x" * 40 + ";80;90\n", "characters"),
        ):
            src = work / f"{tag}.csv"
            src.write_text(txt, encoding="utf-8")
            r = call_builder("build_bullet", build_args(src, work / f"{tag}.html"))
            s.chk(r.returncode != 0 and msg in r.stderr, f"refuses {tag}")

        s.chk(out.read_bytes() == PAGE.read_bytes(), "pinned rebuild matches committed example byte for byte")
        s.chk("<script" not in page, "page carries no script")
        out_en = work / "en.html"
        call_builder("build_bullet", build_args(DATA, out_en, lang="en"))
        check_en_clean(s, out_en.read_text(encoding="utf-8"), ("bak målet", "foran målet", "på målet", "Avvik", "Enhet"))
        check_svg_layout(s, PAGE, ".bl-bar", ".bl-name, .bl-num")

        # Mutations: ignored direction, unsigned gap, padded axis below zero, and misplaced target mark.
        m1 = work / "m1.html"
        call_mutated("build_bullet", [('sign = 1.0 if args.direction == "up" else -1.0', 'sign = 1.0')],
                     build_args(DATA, m1, direction="down"))
        s.eq("mutation 1: ignored direction caught",
             {c[0] for c in table_rows(m1.read_text(encoding="utf-8")) if c[4] == "bak målet"}, behind)

        m2 = work / "m2.html"
        call_mutated("build_bullet", [('sign = "\\u2212" if value < 0 else "+"', 'sign = ""')],
                     build_args(DATA, m2))
        s.chk(not any("\u2212" in f.split("\u00b7")[-1] for f in NUM.findall(m2.read_text(encoding="utf-8"))),
              "mutation 2: unsigned gap caught")

        m3 = work / "m3.html"
        call_mutated("build_bullet", [("low_pad = 0.0 if min(every) >= 0 else span * 0.03", "low_pad = span * 0.03")],
                     build_args(DATA, m3))
        s.chk(min(num(v) for v in TICK.findall(m3.read_text(encoding="utf-8"))) < 0,
              "mutation 3: padded axis below zero caught")

        m4 = work / "m4.html"
        call_mutated("build_bullet", [('x1="{px(row["target"]):.2f}"', 'x1="{px(row["value"]):.2f}"')],
                     build_args(DATA, m4))
        mmarks = {n: float(x) for n, x in TARGET.findall(m4.read_text(encoding="utf-8"))}
        s.chk(any(abs(mmarks[r["label"]] - marks[r["label"]]) > 0.7 for r in rows if r["value"] != r["target"]),
              "mutation 4: misplaced target mark caught")

    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
