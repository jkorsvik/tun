#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build a standalone comparison: two extracts of one measure, matched on a key."""
from __future__ import annotations

import argparse, html, pathlib, sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import build_size, build_stamp, feedback_link, i18n, review_layer, tun_brand, tun_core, tun_tokens  # noqa: E402
from tun_core import NOT_STATED, as_script_json, die  # noqa: E402
from tun_tokens import strip_css_comments  # noqa: E402

TEMPLATE, STRINGS = ROOT / "templates" / "compare-dashboard.html", "compare-dashboard"
NOJS_ROWS, MAX_BYTES, FLAT_EPSILON = 12, 40 * 1024 * 1024, 0.005


def load(path: pathlib.Path, key: str, value: str) -> tuple[dict[str, float], int]:
    if not path.is_file(): die(f"{path} does not exist")
    reader = tun_core.read_rows(path)
    if not reader: die(f"{path.name} has no rows")
    hdr = tun_core.columns(reader)
    for col in (key, value):
        if col not in hdr: die(f"{col!r} is not a column in {path.name}. Available: {', '.join(hdr)}")
    totals: dict[str, float] = {}
    for row in reader:
        if name := str(row.get(key) or "").strip():
            n = tun_core.to_number(row.get(value))
            totals[name] = totals.get(name, 0.0) + (float(n) if n is not None else 0.0)
    return totals, len(reader)


def compare(before: dict[str, float], after: dict[str, float]) -> list[dict]:
    rows = []
    for name in sorted(set(before) | set(after)):
        b, a = before.get(name), after.get(name)
        if b is None: state, d, pct = "added", a, None
        elif a is None: state, d, pct = "gone", -b, None
        else:
            d = a - b
            state = "flat" if abs(d) < FLAT_EPSILON else ("up" if d > 0 else "down")
            pct = (d / b) if b else None
        rows.append({"k": name, "b": b, "a": a, "d": d, "pct": pct, "s": state})
    return rows


def fmt(v: float | None, t: dict) -> str:
    if v is None: return "\u2013"
    s = f"{abs(v):,.1f}".rstrip("0").rstrip(".")
    return ("\u2212" if v < 0 else "") + (s.replace(",", "\u00a0").replace(".", ",") if t["dec"] == "," else s.replace(",", "\u2009"))


def signed(v: float | None, t: dict) -> str:
    return "\u2013" if v is None else (fmt(0.0, t) if abs(v) < FLAT_EPSILON else ("+" if v > 0 else "") + fmt(v, t))


def pct_text(v: float | None) -> str:
    return "\u2013" if v is None else f"{v * 100:+.1f} %".replace(".", ",")


