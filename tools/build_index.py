#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build the front page of a folder: one card per built file, read from its own provenance."""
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
import tun_core  # noqa: E402
import tun_tokens  # noqa: E402
from tun_core import NOT_STATED, die  # noqa: E402
from tun_tokens import strip_css_comments  # noqa: E402

TEMPLATE = ROOT / "templates" / "index.html"
STRINGS = "index"
MAX_BYTES = 40 * 1024 * 1024
FIELDS = {
    "source": re.compile(r"^\s*Source data\s*:\s*(.+?)\s*$", re.M),
    "built": re.compile(r"^\s*Built\s*:\s*(.+?)\s*$", re.M),
    "requested": re.compile(r"^\s*Requested by\s*:\s*(.+?)\s*$", re.M),
}
TITLE = re.compile(r"<title>(.*?)</title>", re.S | re.I)
H1 = re.compile(r"<h1[^>]*>(.*?)</h1>", re.S | re.I)
TAG = re.compile(r"<[^>]+>")


def read_card(path: pathlib.Path, t: dict) -> dict | None:
    with path.open("rb") as fh:
        head = fh.read(8 << 10).decode("utf-8", "replace")
    if "PROVENANCE" not in head:
        return None
    f = {k: (m.group(1).strip() if (m := pat.search(head)) else "") for k, pat in FIELDS.items()}
    tm = TITLE.search(head) or H1.search(head)
    title = html.unescape(TAG.sub("", tm.group(1))).strip() if tm else ""
    return {
        "file": path.name, "title": title or path.stem,
        "source": f["source"] or t["unknown"], "built": f["built"] or t["unknown"],
        "requested": f["requested"] or t["unknown"], "size": path.stat().st_size, "state": "built",
    }


def card_html(c: dict, t: dict) -> str:
    sz = f"{c['size'] / 1048576:.1f} MB" if c["size"] >= 1048576 else f"{max(1, round(c['size'] / 1024))} kB"
    facts = (("field_source", c["source"]), ("field_built", c["built"]),
             ("field_requested", c["requested"]), ("field_size", sz))
    rows = "".join(f"<dt>{html.escape(t[k])}</dt><dd>{html.escape(str(v))}</dd>" for k, v in facts)
    return (f'    <li class="{"card" if c["state"] == "built" else "card bare"}">\n'
            f'      <h3><a href="{html.escape(c["file"], quote=True)}">{html.escape(c["title"])}</a></h3>\n'
            f'      <dl class="facts">{rows}</dl>\n    </li>')


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dir", type=pathlib.Path, default=pathlib.Path("."))
    ap.add_argument("--title", default="")
    ap.add_argument("--include", default="", metavar="GLOB")
    ap.add_argument("--requested-by", default="")
    ap.add_argument("--lang", choices=("nb", "en"), default="nb")
    ap.add_argument("--out", type=pathlib.Path, default=None)
    tun_brand.add_arguments(ap)
    args = ap.parse_args(argv)

    folder = args.dir
    if not folder.is_dir():
        die(f"{folder} is not a folder")
    out = args.out or (folder / "index.html")
    t = i18n.load(STRINGS, args.lang)
    files: list[pathlib.Path] = []
    for pat in ["*.html", *([args.include] if args.include else [])]:
        for p in sorted(folder.glob(pat)):
            if p.is_file() and p.resolve() != out.resolve() and p not in files and not p.name.endswith(".fragment.html"):
                files.append(p)
    files.sort(key=lambda p: p.name.lower())

    cards, bare = [], []
    for p in files:
        c = read_card(p, t)
        (cards if c else bare).append(c or {"file": p.name, "state": "bare", "size": p.stat().st_size})
    fname = html.escape(folder.name)
    sub = (i18n.fill(t["sub_line_one"], folder=fname) if len(cards) == 1
           else i18n.fill(t["sub_line"], folder=fname, count=len(cards)) if cards
           else i18n.fill(t["sub_line_none"], folder=fname))
    body_cards = "\n".join(card_html(c, t) for c in cards) or f'    <li class="empty">{html.escape(t["empty"])}</li>'
    bare_sec = ""
    if bare:
        items = "\n".join(
            f'    <li class="card bare">\n      <h3><a href="{html.escape(c["file"], quote=True)}">'
            f'{html.escape(c["file"])}</a></h3>\n    </li>' for c in bare)
        bare_sec = (f'  <h2 id="bare">{html.escape(t["head_bare"])}</h2>\n'
                    f'  <p class="note">{html.escape(t["note_bare"])}</p>\n'
                    f'  <ul class="list">\n{items}\n  </ul>')

    token_css, _ = tun_tokens.load_token_css(auto_dark=True)
    skeleton = i18n.apply(tun_brand.prepare(TEMPLATE.read_text(encoding="utf-8"), args), t)
    page = tun_core.fill_template(skeleton, {
        "TOKEN_CSS": strip_css_comments(token_css), "TITLE": html.escape(args.title or folder.name),
        "SUBTITLE": html.escape(sub), "FOLDER": html.escape(folder.resolve().name),
        "BUILD_TIMESTAMP": html.escape(build_stamp.naive()),
        "REQUESTED_BY": html.escape(args.requested_by or NOT_STATED),
        "COUNT_ARTEFACTS": str(len(cards)), "COUNT_BARE": str(len(bare)),
        "CARDS": body_cards, "BARE_SECTION": bare_sec,
    })
    if "<script" in page.lower():
        die("the index page must contain no script")
    data = page.encode("utf-8")
    if len(data) > MAX_BYTES:
        die(f"the page is {len(data) / 1048576:.1f} MB, over the 40 MB ceiling")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    print(f"built {out}  ({len(cards)} file(s) with a provenance block, {len(bare)} without)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
