#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The showcase stays fresh, opens every compressed example, and reads without JavaScript."""
from __future__ import annotations

import base64
import gzip
import pathlib
import re
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _harness  # noqa: E402
import build_showcase  # noqa: E402
import i18n  # noqa: E402
import pw_pool  # noqa: E402

ROOT = _harness.ROOT
SHOWCASE = ROOT / "examples" / "54-showcase" / "oversikt.html"
LIVE = re.compile(r'data-live="([^"]+)"')
ADVANCE_JS = """(expected) => {
  const frame = document.getElementById('stage-frame'), nextBtn = document.getElementById('stage-next');
  const parent = frame.parentNode, after = frame.nextSibling, bad = [];
  if (frame.srcdoc !== expected[0]) bad.push('1');
  frame.remove();
  try {
    for (let i = 1; i < expected.length; i++) {
      nextBtn.click();
      if (frame.srcdoc !== expected[i]) bad.push(String(i + 1));
    }
  } finally { parent.insertBefore(frame, after); }
  return bad;
}"""


def freshness(showcase: pathlib.Path, examples: pathlib.Path) -> tuple[int, str]:
    r = _harness.call_builder("check_showcase_fresh", ["--showcase", str(showcase), "--examples", str(examples)])
    return r.returncode, (r.stdout + r.stderr).strip()


def static_checks(s: _harness.Suite) -> tuple[list[str], list[str]]:
    text = SHOWCASE.read_text(encoding="utf-8")
    payloads = LIVE.findall(text)
    examples = [e for e in (build_showcase.read_example(p)
                            for p in sorted(SHOWCASE.parent.parent.iterdir()) if p.is_dir())
                if e and e["dir"].resolve() != SHOWCASE.parent.resolve() and e["page"]]
    s.chk(len(payloads) == len(examples) and bool(payloads), f"all {len(examples)} selected live examples are present", str(len(payloads)))
    s.chk(all(p.startswith(build_showcase.LIVE_PREFIX) for p in payloads), "every live payload is marked as gzip")
    decoded = [build_showcase.inline_siblings(e["page"]).decode("utf-8") for e in examples]
    actual = [build_showcase.decode_live(p).decode("utf-8") for p in payloads]
    s.chk(actual == decoded, "each payload equals its own selected source page")
    packed, plain = sum(len(p) for p in payloads), sum(len(base64.b64encode(d.encode("utf-8"))) for d in decoded)
    s.chk(packed < plain * 0.5, "gzip base64 is less than half the plain base64 size", f"{packed} vs {plain}")
    s.chk('id="start-example" href="#example-01"' in text and 'id="example-01"' in text, "the primary action and its no-JavaScript target exist")
    cards = {n: re.search(rf'<li class="card" id="example-{n}".*?</li>', text, re.S).group() for n in ("17", "28")}
    photos = [re.search(r'data:image/jpeg;base64,([^"]+)', c).group(1) for c in cards.values()]
    s.chk(photos[0] != photos[1], "same-named pages keep their own photographs")
    defined, used = set(re.findall(r'(--[a-z0-9-]+)\s*:', text)), set(re.findall(r'var\((--[a-z0-9-]+)\)', text))
    s.chk(not used - defined, "every gallery CSS variable is defined", str(sorted(used - defined)))
    tables = i18n.load_all("showcase")
    s.chk(tables["nb"]["start_example"] == "Åpne det første eksempelet" and tables["en"]["start_example"] == "Open the first example",
          "the primary action is explicit in Norwegian and English")

    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        ex_dir = tmp / "examples"
        src_dir = ex_dir / "01-one"
        src_dir.mkdir(parents=True)
        (src_dir / "README.md").write_text("# One\n\nA synthetic freshness fixture.\n", encoding="utf-8")
        src, raw = src_dir / "one.html", b"<!DOCTYPE html><title>Same decoded page</title>"
        src.write_bytes(raw)
        sc = tmp / "gallery.html"
        alt = "gzip:" + base64.b64encode(gzip.compress(raw, compresslevel=1, mtime=0)).decode("ascii")
        s.chk(alt != build_showcase.encode_live(raw), "the freshness fixture really has different compressed bytes")
        sc.write_text(f'<li class="card" id="example-01" data-live="{alt}" data-num="01"></li>', encoding="utf-8")
        code, out = freshness(sc, ex_dir)
        s.chk(code == 0, "freshness compares decoded content, not compressed bytes", out)
        src.write_bytes(raw + b"<p>stale</p>")
        code, out = freshness(sc, ex_dir)
        s.chk(code == 1 and "payload differs" in out, "a changed source makes freshness fail", out)
        src.write_bytes(raw)
        other = ex_dir / "02-two"; other.mkdir()
        (other / "README.md").write_text("# Two\n\nA second fixture.\n", encoding="utf-8")
        (other / "two.html").write_text("<p>not embedded</p>", encoding="utf-8")
        code, out = freshness(sc, ex_dir)
        s.chk(code == 1 and "example 02: no card" in out, "a new example without a gallery card makes freshness fail", out)
        sc.write_text('<li class="card" id="example-01" data-live="gzip:not-base64" data-num="01"></li>', encoding="utf-8")
        code, out = freshness(sc, ex_dir)
        s.chk(code == 1 and "not valid" in out, "a corrupt compressed payload fails loudly", out)
    return payloads, decoded


