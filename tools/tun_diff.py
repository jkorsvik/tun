#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Compare two builds of the same Tún HTML artefact and explain what changed.

Answers "What changed since the last build?" before a refreshed report is shared,
producing a reader-friendly summary (NB or EN), machine-readable JSON (`--json`),
an optional zero-JS self-contained HTML diff report (`--out diff.html`), and an
optional review gate (`--fail-on-major`) that exits 1 when any mover reaches or
exceeds `--threshold` percent.

Supports deep kind-specific diffing for:
  - Dashboards (bundled JSON/CSV and paired `data.js` JSON or Route-B CSV)
  - Row registers (`const META` + `const ROWS`)
  - Scenario calculators (`const CFG` inputs, presets, formulas, baseline outputs)
  - Project rooms (milestones, decisions, risks, artefacts)
  - Generic / static Tún artefacts (provenance, file size, visible HTML tables)

Stdlib only. Cross-platform (Linux, macOS, Windows).
"""
from __future__ import annotations

import argparse
import html
import json
import math
import pathlib
import re
import sys
from collections import Counter
from html.parser import HTMLParser
from typing import Any

TOOLS_DIR = pathlib.Path(__file__).resolve().parent
ROOT = TOOLS_DIR.parent
TEMPLATE = ROOT / "templates" / "diff-report.html"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import build_stamp  # noqa: E402
import tun_artefact  # noqa: E402
import tun_brand  # noqa: E402
import tun_core  # noqa: E402
import tun_page  # noqa: E402
import tun_tokens  # noqa: E402

FLAT_EPSILON = 1e-9
MAX_AST_DEPTH = 64
_CALC_ARITY: dict[str, tuple[int, int]] = {
    "min": (2, 32),
    "max": (2, 32),
    "abs": (1, 1),
    "round": (1, 2),
    "clamp": (3, 3),
}
_DASH_RUN_RE = re.compile(r"-{2,}")
_STRICT_NUM_RE = re.compile(r"^[+-]?(?:\d+(?:[.,]\d+)*)$")
_VOID_ELEMENTS = frozenset({
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
})

_PROVENANCE_FIELDS: tuple[tuple[str, str, str], ...] = (
    ("source", "Kildedata", "Source data"),
    ("extracted", "Uttrekk", "Extracted"),
    ("built", "Bygget", "Built"),
    ("requested_by", "Bestilt av", "Requested by"),
    ("rows_inlined", "Rader innebygd", "Rows inlined"),
    ("rows", "Rader", "Rows"),
    ("records", "Poster", "Records"),
    ("model", "Modell", "Model"),
    ("artefact", "Artifakt", "Artefact"),
    ("folder", "Mappe", "Folder"),
)

_KIND_LABELS: dict[str, tuple[str, str]] = {
    "dashboard": ("Dashbord", "Dashboard"),
    "register": ("Register", "Register"),
    "calculator": ("Scenariokalkulator", "Scenario calculator"),
    "project_room": ("Prosjektrom", "Project room"),
    "scorecard": ("Styringskort", "Scorecard"),
    "waterfall": ("Brodiagram", "Waterfall"),
    "timeline": ("Tidslinje", "Timeline"),
    "comparison": ("Sammenligning", "Comparison"),
    "cube": ("Kube", "Cube"),
    "survey": ("Undersøkelse", "Survey"),
    "onepager": ("Ettark", "One-pager"),
    "process_diagram": ("Prosessdiagram", "Process diagram"),
    "slide_deck": ("Presentasjon", "Slide deck"),
    "index": ("Mappeoversikt", "Folder index"),
    "folder_workspace": ("Mappe-arbeidsrom", "Folder workspace"),
    "workbook": ("Arbeidsbok", "Workbook"),
    "studio": ("Studio", "Studio"),
    "generic": ("Tún-artifakt", "Tún artefact"),
}


# ---------------------------------------------------------------------------
# Low-level helpers: numbers, provenance, escaping, thresholds
# ---------------------------------------------------------------------------

def _is_finite_num(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _safe_finite_float(value: Any, default: float | None = None) -> float | None:
    """Return finite float for non-bool numbers (or numeric strings), else `default`."""
    if isinstance(value, bool) or value is None:
        return default
    if isinstance(value, (int, float)):
        fv = float(value)
        return fv if math.isfinite(fv) else default
    if isinstance(value, str):
        parsed = tun_core.to_number(value)
        if parsed is not None:
            fv = float(parsed)
            return fv if math.isfinite(fv) else default
    return default


def _safe_int(value: Any, default: int = 0) -> int:
    if isinstance(value, bool) or value is None:
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, float) and math.isfinite(value):
        return int(value)
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            return default
    return default


def _sanitize_json(value: Any) -> Any:
    """Ensure no non-finite float survives into JSON-serializable metadata."""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {k: _sanitize_json(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_sanitize_json(v) for v in value]
    return value


def _clean_float(value: float) -> float:
    val = float(value)
    if not math.isfinite(val):
        tun_core.die(f"non-finite numeric result ({value!r}) cannot be compared")
    if abs(val) < FLAT_EPSILON:
        return 0.0
    rounded = round(val, 6)
    return 0.0 if abs(rounded) < FLAT_EPSILON else rounded


def _pct_change(old: float, new: float) -> float | None:
    if not (math.isfinite(old) and math.isfinite(new)):
        tun_core.die(f"non-finite numeric value in percentage change ({old!r}, {new!r})")
    if abs(old) < FLAT_EPSILON:
        return None
    pct = ((new - old) / abs(old)) * 100.0
    return round(pct, 2) if math.isfinite(pct) else None


def _is_major(pct: float | None, threshold_pct: float) -> bool:
    if pct is None or not math.isfinite(pct):
        return True
    return abs(pct) >= threshold_pct


def _esc(text: Any) -> str:
    return html.escape(str(text), quote=True)


def _esc_comment(text: Any) -> str:
    """Escape text for HTML comments: single line, HTML-escaped, no consecutive dashes."""
    collapsed = " ".join(str(text).split())
    escaped = html.escape(collapsed, quote=True)
    return _DASH_RUN_RE.sub(lambda m: " ".join(m.group(0)), escaped)


def _extract_lang(html_text: str) -> str:
    code = tun_artefact.extract_html_lang(html_text, default="nb").lower()[:2]
    return code if code in ("nb", "en") else "nb"


def _extract_title(html_text: str, fallback: str) -> str:
    cleaned = " ".join(tun_artefact.extract_title(html_text, fallback=fallback).split()).strip()
    return cleaned or fallback


def _diff_provenance(old_prov: dict[str, str], new_prov: dict[str, str]) -> list[dict[str, str]]:
    changes: list[dict[str, str]] = []
    for key, label_nb, label_en in _PROVENANCE_FIELDS:
        ov, nv = old_prov.get(key, ""), new_prov.get(key, "")
        if ov != nv and (ov or nv):
            changes.append({"field": key, "label_nb": label_nb, "label_en": label_en, "old": ov, "new": nv})
    return changes


def _diff_numeric_map(
    old_map: dict[str, float],
    new_map: dict[str, float],
    threshold_pct: float,
    *,
    meta_map: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Diff two key->number maps into moved, added, removed, unchanged."""
    old_keys = set(old_map)
    new_keys = set(new_map)
    added_keys = new_keys - old_keys
    removed_keys = old_keys - new_keys
    common_keys = old_keys & new_keys

    moved: list[dict[str, Any]] = []
    unchanged: list[dict[str, Any]] = []
    added: list[dict[str, Any]] = []
    removed: list[dict[str, Any]] = []

    for k in common_keys:
        ov, nv = _clean_float(old_map[k]), _clean_float(new_map[k])
        delta = _clean_float(nv - ov)
        extra = dict(meta_map.get(k, {})) if meta_map else {}
        if abs(delta) < FLAT_EPSILON:
            unchanged.append({"key": k, "old": ov, "new": nv, "delta": 0.0, "pct": 0.0, "major": False, **extra})
        else:
            pct = _pct_change(ov, nv)
            moved.append({"key": k, "old": ov, "new": nv, "delta": delta, "pct": pct, "major": _is_major(pct, threshold_pct), **extra})

    for k in added_keys:
        nv = _clean_float(new_map[k])
        extra = dict(meta_map.get(k, {})) if meta_map else {}
        added.append({"key": k, "old": None, "new": nv, "delta": nv, "pct": None, "major": False, **extra})

    for k in removed_keys:
        ov = _clean_float(old_map[k])
        extra = dict(meta_map.get(k, {})) if meta_map else {}
        removed.append({"key": k, "old": ov, "new": None, "delta": _clean_float(-ov), "pct": None, "major": False, **extra})

    moved.sort(key=lambda r: (-abs(r["delta"]), str(r["key"])))
    added.sort(key=lambda r: (-abs(r["new"]), str(r["key"])))
    removed.sort(key=lambda r: (-abs(r["old"]), str(r["key"])))
    unchanged.sort(key=lambda r: str(r["key"]))

    return {
        "moved": moved,
        "added": added,
        "removed": removed,
        "unchanged": unchanged,
        "major_count": sum(1 for r in moved if r["major"]),
    }


def _headline_entry(
    key: str,
    label_nb: str,
    label_en: str,
    old: float | int,
    new: float | int,
    *,
    unit: str = "",
) -> dict[str, Any]:
    delta = _clean_float(float(new) - float(old)) if isinstance(old, float) or isinstance(new, float) else new - old
    entry: dict[str, Any] = {
        "key": key,
        "label_nb": label_nb,
        "label_en": label_en,
        "old": old,
        "new": new,
        "delta": delta,
        "pct": _pct_change(float(old), float(new)),
    }
    if unit:
        entry["unit"] = unit
    return entry


# ---------------------------------------------------------------------------
# Kind 1: Dashboard extraction & diffing
# ---------------------------------------------------------------------------

def _parse_data_number(value: Any, *, context: str) -> float | None:
    if isinstance(value, bool) or value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        fv = float(value)
        if not math.isfinite(fv):
            tun_core.die(f"{context}: non-finite numeric value {value!r} is not allowed")
        return fv
    parsed = tun_core.to_number(value)
    if parsed is None:
        return None
    fv = float(parsed)
    if not math.isfinite(fv):
        tun_core.die(f"{context}: non-finite numeric value {value!r} is not allowed")
    return fv


def _row_number(value: Any, *, context: str = "dashboard") -> float:
    num = _parse_data_number(value, context=context)
    return 0.0 if num is None else num


def _load_dashboard_rows(path: pathlib.Path, html_text: str) -> tuple[str, list[dict[str, Any]]]:
    try:
        rows, mode = tun_artefact.load_dashboard_rows(path, html_text)
    except (ValueError, RecursionError) as exc:
        tun_core.die(f"{path}: {exc}")
    return mode, rows


def _aggregate_by_column(
    rows: list[dict[str, Any]],
    key_col: str,
    measure_col: str,
    *,
    context: str,
) -> dict[str, float]:
    totals: dict[str, float] = {}
    for row in rows:
        raw_key = row.get(key_col)
        key = "" if raw_key is None else str(raw_key).strip()
        if not key:
            key = "(empty)"
        totals[key] = totals.get(key, 0.0) + _row_number(row.get(measure_col), context=context)
    return {k: _clean_float(v) for k, v in totals.items()}


