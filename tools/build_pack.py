#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
build_pack.py — a multi-sheet printable A4 briefing pack, built from one JSON spec.

One cover and contents sheet followed by 2..8 one-pager briefing sheets, sharing one
provenance block and printed as a single document. Each sheet is either CSV-backed
(computed sums, period-over-period delta, top bars, and auto-generated movers) or
structured inline (KPI cards, optional bars, and highlights).

    python3 tools/build_pack.py \\
      --spec examples/61-print-pack/pakke.json \\
      --out examples/61-print-pack/ledelsespack.html

Every sheet is measured in Chromium print media by tools/verify_print.py: each sheet
must fit inside one A4 box (794 x 1123 px) and the resulting PDF must carry the exact
page count (cover + briefing sheets) with zero overflow onto an extra page.
"""
from __future__ import annotations

import argparse
import csv
import html
import json
import math
import pathlib
import re
import sys
from typing import Any

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import build_stamp  # noqa: E402
import i18n  # noqa: E402
import tun_brand  # noqa: E402
import tun_core  # noqa: E402
import tun_page  # noqa: E402
import tun_tokens  # noqa: E402
from tun_core import NOT_STATED, die  # noqa: E402

TEMPLATE = ROOT / "templates" / "pack.html"
STRINGS = "pack"
MIN_SHEETS = 2
MAX_SHEETS = 8
MIN_KPIS = 1
MAX_KPIS = 4
MAX_BARS = 6
MAX_HIGHLIGHTS = 4
DEFAULT_TOP = 5
MOVED_FLOOR = 1.0
MAX_BYTES = 4 * 1024 * 1024
VALID_KINDS = frozenset({"", "up", "down", "neutral"})


def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _comment_safe(value: Any) -> str:
    """Neutralise newlines, HTML comment terminators (--), and angle brackets in comments."""
    text = re.sub(r"[\r\n]+", " ", str(value)).strip()
    text = text.replace("<", "&lt;").replace(">", "&gt;")
    while "--" in text:
        text = text.replace("--", "\u2014")
    return text


def _is_finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _opt_str(mapping: dict[str, Any], key: str, ctx: str, default: str = "") -> str:
    val = mapping.get(key)
    if val is None:
        return default
    if not isinstance(val, str):
        die(f"{ctx}: {key!r} must be a string")
    stripped = val.strip()
    return stripped if stripped else default


def fmt(value: float, lang: str, unit: str = "") -> str:
    if not math.isfinite(value):
        die(f"cannot format non-finite number {value!r}")
    rounded = round(value)
    sign = "\u2212" if rounded < 0 else ""
    num_str = sign + f"{abs(rounded):,}".replace(",", "\u00a0" if lang == "nb" else ",")
    return f"{num_str}\u00a0{unit}" if unit else num_str


def fmt_number(value: int | float, lang: str, unit: str = "") -> str:
    """Format a finite int or float preserving non-integer decimals and typographic minus."""
    num = float(value)
    if not math.isfinite(num):
        die(f"cannot format non-finite number {value!r}")
    if num == 0.0:
        return f"0\u00a0{unit}" if unit else "0"
    neg = num < 0
    mag = abs(num)
    thou = "\u00a0" if lang == "nb" else ","
    dec = "," if lang == "nb" else "."
    if isinstance(value, int) or mag.is_integer():
        body = f"{int(round(mag)):,}".replace(",", thou)
    else:
        raw = f"{mag:.12f}".rstrip("0").rstrip(".") if 1e-9 <= mag < 1e15 else f"{mag:g}"
        if "." in raw:
            int_part, frac_part = raw.split(".", 1)
            grouped_int = f"{int(int_part):,}".replace(",", thou) if int_part.isdigit() else int_part
            body = f"{grouped_int}{dec}{frac_part}"
        else:
            body = f"{int(raw):,}".replace(",", thou) if raw.isdigit() else raw
    sign = "\u2212" if neg else ""
    return f"{sign}{body}\u00a0{unit}" if unit else f"{sign}{body}"


def fmt_pct(value: float, lang: str, *, arrow: bool = True) -> str:
    if not math.isfinite(value):
        die(f"cannot format non-finite percentage {value!r}")
    dec = "," if lang == "nb" else "."
    mag = f"{abs(value):.1f}".replace(".", dec)
    if value > 0:
        prefix = "\u25b2 +" if arrow else "+"
    elif value < 0:
        prefix = "\u25bc \u2212" if arrow else "\u2212"
    else:
        prefix = "\u25cf " if arrow else ""
    return f"{prefix}{mag}\u00a0%"


def _resolve_csv(spec_dir: pathlib.Path, rel: Any, sheet_label: str) -> pathlib.Path:
    if not isinstance(rel, str) or not rel.strip():
        die(f"{sheet_label}: 'data' must be a non-empty relative path")
    raw = pathlib.Path(rel)
    win_raw = pathlib.PureWindowsPath(rel)
    if raw.is_absolute() or raw.anchor or win_raw.anchor or win_raw.drive:
        die(f"{sheet_label}: 'data' path {rel!r} must be relative to the spec directory")
    candidate = (spec_dir / raw).resolve()
    if not candidate.is_relative_to(spec_dir):
        die(f"{sheet_label}: 'data' path {rel!r} escapes the spec directory")
    if not candidate.is_file():
        die(f"{sheet_label}: data file {rel!r} not found next to spec")
    return candidate


def _parse_highlights(raw_items: Any, sheet_label: str, field_name: str) -> list[tuple[str, str]]:
    if raw_items is None:
        return []
    if not isinstance(raw_items, list):
        die(f"{sheet_label}: {field_name!r} must be a list")
    if len(raw_items) > MAX_HIGHLIGHTS:
        die(f"{sheet_label}: {len(raw_items)} {field_name} exceeds the {MAX_HIGHLIGHTS}-bullet A4 cap")
    out: list[tuple[str, str]] = []
    for idx, item in enumerate(raw_items, 1):
        if isinstance(item, str):
            text, kind = item.strip(), ""
        elif isinstance(item, dict):
            item_ctx = f"{sheet_label}: {field_name}[{idx}]"
            text = _opt_str(item, "text", item_ctx)
            kind = _opt_str(item, "kind", item_ctx).lower()
        else:
            die(f"{sheet_label}: {field_name}[{idx}] must be a string or object")
        if not text:
            die(f"{sheet_label}: {field_name}[{idx}] has empty text")
        if kind not in VALID_KINDS:
            die(f"{sheet_label}: {field_name}[{idx}] has unknown kind {kind!r} (use up, down, or neutral)")
        out.append((text, kind))
    return out


def _build_csv_sheet(
    sheet: dict[str, Any],
    idx: int,
    spec_dir: pathlib.Path,
    t: dict[str, str],
    lang: str,
) -> tuple[dict[str, Any], pathlib.Path, str]:
    label = f"sheet {idx} ({sheet['title']})"
    csv_path = _resolve_csv(spec_dir, sheet.get("data"), label)

    for key in ("dimension", "measure", "period_col"):
        val = sheet.get(key)
        if not isinstance(val, str) or not val.strip():
            die(f"{label}: CSV-backed sheet requires a non-empty {key!r} column name")
    dim = sheet["dimension"].strip()
    measure = sheet["measure"].strip()
    period_col = sheet["period_col"].strip()
    unit = _opt_str(sheet, "unit", label)

    top_raw = sheet.get("top", DEFAULT_TOP)
    if isinstance(top_raw, bool) or not isinstance(top_raw, int) or not (1 <= top_raw <= MAX_BARS):
        die(f"{label}: 'top' must be an integer between 1 and {MAX_BARS}, got {top_raw!r}")
    top = top_raw

    if csv_path.suffix.lower() in (*tun_core.TEXT_SUFFIXES, ".json"):
        try:
            if b"\x00" in csv_path.read_bytes():
                die(f"{label}: {csv_path.name} contains NUL bytes and cannot be read as text")
        except OSError as exc:
            die(f"{label}: could not read {csv_path.name} ({exc})")

    try:
        rows = tun_core.read_rows(csv_path)
    except (OSError, UnicodeDecodeError, csv.Error, json.JSONDecodeError) as exc:
        die(f"{label}: could not read {csv_path.name} ({exc})")
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        die(f"{label}: {csv_path.name} must contain a table of row objects")
    if not rows:
        die(f"{label}: {csv_path.name} contained zero rows")
    cols = tun_core.columns(rows)
    col_names = ", ".join(str(c) for c in cols if c is not None)
    for key, col in (("dimension", dim), ("measure", measure), ("period_col", period_col)):
        if col not in cols:
            die(f"{label}: {key} {col!r} is not in {csv_path.name} ({col_names})")

    # Validate finite non-negative numbers in the measure column across ALL periods and group by (period, dimension).
    per_period: dict[str, dict[str, float]] = {}
    period_non_empty: dict[str, int] = {}
    for row_i, row in enumerate(rows, 2):
        pkey = str(row.get(period_col, "") or "").strip()
        if not pkey:
            continue
        raw_val = row.get(measure)
        has_val = False
        if raw_val in (None, "") or (isinstance(raw_val, str) and not raw_val.strip()):
            num_val = 0.0
        else:
            parsed = tun_core.to_number(raw_val)
            if parsed is None or not _is_finite_number(parsed):
                die(f"{label}: row {row_i} in {csv_path.name} has non-finite {measure!r} value {raw_val!r}")
            num_val = float(parsed)
            if num_val < 0:
                die(f"{label}: row {row_i} in {csv_path.name} has negative {measure!r} value {raw_val!r}; negative values are not supported")
            has_val = True
        cat = str(row.get(dim, "") or "").strip()
        if not cat:
            continue
        if has_val:
            period_non_empty[pkey] = period_non_empty.get(pkey, 0) + 1
        bucket = per_period.setdefault(pkey, {})
        bucket[cat] = bucket.get(cat, 0.0) + num_val
        if not math.isfinite(bucket[cat]):
            die(f"{label}: sum for {cat!r} in period {pkey!r} overflowed to a non-finite value")

    if not per_period:
        die(f"{label}: {period_col!r} is empty in every row of {csv_path.name}")
    for pkey, bucket in per_period.items():
        if any(v < 0 for v in bucket.values()):
            die(f"{label}: negative values in {measure!r} (period {pkey!r}) are not supported")

    periods = sorted(per_period)
    latest_key = periods[-1]
    before_key = periods[-2] if len(periods) > 1 else None
    latest = per_period[latest_key]
    before = per_period.get(before_key, {}) if before_key else None

    if not latest or period_non_empty.get(latest_key, 0) == 0:
        die(f"{label}: {measure!r} has no values in the latest period {latest_key!r}")
    total = sum(latest.values())
    if not math.isfinite(total):
        die(f"{label}: total {measure!r} in latest period {latest_key!r} is non-finite")
    if total == 0.0:
        die(f"{label}: total {measure!r} in latest period {latest_key!r} is zero; nothing to chart")

    count = len(latest)
    ranked = sorted(latest.items(), key=lambda kv: (-kv[1], kv[0]))
    biggest_name, biggest_val = ranked[0]
    share = 100.0 * biggest_val / total if total else 0.0

    prev_total = sum(before.values()) if before else None
    if prev_total is not None and not math.isfinite(prev_total):
        die(f"{label}: total {measure!r} in prior period {before_key!r} is non-finite")
    change: float | None = None
    if prev_total:
        raw_change = 100.0 * (total - prev_total) / prev_total
        if math.isfinite(raw_change):
            change = raw_change
            change_val = fmt_pct(change, lang, arrow=True)
            change_note = i18n.fill(t["vs_previous"], period=before_key)
            change_kind = "up" if change > 0 else ("down" if change < 0 else "neutral")
        else:
            change_val = "\u2014"
            change_note = t["change_none"]
            change_kind = "neutral"
    else:
        change_val = "\u2014"
        change_note = t["change_none"]
        change_kind = "neutral"

    kpis = [
        {"label": i18n.fill(t["kpi_total"], measure=measure), "value": fmt(total, lang, unit),
         "delta": i18n.fill(t["kpi_period"], period=latest_key), "kind": "neutral", "value_kind": ""},
        {"label": t["kpi_change"], "value": change_val, "delta": change_note,
         "kind": "neutral", "value_kind": change_kind},
        {"label": t["kpi_categories"], "value": str(count),
         "delta": i18n.fill(t["across_periods"], n=len(periods)), "kind": "neutral", "value_kind": ""},
        {"label": t["kpi_largest"], "value": biggest_name,
         "delta": i18n.fill(t["largest_share"], share=f"{share:.0f}\u00a0%"), "kind": "neutral", "value_kind": ""},
    ]

    bars = [
        {"label": name, "value": val, "display": fmt(val, lang, unit)}
        for name, val in ranked[:top]
    ]

    explicit_notes = sheet.get("notes") if "notes" in sheet else sheet.get("highlights")
    if explicit_notes is not None:
        highlights = _parse_highlights(explicit_notes, label, "notes")
        highlights_title = _opt_str(sheet, "highlights_title", label, t["highlights_title"])
    else:
        highlights_title = _opt_str(sheet, "highlights_title", label, t["moved_title"])
        if not before:
            highlights = [(t["moved_missing"], "neutral")]
        else:
            moves = []
            for name, after in latest.items():
                was = before.get(name)
                if not was or not math.isfinite(was) or not math.isfinite(after):
                    continue
                delta_pct = 100.0 * (after - was) / was
                if not math.isfinite(delta_pct) or abs(delta_pct) < MOVED_FLOOR:
                    continue
                moves.append((abs(delta_pct), name, was, after, delta_pct))
            if not moves:
                highlights = [(t["moved_none"], "neutral")]
            else:
                moves.sort(key=lambda item: (-item[0], item[1]))
                highlights = [
                    (i18n.fill(
                        t["moved_line"],
                        name=name,
                        before=fmt(was, lang, unit),
                        after=fmt(after, lang, unit),
                        pct=fmt_pct(delta_pct, lang, arrow=True),
                    ), "up" if delta_pct > 0 else "down")
                    for _, name, was, after, delta_pct in moves[:MAX_HIGHLIGHTS]
                ]

    standfirst = _opt_str(sheet, "standfirst", label) or i18n.fill(
        t["csv_standfirst"], period=latest_key, shown=min(top, count), total=count
    )
    chart_title = _opt_str(sheet, "chart_title", label) or i18n.fill(
        t["csv_chart_title"], dimension=dim, period=latest_key
    )
    sheet_source = _opt_str(sheet, "source", label) or i18n.fill(
        t["csv_source"],
        file=csv_path.name,
        rows=i18n.group_int(len(rows), lang),
        cols=len(cols),
    )
    headline = _opt_str(sheet, "headline", label)
    if not headline:
        headline = f"{fmt(total, lang, unit)} ({fmt_pct(change, lang, arrow=False)})" if change is not None else fmt(total, lang, unit)

    built_sheet = {
        "eyebrow": _opt_str(sheet, "eyebrow", label, i18n.fill(t["sheet_num"], n=idx)),
        "title": sheet["title"].strip(),
        "standfirst": standfirst,
        "kpis": kpis,
        "chart_title": chart_title,
        "bars": bars,
        "bar_max": None,
        "highlights_title": highlights_title,
        "highlights": highlights,
        "source": sheet_source,
        "headline": headline,
    }
    return built_sheet, csv_path, latest_key


def _build_inline_sheet(
    sheet: dict[str, Any],
    idx: int,
    pack_source: str,
    t: dict[str, str],
    lang: str,
) -> dict[str, Any]:
    label = f"sheet {idx} ({sheet['title']})"
    unit = _opt_str(sheet, "unit", label)

    raw_kpis = sheet.get("kpis")
    if not isinstance(raw_kpis, list) or not (MIN_KPIS <= len(raw_kpis) <= MAX_KPIS):
        die(f"{label}: inline sheet requires between {MIN_KPIS} and {MAX_KPIS} 'kpis'")
    kpis: list[dict[str, str]] = []
    for k_i, k in enumerate(raw_kpis, 1):
        if not isinstance(k, dict):
            die(f"{label}: kpis[{k_i}] must be an object")
        kctx = f"{label}: kpis[{k_i}]"
        klabel = _opt_str(k, "label", kctx)
        if not klabel:
            die(f"{kctx} requires a non-empty 'label'")
        raw_val = k.get("value")
        if isinstance(raw_val, bool) or not isinstance(raw_val, (str, int, float)):
            die(f"{kctx} 'value' must be a non-empty string or finite number")
        if isinstance(raw_val, (int, float)):
            if not math.isfinite(float(raw_val)):
                die(f"{kctx} has non-finite numeric value")
            kval = fmt_number(raw_val, lang, unit)
        else:
            kval = raw_val.strip()
            if not kval:
                die(f"{kctx} requires a non-empty 'value'")
        kdelta = _opt_str(k, "delta", kctx)
        kkind = _opt_str(k, "kind", kctx).lower()
        kvkind = _opt_str(k, "value_kind", kctx).lower()
        if kkind not in VALID_KINDS or kvkind not in VALID_KINDS:
            die(f"{kctx} has unknown kind (use up, down, or neutral)")
        kpis.append({"label": klabel, "value": kval, "delta": kdelta, "kind": kkind, "value_kind": kvkind})

    raw_bars = sheet.get("bars")
    if raw_bars is None:
        raw_bars = []
    if not isinstance(raw_bars, list):
        die(f"{label}: 'bars' must be a list")
    if len(raw_bars) > MAX_BARS:
        die(f"{label}: {len(raw_bars)} bars exceeds the {MAX_BARS}-bar A4 cap")
    bars: list[dict[str, Any]] = []
    for b_i, b in enumerate(raw_bars, 1):
        if not isinstance(b, dict):
            die(f"{label}: bars[{b_i}] must be an object")
        bctx = f"{label}: bars[{b_i}]"
        blabel = _opt_str(b, "label", bctx)
        bval = b.get("value")
        if not blabel:
            die(f"{bctx} requires a non-empty 'label'")
        if not _is_finite_number(bval) or float(bval) < 0:
            die(f"{bctx} requires a finite non-negative numeric 'value'")
        bdisp = _opt_str(b, "display", bctx) or fmt_number(bval, lang, unit)
        bars.append({"label": blabel, "value": float(bval), "display": bdisp})

    bar_max_raw = sheet.get("bar_max")
    bar_max: float | None = None
    if bar_max_raw is not None:
        if not _is_finite_number(bar_max_raw) or float(bar_max_raw) <= 0:
            die(f"{label}: 'bar_max' must be a positive finite number")
        bar_max = float(bar_max_raw)
        if bars and max(b["value"] for b in bars) > bar_max:
            die(f"{label}: 'bar_max' ({bar_max:g}) is smaller than the largest bar value")

    highlights = _parse_highlights(sheet.get("highlights"), label, "highlights")
    standfirst = _opt_str(sheet, "standfirst", label)
    chart_title = _opt_str(sheet, "chart_title", label, t["default_chart_title"])
    highlights_title = _opt_str(sheet, "highlights_title", label, t["highlights_title"])
    effective_src = _opt_str(sheet, "source", label) or pack_source
    sheet_source = (
        effective_src if effective_src.lower().startswith(("kilde:", "source:"))
        else i18n.fill(t["inline_source"], source=effective_src)
    )
    headline = _opt_str(sheet, "headline", label) or kpis[0]["value"]

    return {
        "eyebrow": _opt_str(sheet, "eyebrow", label, i18n.fill(t["sheet_num"], n=idx)),
        "title": sheet["title"].strip(),
        "standfirst": standfirst,
        "kpis": kpis,
        "chart_title": chart_title,
        "bars": bars,
        "bar_max": bar_max,
        "highlights_title": highlights_title,
        "highlights": highlights,
        "source": sheet_source,
        "headline": headline,
    }


def _render_toc(sheets: list[dict[str, Any]], t: dict[str, str]) -> str:
    rows: list[str] = []
    for idx, sh in enumerate(sheets, 1):
        page_num = idx + 1
        rows.append(
            "        <li>"
            f'<a class="toc-link" href="#sheet-{page_num}">'
            f'<span class="toc-num">{idx:02d}</span>'
            '<span class="toc-main">'
            f'<span class="toc-title">{_esc(sh["title"])}</span>'
            f'<span class="toc-meta">{_esc(sh["eyebrow"])}</span>'
            "</span>"
            f'<span class="toc-metric">{_esc(sh["headline"])}</span>'
            f'<span class="toc-page">{_esc(i18n.fill(t["toc_page"], n=page_num))}</span>'
            "</a>"
            "</li>"
        )
    return "\n".join(rows)


def _render_brief_sheet(
    sh: dict[str, Any],
    page_num: int,
    total_pages: int,
    pack_title: str,
    built_stamp: str,
    t: dict[str, str],
) -> str:
    page_ind = i18n.fill(t["page_of"], page=page_num, total=total_pages)
    standfirst_html = f'<p class="standfirst">{_esc(sh["standfirst"])}</p>' if sh["standfirst"] else ""

    kpi_parts: list[str] = []
    for k in sh["kpis"]:
        vcls = f' {k["value_kind"]}' if k.get("value_kind") in ("up", "down") else ""
        dcls = f' {k["kind"]}' if k.get("kind") in ("up", "down") else ""
        delta_html = f'<p class="delta{dcls}">{_esc(k["delta"])}</p>' if k["delta"] else ""
        kpi_parts.append(
            '      <div class="kpi">'
            f'<p class="label">{_esc(k["label"])}</p>'
            f'<p class="value{vcls}">{_esc(k["value"])}</p>'
            f"{delta_html}</div>"
        )
    kpi_cols = len(sh["kpis"])
    kpis_block = (
        f'    <section class="kpis" style="--kpi-cols:{kpi_cols}" aria-label="{_esc(t["aria_kpis"])}">\n'
        + "\n".join(kpi_parts)
        + "\n    </section>"
    )

    chart_block = ""
    if sh["bars"]:
        scale_max = sh["bar_max"] if sh.get("bar_max") else (max((b["value"] for b in sh["bars"]), default=0.0) or 1.0)
        bar_parts = []
        for b in sh["bars"]:
            pct_w = max(0.0, min(100.0, 100.0 * b["value"] / scale_max))
            bar_parts.append(
                '        <div class="bar-row">'
                f'<span class="bar-name">{_esc(b["label"])}</span>'
                '<span class="bar-track">'
                f'<span class="bar-fill" style="width:{pct_w:.1f}%"></span>'
                "</span>"
                f'<span class="bar-value">{_esc(b["display"])}</span>'
                "</div>"
            )
        chart_block = (
            f'\n    <section class="brief-section chart" aria-label="{_esc(t["aria_chart"])}">\n'
            f'      <h3>{_esc(sh["chart_title"])}</h3>\n'
            '      <div class="bars">\n'
            + "\n".join(bar_parts)
            + "\n      </div>\n    </section>"
        )

    highlights_block = ""
    if sh["highlights"]:
        li_parts = []
        for text, kind in sh["highlights"]:
            cls_attr = f' class="{kind}"' if kind in ("up", "down") else ""
            li_parts.append(f"        <li{cls_attr}>{_esc(text)}</li>")
        highlights_block = (
            f'\n    <section class="brief-section highlights-section" aria-label="{_esc(t["aria_highlights"])}">\n'
            f'      <h3>{_esc(sh["highlights_title"])}</h3>\n'
            '      <ul class="highlights">\n'
            + "\n".join(li_parts)
            + "\n      </ul>\n    </section>"
        )

    return (
        f'  <article class="sheet brief" id="sheet-{page_num}" aria-label="{_esc(sh["title"])}">\n'
        '    <div class="sheet-top">\n'
        f'      <span class="sheet-eyebrow">{_esc(sh["eyebrow"])}</span>\n'
        '      <div class="sheet-meta-right">\n'
        f'        <span>{_esc(pack_title)}</span>\n'
        f'        <span class="sheet-page-top">{_esc(page_ind)}</span>\n'
        "      </div>\n"
        "    </div>\n"
        '    <header class="brief-head">\n'
        f'      <h2>{_esc(sh["title"])}</h2>\n'
        f"      {standfirst_html}\n"
        "    </header>\n"
        f"{kpis_block}"
        f"{chart_block}"
        f"{highlights_block}\n"
        '    <footer class="sheet-foot">\n'
        '      <div class="sheet-foot-left">\n'
        f'        <p>{_esc(sh["source"])}</p>\n'
        f'        <p>{_esc(built_stamp)} \u00b7 T\u00fan \u2014 tun.community</p>\n'
        "      </div>\n"
        f'      <span class="sheet-foot-page">{_esc(page_ind)}</span>\n'
        "    </footer>\n"
        "  </article>"
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--spec", type=pathlib.Path, required=True, help="JSON briefing pack specification")
    ap.add_argument("--out", type=pathlib.Path, required=True, help="output self-contained HTML file")
    ap.add_argument("--title", default="", help="override pack title from spec")
    ap.add_argument("--source", default="", help="override shared source description from spec")
    ap.add_argument("--requested-by", default="", help="override requester role from spec")
    i18n.add_lang_argument(ap)
    tun_brand.add_arguments(ap)
    args = ap.parse_args(argv)

    t = i18n.load(STRINGS, args.lang)
    if not args.spec.is_file():
        die(f"spec file not found: {args.spec}")
    if not TEMPLATE.is_file():
        die(f"template missing: {TEMPLATE}")

    try:
        spec = json.loads(args.spec.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        die(f"{args.spec.name}: invalid JSON spec ({exc})")
    if not isinstance(spec, dict):
        die(f"{args.spec.name}: top-level JSON value must be an object")

    if "title" in spec and not isinstance(spec["title"], str):
        die(f"{args.spec.name}: pack 'title' must be a string")
    title = (args.title or spec.get("title", "")).strip()
    if not title:
        die(f"{args.spec.name}: pack requires a non-empty 'title'")

    raw_sheets = spec.get("sheets")
    if not isinstance(raw_sheets, list):
        die(f"{args.spec.name}: 'sheets' must be a JSON array")
    if not (MIN_SHEETS <= len(raw_sheets) <= MAX_SHEETS):
        die(
            f"{args.spec.name}: briefing pack must contain between {MIN_SHEETS} and {MAX_SHEETS} sheets "
            f"(got {len(raw_sheets)}). Past {MAX_SHEETS} sheets it is a book, not a briefing pack."
        )

    spec_dir = args.spec.resolve().parent
    spec_source = _opt_str(spec, "source", args.spec.name)
    spec_requested = _opt_str(spec, "requested_by", args.spec.name)
    spec_source_override = (args.source or spec_source).strip()
    requested_by = (args.requested_by or spec_requested).strip() or NOT_STATED
    subtitle = _opt_str(spec, "subtitle", args.spec.name)
    summary = _opt_str(spec, "summary", args.spec.name)
    spec_period = _opt_str(spec, "period", args.spec.name)

    built_sheets: list[dict[str, Any]] = []
    input_files: list[pathlib.Path] = [args.spec.resolve()]
    csv_names: list[str] = []
    csv_periods: list[str] = []

    for idx, raw_sheet in enumerate(raw_sheets, 1):
        if not isinstance(raw_sheet, dict):
            die(f"{args.spec.name}: sheets[{idx}] must be an object")
        raw_stitle = raw_sheet.get("title")
        if not isinstance(raw_stitle, str) or not raw_stitle.strip():
            die(f"{args.spec.name}: sheets[{idx}] requires a non-empty string 'title'")
        if "data" in raw_sheet:
            sh, csv_path, latest_p = _build_csv_sheet(raw_sheet, idx, spec_dir, t, args.lang)
            built_sheets.append(sh)
            input_files.append(csv_path)
            if csv_path.name not in csv_names:
                csv_names.append(csv_path.name)
            csv_periods.append(latest_p)
        else:
            fallback_src = spec_source_override or args.spec.name
            sh = _build_inline_sheet(raw_sheet, idx, fallback_src, t, args.lang)
            built_sheets.append(sh)

    source_desc = spec_source_override or ", ".join([args.spec.name, *csv_names])
    period_label = spec_period or (max(csv_periods) if csv_periods else NOT_STATED)

    built_ts = build_stamp.naive()
    newest_input = max(input_files, key=lambda p: p.stat().st_mtime)
    extract_ts = build_stamp.from_mtime(newest_input, "%Y-%m-%d %H:%M", aware=False)

    _, palette_src = tun_tokens.palette_path()
    palette_label = tun_tokens.provenance_label(palette_src)

    sheet_count = len(built_sheets)
    total_pages = sheet_count + 1
    built_line = i18n.fill(t["built_stamp"], built=built_ts)

    subtitle_html = f'<p class="standfirst">{_esc(subtitle)}</p>' if subtitle else ""
    period_badge_html = f'<p class="period-badge">{_esc(period_label)}</p>' if period_label and period_label != NOT_STATED else ""
    summary_html = (
        '    <section class="summary-box" aria-label="' + _esc(t["summary_heading"]) + '">\n'
        f'      <h2>{_esc(t["summary_heading"])}</h2>\n'
        f'      <p>{_esc(summary)}</p>\n'
        "    </section>"
        if summary else ""
    )

    toc_html = _render_toc(built_sheets, t)
    brief_html = "\n\n".join(
        _render_brief_sheet(sh, idx + 1, total_pages, title, built_line, t)
        for idx, sh in enumerate(built_sheets, 1)
    )

    template_text, token_css = tun_page.prepare_template(TEMPLATE, args, t, auto_dark=True)
    page = tun_core.fill_template(template_text, {
        "TOKEN_CSS": token_css,
        "TITLE": _esc(title),
        "TITLE_COMMENT": _comment_safe(title),
        "SOURCE_COMMENT": _comment_safe(source_desc),
        "EXTRACT_TIMESTAMP": extract_ts,
        "BUILD_TIMESTAMP": built_ts,
        "REQUESTED_BY_COMMENT": _comment_safe(requested_by),
        "PERIOD_COMMENT": _comment_safe(period_label),
        "SHEET_COUNT": str(sheet_count),
        "PAGE_COUNT": str(total_pages),
        "PALETTE_COMMENT": _comment_safe(palette_label),
        "COVER_DENSE_CLASS": " dense" if sheet_count >= 7 else "",
        "SUBTITLE_HTML": subtitle_html,
        "PERIOD_BADGE_HTML": period_badge_html,
        "SUMMARY_HTML": summary_html,
        "TOC_ITEMS": toc_html,
        "PERIOD_HTML": _esc(period_label),
        "PAGES_VALUE": _esc(i18n.fill(t["pages_value"], pages=total_pages, sheets=sheet_count)),
        "SOURCE_HTML": _esc(source_desc),
        "REQUESTED_BY_HTML": _esc(requested_by),
        "COVER_PAGE_INDICATOR": _esc(i18n.fill(t["page_of"], page=1, total=total_pages)),
        "BRIEF_SHEETS": brief_html,
    })

    encoded = page.encode("utf-8")
    size = len(encoded)
    tun_page.write_page(
        args.out,
        encoded,
        max_bytes=MAX_BYTES,
        max_bytes_msg=(
            f"{args.out} is {size / 1024:.0f} KB, above the {MAX_BYTES // 1024} KB limit "
            "for a printable briefing pack."
        ),
    )

    print(f"pack          : {title}")
    print(f"pages         : {total_pages} A4 pages (1 cover + {sheet_count} briefing sheets)")
    print(f"sources       : {source_desc}")
    print(f"wrote         : {args.out} ({size / 1024:.1f} KB)")
    print("next          : python3 tools/verify_print.py " + str(args.out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