def browser_checks(s: _harness.Suite, expected: list[str]) -> None:
    from playwright.sync_api import sync_playwright
    pw_pool.activate()
    url = SHOWCASE.resolve().as_uri()
    with sync_playwright() as pw:
        for engine in ("chromium", "webkit"):
            browser = getattr(pw, engine).launch()
            page = browser.new_page(viewport={"width": 1366, "height": 900})
            errors, remote = [], []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("request", lambda r: remote.append(r.url) if r.url.startswith(("http:", "https:")) else None)
            page.goto(url)
            s.chk(page.locator("#start-example").inner_text() == "Åpne det første eksempelet", f"{engine}: first-example action starts in Norwegian")
            for fallback in (False, True):
                if fallback:
                    page.evaluate("Object.defineProperty(window, 'DecompressionStream', {value: undefined, configurable: true})")
                page.click("#start-example")
                s.chk(page.locator("#stage-frame").evaluate("f => f.srcdoc") == expected[0], f"{engine}: first stage equals its source (fallback={fallback})")
                bad = page.evaluate(ADVANCE_JS, expected)
                s.chk(not bad, f"{engine}: all {len(expected)} pages decode through the stage (fallback={fallback})", str(bad))
            page.click('[data-lang="en"]')
            s.chk(page.locator("#start-example").inner_text() == "Open the first example", f"{engine}: action switches to English")
            page.evaluate("document.getElementById('example-01').setAttribute('data-live', 'gzip:not-base64')")
            page.click("#start-example")
            s.chk(page.locator("#decode-error").is_visible(), f"{engine}: bad payload has a visible error")
            errors = [e for e in errors if "Permission policy 'Fullscreen'" not in e]
            s.chk(not errors, f"{engine}: no new script error", str(errors))
            s.chk(not remote, f"{engine}: stage stays offline", str(remote[:3]))
            page.close()

            ctx = browser.new_context(java_script_enabled=False, viewport={"width": 390, "height": 844})
            plain = ctx.new_page(); plain.goto(url); plain.click("#start-example")
            s.chk(plain.evaluate("location.hash") == "#example-01", f"{engine}: no-JS action reaches the readable card")
            s.chk(len(plain.locator("body").inner_text()) > 10000, f"{engine}: no-JS content remains readable")
            ctx.close(); browser.close()


def main() -> int:
    s = _harness.Suite()
    _payloads, decoded = static_checks(s)
    browser_checks(s, decoded)
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
