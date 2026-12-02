#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""verify_app_shell.py — prove the row-26 app shell behaves at runtime."""
from __future__ import annotations

import argparse
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from verify_standalone_core import add_engines_arg, label_failures, shot_path  # noqa: E402

PROBE_HEIGHTS = (900, 600, 400, 300, 240, 200)
MIN_SCROLL_ROOM = 60

FIND_SHELL = """() => {
  const cands = [...document.querySelectorAll('*')].filter(e => {
    const s = getComputedStyle(e);
    return (s.overflowY === 'auto' || s.overflowY === 'scroll') && e.scrollHeight > e.clientHeight + 4;
  });
  if (!cands.length) return null;
  cands.sort((a, b) => (b.scrollHeight - b.clientHeight) - (a.scrollHeight - a.clientHeight));
  const e = cands[0];
  return e.id ? '#' + e.id : (e.className ? '.' + String(e.className).split(/\\s+/)[0] : e.tagName.toLowerCase());
}"""

FIND_HEADER = """() => {
  for (const sel of ['#topbar', 'header', '[role=banner]', '.topbar', '#header']) {
    const e = document.querySelector(sel);
    if (e && e.getBoundingClientRect().height > 0) return sel;
  }
  return null;
}"""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("--header", default=None)
    ap.add_argument("--shell", default=None)
    ap.add_argument("--width", type=int, default=1200)
    add_engines_arg(ap)
    args = ap.parse_args(argv)
    path = pathlib.Path(args.path).resolve()
    if not path.exists():
        print(f"✗ not found: {path}")
        return 2
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("✗ playwright not installed — cannot verify the shell at runtime.")
        return 2

    failures: list[str] = []
    print(f"verifying app shell: {path.name}\n" + "─" * 62)
    with sync_playwright() as pw:
        for engine in args.engines:
            print(f"  · {engine}")
            mark, shot = len(failures), shot_path(path, ".shell-bottom.png", engine)
            browser = getattr(pw, engine).launch()
            page = browser.new_page(viewport={"width": args.width, "height": PROBE_HEIGHTS[0]})
            page.goto(path.as_uri())
            page.wait_for_timeout(150)

            header_sel = args.header or page.evaluate(FIND_HEADER)
            if not header_sel:
                print("  ✗ no header found — pass --header, or this artefact has no app shell")
                browser.close()
                return 1
            pos = page.eval_on_selector(header_sel, "e => getComputedStyle(e).position")
            if pos in ("fixed", "sticky"):
                failures.append(f"header computed position:{pos} — row 26 rejected both")
                print(f"  ✗ header position   {pos}")
            else:
                print(f"  ✓ header position   {pos}")

            shell_sel, room = args.shell, 0
            for h in PROBE_HEIGHTS:
                page.set_viewport_size({"width": args.width, "height": h})
                page.wait_for_timeout(80)
                sel = shell_sel or page.evaluate(FIND_SHELL)
                if sel:
                    geo = page.eval_on_selector(sel, "e => ({sh: e.scrollHeight, ch: e.clientHeight})")
                    if geo["sh"] - geo["ch"] >= MIN_SCROLL_ROOM:
                        shell_sel, room = sel, geo["sh"] - geo["ch"]
                        print(f"  ✓ scrolling shell   {sel} — {room}px at {args.width}x{h}")
                        break
            if room < MIN_SCROLL_ROOM:
                print(f"  ✗ VACUOUS           no viewport in {PROBE_HEIGHTS} overflows by {MIN_SCROLL_ROOM}px")
                browser.close()
                return 1

            if page.evaluate("() => {const e = document.scrollingElement; return e.scrollHeight > e.clientHeight + 4;}"):
                failures.append("the document scrolls — the shell must be the only scrolling area")
            before = page.eval_on_selector(header_sel, "e => e.getBoundingClientRect().bottom")
            page.eval_on_selector(shell_sel, "e => e.scrollTop = 1e7")
            page.wait_for_timeout(100)
            moved = page.eval_on_selector(shell_sel, "e => e.scrollTop")
            after = page.eval_on_selector(header_sel, "e => e.getBoundingClientRect().bottom")
            if moved < room - 2:
                failures.append(f"shell reached only {moved}px of {room}px")
            if abs(after - before) > 1:
                failures.append(f"header moved during scroll: bottom {before} -> {after}")

            probe = page.evaluate("""(sel) => {
              const bar = document.querySelector(sel), r = bar.getBoundingClientRect(), y = r.top + r.height / 2;
              const out = {intruders: [], chrome: []};
              for (const f of [0.1, 0.3, 0.5, 0.7, 0.9]) {
                const el = document.elementFromPoint(r.left + r.width * f, y);
                if (!el || el.closest(sel)) continue;
                const name = `${Math.round(f*100)}%: ${el.tagName.toLowerCase()}${el.id ? '#' + el.id : ''}`;
                (el.closest('input,label,button,[role=button],summary') ? out.chrome : out.intruders).push(name);
              }
              return out;
            }""", header_sel)
            if probe["intruders"]:
                failures.append(f"content painted over the header at {', '.join(probe['intruders'])}")
            page.screenshot(path=str(shot))
            print(f"  ✓ screenshot        {shot.name}")
            browser.close()
            label_failures(failures, mark, engine, args.engines)

    print("─" * 62)
    if failures:
        print(f"\n✗ FAIL — {len(failures)} problem(s) in the app shell:")
        for f in failures:
            print(f"    • {f}")
        return 1
    print("\n✓ PASS — the shell scrolls correctly and the header stays put.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
