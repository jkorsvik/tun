#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build a standalone bullet chart: one row per unit, its value, its target, and the gap."""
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
from static_page import decimals_of, fmt  # noqa: E402
from tun_core import NOT_STATED, die  # noqa: E402

TEMPLATE = ROOT / "templates" / "static-page.html"
STRINGS = "bullet"
MAX_ROWS, MAX_LABEL = 30, 34
W, GUTTER, NUMW, PAD_R, PAD_T, ROW_H, BAR_H = 780, 168, 150, 14, 40, 38, 14
PLOT_W = W - GUTTER - NUMW - PAD_R

SHAPE_CSS = """.bl-grid{stroke:var(--rule);stroke-width:1}
.bl-tick{fill:var(--muted);font-size:14px;font-variant-numeric:tabular-nums}
.bl-head{fill:var(--muted);font-size:14px}
.bl-name{fill:var(--ink);font-size:14px}
.bl-num{fill:var(--ink);font-size:14px;font-variant-numeric:tabular-nums}
.bl-track{fill:var(--brand-soft)}
.bl-bar{fill:var(--brand)}
.bl-behind{fill:var(--bad)}
.bl-target{stroke:var(--ink);stroke-width:2.5}"""


def gap_text(value: float, lang: str, dec: int) -> str:
    if abs(value) < 10 ** (-dec - 1):
        return fmt(0.0, lang, dec)
    sign = "\u2212" if value < 0 else "+"
    return sign + fmt(abs(value), lang, dec)


