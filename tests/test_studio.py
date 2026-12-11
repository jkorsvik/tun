#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""test_studio.py — verify tools/build_studio.py and templates/studio.html."""
from __future__ import annotations

import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import Suite, call_builder  # noqa: E402
import verify_a11y  # noqa: E402
import verify_viewports  # noqa: E402

BUILDER = "build_studio.py"
EPOCH = "1767323045"


def run(work: pathlib.Path) -> int:
    s = Suite()

    nb_out = work / "studio-nb.html"
    en_out = work / "studio-en.html"

    # 1. Build studio-nb.html and studio-en.html
    r_nb = call_builder(
        BUILDER,
        [
            "--out", str(nb_out),
            "--title", "Tún Studio",
            "--requested-by", "Analyseteamet",
            "--source", "Tún Studio testbygg",
            "--lang", "nb",
        ],
        epoch=EPOCH,
    )
    s.chk(r_nb.returncode == 0 and nb_out.is_file(), "builds studio-nb.html", r_nb.stderr)

    r_en = call_builder(
        BUILDER,
        [
            "--out", str(en_out),
            "--title", "Tun Studio",
            "--requested-by", "Analytics Team",
            "--source", "Tun Studio test build",
            "--lang", "en",
        ],
        epoch=EPOCH,
    )
    s.chk(r_en.returncode == 0 and en_out.is_file(), "builds studio-en.html", r_en.stderr)

    nb_text = nb_out.read_text(encoding="utf-8")
    en_text = en_out.read_text(encoding="utf-8")
    s.chk('<html lang="nb">' in nb_text, "studio-nb sets lang=nb")
    s.chk('<html lang="en">' in en_text, "studio-en sets lang=en")
    s.chk("PROVENANCE" in nb_text and "Analyseteamet" in nb_text, "studio-nb carries provenance block")
    s.chk("Artefact Exception v1.1" in nb_text, "studio-nb preserves Artefact Runtime licence header")
    s.chk("prefers-color-scheme: dark" in nb_text, "studio-nb includes auto dark theme CSS")

    # 2. Browser verification in headless Chromium from file://
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        s.chk(False, "playwright installed (run with: uv run --extra verify python tests/test_studio.py)")
        return s.finish()

    generated_out = work / "generated.html"

    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            # 2a. Open studio-nb.html from file://
            ctx = browser.new_context(viewport={"width": 1366, "height": 900})
            page = ctx.new_page()
            studio_console_errors: list[str] = []
            studio_page_errors: list[str] = []
            studio_ext_reqs: list[str] = []

            page.on("console", lambda m: studio_console_errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda err: studio_page_errors.append(str(err)))
            page.on(
                "request",
                lambda req: studio_ext_reqs.append(req.url)
                if req.url.startswith(("http://", "https://"))
                else None,
            )

            page.goto(nb_out.resolve().as_uri(), wait_until="load")

            # Click "Load synthetic demo"
            page.locator("#load-demo-btn").click()

            frame = page.frame_locator("#studio-preview")
            frame.locator("#kpis .kpi").first.wait_for(state="visible", timeout=5000)
            kpi_count = frame.locator("#kpis .kpi").count()
            s.chk(kpi_count >= 3, "live preview iframe renders demo KPIs", f"count={kpi_count}")

            svg_bars = frame.locator("svg.bar-chart rect").count()
            s.chk(svg_bars >= 2, "live preview iframe renders demo SVG bar chart", f"bars={svg_bars}")

            # Switch shape to register and verify
            page.locator("#cfg-shape").select_option("register")
            frame.locator("#reg-search").wait_for(state="visible", timeout=5000)
            reg_rows = frame.locator("#tbl-wrap tbody tr").count()
            s.eq("register preview renders all 12 demo rows", reg_rows, 12)

            # Switch back to dashboard
            page.locator("#cfg-shape").select_option("dashboard")
            frame.locator("#kpis #kpi-total").wait_for(state="visible", timeout=5000)
            svg_bars_back = frame.locator("svg.bar-chart rect").count()
            s.chk(svg_bars_back >= 2, "switching back to dashboard restores SVG chart", f"bars={svg_bars_back}")

            # Extract generated standalone HTML
            gen_html = page.evaluate("() => window.__TUN_STUDIO_BUILD__()")
            s.chk(isinstance(gen_html, str) and len(gen_html) > 1000, "window.__TUN_STUDIO_BUILD__() returns HTML")
            generated_out.write_text(gen_html, encoding="utf-8")

            s.eq("studio zero console errors", studio_console_errors, [])
            s.eq("studio zero page errors", studio_page_errors, [])
            s.eq("studio zero external network requests", studio_ext_reqs, [])
            ctx.close()

            # 2b. Inspect generated.html statically
            s.chk("PROVENANCE" in gen_html, "generated.html carries PROVENANCE comment")
            s.chk("Made with   : Tún - tun.community" in gen_html, "generated.html carries Origin Notice")
            s.chk("http://" not in gen_html and "https://" not in gen_html, "generated.html contains zero external URLs")

            # 2c. Open generated.html in a fresh page from file://
            gen_ctx = browser.new_context(viewport={"width": 1366, "height": 900})
            gen_page = gen_ctx.new_page()
            gen_console_errors: list[str] = []
            gen_page_errors: list[str] = []
            gen_ext_reqs: list[str] = []

            gen_page.on("console", lambda m: gen_console_errors.append(m.text) if m.type == "error" else None)
            gen_page.on("pageerror", lambda err: gen_page_errors.append(str(err)))
            gen_page.on(
                "request",
                lambda req: gen_ext_reqs.append(req.url)
                if req.url.startswith(("http://", "https://"))
                else None,
            )

            gen_page.goto(generated_out.resolve().as_uri(), wait_until="load")
            gen_page.locator("#kpi-total").wait_for(state="visible", timeout=5000)
            total_before = gen_page.locator("#kpi-total").inner_text().strip()

            filter_sel = gen_page.locator("#art-filter")
            options = filter_sel.locator("option").all_inner_texts()
            s.chk(len(options) >= 2, "generated.html filter has selectable values", str(options))

            filter_sel.select_option(index=1)
            total_after = gen_page.locator("#kpi-total").inner_text().strip()
            s.chk(
                total_after != total_before,
                "interactive filter changes KPI total",
                f"before={total_before!r} after={total_after!r}",
            )

            s.eq("generated.html zero console errors", gen_console_errors, [])
            s.eq("generated.html zero page errors", gen_page_errors, [])
            s.eq("generated.html zero external network requests", gen_ext_reqs, [])
            gen_ctx.close()

            # 2d. No-JS fallback check on studio-nb.html and generated.html
            nojs_ctx = browser.new_context(java_script_enabled=False, viewport={"width": 1366, "height": 820})
            nojs_page = nojs_ctx.new_page()
            nojs_page.goto(nb_out.resolve().as_uri(), wait_until="load")
            s.chk(nojs_page.locator(".nojs-fallback").is_visible(), "studio no-JS fallback is visible")
            s.chk(not nojs_page.locator(".studio-grid").is_visible(), "studio interactive grid is hidden without JS")

            nojs_page.goto(generated_out.resolve().as_uri(), wait_until="load")
            s.chk(nojs_page.locator(".nojs-box").is_visible(), "generated.html no-JS fallback is visible")
            nojs_ctx.close()
        finally:
            browser.close()

    # 3. Accessibility verification: studio-nb.html and generated.html (desktop & phone, light & dark)
    s.eq("verify_a11y light passes on studio-nb.html", verify_a11y.check(nb_out, ("chromium",), quiet=False, dark=False), 0)
    s.eq("verify_a11y dark passes on studio-nb.html", verify_a11y.check(nb_out, ("chromium",), quiet=False, dark=True), 0)
    s.eq("verify_a11y light passes on generated.html", verify_a11y.check(generated_out, ("chromium",), quiet=False, dark=False), 0)
    s.eq("verify_a11y dark passes on generated.html", verify_a11y.check(generated_out, ("chromium",), quiet=False, dark=True), 0)
    vp_dir = work / "vp"
    vp_dir.mkdir(exist_ok=True)
    s.eq("verify_viewports passes on studio-nb.html", verify_viewports.check(nb_out, vp_dir, quiet=True, engines=("chromium",)), 0)
    s.eq("verify_viewports passes on generated.html", verify_viewports.check(generated_out, vp_dir, quiet=True, engines=("chromium",)), 0)

    return s.finish()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="tun-studio-") as td:
        sys.exit(run(pathlib.Path(td)))
