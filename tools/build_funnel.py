#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build a standalone funnel: how many reach each stage, and where the cohort leaks."""
from __future__ import annotations

import html
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import i18n  # noqa: E402
import static_page  # noqa: E402
from static_page import fmt  # noqa: E402
from tun_core import NOT_STATED, die  # noqa: E402

TEMPLATE = ROOT / "templates" / "static-page.html"
STRINGS = "funnel"
MAX_STAGES = 9
W, LEFT, RIGHT, ROW_H, BAR_H, NAME_H, GAP, HEAD_H = 1000, 16, 16, 62, 34, 15, 10, 24
COUNT_X, FIRST_X, REST_X = 560, 700, W - RIGHT
LONGEST = COUNT_X - LEFT - 48

SHAPE_CSS = """.fn-bar{fill:var(--brand)}
.fn-count{fill:var(--ink);font-size:14px;font-weight:600}
.fn-fig{fill:var(--muted);font-size:14px}
.fn-head{fill:var(--muted);font-size:14px;font-weight:600}
.fn-name{fill:var(--ink);font-size:14px}
.worst{margin:1rem 0 0;padding:.75rem 1rem;background:var(--brand-soft);color:var(--on-brand-soft);border-radius:.5rem;font-size:.9375rem;line-height:1.5}
.warn{margin:1rem 0 0;padding:.75rem 1rem;background:var(--bad-soft);border-radius:.5rem;border:1px solid var(--bad);font-size:.9375rem;line-height:1.5}
.warn h2{margin:0 0 .25rem;font-size:1rem;line-height:1.5rem;color:var(--bad-ink)}
.warn p{margin:.25rem 0}
.warn ul{margin:.25rem 0 0;padding-left:1.25rem}
tfoot th,tfoot td{font-weight:600;background:var(--brand-soft);color:var(--on-brand-soft);border-bottom:0}"""


def pct_text(share: float, lang: str) -> str:
    text = f"{share * 100:.1f}"
    return (text.replace(".", ",") if lang == "nb" else text) + "\u00a0%"


def load(path: pathlib.Path, id_col: str, stage_col: str, stages: list[str]) -> tuple[list[dict], int, int]:
    rows, _ = static_page.load_rows(path, ((id_col, "--id"), (stage_col, "--stage")), coerce=False)
    if len(set(stages)) != len(stages):
        die("--stages names the same stage twice, so the funnel would count it twice")
    if len(stages) < 2:
        die("--stages needs at least two stages: a funnel of one stage is a count")

    reached: dict[str, set[str]] = {s: set() for s in stages}
    seen: set[tuple[str, str]] = set()
    duplicates = missing_id = 0
    unknown: dict[str, int] = {}
    for row in rows:
        record = str(row.get(id_col) or "").strip()
        stage = str(row.get(stage_col) or "").strip()
        if not record:
            missing_id += 1
            continue
        if stage not in reached:
            unknown[stage] = unknown.get(stage, 0) + 1
            continue
        if (record, stage) in seen:
            duplicates += 1
            continue
        seen.add((record, stage))
        reached[stage].add(record)
    if missing_id:
        die(f"{missing_id} row(s) have no value in {id_col!r}, so they cannot be counted at any stage.")
    if unknown:
        named = ", ".join(f"{name!r} ({n} row(s))" for name, n in sorted(unknown.items())[:3])
        die(f"the file holds stages --stages does not name: {named}.")
    empty = [s for s in stages if not reached[s]]
    if empty:
        die(f"no record reaches {empty[0]!r}. A funnel that stops before its last stage is a finding.")
    counts = [{"stage": s, "ids": reached[s], "n": len(reached[s])} for s in stages]
    return counts, duplicates, len({r for s in reached.values() for r in s})


