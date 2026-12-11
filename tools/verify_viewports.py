#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Check one built artefact at every supported viewport (overflow, 44 px touch targets, text floor)."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify_standalone_core import add_engines_arg  # noqa: E402

VIEWPORTS = [
    ("conference", 1600, 900, False),
    ("laptop", 1366, 768, False),
    ("tablet-portrait", 768, 1024, True),
    ("tablet-landscape", 1024, 768, True),
    ("phone-portrait", 390, 844, True),
    ("phone-landscape", 844, 390, True),
]
MIN_TOUCH_PX = 44
MIN_TEXT_PX = 14.0
OVERFLOW_SLACK_PX = 2
INTERACTIVE_SELECTOR = (
    "a[href], button, input:not([type=hidden]), select, textarea, summary, "
    "[role=button], [role=tab], [role=checkbox], [role=switch], [tabindex]"
)

MEASURE_JS = """(minPx) => {
  const doc = document.scrollingElement || document.documentElement;
  const small = [], seen = new Set();
  for (const el of document.querySelectorAll(%r)) {
    const r = el.getBoundingClientRect();
    if (!r.width || !r.height) continue;
    const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.display === 'none' || cs.pointerEvents === 'none') continue;
    if (el.tagName === 'A' && cs.display === 'inline') continue;
    if (parseFloat(cs.opacity || '1') === 0 || (r.width >= minPx && r.height >= minPx)) continue;
    const label = (el.getAttribute('aria-label') || el.textContent || el.id || '').trim().replace(/\\s+/g, ' ').slice(0, 40);
    const key = `${el.tagName.toLowerCase()}|${label}|${Math.round(r.width)}x${Math.round(r.height)}`;
    if (!seen.has(key)) {
      seen.add(key);
      small.push({tag: el.tagName.toLowerCase(), label, w: Math.round(r.width * 10) / 10, h: Math.round(r.height * 10) / 10});
    }
  }
  const SVGNS = 'http://www.w3.org/2000/svg';
  let smallest = Infinity, smallestWhere = '';
  for (const el of document.querySelectorAll('body *')) {
    if (!Array.from(el.childNodes).some(n => n.nodeType === 3 && n.textContent.trim())) continue;
    const r = el.getBoundingClientRect();
    if (!r.width || !r.height) continue;
    const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.display === 'none') continue;
    const m = el.namespaceURI === SVGNS ? el.getScreenCTM() : null;
    const px = parseFloat(cs.fontSize) * (m ? Math.hypot(m.a, m.b) : 1);
    if (px < smallest) {
      smallest = px;
      const cls = el.getAttribute('class');
      smallestWhere = el.tagName.toLowerCase() + (cls ? '.' + cls.split(' ')[0] : '') +
        ' "' + el.textContent.trim().replace(/\\s+/g, ' ').slice(0, 24) + '"';
    }
  }
  return {
    scrollWidth: doc.scrollWidth, clientWidth: doc.clientWidth, innerWidth: window.innerWidth,
    smallTargets: small, smallestText: isFinite(smallest) ? Math.round(smallest * 100) / 100 : null,
    smallestWhere,
  };
}""" % (INTERACTIVE_SELECTOR,)


def check(path: Path, out_dir: Path, quiet: bool, engines: tuple[str, ...],
          text_floor: float = MIN_TEXT_PX, floor_above: int = 0,
          *, no_screenshots: bool = False) -> int:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("ERROR: playwright is not installed, so nothing was measured.\n"
              "       install: uv sync --extra verify && uv run playwright install chromium")
        return 2

    if not no_screenshots:
        out_dir.mkdir(parents=True, exist_ok=True)
    url = path.resolve().as_uri()
    findings: list[str] = []
    with sync_playwright() as p:
        for engine in engines:
            if len(engines) > 1 and not quiet:
                print(f"  · {engine}")
            browser = getattr(p, engine).launch()
            try:
                for name, w, h, touch in VIEWPORTS:
                    page = browser.new_page(
                        viewport={"width": w, "height": h}, has_touch=touch,
                        **({"is_mobile": touch} if engine != "firefox" else {}))
                    errors: list[str] = []
                    page.on("pageerror", lambda e: errors.append(str(e)))
                    page.goto(url)
                    page.wait_for_timeout(120)
                    m = page.evaluate(MEASURE_JS, MIN_TOUCH_PX)
                    if not no_screenshots:
                        tag = "" if engine == "chromium" else f".{engine}"
                        page.screenshot(path=str(out_dir / f"{path.stem}{tag}.{name}.png"), full_page=False)

                    line = f"  {name:<17} {w}x{h}"
                    where = f"{name} ({w}x{h})" + (f" [{engine}]" if len(engines) > 1 else "")
                    overflow = m["scrollWidth"] - (m["clientWidth"] or w)
                    if w >= floor_above and m["smallestText"] is not None and m["smallestText"] < text_floor - 0.05:
                        findings.append(f"{where}: text renders at {m['smallestText']:.3f} px in {m['smallestWhere']} — floor is {text_floor:g} px")
                        line += f"  ✗ {m['smallestText']:g} px text"
                    if overflow > OVERFLOW_SLACK_PX:
                        findings.append(f"{where}: content is {overflow}px wider than the viewport")
                        line += f"  ✗ overflows by {overflow}px"
                    elif touch and m["smallTargets"]:
                        shown = ", ".join(f"<{t['tag']}>{(' ' + t['label']) if t['label'] else ''} {t['w']}x{t['h']}"
                                          for t in m["smallTargets"][:4])
                        findings.append(f"{where}: {len(m['smallTargets'])} interactive element(s) below {MIN_TOUCH_PX}x{MIN_TOUCH_PX}px — {shown}")
                        line += f"  ✗ {len(m['smallTargets'])} target(s) < {MIN_TOUCH_PX}px"
                    else:
                        line += "  ✓"
                    if errors:
                        findings.append(f"{where}: JavaScript error — {errors[0]}")
                        line += "  ✗ JS error"
                    if not quiet:
                        print(line)
                    page.close()
            finally:
                browser.close()

    print()
    if findings:
        print(f"✗ FAIL — {len(findings)} finding(s) across {len(VIEWPORTS)} viewports ({', '.join(engines)}):")
        for f in findings:
            print(f"    • {f}")
        return 1
    note = f"nothing under {text_floor:g} px" + (f" at {floor_above} px and wider" if floor_above else "")
    print(f"✓ PASS — {len(VIEWPORTS)} viewports checked in {', '.join(engines)}, no overflow, no undersized touch targets, {note}.")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("artefact", type=Path)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--no-screenshots", action="store_true",
                    help="skip PNG captures (for batch CI runs into a throwaway directory)")
    ap.add_argument("--text-floor", type=float, default=MIN_TEXT_PX, metavar="PX")
    ap.add_argument("--text-floor-above", type=int, default=0, metavar="PX")
    add_engines_arg(ap)
    args = ap.parse_args(argv)
    if not args.artefact.is_file():
        print(f"ERROR: no such file: {args.artefact}")
        return 2
    return check(args.artefact, args.out or args.artefact.parent / "viewport-shots",
                 args.quiet, args.engines, args.text_floor, args.text_floor_above,
                 no_screenshots=args.no_screenshots)


if __name__ == "__main__":
    sys.exit(main())
