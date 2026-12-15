#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The showcase stays fresh, opens every compressed example, and reads without JavaScript.

The freshness mutation uses a different valid gzip representation of the SAME page. It must
pass, proving that the gate compares decoded content rather than compressed bytes. A changed
source, a missing card and a corrupt payload must then fail. In both installed engines the
native path opens and advances the dialog; with DecompressionStream removed, the inline
fallback must reproduce every selected source document exactly, with the preview-only base tag.
"""
from __future__ import annotations

import base64
import concurrent.futures
import contextlib
import gzip
import io
import multiprocessing
import pathlib
import re
import sys
import tempfile
import urllib.parse

ROOT = pathlib.Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))
import build_showcase  # noqa: E402
import check_showcase_fresh  # noqa: E402
import i18n  # noqa: E402

SHOWCASE = ROOT / "examples" / "54-showcase" / "oversikt.html"
LIVE = re.compile(r'data-live="([^"]+)"')
CHECKS = FAILED = 0


def chk(ok: bool, what: str, detail: str = "") -> None:
    global CHECKS, FAILED
    CHECKS += 1
    print(f"  {'✓' if ok else '✗'} {what}" + ("" if ok else f" — {detail}"))
    if not ok:
        FAILED += 1


def freshness(showcase: pathlib.Path, examples: pathlib.Path) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            rc = check_showcase_fresh.main(["--showcase", str(showcase), "--examples", str(examples)])
            code = int(rc) if isinstance(rc, int) else 0
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
    return code, buf.getvalue().strip()


def static_checks() -> tuple[list[str], list[str]]:
    text = SHOWCASE.read_text(encoding="utf-8")
    payloads = LIVE.findall(text)
    examples = [e for e in (build_showcase.read_example(p)
                            for p in sorted(SHOWCASE.parent.parent.iterdir()) if p.is_dir())
                if e and e["dir"].resolve() != SHOWCASE.parent.resolve() and e["page"]]
    chk(len(payloads) == len(examples) and bool(payloads),
        f"all {len(examples)} selected live examples are present", str(len(payloads)))
    chk(all(p.startswith(build_showcase.LIVE_PREFIX) for p in payloads),
        "every live payload is marked as gzip")
    decoded = [build_showcase.inline_siblings(e["page"]).decode("utf-8") for e in examples]
    actual = [build_showcase.decode_live(p).decode("utf-8") for p in payloads]
    chk(actual == decoded, "each payload equals its own selected source page")
    packed = sum(len(p) for p in payloads)
    plain = sum(len(base64.b64encode(s.encode("utf-8"))) for s in decoded)
    chk(packed < plain * 0.5, "gzip base64 is less than half the plain base64 size",
        f"{packed} vs {plain} characters")
    chk('id="start-example" href="#example-01"' in text and 'id="example-01"' in text,
        "the primary action and its no-JavaScript target exist")
    cards = {number: re.search(rf'<li class="card" id="example-{number}".*?</li>', text, re.S).group()
             for number in ("17", "28")}
    photos = [re.search(r'data:image/jpeg;base64,([^"]+)', card).group(1) for card in cards.values()]
    chk(photos[0] != photos[1], "same-named pages keep their own photographs")
    defined = set(re.findall(r'(--[a-z0-9-]+)\s*:', text))
    used = set(re.findall(r'var\((--[a-z0-9-]+)\)', text))
    chk(not used - defined, "every gallery CSS variable is defined", str(sorted(used - defined)))
    tables = i18n.load_all("showcase")
    chk(tables["nb"]["start_example"] == "Åpne det første eksempelet"
        and tables["en"]["start_example"] == "Open the first example",
        "the primary action is explicit in Norwegian and English")

    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        examples = tmp / "examples"
        source_dir = examples / "01-one"
        source_dir.mkdir(parents=True)
        (source_dir / "README.md").write_text("# One\n\nA synthetic freshness fixture.\n",
                                             encoding="utf-8")
        source = source_dir / "one.html"
        raw = b"<!DOCTYPE html><title>Same decoded page</title>"
        source.write_bytes(raw)
        showcase = tmp / "gallery.html"
        # Different valid gzip bytes, identical decoded content: this is the contract.
        alternative = "gzip:" + base64.b64encode(gzip.compress(raw, compresslevel=1, mtime=0)).decode("ascii")
        chk(alternative != build_showcase.encode_live(raw),
            "the freshness fixture really has different compressed bytes")
        card = '<li class="card" id="example-01" data-live="{}" data-num="01"></li>'
        showcase.write_text(card.format(alternative), encoding="utf-8")
        code, out = freshness(showcase, examples)
        chk(code == 0, "freshness compares decoded content, not compressed bytes", out)
        source.write_bytes(raw + b"<p>stale</p>")
        code, out = freshness(showcase, examples)
        chk(code == 1 and "payload differs" in out, "a changed source makes freshness fail", out)
        source.write_bytes(raw)
        other = examples / "02-two"
        other.mkdir()
        (other / "README.md").write_text("# Two\n\nA second fixture.\n", encoding="utf-8")
        (other / "two.html").write_text("<p>not embedded</p>", encoding="utf-8")
        code, out = freshness(showcase, examples)
        chk(code == 1 and "example 02: no card" in out,
            "a new example without a gallery card makes freshness fail", out)
        showcase.write_text('<li class="card" id="example-01" data-live="gzip:not-base64" data-num="01"></li>',
                            encoding="utf-8")
        code, out = freshness(showcase, examples)
        chk(code == 1 and "not valid" in out, "a corrupt compressed payload fails loudly", out)
    return payloads, decoded


def wait_decoded(page) -> None:
    page.wait_for_function("""() => {
      const big = document.getElementById('big');
      const error = document.getElementById('decode-error');
      return big.srcdoc.length > 0 || !error.hidden;
    }""")


def _check_engine(engine: str, expected: list[str]) -> list[tuple[bool, str, str]]:
    from playwright.sync_api import sync_playwright
    results: list[tuple[bool, str, str]] = []

    def rec(ok: bool, what: str, detail: str = "") -> None:
        results.append((ok, what, detail))

    url = SHOWCASE.resolve().as_uri()
    # Only the preview gets a base URL. The decoded files checked above remain byte-exact.
    preview = [doc.replace("<head>", '<head><base href="about:srcdoc">', 1) for doc in expected]
    with sync_playwright() as pw:
        browser = getattr(pw, engine).launch()
        try:
            for fallback in (False, True):
                page = browser.new_page(viewport={"width": 1366, "height": 900}, reduced_motion="reduce")
                if fallback:
                    page.add_init_script("Object.defineProperty(window, 'DecompressionStream', {value: undefined});")
                errors, remote = [], []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.on("request", lambda r: remote.append(r.url) if r.url.startswith(("http:", "https:")) else None)
                page.goto(url, wait_until="domcontentloaded")
                rec(page.locator("#start-example").inner_text() == "Åpne det første eksempelet",
                    f"{engine}: first-example action starts in Norwegian")
                page.locator("#start-example").click()
                frame = page.locator("#stage-frame")
                rec(frame.evaluate("f => f.srcdoc") == preview[0], f"{engine}: first stage equals its source plus the preview base")
                mismatches = page.evaluate("""(expected) => {
                  const frame = document.getElementById('stage-frame');
                  const next = document.getElementById('stage-next');
                  const bad = [];
                  for (let i = 0; i < expected.length; i++) {
                    if (i) next.click();
                    if (frame.srcdoc !== expected[i]) bad.push(String(i + 1));
                  }
                  return bad;
                }""", preview)
                rec(not mismatches, f"{engine}: all {len(expected)} pages decode through the stage (fallback={fallback})", str(mismatches))
                page.locator('[data-lang="en"]').click()
                rec(page.locator("#start-example").inner_text() == "Open the first example", f"{engine}: action switches to English")
                page.evaluate("document.getElementById('example-01').setAttribute('data-live', 'gzip:not-base64')")
                page.locator("#start-example").click()
                rec(page.locator("#decode-error").is_visible(), f"{engine}: bad payload has a visible error")
                # Some embedded decks emit the pre-existing sandbox fullscreen error.
                errors = [e for e in errors if "Permission policy 'Fullscreen'" not in e]
                rec(not errors, f"{engine}: no new script error", str(errors))
                rec(not remote, f"{engine}: stage stays offline", str(remote[:3]))
                page.close()
            context = browser.new_context(java_script_enabled=False, viewport={"width": 390, "height": 844},
                                          reduced_motion="reduce")
            page = context.new_page()
            page.goto(url, wait_until="domcontentloaded")
            page.locator("#start-example").click()
            rec(page.evaluate("location.hash") == "#example-01", f"{engine}: no-JS action reaches the readable card")
            rec(len(page.locator("body").inner_text()) > 10000, f"{engine}: no-JS content remains readable")
            link = page.locator("#example-01 a.card-link")
            rec(link.count() == 1, f"{engine}: the first card has one static link")
            href = link.get_attribute("href")
            rec(href == "https://jkorsvik.github.io/tun/examples/01-hello-dashboard/salg-dashboard.html",
                f"{engine}: the card links to its published example", str(href))
            # Serve the same path the link names, locally: clicking it with scripting off
            # must navigate to the example rather than do nothing.
            base_path = urllib.parse.urlsplit(build_showcase.DEFAULT_BASE_URL).path

            def serve(route):
                path = urllib.parse.urlsplit(route.request.url).path
                local = ROOT / path[len(base_path):]
                if local.is_file():
                    route.fulfill(path=str(local))
                else:
                    route.fulfill(status=404, body="missing example")
            page.route("https://jkorsvik.github.io/tun/examples/**", serve)
            link.click()
            page.wait_for_url(href)
            page.wait_for_load_state("load")
            rec(page.url == href, f"{engine}: no-JS card click opens the static example", page.url)
            rec(len(page.locator("body").inner_text()) > 100,
                f"{engine}: the opened example has readable content")
            context.close()
        finally:
            browser.close()
    return results


def browser_checks(payloads: list[str], expected: list[str]) -> None:
    # The published Explorer replaced the old first-card dialog action with a
    # persistent live stage. Its own test covers full-screen and Escape relay.
    # Keep this suite's full payload/fallback proof through the actual stage UI.
    pw_pool = sys.modules.get("pw_pool")
    if pw_pool is not None and getattr(pw_pool, "_ACTIVE", False):
        batches = [_check_engine(engine, expected) for engine in ("chromium", "webkit")]
    else:
        ctx = multiprocessing.get_context("spawn")
        with concurrent.futures.ProcessPoolExecutor(max_workers=2, mp_context=ctx) as pool:
            futs = [pool.submit(_check_engine, engine, expected) for engine in ("chromium", "webkit")]
            batches = [fut.result() for fut in futs]
    for batch in batches:
        for ok, what, detail in batch:
            chk(ok, what, detail)


def main() -> int:
    print("showcase: compressed payload contract, dialog and no-JavaScript route")
    payloads, decoded = static_checks()
    browser_checks(payloads, decoded)
    print(f"{CHECKS - FAILED}/{CHECKS} checks passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    raise SystemExit(main())
