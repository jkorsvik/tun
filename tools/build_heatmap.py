#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build a standalone heatmap: one number per row-and-column cell, drawn as a shade."""
from __future__ import annotations

import html
import pathlib
import sys
from decimal import Decimal, ROUND_HALF_UP

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import i18n  # noqa: E402
import static_page  # noqa: E402
import tun_core  # noqa: E402
from static_page import ink_on, mix_hex  # noqa: E402
from tun_core import NOT_STATED, die  # noqa: E402

TEMPLATE = ROOT / "templates" / "static-page.html"
STRINGS = "heatmap"
W, LEFT, RIGHT, TOP, ROW_H, CHAR_W = 1000, 16, 16, 30, 34, 7.4
MIN_CELL, MIN_LABEL, MAX_LABEL, MAX_COLS, MAX_ROWS, BINS = 46, 60, 240, 12, 60, 5
AGG_KEYS = {"sum": "agg_sum", "mean": "agg_mean", "count": "agg_count"}
TOTAL_KEYS = {"sum": "col_total_sum", "mean": "col_total_mean", "count": "col_total_count"}
RAMP_T = (0.12, 0.32, 0.55, 0.78, 1.00)
RAMP = [mix_hex("#ffffff", "#2f5d9e", f) for f in RAMP_T]
RAMP_DARK = [mix_hex("#0e1c2e", "#7fd4c8", f) for f in RAMP_T]

BASE_CSS = """:root{--hatch-1:#f2f2f2;--hatch-2:#c8c8c8}
.hm-chead{fill:var(--muted);font-size:14px;font-weight:600}
.hm-rname{fill:var(--ink);font-size:14px}
.hm-val{font-size:14px;font-weight:600;font-variant-numeric:tabular-nums}
.hm-box{stroke:var(--panel);stroke-width:2}
#hm-none .hatch-bg{fill:var(--hatch-1)}
#hm-none .hatch-line{stroke:var(--hatch-2)}
.hm-none .hm-val{fill:var(--ink)}
.legend{list-style:none;padding:0}
.legend li{display:flex;align-items:center;gap:.5rem;font-size:.875rem;line-height:1.5}
.legend .sw{display:inline-block;width:1.5rem;height:1rem;border:1px solid var(--line);border-radius:.1875rem}
.legend .sw-none{background:repeating-linear-gradient(45deg,var(--hatch-1) 0 .1875rem,var(--hatch-2) .1875rem .375rem)}
.legend .rg{font-variant-numeric:tabular-nums;color:var(--ink)}
.legend-note{margin:.5rem 0 0;font-size:.875rem;line-height:1.5;color:var(--muted)}
.meta{margin:0;padding-left:1.25rem;font-size:.875rem;line-height:1.5;color:var(--muted)}
.meta li{margin:.25rem 0}
td.tot,th.tot{font-weight:600}
tfoot th,tfoot td{font-weight:600;background:var(--brand-soft);color:var(--on-brand-soft);border-bottom:0}"""
DARK_CSS = "  :root:not([data-theme]){--hatch-1:#1d4a52;--hatch-2:#5f9aa8}"
PRINT_CSS = "  .meta{color:#000}"


def ink_for(fill_hex: str) -> str:
    return ink_on(fill_hex, "#0a0a0a", "#ffffff")


def _round(value: float, decimals: int) -> float:
    return float(Decimal(str(value)).quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP))


def fmt(value: float, lang: str, decimals: int = 0) -> str:
    rounded = Decimal(str(value)).quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)
    text = f"{rounded:,.{decimals}f}"
    return text.replace(",", "\u00a0").replace(".", ",") if lang == "nb" else text.replace(",", "\u2009")


def load(path: pathlib.Path, row_col: str, col_col: str, measure: str | None, agg: str) -> tuple[dict, int, int]:
    req = [(row_col, "--row"), (col_col, "--col"), *(([(measure, "--measure")]) if measure else [])]
    rows, _ = static_page.load_rows(path, req, coerce=False)
    total: dict[tuple[str, str], float] = {}
    counted: dict[tuple[str, str], int] = {}
    combined = skipped = 0
    for idx, row in enumerate(rows, 2):
        kr, kc = str(row.get(row_col) or "").strip(), str(row.get(col_col) or "").strip()
        if not kr or not kc:
            skipped += 1
            continue
        key = (kr, kc)
        combined += key in total
        val = 0.0
        if measure is not None:
            num = tun_core.to_number(row.get(measure))
            if num is None:
                die(f"{measure!r} must hold numbers, and row {idx} holds {row.get(measure)!r}.")
            val = float(num)
        total[key] = total.get(key, 0.0) + val
        counted[key] = counted.get(key, 0) + 1
    if not total:
        die(f"no row in {path.name} has both {row_col!r} and {col_col!r} filled in.")
    cells = {k: float(counted[k]) if agg == "count" else (s / counted[k] if agg == "mean" else s)
             for k, s in total.items()}
    return cells, combined, skipped


