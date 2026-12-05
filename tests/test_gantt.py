#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Gantt: shared day scale, signed slip, unfinished states, refusals, layout, and mutations."""
from __future__ import annotations

import csv
import datetime as dt
import pathlib
import re
import tempfile

from _harness import ROOT, Suite, call_builder, call_mutated, check_en_clean, check_svg_layout, table_rows

EXAMPLE = ROOT / "examples" / "49-gantt"
DATA = EXAMPLE / "fremdrift.csv"
PAGE = EXAMPLE / "fremdrift.html"
TODAY = "2026-10-26"
GUTTER = 210.0

PLAN = re.compile(r'<rect class="gt-plan" data-task="([^"]*)" x="([-\d.]+)" y="[-\d.]+" width="([-\d.]+)"')
ACTUAL = re.compile(r'<rect class="(gt-actual[^"]*)" data-task="([^"]*)" x="([-\d.]+)" y="[-\d.]+" width="([-\d.]+)"')
NAME = re.compile(r'<text class="gt-name" x="[-\d.]+" y="[-\d.]+" text-anchor="end">([^<]*)</text>')
SLIP = re.compile(r'<text class="gt-slip" x="[-\d.]+" y="[-\d.]+" text-anchor="end">([^<]*)</text>')


def build_args(data: pathlib.Path, out: pathlib.Path, *extra: str, lang: str = "nb") -> list[str]:
    return ["--data", str(data), "--task", "Tiltak", "--start", "Planstart", "--end", "Planferdig",
            "--actual-start", "Faktisk-start", "--actual-end", "Faktisk-ferdig", "--today", TODAY,
            "--title", "Fremdrift per tiltak", "--source", "Syntetisk eksempeldata (fremdrift.csv)",
            "--requested-by", "Prosjektkontoret", "--lang", lang, "--out", str(out), *extra]


def own_state(row: dict) -> str:
    if not row["act_start"]:
        return "notstarted"
    if not row["act_end"]:
        return "running"
    slip = (row["act_end"] - row["plan_end"]).days
    return "late" if slip > 0 else ("early" if slip < 0 else "ontime")


