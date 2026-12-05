#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build a standalone composition page: what the total is made of, and how the mix moves."""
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
STRINGS = "composition"
MAX_BANDS, MAX_PERIODS, SHARE_DP = 4, 12, 1
W, LEFT, RIGHT, TOP, PLOT_H, NAME_TOP, NAME_LINE, AXIS_H = 1000, 64, 16, 30, 340, 16, 18, 22
BAR_SHARE = 0.62

SHAPE_CSS = """:root{--s1:#1B2A4A;--s2:#2F5D9E;--s3:#6B3FA0;--s4:#8fb3ae;--srest:#dcdcdc;--cs-ink-a:#fff;--cs-ink-b:#0a0a0a}
.cs-grid{stroke:var(--rule);stroke-width:1}
.cs-base{stroke:var(--line);stroke-width:1}
.cs-tick,.cs-axis{fill:var(--muted);font-size:14px}
.cs-total{fill:var(--ink);font-size:14px;font-weight:600}
.cs-period{fill:var(--ink);font-size:14px}
.cs-share{font-size:14px;font-weight:600;fill:var(--cs-ink-a)}
.cs-ink-3,.cs-ink-4,.cs-ink-rest{fill:var(--cs-ink-b)}
.cs-1{fill:var(--s1);background:var(--s1)}
.cs-2{fill:var(--s2);background:var(--s2)}
.cs-3{fill:var(--s3);background:var(--s3)}
.cs-4{fill:var(--s4);background:var(--s4)}
.cs-rest{fill:var(--srest);background:var(--srest)}
.tag{display:inline-block;padding:0 .375rem;border-radius:.25rem;background:var(--brand-soft);color:var(--on-brand-soft);font-size:.875rem;line-height:1.5rem;vertical-align:.0625rem}
.moves{margin:1rem 0 0;padding-left:1.25rem;font-size:.9375rem;line-height:1.5}
.moves li{margin:.25rem 0}
.note{margin:.5rem 0 0;font-size:.875rem;line-height:1.5;color:var(--muted)}
td .lvl{display:block;color:var(--muted)}
tfoot th,tfoot td{font-weight:600;background:var(--brand-soft);color:var(--on-brand-soft);border-bottom:0}
.dot{display:inline-block;width:.75rem;height:.75rem;border-radius:2px;margin-right:.5rem;vertical-align:-.0625rem}
.legend{list-style:none;padding:0;gap:.25rem 1rem;margin:.5rem 0 0}
.legend li{display:flex;align-items:center;gap:.375rem}
.legend .sw{width:1rem;height:.75rem;border-radius:2px;display:inline-block}
.legend .lg-share{font-variant-numeric:tabular-nums;color:var(--ink)}"""
DARK_CSS = "  :root{--s1:#d5ece9;--s2:#8fcfc6;--s3:#3f9a93;--s4:#276b74;--srest:#3b4d5c;--cs-ink-a:#0e1c2e;--cs-ink-b:#eef4f5}"
PRINT_CSS = "  .cs-share{fill:#000}"


def share_text(share: float, lang: str) -> str:
    text = f"{share:.{SHARE_DP}f}"
    return (text.replace(".", ",") if lang == "nb" else text) + "\u00a0%"


def load(path: pathlib.Path, measure: str, cat: str, period: str,
         only: list[str]) -> tuple[dict[str, dict[str, float]], list[str], int]:
    rows, _ = static_page.load_rows(
        path, ((measure, "--measure"), (cat, "--cat"), (period, "--period-col")), coerce=False
    )
    grid: dict[str, dict[str, float]] = {}
    periods: list[str] = []
    bad: list[str] = []
    for i, row in enumerate(rows, 2):
        when = str(row.get(period) or "").strip()
        name = str(row.get(cat) or "").strip()
        raw = row.get(measure)
        number = tun_core.to_number(raw)
        if number is None:
            if raw is None or str(raw).strip() == "":
                continue
            bad.append(f"{path.name}:{i}: {measure} is {str(raw).strip()!r}, which is not a number")
            continue
        if not name:
            bad.append(f"{path.name}:{i}: {cat} is empty, so the figure belongs to nothing")
            continue
        if not when:
            bad.append(f"{path.name}:{i}: {period} is empty, so the figure has no period")
            continue
        if number < 0:
            bad.append(f"{path.name}:{i}: {measure} is {number}, and a negative share cannot be stacked.")
            continue
        if when not in periods:
            periods.append(when)
        grid.setdefault(name, {}).setdefault(when, 0.0)
        grid[name][when] += float(number)
    if bad:
        die(bad[0] + (f" (and {len(bad) - 1} more)" if len(bad) > 1 else ""))
    if only:
        missing = [p for p in only if p not in periods]
        if missing:
            die(f"--period {missing[0]!r} is not a value in {period!r}. Holds: {', '.join(periods)}")
        periods = [p for p in periods if p in only]
    if not periods:
        die(f"no row in {path.name} has a figure")
    if len(periods) > MAX_PERIODS:
        die(f"{len(periods)} periods is more than the {MAX_PERIODS} columns this page can draw.")
    for per in grid.values():
        for when in periods:
            per.setdefault(when, 0.0)
    return grid, periods, len(rows)


