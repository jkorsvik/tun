#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
export_pptx.py: export a Tún HTML slide deck to an editable 16:9 PowerPoint (.pptx) file.

100% stdlib-only Python (zero python-pptx, zero external dependencies, cross-platform
Windows/macOS/Linux). Extracts slides, headings, eyebrows, paragraphs, bullets, KPI/metric
cards, native tables, speaker notes, detail overlays, and Tún provenance blocks into a
standards-compliant ECMA-376 OOXML package.

    python3 tools/export_pptx.py deck.html --out deck.pptx
    python3 tools/export_pptx.py deck.html --out deck.pptx --title "Custom title"
    python3 tools/export_pptx.py deck.html --out deck.pptx --no-provenance-notes
"""
from __future__ import annotations

import argparse
import datetime as dt
import html as html_mod
import json
import pathlib
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Iterable

TOOLS_DIR = pathlib.Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import build_stamp  # noqa: E402
import tun_artefact  # noqa: E402
import tun_core  # noqa: E402

# ---------------------------------------------------------------------------
# OOXML namespaces, relationship types, content types, and geometry constants
# ---------------------------------------------------------------------------

NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
NS_CT = "http://schemas.openxmlformats.org/package/2006/content-types"
NS_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
NS_CP = "http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
NS_DC = "http://purl.org/dc/elements/1.1/"
NS_DCTERMS = "http://purl.org/dc/terms/"
NS_DCMITYPE = "http://purl.org/dc/dcmitype/"
NS_XSI = "http://www.w3.org/2001/XMLSchema-instance"
NS_EP = "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"
NS_TBL_URI = "http://schemas.openxmlformats.org/drawingml/2006/table"

REL_OFFICE_DOC = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"
REL_CORE_PROPS = "http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties"
REL_EXT_PROPS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties"
REL_SLIDE_MASTER = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster"
REL_SLIDE_LAYOUT = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout"
REL_NOTES_MASTER = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesMaster"
REL_NOTES_SLIDE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide"
REL_SLIDE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide"
REL_THEME = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme"
REL_TABLE_STYLES = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/tableStyles"

CT_RELS = "application/vnd.openxmlformats-package.relationships+xml"
CT_XML = "application/xml"
CT_PRES = "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"
CT_SLIDE_MASTER = "application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"
CT_SLIDE_LAYOUT = "application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"
CT_NOTES_MASTER = "application/vnd.openxmlformats-officedocument.presentationml.notesMaster+xml"
CT_NOTES_SLIDE = "application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"
CT_SLIDE = "application/vnd.openxmlformats-officedocument.presentationml.slide+xml"
CT_THEME = "application/vnd.openxmlformats-officedocument.theme+xml"
CT_TABLE_STYLES = "application/vnd.openxmlformats-officedocument.presentationml.tableStyles+xml"
CT_CORE_PROPS = "application/vnd.openxmlformats-package.core-properties+xml"
CT_EXT_PROPS = "application/vnd.openxmlformats-officedocument.extended-properties+xml"

for _prefix, _uri in (
    ("a", NS_A),
    ("r", NS_R),
    ("p", NS_P),
    ("cp", NS_CP),
    ("dc", NS_DC),
    ("dcterms", NS_DCTERMS),
    ("dcmitype", NS_DCMITYPE),
    ("xsi", NS_XSI),
):
    ET.register_namespace(_prefix, _uri)

# Widescreen 16:9 dimensions in EMU (13.333 in x 7.5 in)
SLIDE_W = 12_192_000
SLIDE_H = 6_858_000
NOTES_W = 6_858_000
NOTES_H = 9_144_000

MARGIN_X = 762_000
CONTENT_W = SLIDE_W - 2 * MARGIN_X
TOP_BAR_H = 72_000
CONTENT_TOP = 460_000
FOOTER_Y = 6_360_000
FOOTER_H = 320_000
MAX_CONTENT_Y = 6_220_000

ORIGIN_NOTICE = "Tún · tun.community"
CREATOR = "Tún (tun.community)"
DEFAULT_ZIP_TIME = (2026, 1, 1, 0, 0, 0)
DEFAULT_ISO_TIME = "2026-01-01T00:00:00Z"

# Authoritative Tún palette tokens
LIGHT_THEME = {
    "bg": "F7F7F5",
    "accent": "2F5D9E",
    "accent_alt": "007B5E",
    "title": "0D2B21",
    "body": "1B2A4A",
    "muted": "5F6B6D",
    "card_bg": "FFFFFF",
    "card_border": "D5DCD8",
    "card_head": "2F5D9E",
    "card_body": "0D2B21",
    "tbl_head_bg": "1B2A4A",
    "tbl_head_fg": "FFFFFF",
    "tbl_row_a": "FFFFFF",
    "tbl_row_b": "EEF1EF",
    "tbl_fg": "0D2B21",
    "tbl_border": "CBD3CE",
    "footer": "5F6B6D",
}

DARK_THEME = {
    "bg": "1B2A4A",
    "accent": "F5A623",
    "accent_alt": "C1D3C9",
    "title": "FFFFFF",
    "body": "E6EEEA",
    "muted": "C1D3C9",
    "card_bg": "24365C",
    "card_border": "3C5482",
    "card_head": "F5A623",
    "card_body": "E6EEEA",
    "tbl_head_bg": "2F5D9E",
    "tbl_head_fg": "FFFFFF",
    "tbl_row_a": "24365C",
    "tbl_row_b": "1F3052",
    "tbl_fg": "F7F7F5",
    "tbl_border": "3C5482",
    "footer": "C1D3C9",
}

# XML 1.0 illegal character ranges (everything outside #x9 | #xA | #xD | [#x20-#xD7FF] | [#xE000-#xFFFD])
_ILLEGAL_XML_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")

_VOID_TAGS = frozenset({
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
})
_BLOCK_TAGS = frozenset({
    "address", "article", "aside", "blockquote", "dd", "dialog", "div", "dl",
    "dt", "figcaption", "figure", "footer", "h1", "h2", "h3", "h4", "h5", "h6",
    "header", "hr", "li", "main", "nav", "ol", "p", "pre", "section", "table",
    "tbody", "td", "tfoot", "th", "thead", "tr", "ul",
})
_SKIP_CONTENT_TAGS = frozenset({"script", "style", "noscript", "template", "svg", "button"})
_EYEBROW_CLASSES = frozenset({"eyebrow", "kicker", "tag"})
_CARD_CLASSES = frozenset({"card", "kpi", "metric"})
_NOTE_CLASSES = frozenset({"notes", "speaker-notes", "slide-notes", "detail"})
_SKIP_CLASSES = frozenset({"card-more", "detail-btn"})
_PRIMARY_CARD_CLASSES = frozenset({"card-n", "num", "value", "kpi-value", "metric-value"})


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

@dataclass
class TableBlock:
    """Normalized 2D table grid extracted from a slide."""
    rows: list[list[str]]
    has_header: bool = True


@dataclass
class Slide:
    """Structured content extracted from one `.slide` HTML element."""
    index: int
    dark: bool = False
    section: str = ""
    eyebrow: str = ""
    title: str = ""
    paragraphs: list[str] = field(default_factory=list)
    bullets: list[str] = field(default_factory=list)
    cards: list[tuple[str, str]] = field(default_factory=list)
    tables: list[TableBlock] = field(default_factory=list)
    notes: str = ""


@dataclass
class Deck:
    """Structured presentation parsed from a Tún HTML slide deck."""
    title: str
    slides: list[Slide]
    lang: str = "nb"
    provenance_raw: str = ""
    provenance: dict[str, str] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# XML safety & text normalization
# ---------------------------------------------------------------------------

def sanitize_xml_text(text: str) -> str:
    """Strip characters forbidden in XML 1.0 so serialized XML is always well-formed."""
    if not text:
        return ""
    return _ILLEGAL_XML_RE.sub("", text)


def _clean_text(text: str, *, preserve_breaks: bool = False) -> str:
    """Sanitize and normalize whitespace for extracted HTML text."""
    cleaned = sanitize_xml_text(text).replace("\r\n", "\n").replace("\r", "\n")
    if preserve_breaks:
        lines = [re.sub(r"[ \t\f]+", " ", ln).strip() for ln in cleaned.split("\n")]
        return "\n".join(ln for ln in lines if ln)
    return re.sub(r"[ \t\n\f]+", " ", cleaned).strip()


# ---------------------------------------------------------------------------
# Lightweight stdlib HTML DOM builder & slide extractor
# ---------------------------------------------------------------------------

class _Node:
    __slots__ = ("tag", "attrs", "children", "text", "classes")

    def __init__(self, tag: str, attrs: dict[str, str] | None = None, text: str = "") -> None:
        self.tag = tag
        self.attrs = attrs or {}
        self.children: list[_Node] = []
        self.text = text
        raw_cls = self.attrs.get("class", "")
        self.classes: frozenset[str] = frozenset(raw_cls.split()) if raw_cls else frozenset()


class _DOMBuilder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _Node("#document")
        self._stack: list[_Node] = [self.root]
        self.comments: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): ("" if v is None else v) for k, v in attrs}
        node = _Node(t, attr_map)
        self._stack[-1].children.append(node)
        if t not in _VOID_TAGS:
            self._stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): ("" if v is None else v) for k, v in attrs}
        self._stack[-1].children.append(_Node(t, attr_map))

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in _VOID_TAGS:
            return
        for i in range(len(self._stack) - 1, 0, -1):
            if self._stack[i].tag == t:
                del self._stack[i:]
                break

    def handle_data(self, data: str) -> None:
        if data:
            self._stack[-1].children.append(_Node("#text", text=data))

    def handle_comment(self, data: str) -> None:
        self.comments.append(data)


def _walk(node: _Node) -> Iterable[_Node]:
    yield node
    for ch in node.children:
        yield from _walk(ch)


def _node_text(
    node: _Node,
    *,
    preserve_breaks: bool = False,
    skip_nodes: set[int] | None = None,
    skip_tags: frozenset[str] = _SKIP_CONTENT_TAGS,
    skip_classes: frozenset[str] = _SKIP_CLASSES,
) -> str:
    """Collect visible text from a DOM subtree without concatenating adjacent blocks."""
    parts: list[str] = []

    def _append_sep(sep: str) -> None:
        if not parts:
            return
        last = parts[-1]
        if sep == "\n":
            if not last.endswith("\n"):
                parts.append("\n")
        elif last and not last[-1].isspace():
            parts.append(" ")

    def _emit(n: _Node, prev_sibling: _Node | None) -> None:
        if skip_nodes is not None and id(n) in skip_nodes:
            return
        if n.tag == "#text":
            # In HTML, source-level newlines collapse to spaces; only <br> / blocks break lines.
            parts.append(re.sub(r"[\r\n\t\f]+", " ", n.text))
            return
        if n.tag in skip_tags:
            return
        if n.classes & skip_classes:
            return
        if n.tag == "br":
            parts.append("\n" if preserve_breaks else " ")
            return

        is_block = n.tag in _BLOCK_TAGS
        if is_block:
            _append_sep("\n" if preserve_breaks else " ")
        elif n.tag == "small":
            _append_sep(" ")
        elif (
            n.tag == "span"
            and prev_sibling is not None
            and prev_sibling.tag == "span"
            and parts
            and parts[-1]
            and not parts[-1][-1].isspace()
        ):
            # Keep space between adjacent sibling spans such as <span class="n">1</span><span>...</span>
            parts.append(" ")

        prev: _Node | None = None
        for ch in n.children:
            _emit(ch, prev)
            if ch.tag != "#text" or ch.text.strip():
                prev = ch

        if is_block:
            _append_sep("\n" if preserve_breaks else " ")

    _emit(node, None)
    return _clean_text("".join(parts), preserve_breaks=preserve_breaks)


def _strip_html_fragment(fragment: str) -> str:
    """Parse an inline HTML snippet (e.g. detail overlay body) into clean plain text."""
    p = _DOMBuilder()
    p.feed(fragment)
    p.close()
    return _node_text(p.root, preserve_breaks=True)


def _skip_js_ws_and_comments(text: str, i: int) -> int:
    """Advance past JS whitespace and `//` or `/* ... */` comments."""
    n = len(text)
    while i < n:
        ch = text[i]
        if ch in " \t\r\n":
            i += 1
            continue
        if ch == "/" and i + 1 < n:
            nxt = text[i + 1]
            if nxt == "/":
                nl = text.find("\n", i + 2)
                i = n if nl == -1 else nl + 1
                continue
            if nxt == "*":
                end = text.find("*/", i + 2)
                i = n if end == -1 else end + 2
                continue
        break
    return i


def _skip_js_string(text: str, i: int) -> int:
    """Advance past a JS string literal (`\"...\"`, `'...'`, or `` `...` ``) starting at `i`."""
    n = len(text)
    if i >= n or text[i] not in ('"', "'", "`"):
        return i
    quote = text[i]
    i += 1
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == quote:
            return i + 1
        i += 1
    return n


def _find_balanced_braces_span(text: str, open_idx: int) -> tuple[int, int] | None:
    """Return `(inner_start, close_idx)` for `{...}` at `open_idx`, skipping JS strings/comments."""
    if open_idx >= len(text) or text[open_idx] != "{":
        return None
    depth = 0
    i = open_idx
    n = len(text)
    while i < n:
        ch = text[i]
        if ch in ('"', "'", "`"):
            i = _skip_js_string(text, i)
            continue
        if ch == "/" and i + 1 < n and text[i + 1] in ("/", "*"):
            i = _skip_js_ws_and_comments(text, i)
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return open_idx + 1, i
        i += 1
    return None


def _decode_js_string(text: str, start: int) -> tuple[str, int] | None:
    """Decode a double-, single-, or backtick-quoted JS string literal starting at `start`."""
    i = _skip_js_ws_and_comments(text, start)
    n = len(text)
    if i >= n or text[i] not in ('"', "'", "`"):
        return None
    quote = text[i]
    if quote == '"':
        try:
            val, end = json.JSONDecoder().raw_decode(text, i)
            return str(val), end
        except ValueError:
            return None
    i += 1
    out: list[str] = []
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n:
            nxt = text[i + 1]
            esc = {"n": "\n", "r": "\r", "t": "\t", "'": "'", '"': '"', "`": "`", "\\": "\\"}
            out.append(esc.get(nxt, nxt))
            i += 2
            continue
        if ch == quote:
            return "".join(out), i + 1
        out.append(ch)
        i += 1
    return None


def _skip_js_value(text: str, i: int) -> int:
    """Advance past one top-level JS object property value up to the next `,` or end."""
    n = len(text)
    depth = 0
    while i < n:
        ch = text[i]
        if ch in ('"', "'", "`"):
            i = _skip_js_string(text, i)
            continue
        if ch == "/" and i + 1 < n and text[i + 1] in ("/", "*"):
            i = _skip_js_ws_and_comments(text, i)
            continue
        if ch in "{[(":
            depth += 1
        elif ch in "}])":
            if depth == 0:
                return i
            depth -= 1
        elif ch == "," and depth == 0:
            return i
        i += 1
    return n


def _iter_js_object_entries(obj_body: str) -> Iterable[tuple[str, int, int]]:
    """Yield top-level `(key, val_start, val_end)` entries of a JS object literal body."""
    i = 0
    n = len(obj_body)
    while i < n:
        loop_start = i
        i = _skip_js_ws_and_comments(obj_body, i)
        if i >= n:
            break
        if obj_body[i] == ",":
            i += 1
            continue

        ch = obj_body[i]
        if ch in ('"', "'"):
            dec = _decode_js_string(obj_body, i)
            if dec is None:
                break
            key, i = dec
        elif ch.isalnum() or ch in "_$":
            k_start = i
            while i < n and (obj_body[i].isalnum() or obj_body[i] in "_$"):
                i += 1
            key = obj_body[k_start:i]
        else:
            nxt = _skip_js_value(obj_body, i)
            i = nxt if nxt > i else i + 1
            continue

        i = _skip_js_ws_and_comments(obj_body, i)
        if i >= n or obj_body[i] != ":":
            nxt = _skip_js_value(obj_body, i)
            i = nxt if nxt > i else i + 1
            continue

        val_start = _skip_js_ws_and_comments(obj_body, i + 1)
        if val_start >= n:
            break

        if obj_body[val_start] == "{":
            span = _find_balanced_braces_span(obj_body, val_start)
            if span is None:
                break
            val_end = span[1] + 1
        elif obj_body[val_start] in ('"', "'", "`"):
            val_end = _skip_js_string(obj_body, val_start)
        else:
            val_end = _skip_js_value(obj_body, val_start)

        yield key, val_start, val_end
        i = val_end if val_end > loop_start else loop_start + 1


def _find_detail_data_bodies(block: str) -> Iterable[str]:
    """Yield `{...}` bodies assigned to `detailData = { ... }`, ignoring strings and comments."""
    i = 0
    n = len(block)
    target = "detailData"
    tlen = len(target)
    while i < n:
        ch = block[i]
        if ch in ('"', "'", "`"):
            i = _skip_js_string(block, i)
            continue
        if ch == "/" and i + 1 < n and block[i + 1] in ("/", "*"):
            i = _skip_js_ws_and_comments(block, i)
            continue
        if block.startswith(target, i):
            prev_ok = i == 0 or not (block[i - 1].isalnum() or block[i - 1] in "_$")
            end_id = i + tlen
            next_ok = end_id >= n or not (block[end_id].isalnum() or block[end_id] in "_$")
            if prev_ok and next_ok:
                j = _skip_js_ws_and_comments(block, end_id)
                if j < n and block[j] == "=" and (j + 1 >= n or block[j + 1] != "="):
                    k = _skip_js_ws_and_comments(block, j + 1)
                    if k < n and block[k] == "{":
                        span = _find_balanced_braces_span(block, k)
                        if span is not None:
                            yield block[span[0] : span[1]]
                            i = span[1] + 1
                            continue
        i += 1


def _extract_detail_data(scripts: list[str]) -> dict[int, str]:
    """Extract optional `detailData = { "1": {title: "...", html: "..."} }` overlay notes."""
    out: dict[int, str] = {}
    for block in scripts:
        for body in _find_detail_data_bodies(block):
            for key, val_start, val_end in _iter_js_object_entries(body):
                if not key.isdigit():
                    continue
                if val_start >= len(body) or body[val_start] != "{":
                    continue
                inner = body[val_start + 1 : val_end - 1]
                fields: dict[str, str] = {}
                for prop, p_start, _p_end in _iter_js_object_entries(inner):
                    if prop in ("title", "html", "text", "body"):
                        dec = _decode_js_string(inner, p_start)
                        if dec is not None:
                            fields[prop] = dec[0]
                title = _clean_text(fields.get("title", ""))
                raw_body = fields.get("html") or fields.get("text") or fields.get("body") or ""
                body_txt = (
                    _strip_html_fragment(raw_body)
                    if "html" in fields
                    else _clean_text(raw_body, preserve_breaks=True)
                )
                pieces = [p for p in (title, body_txt) if p]
                if pieces:
                    out[int(key)] = "\n".join(pieces)
    return out


def _extract_provenance_info(html_text: str, comments: list[str]) -> tuple[str, dict[str, str]]:
    """Extract raw provenance block and structured provenance fields from HTML comments."""
    prov_comment = ""
    for comment in comments:
        if "PROVENANCE" in comment:
            prov_comment = comment
            break

    parsed = tun_artefact.extract_provenance(html_text)
    if prov_comment:
        for key, labels in (
            ("source", ("Source data", "Kilde")),
            ("extracted", ("Extracted", "Data extracted")),
            ("built", ("Built", "Bygget")),
            ("requested_by", ("Requested by",)),
            ("built_by", ("Built by", "Made by", "Generator")),
            ("made_with", ("Made with", "Laget med")),
            ("artefact", ("Artefact", "Artifact")),
            ("repo", ("Repo",)),
        ):
            if key in parsed and parsed[key]:
                continue
            for label in labels:
                m = re.search(rf"^\s*{re.escape(label)}\s*:\s*(.+?)\s*$", prov_comment, re.MULTILINE)
                if m:
                    parsed[key] = _clean_text(html_mod.unescape(m.group(1)))
                    break

    # Fallback attribution comment (e.g. <!-- Requested by: ... -->)
    if not parsed.get("requested_by"):
        for comment in comments:
            m = re.search(r"^\s*Requested by\s*:\s*(.+?)\s*$", comment, re.MULTILINE)
            if m:
                parsed["requested_by"] = _clean_text(html_mod.unescape(m.group(1)))
                break

    lines: list[str] = []
    if prov_comment:
        for raw_line in prov_comment.splitlines():
            clean_line = sanitize_xml_text(raw_line).rstrip()
            if clean_line.strip():
                lines.append(clean_line.strip())
    if parsed.get("requested_by") and not any("Requested by" in ln for ln in lines):
        lines.append(f"Requested by: {parsed['requested_by']}")
    if not any("tun.community" in ln for ln in lines):
        lines.append("Made with   : Tún — tun.community")

    return "\n".join(lines), parsed


def _extract_card(node: _Node) -> tuple[str, str] | None:
    """Extract `(primary, body)` from a `.card` / `.kpi` / `.metric` / `.sp` / stat item."""
    # Pattern A: rich card with .card-k / .card-n / .card-t / .card-d (e.g. maalebandet.html)
    card_k = card_n = card_t = card_d = None
    for ch in _walk(node):
        if ch is node:
            continue
        if "card-k" in ch.classes and card_k is None:
            card_k = ch
        elif "card-n" in ch.classes and card_n is None:
            card_n = ch
        elif "card-t" in ch.classes and card_t is None:
            card_t = ch
        elif "card-d" in ch.classes and card_d is None:
            card_d = ch

    if card_n is not None or card_t is not None:
        k_txt = _node_text(card_k) if card_k else ""
        n_txt = _node_text(card_n) if card_n else ""
        t_txt = _node_text(card_t) if card_t else ""
        d_txt = _node_text(card_d) if card_d else ""
        primary = " · ".join(p for p in (k_txt, n_txt) if p) or t_txt
        body_parts = [p for p in (t_txt if primary != t_txt else "", d_txt) if p]
        body = " — ".join(body_parts)
        return (primary, body) if (primary or body) else None

    # Pattern B: primary element (<strong>, <h1>..<h4>, .eyebrow, .num, .value) + remaining body
    primary_node: _Node | None = None
    for ch in _walk(node):
        if ch is node or ch.tag == "#text":
            continue
        if ch.classes & _SKIP_CLASSES or ch.tag in _SKIP_CONTENT_TAGS:
            continue
        if (
            ch.tag in ("strong", "h1", "h2", "h3", "h4")
            or bool(ch.classes & _PRIMARY_CARD_CLASSES)
            or bool(ch.classes & _EYEBROW_CLASSES)
        ):
            primary_node = ch
            break

    if primary_node is not None:
        primary = _node_text(primary_node)
        body = _node_text(node, skip_nodes={id(primary_node)})
        return (primary, body) if (primary or body) else None

    # Pattern C: first element child as primary, remaining children as body
    elem_children = [
        ch for ch in node.children
        if ch.tag != "#text" and ch.tag not in _SKIP_CONTENT_TAGS and not (ch.classes & _SKIP_CLASSES)
    ]
    if len(elem_children) >= 2:
        primary = _node_text(elem_children[0])
        body = _node_text(node, skip_nodes={id(elem_children[0])})
        return (primary, body) if (primary or body) else None

    full = _node_text(node)
    return (full, "") if full else None


def _extract_table(table_node: _Node) -> list[list[str]]:
    """Extract normalized 2D cell grid from an HTML `<table>`, preserving header rows."""
    rows: list[list[str]] = []

    def _collect_rows(n: _Node) -> None:
        for ch in n.children:
            if ch.tag == "table":
                continue  # skip nested tables inside cells
            if ch.tag == "tr":
                cells: list[str] = []
                for cell in ch.children:
                    if cell.tag in ("th", "td"):
                        cells.append(_node_text(cell, preserve_breaks=True))
                if cells and any(c != "" for c in cells):
                    rows.append(cells)
            else:
                _collect_rows(ch)

    _collect_rows(table_node)
    if not rows:
        return []
    width = max(len(r) for r in rows)
    return [r + [""] * (width - len(r)) for r in rows]


def _extract_tiles_table(tiles_node: _Node) -> list[list[str]]:
    """Convert a `.tiles` grid of `.tile` provider items into a compact 6-column table."""
    items: list[str] = []
    for ch in tiles_node.children:
        if "tile" not in ch.classes:
            continue
        tp = tq = tpr = ""
        for sub in _walk(ch):
            if "tp" in sub.classes and not tp:
                tp = _node_text(sub)
            elif "tq" in sub.classes and not tq:
                tq = _node_text(sub)
            elif "tpr" in sub.classes and not tpr:
                tpr = _node_text(sub)
        if tp or tq or tpr:
            parts = [tp]
            if tq:
                parts.append(f"({tq})")
            if tpr:
                parts.append(tpr)
            items.append(" ".join(p for p in parts if p))
        else:
            txt = _node_text(ch)
            if txt:
                items.append(txt)
    if not items:
        return []
    cols = min(6, max(1, len(items)))
    rows: list[list[str]] = []
    for i in range(0, len(items), cols):
        row = items[i : i + cols]
        if len(row) < cols:
            row.extend([""] * (cols - len(row)))
        rows.append(row)
    return rows


def _extract_slide(slide_node: _Node, index: int) -> Slide:
    """Extract structured content from a single `.slide` DOM subtree."""
    slide = Slide(
        index=index,
        dark="dark" in slide_node.classes,
        section=_clean_text(slide_node.attrs.get("data-sec", "")),
    )
    notes_parts: list[str] = []
    data_notes = _clean_text(slide_node.attrs.get("data-notes", ""), preserve_breaks=True)
    if data_notes:
        notes_parts.append(data_notes)

    divider_num: str = ""

    def _visit(node: _Node) -> None:
        nonlocal divider_num
        if node.tag == "#text":
            return
        if node.tag in _SKIP_CONTENT_TAGS or (node.classes & _SKIP_CLASSES):
            return

        # Speaker notes / detail overlays inside the slide
        if node.tag == "dialog" or bool(node.classes & _NOTE_CLASSES):
            nt = _node_text(node, preserve_breaks=True)
            if nt:
                notes_parts.append(nt)
            return

        # Native HTML tables
        if node.tag == "table":
            tbl = _extract_table(node)
            if tbl:
                slide.tables.append(TableBlock(rows=tbl, has_header=True))
            return

        # Tile grids (e.g. 24-provider fan grid)
        if "tiles" in node.classes:
            tbl = _extract_tiles_table(node)
            if tbl:
                slide.tables.append(TableBlock(rows=tbl, has_header=False))
            return

        # KPI / metric / split comparison cards
        if bool(node.classes & _CARD_CLASSES) or "sp" in node.classes:
            card = _extract_card(node)
            if card is not None:
                slide.cards.append(card)
            return

        # Stat rows (.stats > div with .num + .statlbl)
        if "stats" in node.classes:
            for ch in node.children:
                if ch.tag != "#text":
                    card = _extract_card(ch)
                    if card is not None:
                        slide.cards.append(card)
            return

        # Eyebrow / kicker / tag
        if bool(node.classes & _EYEBROW_CLASSES) and not slide.eyebrow:
            txt = _node_text(node)
            if txt:
                slide.eyebrow = txt
            return

        # Headings
        if node.tag in ("h1", "h2"):
            txt = _node_text(node, preserve_breaks=True)
            if txt:
                if not slide.title:
                    slide.title = txt
                else:
                    slide.paragraphs.append(txt)
            return

        if node.tag == "h3":
            txt = _node_text(node, preserve_breaks=True)
            if txt:
                if not slide.title:
                    slide.title = txt
                else:
                    slide.paragraphs.append(txt)
            return

        # Legend captions (e.g. color key spans)
        if "legend" in node.classes:
            spans = [_node_text(ch) for ch in node.children if ch.tag != "#text"]
            spans = [sp for sp in spans if sp]
            txt = " · ".join(spans) if spans else _node_text(node)
            if txt:
                slide.paragraphs.append(txt)
            return

        # Paragraphs & blockquotes & special captions (.modelpill)
        if node.tag in ("p", "blockquote") or "modelpill" in node.classes:
            txt = _node_text(node, preserve_breaks=True)
            if txt:
                slide.paragraphs.append(txt)
            return

        # Lists
        if node.tag in ("ul", "ol"):
            for ch in node.children:
                if ch.tag == "li":
                    # Avoid duplicating nested <ul>/<ol> inside an <li>
                    nested = {id(sub) for sub in ch.children if sub.tag in ("ul", "ol")}
                    txt = _node_text(ch, skip_nodes=nested)
                    if txt:
                        slide.bullets.append(txt)
                    for sub in ch.children:
                        if sub.tag in ("ul", "ol"):
                            _visit(sub)
            return

        # Standalone divider numeral (e.g. "02", "03", "04") when slide has no eyebrow
        if (
            node.tag == "div"
            and not divider_num
            and not any(ch.tag != "#text" for ch in node.children)
        ):
            raw = _node_text(node)
            if re.fullmatch(r"\d{1,3}", raw):
                divider_num = raw
                return

        for ch in node.children:
            _visit(ch)

    for child in slide_node.children:
        _visit(child)

    if not slide.eyebrow and divider_num:
        slide.eyebrow = divider_num
    slide.notes = "\n\n".join(notes_parts)
    return slide


def parse_deck_html(html_text: str, *, source_name: str = "<input>") -> Deck:
    """Parse a Tún HTML slide deck into a structured `Deck` using stdlib `HTMLParser`."""
    if not html_text or not html_text.strip():
        tun_core.die(
            f"{source_name}: input HTML is empty — pass a Tún slide deck built from build_slide_deck.py"
        )

    builder = _DOMBuilder()
    builder.feed(html_text)
    builder.close()

    # Extract document language, <title>, <script> bodies, external dialogs, and .slide elements
    lang = "nb"
    doc_title = ""
    scripts: list[str] = []
    slide_nodes: list[_Node] = []
    external_notes: dict[int, list[str]] = {}

    def _scan(node: _Node, inside_slide: bool) -> None:
        nonlocal lang, doc_title
        if node.tag == "html" and node.attrs.get("lang"):
            lang = _clean_text(node.attrs["lang"])
        elif node.tag == "title" and not doc_title:
            doc_title = _node_text(node)
        elif node.tag == "script":
            scripts.append("".join(ch.text for ch in node.children if ch.tag == "#text"))
            return

        if not inside_slide and "slide" in node.classes:
            slide_nodes.append(node)
            return

        if not inside_slide and (node.tag == "dialog" or bool(node.classes & _NOTE_CLASSES)):
            ds = node.attrs.get("data-slide", "").strip()
            if ds.isdigit():
                nt = _node_text(node, preserve_breaks=True)
                if nt:
                    external_notes.setdefault(int(ds) - 1, []).append(nt)
                return

        for ch in node.children:
            _scan(ch, inside_slide)

    _scan(builder.root, False)

    if not slide_nodes:
        tun_core.die(
            f"{source_name}: this file has no .slide sections — "
            "pass a Tún slide deck built from build_slide_deck.py"
        )

    slides = [_extract_slide(sn, idx) for idx, sn in enumerate(slide_nodes, start=1)]

    # Attach external <dialog data-slide="N"> notes
    for idx0, extra in external_notes.items():
        if 0 <= idx0 < len(slides):
            joined = "\n\n".join(extra)
            slides[idx0].notes = f"{slides[idx0].notes}\n\n{joined}".strip() if slides[idx0].notes else joined

    # Attach detail-overlay JS detailData notes (e.g. examples/21-slide-deck-detail-overlay)
    detail_map = _extract_detail_data(scripts)
    for idx0, detail_txt in detail_map.items():
        if 0 <= idx0 < len(slides):
            slides[idx0].notes = (
                f"{slides[idx0].notes}\n\n{detail_txt}".strip() if slides[idx0].notes else detail_txt
            )

    prov_raw, prov_dict = _extract_provenance_info(html_text, builder.comments)

    if not doc_title or "{{" in doc_title:
        doc_title = (slides[0].title.replace("\n", " ") if slides[0].title else "Tún Slide Deck")

    return Deck(
        title=doc_title,
        slides=slides,
        lang=lang,
        provenance_raw=prov_raw,
        provenance=prov_dict,
    )


# ---------------------------------------------------------------------------
# OOXML XML builder helpers
# ---------------------------------------------------------------------------

def _q(ns: str, local: str) -> str:
    return f"{{{ns}}}{local}"


def _tag(ns: str | None, local: str) -> str:
    return f"{{{ns}}}{local}" if ns else local


def _populate(elem: ET.Element, attrib: dict[str, str] | None, text: str | None) -> ET.Element:
    if attrib:
        for k in sorted(attrib):
            elem.set(k, sanitize_xml_text(attrib[k]))
    if text is not None:
        elem.text = sanitize_xml_text(text)
    return elem


def _el(ns: str | None, local: str, attrib: dict[str, str] | None = None, text: str | None = None) -> ET.Element:
    return _populate(ET.Element(_tag(ns, local)), attrib, text)


def _sub(
    parent: ET.Element,
    ns: str | None,
    local: str,
    attrib: dict[str, str] | None = None,
    text: str | None = None,
) -> ET.Element:
    return _populate(ET.SubElement(parent, _tag(ns, local)), attrib, text)


def _xml_bytes(root: ET.Element) -> bytes:
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _ooxml_lang(deck_lang: str) -> str:
    low = (deck_lang or "nb").lower()
    if low.startswith("en"):
        return "en-US"
    if low.startswith("nn"):
        return "nn-NO"
    return "nb-NO"


def _deterministic_stamps() -> tuple[tuple[int, int, int, int, int, int], str]:
    """Return `(zip_date_time_tuple, iso_utc_string)` honoring `SOURCE_DATE_EPOCH`."""
    ep = build_stamp.epoch()
    if ep is None:
        return DEFAULT_ZIP_TIME, DEFAULT_ISO_TIME
    when = dt.datetime.fromtimestamp(ep, tz=dt.timezone.utc)
    iso = when.strftime("%Y-%m-%dT%H:%M:%SZ")
    # ZIP format cannot encode years before 1980
    if when.year < 1980:
        zip_dt = (1980, 1, 1, 0, 0, 0)
    else:
        zip_dt = (when.year, when.month, when.day, when.hour, when.minute, when.second)
    return zip_dt, iso


def _add_xfrm(parent: ET.Element, ns: str, x: int, y: int, cx: int, cy: int) -> ET.Element:
    xfrm = _sub(parent, ns, "xfrm")
    _sub(xfrm, NS_A, "off", {"x": str(int(x)), "y": str(int(y))})
    _sub(xfrm, NS_A, "ext", {"cx": str(int(max(1, cx))), "cy": str(int(max(1, cy)))})
    return xfrm


def _add_solid_fill(parent: ET.Element, hex_rgb: str) -> None:
    sf = _sub(parent, NS_A, "solidFill")
    _sub(sf, NS_A, "srgbClr", {"val": hex_rgb.lstrip("#").upper()})


def _add_run(
    p_el: ET.Element,
    text: str,
    *,
    lang: str,
    size_pt: float,
    color: str,
    bold: bool = False,
    italic: bool = False,
    font: str = "Calibri",
    spacing: int | None = None,
    caps: str | None = None,
) -> None:
    r = _sub(p_el, NS_A, "r")
    rpr_attr: dict[str, str] = {
        "lang": lang,
        "sz": str(int(round(size_pt * 100))),
        "dirty": "0",
    }
    if bold:
        rpr_attr["b"] = "1"
    if italic:
        rpr_attr["i"] = "1"
    if spacing is not None:
        rpr_attr["spc"] = str(spacing)
    if caps is not None:
        rpr_attr["cap"] = caps
    rpr = _sub(r, NS_A, "rPr", rpr_attr)
    _add_solid_fill(rpr, color)
    _sub(rpr, NS_A, "latin", {"typeface": font})
    _sub(rpr, NS_A, "ea", {"typeface": font})
    _sub(rpr, NS_A, "cs", {"typeface": font})
    _sub(r, NS_A, "t", text=text)


def _add_paragraph(
    tx_body: ET.Element,
    text: str,
    *,
    lang: str,
    size_pt: float,
    color: str,
    bold: bool = False,
    italic: bool = False,
    font: str = "Calibri",
    align: str = "l",
    space_before_pt: float = 0.0,
    space_after_pt: float = 0.0,
    bullet: bool = False,
    bullet_color: str | None = None,
    spacing: int | None = None,
    caps: str | None = None,
) -> None:
    p = _sub(tx_body, NS_A, "p")
    ppr_attr: dict[str, str] = {"algn": align}
    if bullet:
        ppr_attr["marL"] = "285750"
        ppr_attr["indent"] = "-190500"
    ppr = _sub(p, NS_A, "pPr", ppr_attr)
    if space_before_pt > 0:
        sb = _sub(ppr, NS_A, "spcBef")
        _sub(sb, NS_A, "spcPts", {"val": str(int(round(space_before_pt * 100)))})
    if space_after_pt > 0:
        sa = _sub(ppr, NS_A, "spcAft")
        _sub(sa, NS_A, "spcPts", {"val": str(int(round(space_after_pt * 100)))})
    if bullet:
        bclr = _sub(ppr, NS_A, "buClr")
        _sub(bclr, NS_A, "srgbClr", {"val": (bullet_color or color).lstrip("#").upper()})
        _sub(ppr, NS_A, "buFont", {"typeface": "Arial"})
        _sub(ppr, NS_A, "buChar", {"char": "•"})
    else:
        _sub(ppr, NS_A, "buNone")

    if text:
        _add_run(
            p, text, lang=lang, size_pt=size_pt, color=color,
            bold=bold, italic=italic, font=font, spacing=spacing, caps=caps,
        )
    else:
        _sub(p, NS_A, "endParaRPr", {"lang": lang, "sz": str(int(round(size_pt * 100)))})


def _add_rect_shape(
    sp_tree: ET.Element,
    *,
    shape_id: int,
    name: str,
    x: int,
    y: int,
    cx: int,
    cy: int,
    fill_hex: str | None = None,
    border_hex: str | None = None,
    border_w: int = 12_700,
    ins_lr: int = 91_440,
    ins_tb: int = 45_720,
    anchor: str = "t",
    autofit: bool = True,
) -> ET.Element:
    """Create a `<p:sp>` rectangle shape and return its `<p:txBody>` element."""
    sp = _sub(sp_tree, NS_P, "sp")
    nv = _sub(sp, NS_P, "nvSpPr")
    _sub(nv, NS_P, "cNvPr", {"id": str(shape_id), "name": name})
    _sub(nv, NS_P, "cNvSpPr", {"txBox": "1"} if fill_hex is None and border_hex is None else None)
    _sub(nv, NS_P, "nvPr")

    sp_pr = _sub(sp, NS_P, "spPr")
    _add_xfrm(sp_pr, NS_A, x, y, cx, cy)
    geom = _sub(sp_pr, NS_A, "prstGeom", {"prst": "rect"})
    _sub(geom, NS_A, "avLst")
    if fill_hex is not None:
        _add_solid_fill(sp_pr, fill_hex)
    else:
        _sub(sp_pr, NS_A, "noFill")
    if border_hex is not None:
        ln = _sub(sp_pr, NS_A, "ln", {"w": str(border_w)})
        _add_solid_fill(ln, border_hex)
    else:
        ln = _sub(sp_pr, NS_A, "ln")
        _sub(ln, NS_A, "noFill")

    tx_body = _sub(sp, NS_P, "txBody")
    bpr = _sub(
        tx_body,
        NS_A,
        "bodyPr",
        {
            "wrap": "square",
            "lIns": str(ins_lr),
            "tIns": str(ins_tb),
            "rIns": str(ins_lr),
            "bIns": str(ins_tb),
            "anchor": anchor,
        },
    )
    if autofit:
        _sub(bpr, NS_A, "normAutofit")
    _sub(tx_body, NS_A, "lstStyle")
    return tx_body


def _add_table_frame(
    sp_tree: ET.Element,
    *,
    shape_id: int,
    name: str,
    rows: list[list[str]],
    x: int,
    y: int,
    cx: int,
    cy: int,
    palette: dict[str, str],
    lang: str,
    has_header: bool = True,
) -> None:
    """Create a native editable PowerPoint `<p:graphicFrame>` containing `<a:tbl>`."""
    if not rows or not rows[0]:
        return
    ncols = len(rows[0])
    nrows = len(rows)

    gf = _sub(sp_tree, NS_P, "graphicFrame")
    nv = _sub(gf, NS_P, "nvGraphicFramePr")
    _sub(nv, NS_P, "cNvPr", {"id": str(shape_id), "name": name})
    cnv_gf = _sub(nv, NS_P, "cNvGraphicFramePr")
    _sub(cnv_gf, NS_A, "graphicFrameLocks", {"noGrp": "1"})
    _sub(nv, NS_P, "nvPr")

    _add_xfrm(gf, NS_P, x, y, cx, cy)
    graphic = _sub(gf, NS_A, "graphic")
    gdata = _sub(graphic, NS_A, "graphicData", {"uri": NS_TBL_URI})
    tbl = _sub(gdata, NS_A, "tbl")
    _sub(tbl, NS_A, "tblPr", {"firstRow": "1" if has_header else "0", "bandRow": "1"})

    # Weight column widths by max character length, clamped so narrow columns stay legible
    weights: list[float] = []
    for c in range(ncols):
        max_len = max((len(r[c]) for r in rows), default=1)
        weights.append(float(max(8, min(48, max_len))))
    total_w = sum(weights)
    col_widths = [int(cx * (w / total_w)) for w in weights]
    col_widths[-1] += cx - sum(col_widths)

    tbl_grid = _sub(tbl, NS_A, "tblGrid")
    for w in col_widths:
        _sub(tbl_grid, NS_A, "gridCol", {"w": str(max(1, w))})

    # Guarantee sum(tr/@h) <= cy strictly; distribute integer remainder across leading rows
    base_row_h = max(1, cy // nrows)
    rem_row_h = max(0, cy - base_row_h * nrows)
    if nrows >= 24:
        cell_pt = 6.5
    elif nrows >= 14:
        cell_pt = 8.0
    elif nrows >= 9 or ncols >= 6:
        cell_pt = 9.5
    elif nrows >= 6 or ncols >= 5:
        cell_pt = 10.5
    else:
        cell_pt = 12.0
    row_pt_cap = max(5.5, (base_row_h / 12_700.0) * 0.78)
    cell_pt = min(cell_pt, row_pt_cap)
    mar_tb = str(min(45_000, max(6_000, base_row_h // 8)))
    mar_lr = str(min(82_000, max(24_000, min(col_widths) // 10)))

    for r_idx, row in enumerate(rows):
        row_h = base_row_h + (1 if r_idx < rem_row_h else 0)
        tr = _sub(tbl, NS_A, "tr", {"h": str(row_h)})
        is_header = has_header and r_idx == 0 and nrows > 1
        bg = palette["tbl_head_bg"] if is_header else (palette["tbl_row_a"] if r_idx % 2 == 1 else palette["tbl_row_b"])
        fg = palette["tbl_head_fg"] if is_header else palette["tbl_fg"]
        for cell_text in row:
            tc = _sub(tr, NS_A, "tc")
            tx_body = _sub(tc, NS_A, "txBody")
            _sub(tx_body, NS_A, "bodyPr", {"wrap": "square"})
            _sub(tx_body, NS_A, "lstStyle")
            lines = cell_text.split("\n") if cell_text else [""]
            for ln in lines:
                _add_paragraph(
                    tx_body,
                    ln,
                    lang=lang,
                    size_pt=cell_pt,
                    color=fg,
                    bold=is_header,
                )
            tc_pr = _sub(
                tc,
                NS_A,
                "tcPr",
                {
                    "marL": mar_lr,
                    "marR": mar_lr,
                    "marT": mar_tb,
                    "marB": mar_tb,
                    "anchor": "ctr",
                },
            )
            # Borders MUST precede solidFill per ECMA-376 CT_TableCellProperties
            for border_tag in ("lnL", "lnR", "lnT", "lnB"):
                ln = _sub(tc_pr, NS_A, border_tag, {"w": "6350"})
                _add_solid_fill(ln, palette["tbl_border"])
            _add_solid_fill(tc_pr, bg)


# ---------------------------------------------------------------------------
# Individual OOXML package parts
# ---------------------------------------------------------------------------

def _build_content_types(num_slides: int) -> bytes:
    root = _el(None, "Types", {"xmlns": NS_CT})
    _sub(root, None, "Default", {"Extension": "rels", "ContentType": CT_RELS})
    _sub(root, None, "Default", {"Extension": "xml", "ContentType": CT_XML})
    overrides = [
        ("/ppt/presentation.xml", CT_PRES),
        ("/ppt/slideMasters/slideMaster1.xml", CT_SLIDE_MASTER),
        ("/ppt/slideLayouts/slideLayout1.xml", CT_SLIDE_LAYOUT),
        ("/ppt/notesMasters/notesMaster1.xml", CT_NOTES_MASTER),
        ("/ppt/theme/theme1.xml", CT_THEME),
        ("/ppt/tableStyles.xml", CT_TABLE_STYLES),
        ("/docProps/core.xml", CT_CORE_PROPS),
        ("/docProps/app.xml", CT_EXT_PROPS),
    ]
    for i in range(1, num_slides + 1):
        overrides.append((f"/ppt/slides/slide{i}.xml", CT_SLIDE))
        overrides.append((f"/ppt/notesSlides/notesSlide{i}.xml", CT_NOTES_SLIDE))
    for part_name, ctype in overrides:
        _sub(root, None, "Override", {"PartName": part_name, "ContentType": ctype})
    return _xml_bytes(root)


def _build_rels(rels: list[tuple[str, str, str]]) -> bytes:
    root = _el(None, "Relationships", {"xmlns": NS_REL})
    for rid, rtype, target in rels:
        _sub(root, None, "Relationship", {"Id": rid, "Type": rtype, "Target": target})
    return _xml_bytes(root)


def _build_core_props(title: str, iso_time: str) -> bytes:
    root = _el(NS_CP, "coreProperties")
    _sub(root, NS_DC, "title", text=title)
    _sub(root, NS_DC, "creator", text=CREATOR)
    _sub(root, NS_CP, "lastModifiedBy", text=CREATOR)
    _sub(root, NS_CP, "revision", text="1")
    _sub(root, NS_DCTERMS, "created", {_q(NS_XSI, "type"): "dcterms:W3CDTF"}, text=iso_time)
    _sub(root, NS_DCTERMS, "modified", {_q(NS_XSI, "type"): "dcterms:W3CDTF"}, text=iso_time)
    return _xml_bytes(root)


def _build_app_props(num_slides: int) -> bytes:
    # Child order strictly follows ECMA-376 Part 1 §22.2.2 CT_Properties <xsd:sequence>
    root = _el(None, "Properties", {"xmlns": NS_EP})
    _sub(root, None, "PresentationFormat", text="Widescreen")
    _sub(root, None, "Slides", text=str(num_slides))
    _sub(root, None, "Notes", text=str(num_slides))
    _sub(root, None, "HiddenSlides", text="0")
    _sub(root, None, "ScaleCrop", text="false")
    _sub(root, None, "LinksUpToDate", text="false")
    _sub(root, None, "SharedDoc", text="false")
    _sub(root, None, "HyperlinksChanged", text="false")
    _sub(root, None, "Application", text=CREATOR)
    _sub(root, None, "AppVersion", text="16.0000")
    return _xml_bytes(root)


def _build_presentation(num_slides: int, lang: str) -> bytes:
    root = _el(NS_P, "presentation", {"saveSubsetFonts": "1"})
    sm_lst = _sub(root, NS_P, "sldMasterIdLst")
    _sub(sm_lst, NS_P, "sldMasterId", {"id": "2147483648", _q(NS_R, "id"): "rId1"})
    nm_lst = _sub(root, NS_P, "notesMasterIdLst")
    _sub(nm_lst, NS_P, "notesMasterId", {_q(NS_R, "id"): "rId2"})
    sld_lst = _sub(root, NS_P, "sldIdLst")
    for i in range(1, num_slides + 1):
        _sub(sld_lst, NS_P, "sldId", {"id": str(255 + i), _q(NS_R, "id"): f"rId{4 + i}"})
    _sub(root, NS_P, "sldSz", {"cx": str(SLIDE_W), "cy": str(SLIDE_H)})
    _sub(root, NS_P, "notesSz", {"cx": str(NOTES_W), "cy": str(NOTES_H)})
    dts = _sub(root, NS_P, "defaultTextStyle")
    dp = _sub(dts, NS_A, "defPPr")
    _sub(dp, NS_A, "defRPr", {"lang": lang})
    lvl1 = _sub(dts, NS_A, "lvl1pPr", {"algn": "l"})
    rpr = _sub(lvl1, NS_A, "defRPr", {"sz": "1800"})
    _add_solid_fill(rpr, LIGHT_THEME["title"])
    _sub(rpr, NS_A, "latin", {"typeface": "Calibri"})
    return _xml_bytes(root)


def _build_theme() -> bytes:
    root = _el(NS_A, "theme", {"name": "Tún"})
    te = _sub(root, NS_A, "themeElements")

    clr = _sub(te, NS_A, "clrScheme", {"name": "Tún"})
    for slot, val in (
        ("dk1", "0D2B21"),
        ("lt1", "F7F7F5"),
        ("dk2", "1B2A4A"),
        ("lt2", "EAECE9"),
        ("accent1", "2F5D9E"),
        ("accent2", "F5A623"),
        ("accent3", "007B5E"),
        ("accent4", "6B3FA0"),
        ("accent5", "5F6B6D"),
        ("accent6", "DC2A2A"),
        ("hlink", "2F5D9E"),
        ("folHlink", "6B3FA0"),
    ):
        el = _sub(clr, NS_A, slot)
        _sub(el, NS_A, "srgbClr", {"val": val})

    fs = _sub(te, NS_A, "fontScheme", {"name": "Tún"})
    for group, face in (("majorFont", "Segoe UI"), ("minorFont", "Calibri")):
        fg = _sub(fs, NS_A, group)
        _sub(fg, NS_A, "latin", {"typeface": face})
        _sub(fg, NS_A, "ea", {"typeface": ""})
        _sub(fg, NS_A, "cs", {"typeface": ""})

    fmt = _sub(te, NS_A, "fmtScheme", {"name": "Tún"})
    fills = _sub(fmt, NS_A, "fillStyleLst")
    for val in ("lt1", "accent1", "dk2"):
        sf = _sub(fills, NS_A, "solidFill")
        _sub(sf, NS_A, "schemeClr", {"val": val})

    lns = _sub(fmt, NS_A, "lnStyleLst")
    for w in ("9525", "19050", "28575"):
        ln = _sub(lns, NS_A, "ln", {"w": w})
        sf = _sub(ln, NS_A, "solidFill")
        _sub(sf, NS_A, "schemeClr", {"val": "accent1"})

    effs = _sub(fmt, NS_A, "effectStyleLst")
    for _ in range(3):
        es = _sub(effs, NS_A, "effectStyle")
        _sub(es, NS_A, "effectLst")

    bgfills = _sub(fmt, NS_A, "bgFillStyleLst")
    for val in ("lt1", "lt2", "dk2"):
        sf = _sub(bgfills, NS_A, "solidFill")
        _sub(sf, NS_A, "schemeClr", {"val": val})

    _sub(root, NS_A, "objectDefaults")
    _sub(root, NS_A, "extraClrSchemeLst")
    return _xml_bytes(root)


def _build_table_styles() -> bytes:
    root = _el(NS_A, "tblStyleLst", {"def": "{5C22544A-7EE6-4342-B048-85BDC9FD1C3A}"})
    return _xml_bytes(root)


def _add_empty_sptree(csld: ET.Element) -> ET.Element:
    sp_tree = _sub(csld, NS_P, "spTree")
    nvg = _sub(sp_tree, NS_P, "nvGrpSpPr")
    _sub(nvg, NS_P, "cNvPr", {"id": "1", "name": ""})
    _sub(nvg, NS_P, "cNvGrpSpPr")
    _sub(nvg, NS_P, "nvPr")
    grp_pr = _sub(sp_tree, NS_P, "grpSpPr")
    xfrm = _sub(grp_pr, NS_A, "xfrm")
    _sub(xfrm, NS_A, "off", {"x": "0", "y": "0"})
    _sub(xfrm, NS_A, "ext", {"cx": "0", "cy": "0"})
    _sub(xfrm, NS_A, "chOff", {"x": "0", "y": "0"})
    _sub(xfrm, NS_A, "chExt", {"cx": "0", "cy": "0"})
    return sp_tree


def _build_slide_master(lang: str) -> bytes:
    root = _el(NS_P, "sldMaster")
    csld = _sub(root, NS_P, "cSld")
    bg = _sub(csld, NS_P, "bg")
    bg_pr = _sub(bg, NS_P, "bgPr")
    _add_solid_fill(bg_pr, LIGHT_THEME["bg"])
    _sub(bg_pr, NS_A, "effectLst")
    _add_empty_sptree(csld)

    _sub(
        root,
        NS_P,
        "clrMap",
        {
            "bg1": "lt1", "tx1": "dk1", "bg2": "lt2", "tx2": "dk2",
            "accent1": "accent1", "accent2": "accent2", "accent3": "accent3",
            "accent4": "accent4", "accent5": "accent5", "accent6": "accent6",
            "hlink": "hlink", "folHlink": "folHlink",
        },
    )
    sl_lst = _sub(root, NS_P, "sldLayoutIdLst")
    _sub(sl_lst, NS_P, "sldLayoutId", {"id": "2147483649", _q(NS_R, "id"): "rId1"})

    tx_styles = _sub(root, NS_P, "txStyles")
    ts = _sub(tx_styles, NS_P, "titleStyle")
    tl1 = _sub(ts, NS_A, "lvl1pPr", {"algn": "l"})
    tr = _sub(tl1, NS_A, "defRPr", {"sz": "3200", "b": "1"})
    sf = _sub(tr, NS_A, "solidFill")
    _sub(sf, NS_A, "schemeClr", {"val": "dk1"})
    _sub(tr, NS_A, "latin", {"typeface": "+mj-lt"})

    bs = _sub(tx_styles, NS_P, "bodyStyle")
    bl1 = _sub(bs, NS_A, "lvl1pPr", {"algn": "l"})
    br = _sub(bl1, NS_A, "defRPr", {"sz": "1800"})
    sf2 = _sub(br, NS_A, "solidFill")
    _sub(sf2, NS_A, "schemeClr", {"val": "dk1"})
    _sub(br, NS_A, "latin", {"typeface": "+mn-lt"})

    os_el = _sub(tx_styles, NS_P, "otherStyle")
    odp = _sub(os_el, NS_A, "defPPr")
    _sub(odp, NS_A, "defRPr", {"lang": lang})
    return _xml_bytes(root)


def _build_slide_layout() -> bytes:
    root = _el(NS_P, "sldLayout", {"type": "blank", "preserve": "1"})
    csld = _sub(root, NS_P, "cSld", {"name": "Blank"})
    _add_empty_sptree(csld)
    ovr = _sub(root, NS_P, "clrMapOvr")
    _sub(ovr, NS_A, "masterClrMapping")
    return _xml_bytes(root)


def _add_notes_placeholders(sp_tree: ET.Element, notes_text: str, lang: str) -> None:
    # Slide thumbnail placeholder
    sp_img = _sub(sp_tree, NS_P, "sp")
    nv1 = _sub(sp_img, NS_P, "nvSpPr")
    _sub(nv1, NS_P, "cNvPr", {"id": "2", "name": "Slide Image Placeholder"})
    cnv1 = _sub(nv1, NS_P, "cNvSpPr")
    _sub(cnv1, NS_A, "spLocks", {"noGrp": "1", "noRot": "1", "noChangeAspect": "1"})
    nvpr1 = _sub(nv1, NS_P, "nvPr")
    _sub(nvpr1, NS_P, "ph", {"type": "sldImg"})
    sppr1 = _sub(sp_img, NS_P, "spPr")
    _add_xfrm(sppr1, NS_A, 685_800, 685_800, 5_486_400, 3_086_100)
    g1 = _sub(sppr1, NS_A, "prstGeom", {"prst": "rect"})
    _sub(g1, NS_A, "avLst")

    # Speaker notes body placeholder
    sp_body = _sub(sp_tree, NS_P, "sp")
    nv2 = _sub(sp_body, NS_P, "nvSpPr")
    _sub(nv2, NS_P, "cNvPr", {"id": "3", "name": "Notes Placeholder"})
    cnv2 = _sub(nv2, NS_P, "cNvSpPr")
    _sub(cnv2, NS_A, "spLocks", {"noGrp": "1"})
    nvpr2 = _sub(nv2, NS_P, "nvPr")
    _sub(nvpr2, NS_P, "ph", {"type": "body", "idx": "1"})
    sppr2 = _sub(sp_body, NS_P, "spPr")
    _add_xfrm(sppr2, NS_A, 685_800, 4_114_800, 5_486_400, 4_343_400)
    g2 = _sub(sppr2, NS_A, "prstGeom", {"prst": "rect"})
    _sub(g2, NS_A, "avLst")

    tx_body = _sub(sp_body, NS_P, "txBody")
    _sub(tx_body, NS_A, "bodyPr", {"wrap": "square"})
    _sub(tx_body, NS_A, "lstStyle")
    lines = sanitize_xml_text(notes_text).splitlines() if notes_text else [""]
    if not lines:
        lines = [""]
    for ln in lines:
        _add_paragraph(tx_body, ln, lang=lang, size_pt=12.0, color="000000")


def _build_notes_master(lang: str) -> bytes:
    root = _el(NS_P, "notesMaster")
    csld = _sub(root, NS_P, "cSld")
    bg = _sub(csld, NS_P, "bg")
    bg_pr = _sub(bg, NS_P, "bgPr")
    _add_solid_fill(bg_pr, "FFFFFF")
    _sub(bg_pr, NS_A, "effectLst")
    sp_tree = _add_empty_sptree(csld)
    _add_notes_placeholders(sp_tree, "", lang)
    _sub(
        root,
        NS_P,
        "clrMap",
        {
            "bg1": "lt1", "tx1": "dk1", "bg2": "lt2", "tx2": "dk2",
            "accent1": "accent1", "accent2": "accent2", "accent3": "accent3",
            "accent4": "accent4", "accent5": "accent5", "accent6": "accent6",
            "hlink": "hlink", "folHlink": "folHlink",
        },
    )
    ns_el = _sub(root, NS_P, "notesStyle")
    lvl1 = _sub(ns_el, NS_A, "lvl1pPr", {"algn": "l"})
    rpr = _sub(lvl1, NS_A, "defRPr", {"sz": "1200"})
    _add_solid_fill(rpr, "000000")
    return _xml_bytes(root)


def _build_notes_slide(notes_text: str, lang: str) -> bytes:
    root = _el(NS_P, "notes")
    csld = _sub(root, NS_P, "cSld")
    sp_tree = _add_empty_sptree(csld)
    _add_notes_placeholders(sp_tree, notes_text, lang)
    ovr = _sub(root, NS_P, "clrMapOvr")
    _sub(ovr, NS_A, "masterClrMapping")
    return _xml_bytes(root)


# ---------------------------------------------------------------------------
# Slide layout engine (strictly non-overlapping EMU boxes)
# ---------------------------------------------------------------------------

def _estimate_lines(text: str, chars_per_line: int) -> int:
    total = 0
    for ln in text.split("\n"):
        total += max(1, (len(ln) + chars_per_line - 1) // max(1, chars_per_line))
    return max(1, total)


def _build_slide(slide: Slide, total_slides: int, lang: str) -> bytes:
    palette = DARK_THEME if slide.dark else LIGHT_THEME
    root = _el(NS_P, "sld")
    csld = _sub(root, NS_P, "cSld")

    # Explicit solid slide background fill
    bg = _sub(csld, NS_P, "bg")
    bg_pr = _sub(bg, NS_P, "bgPr")
    _add_solid_fill(bg_pr, palette["bg"])
    _sub(bg_pr, NS_A, "effectLst")

    sp_tree = _add_empty_sptree(csld)
    next_id = 2

    def _alloc_id() -> int:
        nonlocal next_id
        sid = next_id
        next_id += 1
        return sid

    # Subtle top accent bar across slide edge (never overlaps content below CONTENT_TOP)
    tb_bar = _add_rect_shape(
        sp_tree,
        shape_id=_alloc_id(),
        name="Accent Top Bar",
        x=0,
        y=0,
        cx=SLIDE_W,
        cy=TOP_BAR_H,
        fill_hex=palette["accent"],
        ins_lr=0,
        ins_tb=0,
        autofit=False,
    )
    _add_paragraph(tb_bar, "", lang=lang, size_pt=6.0, color=palette["accent"])

    y = CONTENT_TOP
    has_cards = bool(slide.cards)
    has_tables = bool(slide.tables)
    has_body = bool(slide.paragraphs or slide.bullets)
    is_cover_like = (not has_cards and not has_tables and not slide.bullets and len(slide.paragraphs) <= 1)

    if is_cover_like:
        y = 1_250_000

    # 1. Eyebrow
    if slide.eyebrow:
        eyebrow_h = 340_000
        tb = _add_rect_shape(
            sp_tree,
            shape_id=_alloc_id(),
            name="Eyebrow",
            x=MARGIN_X,
            y=y,
            cx=CONTENT_W,
            cy=eyebrow_h,
            ins_lr=0,
            ins_tb=20_000,
        )
        _add_paragraph(
            tb,
            slide.eyebrow,
            lang=lang,
            size_pt=12.0,
            color=palette["accent"],
            bold=True,
            spacing=140,
            caps="all",
        )
        y += eyebrow_h + 90_000

    # 2. Title
    if slide.title:
        if is_cover_like:
            title_pt = 38.0
            cpl = 34
        elif has_cards and has_tables:
            title_pt = 26.0
            cpl = 52
        else:
            title_pt = 30.0
            cpl = 44
        n_lines = _estimate_lines(slide.title, cpl)
        line_h = int(title_pt * 12_700 * 1.28)
        max_title_h = 2_100_000 if is_cover_like else 1_280_000
        title_h = min(max_title_h, max(540_000, n_lines * line_h + 120_000))
        tb = _add_rect_shape(
            sp_tree,
            shape_id=_alloc_id(),
            name="Title",
            x=MARGIN_X,
            y=y,
            cx=CONTENT_W,
            cy=title_h,
            ins_lr=0,
            ins_tb=20_000,
        )
        for idx_ln, ln in enumerate(slide.title.split("\n")):
            _add_paragraph(
                tb,
                ln,
                lang=lang,
                size_pt=title_pt,
                color=palette["title"],
                bold=True,
                font="Segoe UI",
                space_after_pt=4.0 if idx_ln < len(slide.title.split("\n")) - 1 else 0.0,
            )
        y += title_h + 150_000

    # 3. Allocate remaining height across present body / cards / tables blocks
    avail = max(400_000, MAX_CONTENT_Y - y)
    blocks: list[str] = []
    if has_body:
        blocks.append("body")
    if has_cards:
        blocks.append("cards")
    if has_tables:
        blocks.append("tables")

    # Prefer cards above a trailing lede paragraph when there are no bullets or tables
    if has_cards and has_body and not slide.bullets and not has_tables and len(slide.paragraphs) == 1:
        blocks = ["cards", "body"]

    block_gap = 150_000
    usable = max(300_000, avail - block_gap * max(0, len(blocks) - 1))
    heights: dict[str, int] = {}
    if len(blocks) == 1:
        heights[blocks[0]] = usable
    elif set(blocks) == {"cards", "body"}:
        cards_h = min(int(usable * 0.62), 2_850_000)
        cards_h = max(cards_h, min(usable - 450_000, 1_550_000))
        heights["cards"] = max(400_000, cards_h)
        heights["body"] = max(300_000, usable - heights["cards"])
    elif set(blocks) == {"tables", "body"}:
        body_est = sum(_estimate_lines(p, 78) for p in slide.paragraphs) + sum(
            _estimate_lines(b, 72) for b in slide.bullets
        )
        body_h = min(int(usable * 0.36), max(460_000, body_est * 310_000 + 140_000))
        heights["body"] = body_h
        heights["tables"] = max(400_000, usable - body_h)
    elif set(blocks) == {"cards", "tables"}:
        cards_h = int(usable * 0.42)
        heights["cards"] = cards_h
        heights["tables"] = max(400_000, usable - cards_h)
    elif len(blocks) == 3:
        heights["body"] = int(usable * 0.25)
        heights["cards"] = int(usable * 0.32)
        heights["tables"] = max(400_000, usable - heights["body"] - heights["cards"])

    for b_idx, bname in enumerate(blocks):
        bh = heights[bname]
        if b_idx > 0:
            y += block_gap

        if bname == "body":
            tb = _add_rect_shape(
                sp_tree,
                shape_id=_alloc_id(),
                name="Body",
                x=MARGIN_X,
                y=y,
                cx=CONTENT_W,
                cy=bh,
                ins_lr=0,
                ins_tb=20_000,
            )
            body_pt = 19.0 if is_cover_like else (14.5 if len(blocks) >= 2 else 17.0)
            for p_text in slide.paragraphs:
                for ln in p_text.split("\n"):
                    _add_paragraph(
                        tb,
                        ln,
                        lang=lang,
                        size_pt=body_pt,
                        color=palette["body"],
                        space_after_pt=8.0,
                    )
            for b_text in slide.bullets:
                _add_paragraph(
                    tb,
                    b_text,
                    lang=lang,
                    size_pt=body_pt,
                    color=palette["body"],
                    bullet=True,
                    bullet_color=palette["accent"],
                    space_before_pt=3.0,
                    space_after_pt=5.0,
                )

        elif bname == "cards":
            cards = slide.cards
            n_cards = len(cards)
            cols = n_cards if n_cards <= 4 else (3 if n_cards <= 6 else (4 if n_cards <= 16 else 6))
            nrows = (n_cards + cols - 1) // cols
            gap_x = min(180_000, max(0, (CONTENT_W // cols) // 8)) if cols > 1 else 0
            gap_y = min(160_000, max(0, (bh // 5) // (nrows - 1))) if nrows > 1 else 0
            card_w = max(1, (CONTENT_W - gap_x * (cols - 1)) // cols)
            slot_h = max(2, (bh - gap_y * (nrows - 1)) // nrows)
            accent_h = min(65_000, max(1, slot_h // 10))
            if accent_h >= slot_h:
                accent_h = max(1, slot_h // 4)
            body_h = max(1, slot_h - accent_h)
            card_ins_lr = min(135_000, max(36_000, card_w // 14))
            card_ins_tb = min(95_000, max(12_000, body_h // 10))

            for c_idx, (primary, body) in enumerate(cards):
                row_i = c_idx // cols
                col_i = c_idx % cols
                cx_x = MARGIN_X + col_i * (card_w + gap_x)
                cy_y = y + row_i * (slot_h + gap_y)

                # Accent top bar sitting immediately above card body (non-overlapping)
                bar_tb = _add_rect_shape(
                    sp_tree,
                    shape_id=_alloc_id(),
                    name=f"Card Accent {c_idx + 1}",
                    x=cx_x,
                    y=cy_y,
                    cx=card_w,
                    cy=accent_h,
                    fill_hex=palette["accent"],
                    ins_lr=0,
                    ins_tb=0,
                    autofit=False,
                )
                _add_paragraph(bar_tb, "", lang=lang, size_pt=4.0, color=palette["accent"])

                card_tb = _add_rect_shape(
                    sp_tree,
                    shape_id=_alloc_id(),
                    name=f"Card {c_idx + 1}",
                    x=cx_x,
                    y=cy_y + accent_h,
                    cx=card_w,
                    cy=body_h,
                    fill_hex=palette["card_bg"],
                    border_hex=palette["card_border"],
                    ins_lr=card_ins_lr,
                    ins_tb=card_ins_tb,
                    anchor="t",
                )
                head_pt = 22.0 if len(primary) <= 14 else (16.5 if len(primary) <= 28 else 14.0)
                if slot_h < 450_000:
                    head_pt = min(head_pt, 10.5)
                elif slot_h < 700_000:
                    head_pt = min(head_pt, 14.0)
                if primary:
                    _add_paragraph(
                        card_tb,
                        primary,
                        lang=lang,
                        size_pt=head_pt,
                        color=palette["card_head"],
                        bold=True,
                        font="Segoe UI",
                        space_after_pt=(2.0 if slot_h < 450_000 else 6.0) if body else 0.0,
                    )
                if body:
                    desc_pt = 12.5 if len(body) <= 140 else 10.5
                    if slot_h < 450_000:
                        desc_pt = min(desc_pt, 8.0)
                    elif slot_h < 700_000:
                        desc_pt = min(desc_pt, 10.0)
                    for ln in body.split("\n"):
                        _add_paragraph(
                            card_tb,
                            ln,
                            lang=lang,
                            size_pt=desc_pt,
                            color=palette["card_body"],
                            space_after_pt=1.5 if slot_h < 450_000 else 3.0,
                        )
                elif not primary:
                    _add_paragraph(card_tb, "", lang=lang, size_pt=12.0, color=palette["card_body"])

        elif bname == "tables":
            n_tbl = len(slide.tables)
            tbl_gap = min(120_000, max(0, (bh // 5) // (n_tbl - 1))) if n_tbl > 1 else 0
            each_h = max(1, (bh - tbl_gap * (n_tbl - 1)) // n_tbl)
            for t_idx, tbl in enumerate(slide.tables):
                ty = y + t_idx * (each_h + tbl_gap)
                _add_table_frame(
                    sp_tree,
                    shape_id=_alloc_id(),
                    name=f"Table {t_idx + 1}",
                    rows=tbl.rows,
                    x=MARGIN_X,
                    y=ty,
                    cx=CONTENT_W,
                    cy=each_h,
                    palette=palette,
                    lang=lang,
                    has_header=tbl.has_header,
                )

        y += bh

    # 4. Subtle footer carrying slide number, section, and Tún Origin Notice
    footer_parts = [f"{slide.index} / {total_slides}"]
    if slide.section:
        footer_parts.append(slide.section)
    footer_parts.append(ORIGIN_NOTICE)
    footer_tb = _add_rect_shape(
        sp_tree,
        shape_id=_alloc_id(),
        name="Footer",
        x=MARGIN_X,
        y=FOOTER_Y,
        cx=CONTENT_W,
        cy=FOOTER_H,
        ins_lr=0,
        ins_tb=20_000,
        anchor="b",
    )
    _add_paragraph(
        footer_tb,
        "  ·  ".join(footer_parts),
        lang=lang,
        size_pt=10.0,
        color=palette["footer"],
    )

    ovr = _sub(root, NS_P, "clrMapOvr")
    _sub(ovr, NS_A, "masterClrMapping")
    return _xml_bytes(root)


# ---------------------------------------------------------------------------
# Package writer & high-level API
# ---------------------------------------------------------------------------

def _validate_out_path(out: pathlib.Path | str) -> pathlib.Path:
    raw = str(out).strip()
    if not raw:
        tun_core.die("output path cannot be empty — pass --out <deck.pptx>")
    p = pathlib.Path(raw)
    if p.suffix.lower() != ".pptx":
        tun_core.die(
            f"{p}: output path must end in .pptx (got {p.suffix or 'no extension'})"
        )
    return p


def write_pptx(
    deck: Deck,
    out: pathlib.Path | str,
    *,
    include_provenance_notes: bool = True,
) -> pathlib.Path:
    """Write a structured `Deck` to a genuine editable 16:9 OOXML `.pptx` file."""
    out_path = _validate_out_path(out)
    if not deck.slides:
        tun_core.die("cannot write .pptx with zero slides")

    zip_dt, iso_time = _deterministic_stamps()
    lang = _ooxml_lang(deck.lang)
    num_slides = len(deck.slides)

    parts: dict[str, bytes] = {
        "[Content_Types].xml": _build_content_types(num_slides),
        "_rels/.rels": _build_rels([
            ("rId1", REL_OFFICE_DOC, "ppt/presentation.xml"),
            ("rId2", REL_CORE_PROPS, "docProps/core.xml"),
            ("rId3", REL_EXT_PROPS, "docProps/app.xml"),
        ]),
        "docProps/core.xml": _build_core_props(deck.title, iso_time),
        "docProps/app.xml": _build_app_props(num_slides),
        "ppt/presentation.xml": _build_presentation(num_slides, lang),
        "ppt/_rels/presentation.xml.rels": _build_rels(
            [
                ("rId1", REL_SLIDE_MASTER, "slideMasters/slideMaster1.xml"),
                ("rId2", REL_NOTES_MASTER, "notesMasters/notesMaster1.xml"),
                ("rId3", REL_THEME, "theme/theme1.xml"),
                ("rId4", REL_TABLE_STYLES, "tableStyles.xml"),
            ]
            + [
                (f"rId{4 + i}", REL_SLIDE, f"slides/slide{i}.xml")
                for i in range(1, num_slides + 1)
            ]
        ),
        "ppt/theme/theme1.xml": _build_theme(),
        "ppt/tableStyles.xml": _build_table_styles(),
        "ppt/slideMasters/slideMaster1.xml": _build_slide_master(lang),
        "ppt/slideMasters/_rels/slideMaster1.xml.rels": _build_rels([
            ("rId1", REL_SLIDE_LAYOUT, "../slideLayouts/slideLayout1.xml"),
            ("rId2", REL_THEME, "../theme/theme1.xml"),
        ]),
        "ppt/slideLayouts/slideLayout1.xml": _build_slide_layout(),
        "ppt/slideLayouts/_rels/slideLayout1.xml.rels": _build_rels([
            ("rId1", REL_SLIDE_MASTER, "../slideMasters/slideMaster1.xml"),
        ]),
        "ppt/notesMasters/notesMaster1.xml": _build_notes_master(lang),
        "ppt/notesMasters/_rels/notesMaster1.xml.rels": _build_rels([
            ("rId1", REL_THEME, "../theme/theme1.xml"),
        ]),
    }

    for i, slide in enumerate(deck.slides, start=1):
        parts[f"ppt/slides/slide{i}.xml"] = _build_slide(slide, num_slides, lang)
        parts[f"ppt/slides/_rels/slide{i}.xml.rels"] = _build_rels([
            ("rId1", REL_SLIDE_LAYOUT, "../slideLayouts/slideLayout1.xml"),
            ("rId2", REL_NOTES_SLIDE, f"../notesSlides/notesSlide{i}.xml"),
        ])

        note_blocks: list[str] = []
        if slide.notes:
            note_blocks.append(slide.notes)
        if i == 1 and include_provenance_notes and deck.provenance_raw:
            note_blocks.append(deck.provenance_raw)
        notes_text = "\n\n".join(note_blocks)

        parts[f"ppt/notesSlides/notesSlide{i}.xml"] = _build_notes_slide(notes_text, lang)
        parts[f"ppt/notesSlides/_rels/notesSlide{i}.xml.rels"] = _build_rels([
            ("rId1", REL_NOTES_MASTER, "../notesMasters/notesMaster1.xml"),
            ("rId2", REL_SLIDE, f"../slides/slide{i}.xml"),
        ])

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name in sorted(parts):
            info = zipfile.ZipInfo(filename=name, date_time=zip_dt)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, parts[name])

    return out_path


def export_html_to_pptx(
    html_path: pathlib.Path | str,
    out_path: pathlib.Path | str,
    *,
    title: str | None = None,
    include_provenance_notes: bool = True,
) -> pathlib.Path:
    """Read a Tún HTML slide deck from disk and write an editable `.pptx` presentation."""
    src = pathlib.Path(html_path)
    out = _validate_out_path(out_path)
    if not src.exists() or not src.is_file():
        tun_core.die(
            f"{src}: input file not found — pass an existing Tún HTML slide deck"
        )
    try:
        html_text = src.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        tun_core.die(f"{src}: could not read UTF-8 HTML ({exc})")

    deck = parse_deck_html(html_text, source_name=src.name)
    if title is not None and title.strip():
        deck.title = _clean_text(title)
    return write_pptx(deck, out, include_provenance_notes=include_provenance_notes)


def main(argv: list[str] | None = None, *, prog: str | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog=prog,
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("input", type=pathlib.Path, help="Tún HTML slide deck (.html)")
    ap.add_argument("--out", required=True, type=pathlib.Path, help="output .pptx path")
    ap.add_argument("--title", default=None, help="override presentation title")
    ap.add_argument(
        "--no-provenance-notes",
        action="store_true",
        help="do not copy the HTML PROVENANCE block into Slide 1 speaker notes",
    )
    args = ap.parse_args(argv)

    written = export_html_to_pptx(
        args.input,
        args.out,
        title=args.title,
        include_provenance_notes=not args.no_provenance_notes,
    )
    with zipfile.ZipFile(written) as zf:
        slide_count = sum(
            1 for n in zf.namelist() if n.startswith("ppt/slides/slide") and n.endswith(".xml")
        )
    print(f"exported {written}  ({written.stat().st_size / 1024:.1f} KB, {slide_count} slides)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
