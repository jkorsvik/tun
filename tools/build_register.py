#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build a standalone register: a searchable, sortable, paged list in one HTML file."""
from __future__ import annotations

import argparse, csv, html, pathlib, sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import build_size, build_stamp, feedback_link, i18n, review_layer, tun_brand, tun_core, tun_tokens  # noqa: E402
from tun_core import NOT_STATED, as_script_json, die  # noqa: E402
from tun_tokens import strip_css_comments  # noqa: E402

TEMPLATE, STRINGS = ROOT / "templates" / "register.html", "register"
MAX_CELL, MAX_BYTES, PAGE_SIZES, PAGE_SIZE_DEFAULT, NOJS_ROWS = 400, 40 * 1024 * 1024, (25, 50, 100, 250), 50, 25


def load(path: pathlib.Path, columns: list[str], numeric: list[str]) -> tuple[list[str], list[list[str]]]:
    with path.open(newline="", encoding="utf-8-sig") as fh:
        reader = csv.reader(fh)
        header = [h.strip() for h in next(reader, [])]
        if not header: die(f"{path.name} is empty")
        if columns:
            if miss := [c for c in columns if c not in header]:
                die(f"column(s) {', '.join(miss)} not in {path.name}. Available: {', '.join(header)}")
            keep, names = [header.index(c) for c in columns], columns
        else:
            keep, names = list(range(len(header))), header
        for col in numeric:
            if col not in names: die(f"--numeric {col!r} is not one of ({', '.join(names)})")
        rows: list[list[str]] = []
        for ln, raw in enumerate(reader, 2):
            if not any(c.strip() for c in raw): continue
            cells = []
            for idx in keep:
                v = raw[idx].strip() if idx < len(raw) else ""
                if len(v) > MAX_CELL: die(f"{path.name}:{ln} has a {len(v)}-character cell (values, not paragraphs)")
                cells.append(v)
            rows.append(cells)
    return names, rows


def numeric_cell(v: str) -> float | str:
    return "" if v == "" else (v if (n := tun_core.to_number(v)) is None else float(n))


