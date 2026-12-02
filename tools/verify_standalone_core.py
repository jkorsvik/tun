#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Generic-layer standalone HTML checks (self-containment, size, placeholders, row 24/25/26, render)."""
from __future__ import annotations

import argparse, pathlib, re, sys
from html.parser import HTMLParser

SIZE_WARN_MB, SIZE_FAIL_MB = 20, 50
REMOTE_SUBRESOURCE = re.compile(r"""<(?:script|link|img|iframe|source)\b[^>]*?(?:src|href)\s*=\s*["'](https?://|//)""", re.I)
PLACEHOLDER = re.compile(r"\{\{[A-Z0-9_]+\}\}")
ENGINES, DEFAULT_ENGINES = ("chromium", "firefox", "webkit"), ("chromium",)
VISIBILITY_PROPS = re.compile(r"(?:^|;)\s*(display|visibility|opacity)\s*:", re.I)
HEADER_ISH = re.compile(r"(?:^|[^a-z])(?:top-?bar|header|masthead|app-?bar|nav-?bar)\b", re.I)
CUSTOM_PROP = re.compile(r"var\(\s*(--[A-Za-z0-9_-]+)")
TOP_PINNED = re.compile(r"(?:^|;)\s*top\s*:\s*0(?:[a-z%]*)?\s*(?:;|$)", re.I)
POSITIONED = re.compile(r"(?:^|;)\s*position\s*:\s*(fixed|sticky)\s*(?:;|$)", re.I)
COMPENSATION = re.compile(r"(?:^|;)\s*(padding-top|padding|margin-top|margin)\s*:\s*([^;]+)", re.I)


def engines_arg(value: str) -> tuple[str, ...]:
    if value == "all": return ENGINES
    names = tuple(dict.fromkeys(n.strip() for n in value.split(",") if n.strip()))
    if not names or any(n not in ENGINES for n in names):
        raise argparse.ArgumentTypeError(f"choose from {','.join(ENGINES)} or all, got {value!r}")
    return names


def add_engines_arg(ap: argparse.ArgumentParser, default: tuple[str, ...] = DEFAULT_ENGINES) -> None:
    ap.add_argument("--engines", type=engines_arg, default=default, metavar="LIST")


def shot_path(path: pathlib.Path, suffix: str, engine: str) -> pathlib.Path:
    return path.with_name((path.stem if engine == "chromium" else f"{path.stem}.{engine}") + suffix)


def label_failures(failures: list[str], mark: int, engine: str, engines: tuple[str, ...]) -> None:
    if len(engines) > 1: failures[mark:] = [f"{engine}: {f}" for f in failures[mark:]]


def check_self_contained(html: str) -> tuple[bool, str]:
    r = REMOTE_SUBRESOURCE.findall(html)
    return (False, f"{len(r)} remote subresource(s) — breaks the offline promise") if r else (True, "no external subresources")


def check_size(path: pathlib.Path) -> tuple[str, str, float]:
    mb = path.stat().st_size / 1_048_576
    if mb > SIZE_FAIL_MB: return "fail", f"{mb:.1f} MB exceeds the {SIZE_FAIL_MB} MB Tier 1 ceiling", mb
    if mb > SIZE_WARN_MB: return "warn", f"{mb:.1f} MB above the {SIZE_WARN_MB} MB comfort budget", mb
    return "ok", f"{mb:.2f} MB", mb


def check_no_leftover_placeholders(html: str) -> tuple[bool, str]:
    left = sorted(set(PLACEHOLDER.findall(html)))
    return (False, f"unsubstituted placeholders: {', '.join(left)}") if left else (True, "all substituted")


def check_provenance(html: str) -> tuple[bool, str]:
    return (True, "block intact") if ("PROVENANCE" in html and "Source data" in html and "Built" in html) else (False, "block missing or altered")


def check_no_stray_script_text(html: str) -> tuple[bool, str]:
    class _C(HTMLParser):
        def __init__(self) -> None: super().__init__(convert_charrefs=False); self.n = 0
        def handle_starttag(self, tag: str, attrs: list) -> None: self.n += tag.lower() == "script"
    c = _C(); c.feed(html)
    pos = [m.start() for m in re.finditer(r"<script", html, re.I)]
    if len(pos) > c.n:
        return False, f'found "<script" {len(pos)} time(s) but only {c.n} are real <script> elements (docs/01-tenant-constraints.md row 25)'
    return True, f'all {c.n} "<script" occurrence(s) are real elements'


def _css_rules(html: str) -> list[tuple[str, str, int]]:
    class _S(HTMLParser):
        def __init__(self) -> None: super().__init__(convert_charrefs=False); self._on = False; self.blocks: list[tuple[str, int]] = []
        def handle_starttag(self, tag: str, attrs: list) -> None:
            if tag.lower() == "style": self._on = True
        def handle_endtag(self, tag: str) -> None:
            if tag.lower() == "style": self._on = False
        def handle_data(self, data: str) -> None:
            if self._on: self.blocks.append((data, self.getpos()[0]))
    col = _S(); col.feed(html)
    rules: list[tuple[str, str, int]] = []
    for css, start in col.blocks:
        css = re.sub(r"/\*.*?\*/", lambda m: "\n" * m.group(0).count("\n"), css, flags=re.S)
        for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
            rules.append((" ".join(m.group(1).split()), m.group(2), start + css.count("\n", 0, m.start(1))))
    return rules


