#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build a standalone sparkline register: a compact trend line per row beside its figures, with the scale stated."""
from __future__ import annotations

import csv, html, math, pathlib, sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import i18n, static_page, tun_svg  # noqa: E402
from static_page import decimals_of, fmt  # noqa: E402
from tun_core import NOT_STATED, die  # noqa: E402

TEMPLATE = ROOT / "templates" / "static-page.html"
STRINGS = "sparkline-register"
MAX_ROWS, MIN_PERIODS, MAX_PERIODS, MAX_LABEL = 40, 2, 24, 36
SPARK_W, SPARK_H, PAD_X, PAD_Y = 160, 32, 6.0, 5.0
PLOT_W, PLOT_H = SPARK_W - 2 * PAD_X, SPARK_H - 2 * PAD_Y
ORDER_KEYS = {"change": "order_change", "latest": "order_latest", "name": "order_name"}

SHAPE_CSS = """.sp-banner{background:var(--panel);border:1px solid var(--line);border-left:.25rem solid var(--brand);border-radius:.5rem;padding:1rem 1.25rem}
.sp-scale-head{display:flex;flex-wrap:wrap;align-items:baseline;gap:.5rem .75rem;margin:0}
.sp-scale-tag{display:inline-block;padding:.125rem .5rem;border-radius:.25rem;background:var(--brand-soft);color:var(--on-brand-soft);font-size:.875rem;font-weight:600}
.sp-scale-desc{margin:0;font-size:.9375rem;line-height:1.5;color:var(--ink)}
.sp-stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(12rem,100%),1fr));gap:.75rem;margin:.875rem 0 0}
.sp-stat{background:var(--bg);border:1px solid var(--line);border-radius:.375rem;padding:.625rem .75rem}
.sp-stat-k{display:block;font-size:.875rem;line-height:1.25rem;color:var(--muted)}
.sp-stat-v{display:block;margin-top:.125rem;font-size:.9375rem;line-height:1.5rem;font-weight:600;color:var(--ink);font-variant-numeric:tabular-nums}
.sp-legend{display:flex;flex-wrap:wrap;gap:.5rem 1.25rem;margin:.75rem 0 0;font-size:.875rem;line-height:1.5;color:var(--muted)}
.sp-legend span{display:inline-flex;align-items:center;gap:.4rem}
.sp-mk-line,.sp-mk-rule{display:inline-block;width:1.125rem;height:0}
.sp-mk-line{border-top:.125rem solid var(--brand)}
.sp-mk-rule{border-top:.125rem solid var(--muted);opacity:.45}
.sp-mk-start,.sp-mk-end{display:inline-block;width:.5rem;height:.5rem;border-radius:50%}
.sp-mk-start{border:.125rem solid var(--brand);background:var(--panel)}
.sp-mk-end{background:var(--brand)}
.sp-scroll{overflow-x:auto;background:var(--panel);border:1px solid var(--line);border-radius:.5rem}
.sp-scroll table{display:table;width:100%;border:0;border-radius:0;overflow:visible;margin:0}
.sp-scroll caption{padding:.625rem .75rem;border-bottom:1px solid var(--line);background:var(--panel);font-size:.875rem;color:var(--muted)}
.sp-scroll tbody tr:last-child th,.sp-scroll tbody tr:last-child td{border-bottom:0}
.sp-scroll tbody th,.sp-scroll tbody td{vertical-align:middle}
.sp-scroll tbody th{font-weight:600;white-space:nowrap}
.sp-group{font-weight:400;color:var(--muted);margin-left:.5rem}
.sp-cell{width:11rem;padding:.375rem .75rem}
.sp-svg{display:block;width:10rem;height:2rem;min-width:10rem}
.sp-rule{stroke:var(--rule);stroke-width:1}
.sp-line{fill:none;stroke:var(--brand);stroke-width:2;stroke-linejoin:round;stroke-linecap:round}
.sp-start{fill:var(--panel);stroke:var(--brand);stroke-width:1.6}
.sp-end,.sp-dot{fill:var(--brand)}
.sp-latest,.chg-up,.chg-down{font-weight:600}
.chg-up{color:var(--ok)}
.chg-down{color:var(--bad-ink)}
.chg-flat,.chg-na,.sp-range,.sp-obs{color:var(--muted)}
.sp-mode-row .sp-range,.sp-gap-cell{color:var(--ink);font-weight:600}"""