def scale_of(cells: dict, clamp: float | None, decimals: int) -> list[dict]:
    values = sorted(cells.values())
    low = _round(values[0], decimals)
    high = _round(max(values[-1], 0.0), decimals)
    top = _round(clamp, decimals) if clamp is not None else high
    if clamp is not None and top <= low:
        die(f"--clamp {fmt(clamp, 'nb', decimals)} is not above the lowest value ({fmt(low, 'nb', decimals)}).")
    if top <= low:
        return [{"low": low, "high": low, "band": BINS - 1, "fill": RAMP[-1], "dark": RAMP_DARK[-1],
                 "ink": ink_for(RAMP[-1]), "dark_ink": ink_for(RAMP_DARK[-1])}]
    width = (top - low) / BINS
    edges = [_round(low + i * width, decimals) for i in range(BINS + 1)]
    edges[-1] = top
    if len(set(edges)) < BINS + 1:
        die(f"the values run from {fmt(low, 'nb', decimals)} to {fmt(top, 'nb', decimals)}, too narrow for {BINS} bands.")
    return [{"low": edges[i], "high": edges[i + 1], "band": i, "fill": RAMP[i], "dark": RAMP_DARK[i],
             "ink": ink_for(RAMP[i]), "dark_ink": ink_for(RAMP_DARK[i])} for i in range(BINS)]


def order_of(wanted: list[str], present: list[str], flag: str, column: str) -> list[str]:
    unknown = [n for n in wanted if n not in present]
    if unknown:
        die(f"{flag} names {unknown[0]!r}, which is not a value in {column!r}.")
    absent = [n for n in present if n not in wanted]
    if absent:
        die(f"{flag} does not name {len(absent)} value(s) the data holds, starting with {absent[0]!r}.")
    return wanted


def ramp_css(bins: list[dict]) -> str:
    rule = lambda n, fill, ink, ind="": f"{ind}.hm-b{n}{{fill:{fill}}}\n{ind}.hm-b{n} .hm-val{{fill:{ink}}}\n{ind}.sw.hm-b{n}{{background:{fill}}}"
    light = "\n".join(rule(b["band"], b["fill"], b["ink"]) for b in bins)
    dark = "\n".join(rule(b["band"], b["dark"], b["dark_ink"], "  ") for b in bins)
    return f"{light}\n@media screen and (prefers-color-scheme: dark){{\n{dark}\n}}"


def summary_of(values: list[float], agg: str) -> float:
    if not values:
        return 0.0
    return sum(values) / len(values) if agg == "mean" else sum(values)


