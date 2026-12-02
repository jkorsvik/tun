#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""build_onepager.py — one A4 sheet, for paper or PDF."""
from __future__ import annotations

import argparse
import html
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import build_size  # noqa: E402
import build_stamp  # noqa: E402
import i18n  # noqa: E402
import tun_brand  # noqa: E402
import tun_core  # noqa: E402
from tun_core import NOT_STATED, die  # noqa: E402

TEMPLATE = ROOT / "templates" / "onepager.html"
STRINGS = "onepager"
MAX_BYTES = 2 * 1024 * 1024
TOP_BARS = 6
MOVED_ROWS = 4
MOVED_FLOOR = 1.0


def fmt(v: float, lang: str) -> str:
    return f"{round(v):,}".replace(",", "\u00a0" if lang == "nb" else ",")


def pct(v: float) -> str:
    return f"{'+' if v >= 0 else '\u2212'}{abs(v):.1f}\u00a0%"


def bars_html(latest: dict[str, float], lang: str) -> str:
    if not latest:
        return ""
    biggest = max(latest.values()) or 1.0
    ranked = sorted(latest.items(), key=lambda kv: kv[1], reverse=True)[:TOP_BARS]
    return "\n".join(
        f'<div class="bar-row"><span class="bar-name">{html.escape(n)}</span>'
        f'<span class="bar-track"><span class="bar-fill" style="width:{100.0 * v / biggest:.1f}%"></span></span>'
        f'<span class="bar-value">{fmt(v, lang)}</span></div>'
        for n, v in ranked)


def moved_html(now: dict[str, float], before: dict[str, float] | None, t: dict, lang: str) -> str:
    if not before:
        return f'      <li>{html.escape(t["moved_missing"])}</li>'
    moves = sorted(
        [(abs(c), n, was, after, c)
         for n, after in now.items() if (was := before.get(n))
         and abs(c := 100.0 * (after - was) / was) >= MOVED_FLOOR],
        reverse=True)
    if not moves:
        return f'      <li>{html.escape(t["moved_none"])}</li>'
    return "\n".join(
        f'      <li class="{"up" if c > 0 else "down"}">'
        f'{i18n.fill(t["moved_line"], name=html.escape(n), before=fmt(w, lang), after=fmt(a, lang), pct=pct(c))}</li>'
        for _, n, w, a, c in moves[:MOVED_ROWS])


