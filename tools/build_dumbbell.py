#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build a standalone dumbbell chart: before and after per unit on one axis, with the gap."""
from __future__ import annotations

import csv, html, json, math, pathlib, sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import i18n, static_page, tun_svg  # noqa: E402
from static_page import decimals_of, fmt  # noqa: E402
from tun_core import NOT_STATED, die  # noqa: E402

TEMPLATE = ROOT / "templates" / "static-page.html"
STRINGS, MAX_ROWS, MAX_LABEL = "dumbbell", 30, 34
MIN_W, PAD_R, PAD_T, PAD_B, ROW_H = 840, 14, 42, 38, 38
ORDER_KEYS = {
    "change": "order_change", "abs-change": "order_abs_change",
    "after": "order_after", "before": "order_before", "name": "order_name",
}

_DARK_VARS = "--db-down:#E6B84C"
SHAPE_CSS = f""":root{{--db-down:#C47B10}}
.db-legend{{display:flex;flex-wrap:wrap;gap:.5rem 1.25rem;margin:0 0 .75rem;font-size:.875rem;color:var(--muted)}}
.db-legend span{{display:inline-flex;align-items:center;gap:.4rem}}
.db-key{{display:inline-block;width:.75rem;height:.75rem;border-radius:50%;flex:none}}
.db-key-before{{background:var(--panel);border:2.5px solid var(--muted)}}
.db-key-up,.db-after.db-up,.db-after.db-flat{{background:var(--brand);fill:var(--brand)}}
.db-key-down,.db-after.db-down{{background:var(--db-down);fill:var(--db-down)}}
.db-grid,.db-track{{stroke:var(--rule);stroke-width:1}}
.db-axis{{stroke:var(--line);stroke-width:1.5}}
.db-tick,.db-head{{fill:var(--muted);font-size:14px;font-variant-numeric:tabular-nums}}
.db-name,.db-num{{fill:var(--ink);font-size:14px;font-variant-numeric:tabular-nums}}
.db-stem{{stroke-width:3;stroke-linecap:round}}
.db-stem.db-up,.db-stem.db-flat{{stroke:var(--brand)}}
.db-stem.db-down{{stroke:var(--db-down)}}
.db-before{{fill:var(--panel);stroke:var(--muted);stroke-width:2.5}}
@media screen{{:root[data-theme="dark"]{{{_DARK_VARS}}}}}"""
DARK_CSS = f"  :root:not([data-theme]){{{_DARK_VARS}}}"
PRINT_CSS = "  .db-before{fill:#fff}"


def gap_text(value: float, lang: str, dec: int) -> str:
    if abs(value) <= 0.5 * 10 ** (-dec):
        return fmt(0.0, lang, dec)
    return ("\u2212" if value < 0 else "+") + fmt(abs(value), lang, dec)


def with_unit(text: str, unit: str) -> str:
    return f"{text}\u00a0{unit}" if unit else text


def pct_text(before: float, after: float, lang: str, dash: str) -> str:
    if abs(before) <= 1e-12:
        return dash
    pct = (after - before) / abs(before) * 100.0
    if not math.isfinite(pct) or abs(pct) > 1e12:
        return dash
    return gap_text(pct, lang, 1) + "\u00a0%"


def _text_px(text: str, base: float) -> float:
    tot = 0.0
    for ch in text:
        if ch in "WMÆØÅ@%":
            tot += 14.5
        elif ch in "wmæøå" or ch.isupper():
            tot += 10.5
        else:
            tot += base
    return max(len(text) * base, tot)


