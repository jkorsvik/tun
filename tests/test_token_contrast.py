#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Prove tools/check_token_contrast.py measures contrast ratios and catches regressions."""
from __future__ import annotations

import hashlib, pathlib, shutil, sys, tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import ROOT as REPO, Suite  # noqa: E402
import check_token_contrast as cc, tun_tokens as tok  # noqa: E402

EXPECTED = {"plugins/tun/tokens/palette.css": [("light", "--bad on --bg")]}
PALETTES = ["tools/tokens/palette-neutral.css", "plugins/tun/tokens/palette.css"]


def failures(rows):
    return sorted((r["theme"], r["label"]) for r in rows if not r["passes"])


def sha(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def with_mutated_dark(s: Suite, old: str, new: str, neutral: str, check_fn) -> None:
    real_tokens = tok.CORE_TOKENS
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="tun-contrast-"))
    try:
        for name in ("status-semantic.css", "theme-light.css", "theme-dark.css"):
            shutil.copy2(real_tokens / name, tmp / name)
        dark = tmp / "theme-dark.css"
        before, orig = sha(dark), dark.read_text(encoding="utf-8")
        mut = orig.replace(old, new)
        s.eq("the mutation applied to theme-dark.css", mut != orig, True)
        dark.write_text(mut, encoding="utf-8")
        s.eq("the mutated file really changed on disk", sha(dark) != before, True)
        tok.CORE_TOKENS = tmp
        try:
            check_fn(cc.measure(neutral))
        finally:
            tok.CORE_TOKENS = real_tokens
        dark.write_text(orig, encoding="utf-8")
        s.eq("restored byte for byte", sha(dark), before)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        tok.CORE_TOKENS = real_tokens


def main() -> int:
    s = Suite()
    for rel in PALETTES:
        css = (REPO / rel).read_text(encoding="utf-8")
        s.eq(f"{rel} defines all {len(tok.REQUIRED_SLOTS)} slots", tok.missing_slots(css), [])
        s.eq(f"{rel} defines --palette-primary-on-dark", "--palette-primary-on-dark:" in css, True)

    neutral = (REPO / PALETTES[0]).read_text(encoding="utf-8")
    rows = cc.measure(neutral)
    s.eq("every declared pair is measured, and never fewer than 36", (len(rows) == len(cc.PAIRS), len(rows) >= 36), (True, True))
    s.eq("light and dark are both covered", sorted({r["theme"] for r in rows}), ["dark", "light"])
    s.eq("nothing fails on the neutral palette", failures(rows), [])
    s.eq("no pair is unmeasurable", [r["label"] for r in rows if r["ratio"] is None], [])

    by_label = {(r["theme"], r["label"]): r for r in rows}
    s.eq("--brand in dark is the on-dark slot", cc.theme_vars(neutral, "dark")["--brand"], "var(--palette-primary-on-dark)")
    for lbl in ("--brand as link on --bg", "--ok on --bg", "--bad on --bg", "--ink on --ok-bg"):
        s.eq(f"dark {lbl} clears 4.5:1", by_label[("dark", lbl)]["ratio"] >= 4.5, True)
    s.eq("the dark status chip is a dark tint, not a light one",
         cc.theme_vars(neutral, "dark")["--ok-bg"].lower() != "var(--status-positive-bg-12)", True)

    for rel in PALETTES[1:]:
        s.eq(f"{rel}: failures match the record", failures(cc.measure((REPO / rel).read_text(encoding="utf-8"))), sorted(EXPECTED.get(rel, [])))

    def check_m1(mrows):
        mfail = failures(mrows)
        s.eq("the gate reports the reverted brand as a failure", ("dark", "--brand as link on --bg") in mfail, True)
        s.eq("and it reports exactly the pairs that read --brand", mfail,
             sorted([("dark", "--brand as link on --bg"), ("dark", "--on-brand on a --brand fill")]))
        mrow = {(r["theme"], r["label"]): r for r in mrows}[("dark", "--brand as link on --bg")]
        s.eq("with the ratio the token comment used to claim", round(mrow["ratio"], 2), 1.43)

    with_mutated_dark(s, "--brand:      var(--palette-primary-on-dark);", "--brand:      var(--palette-primary);", neutral, check_m1)
    s.eq("and the clean tree measures clean again", failures(cc.measure(neutral)), [])

    def check_m2(mrows):
        row = {(r["theme"], r["label"]): r for r in mrows}[("dark", "--ink on --ok-bg")]
        s.eq("a light chip makes the dark chip label fail", row["passes"], False)
        s.eq("at the invisible ratio the fix removed", round(row["ratio"], 2), 1.04)

    with_mutated_dark(s, "--ok-bg: #12332c;", "--ok-bg: var(--status-positive-bg-12);", neutral, check_m2)

    stripped = neutral.replace("--palette-primary-on-dark: #9CC0E8;", "")
    s.eq("the strip applied", "--palette-primary-on-dark" in stripped, False)
    s.eq("the missing slot is reported by name", tok.missing_slots(stripped), ["--palette-primary-on-dark"])

    s.eq("black on white is 21:1", round(cc.contrast(cc.to_rgb("#000000"), cc.to_rgb("#ffffff")), 2), 21.0)
    s.eq("white on white is 1:1", round(cc.contrast(cc.to_rgb("#ffffff"), cc.to_rgb("#ffffff")), 2), 1.0)
    s.eq("order does not matter",
         round(cc.contrast(cc.to_rgb("#767676"), cc.to_rgb("#ffffff")), 4),
         round(cc.contrast(cc.to_rgb("#ffffff"), cc.to_rgb("#767676")), 4))
    s.eq("a 3-digit hex expands", cc.to_rgb("#fff"), (255, 255, 255))
    s.eq("a non-hex colour is refused rather than guessed", cc.to_rgb("rgba(0,0,0,.5)"), None)

    with_mutated_dark(s, "stroke='%23DCE6F5'", "stroke='%23333333'", neutral,
                      lambda mrows: s.eq("low-contrast dark chevron fails both dark surfaces", failures(mrows),
                                         [("dark", "--select-chevron stroke on --bg"), ("dark", "--select-chevron stroke on --panel")]))
    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
