#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build a standalone waterfall: the steps that add up to the change."""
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
from tun_core import NOT_STATED, die  # noqa: E402

TEMPLATE = ROOT / "templates" / "static-page.html"
STRINGS = "waterfall"
FLAT_EPSILON, MAX_DRAWN, MAX_COLUMNS, MAX_TABLE, HEADROOM = 0.005, 6, 9, 200, 0.06
W, LEFT, RIGHT, TOP, PLOT_H = 1000, 118, 12, 34, 320
NAME_TOP, NAME_LINE, NAME_LINES, NAME_MIN, AXIS_H, BAR_SHARE = 18, 15, 2, 8, 22, 0.58

SHAPE_CSS = """:root{--wf-total:#1B2A4A}
.wf-grid{stroke:var(--rule);stroke-width:1}
.wf-base{stroke:var(--line);stroke-width:1}
.wf-link{stroke:var(--muted);stroke-width:1;stroke-dasharray:2 3}
.wf-tick,.wf-axis{fill:var(--muted);font-size:14px}
.wf-name{fill:var(--ink);font-size:14px}
.wf-num{fill:var(--ink);font-size:14px;font-weight:600}
.wf-level{stroke:var(--wf-total);stroke-width:5}
.wf-step{fill:var(--brand)}
.wf-good{fill:var(--ok)}
.wf-bad{fill:var(--bad)}
.identity{margin:1rem 0 0;padding:.75rem 1rem;background:var(--brand-soft);color:var(--on-brand-soft);border-radius:.5rem;font-size:.9375rem;line-height:1.5}
.identity strong{font-variant-numeric:tabular-nums}
.note{margin:.5rem 0 0;font-size:.875rem;line-height:1.5;color:var(--muted)}
td.delta{white-space:nowrap}
tfoot th,tfoot td{font-weight:600;background:var(--brand-soft);color:var(--on-brand-soft);border-bottom:0}
.tag{display:inline-block;padding:0 .375rem;border-radius:.25rem;background:var(--brand-soft);color:var(--on-brand-soft);font-size:.875rem;line-height:1.5rem;vertical-align:.0625rem}
.tag-quiet{background:transparent;color:var(--muted);border:1px solid var(--line)}
.sw-total{width:1rem;height:0;border-top:5px solid var(--wf-total);display:inline-block}
.sw-step{width:1rem;height:.75rem;border-radius:2px;background:var(--brand);display:inline-block}
.ln{width:1rem;height:0;border-top:1px dashed var(--muted);display:inline-block}"""
DARK_CSS = "  :root:not([data-theme]){--wf-total:#d5ece9}"


def fmt(value: float, lang: str, dec: int) -> str:
    txt = f"{abs(value):,.{dec}f}"
    txt = txt.replace(",", "\u00a0").replace(".", ",") if lang == "nb" else txt.replace(",", "\u2009")
    return ("\u2212" if value < 0 else "") + txt


def signed(value: float, lang: str, dec: int) -> str:
    return fmt(0.0, lang, dec) if abs(value) < FLAT_EPSILON else ("+" if value > 0 else "\u2212") + fmt(abs(value), lang, dec)


def pct(value: float, base: float) -> str | None:
    return None if not base else f"{value / base * 100:+.1f} %".replace(".", ",")


def tone_of(step: dict, meaning: str) -> str:
    if meaning == "none":
        return "step"
    return "good" if ((step["delta"] > 0) if meaning == "up" else (step["delta"] < 0)) else "bad"