def static_rows(rows: list[dict], t: dict) -> str:
    ranked = sorted(rows, key=lambda r: abs(r["d"] or 0), reverse=True)[:NOJS_ROWS]
    if not ranked: return f'      <tr><td colspan="6">{html.escape(t["table_caption"])}</td></tr>'
    top = max((abs(r["d"] or 0) for r in ranked), default=0) or 1
    out = []
    for r in ranked:
        st = r["s"]
        attr = f' data-status="{st}"' if st else ""
        tag = f' <span class="tag">{html.escape(t[st])}</span>' if st in ("added", "gone") else ""
        pct_w = int(round((abs(r["d"] or 0) / top) * 100))
        out.append(
            f'      <tr{attr} data-key="{html.escape(str(r["k"]))}">'
            f'<td>{html.escape(str(r["k"]))}{tag}</td>'
            f'<td class="num">{fmt(r["b"], t)}</td><td class="num">{fmt(r["a"], t)}</td>'
            f'<td class="num delta {st}"><span class="sign">{signed(r["d"], t)}</span></td>'
            f'<td class="num">{pct_text(r["pct"])}</td>'
            f'<td class="barcol"><span class="trk {st}" aria-hidden="true"><i style="width:{pct_w}%"></i></span></td></tr>'
        )
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    for f, kw in (("--before", {"type": pathlib.Path, "required": True}), ("--after", {"type": pathlib.Path, "required": True}),
                  ("--key", {"required": True}), ("--value", {"required": True}), ("--title", {"required": True}),
                  ("--before-label", {"default": ""}), ("--after-label", {"default": ""}), ("--source", {"default": ""}),
                  ("--requested-by", {"default": ""}), ("--meaning", {"choices": ("none", "up", "down"), "default": "none"}),
                  ("--lang", {"choices": ("nb", "en"), "default": "nb"}), ("--out", {"type": pathlib.Path, "required": True}),
                  ("--feedback-to", {"default": ""}), ("--annotate", {"action": "store_true"})):
        ap.add_argument(f, **kw)
    tun_brand.add_arguments(ap)
    args = ap.parse_args(argv)

    before, b_rows = load(args.before, args.key, args.value)
    after, a_rows = load(args.after, args.key, args.value)
    rows, t = compare(before, after), i18n.load(STRINGS, args.lang)
    tb, ta = sum((r["b"] or 0) for r in rows), sum((r["a"] or 0) for r in rows)
    dt = ta - tb
    added, gone = sum(1 for r in rows if r["s"] == "added"), sum(1 for r in rows if r["s"] == "gone")
    bl, al = args.before_label or t["kpi_before"], args.after_label or t["kpi_after"]
    source, req = args.source or NOT_STATED, args.requested_by or NOT_STATED
    stamp, extract = build_stamp.naive(), build_stamp.from_mtime(args.after, "%Y-%m-%d %H:%M", aware=False)
    fb = ""
    if args.feedback_to:
        try: fb = feedback_link.block(args.feedback_to, title=args.title, built=stamp, source=source, lang=args.lang)
        except ValueError as exc: die(f"--feedback-to: {exc}")

    token_css, _ = tun_tokens.load_token_css(auto_dark=True)
    page = tun_core.fill_template(i18n.apply(tun_brand.prepare(TEMPLATE.read_text("utf-8"), args), t), {
        "TOKEN_CSS": strip_css_comments(token_css), "TITLE": html.escape(args.title),
        "SUBTITLE": html.escape(f"{bl} \u2192 {al} \u00b7 {args.key} \u00b7 {len(rows)} {t['kpi_rows'].lower()}"),
        "SOURCE_DESCRIPTION": html.escape(source), "SOURCE_LINE": html.escape(source),
        "EXTRACT_TIMESTAMP": html.escape(extract), "BUILD_TIMESTAMP": html.escape(stamp),
        "REQUESTED_BY": html.escape(req), "ROWS_INLINED": str(len(rows)),
        "ROWS_BEFORE": str(b_rows), "ROWS_AFTER": str(a_rows), "KEY_LABEL": html.escape(args.key),
        "BEFORE_LABEL": html.escape(bl), "AFTER_LABEL": html.escape(al),
        "KPI_BEFORE": fmt(tb, t), "KPI_AFTER": fmt(ta, t), "KPI_DELTA": signed(dt, t),
        "KPI_DELTA_CLASS": "flat" if abs(dt) < FLAT_EPSILON else ("up" if dt > 0 else "down"),
        "KPI_ROWS": str(len(rows)), "KPI_ADDED": str(added), "KPI_GONE": str(gone),
        "KPI_PCT": pct_text((dt / tb) if tb else None), "STATIC_ROWS": static_rows(rows, t),
        "T_JSON": as_script_json({"added": t["added"], "gone": t["gone"]}),
        "COMPARISON_DATA": as_script_json({"meta": {"locale": t["num_locale"], "lang": args.lang}, "rows": rows}),
        "MEANING": args.meaning, "FEEDBACK_BLOCK": fb,
    })
    if args.annotate:
        lh, lb = review_layer.layer(
            title=args.title, file=args.out.name, built=stamp, rows=len(rows), source=source,
            keys=["key"], measure="delta", table="tbl", status_attr="data-status", key_attr="data-key",
            measures=["before", "after", "delta"],
            examples=[([html.unescape(str(r["k"]))], signed(r["d"], t)) for r in rows[:3]], lang=args.lang)
        page = review_layer.insert(page, lh, lb)

    data = page.encode("utf-8")
    if len(data) > MAX_BYTES: die(f"file is {len(data) / 1048576:.1f} MB, over 40 MB")
    args.out.parent.mkdir(parents=True, exist_ok=True); args.out.write_bytes(data)
    build_size.enforce(args.out)
    print(f"built {args.out} ({len(rows)} keys)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