def _diff_dashboards(
    old_path: pathlib.Path,
    old_html: str,
    new_path: pathlib.Path,
    new_html: str,
    threshold_pct: float,
) -> dict[str, Any]:
    old_meta = tun_artefact.extract_dashboard_meta(old_html)
    new_meta = tun_artefact.extract_dashboard_meta(new_html)
    if old_meta is None:
        tun_core.die(f"{old_path}: could not parse dashboard META definition")
    if new_meta is None:
        tun_core.die(f"{new_path}: could not parse dashboard META definition")

    old_mode, old_rows = _load_dashboard_rows(old_path, old_html)
    new_mode, new_rows = _load_dashboard_rows(new_path, new_html)

    old_dim, new_dim = old_meta["dimension"], new_meta["dimension"]
    old_meas, new_meas = old_meta["measure"], new_meta["measure"]
    old_time, new_time = old_meta["time"], new_meta["time"]

    meta_changes = [
        {"field": f, "old": old_meta[f], "new": new_meta[f]}
        for f in ("dimension", "measure", "time", "filters")
        if old_meta[f] != new_meta[f]
    ]

    old_total = _clean_float(sum(_row_number(r.get(old_meas), context=str(old_path)) for r in old_rows))
    new_total = _clean_float(sum(_row_number(r.get(new_meas), context=str(new_path)) for r in new_rows))
    total_delta = _clean_float(new_total - old_total)
    total_pct = _pct_change(old_total, new_total)

    old_rc, new_rc = len(old_rows), len(new_rows)
    row_count = {"old": old_rc, "new": new_rc, "delta": new_rc - old_rc, "pct": _pct_change(float(old_rc), float(new_rc))}
    meas_label = new_meas if old_meas == new_meas else f"{old_meas} -> {new_meas}"
    measure_total = {"measure": meas_label, "old": old_total, "new": new_total, "delta": total_delta, "pct": total_pct}

    old_by_dim = _aggregate_by_column(old_rows, old_dim, old_meas, context=str(old_path))
    new_by_dim = _aggregate_by_column(new_rows, new_dim, new_meas, context=str(new_path))
    dim_diff = _diff_numeric_map(old_by_dim, new_by_dim, threshold_pct)

    periods_diff: dict[str, Any] | None = None
    if old_time and new_time:
        old_by_per = _aggregate_by_column(old_rows, old_time, old_meas, context=str(old_path))
        new_by_per = _aggregate_by_column(new_rows, new_time, new_meas, context=str(new_path))
        p_res = _diff_numeric_map(old_by_per, new_by_per, threshold_pct)
        periods_diff = {"column": new_time if old_time == new_time else f"{old_time} -> {new_time}", **p_res}

    period_majors = [m for m in periods_diff["moved"] if m["major"]] if periods_diff else []
    if dim_diff["major_count"] == 0 and period_majors and periods_diff is not None:
        if not dim_diff["moved"]:
            movers = list(periods_diff["moved"])
            unit_nb_s, unit_nb_p = "periode", "perioder"
            unit_en_s, unit_en_p = "period", "periods"
            unchanged_count = len(periods_diff["unchanged"])
        else:
            tagged_periods = [
                {
                    **m,
                    "scope": "period",
                    "label_nb": f"{periods_diff['column']}: {m['key']}",
                    "label_en": f"{periods_diff['column']}: {m['key']}",
                }
                for m in period_majors
            ]
            movers = sorted(list(dim_diff["moved"]) + tagged_periods, key=lambda r: (-abs(r["delta"]), str(r["key"])))
            unit_nb_s, unit_nb_p = "nøkkeltall", "nøkkeltall"
            unit_en_s, unit_en_p = "metric", "metrics"
            unchanged_count = len(dim_diff["unchanged"])
    else:
        movers = list(dim_diff["moved"])
        unit_nb_s, unit_nb_p = "dimensjon", "dimensjoner"
        unit_en_s, unit_en_p = "dimension", "dimensions"
        unchanged_count = len(dim_diff["unchanged"])

    major_movers = [m for m in movers if m["major"]]
    period_changed = bool(periods_diff and (periods_diff["moved"] or periods_diff["added"] or periods_diff["removed"]))
    has_changes = bool(
        dim_diff["moved"] or dim_diff["added"] or dim_diff["removed"]
        or row_count["delta"] != 0 or abs(total_delta) >= FLAT_EPSILON
        or period_changed or meta_changes
    )

    return {
        "has_changes": has_changes,
        "has_major": bool(major_movers),
        "summary_counts": {
            "unit_nb_singular": unit_nb_s,
            "unit_nb_plural": unit_nb_p,
            "unit_en_singular": unit_en_s,
            "unit_en_plural": unit_en_p,
            "moved": len(movers),
            "major": len(major_movers),
            "added": len(dim_diff["added"]),
            "removed": len(dim_diff["removed"]),
            "unchanged": unchanged_count,
        },
        "largest_mover": movers[0] if movers else None,
        "headline": [
            _headline_entry("rows", "Rader", "Rows", old_rc, new_rc),
            _headline_entry("measure_total", f"{meas_label} totalt", f"{meas_label} total", old_total, new_total),
        ],
        "movers": movers,
        "major_movers": major_movers,
        "added": dim_diff["added"],
        "removed": dim_diff["removed"],
        "unchanged_count": unchanged_count,
        "details": {
            "mode_old": old_mode,
            "mode_new": new_mode,
            "dimension": new_dim,
            "measure": new_meas,
            "time_column": new_time,
            "filters": new_meta["filters"],
            "meta_changes": meta_changes,
            "row_count": row_count,
            "measure_total": measure_total,
            "dimensions": dim_diff,
            "periods": periods_diff,
        },
    }


# ---------------------------------------------------------------------------
# Kind 2: Register extraction & diffing
# ---------------------------------------------------------------------------

def _load_register_data(path: pathlib.Path, html_text: str) -> tuple[list[str], set[str], list[list[Any]]]:
    """Return (columns, numeric_column_names, rows) from a register HTML artefact."""
    try:
        meta = tun_artefact.extract_from_html_scripts(html_text, r"^\s*const\s+META\s*=")
        rows = tun_artefact.extract_from_html_scripts(html_text, r"^\s*const\s+ROWS\s*=")
    except (ValueError, json.JSONDecodeError, RecursionError):
        tun_core.die(f"{path}: register HTML contains no readable META/ROWS payload")
    if not isinstance(meta, dict) or not isinstance(rows, list) or not isinstance(meta.get("columns"), list):
        tun_core.die(f"{path}: register META/ROWS payload is malformed")

    cols = [str(c) for c in meta["columns"]]
    norm_rows = [list(r) if isinstance(r, list) else [] for r in rows]
    for row in norm_rows:
        for cell in row:
            if isinstance(cell, float) and not math.isfinite(cell):
                tun_core.die(f"{path}: register contains non-finite numeric value {cell!r}")

    if "numeric" in meta:
        raw_num = [] if meta["numeric"] is None else meta["numeric"]
        if not isinstance(raw_num, list):
            tun_core.die(f"{path}: register META.numeric must be a list of column indices")
        num_idx = {
            i for i in raw_num
            if isinstance(i, int) and not isinstance(i, bool) and 0 <= i < len(cols)
        }
        num_names = {cols[i] for i in num_idx}
    else:
        # Auto-detect numeric columns ONLY when META omits the "numeric" key.
        num_names = set()
        if norm_rows:
            for idx, col in enumerate(cols):
                vals = [r[idx] for r in norm_rows if idx < len(r) and r[idx] not in (None, "")]
                if vals and all(
                    _is_finite_num(v)
                    or (isinstance(v, str) and (n := tun_core.to_number(v)) is not None and math.isfinite(float(n)))
                    for v in vals
                ):
                    num_names.add(col)

    return cols, num_names, norm_rows


def _register_cell_num(val: Any, *, context: str = "register") -> float | None:
    return _parse_data_number(val, context=context)


def _register_row_dicts(cols: list[str], rows: list[list[Any]]) -> list[dict[str, Any]]:
    return [{c: (row[i] if i < len(row) else "") for i, c in enumerate(cols)} for row in rows]


def _choose_register_key(
    common_cols: list[str],
    numeric_cols: set[str],
    old_dicts: list[dict[str, Any]],
    new_dicts: list[dict[str, Any]],
) -> tuple[str | None, list[str]]:
    """Pick a stable unique row key: single non-numeric column, or non-numeric tuple, or None."""
    text_cols = [c for c in common_cols if c not in numeric_cols]
    candidates = text_cols if text_cols else common_cols

    def _is_unique(col_list: list[str], dicts: list[dict[str, Any]]) -> bool:
        seen: set[tuple[str, ...]] = set()
        for d in dicts:
            key = tuple(str(d.get(c, "")).strip() for c in col_list)
            if not any(key) or key in seen:
                return False
            seen.add(key)
        return True

    for col in candidates:
        if _is_unique([col], old_dicts) and _is_unique([col], new_dicts):
            return col, [col]
    if len(text_cols) > 1 and _is_unique(text_cols, old_dicts) and _is_unique(text_cols, new_dicts):
        return " · ".join(text_cols), text_cols
    return None, []


