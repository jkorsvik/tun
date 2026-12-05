#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build a standalone small-multiples page: one panel per group, all on ONE shared scale."""
from __future__ import annotations

import html
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import i18n  # noqa: E402
import static_page  # noqa: E402
import tun_core  # noqa: E402
from tun_core import NOT_STATED, die  # noqa: E402

TEMPLATE = ROOT / "templates" / "static-page.html"
STRINGS = "smallmultiples"
ORDER_KEYS = {"name": "order_name", "latest": "order_latest", "change": "order_change"}
ORDER_CHOICES = tuple(ORDER_KEYS)
MAX_PANELS, MIN_PERIODS = 16, 3
PANEL_W, PANEL_H, PAD_L, PAD_R, PAD_T, PAD_B, AXIS_W, COL_GAP, ROW_GAP = 250, 132, 12, 12, 30, 14, 44, 20, 26

SHAPE_CSS = """:root{--sm-rule:#c9d6d5;--sm-rule-top:#8fb3ae}
.sm-box{fill:none;stroke:var(--line);stroke-width:1}
.sm-name{fill:var(--ink);font-size:14px;font-weight:600}
.sm-latest{fill:var(--muted);font-size:14px;font-weight:600}
.sm-axis{fill:var(--muted);font-size:14px}
.sm-rule{stroke:var(--sm-rule);stroke-width:1}
.sm-rule-top{stroke:var(--sm-rule-top);stroke-width:1;stroke-dasharray:4 3}
.sm-line{fill:none;stroke:var(--brand);stroke-width:2.5;stroke-linejoin:round;stroke-linecap:round}
.sm-dot{fill:var(--brand)}
.gaps{margin:.5rem 0 0;font-size:.9375rem;line-height:1.5}
.hint{display:none;margin:.5rem 0 0;color:var(--muted);font-size:.875rem;line-height:1.5}
@media (max-width:56rem){.hint{display:block}}
.order{margin:.25rem 0 0;font-size:.875rem;line-height:1.5;color:var(--muted)}
.warn{margin:1rem 0 0;padding:.75rem 1rem;background:var(--bad-soft);border-radius:.5rem;border:1px solid var(--bad);font-size:.9375rem;line-height:1.5}
.warn h2{margin:0 0 .25rem;font-size:1rem;line-height:1.5rem;color:var(--bad-ink)}
.warn p{margin:.25rem 0}"""
DARK_CSS = "  :root:not([data-theme]){--sm-rule:#2a4d5c;--sm-rule-top:#5f9aa8}"
PRINT_CSS = "  .warn{background:#fff}"


def num_text(value: float, lang: str) -> str:
    if float(value).is_integer():
        return i18n.group_int(int(value), lang)
    text = f"{value:.1f}"
    return text.replace(".", ",") if lang == "nb" else text


def first_value(cells: dict[str, float], periods: list[str]) -> float:
    return next((cells[p] for p in periods if p in cells), 0.0)


def last_value(cells: dict[str, float], periods: list[str]) -> float:
    return next((cells[p] for p in reversed(periods) if p in cells), 0.0)


def load(path: pathlib.Path, group_col: str, period_col: str,
         measure_col: str) -> tuple[dict[str, dict[str, float]], int]:
    rows, _ = static_page.load_rows(
        path, ((group_col, "--group"), (period_col, "--period"), (measure_col, "--measure")), coerce=False,
    )
    values: dict[str, dict[str, float]] = {}
    skipped = 0
    for i, row in enumerate(rows, 2):
        group = str(row.get(group_col) or "").strip()
        period = str(row.get(period_col) or "").strip()
        raw = str(row.get(measure_col) or "").strip()
        if not group or not period or not raw:
            skipped += 1
            continue
        value = tun_core.to_number(raw)
        if value is None:
            die(f"row {i} of {path.name} holds {raw!r} in {measure_col!r}, which is not a number.")
        values.setdefault(group, {})[period] = float(value)
    if not values:
        die(f"no row in {path.name} has {group_col!r}, {period_col!r} and a number in {measure_col!r}.")
    return values, skipped


def scale_of(values: dict[str, dict[str, float]], truncate: bool) -> tuple[float, float]:
    every = [v for c in values.values() for v in c.values()]
    low, high = min(every), max(every)
    if truncate:
        pad = (abs(low) * 0.1 or 1.0) if low == high else (high - low) * 0.05
        return low - pad, high + pad
    low = min(0.0, low)
    high = max(0.0, high)
    return (low, low + 1.0) if low == high else (low, high)


def order_panels(values: dict[str, dict[str, float]], periods: list[str], order: str) -> list[str]:
    names = list(values)
    if order == "name":
        return sorted(names)
    if order == "latest":
        return sorted(names, key=lambda g: (-last_value(values[g], periods), g))
    return sorted(names, key=lambda g: (-(last_value(values[g], periods) - first_value(values[g], periods)), g))


