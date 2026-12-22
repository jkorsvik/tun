#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build a 1200x630 self-contained social / link preview card (.svg or .png) from a Tún HTML artefact.

Reads title, artefact shape, headline metric and provenance directly from any built Tún HTML
artefact and renders a crisp, zero-dependency 1200x630 Open Graph / link preview SVG (or a
pixel-exact 1200x630 PNG via Playwright Chromium when `--out` ends with `.png`).

  python3 tools/build_preview_card.py examples/01-hello-dashboard/salg-dashboard.html \\
    --out salg-preview.svg

  python3 tools/build_preview_card.py examples/01-hello-dashboard/salg-dashboard.html \\
    --theme light --accent "#2F5D9E" --out salg-preview.png

Stdlib only for SVG generation. Cross-platform (Linux, macOS, Windows). Python 3.9+.
"""
from __future__ import annotations

import argparse
from html.parser import HTMLParser
import json
import math
import os
import pathlib
import re
import sys
import tempfile
from typing import Any
from xml.sax.saxutils import escape as xml_escape

HERE = pathlib.Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import build_stamp  # noqa: E402
import tun_artefact  # noqa: E402
import tun_core  # noqa: E402
from tun_core import die  # noqa: E402

CARD_WIDTH = 1200
CARD_HEIGHT = 630
DEFAULT_ACCENT = "#2F5D9E"
FONT_STACK = (
    '"Eksempel AS", -apple-system, BlinkMacSystemFont, "Segoe UI", '
    "Roboto, Helvetica, Arial, sans-serif"
)

_HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
_XML_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff\ufffe\uffff]")
_HYPHEN_RUN_RE = re.compile(r"-{2,}")
_ISO_DATE_PREFIX_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\b")
_COMMA_THOUSANDS_RE = re.compile(r"[+-]?[1-9]\d{0,2}(?:,\d{3})+")
_LEADING_NUM_RE = re.compile(
    r"^([+-]?(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d{1,3}(?:[\s\u00a0]\d{3})+(?:[.,]\d+)?|\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:[.,]\d+)?))"
)
_SRC_ROWS_RE = re.compile(
    r"\b(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d{1,3}(?:[\s\u00a0]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?)\s+rows?\b",
    re.IGNORECASE,
)

STRINGS: dict[str, dict[str, str]] = {
    "nb": {
        "source_prefix": "Kilde",
        "built_label": "Bygget",
        "total_suffix": "totalt",
        "row_one": "rad",
        "row_many": "rader",
        "cat_one": "kategori",
        "cat_many": "kategorier",
        "col_one": "kolonne",
        "col_many": "kolonner",
        "input_one": "inndata",
        "input_many": "inndata",
        "output_one": "nøkkeltall",
        "output_many": "nøkkeltall",
        "ms_label": "Milepæler fullført",
        "risk_open_one": "åpen risiko",
        "risk_open_many": "åpne risikoer",
        "dec_one": "beslutning",
        "dec_many": "beslutninger",
        "kpi_one": "nøkkeltall",
        "kpi_many": "nøkkeltall",
        "artefact_one": "artefakt",
        "artefact_many": "artefakter",
        "step_one": "steg",
        "step_many": "steg",
        "lane_one": "rolle",
        "lane_many": "roller",
        "conn_one": "kobling",
        "conn_many": "koblinger",
        "page_a4_one": "A4-side",
        "page_a4_many": "A4-sider",
        "cover_label": "Forside",
        "sheet_one": "ark",
        "sheet_many": "ark",
        "generic_sub": "Selvstendig Tún-artefakt",
        "not_stated": "ikke oppgitt",
    },
    "en": {
        "source_prefix": "Source",
        "built_label": "Built",
        "total_prefix": "Total",
        "row_one": "row",
        "row_many": "rows",
        "cat_one": "category",
        "cat_many": "categories",
        "col_one": "column",
        "col_many": "columns",
        "input_one": "input",
        "input_many": "inputs",
        "output_one": "output",
        "output_many": "outputs",
        "ms_label": "Milestones completed",
        "risk_open_one": "open risk",
        "risk_open_many": "open risks",
        "dec_one": "decision",
        "dec_many": "decisions",
        "kpi_one": "KPI",
        "kpi_many": "KPIs",
        "artefact_one": "artefact",
        "artefact_many": "artefacts",
        "step_one": "step",
        "step_many": "steps",
        "lane_one": "lane",
        "lane_many": "lanes",
        "conn_one": "connection",
        "conn_many": "connections",
        "page_a4_one": "A4 page",
        "page_a4_many": "A4 pages",
        "cover_label": "Cover",
        "sheet_one": "sheet",
        "sheet_many": "sheets",
        "generic_sub": "Self-contained Tún artefact",
        "not_stated": "not stated",
    },
}

THEMES: dict[str, dict[str, str]] = {
    "dark": {
        "bg_top": "#0D1C2E",
        "bg_bottom": "#08121E",
        "surface": "#132338",
        "surface_border": "#263B56",
        "ink": "#F3F6FA",
        "muted": "#B4C6D8",
        "divider": "#243850",
        "mark_stroke": "#E6EEF7",
        "mark_ink": "#F3F6FA",
        "mark_check": "#52C77A",
    },
    "light": {
        "bg_top": "#FAFBFC",
        "bg_bottom": "#F1F4F8",
        "surface": "#FFFFFF",
        "surface_border": "#D8E0EB",
        "ink": "#111827",
        "muted": "#4B5563",
        "divider": "#D6DEE8",
        "mark_stroke": "#1B2A4A",
        "mark_ink": "#1B2A4A",
        "mark_check": "#2E7D32",
    },
}


# ---------------------------------------------------------------------------
# Sanitization, formatting, color contrast & deterministic text measurement
# ---------------------------------------------------------------------------


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    cleaned = _XML_CTRL_RE.sub("", str(value))
    return " ".join(cleaned.split())


def _esc_xml(value: str) -> str:
    return xml_escape(_XML_CTRL_RE.sub("", value), {'"': "&quot;", "'": "&apos;"})


def _esc_xml_comment(value: str) -> str:
    text = _esc_xml(_clean_text(value))
    text = _HYPHEN_RUN_RE.sub(lambda m: " ".join("-" * len(m.group(0))), text)
    if text.endswith("-"):
        text = text + " "
    return text


def validate_accent(raw: str) -> str:
    """Validate strict #RRGGBB accent hex color (refusing CSS/SVG injection)."""
    val = raw.strip()
    if not _HEX_COLOR_RE.fullmatch(val):
        die(f"--accent must be a 6-digit hex color like #2F5D9E, got {raw!r}")
    return val.upper()


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    return int(hex_color[1:3], 16), int(hex_color[3:5], 16), int(hex_color[5:7], 16)


def _mix_hex(a: str, b: str, t: float) -> str:
    t = max(0.0, min(1.0, t))
    ra, ga, ba = _hex_to_rgb(a)
    rb, gb, bb = _hex_to_rgb(b)
    r = round(ra * (1.0 - t) + rb * t)
    g = round(ga * (1.0 - t) + gb * t)
    bl = round(ba * (1.0 - t) + bb * t)
    return f"#{r:02X}{g:02X}{bl:02X}"


