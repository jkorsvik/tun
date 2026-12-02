#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build a standalone survey board: one self-contained HTML file, no server."""
from __future__ import annotations

import argparse, collections, html, pathlib, sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import build_size, build_stamp, feedback_link, i18n, tun_brand, tun_core, tun_tokens  # noqa: E402
from tun_core import NOT_STATED, as_script_json, die  # noqa: E402
from tun_tokens import strip_css_comments  # noqa: E402

TEMPLATE, STRINGS = ROOT / "templates" / "survey-dashboard.html", "survey-dashboard"
MIN_CELL_DEFAULT, MAX_ANSWERS = 5, 400_000


def _read_checked(path: pathlib.Path, cols: list[str]) -> list[dict]:
    table = tun_core.read_rows(path)
    have = tun_core.columns(table)
    if not have:
        die(f"{path.name} has no rows and no header")
    for c in cols:
        if c not in have:
            die(f"column {c!r} is not in {path.name}. Available: {', '.join(have)}")
    return table


def load_answers(path: pathlib.Path, q_col: str, a_col: str, segs: list[str]) -> list[dict]:
    return [{"q": q, "a": a, "seg": [(r.get(c) or "").strip() for c in segs], "r": None}
            for r in _read_checked(path, [q_col, a_col, *segs])
            if (q := (r.get(q_col) or "").strip()) and (a := (r.get(a_col) or "").strip())]


def load_wide(path: pathlib.Path, qs: list[str], segs: list[str]) -> list[dict]:
    return [{"q": q, "a": a, "seg": [(row.get(c) or "").strip() for c in segs], "r": r}
            for r, row in enumerate(_read_checked(path, [*qs, *segs]))
            for q in qs if (a := (row.get(q) or "").strip())]


def aggregate(rows: list[dict], min_cell: int) -> dict:
    questions, options, q_idx, o_idx = [], [], {}, []
    seg_vals = [[] for _ in rows[0]["seg"]] if rows else []
    seg_seen = [set() for _ in seg_vals]
    for r in rows:
        qi = q_idx.get(r["q"])
        if qi is None:
            qi = q_idx[r["q"]] = len(questions)
            questions.append(r["q"]); options.append([]); o_idx.append({})
        if r["a"] not in o_idx[qi]:
            o_idx[qi][r["a"]] = len(options[qi]); options[qi].append(r["a"])
        for s, v in enumerate(r["seg"]):
            if v not in seg_seen[s]:
                seg_seen[s].add(v); seg_vals[s].append(v)
    packed = [[q_idx[r["q"]], o_idx[q_idx[r["q"]]][r["a"]],
               *(seg_vals[s].index(v) for s, v in enumerate(r["seg"]))] for r in rows]
    return {"questions": questions, "options": options, "segments": [],
            "segmentValues": seg_vals, "rows": packed, "minCell": min_cell}


def parse_pairs(raw: list[str]) -> list[tuple[str, str]]:
    pairs = []
    for item in raw:
        for chunk in (c.strip() for c in item.split(";") if c.strip()):
            bits = [b.strip() for b in chunk.split("|")]
            if len(bits) != 2 or not all(bits):
                die(f'--cross wants "Question A|Question B", got {chunk!r}')
            pairs.append((bits[0], bits[1]))
    return pairs


def cross_tables(rows: list[dict], pairs: list[tuple[str, str]], min_cell: int) -> list[dict]:
    if any(r["r"] is None for r in rows):
        die("--cross needs --wide input (one row per respondent)")
    q_opts, o_idx, answered = {}, {}, collections.defaultdict(dict)
    for r in rows:
        idx = o_idx.setdefault(r["q"], {})
        if r["a"] not in idx:
            idx[r["a"]] = len(idx); q_opts.setdefault(r["q"], []).append(r["a"])
        answered[r["r"]][r["q"]] = idx[r["a"]]
    tables = []
    for qa, qb in pairs:
        for q in (qa, qb):
            if q not in q_opts:
                die(f"--cross names a question that is not in the data: {q!r}. Questions: {'; '.join(sorted(q_opts))}")
        cells = [[0] * len(q_opts[qb]) for _ in q_opts[qa]]
        n = 0
        for resp in answered.values():
            if qa in resp and qb in resp:
                cells[resp[qa]][resp[qb]] += 1; n += 1
        if n:
            thin = [(i, j) for i, row in enumerate(cells) for j, v in enumerate(row) if 0 < v < min_cell]
            tables.append({"a": qa, "b": qb, "optionsA": q_opts[qa], "optionsB": q_opts[qb],
                           "cells": cells, "n": n, "dropped": bool(thin), "thin": len(thin)})
    return tables


