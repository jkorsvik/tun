#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build a standalone calendar heatmap: when in the week, and when in the year."""
from __future__ import annotations

import datetime as dt
import html
import math
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import i18n  # noqa: E402
import static_page  # noqa: E402
import tun_core  # noqa: E402
from static_page import fmt, mix_hex  # noqa: E402
from tun_core import NOT_STATED, die  # noqa: E402

TEMPLATE = ROOT / "templates" / "static-page.html"
STRINGS = "calendar"
BANDS, MAX_DAYS = 5, 400
CELL, GAP, GUTTER, PAD_T = 15, 3, 46, 30
MONTH_SHORT_NB = ("jan", "feb", "mar", "apr", "mai", "jun", "jul", "aug", "sep", "okt", "nov", "des")
MONTH_SHORT_EN = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
WEEKDAY_NB = ("man", "tir", "ons", "tor", "fre", "lør", "søn")
WEEKDAY_EN = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

BASE_CSS = """.cl-wd{fill:var(--muted);font-size:14px}
.cl-month{fill:var(--ink);font-size:14px;font-weight:600}
.cl-cell{stroke:var(--panel);stroke-width:1}
.cl-none{fill:url(#cal-hatch)}
.legend{list-style:none;padding:0;color:var(--ink);align-items:center}
.legend li{display:flex;align-items:center;gap:.4rem}
.sw{width:1rem;height:1rem;border-radius:.2rem;border:1px solid var(--line);display:inline-block}
.sw-none{background:repeating-linear-gradient(45deg,var(--rule) 0 2px,transparent 2px 5px)}
table{margin-bottom:1.5rem}"""


def parse_date(value: str, where: str) -> dt.date:
    try:
        return dt.date.fromisoformat(value.strip())
    except ValueError:
        die(f"{where}: {value!r} is not a date. Write it as YYYY-MM-DD.")


def fmt_num(value: float, lang: str) -> str:
    return fmt(value, lang, 0 if float(value).is_integer() else 1)


def fmt_date(day: dt.date, lang: str) -> str:
    if lang == "nb":
        return f"{day.day:02d}.{day.month:02d}.{day.year}"
    return f"{day.day} {MONTH_SHORT_EN[day.month - 1]} {day.year}"


def ladder_edges(low: float, high: float) -> list[float]:
    if high <= low:
        return [low, low + 1]
    for mag in (1e-3, 1e-2, 0.1, 1, 10, 100, 1000, 10000, 100000, 1000000):
        for base in (1, 2, 5):
            step = base * mag
            edges = [round(math.floor(low / step) * step, 6)]
            while edges[-1] < high and len(edges) <= BANDS + 1:
                edges.append(round(edges[-1] + step, 6))
            if len(edges) - 1 <= BANDS:
                return edges
    return [low, high]


def band_of(value: float, edges: list[float]) -> int:
    for idx in range(len(edges) - 1):
        if value < edges[idx + 1]:
            return idx
    return len(edges) - 2


def load(path: pathlib.Path, date_col: str, value_col: str) -> tuple[dict[dt.date, float], int]:
    rows, _ = static_page.load_rows(path, ((date_col, "--date"), (value_col, "--value")))
    if not tun_core.is_numeric_column(rows, value_col):
        die(f"--value names {value_col!r}, and that column is not numeric in every row.")
    values: dict[dt.date, float] = {}
    skipped = 0
    for i, row in enumerate(rows, 2):
        raw = str(row.get(date_col) or "").strip()
        num_v = tun_core.to_number(row.get(value_col))
        if not raw:
            skipped += 1
            continue
        day = parse_date(raw, f"{path.name}:{i}")
        if num_v is None:
            skipped += 1
            continue
        if day in values:
            die(f"{path.name}: {fmt_date(day, 'nb')} appears 2 times. Aggregate rows to one value per day.")
        values[day] = float(num_v)
    if not values:
        die(f"no row in {path.name} has both a date and a number.")
    return values, skipped


