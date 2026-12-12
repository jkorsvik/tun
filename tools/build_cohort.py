#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build a standalone cohort grid: one row per cohort, one column per period since it started."""
from __future__ import annotations

import datetime as dt
import html
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import i18n  # noqa: E402
import static_page  # noqa: E402
from static_page import ink_on, mix_hex  # noqa: E402
from tun_core import NOT_STATED, die  # noqa: E402

TEMPLATE = ROOT / "templates" / "static-page.html"
STRINGS = "cohort"
MAX_COHORTS, MAX_PERIODS = 40, 24
EDGES = (10, 25, 50, 75)
RAMP = tuple(mix_hex("#ffffff", "#2f5d9e", f) for f in (0.12, 0.32, 0.55, 0.78, 1.00))
PERIOD_KEYS = {"month": "period_month", "week": "period_week"}
BAND_KEYS = ("band_0", "band_1", "band_2", "band_3", "band_4")
_ISO = re.compile(r"^(\d{4})-(\d{2})(?:-(\d{2}))?$")

SHAPE_CSS = """:root{--hatch-1:#f2f2f2;--hatch-2:#8f8f8f}
.scroll{overflow-x:auto}
.cap{margin:0 0 .75rem;color:var(--muted);font-size:.875rem;line-height:1.5}
.sr-only{position:absolute;width:1px;height:1px;margin:-1px;padding:0;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap;border:0}
.hint{display:none;margin:.5rem 0 0;color:var(--muted);font-size:.875rem;line-height:1.5}
@media (max-width:40rem){.hint{display:block}}
table{border-collapse:separate;border-spacing:2px;border:0;background:transparent}
th,td{padding:.5rem .625rem;text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap;border-bottom:0}
thead th{font-weight:600;text-align:center}
thead th.row-h{text-align:left}
tbody th{background:var(--brand-soft);color:var(--on-brand-soft);text-align:left;font-weight:600}
tbody th .sz{display:block;font-weight:400;font-size:.875rem;color:var(--muted)}
td.future{background:repeating-linear-gradient(45deg,var(--hatch-1) 0 .1875rem,var(--hatch-2) .1875rem .375rem)}
td .pc{display:block;font-size:.875rem;font-weight:400;opacity:.9}
.legend{list-style:none;padding:0;color:var(--ink)}
.legend li{display:flex;align-items:center;gap:.5rem;font-size:.875rem;line-height:1.5}
.legend .sw{display:inline-block;width:1.5rem;height:1rem;border:1px solid var(--line);border-radius:.1875rem}
.legend .sw-future{background:repeating-linear-gradient(45deg,var(--hatch-1) 0 .1875rem,var(--hatch-2) .1875rem .375rem)}
.meta{margin:0;padding-left:1.25rem;font-size:.875rem;line-height:1.5;color:var(--muted)}
.meta li{margin:.25rem 0}"""
DARK_CSS = "  :root{--hatch-1:#1d4a52;--hatch-2:#5f9aa8}"
PRINT_CSS = "  .meta{color:#000}\n  thead{display:table-header-group}"


def band_of(share: float) -> int:
    for idx, edge in enumerate(EDGES):
        if share < edge:
            return idx
    return len(EDGES)


def ink_for(fill: str) -> str:
    return ink_on(fill, "#0a0a0a", "#ffffff")


def share_pct(count: int, size: int) -> int:
    return (count * 200 + size) // (2 * size)


def period_of(value: object, row_no: int, column: str, unit: str) -> int:
    text = str(value or "").strip()
    m = _ISO.match(text)
    if not m:
        die(f"{column!r} must hold dates as YYYY-MM-DD (or YYYY-MM for months), and row {row_no} holds {text!r}.")
    year, month, day = int(m.group(1)), int(m.group(2)), m.group(3)
    if not 1 <= month <= 12:
        die(f"{column!r} row {row_no} holds month {month} in {text!r}, which is not a month")
    if unit == "month":
        return year * 12 + (month - 1)
    if day is None:
        die(f"--period week needs a full date, and row {row_no} holds {text!r}.")
    try:
        monday = dt.date(year, month, int(day))
    except ValueError:
        die(f"{column!r} row {row_no} holds {text!r}, which is not a real date")
    monday -= dt.timedelta(days=monday.weekday())
    return (monday.toordinal() - 1) // 7


