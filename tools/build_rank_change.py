#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build a standalone rank-change page: who moved up, who moved down, and how far."""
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
STRINGS = "rank-change"
MAX_ROWS = 18
W, LEFT_RANK_X, LEFT_NAME_X, LEFT_VALUE_X, LINE_X = 980, 8, 40, 300, 310
RIGHT_NAME_X, RIGHT_VALUE_X, RIGHT_RANK_X, ROW_H, HEAD_H = 660, 880, 972, 30, 34

SHAPE_CSS = """:root{--rc-flat-line:#c9d6d5}
.rc-head{fill:var(--ink);font-size:14px;font-weight:600}
.rc-rank{fill:var(--muted);font-size:14px}
.rc-name{fill:var(--ink);font-size:14px}
.rc-value{fill:var(--muted);font-size:14px;font-variant-numeric:tabular-nums}
.rc-mark{fill:var(--muted);font-size:14px;font-style:italic}
.rc-up{fill:none;stroke:var(--brand);stroke-width:2;stroke-linecap:round}
.rc-down{fill:none;stroke:var(--muted);stroke-width:2;stroke-linecap:round;stroke-dasharray:5 3}
.rc-flat{fill:none;stroke:var(--rc-flat-line);stroke-width:1.5}
.gaps{margin:.5rem 0 0;font-size:.9375rem;line-height:1.5}
.hint{display:none;margin:.5rem 0 0;color:var(--muted);font-size:.875rem;line-height:1.5}
@media (max-width:56rem){.hint{display:block}}"""
DARK_CSS = "  :root:not([data-theme]){--rc-flat-line:#5f7a86}"


def num_text(value: float, lang: str) -> str:
    if float(value).is_integer():
        return i18n.group_int(int(value), lang)
    text = f"{value:.1f}"
    return text.replace(".", ",") if lang == "nb" else text


def delta_text(value: float, lang: str, t: dict) -> str:
    if value > 0:
        return i18n.fill(t["plus"], value=num_text(value, lang))
    if value < 0:
        return i18n.fill(t["minus"], value=num_text(abs(value), lang))
    return t["unchanged"]


def load(path: pathlib.Path, entity_col: str, period_col: str, measure_col: str,
         period_from: str, period_to: str) -> dict[str, dict[str, float]]:
    rows, _ = static_page.load_rows(
        path, ((entity_col, "--entity"), (period_col, "--period"), (measure_col, "--measure")), coerce=False,
    )
    values: dict[str, dict[str, float]] = {}
    seen_periods: set[str] = set()
    for i, row in enumerate(rows, 2):
        entity = str(row.get(entity_col) or "").strip()
        period = str(row.get(period_col) or "").strip()
        if not entity or not period:
            continue
        seen_periods.add(period)
        if period not in (period_from, period_to):
            continue
        raw = str(row.get(measure_col) or "").strip()
        if not raw:
            die(f"row {i} of {path.name} has {entity_col!r} and {period_col!r} but no {measure_col!r}.")
        value = tun_core.to_number(raw)
        if value is None:
            die(f"row {i} of {path.name} holds {raw!r} in {measure_col!r}, which is not a number.")
        cells = values.setdefault(entity, {})
        if period in cells:
            die(f"{entity!r} appears twice in {period!r}.")
        cells[period] = float(value)
    for period in (period_from, period_to):
        if period not in seen_periods:
            die(f"--from/--to names {period!r} and the data holds no such period in {period_col!r}.")
    if period_from == period_to:
        die("--from and --to are the same period, so nothing can move.")
    return values


def ranked(values: dict[str, dict[str, float]], period: str) -> list[dict]:
    present = sorted(((e, c[period]) for e, c in values.items() if period in c), key=lambda p: (-p[1], p[0]))
    out: list[dict] = []
    for index, (entity, value) in enumerate(present):
        rank = index + 1
        if index and value == present[index - 1][1]:
            rank = out[-1]["rank"]
        out.append({"entity": entity, "value": value, "rank": rank})
    return out


