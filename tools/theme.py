#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Brand theme pack engine: validate a JSON theme and inject offline-safe CSS overrides."""
from __future__ import annotations

import html as _html
import json
import pathlib
import re
from typing import Any

HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{3}([0-9a-fA-F]{3})?$")
COLOR_KEYS = ("accent", "accent_dark", "surface", "text")
STRING_KEYS = ("name", "footer_note", "logo_svg")

_SVG_START_RE = re.compile(r"^<svg(?:\s|>)", re.IGNORECASE)
_SVG_END_RE = re.compile(r"</svg>$", re.IGNORECASE)
_SVG_XMLNS_RE = re.compile(
    r"""\bxmlns(?::svg)?\s*=\s*(?:"http://www\.w3\.org/2000/svg"|'http://www\.w3\.org/2000/svg')""",
    re.IGNORECASE,
)
_SVG_FORBIDDEN: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("<script", re.compile(r"<\s*script\b", re.IGNORECASE)),
    ("event handler attribute", re.compile(r"\bon[a-zA-Z0-9_]+\s*=", re.IGNORECASE)),
    ("javascript: URI", re.compile(r"javascript\s*:", re.IGNORECASE)),
    ("<foreignObject", re.compile(r"<\s*foreignObject\b", re.IGNORECASE)),
    ("remote URL", re.compile(r"https?://", re.IGNORECASE)),
)

_HEAD_CLOSE_RE = re.compile(r"</head\s*>", re.IGNORECASE)
_FOOTER_CLOSE_RE = re.compile(r"</footer\s*>", re.IGNORECASE)


def _validate_color(key: str, value: Any) -> str:
    if not isinstance(value, str) or not HEX_COLOR_RE.match(value):
        raise ValueError(
            f"invalid color for {key!r}: {value!r} (expected #RGB or #RRGGBB hex)"
        )
    return value


def _validate_logo_svg(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("logo_svg must be a string")
    svg = value.strip()
    if not _SVG_START_RE.match(svg) or not _SVG_END_RE.search(svg):
        raise ValueError("logo_svg must start with <svg and end with </svg>")
    scrubbed = _SVG_XMLNS_RE.sub("", svg)
    for label, pattern in _SVG_FORBIDDEN:
        if pattern.search(scrubbed):
            raise ValueError(f"logo_svg contains forbidden content: {label}")
    return svg


def validate_theme(raw: Any) -> dict[str, str]:
    """Validate and normalize a theme dictionary. Raises ValueError on invalid input."""
    if not isinstance(raw, dict):
        raise ValueError("theme must be a JSON object")
    out: dict[str, str] = {}
    for key in COLOR_KEYS:
        if key in raw and raw[key] is not None:
            out[key] = _validate_color(key, raw[key])
    for key in ("name", "footer_note"):
        if key in raw and raw[key] is not None:
            val = raw[key]
            if not isinstance(val, str):
                raise ValueError(f"{key!r} must be a string")
            out[key] = val
    if "logo_svg" in raw and raw["logo_svg"] is not None:
        out["logo_svg"] = _validate_logo_svg(raw["logo_svg"])
    return out


def load_theme(path: str | pathlib.Path) -> dict[str, str]:
    """Load and strictly validate a JSON brand theme file."""
    theme_path = pathlib.Path(path)
    if not theme_path.is_file():
        raise ValueError(f"theme file not found: {theme_path}")
    try:
        data = json.loads(theme_path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"{theme_path.name}: invalid JSON theme ({exc})") from exc
    return validate_theme(data)


def _on_color(hex_color: str) -> str:
    s = hex_color.lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    rgb = [int(s[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
    lin = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in rgb]
    lum = 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]
    # WCAG contrast against white (#ffffff, L=1.0) vs dark ink (#10161a, L~0.008)
    c_white = 1.05 / (lum + 0.05)
    c_dark = (lum + 0.05) / 0.058
    return "#ffffff" if c_white >= c_dark else "#10161a"


def theme_css(theme: dict[str, Any]) -> str:
    """Emit an offline-safe <style data-tun-theme="...">:root{...}</style> override block."""
    clean = validate_theme(theme)
    decls: list[str] = []
    if "accent" in clean:
        c = clean["accent"]
        decls.extend([
            f"--accent:{c}",
            f"--primary:{c}",
            f"--brand:{c}",
            f"--on-brand:{_on_color(c)}",
            f"--palette-primary:{c}",
            f"--palette-accent:{c}",
        ])
    if "accent_dark" in clean:
        c = clean["accent_dark"]
        decls.extend([
            f"--accent-dark:{c}",
            f"--brand-dark:{c}",
            f"--palette-primary-dark:{c}",
        ])
    if "surface" in clean:
        c = clean["surface"]
        decls.extend([
            f"--bg:{c}",
            f"--surface:{c}",
            f"--palette-surface:{c}",
        ])
    if "text" in clean:
        c = clean["text"]
        decls.extend([
            f"--ink:{c}",
            f"--text:{c}",
            f"--palette-ink:{c}",
        ])
    if not decls:
        return ""
    name_attr = _html.escape(clean.get("name", "custom"), quote=True)
    body = ";".join(decls)
    return f'<style data-tun-theme="{name_attr}">:root{{{body}}}</style>'


def apply_theme_to_html(html: str, theme: dict[str, Any]) -> str:
    """Inject theme CSS before </head> and escaped footer_note before </footer> if present."""
    clean = validate_theme(theme)
    result = html
    css = theme_css(clean)
    if css:
        m = _HEAD_CLOSE_RE.search(result)
        if m:
            result = result[:m.start()] + css + "\n" + result[m.start():]
    footer_note = clean.get("footer_note")
    if footer_note:
        escaped = _html.escape(footer_note, quote=True)
        note_html = f'<p class="tun-theme-note">{escaped}</p>'
        m = _FOOTER_CLOSE_RE.search(result)
        if m:
            result = result[:m.start()] + note_html + result[m.start():]
    return result
