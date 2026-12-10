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

import build_size  # noqa: E402
import build_stamp  # noqa: E402
import i18n  # noqa: E402
import tun_brand  # noqa: E402
import tun_tokens  # noqa: E402
from tun_core import NOT_STATED, fill_template  # noqa: E402

TEMPLATE = ROOT / "templates" / "studio.html"
STRINGS = "studio"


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
    token_css, _ = tun_tokens.load_token_css(auto_dark=True)
    tmpl = tun_brand.prepare(TEMPLATE.read_text(encoding="utf-8"), args)
    tmpl = i18n.apply(tmpl, t)

    out_html = fill_template(
        tmpl,
        {
            "TOKEN_CSS": tun_tokens.strip_css_comments(token_css),
            "TITLE": html.escape(args.title),
            "SOURCE": html.escape(source_desc),
            "BUILD_TIMESTAMP": html.escape(build_ts),
            "REQUESTED_BY": html.escape(requested_by),
        },
        check_leftover=True,
    )

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(out_html, encoding="utf-8")
    size_mb = build_size.enforce(args.out)

    print(f"built {args.out}  ({size_mb:.2f} MB)")
    print(f"  next: python3 {ROOT / 'tools' / 'verify_a11y.py'} {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