def cell_cards(data: dict, t: dict, num) -> tuple[str, str]:
    questions, options, rows, floor = data["questions"], data["options"], data["rows"], data["minCell"]
    counts, totals = [collections.Counter() for _ in questions], collections.Counter()
    for qi, oi, *_ in rows:
        counts[qi][oi] += 1; totals[qi] += 1
    hidden, cards = 0, []
    for qi, q in enumerate(questions):
        n = totals[qi]
        if not n:
            continue
        if n < floor:
            hidden += 1
            cards.append(f'<section class="q"><h2>{html.escape(q)}</h2><div class="supp"><strong>{t["suppressed_head"]}</strong>{t["suppressed_body"]}</div></section>')
            continue
        stack = "".join(f'<span style="width:{counts[qi][oi] / n * 100:.2f}%;background:var(--cat-{(oi % 5) + 1})"></span>'
                        for oi in range(len(options[qi])) if counts[qi][oi])
        lines = []
        for oi, opt in enumerate(options[qi]):
            c = counts[qi][oi]
            shown = c >= floor
            hidden += bool(c and not shown)
            val = f"{num(c)}" if shown else f'<i class="hidden">{t["suppressed_head"]}</i>'
            lines.append(f'<li><span class="k"><i class="sw" style="background:var(--cat-{(oi % 5) + 1})"></i>{html.escape(opt)}</span>'
                         f'<span class="v">{val}</span><span class="p">{f"{num(c / n * 100, 1)} %" if shown else ""}</span></li>')
        cards.append(f'<section class="q"><h2>{html.escape(q)}</h2><p class="n">{num(n)} {t["answered"]}</p>'
                     f'<div class="stack" aria-hidden="true">{stack}</div><ul class="rows">{"".join(lines)}</ul></section>')
    kpis = "".join(f'<li><span class="label">{t[k]}</span><span class="num">{num(v)}</span></li>'
                   for k, v in (("kpi_answers", len(rows)), ("kpi_questions", len(questions)), ("kpi_suppressed", hidden)))
    return "\n  ".join(cards), kpis


