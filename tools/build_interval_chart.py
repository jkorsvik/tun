#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build a standalone interval chart: one bar per unit from start to end, middle marked, overlap stated."""
from __future__ import annotations

import csv, datetime as dt, html, json, math, pathlib, re, sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import i18n, static_page, tun_svg  # noqa: E402
from static_page import MONTH_EN, MONTH_NB, decimals_of, fmt, fmt_date  # noqa: E402
from tun_core import NOT_STATED, die  # noqa: E402

TEMPLATE = ROOT / "templates" / "static-page.html"
STRINGS = "interval"
MAX_ROWS, MAX_LABEL = 35, 34
W, SPANW, PAD_R, PAD_T, ROW_H, BAR_H, MID_R = 960, 200, 14, 46, 36, 10, 4.5
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ORDER_KEY = {"start": "order_start", "span": "order_span", "mid": "order_mid", "name": "order_name"}

SHAPE_CSS = """.iv-grid,.iv-rule{stroke:var(--rule);stroke-width:1}
.iv-tick,.iv-head{fill:var(--muted);font-size:14px;font-variant-numeric:tabular-nums}
.iv-name,.iv-span{fill:var(--ink);font-size:14px}
.iv-span{font-variant-numeric:tabular-nums}
.iv-bar{fill:var(--brand)}
.iv-mid{fill:var(--panel);stroke:var(--ink);stroke-width:2.5}
.iv-peak-guide{stroke:var(--muted);stroke-width:1.5;stroke-dasharray:4 3}
.iv-peak-label{fill:var(--muted);font-size:14px;font-weight:600;font-variant-numeric:tabular-nums}
.iv-leg-bar{display:inline-block;width:1.25rem;height:.5rem;border-radius:2px;background:var(--brand)}
.iv-leg-mid{display:inline-block;width:.625rem;height:.625rem;border-radius:50%;background:var(--panel);border:2.5px solid var(--ink)}
.iv-leg-peak{display:inline-block;width:1rem;height:0;border-top:2px dashed var(--muted)}
@media (min-width:56rem){main table{display:table}}"""


def try_iso_date(raw: object) -> dt.date | None:
    if not isinstance(raw, str) or "\x00" in raw or not ISO_DATE_RE.match(s := raw.strip()):
        return None
    try:
        return dt.date.fromisoformat(s)
    except ValueError:
        return None


def parse_point(raw: object, mode: str, where: str, col: str, flag: str, label: str) -> tuple[float, str, dt.date | None]:
    if mode == "date":
        d = try_iso_date(raw)
        if d is None:
            die(f"{where}: {col!r} ({flag}) holds {raw!r} for {label!r}, which is not an ISO date (mixed date/numeric values).")
        return float(d.toordinal()), d.isoformat(), d
    if try_iso_date(raw) is not None:
        die(f"{where}: {col!r} ({flag}) holds date {raw!r} for {label!r} in numeric mode (mixed date/numeric values).")
    v = static_page.parse_finite(raw, where, col, flag, context=label)
    return v, f"{v:g}", None


