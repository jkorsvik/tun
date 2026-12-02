#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build a standalone Pareto: the few categories that make up most of the total."""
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
from static_page import decimals_of, fmt, largest_remainder  # noqa: E402
from tun_core import NOT_STATED, die  # noqa: E402

TEMPLATE = ROOT / "templates" / "static-page.html"
STRINGS = "pareto"
MAX_BARS = 16
SHARE_DP = 1
W, RIGHT, LABEL_W, PAD_T, ROW_H, BAR_H = 820, 66, 148, 40, 34, 22
SHAPE_CSS = """.pa-grid{stroke:var(--rule);stroke-width:1}
.pa-tick,.pa-pct{fill:var(--muted);font-size:14px;font-variant-numeric:tabular-nums}
.pa-axis-title{fill:var(--muted);font-size:14px}
.pa-name{fill:var(--ink);font-size:14px}
.pa-val{fill:var(--ink);font-size:14px;font-variant-numeric:tabular-nums}
.pa-bar{fill:var(--brand)}
.pa-folded{fill:var(--brand-soft);stroke:var(--brand);stroke-width:1}
.pa-cum{fill:none;stroke:var(--ink);stroke-width:2}
.pa-dot{fill:var(--ink)}"""


def load(path: pathlib.Path, label_col: str, value_col: str) -> tuple[list[dict], int]:
    rows, _ = static_page.load_rows(path, ((label_col, "--label"), (value_col, "--value")))
    if not tun_core.is_numeric_column(rows, value_col):
        die(f"--value names {value_col!r}, and that column is not numeric in every row.")
    summed: dict[str, float] = {}
    merged = 0
    for i, row in enumerate(rows, 2):
        label = str(row.get(label_col) or "").strip()
        if not label:
            continue
        value = tun_core.to_number(row.get(value_col))
        if value is None:
            die(f"{path.name}:{i}: {label!r} has no number in {value_col}.")
        if float(value) < 0:
            die(f"{path.name}:{i}: {label!r} is {value}, and a Pareto cannot hold a negative contribution.")
        if label in summed:
            merged += 1
        summed[label] = summed.get(label, 0.0) + float(value)
    if not summed:
        die(f"no row in {path.name} has a label and a number.")
    if sum(summed.values()) <= 0:
        die(f"every value in {path.name} is zero, so there is no total to split.")
    out = [{"label": k, "value": v} for k, v in summed.items()]
    out.sort(key=lambda r: (-r["value"], r["label"]))
    return out, merged