def label_of(idx: int, unit: str) -> str:
    if unit == "month":
        return f"{idx // 12:04d}-{idx % 12 + 1:02d}"
    iso = dt.date.fromordinal(idx * 7 + 1).isocalendar()
    return f"{iso.year:04d}-W{iso.week:02d}"


def load(path: pathlib.Path, id_col: str, date_col: str, unit: str) -> tuple[dict[str, dict[int, int]], int]:
    rows, _ = static_page.load_rows(path, ((id_col, "--id"), (date_col, "--date")), coerce=False)
    seen: dict[str, dict[int, int]] = {}
    blank = 0
    for idx, row in enumerate(rows, 2):
        entity = str(row.get(id_col) or "").strip()
        if not entity:
            blank += 1
            continue
        p = period_of(row.get(date_col), idx, date_col, unit)
        bucket = seen.setdefault(entity, {})
        bucket[p] = bucket.get(p, 0) + 1
    if not seen:
        die(f"no row in {path.name} has both {id_col!r} and {date_col!r} filled in")
    return seen, blank


def main(argv: list[str] | None = None) -> int:
    ap = static_page.parser(__doc__)
    ap.add_argument("--id", required=True)
    ap.add_argument("--date", required=True)
    ap.add_argument("--period", choices=("month", "week"), default="month")
    ap.add_argument("--min-cohort", type=int, default=5)
    ap.add_argument("--max-periods", type=int, default=12)
    ap.add_argument("--subtitle", default="")
    args = ap.parse_args(argv)
    lang = args.lang
    if not 1 <= args.max_periods <= MAX_PERIODS:
        die(f"--max-periods must be between 1 and {MAX_PERIODS}")
    if args.min_cohort < 1:
        die("--min-cohort must be at least 1")
    t = i18n.load(STRINGS, lang)

    seen, blank = load(args.data, args.id, args.date, args.period)
    groups: dict[int, dict[int, int]] = {}
    for periods_map in seen.values():
        first = min(periods_map)
        counts = groups.setdefault(first, {})
        for p in periods_map:
            offset = p - first
            if 0 <= offset < args.max_periods:
                counts[offset] = counts.get(offset, 0) + 1
    last = max(max(pm) for pm in seen.values())
    rows = [{"index": f, "label": label_of(f, args.period), "size": groups[f].get(0, 0), "cells": groups[f]}
            for f in sorted(groups)]
    if len(rows) > MAX_COHORTS:
        die(f"the data holds {len(rows)} cohorts and this page draws at most {MAX_COHORTS}.")

    drawn = [r for r in rows if r["size"] >= args.min_cohort]
    small = [r for r in rows if r["size"] < args.min_cohort]
    if not drawn:
        die(f"every cohort is smaller than --min-cohort {args.min_cohort} (the largest holds {max(r['size'] for r in rows)}).")
    periods = min(args.max_periods, last - min(r["index"] for r in drawn) + 1)
    word = lambda n: t["word_one" if n == 1 else "word_other"]
    pct_str = lambda v: f"{v}\u00a0%" if lang == "nb" else f"{v}%"

    trows = []
    for row in drawn:
        cells = []
        for k in range(periods):
            cnt = row["cells"].get(k)
            if cnt is None:
                cells.append('<td class="future"></td>')
            else:
                fill = RAMP[band_of(share_pct(cnt, row["size"]))]
                pct_txt = pct_str(share_pct(cnt, row["size"]))
                cells.append(f'<td style="background:{fill};color:{ink_for(fill)}">{i18n.group_int(cnt, lang)}<span class="pc">{html.escape(pct_txt)}</span></td>')
        sz_lbl = i18n.fill(t["col_size"], n=i18n.group_int(row["size"], lang), word=word(row["size"]))
        trows.append(f'      <tr><th scope="row">{html.escape(row["label"])}<span class="sz">{html.escape(sz_lbl)}</span></th>' + "".join(cells) + "</tr>")

    head_cols = "".join(f'<th scope="col">+{k}</th>' for k in range(periods))
    caption = html.escape(f'{t["caption_intro"]} {t["caption_future"]}')
    fig_html = (
        f'  <figure class="figure">\n'
        f'    <p class="cap" aria-hidden="true">{caption}</p>\n'
        f'    <div class="scroll"><table>\n'
        f'      <caption class="sr-only">{caption}</caption>\n'
        f'      <thead><tr><th scope="col" class="row-h">{html.escape(t["col_cohort"])}</th>{head_cols}</tr></thead>\n'
        f'      <tbody>\n' + "\n".join(trows) + '\n      </tbody>\n'
        f'    </table></div>\n'
        f'    <p class="hint">{html.escape(t["scroll_hint"])}</p>\n  </figure>'
    )
    leg_items = [f'    <li><span class="sw" style="background:{fill}"></span>{html.escape(t[BAND_KEYS[i]])}</li>'
                 for i, fill in enumerate(RAMP)]
    leg_items.append(f'    <li><span class="sw sw-future"></span>{html.escape(t["band_future"])}</li>')
    leg_html = f'  <ul class="legend" aria-label="{html.escape(t["legend_head"])}">\n' + "\n".join(leg_items) + "\n  </ul>"

    biggest = max(drawn, key=lambda r: (r["size"], -r["index"]))
    k1 = biggest["cells"].get(1)
    lead = (t["note_none"] if periods < 2 or k1 is None
            else i18n.fill(t["note_lead"], cohort=biggest["label"], size=i18n.group_int(biggest["size"], lang),
                           word=word(biggest["size"]), k1=i18n.group_int(k1, lang),
                           k1p=i18n.group_int(share_pct(k1, biggest["size"]), lang)))
    small_list = ", ".join(f"{r['label']} ({i18n.group_int(r['size'], lang)})" for r in small) if small else t["none"]
    meta_notes = [
        i18n.fill(t["meta_1"], entity=args.id), t["meta_2"], t["meta_3"], t["meta_4"],
        i18n.fill(t["meta_5"], mincohort=i18n.group_int(args.min_cohort, lang), word=word(args.min_cohort), smalllist=small_list),
        i18n.fill(t["meta_6"], period=t[PERIOD_KEYS[args.period]]),
    ]
    meta_html = f'  <h2 id="how-h">{html.escape(t["head_notes"])}</h2>\n  <ul class="meta" aria-labelledby="how-h">' + "".join(f"<li>{html.escape(m)}</li>" for m in meta_notes) + "</ul>"

    source_line = args.source or args.data.name
    if blank:
        source_line += " \u00b7 " + i18n.fill(t["blank_rows"], n=i18n.group_int(blank, lang), entity=args.id)
    if not args.source:
        args.source = source_line
    subtitle = args.subtitle or i18n.fill(t["sub_line"], cohorts=len(drawn), entities=i18n.group_int(len(seen), lang), word=word(len(seen)))

    data = static_page.finish_page(
        args, t,
        subtitle=subtitle,
        records_line=f"{len(drawn)} cohorts drawn, {i18n.group_int(len(seen), lang)} distinct {word(len(seen))}",
        source_line=source_line,
        main_html="\n".join([fig_html, leg_html, f'  <p class="summary">{html.escape(lead)}</p>', meta_html]),
        shape_css=SHAPE_CSS,
        dark_css=DARK_CSS,
        print_css=PRINT_CSS,
        max_width="86rem",
        template_path=TEMPLATE,
    )
    print(f"wrote {args.out} ({len(data) / 1024:.1f} KB, {len(drawn)}x{periods} {args.period}s, {len(seen)} people)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