def load(path: pathlib.Path, label_col: str, start_col: str, end_col: str,
         mid_col: str = "", group_col: str = "") -> tuple[list[dict], str]:
    req = [(label_col, "--label"), (start_col, "--start"), (end_col, "--end")]
    req += ([(mid_col, "--mid")] if mid_col else []) + ([(group_col, "--group")] if group_col else [])
    try:
        raw_rows, _ = static_page.load_rows(path, req, coerce=False)
    except (UnicodeDecodeError, csv.Error, json.JSONDecodeError, OSError, ValueError) as exc:
        die(f"{path.name}: could not read file ({exc})")

    staged, seen = [], set()
    for i, row in enumerate(raw_rows, 2):
        where = f"{path.name}:{i}"
        if not isinstance(row, dict):
            die(f"{where}: expected an object row.")
        static_page.check_row_shape(row, path, i)
        label = static_page.cell_text(row, label_col, where=where)
        if not label:
            die(f"{where}: empty label in {label_col!r}.")
        tun_svg.check_max_label(label, MAX_LABEL, where)
        if label in seen:
            die(f"{where}: duplicate label {label!r}.")
        seen.add(label)
        s_raw, e_raw = row.get(start_col), row.get(end_col)
        m_raw = row.get(mid_col) if mid_col else None
        if not static_page.cell_text(row, start_col, where=where) or not static_page.cell_text(row, end_col, where=where):
            die(f"{where}: {label} has no start or no end.")
        if mid_col and not static_page.cell_text(row, mid_col, where=where):
            die(f"{where}: {label} has no middle value in {mid_col!r}.")
        group = static_page.cell_text(row, group_col, where=where) if group_col else ""
        staged.append((i, label, s_raw, e_raw, m_raw, group))
    if not staged:
        die(f"no row in {path.name} has a label, a start and an end.")
    if len(staged) > MAX_ROWS:
        die(f"{len(staged)} rows is past the {MAX_ROWS}-row ceiling.")

    date_hits = sum((try_iso_date(s) is not None) + (try_iso_date(e) is not None) for _, _, s, e, _, _ in staged)
    if 0 < date_hits < 2 * len(staged):
        die(f"{path.name}: mixed date and non-date values in {start_col!r}/{end_col!r}.")
    mode, out = ("date" if date_hits == 2 * len(staged) else "numeric"), []
    for i, label, s_raw, e_raw, m_raw, group in staged:
        where = f"{path.name}:{i}"
        s_val, s_txt, sd = parse_point(s_raw, mode, where, start_col, "--start", label)
        e_val, e_txt, ed = parse_point(e_raw, mode, where, end_col, "--end", label)
        if e_val < s_val:
            die(f"{where}: end {e_txt} is before start {s_txt} (inverted interval).")
        if mid_col:
            m_val, m_txt, md = parse_point(m_raw, mode, where, mid_col, "--mid", label)
            if m_val < s_val or m_val > e_val:
                die(f"{where}: middle {m_txt} is outside [{s_txt}, {e_txt}].")
        elif sd and ed:
            md = sd + dt.timedelta(days=(ed - sd).days // 2)
            m_val = float(md.toordinal())
            m_txt = md.isoformat()
        else:
            md = None
            m_val = (s_val + e_val) / 2.0
            m_txt = f"{m_val:g}"
        span = e_val - s_val
        if not math.isfinite(span) or abs(span) > static_page.MAX_MAGNITUDE:
            die(f"{where}: span for {label!r} exceeds the safe magnitude ceiling ({static_page.MAX_MAGNITUDE:g}).")
        if not math.isfinite(m_val) or abs(m_val) > static_page.MAX_MAGNITUDE:
            die(f"{where}: middle value for {label!r} exceeds the safe magnitude ceiling ({static_page.MAX_MAGNITUDE:g}).")
        out.append({"label": label, "group": group, "start": s_val, "end": e_val, "mid": m_val, "span": span,
                    "mid_d": md, "start_raw": s_txt, "end_raw": e_txt, "mid_raw": m_txt})
    return out, mode


def sweep_peak(rows: list[dict]) -> tuple[int, float]:
    events = sorted([(r["start"], 0) for r in rows] + [(r["end"], 1) for r in rows])
    active, peak, peak_at = 0, 0, rows[0]["start"]
    for pos, kind in events:
        active += 1 if kind == 0 else -1
        if active > peak:
            peak, peak_at = active, pos
    return peak, peak_at


def fmt_short_date(day: dt.date, lang: str, same_year: bool, full_year: bool = False) -> str:
    yr_s = f"{day.year:04d}" if (full_year or day.year < 1000) else f"{day.year % 100:02d}"
    yr = "" if same_year else (f".{yr_s}" if lang == "nb" else f" {yr_s}")
    return f"{day.day:02d}.{day.month:02d}{yr}" if lang == "nb" else f"{day.day} {MONTH_EN[day.month - 1]}{yr}"


def date_ticks(low: float, high: float, px, lang: str, same_year: bool, full_year: bool = False) -> list[tuple[float, str]]:
    d0, d1 = dt.date.fromordinal(int(low)), dt.date.fromordinal(int(high))
    span, months, cands = (d1 - d0).days, (MONTH_NB if lang == "nb" else MONTH_EN), []
    full_year = full_year or d0.year < 1000 or d1.year < 1000 or (d1.year - d0.year) >= 100
    if span <= 21:
        cands = [d0 + dt.timedelta(days=k) for k in range(0, span + 1, max(1, math.ceil(span / 5)))]
    else:
        y, mo, days = d0.year, d0.month, ((1, 15) if span <= 150 else (1,))
        while y <= 9999 and dt.date(y, mo, 1) <= d1:
            cands += [c for day in days if d0 <= (c := dt.date(y, mo, day)) <= d1]
            y, mo = (y + 1, 1) if mo == 12 else (y, mo + 1)
    min_gap = 72.0 if (same_year and span <= 150) else (108.0 if full_year else 92.0)
    kept: list[dt.date] = []
    for c in cands:
        if not kept or px(float(c.toordinal())) - px(float(kept[-1].toordinal())) >= min_gap:
            kept.append(c)
    if len(kept) < 3 and span >= 4:
        kept = [dt.date.fromordinal(round(low + (high - low) * i / 4)) for i in range(5)]
    yr_of = lambda d: f"{d.year:04d}" if (full_year or d.year < 1000) else f"{d.year % 100:02d}"
    lbl_of = (lambda d: (f"{d.day}. {months[d.month - 1]}" if lang == "nb" else f"{d.day} {months[d.month - 1]}")
              + ("" if same_year else f" {yr_of(d)}") if span <= 150 else f"{months[d.month - 1]} {d.year:04d}")
    return [(float(d.toordinal()), lbl_of(d)) for d in kept]


def fmt_span(span: float, mode: str, lang: str, dec: int, unit: str, t: dict[str, str], *, short: bool) -> str:
    if mode == "date":
        n = round(span)
        return f"{i18n.group_int(n, lang)} {t['unit_day_short']}" if short else i18n.plural(t, "unit_day", n)
    s = fmt(span, lang, dec)
    return f"{s} {unit}" if unit else s


def main(argv: list[str] | None = None) -> int:
    ap = static_page.parser(__doc__)
    ap.add_argument("--label", required=True)
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    ap.add_argument("--mid", default="", metavar="COLUMN")
    ap.add_argument("--group", default="", metavar="COLUMN")
    ap.add_argument("--unit", default="", metavar="UNIT")
    ap.add_argument("--order", choices=("start", "span", "mid", "name"), default="start")
    args = ap.parse_args(argv)
    t, lang = i18n.load(STRINGS, args.lang), args.lang

    rows, mode = load(args.data, args.label, args.start, args.end, args.mid, args.group)
    for i, r in enumerate(rows):
        r["overlaps"] = sum(1 for j, o in enumerate(rows) if j != i and r["start"] <= o["end"] and o["start"] <= r["end"])
    peak, peak_at = sweep_peak(rows)
    rows.sort(key={"start": lambda r: (r["start"], r["end"], r["label"]), "span": lambda r: (-r["span"], r["start"], r["label"]),
                   "mid": lambda r: (r["mid"], r["start"], r["label"]), "name": lambda r: r["label"]}[args.order])

    dom_low, dom_high = min(r["start"] for r in rows), max(r["end"] for r in rows)
    if dom_high == dom_low:
        if mode == "date":
            max_ord = float(dt.date.max.toordinal())
            axis_low = max(1.0, dom_low - 1.0)
            axis_high = min(max_ord, dom_high + 1.0)
            if axis_low == axis_high:
                axis_low, axis_high = (max(1.0, axis_low - 1.0), axis_high) if axis_low > 1.0 else (axis_low, min(max_ord, axis_high + 1.0))
        else:
            axis_low, axis_high = dom_low - 1.0, dom_high + 1.0
    else:
        axis_low, axis_high = dom_low, dom_high

    if mode == "date":
        d_ax0, d_ax1 = dt.date.fromordinal(int(axis_low)), dt.date.fromordinal(int(axis_high))
        same_year = d_ax0.year == d_ax1.year
        full_year = d_ax0.year < 1000 or d_ax1.year < 1000 or (d_ax1.year - d_ax0.year) >= 100
        dec = 0
        fmt_full = lambda v: fmt_date(dt.date.fromordinal(round(v)), lang)
        fmt_brief = lambda v: fmt_short_date(dt.date.fromordinal(round(v)), lang, same_year, full_year)
    else:
        same_year = full_year = False
        dec = decimals_of([r[k] for r in rows for k in ("start", "end", "mid")])
        fmt_full = lambda v: fmt(v, lang, dec)
        fmt_brief = lambda v: fmt(v, lang, dec)

    span_strs = [
        f"{fmt_brief(r['start'])} \u2013 {fmt_brief(r['end'])} \u00b7 {fmt_span(r['span'], mode, lang, dec, args.unit, t, short=True)}"
        for r in rows
    ]
    gutter = max(168, min(316, int(max(len(r["label"]) for r in rows) * 8.8) + 26))
    span_w = max(SPANW, int(max(len(t["head_span"]), *(len(s) for s in span_strs)) * 8.4) + 28)
    w = max(W, gutter + 430 + span_w + PAD_R)
    plot_w = w - gutter - span_w - PAD_R
    px = lambda val: gutter + (val - axis_low) / (axis_high - axis_low) * plot_w

    height = PAD_T + ROW_H * len(rows) + 42
    svg = tun_svg.svg_open(w, height, "iv", t["svg_title"],
                           i18n.fill(t["svg_desc"], n=len(rows), first=fmt_full(dom_low), last=fmt_full(dom_high)))
    if mode == "date":
        ticks = date_ticks(axis_low, axis_high, px, lang, same_year, full_year)
    else:
        tick_vals = [axis_low + (axis_high - axis_low) * i / 4 for i in range(5)]
        tick_dec = max(dec, decimals_of(tick_vals))
        while tick_dec < 6 and len({fmt(0.0 if round(v, tick_dec) == 0 else v, lang, tick_dec) for v in tick_vals}) < len(tick_vals):
            tick_dec += 1
        ticks = [(v, fmt(0.0 if round(v, tick_dec) == 0 else v, lang, tick_dec)) for v in tick_vals]
    for val, lbl in ticks:
        x = px(val)
        svg += [f'<line class="iv-grid" x1="{x:.2f}" y1="{PAD_T - 8}" x2="{x:.2f}" y2="{PAD_T + ROW_H * len(rows)}"/>',
                f'<text class="iv-tick" x="{x:.2f}" y="{PAD_T + ROW_H * len(rows) + 20}" text-anchor="middle">{html.escape(lbl)}</text>']
    svg.append(f'<text class="iv-head" x="{w - PAD_R}" y="{PAD_T - 18}" text-anchor="end">{html.escape(t["head_span"])}</text>')

    if peak > 1:
        xp = px(peak_at)
        p_at = fmt_brief(peak_at) if mode == "date" else fmt(peak_at, lang, dec)
        peak_txt = i18n.fill(t["peak_label"], n=peak, at=p_at)
        pad = max(95.0, len(peak_txt) * 4.5)
        anchor = "start" if xp < gutter + pad else ("end" if xp > gutter + plot_w - pad else "middle")
        lx = max(float(gutter), min(float(gutter + plot_w), xp))
        svg += [f'<line class="iv-peak-guide" data-peak="{peak}" x1="{xp:.2f}" y1="{PAD_T - 10}" x2="{xp:.2f}" y2="{PAD_T + ROW_H * len(rows)}"/>',
                f'<text class="iv-peak-label" x="{lx:.2f}" y="{PAD_T - 18}" text-anchor="{anchor}">{html.escape(peak_txt)}</text>']

    for idx, row in enumerate(rows):
        cy, x1, x2, xm = PAD_T + ROW_H * idx + ROW_H / 2, px(row["start"]), px(row["end"]), px(row["mid"])
        lbl_e = html.escape(row["label"])
        attrs = (f'data-label="{lbl_e}" data-start="{html.escape(row["start_raw"])}" '
                 f'data-end="{html.escape(row["end_raw"])}" data-mid="{html.escape(row["mid_raw"])}"')
        svg += [f'<line class="iv-rule" x1="{gutter}" y1="{cy:.2f}" x2="{gutter + plot_w}" y2="{cy:.2f}"/>',
                f'<text class="iv-name" x="{gutter - 12}" y="{cy + 5:.2f}" text-anchor="end">{lbl_e}</text>',
                f'<rect class="iv-bar" {attrs} x="{x1:.2f}" y="{cy - BAR_H / 2:.2f}" width="{max(2.0, x2 - x1):.2f}" height="{BAR_H}" rx="3"/>',
                f'<circle class="iv-mid" {attrs} cx="{xm:.2f}" cy="{cy:.2f}" r="{MID_R}"/>',
                f'<text class="iv-span" x="{w - PAD_R}" y="{cy + 5:.2f}" text-anchor="end">{html.escape(span_strs[idx])}</text>']
    svg.append("</svg>")

    legend = '<div class="legend">' + "".join([
        f'<span><i class="iv-leg-bar" aria-hidden="true"></i>{html.escape(t["legend_bar"])}</span>',
        f'<span><i class="iv-leg-mid" aria-hidden="true"></i>{html.escape(t["legend_mid"])}</span>',
        *([] if peak <= 1 else [f'<span><i class="iv-leg-peak" aria-hidden="true"></i>{html.escape(t["legend_peak"])}</span>']),
    ]) + "</div>"

    longest = min(rows, key=lambda r: (-r["span"], r["start"], r["label"]))
    shortest = min(rows, key=lambda r: (r["span"], r["start"], r["label"]))
    rule_txt = t[ORDER_KEY[args.order]]
    summary = i18n.fill(
        t["summary_peak"] if peak > 1 else t["summary_none"],
        n=len(rows), first=fmt_full(dom_low), last=fmt_full(dom_high), peak=peak, peakat=fmt_full(peak_at),
        longest=longest["label"], maxspan=fmt_span(longest["span"], mode, lang, dec, args.unit, t, short=False),
        shortest=shortest["label"], minspan=fmt_span(shortest["span"], mode, lang, dec, args.unit, t, short=False),
    )
    notes = [i18n.fill(t["note_order"], rule=rule_txt),
             i18n.fill(t["note_mid_col"], col=args.mid) if args.mid else t["note_mid_auto"],
             t["note_overlap"], t["note_scale_date"] if mode == "date" else t["note_scale_num"]]
    headers = [(t["col_label"], False)] + ([(t["col_group"], False)] if args.group else []) + [
        (t["col_start"], True), (t["col_mid"], True), (t["col_end"], True), (t["col_span"], True), (t["col_overlaps"], True)]
    trows = [
        f"<tr><td>{html.escape(r['label'])}</td>" + (f"<td>{html.escape(r['group'] or t['dash'])}</td>" if args.group else "")
        + f'<td class="num">{html.escape(fmt_full(r["start"]))}</td>'
        + f'<td class="num">{html.escape(fmt_date(r["mid_d"], lang) if mode == "date" else fmt(r["mid"], lang, dec))}</td>'
        + f'<td class="num">{html.escape(fmt_full(r["end"]))}</td>'
        + f'<td class="num">{html.escape(fmt_span(r["span"], mode, lang, dec, args.unit, t, short=False))}</td>'
        + f'<td class="num">{r["overlaps"]}</td></tr>' for r in rows]
    main_html = "\n".join([static_page.figure_block("\n".join(svg), t["caption"], legend),
                           static_page.summary_notes(summary, notes),
                           static_page.table_section(t["head_table"], headers, trows, caption=t["table_caption"])])
    data = static_page.finish_page(
        args, t, subtitle=i18n.fill(t["sub_line"], n=len(rows), first=fmt_full(dom_low), last=fmt_full(dom_high), rule=rule_txt),
        records_line=f"{len(rows)} intervals, peak simultaneous overlap {peak}",
        source_line=i18n.fill(t["source_line"], name=args.source or NOT_STATED, rows=len(rows)),
        main_html=main_html, shape_css=SHAPE_CSS, svg_min_width=f"{w / 16:.2f}rem", max_width="66rem", template_path=TEMPLATE,
    )
    print(f"wrote {args.out} ({len(data) / 1024:.1f} KB, {len(rows)} rows, peak overlap {peak})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