def main(argv: list[str] | None = None) -> int:
    ap = static_page.parser(__doc__)
    ap.add_argument("--label", required=True)
    ap.add_argument("--value", required=True)
    ap.add_argument("--top", type=int, default=12, metavar="N")
    ap.add_argument("--threshold", type=float, default=80.0, metavar="PCT")
    args = ap.parse_args(argv)
    t = i18n.load(STRINGS, args.lang)
    lang = args.lang

    if args.top < 2:
        die("--top needs at least 2 categories: with one bar there is no shape to read.")
    if args.top > MAX_BARS:
        die(f"--top {args.top} is past the {MAX_BARS}-bar ceiling; the axis labels stop fitting.")
    if not 0 < args.threshold < 100:
        die(f"--threshold {args.threshold} is not a share between 0 and 100.")

    rows, merged = load(args.data, args.label, args.value)
    total = sum(r["value"] for r in rows)
    drawn, tail = rows[:args.top], rows[args.top:]
    if tail:
        drawn = drawn + [{"label": i18n.fill(t["folded_label"], n=len(tail)),
                          "value": sum(r["value"] for r in tail), "folded": True}]
    shares = largest_remainder([r["value"] for r in drawn], total)
    running, cumulative = 0.0, []
    for row in drawn:
        running += row["value"]
        cumulative.append(running / total * 100)

    running_all, vital = 0.0, len(rows)
    for idx, row in enumerate(rows, 1):
        running_all += row["value"]
        if running_all / total * 100 >= args.threshold:
            vital = idx
            break
    dec = decimals_of([r["value"] for r in rows])

    height, plot_h = PAD_T + ROW_H * len(drawn) + 46, ROW_H * len(drawn)
    max_val = max(r["value"] for r in drawn)
    gutter = min(260, max(96, int(max(len(r["label"]) for r in drawn) * 7.6) + 22))
    bar_max = max(1.0, max(120, W - gutter - LABEL_W - RIGHT) - 4)
    bar_w = lambda v: max(1.0, v / max_val * bar_max)
    cum_y = lambda p: PAD_T + plot_h - p / 100 * (plot_h - 8)

    svg = [
        f'<svg viewBox="0 0 {W} {height}" role="img" aria-labelledby="pa-t pa-d">',
        f'<title id="pa-t">{html.escape(t["svg_title"])}</title>',
        f'<desc id="pa-d">{html.escape(i18n.fill(t["svg_desc"], n=len(rows), value=args.value, threshold=f"{args.threshold:g}"))}</desc>',
    ]
    for i in range(5):
        val = max_val * i / 4
        x = gutter + bar_w(val)
        svg.append(f'<line class="pa-grid" x1="{x:.2f}" y1="{PAD_T - 8}" x2="{x:.2f}" y2="{PAD_T + plot_h}"/>')
        svg.append(f'<text class="pa-tick" x="{x:.2f}" y="{PAD_T + plot_h + 18}" text-anchor="middle">{html.escape(fmt(val, lang, dec))}</text>')
    for pct in (0, 25, 50, 75, 100):
        svg.append(f'<text class="pa-pct" x="{W - RIGHT + 12}" y="{cum_y(pct) + 4:.2f}">{pct} %</text>')
    svg.append(f'<text class="pa-axis-title" x="{W - 14}" y="{PAD_T - 14}" text-anchor="end">{html.escape(t["cumulative_axis"])}</text>')
    for idx, row in enumerate(drawn):
        cy = PAD_T + idx * ROW_H + ROW_H / 2
        cls = "pa-bar pa-folded" if row.get("folded") else "pa-bar"
        svg.append(f'<text class="pa-name" x="{gutter - 10}" y="{cy + 5:.2f}" text-anchor="end">{html.escape(row["label"])}</text>')
        svg.append(f'<rect class="{cls}" data-label="{html.escape(row["label"])}" x="{gutter}" y="{cy - BAR_H / 2:.2f}" width="{bar_w(row["value"]):.2f}" height="{BAR_H}" rx="2"/>')
        svg.append(f'<text class="pa-val" x="{W - RIGHT - 12}" y="{cy + 5:.2f}" text-anchor="end">{html.escape(fmt(row["value"], lang, dec))} ({html.escape(fmt(shares[idx] / 10 ** SHARE_DP, lang, SHARE_DP))} %)</text>')
    pts = " ".join(f"{gutter + bar_w(r['value']):.2f},{cum_y(c):.2f}" for r, c in zip(drawn, cumulative))
    svg.append(f'<polyline class="pa-cum" points="{pts}"/>')
    for row, pct in zip(drawn, cumulative):
        svg.append(f'<circle class="pa-dot" data-label="{html.escape(row["label"])}" cx="{gutter + bar_w(row["value"]):.2f}" cy="{cum_y(pct):.2f}" r="3.5"/>')
    svg.append("</svg>")

    summary = i18n.fill(t["summary_line"], n=len(rows), total=fmt(total, lang, dec), threshold=f"{args.threshold:g}", vital=vital)
    summary += " " + i18n.fill(t["summary_biggest"], label=rows[0]["label"], value=fmt(rows[0]["value"], lang, dec), share=fmt(shares[0] / 10 ** SHARE_DP, lang, SHARE_DP))
    if tail:
        summary += " " + i18n.fill(t["summary_folded"], n=len(tail), drawn=args.top)
    if merged:
        summary += " " + i18n.fill(t["summary_merged"], n=merged)

    notes = "".join(f"<li>{html.escape(t[k])}</li>" for k in ("note_sort", "note_cumulative", "note_axes", "note_fold", "note_shares"))
    share_sum = sum(shares) / 10 ** SHARE_DP
    trows = [
        f"<tr><td>{html.escape(r['label'])}</td>"
        f'<td class="num">{html.escape(fmt(r["value"], lang, dec))}</td>'
        f'<td class="num">{html.escape(fmt(sh / 10 ** SHARE_DP, lang, SHARE_DP))}</td>'
        f'<td class="num">{html.escape(fmt(cumulative[i], lang, SHARE_DP))}</td></tr>'
        for i, (r, sh) in enumerate(zip(drawn, shares))
    ]
    main_html = "\n".join([
        static_page.figure_block("\n".join(svg), i18n.fill(t["caption"], threshold=f"{args.threshold:g}")),
        f'  <p class="summary">{html.escape(summary)}</p>',
        f'  <ul class="notes">{notes}</ul>',
        static_page.table_section(
            t["head_table"],
            [(t["col_label"], False), (t["col_value"], True), (t["col_share"], True), (t["col_cumulative"], True)],
            trows,
            caption=i18n.fill(t["table_caption"], sum=fmt(share_sum, lang, SHARE_DP)),
        ),
    ])
    data = static_page.finish_page(
        args, t,
        subtitle=i18n.fill(t["sub_line"], n=len(rows), total=fmt(total, lang, dec)),
        records_line=f"{len(rows)} categories",
        source_line=i18n.fill(t["source_line"], name=args.source or NOT_STATED, rows=len(rows)),
        main_html=main_html,
        shape_css=SHAPE_CSS,
        svg_min_width="51.25rem",
        template_path=TEMPLATE,
    )
    print(f"wrote {args.out} ({len(data) / 1024:.1f} KB, {len(rows)} categories, vital={vital})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
