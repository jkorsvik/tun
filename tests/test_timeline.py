#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The timeline: bars placed by their own dates, picture and table agree, rulers, refusals."""
from __future__ import annotations

import datetime as dt
import pathlib
import re
import tempfile

from _harness import ROOT, Suite, call_builder, call_mutated, check_en_clean, table_rows

TEMPLATE = ROOT / "templates" / "static-page.html"
EXAMPLE = ROOT / "examples" / "35-timeline"
EX_DATA = EXAMPLE / "milepaeler.csv"
EX_PAGE = EXAMPLE / "tidslinje.html"
W, LABEL_W, PAD_R = 1000, 300, 16
BAR = re.compile(r'<rect class="tl-bar" x="([-\d.]+)" y="[-\d.]+" width="([-\d.]+)"')


def build(out: pathlib.Path, data: pathlib.Path, *extra: str, no_today: bool = True):
    flags = ["--no-today"] if no_today else []
    return call_builder("build_timeline", ["--data", str(data), "--title", "Tidslinje", *flags, "--out", str(out), *extra])


def write_csv(path: pathlib.Path, rows: list[str]) -> pathlib.Path:
    path.write_text("Task,Start,End,Group,Owner,Status\n" + "\n".join(rows) + "\n", encoding="utf-8")
    return path


def main() -> int:
    s = Suite()
    s.chk(TEMPLATE.is_file(), "shared static template exists")
    with tempfile.TemporaryDirectory() as td:
        work = pathlib.Path(td)
        data = write_csv(work / "plan.csv", [
            "Alfa,2026-01-05,2026-01-16,Forst,Team A,Pagaende",
            "Beta,2026-01-12,2026-02-06,Forst,Team B,Pagaende",
            "Gamma,2026-02-02,2026-02-06,Andre,Team A,Planlagt",
            "Delta,2026-02-09,2026-02-09,Andre,Team B,Planlagt",
        ])
        page = work / "tl.html"
        res = build(page, data, "--today", "2026-01-20")
        s.chk(res.returncode == 0, "the builder runs", res.stderr[-200:])
        blob = page.read_text(encoding="utf-8")

        parsed = [("Alfa", "2026-01-05", "2026-01-16"), ("Beta", "2026-01-12", "2026-02-06"),
                  ("Gamma", "2026-02-02", "2026-02-06"), ("Delta", "2026-02-09", "2026-02-09")]
        sub = re.search(r'class="sub">[^<]*?(\d{2})\.(\d{2})\.(\d{4}) til (\d{2})\.(\d{2})\.(\d{4})', blob)
        s.chk(sub is not None, "the page states the window it drew")
        dom_start = dt.date(int(sub.group(3)), int(sub.group(2)), int(sub.group(1)))
        dom_end = dt.date(int(sub.group(6)), int(sub.group(5)), int(sub.group(4)))
        span = max(1, (dom_end - dom_start).days)
        plot = W - LABEL_W - PAD_R
        got = [(float(x), float(w)) for x, w in BAR.findall(blob)]
        s.eq("one bar per row", len(got), len(parsed))
        wrong = [
            name for (name, st, en), (bx, bw) in zip(parsed, got)
            if abs(bx - (LABEL_W + (dt.date.fromisoformat(st) - dom_start).days / span * plot)) > 1.0
            or abs(bw - max(3.0, (dt.date.fromisoformat(en) - dt.date.fromisoformat(st)).days / span * plot + plot / span)) > 1.5
        ]
        s.chk(not wrong, "every bar starts and ends where its own dates put it", str(wrong))
        s.chk(got[0][0] < got[1][0] < got[3][0], "a later start is further right")
        s.chk(3.0 <= got[3][1] <= got[2][1], "a one-day row is still a visible bar")

        trows = table_rows(blob)
        s.eq("table has the same row count as picture", len(trows), len(parsed))
        s.eq("table preserves source row order", [r[0] for r in trows], [p[0] for p in parsed])
        s.eq("table writes dates out", [trows[0][1], trows[0][2]], ["05.01.2026", "16.01.2026"])

        for days, label in ((10, "dagsmerker"), (200, "ukemerker"), (800, "månedsmerker"), (3000, "kvartalsmerker")):
            sd = write_csv(work / f"span{days}.csv", [f"Lang,2026-01-05,{(dt.date(2026, 1, 5) + dt.timedelta(days=days)).isoformat()},En,Team,Ok"])
            so = work / f"span{days}.html"
            r = build(so, sd)
            s.chk(r.returncode == 0 and label in so.read_text(encoding="utf-8"), f"{days} days uses {label}")

        for what, rows_in, words in (
            ("end before start", ["Snu,2026-03-10,2026-03-01,En,Team,Ok"], ("ends", "before it starts")),
            ("non-ISO date", ["Dato,10.03.2026,2026-03-20,En,Team,Ok"], ("not a date", "YYYY-MM-DD")),
            ("long label", ["Denne raden har et navn som er alt for langt,2026-03-01,2026-03-02,En,Team,Ok"], ("overlaps the bars",)),
            ("too many rows", [f"Rad {i},2026-01-05,2026-01-06,En,Team,Ok" for i in range(80)], ("unreadable",)),
            ("empty file", [], ("no rows",)),
        ):
            r = build(work / "bad.html", write_csv(work / "bad.csv", rows_in))
            s.chk(r.returncode == 2 and all(w in r.stderr for w in words), f"refuses {what}", r.stderr[-120:])

        inside, outside = work / "inside.html", work / "outside.html"
        build(inside, data, "--today", "2026-01-20", no_today=False)
        build(outside, data, "--today", "2027-06-01", no_today=False)
        s.chk('class="tl-today"' in inside.read_text(encoding="utf-8"), "today inside window is drawn")
        s.chk('class="tl-today"' not in outside.read_text(encoding="utf-8"), "today outside window is omitted")
        s.chk('class="tl-today"' not in blob, "--no-today draws none")

        s.chk('role="img"' in blob and 'aria-labelledby="tl-t tl-d"' in blob, "SVG named and described")
        s.chk("{" not in re.search(r'<desc id="tl-d">([^<]*)</desc>', blob).group(1), "desc has no unfilled slot")
        s.chk("<script" not in blob.lower(), "no script element")

        pinned = work / "pinned.html"
        call_builder("build_timeline", [
            "--data", str(EX_DATA), "--title", "Utredningen: når skjer det",
            "--source", "Syntetisk eksempeldata (milepaeler.csv)", "--requested-by", "Programmet",
            "--out", str(pinned),
        ])
        s.chk(pinned.read_bytes() == EX_PAGE.read_bytes(), "pinned rebuild matches committed example byte for byte")

        en = work / "en.html"
        build(en, data, "--today", "2026-01-20", "--lang", "en")
        eblob = en.read_text(encoding="utf-8")
        s.chk(all(w in eblob for w in ("The rows behind the picture", "Start", "End", "Days", "Group")), "English headings present")
        check_en_clean(s, eblob, ("Radene bak bildet", "Dager", "ukemerker", " ikke "))

        mut = work / "mut.html"
        call_mutated("build_timeline", [("LABEL_W + (day - dom_start).days / span * plot", "LABEL_W + 40.0")],
                     ["--data", str(data), "--title", "Tidslinje", "--no-today", "--out", str(mut)])
        mbars = [(float(x), float(w)) for x, w in BAR.findall(mut.read_text(encoding="utf-8"))]
        s.chk(not (mbars[0][0] < mbars[1][0] < mbars[3][0]), "mutation: collapsed x scale caught")

    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
