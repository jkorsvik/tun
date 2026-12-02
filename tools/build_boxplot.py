#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build a standalone box plot: the spread of many groups on one scale."""
from __future__ import annotations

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
from static_page import decimals_of, fmt  # noqa: E402
from tun_core import NOT_STATED, die  # noqa: E402

TEMPLATE = ROOT / "templates" / "static-page.html"
STRINGS = "boxplot"
MIN_PER_GROUP, MAX_GROUPS, FENCE = 3, 24, 1.5
W, GUTTER, PAD_R, PAD_T, ROW_H, BOX_H, DOT_R = 760, 168, 34, 34, 40, 20, 3
PLOT_W = W - GUTTER - PAD_R

SHAPE_CSS = """.bx-grid{stroke:var(--rule);stroke-width:1}
.bx-tick{fill:var(--muted);font-size:14px;font-variant-numeric:tabular-nums}
.bx-axis-title{fill:var(--ink);font-size:14px;font-weight:600}
.bx-name{fill:var(--ink);font-size:14px}
.bx-box{fill:var(--brand-soft);stroke:var(--brand);stroke-width:1.5}
.bx-median{stroke:var(--brand-dark);stroke-width:3}
.bx-whisker,.bx-cap{stroke:var(--brand);stroke-width:1.5}
.bx-outlier{fill:var(--brand);stroke:var(--panel);stroke-width:1}"""
DARK_CSS = "  .bx-median{stroke:var(--ink)}"


def smart(value: float, lang: str) -> str:
    return fmt(value, lang, decimals_of([value]))


def quantile(ordered: list[float], p: float) -> float:
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * p
    low, high = math.floor(position), math.ceil(position)
    if low == high:
        return ordered[low]
    return ordered[low] + (position - low) * (ordered[high] - ordered[low])


def box_of(values: list[float]) -> dict:
    ordered = sorted(values)
    q1, mid, q3 = quantile(ordered, 0.25), quantile(ordered, 0.5), quantile(ordered, 0.75)
    iqr = q3 - q1
    low_fence, high_fence = q1 - FENCE * iqr, q3 + FENCE * iqr
    inside = [v for v in ordered if low_fence <= v <= high_fence]
    outliers = [v for v in ordered if v < low_fence or v > high_fence]
    return {"n": len(ordered), "q1": q1, "median": mid, "q3": q3,
            "low": inside[0] if inside else ordered[0],
            "high": inside[-1] if inside else ordered[-1],
            "outliers": outliers, "iqr": iqr}


def load(path: pathlib.Path, value_col: str, group_col: str) -> tuple[dict[str, list[float]], int]:
    rows, _ = static_page.load_rows(path, ((value_col, "--value"), (group_col, "--group")))
    if not tun_core.is_numeric_column(rows, value_col):
        die(f"--value names {value_col!r}, and that column is not numeric in every row.")
    groups: dict[str, list[float]] = {}
    skipped = 0
    for row in rows:
        value = tun_core.to_number(row.get(value_col))
        name = str(row.get(group_col, "")).strip()
        if value is None or not name:
            skipped += 1
            continue
        groups.setdefault(name, []).append(float(value))
    if not groups:
        die(f"no row in {path.name} has both a group and a number, so there is nothing to draw.")
    return groups, skipped


