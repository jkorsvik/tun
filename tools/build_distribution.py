#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build a standalone distribution page: the shape of one measure, not its total."""
from __future__ import annotations

import html
import math
import pathlib
import statistics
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
STRINGS = "distribution"
MAX_GROUPS, MAX_BUCKETS, TARGET_BUCKETS = 8, 16, 10
SKEW_RATIO, CONCENTRATED = 1.5, 40
W, LEFT, RIGHT, TITLE_H, STAT_H, PLOT_H, COUNT_ROOM, EDGE_H, PANEL_GAP = 1000, 12, 16, 22, 18, 110, 18, 22, 24
HEAD = TITLE_H + STAT_H + 8

SHAPE_CSS = """:root{--bar-median:#1B2A4A}
.ds-grid{stroke:var(--rule);stroke-width:1}
.ds-base{stroke:var(--line);stroke-width:1}
.ds-panel{fill:var(--ink);font-size:14px;font-weight:600}
.ds-stat,.ds-edge{fill:var(--muted);font-size:14px}
.ds-count{fill:var(--ink);font-size:14px}
.ds-bar{fill:var(--brand)}
.ds-median{stroke:var(--bar-median);stroke-width:2;stroke-dasharray:4 3}
.shapes{margin:1rem 0 0;padding-left:1.25rem;font-size:.9375rem}
.shapes li{margin:.25rem 0}
tfoot th,tfoot td{font-weight:600;background:var(--brand-soft);color:var(--on-brand-soft);border-bottom:0}
.legend{list-style:none;padding:0;gap:.25rem 1rem;margin:.5rem 0 0}
.legend li{display:flex;align-items:center;gap:.375rem}
.legend .sw{width:1rem;height:.75rem;border-radius:2px;display:inline-block;background:var(--brand)}
.legend .ln{width:1rem;height:0;border-top:2px dashed var(--bar-median);display:inline-block}
.withheld{margin:1rem 0 0;padding:.75rem 1rem;background:var(--brand-soft);color:var(--on-brand-soft);border-radius:.5rem;font-size:.875rem;line-height:1.5}
.withheld p{margin:.25rem 0}"""
DARK_CSS = "  :root{--bar-median:#d5ece9}"


def stat_fmt(value: float, lang: str, dec: int) -> str:
    return fmt(value, lang, dec if dec else (0 if float(value).is_integer() else 1))


def nice_width(span: float, target: int) -> float:
    if span <= 0:
        return 1.0
    mag = 10 ** math.floor(math.log10(span / max(1, target)))
    best = min(((abs(max(1, math.ceil(span / (s * mag))) - target), s * mag) for s in (1, 2, 5, 10)))
    return best[1]


def edges_for(values: list[float], target: int) -> list[float]:
    low, high = min(values), max(values)
    if low == high:
        return [low, low + 1]
    width = nice_width(high - low, target)
    start = math.floor(low / width) * width
    count = math.ceil((high - start) / width) or 1
    while count > MAX_BUCKETS:
        width *= 2
        start = math.floor(low / width) * width
        count = math.ceil((high - start) / width) or 1
    step = round(width, 10)
    return [round(start + i * step, 10) for i in range(count + 1)]


def bucket_of(value: float, edges: list[float]) -> int:
    idx = int(math.floor((value - edges[0]) / (edges[1] - edges[0])))
    return min(max(idx, 0), len(edges) - 2)


def p90(values: list[float]) -> float:
    ordered = sorted(values)
    index = max(0, math.ceil(0.9 * len(ordered)) - 1)
    return ordered[min(index, len(ordered) - 1)]


