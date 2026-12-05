#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""verify_nojs_fallback.py — prove the §3c no-JS fallback renders non-trivial content with JS off."""
from __future__ import annotations

import argparse, pathlib, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from verify_standalone_core import DEFAULT_ENGINES, add_engines_arg  # noqa: E402

MIN_VISIBLE_CHARS = 80


def check_nojs_fallback(html_path: pathlib.Path, shots_dir: pathlib.Path | None = None,
                        engines: tuple[str, ...] = DEFAULT_ENGINES) -> list[str]:
    from playwright.sync_api import sync_playwright
    failures: list[str] = []
    with sync_playwright() as pw:
        for engine in engines:
            browser = getattr(pw, engine).launch()
            ctx = browser.new_context(java_script_enabled=False, viewport={"width": 1200, "height": 800})
            page = ctx.new_page()
            page.goto(html_path.resolve().as_uri())
            page.wait_for_timeout(300)
            visible_chars = len(page.inner_text("body").strip())
            if shots_dir is not None:
                shots_dir.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(shots_dir / f"{html_path.stem}.{engine}.png"))
            if visible_chars < MIN_VISIBLE_CHARS:
                failures.append(f"{html_path.name} ({engine}): only {visible_chars} visible chars with JS "
                                f"disabled (need >= {MIN_VISIBLE_CHARS}) — a Quick Look viewer would see an effectively blank page")
            ctx.close(); browser.close()  # noqa: E702
    return failures


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+", metavar="FILE.html")
    add_engines_arg(ap)
    args = ap.parse_args(argv)
    all_failures: list[str] = []
    for arg in args.files:
        path = pathlib.Path(arg)
        if not path.exists():
            all_failures.append(f"{arg}: file does not exist"); continue  # noqa: E702
        if failures := check_nojs_fallback(path, engines=args.engines):
            all_failures.extend(failures)
        else:
            print(f"PASS  {path.name}  shows static content with JS disabled ({', '.join(args.engines)})")
    if all_failures:
        print("FAIL\n" + "\n".join(f"  \u2717 {f}" for f in all_failures))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
