#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every showcase card must carry the current page for its own example."""
from __future__ import annotations

import argparse, pathlib, re, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from build_showcase import decode_live, inline_siblings, read_example  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]
CARD = re.compile(r'<li class="card" id="example-([^"]+)"(?: data-live="([^"]+)")? data-num="([^"]+)"')


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--showcase", default=str(ROOT / "examples" / "54-showcase" / "oversikt.html"))
    ap.add_argument("--examples", default=str(ROOT / "examples"))
    args = ap.parse_args(argv)
    showcase = pathlib.Path(args.showcase)
    if not showcase.is_file():
        print(f"FAIL: no showcase at {showcase}"); return 1  # noqa: E702
    rows = CARD.findall(showcase.read_text(encoding="utf-8"))
    if not rows:
        print("FAIL: the showcase has no readable cards, so this check proves nothing"); return 1  # noqa: E702
    cards = {num: (payload, actual) for num, payload, actual in rows}
    folder, own_dir = pathlib.Path(args.examples), showcase.resolve().parent
    examples = [e for e in (read_example(p) for p in sorted(folder.iterdir()) if p.is_dir()) if e and e["dir"].resolve() != own_dir]
    if not examples:
        print("FAIL: no examples resolved, so this check proves nothing"); return 1  # noqa: E702
    stale = ["two or more cards use the same example id"] if len(rows) != len(cards) else []
    known = {e["slug"].split("-")[0] for e in examples}
    stale += [f"example {n}: card has no source example" for n in sorted(set(cards) - known)]
    embedded = selected = 0
    for ex in examples:
        num = ex["slug"].split("-")[0]
        if (entry := cards.get(num)) is None:
            stale.append(f"example {num}: no card"); continue  # noqa: E702
        payload, actual = entry
        if actual != num: stale.append(f"example {num}: card label says {actual}")  # noqa: E701
        if ex["page"] is None:
            if payload: stale.append(f"example {num}: has a payload but no selected page")  # noqa: E701
            continue
        selected += 1
        if not payload:
            stale.append(f"example {num}: selected page has no embedded payload"); continue  # noqa: E702
        embedded += 1
        try:
            decoded = decode_live(payload)
        except Exception:
            stale.append(f"example {num}: not valid base64 gzip content"); continue  # noqa: E702
        if decoded != inline_siblings(ex["page"]):
            stale.append(f"example {num}: payload differs from {ex['page'].name}")
    print(f"cards: {len(cards)}; examples: {len(examples)}\nembedded payloads: {embedded}; selected pages: {selected}")
    if stale:
        print("".join(f"  ✗ {r}\n" for r in stale[:12]) + f"FAIL: {len(stale)} card/payload problem(s). Build the showcase last, after every page it embeds is final.")
        return 1
    print(f"PASS: every example has one card, and every selected page is embedded byte for byte ({embedded})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