def load(path: pathlib.Path, label_col: str, before_col: str, after_col: str) -> list[dict]:
    try:
        rows, _ = static_page.load_rows(path, ((label_col, "--label"), (before_col, "--before"), (after_col, "--after")), coerce=False)
    except (OSError, UnicodeDecodeError, csv.Error, json.JSONDecodeError, ValueError, AttributeError) as exc:
        die(f"{path.name}: unreadable data ({exc}).")
    out, seen = [], set()
    for i, row in enumerate(rows, 2):
        where = f"{path.name}:{i}"
        if not isinstance(row, dict):
            die(f"{where}: expected a row object.")
        static_page.check_row_shape(row, path, i)
        label = static_page.cell_text(row, label_col, where=where)
        if not label:
            die(f"{where}: missing unit label in {label_col!r} (--label).")
        tun_svg.check_max_label(label, MAX_LABEL, where)
        if label in seen:
            die(f"{where}: duplicate unit label {label!r}.")
        seen.add(label)
        before = static_page.parse_finite(row.get(before_col), where, before_col, "--before", context=label)
        after = static_page.parse_finite(row.get(after_col), where, after_col, "--after", context=label)
        out.append({"label": label, "before": before, "after": after, "change": after - before})
    if not out: die(f"no row in {path.name} has a label, {before_col!r} and {after_col!r}.")  # noqa: E701
    if len(out) > MAX_ROWS: die(f"{len(out)} rows is past the {MAX_ROWS}-row ceiling.")  # noqa: E701
    return out


def sort_rows(rows: list[dict], order: str) -> list[dict]:
    keys = {
        "change": lambda r: (-r["change"], r["label"]),
        "abs-change": lambda r: (-abs(r["change"]), -r["change"], r["label"]),
        "after": lambda r: (-r["after"], r["label"]),
        "before": lambda r: (-r["before"], r["label"]),
        "name": lambda r: r["label"],
    }
    return sorted(rows, key=keys[order])


def axis_bounds(values: list[float], dec: int) -> tuple[float, float, float]:
    lo, hi = min(values), max(values)
    span = hi - lo
    if not (math.isfinite(lo) and math.isfinite(hi) and math.isfinite(span)):
        die("values exceed the safe numeric range.")
    pad = max(1.0, abs(lo) * 0.1) if span == 0 else span * 0.08
    raw_lo = max(0.0, lo - pad) if lo >= 0 and span > 0 else lo - pad
    raw_hi = hi + pad
    raw_step = max((raw_hi - raw_lo) / 4.0, 10 ** (-dec))
    if not (math.isfinite(pad) and math.isfinite(raw_lo) and math.isfinite(raw_hi) and math.isfinite(raw_step)) or raw_step <= 0:
        die("values exceed the safe numeric range.")
    try:
        mag = 10.0 ** math.floor(math.log10(raw_step))
    except OverflowError:
        die("values exceed the safe numeric range.")
    if not math.isfinite(mag) or mag <= 0:
        die("values exceed the safe numeric range.")
    for mult in (1.0, 2.0, 2.5, 5.0, 10.0, 20.0):
        step = mult * mag
        if not math.isfinite(step) or step <= 0:
            die("values exceed the safe numeric range.")
        if step < raw_step - 1e-12: continue  # noqa: E701
        q = raw_lo / step
        if not math.isfinite(q):
            die("values exceed the safe numeric range.")
        axis_lo = max(0.0, math.floor(q) * step) if lo >= 0 and span > 0 else math.floor(q) * step
        axis_hi = axis_lo + 4.0 * step
        if not (math.isfinite(axis_lo) and math.isfinite(axis_hi)):
            die("values exceed the safe numeric range.")
        if axis_hi >= raw_hi - 1e-12:
            return round(axis_lo, 6), round(axis_hi, 6), round(step, 6)
    step = 20.0 * mag
    if not math.isfinite(step) or step <= 0 or not math.isfinite(raw_lo / step):
        die("values exceed the safe numeric range.")
    axis_lo = math.floor(raw_lo / step) * step
    axis_hi = axis_lo + 4.0 * step
    if not (math.isfinite(axis_lo) and math.isfinite(axis_hi)):
        die("values exceed the safe numeric range.")
    return round(axis_lo, 6), round(axis_hi, 6), round(step, 6)


