#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""End-to-end checks for the consolidated Tún Explorer, in Chromium and WebKit."""
from __future__ import annotations

import json
import pathlib
import re
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _harness  # noqa: E402
import build_showcase  # noqa: E402
import pw_pool  # noqa: E402

ROOT = _harness.ROOT
PAGE = ROOT / "examples" / "54-showcase" / "oversikt.html"
TASK = ROOT / "examples" / "55-task-space" / "arbeidsflyt.html"
CHECKS = 0


def ok(condition: bool, message: str) -> None:
    global CHECKS
    CHECKS += 1
    if not condition:
        raise AssertionError(message)


def static_checks() -> None:
    text = PAGE.read_text(encoding="utf-8")
    slugs = re.findall(r'data-slug="([^"]+)"', text)
    ok(len(slugs) == 51 and len(set(slugs)) == 51, f"expected 51 unique examples, found {len(slugs)}")
    ok("55-task-space" in slugs and "55-task-space" in text, "the 3D example is not in the Explorer")
    for key in ("all", "explore", "explain", "process", "scale", "native"):
        ok(f'data-path="{key}"' in text, f"missing guided path {key}")
    for feat in ("stage-expand", "stage-download", "stage-share", "stage-progress", "stage-recipe", "stage-prev", "stage-next"):
        ok(f'id="{feat}"' in text, f"missing stage feature {feat}")
    ok('class="primary"' in text and "https://github.com/jkorsvik/tun" in text, "missing hero CTA or repo link")
    ok("CONTRIBUTING.md" in text and 'id="stage-source"' in text, "missing contribution route or source link")
    for leaked in ("https://example.com/tun/issues", "[issue #", "Rører ikke", "Eksempel AS-branding"):
        ok(leaked not in text, f"internal note leaked into the public gallery: {leaked}")
    payloads = re.findall(r'data-live="([^"]+)"', text)
    ok(len(payloads) == 51 and all(p.startswith("gzip:") for p in payloads), "every live example must use gzip:")
    first = build_showcase.read_example(ROOT / "examples/01-hello-dashboard")
    ok(build_showcase.decode_live(payloads[0]) == build_showcase.inline_siblings(first["page"]),
       "the first gzip payload does not decode to its source page")
    tpl = (ROOT / "templates" / "showcase.html").read_text(encoding="utf-8")
    guide = (ROOT / "docs" / "35-visual-identity.md").read_text(encoding="utf-8")
    brand = ("#030a07", "#07150f", "#0d2b21", "#b4c6bb", "#effcf4", "#c1d3c9", "#f7f7f5")
    ok(all(v in tpl for v in brand) and all(v in guide for v in brand), "missing shared Tún brand value")
    ok('class="explorer-brand"' in tpl and "M4 15 10 20 21 4" in tpl, "missing shared Tún mark")
    ok("#7fa8e0" not in tpl and "#1b2a4a" not in tpl and "#55d68a" not in tpl, "stale palette in Explorer")
    ok("<li>size</li>" not in text and "<li>stamp</li>" not in text, "helper modules listed as builders")