def draw(values: dict[str, dict[str, float]], before: list[dict], after: list[dict],
         period_from: str, period_to: str, lang: str, t: dict) -> str:
    height = HEAD_H + max(len(before), len(after)) * ROW_H + 18
    left_of = {r["entity"]: i for i, r in enumerate(before)}
    right_of = {r["entity"]: i for i, r in enumerate(after)}
    before_of = {r["entity"]: r for r in before}
    after_of = {r["entity"]: r for r in after}
    y_of = lambda idx: HEAD_H + idx * ROW_H + ROW_H / 2

    parts = [
        f'<svg viewBox="0 0 {W} {height}" role="img" aria-labelledby="rc-t rc-d" preserveAspectRatio="xMinYMin meet">',
        f'<title id="rc-t">{html.escape(t["svg_title"])}</title>',
        f'<desc id="rc-d">{html.escape(i18n.fill(t["svg_desc"], n=len(before) + len(after), before=len(before), after=len(after), first=period_from, last=period_to))}</desc>',
        f'<text class="rc-head" x="{LEFT_RANK_X}" y="20">{html.escape(period_from)}</text>',
        f'<text class="rc-head" x="{RIGHT_VALUE_X}" y="20" text-anchor="end">{html.escape(period_to)}</text>',
    ]
    for entity, cells in values.items():
        if len(cells) < 2:
            continue
        y1, y2 = y_of(left_of[entity]), y_of(right_of[entity])
        moved = before_of[entity]["rank"] - after_of[entity]["rank"]
        cls = "rc-up" if moved > 0 else "rc-down" if moved < 0 else "rc-flat"
        parts.append(
            f'<path class="{cls}" data-entity="{html.escape(entity)}" data-move="{moved}" '
            f'd="M{LINE_X} {y1:.1f} C{LINE_X + 120} {y1:.1f} {RIGHT_NAME_X - 120} {y2:.1f} {RIGHT_NAME_X - 10} {y2:.1f}"/>'
        )
    for side, rows, period, rank_x, rank_anchor, name_x, value_x in (
        ("left", before, period_from, LEFT_RANK_X, "start", LEFT_NAME_X, LEFT_VALUE_X),
        ("right", after, period_to, RIGHT_RANK_X, "end", RIGHT_NAME_X, RIGHT_VALUE_X),
    ):
        for index, row in enumerate(rows):
            y, entity = y_of(index) + 5, row["entity"]
            parts.append(f'<text class="rc-rank" x="{rank_x}" y="{y:.1f}" text-anchor="{rank_anchor}">{row["rank"]}</text>')
            parts.append(f'<text class="rc-name" x="{name_x}" y="{y:.1f}">{html.escape(entity)}</text>')
            parts.append(
                f'<text class="rc-value" x="{value_x}" y="{y:.1f}" text-anchor="end" '
                f'data-side="{side}" data-rank="{row["rank"]}" data-value="{html.escape(str(row["value"]))}">'
                f'{html.escape(num_text(row["value"], lang))}</text>'
            )
            if len(values[entity]) < 2:
                word = t["left"] if period == period_from else t["entered"]
                parts.append(f'<text class="rc-mark" x="{name_x}" y="{y + 13:.1f}">{html.escape(word)}</text>')
    parts.append("</svg>")
    return "\n".join(parts)


def movement(values: dict[str, dict[str, float]], before: list[dict], after: list[dict],
             period_from: str, period_to: str, t: dict) -> str:
    was = {r["entity"]: r["rank"] for r in before}
    now = {r["entity"]: r["rank"] for r in after}
    shared = [e for e in was if e in now]
    entered = [r["entity"] for r in before if len(values[r["entity"]]) < 2]
    left = [r["entity"] for r in after if len(values[r["entity"]]) < 2]
    if not shared:
        return i18n.fill(t["summary_none"], first=period_from, last=period_to)
    moves = {e: was[e] - now[e] for e in shared}
    climbs = [e for e in shared if moves[e] > 0]
    falls = [e for e in shared if moves[e] < 0]
    flat = [e for e in shared if moves[e] == 0]
    if not climbs and not falls:
        return i18n.fill(t["summary_still"], shared=len(shared), first=period_from, last=period_to)
    top_climb = max(shared, key=lambda e: (moves[e], e))
    top_fall = min(shared, key=lambda e: (moves[e], e))
    parts = [i18n.fill(t["summary_head"], shared=len(shared), climbs=len(climbs), falls=len(falls),
                       flat=len(flat), first=period_from, last=period_to)]
    if moves[top_climb] > 0:
        parts.append(i18n.fill(t["summary_climb"], entity=top_climb, places=moves[top_climb], rank=now[top_climb]))
    if moves[top_fall] < 0:
        parts.append(i18n.fill(t["summary_fall"], entity=top_fall, places=abs(moves[top_fall]), rank=now[top_fall]))
    if entered or left:
        parts.append(i18n.fill(t["summary_edges"], entered=len(entered), left=len(left)))
    return " ".join(parts)


