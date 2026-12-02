#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""build_dashboard.py — fill the single-file dashboard template with real data.

Used by `tun-new`. Stdlib only. Input: .csv, .tsv, .json (array of objects).
"""
from __future__ import annotations

import argparse, datetime as dt, html, json, pathlib, re, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import build_size, build_stamp, feedback_link, i18n, review_layer, tun_brand, tun_core, tun_tokens  # noqa: E402
from tun_core import NOT_STATED, as_script_json, die, fill_template  # noqa: E402
from tun_tokens import strip_css_comments  # noqa: E402

TEMPLATE = pathlib.Path(__file__).resolve().parents[1] / "templates" / "single-file-dashboard.html"
STRINGS = "single-file-dashboard"

KPI_CARDS = {
    "total": ("kpi_label_total", "fmt(total)"),
    "distinct": ("kpi_label_distinct", "fmt(dims)"),
    "per_period": ("kpi_label_per_period", "fmt((p => p ? total / p : 0)"
                   "(uniq(valued(rows, META.measure), META.timeColumn).length))"),
    "mean": ("kpi_label_mean", "fmt(avg)"),
    "rows": ("kpi_label_rows", "fmt(rows.length)"),
}
MEASURE_KINDS = {
    "amount": ("total", "per_period", "distinct", "mean"),
    "rate": ("total", "per_period", "distinct"),
}


def kpi_cards(args, t: dict[str, str]) -> str:
    """The body of the `cards` array in renderKpis(), one card per line."""
    if not args.kpis and not args.measure_kind:
        return ("    { label: `" + t["kpi_total"] + " ${META.measure}`, value: fmt(total) },\n"
                '    { label: "' + t["kpi_rows"] + '", value: fmt(rows.length) },\n'
                "    { label: `" + t["kpi_unique"] + " ${META.dimension}`, value: fmt(dims) },\n"
                '    { label: "' + t["kpi_avg"] + '", value: fmt(avg) }')
    if args.kpis:
        kinds = [k.strip() for k in args.kpis.split(",") if k.strip()]
        if not kinds:
            die(f"--kpis names no card. Choose from: {', '.join(KPI_CARDS)}")
        for k in kinds:
            if k not in KPI_CARDS:
                die(f"--kpis: unknown card {k!r}. Choose from: {', '.join(KPI_CARDS)}")
        if "per_period" in kinds and not args.time:
            die("--kpis per_period needs --time.")
        if "mean" in kinds and args.measure_kind == "rate":
            die("--kpis mean is the mean per row, which misleads for --measure-kind rate. Drop it, or use per_period.")
    else:
        kinds = [k for k in MEASURE_KINDS[args.measure_kind] if k != "per_period" or args.time]
    lines = []
    for k in kinds:
        key, value = KPI_CARDS[k]
        label = as_script_json(i18n.fill(t[key], measure=args.measure, dimension=args.dimension, time=args.time))
        lines.append(f"    {{ label: {label}, value: {value} }}")
    return ",\n".join(lines)


load_rows = tun_core.read_rows
coerce_numbers = tun_core.coerce_numbers
is_numeric_column = tun_core.is_numeric_column


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True, type=pathlib.Path)
    ap.add_argument("--title", required=True)
    ap.add_argument("--dimension", required=True, help="categorical column for the bar chart")
    ap.add_argument("--measure", required=True, help="numeric column to sum")
    ap.add_argument("--time", default="", help="ordered column for the line chart")
    ap.add_argument("--filters", default="", help="comma-separated filter columns")
    ap.add_argument("--kpis", default="", metavar="CARDS", help="comma-separated KPI cards: " + ", ".join(KPI_CARDS))
    ap.add_argument("--measure-kind", choices=tuple(MEASURE_KINDS), default="",
                    help="amount = sum/count; rate = per-unit value (drops mean per row)")
    ap.add_argument("--source", default="", help="human description of where data came from")
    ap.add_argument("--requested-by", default="", help='a role, e.g. "Salgsavdelingen". Not a person\'s name.')
    ap.add_argument("--out", required=True, type=pathlib.Path)
    ap.add_argument("--mode", choices=("bundled", "paired"), default="bundled",
                    help="bundled = one self-contained file; paired = dashboard + sibling data.js")
    ap.add_argument("--feedback-to", default="", metavar="ADDRESS_OR_ISSUE_URL", help=feedback_link.FLAG_HELP)
    ap.add_argument("--annotate", action="store_true", help=review_layer.FLAG_HELP)
    i18n.add_lang_argument(ap)
    tun_brand.add_arguments(ap)
    args = ap.parse_args(argv)
    t = i18n.load(STRINGS, args.lang)

    rows = coerce_numbers(load_rows(args.data))
    if not rows:
        die("input contained zero rows")

    cols = list(rows[0].keys())
    for name, col in (("--dimension", args.dimension), ("--measure", args.measure)):
        if col not in cols:
            die(f"{name} {col!r} not found. Available: {', '.join(cols)}")
    if args.time and args.time not in cols:
        die(f"--time {args.time!r} not found. Available: {', '.join(cols)}")
    if not is_numeric_column(rows, args.measure):
        die(f"--measure {args.measure!r} is not numeric — charts would be empty. "
            "Check the column, or pick a numeric one from: "
            f"{', '.join(c for c in cols if is_numeric_column(rows, c)) or '(none found)'}")
    no_value = sum(1 for r in rows if r.get(args.measure) in (None, ""))

    filters = [c.strip() for c in args.filters.split(",") if c.strip()]
    missing = [c for c in filters if c not in cols]
    if missing:
        die(f"filter column(s) not found: {', '.join(missing)}")

    cards_js = kpi_cards(args, t)
    now = build_stamp.local()
    extracted = build_stamp.from_mtime(args.data)
    source_name = args.source or args.data.name
    payload = as_script_json(rows)
    meta_js = as_script_json({"generated": extracted, "source": source_name, "rows": len(rows)})

    if args.mode == "paired":
        data_path, data_block = args.out.parent / "data.js", '<script src="./data.js"></script>'
    else:
        data_path = None
        data_block = f"<script>\nwindow.DASHBOARD_DATA={payload};\nwindow.DASHBOARD_META={meta_js};\n</script>"

    feedback = ""
    if args.feedback_to:
        try:
            feedback = feedback_link.block(args.feedback_to, title=args.title, built=now, source=source_name, lang=args.lang)
        except ValueError as exc:
            die(f"--feedback-to: {exc}")

    def static_num(v) -> str:
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return html.escape("" if v is None else str(v))
        if float(v).is_integer():
            return i18n.group_int(int(v), args.lang)
        whole, frac = divmod(round(abs(v), 1), 1)
        return f"{'-' if v < 0 else ''}{i18n.group_int(int(whole), args.lang)}{',' if args.lang == 'nb' else '.'}{int(round(frac * 10))}"

    measure_total = sum(v for r in rows if isinstance((v := r.get(args.measure)), (int, float)) and not isinstance(v, bool))
    dims = {r.get(args.dimension) for r in rows}
    nojs_facts = "".join(f"<div><dt>{html.escape(lbl)}</dt><dd>{val}</dd></div>" for lbl, val in (
        (i18n.fill(t["kpi_total"], measure=args.measure), static_num(measure_total)),
        (t["kpi_rows"], i18n.group_int(len(rows), args.lang)),
        (i18n.fill(t["kpi_unique"], dimension=args.dimension), i18n.group_int(len(dims), args.lang))))
    show_cols = [c for c in (args.dimension, args.time, args.measure) if c]
    nojs_head = "".join(f'<th class="{"num" if c == args.measure else ""}">{html.escape(c)}</th>' for c in show_cols)
    nojs_rows = "".join("<tr>" + "".join(
        f'<td class="{"num" if c == args.measure else ""}">{static_num(r.get(c)) if c == args.measure else html.escape(str(r.get(c, "")))}</td>'
        for c in show_cols) + "</tr>" for r in rows[:8])

    token_css, _ = tun_tokens.load_token_css(auto_dark=True)
    subs = {
        "DATA_MODE": args.mode, "DASHBOARD_TITLE": html.escape(args.title),
        "NOJS_FACTS": nojs_facts, "NOJS_HEAD": nojs_head, "NOJS_ROWS": nojs_rows,
        "SOURCE_DESCRIPTION": html.escape(source_name), "EXTRACT_TIMESTAMP": extracted, "BUILD_TIMESTAMP": now,
        "REQUESTED_BY": html.escape(args.requested_by or NOT_STATED), "ROW_COUNT": i18n.group_int(len(rows), args.lang),
        "FILTER_COLS_JSON": as_script_json(filters or [args.dimension]),
        "CHART1_TITLE": html.escape(i18n.fill(t["chart1_title"], measure=args.measure, dimension=args.dimension)),
        "CHART2_TITLE": html.escape(i18n.fill(t["chart2_title"], measure=args.measure, time=args.time) if args.time else t["chart2_default"]),
        "KPI_CARDS": cards_js, "FEEDBACK_BLOCK": feedback, "DATA_BLOCK": data_block, "TOKEN_CSS": strip_css_comments(token_css),
    }
    for token, value in (("DIMENSION_COL_JSON", args.dimension), ("TIME_COL_JSON", args.time), ("MEASURE_COL_JSON", args.measure)):
        subs[token] = as_script_json(value)
    subs["SOURCE_DESCRIPTION_JSON"] = as_script_json(source_name)

    skeleton = i18n.apply(tun_brand.prepare(TEMPLATE.read_text(encoding="utf-8"), args), t)
    page = fill_template(skeleton, subs)

    if args.annotate:
        all_cols = list(rows[0]) if rows else [args.dimension]
        keys = [c for c in all_cols if c != args.measure and not is_numeric_column(rows, c)] or [args.dimension]
        annotate_num = lambda v: ("" if v is None else str(v)) if (isinstance(v, bool) or not isinstance(v, (int, float))) else i18n.group_int(int(round(v)), args.lang)
        try:
            head_html, body_html = review_layer.layer(
                title=args.title, file=args.out.name, built=now, rows=len(rows), source=source_name, keys=keys,
                measure=args.measure, examples=[([str(r.get(k, "")) for k in keys], annotate_num(r.get(args.measure))) for r in rows[:review_layer.MAX_EXAMPLES]],
                lang=args.lang)
            page = review_layer.insert(page, head_html, body_html)
        except (ValueError, KeyError) as exc:
            die(f"--annotate: {exc}")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(page, encoding="utf-8")

    if data_path is not None:
        one_line = lambda s: re.sub(r"[\r\n\u2028\u2029]+", " ", s)
        data_path.write_text(
            f"// Data for {one_line(args.out.name)} — replace this file to update the dashboard.\n"
            f"// Generated {one_line(now)} from {one_line(source_name)}\n"
            f"window.DASHBOARD_DATA={payload};\nwindow.DASHBOARD_META={meta_js};\n", encoding="utf-8")

    size_mb = args.out.stat().st_size / 1_048_576
    print(f"built {args.out}  ({size_mb:.2f} MB, {len(rows):,} rows)".replace(",", " "))
    if no_value:
        counts = f"{no_value:,} of {len(rows):,}".replace(",", " ")
        print(f"  note: {counts} rows have no {args.measure!r} value. They show empty in the table and are left out of the charts and the average.")
    if data_path is not None:
        d_mb = data_path.stat().st_size / 1_048_576
        print(f"  + {data_path.name}  ({d_mb:.2f} MB)  <- keep these two together\n"
              "  paired mode: replace data.js to update the numbers everywhere, no rebuild needed")
    build_size.enforce(args.out, extra_mb=0.0 if data_path is None else build_size.megabytes(data_path))
    print("  next: python3 " + _shell_arg(_verifier_path()) + " " + _shell_arg(args.out.as_posix()))


def _verifier_path() -> str:
    verifier = pathlib.Path(__file__).resolve().parent / "verify_dashboard.py"
    try:
        return verifier.relative_to(pathlib.Path.cwd().resolve()).as_posix()
    except ValueError:
        return verifier.as_posix()


def _shell_arg(arg: str) -> str:
    return f'"{arg}"' if " " in arg else arg


if __name__ == "__main__":
    main()