def _diff_registers(
    old_path: pathlib.Path,
    old_html: str,
    new_path: pathlib.Path,
    new_html: str,
    threshold_pct: float,
) -> dict[str, Any]:
    old_cols, old_num, old_rows = _load_register_data(old_path, old_html)
    new_cols, new_num, new_rows = _load_register_data(new_path, new_html)

    old_col_set, new_col_set = set(old_cols), set(new_cols)
    common_cols = [c for c in new_cols if c in old_col_set]
    added_cols = [c for c in new_cols if c not in old_col_set]
    removed_cols = [c for c in old_cols if c not in new_col_set]
    all_num_cols = old_num | new_num

    old_dicts = _register_row_dicts(old_cols, old_rows)
    new_dicts = _register_row_dicts(new_cols, new_rows)

    old_totals = {
        col: _clean_float(sum(v for d in old_dicts if (v := _register_cell_num(d.get(col), context=str(old_path))) is not None))
        for col in old_cols if col in old_num
    }
    new_totals = {
        col: _clean_float(sum(v for d in new_dicts if (v := _register_cell_num(d.get(col), context=str(new_path))) is not None))
        for col in new_cols if col in new_num
    }
    num_diff = _diff_numeric_map(old_totals, new_totals, threshold_pct)

    key_label, key_cols = _choose_register_key(common_cols, all_num_cols, old_dicts, new_dicts)
    added_rows: list[dict[str, Any]] = []
    removed_rows: list[dict[str, Any]] = []
    changed_rows: list[dict[str, Any]] = []

    if key_cols:
        def _row_key(d: dict[str, Any]) -> tuple[str, ...]:
            return tuple(str(d.get(c, "")).strip() for c in key_cols)

        old_by_key = {_row_key(d): d for d in old_dicts}
        new_by_key = {_row_key(d): d for d in new_dicts}
        for kt in sorted(set(new_by_key) - set(old_by_key)):
            added_rows.append({"key": " · ".join(kt), "row": new_by_key[kt]})
        for kt in sorted(set(old_by_key) - set(new_by_key)):
            removed_rows.append({"key": " · ".join(kt), "row": old_by_key[kt]})
        for kt in sorted(set(old_by_key) & set(new_by_key)):
            od, nd = old_by_key[kt], new_by_key[kt]
            cell_changes: list[dict[str, Any]] = []
            for col in common_cols:
                ov, nv = od.get(col, ""), nd.get(col, "")
                if col in all_num_cols:
                    on = _register_cell_num(ov, context=str(old_path))
                    nn = _register_cell_num(nv, context=str(new_path))
                    if on is not None and nn is not None:
                        if abs(nn - on) >= FLAT_EPSILON:
                            cell_changes.append({
                                "column": col,
                                "old": _clean_float(on),
                                "new": _clean_float(nn),
                                "delta": _clean_float(nn - on),
                                "pct": _pct_change(on, nn),
                            })
                        continue
                if str(ov).strip() != str(nv).strip():
                    cell_changes.append({"column": col, "old": ov, "new": nv, "delta": None, "pct": None})
            if cell_changes:
                changed_rows.append({"key": " · ".join(kt), "changes": cell_changes})
    else:
        def _sig(d: dict[str, Any]) -> tuple[str, ...]:
            return tuple(str(d.get(c, "")).strip() for c in common_cols)

        old_counter = Counter(_sig(d) for d in old_dicts)
        new_counter = Counter(_sig(d) for d in new_dicts)
        for sig, cnt in sorted((new_counter - old_counter).items()):
            for _ in range(cnt):
                added_rows.append({"key": " · ".join(sig), "row": dict(zip(common_cols, sig))})
        for sig, cnt in sorted((old_counter - new_counter).items()):
            for _ in range(cnt):
                removed_rows.append({"key": " · ".join(sig), "row": dict(zip(common_cols, sig))})

    old_rc, new_rc = len(old_rows), len(new_rows)
    row_count = {"old": old_rc, "new": new_rc, "delta": new_rc - old_rc, "pct": _pct_change(float(old_rc), float(new_rc))}

    headline = [_headline_entry("rows", "Rader", "Rows", old_rc, new_rc)]
    for col_entry in num_diff["moved"] + num_diff["unchanged"]:
        headline.append(_headline_entry(
            f"col:{col_entry['key']}", f"{col_entry['key']} (sum)", f"{col_entry['key']} (sum)",
            col_entry["old"], col_entry["new"],
        ))

    has_common_num = bool(num_diff["moved"] or num_diff["unchanged"])
    if has_common_num:
        movers = list(num_diff["moved"])
        unit_nb_s, unit_nb_p = "tallkolonne", "tallkolonner"
        unit_en_s, unit_en_p = "numeric column", "numeric columns"
        unchanged_count = len(num_diff["unchanged"])
    else:
        unit_nb_s, unit_nb_p = "nøkkeltall", "nøkkeltall"
        unit_en_s, unit_en_p = "metric", "metrics"
        unchanged_count = 0
        if row_count["delta"] != 0:
            movers = [{
                "key": "row_count",
                "label_nb": "Antall rader",
                "label_en": "Row count",
                "old": float(old_rc),
                "new": float(new_rc),
                "delta": float(row_count["delta"]),
                "pct": row_count["pct"],
                "major": _is_major(row_count["pct"], threshold_pct),
            }]
        else:
            movers = []

    major_movers = [m for m in movers if m["major"]]
    has_changes = bool(
        num_diff["moved"] or num_diff["added"] or num_diff["removed"]
        or added_rows or removed_rows or changed_rows
        or added_cols or removed_cols or row_count["delta"] != 0
    )

    return {
        "has_changes": has_changes,
        "has_major": bool(major_movers),
        "summary_counts": {
            "unit_nb_singular": unit_nb_s,
            "unit_nb_plural": unit_nb_p,
            "unit_en_singular": unit_en_s,
            "unit_en_plural": unit_en_p,
            "moved": len(movers),
            "major": len(major_movers),
            "added": len(added_rows),
            "removed": len(removed_rows),
            "unchanged": unchanged_count,
        },
        "largest_mover": movers[0] if movers else None,
        "headline": headline,
        "movers": movers,
        "major_movers": major_movers,
        "added": [{"key": r["key"], "old": None, "new": None, "delta": None, "pct": None, "major": False} for r in added_rows],
        "removed": [{"key": r["key"], "old": None, "new": None, "delta": None, "pct": None, "major": False} for r in removed_rows],
        "unchanged_count": unchanged_count,
        "details": {
            "row_count": row_count,
            "key_column": key_label,
            "added_columns": added_cols,
            "removed_columns": removed_cols,
            "common_columns": common_cols,
            "numeric_columns": num_diff,
            "added_rows": added_rows,
            "removed_rows": removed_rows,
            "changed_rows": changed_rows,
        },
    }


# ---------------------------------------------------------------------------
# Kind 3: Scenario calculator extraction & diffing
# ---------------------------------------------------------------------------

def _calc_round(x: float, digits: float = 0.0) -> float:
    if isinstance(x, bool) or isinstance(digits, bool) or not math.isfinite(x) or not math.isfinite(digits):
        raise ValueError("round() requires finite numeric arguments")
    d = int(math.trunc(digits))
    if d < 0 or d > 10:
        raise ValueError("round() digits out of range")
    factor = 10.0 ** d
    scaled = abs(x) * factor
    if not math.isfinite(scaled):
        raise ValueError("round() overflow")
    res = math.copysign(math.floor(scaled + 0.5 + 1e-12), x) / factor
    if not math.isfinite(res):
        raise ValueError("round() non-finite result")
    return 0.0 if res == 0.0 else res


def _eval_serialized_ast(node: Any, env: dict[str, float], depth: int = 0) -> float:
    """Evaluate a compact serialized AST from tools/build_calculator.py safely."""
    if depth > MAX_AST_DEPTH:
        raise ValueError("AST depth limit exceeded")
    if not isinstance(node, list) or not node:
        raise ValueError("malformed AST node")
    tag = node[0]
    if tag == "n":
        if len(node) != 2 or not _is_finite_num(node[1]):
            raise ValueError("malformed number node")
        val = float(node[1])
    elif tag == "v":
        if len(node) != 2 or not isinstance(node[1], str):
            raise ValueError("malformed variable node")
        if node[1] not in env:
            raise ValueError(f"unknown variable {node[1]!r}")
        val = float(env[node[1]])
    elif tag == "u":
        if len(node) != 3 or node[1] not in ("+", "-"):
            raise ValueError("malformed unary node")
        sub = _eval_serialized_ast(node[2], env, depth + 1)
        val = -sub if node[1] == "-" else sub
    elif tag == "b":
        if len(node) != 4 or node[1] not in ("+", "-", "*", "/"):
            raise ValueError("malformed binary node")
        a = _eval_serialized_ast(node[2], env, depth + 1)
        b = _eval_serialized_ast(node[3], env, depth + 1)
        if node[1] == "+":
            val = a + b
        elif node[1] == "-":
            val = a - b
        elif node[1] == "*":
            val = a * b
        else:
            if b == 0.0:
                raise ValueError("division by zero")
            val = a / b
    elif tag == "f":
        if len(node) != 3 or not isinstance(node[1], str) or not isinstance(node[2], list):
            raise ValueError("malformed function node")
        fn, raw_args = node[1], node[2]
        arity = _CALC_ARITY.get(fn)
        if arity is None:
            raise ValueError(f"disallowed function {fn!r}")
        if not (arity[0] <= len(raw_args) <= arity[1]):
            raise ValueError(f"bad arity for {fn!r}")
        args = [_eval_serialized_ast(arg, env, depth + 1) for arg in raw_args]
        if fn == "min":
            val = min(args)
        elif fn == "max":
            val = max(args)
        elif fn == "abs":
            val = abs(args[0])
        elif fn == "round":
            val = _calc_round(args[0], args[1] if len(args) > 1 else 0.0)
        else:
            lo, hi = min(args[1], args[2]), max(args[1], args[2])
            val = min(max(args[0], lo), hi)
    else:
        raise ValueError(f"unknown AST tag {tag!r}")
    if not math.isfinite(val):
        raise ValueError("non-finite result")
    return 0.0 if val == 0.0 else val


def _load_calculator_model(path: pathlib.Path, html_text: str) -> dict[str, Any]:
    try:
        cfg = tun_artefact.extract_from_html_scripts(html_text, r"^\s*const\s+CFG\s*=")
    except (ValueError, json.JSONDecodeError, RecursionError):
        tun_core.die(f"{path}: calculator HTML contains no readable CFG model payload")
    if not isinstance(cfg, dict) or not isinstance(cfg.get("inputs"), list) or not isinstance(cfg.get("outputs"), list):
        tun_core.die(f"{path}: calculator CFG payload is missing inputs or outputs")
    return cfg


def _eval_calculator_baselines(cfg: dict[str, Any]) -> dict[str, float]:
    env: dict[str, float] = {}
    for inp in cfg.get("inputs", []):
        if isinstance(inp, dict) and "id" in inp:
            dv = _safe_finite_float(inp.get("default"))
            if dv is not None:
                env[str(inp["id"])] = dv

    out_by_id = {str(o["id"]): o for o in cfg.get("outputs", []) if isinstance(o, dict) and "id" in o}
    raw_order = cfg.get("eval_order")
    order_seq = raw_order if isinstance(raw_order, list) else list(out_by_id.keys())
    eval_order = [str(oid) for oid in order_seq if str(oid) in out_by_id]
    for oid in out_by_id:
        if oid not in eval_order:
            eval_order.append(oid)

    baselines: dict[str, float] = {}
    for oid in eval_order:
        out = out_by_id[oid]
        fallback = _safe_finite_float(out.get("baseline"), 0.0)
        assert fallback is not None
        if "ast" in out and out["ast"] is not None:
            try:
                val = _eval_serialized_ast(out["ast"], env)
            except (ValueError, TypeError, KeyError, IndexError, OverflowError, RecursionError):
                val = fallback
        else:
            val = fallback
        env[oid] = val
        baselines[oid] = _clean_float(val)
    return baselines


