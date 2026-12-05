#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Structural regression tests for the portable presentation and its template."""
from __future__ import annotations

import pathlib
import re
import sys
from html.parser import HTMLParser
from typing import Optional

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _harness  # noqa: E402
import i18n  # noqa: E402
import tun_brand  # noqa: E402
import verify_standalone_core as core  # noqa: E402

REPO = _harness.ROOT
DECKS = {
    "presentation": (REPO / "examples" / "18-portable-slide-deck" / "maalebandet.html", 15),
    "template": (REPO / "templates" / "portable-slide-deck.html", 3),
    "detail-overlay-variant": (REPO / "examples" / "21-slide-deck-detail-overlay" / "detail-overlay-pattern.html", 4),
}
REQUIRED_IDS = {"rail", "railnav", "controls", "nprev", "counter", "nnext", "fullscreen", "progress", "toast", "js-warning"}
MOBILE_FRAGS = ("viewport-fit=cover", "height:100dvh", "env(safe-area-inset-bottom)",
                "@media(hover:none),(pointer:coarse)", "@media(orientation:portrait)", "@media(orientation:landscape)", "min-width:48px")
NAV_FRAGS = ("prevButton.onclick", "nextButton.onclick", "ArrowRight", "ArrowLeft", "PageDown", "PageUp",
             "touchstart", "touchend", "history.replaceState")
FS_FRAGS = ("requestFullscreen", "webkitRequestFullscreen", "exitFullscreen", "webkitExitFullscreen",
            "fullscreenchange", "webkitfullscreenchange", "notify(")
NOJS_FRAGS = ('document.documentElement.className+=" js"', "html:not(.js) .slide:first-of-type",
              "html:not(.js) #rail", "html.js #js-warning", "Begrenset forhåndsvisning")


class DeckParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.ids: list[str] = []
        self.slides: list[dict[str, Optional[str]]] = []
        self.references: list[tuple[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        vals = dict(attrs)
        if vals.get("id"):
            self.ids.append(vals["id"] or "")
        if "slide" in (vals.get("class") or "").split():
            self.slides.append(vals)
        for name in (() if tag == "a" else ("src", "href")):
            if vals.get(name):
                self.references.append((name, vals[name] or ""))


def main() -> int:
    s = _harness.Suite()
    nb = i18n.load("portable-slide-deck", "nb")
    loaded: dict[str, tuple[str, DeckParser]] = {}
    for name, (path, expected_slides) in DECKS.items():
        s.chk(path.is_file(), f"{name}: file exists", str(path))
        text = i18n.apply(tun_brand.apply(path.read_text("utf-8")), nb)
        parser = DeckParser(); parser.feed(text); parser.close()
        loaded[name] = (text, parser)

        ext = [f"{a}={v!r}" for a, v in parser.references if v.startswith(("//", "http://", "https://"))]
        s.chk("<!DOCTYPE html>" in text and core.check_self_contained(text)[0]
              and not re.search(r"@import\s", text) and not re.search(r"url\s*\(", text) and not ext,
              f"{name}: single self-contained HTML", str(ext[:3]))
        s.chk(len(parser.slides) == expected_slides and all(sl.get("data-sec") for sl in parser.slides),
              f"{name}: {expected_slides} slides each with data-sec", f"got {len(parser.slides)}")
        dups = sorted({v for v in parser.ids if parser.ids.count(v) > 1})
        s.eq(f"{name}: ids are unique", dups, [])
        s.chk(REQUIRED_IDS.issubset(parser.ids), f"{name}: required controls exist", str(REQUIRED_IDS - set(parser.ids)))
        for group, frags in (("mobile viewport", MOBILE_FRAGS), ("navigation modes", NAV_FRAGS),
                             ("fullscreen paths", FS_FRAGS), ("no-JS fallback", NOJS_FRAGS)):
            missing = [f for f in frags if f not in text]
            s.chk(not missing, f"{name}: {group} present", str(missing))
        for gate in (core.check_no_stray_script_text, core.check_no_target_driven_visibility, core.check_no_scroll_persistent_positioning):
            ok, msg = gate(text)
            s.chk(ok, f"{name}: {gate.__name__}", msg)
        touch_blocks = re.findall(r"@media\(hover:none\),\(pointer:coarse\)\{(.*?)\n\}", text, flags=re.DOTALL)
        s.chk(bool(touch_blocks) and not any("#controls{display:none" in b for b in touch_blocks),
              f"{name}: scripts do not hide controls on touch devices")

    pres_text = loaded["presentation"][0]
    counters = re.findall(r'<div class="num"(?P<attrs>[^>]*)>(?P<text>[^<]+)</div>', pres_text)
    s.chk(len(counters) > 0, "presentation: has static counter elements")
    for attrs, value in counters:
        target = re.search(r'data-to="([0-9]+)"', attrs)
        if not target:
            continue
        divisor = re.search(r'data-div="([0-9]+)"', attrs)
        suffix = re.search(r'data-suffix="([^"]*)"', attrs)
        raw = int(target.group(1))
        expected = (f"{raw / int(divisor.group(1)):.{len(divisor.group(1)) - 1}f}".replace(".", ",") if divisor else str(raw))
        expected += suffix.group(1) if suffix else ""
        s.eq(f"presentation counter {value}", value, expected)
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
