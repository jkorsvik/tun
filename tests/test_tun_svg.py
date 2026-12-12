#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""test_tun_svg.py — unit tests for tools/tun_svg.py shared SVG helpers.

Stdlib only:

    python3 tests/test_tun_svg.py
"""
from __future__ import annotations

import io
import pathlib
import sys
from contextlib import redirect_stderr

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "tools"))

import tun_svg  # noqa: E402

passed = failed = 0


def chk(label: str, cond: bool, detail: str = "") -> None:
    global passed, failed
    if cond:
        passed += 1
        print(f"  PASS {label}")
    else:
        failed += 1
        print(f"  FAIL {label}" + (f" — {detail}" if detail else ""))


def main() -> int:
    print("svg_open")
    lines = tun_svg.svg_open(800, 400, "sc", "Title <&>", "Desc <x>")
    chk("default attrs", lines[0] == '<svg viewBox="0 0 800 400" role="img" aria-labelledby="sc-t sc-d">')
    chk("escapes title", lines[1] == '<title id="sc-t">Title &lt;&amp;&gt;</title>')
    chk("escapes desc with id", lines[2] == '<desc id="sc-d">Desc &lt;x&gt;</desc>')

    spark = tun_svg.svg_open(160, 40, "s-kpi", "KPI", "Trend", preserve="none", cls="spark", desc_id=False)
    chk("cls + preserve + desc_id=False",
        spark[0] == '<svg class="spark" viewBox="0 0 160 40" role="img" aria-labelledby="s-kpi-t" preserveAspectRatio="none">'
        and spark[2] == "<desc>Trend</desc>")

    print("\ncheck_max_label")
    tun_svg.check_max_label("short", 10, "f.csv:2")
    chk("accepts label within ceiling", True)
    buf = io.StringIO()
    try:
        with redirect_stderr(buf):
            tun_svg.check_max_label("x" * 12, 10, "f.csv:3", subject="the task name")
        chk("refuses label over ceiling", False, "did not exit")
    except SystemExit as exc:
        msg = buf.getvalue()
        chk("exits 2 on overflow", exc.code == 2, f"code={exc.code}")
        chk("message names location and ceiling", "f.csv:3: the task name is 12 characters, past the 10 ceiling." in msg, msg)

    buf = io.StringIO()
    try:
        with redirect_stderr(buf):
            tun_svg.check_max_label("x" * 35, 34, "t.csv:4", subject=repr("x" * 35),
                                    sep=";", reason="past 34 overlaps the bars.")
        chk("refuses custom sep/reason", False, "did not exit")
    except SystemExit as exc:
        msg = buf.getvalue()
        chk("custom sep and reason preserved",
            exc.code == 2 and "characters; past 34 overlaps the bars." in msg, msg)

    print("\nRAMP & ramp_css")
    chk("CHAR_W is 7.4", tun_svg.CHAR_W == 7.4)
    chk("RAMP has 5 distinct hex steps", len(tun_svg.RAMP) == 5 and len(set(tun_svg.RAMP)) == 5)
    bands = [{"band": 0, "fill": "#eeeeee", "dark": "#111111", "ink": "#0a0a0a", "dark_ink": "#ffffff"}]
    chk("ramp_css without val_cls",
        tun_svg.ramp_css(bands, "cal") == ".cal-b0{fill:#eeeeee}\n.sw.cal-b0{background:#eeeeee}")
    chk("ramp_css with val_cls and dark indent",
        tun_svg.ramp_css(bands, "hm", val_cls="hm-val", indent="  ", dark=True)
        == "  .hm-b0{fill:#111111}\n  .hm-b0 .hm-val{fill:#ffffff}\n  .sw.hm-b0{background:#111111}")

    print("\n" + "─" * 60)
    print(f"{passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
