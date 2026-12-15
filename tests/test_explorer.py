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

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import build_showcase  # noqa: E402

SHOWCASE_DIR = ROOT / "examples" / "54-showcase"
PAGE = SHOWCASE_DIR / "oversikt.html"
TASK = ROOT / "examples" / "55-task-space" / "arbeidsflyt.html"
CHECKS = 0


def ok(condition: bool, message: str) -> None:
    global CHECKS
    CHECKS += 1
    if not condition:
        raise AssertionError(message)


def expected_examples() -> int:
    """How many examples the gallery SHOULD hold, derived from the tree.

    Pinning a literal here makes every new example break the suite for no reason and,
    worse, tempts the next person to bump the number without checking that the new
    example was actually selected. The count comes from the same selector the builder
    uses, so the two cannot drift apart silently.
    """
    folder = SHOWCASE_DIR.parent          # examples/, exactly what the builder walks
    selected = [e for e in (build_showcase.read_example(p)
                            for p in sorted(folder.iterdir()) if p.is_dir())
                if e and e["dir"].resolve() != SHOWCASE_DIR.resolve() and e["page"]]
    return len(selected)


EXPECTED = expected_examples()


def static_checks() -> None:
    text = PAGE.read_text(encoding="utf-8")
    slugs = re.findall(r'data-slug="([^"]+)"', text)
    expected = EXPECTED
    ok(expected > 40, f"the selector resolved {expected} examples, which is too few to be real")
    ok(len(slugs) == expected, f"expected {expected} examples, found {len(slugs)}")
    ok(len(set(slugs)) == len(slugs), "duplicate example slug")
    ok("55-task-space" in slugs, "the 3D example is not in the Explorer")
    for key in ("all", "explore", "explain", "process", "scale", "native"):
        ok(f'data-path="{key}"' in text, f"missing guided path {key}")
    for feature in ("stage-expand", "stage-download", "stage-share", "stage-progress", "stage-recipe", "stage-prev", "stage-next", "clear-filters", "fs"):
        ok(f'id="{feature}"' in text, f"missing Explorer feature {feature}")
    ok("55-task-space" in text, "the task-space payload is not embedded")
    ok('class="primary"' in text and "https://github.com/jkorsvik/tun" in text,
       "the hero does not offer both getting started and source code")
    hero_actions = re.search(r'<p class="hero-actions">(.*?)</p>', text, re.S)
    ok(hero_actions is not None and len(re.findall(r'class="primary"', hero_actions.group(1))) == 1,
       "the hero must keep exactly one primary CTA")
    ok(f'content="Utforsk {expected} ' in text, "meta description does not carry the live example count")
    ok("CONTRIBUTING.md" in text and 'id="stage-source"' in text,
       "the gallery has no contribution route or example source link")
    for leaked in ("https://example.com/tun/issues", "[issue #", "Rører ikke", "Eksempel AS-branding"):
        ok(leaked not in text, f"internal note leaked into the public gallery: {leaked}")
    payloads = re.findall(r'data-live="([^"]+)"', text)
    ok(len(payloads) == expected and all(p.startswith("gzip:") for p in payloads),
       "every live example must use the gzip payload contract")
    first = build_showcase.read_example(ROOT / "examples/01-hello-dashboard")
    ok(build_showcase.decode_live(payloads[0]) == build_showcase.inline_siblings(first["page"]),
       "the first gzip payload does not decode to its source page")
    template = (ROOT / "templates" / "showcase.html").read_text(encoding="utf-8")
    for label, source in (("templates/showcase.html", template), ("examples/54-showcase/oversikt.html", text)):
        paths_match = re.search(r"var PATHS = (\{.*?\});", source, re.S)
        ok(paths_match is not None, f"PATHS definition is missing from {label}")
        paths_json = re.sub(r'(\b(?:all|explore|explain|process|scale|native))\s*:', r'"\1":', paths_match.group(1))
        paths_map = json.loads(paths_json)
        non_all_parts = [part for key, parts in paths_map.items() if key != "all" for part in parts]
        orphans = [slug for slug in slugs if not any(part in slug for part in non_all_parts)]
        ok(not orphans, f"{label}: orphaned example slugs not mapped to any non-all path: {orphans}")
    guide = (ROOT / "docs" / "35-visual-identity.md").read_text(encoding="utf-8")
    brand_values = ("#030a07", "#07150f", "#0d2b21", "#b4c6bb", "#effcf4", "#c1d3c9", "#f7f7f5")
    ok(all(value in template for value in brand_values), "the Explorer is missing a shared Tún brand value")
    ok(all(value in guide for value in brand_values), "the style guide is missing a shared Tún brand value")
    ok('class="explorer-brand"' in template and "M4 15 10 20 21 4" in template,
       "the Explorer does not carry the shared Tún mark")
    ok("#7fa8e0" not in template and "#1b2a4a" not in template,
       "the old generic blue identity is still in the Explorer")
    ok("#55d68a" not in template, "the bright mint glow is back in the Explorer")