def _diff_calculators(
    old_path: pathlib.Path,
    old_html: str,
    new_path: pathlib.Path,
    new_html: str,
    threshold_pct: float,
) -> dict[str, Any]:
    old_cfg = _load_calculator_model(old_path, old_html)
    new_cfg = _load_calculator_model(new_path, new_html)

    old_inputs = {str(i["id"]): i for i in old_cfg["inputs"] if isinstance(i, dict) and "id" in i}
    new_inputs = {str(i["id"]): i for i in new_cfg["inputs"] if isinstance(i, dict) and "id" in i}

    inputs_added = [
        {"id": k, "label": str(new_inputs[k].get("label") or k), "default": _sanitize_json(new_inputs[k].get("default"))}
        for k in sorted(set(new_inputs) - set(old_inputs))
    ]
    inputs_removed = [
        {"id": k, "label": str(old_inputs[k].get("label") or k), "default": _sanitize_json(old_inputs[k].get("default"))}
        for k in sorted(set(old_inputs) - set(new_inputs))
    ]
    inputs_changed: list[dict[str, Any]] = []
    inputs_unchanged = 0
    for k in sorted(set(old_inputs) & set(new_inputs)):
        oi, ni = old_inputs[k], new_inputs[k]
        field_diffs: dict[str, Any] = {}
        for field in ("default", "min", "max", "step", "label", "unit"):
            ov, nv = oi.get(field), ni.get(field)
            if _is_finite_num(ov) and _is_finite_num(nv):
                if abs(float(nv) - float(ov)) >= FLAT_EPSILON:
                    field_diffs[field] = {
                        "old": _clean_float(float(ov)),
                        "new": _clean_float(float(nv)),
                        "delta": _clean_float(float(nv) - float(ov)),
                        "pct": _pct_change(float(ov), float(nv)),
                    }
            elif (isinstance(ov, bool) != isinstance(nv, bool)) or _sanitize_json(ov) != _sanitize_json(nv):
                field_diffs[field] = {"old": _sanitize_json(ov), "new": _sanitize_json(nv)}
        if field_diffs:
            inputs_changed.append({"id": k, "label": str(ni.get("label") or k), "changes": field_diffs})
        else:
            inputs_unchanged += 1

    old_p_list = old_cfg.get("presets") if isinstance(old_cfg.get("presets"), list) else []
    new_p_list = new_cfg.get("presets") if isinstance(new_cfg.get("presets"), list) else []
    old_presets = {str(p.get("id") or p.get("label")): p for p in old_p_list if isinstance(p, dict)}
    new_presets = {str(p.get("id") or p.get("label")): p for p in new_p_list if isinstance(p, dict)}
    presets_added = [{"id": k, "label": str(new_presets[k].get("label") or k)} for k in sorted(set(new_presets) - set(old_presets))]
    presets_removed = [{"id": k, "label": str(old_presets[k].get("label") or k)} for k in sorted(set(old_presets) - set(new_presets))]
    presets_changed: list[dict[str, Any]] = []
    presets_unchanged = 0
    for k in sorted(set(old_presets) & set(new_presets)):
        op, np_ = old_presets[k], new_presets[k]
        if op.get("label") != np_.get("label") or op.get("values") != np_.get("values"):
            presets_changed.append({
                "id": k,
                "label": str(np_.get("label") or k),
                "old_values": _sanitize_json(op.get("values", {})),
                "new_values": _sanitize_json(np_.get("values", {})),
            })
        else:
            presets_unchanged += 1

    old_outputs = {str(o["id"]): o for o in old_cfg["outputs"] if isinstance(o, dict) and "id" in o}
    new_outputs = {str(o["id"]): o for o in new_cfg["outputs"] if isinstance(o, dict) and "id" in o}
    old_base = _eval_calculator_baselines(old_cfg)
    new_base = _eval_calculator_baselines(new_cfg)

    meta_map: dict[str, dict[str, Any]] = {}
    formula_changes: list[dict[str, Any]] = []
    for oid in set(old_outputs) | set(new_outputs):
        oo, no = old_outputs.get(oid, {}), new_outputs.get(oid, {})
        label = str(no.get("label") or oo.get("label") or oid)
        old_f, new_f = str(oo.get("formula", "")), str(no.get("formula", ""))
        f_changed = bool(oid in old_outputs and oid in new_outputs and old_f != new_f)
        if f_changed:
            formula_changes.append({"id": oid, "label": label, "old_formula": old_f, "new_formula": new_f})
        raw_dec = no.get("decimals") if no.get("decimals") is not None else oo.get("decimals")
        meta_map[oid] = {
            "id": oid,
            "label": label,
            "unit": str(no.get("unit") or oo.get("unit") or ""),
            "decimals": max(0, min(10, _safe_int(raw_dec, 0))),
            "formula_changed": f_changed,
            "old_formula": old_f,
            "new_formula": new_f,
        }

    out_diff = _diff_numeric_map(old_base, new_base, threshold_pct, meta_map=meta_map)
    for bucket in ("moved", "added", "removed", "unchanged"):
        for item in out_diff[bucket]:
            item["key"] = item.get("label") or item["id"]

    headline = [
        _headline_entry("inputs", "Inndata-parametere", "Input parameters", len(old_inputs), len(new_inputs)),
        _headline_entry("outputs", "Beregninger (utdata)", "Calculated outputs", len(old_outputs), len(new_outputs)),
    ]
    for m in out_diff["moved"][:3]:
        headline.append(_headline_entry(f"out:{m['id']}", m["key"], m["key"], m["old"], m["new"], unit=m.get("unit", "")))

    major_movers = [m for m in out_diff["moved"] if m["major"]]
    has_changes = bool(
        out_diff["moved"] or out_diff["added"] or out_diff["removed"] or formula_changes
        or inputs_added or inputs_removed or inputs_changed
        or presets_added or presets_removed or presets_changed
    )

    return {
        "has_changes": has_changes,
        "has_major": bool(major_movers),
        "summary_counts": {
            "unit_nb_singular": "resultat",
            "unit_nb_plural": "resultater",
            "unit_en_singular": "output",
            "unit_en_plural": "outputs",
            "moved": len(out_diff["moved"]),
            "major": len(major_movers),
            "added": len(out_diff["added"]),
            "removed": len(out_diff["removed"]),
            "unchanged": len(out_diff["unchanged"]),
        },
        "largest_mover": out_diff["moved"][0] if out_diff["moved"] else None,
        "headline": headline,
        "movers": out_diff["moved"],
        "major_movers": major_movers,
        "added": out_diff["added"],
        "removed": out_diff["removed"],
        "unchanged_count": len(out_diff["unchanged"]),
        "details": {
            "inputs": {
                "added": inputs_added,
                "removed": inputs_removed,
                "changed": inputs_changed,
                "unchanged_count": inputs_unchanged,
            },
            "presets": {
                "added": presets_added,
                "removed": presets_removed,
                "changed": presets_changed,
                "unchanged_count": presets_unchanged,
            },
            "outputs": {**out_diff, "formula_changes": formula_changes},
        },
    }


# ---------------------------------------------------------------------------
# Kind 4: Project room extraction & diffing
# ---------------------------------------------------------------------------