def load(path: pathlib.Path, measure: str, dim: str, period_col: str,
         want_from: str, want_to: str) -> tuple[list[dict], str, str, int]:
    rows, _ = static_page.load_rows(path, ((measure, "--measure"), (dim, "--dim"), (period_col, "--period-col")), coerce=False)
    seen: list[str] = []
    parsed: list[dict] = []
    bad: list[str] = []
    for i, row in enumerate(rows, 2):
        period = str(row.get(period_col) or "").strip()
        if period and period not in seen:
            seen.append(period)
        raw = row.get(measure)
        number = tun_core.to_number(raw)
        if number is None:
            if raw is None or str(raw).strip() == "":
                continue
            bad.append(f"{path.name}:{i}: {measure} is {str(raw).strip()!r}, which is not a number")
            continue
        name = str(row.get(dim) or "").strip()
        if not name:
            bad.append(f"{path.name}:{i}: {dim} is empty, so the row has no contributor")
            continue
        parsed.append({"period": period, "name": name, "value": float(number)})
    if bad:
        die(bad[0] + (f" (and {len(bad) - 1} more)" if len(bad) > 1 else ""))

    if want_from or want_to:
        for label, wanted in (("--from", want_from), ("--to", want_to)):
            if wanted and wanted not in seen:
                die(f"{label} {wanted!r} is not a value in {period_col!r}.")
        if not (want_from and want_to):
            die("pass both --from and --to, or neither.")
        if want_from == want_to:
            die("--from and --to are the same period.")
        before, after = want_from, want_to
    else:
        if len(seen) != 2:
            die(f"{period_col!r} holds {len(seen)} periods; pass --from and --to.")
        before, after = seen[0], seen[1]

    kept = [r for r in parsed if r["period"] in (before, after)]
    if not kept:
        die(f"no row in {path.name} has a figure in {before!r} or {after!r}")
    return kept, before, after, len(parsed) - len(kept)


def bridge(kept: list[dict], before: str, after: str) -> tuple[list[dict], float, float]:
    sums: dict[tuple[str, str], float] = {}
    for r in kept:
        sums[(r["name"], r["period"])] = sums.get((r["name"], r["period"]), 0.0) + r["value"]
    opening = sum(v for (_, p), v in sums.items() if p == before)
    closing = sum(v for (_, p), v in sums.items() if p == after)
    steps = []
    for name in sorted({r["name"] for r in kept}):
        frm, to = sums.get((name, before)), sums.get((name, after))
        if frm is None:
            state, delta = "new", to
        elif to is None:
            state, delta = "gone", -frm
        else:
            delta = to - frm
            state = "flat" if abs(delta) < FLAT_EPSILON else ("up" if delta > 0 else "down")
        steps.append({"name": name, "frm": frm, "to": to, "delta": delta, "state": state, "base": opening})
    steps.sort(key=lambda s: (-abs(s["delta"]), s["name"]))
    return steps, opening, closing


def wrap(name: str, chars: int) -> list[str]:
    budget = max(NAME_MIN, chars)
    if len(name) <= budget:
        return [name]
    out, cur = [], ""
    for w in name.split():
        cand = f"{cur} {w}".strip()
        if len(cand) <= budget or not cur:
            cur = cand
        else:
            out.append(cur)
            cur = w
    out.append(cur)
    return [ln if len(ln) <= budget else ln[:budget - 1].rstrip(" -") + "\u2026" for ln in out[:NAME_LINES]]