def _rel_luminance(hex_color: str) -> float:
    def _lin(ch: int) -> float:
        c = ch / 255.0
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = _hex_to_rgb(hex_color)
    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def _contrast_ratio(a: str, b: str) -> float:
    la, lb = _rel_luminance(a), _rel_luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def _badge_palette(theme: str, accent: str) -> tuple[str, str, str]:
    """Derive pill (background, border, ink) with guaranteed >= 7:1 WCAG AAA text contrast."""
    if theme == "dark":
        pill_bg = _mix_hex("#0B1726", accent, 0.22)
        pill_border = _mix_hex("#0B1726", accent, 0.56)
        pill_ink = "#F3F6FA"
        # If caller supplied a very luminous accent, darken pill_bg until >= 7:1 contrast holds.
        step = 0.20
        while _contrast_ratio(pill_bg, pill_ink) < 7.0 and step > 0.0:
            step = max(0.0, step - 0.04)
            pill_bg = _mix_hex("#0B1726", accent, step)
        return pill_bg, pill_border, pill_ink

    pill_bg = _mix_hex("#FFFFFF", accent, 0.11)
    pill_border = _mix_hex("#FFFFFF", accent, 0.34)
    pill_ink = _mix_hex("#111827", accent, 0.30)
    if _contrast_ratio(pill_bg, pill_ink) < 7.0:
        pill_ink = "#111827"
    if _contrast_ratio(pill_bg, pill_ink) < 7.0:
        pill_bg = "#FFFFFF"
    return pill_bg, pill_border, pill_ink


def _as_finite_float(num: Any) -> float | None:
    if isinstance(num, bool) or num is None:
        return None
    try:
        fv = float(num)
    except (OverflowError, ValueError, TypeError):
        return None
    return fv if math.isfinite(fv) else None


def _safe_finite_number(value: Any) -> float | int | None:
    """Parse any value via tun_core.to_number, returning None on overflow or non-finite values."""
    try:
        num = tun_core.to_number(value)
    except (OverflowError, ValueError):
        return None
    if num is None or _as_finite_float(num) is None:
        return None
    return num


def _parse_provenance_number(tok: str) -> float | int | None:
    """Parse a provenance/HTML numeric token, treating English comma-thousands as integers first."""
    s = tok.strip().rstrip(".,")
    if not s:
        return None
    if _COMMA_THOUSANDS_RE.fullmatch(s):
        try:
            num = int(s.replace(",", ""))
        except ValueError:
            return None
        return num if _as_finite_float(num) is not None else None
    return _safe_finite_number(s)


def _fmt_int(value: int, lang: str) -> str:
    neg = value < 0
    raw = f"{abs(value):,}"
    if lang == "nb":
        raw = raw.replace(",", " ")
    return ("\u2212" if neg else "") + raw


def _fmt_number(value: float | int, lang: str, decimals: int | None = None) -> str:
    fval = _as_finite_float(value)
    if fval is None:
        return ""
    if decimals is None:
        if abs(fval) >= 100.0 or abs(fval - round(fval)) < 1e-9:
            decimals = 0
        elif abs(fval) >= 1.0:
            decimals = 1
        else:
            decimals = 2
    decimals = max(0, min(6, int(decimals)))
    rounded = round(fval, decimals)
    if not math.isfinite(rounded):
        return ""
    if rounded == 0.0:
        rounded = 0.0
    neg = rounded < 0
    if decimals == 0:
        raw = f"{abs(int(round(rounded))):,}"
    else:
        raw = f"{abs(rounded):,.{decimals}f}"
    if lang == "nb":
        raw = raw.replace(",", " ").replace(".", ",")
    return ("\u2212" if neg else "") + raw


def _plural(count: int, one: str, many: str) -> str:
    return one if count == 1 else many


def _char_width_em(ch: str) -> float:
    if ch in " \t":
        return 0.29
    if ch in "ilIjft1|!.,;:'\"`·•":
        return 0.33
    if ch in "r()-/\\[]{}":
        return 0.40
    if ch in "mwMWÆæØø@#%&":
        return 0.88
    if ch in "—–":
        return 0.86
    if ch.isupper():
        return 0.70
    if ch.isdigit():
        return 0.60
    return 0.57


def _estimate_px(text: str, font_size: float, *, bold: bool = False, letter_spacing: float = 0.0) -> float:
    if not text:
        return 0.0
    weight = 1.06 if bold else 1.0
    em_sum = sum(_char_width_em(ch) for ch in text)
    return em_sum * font_size * weight + max(0, len(text) - 1) * letter_spacing


def _truncate_px(text: str, max_px: float, font_size: float, *, bold: bool = False, letter_spacing: float = 0.0) -> str:
    clean = _clean_text(text)
    if not clean or _estimate_px(clean, font_size, bold=bold, letter_spacing=letter_spacing) <= max_px:
        return clean
    ell = "\u2026"
    ell_w = _estimate_px(ell, font_size, bold=bold, letter_spacing=letter_spacing)
    budget = max(0.0, max_px - ell_w)
    out: list[str] = []
    acc = 0.0
    for ch in clean:
        cw = _estimate_px(ch, font_size, bold=bold, letter_spacing=letter_spacing) + (letter_spacing if out else 0.0)
        if acc + cw > budget:
            break
        out.append(ch)
        acc += cw
    raw_cut = "".join(out)
    # Prefer cutting at a word boundary when it keeps most of the line intact.
    if len(raw_cut) < len(clean) and not clean[len(raw_cut)].isspace():
        sp = raw_cut.rfind(" ")
        if sp >= int(len(raw_cut) * 0.6):
            raw_cut = raw_cut[:sp]
    trimmed = raw_cut.rstrip(" ,;:-—–·/")
    return (trimmed or clean[:1]) + ell


def _wrap_text(
    text: str,
    max_px: float,
    font_size: float,
    *,
    max_lines: int,
    bold: bool = False,
) -> tuple[list[str], bool]:
    """Deterministic greedy word-wrapper returning `(lines, truncated)`."""
    clean = _clean_text(text)
    if not clean or max_lines <= 0:
        return [], False
    words = clean.split(" ")
    lines: list[str] = []
    current = ""
    idx = 0
    truncated = False

    while idx < len(words):
        word = words[idx]
        candidate = word if not current else f"{current} {word}"
        if _estimate_px(candidate, font_size, bold=bold) <= max_px:
            current = candidate
            idx += 1
            continue

        if current:
            if len(lines) + 1 >= max_lines:
                remaining = " ".join([current, *words[idx:]])
                lines.append(_truncate_px(remaining, max_px, font_size, bold=bold))
                current = ""
                truncated = True
                break
            lines.append(current)
            current = ""
            continue

        # Single token wider than max_px on an empty line.
        if len(lines) + 1 >= max_lines:
            remaining = " ".join(words[idx:])
            lines.append(_truncate_px(remaining, max_px, font_size, bold=bold))
            truncated = True
            break

        # Break long unbroken token cleanly across lines.
        part: list[str] = []
        acc = 0.0
        for ch in word:
            cw = _estimate_px(ch, font_size, bold=bold)
            if part and acc + cw > max_px:
                break
            part.append(ch)
            acc += cw
        head = "".join(part) or word[:1]
        lines.append(head)
        tail = word[len(head):]
        if tail:
            words[idx] = tail
        else:
            idx += 1

    if current:
        lines.append(current)
    return lines[:max_lines], truncated


# ---------------------------------------------------------------------------
# Lightweight HTML parser for Project Room, Scorecard & generic KPI markup
# ---------------------------------------------------------------------------