def main(argv: list[str] | None = None) -> int:
    ap = static_page.parser(__doc__)
    ap.add_argument("--value", required=True)
    ap.add_argument("--group", required=True)
    ap.add_argument("--order", choices=("median", "name"), default="median")
    args = ap.parse_args(argv)
    t = i18n.load(STRINGS, args.lang)
    lang = args.lang

    groups, skipped = load(args.data, args.value, args.group)
    if len(groups) > MAX_GROUPS:
        die(f"{len(groups)} groups is past the {MAX_GROUPS}-row ceiling; use build_distribution.py.")
    thin = sorted((name, len(v)) for name, v in groups.items() if len(v) < MIN_PER_GROUP)
    if thin:
        listed = ", ".join(f"{name} ({n})" for name, n in thin[:4])
        die(f"{len(thin)} group(s) hold fewer than {MIN_PER_GROUP} values: {listed}.")

    boxes = {name: box_of(values) for name, values in groups.items()}
    order = (sorted(boxes, key=lambda name: (boxes[name]["median"], name))
             if args.order == "median" else sorted(boxes))
    every = [v for values in groups.values() for v in values]
    dec = decimals_of([b[k] for b in boxes.values() for k in ("q1", "median", "q3", "low", "high")])
    low, high = min(every), max(every)
    if low == high:
        low, high = low - 1, high + 1
    air = (high - low) * 0.04
    px = lambda val: GUTTER + (val - low + air) / (high - low + 2 * air) * PLOT_W

    height = PAD_T + ROW_H * len(order) + 46
    svg = [f'<svg viewBox="0 0 {W} {height}" role="img" aria-labelledby="bx-t bx-d">',
           f'<title id="bx-t">{html.escape(t["svg_title"])}</title>',
           f'<desc id="bx-d">{html.escape(i18n.fill(t["svg_desc"], n=len(order), value=args.value))}</desc>']
    for i in range(5):
        val = low - air + (high - low + 2 * air) * i / 4
        x = px(val)
        svg.append(f'<line class="bx-grid" x1="{x:.2f}" y1="{PAD_T - 8}" x2="{x:.2f}" y2="{PAD_T + ROW_H * len(order)}"/>')
        svg.append(f'<text class="bx-tick" x="{x:.2f}" y="{PAD_T + ROW_H * len(order) + 20}" text-anchor="middle">{html.escape(fmt(val, lang, dec))}</text>')
    for idx, name in enumerate(order):
        box = boxes[name]
        cy = PAD_T + ROW_H * idx + ROW_H / 2
        top = cy - BOX_H / 2
        svg.append(f'<text class="bx-name" x="{GUTTER - 12}" y="{cy + 5:.2f}" text-anchor="end">{html.escape(name)}</text>')
        svg.append(f'<line class="bx-whisker" x1="{px(box["low"]):.2f}" y1="{cy:.2f}" x2="{px(box["high"]):.2f}" y2="{cy:.2f}"/>')
        for tip in (box["low"], box["high"]):
            svg.append(f'<line class="bx-cap" x1="{px(tip):.2f}" y1="{top + 4:.2f}" x2="{px(tip):.2f}" y2="{top + BOX_H - 4:.2f}"/>')
        svg.append(f'<rect class="bx-box" data-group="{html.escape(name)}" x="{px(box["q1"]):.2f}" y="{top:.2f}" width="{max(1.0, px(box["q3"]) - px(box["q1"])):.2f}" height="{BOX_H}"/>')
        svg.append(f'<line class="bx-median" x1="{px(box["median"]):.2f}" y1="{top:.2f}" x2="{px(box["median"]):.2f}" y2="{top + BOX_H:.2f}"/>')
        for val in box["outliers"]:
            svg.append(f'<circle class="bx-outlier" data-group="{html.escape(name)}" cx="{px(val):.2f}" cy="{cy:.2f}" r="{DOT_R}"/>')
    svg.append(f'<text class="bx-axis-title" x="{GUTTER + PLOT_W / 2:.2f}" y="{height - 8}" text-anchor="middle">{html.escape(args.value)}</text>')
    svg.append("</svg>")

    widest = max(boxes, key=lambda n: boxes[n]["iqr"])
    latest = max(boxes, key=lambda n: boxes[n]["median"])
    earliest = min(boxes, key=lambda n: boxes[n]["median"])
    tails = sum(len(b["outliers"]) for b in boxes.values())
    summary = i18n.fill(t["summary_line"], groups=len(order), value=args.value,
                        late=latest, latev=smart(boxes[latest]["median"], lang),
                        early=earliest, earlyv=smart(boxes[earliest]["median"], lang),
                        wide=widest, widev=smart(boxes[widest]["iqr"], lang))
    summary += " " + (i18n.fill(t["summary_tails"], n=tails, groups=len(order)) if tails else t["summary_no_tails"])

    notes = [t["note_box"], t["note_quantiles"], t["note_fence"],
             i18n.fill(t["note_order"], rule=t["order_median"] if args.order == "median" else t["order_name"]),
             t["note_n"]]
    if skipped:
        notes.append(i18n.fill(t["skipped"], n=skipped))
    notes_html = "".join(f"<li>{html.escape(n)}</li>" for n in notes)

    trows = [
        f"<tr><td>{html.escape(n)}</td>"
        f'<td class="num">{boxes[n]["n"]}</td>'
        f'<td class="num">{html.escape(smart(boxes[n]["low"], lang))}</td>'
        f'<td class="num">{html.escape(smart(boxes[n]["q1"], lang))}</td>'
        f'<td class="num">{html.escape(smart(boxes[n]["median"], lang))}</td>'
        f'<td class="num">{html.escape(smart(boxes[n]["q3"], lang))}</td>'
        f'<td class="num">{html.escape(smart(boxes[n]["high"], lang))}</td>'
        f'<td class="num">{len(boxes[n]["outliers"])}</td></tr>'
        for n in order
    ]
    main_html = "\n".join([
        static_page.figure_block("\n".join(svg), i18n.fill(t["caption"], groups=len(order))),
        f'  <p class="summary">{html.escape(summary)}</p>',
        f'  <ul class="notes">{notes_html}</ul>',
        static_page.table_section(
            t["head_table"],
            [(t["col_group"], False), (t["col_n"], True), (t["col_low"], True), (t["col_q1"], True),
             (t["col_median"], True), (t["col_q3"], True), (t["col_high"], True), (t["col_outliers"], True)],
            trows,
            caption=t["table_caption"],
        ),
    ])
    source = args.source or NOT_STATED
    data = static_page.finish_page(
        args, t,
        subtitle=i18n.fill(t["sub_line"], groups=len(order), rows=len(every), value=args.value),
        records_line=f"{len(every)} observations, drawn as one box per group",
        source_line=i18n.fill(t["source_line"], name=source, rows=len(every) + skipped),
        main_html=main_html,
        shape_css=SHAPE_CSS,
        dark_css=DARK_CSS,
        template_path=TEMPLATE,
    )
    print(f"wrote {args.out} ({len(data) / 1024:.1f} KB, {len(order)} groups, {tails} outliers)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