class _ProjectRoomParser(HTMLParser):
    """Parse pre-rendered semantic HTML from build_project_room.py."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.milestones: dict[str, dict[str, str]] = {}
        self.decisions: dict[str, dict[str, str]] = {}
        self.risks: dict[str, dict[str, str]] = {}
        self.artefacts: list[str] = []
        self.summary_status: str = ""

        self._depth = 0
        self._in_exec_top_depth: int | None = None
        self._in_exec_badge_depth: int | None = None
        self._exec_badge_buf: list[str] = []

        self._item_depth: int | None = None
        self._item_kind: str = ""
        self._item: dict[str, str] | None = None
        self._capture_title_depth: int | None = None
        self._title_buf: list[str] = []

        self._art_depth: int | None = None
        self._art_h3_depth: int | None = None
        self._art_buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if t not in _VOID_ELEMENTS:
            self._depth += 1

        classes = set(attr_map.get("class", "").split())
        if "exec-top" in classes and self._in_exec_top_depth is None:
            self._in_exec_top_depth = self._depth
        elif self._in_exec_top_depth is not None and "badge" in classes and self._in_exec_badge_depth is None:
            self._in_exec_badge_depth = self._depth
            self._exec_badge_buf = []

        room_kind = attr_map.get("data-room-item", "")
        if room_kind in ("milestone", "decision", "risk") and self._item is None:
            self._item_depth = self._depth
            self._item_kind = room_kind
            self._item = {
                "id": attr_map.get("data-id", "").strip(),
                "status": attr_map.get("data-status", "").strip(),
                "owner": attr_map.get("data-owner", "").strip(),
                "date": "",
                "title": "",
            }
            if room_kind == "decision":
                self._item["milestone"] = attr_map.get("data-milestone", "").strip()
            elif room_kind == "risk":
                self._item["severity"] = attr_map.get("data-severity", "").strip()
        elif self._item is not None:
            if t == "time" and not self._item["date"]:
                self._item["date"] = attr_map.get("datetime", "").strip()
            if (
                (self._item_kind in ("milestone", "decision") and t == "h3")
                or (self._item_kind == "risk" and "risk-title" in classes)
            ) and self._capture_title_depth is None:
                self._capture_title_depth = self._depth
                self._title_buf = []

        if "art-card" in classes and self._art_depth is None:
            self._art_depth = self._depth
        elif self._art_depth is not None and t == "h3" and self._art_h3_depth is None:
            self._art_h3_depth = self._depth
            self._art_buf = []

    def handle_data(self, data: str) -> None:
        if self._in_exec_badge_depth is not None:
            self._exec_badge_buf.append(data)
        if self._capture_title_depth is not None:
            self._title_buf.append(data)
        if self._art_h3_depth is not None:
            self._art_buf.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in _VOID_ELEMENTS:
            return
        if self._in_exec_badge_depth == self._depth:
            self.summary_status = " ".join("".join(self._exec_badge_buf).split()).strip()
            self._in_exec_badge_depth = None
        if self._in_exec_top_depth == self._depth:
            self._in_exec_top_depth = None
        if self._capture_title_depth == self._depth and self._item is not None:
            self._item["title"] = " ".join("".join(self._title_buf).split()).strip()
            self._capture_title_depth = None
        if self._item_depth == self._depth and self._item is not None:
            iid = self._item["id"]
            if iid:
                target = {"milestone": self.milestones, "decision": self.decisions, "risk": self.risks}[self._item_kind]
                target[iid] = self._item
            self._item = None
            self._item_depth = None
            self._item_kind = ""
        if self._art_h3_depth == self._depth:
            title = " ".join("".join(self._art_buf).split()).strip()
            if title:
                self.artefacts.append(title)
            self._art_h3_depth = None
        if self._art_depth == self._depth:
            self._art_depth = None
        self._depth = max(0, self._depth - 1)


def _diff_room_items(
    old_items: dict[str, dict[str, str]],
    new_items: dict[str, dict[str, str]],
    fields: tuple[str, ...],
) -> dict[str, Any]:
    added = [new_items[k] for k in sorted(set(new_items) - set(old_items))]
    removed = [old_items[k] for k in sorted(set(old_items) - set(new_items))]
    changed: list[dict[str, Any]] = []
    unchanged = 0
    for k in sorted(set(old_items) & set(new_items)):
        oi, ni = old_items[k], new_items[k]
        diffs = {f: {"old": oi.get(f, ""), "new": ni.get(f, "")} for f in fields if oi.get(f, "") != ni.get(f, "")}
        if diffs:
            changed.append({"id": k, "title": ni.get("title") or oi.get("title") or k, "changes": diffs})
        else:
            unchanged += 1
    return {"added": added, "removed": removed, "changed": changed, "unchanged_count": unchanged}


def _room_counts(parsed: _ProjectRoomParser) -> dict[str, dict[str, int]]:
    ms, dec, rsk = list(parsed.milestones.values()), list(parsed.decisions.values()), list(parsed.risks.values())
    return {
        "milestones": {
            "total": len(ms),
            "done": sum(1 for m in ms if m["status"] == "done"),
            "active": sum(1 for m in ms if m["status"] == "active"),
            "at_risk": sum(1 for m in ms if m["status"] == "at_risk"),
            "planned": sum(1 for m in ms if m["status"] == "planned"),
        },
        "decisions": {
            "total": len(dec),
            "decided": sum(1 for d in dec if d["status"] == "decided"),
            "pending": sum(1 for d in dec if d["status"] == "pending"),
            "superseded": sum(1 for d in dec if d["status"] == "superseded"),
        },
        "risks": {
            "total": len(rsk),
            "open": sum(1 for r in rsk if r["status"] == "open"),
            "mitigated": sum(1 for r in rsk if r["status"] == "mitigated"),
            "high_open": sum(1 for r in rsk if r["status"] == "open" and r.get("severity") == "high"),
            "high": sum(1 for r in rsk if r.get("severity") == "high"),
            "medium": sum(1 for r in rsk if r.get("severity") == "medium"),
            "low": sum(1 for r in rsk if r.get("severity") == "low"),
        },
    }


def _diff_project_rooms(old_html: str, new_html: str, threshold_pct: float) -> dict[str, Any]:
    old_p, new_p = _ProjectRoomParser(), _ProjectRoomParser()
    old_p.feed(old_html)
    new_p.feed(new_html)

    ms_diff = _diff_room_items(old_p.milestones, new_p.milestones, ("status", "date", "title", "owner"))
    dec_diff = _diff_room_items(old_p.decisions, new_p.decisions, ("status", "date", "title", "owner", "milestone"))
    risk_diff = _diff_room_items(old_p.risks, new_p.risks, ("status", "severity", "title", "owner"))

    old_counts, new_counts = _room_counts(old_p), _room_counts(new_p)
    kpi_specs = (
        ("milestones_done", "Fullførte milepæler", "Milestones done", old_counts["milestones"]["done"], new_counts["milestones"]["done"]),
        ("milestones_at_risk", "Milepæler i risiko", "Milestones at risk", old_counts["milestones"]["at_risk"], new_counts["milestones"]["at_risk"]),
        ("milestones_total", "Milepæler totalt", "Total milestones", old_counts["milestones"]["total"], new_counts["milestones"]["total"]),
        ("decisions_total", "Beslutninger totalt", "Total decisions", old_counts["decisions"]["total"], new_counts["decisions"]["total"]),
        ("decisions_pending", "Avventende beslutninger", "Pending decisions", old_counts["decisions"]["pending"], new_counts["decisions"]["pending"]),
        ("risks_open", "Åpne risikoer", "Open risks", old_counts["risks"]["open"], new_counts["risks"]["open"]),
        ("risks_high_open", "Høye åpne risikoer", "High open risks", old_counts["risks"]["high_open"], new_counts["risks"]["high_open"]),
    )
    kpi_diff = _diff_numeric_map(
        {k: float(ov) for k, _nb, _en, ov, _nv in kpi_specs},
        {k: float(nv) for k, _nb, _en, _ov, nv in kpi_specs},
        threshold_pct,
        meta_map={k: {"label_nb": nb, "label_en": en} for k, nb, en, _ov, _nv in kpi_specs},
    )

    art_added = sorted(set(new_p.artefacts) - set(old_p.artefacts))
    art_removed = sorted(set(old_p.artefacts) - set(new_p.artefacts))
    status_changed = old_p.summary_status != new_p.summary_status

    def _room_items(diff_obj: dict[str, Any], bucket: str, group: str) -> list[dict[str, Any]]:
        return [
            {"key": f"{x['id']} — {x['title']}", "group": group, "old": None, "new": None, "delta": None, "pct": None, "major": False}
            for x in diff_obj[bucket]
        ]

    all_added = _room_items(ms_diff, "added", "milestone") + _room_items(dec_diff, "added", "decision") + _room_items(risk_diff, "added", "risk")
    all_removed = _room_items(ms_diff, "removed", "milestone") + _room_items(dec_diff, "removed", "decision") + _room_items(risk_diff, "removed", "risk")
    major_movers = [m for m in kpi_diff["moved"] if m["major"]]
    has_changes = bool(
        ms_diff["added"] or ms_diff["removed"] or ms_diff["changed"]
        or dec_diff["added"] or dec_diff["removed"] or dec_diff["changed"]
        or risk_diff["added"] or risk_diff["removed"] or risk_diff["changed"]
        or art_added or art_removed or status_changed
    )

    return {
        "has_changes": has_changes,
        "has_major": bool(major_movers),
        "summary_counts": {
            "unit_nb_singular": "nøkkeltall",
            "unit_nb_plural": "nøkkeltall",
            "unit_en_singular": "metric",
            "unit_en_plural": "metrics",
            "moved": len(kpi_diff["moved"]),
            "major": len(major_movers),
            "added": len(all_added),
            "removed": len(all_removed),
            "unchanged": len(kpi_diff["unchanged"]),
        },
        "largest_mover": kpi_diff["moved"][0] if kpi_diff["moved"] else None,
        "headline": [_headline_entry(k, nb, en, ov, nv) for k, nb, en, ov, nv in (kpi_specs[0], kpi_specs[3], kpi_specs[5], kpi_specs[6])],
        "movers": kpi_diff["moved"],
        "major_movers": major_movers,
        "added": all_added,
        "removed": all_removed,
        "unchanged_count": len(kpi_diff["unchanged"]),
        "details": {
            "summary_status": {"old": old_p.summary_status, "new": new_p.summary_status, "changed": status_changed},
            "milestones": {"counts_old": old_counts["milestones"], "counts_new": new_counts["milestones"], **ms_diff},
            "decisions": {"counts_old": old_counts["decisions"], "counts_new": new_counts["decisions"], **dec_diff},
            "risks": {"counts_old": old_counts["risks"], "counts_new": new_counts["risks"], **risk_diff},
            "artefacts": {"old_count": len(old_p.artefacts), "new_count": len(new_p.artefacts), "added": art_added, "removed": art_removed},
        },
    }


# ---------------------------------------------------------------------------
# Kind 5: Generic / static Tún artefacts (visible HTML tables + metadata)
# ---------------------------------------------------------------------------

class _VisibleTableParser(HTMLParser):
    """Extract headers and body rows from visible top-level HTML <table> elements."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[dict[str, Any]] = []
        self._skip_depth = 0
        self._table_depth = 0
        self._section = ""
        self._in_caption = False
        self._caption_buf: list[str] = []
        self._cur_table: dict[str, Any] | None = None
        self._cur_row: list[str] | None = None
        self._in_cell = False
        self._cell_buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in ("script", "style", "template"):
            self._skip_depth += 1
            return
        if self._skip_depth > 0:
            return
        if t == "table":
            self._table_depth += 1
            if self._table_depth == 1:
                self._section = ""
                self._cur_table = {"caption": "", "headers": [], "rows": []}
            return
        if self._table_depth != 1 or self._cur_table is None:
            return
        if t == "caption":
            self._in_caption = True
            self._caption_buf = []
        elif t in ("thead", "tbody", "tfoot"):
            self._section = t
        elif t == "tr":
            self._cur_row = []
        elif t in ("th", "td") and self._cur_row is not None:
            self._in_cell = True
            self._cell_buf = []

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0 or self._table_depth != 1:
            return
        if self._in_caption:
            self._caption_buf.append(data)
        elif self._in_cell:
            self._cell_buf.append(data)

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("script", "style", "template"):
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if self._skip_depth > 0 or self._table_depth == 0:
            return
        if t == "table":
            if self._table_depth == 1 and self._cur_table is not None:
                self.tables.append(self._cur_table)
                self._cur_table = None
                self._cur_row = None
                self._in_cell = False
                self._in_caption = False
                self._section = ""
            self._table_depth -= 1
            return
        if self._table_depth != 1 or self._cur_table is None:
            return
        if t == "caption" and self._in_caption:
            self._cur_table["caption"] = " ".join("".join(self._caption_buf).split()).strip()
            self._in_caption = False
        elif t in ("th", "td") and self._in_cell and self._cur_row is not None:
            self._cur_row.append(" ".join("".join(self._cell_buf).split()).strip())
            self._in_cell = False
        elif t == "tr" and self._cur_row is not None:
            if self._cur_row:
                if self._section == "thead":
                    if not self._cur_table["headers"]:
                        self._cur_table["headers"] = self._cur_row
                elif self._section != "tfoot":
                    self._cur_table["rows"].append(self._cur_row)
            self._cur_row = None
        elif t in ("thead", "tbody", "tfoot"):
            self._section = ""


def _parse_table_cell_number(text: str) -> float | None:
    cleaned = text.strip()
    if not cleaned or cleaned in ("-", "–", "—", "−"):
        return None
    normalized = cleaned.replace("\u2212", "-").replace("\u00a0", "").replace("\u2009", "").replace(" ", "")
    if normalized.endswith("%"):
        normalized = normalized[:-1]
    if not normalized or not _STRICT_NUM_RE.fullmatch(normalized):
        return None
    if normalized.count(".") > 1:
        parts = normalized.lstrip("+-").split(",")[0].split(".")
        if any(len(p) != 3 for p in parts[1:]):
            return None
    parsed = tun_core.to_number(normalized)
    if parsed is None:
        return None
    fv = float(parsed)
    return fv if math.isfinite(fv) else None


def _extract_table_numeric_cells(html_text: str) -> tuple[int, dict[str, float]]:
    parser = _VisibleTableParser()
    parser.feed(html_text)
    cells: dict[str, float] = {}
    multi_table = len(parser.tables) > 1
    for t_idx, tbl in enumerate(parser.tables, 1):
        headers, rows = tbl["headers"], tbl["rows"]
        if not headers and rows:
            first = rows[0]
            if len(first) > 1 and all(_parse_table_cell_number(c) is None for c in first[1:]):
                headers, rows = first, rows[1:]
        row_label_counts: Counter[str] = Counter()
        for row in rows:
            if len(row) < 2:
                continue
            raw_label = row[0].strip()
            if not raw_label:
                continue
            row_label_counts[raw_label] += 1
            occ = row_label_counts[raw_label]
            row_label = raw_label if occ == 1 else f"{raw_label} #{occ}"
            num_entries = [(i, v) for i in range(1, len(row)) if (v := _parse_table_cell_number(row[i])) is not None]
            for c_idx, val in num_entries:
                col_hdr = headers[c_idx].strip() if c_idx < len(headers) and headers[c_idx].strip() else f"col {c_idx}"
                base_key = row_label if len(num_entries) == 1 and len(row) == 2 else f"{row_label} · {col_hdr}"
                key = f"#{t_idx} {base_key}" if (base_key in cells and multi_table) else base_key
                dup_n = 2
                while key in cells:
                    key = f"{base_key} #{dup_n}"
                    dup_n += 1
                cells[key] = _clean_float(val)
    return len(parser.tables), cells


def _diff_generic(old_html: str, new_html: str, old_size: int, new_size: int, threshold_pct: float) -> dict[str, Any]:
    t_old, old_cells = _extract_table_numeric_cells(old_html)
    t_new, new_cells = _extract_table_numeric_cells(new_html)
    cell_diff = _diff_numeric_map(old_cells, new_cells, threshold_pct)
    major_movers = [m for m in cell_diff["moved"] if m["major"]]
    return {
        "has_changes": bool(cell_diff["moved"] or cell_diff["added"] or cell_diff["removed"]),
        "has_major": bool(major_movers),
        "summary_counts": {
            "unit_nb_singular": "tabellcelle",
            "unit_nb_plural": "tabellceller",
            "unit_en_singular": "table cell",
            "unit_en_plural": "table cells",
            "moved": len(cell_diff["moved"]),
            "major": len(major_movers),
            "added": len(cell_diff["added"]),
            "removed": len(cell_diff["removed"]),
            "unchanged": len(cell_diff["unchanged"]),
        },
        "largest_mover": cell_diff["moved"][0] if cell_diff["moved"] else None,
        "headline": [
            _headline_entry("size_bytes", "Filstørrelse (bytes)", "File size (bytes)", old_size, new_size),
            _headline_entry("table_cells", "Tallceller i tabell", "Numeric table cells", len(old_cells), len(new_cells)),
        ],
        "movers": cell_diff["moved"],
        "major_movers": major_movers,
        "added": cell_diff["added"],
        "removed": cell_diff["removed"],
        "unchanged_count": len(cell_diff["unchanged"]),
        "details": {"tables_old": t_old, "tables_new": t_new, "table_cells": cell_diff},
    }


# ---------------------------------------------------------------------------
# Public diff entrypoint
# ---------------------------------------------------------------------------