def check_no_target_driven_visibility(html: str) -> tuple[bool, str]:
    off = [(s, ln) for s, d, ln in _css_rules(html) if ":target" in s.lower() and VISIBILITY_PROPS.search(";" + d)]
    if off:
        return False, (
            f"{len(off)} rule(s) hide/show content via :target — {'; '.join(f'{s} (line {ln})' for s, ln in off[:3])}. "
            "See docs/01-tenant-constraints.md row 24; use <input type=radio> + :checked"
        )
    return True, "no :target controls visibility"


def check_no_scroll_persistent_positioning(html: str) -> tuple[bool, str]:
    rules = _css_rules(html)
    pinned = [(s, ln, {v for _, val in re.findall(r"(?:^|;)\s*(min-height|height)\s*:\s*([^;]+)", ";" + d, re.I)
                       for v in CUSTOM_PROP.findall(val)})
              for s, d, ln in rules if POSITIONED.search(";" + d) and TOP_PINNED.search(";" + d)]
    if not pinned: return True, "no top-pinned fixed/sticky element"
    pvars = {v for _, _, vs in pinned for v in vs}
    comps = [(s, ln) for s, d, ln in rules for _, val in COMPENSATION.findall(";" + d) if pvars & set(CUSTOM_PROP.findall(val))]
    named = [(s, ln) for s, ln, _ in pinned if HEADER_ISH.search(s)]
    reasons = []
    if comps:
        pin = next(f"{s} (line {l})" for s, l, v in pinned if v & pvars)
        reasons.append(f"{pin} top-pinned and {', '.join(f'{s} (line {l})' for s, l in comps[:2])} compensates")
    if named:
        reasons.append("header-named top-pinned: " + ", ".join(f"{s} (line {l})" for s, l in named[:2]))
    if reasons:
        return False, (
            "; ".join(reasons) + ". Docs/01-tenant-constraints.md row 26; use a 100vh flex shell"
        )
    return True, f"{len(pinned)} top-pinned rule(s), none header-like or compensated"


def _report(failures: list[str], warnings: list[str], shot=None) -> int:
    print("─" * 60)
    for w in warnings: print(f"  warn: {w}")
    if failures:
        print(f"\n✗ FAIL — {len(failures)} blocking issue(s) in the generic core.")
        for f in failures: print(f"    • {f}")
        return 1
    print("\n✓ PASS — generic core only.")
    if shot: print(f"  Review the screenshot: {shot}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("path"); add_engines_arg(ap)
    args = ap.parse_args(argv)
    path = pathlib.Path(args.path).resolve()
    if not path.exists(): print(f"✗ not found: {path}"); return 2
    html, failures, warnings = path.read_text("utf-8", errors="replace"), [], []
    print(f"verifying (generic core only) {path.name}\n" + "─" * 60)

    def gate(lbl: str, res: tuple[bool, str], warn_only: bool = False) -> None:
        ok, msg = res
        print(f"  {'✓' if ok else ('⚠' if warn_only else '✗')} {lbl:<18} {msg}")
        if not ok: (warnings if warn_only else failures).append(msg)

    gate("self-contained", check_self_contained(html))
    lvl, msg, _ = check_size(path)
    print(f"  {({'ok': '✓', 'warn': '⚠', 'fail': '✗'})[lvl]} {'size':<18} {msg}")
    if lvl != "ok": (failures if lvl == "fail" else warnings).append(msg)
    gate("placeholders", check_no_leftover_placeholders(html))
    gate("provenance", check_provenance(html), warn_only=True)
    gate("no-stray-script", check_no_stray_script_text(html))
    gate("no-target-nav", check_no_target_driven_visibility(html))
    gate("no-pinned-header", check_no_scroll_persistent_positioning(html))

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        failures.append("playwright not installed — browser checks could not run. Install: uv sync --extra verify && uv run playwright install chromium")
        print("  ✗ render             BLOCKED — playwright not installed, browser checks could not run")
        return _report(failures, warnings)

    with sync_playwright() as pw:
        for engine in args.engines:
            print(f"  · {engine}")
            mark, shot = len(failures), shot_path(path, ".verify-core.png", engine)
            browser = getattr(pw, engine).launch()
            page = browser.new_page(viewport={"width": 1200, "height": 900})
            errors: list[str] = []
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(path.as_uri()); page.wait_for_timeout(80)
            gate("console", (not errors, "clean" if not errors else f"{len(errors)} console error(s): {errors[0][:160]}"))
            page.screenshot(path=str(shot), full_page=True); print(f"  ✓ screenshot         {shot.name}")
            browser.close(); label_failures(failures, mark, engine, args.engines)
    return _report(failures, warnings, shot_path(path, ".verify-core.png", args.engines[0]))


if __name__ == "__main__":
    sys.exit(main())