def draw(values: dict[str, dict[str, float]], names: list[str], periods: list[str],
         scale: tuple[float, float], lang: str, t: dict) -> str:
    low, high = scale
    span = (high - low) or 1.0
    ncols = 1 if len(names) <= 1 else 2 if len(names) <= 4 else 3 if len(names) <= 9 else 4
    nrows = (len(names) + ncols - 1) // ncols
    width = AXIS_W + ncols * PANEL_W + (ncols - 1) * COL_GAP
    height = nrows * PANEL_H + (nrows - 1) * ROW_GAP + 26
    plot_h, plot_w = PANEL_H - PAD_T - PAD_B, PANEL_W - PAD_L - PAD_R

    def y_of(value: float, top: float) -> float:
        return top + PAD_T + plot_h - (value - low) / span * plot_h

    def x_of(idx: int, left: float) -> float:
        return left + PAD_L + (plot_w / 2 if len(periods) == 1 else idx * plot_w / (len(periods) - 1))

    parts = [
        f'<svg viewBox="0 0 {width} {height}" role="img" aria-labelledby="sm-t sm-d" preserveAspectRatio="xMinYMin meet">',
        f'<title id="sm-t">{html.escape(t["svg_title"])}</title>',
        f'<desc id="sm-d">{html.escape(i18n.fill(t["svg_desc"], panels=len(names), periods=len(periods), low=num_text(low, lang), high=num_text(high, lang)))}</desc>',
    ]
    for index, name in enumerate(names):
        col, row = index % ncols, index // ncols
        left, top = AXIS_W + col * (PANEL_W + COL_GAP), row * (PANEL_H + ROW_GAP)
        cells = values[name]
        latest = last_value(cells, periods)
        parts.append(f'<g class="sm-panel" data-group="{html.escape(name)}">')
        parts.append(f'<rect class="sm-box" x="{left:.1f}" y="{top:.1f}" width="{PANEL_W}" height="{PANEL_H}" rx="6"/>')
        parts.append(f'<text class="sm-name" x="{left + PAD_L:.1f}" y="{top + 20:.1f}">{html.escape(name)}</text>')
        parts.append(f'<text class="sm-latest" x="{left + PANEL_W - PAD_R:.1f}" y="{top + 20:.1f}" text-anchor="end">{html.escape(num_text(latest, lang))}</text>')
        for cls, val in (("sm-rule-top", high), ("sm-rule", low)):
            y = y_of(val, top)
            parts.append(f'<line class="{cls}" x1="{left + PAD_L:.1f}" y1="{y:.1f}" x2="{left + PANEL_W - PAD_R:.1f}" y2="{y:.1f}"/>')
        run: list[str] = []
        for idx_p, period in enumerate(periods):
            if period not in cells:
                if len(run) > 1:
                    parts.append(f'<polyline class="sm-line" points="{" ".join(run)}"/>')
                run = []
                continue
            run.append(f"{x_of(idx_p, left):.1f},{y_of(cells[period], top):.1f}")
        if len(run) > 1:
            parts.append(f'<polyline class="sm-line" points="{" ".join(run)}"/>')
        for idx_p, period in enumerate(periods):
            if period in cells:
                parts.append(
                    f'<circle class="sm-dot" data-p="{html.escape(period)}" data-v="{html.escape(str(cells[period]))}" '
                    f'cx="{x_of(idx_p, left):.1f}" cy="{y_of(cells[period], top):.1f}" r="2.5"/>'
                )
        parts.append("</g>")
        if col == 0:
            for val in (high, low):
                parts.append(f'<text class="sm-axis" x="{AXIS_W - 8:.1f}" y="{y_of(val, top) + 5:.1f}" text-anchor="end">{html.escape(num_text(val, lang))}</text>')
    parts.append(f'<text class="sm-axis" x="0" y="{height - 8}">{html.escape(periods[0])}</text>')
    parts.append(f'<text class="sm-axis" x="{width}" y="{height - 8}" text-anchor="end">{html.escape(periods[-1])}</text>')
    parts.append("</svg>")
    return "\n".join(parts)