class _ArtefactHTMLScanner(HTMLParser):
    """Tolerant stdlib HTMLParser extracting KPIs, project-room counts and scorecard cards."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._stack: list[tuple[str, dict[str, str]]] = []

        self.by_id: dict[str, str] = {}
        self._id_target: tuple[str, int] | None = None
        self._id_buf: list[str] = []

        # Generic KPIs: list of (label, value, sub, data_kpi)
        self.kpis: list[dict[str, str]] = []
        self._kpi_depth: int | None = None
        self._kpi_cur: dict[str, str] | None = None
        self._kpi_field: tuple[str, int] | None = None
        self._kpi_buf: list[str] = []

        # Scorecard <article class="card"> items
        self.scorecards: list[dict[str, str]] = []
        self._sc_depth: int | None = None
        self._sc_cur: dict[str, str] | None = None
        self._sc_field: tuple[str, int] | None = None
        self._sc_buf: list[str] = []
        self._sc_in_unit = False

        # Folder index <li class="card"> counts
        self.index_cards = 0
        self.index_bare = 0

        # Project room fallback item counts
        self.ms_total = 0
        self.ms_done = 0
        self.dec_total = 0
        self.risk_total = 0
        self.risk_open = 0

        # Print pack sheets, TOC items, and cover .period-badge
        self.pack_sheets = 0
        self.pack_cover = 0
        self.pack_briefs = 0
        self.pack_toc_items = 0
        self.pack_period = ""
        self._period_depth: int | None = None
        self._period_buf: list[str] = []

    @staticmethod
    def _classes(attrs: dict[str, str]) -> set[str]:
        return {c for c in attrs.get("class", "").split() if c}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): ("" if v is None else v) for k, v in attrs}
        self._stack.append((t, attr_map))
        depth = len(self._stack)

        if t in ("script", "style"):
            self._skip_depth += 1
            return
        if self._skip_depth > 0:
            return

        classes = self._classes(attr_map)
        elem_id = attr_map.get("id", "")

        # Capture known ID text (project room KPIs, etc.)
        if elem_id in ("kpi-milestones", "kpi-decisions", "kpi-risks", "kpi-artefacts", "kpi-files"):
            self._id_target = (elem_id, depth)
            self._id_buf = []

        # Print pack sheets, TOC items, and cover period badge
        if "sheet" in classes:
            self.pack_sheets += 1
            if "cover" in classes:
                self.pack_cover += 1
            if "brief" in classes:
                self.pack_briefs += 1
        if t == "a" and "toc-link" in classes:
            self.pack_toc_items += 1
        if "period-badge" in classes and not self.pack_period and self._period_depth is None:
            self._period_depth = depth
            self._period_buf = []

        # Project room fallback counts via data-room-item
        room_item = attr_map.get("data-room-item", "").lower()
        if room_item == "milestone":
            self.ms_total += 1
            status = attr_map.get("data-status", "").lower()
            groups = set(attr_map.get("data-filter-groups", "").lower().split())
            if status == "done" or "done" in groups:
                self.ms_done += 1
        elif room_item == "decision":
            self.dec_total += 1
        elif room_item == "risk":
            self.risk_total += 1
            status = attr_map.get("data-status", "").lower()
            groups = set(attr_map.get("data-filter-groups", "").lower().split())
            if status == "open" or "open" in groups:
                self.risk_open += 1

        # Folder index cards
        if t == "li" and "card" in classes:
            if "bare" in classes:
                self.index_bare += 1
            else:
                self.index_cards += 1

        # KPI container item: <li ...> inside .kpis, or <div class="kpi">
        in_kpis_parent = any("kpis" in self._classes(a) for _, a in self._stack[:-1])
        if self._kpi_depth is None and ((t == "li" and in_kpis_parent) or "kpi" in classes):
            self._kpi_depth = depth
            self._kpi_cur = {"label": "", "value": "", "sub": "", "data_kpi": attr_map.get("data-kpi", "")}
            self._kpi_field = None
            self._kpi_buf = []
        elif self._kpi_depth is not None and self._kpi_field is None:
            if classes & {"k-label", "label", "k"}:
                self._kpi_field = ("label", depth)
                self._kpi_buf = []
            elif classes & {"k-val", "value", "num", "v", "big"}:
                self._kpi_field = ("value", depth)
                self._kpi_buf = []
            elif classes & {"k-sub", "sub"}:
                self._kpi_field = ("sub", depth)
                self._kpi_buf = []

        # Scorecard <article class="card">
        if self._sc_depth is None and t == "article" and "card" in classes:
            self._sc_depth = depth
            self._sc_cur = {"name": "", "unit": "", "value": "", "when": ""}
            self._sc_field = None
            self._sc_buf = []
            self._sc_in_unit = False
        elif self._sc_depth is not None:
            if self._sc_field is None:
                if t == "h2":
                    self._sc_field = ("name", depth)
                    self._sc_buf = []
                    self._sc_in_unit = False
                elif "big" in classes:
                    self._sc_field = ("value", depth)
                    self._sc_buf = []
                elif "when" in classes:
                    self._sc_field = ("when", depth)
                    self._sc_buf = []
            elif self._sc_field[0] == "name" and "unit" in classes:
                self._sc_in_unit = True

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        # Pop matching tag tolerantly (handles unclosed/void tags gracefully).
        pop_idx = -1
        for i in range(len(self._stack) - 1, -1, -1):
            if self._stack[i][0] == t:
                pop_idx = i
                break
        if pop_idx == -1:
            return

        while len(self._stack) > pop_idx:
            depth = len(self._stack)
            closed_tag, _ = self._stack.pop()

            if closed_tag in ("script", "style") and self._skip_depth > 0:
                self._skip_depth -= 1

            if self._id_target is not None and depth == self._id_target[1]:
                val = _clean_text("".join(self._id_buf))
                if val:
                    self.by_id[self._id_target[0]] = val
                self._id_target = None
                self._id_buf = []

            if self._period_depth is not None and depth == self._period_depth:
                val = _clean_text("".join(self._period_buf))
                if val and not self.pack_period:
                    self.pack_period = val
                self._period_depth = None
                self._period_buf = []

            if self._kpi_field is not None and depth == self._kpi_field[1]:
                if self._kpi_cur is not None:
                    val = _clean_text("".join(self._kpi_buf))
                    if val and not self._kpi_cur[self._kpi_field[0]]:
                        self._kpi_cur[self._kpi_field[0]] = val
                self._kpi_field = None
                self._kpi_buf = []

            if self._kpi_depth is not None and depth == self._kpi_depth:
                if self._kpi_cur is not None and (self._kpi_cur["value"] or self._kpi_cur["label"]):
                    self.kpis.append(self._kpi_cur)
                self._kpi_depth = None
                self._kpi_cur = None

            if self._sc_in_unit and closed_tag == "span":
                self._sc_in_unit = False

            if self._sc_field is not None and depth == self._sc_field[1]:
                if self._sc_cur is not None:
                    val = _clean_text("".join(self._sc_buf))
                    if val and not self._sc_cur[self._sc_field[0]]:
                        self._sc_cur[self._sc_field[0]] = val
                self._sc_field = None
                self._sc_buf = []
                self._sc_in_unit = False

            if self._sc_depth is not None and depth == self._sc_depth:
                if self._sc_cur is not None and self._sc_cur["value"]:
                    self.scorecards.append(self._sc_cur)
                self._sc_depth = None
                self._sc_cur = None

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        if self._id_target is not None:
            self._id_buf.append(data)
        if self._period_depth is not None:
            self._period_buf.append(data)
        if self._kpi_field is not None:
            self._kpi_buf.append(data)
        if self._sc_field is not None:
            if self._sc_field[0] == "name" and self._sc_in_unit:
                if self._sc_cur is not None:
                    self._sc_cur["unit"] += data
            else:
                self._sc_buf.append(data)


def _scan_html_structure(html_text: str) -> _ArtefactHTMLScanner:
    scanner = _ArtefactHTMLScanner()
    try:
        scanner.feed(html_text)
        scanner.close()
    except Exception:
        pass
    return scanner


# ---------------------------------------------------------------------------
# Smart per-shape metric extraction
# ---------------------------------------------------------------------------


def _extract_dashboard_metrics(
    path: pathlib.Path,
    html_text: str,
    lang: str,
    s: dict[str, str],
) -> tuple[str, str, str] | None:
    meta = tun_artefact.extract_dashboard_meta(html_text)
    if not meta:
        return None
    try:
        rows, _mode = tun_artefact.load_dashboard_rows(path, html_text)
    except ValueError:
        return None
    if not rows:
        return None

    measure = meta.get("measure", "").strip()
    dimension = meta.get("dimension", "").strip()
    total = 0.0
    numeric_count = 0
    for row in rows:
        num = _safe_finite_number(row.get(measure))
        if num is not None:
            total += float(num)
            numeric_count += 1
    if numeric_count == 0 or not math.isfinite(total):
        return None

    headline = _fmt_number(total, lang)
    if lang == "nb":
        metric_label = f"{measure} {s['total_suffix']}" if measure else s["total_suffix"].capitalize()
    else:
        metric_label = f"{s['total_prefix']} {measure}" if measure else s["total_prefix"]

    n_rows = len(rows)
    row_part = f"{_fmt_int(n_rows, lang)} {_plural(n_rows, s['row_one'], s['row_many'])}"
    cats = {
        _clean_text(row.get(dimension))
        for row in rows
        if dimension and _clean_text(row.get(dimension))
    }
    if cats:
        n_cats = len(cats)
        cat_part = f"{_fmt_int(n_cats, lang)} {_plural(n_cats, s['cat_one'], s['cat_many'])}"
        subtitle = f"{row_part} \u00b7 {cat_part}"
    else:
        subtitle = row_part
    return headline, metric_label, subtitle


def _extract_register_metrics(html_text: str, lang: str, s: dict[str, str]) -> tuple[str, str, str] | None:
    meta: Any = None
    rows: Any = None
    try:
        meta = tun_artefact.extract_from_html_scripts(html_text, r"^\s*const\s+META\s*=")
    except (ValueError, json.JSONDecodeError):
        pass
    try:
        rows = tun_artefact.extract_from_html_scripts(html_text, r"^\s*const\s+ROWS\s*=")
    except (ValueError, json.JSONDecodeError):
        pass

    n_rows: int | None = None
    if isinstance(rows, list):
        n_rows = len(rows)
    elif isinstance(meta, dict):
        raw_r = _safe_finite_number(meta.get("rows"))
        if raw_r is not None and int(raw_r) >= 0:
            n_rows = int(raw_r)

    if n_rows is None:
        return None

    n_cols = len(meta.get("columns", [])) if isinstance(meta, dict) and isinstance(meta.get("columns"), list) else 0
    headline = f"{_fmt_int(n_rows, lang)} {_plural(n_rows, s['row_one'], s['row_many'])}"
    metric_label = tun_artefact.kind_label("register", lang)
    subtitle = (
        f"{_fmt_int(n_cols, lang)} {_plural(n_cols, s['col_one'], s['col_many'])}"
        if n_cols > 0
        else ""
    )
    return headline, metric_label, subtitle


def _extract_calculator_metrics(html_text: str, lang: str, s: dict[str, str]) -> tuple[str, str, str] | None:
    try:
        cfg = tun_artefact.extract_from_html_scripts(html_text, r"^\s*const\s+CFG\s*=")
    except (ValueError, json.JSONDecodeError):
        return None
    if not isinstance(cfg, dict):
        return None

    outputs = cfg.get("outputs")
    if not isinstance(outputs, list) or not outputs:
        return None
    dict_outputs = [o for o in outputs if isinstance(o, dict)]
    if not dict_outputs:
        return None

    primary = next((o for o in dict_outputs if o.get("highlight") is True), dict_outputs[0])
    num_val = _safe_finite_number(primary.get("baseline"))
    if num_val is None:
        return None

    raw_dec = primary.get("decimals", 0)
    dec = raw_dec if isinstance(raw_dec, int) and not isinstance(raw_dec, bool) else 0
    dec = max(0, min(6, dec))
    unit = _clean_text(primary.get("unit", ""))

    formatted = _fmt_number(num_val, lang, decimals=dec)
    headline = f"{formatted} {unit}" if unit else formatted
    metric_label = _clean_text(primary.get("label") or primary.get("id") or tun_artefact.kind_label("calculator", lang))

    inputs = cfg.get("inputs")
    n_in = len(inputs) if isinstance(inputs, list) else 0
    n_out = len(dict_outputs)
    parts: list[str] = []
    if n_in > 0:
        parts.append(f"{_fmt_int(n_in, lang)} {_plural(n_in, s['input_one'], s['input_many'])}")
    parts.append(f"{_fmt_int(n_out, lang)} {_plural(n_out, s['output_one'], s['output_many'])}")
    subtitle = " \u00b7 ".join(parts)
    return headline, metric_label, subtitle


def _extract_project_room_metrics(
    scanner: _ArtefactHTMLScanner,
    lang: str,
    s: dict[str, str],
) -> tuple[str, str, str] | None:
    ms_val = scanner.by_id.get("kpi-milestones", "")
    dec_val = scanner.by_id.get("kpi-decisions", "")
    risk_val = scanner.by_id.get("kpi-risks", "")

    ms_label = ""
    for item in scanner.kpis:
        if item.get("data_kpi") == "milestones":
            if not ms_val:
                ms_val = item.get("value", "")
            ms_label = item.get("label", "")
        elif item.get("data_kpi") == "decisions" and not dec_val:
            dec_val = item.get("value", "")
        elif item.get("data_kpi") == "risks" and not risk_val:
            risk_val = item.get("value", "")

    if not ms_val and scanner.ms_total > 0:
        ms_val = f"{scanner.ms_done} / {scanner.ms_total}"
    if not dec_val and scanner.dec_total > 0:
        dec_val = str(scanner.dec_total)
    if not risk_val and (scanner.risk_total > 0 or scanner.risk_open > 0):
        risk_val = str(scanner.risk_open)

    if not ms_val:
        return None

    metric_label = ms_label or s["ms_label"]
    sub_parts: list[str] = []
    for raw_val, one_key, many_key in (
        (risk_val, "risk_open_one", "risk_open_many"),
        (dec_val, "dec_one", "dec_many"),
    ):
        if raw_val:
            parsed = _parse_provenance_number(raw_val)
            count = int(parsed) if parsed is not None else 2
            sub_parts.append(f"{raw_val} {_plural(count, s[one_key], s[many_key])}")
    return ms_val, metric_label, " \u00b7 ".join(sub_parts)


def _extract_scorecard_metrics(
    scanner: _ArtefactHTMLScanner,
    lang: str,
    s: dict[str, str],
) -> tuple[str, str, str] | None:
    if not scanner.scorecards:
        return None
    first = scanner.scorecards[0]
    val = _clean_text(first.get("value", ""))
    if not val:
        return None
    unit = _clean_text(first.get("unit", "")).lstrip(",;: ").strip()
    headline = f"{val} {unit}" if (unit and unit.lower() not in val.lower()) else val
    metric_label = _clean_text(first.get("name", "")) or tun_artefact.kind_label("scorecard", lang)

    n_cards = len(scanner.scorecards)
    sub_parts = [f"{_fmt_int(n_cards, lang)} {_plural(n_cards, s['kpi_one'], s['kpi_many'])}"]
    when = _clean_text(first.get("when", ""))
    if when:
        sub_parts.append(when)
    return headline, metric_label, " \u00b7 ".join(sub_parts)


def _extract_comparison_metrics(
    scanner: _ArtefactHTMLScanner,
    lang: str,
    s: dict[str, str],
) -> tuple[str, str, str] | None:
    valid = [k for k in scanner.kpis if k.get("value")]
    if not valid:
        return None
    # Prefer delta/change KPI if present, else first KPI.
    chosen = next(
        (k for k in valid if any(w in k.get("label", "").lower() for w in ("endring", "change", "delta", "diff"))),
        valid[0],
    )
    headline = chosen["value"]
    metric_label = chosen.get("label") or tun_artefact.kind_label("comparison", lang)
    others = [f"{k['label']} {k['value']}" for k in valid if k is not chosen and k.get("label")][:2]
    subtitle = " \u00b7 ".join(others)
    return headline, metric_label, subtitle


def _extract_index_metrics(
    scanner: _ArtefactHTMLScanner,
    prov: dict[str, str],
    lang: str,
    s: dict[str, str],
) -> tuple[str, str, str] | None:
    total = scanner.index_cards + scanner.index_bare
    if total == 0:
        lists_line = prov.get("lists", "")
        m = _LEADING_NUM_RE.match(lists_line.strip())
        if m:
            n = _parse_provenance_number(m.group(1))
            if n is not None:
                total = int(n)
    if total <= 0:
        return None
    headline = f"{_fmt_int(total, lang)} {_plural(total, s['artefact_one'], s['artefact_many'])}"
    metric_label = tun_artefact.kind_label("index", lang)
    folder = _clean_text(prov.get("folder", ""))
    return headline, metric_label, folder


def _extract_process_metrics(prov: dict[str, str], lang: str, s: dict[str, str]) -> tuple[str, str, str] | None:
    art = prov.get("artefact", "")
    m_steps = re.search(r"\b(\d[\d,]*)\s+steps?\b", art, re.IGNORECASE)
    if not m_steps:
        return None
    steps_num = _parse_provenance_number(m_steps.group(1))
    if steps_num is None:
        return None
    n_steps = int(steps_num)
    headline = f"{_fmt_int(n_steps, lang)} {_plural(n_steps, s['step_one'], s['step_many'])}"
    metric_label = tun_artefact.kind_label("process_diagram", lang)
    parts: list[str] = []
    for pattern, one_key, many_key in (
        (r"\b(\d[\d,]*)\s+lanes?\b", "lane_one", "lane_many"),
        (r"\b(\d[\d,]*)\s+connections?\b", "conn_one", "conn_many"),
    ):
        m_part = re.search(pattern, art, re.IGNORECASE)
        if m_part:
            p_num = _parse_provenance_number(m_part.group(1))
            if p_num is not None:
                n_part = int(p_num)
                parts.append(f"{_fmt_int(n_part, lang)} {_plural(n_part, s[one_key], s[many_key])}")
    return headline, metric_label, " \u00b7 ".join(parts)


def _extract_pack_metrics(
    scanner: _ArtefactHTMLScanner,
    prov: dict[str, str],
    lang: str,
    s: dict[str, str],
) -> tuple[str, str, str] | None:
    has_cover = scanner.pack_cover > 0
    brief_count = (
        scanner.pack_briefs
        or scanner.pack_toc_items
        or (max(0, scanner.pack_sheets - 1) if has_cover else scanner.pack_sheets)
    )
    total_pages = max(scanner.pack_sheets, brief_count + (1 if has_cover else 0))
    if total_pages <= 0:
        return None

    headline = f"{_fmt_int(total_pages, lang)} {_plural(total_pages, s['page_a4_one'], s['page_a4_many'])}"
    metric_label = tun_artefact.kind_label("pack", lang)

    sub_parts: list[str] = []
    if has_cover and brief_count > 0:
        sub_parts.append(
            f"{s['cover_label']} + {_fmt_int(brief_count, lang)} {_plural(brief_count, s['sheet_one'], s['sheet_many'])}"
        )
    elif brief_count > 0:
        sub_parts.append(f"{_fmt_int(brief_count, lang)} {_plural(brief_count, s['sheet_one'], s['sheet_many'])}")

    period = _clean_text(scanner.pack_period)
    if period and period.lower() != tun_core.NOT_STATED:
        sub_parts.append(period)
    return headline, metric_label, " \u00b7 ".join(sub_parts)


def _extract_generic_metrics(
    kind: str,
    scanner: _ArtefactHTMLScanner,
    prov: dict[str, str],
    lang: str,
    s: dict[str, str],
) -> tuple[str, str, str]:
    kind_label = tun_artefact.kind_label(kind, lang)

    # 1. First visible pre-rendered KPI from HTML structure
    valid_kpis = [k for k in scanner.kpis if k.get("value")]
    if valid_kpis:
        first = valid_kpis[0]
        headline = first["value"]
        metric_label = first.get("label") or kind_label
        sub_parts: list[str] = []
        if first.get("sub"):
            sub_parts.append(first["sub"])
        else:
            for extra in valid_kpis[1:3]:
                if extra.get("label"):
                    sub_parts.append(f"{extra['value']} {extra['label'].lower()}")
                else:
                    sub_parts.append(extra["value"])
        return headline, metric_label, " \u00b7 ".join(sub_parts)

    # 2. Numeric figure from provenance records / rows_inlined / rows / answers / lists / model
    for key in ("records", "rows_inlined", "rows", "answers", "lists", "model"):
        raw = _clean_text(prov.get(key, ""))
        if not raw:
            continue
        m = _LEADING_NUM_RE.match(raw)
        if m:
            num = _parse_provenance_number(m.group(1))
            if num is not None:
                n_int = int(round(float(num)))
                tail_low = raw[m.end():].strip().lower()
                is_row_count = (
                    key == "rows_inlined"
                    or (key == "rows" and (not tail_low or "row" in tail_low or "inlined" in tail_low or "rad" in tail_low))
                    or bool(re.match(r"^rows?\b", tail_low))
                )
                if is_row_count:
                    headline = f"{_fmt_int(n_int, lang)} {_plural(n_int, s['row_one'], s['row_many'])}"
                else:
                    headline = _fmt_number(num, lang)
                subtitle = raw if len(raw) > len(m.group(1)) + 3 else ""
                return headline, kind_label, subtitle

    # 3. Cube or provenance source row count (e.g. "4,000,000 rows aggregated...")
    src_line = _clean_text(prov.get("source", ""))
    m_src = _SRC_ROWS_RE.search(src_line)
    if m_src:
        num = _parse_provenance_number(m_src.group(1))
        if num is not None:
            n_int = int(round(float(num)))
            headline = f"{_fmt_int(n_int, lang)} {_plural(n_int, s['row_one'], s['row_many'])}"
            return headline, kind_label, ""

    # 4. Clean informative fallback: built date + artefact kind (never blank!)
    built_short = _short_date(prov.get("built", "")) or build_stamp.naive("%Y-%m-%d")
    return built_short, kind_label, s["generic_sub"]


def _short_date(stamp: str) -> str:
    clean = _clean_text(stamp)
    if not clean:
        return ""
    m = _ISO_DATE_PREFIX_RE.match(clean)
    return m.group(1) if m else clean


def extract_card_data(
    path: pathlib.Path | str,
    *,
    lang: str | None = None,
    headline: str | None = None,
    metric_label: str | None = None,
    subtitle: str | None = None,
) -> dict[str, Any]:
    """Validate a built Tún HTML artefact and extract structured preview card fields."""
    target = pathlib.Path(path)
    if not target.exists():
        die(f"{target}: file not found")
    if not target.is_file():
        die(f"{target}: expected an HTML file, not a directory")
    if target.suffix.lower() not in (".html", ".htm"):
        die(f"{target}: expected a .html Tún artefact, got {target.suffix or '(no extension)'!r}")

    try:
        raw = target.read_bytes()
    except OSError as exc:
        die(f"{target}: cannot read file: {exc}")
    if b"\x00" in raw:
        die(f"{target}: binary file (contains NUL bytes), expected a UTF-8 HTML Tún artefact")
    try:
        html_text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        die(f"{target}: file is not valid UTF-8 HTML: {exc}")

    kind = tun_artefact.detect_html_kind(html_text)
    if kind == "unknown":
        die(
            f"{target}: not a recognised Tún artefact "
            "(missing PROVENANCE block and known Tún artefact structure)"
        )

    if lang is not None:
        if lang not in ("nb", "en"):
            die(f"--lang must be 'nb' or 'en', got {lang!r}")
        eff_lang = lang
    else:
        raw_lang = tun_artefact.extract_html_lang(html_text, default="nb").lower()
        eff_lang = "en" if raw_lang.startswith("en") else "nb"

    s = STRINGS[eff_lang]
    prov = tun_artefact.extract_provenance(html_text)
    title = _clean_text(tun_artefact.extract_title(html_text, fallback=target.stem)) or target.stem
    scanner = _scan_html_structure(html_text)

    extracted_triplet: tuple[str, str, str] | None = None
    if kind == "dashboard":
        extracted_triplet = _extract_dashboard_metrics(target, html_text, eff_lang, s)
    elif kind == "register":
        extracted_triplet = _extract_register_metrics(html_text, eff_lang, s)
    elif kind == "calculator":
        extracted_triplet = _extract_calculator_metrics(html_text, eff_lang, s)
    elif kind == "project_room":
        extracted_triplet = _extract_project_room_metrics(scanner, eff_lang, s)
    elif kind == "scorecard":
        extracted_triplet = _extract_scorecard_metrics(scanner, eff_lang, s)
    elif kind == "comparison":
        extracted_triplet = _extract_comparison_metrics(scanner, eff_lang, s)
    elif kind == "index":
        extracted_triplet = _extract_index_metrics(scanner, prov, eff_lang, s)
    elif kind == "process_diagram":
        extracted_triplet = _extract_process_metrics(prov, eff_lang, s)
    elif kind == "pack":
        extracted_triplet = _extract_pack_metrics(scanner, prov, eff_lang, s)

    if extracted_triplet is None:
        extracted_triplet = _extract_generic_metrics(kind, scanner, prov, eff_lang, s)

    auto_headline, auto_label, auto_subtitle = extracted_triplet
    kind_label = tun_artefact.kind_label(kind, eff_lang)

    final_headline = _clean_text(headline) if headline is not None else _clean_text(auto_headline)
    if not final_headline:
        final_headline = _short_date(prov.get("built", "")) or kind_label
    final_label = _clean_text(metric_label) if metric_label is not None else _clean_text(auto_label)
    if not final_label:
        final_label = kind_label
    final_subtitle = _clean_text(subtitle) if subtitle is not None else _clean_text(auto_subtitle)

    records = _clean_text(
        prov.get("records")
        or prov.get("rows_inlined")
        or prov.get("rows")
        or prov.get("answers")
        or prov.get("lists")
        or prov.get("model")
        or ""
    )

    return {
        "artefact": target.name,
        "kind": kind,
        "kind_label": kind_label,
        "lang": eff_lang,
        "title": title,
        "headline": final_headline,
        "metric_label": final_label,
        "subtitle": final_subtitle,
        "source": _clean_text(prov.get("source", "")),
        "built": _clean_text(prov.get("built", "")),
        "extracted": _clean_text(prov.get("extracted", "")),
        "requested_by": _clean_text(prov.get("requested_by", "")),
        "records": records,
    }


# ---------------------------------------------------------------------------
# 1200x630 Self-Contained SVG Renderer
# ---------------------------------------------------------------------------


def _choose_title_layout(title: str, max_px: float) -> tuple[list[str], float, float]:
    """Choose crisp title font size (46 / 42 / 36 px) and wrapped lines (max 3 lines)."""
    for size, line_h, limit in ((46.0, 56.0, 1), (42.0, 52.0, 2), (36.0, 44.0, 3)):
        lines, trunc = _wrap_text(title, max_px, size, max_lines=limit, bold=True)
        if not trunc or limit == 3:
            return lines, size, line_h
    return [title], 36.0, 44.0


def _choose_headline_layout(headline: str) -> tuple[str, float, bool]:
    """Return `(display_text, font_size, show_decor_bars)` so headline never clips KPI box."""
    # Prefer large display type with subtle decorative bars on the right when space allows.
    for size in (60.0, 54.0):
        if _estimate_px(headline, size, bold=True) <= 760.0:
            return headline, size, True
    # Wide headline: drop decorative bars and use full 980px inner card width.
    for size in (52.0, 46.0, 40.0, 36.0):
        if _estimate_px(headline, size, bold=True) <= 980.0:
            return headline, size, False
    return _truncate_px(headline, 980.0, 36.0, bold=True), 36.0, False


def _render_tun_mark(x_right: float, y_center: float, pal: dict[str, str]) -> list[str]:
    """Render minimal offline Tún square mark + wordmark aligned to `x_right`."""
    word_size = 22.0
    mark_size = 30.0
    word_w = _estimate_px("Tún", word_size, bold=True)
    word_x = x_right - word_w
    mark_x = word_x - 12.0 - mark_size
    mark_y = y_center - mark_size / 2.0
    return [
        f'  <g aria-hidden="true">',
        f'    <g transform="translate({mark_x:.1f} {mark_y:.1f}) scale({mark_size / 160.0:.5f})">',
        f'      <rect x="8" y="8" width="144" height="144" rx="28" fill="none" stroke="{pal["mark_stroke"]}" stroke-width="10"/>',
        f'      <text x="80" y="114" text-anchor="middle" font-family=\'{FONT_STACK}\' font-size="84" font-weight="600" fill="{pal["mark_ink"]}">u</text>',
        f'      <path d="M68 48 l12 13 24 -27" fill="none" stroke="{pal["mark_check"]}" stroke-width="11" stroke-linecap="round" stroke-linejoin="round"/>',
        "    </g>",
        f'    <text x="{x_right:.1f}" y="{y_center + 7.5:.1f}" text-anchor="end" '
        f'font-family=\'{FONT_STACK}\' font-size="{word_size:.0f}" font-weight="700" '
        f'letter-spacing="-0.3" fill="{pal["mark_ink"]}">Tún</text>',
        "  </g>",
    ]


def render_preview_svg(
    card_data: dict[str, Any],
    *,
    theme: str = "dark",
    accent: str = DEFAULT_ACCENT,
    no_tun_hint: bool = False,
) -> str:
    """Render a self-contained, zero-script 1200x630 SVG preview card."""
    if theme not in THEMES:
        die(f"--theme must be 'dark' or 'light', got {theme!r}")
    accent_hex = validate_accent(accent)
    pal = THEMES[theme]
    pill_bg, pill_border, pill_ink = _badge_palette(theme, accent_hex)

    lang = card_data.get("lang", "nb")
    if lang not in STRINGS:
        lang = "nb"
    s = STRINGS[lang]

    title = _clean_text(card_data.get("title", "")) or "Tún"
    kind_label = _clean_text(card_data.get("kind_label", "")) or tun_artefact.kind_label("generic", lang)
    headline = _clean_text(card_data.get("headline", "")) or kind_label
    metric_label = _clean_text(card_data.get("metric_label", "")) or kind_label
    subtitle = _clean_text(card_data.get("subtitle", ""))
    source = _clean_text(card_data.get("source", ""))
    built_raw = _clean_text(card_data.get("built", ""))
    requested_by = _clean_text(card_data.get("requested_by", ""))
    artefact_name = _clean_text(card_data.get("artefact", "")) or "artefact.html"

    card_built_stamp = build_stamp.naive()
    footer_date = _short_date(built_raw) or build_stamp.naive("%Y-%m-%d")

    # Geometry constants
    rail_w = 14.0
    margin_l = 68.0
    margin_r = 1132.0
    content_w = margin_r - margin_l  # 1064 px

    # 1. Top bar: kind badge pill (left) + optional Tún mark (right)
    badge_text = kind_label.upper()
    badge_font = 13.0
    badge_track = 1.4
    badge_max_w = content_w - (130.0 if not no_tun_hint else 0.0)
    badge_text = _truncate_px(badge_text, badge_max_w - 36.0, badge_font, bold=True, letter_spacing=badge_track)
    badge_w = min(badge_max_w, max(108.0, _estimate_px(badge_text, badge_font, bold=True, letter_spacing=badge_track) + 38.0))
    badge_y = 48.0
    badge_h = 34.0

    # 2. Title & subtitle vertical centering in [104, 304] above KPI card (y=322)
    title_lines, title_size, title_lh = _choose_title_layout(title, content_w)
    sub_size = 21.0 if len(title_lines) <= 2 else 19.0
    sub_lh = 28.0 if len(title_lines) <= 2 else 25.0
    sub_max_lines = 2 if len(title_lines) <= 2 else 1
    sub_lines, _ = _wrap_text(subtitle, content_w, sub_size, max_lines=sub_max_lines, bold=False) if subtitle else ([], False)

    title_block_h = len(title_lines) * title_lh
    sub_gap = 14.0 if sub_lines else 0.0
    sub_block_h = len(sub_lines) * sub_lh
    total_head_h = title_block_h + sub_gap + sub_block_h
    head_zone_top = 104.0
    head_zone_bottom = 304.0
    head_start_y = head_zone_top + max(0.0, (head_zone_bottom - head_zone_top - total_head_h) * 0.42)

    # 3. KPI Spotlight Card [y=322 .. 490, height=168]
    card_x = margin_l
    card_y = 322.0
    card_w = content_w
    card_h = 168.0
    hl_text, hl_size, show_bars = _choose_headline_layout(headline)
    label_max_w = 760.0 if show_bars else 980.0
    ml_upper = _truncate_px(metric_label.upper(), label_max_w, 14.0, bold=True, letter_spacing=1.2)

    # 4. Bottom Provenance Footer Bar [divider y=530, text baseline y=572]
    footer_font = 16.0
    right_x = margin_r - 2.0
    right_parts = [p for p in (footer_date, requested_by) if p]
    right_raw = " \u00b7 ".join(right_parts)
    right_text = _truncate_px(right_raw, 418.0, footer_font, bold=False)
    right_w = _estimate_px(right_text, footer_font, bold=False)
    left_budget = max(240.0, content_w - right_w - (46.0 if right_text else 0.0))
    source_val = source or s["not_stated"]
    left_raw = f"{s['source_prefix']}: {source_val}"
    left_text = _truncate_px(left_raw, left_budget, footer_font, bold=False)

    # Accessible aria-label, <title>, and <desc>
    aria_label = f"{title} — {metric_label}: {headline}"
    desc_parts = [f"{kind_label}: {title}", f"{metric_label}: {headline}"]
    if subtitle:
        desc_parts.append(subtitle)
    if source:
        desc_parts.append(f"{s['source_prefix']}: {source}")
    if footer_date:
        desc_parts.append(f"{s['built_label']}: {footer_date}")
    desc_text = ". ".join(desc_parts)

    # Accent rail gradient (darker shade at bottom for subtle depth)
    rail_end = _mix_hex(accent_hex, "#0B1726" if theme == "dark" else "#1B2A4A", 0.30)
    kpi_bar_hex = (
        _mix_hex(accent_hex, "#FFFFFF", 0.24)
        if theme == "dark" and _contrast_ratio(accent_hex, pal["surface"]) < 3.5
        else accent_hex
    )
    bar_opacity = "0.24" if theme == "dark" else "0.14"
    bar_hi_opacity = "0.46" if theme == "dark" else "0.28"

    lines: list[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        "<!--",
        "  Copyright (C) 2026 The Tún authors (see AUTHORS.md)",
        "  This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3",
        "  or later (see LICENSE), with the Tún Artefact Exception v1.1 (see",
        "  COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed",
        "  under terms of your choice, provided the Origin Notice is preserved.",
        "  SPDX-License-Identifier: AGPL-3.0-or-later",
        "",
        "  PROVENANCE",
        f"    Source artefact: {_esc_xml_comment(artefact_name)}",
        f"    Source data    : {_esc_xml_comment(source or s['not_stated'])}",
        f"    Built          : {_esc_xml_comment(card_built_stamp)}",
        f"    Requested by   : {_esc_xml_comment(requested_by or tun_core.NOT_STATED)}",
        "    Generator      : tools/build_preview_card.py",
        "    Made with      : Tún — tun.community",
        "-->",
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {CARD_WIDTH} {CARD_HEIGHT}" '
        f'width="{CARD_WIDTH}" height="{CARD_HEIGHT}" role="img" aria-label="{_esc_xml(aria_label)}">',
        f"  <title>{_esc_xml(title)}</title>",
        f"  <desc>{_esc_xml(desc_text)}</desc>",
        "  <defs>",
        '    <linearGradient id="bg-grad" x1="0" y1="0" x2="0" y2="1">',
        f'      <stop offset="0%" stop-color="{pal["bg_top"]}"/>',
        f'      <stop offset="100%" stop-color="{pal["bg_bottom"]}"/>',
        "    </linearGradient>",
        '    <linearGradient id="rail-grad" x1="0" y1="0" x2="0" y2="1">',
        f'      <stop offset="0%" stop-color="{accent_hex}"/>',
        f'      <stop offset="100%" stop-color="{rail_end}"/>',
        "    </linearGradient>",
        "  </defs>",
        # Background canvas + left accent rail
        f'  <rect x="0" y="0" width="{CARD_WIDTH}" height="{CARD_HEIGHT}" fill="url(#bg-grad)"/>',
        f'  <rect x="0" y="0" width="{rail_w:.0f}" height="{CARD_HEIGHT}" fill="url(#rail-grad)"/>',
        # Top header: kind pill badge
        f'  <g>',
        f'    <rect x="{margin_l:.0f}" y="{badge_y:.0f}" width="{badge_w:.1f}" height="{badge_h:.0f}" '
        f'rx="{badge_h / 2.0:.0f}" fill="{pill_bg}" stroke="{pill_border}" stroke-width="1.2"/>',
        f'    <text x="{margin_l + badge_w / 2.0:.1f}" y="{badge_y + 21.5:.1f}" text-anchor="middle" '
        f'font-family=\'{FONT_STACK}\' font-size="{badge_font:.0f}" font-weight="700" '
        f'letter-spacing="{badge_track:.1f}" fill="{pill_ink}">{_esc_xml(badge_text)}</text>',
        "  </g>",
    ]

    if not no_tun_hint:
        lines.extend(_render_tun_mark(margin_r, badge_y + badge_h / 2.0, pal))

    # Title lines
    lines.append(
        f'  <text x="{margin_l:.0f}" y="{head_start_y + title_size * 0.85:.1f}" '
        f'font-family=\'{FONT_STACK}\' font-size="{title_size:.0f}" font-weight="700" '
        f'letter-spacing="-0.6" fill="{pal["ink"]}">'
    )
    for i, tline in enumerate(title_lines):
        dy = "0" if i == 0 else f"{title_lh:.1f}"
        lines.append(f'    <tspan x="{margin_l:.0f}" dy="{dy}">{_esc_xml(tline)}</tspan>')
    lines.append("  </text>")

    # Subtitle lines
    if sub_lines:
        sub_y = head_start_y + title_block_h + sub_gap + sub_size * 0.82
        lines.append(
            f'  <text x="{margin_l:.0f}" y="{sub_y:.1f}" '
            f'font-family=\'{FONT_STACK}\' font-size="{sub_size:.0f}" font-weight="400" '
            f'fill="{pal["muted"]}">'
        )
        for i, sline in enumerate(sub_lines):
            dy = "0" if i == 0 else f"{sub_lh:.1f}"
            lines.append(f'    <tspan x="{margin_l:.0f}" dy="{dy}">{_esc_xml(sline)}</tspan>')
        lines.append("  </text>")

    # Headline KPI Spotlight Card
    if theme == "light":
        # Subtle crisp grounding shadow layer (zero filter complexity, cross-renderer identical)
        lines.append(
            f'  <rect x="{card_x:.0f}" y="{card_y + 3:.0f}" width="{card_w:.0f}" height="{card_h:.0f}" '
            f'rx="16" fill="#1B2A4A" fill-opacity="0.05"/>'
        )
    lines.extend([
        f'  <rect x="{card_x:.0f}" y="{card_y:.0f}" width="{card_w:.0f}" height="{card_h:.0f}" '
        f'rx="16" fill="{pal["surface"]}" stroke="{pal["surface_border"]}" stroke-width="1.5"/>',
        f'  <rect x="{card_x + 22:.0f}" y="{card_y + 28:.0f}" width="6" height="{card_h - 56:.0f}" '
        f'rx="3" fill="{kpi_bar_hex}"/>',
        f'  <text x="{card_x + 48:.0f}" y="{card_y + 58:.0f}" font-family=\'{FONT_STACK}\' '
        f'font-size="14" font-weight="700" letter-spacing="1.2" fill="{pal["muted"]}">'
        f"{_esc_xml(ml_upper)}</text>",
        f'  <text x="{card_x + 48:.0f}" y="{card_y + 128:.0f}" font-family=\'{FONT_STACK}\' '
        f'font-size="{hl_size:.0f}" font-weight="700" letter-spacing="-1.0" fill="{pal["ink"]}">'
        f"{_esc_xml(hl_text)}</text>",
    ])

    if show_bars:
        # Quiet geometric report motif on right edge of KPI card
        bar_base_y = card_y + card_h - 32.0
        bar_specs = (
            (948, 38, bar_opacity),
            (978, 56, bar_opacity),
            (1008, 46, bar_opacity),
            (1038, 76, bar_opacity),
            (1068, 98, bar_hi_opacity),
        )
        lines.append('  <g aria-hidden="true">')
        for bx, bh, op in bar_specs:
            lines.append(
                f'    <rect x="{bx}" y="{bar_base_y - bh:.0f}" width="20" height="{bh}" '
                f'rx="5" fill="{kpi_bar_hex}" fill-opacity="{op}"/>'
            )
        lines.append("  </g>")

    # Provenance Footer Bar
    lines.extend([
        f'  <line x1="{margin_l:.0f}" y1="530" x2="{margin_r:.0f}" y2="530" '
        f'stroke="{pal["divider"]}" stroke-width="1"/>',
        f'  <text x="{margin_l:.0f}" y="572" font-family=\'{FONT_STACK}\' '
        f'font-size="{footer_font:.0f}" font-weight="400" fill="{pal["muted"]}">'
        f"{_esc_xml(left_text)}</text>",
    ])
    if right_text:
        lines.append(
            f'  <text x="{right_x:.0f}" y="572" text-anchor="end" font-family=\'{FONT_STACK}\' '
            f'font-size="{footer_font:.0f}" font-weight="500" fill="{pal["muted"]}">'
            f"{_esc_xml(right_text)}</text>"
        )

    lines.append("</svg>")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Atomic output writing & optional Playwright Chromium PNG rasterisation
# ---------------------------------------------------------------------------


def _atomic_write_bytes(path: pathlib.Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tun-preview-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
        if os.name == "posix":
            os.chmod(tmp_name, 0o644)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def render_svg_to_png_bytes(svg_text: str) -> bytes:
    """Render a 1200x630 SVG string to exact 1200x630 PNG bytes via headless Chromium."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        die(
            "PNG output requires Playwright with Chromium. Install with:\n"
            "  uv sync --extra verify && uv run playwright install chromium\n"
            "(or pass --out <file>.svg for zero-dependency SVG output)"
        )

    inline_svg = re.sub(r"^\s*<\?xml\b[^?]*\?>\s*", "", svg_text)
    wrapper = (
        "<!DOCTYPE html><html><head><meta charset='utf-8'><style>"
        "*{margin:0;padding:0;box-sizing:border-box}"
        f"html,body{{width:{CARD_WIDTH}px;height:{CARD_HEIGHT}px;overflow:hidden;background:transparent}}"
        f"svg{{display:block;width:{CARD_WIDTH}px;height:{CARD_HEIGHT}px}}"
        f"</style></head><body>{inline_svg}</body></html>"
    )
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                ctx = browser.new_context(
                    viewport={"width": CARD_WIDTH, "height": CARD_HEIGHT},
                    device_scale_factor=1,
                    java_script_enabled=False,
                )
                try:
                    page = ctx.new_page()
                    page.set_content(wrapper, wait_until="load")
                    return page.screenshot(
                        type="png",
                        clip={"x": 0, "y": 0, "width": CARD_WIDTH, "height": CARD_HEIGHT},
                    )
                finally:
                    ctx.close()
            finally:
                browser.close()
    except Exception as exc:
        die(
            f"failed to render PNG via Playwright Chromium: {exc}\n"
            "Ensure browsers are installed: uv sync --extra verify && uv run playwright install chromium"
        )