def cross_sections(tables: list[dict], t: dict, num) -> str:
    out = []
    for tab in tables:
        h2 = f'<h2>{html.escape(t["cross_head"])}: {html.escape(tab["a"])} &times; {html.escape(tab["b"])}</h2>'
        if tab["dropped"]:
            out.append(f'<section class="x">{h2}<div class="supp"><strong>{t["suppressed_head"]}</strong>{t["cross_dropped"]}</div></section>')
            continue
        oa, ob, cells = tab["optionsA"], tab["optionsB"], tab["cells"]
        head = "".join(f'<th scope="col">{html.escape(o)}</th>' for o in ob)
        body = "".join(f'<tr><th scope="row">{html.escape(r_lbl)}</th>'
                       + "".join(f"<td>{num(cells[i][j])}</td>" for j in range(len(ob)))
                       + f'<td class="t">{num(sum(cells[i]))}</td></tr>' for i, r_lbl in enumerate(oa))
        foot = "".join(f'<td class="t">{num(sum(r[j] for r in cells))}</td>' for j in range(len(ob)))
        out.append(f'<section class="x">{h2}<p class="n">{num(tab["n"])} {t["cross_answered"]}</p>'
                   f'<div class="scroll"><table><thead><tr><th scope="col">{html.escape(tab["a"])} \\ {html.escape(tab["b"])}</th>'
                   f'{head}<th scope="col">{t["cross_total"]}</th></tr></thead><tbody>{body}</tbody>'
                   f'<tfoot><tr><th scope="row">{t["cross_total"]}</th>{foot}<td class="t">{num(tab["n"])}</td></tr></tfoot></table></div>'
                   f'<p class="note">{t["cross_note"]}</p></section>')
    return "\n  ".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    for f, kw in (("--data", {"type": pathlib.Path, "required": True}), ("--title", {"required": True}),
                  ("--segments", {"default": ""}), ("--question-col", {"default": "Sporsmal"}),
                  ("--wide", {"action": "store_true"}), ("--questions", {"default": ""}),
                  ("--cross", {"action": "append", "default": []}), ("--answer-col", {"default": "Svar"}),
                  ("--min-cell", {"type": int, "default": MIN_CELL_DEFAULT}), ("--source", {"default": ""}),
                  ("--requested-by", {"default": ""}), ("--out", {"type": pathlib.Path, "required": True}),
                  ("--feedback-to", {"default": ""})):
        ap.add_argument(f, **kw)
    i18n.add_lang_argument(ap); tun_brand.add_arguments(ap)
    args = ap.parse_args(argv)
    t = i18n.load(STRINGS, args.lang)
    if not args.data.is_file(): die(f"{args.data} not found")
    if not TEMPLATE.is_file(): die(f"template missing: {TEMPLATE}")
    segs, pairs = [s.strip() for s in args.segments.split(",") if s.strip()], parse_pairs(args.cross)
    if pairs and not args.wide: die("--cross needs --wide input")
    if args.wide:
        qs = [q.strip() for q in args.questions.split(",") if q.strip()]
        if not qs: die("--wide needs --questions")
        rows = load_wide(args.data, qs, segs)
    else:
        rows = load_answers(args.data, args.question_col, args.answer_col, segs)
    if not rows: die(f"{args.data.name} has no answers")
    if len(rows) > MAX_ANSWERS: die(f"{len(rows):,} answers exceeds {MAX_ANSWERS:,}")

    data = aggregate(rows, args.min_cell); data["segments"] = segs
    num = lambda v, d=0: f"{v:,.{d}f}".replace(",", "\u00a0").replace(".", ",") if t["dec"] == "," else f"{v:,.{d}f}"
    cards, kpis = cell_cards(data, t, num)
    tables = cross_tables(rows, pairs, args.min_cell) if pairs else []
    built, extracted = build_stamp.naive(), build_stamp.from_mtime(args.data, "%Y-%m-%d %H:%M", aware=False)
    source = i18n.fill(t["source_line"], name=args.source or args.data.name, answers=f"{len(rows):,}", questions=len(data["questions"]))
    fb = ""
    if args.feedback_to:
        try: fb = feedback_link.block(args.feedback_to, title=args.title, built=built, source=source, lang=args.lang)
        except ValueError as exc: die(f"--feedback-to: {exc}")
    fields = "\n    ".join(
        f'<div class="field"><label for="s{i}">{html.escape(nm)}</label><select id="s{i}" name="s{i}"><option value="">{t["all"]}</option>'
        + "".join(f'<option value="{j}">{html.escape(v)}</option>' for j, v in enumerate(data["segmentValues"][i])) + "</select></div>"
        for i, nm in enumerate(segs))
    token_css, _ = tun_tokens.load_token_css(auto_dark=True)
    page = tun_core.fill_template(i18n.apply(tun_brand.prepare(TEMPLATE.read_text("utf-8"), args), t), {
        "TOKEN_CSS": strip_css_comments(token_css), "TITLE": html.escape(args.title),
        "SOURCE_DESCRIPTION": html.escape(source), "EXTRACT_TIMESTAMP": extracted,
        "BUILD_TIMESTAMP": built, "REQUESTED_BY": html.escape(args.requested_by or NOT_STATED),
        "ANSWERS_INLINED": f"{len(rows):,}", "MIN_CELL": str(args.min_cell),
        "FILTER_FIELDS": fields, "KPI_CARDS": kpis, "QUESTION_CARDS": cards,
        "CROSS_SECTIONS": cross_sections(tables, t, num), "SURVEY_DATA": as_script_json(data),
        "FEEDBACK_BLOCK": fb,
    })
    args.out.parent.mkdir(parents=True, exist_ok=True); args.out.write_text(page, "utf-8")
    if pairs:
        kept = sum(1 for x in tables if not x["dropped"])
        print(f"cross-tabs : {kept} of {len(tables)} shown, {len(tables) - kept} dropped")
    print(f"wrote : {args.out} ({len(rows):,} answers, {len(data['questions'])} questions)")
    build_size.enforce(args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
