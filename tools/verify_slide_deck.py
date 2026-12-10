#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Verify a self-contained HTML presentation in real browsers."""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify_standalone_core import ENGINES, engines_arg  # noqa: E402

try:
    from playwright.sync_api import Page, sync_playwright
except ImportError:
    print("ERROR: Playwright is required. Run with: uv run --with playwright ...", file=sys.stderr)
    raise SystemExit(2)

VIEWPORTS = {
    "desktop-1600x900": (1600, 900, False),
    "desktop-1366x768": (1366, 768, False),
    "mobile-landscape-844x390": (844, 390, True),
    "mobile-portrait-390x844": (390, 844, True),
}


@dataclass
class Result:
    engine: str
    viewport: str
    slides: int
    fullscreen: str


def expected_counter_text(el: Any) -> str:
    target = float(el.get_attribute("data-to"))
    div_txt = el.get_attribute("data-div")
    div = float(div_txt) if div_txt else 1.0
    val = str(round(target)) if div == 1 else f"{target / div:.{len(str(int(div))) - 1}f}".replace(".", ",")
    return val + (el.get_attribute("data-suffix") or "")


def verify_page(page: Page, deck_url: str, deck_path: Path, out: Path,
                engine: str, vp_name: str, width: int, height: int) -> Result:
    errs, ext = [], []
    page.on("pageerror", lambda e: errs.append(str(e)))
    page.on("request", lambda r: ext.append(r.url) if r.url.split("#", 1)[0] != deck_url.split("#", 1)[0] else None)
    page.goto(deck_url)
    page.wait_for_timeout(150)

    n = page.locator(".slide").count()
    if n < 1:
        raise AssertionError(f"{engine}/{vp_name}: no slides")
    box = page.locator("#controls").bounding_box()
    if box is None or box["x"] < -1 or box["y"] < -1 or box["x"] + box["width"] > width + 1 or box["y"] + box["height"] > height + 1:
        raise AssertionError(f"{engine}/{vp_name}/controls: outside viewport {width}x{height}: {box}")

    for i in range(n):
        if i:
            page.locator("#nnext").click()
        page.wait_for_timeout(1250 if page.locator(".slide.active [data-to]").count() else 450)
        got = page.locator("#counter").text_content()
        if got != f"{i + 1} / {n}":
            raise AssertionError(f"{engine}/{vp_name}: expected '{i + 1} / {n}', got {got!r}")
        active = page.locator(".slide.active")
        if active.count() != 1:
            raise AssertionError(f"{engine}/{vp_name}: expected one active slide")
        for num_el in active.locator("[data-to]").all():
            want, actual = expected_counter_text(num_el), num_el.text_content()
            if actual != want:
                raise AssertionError(f"{engine}/{vp_name}/slide-{i + 1}: animated value {actual!r}, expected {want!r}")
        page.screenshot(path=str(out / f"{engine}-{vp_name}-slide-{i + 1:02d}.png"))

    if not page.locator("#nnext").is_disabled():
        raise AssertionError(f"{engine}/{vp_name}: Next is enabled on final slide")
    for act, want in ((lambda: page.locator("#nprev").click(), f"{n - 1} / {n}"),
                      (lambda: page.keyboard.press("Home"), f"1 / {n}"),
                      (lambda: page.keyboard.press("End"), f"{n} / {n}")):
        act()
        if page.locator("#counter").text_content() != want:
            raise AssertionError(f"{engine}/{vp_name}: navigation failed, expected {want!r}")

    page.locator("#fullscreen").click()
    page.wait_for_timeout(200)
    fs = page.evaluate("""() => ({
      active: !!(document.fullscreenElement || document.webkitFullscreenElement),
      fallback: document.querySelector('#toast').classList.contains('show') && document.querySelector('#toast').textContent.length > 0
    })""")
    if not fs["active"] and not fs["fallback"]:
        raise AssertionError(f"{engine}/{vp_name}: fullscreen failed without fallback")
    if errs:
        raise AssertionError(f"{engine}/{vp_name}: JavaScript errors: {errs}")
    if ext:
        raise AssertionError(f"{engine}/{vp_name}: external requests from {deck_path.name}: {', '.join(sorted(set(ext)))}")
    return Result(engine, vp_name, n, "entered" if fs["active"] else "fallback")


def build_contact_sheet(page: Page, out: Path, engine: str, vp: str, slides: int) -> None:
    cards = "".join(f'<figure><b>{i}</b><img src="{engine}-{vp}-slide-{i:02d}.png"></figure>' for i in range(1, slides + 1))
    html = out / f"{engine}-{vp}-contact.html"
    html.write_text(
        "<!doctype html><meta charset=utf-8><style>*{box-sizing:border-box}body{margin:0;background:#111417;color:#fff;font:16px system-ui}"
        ".grid{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;padding:8px}figure{margin:0;padding:6px;background:#202428}"
        "b{display:block;margin-bottom:4px}img{display:block;width:100%;height:auto}</style>"
        f'<div class="grid">{cards}</div>', encoding="utf-8")
    page.goto(html.resolve().as_uri())
    page.screenshot(path=str(out / f"{engine}-{vp}-contact.png"), full_page=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("deck", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--engines", type=engines_arg, default=None, metavar="LIST",
                    help=f"comma-separated subset of {','.join(ENGINES)}, or all")
    args = ap.parse_args(argv)
    deck = args.deck.resolve()
    if not deck.is_file():
        print(f"ERROR: deck not found: {deck}", file=sys.stderr)
        return 2
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    results: list[Result] = []
    with sync_playwright() as pw:
        names = args.engines or (("chromium",) if args.quick else ("chromium", "webkit"))
        vps = {k: v for k, v in VIEWPORTS.items() if "mobile" in k} if args.quick else VIEWPORTS
        for eng in names:
            browser = getattr(pw, eng).launch()
            for vp_name, (w, h, mobile) in vps.items():
                page = browser.new_page(viewport={"width": w, "height": h}, has_touch=mobile,
                                        **({"is_mobile": mobile} if eng != "firefox" else {}))
                res = verify_page(page, deck.as_uri(), deck, out, eng, vp_name, w, h)
                results.append(res)
                build_contact_sheet(page, out, eng, vp_name, res.slides)
                page.close()
                print(f"PASS {eng}/{vp_name}: {res.slides} slides; fullscreen={res.fullscreen}")
            browser.close()
    (out / "verification.json").write_text(
        json.dumps({"deck": str(deck), "results": [r.__dict__ for r in results]}, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8")
    print(f"PASS: screenshots and summary written to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