def load(path: pathlib.Path, measure: str, group: str, drop_missing: bool) -> tuple[list[dict], int]:
    req = [(measure, "--measure-col"), *([(group, "--group-col")] if group else [])]
    rows, _ = static_page.load_rows(path, req, coerce=False)
    empty: list[int] = []
    bad: list[str] = []
    parsed: list[dict] = []
    for i, row in enumerate(rows, 2):
        raw = row.get(measure)
        num_v = tun_core.to_number(raw)
        if num_v is None:
            if raw is None or str(raw).strip() == "":
                empty.append(i)
            else:
                bad.append(f"{path.name}:{i}: {measure} is {str(raw).strip()!r}, which is not a number")
            continue
        parsed.append({"value": float(num_v), "group": str(row.get(group) or "").strip() if group else ""})
    if bad:
        die(bad[0] + ". A row that cannot be read is refused, not skipped.")
    if empty and not drop_missing:
        die(f"{len(empty)} of {len(rows)} rows have no value in {measure!r} (first at line {empty[0]}). Pass --drop-missing to leave them out.")
    if not parsed:
        die(f"no row in {path.name} has a number in {measure!r}")
    return parsed, len(empty)


def main(argv: list[str] | None = None) -> int:
    ap = static_page.parser(__doc__)
    ap.add_argument("--measure-col", required=True)
    ap.add_argument("--group-col", default="")
    ap.add_argument("--buckets", type=int, default=TARGET_BUCKETS)
    ap.add_argument("--min-group", type=int, default=0, metavar="N")
    ap.add_argument("--drop-missing", action="store_true")
    args = ap.parse_args(argv)
    t = i18n.load(STRINGS, args.lang)
    lang = args.lang
    if args.buckets < 1:
        die("--buckets must be at least 1")

    parsed, dropped = load(args.data, args.measure_col, args.group_col, args.drop_missing)
    vals_all = [r["value"] for r in parsed]
    dec = 0 if all(float(v).is_integer() for v in vals_all) else decimals_of(vals_all)
    edges = edges_for(vals_all, min(args.buckets, MAX_BUCKETS))
    b_lbl = lambda idx: f"{fmt(edges[idx], lang, dec)} \u2013 {fmt(edges[idx + 1], lang, dec)}"

    order: list[str] = []
    per: dict[str, list[float]] = {}
    for row in parsed:
        name = row["group"] if args.group_col else ""
        if name not in per:
            per[name] = []
            order.append(name)
        per[name].append(row["value"])
    if len(order) > MAX_GROUPS:
        die(f"{len(order)} groups is more than the {MAX_GROUPS} ceiling.")

    panels, withheld = [], []
    for name in order:
        values = per[name]
        if args.group_col and args.min_group and len(values) < args.min_group:
            withheld.append({"group": name, "n": len(values)})
            continue
        counts = [0] * (len(edges) - 1)
        for v in values:
            counts[bucket_of(v, edges)] += 1
        panels.append({"group": name, "values": values, "counts": counts, "n": len(values),
                       "min": min(values), "max": max(values), "median": statistics.median(values),
                       "mean": statistics.fmean(values), "p90": p90(values)})
    if not panels:
        die(f"every group has fewer than {args.min_group} rows.")
    for p in panels:
        if sum(p["counts"]) != p["n"]:
            die(f"internal: bucket sum {sum(p['counts'])} != {p['n']}.")

    buckets = len(edges) - 1
    bar = (W - LEFT - RIGHT) / buckets
    gap = 2.0 if bar > 12 else 0.5
    height = len(panels) * (HEAD + PLOT_H + EDGE_H + PANEL_GAP) - PANEL_GAP
    svg = [
        f'<svg viewBox="0 0 {W} {height}" role="img" aria-labelledby="ds-t ds-d" preserveAspectRatio="xMinYMin meet">',
        f'<title id="ds-t">{html.escape(t["svg_title"])}: {html.escape(args.measure_col)}</title>',
        f'<desc id="ds-d">{html.escape(i18n.fill(t["svg_desc"], measure=args.measure_col, n=sum(p["n"] for p in panels), buckets=buckets, median=fmt(panels[0]["median"], lang, dec)))}</desc>',
    ]
    for idx_p, p in enumerate(panels):
        y0 = idx_p * (HEAD + PLOT_H + EDGE_H + PANEL_GAP)
        top, base, peak = y0 + HEAD, y0 + HEAD + PLOT_H, max(p["counts"]) or 1
        svg.append(f'<text class="ds-panel" x="0" y="{y0 + TITLE_H - 4}">{html.escape(p["group"] or args.measure_col)}</text>')
        stat_s = i18n.fill(t["shape_line"], n=p["n"], median=stat_fmt(p["median"], lang, dec), mean=stat_fmt(p["mean"], lang, dec), p90=stat_fmt(p["p90"], lang, dec), max=stat_fmt(p["max"], lang, dec))
        svg.append(f'<text class="ds-stat" x="0" y="{y0 + HEAD - 8}">{html.escape(stat_s)}</text>')
        heights = []
        for index, count in enumerate(p["counts"]):
            bh = (PLOT_H - COUNT_ROOM) * count / peak if count else 0.0
            heights.append(bh)
            if count:
                svg.append(f'<rect class="ds-bar" x="{LEFT + index * bar + gap / 2:.1f}" y="{base - bh:.1f}" width="{bar - gap:.1f}" height="{bh:.1f}"><title>{html.escape(b_lbl(index))}: {i18n.group_int(count, lang)}</title></rect>')
        svg.append(f'<line class="ds-base" x1="{LEFT}" y1="{base:.1f}" x2="{W - RIGHT}" y2="{base:.1f}"/>')
        for index, anchor in ((0, "start"), (buckets // 2, "middle"), (buckets, "end")):
            svg.append(f'<text class="ds-edge" x="{LEFT + index * bar:.1f}" y="{base + EDGE_H - 4:.1f}" text-anchor="{anchor}">{html.escape(fmt(edges[index], lang, dec))}</text>')
        bi = bucket_of(p["median"], edges)
        bw = edges[bi + 1] - edges[bi]
        mx = LEFT + (bi + min(max(0.0 if bw == 0 else (p["median"] - edges[bi]) / bw, 0.0), 1.0)) * bar
        svg.append(f'<line class="ds-median" x1="{mx:.1f}" y1="{top:.1f}" x2="{mx:.1f}" y2="{base:.1f}"><title>{html.escape(t["median_label"])}: {html.escape(stat_fmt(p["median"], lang, dec))}</title></line>')
        for index, count in enumerate(p["counts"]):
            if count:
                svg.append(f'<text class="ds-count" x="{LEFT + index * bar + bar / 2:.1f}" y="{base - heights[index] - 5:.1f}" text-anchor="middle">{i18n.group_int(count, lang)}</text>')
    svg.append("</svg>")

    slines = []
    for p in panels:
        where = max(range(buckets), key=lambda i: p["counts"][i])
        share = 100 * p["counts"][where] / p["n"]
        if p["n"] == 1 or p["min"] == p["max"]:
            sent = i18n.fill(t["shape_single"], n=p["n"], value=stat_fmt(p["min"], lang, dec))
        elif share >= CONCENTRATED:
            sent = i18n.fill(t["shape_one"], share=f"{share:.0f}", lo=fmt(edges[where], lang, dec), hi=fmt(edges[where + 1], lang, dec), max=stat_fmt(p["max"], lang, dec))
        else:
            sent = i18n.fill(t["shape_spread"], share=f"{share:.0f}", max=stat_fmt(p["max"], lang, dec))
        if p["median"] and p["mean"] / p["median"] >= SKEW_RATIO:
            sent += " " + i18n.fill(t["shape_skew"], mean=stat_fmt(p["mean"], lang, dec), factor=fmt(p["mean"] / p["median"], lang, 1))
        slines.append(f"<li><strong>{html.escape(p['group'])}</strong> \u2014 {html.escape(sent)}</li>" if p["group"] else f"<li>{html.escape(sent)}</li>")

    wh_html = ""
    if withheld:
        wh_p = "".join(f'<p>{html.escape(i18n.fill(t["withheld_line"], group=w["group"], n=w["n"], min=args.min_group))}</p>' for w in withheld)
        wh_html = f'  <div class="withheld"><h2 id="wh-h">{html.escape(t["withheld_head"])}</h2>{wh_p}</div>'

    thead_cols = [f'<th scope="col">{html.escape(t["col_bucket"])}</th>'] + [
        f'<th scope="col" class="num">{html.escape(p["group"] or t["col_total"])} ({i18n.group_int(p["n"], lang)})</th>' for p in panels
    ]
    if len(panels) > 1:
        thead_cols.append(f'<th scope="col" class="num">{html.escape(t["col_total"])} ({i18n.group_int(sum(p["n"] for p in panels), lang)})</th>')
    trows = []
    for idx in range(buckets):
        cells = [f'<th scope="row">{html.escape(b_lbl(idx))}</th>'] + [f'<td class="num">{i18n.group_int(p["counts"][idx], lang)}</td>' for p in panels]
        if len(panels) > 1:
            cells.append(f'<td class="num">{i18n.group_int(sum(p["counts"][idx] for p in panels), lang)}</td>')
        trows.append("      <tr>" + "".join(cells) + "</tr>")
    foot_cells = [f'<th scope="row">{html.escape(t["row_total"])}</th>'] + [f'<td class="num">{i18n.group_int(p["n"], lang)}</td>' for p in panels]
    if len(panels) > 1:
        foot_cells.append(f'<td class="num">{i18n.group_int(sum(p["n"] for p in panels), lang)}</td>')

    legend = f'<ul class="legend"><li><span class="sw"></span>{html.escape(t["legend_bar"])}</li><li><span class="ln"></span>{html.escape(t["legend_median"])}</li></ul>'
    tbl_html = (
        f'  <h2 id="tbl-h">{html.escape(t["head_table"])}</h2>\n'
        f'  <table aria-labelledby="tbl-h">\n    <caption>{html.escape(t["table_caption"])}</caption>\n'
        f'    <thead><tr>{"".join(thead_cols)}</tr></thead>\n    <tbody>\n' + "\n".join(trows) + "\n    </tbody>\n"
        f'    <tfoot><tr>{"".join(foot_cells)}</tr></tfoot>\n  </table>'
    )
    source_line = i18n.fill(t["source_line"], name=args.source or args.data.name, rows=len(parsed))
    if dropped:
        source_line += " · " + i18n.fill(t["dropped"], n=dropped)
    if not args.source:
        args.source = source_line
    b_note = i18n.fill(t["buckets_note"], buckets=buckets, width=fmt(edges[1] - edges[0], lang, dec))
    parts = [
        static_page.figure_block("\n".join(svg), f"{i18n.fill(t['caption'], measure=args.measure_col)} {t['caption_p90']}", legend_html=legend),
        f'  <h2 id="shape-h">{html.escape(t["head_shape"])}</h2>\n  <ul class="shapes" aria-labelledby="shape-h">' + "".join(slines) + "</ul>",
    ]
    if wh_html:
        parts.append(wh_html)
    parts.append(tbl_html)

    data = static_page.finish_page(
        args, t,
        subtitle=i18n.fill(t["sub_line"], rows=len(parsed), buckets=buckets, lo=fmt(edges[0], lang, dec), hi=fmt(edges[-1], lang, dec)),
        records_line=f"{len(parsed)} rows on the page, {b_note}",
        source_line=source_line,
        main_html="\n".join(parts),
        shape_css=SHAPE_CSS,
        dark_css=DARK_CSS,
        svg_min_width="62.5rem",
        max_width="86rem",
        template_path=TEMPLATE,
    )
    print(f"wrote {args.out} ({len(data) / 1024:.1f} KB, {len(parsed)} cases, {buckets} buckets)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