def kpi_html(label: str, value: str, note: str = "", kind: str = "") -> str:
    tail = f'<p class="delta{" " + kind if kind else ""}">{html.escape(note)}</p>' if note else ""
    return f'    <div class="kpi"><p class="label">{html.escape(label)}</p><p class="value">{html.escape(value)}</p>{tail}</div>'


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", type=pathlib.Path, required=True)
    ap.add_argument("--title", required=True)
    ap.add_argument("--dimension", required=True)
    ap.add_argument("--measure", required=True)
    ap.add_argument("--period", required=True)
    ap.add_argument("--top", type=int, default=TOP_BARS)
    ap.add_argument("--source", default="")
    ap.add_argument("--requested-by", default="")
    ap.add_argument("--out", type=pathlib.Path, required=True)
    i18n.add_lang_argument(ap)
    tun_brand.add_arguments(ap)
    args = ap.parse_args(argv)
    t = i18n.load(STRINGS, args.lang)
    if not args.data.is_file():
        die(f"{args.data} not found")
    if not TEMPLATE.is_file():
        die(f"template missing: {TEMPLATE}")
    if not 1 <= args.top <= 12:
        die("--top must be between 1 and 12")

    rows = tun_core.coerce_numbers(tun_core.read_rows(args.data))
    if not rows:
        die("input contained zero rows")
    cols = tun_core.columns(rows)
    for flag, name in (("--dimension", args.dimension), ("--measure", args.measure), ("--period", args.period)):
        if name not in cols:
            die(f"{flag} {name!r} is not one of the columns in {args.data.name} ({', '.join(cols)})")

    per_period: dict[str, dict[str, float]] = {}
    for row in rows:
        k, n = str(row.get(args.period, "") or ""), str(row.get(args.dimension, "") or "")
        per_period.setdefault(k, {})[n] = per_period.get(k, {}).get(n, 0.0) + tun_core.number_or_zero(row.get(args.measure))
    if not per_period:
        die(f"{args.period} is empty in every row")
    periods = sorted(per_period)
    latest_key, before_key = periods[-1], (periods[-2] if len(periods) > 1 else None)
    latest = per_period[latest_key]
    before = per_period.get(before_key, {}) if before_key else None
    if not latest:
        die(i18n.fill(t["period_missing"], measure=args.measure))

    total, count = sum(latest.values()), len(latest)
    big_name, big_val = max(latest.items(), key=lambda kv: kv[1])
    share = 100.0 * big_val / total if total else 0.0
    prev_total = sum(before.values()) if before else None
    if prev_total:
        chg = 100.0 * (total - prev_total) / prev_total
        chg_val, chg_note, chg_kind = pct(chg), i18n.fill(t["vs_previous"], period=before_key), ("up" if chg > 0 else "down")
    else:
        chg_val, chg_note, chg_kind = "\u2014", t["change_none"], ""

    kpis = "\n".join([
        kpi_html(i18n.fill(t["kpi_total"], measure=args.measure), fmt(total, args.lang)),
        kpi_html(t["kpi_change"], chg_val, chg_note, chg_kind),
        kpi_html(t["kpi_categories"], str(count), i18n.fill(t["across_periods"], n=len(periods))),
        kpi_html(t["kpi_largest"], big_name, i18n.fill(t["largest_share"], share=f"{share:.0f}\u00a0%")),
    ])
    built = build_stamp.naive()
    extracted = build_stamp.from_mtime(args.data, "%Y-%m-%d %H:%M", aware=False)
    source = args.source or args.data.name
    skeleton = i18n.apply(tun_brand.prepare(TEMPLATE.read_text(encoding="utf-8"), args), t)
    page = tun_core.fill_template(skeleton, {
        "LANG": args.lang, "TITLE": html.escape(args.title), "SOURCE_DESCRIPTION": html.escape(source),
        "EXTRACT_TIMESTAMP": extracted, "BUILD_TIMESTAMP": built,
        "REQUESTED_BY": html.escape(args.requested_by or NOT_STATED), "ROWS_INLINED": str(len(rows)),
        "PERIOD_LABEL": html.escape(latest_key), "CATEGORY_COUNT": str(count),
        "STANDFIRST": html.escape(i18n.fill(t["standfirst"], period=latest_key, shown=min(args.top, count), total=count)),
        "KPIS": kpis,
        "CHART_TITLE": html.escape(i18n.fill(t["chart_title"], dimension=args.dimension, period=latest_key)),
        "CHART": bars_html(dict(sorted(latest.items(), key=lambda kv: kv[1], reverse=True)[:args.top]), args.lang),
        "MOVED_TITLE": html.escape(t["moved_title"]), "MOVED": moved_html(latest, before, t, args.lang),
        "SOURCE_LINE": html.escape(i18n.fill(t["source_line"], source=source, rows=f"{len(rows):,}".replace(",", "\u00a0"), cols=len(cols))),
        "PROVENANCE_LINE": html.escape(i18n.fill(t["provenance_line"], extracted=extracted, built=built, who=args.requested_by or NOT_STATED)),
    })
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(page, encoding="utf-8")
    size = args.out.stat().st_size
    if size > MAX_BYTES:
        die(f"{args.out} is {size / 1024:.0f} KB, above the {MAX_BYTES // 1024} KB limit")
    build_size.enforce(args.out)
    print(f"wrote : {args.out} ({size / 1024:.0f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