PRINT_CSS = ("  .sp-banner,.sp-stat,.sp-scroll,.sp-scroll caption{background:#fff;color:#000}\n"
             "  .sp-scale-tag{background:#fff;color:#000;border:1px solid #000}\n  .sp-scroll{overflow:visible}")


def load(path: pathlib.Path, row_col: str, period_col: str, value_col: str,
         group_col: str) -> tuple[dict[str, dict[str, float]], dict[str, str], int]:
    req = [(row_col, "--row"), (period_col, "--period"), (value_col, "--value")]
    if group_col:
        req.append((group_col, "--group"))
    try:
        rows, _ = static_page.load_rows(path, req, coerce=False)
    except (UnicodeDecodeError, csv.Error, ValueError, OSError) as exc:
        die(f"{path.name}: could not read data ({exc}).")
    series, groups, obs_count = {}, {}, 0
    for i, row in enumerate(rows, 2):
        where = f"{path.name}:{i}"
        static_page.check_row_shape(row, path, i)
        name = static_page.cell_text(row, row_col, where=where)
        period = static_page.cell_text(row, period_col, where=where)
        if not name or not period:
            die(f"{where}: empty {row_col!r} or {period_col!r}.")
        tun_svg.check_max_label(name, MAX_LABEL, where)
        val = static_page.parse_finite(row.get(value_col), where, value_col, "--value", context=name)
        cells = series.setdefault(name, {})
        if period in cells:
            die(f"{where}: duplicate ({row_col}, {period_col}) pair ({name!r}, {period!r}).")
        cells[period] = val
        obs_count += 1
        if group_col and (grp := static_page.cell_text(row, group_col, where=where)):
            tun_svg.check_max_label(grp, MAX_LABEL, where, subject="the group label")
            if groups.get(name, grp) != grp:
                die(f"{where}: {name!r} has conflicting group values ({groups[name]!r} vs {grp!r}).")
            groups[name] = grp
    if not series:
        die(f"no usable rows in {path.name}.")
    if len(series) > MAX_ROWS:
        die(f"{len(series)} rows is past the {MAX_ROWS}-row ceiling.")
    return series, groups, obs_count


def resolve_periods(series: dict[str, dict[str, float]], raw_periods: str) -> list[str]:
    found = sorted({p for cells in series.values() for p in cells})
    if raw_periods.strip():
        declared = [p.strip() for p in raw_periods.split(",") if p.strip()]
        if len(set(declared)) != len(declared):
            die("--periods lists a period more than once.")
        if unknown := [p for p in declared if p not in set(found)]:
            die(f"--periods references unknown period(s): {', '.join(unknown[:4])}.")
        if unlisted := [p for p in found if p not in set(declared)]:
            die(f"--periods omits period(s) present in data: {', '.join(unlisted[:4])}.")
        periods = declared
    else:
        periods = found
    if len(periods) < MIN_PERIODS:
        die(f"only {len(periods)} period(s) found; needs at least {MIN_PERIODS}.")
    if len(periods) > MAX_PERIODS:
        die(f"{len(periods)} periods is past the {MAX_PERIODS}-period ceiling.")
    return periods