def _read_artefact_html(path: pathlib.Path) -> tuple[str, str, int]:
    if not path.exists():
        tun_core.die(f"{path}: file not found")
    if path.is_dir():
        tun_core.die(f"{path}: is a directory; pass a Tún .html artefact file")
    try:
        text = path.read_text(encoding="utf-8")
        size = path.stat().st_size
    except (OSError, UnicodeDecodeError) as exc:
        tun_core.die(f"{path}: could not read UTF-8 HTML file ({exc})")
    kind = tun_artefact.detect_html_kind(text)
    if kind == "unknown":
        tun_core.die(
            f"{path}: not a recognized Tún HTML artefact "
            "(missing PROVENANCE comment and known artefact payload)"
        )
    return text, kind, size


def diff_artefacts(
    old_path: pathlib.Path | str,
    new_path: pathlib.Path | str,
    *,
    threshold_pct: float = 10.0,
) -> dict[str, Any]:
    """Compare two Tún HTML artefacts of the same kind and return a structured diff report."""
    if not _is_finite_num(threshold_pct) or float(threshold_pct) < 0:
        tun_core.die(f"--threshold must be a finite number >= 0 (got {threshold_pct!r})")

    p_old, p_new = pathlib.Path(old_path), pathlib.Path(new_path)
    old_html, old_kind, old_size = _read_artefact_html(p_old)
    new_html, new_kind, new_size = _read_artefact_html(p_new)

    if old_kind != new_kind:
        tun_core.die(
            f"cannot diff different artefact kinds: {p_old.name} is {old_kind!r}, "
            f"{p_new.name} is {new_kind!r}"
        )

    old_prov = tun_artefact.extract_provenance(old_html)
    new_prov = tun_artefact.extract_provenance(new_html)
    prov_diff = _diff_provenance(old_prov, new_prov)
    thr = float(threshold_pct)

    if old_kind == "dashboard":
        body = _diff_dashboards(p_old, old_html, p_new, new_html, thr)
    elif old_kind == "register":
        body = _diff_registers(p_old, old_html, p_new, new_html, thr)
    elif old_kind == "calculator":
        body = _diff_calculators(p_old, old_html, p_new, new_html, thr)
    elif old_kind == "project_room":
        body = _diff_project_rooms(old_html, new_html, thr)
    else:
        body = _diff_generic(old_html, new_html, old_size, new_size, thr)

    return {
        "schema_version": 1,
        "kind": old_kind,
        "threshold_pct": thr,
        "old": {
            "path": str(p_old),
            "name": p_old.name,
            "title": _extract_title(old_html, p_old.stem),
            "lang": _extract_lang(old_html),
            "size_bytes": old_size,
            "provenance": old_prov,
        },
        "new": {
            "path": str(p_new),
            "name": p_new.name,
            "title": _extract_title(new_html, p_new.stem),
            "lang": _extract_lang(new_html),
            "size_bytes": new_size,
            "provenance": new_prov,
        },
        "size_delta_bytes": new_size - old_size,
        "provenance_diff": prov_diff,
        **body,
    }


# ---------------------------------------------------------------------------
# Number & summary formatting (nb / en)
# ---------------------------------------------------------------------------

def _fmt_num(value: float | int | None, lang: str, decimals: int | None = None) -> str:
    if value is None:
        return "–"
    fv = float(value)
    neg, afv = fv < 0, abs(fv)
    if decimals is None:
        raw = f"{int(round(afv)):,}" if afv.is_integer() else f"{afv:,.2f}".rstrip("0").rstrip(".")
    else:
        raw = f"{afv:,.{decimals}f}"
    if lang == "nb":
        raw = raw.replace(",", " ").replace(".", ",")
    return ("\u2212" if neg else "") + raw


def _fmt_signed(value: float | int | None, lang: str, decimals: int | None = None) -> str:
    if value is None:
        return "–"
    fv = float(value)
    if abs(fv) < FLAT_EPSILON:
        return _fmt_num(0, lang, decimals)
    return ("+" if fv > 0 else "") + _fmt_num(fv, lang, decimals)


def _fmt_pct(pct: float | None, lang: str, *, signed: bool = True) -> str:
    if pct is None:
        return "ny" if lang == "nb" else "n/a"
    fv = float(pct)
    prefix = "+" if (signed and fv > 0) else ("\u2212" if fv < 0 else "")
    raw = f"{abs(fv):.1f}"
    return f"{prefix}{raw.replace('.', ',')} %" if lang == "nb" else f"{prefix}{raw}%"


def _fmt_threshold(threshold_pct: float, lang: str) -> str:
    fv = float(threshold_pct)
    txt = str(int(fv)) if fv.is_integer() else (f"{fv:.1f}".replace(".", ",") if lang == "nb" else f"{fv:.1f}")
    return f"{txt} %" if lang == "nb" else f"{txt}%"


def _mover_display_label(mover: dict[str, Any], lang: str) -> str:
    key = "label_nb" if lang == "nb" else "label_en"
    return str(mover.get(key) or mover.get("key", ""))


def headline_sentence(report: dict[str, Any], lang: str = "nb") -> str:
    """Return the one-line reader verdict sentence in Norwegian (`nb`) or English (`en`)."""
    if lang not in ("nb", "en"):
        lang = "nb"
    counts = report["summary_counts"]
    moved, major = int(counts["moved"]), int(counts["major"])
    added, removed = int(counts["added"]), int(counts["removed"])
    thr = _fmt_threshold(report["threshold_pct"], lang)

    if not report["has_changes"]:
        return "Ingen tallendringer funnet." if lang == "nb" else "No numeric changes detected."

    unit = (
        counts["unit_nb_singular"] if moved == 1 else counts["unit_nb_plural"]
    ) if lang == "nb" else (
        counts["unit_en_singular"] if moved == 1 else counts["unit_en_plural"]
    )

    if moved > 0:
        top = report.get("largest_mover")
        if top is not None:
            top_name = _mover_display_label(top, lang)
            top_mag = _fmt_pct(top["pct"], lang, signed=True) if top.get("pct") is not None else _fmt_signed(top.get("delta"), lang)
            if lang == "nb":
                return f"{moved} {unit} endret seg, {major} med minst {thr} (størst: {top_name} {top_mag})."
            return f"{moved} {unit} moved, {major} by at least {thr} (largest: {top_name} {top_mag})."
        if lang == "nb":
            return f"{moved} {unit} endret seg, {major} med minst {thr}."
        return f"{moved} {unit} moved, {major} by at least {thr}."

    if report["kind"] == "project_room":
        det = report["details"]
        ms_c = sum(len(det["milestones"][k]) for k in ("changed", "added", "removed"))
        dec_c = sum(len(det["decisions"][k]) for k in ("changed", "added", "removed"))
        rsk_c = sum(len(det["risks"][k]) for k in ("changed", "added", "removed"))
        if lang == "nb":
            return f"Prosjektrom oppdatert: {ms_c} milepæl-endring(er), {dec_c} beslutnings-endring(er), {rsk_c} risiko-endring(er)."
        return f"Project room updated: {ms_c} milestone change(s), {dec_c} decision change(s), {rsk_c} risk change(s)."

    if added == 0 and removed == 0:
        if lang == "nb":
            return "Strukturelle eller tekstlige endringer funnet (ingen eksisterende tall endret seg)."
        return "Structural or text changes detected (no existing numeric items moved)."

    if lang == "nb":
        return f"Ingen eksisterende {counts['unit_nb_plural']} endret seg; {added} lagt til, {removed} fjernet."
    return f"No existing {counts['unit_en_plural']} moved; {added} added, {removed} removed."


def _format_mover_line(m: dict[str, Any], lang: str, prefix: str) -> str:
    nb = lang == "nb"
    lbl = _mover_display_label(m, lang)
    unit = f" {m['unit']}" if m.get("unit") else ""
    pct_part = f", {_fmt_pct(m['pct'], lang)}" if m.get("pct") is not None else ""
    f_tag = (" [formel endret]" if nb else " [formula changed]") if m.get("formula_changed") else ""
    return (
        f"  {prefix} {lbl:<22}: {_fmt_num(m['old'], lang)}{unit} -> {_fmt_num(m['new'], lang)}{unit} "
        f"({_fmt_signed(m['delta'], lang)}{unit}{pct_part}){f_tag}"
    )