def build_card(
    artefact: pathlib.Path | str,
    out: pathlib.Path | str,
    *,
    headline: str | None = None,
    metric_label: str | None = None,
    subtitle: str | None = None,
    theme: str = "dark",
    accent: str = DEFAULT_ACCENT,
    lang: str | None = None,
    no_tun_hint: bool = False,
) -> dict[str, Any]:
    """Extract card data, render SVG (and PNG if requested), write atomically, return summary."""
    out_path = pathlib.Path(out)
    if out_path.exists() and out_path.is_dir():
        die(f"{out_path}: cannot write preview card: target is a directory")
    ext = out_path.suffix.lower()
    if ext not in (".svg", ".png"):
        die(f"{out_path}: unsupported output format {out_path.suffix or '(none)'!r}; use .svg or .png")

    accent_hex = validate_accent(accent)
    card_data = extract_card_data(
        artefact,
        lang=lang,
        headline=headline,
        metric_label=metric_label,
        subtitle=subtitle,
    )
    svg_text = render_preview_svg(
        card_data,
        theme=theme,
        accent=accent_hex,
        no_tun_hint=no_tun_hint,
    )

    if ext == ".png":
        payload = render_svg_to_png_bytes(svg_text)
        fmt = "png"
    else:
        payload = svg_text.encode("utf-8")
        fmt = "svg"

    try:
        _atomic_write_bytes(out_path, payload)
    except OSError as exc:
        die(f"{out_path}: cannot write preview card: {exc}")
    return {
        "out": str(out_path),
        "format": fmt,
        "bytes": len(payload),
        "width": CARD_WIDTH,
        "height": CARD_HEIGHT,
        "theme": theme,
        "accent": accent_hex,
        **card_data,
    }


