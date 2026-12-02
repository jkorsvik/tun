#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""check_token_contrast.py: measure every declared token pair against WCAG 2.2 AA."""
from __future__ import annotations

import argparse, pathlib, re, sys

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "tools"))
import tun_tokens as tok  # noqa: E402

TEXT, LARGE, NON_TEXT = 4.5, 3.0, 3.0
THEMES = ("light", "dark")

_BOTH_BASE = (
    ("text", "--ink on --bg", "--ink", "--bg", TEXT),
    ("text", "--ink on --panel", "--ink", "--panel", TEXT),
    ("text", "--muted on --bg", "--muted", "--bg", TEXT),
    ("text", "--muted on --panel", "--muted", "--panel", TEXT),
    ("text", "--brand as link on --bg", "--brand", "--bg", TEXT),
    ("text", "--on-brand on a --brand fill", "--on-brand", "--brand", TEXT),
    ("text", "--palette-on-dark on --brand-dark", "--palette-on-dark", "--brand-dark", TEXT),
    ("text", "--ink on --ok-bg", "--ink", "--ok-bg", TEXT),
    ("text", "--ink on --bad-bg", "--ink", "--bad-bg", TEXT),
    ("non-text", "--ok border on --ok-bg", "--ok", "--ok-bg", NON_TEXT),
    ("non-text", "--bad border on --bad-bg", "--bad", "--bad-bg", NON_TEXT),
    ("text", "--ok on --bg", "--ok", "--bg", TEXT),
    ("text", "--bad on --bg", "--bad", "--bg", TEXT),
    ("decorative", "--line on --bg", "--line", "--bg", NON_TEXT),
    ("non-text", "--series-2 on --bg", "--series-2", "--bg", NON_TEXT),
)
_DARK_ROLES = (
    ("dark", "non-text", "role c0 on --bg", "--palette-primary-on-dark", "--bg", NON_TEXT),
    ("dark", "non-text", "role c1 on --bg", "--palette-accent", "--bg", NON_TEXT),
    ("dark", "non-text", "role c2 on --bg", "--muted", "--bg", NON_TEXT),
    ("dark", "non-text", "role c3 on --bg", "--ok", "--bg", NON_TEXT),
    ("dark", "non-text", "role c4 on --bg", "--palette-on-dark", "--bg", NON_TEXT),
    ("dark", "non-text", "role c5 on --bg", "--palette-accent-light", "--bg", NON_TEXT),
)
_BOTH_EXTRA = (
    ("text", "--on-brand-soft on --brand-soft", "--on-brand-soft", "--brand-soft", TEXT),
    ("decorative", "--rule on --panel", "--rule", "--panel", NON_TEXT),
    ("text", "--bad-ink on --panel", "--bad-ink", "--panel", TEXT),
    ("text", "--bad-ink on --bad-soft", "--bad-ink", "--bad-soft", TEXT),
)
PAIRS = (
    *(("light", *p) for p in _BOTH_BASE),
    *(("dark", *p) for p in _BOTH_BASE),
    *_DARK_ROLES,
    *((th, *p) for p in _BOTH_EXTRA for th in THEMES),
    ("dark", "non-text", "--palette-accent-light on --panel", "--palette-accent-light", "--panel", NON_TEXT),
    *((th, "non-text", f"--cat-{i} on --panel", f"--cat-{i}", "--panel", NON_TEXT) for th in THEMES for i in range(1, 6)),
    *((th, "non-text", f"--select-chevron stroke on {bg}", "--select-chevron", bg, NON_TEXT) for th in THEMES for bg in ("--panel", "--bg")),
)