def format_summary(report: dict[str, Any], lang: str = "nb") -> str:
    """Format a complete, scannable plain-text diff summary for human review."""
    if lang not in ("nb", "en"):
        lang = "nb"
    nb = lang == "nb"
    thr = _fmt_threshold(report["threshold_pct"], lang)
    kind_pair = _KIND_LABELS.get(report["kind"], (report["kind"], report["kind"]))
    kind_label = kind_pair[0] if nb else kind_pair[1]

    lines: list[str] = [headline_sentence(report, lang)]

    lines.extend([
        "",
        "Sporbarhet:" if nb else "Provenance:",
        f"  {'Type' if nb else 'Kind':<14}: {kind_label} ({report['kind']})",
        f"  {'Før' if nb else 'Before':<14}: {report['old']['name']} ({report['old']['title']})",
        f"  {'Etter' if nb else 'After':<14}: {report['new']['name']} ({report['new']['title']})",
    ])
    if report["provenance_diff"]:
        for item in report["provenance_diff"]:
            lbl = item["label_nb"] if nb else item["label_en"]
            lines.append(f"  {lbl:<14}: {item['old'] or '–'} -> {item['new'] or '–'}")
    else:
        lines.append("  " + ("Ingen endringer i sporbarhetsfeltene." if nb else "No provenance field changes."))

    if report["headline"]:
        lines.extend(["", "Hovedtall:" if nb else "Headline numbers:"])
        for h in report["headline"]:
            lbl = h["label_nb"] if nb else h["label_en"]
            unit = f" {h['unit']}" if h.get("unit") else ""
            pct_part = f", {_fmt_pct(h['pct'], lang)}" if h.get("pct") is not None else ""
            lines.append(
                f"  {lbl:<22}: {_fmt_num(h['old'], lang)}{unit} -> {_fmt_num(h['new'], lang)}{unit} "
                f"({_fmt_signed(h['delta'], lang)}{unit}{pct_part})"
            )

    majors = report["major_movers"]
    minor = [m for m in report["movers"] if not m["major"]]
    if majors:
        lines.extend(["", f"Største endringer (>= {thr}):" if nb else f"Major movers (>= {thr}):"])
        lines.extend(_format_mover_line(m, lang, "!") for m in majors)
    if minor:
        lines.extend(["", f"Andre endringer (< {thr}):" if nb else f"Other movers (< {thr}):"])
        lines.extend(_format_mover_line(m, lang, " ") for m in minor[:15])
        if len(minor) > 15:
            lines.append(f"    ... (+{len(minor) - 15} {'flere' if nb else 'more'})")

    if report["added"] or report["removed"]:
        lines.extend(["", "Lagt til / Fjernet:" if nb else "Added / Removed:"])
        for item in report["added"][:15]:
            val_txt = f": {_fmt_num(item['new'], lang)}" if item.get("new") is not None else ""
            lines.append(f"  + {item['key']}{val_txt} ({'ny' if nb else 'added'})")
        if len(report["added"]) > 15:
            lines.append(f"  + ... (+{len(report['added']) - 15} {'flere lagt til' if nb else 'more added'})")
        for item in report["removed"][:15]:
            val_txt = f": {_fmt_num(item['old'], lang)}" if item.get("old") is not None else ""
            lines.append(f"  - {item['key']}{val_txt} ({'fjernet' if nb else 'removed'})")
        if len(report["removed"]) > 15:
            lines.append(f"  - ... (+{len(report['removed']) - 15} {'flere fjernet' if nb else 'more removed'})")

    kind, det = report["kind"], report["details"]
    if kind == "dashboard" and det.get("periods"):
        per = det["periods"]
        if per["moved"] or per["added"] or per["removed"]:
            lines.extend(["", f"Perioder ({per['column']}):" if nb else f"Periods ({per['column']}):"])
            for m in per["moved"][:10]:
                pct_part = f", {_fmt_pct(m['pct'], lang)}" if m.get("pct") is not None else ""
                lines.append(
                    f"  {'!' if m['major'] else ' '} {m['key']:<18}: {_fmt_num(m['old'], lang)} -> "
                    f"{_fmt_num(m['new'], lang)} ({_fmt_signed(m['delta'], lang)}{pct_part})"
                )
            for item in per["added"][:5]:
                lines.append(f"  + {item['key']:<18}: {_fmt_num(item['new'], lang)} ({'ny' if nb else 'added'})")
            for item in per["removed"][:5]:
                lines.append(f"  - {item['key']:<18}: {_fmt_num(item['old'], lang)} ({'fjernet' if nb else 'removed'})")

    elif kind == "register":
        if det["added_columns"] or det["removed_columns"]:
            lines.extend(["", "Kolonneendringer:" if nb else "Column changes:"])
            for col in det["added_columns"]:
                lines.append(f"  + {col} ({'ny kolonne' if nb else 'added column'})")
            for col in det["removed_columns"]:
                lines.append(f"  - {col} ({'fjernet kolonne' if nb else 'removed column'})")
        if det["changed_rows"]:
            lines.extend(["", f"Endrede rader ({len(det['changed_rows'])}):" if nb else f"Changed rows ({len(det['changed_rows'])}):"])
            for row_chg in det["changed_rows"][:10]:
                parts = [f"{c['column']}: {c['old']} -> {c['new']}" for c in row_chg["changes"]]
                lines.append(f"  ~ {row_chg['key']}: {'; '.join(parts)}")
            if len(det["changed_rows"]) > 10:
                lines.append(f"  ~ ... (+{len(det['changed_rows']) - 10} {'flere' if nb else 'more'})")

    elif kind == "calculator":
        inp = det["inputs"]
        if inp["added"] or inp["removed"] or inp["changed"]:
            lines.extend(["", "Endringer i forutsetninger:" if nb else "Input parameter changes:"])
            for item in inp["changed"]:
                parts = [f"{f}: {v['old']} -> {v['new']}" for f, v in item["changes"].items()]
                lines.append(f"  ~ {item['label']} ({item['id']}): {', '.join(parts)}")
            for item in inp["added"]:
                lines.append(f"  + {item['label']} ({item['id']}): default={item['default']}")
            for item in inp["removed"]:
                lines.append(f"  - {item['label']} ({item['id']})")
        if det["outputs"]["formula_changes"]:
            lines.extend(["", "Endrede formler:" if nb else "Formula changes:"])
            for fc in det["outputs"]["formula_changes"]:
                lines.append(f"  ~ {fc['label']} ({fc['id']}): {fc['old_formula']} -> {fc['new_formula']}")
        pr = det["presets"]
        if pr["added"] or pr["removed"] or pr["changed"]:
            lines.extend(["", "Endringer i scenarier (presets):" if nb else "Preset changes:"])
            for p in pr["added"]:
                lines.append(f"  + {p['label']} ({p['id']})")
            for p in pr["removed"]:
                lines.append(f"  - {p['label']} ({p['id']})")
            for p in pr["changed"]:
                lines.append(f"  ~ {p['label']} ({p['id']})")

    elif kind == "project_room":
        for sec_key, lbl_nb, lbl_en in (("milestones", "Milepæler", "Milestones"), ("decisions", "Beslutninger", "Decisions"), ("risks", "Risikoer", "Risks")):
            sec = det[sec_key]
            if sec["changed"] or sec["added"] or sec["removed"]:
                lines.extend(["", f"{lbl_nb}:" if nb else f"{lbl_en}:"])
                for ch in sec["changed"]:
                    parts = [f"{f}: {v['old']} -> {v['new']}" for f, v in ch["changes"].items()]
                    lines.append(f"  ~ {ch['id']} ({ch['title']}): {', '.join(parts)}")
                for item in sec["added"]:
                    lines.append(f"  + {item['id']} ({item['title']}) [{item.get('status', '')}]")
                for item in sec["removed"]:
                    lines.append(f"  - {item['id']} ({item['title']})")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Self-contained zero-JS HTML diff report (--out diff.html)
# ---------------------------------------------------------------------------

def _delta_css_class(delta: float | int | None) -> str:
    if delta is None or abs(float(delta)) < FLAT_EPSILON:
        return ""
    return " is-pos" if float(delta) > 0 else " is-neg"


def _html_list_card(sec_id: str, heading: str, items: list[str]) -> str:
    return (
        f'  <section class="card" aria-labelledby="{sec_id}">\n'
        f'    <h2 id="{sec_id}">{_esc(heading)}</h2>\n'
        '    <ul class="diff-list">\n' + "\n".join(items) + "\n    </ul>\n  </section>"
    )


def _html_table_card(sec_id: str, heading: str, headers: list[tuple[str, str]], rows: list[str]) -> str:
    th_parts = []
    for lbl, cls in headers:
        cls_attr = f' class="{cls}"' if cls else ""
        th_parts.append(f'<th scope="col"{cls_attr}>{_esc(lbl)}</th>')
    th_html = "".join(th_parts)
    return (
        f'  <section class="card" aria-labelledby="{sec_id}">\n'
        f'    <h2 id="{sec_id}">{_esc(heading)}</h2>\n'
        '    <div class="table-wrap">\n'
        f'      <table aria-labelledby="{sec_id}">\n'
        f'        <thead><tr>{th_html}</tr></thead>\n'
        '        <tbody>\n' + "\n".join(rows) + "\n        </tbody>\n"
        '      </table>\n    </div>\n  </section>'
    )


