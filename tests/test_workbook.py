#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""test_workbook.py — verify tools/build_workbook.py and templates/workbook.html."""
from __future__ import annotations

import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import ROOT, Suite, call_builder  # noqa: E402
import verify_a11y  # noqa: E402

EX_SALG = ROOT / "examples" / "01-hello-dashboard" / "salg-dashboard.html"
EX_REG = ROOT / "examples" / "32-rows-register" / "register.html"
BUILDER = "build_workbook.py"
EPOCH = "1767323045"


def run(work: pathlib.Path) -> int:
    s = Suite()

    # 1. Refusal checks
    r_zero = call_builder(BUILDER, ["--title", "Tom", "--out", str(work / "zero.html")], epoch=EPOCH)
    s.chk(r_zero.returncode != 0, "refuses 0 --tab inputs", r_zero.stderr)

    r_one = call_builder(
        BUILDER,
        ["--title", "En fane", "--tab", f"Salg={EX_SALG}", "--out", str(work / "one.html")],
        epoch=EPOCH,
    )
    s.chk(r_one.returncode != 0, "refuses 1 --tab input", r_one.stderr)

    r_missing = call_builder(
        BUILDER,
        [
            "--title", "Mangler",
            "--tab", f"Salg={EX_SALG}",
            "--tab", f"Borte={work / 'does-not-exist.html'}",
            "--out", str(work / "missing.html"),
        ],
        epoch=EPOCH,
    )
    s.chk(r_missing.returncode != 0, "refuses missing input file", r_missing.stderr)

    bad_ext = work / "not-html.csv"
    bad_ext.write_text("a,b\n1,2\n", encoding="utf-8")
    r_ext = call_builder(
        BUILDER,
        [
            "--title", "Feil filtype",
            "--tab", f"Salg={EX_SALG}",
            "--tab", f"Data={bad_ext}",
            "--out", str(work / "bad-ext.html"),
        ],
        epoch=EPOCH,
    )
    s.chk(r_ext.returncode != 0, "refuses non-.html input file", r_ext.stderr)

    # 2. Build real 2-tab workbooks in nb and en
    nb_out = work / "lederrapport-nb.html"
    en_out = work / "lederrapport-en.html"

    r_nb = call_builder(
        BUILDER,
        [
            "--title", "Lederrapport Q1 2026",
            "--tab", f"Salg={EX_SALG}",
            "--tab", f"Avviksregister={EX_REG}",
            "--source", "Syntetisk eksempeldata (salg og avvik)",
            "--requested-by", "Ledelsen",
            "--lang", "nb",
            "--out", str(nb_out),
        ],
        epoch=EPOCH,
    )
    s.chk(r_nb.returncode == 0 and nb_out.is_file(), "builds nb 2-tab workbook", r_nb.stderr)

    r_en = call_builder(
        BUILDER,
        [
            "--title", "Executive Workbook Q1 2026",
            "--tab", f"Sales={EX_SALG}",
            "--tab", str(EX_REG),
            "--requested-by", "Leadership",
            "--lang", "en",
            "--out", str(en_out),
        ],
        epoch=EPOCH,
    )
    s.chk(r_en.returncode == 0 and en_out.is_file(), "builds en 2-tab workbook", r_en.stderr)

    nb_text = nb_out.read_text(encoding="utf-8")
    en_text = en_out.read_text(encoding="utf-8")

    s.chk('<html lang="nb">' in nb_text, "nb workbook sets lang=nb")
    s.chk('<html lang="en">' in en_text, "en workbook sets lang=en")
    s.chk("PROVENANCE" in nb_text and "Ledelsen" in nb_text, "nb workbook carries provenance block")
    s.chk("salg-dashboard.html, register.html" in en_text, "en workbook defaults source to input filenames")
    s.chk(">register<" in en_text, "tab without Label= defaults label to file stem")
    s.chk("Artefact Exception v1.1" in nb_text, "built workbook preserves Artefact Runtime licence header")

    # 3. Browser verification in headless Chromium from file://
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        s.chk(False, "playwright installed (run with: uv run --extra verify python tests/test_workbook.py)")
        return s.finish()

    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            # 3a. Interactive JS mode
            context = browser.new_context(viewport={"width": 1366, "height": 820})
            page = context.new_page()
            console_errors: list[str] = []
            page_errors: list[str] = []
            external_requests: list[str] = []

            page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
            page.on("pageerror", lambda err: page_errors.append(str(err)))
            page.on(
                "request",
                lambda req: external_requests.append(req.url)
                if req.url.startswith(("http://", "https://"))
                else None,
            )

            page.goto(nb_out.resolve().as_uri(), wait_until="load")

            tab0 = page.locator("#tab-0")
            tab1 = page.locator("#tab-1")
            s.eq("tab 1 starts active", tab0.get_attribute("aria-selected"), "true")
            s.eq("tab 2 starts inactive", tab1.get_attribute("aria-selected"), "false")

            # Wait for iframe 1 content to render
            frame0 = page.frame_locator("#panel-0 iframe.view-frame")
            frame0.locator("body").wait_for(state="visible", timeout=5000)
            frame0_text = frame0.locator("body").inner_text()
            s.chk(
                "Salg per region og produkt 2026" in frame0_text,
                "tab 1 iframe renders Salg per region og produkt 2026",
                frame0_text[:120],
            )

            # Click tab 2 and verify register renders
            tab1.click()
            s.eq("tab 2 active after click", tab1.get_attribute("aria-selected"), "true")
            s.eq("tab 1 inactive after click", tab0.get_attribute("aria-selected"), "false")

            frame1 = page.frame_locator("#panel-1 iframe.view-frame")
            frame1.locator("body").wait_for(state="visible", timeout=5000)
            frame1_text = frame1.locator("body").inner_text()
            s.chk("Avvik" in frame1_text, "tab 2 iframe renders Avvik register", frame1_text[:120])

            # Keyboard navigation: ArrowLeft returns to tab 1
            tab1.focus()
            page.keyboard.press("ArrowLeft")
            s.eq("ArrowLeft returns to tab 1", tab0.get_attribute("aria-selected"), "true")
            s.eq("ArrowLeft deactivates tab 2", tab1.get_attribute("aria-selected"), "false")

            # ArrowRight advances to tab 2
            page.keyboard.press("ArrowRight")
            s.eq("ArrowRight advances to tab 2", tab1.get_attribute("aria-selected"), "true")

            # Home returns to tab 1
            page.keyboard.press("Home")
            s.eq("Home returns to tab 1", tab0.get_attribute("aria-selected"), "true")

            s.eq("zero console errors", console_errors, [])
            s.eq("zero page errors", page_errors, [])
            s.eq("zero external network requests", external_requests, [])
            context.close()

            # 3b. No-JS mode
            nojs_ctx = browser.new_context(java_script_enabled=False, viewport={"width": 1366, "height": 820})
            nojs_page = nojs_ctx.new_page()
            nojs_page.goto(nb_out.resolve().as_uri(), wait_until="load")
            nojs_text = nojs_page.locator("body").inner_text()
            s.chk("Lederrapport Q1 2026" in nojs_text, "no-JS mode shows workbook title")
            s.chk("Salg" in nojs_text and "Avviksregister" in nojs_text, "no-JS mode lists bundled tabs")
            s.chk("Syntetisk eksempeldata" in nojs_text and "Ledelsen" in nojs_text, "no-JS mode shows provenance")
            s.chk(nojs_page.locator(".nojs-fallback").is_visible(), "no-JS fallback panel is visible")
            s.chk(not nojs_page.locator(".wb-stage").is_visible(), "interactive stage is hidden in no-JS mode")
            nojs_ctx.close()
        finally:
            browser.close()

    # 4. Accessibility verification (desktop + phone)
    a11y_rc_nb = verify_a11y.check(nb_out, ("chromium",), quiet=False)
    s.eq("verify_a11y passes on nb workbook (0 findings)", a11y_rc_nb, 0)

    a11y_rc_en = verify_a11y.check(en_out, ("chromium",), quiet=True)
    s.eq("verify_a11y passes on en workbook (0 findings)", a11y_rc_en, 0)

    return s.finish()


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="tun-workbook-") as td:
        return run(pathlib.Path(td))


if __name__ == "__main__":
    sys.exit(main())