def main(argv: list[str] | None = None) -> int:
    ap = static_page.parser(__doc__)
    ap.add_argument("--label", required=True)
    ap.add_argument("--before", required=True)
    ap.add_argument("--after", required=True)
    ap.add_argument("--before-label", default="")
    ap.add_argument("--after-label", default="")
    ap.add_argument("--unit", default="")
    ap.add_argument("--order", choices=tuple(ORDER_KEYS), default="change")
    args = ap.parse_args(argv)
    t, lang = i18n.load(STRINGS, args.lang), args.lang
    before_lbl, after_lbl, unit = args.before_label.strip() or args.before, args.after_label.strip() or args.after, args.unit.strip()

    rows = sort_rows(load(args.data, args.label, args.before, args.after), args.order)
    every = [r["before"] for r in rows] + [r["after"] for r in rows]
    dec = decimals_of(every)
    eps = 0.5 * 10 ** (-dec)
    axis_lo, axis_hi, tick_step = axis_bounds(every, dec)
    ticks = [round(axis_lo + tick_step * i, 6) for i in range(5)]
    tick_dec = decimals_of(ticks)

    head_figs = f"{before_lbl} \u2192 {after_lbl}  \u00b7  {t['col_change']}" + (f" ({unit})" if unit else "")
    fig_strs = [f'{fmt(r["before"], lang, dec)} \u2192 {fmt(r["after"], lang, dec)}  \u00b7  {gap_text(r["change"], lang, dec)}' for r in rows]
    gutter = max(124, int(max(_text_px(t["col_label"], 8.8), *(_text_px(r["label"], 8.8) for r in rows))) + 26)
    num_w = max(176, int(max(_text_px(head_figs, 8.2), *(_text_px(s, 8.2) for s in fig_strs))) + 28)
    tick_w = max(_text_px(fmt(v, lang, tick_dec), 8.2) for v in ticks)
    w = max(MIN_W, gutter + num_w + PAD_R + max(280, int(tick_w * 4) + 64))
    plot_w, plot_x0, plot_bottom = w - gutter - num_w - PAD_R, float(gutter), PAD_T + ROW_H * len(rows)
    plot_x1 = plot_x0 + plot_w
    px = lambda val: plot_x0 + (val - axis_lo) / (axis_hi - axis_lo) * plot_w

    svg = tun_svg.svg_open(w, plot_bottom + PAD_B, "db", t["svg_title"],
                           i18n.fill(t["svg_desc"], n=len(rows), before=before_lbl, after=after_lbl))
    for val in ticks:
        x = px(val)
        svg.append(f'<line class="db-grid" x1="{x:.2f}" y1="{PAD_T - 8}" x2="{x:.2f}" y2="{plot_bottom}"/>')
        svg.append(f'<text class="db-tick" x="{x:.2f}" y="{plot_bottom + 20}" text-anchor="middle">{html.escape(fmt(val, lang, tick_dec))}</text>')
    if axis_lo < 0 < axis_hi:
        svg.append(f'<line class="db-axis" x1="{px(0.0):.2f}" y1="{PAD_T - 8}" x2="{px(0.0):.2f}" y2="{plot_bottom}"/>')
    svg.append(f'<text class="db-head" x="{gutter - 12}" y="{PAD_T - 16}" text-anchor="end">{html.escape(t["col_label"])}</text>')
    svg.append(f'<text class="db-head" x="{w - PAD_R}" y="{PAD_T - 16}" text-anchor="end">{html.escape(head_figs)}</text>')

    for idx, (row, figs) in enumerate(zip(rows, fig_strs)):
        cy, x1, x2 = PAD_T + ROW_H * idx + ROW_H / 2, px(row["before"]), px(row["after"])
        state = "up" if row["change"] > eps else ("down" if row["change"] < -eps else "flat")
        elbl = html.escape(row["label"])
        svg.append(f'<line class="db-track" x1="{plot_x0:.2f}" y1="{cy:.2f}" x2="{plot_x1:.2f}" y2="{cy:.2f}"/>')
        svg.append(f'<text class="db-name" x="{gutter - 12}" y="{cy + 5:.2f}" text-anchor="end">{elbl}</text>')
        svg.append(f'<line class="db-stem db-{state}" data-label="{elbl}" x1="{x1:.2f}" y1="{cy:.2f}" x2="{x2:.2f}" y2="{cy:.2f}"/>')
        svg.append(f'<circle class="db-before" data-label="{elbl}" cx="{x1:.2f}" cy="{cy:.2f}" r="{6.5 if state == "flat" else 5.5:g}"/>')
        svg.append(f'<circle class="db-after db-{state}" data-label="{elbl}" cx="{x2:.2f}" cy="{cy:.2f}" r="{3.2 if state == "flat" else 5.5:g}"/>')
        svg.append(f'<text class="db-num" x="{w - PAD_R}" y="{cy + 5:.2f}" text-anchor="end">{html.escape(figs)}</text>')
    svg.append("</svg>")

    legend = (
        f'<div class="db-legend" aria-label="{html.escape(t["legend_label"])}">'
        f'<span><i class="db-key db-key-before" aria-hidden="true"></i>{html.escape(before_lbl)}</span>'
        f'<span><i class="db-key db-key-up" aria-hidden="true"></i>{html.escape(after_lbl)} ({html.escape(t["leg_up"])})</span>'
        f'<span><i class="db-key db-key-down" aria-hidden="true"></i>{html.escape(after_lbl)} ({html.escape(t["leg_down"])})</span></div>'
    )
    up = [r for r in rows if r["change"] > eps]
    down = [r for r in rows if r["change"] < -eps]
    flat = [r for r in rows if abs(r["change"]) <= eps]
    summary = i18n.fill(t["summary_line"], n=len(rows), before=before_lbl, after=after_lbl, up=len(up), down=len(down), flat=len(flat))
    for grp, key, pick in ((up, "summary_gain", lambda r: (-r["change"], r["label"])),
                           (down, "summary_drop", lambda r: (r["change"], r["label"]))):
        if grp:
            ext = min(grp, key=pick)
            summary += " " + i18n.fill(t[key], label=ext["label"], gap=with_unit(gap_text(ext["change"], lang, dec), unit),
                                       vbefore=with_unit(fmt(ext["before"], lang, dec), unit), vafter=with_unit(fmt(ext["after"], lang, dec), unit))
    if not up and not down:
        summary += " " + i18n.fill(t["summary_still"], before=before_lbl, after=after_lbl)

    notes = [
        t["note_positions"], i18n.fill(t["note_encoding"], before=before_lbl, after=after_lbl),
        i18n.fill(t["note_scale"], low=with_unit(fmt(axis_lo, lang, tick_dec), unit), high=with_unit(fmt(axis_hi, lang, tick_dec), unit)),
        i18n.fill(t["note_order"], rule=i18n.fill(t[ORDER_KEYS[args.order]], before=before_lbl, after=after_lbl)),
    ]
    trows = [
        f'<tr><th scope="row">{html.escape(r["label"])}</th>'
        f'<td class="num">{html.escape(with_unit(fmt(r["before"], lang, dec), unit))}</td>'
        f'<td class="num">{html.escape(with_unit(fmt(r["after"], lang, dec), unit))}</td>'
        f'<td class="num">{html.escape(with_unit(gap_text(r["change"], lang, dec), unit))}</td>'
        f'<td class="num">{html.escape(pct_text(r["before"], r["after"], lang, t["dash"]))}</td></tr>'
        for r in rows
    ]
    main_html = "\n".join([
        static_page.figure_block(legend + "\n" + "\n".join(svg), i18n.fill(t["caption"], before=before_lbl, after=after_lbl)),
        static_page.summary_notes(summary, notes),
        static_page.table_section(
            t["head_table"], [(t["col_label"], False), (before_lbl, True), (after_lbl, True), (t["col_change"], True), (t["col_pct"], True)],
            trows, caption=i18n.fill(t["table_caption"], before=before_lbl, after=after_lbl),
        ),
    ])
    data = static_page.finish_page(
        args, t, subtitle=i18n.fill(t["sub_line"], n=len(rows), before=before_lbl, after=after_lbl),
        records_line=f"{len(rows)} units, each with {before_lbl} and {after_lbl}",
        source_line=i18n.fill(t["source_line"], name=args.source or NOT_STATED, rows=len(rows)),
        main_html=main_html, shape_css=SHAPE_CSS, dark_css=DARK_CSS, print_css=PRINT_CSS,
        svg_min_width=f"{w / 16:.2f}rem", template_path=TEMPLATE,
    )
    print(f"wrote {args.out} ({len(data) / 1024:.1f} KB, {len(rows)} units, {len(up)} up, {len(down)} down, {len(flat)} unchanged)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