def group_key(v):
    return (0, 0, v) if (isinstance(v, (int, float)) and not isinstance(v, bool)) else (1 if str(v) == "" else 0, 1, str(v).lower())


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    for f, kw in (("--data", {"type": pathlib.Path, "required": True}), ("--title", {"required": True}),
                  ("--columns", {"default": ""}), ("--numeric", {"default": ""}), ("--group-by", {"default": ""}),
                  ("--sort", {"default": ""}), ("--desc", {"action": "store_true"}),
                  ("--page-size", {"type": int, "default": PAGE_SIZE_DEFAULT}), ("--source", {"default": ""}),
                  ("--requested-by", {"default": ""}), ("--out", {"type": pathlib.Path, "required": True}),
                  ("--feedback-to", {"default": ""}), ("--annotate", {"action": "store_true"})):
        ap.add_argument(f, **kw)
    i18n.add_lang_argument(ap); tun_brand.add_arguments(ap)
    args = ap.parse_args(argv)
    t = i18n.load(STRINGS, args.lang)
    if not args.data.is_file(): die(f"{args.data} not found")
    if not TEMPLATE.is_file(): die(f"template missing: {TEMPLATE}")
    if args.page_size not in PAGE_SIZES: die(f"--page-size must be in {PAGE_SIZES}")

    cols = [c.strip() for c in args.columns.split(",") if c.strip()]
    num_names = [c.strip() for c in args.numeric.split(",") if c.strip()]
    names, rows = load(args.data, cols, num_names)
    if not rows: die(f"{args.data.name} has no rows")
    numeric = {names.index(c) for c in num_names}
    if args.sort and args.sort not in names: die(f"--sort {args.sort!r} not in ({', '.join(names)})")
    if args.group_by and args.group_by not in names: die(f"--group-by {args.group_by!r} not in ({', '.join(names)})")
    sort_col = names.index(args.sort) if args.sort else 0
    group_col = names.index(args.group_by) if args.group_by else None
    sort_dir = -1 if args.desc else 1

    packed = [[numeric_cell(r[c]) if c in numeric else r[c] for c in range(len(names))] for r in rows]
    rows_sorted = sorted(range(len(packed)), key=lambda i: (packed[i][sort_col] == "",
                         packed[i][sort_col] if sort_col in numeric else str(packed[i][sort_col]).lower()))
    if sort_dir < 0: rows_sorted.reverse()
    if group_col is not None: rows_sorted.sort(key=lambda i: group_key(packed[i][group_col]))

    g_counts, g_sums = {}, {}
    if group_col is not None:
        for r in packed:
            k = r[group_col]; g_counts[k] = g_counts.get(k, 0) + 1
            acc = g_sums.setdefault(k, [0] * len(names))
            for c in numeric:
                if isinstance(r[c], (int, float)) and not isinstance(r[c], bool): acc[c] += r[c]

    meta: dict = {"columns": names, "numeric": sorted(numeric), "pageSize": args.page_size,
                  "pageSizes": list(PAGE_SIZES), "sortCol": sort_col, "sortDir": sort_dir, "rows": len(packed)}
    strings = {k: t[k] for k in ("rows_shown", "rows_empty", "sort_label", "sort_asc", "sort_desc")}
    strings.setdefault("locale", t.get("num_locale", "nb-NO"))
    if group_col is not None:
        meta["groupCol"] = group_col
        strings["groupRows"], strings["groupRowsOne"] = t["group_rows"], t["group_rows_one"]

    num = lambda v: f"{v:,}".replace(",", "\u00a0") if t["dec"] == "," else f"{v:,}"
    def sum_txt(v: float) -> str:
        s = f"{abs(v):,.1f}".rstrip("0").rstrip(".")
        return ("\u2212" if v < 0 else "") + (s.replace(",", "\u00a0").replace(".", ",") if t["dec"] == "," else s.replace(",", "\u2009"))

    head = "".join(
        f'<th scope="col"{" class=\"num\"" if i in numeric else ""} aria-sort="{("descending" if sort_dir < 0 else "ascending") if i == sort_col else "none"}">'
        f'<button type="button">{html.escape(n)}<span class="caret" aria-hidden="true">'
        f'{("\u25be" if sort_dir < 0 else "\u25b4") if i == sort_col else ""}</span></button></th>'
        for i, n in enumerate(names))
    static_out, last = [], object()
    for idx in rows_sorted[:NOJS_ROWS]:
        if group_col is not None and (gk := packed[idx][group_col]) != last:
            cnt = g_counts[gk]
            mt = " · ".join([i18n.fill(t["group_rows"] if cnt != 1 else t["group_rows_one"], n=num(cnt)),
                             *(f"{html.escape(names[c])} {sum_txt(g_sums[gk][c])}" for c in sorted(numeric))])
            static_out.append(f'<tr class="grp"><th scope="colgroup" colspan="{len(names)}"><span class="grpname">{html.escape(str(gk))}</span><span class="grpmeta">{mt}</span></th></tr>')
            last = gk
        static_out.append("<tr>" + "".join(f'<td{" class=\"num\"" if i in numeric else ""} data-label="{html.escape(names[i])}">{html.escape(str(val))}</td>' for i, val in enumerate(rows[idx])) + "</tr>")

    built, extracted = build_stamp.naive(), build_stamp.from_mtime(args.data, "%Y-%m-%d %H:%M", aware=False)
    source = i18n.fill(t["source_line"], name=args.source or args.data.name, rows=num(len(packed)), cols=len(names))
    fb = ""
    if args.feedback_to:
        try: fb = feedback_link.block(args.feedback_to, title=args.title, built=built, source=source, lang=args.lang)
        except ValueError as exc: die(f"--feedback-to: {exc}")
    token_css, _ = tun_tokens.load_token_css(auto_dark=True)
    page = tun_core.fill_template(i18n.apply(tun_brand.prepare(TEMPLATE.read_text("utf-8"), args), t), {
        "TOKEN_CSS": strip_css_comments(token_css), "TITLE": html.escape(args.title),
        "SOURCE_DESCRIPTION": html.escape(source), "EXTRACT_TIMESTAMP": extracted,
        "BUILD_TIMESTAMP": built, "REQUESTED_BY": html.escape(args.requested_by or NOT_STATED),
        "ROWS_INLINED": num(len(packed)), "COLUMNS_INLINED": num(len(names)),
        "PAGE_SIZE_OPTIONS": "".join(f'<option value="{n}"{" selected" if n == args.page_size else ""}>{n}</option>' for n in PAGE_SIZES),
        "NOJS_NOTE": html.escape(i18n.fill(t["nojs_body"], shown=num(min(NOJS_ROWS, len(packed))), total=num(len(packed)))),
        "NOJS_HEAD": head, "NOJS_ROWS": "".join(static_out),
        "SORT_OPTIONS": "".join(f'<option value="{i}"{" selected" if i == sort_col else ""}>{html.escape(n)}</option>' for i, n in enumerate(names)),
        "REGISTER_META": as_script_json(meta), "REGISTER_ROWS": as_script_json(packed),
        "REGISTER_STRINGS": as_script_json(strings), "FEEDBACK_BLOCK": fb,
    })
    if args.annotate:
        keys = [n for i, n in enumerate(names) if i not in numeric] or [names[0]]
        try:
            lh, lb = review_layer.layer(
                title=args.title, file=args.out.name, built=built, rows=len(packed), source=source, keys=keys, measure="",
                examples=[([str(packed[i][names.index(k)]) for k in keys], "") for i in rows_sorted[:review_layer.MAX_EXAMPLES]],
                table="tbl", cell_attr="data-label", measures=[n for i, n in enumerate(names) if i in numeric], lang=args.lang)
            page = review_layer.insert(page, lh, lb)
        except (ValueError, KeyError) as exc: die(f"--annotate: {exc}")

    args.out.parent.mkdir(parents=True, exist_ok=True); args.out.write_text(page, "utf-8")
    if (sz := args.out.stat().st_size) > MAX_BYTES: die(f"{args.out} is {sz / 1048576:.1f} MB, above 40 MB")
    print(f"wrote : {args.out} ({num(len(packed))} rows, {sz / 1024:.1f} KB)")
    build_size.enforce(args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