def load(path: pathlib.Path, label_col: str, value_col: str, target_col: str) -> list[dict]:
    rows, _ = static_page.load_rows(
        path, ((label_col, "--label"), (value_col, "--value"), (target_col, "--target"))
    )
    for col, flag in ((value_col, "--value"), (target_col, "--target")):
        if not tun_core.is_numeric_column(rows, col):
            die(f"{flag} names {col!r}, and that column is not numeric in every row.")
    out = []
    for i, row in enumerate(rows, 2):
        label = str(row.get(label_col) or "").strip()
        if not label:
            continue
        if len(label) > MAX_LABEL:
            die(f"{path.name}:{i}: the label is {len(label)} characters, past the {MAX_LABEL} ceiling.")
        value = tun_core.to_number(row.get(value_col))
        target = tun_core.to_number(row.get(target_col))
        if value is None or target is None:
            die(f"{path.name}:{i}: {label} has no value or no target.")
        out.append({"label": label, "value": float(value), "target": float(target)})
    if not out:
        die(f"no row in {path.name} has a label, a value and a target.")
    if len(out) > MAX_ROWS:
        die(f"{len(out)} rows is past the {MAX_ROWS}-row ceiling.")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = static_page.parser(__doc__)
    ap.add_argument("--label", required=True)
    ap.add_argument("--value", required=True)
    ap.add_argument("--target", required=True)
    ap.add_argument("--direction", choices=("up", "down"), required=True)
    ap.add_argument("--order", choices=("gap", "name"), default="gap")
    ap.add_argument("--target-note", default="")
    args = ap.parse_args(argv)
    t = i18n.load(STRINGS, args.lang)
    lang = args.lang
    sign = 1.0 if args.direction == "up" else -1.0

    rows = load(args.data, args.label, args.value, args.target)
    every = [r["value"] for r in rows] + [r["target"] for r in rows]
    dec = decimals_of(every)
    past = lambda row: (row["value"] - row["target"]) * sign
    behind = [r for r in rows if past(r) < 0]
    rows.sort(key=(lambda r: (past(r), r["label"])) if args.order == "gap" else (lambda r: r["label"]))

    low, high = min(0.0, min(every)), max(every)
    if high == low:
        high = low + 1
    span = high - low
    low_pad = 0.0 if min(every) >= 0 else span * 0.03
    axis_low, axis_high = low - low_pad, high + span * 0.06
    px = lambda val: GUTTER + (val - axis_low) / (axis_high - axis_low) * PLOT_W

    height = PAD_T + ROW_H * len(rows) + 40
    svg = [f'<svg viewBox="0 0 {W} {height}" role="img" aria-labelledby="bl-t bl-d">',
           f'<title id="bl-t">{html.escape(t["svg_title"])}</title>',
           f'<desc id="bl-d">{html.escape(i18n.fill(t["svg_desc"], n=len(rows), value=args.value, target=args.target))}</desc>']
    for i in range(5):
        val = axis_low + (axis_high - axis_low) * i / 4
        x = px(val)
        svg.append(f'<line class="bl-grid" x1="{x:.2f}" y1="{PAD_T - 8}" x2="{x:.2f}" y2="{PAD_T + ROW_H * len(rows)}"/>')
        svg.append(f'<text class="bl-tick" x="{x:.2f}" y="{PAD_T + ROW_H * len(rows) + 18}" text-anchor="middle">{html.escape(fmt(val, lang, dec))}</text>')
    svg.append(f'<text class="bl-head" x="{W - PAD_R}" y="{PAD_T - 18}" text-anchor="end">{html.escape(t["col_value"])}  ·  {html.escape(t["col_target"])}  ·  {html.escape(t["col_gap"])}</text>')

    for idx, row in enumerate(rows):
        cy = PAD_T + ROW_H * idx + ROW_H / 2
        top = cy - BAR_H / 2
        cls = "bl-bar bl-good" if past(row) >= 0 else "bl-bar bl-behind"
        svg.append(f'<text class="bl-name" x="{GUTTER - 10}" y="{cy + 5:.2f}" text-anchor="end">{html.escape(row["label"])}</text>')
        svg.append(f'<rect class="bl-track" x="{px(low):.2f}" y="{top:.2f}" width="{max(1.0, px(high) - px(low)):.2f}" height="{BAR_H}" rx="2"/>')
        svg.append(f'<rect class="{cls}" data-label="{html.escape(row["label"])}" x="{px(min(row["value"], 0.0)):.2f}" y="{top:.2f}" width="{max(1.5, abs(px(row["value"]) - px(min(row["value"], 0.0)))):.2f}" height="{BAR_H}" rx="2"/>')
        svg.append(f'<line class="bl-target" data-label="{html.escape(row["label"])}" x1="{px(row["target"]):.2f}" y1="{top - 4:.2f}" x2="{px(row["target"]):.2f}" y2="{top + BAR_H + 4:.2f}"/>')
        figs = f'{fmt(row["value"], lang, dec)}  ·  {fmt(row["target"], lang, dec)}  ·  {gap_text(past(row), lang, dec)}'
        svg.append(f'<text class="bl-num" x="{W - PAD_R}" y="{cy + 5:.2f}" text-anchor="end">{html.escape(figs)}</text>')
    svg.append("</svg>")

    worst = min(rows, key=past)
    beat = [r for r in rows if past(r) > 0]
    summary = i18n.fill(t["summary_line"], n=len(rows), behind=len(behind),
                        at=len(rows) - len(behind) - len(beat), ahead=len(beat))
    summary += " " + (i18n.fill(t["summary_worst"], label=worst["label"], gap=fmt(abs(past(worst)), lang, dec))
                      if behind else t["summary_none"])
    summary += " " + (i18n.fill(t["summary_target_note"], note=args.target_note)
                      if args.target_note else t["summary_no_target_note"])

    notes = [t["note_direction"], t["note_target"], t["note_gap"], t["note_zero"],
             i18n.fill(t["note_order"], rule=t["order_gap"] if args.order == "gap" else t["order_name"])]
    notes_html = "".join(f"<li>{html.escape(n)}</li>" for n in notes)
    trows = [
        f"<tr><td>{html.escape(r['label'])}</td>"
        f'<td class="num">{html.escape(fmt(r["value"], lang, dec))}</td>'
        f'<td class="num">{html.escape(fmt(r["target"], lang, dec))}</td>'
        f'<td class="num">{html.escape(gap_text(past(r), lang, dec))}</td>'
        f'<td>{html.escape(t["state_ahead"] if past(r) > 0 else (t["state_behind"] if past(r) < 0 else t["state_at"]))}</td></tr>'
        for r in rows
    ]
    main_html = "\n".join([
        static_page.figure_block("\n".join(svg), t["caption"]),
        f'  <p class="summary">{html.escape(summary)}</p>',
        f'  <ul class="notes">{notes_html}</ul>',
        static_page.table_section(
            t["head_table"],
            [(t["col_label"], False), (t["col_value"], True), (t["col_target"], True),
             (t["col_gap"], True), (t["col_state"], False)],
            trows,
            caption=t["table_caption"],
        ),
    ])
    source = args.source or NOT_STATED
    data = static_page.finish_page(
        args, t,
        subtitle=i18n.fill(t["sub_line"], n=len(rows), direction=t["dir_up"] if args.direction == "up" else t["dir_down"]),
        records_line=f"{len(rows)} units, each with a value and a target",
        source_line=i18n.fill(t["source_line"], name=source, rows=len(rows)),
        main_html=main_html,
        shape_css=SHAPE_CSS,
        svg_min_width="48.75rem",
        template_path=TEMPLATE,
    )
    print(f"wrote {args.out} ({len(data) / 1024:.1f} KB, {len(rows)} rows, {len(behind)} behind)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
