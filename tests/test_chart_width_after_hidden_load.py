#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A chart drawn while its frame had no size must redraw once the frame gets one."""
from __future__ import annotations

import pathlib
import shutil
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _harness  # noqa: E402
import pw_pool  # noqa: E402

ROOT = _harness.ROOT
CASES = [
    ("single-file dashboard", ROOT / "examples" / "01-hello-dashboard" / "salg-dashboard.html", "#chart1, #chart2"),
    ("cube dashboard", ROOT / "examples" / "03-cube-dashboard" / "transaksjoner.html", "#charts svg, #trend svg"),
]
FRAME_W, FRAME_H, TOLERANCE_PX = 1100, 900, 2
HOST = '<!doctype html><meta charset="utf-8"><iframe id="f" src="{name}" style="display:none;width:{w}px;height:{h}px;border:0"></iframe>'
MEASURE = """sel => [...document.querySelectorAll(sel)].map(s => ({
  id: s.id || s.parentElement.id,
  vb: s.childElementCount > 0 && s.hasAttribute("viewBox") && s.viewBox && s.viewBox.baseVal ? Math.round(s.viewBox.baseVal.width) : null,
  px: Math.round(s.getBoundingClientRect().width)
}))"""
SWALLOW = "window.addEventListener('resize', e => e.stopImmediatePropagation(), true); window.__swallowed = true;"


def poll_charts(inner, sel: str, pred, budget_ms: int, step_ms: int = 25) -> tuple[list, int]:
    waited = 0
    charts = inner.evaluate(MEASURE, sel)
    while waited < budget_ms:
        if charts and pred(charts):
            return charts, waited
        inner.page.wait_for_timeout(step_ms)
        waited += step_ms
        charts = inner.evaluate(MEASURE, sel)
    return charts, waited


def main() -> int:
    s = _harness.Suite()
    if not pw_pool.activate():
        s.chk(False, "Playwright is installed", "uv sync --extra verify && uv run playwright install chromium")
        return s.finish()
    from playwright.sync_api import sync_playwright

    with tempfile.TemporaryDirectory(prefix="tun-hidden-load-") as td, sync_playwright() as p:
        tmp = pathlib.Path(td)
        browser = p.chromium.launch()
        try:
            runs = [("as the host behaves (no resize event)", True, False, True),
                    ("control: resize fires", False, False, True),
                    ("mutant: ResizeObserver disabled", True, True, False)]
            for (mode, swallow, mutate, expect_ok), (base_lbl, art, sel) in [(r, c) for r in runs for c in CASES]:
                label = f"{base_lbl}, {mode}"
                if not art.is_file():
                    s.chk(False, f"{label}: artefact exists", str(art)); continue
                src = art.read_text("utf-8")
                if mutate:
                    hook = 'typeof ResizeObserver === "function"'
                    s.chk(src.count(hook) == 1, f"{label}: the fix is where the mutant expects it")
                    src = src.replace(hook, "false")
                name = ("mutant-" if mutate else "") + art.name
                (tmp / name).write_text(src, "utf-8")
                host = tmp / f"host-{name}"
                host.write_text(HOST.format(name=name, w=FRAME_W, h=FRAME_H), "utf-8")

                ctx = browser.new_context(viewport={"width": FRAME_W + 40, "height": FRAME_H + 40})
                if swallow:
                    ctx.add_init_script(SWALLOW)
                page = ctx.new_page()
                page.goto(host.as_uri())
                page.frame_locator("#f").locator(sel.split(",")[0].strip()).first.wait_for(state="attached", timeout=15000)
                inner = page.frames[1]
                _, boot_ms = poll_charts(inner, sel, lambda cs: all(c["vb"] is not None for c in cs), 8000)
                hidden_w = inner.evaluate("innerWidth")
                s.chk(hidden_w == 0, f"{label}: booted while frame had no width (innerWidth {hidden_w}, {boot_ms} ms)")
                page.evaluate("document.getElementById('f').style.display = 'block'")
                charts, waited = poll_charts(
                    inner, sel,
                    lambda cs: all(c["vb"] is not None and c["px"] > 0 and abs(c["vb"] - c["px"]) <= TOLERANCE_PX for c in cs),
                    budget_ms=8000 if expect_ok else 350,
                )
                s.chk(len(charts) >= 2, f"{label}: found the charts ({len(charts)})", str(charts))
                right = [c["vb"] is not None and c["px"] > 0 and abs(c["vb"] - c["px"]) <= TOLERANCE_PX for c in charts]
                detail = f"settled after {waited} ms; " + ", ".join(f"#{c['id'] or '?'} viewBox {c['vb']} vs {c['px']}" for c in charts)
                s.chk(all(right) if expect_ok else not all(right),
                      f"{label}: {'every chart drawn for its real width' if expect_ok else 'suite notices missing fix'} ({detail})")
                ctx.close()

            solo_dash = tmp / "solo-paired-dash.html"
            shutil.copy2(ROOT / "examples" / "02-paired-dashboard" / "dash.html", solo_dash)
            ctx = browser.new_context(viewport={"width": 900, "height": 640})
            page, solo_errors = ctx.new_page(), []
            page.on("pageerror", lambda e: solo_errors.append(str(e)))
            page.goto(solo_dash.as_uri(), wait_until="load")
            page.set_viewport_size({"width": 620, "height": 500})
            page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
            s.chk(not solo_errors, "paired dash.html without data.js: zero pageerror on load + resize", "; ".join(solo_errors[:3]))
            ctx.close()
        finally:
            browser.close()
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
