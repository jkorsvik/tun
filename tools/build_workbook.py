#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build a standalone multi-view tabbed workbook HTML file from two or more Tún HTML artefacts."""
from __future__ import annotations

import argparse
import html
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import build_stamp  # noqa: E402
import i18n  # noqa: E402
import tun_brand  # noqa: E402
import tun_page  # noqa: E402
from tun_core import NOT_STATED, as_script_json, die, fill_template  # noqa: E402

TEMPLATE = ROOT / "templates" / "workbook.html"
STRINGS = "workbook"


def parse_tab_spec(spec: str) -> tuple[str, pathlib.Path]:
    """Parse 'Label=path/to/artefact.html' or 'path/to/artefact.html'."""
    if "=" in spec:
        label, _, raw_path = spec.partition("=")
        path = pathlib.Path(raw_path.strip())
        clean_label = label.strip() or path.stem
        return clean_label, path
    path = pathlib.Path(spec.strip())
    return path.stem, path


def build_tab_buttons(tabs: list[tuple[str, pathlib.Path, str]]) -> str:
    lines = []
    for idx, (label, _path, _content) in enumerate(tabs):
        selected = "true" if idx == 0 else "false"
        tabindex = "0" if idx == 0 else "-1"
        lines.append(
            f'    <button type="button" class="tab-btn" role="tab" '
            f'id="tab-{idx}" aria-selected="{selected}" aria-controls="panel-{idx}" '
            f'tabindex="{tabindex}">{html.escape(label)}</button>'
        )
    return "\n".join(lines)


def build_tab_panels(tabs: list[tuple[str, pathlib.Path, str]]) -> str:
    lines = []
    for idx, (label, _path, _content) in enumerate(tabs):
        hidden_attr = "" if idx == 0 else " hidden"
        esc_label = html.escape(label, quote=True)
        lines.append(
            f'    <div class="view-panel" role="tabpanel" id="panel-{idx}" '
            f'aria-labelledby="tab-{idx}"{hidden_attr}>\n'
            f'      <iframe class="view-frame" title="{esc_label}" '
            f'sandbox="allow-scripts allow-popups allow-downloads" '
            f'referrerpolicy="no-referrer"></iframe>\n'
            f'    </div>'
        )
    return "\n".join(lines)


def build_nojs_list(tabs: list[tuple[str, pathlib.Path, str]]) -> str:
    lines = []
    for label, path, _content in tabs:
        lines.append(f'      <li><strong>{html.escape(label)}</strong> ({html.escape(path.name)})</li>')
    return "\n".join(lines)


def main(argv: list[str] | None = None, *, prog: str | None = None) -> int:
    ap = argparse.ArgumentParser(prog=prog, description=__doc__)
    ap.add_argument("--title", required=True, help="workbook title shown in the header and <title>")
    ap.add_argument("--tab", action="append", default=[], metavar="[LABEL=]PATH",
                    help="repeatable input HTML artefact (at least 2 required); "
                         "format 'Label=path/to/file.html' or 'path/to/file.html'")
    ap.add_argument("--out", required=True, type=pathlib.Path, help="output HTML file path")
    ap.add_argument("--source", default="", help="source description (default: comma-joined input filenames)")
    ap.add_argument("--requested-by", default="", help="requester role, not a personal name")
    i18n.add_lang_argument(ap)
    tun_brand.add_arguments(ap)
    ap.add_argument("--theme", default="", metavar="BRAND_JSON",
                    help="optional path to brand.json applied via tools/theme.py")
    args = ap.parse_args(argv)

    if len(args.tab) < 2:
        die(f"workbook requires at least 2 --tab inputs (got {len(args.tab)})")

    loaded_tabs: list[tuple[str, pathlib.Path, str]] = []
    for raw in args.tab:
        label, path = parse_tab_spec(raw)
        if not path.is_file():
            die(f"tab input does not exist: {path}")
        if path.suffix.lower() != ".html":
            die(f"tab input must be an .html file: {path}")
        content = path.read_text(encoding="utf-8")
        if re.search(r'<script[^>]+src=["\'](?:\./)?data\.js["\']', content, re.I):
            die(f"{path}: paired-mode dashboard references sibling data.js, which cannot load inside a workbook srcdoc iframe. Rebuild it in bundled mode first.")
        loaded_tabs.append((label, path, content))

    newest = max((p for _, p, _ in loaded_tabs), key=lambda p: p.stat().st_mtime)
    extract_ts = build_stamp.from_mtime(newest)
    build_ts = build_stamp.local()
    source_desc = args.source.strip() or ", ".join(p.name for _, p, _ in loaded_tabs)
    requested_by = args.requested_by.strip() or NOT_STATED

    t = i18n.load(STRINGS, args.lang)
    tmpl, token_css = tun_page.prepare_template(TEMPLATE, args, t)

    views_payload = [
        {"label": label, "filename": path.name, "html": content}
        for label, path, content in loaded_tabs
    ]

    out_html = fill_template(
        tmpl,
        {
            "TOKEN_CSS": token_css,
            "TITLE": html.escape(args.title),
            "SOURCE": html.escape(source_desc),
            "EXTRACT_TIMESTAMP": html.escape(extract_ts),
            "BUILD_TIMESTAMP": html.escape(build_ts),
            "REQUESTED_BY": html.escape(requested_by),
            "TAB_COUNT": str(len(loaded_tabs)),
            "TAB_BUTTONS": build_tab_buttons(loaded_tabs),
            "TAB_PANELS": build_tab_panels(loaded_tabs),
            "NOJS_TAB_LIST": build_nojs_list(loaded_tabs),
            "WORKBOOK_DATA": as_script_json(views_payload),
        },
        check_leftover=True,
    )

    if args.theme:
        try:
            import theme  # noqa: E402
        except ImportError as exc:
            die(f"--theme requires tools/theme.py: {exc}")
        out_html = theme.apply_theme_to_html(out_html, theme.load_theme(args.theme))

    size_mb = tun_page.write_page(args.out, out_html)

    print(f"built {args.out}  ({len(loaded_tabs)} views, {size_mb:.2f} MB)")
    print(f"  next: python3 {ROOT / 'tools' / 'verify_a11y.py'} {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
