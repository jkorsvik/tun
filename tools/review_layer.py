#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""review_layer.py — optional TUN-REVIEW 1 annotation layer injected by `--annotate`."""
from __future__ import annotations

import html, json, pathlib

import i18n, tun_core

PARTIAL = pathlib.Path(__file__).resolve().parents[1] / "templates" / "_annotate.html"
STYLE_MARK, BODY_MARK = "<!--TUN-ANNOTATE-STYLE-->", "<!--TUN-ANNOTATE-BODY-->"
FLAG_HELP = ("optional: let the reader comment on rows inside the file and hand the "
             "comments back as a text block (see tools/read_review.py)")
FORMAT, MAX_EXAMPLES = "TUN-REVIEW 1", 3
_SCRIPT_KEYS = ("btn_on", "btn_off", "hint", "count_none", "count_one", "count_other",
                "row", "add", "cancel", "ask", "added", "remove", "copied", "copy_manual", "annotated")


def header_lines(*, title: str, file: str, built: str, rows: int, source: str,
                 keys: list[str], measure: str) -> list[str]:
    return [FORMAT, f"artefact: {title}", f"file: {file}", f"built: {built}",
            f"rows: {rows}", f"source: {source}", f"keys: {', '.join(keys)}", f"measure: {measure}"]


def _example(values: list[str], measure_text: str, comment: str) -> str:
    return "\n".join(["row: " + " | ".join(values), *([f"value: {measure_text}"] if measure_text else []), f"comment: {comment}"])


def layer(*, title: str, file: str, built: str, rows: int, source: str,
          keys: list[str], measure: str, examples: list[tuple[list[str], str]],
          table: str = "tbl", cell_attr: str = "", measures: list[str] | None = None,
          status_attr: str = "", key_attr: str = "",
          lang: str = i18n.DEFAULT_LANG) -> tuple[str, str]:
    text = tun_core.strip_licence_header(PARTIAL.read_text(encoding="utf-8"))
    if STYLE_MARK not in text or BODY_MARK not in text:
        raise ValueError(f"{PARTIAL.name}: missing {STYLE_MARK} or {BODY_MARK}")
    head, body = text.split(BODY_MARK)
    head = head.replace(STYLE_MARK, "")
    t, tables = i18n.load("_annotate", lang), i18n.load_all("_annotate")
    for other in i18n.LANGS:
        if set(tables[other]) != set(t):
            raise ValueError(f"templates/i18n/_annotate.strings: {other} keys differ")
    identity = header_lines(title=title, file=file, built=built, rows=rows, source=source, keys=keys, measure=measure)
    shown = [_example(v, m, t["your_comment"]) for v, m in examples[:MAX_EXAMPLES]] or [
        _example([t["your_row"]] * max(1, len(keys)), "", t["your_comment"])]
    head_html = i18n.apply(head, t).strip()
    config = {
        "title": title, "file": file, "built": built, "rows": rows, "source": source,
        "keys": keys, "measure": measure, "table": table, "cellAttr": cell_attr,
        "measures": measures or [], "statusAttr": status_attr, "keyAttr": key_attr,
        "t": {k: t[k] for k in _SCRIPT_KEYS},
    }
    config_js = json.dumps(config, ensure_ascii=False).replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    body_html = (i18n.apply(body, t).strip()
                 .replace("{{ANNOTATE_HEADER}}", html.escape("\n".join(identity) + "\n"))
                 .replace("{{ANNOTATE_EXAMPLES}}", html.escape("\n--\n".join(shown)))
                 .replace("{{ANNOTATE_CONFIG}}", config_js))
    left = [m for m in ("{{ANNOTATE_CONFIG}}", "{{ANNOTATE_HEADER}}", "{{ANNOTATE_EXAMPLES}}") if m in body_html or m in head_html]
    if left:
        raise ValueError(f"review layer placeholders not substituted: {left}")
    return head_html, body_html


def insert(page: str, head_html: str, body_html: str) -> str:
    for tag in ("</head>", "</body>"):
        if tag not in page:
            raise ValueError(f"the artefact has no {tag}; the review layer needs one")
    return page.replace("</head>", head_html + "\n</head>", 1).replace("</body>", body_html + "\n</body>", 1)