def main(argv: list[str] | None = None, *, prog: str | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog=prog,
        description="Build a 1200x630 social / link preview card (.svg or .png) for a Tún HTML artefact."
    )
    ap.add_argument("artefact", type=pathlib.Path, help="path to a built Tún .html artefact")
    ap.add_argument("--out", required=True, type=pathlib.Path, help="output path ending with .svg or .png")
    ap.add_argument("--headline", default=None, help="override the headline figure displayed on the card")
    ap.add_argument("--metric-label", default=None, help="override the label above the headline figure")
    ap.add_argument("--subtitle", default=None, help="override the subtitle beneath the title")
    ap.add_argument("--theme", choices=("dark", "light"), default="dark", help="card colour theme (default: dark)")
    ap.add_argument("--accent", default=DEFAULT_ACCENT, help="6-digit hex accent colour (default: #2F5D9E)")
    ap.add_argument("--lang", choices=("nb", "en"), default=None, help="override detected language (nb or en)")
    ap.add_argument("--no-tun-hint", action="store_true", help="omit the visible Tún wordmark; keep XML Origin Notice")
    ap.add_argument("--json", action="store_true", help="print structured JSON summary to stdout")
    args = ap.parse_args(argv)

    summary = build_card(
        args.artefact,
        args.out,
        headline=args.headline,
        metric_label=args.metric_label,
        subtitle=args.subtitle,
        theme=args.theme,
        accent=args.accent,
        lang=args.lang,
        no_tun_hint=args.no_tun_hint,
    )
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(
            f"wrote {summary['out']} ({summary['width']}x{summary['height']} {summary['format'].upper()}, "
            f"{summary['bytes']:,} B) — {summary['title']} | {summary['metric_label']}: {summary['headline']}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