def browser_checks() -> None:
    from playwright.sync_api import sync_playwright
    pw_pool.activate()
    url = PAGE.as_uri()
    with tempfile.TemporaryDirectory(prefix="tun-explorer-test-") as raw, sync_playwright() as pw:
        for engine in ("chromium", "webkit"):
            browser = getattr(pw, engine).launch()
            page = browser.new_page(viewport={"width": 1440, "height": 1000}, accept_downloads=True)
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url, wait_until="load")
            ok(page.locator("#stage-pos").text_content().strip().endswith("01"), "does not start with example 01")
            ok(page.locator("#stage-prev").is_disabled() and not page.locator("#stage-next").is_disabled(), "wrong nav state")
            ok(page.locator("#stage-source").get_attribute("href").endswith("/examples/01-hello-dashboard"), "wrong source link")

            page.locator('#example-55 .shot').click()
            labels = page.locator("#stage-frame").content_frame.locator(".task-label")
            labels.first.wait_for()
            ok(labels.count() == 7, "the 3D example did not render its steps")
            with page.expect_download() as pending:
                page.locator("#stage-download").click()
            target = pathlib.Path(raw) / f"task-{engine}.html"
            pending.value.save_as(target)
            ok(target.read_bytes() == TASK.read_bytes(), "download is not byte-exact")

            for path in ("all", "explore", "explain", "process", "native", "scale"):
                page.locator(f'[data-path="{path}"]').click()
                ok(page.locator("#stage-title").text_content().strip() != "", f"path {path} resolved no example")
                ok(page.locator("#stage-pos").text_content().strip() != "", f"path {path} has no position")
                ok(page.locator("#stage-progress").evaluate("el => el.style.width !== ''"), f"path {path} has no progress")

            ok("cube" in page.locator("#stage-title").text_content().lower(), "scale path did not open cube example 03")
            page.locator("#stage-expand").click()
            page.locator("#viewer").wait_for(state="visible")
            page.wait_for_function("document.fullscreenElement===document.documentElement", timeout=2500)
            ok(page.evaluate("!!document.elementFromPoint(innerWidth/2,innerHeight/2).closest('#viewer')"), f"{engine}: fullscreen covers dialog")
            box = page.locator("#viewer").bounding_box()
            ok(box["width"] >= 1440 * 0.8 and box["height"] >= 1000 * 0.8 and "03" in page.locator("#pos").text_content(),
               "full-screen dialog geometry or example mismatch")
            page.locator("#big").content_frame.get_by_text("Transaksjonsoversikt", exact=False).first.wait_for()
            page.keyboard.press("Escape")
            page.locator("#viewer").wait_for(state="hidden", timeout=2500)
            ok(page.evaluate("document.activeElement.id") == "stage-expand", "focus did not return to opener")

            page.locator("#stage-expand").click()
            page.locator("#big").content_frame.get_by_text("Transaksjonsoversikt", exact=False).first.wait_for()
            btn = page.locator("#big").content_frame.get_by_role("button", name="Nullstill filtre", exact=True)
            btn.click(); btn.press("Escape")
            page.locator("#viewer").wait_for(state="hidden", timeout=2500)
            ok(not page.locator("#viewer").is_visible(), f"{engine}: Escape inside artefact did not close full-screen")

            page.locator("#stage-expand").click()
            page.locator("#next").click()
            ok("04" in page.locator("#pos").text_content(), "full-screen Next did not advance")
            page.locator("#next").focus(); page.keyboard.press("ArrowRight")
            ok("05" in page.locator("#pos").text_content(), "full-screen ArrowRight did not advance")
            page.locator("#shut").click()

            page.locator('[data-lang="en"]').click()
            ok(page.locator('[data-path="all"]').text_content() == "All possibilities", "lang switch failed")
            ok(page.locator('.hero-actions a[data-i18n="hero_start"]').get_attribute("href") == "https://tun.community/en/#first",
               "getting-started link did not follow language")
            page.locator("#stage-share").click()
            page.wait_for_function("document.querySelector('#stage-share').textContent === 'Copied'", timeout=2500)

            page.set_viewport_size({"width": 390, "height": 844})
            page.locator("#start-example").click()
            ok(page.locator('.hero-actions a[data-i18n="hero_start"]').is_visible()
               and page.evaluate("document.scrollingElement.scrollWidth <= innerWidth"), "mobile hero or overflow broken")
            stage = page.locator(".stage-top").bounding_box()
            ok(stage["x"] >= 0 and stage["x"] + stage["width"] <= 390, "mobile stage header clipped")
            page.locator("#stage-expand").click()
            page.locator("#viewer").wait_for(state="visible")
            page.wait_for_function("const p=document.querySelector('#pos').getBoundingClientRect(),b=document.querySelector('#prev').getBoundingClientRect();p.bottom<=b.top+1", timeout=2500)
            mbox = page.locator("#viewer").bounding_box()
            ok(mbox["width"] >= 390 * 0.9 and mbox["height"] >= 844 * 0.8 and mbox["x"] + mbox["width"] <= 390,
               "mobile full-screen geometry broken")
            page.locator("#next").click()
            ok("02" in page.locator("#pos").text_content(), "mobile Next did not advance")
            page.locator("#shut").click()

            page.evaluate("document.documentElement.requestFullscreen=undefined")
            page.locator("#stage-expand").click()
            page.locator("#viewer").wait_for(state="visible")
            ok(not page.evaluate("!!document.fullscreenElement"), f"{engine}: modal fallback broken")
            page.locator("#shut").click()
            ok(not errors, f"{engine} console errors: {errors}")
            page.close()

            ctx = browser.new_context(java_script_enabled=False, viewport={"width": 390, "height": 844})
            plain = ctx.new_page(); plain.goto(url)
            cnt = plain.locator("#count").text_content() or ""
            ok(plain.locator("#stage-empty").is_visible() and plain.locator("#grid .card").count() == 51
               and "{n}" not in cnt and "51" in cnt, f"no-JS Explorer broken: {cnt!r}")
            ctx.close(); browser.close()


def main() -> int:
    static_checks()
    browser_checks()
    print(json.dumps({"checks": CHECKS, "engines": ["chromium", "webkit"], "paths": 6, "download": "byte-exact", "result": "PASS"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