def _visible_cards(page) -> int:
    return page.evaluate(
        "() => [...document.querySelectorAll('#grid .card')]"
        ".filter(c => !c.hidden && c.offsetParent !== null).length"
    )


def _check_engine(engine: str, url: str) -> int:
    import os
    from playwright.sync_api import sync_playwright
    checks = 0

    def chk(condition: bool, message: str) -> None:
        nonlocal checks
        checks += 1
        if not condition:
            raise AssertionError(message)

    save_shots = os.environ.get("TUN_EXPLORER_SHOTS") == "1"
    shot_dir = pathlib.Path.home() / ".raiwork" / "tmp"
    with sync_playwright() as pw:
        browser = getattr(pw, engine).launch()
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 1000}, accept_downloads=True,
                                    reduced_motion="reduce")
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(url, wait_until="domcontentloaded")
            chk(page.locator("#stage-pos").text_content().strip().endswith("01"),
                "the Explorer does not start with example 01")
            chk(page.locator("#stage-prev").is_disabled() and not page.locator("#stage-next").is_disabled(),
                "the first example has the wrong navigation state")
            chk(page.locator("#stage-source").get_attribute("href").endswith("/examples/01-hello-dashboard"),
                "the example source link is wrong")
            chk(not page.locator("#clear-filters").is_visible(),
                "clear-filters should be hidden when no filter is active")
            page.goto(url + "?example=59#en", wait_until="domcontentloaded")
            guide = page.locator(".agent-guide")
            guide.locator(":scope > summary").click()
            for language, studio in (("en", "studio-en.html"), ("nb", "studio.html")):
                page.locator(f'.lang [data-lang="{language}"]').click()
                chk(guide.locator(".routes > div").count() == 4, "missing a way to use Tún")
                chk(guide.locator('[data-i18n-href="studio_url"]').get_attribute("href")
                    == "https://jkorsvik.github.io/tun/" + studio, "wrong Studio language")
                chk(guide.locator('[data-i18n="use_prompt"]').is_visible(), "no chat prompt")
                chk(guide.locator('[data-i18n-href="use_recipe_url"]').get_attribute("href")
                    == f"https://jkorsvik.github.io/tun/docs/ai-recipes/tun-chat-{language}.txt",
                    "wrong text recipe for this language")
                chk(page.locator(".join a").is_visible(), "no contribution invitation")
            guide.locator(":scope > summary").click()

            # A srcdoc frame inherits the gallery URL. Following a #decision link must
            # move inside the project room rather than load a second Explorer inside it.
            for selector in ("#stage-frame", "#big"):
                if selector == "#big":
                    page.locator("#stage-expand").click()
                room = page.locator(selector).content_frame
                room.locator('#ms-M-01 a[href="#dec-B-01"]').click()
                room.locator("#dec-B-01 summary").click(timeout=5000)
                chk(room.locator("#dec-B-01 details").get_attribute("open") is not None,
                    f"decision details did not open in {selector}")
                chk(room.locator("#dec-B-01").evaluate("el => location.hash") == "#dec-B-01",
                    f"decision link left its own document in {selector}")
                chk(room.locator("a.art-link").evaluate_all("""links => links.length > 0 &&
                    links.every(a => a.hash && document.getElementById(a.hash.slice(1)))"""),
                    "the project room links to missing supporting material")
                if selector == "#big":
                    page.locator("#shut").click()
            page.goto(url + "?example=55", wait_until="domcontentloaded")
            labels = page.locator("#stage-frame").content_frame.locator(".task-label")
            labels.first.wait_for()
            chk(labels.count() == 7,
                "the 3D example did not render its steps")
            with tempfile.TemporaryDirectory() as raw:
                with page.expect_download() as pending:
                    page.locator("#stage-download").click()
                target = pathlib.Path(raw) / "task.html"
                pending.value.save_as(target)
                chk(target.read_bytes() == TASK.read_bytes(), "download is not byte-exact")
            for path in ("all", "explore", "explain", "process", "scale", "native"):
                page.locator(f'[data-path="{path}"]').click()
                chk(page.locator("#stage-title").text_content().strip() != "",
                    f"path {path} resolved no example")
                chk(page.locator("#stage-pos").text_content().strip() != "",
                    f"path {path} has no position")
                chk(page.locator("#stage-progress").evaluate("el => el.style.width !== ''"),
                    f"path {path} has no progress")
                vis_cards = _visible_cards(page)
                if path == "all":
                    chk(vis_cards == EXPECTED, f"path all should show all {EXPECTED} cards, got {vis_cards}")
                    chk(not page.locator("#clear-filters").is_visible(), "path all should hide clear-filters")
                else:
                    chk(0 < vis_cards < EXPECTED, f"path {path} did not filter grid cards (got {vis_cards})")
                    chk(page.locator("#clear-filters").is_visible(), f"path {path} should reveal clear-filters")
                    chk(page.locator("#count").text_content().strip().startswith(f"{vis_cards} "),
                        f"path {path} count did not match visible cards ({vis_cards})")
            # Unified filtering: path + search + .shot preserving path + #clear-filters reset
            page.locator('[data-path="scale"]').click()
            scale_count = _visible_cards(page)
            chk(0 < scale_count < EXPECTED and "path=scale" in page.url,
                "clicking scale path did not filter grid and sync URL")
            page.locator("#example-32 .shot").click()
            chk("active" in (page.locator('[data-path="scale"]').get_attribute("class") or ""),
                "clicking .shot reset the active path instead of preserving it")
            chk(_visible_cards(page) == scale_count,
                "clicking .shot changed the active path filter on the grid")
            chk(page.locator("#stage-pos").text_content().strip().endswith("32"),
                "clicking .shot did not open card 32 in the stage")
            page.fill("#q", "register")
            narrowed = _visible_cards(page)
            chk(1 <= narrowed < scale_count,
                f"search inside active path did not narrow grid (got {narrowed} of {scale_count})")
            chk(page.locator("#count").text_content().strip().startswith(f"{narrowed} "),
                "search count did not update within active path")
            page.fill("#q", "zzzz-no-match-anywhere")
            chk(page.locator("#none").is_visible() and _visible_cards(page) == 0,
                "non-matching search should show empty state")
            page.locator("#stage-expand").click()
            page.locator("#viewer").wait_for(state="visible")
            chk("32" in page.locator("#pos").text_content(),
                "stage-expand failed to fall back cleanly when search hid the stage card")
            page.locator("#shut").click()
            page.locator("#clear-filters").click()
            chk("active" in (page.locator('[data-path="all"]').get_attribute("class") or ""),
                "clear-filters did not restore path to all")
            chk(page.locator("#q").input_value() == "", "clear-filters did not clear search input")
            chk(_visible_cards(page) == EXPECTED,
                "clear-filters did not restore all cards")
            chk(not page.locator("#clear-filters").is_visible() and not page.locator("#none").is_visible(),
                "clear-filters left itself or empty notice visible")
            chk("path=" not in page.url, "clear-filters did not remove ?path from URL")
            page.wait_for_function("!document.querySelector('.stage').classList.contains('switching')")
            page.goto(url + "?path=scale&example=03", wait_until="domcontentloaded")
            chk("cube" in page.locator("#stage-title").text_content().lower(), "deep link failed")
            chk(_visible_cards(page) == scale_count,
                "deep link ?path=scale did not filter the card grid on initial load")
            page.locator("#stage-expand").click()
            page.locator("#viewer").wait_for(state="visible")
            chk(page.locator("#viewer").is_visible(), "expanded dialog did not open")
            chk(not page.evaluate("!!document.fullscreenElement"),
                f"{engine}: #stage-expand must open flex-fitted modal without forcing Fullscreen API")
            box = page.locator("#viewer").bounding_box()
            chk(box["width"] >= 1440 * 0.8 and box["height"] >= 1000 * 0.8,
                "expanded dialog is too small on desktop")
            chk("03" in page.locator("#pos").text_content(), "expanded dialog opened the wrong example")
            page.locator("#big").content_frame.get_by_text("Transaksjonsoversikt", exact=False).first.wait_for()
            page.locator("#big").element_handle().content_frame().wait_for_load_state("load")
            chk("transaksjonsoversikt" in page.locator("#big").content_frame.locator("body").inner_text().lower(),
                "expanded dialog did not render the cube")
            chk(page.locator("#fs").is_visible() and page.locator("#fs").get_attribute("aria-pressed") == "false",
                f"{engine}: opt-in #fs button missing or wrong initial aria-pressed")
            page.locator("#fs").click()
            page.wait_for_function("document.fullscreenElement===document.documentElement", timeout=2500)
            page.wait_for_function("document.documentElement.classList.contains('tun-fullscreen')", timeout=2500)
            chk(page.evaluate("document.fullscreenElement===document.documentElement"),
                f"{engine}: #fs did not enter the browser Fullscreen API")
            chk(page.evaluate("!!document.elementFromPoint(innerWidth/2,innerHeight/2).closest('#viewer')"),
                f"{engine}: the fullscreen page covers the dialog and intercepts clicks")
            chk(page.locator("#fs").get_attribute("aria-pressed") == "true",
                f"{engine}: #fs did not update aria-pressed after entering fullscreen")
            if save_shots:
                page.screenshot(path=str(shot_dir / f"explorer-{engine}-fullscreen.png"))
            # Escape from parent while in browser fullscreen exits fullscreen first, keeping #viewer open.
            page.locator("#fs").focus()
            page.keyboard.press("Escape")
            page.wait_for_function("!document.fullscreenElement && !document.documentElement.classList.contains('tun-fullscreen')", timeout=2500)
            chk(page.evaluate("document.fullscreenElement === null"),
                f"{engine}: first Escape in fullscreen did not exit browser fullscreen")
            chk(page.locator("#viewer").is_visible() and page.locator("#fs").get_attribute("aria-pressed") == "false",
                f"{engine}: first Escape in fullscreen should keep #viewer open with aria-pressed=false")
            page.keyboard.press("Escape")
            page.locator("#viewer").wait_for(state="hidden", timeout=2500)
            chk(not page.locator("#viewer").is_visible(), "second Escape did not close dialog")
            chk(page.evaluate("document.activeElement.id") == "stage-expand",
                "dialog did not return focus to its opener")
            # Escape from inside #big iframe while in browser fullscreen also exits fullscreen first, then closes.
            page.locator("#stage-expand").click()
            page.locator("#viewer").wait_for(state="visible")
            page.locator("#big").content_frame.get_by_text("Transaksjonsoversikt", exact=False).first.wait_for()
            page.locator("#big").element_handle().content_frame().wait_for_load_state("load")
            page.locator("#fs").click()
            page.wait_for_function("document.fullscreenElement===document.documentElement && document.documentElement.classList.contains('tun-fullscreen')", timeout=2500)
            page.locator("#big").content_frame.get_by_role("button", name="Nullstill filtre", exact=True).click()
            page.locator("#big").content_frame.get_by_role("button", name="Nullstill filtre", exact=True).press("Escape")
            page.wait_for_function("!document.fullscreenElement && !document.documentElement.classList.contains('tun-fullscreen')", timeout=2500)
            chk(page.evaluate("document.fullscreenElement === null"),
                f"{engine}: Escape inside #big in fullscreen did not exit browser fullscreen")
            chk(page.locator("#viewer").is_visible() and page.locator("#fs").get_attribute("aria-pressed") == "false",
                f"{engine}: Escape inside #big in fullscreen should keep #viewer open with aria-pressed=false")
            page.locator("#big").content_frame.get_by_role("button", name="Nullstill filtre", exact=True).press("Escape")
            page.locator("#viewer").wait_for(state="hidden", timeout=2500)
            chk(not page.locator("#viewer").is_visible(),
                f"{engine}: second Escape inside #big did not close dialog")
            # Direct Escape inside #big when NOT in fullscreen still closes immediately.
            page.locator("#stage-expand").click()
            page.locator("#big").content_frame.get_by_text("Transaksjonsoversikt", exact=False).first.wait_for()
            page.locator("#big").element_handle().content_frame().wait_for_load_state("load")
            page.evaluate("window._dialogTestMessages=[];window.addEventListener('message',e=>window._dialogTestMessages.push(e.data))")
            page.locator("#big").content_frame.get_by_role("button", name="Nullstill filtre", exact=True).click()
            page.locator("#big").content_frame.get_by_role("button", name="Nullstill filtre", exact=True).press("Escape")
            page.locator("#viewer").wait_for(state="hidden", timeout=2500)
            diagnostic = page.evaluate("JSON.stringify({active:document.activeElement.id,messages:window._dialogTestMessages})")
            chk(not page.locator("#viewer").is_visible(), f"{engine}: Escape inside the artefact did not close dialog: {diagnostic}")
            page.locator("#stage-expand").click()
            page.locator("#next").click()
            chk("17" in page.locator("#pos").text_content(), "dialog Next did not advance within scale path")
            page.locator("#next").focus()
            page.keyboard.press("ArrowRight")
            chk("27" in page.locator("#pos").text_content(), "dialog ArrowRight did not advance within scale path")
            page.locator("#shut").click()
            page.locator('[data-lang="en"]').click()
            chk(page.locator('[data-path="all"]').text_content() == "All possibilities",
                "language switch did not update the guided paths")
            chk(page.locator('.hero-actions a[data-i18n="hero_start"]').get_attribute("href") == "https://tun.community/en/#first",
                "the getting-started link did not follow the language")
            chk(page.locator("#stage-expand").text_content() == "Expand",
                "language switch did not update #stage-expand")
            chk(page.locator("#viewer").get_attribute("aria-label") == "Preview of the example"
                and page.locator("#prev").get_attribute("aria-label") == "Previous"
                and page.locator("#next").get_attribute("aria-label") == "Next"
                and page.locator(".lang").get_attribute("aria-label") == "Language",
                "language switch left stale Norwegian aria-label attributes")
            page.locator("#stage-share").click()
            page.wait_for_function("document.querySelector('#stage-share').textContent === 'Copied'", timeout=2500)
            if save_shots:
                page.screenshot(path=str(shot_dir / f"explorer-{engine}-desktop.png"))
            page.locator('[data-lang="nb"]').click()
            page.locator("#start-example").click()
            page.set_viewport_size({"width": 390, "height": 844})
            page.evaluate("() => new Promise(r => requestAnimationFrame(r))")
            chk(page.locator('.hero-actions a[data-i18n="hero_start"]').is_visible(), "mobile hides the start action")
            chk(page.locator('.hero-actions a[href="https://github.com/jkorsvik/tun"]').is_visible(), "mobile hides the source action")
            chk(page.evaluate("document.scrollingElement.scrollWidth <= innerWidth"),
                "mobile Explorer overflows horizontally")
            stage = page.locator(".stage-top").bounding_box()
            chk(stage["x"] >= 0 and stage["x"] + stage["width"] <= 390,
                "mobile stage header is clipped")
            page.locator("#stage-expand").click()
            page.locator("#viewer").wait_for(state="visible")
            chk(not page.evaluate("!!document.fullscreenElement"),
                f"{engine}: mobile #stage-expand must not force Fullscreen API")
            page.wait_for_function("const p=document.querySelector('#pos').getBoundingClientRect(),b=document.querySelector('#prev').getBoundingClientRect();p.bottom<=b.top+1", timeout=2500)
            mobile_box = page.locator("#viewer").bounding_box()
            chk(mobile_box["width"] >= 390 * 0.9 and mobile_box["height"] >= 844 * 0.8,
                "expanded dialog is too small on mobile")
            chk(mobile_box["x"] >= 0 and mobile_box["x"] + mobile_box["width"] <= 390,
                "expanded dialog overflows the phone viewport")
            pos_box = page.locator("#pos").bounding_box()
            prev_box = page.locator("#prev").bounding_box()
            chk(pos_box["y"] + pos_box["height"] <= prev_box["y"] + 1,
                "mobile dialog position and controls are cramped together")
            chk("01" in page.locator("#pos").text_content(), "mobile dialog opened the wrong example")
            page.locator("#next").click()
            chk("02" in page.locator("#pos").text_content(), "mobile dialog Next did not advance")
            if save_shots:
                page.screenshot(path=str(shot_dir / f"explorer-{engine}-mobile-fullscreen.png"))
            page.locator("#shut").click()
            chk(not page.locator("#viewer").is_visible(), "mobile Close did not dismiss dialog")
            if save_shots:
                page.wait_for_timeout(350)
                page.screenshot(path=str(shot_dir / f"explorer-{engine}-mobile.png"))
            page.evaluate("document.documentElement.requestFullscreen=undefined")
            page.locator("#stage-expand").click()
            page.locator("#viewer").wait_for(state="visible")
            chk(page.locator("#viewer").is_visible() and not page.evaluate("!!document.fullscreenElement"),
                f"{engine}: modal fallback did not open without Fullscreen API support")
            chk(not page.locator("#fs").is_visible(),
                f"{engine}: #fs should hide when requestFullscreen is unavailable")
            page.locator("#shut").click()
            # Embedded artefacts that probe document.fullscreenEnabled (e.g. example 17)
            # emit a pre-existing WebKit sandbox permission-policy notice (see test_showcase.py).
            errors = [e for e in errors if "Permission policy 'Fullscreen'" not in e]
            chk(not errors, f"{engine} console errors: {errors}")
            page.close()
            context = browser.new_context(java_script_enabled=False, viewport={"width": 390, "height": 844},
                                          reduced_motion="reduce")
            plain = context.new_page(); plain.goto(url, wait_until="domcontentloaded")
            chk(plain.locator("#stage-empty").is_visible(), "no-JS stage explanation is missing")
            chk(plain.locator("#grid .card").count() == EXPECTED, "no-JS collection is incomplete")
            context.close()
        finally:
            browser.close()
    return checks


def browser_checks() -> None:
    import concurrent.futures
    import multiprocessing
    global CHECKS
    url = PAGE.as_uri()
    # Inside check_all.py, pw_pool shares one single-threaded Playwright loop per worker
    # process, so threads cannot share it. Run Chromium + WebKit in clean spawned subprocesses
    # when invoked standalone, or sequentially on the pooled browser when running inside pw_pool.
    pw_pool = sys.modules.get("pw_pool")
    if pw_pool is not None and getattr(pw_pool, "_ACTIVE", False):
        total = 0
        for engine in ("chromium", "webkit"):
            total += _check_engine(engine, url)
        CHECKS += total
        return
    ctx = multiprocessing.get_context("spawn")
    with concurrent.futures.ProcessPoolExecutor(max_workers=2, mp_context=ctx) as pool:
        futs = [pool.submit(_check_engine, engine, url) for engine in ("chromium", "webkit")]
        CHECKS += sum(fut.result() for fut in futs)


def main() -> int:
    static_checks()
    browser_checks()
    print(json.dumps({"checks": CHECKS, "engines": ["chromium", "webkit"],
                      "paths": 6, "download": "byte-exact", "result": "PASS"}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