def main() -> int:
    s = Suite()
    day = lambda txt: dt.date.fromisoformat(txt) if txt.strip() else None
    with DATA.open(newline="", encoding="utf-8-sig") as fh:
        rows = sorted(({"task": r["Tiltak"], "plan_start": day(r["Planstart"]), "plan_end": day(r["Planferdig"]),
                        "act_start": day(r["Faktisk-start"]), "act_end": day(r["Faktisk-ferdig"])}
                       for r in csv.DictReader(fh, delimiter=";")),
                      key=lambda r: (r["plan_start"], r["plan_end"]))
    today = dt.date.fromisoformat(TODAY)
    first = min(min(r["plan_start"] for r in rows), min(r["act_start"] for r in rows if r["act_start"]))

    with tempfile.TemporaryDirectory() as raw:
        work = pathlib.Path(raw)
        out = work / "gt.html"
        done = call_builder("build_gantt", build_args(DATA, out))
        s.chk(done.returncode == 0, "the builder exits 0", done.stderr[-200:])
        page = out.read_text(encoding="utf-8")

        plan = {name: (float(x), float(w)) for name, x, w in PLAN.findall(page)}
        actual = {name: (cls, float(x), float(w)) for cls, name, x, w in ACTUAL.findall(page)}
        started = [r["task"] for r in rows if r["act_start"]]
        s.eq("one plan bar per task in order", list(plan), [r["task"] for r in rows])
        s.eq("one actual bar per started task", sorted(actual), sorted(started))
        s.chk(all(r["task"] in page for r in rows if not r["act_start"]), "unstarted tasks named")
        s.chk(all(actual[r["task"]][0] == "gt-actual gt-running" for r in rows if r["act_start"] and not r["act_end"]),
              "running tasks styled gt-running")

        ratios = [plan[r["task"]][1] / max(1, (r["plan_end"] - r["plan_start"]).days) for r in rows]
        k = sum(ratios) / len(ratios)
        s.chk(max(ratios) - min(ratios) < 0.01, "uniform pixels per day across plan bars")
        s.chk(all(abs(plan[r["task"]][0] - (GUTTER + (r["plan_start"] - first).days * k)) <= 0.6 for r in rows),
              "plan bars start at planned date")
        s.chk(all(abs(actual[r["task"]][1] - (GUTTER + (r["act_start"] - first).days * k)) <= 0.6
                  and abs(actual[r["task"]][2] - max(2.0, ((r["act_end"] or today) - r["act_start"]).days * k)) <= 0.6
                  for r in rows if r["act_start"]),
              "actual bars share the plan scale")

        slips = {n: int(v.replace("\u2212", "-")) for n, v in zip(NAME.findall(page), SLIP.findall(page))
                 if v not in ("", "\u2013", "pågår")}
        want_slips = {r["task"]: (r["act_end"] - r["plan_end"]).days for r in rows if r["act_start"] and r["act_end"]}
        s.eq("every finished task carries exact day slip", slips, want_slips)
        signs = re.findall(r'<text class="gt-slip"[^>]*>([+\u2212]?\d+)</text>', page)
        s.chk(any(x.startswith("+") for x in signs) and any(x.startswith("\u2212") for x in signs),
              "plus and real minus signs both printed")
        s.chk(all(w in page for w in ("pågår", "ikke startet", "ferdig i tide", "ferdig før planen", "ferdig etter planen")),
              "all five state words appear")

        tbl = table_rows(page)
        s.eq("one table row per task", len(tbl), len(rows))
        state_words = {"notstarted": "ikke startet", "running": "pågår", "late": "ferdig etter planen",
                       "early": "ferdig før planen", "ontime": "ferdig i tide"}
        bad = []
        for cells, row in zip(tbl, rows):
            sl = (row["act_end"] - row["plan_end"]).days if row["act_start"] and row["act_end"] else None
            want = [row["task"], row["plan_start"].strftime("%d.%m.%Y"), row["plan_end"].strftime("%d.%m.%Y"),
                    row["act_start"].strftime("%d.%m.%Y") if row["act_start"] else "\u2013",
                    row["act_end"].strftime("%d.%m.%Y") if row["act_end"] else "\u2013",
                    ("\u2212" if sl < 0 else "+" if sl > 0 else "") + str(abs(sl)) if sl is not None else "\u2013",
                    state_words[own_state(row)]]
            if cells != want:
                bad.append((cells, want))
        s.chk(not bad and any(c[5] == "0" for c in tbl), "table cells match dates/slips/states and zero prints as 0")

        many_rows = "\n".join(f"T{i};{dt.date(2026, 6, 1) + dt.timedelta(days=i)};{dt.date(2026, 6, 4) + dt.timedelta(days=i)}"
                              for i in range(30))
        for tag, txt, extra, msg in (
            ("backwards", "Tiltak;Planstart;Planferdig;Faktisk-start;Faktisk-ferdig\nAlfa;2026-06-10;2026-06-01;;\n", (), "before the planned start"),
            ("dotted", "Tiltak;Planstart;Planferdig;Faktisk-start;Faktisk-ferdig\nAlfa;03.04.2026;10.04.2026;;\n", (), "not a date"),
            ("half", "Tiltak;Planstart;Planferdig;Faktisk-start;Faktisk-ferdig\nAlfa;2026-06-01;2026-06-05;2026-06-02;\n", ("--actual-end", ""), "go together"),
            ("many", f"Tiltak;Planstart;Planferdig\n{many_rows}\n", ("--actual-start", "", "--actual-end", ""), "ceiling"),
        ):
            src = work / f"{tag}.csv"
            src.write_text(txt, encoding="utf-8")
            r = call_builder("build_gantt", build_args(src, work / f"{tag}.html", *extra))
            s.chk(r.returncode != 0 and msg in r.stderr, f"refuses {tag}")

        s.chk(out.read_bytes() == PAGE.read_bytes(), "pinned rebuild matches committed example byte for byte")
        s.chk("<script" not in page, "page carries no script")
        out_en = work / "en.html"
        call_builder("build_gantt", build_args(DATA, out_en, lang="en"))
        check_en_clean(s, out_en.read_text(encoding="utf-8"), ("Tiltak", "pågår", "ikke startet", "i dag", "Avvik"))
        check_svg_layout(s, PAGE, ".gt-plan", ".gt-name, .gt-tick, .gt-today-label", widths=(1100, 1500))

        # Mutations: unsigned slip, zero-length bar on unstarted task, and 1.25x actual scale.
        m1 = work / "m1.html"
        call_mutated("build_gantt", [('sign = "\\u2212" if slip < 0 else ("+" if slip > 0 else "")', 'sign = ""')],
                     build_args(DATA, m1))
        msigns = re.findall(r'<text class="gt-slip"[^>]*>([+\u2212]?\d+)</text>', m1.read_text(encoding="utf-8"))
        s.chk(not any(x.startswith(("+", "\u2212")) for x in msigns), "mutation 1: unsigned slip caught")

        m2 = work / "m2.html"
        call_mutated("build_gantt", [
            ('if state == "notstarted":', 'if False:'),
            ('ax1, ax2 = px(row["act_start"]), px(row["act_end"] or today or last)',
             'ax1, ax2 = px(row["act_start"] or row["plan_start"]), px(row["act_end"] or today or last)'),
        ], build_args(DATA, m2))
        s.eq("mutation 2: unstarted zero-bar caught", len(ACTUAL.findall(m2.read_text(encoding="utf-8"))), len(rows))

        m3 = work / "m3.html"
        call_mutated("build_gantt", [('width="{max(2.0, ax2 - ax1):.2f}"', 'width="{max(2.0, ax2 - ax1) * 1.25:.2f}"')],
                     build_args(DATA, m3))
        mactual = {n: float(w) for _c, n, _x, w in ACTUAL.findall(m3.read_text(encoding="utf-8"))}
        s.chk(any(abs(mactual[r["task"]] - max(2.0, ((r["act_end"] or today) - r["act_start"]).days * k)) > 0.6
                  for r in rows if r["act_start"]),
              "mutation 3: second actual scale caught")

    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