def draw(columns: list[dict], low: float, high: float, caption: dict, lang: str, dec: int) -> str:
    plot = W - LEFT - RIGHT
    height = TOP + PLOT_H + NAME_TOP + NAME_LINE * NAME_LINES + AXIS_H
    col = plot / len(columns)
    bar = col * BAR_SHARE
    y_of = lambda lvl: TOP + PLOT_H - (lvl - low) / (high - low) * PLOT_H

    span = high - low
    raw = span / 4
    mag = 10 ** math.floor(math.log10(raw)) if raw > 0 else 1.0
    step = next((m * mag for m in (1, 2, 5, 10) if m * mag >= raw), raw)
    tval = math.ceil(low / step) * step
    ticks = []
    while span > 0 and tval <= high and len(ticks) < 6:
        ticks.append(round(tval, 10))
        tval += step

    parts = [
        f'<svg viewBox="0 0 {W} {height}" role="img" aria-labelledby="wf-t wf-d" preserveAspectRatio="xMinYMin meet">',
        f'<title id="wf-t">{html.escape(caption["title"])}</title>',
        f'<desc id="wf-d">{html.escape(caption["desc"])}</desc>',
    ]
    for tk in ticks:
        y = y_of(tk)
        parts.append(f'<line class="wf-grid" x1="{LEFT}" y1="{y:.1f}" x2="{W - RIGHT}" y2="{y:.1f}"/>')
        parts.append(f'<text class="wf-tick" x="{LEFT - 8}" y="{y + 5:.1f}" text-anchor="end">{html.escape(fmt(tk, lang, dec))}</text>')
    for i in range(len(columns) - 1):
        if columns[i]["kind"] == "step":
            y = y_of(columns[i]["after"])
            parts.append(f'<line class="wf-link" x1="{LEFT + i * col + (col - bar) / 2 + bar:.1f}" y1="{y:.1f}" '
                         f'x2="{LEFT + (i + 1) * col + (col - bar) / 2:.1f}" y2="{y:.1f}"/>')

    chars = int(col / 7.4)
    for i, c in enumerate(columns):
        x = LEFT + i * col + (col - bar) / 2
        top, bottom = y_of(max(c["before"], c["after"])), y_of(min(c["before"], c["after"]))
        if c["kind"] == "total":
            y = y_of(c["value"])
            parts.append(f'<line class="wf-level" x1="{x - bar / 2:.1f}" y1="{y:.1f}" x2="{x + bar * 1.5:.1f}" y2="{y:.1f}"><title>{html.escape(c["label"])}</title></line>')
            label_y = y - 10
        else:
            tone = "" if c["tone"] == "step" else f' wf-{c["tone"]}'
            parts.append(f'<rect class="wf-step{tone}" x="{x:.1f}" y="{top:.1f}" width="{bar:.1f}" height="{max(bottom - top, 2.0):.1f}"><title>{html.escape(c["label"])}</title></rect>')
            label_y = top - 10
        parts.append(f'<text class="wf-num" x="{x + bar / 2:.1f}" y="{label_y:.1f}" text-anchor="middle">{html.escape(c["printed"])}</text>')
        lines = wrap(c["name"], chars)
        for n, ln in enumerate(lines):
            parts.append(f'<text class="wf-name" x="{x + bar / 2:.1f}" y="{TOP + PLOT_H + NAME_TOP + NAME_LINE * (n + 1):.1f}" text-anchor="middle">{html.escape(ln)}</text>')

    base = TOP + PLOT_H
    parts.append(f'<line class="wf-base" x1="{LEFT}" y1="{base}" x2="{W - RIGHT}" y2="{base}"/>')
    parts.append(f'<text class="wf-axis" x="{LEFT}" y="{base + NAME_TOP + NAME_LINE * NAME_LINES + 14:.1f}">{html.escape(caption["axis"])}</text>')
    parts.append("</svg>")
    return "\n".join(parts)