def main(argv: list[str] | None = None) -> int:
    ap = static_page.parser(__doc__)
    ap.add_argument("--measure", required=True)
    ap.add_argument("--cat", required=True)
    ap.add_argument("--period-col", required=True)
    ap.add_argument("--period", action="append", default=[], metavar="VALUE")
    ap.add_argument("--top", type=int, default=MAX_BANDS, metavar="N")
    args = ap.parse_args(argv)
    t = i18n.load(STRINGS, args.lang)
    lang = args.lang

    if args.top < 1:
        die("--top must be at least 1")
    if args.top > MAX_BANDS:
        die(f"--top {args.top} is more than the {MAX_BANDS} slots the approved palette has.")

    grid, periods, rows_read = load(args.data, args.measure, args.cat, args.period_col, args.period)
    totals = {w: sum(per[w] for per in grid.values()) for w in periods}
    zeroed = [w for w in periods if totals[w] <= 0]
    if zeroed:
        die(f"{zeroed[0]!r} has no figure at all.")

    names_all = list(grid)
    shares: dict[str, dict[str, int]] = {}
    for when in periods:
        units = largest_remainder([grid[n][when] for n in names_all], totals[when], SHARE_DP)
        shares[when] = dict(zip(names_all, units))
        if sum(shares[when].values()) != 1000:
            die(f"internal: the shares of {when} add to {sum(shares[when].values()) / 10}, not 100,0.")

    sums = {n: sum(per[w] for w in periods) for n, per in grid.items()}
    order = sorted(sums, key=lambda n: (-sums[n], n))
    drawn, rest = order[:args.top], order[args.top:]
    bands: list[dict] = [{"name": n, "value": grid[n], "shares": {w: shares[w][n] for w in periods}, "slot": 0}
                         for n in drawn]
    if rest:
        per = {w: sum(grid[n][w] for n in rest) for w in periods}
        bands.append({"name": i18n.fill(t["rest_name"], n=len(rest)), "value": per, "shares": {}, "slot": 0})
        for when in periods:
            bands[-1]["shares"][when] = 1000 - sum(b["shares"][when] for b in bands[:-1])
    for i, band in enumerate(bands):
        band["slot"] = i + 1 if i < len(drawn) else "rest"
    for when in periods:
        if sum(b["shares"][when] for b in bands) != 1000:
            die(f"internal: the drawn bands of {when} do not add to 100,0.")

    all_vals = [v for per in grid.values() for v in per.values()]
    dec = 0 if all(float(v).is_integer() for v in all_vals) else decimals_of(all_vals)
    height = TOP + PLOT_H + NAME_TOP + NAME_LINE + AXIS_H
    col = (W - LEFT - RIGHT) / len(periods)
    bar = col * BAR_SHARE
    svg = [
        f'<svg viewBox="0 0 {W} {height}" role="img" aria-labelledby="cs-t cs-d" preserveAspectRatio="xMinYMin meet">',
        f'<title id="cs-t">{html.escape(t["svg_title"])}</title>',
        f'<desc id="cs-d">{html.escape(i18n.fill(t["svg_desc"], periods=len(periods), bands=len(bands)))}</desc>',
    ]
    for pct in (0, 25, 50, 75, 100):
        y = TOP + PLOT_H - pct / 100 * PLOT_H
        svg.append(f'<line class="cs-grid" x1="{LEFT}" y1="{y:.1f}" x2="{W - RIGHT}" y2="{y:.1f}"/>')
        svg.append(f'<text class="cs-tick" x="{LEFT - 8}" y="{y + 5:.1f}" text-anchor="end">{pct}\u00a0%</text>')
    for i, when in enumerate(periods):
        x, y = LEFT + i * col + (col - bar) / 2, TOP + PLOT_H
        for band in bands:
            u = band["shares"][when]
            if not u:
                continue
            h = u / 1000 * PLOT_H
            y -= h
            btitle = i18n.fill(t["band_title"], name=band["name"], period=when, share=share_text(u / 10, lang), value=fmt(band["value"][when], lang, dec))
            svg.append(f'<rect class="cs-band cs-{band["slot"]}" x="{x:.1f}" y="{y:.1f}" width="{bar:.1f}" height="{h:.1f}"><title>{html.escape(btitle)}</title></rect>')
            if h >= 26:
                svg.append(f'<text class="cs-share cs-ink-{band["slot"]}" x="{x + bar / 2:.1f}" y="{y + h / 2 + 5:.1f}" text-anchor="middle">{html.escape(share_text(u / 10, lang))}</text>')
        svg.append(f'<text class="cs-total" x="{x + bar / 2:.1f}" y="{TOP - 10:.1f}" text-anchor="middle">{html.escape(fmt(totals[when], lang, dec))}</text>')
        svg.append(f'<text class="cs-period" x="{x + bar / 2:.1f}" y="{TOP + PLOT_H + NAME_TOP + NAME_LINE - 4:.1f}" text-anchor="middle">{html.escape(when)}</text>')
    base = TOP + PLOT_H
    svg.append(f'<line class="cs-base" x1="{LEFT}" y1="{base}" x2="{W - RIGHT}" y2="{base}"/>')
    svg.append(f'<text class="cs-axis" x="{LEFT}" y="{base + NAME_TOP + NAME_LINE + 14}">{html.escape(t["axis_note"])}</text>')
    svg.append("</svg>")

    if len(periods) < 2:
        moves = [f'<li>{html.escape(t["move_single"])}</li>']
    else:
        first, last = periods[0], periods[-1]
        moves = []
        for band in bands:
            before, after = band["shares"][first] / 10, band["shares"][last] / 10
            vb, va = band["value"][first], band["value"][last]
            if abs(after - before) >= 0.5 and (after > before) != (va > vb):
                key = "move_share_up" if after > before else "move_share_down"
                moves.append("<li>" + html.escape(i18n.fill(
                    t[key], name=band["name"], sharebefore=share_text(before, lang), shareafter=share_text(after, lang),
                    valuebefore=fmt(vb, lang, 0), valueafter=fmt(va, lang, 0))) + "</li>")
        if not moves:
            moves = [f'<li>{html.escape(t["move_none"])}</li>']

    table_bands = [b for b in bands if not (rest and b is bands[-1])] + [
        {"name": n, "value": grid[n], "shares": {w: shares[w][n] for w in periods}, "slot": "rest"} for n in rest
    ]
    trows = []
    for i, band in enumerate(table_bands):
        sw = f'cs-{band["slot"]}' if i < len(drawn) else "cs-rest"
        tag = "" if i < len(drawn) or not drawn else f' <span class="tag">{html.escape(t["in_rest"])}</span>'
        cells = "".join(f'<td class="num">{share_text(band["shares"][w] / 10, lang)}<span class="lvl">{fmt(band["value"][w], lang, dec)}</span></td>' for w in periods)
        trows.append(f'      <tr><th scope="row"><span class="dot {sw}" aria-hidden="true"></span>{html.escape(band["name"])}{tag}</th>{cells}</tr>')
    tot_cells = "".join(f'<td class="num">{html.escape(share_text(100.0, lang))}<span class="lvl">{fmt(totals[w], lang, dec)}</span></td>' for w in periods)
    thead = f'<th scope="col">{html.escape(t["col_cat"])}</th>' + "".join(f'<th scope="col" class="num">{html.escape(w)}</th>' for w in periods)
    legend = '<ul class="legend">' + "".join(
        f'<li><span class="sw cs-{b["slot"]}"></span>{html.escape(b["name"])} <span class="lg-share">{html.escape(share_text(b["shares"][periods[-1]] / 10, lang))}</span></li>'
        for b in bands
    ) + "</ul>"
    rest_note = f'  <p class="note">{html.escape(i18n.fill(t["rest_note"], n=len(rest), drawn=len(drawn)))}</p>' if rest else ""
    tbl_html = (
        f'  <h2 id="tbl-h">{html.escape(t["head_table"])}</h2>\n'
        f'  <table aria-labelledby="tbl-h">\n    <caption>{html.escape(t["table_caption"])}</caption>\n'
        f'    <thead><tr>{thead}</tr></thead>\n    <tbody>\n' + "\n".join(trows) + "\n    </tbody>\n"
        f'    <tfoot><tr><th scope="row">{html.escape(t["row_total"])}</th>{tot_cells}</tr></tfoot>\n  </table>'
    )
    main_html = "\n".join([
        static_page.figure_block("\n".join(svg), f"{i18n.fill(t['caption'], measure=args.measure, cat=args.cat)} {t['caption_rounding']}", legend_html=legend),
        f'  <h2 id="moves-h">{html.escape(t["head_moves"])}</h2>\n  <ul class="moves" aria-labelledby="moves-h">' + "".join(moves) + "</ul>",
        rest_note,
        tbl_html,
    ])
    source_line = i18n.fill(t["source_line"], name=args.source or args.data.name, rows=rows_read)
    if not args.source:
        args.source = source_line
    data = static_page.finish_page(
        args, t,
        subtitle=i18n.fill(t["sub_line"], measure=args.measure, cat=args.cat, periods=len(periods), bands=len(bands), first=periods[0], last=periods[-1]),
        records_line=f"{rows_read} source rows, every one of them read",
        source_line=source_line,
        main_html=main_html,
        shape_css=SHAPE_CSS,
        dark_css=DARK_CSS,
        print_css=PRINT_CSS,
        svg_min_width="62.5rem",
        max_width="86rem",
        template_path=TEMPLATE,
    )
    print(f"periods       : {len(periods)} ({periods[0]} -> {periods[-1]}), wrote {args.out} ({len(data) / 1024:.1f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
