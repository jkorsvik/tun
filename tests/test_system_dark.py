#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""System dark mode: auto_dark_css parity, explicit data-theme override, print paper guard, mutations."""
from __future__ import annotations

import pathlib, re, sys, tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import ROOT as REPO, Suite  # noqa: E402
import tun_tokens as tok  # noqa: E402

DEMO = REPO / "examples" / "05-theme-toggle-demo" / "theme-toggle-demo.html"
PRINT_PAGES = [REPO / "examples" / p for p in ("45-smallmultiples/smaaflater.html", "42-funnel/tratt.html", "35-timeline/tidslinje.html")]
MEDIA = "@media screen and (prefers-color-scheme: dark){"


def rgb(value: str) -> str:
    return "#%02x%02x%02x" % tuple(int(x) for x in value[value.index("(") + 1:value.index(")")].split(",")[:3])


def rendered(page, theme: str | None = None) -> dict[str, str]:
    page.add_style_tag(content="*,*::before,*::after{transition:none!important;animation:none!important}")
    page.evaluate("t => t===null ? document.documentElement.removeAttribute('data-theme') : document.documentElement.setAttribute('data-theme', t)", theme)
    return page.evaluate("() => ({token: getComputedStyle(document.documentElement).getPropertyValue('--bg').trim(), body: getComputedStyle(document.body).backgroundColor})")


def main() -> int:
    s = Suite()
    dark_css = (tok.CORE_TOKENS / "theme-dark.css").read_text("utf-8")
    source, auto = tok.dark_declarations(dark_css), tok.auto_dark_css(dark_css)
    s.chk(len(source) > 10, "theme-dark.css declares properties")
    s.eq("property order preserved", re.findall(r"(--[a-zA-Z0-9-]+):", auto.split("{", 2)[2]), [n for n, _ in source])
    s.eq("declarations match source", re.findall(r"(--[a-zA-Z0-9-]+):\s*([^;]+);", auto), list(source))
    s.eq("screen-only prefers-color-scheme media query", auto.lstrip().splitlines()[3].strip(), MEDIA)
    s.chk(":root:not([data-theme])" in auto and ':root[data-theme="light"]' not in auto and ':root[data-theme="dark"]' not in auto, "applies only when data-theme unset")

    css_off, _ = tok.load_token_css()
    css_on, _ = tok.load_token_css(auto_dark=True)
    s.chk(MEDIA not in css_off and MEDIA in css_on and css_on.index(MEDIA) > css_on.index(':root[data-theme="dark"]'), "load_token_css adds auto_dark block after dark theme")
    try:
        tok.load_token_css(("status-semantic.css", "theme-light.css"), auto_dark=True)
        s.chk(False, "auto_dark without theme-dark.css refused")
    except SystemExit as exc:
        s.chk("theme-dark.css" in str(exc), "auto_dark without theme-dark.css refused")

    from playwright.sync_api import sync_playwright
    demo_src = DEMO.read_text("utf-8")
    s.chk(MEDIA in demo_src, "demo built with system dark route")
    s.eq("every template scopes dark block to screen",
         [p.name for p in (REPO / "templates").glob("*.html") if "@media (prefers-color-scheme: dark)" in p.read_text("utf-8")], [])

    inlined_auto = tok.strip_css_comments(auto)
    broken_demo = demo_src.replace(inlined_auto, inlined_auto.replace(MEDIA, "@media all{"))
    broken_print = PRINT_PAGES[0].read_text("utf-8").replace(MEDIA, "@media (prefers-color-scheme: dark){")
    s.chk(broken_demo != demo_src and broken_print != PRINT_PAGES[0].read_text("utf-8"), "mutations applied")

    with tempfile.TemporaryDirectory(prefix="tun-sysdark-") as td, sync_playwright() as pw:
        tmp = pathlib.Path(td)
        m_demo, m_print = tmp / "broken-demo.html", tmp / PRINT_PAGES[0].name
        m_demo.write_text(broken_demo, "utf-8"); m_print.write_text(broken_print, "utf-8")  # noqa: E702
        browser = pw.chromium.launch()
        lctx, dctx = (browser.new_context(color_scheme=c, viewport={"width": 1100, "height": 800}) for c in ("light", "dark"))
        lpg, dpg = lctx.new_page(), dctx.new_page()
        lpg.goto(DEMO.resolve().as_uri()); dpg.goto(DEMO.resolve().as_uri())  # noqa: E702
        light, dark, dark_l, dark_d = rendered(lpg), rendered(dpg), rendered(dpg, "light"), rendered(dpg, "dark")
        s.eq("light system uses light bg", rgb(light["body"]), light["token"].lower())
        s.eq("dark system uses dark bg", rgb(dark["body"]), dark["token"].lower())
        s.chk(light["body"] != dark["body"], "light and dark backgrounds differ")
        s.eq("explicit light on dark system", rgb(dark_l["body"]), rgb(light["body"]))
        s.eq("explicit dark on dark system", rgb(dark_d["body"]), rgb(dark["body"]))
        lpg.goto(m_demo.resolve().as_uri())
        s.eq("mutation: without media query light system forced dark", rgb(rendered(lpg)["body"]), rgb(dark["body"]))

        def print_colors(pg, path: pathlib.Path, scheme: str) -> dict[str, str]:
            pg.goto(path.resolve().as_uri()); pg.emulate_media(media="print", color_scheme=scheme)  # noqa: E702
            return pg.evaluate("() => { const b = getComputedStyle(document.body); return {ink: b.color, paper: b.backgroundColor}; }")

        victim_dark_ink = ""
        for p in PRINT_PAGES:
            pd, pl = print_colors(dpg, p, "dark"), print_colors(lpg, p, "light")
            if p == PRINT_PAGES[0]:
                victim_dark_ink = pd["ink"]
            s.eq(f"{p.name}: print from dark matches light ink & paper", pd, pl)
        s.chk(print_colors(dpg, m_print, "dark")["ink"] != victim_dark_ink, "mutation: dropping screen guard leaks light ink onto printed paper")
        lctx.close(); dctx.close(); browser.close()  # noqa: E702
    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