def format_change(first: float, latest: float, lang: str, dec: int, dash: str = "\u2014") -> tuple[str, str, str]:
    delta = latest - first
    if not math.isfinite(delta):
        return "chg-na", dash, "single"
    eps = 0.5 * 10 ** (-dec)
    pct: float | None = None
    if abs(first) > 1e-12:
        raw_pct = delta / abs(first) * 100.0
        if math.isfinite(raw_pct) and abs(raw_pct) <= 1e12:
            pct = raw_pct
    unit = "\u00a0%" if lang == "nb" else "%"
    if delta > eps:
        ps = f" (+{fmt(pct, lang, 1)}{unit})" if pct is not None else ""
        return "chg-up", f"▲ +{fmt(delta, lang, dec)}{ps}", "up"
    if delta < -eps:
        ps = f" (\u2212{fmt(abs(pct), lang, 1)}{unit})" if pct is not None else ""
        return "chg-down", f"▼ \u2212{fmt(abs(delta), lang, dec)}{ps}", "down"
    ps = f" ({fmt(0.0, lang, 1)}{unit})" if pct is not None else ""
    return "chg-flat", f"→ {fmt(0.0, lang, dec)}{ps}", "flat"


def sparkline_svg(name: str, cells: dict[str, float], periods: list[str],
                  y_low: float, y_high: float, lang: str, dec: int, t: dict[str, str]) -> str:
    n_p = len(periods)
    x_of = lambda idx: PAD_X + idx * PLOT_W / (n_p - 1)
    span = y_high - y_low
    flat_y = not math.isfinite(span) or span <= 0.0

    def y_of(v: float) -> float:
        if flat_y:
            return PAD_Y + PLOT_H / 2.0
        y = PAD_Y + PLOT_H - (v - y_low) / span * PLOT_H
        return y if math.isfinite(y) else PAD_Y + PLOT_H / 2.0

    obs = [(idx, p, cells[p]) for idx, p in enumerate(periods) if p in cells]
    runs, cur = [], []
    for idx, p in enumerate(periods):
        if p in cells:
            cur.append((idx, cells[p]))
        elif cur:
            runs.append(cur); cur = []  # noqa: E702
    if cur:
        runs.append(cur)
    vals = [v for _, _, v in obs]
    aria = i18n.fill(t["spark_aria"], name=name, first=fmt(obs[0][2], lang, dec), fp=obs[0][1],
                     last=fmt(obs[-1][2], lang, dec), lp=obs[-1][1],
                     low=fmt(min(vals), lang, dec), high=fmt(max(vals), lang, dec), obs=len(obs), total=n_p)
    parts = [
        f'<svg class="sp-svg" width="{SPARK_W}" height="{SPARK_H}" viewBox="0 0 {SPARK_W} {SPARK_H}" '
        f'role="img" aria-label="{html.escape(aria)}" data-row="{html.escape(name)}">',
        f'<line class="sp-rule" x1="{PAD_X:.1f}" y1="{PAD_Y:.1f}" x2="{SPARK_W - PAD_X:.1f}" y2="{PAD_Y:.1f}"/>',
        f'<line class="sp-rule" x1="{PAD_X:.1f}" y1="{PAD_Y + PLOT_H:.1f}" x2="{SPARK_W - PAD_X:.1f}" y2="{PAD_Y + PLOT_H:.1f}"/>',
    ]
    first_idx, last_idx = obs[0][0], obs[-1][0]
    for run in runs:
        if len(run) >= 2:
            parts.append(
                f'<polyline class="sp-line" points="{" ".join(f"{x_of(i):.1f},{y_of(v):.1f}" for i, v in run)}"/>'
            )
        elif first_idx < run[0][0] < last_idx:
            parts.append(
                f'<circle class="sp-dot" cx="{x_of(run[0][0]):.1f}" cy="{y_of(run[0][1]):.1f}" r="2.2"/>'
            )
    if len(obs) >= 2:
        parts.append(f'<circle class="sp-start" cx="{x_of(first_idx):.1f}" cy="{y_of(obs[0][2]):.1f}" r="2.5"/>')
    parts.append(f'<circle class="sp-end" cx="{x_of(last_idx):.1f}" cy="{y_of(obs[-1][2]):.1f}" r="2.8"/></svg>')
    return "".join(parts)