def main(argv: list[str] | None = None) -> int:
    ap = static_page.parser(__doc__)
    ap.add_argument("--measure", required=True)
    ap.add_argument("--dim", required=True)
    ap.add_argument("--period-col", required=True)
    ap.add_argument("--from", dest="from_", default="")
    ap.add_argument("--to", dest="to_", default="")
    ap.add_argument("--top", type=int, default=MAX_DRAWN, metavar="N")
    ap.add_argument("--meaning", choices=("none", "up", "down"), default="none")
    args = ap.parse_args(argv)
    t = i18n.load(STRINGS, args.lang)
    lang = args.lang

    if args.top < 1:
        die("--top must be at least 1")
    drawn = min(args.top, MAX_COLUMNS - 2)
    kept, before, after, dropped = load(args.data, args.measure, args.dim, args.period_col, args.from_, args.to_)
    steps, opening, closing = bridge(kept, before, after)
    moved = [s for s in steps if abs(s["delta"]) >= FLAT_EPSILON]
    top, rest = moved[:drawn], (moved[drawn:] if len(moved) > drawn else [])
    change = closing - opening

    columns = [{"kind": "total", "value": opening, "name": t["open_name"], "printed": fmt(opening, lang, 0),
                "label": i18n.fill(t["open_title"], value=fmt(opening, lang, 0))}]
    for s in top:
        columns.append({"kind": "step", "delta": s["delta"], "name": s["name"], "printed": signed(s["delta"], lang, 0),
                        "tone": tone_of(s, args.meaning), "label": i18n.fill(t["step_title"], name=s["name"], delta=signed(s["delta"], lang, 0))})
    if rest:
        net = sum(s["delta"] for s in rest)
        columns.append({"kind": "step", "delta": net, "name": i18n.fill(t["other_name"], n=len(rest)),
                        "printed": signed(net, lang, 0), "tone": tone_of({"delta": net}, args.meaning),
                        "label": i18n.fill(t["other_title"], n=len(rest), delta=signed(net, lang, 0))})
    reached = opening + sum(c["delta"] for c in columns[1:])
    if abs(reached - closing) > 1e-6:
        die(f"internal: the drawn steps add up to {reached} but the closing figure is {closing}.")
    columns.append({"kind": "total", "value": closing, "name": t["close_name"], "printed": fmt(closing, lang, 0),
                    "label": i18n.fill(t["close_title"], value=fmt(closing, lang, 0))})

    running = opening
    for c in columns:
        if c["kind"] == "total":
            c["before"] = c["after"] = running = c["value"]
        else:
            c["before"], c["after"] = running, running + c["delta"]
            running = c["after"]

    levels = [c["before"] for c in columns] + [c["after"] for c in columns]
    dec = 0 if all(float(v).is_integer() for v in levels) else 2
    lo, hi = min(levels), max(levels)
    pad = (abs(hi) * 0.1 or 1.0) if hi == lo else (hi - lo) * HEADROOM
    low, high = lo - pad, hi + pad

    caption = {
        "title": args.title,
        "desc": i18n.fill(t["svg_desc"], measure=args.measure, dim=args.dim, before=before, after=after,
                          opening=fmt(opening, lang, dec), closing=fmt(closing, lang, dec), n=len(steps)),
        "axis": i18n.fill(t["axis_note"], low=fmt(low, lang, dec), high=fmt(high, lang, dec), opening=fmt(opening, lang, dec)),
    }
    drawn_names = {c["name"] for c in columns if c["kind"] == "step"}
    aggregated = rest if len(steps) > MAX_TABLE else []
    dash = html.escape(t["dash"])

    crows = [
        f'<tr><th scope="row">{html.escape(c["name"])}</th><td class="num">{fmt(c["before"], lang, dec)}</td>'
        f'<td class="num delta">{dash if c["kind"] == "total" else signed(c["delta"], lang, dec)}</td>'
        f'<td class="num">{fmt(c["after"], lang, dec)}</td></tr>'
        for c in columns
    ]
    trows = []
    for s in steps:
        tags = []
        if s["state"] in ("new", "gone"):
            tags.append(f'<span class="tag">{html.escape(t[s["state"]])}</span>')
        elif s["state"] == "flat" and False:
            tags.append(t["flat"])
        if s["name"] not in drawn_names and not aggregated:
            tags.append(f'<span class="tag tag-quiet">{html.escape(t["in_other"])}</span>')
        trows.append(
            f'<tr data-step="{html.escape(s["name"])}"><th scope="row">{html.escape(s["name"])}{"".join(" " + g for g in tags)}</th>'
            f'<td class="num">{fmt(s["frm"], lang, dec) if s["frm"] is not None else dash}</td>'
            f'<td class="num delta">{signed(s["delta"], lang, dec)}</td>'
            f'<td class="num">{pct(s["delta"], s["base"]) or dash}</td>'
            f'<td class="num">{fmt(s["to"], lang, dec) if s["to"] is not None else dash}</td></tr>'
        )
    if aggregated:
        trows.append(
            f'<tr data-step="{html.escape(t["other_name"])}"><th scope="row">{html.escape(i18n.fill(t["other_name"], n=len(aggregated)))}</th>'
            f'<td class="num">{dash}</td><td class="num delta">{signed(sum(s["delta"] for s in aggregated), lang, dec)}</td>'
            f'<td class="num">{dash}</td><td class="num">{dash}</td></tr>'
        )

    foot = (f'<tr><th scope="row">{html.escape(t["row_total"])}</th><td class="num">{fmt(opening, lang, dec)}</td>'
            f'<td class="num delta">{signed(change, lang, dec)}</td><td class="num">{pct(change, opening) or dash}</td>'
            f'<td class="num">{fmt(closing, lang, dec)}</td></tr>')
    tbl_main = static_page.table_section(
        t["head_table"],
        [(t["col_step"], False), (t["col_from"], True), (t["col_change"], True), (t["col_share"], True), (t["col_to"], True)],
        trows, caption=t["table_caption"],
    )
    tbl_note = html.escape(t["table_note"] if not aggregated else i18n.fill(t["table_note_aggregated"], n=len(aggregated), cap=MAX_TABLE))
    tbl_main = tbl_main.replace("\n  <table ", f'\n  <p class="note">{tbl_note}</p>\n  <table ', 1)
    tbl_main = tbl_main.removesuffix("\n  </table>") + f"\n    <tfoot>\n      {foot}\n    </tfoot>\n  </table>"

    legend_html = (f'<div class="legend"><span><i class="sw-total"></i>{html.escape(t["legend_total"])}</span>'
                   f'<span><i class="sw-step"></i>{html.escape(t["legend_step"])}</span>'
                   f'<span><i class="ln"></i>{html.escape(t["legend_link"])}</span></div>')
    identity = i18n.fill(t["identity"], opening=fmt(opening, lang, dec),
                         op="\u2212" if change < 0 else "+", amount=fmt(abs(change), lang, dec),
                         closing=fmt(closing, lang, dec))
    meaning_note = t["colour_neutral"] if args.meaning == "none" else i18n.fill(t["colour_meaning"], good=after if args.meaning == "up" else before)
    other_html = f'\n  <p class="note">{html.escape(i18n.fill(t["other_note"], n=len(rest), drawn=len(top)))}</p>' if rest else ""
    main_html = "\n".join([
        static_page.figure_block(draw(columns, low, high, caption, lang, dec),
                                 f'{i18n.fill(t["caption"], measure=args.measure, dim=args.dim)} {t["caption_pct"]}',
                                 legend_html),
        f'  <p class="identity"><strong>{html.escape(identity)}</strong></p>',
        f'  <p class="note">{html.escape(meaning_note)}</p>{other_html}',
        static_page.table_section(
            t["head_chain"],
            [(t["col_step"], False), (t["col_level_before"], True), (t["col_change"], True), (t["col_level_after"], True)],
            crows, caption=t["chain_caption"], table_id="chain-h",
        ),
        tbl_main,
    ])
    source_line = i18n.fill(t["source_line"], name=args.source or args.data.name, rows=len(kept))
    if dropped:
        source_line += " · " + i18n.fill(t["dropped"], n=dropped)
    data = static_page.finish_page(
        args, t,
        subtitle=i18n.fill(t["sub_line"], measure=args.measure, dim=args.dim, before=before, after=after, n=len(steps)),
        records_line=f"{len(kept)} rows on the page, {len(steps)} steps in the bridge",
        source_line=source_line,
        main_html=main_html,
        shape_css=SHAPE_CSS,
        dark_css=DARK_CSS,
        svg_min_width="62.5rem",
        max_width="86rem",
        template_path=TEMPLATE,
    )
    print(f"opening       : {fmt(opening, lang, dec)}")
    if dropped:
        print(f"not in bridge : {dropped} row(s) in other periods")
    print(f"wrote {args.out} ({len(data) / 1024:.1f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
