#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Render identity from file://, with and without script, in both colour schemes.

TUN_BRAND_ENGINES=chromium,firefox,webkit selects the release matrix.
"""
from __future__ import annotations

import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _harness  # noqa: E402
import pw_pool  # noqa: E402

ROOT = _harness.ROOT
PAGES = (
    "01-hello-dashboard/salg-dashboard.html",
    "28-one-dataset-three-artefacts/kube.html",
    "23-process-diagram/tun-workflow.html",
    "37-printable-onepager/ett-ark.html",
    "18-portable-slide-deck/maalebandet.html",
    "21-slide-deck-detail-overlay/detail-overlay-pattern.html",
    "56-functional-app/snapshot.html",
)


def main() -> int:
    s = _harness.Suite()
    pw_pool.activate()
    from playwright.sync_api import sync_playwright

    seen = 0
    with sync_playwright() as pw:
        for engine in os.environ.get("TUN_BRAND_ENGINES", "chromium").split(","):
            browser = getattr(pw, engine).launch()
            try:
                for script in (True, False):
                    for scheme in ("light", "dark"):
                        ctx = browser.new_context(java_script_enabled=script, color_scheme=scheme,
                                                  viewport={"width": 390, "height": 844}, has_touch=True)
                        page = ctx.new_page()
                        remote: list[str] = []
                        page.on("request", lambda r, rem=remote: rem.append(r.url) if r.url.startswith(("http:", "https:")) else None)
                        try:
                            for rel in PAGES:
                                remote.clear()
                                page.goto((ROOT / "examples" / rel).as_uri(), wait_until="load")
                                tag = f"{engine}/{scheme}/js={int(script)}/{rel.split('/')[0]}"
                                link = page.locator(".tun-credit a")
                                icon = page.locator('link[rel="icon"]')
                                link.scroll_into_view_if_needed()
                                box = link.bounding_box()
                                ok_base = (
                                    link.count() == 1 and link.is_visible()
                                    and link.get_attribute("href") == "https://tun.community"
                                    and icon.count() == 1
                                    and (icon.get_attribute("href") or "").startswith("data:image/svg+xml,")
                                    and not remote and box is not None
                                    and box["width"] > 0 and box["height"] > 0 and box["x"] >= 0
                                    and (rel.startswith("37-") or box["x"] + box["width"] <= 391)
                                )
                                if not script and rel.startswith(("18-", "21-")):
                                    ink = link.evaluate("(el) => getComputedStyle(el).color")
                                    stage = page.locator(".slide").first.evaluate("(el) => getComputedStyle(el).backgroundColor")
                                    ok_base = ok_base and ink != stage
                                if script:
                                    loaded = page.evaluate("""() => new Promise(res => {
                                      const img = new Image(); img.onload = () => res(img.naturalWidth > 0);
                                      img.onerror = () => res(false); img.src = document.querySelector('link[rel="icon"]').href;
                                    })""")
                                    ok_base = ok_base and bool(loaded)
                                s.chk(ok_base, f"{tag}: brand credit, favicon, bounds, offline", str(remote))
                                seen += 1
                        finally:
                            ctx.close()
            finally:
                browser.close()
    s.chk(seen >= 28, f"Branding render matrix: {seen} page/scheme/script/engine combinations")
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