def main(argv: list[str] | None = None) -> int:
    ap = static_page.parser(__doc__)
    ap.add_argument("--row", required=True)
    ap.add_argument("--period", required=True)
    ap.add_argument("--value", required=True)
    ap.add_argument("--group", default="")
    ap.add_argument("--scale", choices=("shared", "row"), default="shared")
    ap.add_argument("--order", choices=tuple(ORDER_KEYS), default="change")
    ap.add_argument("--periods", default="", metavar="P1,P2,...")
    args = ap.parse_args(argv)
    t, lang = i18n.load(STRINGS, args.lang), args.lang
    series, groups, obs_count = load(args.data, args.row, args.period, args.value, args.group)
    periods = resolve_periods(series, args.periods)
    all_vals = [v for cells in series.values() for v in cells.values()]
    dec, g_low, g_high = decimals_of(all_vals), min(all_vals), max(all_vals)

    items = []
    for name, cells in series.items():
        ov = [cells[p] for p in periods if p in cells]
        if len(ov) < 2:
            chg_cls, chg_txt, direction, delta = "chg-na", t["dash"], "single", None
        else:
            delta = ov[-1] - ov[0]
            chg_cls, chg_txt, direction = format_change(ov[0], ov[-1], lang, dec, t["dash"])
            if not math.isfinite(delta):
                delta = None
        items.append({"name": name, "group": groups.get(name, ""), "cells": cells, "latest": ov[-1],
                      "delta": delta, "low": min(ov), "high": max(ov),
                      "obs": len(ov), "gaps": len(periods) - len(ov),
                      "chg_cls": chg_cls, "chg_txt": chg_txt, "dir": direction})
    sort_keys = {"change": lambda r: (r["delta"] is None, -(r["delta"] or 0.0), r["name"]),
                 "latest": lambda r: (-r["latest"], r["name"]),
                 "name": lambda r: r["name"]}
    items.sort(key=sort_keys[args.order])

    n_up = sum(r["dir"] == "up" for r in items)
    n_down = sum(r["dir"] == "down" for r in items)
    n_flat = sum(r["dir"] == "flat" for r in items)
    comparable = [r for r in items if r["dir"] != "single" and r["delta"] is not None]
    if comparable:
        mover = min(comparable, key=lambda r: (-abs(r["delta"]), r["name"]))
        mover_delta = fmt(0.0, lang, dec) if mover["dir"] == "flat" else static_page.signed(mover["delta"], lang, dec)
        mover_stat = f'{mover["name"]} ({mover_delta})'
        summary = i18n.fill(t["summary_line"], rows=len(items), first=periods[0], last=periods[-1],
                            up=n_up, down=n_down, flat=n_flat, mover=mover["name"], delta=mover_delta)
    else:
        mover_stat = t["dash"]
        summary = i18n.fill(t["summary_line_none"], rows=len(items), first=periods[0], last=periods[-1],
                            up=n_up, down=n_down, flat=n_flat)
    missing_total, gap_rows = sum(r["gaps"] for r in items), sum(bool(r["gaps"]) for r in items)
    g_low_s, g_high_s = fmt(g_low, lang, dec), fmt(g_high, lang, dec)
    is_shared = args.scale == "shared"
    scale_tag = t["scale_tag_shared"] if is_shared else t["scale_tag_row"]
    scale_desc = i18n.fill(t["scale_banner_shared"], low=g_low_s, high=g_high_s) if is_shared else t["scale_banner_row"]
    stats = [(t["stat_span"], f"{periods[0]} → {periods[-1]}"),
             (t["stat_scale"], f"{g_low_s} \u2013 {g_high_s}" if is_shared else t["stat_scale_row_val"]),
             (t["stat_movement"], i18n.fill(t["stat_movement_val"], up=n_up, down=n_down, flat=n_flat)),
             (t["stat_mover"], mover_stat)]
    legend = "".join(f'<span><i class="{c}" aria-hidden="true"></i>{html.escape(t[k])}</span>'
                     for c, k in (("sp-mk-start", "legend_start"), ("sp-mk-line", "legend_line"),
                                  ("sp-mk-end", "legend_end"), ("sp-mk-rule", "legend_bounds")))
    banner_html = (
        f'  <section class="sp-banner">\n    <p class="sp-scale-head"><span class="sp-scale-tag">{html.escape(scale_tag)}'
        f'</span><span class="sp-scale-desc">{html.escape(scale_desc)}</span></p>\n    <div class="sp-stats">'
        + "".join(f'<div class="sp-stat"><span class="sp-stat-k">{html.escape(k)}</span>'
                  f'<span class="sp-stat-v">{html.escape(v)}</span></div>' for k, v in stats)
        + f'</div>\n    <p class="summary">{html.escape(summary)}</p>\n    <div class="sp-legend">{legend}</div>\n  </section>'
    )
    has_group = bool(args.group)
    headers = [(t["col_row_group"] if has_group else t["col_row"], False),
               (i18n.fill(t["col_trend"], first=periods[0], last=periods[-1]), False),
               (t["col_latest"], True), (t["col_change"], True), (t["col_range"], True), (t["col_periods"], True)]
    ths = "".join(f'<th scope="col"{" class=\"num\"" if n else ""}>{html.escape(lbl)}</th>' for lbl, n in headers)
    trows = [
        f'      <tr data-row="{html.escape(r["name"])}"><th scope="row"><span class="sp-name">{html.escape(r["name"])}</span>'
        + (f' <span class="sp-group">{html.escape(r["group"])}</span>' if has_group and r["group"] else "")
        + f'</th><td class="sp-cell">{sparkline_svg(r["name"], r["cells"], periods, *((g_low, g_high) if is_shared else (r["low"], r["high"])), lang, dec, t)}</td>'
        f'<td class="num sp-latest">{html.escape(fmt(r["latest"], lang, dec))}</td>'
        f'<td class="num {r["chg_cls"]}">{html.escape(r["chg_txt"])}</td>'
        f'<td class="num sp-range">{html.escape(fmt(r["low"], lang, dec))} \u2013 {html.escape(fmt(r["high"], lang, dec))}</td>'
        f'<td class="{"num sp-obs sp-gap-cell" if r["gaps"] else "num sp-obs"}">{r["obs"]}/{len(periods)}</td></tr>'
        for r in items
    ]
    tbl_cap = (i18n.fill(t["table_caption_shared"], rows=len(items), low=g_low_s, high=g_high_s)
               if is_shared else i18n.fill(t["table_caption_row"], rows=len(items)))
    table_html = (f'  <h2 id="reg-h">{html.escape(t["head_register"])}</h2>\n'
                  f'  <div class="sp-scroll sp-mode-{args.scale}"><table aria-labelledby="reg-h">\n'
                  f'    <caption>{html.escape(tbl_cap)}</caption>\n    <thead><tr>{ths}</tr></thead>\n'
                  '    <tbody>\n' + "\n".join(trows) + '\n    </tbody>\n  </table></div>')
    notes = [i18n.fill(t["note_scale_shared"], low=g_low_s, high=g_high_s) if is_shared else t["note_scale_row"],
             i18n.fill(t["gaps_line"], gaps=missing_total, rows=gap_rows) if missing_total else i18n.fill(t["gaps_none"], periods=len(periods)),
             t["note_change"], i18n.fill(t["note_order"], rule=t[ORDER_KEYS[args.order]])]
    notes_html = '  <ul class="notes">' + "".join(f"<li>{html.escape(n)}</li>" for n in notes) + "</ul>"
    data = static_page.finish_page(
        args, t,
        subtitle=i18n.fill(t["sub_line"], rows=len(items), periods=len(periods),
                           first=periods[0], last=periods[-1], scale=scale_tag.lower()),
        records_line=f"{len(items)} rows x {len(periods)} periods ({obs_count} observations, scale={args.scale})",
        source_line=i18n.fill(t["source_line"], name=args.source or NOT_STATED, rows=len(items), obs=obs_count),
        main_html="\n".join([banner_html, table_html, notes_html]),
        shape_css=SHAPE_CSS, print_css=PRINT_CSS, max_width="70rem", template_path=TEMPLATE,
    )
    print(f"wrote {args.out} ({len(data) / 1024:.1f} KB, {len(items)} rows, {len(periods)} periods, scale={args.scale})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