def render_diff_html(
    report: dict[str, Any],
    *,
    lang: str = "nb",
    title: str = "",
    favicon: str | pathlib.Path | None = None,
    no_tun_hint: bool = False,
) -> str:
    """Render a self-contained, zero-JS HTML diff report on the shared colour seam."""
    if lang not in ("nb", "en"):
        lang = "nb"
    nb = lang == "nb"
    thr = _fmt_threshold(report["threshold_pct"], lang)
    verdict = headline_sentence(report, lang)
    kind_pair = _KIND_LABELS.get(report["kind"], (report["kind"], report["kind"]))
    kind_label = kind_pair[0] if nb else kind_pair[1]

    eff_title = title.strip() or (
        f"Endringsrapport: {report['new']['title']}" if nb else f"Diff report: {report['new']['title']}"
    )
    subtitle = (
        f"{kind_label} · {report['old']['name']} → {report['new']['name']} · Terskel {thr}"
        if nb else
        f"{kind_label} · {report['old']['name']} → {report['new']['name']} · Threshold {thr}"
    )

    box_cls = "summary-box has-major" if report["has_major"] else "summary-box"
    sections: list[str] = [f'  <div class="{box_cls}" role="status">{_esc(verdict)}</div>']

    if report["headline"]:
        before_lbl = "Før" if nb else "Before"
        kpi_cards: list[str] = []
        for h in report["headline"]:
            lbl = h["label_nb"] if nb else h["label_en"]
            unit = f" {h['unit']}" if h.get("unit") else ""
            pct_txt = f" ({_fmt_pct(h['pct'], lang)})" if h.get("pct") is not None else ""
            kpi_cards.append(
                "    <li>"
                f'<span class="kpi-label">{_esc(lbl)}</span>'
                f'<span class="kpi-val">{_esc(_fmt_num(h["new"], lang) + unit)}</span>'
                f'<span class="kpi-sub">{_esc(before_lbl)}: {_esc(_fmt_num(h["old"], lang) + unit)} · '
                f'{_esc(_fmt_signed(h["delta"], lang) + unit + pct_txt)}</span></li>'
            )
        sections.append('  <ul class="kpis">\n' + "\n".join(kpi_cards) + "\n  </ul>")

    if report["movers"]:
        rows_html: list[str] = []
        for m in report["movers"]:
            lbl = _mover_display_label(m, lang)
            unit = f" {m['unit']}" if m.get("unit") else ""
            d_cls = _delta_css_class(m["delta"])
            badge = (
                f'<span class="badge badge-major">{_esc("Stor endring" if nb else "Major")}</span>'
                if m["major"]
                else f'<span class="badge badge-muted">{_esc("Endret" if nb else "Moved")}</span>'
            )
            if m.get("formula_changed"):
                badge += f' <span class="badge badge-info">{_esc("Formel" if nb else "Formula")}</span>'
            rows_html.append(
                f"        <tr><td>{_esc(lbl)}</td>"
                f'<td class="num">{_esc(_fmt_num(m["old"], lang) + unit)}</td>'
                f'<td class="num">{_esc(_fmt_num(m["new"], lang) + unit)}</td>'
                f'<td class="num{d_cls}">{_esc(_fmt_signed(m["delta"], lang) + unit)}</td>'
                f'<td class="num{d_cls}">{_esc(_fmt_pct(m["pct"], lang))}</td>'
                f"<td>{badge}</td></tr>"
            )
        sections.append(_html_table_card(
            "movers-h",
            f"Endringer (terskel {thr})" if nb else f"Movers (threshold {thr})",
            [
                ("Nøkkel" if nb else "Key", ""),
                ("Før" if nb else "Before", "num"),
                ("Etter" if nb else "After", "num"),
                ("Endring" if nb else "Delta", "num"),
                ("Prosent" if nb else "Percent", "num"),
                ("Vurdering" if nb else "Status", ""),
            ],
            rows_html,
        ))

    if report["added"] or report["removed"]:
        ar_items: list[str] = []
        for item in report["added"]:
            val_txt = f" — {_fmt_num(item['new'], lang)}" if item.get("new") is not None else ""
            ar_items.append(
                f'      <li><span class="badge badge-ok">{_esc("Lagt til" if nb else "Added")}</span> '
                f'{_esc(item["key"] + val_txt)}</li>'
            )
        for item in report["removed"]:
            val_txt = f" — {_fmt_num(item['old'], lang)}" if item.get("old") is not None else ""
            ar_items.append(
                f'      <li><span class="badge badge-major">{_esc("Fjernet" if nb else "Removed")}</span> '
                f'{_esc(item["key"] + val_txt)}</li>'
            )
        sections.append(_html_list_card("added-removed-h", "Lagt til og fjernet" if nb else "Added and removed", ar_items))

    kind, det = report["kind"], report["details"]
    if kind == "dashboard" and det.get("periods"):
        per = det["periods"]
        if per["moved"] or per["added"] or per["removed"]:
            p_rows: list[str] = []
            for m in per["moved"]:
                d_cls = _delta_css_class(m["delta"])
                p_rows.append(
                    f"        <tr><td>{_esc(m['key'])}</td>"
                    f'<td class="num">{_esc(_fmt_num(m["old"], lang))}</td>'
                    f'<td class="num">{_esc(_fmt_num(m["new"], lang))}</td>'
                    f'<td class="num{d_cls}">{_esc(_fmt_signed(m["delta"], lang))}</td>'
                    f'<td class="num{d_cls}">{_esc(_fmt_pct(m["pct"], lang))}</td></tr>'
                )
            for item in per["added"]:
                p_rows.append(
                    f"        <tr><td>{_esc(item['key'])}</td>"
                    '<td class="num">–</td>'
                    f'<td class="num">{_esc(_fmt_num(item["new"], lang))}</td>'
                    f'<td class="num is-pos">{_esc(_fmt_signed(item["new"], lang))}</td>'
                    f'<td class="num">{_esc("ny" if nb else "added")}</td></tr>'
                )
            for item in per["removed"]:
                p_rows.append(
                    f"        <tr><td>{_esc(item['key'])}</td>"
                    f'<td class="num">{_esc(_fmt_num(item["old"], lang))}</td>'
                    '<td class="num">–</td>'
                    f'<td class="num is-neg">{_esc(_fmt_signed(-item["old"], lang))}</td>'
                    f'<td class="num">{_esc("fjernet" if nb else "removed")}</td></tr>'
                )
            sections.append(_html_table_card(
                "periods-h",
                f"Perioder ({per['column']})" if nb else f"Periods ({per['column']})",
                [
                    (per["column"], ""),
                    ("Før" if nb else "Before", "num"),
                    ("Etter" if nb else "After", "num"),
                    ("Endring" if nb else "Delta", "num"),
                    ("Prosent" if nb else "Percent", "num"),
                ],
                p_rows,
            ))

    elif kind == "register":
        if det["added_columns"] or det["removed_columns"]:
            col_items = [
                f'      <li><span class="badge badge-ok">{_esc("Ny kolonne" if nb else "Added column")}</span> '
                f'<span class="mono">{_esc(col)}</span></li>'
                for col in det["added_columns"]
            ] + [
                f'      <li><span class="badge badge-major">{_esc("Fjernet kolonne" if nb else "Removed column")}</span> '
                f'<span class="mono">{_esc(col)}</span></li>'
                for col in det["removed_columns"]
            ]
            sections.append(_html_list_card("reg-cols-h", "Kolonneendringer" if nb else "Column changes", col_items))
        if det["changed_rows"]:
            reg_lines: list[str] = []
            for rc in det["changed_rows"][:50]:
                parts = [f"{c['column']}: {c['old']} → {c['new']}" for c in rc["changes"]]
                reg_lines.append(f'      <li><span class="mono">{_esc(rc["key"])}</span>: {_esc("; ".join(parts))}</li>')
            sections.append(_html_list_card("reg-changed-h", "Endrede rader" if nb else "Changed rows", reg_lines))

    elif kind == "calculator":
        calc_lines: list[str] = []
        for item in det["inputs"]["added"]:
            def_txt = f" ({'standard' if nb else 'default'}={item['default']})" if item.get("default") is not None else ""
            calc_lines.append(
                f'      <li><span class="badge badge-ok">{_esc("Ny parameter" if nb else "Added input")}</span> '
                f'<span class="mono">{_esc(item["id"])}</span> — {_esc(item["label"])}{_esc(def_txt)}</li>'
            )
        for item in det["inputs"]["removed"]:
            calc_lines.append(
                f'      <li><span class="badge badge-major">{_esc("Fjernet parameter" if nb else "Removed input")}</span> '
                f'<span class="mono">{_esc(item["id"])}</span> — {_esc(item["label"])}</li>'
            )
        for item in det["inputs"]["changed"]:
            parts = [f"{f}: {v['old']} → {v['new']}" for f, v in item["changes"].items()]
            calc_lines.append(
                f'      <li><span class="badge badge-info">{_esc("Parameter" if nb else "Input")}</span> '
                f'<span class="mono">{_esc(item["id"])}</span> — {_esc(item["label"])}: {_esc(", ".join(parts))}</li>'
            )
        for fc in det["outputs"]["formula_changes"]:
            calc_lines.append(
                f'      <li><span class="badge badge-info">{_esc("Formel" if nb else "Formula")}</span> '
                f'{_esc(fc["label"])}: <span class="mono">{_esc(fc["old_formula"])}</span> → '
                f'<span class="mono">{_esc(fc["new_formula"])}</span></li>'
            )
        for p in det["presets"]["added"]:
            calc_lines.append(
                f'      <li><span class="badge badge-ok">{_esc("Nytt scenario" if nb else "Added preset")}</span> '
                f'<span class="mono">{_esc(p["id"])}</span> — {_esc(p["label"])}</li>'
            )
        for p in det["presets"]["removed"]:
            calc_lines.append(
                f'      <li><span class="badge badge-major">{_esc("Fjernet scenario" if nb else "Removed preset")}</span> '
                f'<span class="mono">{_esc(p["id"])}</span> — {_esc(p["label"])}</li>'
            )
        for p in det["presets"]["changed"]:
            calc_lines.append(
                f'      <li><span class="badge badge-info">{_esc("Endret scenario" if nb else "Changed preset")}</span> '
                f'<span class="mono">{_esc(p["id"])}</span> — {_esc(p["label"])}</li>'
            )
        if calc_lines:
            sections.append(_html_list_card(
                "model-h",
                "Modell-, parameter- og scenarioendringer" if nb else "Model, input and preset changes",
                calc_lines,
            ))

    elif kind == "project_room":
        pr_lines: list[str] = []
        for sec_key, lbl_nb, lbl_en in (("milestones", "Milepæl", "Milestone"), ("decisions", "Beslutning", "Decision"), ("risks", "Risiko", "Risk")):
            tag = lbl_nb if nb else lbl_en
            for ch in det[sec_key]["changed"]:
                parts = [f"{f}: {v['old']} → {v['new']}" for f, v in ch["changes"].items()]
                pr_lines.append(
                    f'      <li><span class="badge badge-info">{_esc(tag)}</span> '
                    f'<span class="mono">{_esc(ch["id"])}</span> {_esc(ch["title"])}: {_esc(", ".join(parts))}</li>'
                )
        if pr_lines:
            sections.append(_html_list_card("room-h", "Status- og elementendringer" if nb else "Status and item changes", pr_lines))

    prov_rows = [
        f'        <tr><td>{_esc("Fil" if nb else "File")}</td><td>{_esc(report["old"]["name"])}</td><td>{_esc(report["new"]["name"])}</td></tr>',
        f'        <tr><td>{_esc("Tittel" if nb else "Title")}</td><td>{_esc(report["old"]["title"])}</td><td>{_esc(report["new"]["title"])}</td></tr>',
    ] + [
        f"        <tr><td>{_esc(item['label_nb'] if nb else item['label_en'])}</td><td>{_esc(item['old'] or '–')}</td><td>{_esc(item['new'] or '–')}</td></tr>"
        for item in report["provenance_diff"]
    ]
    sections.append(_html_table_card(
        "prov-h",
        "Sporbarhet" if nb else "Provenance",
        [("Felt" if nb else "Field", ""), ("Før" if nb else "Before", ""), ("Etter" if nb else "After", "")],
        prov_rows,
    ))

    # Load templates/diff-report.html via tun_page.prepare_template (preserves Artefact Exception v1.1 header).
    brand_args = argparse.Namespace(favicon=favicon, no_tun_hint=no_tun_hint)
    skeleton, token_css = tun_page.prepare_template(TEMPLATE, brand_args, {}, auto_dark=True)
    _, palette_source = tun_tokens.palette_path()

    built = build_stamp.naive()
    new_path = pathlib.Path(report["new"]["path"])
    extracted = build_stamp.from_mtime(new_path, "%Y-%m-%d %H:%M", aware=False) if new_path.is_file() else built
    source_desc = f"{report['old']['name']} vs {report['new']['name']} ({tun_tokens.provenance_label(palette_source)})"
    req_by = report["new"]["provenance"].get("requested_by") or tun_core.NOT_STATED

    return tun_core.fill_template(
        skeleton,
        {
            "HTML_LANG": lang,
            "TOKEN_CSS": token_css,
            "TITLE": _esc(eff_title),
            "TITLE_COMMENT": _esc_comment(eff_title),
            "SUBTITLE": _esc(subtitle),
            "SOURCE_COMMENT": _esc_comment(source_desc),
            "EXTRACT_TIMESTAMP": _esc_comment(extracted),
            "BUILD_TIMESTAMP": _esc(built),
            "REQUESTED_BY_COMMENT": _esc_comment(req_by),
            "RECORDS_COMMENT": _esc_comment(verdict),
            "MAIN_HTML": "\n".join(sections),
            "FOOTER_NOTE": _esc(
                "Selvstendig endringsrapport uten skript. Sammenligner to Tún-artifakter før publisering."
                if nb else
                "Self-contained zero-script diff report. Compares two Tún artefacts before publishing."
            ),
            "FOOTER_SOURCE": _esc(f"{report['old']['name']} → {report['new']['name']}"),
            "FOOTER_BUILT": _esc("Bygget" if nb else "Built"),
        },
        check_leftover=True,
    )


def write_diff_html(
    report: dict[str, Any],
    out_path: pathlib.Path,
    *,
    lang: str = "nb",
    title: str = "",
    favicon: str | pathlib.Path | None = None,
    no_tun_hint: bool = False,
) -> float:
    """Render and write a self-contained diff HTML report via `tun_page.write_page`."""
    out = pathlib.Path(out_path)
    if out.exists() and out.is_dir():
        tun_core.die(f"--out {out} is a directory; pass an .html file path")
    for src_key in ("old", "new"):
        src_p = pathlib.Path(report[src_key]["path"])
        try:
            if src_p.resolve() == out.resolve():
                tun_core.die(f"--out {out} must not overwrite input artefact {src_p}")
        except OSError:
            pass
    page = render_diff_html(report, lang=lang, title=title, favicon=favicon, no_tun_hint=no_tun_hint)
    return tun_page.write_page(out, page)


# ---------------------------------------------------------------------------
# CLI entrypoint
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Compare two builds of a Tún HTML artefact and report what changed."
    )
    ap.add_argument("old", type=pathlib.Path, help="earlier Tún .html artefact")
    ap.add_argument("new", type=pathlib.Path, help="newer Tún .html artefact")
    ap.add_argument(
        "--threshold",
        type=float,
        default=10.0,
        metavar="PCT",
        help="percentage threshold for flagging major movers (default: 10)",
    )
    ap.add_argument(
        "--lang",
        choices=("nb", "en"),
        default="nb",
        help="language for human summary and HTML report (default: nb)",
    )
    ap.add_argument("--json", dest="as_json", action="store_true", help="print full diff report as JSON")
    ap.add_argument("--out", type=pathlib.Path, default=None, metavar="DIFF_HTML",
                    help="write a self-contained zero-JS HTML diff report to this path")
    ap.add_argument("--title", default="", help="optional custom title for --out HTML report")
    ap.add_argument(
        "--fail-on-major",
        action="store_true",
        help="exit 1 if any mover meets or exceeds --threshold percent",
    )
    tun_brand.add_arguments(ap)
    args = ap.parse_args(argv)

    report = diff_artefacts(args.old, args.new, threshold_pct=args.threshold)

    if args.out is not None:
        write_diff_html(
            report,
            args.out,
            lang=args.lang,
            title=args.title,
            favicon=args.favicon,
            no_tun_hint=args.no_tun_hint,
        )

    if args.as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    else:
        print(format_summary(report, lang=args.lang))
        if args.out is not None:
            print()
            print(f"{'Skrev rapport' if args.lang == 'nb' else 'Wrote report'}: {args.out}")

    return 1 if (args.fail_on_major and report["has_major"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