def main(argv: list[str] | None = None) -> int:
    ap = static_page.parser(__doc__)
    ap.add_argument("--date", required=True)
    ap.add_argument("--value", required=True)
    ap.add_argument("--from", dest="from_date", default="", metavar="YYYY-MM-DD")
    ap.add_argument("--to", dest="to_date", default="", metavar="YYYY-MM-DD")
    ap.add_argument("--clamp", type=float, default=None, metavar="N")
    args = ap.parse_args(argv)
    t = i18n.load(STRINGS, args.lang)
    lang = args.lang
    nb = lang == "nb"
    weekdays = WEEKDAY_NB if nb else WEEKDAY_EN
    mshort = MONTH_SHORT_NB if nb else MONTH_SHORT_EN

    values, skipped = load(args.data, args.date, args.value)
    first = parse_date(args.from_date, "--from") if args.from_date else min(values)
    last = parse_date(args.to_date, "--to") if args.to_date else max(values)
    if last < first:
        die("--to is before --from, so there is no calendar to draw.")
    days = (last - first).days + 1
    if days > MAX_DAYS:
        die(f"that range is {days} days, past the {MAX_DAYS} ceiling.")

    outside = sum(1 for d in values if not (first <= d <= last))
    present = {d: v for d, v in values.items() if first <= d <= last}
    if not present:
        die(
            f"no rows fall between {first.isoformat()} and {last.isoformat()} "
            f"(data runs from {min(values).isoformat()} to {max(values).isoformat()})."
        )
    missing = days - len(present)
    grid_start = first - dt.timedelta(days=first.weekday())
    width = GUTTER + ((last - grid_start).days // 7 + 1) * (CELL + GAP) + 8
    height = PAD_T + 7 * (CELL + GAP) + 30

    low, high = min(present.values()), max(present.values())
    if args.clamp is not None and args.clamp <= low:
        die(f"--clamp {fmt_num(args.clamp, 'nb')} is not above the lowest value ({fmt_num(low, 'nb')}).")
    edges = ladder_edges(low, high if args.clamp is None else max(low, min(high, float(args.clamp))))
    clamped = sum(1 for v in present.values() if v >= edges[-1]) if len(edges) > 1 else 0
    count = max(1, len(edges) - 1)
    bands = [
        {"band": i,
         "fill": mix_hex("#8fb3ae", "#2f5d9e", 0.25 + 0.75 * (i / max(1, count - 1))),
         "dark": mix_hex("#8fb3ae", "#2f5d9e", 0.45 + 0.55 * (i / max(1, count - 1))),
         "low": edges[i], "high": edges[i + 1] if i + 1 < len(edges) else None}
        for i in range(count)
    ]

    svg = [
        f'<svg viewBox="0 0 {width} {height}" role="img" aria-labelledby="cl-t cl-d">',
        '<defs><pattern id="cal-hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
        '<rect width="6" height="6" fill="var(--panel)"/><line x1="0" y1="0" x2="0" y2="6" stroke="var(--rule)" stroke-width="2"/></pattern></defs>',
        f'<title id="cl-t">{html.escape(t["svg_title"])}</title>',
        f'<desc id="cl-d">{html.escape(i18n.fill(t["svg_desc"], n=days, first=fmt_date(first, lang), last=fmt_date(last, lang), value=args.value))}</desc>',
    ]
    for r_i, name in enumerate(weekdays):
        svg.append(f'<text class="cl-wd" x="{GUTTER - 8}" y="{PAD_T + r_i * (CELL + GAP) + CELL - 4}" text-anchor="end">{html.escape(name)}</text>')
    seen_m: set[tuple[int, int]] = set()
    for idx in range(days):
        d = first + dt.timedelta(days=idx)
        if (d.year, d.month) not in seen_m:
            seen_m.add((d.year, d.month))
            svg.append(f'<text class="cl-month" x="{GUTTER + ((d - grid_start).days // 7) * (CELL + GAP)}" y="{PAD_T - 10}">{html.escape(mshort[d.month - 1])}</text>')
    for idx in range(days):
        day = first + dt.timedelta(days=idx)
        col = (day - grid_start).days // 7
        row = day.weekday()
        x, y = GUTTER + col * (CELL + GAP), PAD_T + row * (CELL + GAP)
        if day in present:
            val = present[day]
            band = bands[band_of(val, edges)]
            svg.append(f'<rect class="cl-cell cal-b{band["band"]}" data-day="{day.isoformat()}" x="{x}" y="{y}" width="{CELL}" height="{CELL}" rx="2"><title>{html.escape(fmt_date(day, lang))}: {html.escape(fmt_num(val, lang))}</title></rect>')
        else:
            svg.append(f'<rect class="cl-cell cl-none" data-day="{day.isoformat()}" x="{x}" y="{y}" width="{CELL}" height="{CELL}" rx="2"><title>{html.escape(fmt_date(day, lang))}: {html.escape(t["cell_missing"])}</title></rect>')
    svg.append("</svg>")

    light_ramp = "\n".join(f".cal-b{b['band']}{{fill:{b['fill']}}}\n.sw.cal-b{b['band']}{{background:{b['fill']}}}" for b in bands)
    dark_ramp = "\n".join(f"  .cal-b{b['band']}{{fill:{b['dark']}}}\n  .sw.cal-b{b['band']}{{background:{b['dark']}}}" for b in bands)
    legend = [
        f'<li><span class="sw cal-b{b["band"]}" aria-hidden="true"></span><span class="rg">'
        + html.escape(f"≥\u00a0{fmt_num(b['low'], lang)}" if b["high"] is None or b is bands[-1]
                      else f"{fmt_num(b['low'], lang)}–{fmt_num(b['high'], lang)}") + "</span></li>"
        for b in bands
    ] + [f'<li><span class="sw sw-none" aria-hidden="true"></span><span class="rg">{html.escape(t["legend_missing"])}</span></li>']

    busiest = sorted(present.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
    by_wd: dict[int, list[float]] = {i: [] for i in range(7)}
    for d, v in present.items():
        by_wd[d.weekday()].append(v)
    wd_rows = [
        f"<tr><td>{html.escape(name)}</td><td class=\"num\">{len(by_wd[i])}</td>"
        f'<td class="num">{html.escape(fmt_num(sum(by_wd[i]) / len(by_wd[i]), lang)) if by_wd[i] else "–"}</td>'
        f'<td class="num">{html.escape(fmt_num(min(by_wd[i]), lang)) if by_wd[i] else "–"}</td>'
        f'<td class="num">{html.escape(fmt_num(max(by_wd[i]), lang)) if by_wd[i] else "–"}</td></tr>'
        for i, name in enumerate(weekdays)
    ]
    busy_rows = [
        f"<tr><td>{html.escape(fmt_date(d, lang))}</td><td>{html.escape(weekdays[d.weekday()])}</td>"
        f'<td class="num">{html.escape(fmt_num(v, lang))}</td></tr>'
        for d, v in busiest
    ]

    b_day, b_val = busiest[0]
    q_day, q_val = min(present.items(), key=lambda kv: (kv[1], kv[0]))
    summary = i18n.fill(t["summary_line"], n=days, first=fmt_date(first, lang), last=fmt_date(last, lang), counted=len(present))
    summary += " " + i18n.fill(t["summary_busiest"], day=fmt_date(b_day, lang), value=fmt_num(b_val, lang),
                               quiet=fmt_date(q_day, lang), quietv=fmt_num(q_val, lang))
    summary += " " + (i18n.fill(t["summary_missing"], n=missing) if missing else t["summary_none_missing"])
    if outside:
        summary += " " + i18n.fill(t["summary_outside"], n=outside)
    if clamped:
        summary += " " + i18n.fill(t["summary_clamped"], n=clamped, edge=fmt_num(edges[-1], lang))

    notes_html = "".join(f"<li>{html.escape(t[k])}</li>" for k in ("note_align", "note_missing", "note_zero", "note_bands", "note_one_per_day"))
    main_html = "\n".join([
        static_page.figure_block("\n".join(svg), i18n.fill(t["caption"], first=fmt_date(first, lang), last=fmt_date(last, lang))),
        f'  <h2 id="lg-h">{html.escape(t["legend_head"])}</h2>\n  <ul class="legend" aria-labelledby="lg-h">\n  ' + "\n  ".join(legend) + "\n  </ul>",
        f'  <p class="summary">{html.escape(summary)}</p>',
        f'  <ul class="notes">{notes_html}</ul>',
        static_page.table_section(
            t["head_weekday"],
            [(t["col_weekday"], False), (t["col_days"], True), (t["col_mean"], True), (t["col_min"], True), (t["col_max"], True)],
            wd_rows, caption=t["weekday_caption"], table_id="wd-h",
        ),
        static_page.table_section(
            t["head_busiest"],
            [(t["col_date"], False), (t["col_weekday"], False), (t["col_value"], True)],
            busy_rows, caption=t["busiest_caption"], table_id="bs-h",
        ),
    ])
    source = args.source or NOT_STATED
    data = static_page.finish_page(
        args, t,
        subtitle=i18n.fill(t["sub_line"], n=days, days=len(present), value=args.value),
        records_line=f"{len(present)} days, one cell each",
        source_line=i18n.fill(t["source_line"], name=source, rows=len(present) + skipped),
        main_html=main_html,
        shape_css=f"{BASE_CSS}\n{light_ramp}",
        dark_css=dark_ramp,
        svg_min_width=f"{width / 16:.4g}rem",
        template_path=TEMPLATE,
    )
    print(f"wrote {args.out} ({len(data) / 1024:.1f} KB, {days} days, {missing} missing)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