def main(argv: list[str] | None = None) -> int:
    ap = static_page.parser(__doc__)
    ap.add_argument("--row", required=True)
    ap.add_argument("--col", required=True)
    ap.add_argument("--measure", default=None)
    ap.add_argument("--agg", choices=("sum", "mean", "count"), default="sum")
    ap.add_argument("--row-order", default="", metavar="A,B,C")
    ap.add_argument("--col-order", default="", metavar="X,Y,Z")
    ap.add_argument("--clamp", type=float, default=None, metavar="TOP")
    ap.add_argument("--decimals", type=int, default=0, choices=range(0, 4))
    args = ap.parse_args(argv)
    t = i18n.load(STRINGS, args.lang)
    lang = args.lang

    if args.agg != "count" and not args.measure:
        die("--measure is required: Pass the numeric column, or --agg count.")
    cells, combined, skipped = load(args.data, args.row, args.col, args.measure, args.agg)
    neg = next((f"{r} / {c}" for (r, c), v in cells.items() if v < 0), None)
    if neg:
        die(f"the cell {neg} holds a negative value.")

    row_names = sorted({r for r, _ in cells})
    col_names = sorted({c for _, c in cells})
    if args.row_order:
        row_names = order_of([n.strip() for n in args.row_order.split(",") if n.strip()], row_names, "--row-order", args.row)
    if args.col_order:
        col_names = order_of([n.strip() for n in args.col_order.split(",") if n.strip()], col_names, "--col-order", args.col)
    if len(col_names) > MAX_COLS:
        die(f"the data has {len(col_names)} columns; this page draws at most {MAX_COLS}.")
    if len(row_names) > MAX_ROWS:
        die(f"the data has {len(row_names)} rows; this page draws at most {MAX_ROWS}.")

    rows = []
    for name in row_names:
        values = {c: cells[(name, c)] for c in col_names if (name, c) in cells}
        rows.append({"name": name, "values": values, "total": summary_of(list(values.values()), args.agg)})
    if not args.row_order:
        rows.sort(key=lambda r: (-r["total"], r["name"]))
    all_vals = [v for r in rows for v in r["values"].values()]
    grand = summary_of(all_vals, args.agg)
    missing = len(rows) * len(col_names) - sum(len(r["values"]) for r in rows)

    bins = scale_of(cells, args.clamp, args.decimals)
    clamped = 0 if args.clamp is None else sum(1 for v in cells.values() if v > args.clamp)
    figures = [fmt(v, lang, args.decimals) for v in cells.values()]

    label_w = max(min(max((len(r["name"]) for r in rows), default=1) * CHAR_W + 10, MAX_LABEL), MIN_LABEL)
    cell_w = (W - LEFT - RIGHT - label_w) / len(col_names)
    wanted = max((len(txt) for txt in figures), default=1) * CHAR_W + 8
    if cell_w < max(MIN_CELL, wanted):
        die(f"{len(col_names)} columns need {max(MIN_CELL, wanted):.0f} units each; draw at most {min(MAX_COLS, int((W - LEFT - RIGHT - label_w) // max(MIN_CELL, wanted)))}.")
    if max((len(n) for n in col_names), default=1) * CHAR_W + 8 > cell_w:
        die("Shorten the column names, or draw fewer columns on one page.")

    height = TOP + len(rows) * ROW_H + 4
    svg = [
        f'<svg viewBox="0 0 {W} {height:.0f}" role="img" aria-labelledby="hm-t hm-d" preserveAspectRatio="xMinYMin meet">',
        f'<title id="hm-t">{html.escape(t["svg_title"])}</title>',
        f'<desc id="hm-d">{html.escape(i18n.fill(t["svg_desc"], rows=len(rows), cols=len(col_names)))}</desc>',
        '<defs><pattern id="hm-none" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
        '<rect class="hatch-bg" width="8" height="8"/><line class="hatch-line" x1="0" y1="0" x2="0" y2="8" stroke-width="3"/></pattern></defs>',
    ]
    for j, cname in enumerate(col_names):
        svg.append(f'<text class="hm-chead" x="{LEFT + label_w + j * cell_w + cell_w / 2:.1f}" y="{TOP - 12}" text-anchor="middle">{html.escape(cname)}</text>')
    for i, row in enumerate(rows):
        y = TOP + i * ROW_H
        svg.append(f'<text class="hm-rname" x="{LEFT}" y="{y + ROW_H / 2 + 5:.1f}">{html.escape(row["name"])}</text>')
        for j, cname in enumerate(col_names):
            x, val = LEFT + label_w + j * cell_w, row["values"].get(cname)
            if val is None:
                css, fill, txt, ttl = " hm-none", ' fill="url(#hm-none)"', t["dash"], i18n.fill(t["cell_missing"], row=row["name"], col=cname)
            else:
                bi = next((k for k, b in enumerate(bins[:-1]) if val < b["high"]), len(bins) - 1)
                css, fill, txt = f" hm-b{bins[bi]['band']}", "", fmt(val, lang, args.decimals)
                ttl = i18n.fill(t["cell_title"], row=row["name"], col=cname, value=txt)
            svg.append(
                f'<g class="hm-cell{css}"><title>{html.escape(ttl)}</title>'
                f'<rect class="hm-box" x="{x:.1f}" y="{y + 1}" width="{cell_w - 2:.1f}" height="{ROW_H - 2}"{fill}/>'
                f'<text class="hm-val" x="{x + cell_w / 2:.1f}" y="{y + ROW_H / 2 + 5:.1f}" text-anchor="middle">{html.escape(txt)}</text></g>'
            )
    svg.append("</svg>")

    leg_items = []
    for i, b in enumerate(bins):
        rng = (fmt(b["low"], lang, args.decimals) if len(bins) == 1
               else "\u2265\u00a0" + fmt(b["low"], lang, args.decimals) if i == len(bins) - 1
               else f'{fmt(b["low"], lang, args.decimals)}\u2013{fmt(b["high"], lang, args.decimals)}')
        leg_items.append(f'<li><span class="sw hm-b{b["band"]}" aria-hidden="true"></span><span class="rg">{html.escape(rng)}</span></li>')
    leg_items.append(f'<li><span class="sw sw-none" aria-hidden="true"></span><span class="rg">{html.escape(t["legend_missing"])}</span></li>')
    clamp_note = f'\n  <p class="legend-note">{html.escape(i18n.fill(t["legend_clamped"], n=clamped))}</p>' if clamped else ""
    legend_block = f'  <h2 id="lg-h">{html.escape(t["legend_head"])}</h2>\n  <ul class="legend" aria-labelledby="lg-h">\n    ' + "\n    ".join(leg_items) + "\n  </ul>" + clamp_note

    highest = max(cells.values())
    winners = [(r, c) for (r, c), v in cells.items() if v == highest]
    if len(winners) > 1:
        lead = i18n.fill(t["extreme_tie"], n=len(winners), value=fmt(highest, lang, args.decimals),
                         names=", ".join(f"{r} / {c}" for r, c in winners[:3]))
    elif args.agg == "mean":
        lead = i18n.fill(t["extreme_line_mean"], row=winners[0][0], col=winners[0][1],
                         val=fmt(highest, lang, args.decimals),
                         grand=fmt(grand, lang, args.decimals))
    else:
        lead = i18n.fill(t["extreme_line"], row=winners[0][0], col=winners[0][1],
                         value=fmt(highest, lang, args.decimals),
                         share=fmt((highest / grand * 100) if grand else 0.0, lang, 1) + "\u00a0%")

    notes = [*([t["note_mean"]] if args.agg == "mean" else []),
             t["note_order_rows"] if args.row_order else t["note_sorted_rows"],
             *([] if args.col_order else [t["note_sorted_cols"]]),
             *([i18n.fill(t["note_missing"], missing=missing, all=len(rows) * len(col_names))] if missing else []),
             *([t["note_flat"]] if len(bins) == 1 else []),
             i18n.fill(t["note_scale"], low=fmt(bins[0]["low"], lang, args.decimals), high=fmt(bins[-1]["high"], lang, args.decimals))
             if args.clamp is None else i18n.fill(t["note_scale_clamped"], low=fmt(bins[0]["low"], lang, args.decimals), high=fmt(args.clamp, lang, args.decimals))]

    tot_lbl = t[TOTAL_KEYS[args.agg]]
    trows = [
        f'<tr><th scope="row">{html.escape(r["name"])}</th>'
        + "".join(f'<td class="num">{html.escape(t["dash"] if r["values"].get(c) is None else fmt(r["values"][c], lang, args.decimals))}</td>' for c in col_names)
        + f'<td class="num tot">{html.escape(fmt(r["total"], lang, args.decimals))}</td></tr>'
        for r in rows
    ]
    foot_row = (f'<tr><th scope="row">{html.escape(tot_lbl)}</th>'
                + "".join(f'<td class="num">{html.escape(fmt(summary_of([r["values"][c] for r in rows if c in r["values"]], args.agg), lang, args.decimals))}</td>' for c in col_names)
                + f'<td class="num">{html.escape(fmt(grand, lang, args.decimals))}</td></tr>')
    tbl = static_page.table_section(
        t["head_table"],
        [(t["col_row"], False), *((c, True) for c in col_names), (tot_lbl, True)],
        trows, caption=t["table_caption"],
    ).removesuffix("\n  </table>") + f"\n    <tfoot>\n      {foot_row}\n    </tfoot>\n  </table>"

    cap_txt = f'{i18n.fill(t["caption"], measure=args.measure or args.row)} {t["caption_scale"]}'
    main_html = "\n".join([
        static_page.figure_block("\n".join(svg), cap_txt),
        legend_block,
        f'  <p class="summary">{html.escape(lead)}</p>',
        f'  <h2 id="how-h">{html.escape(t["head_notes"])}</h2>\n  <ul class="meta" aria-labelledby="how-h">'
        + "".join(f"<li>{html.escape(n)}</li>" for n in notes) + "</ul>",
        tbl,
    ])
    source_line = i18n.fill(t["source_line"], name=args.source or args.data.name, cells=len(cells))
    if combined:
        source_line += " · " + i18n.fill(t["duplicates"], n=combined)
    if skipped:
        source_line += " · " + i18n.fill(t["skipped"], n=skipped)

    data = static_page.finish_page(
        args, t,
        subtitle=i18n.fill(t["sub_line"], rows=len(rows), cols=len(col_names), measure=args.measure or args.row, agg=t[AGG_KEYS[args.agg]]),
        records_line=f"{len(cells)} cells with a value",
        source_line=source_line,
        main_html=main_html,
        shape_css=BASE_CSS + "\n" + ramp_css(bins),
        dark_css=DARK_CSS,
        print_css=PRINT_CSS,
        svg_min_width="62.5rem",
        max_width="86rem",
        template_path=TEMPLATE,
    )
    print(f"cells         : {len(cells)} of {len(rows) * len(col_names)} ({missing} with no data)")
    print(f"wrote {args.out} ({len(data) / 1024:.1f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