_COMMENT = re.compile(r"/\*.*?\*/", re.S)
_BLOCK = re.compile(r"([^{}]+)\{([^{}]*)\}", re.S)
_DECL = re.compile(r"(--[a-zA-Z0-9-]+)\s*:\s*([^;]+)")
_VAR = re.compile(r"var\(\s*(--[a-zA-Z0-9-]+)\s*(?:,\s*([^)]*))?\)")
_HEX = re.compile(r"^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
_SVG_STROKE = re.compile(r"stroke='%23([0-9a-fA-F]{3}|[0-9a-fA-F]{6})'")

strip_comments = lambda css: _COMMENT.sub("", css)  # noqa: E731
declarations = lambda css: {n: v.strip() for _, body in _BLOCK.findall(strip_comments(css)) for n, v in _DECL.findall(body)}  # noqa: E731
_linear = lambda c: (c / 255) / 12.92 if (x := c / 255) <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4  # noqa: E731
luminance = lambda rgb: 0.2126 * _linear(rgb[0]) + 0.7152 * _linear(rgb[1]) + 0.0722 * _linear(rgb[2])  # noqa: E731
contrast = lambda fg, bg: (max(a := luminance(fg), b := luminance(bg)) + 0.05) / (min(a, b) + 0.05)  # noqa: E731
verdict = lambda row: "UNMEASURABLE" if row["ratio"] is None else ("PASS" if row["passes"] else "FAIL")  # noqa: E731


def _selectors_for_theme(css: str, theme: str) -> dict[str, str]:
    wanted = {":root", f':root[data-theme="{theme}"]'}
    return {n: v.strip() for sel, body in _BLOCK.findall(strip_comments(css))
            if {p.strip() for p in sel.split(",")} & wanted for n, v in _DECL.findall(body)}


def resolve(vars_map: dict[str, str], name: str, depth: int = 0) -> str | None:
    if depth > 12 or (raw := vars_map.get(name)) is None:
        return None
    raw = raw.strip()
    while m := _VAR.fullmatch(raw):
        nxt = resolve(vars_map, m.group(1), depth + 1)
        if nxt is None:
            if m.group(2) is None: return None  # noqa: E701
            raw = m.group(2).strip(); continue  # noqa: E702
        raw = nxt; break  # noqa: E702
    if raw.startswith('url("data:image/svg+xml,') and (sm := _SVG_STROKE.search(raw)):
        return f"#{sm.group(1)}"
    return raw


def to_rgb(value: str) -> tuple[int, int, int] | None:
    if not (m := _HEX.match(value.strip())): return None  # noqa: E701
    h = "".join(c * 2 for c in m.group(1)) if len(m.group(1)) == 3 else m.group(1)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def theme_vars(palette_css: str, theme: str) -> dict[str, str]:
    merged = declarations(palette_css)
    for name in tok.CORE_TOKEN_ORDER:
        merged.update(_selectors_for_theme((tok.CORE_TOKENS / name).read_text(encoding="utf-8"), theme))
    return merged


def measure(palette_css: str, themes: tuple[str, ...] = THEMES) -> list[dict]:
    rows: list[dict] = []
    for theme in themes:
        vmap = theme_vars(palette_css, theme)
        for pth, kind, label, fg_n, bg_n, minimum in PAIRS:
            if pth != theme: continue  # noqa: E701
            row = {"theme": theme, "kind": kind, "label": label, "fg": fg_n, "bg": bg_n, "min": minimum,
                   "ratio": None, "fg_hex": None, "bg_hex": None, "reason": ""}
            fg_l, bg_l = resolve(vmap, fg_n), resolve(vmap, bg_n)
            if fg_l is None: row["reason"] = f"{fg_n} does not resolve to a literal colour"  # noqa: E701
            elif bg_l is None: row["reason"] = f"{bg_n} does not resolve to a literal colour"  # noqa: E701
            else:
                fg_rgb, bg_rgb = to_rgb(fg_l), to_rgb(bg_l)
                if fg_rgb is None: row["reason"] = f"{fg_n} = {fg_l!r} is not a hex colour"  # noqa: E701
                elif bg_rgb is None: row["reason"] = f"{bg_n} = {bg_l!r} is not a hex colour"  # noqa: E701
                else: row.update(fg_hex=fg_l.lower(), bg_hex=bg_l.lower(), ratio=contrast(fg_rgb, bg_rgb))  # noqa: E701
            row["passes"] = bool(kind == "decorative" or (row["ratio"] is not None and row["ratio"] >= minimum))
            rows.append(row)
    return rows


def report(rows: list[dict], theme: str) -> str:
    out = [f"theme: {theme}", "", f"  {'pair':<44} {'fg':<10} {'bg':<10} {'ratio':>6} {'min':>5}  verdict"]
    for r in rows:
        if r["theme"] != theme: continue  # noqa: E701
        ratio = f"{r['ratio']:.2f}" if r["ratio"] is not None else "-"
        out.append(f"  {r['label']:<44} {(r['fg_hex'] or '-'):<10} {(r['bg_hex'] or '-'):<10} {ratio:>6} {r['min']:>5.1f}  {verdict(r)}"
                   + (f"  ({r['reason']})" if r["reason"] else ""))
    return "\n".join((*out, ""))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--theme", choices=("light", "dark", "both"), default="both")
    ap.add_argument("--prefer-plugin", action="store_true"); ap.add_argument("--palette")  # noqa: E702
    args = ap.parse_args(argv)
    path, source = tok.palette_path(prefer_plugin=args.prefer_plugin, palette=args.palette)
    css = path.read_text(encoding="utf-8")
    if missing := tok.missing_slots(css):
        print(f"palette {tok.rel(path)} does not define: {', '.join(missing)}"); return 2  # noqa: E702
    themes = THEMES if args.theme == "both" else (args.theme,)
    rows = measure(css, themes)
    print(f"palette: {tok.rel(path)} ({source})\n")
    for theme in themes: print(report(rows, theme))  # noqa: E701
    fails = [r for r in rows if not r["passes"]]
    print(f"{len(rows) - len(fails)} of {len(rows)} pairs pass")
    if fails:
        print(f"{len(fails)} FAIL:" + "".join(f"\n  {r['theme']:<5} {r['label']}" for r in fails))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
