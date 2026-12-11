#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build a standalone, 100% offline Tún Studio HTML file for browser-only dashboard authoring."""
from __future__ import annotations

import argparse
import html
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import build_stamp  # noqa: E402
import i18n  # noqa: E402
import tun_brand  # noqa: E402
import tun_page  # noqa: E402
from tun_core import NOT_STATED, as_script_json, fill_template  # noqa: E402

TEMPLATE = ROOT / "templates" / "studio.html"
DASHBOARD_TEMPLATE = ROOT / "templates" / "single-file-dashboard.html"
REGISTER_TEMPLATE = ROOT / "templates" / "register.html"
STRINGS = "studio"


def _embed_templates(args: argparse.Namespace, stripped_tokens: str) -> str:
    """Bundle the real dashboard and register templates (tokens + brand applied) + i18n tables."""
    def prep(path: pathlib.Path, strings_name: str) -> dict[str, object]:
        raw = tun_brand.prepare(path.read_text(encoding="utf-8"), args)
        raw = raw.replace("{{TOKEN_CSS}}", stripped_tokens)
        raw = raw.replace("{{", "[[TUN_L]]").replace("}}", "[[TUN_R]]")
        return {"template": raw, "i18n": i18n.load_all(strings_name)}

    return as_script_json({
        "dashboard": prep(DASHBOARD_TEMPLATE, "single-file-dashboard"),
        "register": prep(REGISTER_TEMPLATE, "register"),
    })


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", required=True, type=pathlib.Path, help="output HTML file path")
    ap.add_argument("--title", default="Tún Studio", help="studio title shown in header and <title>")
    ap.add_argument("--requested-by", default="", help="requester role, not a personal name")
    ap.add_argument("--source", default="", help="source description for provenance block")
    i18n.add_lang_argument(ap)
    tun_brand.add_arguments(ap)
    args = ap.parse_args(argv)

    build_ts = build_stamp.local()
    source_desc = args.source.strip() or "Tún Studio (offline browser builder)"
    requested_by = args.requested_by.strip() or NOT_STATED

    t = i18n.load(STRINGS, args.lang)
    tmpl, stripped_tokens = tun_page.prepare_template(TEMPLATE, args, t)

    out_html = fill_template(
        tmpl,
        {
            "TOKEN_CSS": stripped_tokens,
            "TITLE": html.escape(args.title),
            "SOURCE": html.escape(source_desc),
            "BUILD_TIMESTAMP": html.escape(build_ts),
            "REQUESTED_BY": html.escape(requested_by),
            "STUDIO_TEMPLATES_JSON": _embed_templates(args, stripped_tokens),
        },
        check_leftover=True,
    )

    size_mb = tun_page.write_page(args.out, out_html)

    print(f"built {args.out}  ({size_mb:.2f} MB)")
    print(f"  next: python3 {ROOT / 'tools' / 'verify_a11y.py'} {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