def main(argv: list[str] | None = None) -> int:
    ap = static_page.parser(__doc__)
    ap.add_argument("--id", required=True)
    ap.add_argument("--stage", required=True)
    ap.add_argument("--stages", required=True, metavar="A,B,C")
    ap.add_argument("--allow-skips", action="store_true")
    args = ap.parse_args(argv)
    t = i18n.load(STRINGS, args.lang)
    lang = args.lang

    stages = [s.strip() for s in args.stages.split(",") if s.strip()]
    if not stages:
        die("--stages is empty. Give the stages in order, comma separated")
    if len(stages) > MAX_STAGES:
        die(f"--stages names {len(stages)} stages; at most {MAX_STAGES} fit without the names running together.")

    counts, duplicates, records = load(args.data, args.id, args.stage, stages)
    skips = [{"from": b["stage"], "to": a["stage"], "n": len(a["ids"] - b["ids"])}
             for b, a in zip(counts, counts[1:]) if a["ids"] - b["ids"]]
    if skips and not args.allow_skips:
        w = max(skips, key=lambda s: s["n"])
        die(f"the stages are not nested: {w['n']} record(s) reach {w['to']!r} without reaching {w['from']!r}.")

    first = counts[0]["n"] or 1
    steps = []
    for i, st in enumerate(counts):
        previous = counts[i - 1]["n"] if i else st["n"]
        steps.append({
            "stage": st["stage"], "n": st["n"],
            "of_first": st["n"] / first,
            "of_previous": (st["n"] / previous) if previous else 0.0,
            "lost": (previous - st["n"]) if i else 0,
            "is_first": i == 0,
        })

    height, top = HEAD_H + len(steps) * ROW_H + GAP, steps[0]["n"] or 1
    svg = [
        f'<svg viewBox="0 0 {W} {height}" role="img" aria-labelledby="fn-t fn-d" preserveAspectRatio="xMinYMin meet">',
        f'<title id="fn-t">{html.escape(t["svg_title"])}</title>',
        f'<desc id="fn-d">{html.escape(i18n.fill(t["svg_desc"], n=len(steps), first=steps[0]["stage"], last=steps[-1]["stage"], start=fmt(steps[0]["n"], lang), end=fmt(steps[-1]["n"], lang)))}</desc>',
    ]
    for x, key in ((COUNT_X, "col_count"), (FIRST_X, "col_of_first"), (REST_X, "col_head_rest")):
        svg.append(f'<text class="fn-head" x="{x}" y="{HEAD_H - 8}" text-anchor="end">{html.escape(t[key])}</text>')
    for i, step in enumerate(steps):
        y = HEAD_H + GAP + i * ROW_H
        width = max(step["n"] / top * LONGEST, 3.0)
        btitle = i18n.fill(t["bar_title"], stage=step["stage"], n=fmt(step["n"], lang), share=pct_text(step["of_first"], lang))
        svg.append(f'<rect class="fn-bar" x="{LEFT}" y="{y}" width="{width:.1f}" height="{BAR_H}"><title>{html.escape(btitle)}</title></rect>')
        svg.append(f'<text class="fn-count" x="{COUNT_X}" y="{y + BAR_H / 2 + 6:.1f}" text-anchor="end">{html.escape(fmt(step["n"], lang))}</text>')
        svg.append(f'<text class="fn-fig" x="{FIRST_X}" y="{y + BAR_H / 2 + 6:.1f}" text-anchor="end">{html.escape(pct_text(step["of_first"], lang))}</text>')
        if not step["is_first"]:
            prev_s = i18n.fill(t["of_previous"], share=pct_text(step["of_previous"], lang), lost=fmt(step["lost"], lang))
            svg.append(f'<text class="fn-fig" x="{REST_X}" y="{y + BAR_H / 2 + 6:.1f}" text-anchor="end">{html.escape(prev_s)}</text>')
        svg.append(f'<text class="fn-name" x="{LEFT}" y="{y + BAR_H + NAME_H:.1f}">{html.escape(step["stage"])}</text>')
    svg.append("</svg>")

    losses = [((p["n"] - s["n"]) / p["n"], p, s) for p, s in zip(steps, steps[1:]) if p["n"]]
    best = max(losses, key=lambda x: x[0]) if losses else None
    worst_txt = (t["worst_none"] if not best or best[0] <= 0
                 else i18n.fill(t["worst_line"], share=pct_text(best[0], lang),
                                lost=fmt(best[1]["n"] - best[2]["n"], lang),
                                before=best[1]["stage"], after=best[2]["stage"]))

    skip_html = ""
    if skips:
        items = "".join(f'<li>{html.escape(i18n.fill(t["skip_line"], n=s["n"], to=s["to"], frm=s["from"]))}</li>' for s in skips)
        skip_html = f'  <div class="warn"><h2 id="skip-h">{html.escape(t["skip_head"])}</h2><p>{html.escape(t["skip_intro"])}</p><ul>{items}</ul></div>'

    dash = html.escape(t["dash"])
    trows = "\n".join(
        f'      <tr><th scope="row">{html.escape(s["stage"])}</th>'
        f'<td class="num">{fmt(s["n"], lang)}</td>'
        f'<td class="num">{pct_text(s["of_first"], lang)}</td>'
        f'<td class="num">{dash if s["is_first"] else pct_text(s["of_previous"], lang)}</td>'
        f'<td class="num">{dash if s["is_first"] else fmt(s["lost"], lang)}</td></tr>'
        for s in steps
    )
    ths = "".join(f'<th scope="col"{" class=\"num\"" if num_c else ""}>{html.escape(t[k])}</th>'
                  for k, num_c in (("col_stage", False), ("col_count", True), ("col_of_first", True),
                                   ("col_of_previous", True), ("col_lost", True)))
    tbl_html = (
        f'  <h2 id="tbl-h">{html.escape(t["head_table"])}</h2>\n'
        f'  <table aria-labelledby="tbl-h">\n'
        f'    <caption>{html.escape(t["table_caption"])}</caption>\n'
        f'    <thead><tr>{ths}</tr></thead>\n'
        f'    <tbody>\n{trows}\n    </tbody>\n'
        f'    <tfoot><tr><th scope="row">{html.escape(t["row_total"])}</th>'
        f'<td class="num">{fmt(steps[0]["n"], lang)} &rarr; {fmt(steps[-1]["n"], lang)}</td>'
        f'<td class="num">{pct_text(steps[-1]["n"] / top, lang)}</td>'
        f'<td class="num">{dash}</td><td class="num">{dash}</td></tr></tfoot>\n  </table>'
    )
    source_line = i18n.fill(t["source_line"], name=args.source or args.data.name, records=records)
    if duplicates:
        source_line += " \u00b7 " + i18n.fill(t["duplicates"], n=duplicates)
    if not args.source:
        args.source = source_line

    parts = [
        static_page.figure_block("\n".join(svg), f"{i18n.fill(t['caption'], first=stages[0])} {t['caption_width']}"),
        f'  <p class="worst">{html.escape(worst_txt)}</p>',
    ]
    if skip_html:
        parts.append(skip_html)
    parts.append(tbl_html)

    data = static_page.finish_page(
        args, t,
        subtitle=i18n.fill(t["sub_line"], first=stages[0], last=stages[-1], stages=len(stages), records=fmt(records, lang)),
        records_line=f"{records} distinct records, one row per stage each reached",
        source_line=source_line,
        main_html="\n".join(parts),
        shape_css=SHAPE_CSS,
        svg_min_width="62.5rem",
        max_width="86rem",
        template_path=TEMPLATE,
    )
    print(f"records       : {records} distinct {args.id}(s) ({len(data) / 1024:.1f} KB -> {args.out})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