def main(argv: list[str] | None = None) -> int:
    ap = static_page.parser(__doc__)
    ap.add_argument("--entity", required=True)
    ap.add_argument("--period", required=True)
    ap.add_argument("--measure", required=True)
    ap.add_argument("--from", dest="period_from", required=True)
    ap.add_argument("--to", dest="period_to", required=True)
    args = ap.parse_args(argv)
    t = i18n.load(STRINGS, args.lang)
    lang = args.lang

    values = load(args.data, args.entity, args.period, args.measure, args.period_from, args.period_to)
    before, after = ranked(values, args.period_from), ranked(values, args.period_to)
    for label, rows in (("--from", before), ("--to", after)):
        if not rows:
            die(f"no entity has a value in {label}.")
    if len(before) > MAX_ROWS or len(after) > MAX_ROWS:
        die(f"{max(len(before), len(after))} entities is more than the {MAX_ROWS} rows this page draws.")
    shared = [e for e in values if len(values[e]) > 1]
    if not shared:
        die(f"no entity appears in both {args.period_from!r} and {args.period_to!r}.")

    ties_n = sum(
        1 for rows in (before, after) for i, r in enumerate(rows)
        if (i and r["rank"] == rows[i - 1]["rank"]) or (i + 1 < len(rows) and r["rank"] == rows[i + 1]["rank"])
    )
    ties_text = i18n.fill(t["ties_line"], n=ties_n, first=args.period_from, last=args.period_to) if ties_n else t["ties_none"]

    was = {r["entity"]: r for r in before}
    now = {r["entity"]: r for r in after}
    order = [r["entity"] for r in after] + [r["entity"] for r in before if r["entity"] not in now]
    dash = html.escape(t["dash"])
    trows = [
        f'<tr><th scope="row">{html.escape(e)}</th>'
        f'<td class="num">{num_text(was[e]["value"], lang) if e in was else dash}</td>'
        f'<td class="num">{was[e]["rank"] if e in was else dash}</td>'
        f'<td class="num">{num_text(now[e]["value"], lang) if e in now else dash}</td>'
        f'<td class="num">{now[e]["rank"] if e in now else dash}</td>'
        f'<td class="num">{delta_text(now[e]["value"] - was[e]["value"], lang, t) if e in was and e in now else dash}</td>'
        f'<td class="num">{str(now[e]["rank"] - was[e]["rank"]) if e in was and e in now else dash}</td></tr>'
        for e in order
    ]
    p_toks = {"PERIOD_FROM": args.period_from, "PERIOD_TO": args.period_to}
    col = lambda k: tun_core.fill_template(t[k], p_toks)
    main_html = "\n".join([
        static_page.figure_block(draw(values, before, after, args.period_from, args.period_to, lang, t), t["caption"]),
        f'  <p class="hint">{html.escape(t["scroll_hint"])}</p>',
        f'  <p class="summary">{html.escape(movement(values, before, after, args.period_from, args.period_to, t))}</p>',
        f'  <p class="gaps">{html.escape(ties_text)}</p>',
        static_page.table_section(
            t["head_table"],
            [(t["col_entity"], False), (col("col_before_value"), True), (col("col_before_rank"), True),
             (col("col_after_value"), True), (col("col_after_rank"), True),
             (t["col_value_delta"], True), (t["col_rank_delta"], True)],
            trows, caption=t["table_caption"],
        ),
    ])
    source_line = i18n.fill(t["source_line"], name=args.source or args.data.name, entities=len(values))
    data = static_page.finish_page(
        args, t,
        subtitle=i18n.fill(t["sub_line"], before=len(before), after=len(after), first=args.period_from, last=args.period_to),
        records_line=f"{sum(len(c) for c in values.values())} values, {len(shared)} shared",
        source_line=source_line,
        main_html=main_html,
        shape_css=SHAPE_CSS,
        dark_css=DARK_CSS,
        svg_min_width="61.25rem",
        max_width="86rem",
        template_path=TEMPLATE,
    )
    print(f"wrote {args.out} ({len(data) / 1024:.1f} KB, {len(values)} entities)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