def main(argv: list[str] | None = None) -> int:
    ap = static_page.parser(__doc__)
    ap.add_argument("--group", required=True)
    ap.add_argument("--period", required=True)
    ap.add_argument("--measure", required=True)
    ap.add_argument("--periods", default="", metavar="A,B,C")
    ap.add_argument("--order", choices=ORDER_CHOICES, default="name")
    ap.add_argument("--truncate", action="store_true")
    args = ap.parse_args(argv)
    t = i18n.load(STRINGS, args.lang)
    lang = args.lang

    declared = [p.strip() for p in args.periods.split(",") if p.strip()]
    values, skipped = load(args.data, args.group, args.period, args.measure)
    found = sorted({p for per in values.values() for p in per})
    if declared:
        unknown = [p for p in found if p not in declared]
        if unknown:
            die(f"--periods does not name: {', '.join(unknown[:4])}.")
        periods = declared
    else:
        periods = found

    if len(values) > MAX_PANELS:
        die(f"{len(values)} groups is more than the {MAX_PANELS} panels this page draws.")
    if len(periods) < MIN_PERIODS:
        die(f"the axis holds {len(periods)} period(s); needs at least {MIN_PERIODS}.")
    if len(found) != len(periods) and len(found) < MIN_PERIODS:
        die(f"'{args.period}' holds only {len(found)} distinct values.")

    scale = scale_of(values, args.truncate)
    names = order_panels(values, periods, args.order)
    latest_map = {g: last_value(values[g], periods) for g in names}
    highest, lowest = max(names, key=lambda g: latest_map[g]), min(names, key=lambda g: latest_map[g])
    swings = {g: max(values[g].values()) - min(values[g].values()) for g in names}
    widest = max(names, key=lambda g: swings[g])
    summary = (
        i18n.fill(t["summary_flat"], panels=len(names), value=num_text(latest_map[highest], lang))
        if latest_map[highest] == latest_map[lowest]
        else i18n.fill(t["summary_line"], panels=len(names), top=highest, topv=num_text(latest_map[highest], lang),
                       bottom=lowest, bottomv=num_text(latest_map[lowest], lang),
                       mover=widest, swing=num_text(swings[widest], lang))
    )
    missing = sum(1 for g in names for p in periods if p not in values[g])
    gaps = (i18n.fill(t["gaps_line"], n=missing, panels=sum(1 for g in names if any(p not in values[g] for p in periods)))
            if missing else t["gaps_none"])
    trunc_html = (
        f'  <div class="warn"><h2 id="trunc-h">{html.escape(t["truncate_head"])}</h2>'
        f'<p>{html.escape(i18n.fill(t["truncate_line"], low=num_text(scale[0], lang)))}</p></div>'
        if args.truncate else ""
    )
    sign_txt = lambda v: (i18n.fill(t["plus"], value=num_text(v, lang)) if v > 0
                          else i18n.fill(t["minus"], value=num_text(abs(v), lang)) if v < 0 else t["unchanged"])
    trows = [
        f'<tr><th scope="row">{html.escape(g)}</th>'
        f'<td class="num">{num_text(first_value(values[g], periods), lang)}</td>'
        f'<td class="num">{num_text(last_value(values[g], periods), lang)}</td>'
        f'<td class="num">{html.escape(sign_txt(last_value(values[g], periods) - first_value(values[g], periods)))}</td>'
        f'<td class="num">{num_text(min(values[g].values()), lang)}</td>'
        f'<td class="num">{num_text(max(values[g].values()), lang)}</td>'
        f'<td class="num">{len(values[g])}/{len(periods)}</td></tr>'
        for g in names
    ]
    main_parts = [
        static_page.figure_block(draw(values, names, periods, scale, lang, t),
                                 i18n.fill(t["caption"], low=num_text(scale[0], lang), high=num_text(scale[1], lang))),
        f'  <p class="hint">{html.escape(t["scroll_hint"])}</p>',
        f'  <p class="summary">{html.escape(summary)}</p>',
        f'  <p class="gaps">{html.escape(gaps)}</p>',
        f'  <p class="order">{html.escape(i18n.fill(t[ORDER_KEYS[args.order]], panels=len(names)))}</p>',
    ]
    if trunc_html:
        main_parts.append(trunc_html)
    main_parts.append(static_page.table_section(
        t["head_table"],
        [(t["col_group"], False), (t["col_first"], True), (t["col_latest"], True),
         (t["col_delta"], True), (t["col_min"], True), (t["col_max"], True), (t["col_periods"], True)],
        trows, caption=tun_core.fill_template(t["table_caption"], {"COL_PERIODS": str(len(periods))}),
    ))
    total_vals = sum(len(c) for c in values.values())
    source_line = i18n.fill(t["source_line"], name=args.source or args.data.name, rows=total_vals)
    if skipped:
        source_line += " · " + i18n.fill(t["skipped"], n=skipped)
    data = static_page.finish_page(
        args, t,
        subtitle=i18n.fill(t["sub_line"], panels=len(names), periods=len(periods), first=periods[0], last=periods[-1]),
        records_line=f"{total_vals} values, one per group and period drawn",
        source_line=source_line,
        main_html="\n".join(main_parts),
        shape_css=SHAPE_CSS,
        dark_css=DARK_CSS,
        print_css=PRINT_CSS,
        svg_min_width="56rem",
        max_width="86rem",
        template_path=TEMPLATE,
    )
    print(f"wrote {args.out} ({len(data) / 1024:.1f} KB, {len(names)} panels)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
