#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build a self-contained spatial view of one declared sequence."""
from __future__ import annotations

import argparse, html, math, pathlib, sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import build_size, build_stamp, feedback_link, i18n, tun_brand, tun_core, tun_tokens  # noqa: E402
from tun_core import NOT_STATED, as_script_json, die  # noqa: E402
from tun_tokens import strip_css_comments  # noqa: E402

TEMPLATE, STRINGS, MIN_STEPS, MAX_STEPS, LIMIT = ROOT / "templates" / "task-space.html", "task-space", 2, 12, 3.0


def load(path: pathlib.Path, names: dict[str, str], lang: str) -> list[dict]:
    if not path.is_file(): die(f"{path} does not exist")  # noqa: E701
    rows = tun_core.coerce_numbers(tun_core.read_rows(path))
    if not rows: die(f"{path.name} has no rows")  # noqa: E701
    header = tun_core.columns(rows)
    for role, name in names.items():
        if name not in header and f"{name}_{lang}" not in header:
            die(f"--{role} names {name!r}, which is not a column in {path.name}. Columns: {', '.join(header)}")
    if not MIN_STEPS <= len(rows) <= MAX_STEPS:
        die(f"{path.name} has {len(rows)} steps. A task space holds {MIN_STEPS} to {MAX_STEPS}; split the sequence or use a process diagram for a larger flow.")
    text = lambda row, name: str(row.get(f"{name}_{lang}", row.get(name, "")) or "").strip()  # noqa: E731
    tasks, ids, points = [], set(), set()
    for line, row in enumerate(rows, 2):
        step, label, desc = text(row, names["step"]), text(row, names["label"]), text(row, names["description"])
        if not step or not label or not desc: die(f"{path.name}:{line}: step, title and description must all be present")  # noqa: E701
        if step in ids: die(f"{path.name}:{line}: duplicate step id {step!r}; each step needs a unique id")  # noqa: E701
        ids.add(step)
        coords = []
        for axis in ("x", "y", "z"):
            val = tun_core.to_number(row.get(names[axis]))
            if val is None or not math.isfinite(float(val)):
                die(f"{path.name}:{line}: {axis.upper()} must be numeric, got {row.get(names[axis])!r}")
            if abs(float(val)) > LIMIT:
                die(f"{path.name}:{line}: {axis.upper()}={val} is outside [-3, 3]. Move the point inside the declared display volume")
            coords.append(float(val))
        pt = tuple(coords)
        if pt in points: die(f"{path.name}:{line}: another step already occupies {pt}; overlapping points would hide one of the steps")  # noqa: E701
        points.add(pt)
        tasks.append({"step": step, "label": label, "title": label, "text": desc, "pos": coords})
    return tasks


def fallback_svg(tasks: list[dict], t: dict[str, str]) -> str:
    pts = [(400 + x * 110 + z * 35, 205 - y * 82 + z * 24) for x, y, z in (task["pos"] for task in tasks)]
    out = ['<svg class="fallback-svg" viewBox="0 0 800 410" role="img" aria-labelledby="ts-t ts-d">',
           f'<title id="ts-t">{html.escape(t["svg_title"])}</title>',
           f'<desc id="ts-d">{html.escape(i18n.fill(t["svg_desc"], count=len(tasks)))}</desc>',
           *(f'<line class="fb-edge" x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}"/>'
             for (x1, y1), (x2, y2) in zip(pts, pts[1:]))]
    for i, (task, (x, y)) in enumerate(zip(tasks, pts), 1):
        anchor = "end" if x > 650 else "start" if x < 150 else "middle"
        dy = -16 if y > 205 else 25
        out.append(f'<circle class="fb-node" cx="{x:.1f}" cy="{y:.1f}" r="9"/>')
        out.append(f'<text class="fb-label" x="{x:.1f}" y="{y + dy:.1f}" text-anchor="{anchor}">{i}. {html.escape(task["label"])}</text>')
    return "\n".join(out + ["</svg>"])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--data", type=pathlib.Path, required=True)
    for flag, default in (("--step", "Step"), ("--label", "Title"), ("--description", "Description"),
                          ("--x", "X"), ("--y", "Y"), ("--z", "Z")):
        ap.add_argument(flag, default=default)
    ap.add_argument("--title", required=True)
    ap.add_argument("--source", default=""); ap.add_argument("--requested-by", default="")  # noqa: E702
    ap.add_argument("--out", type=pathlib.Path, required=True)
    ap.add_argument("--feedback-to", default="", metavar="ADDRESS_OR_ISSUE_URL", help=feedback_link.FLAG_HELP)
    i18n.add_lang_argument(ap); tun_brand.add_arguments(ap)  # noqa: E702
    args = ap.parse_args(argv)
    lang, t = args.lang, i18n.load(STRINGS, args.lang)
    tasks = load(args.data, {k: getattr(args, k) for k in ("step", "label", "description", "x", "y", "z")}, lang)
    source, built = args.source or NOT_STATED, build_stamp.naive()
    extracted = build_stamp.from_mtime(args.data, "%Y-%m-%d %H:%M", aware=False)
    feedback = ""
    if args.feedback_to:
        try: feedback = feedback_link.block(args.feedback_to, title=args.title, built=built, source=source, lang=lang)  # noqa: E701
        except ValueError as exc: die(f"--feedback-to: {exc}")  # noqa: E701
    rows = [f'<tr data-step="{html.escape(tk["step"])}"><td>{i}</td><td>{html.escape(tk["label"])}</td>'
            f'<td>{html.escape(tk["text"])}</td>'
            + "".join(f'<td class="num" data-{ax}="{v:g}">{v:g}</td>' for ax, v in zip(("x", "y", "z"), tk["pos"])) + "</tr>"
            for i, tk in enumerate(tasks, 1)]
    token_css, _ = tun_tokens.load_token_css(auto_dark=True)
    skeleton = i18n.apply(tun_brand.prepare(TEMPLATE.read_text(encoding="utf-8"), args), t)
    page = tun_core.fill_template(skeleton, {
        "{{TOKEN_CSS}}": strip_css_comments(token_css), "{{TITLE}}": html.escape(args.title),
        "{{SUBTITLE}}": html.escape(i18n.fill(t["sub_line"], count=len(tasks))),
        "{{SOURCE_DESCRIPTION}}": html.escape(source),
        "{{SOURCE_LINE}}": html.escape(i18n.fill(t["source_line"], name=source, count=len(tasks))),
        "{{EXTRACT_TIMESTAMP}}": html.escape(extracted), "{{BUILD_TIMESTAMP}}": html.escape(built),
        "{{REQUESTED_BY}}": html.escape(args.requested_by or NOT_STATED), "{{ROWS_INLINED}}": str(len(tasks)),
        "{{CAPTION}}": html.escape(t["caption"]), "{{SUMMARY}}": html.escape(t["summary"]),
        "{{NOTES}}": "".join(f"<li>{html.escape(t[k])}</li>" for k in ("note_shape", "note_interaction", "note_fallback")),
        "{{FALLBACK_SVG}}": fallback_svg(tasks, t), "{{TABLE_ROWS}}": "\n".join(rows),
        "{{TASKS_JSON}}": as_script_json(tasks), "{{FEEDBACK_BLOCK}}": feedback,
    })
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(page, encoding="utf-8")
    print(f"steps         : {len(tasks)}\nwrote         : {args.out} ({args.out.stat().st_size / 1024:.1f} KB)")
    build_size.enforce(args.out)
    print(f"  next: python3 {ROOT / 'tools' / 'verify_a11y.py'} {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
