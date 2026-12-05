#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Browser half of the feedback-link tests. Needs Playwright, and fails without it."""
from __future__ import annotations

import pathlib
import sys
import tempfile
import urllib.parse

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _harness  # noqa: E402
import pw_pool  # noqa: E402
from test_tun_feedback import build_cube, build_rows  # noqa: E402

ISSUE = "https://forge.example/acme/tun/issues/new?labels=feedback"


def fields(href: str) -> tuple[str, dict[str, str]]:
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(href).query)
    subject = (q.get("subject") or q.get("title") or [""])[0]
    body = (q.get("body") or [""])[0].replace("\r\n", "\n")
    return subject, {k: v for line in body.splitlines() if ": " in line for k, v in [line.split(": ", 1)]}


def main() -> int:
    s = _harness.Suite()
    if not pw_pool.activate():
        s.chk(False, "playwright importable", "run with: uv run --extra verify python tests/test_feedback_link_browser.py")
        return s.finish()
    from playwright.sync_api import sync_playwright

    with tempfile.TemporaryDirectory() as td, sync_playwright() as pw:
        tmp = pathlib.Path(td)
        browser = pw.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1280, "height": 800})
        nojs_ctx = browser.new_context(java_script_enabled=False)
        pg, nojs_pg = ctx.new_page(), nojs_ctx.new_page()
        to_verify: list[tuple[str, pathlib.Path]] = []
        try:
            for kind, target, title, source in (
                ("rows", "rapport@example.org", "Salg test", "syntetisk"),
                ("cube", ISSUE, "Kube test", "salgsdata.csv — "),
            ):
                plain, fb = tmp / f"{kind}.html", tmp / f"{kind}-fb.html"
                builder = build_rows if kind == "rows" else build_cube
                r1, r2 = builder(plain), builder(fb, "--feedback-to", target)
                s.chk(r1.returncode == r2.returncode == 0, f"{kind}: builds", (r1.stderr + r2.stderr)[-200:])

                pg.goto(fb.as_uri(), wait_until="load")
                link = pg.locator("#tun-feedback")
                link.wait_for(state="visible")
                link.focus()
                href = link.get_attribute("href") or ""
                subject, f = fields(href)
                ua = pg.evaluate("navigator.userAgent")
                s.chk(href.startswith(("mailto:rapport@example.org?" if kind == "rows" else ISSUE + "&title=")),
                      f"{kind}: live href points at the target", href[:60])
                s.eq(f"{kind}: subject names the artefact", subject, f"Tilbakemelding: {title}")
                want = {"Artefakt": title, "Protokoll": "file", "Visning": "lokal fil", "Nettleser": ua,
                        "Vindu": "1280x800 @1x", "JavaScript": "ja", "Skriptfeil": "0"}
                wrong = {k: f.get(k) for k, v in want.items() if f.get(k) != v}
                s.chk(not wrong, f"{kind}: every live snapshot field is right", str(wrong))
                s.chk(bool(f.get("Bygget")) and f.get("Kilde", "").startswith(source),
                      f"{kind}: build time and source come along", str(f)[:200])
                s.eq(f"{kind}: mailto body uses CRLF, issue body LF", "%0D%0A" in href, kind == "rows")

                pg.evaluate("setTimeout(() => { throw new Error('test error'); }, 0)")
                pg.wait_for_timeout(40)
                link.hover()
                s.eq(f"{kind}: a later script error is counted at the moment of use",
                     fields(link.get_attribute("href") or "")[1].get("Skriptfeil"), "1")

                nojs_pg.goto(fb.as_uri(), wait_until="load")
                nlink = nojs_pg.locator("#tun-feedback")
                static = fb.read_text("utf-8").split('id="tun-feedback" href="', 1)[1].split('"', 1)[0]
                s.chk(nlink.is_visible(), f"{kind}: JS off, the link is visible")
                s.eq(f"{kind}: JS off, the href is the static one", nlink.get_attribute("href"), static.replace("&amp;", "&"))
                s.eq(f"{kind}: JS off, it says so", fields(nlink.get_attribute("href") or "")[1].get("JavaScript"), "nei")

                pg.goto(plain.as_uri(), wait_until="load")
                s.eq(f"{kind}: no flag, no link", pg.locator("#tun-feedback").count(), 0)
                to_verify.extend([(kind, plain), (kind, fb)])
        finally:
            nojs_ctx.close(); ctx.close(); browser.close()

        for kind, f_ in to_verify:
            r = _harness.call_builder("verify_dashboard", [str(f_)])
            s.chk(r.returncode == 0 and "✓ PASS" in r.stdout, f"{kind}: verify_dashboard passes on {f_.name}", r.stdout[-200:])
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
