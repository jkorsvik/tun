#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Unified stdlib front-door CLI for Tún: inspect data, list shapes, build, verify, compose."""
from __future__ import annotations

import argparse
import ast
import datetime as dt
import inspect
import json
import pathlib
import re
import shlex
import subprocess
import sys
import tempfile
from collections import Counter
from typing import Any

TOOLS_DIR = pathlib.Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import build_preview_card  # noqa: E402
import export_pptx  # noqa: E402
import tun_artefact  # noqa: E402
import tun_core  # noqa: E402
import tun_diff  # noqa: E402
import tun_manifest  # noqa: E402
import tun_refresh  # noqa: E402
import tun_schedule  # noqa: E402
import tun_split  # noqa: E402

SHAPE_ALIASES: dict[str, str] = {
    "cube": "cube_dashboard",
    "survey": "survey_dashboard",
    "deck": "slide_deck",
    "slides": "slide_deck",
    "process": "process_diagram",
    "compare": "comparison",
    "onepager": "one_pager",
    "one_pager": "onepager",
    "workbook": "workbook",
    "scenario": "calculator",
    "projectroom": "project_room",
    "workspace": "folder_workspace",
    "folder-workspace": "folder_workspace",
    "print_pack": "pack",
    "printpack": "pack",
    "briefing_pack": "pack",
    "sparkline": "sparkline_register",
    "sparklines": "sparkline_register",
    "interval": "interval_chart",
    "intervals": "interval_chart",
    "choropleth": "map",
    "county_map": "map",
    "region_map": "map",
}

AUTO_SHAPES: tuple[str, ...] = (
    "dashboard",
    "register",
    "cube_dashboard",
    "timeline",
    "scorecard",
    "survey_dashboard",
)

_DATE_PATTERNS = (
    re.compile(r"^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:?\d{2})?)?$"),
    re.compile(r"^\d{4}-\d{2}$"),
    re.compile(r"^\d{2}\.\d{2}\.\d{4}$"),
    re.compile(r"^\d{4}/\d{2}/\d{2}$"),
    re.compile(r"^\d{2}/\d{2}/\d{4}$"),
    re.compile(r"^\d{4}-Q[1-4]$", re.IGNORECASE),
)
_ISO_MONTH_RE = re.compile(r"^\d{4}-(?:0[1-9]|1[0-2])$")
_ISO_DATE_RE = re.compile(r"^\d{4}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])$")

_START_TOKENS = ("start", "fra", "from", "begin", "startdato", "start_date")
_END_TOKENS = ("end", "slutt", "til", "to", "finish", "sluttdato", "end_date", "due")
_TARGET_TOKENS = ("maal", "mal", "mål", "target", "budsj", "budget", "goal")
_ACTUAL_TOKENS = ("faktisk", "actual", "verdi", "value", "resultat", "result", "tall")
_METRIC_TOKENS = ("kpi", "metric", "indikator", "indicator", "maaltall", "måltall")
_STATUS_TOKENS = ("status", "retning", "direction", "ampel", "rag")
_UNIT_TOKENS = ("unit", "enhet", "units", "enheter")
_DIRECTION_TOKENS = ("direction", "retning")
_TL_TASK_TOKENS = ("task", "oppgave", "milepael", "milepæl", "aktivitet", "activity", "tiltak", "navn", "name", "tittel", "title")
_TL_GROUP_TOKENS = ("group", "gruppe", "fase", "phase")
_TL_OWNER_TOKENS = ("owner", "ansvarlig", "eier")
_TL_STATUS_TOKENS = ("status", "tilstand")
_QUESTION_TOKENS = ("sporsmal", "spørsmål", "question", "spm")
_ANSWER_TOKENS = ("svar", "answer", "response", "valg")
_MEASURE_PREF_TOKENS = (
    "belop", "beløp", "amount", "verdi", "value", "sum", "total",
    "salg", "sales", "revenue", "omsetning", "kost", "cost",
)
_ID_TOKENS = (
    "id", "nr", "nummer", "orgnr", "postnr", "saksnr",
    "telefon", "konto", "kode", "zip", "aar", "år", "year",
)

_TIMELINE_MAX_ROWS = 60
_SCORECARD_MAX_PERIODS = 36


def _py_cmd() -> str:
    return "py -3" if sys.platform.startswith("win") else "python3"


def _quote_arg(value: str) -> str:
    if sys.platform.startswith("win"):
        if not value or any(c in value for c in ' \t"&|<>^'):
            return '"' + value.replace('"', '\\"') + '"'
        return value
    return shlex.quote(value)


def _format_cmd(parts: list[str]) -> str:
    py = _py_cmd()
    return f"{py} " + " ".join(_quote_arg(p) for p in parts)


def _humanize_stem(path: pathlib.Path) -> str:
    return re.sub(r"[-_]+", " ", path.stem).strip().title() or path.stem or "Rapport"


def _norm_col(name: str) -> str:
    return re.sub(r"[^a-z0-9æøå]+", "_", name.strip().lower()).strip("_")


def _col_matches(name: str, tokens: tuple[str, ...]) -> bool:
    norm = _norm_col(name)
    parts = set(norm.split("_"))
    return any(tok == norm or tok in parts or (len(tok) >= 4 and tok in norm) for tok in tokens)


def _is_date_value(value: Any) -> bool:
    if isinstance(value, (dt.date, dt.datetime)):
        return True
    if not isinstance(value, str):
        return False
    text = value.strip()
    return bool(text) and any(pat.match(text) for pat in _DATE_PATTERNS)


def _is_strict_iso_month(text: str) -> bool:
    return bool(_ISO_MONTH_RE.match(text))


def _is_strict_iso_date(text: str) -> bool:
    if not _ISO_DATE_RE.match(text):
        return False
    try:
        dt.date.fromisoformat(text)
    except ValueError:
        return False
    return True


def _read_rows(path: pathlib.Path, sheet: str | None = None) -> list[dict[str, Any]]:
    if sheet:
        sig = inspect.signature(tun_core.read_rows)
        if "sheet" in sig.parameters:
            return tun_core.read_rows(path, sheet=sheet)
        print("warning: current tun_core.read_rows does not accept --sheet; reading default table", file=sys.stderr)
    return tun_core.read_rows(path)


def _profile_column(name: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(rows)
    non_null_vals: list[Any] = []
    for row in rows:
        v = row.get(name)
        if v is None:
            continue
        if isinstance(v, str) and not v.strip():
            continue
        non_null_vals.append(v)

    non_null = len(non_null_vals)
    null_count = total - non_null
    if non_null == 0:
        return {
            "name": name,
            "kind": "empty",
            "non_null": 0,
            "null": null_count,
            "distinct": 0,
        }

    str_vals = [
        v.isoformat() if isinstance(v, (dt.date, dt.datetime)) else str(v).strip()
        for v in non_null_vals
    ]
    distinct = len(set(str_vals))

    date_hits = sum(1 for v in non_null_vals if _is_date_value(v))
    if date_hits >= max(1, int(non_null * 0.95)):
        if all(_is_strict_iso_month(s) for s in str_vals):
            date_fmt = "YYYY-MM"
        elif all(_is_strict_iso_date(s) for s in str_vals):
            date_fmt = "YYYY-MM-DD"
        else:
            date_fmt = "other"
        return {
            "name": name,
            "kind": "date",
            "format": date_fmt,
            "non_null": non_null,
            "null": null_count,
            "distinct": distinct,
            "min": min(str_vals),
            "max": max(str_vals),
        }

    num_vals: list[int | float] = []
    all_num = True
    for v in non_null_vals:
        if isinstance(v, bool):
            all_num = False
            break
        if isinstance(v, str):
            s = v.strip()
            if len(s) > 1 and s[0] == "0" and s[1].isdigit():
                all_num = False
                break
        n = tun_core.to_number(v)
        if n is None:
            all_num = False
            break
        num_vals.append(n)
    if all_num and num_vals:
        return {
            "name": name,
            "kind": "numeric",
            "non_null": non_null,
            "null": null_count,
            "distinct": len(set(num_vals)),
            "min": min(num_vals),
            "max": max(num_vals),
        }

    avg_len = sum(len(s) for s in str_vals) / non_null
    kind = "categorical" if (distinct <= 50 and avg_len <= 60 and (distinct < non_null or distinct <= 5)) else "text"
    samples = [val for val, _ in Counter(str_vals).most_common(3)]
    return {
        "name": name,
        "kind": kind,
        "non_null": non_null,
        "null": null_count,
        "distinct": distinct,
        "samples": samples,
    }


def _recommend_shapes(row_count: int, col_profiles: list[dict[str, Any]]) -> list[dict[str, str]]:
    recs: list[dict[str, str]] = []
    seen: set[str] = set()

    def add(shape: str, reason: str) -> None:
        if shape not in seen:
            seen.add(shape)
            recs.append({"shape": shape, "reason": reason})

    names = [c["name"] for c in col_profiles]
    num_cols = [c for c in col_profiles if c["kind"] == "numeric"]
    cat_cols = [c for c in col_profiles if c["kind"] == "categorical"]
    date_cols = [c for c in col_profiles if c["kind"] == "date"]
    iso_date_cols = [c for c in date_cols if c.get("format") == "YYYY-MM-DD" and c["null"] == 0]
    period_cols = [c for c in date_cols if c.get("format") == "YYYY-MM"]

    # 1. Cube for large analytical datasets
    if row_count > 20_000 and num_cols and cat_cols:
        add("cube", f"{row_count:,} rows with categorical and numeric columns — dense OLAP cube stays fast and compact.")

    # 2. Timeline: requires <= 60 rows and >= 2 complete strict YYYY-MM-DD columns (build_timeline.py contract)
    if row_count <= _TIMELINE_MAX_ROWS and len(iso_date_cols) >= 2:
        iso_names = [c["name"] for c in iso_date_cols]
        matched_start = [n for n in iso_names if _col_matches(n, _START_TOKENS)]
        matched_end = [n for n in iso_names if _col_matches(n, _END_TOKENS) and n not in matched_start[:1]]
        pair = (matched_start[:1] + matched_end[:1]) if (matched_start and matched_end) else iso_names[:2]
        add("timeline", f"Date range columns detected ({', '.join(pair)}).")

    # 3. Scorecard: requires YYYY-MM period column, numeric value, unit column, and metric/target signals
    has_target = any(_col_matches(n, _TARGET_TOKENS) for n in names)
    has_actual = any(_col_matches(n, _ACTUAL_TOKENS) for n in names)
    has_metric = any(_col_matches(n, _METRIC_TOKENS) for n in names)
    has_status = any(_col_matches(n, _STATUS_TOKENS) for n in names)
    has_unit = any(_col_matches(n, _UNIT_TOKENS) for n in names)
    if (
        period_cols
        and period_cols[0]["distinct"] <= _SCORECARD_MAX_PERIODS
        and num_cols
        and has_unit
        and ((has_target and (has_actual or has_metric)) or (has_metric and has_status))
    ):
        matched = [n for n in names if _col_matches(n, _TARGET_TOKENS + _ACTUAL_TOKENS + _METRIC_TOKENS + _STATUS_TOKENS)]
        add("scorecard", f"Monthly target/metric columns detected ({', '.join(matched[:4])}).")

    # 4. Survey for question/answer columns
    has_q = any(_col_matches(n, _QUESTION_TOKENS) for n in names)
    has_a = any(_col_matches(n, _ANSWER_TOKENS) for n in names)
    if has_q and has_a:
        add("survey", "Question and answer columns detected.")

    # 5. Standard interactive dashboard
    if cat_cols and num_cols:
        add("dashboard", f"{len(cat_cols)} categorical and {len(num_cols)} numeric columns suit an interactive dashboard.")

    # 6. Register as strong fallback for row-level tables
    add("register", "Searchable, sortable, paged row-level table works for any tabular dataset.")

    return recs[:3]


def _pick_measure(num_cols: list[dict[str, Any]]) -> str:
    non_id = [c for c in num_cols if not _col_matches(c["name"], _ID_TOKENS)]
    pool = non_id or num_cols
    for c in pool:
        if _col_matches(c["name"], _MEASURE_PREF_TOKENS):
            return c["name"]
    return pool[-1]["name"]


def _pick_dimension(
    cat_cols: list[dict[str, Any]],
    all_cols: list[dict[str, Any]],
    *,
    exclude: str | None = None,
) -> str:
    cats = [c for c in cat_cols if c["name"] != exclude] if exclude else cat_cols
    if cats:
        preferred = [c for c in cats if 2 <= c["distinct"] <= 20]
        return (preferred[0] if preferred else cats[0])["name"]
    others = [c for c in all_cols if c["name"] != exclude] if exclude else all_cols
    return (others[0] if others else all_cols[0])["name"]


def _plan_dashboard_fields(
    col_profiles: list[dict[str, Any]],
    *,
    exclude: str | None = None,
) -> dict[str, str]:
    """Return structured default dashboard column roles from profiled columns."""
    num_cols = [c for c in col_profiles if c["kind"] == "numeric"]
    cat_cols = [c for c in col_profiles if c["kind"] == "categorical"]
    text_cols = [c for c in col_profiles if c["kind"] == "text"]
    date_cols = [c for c in col_profiles if c["kind"] == "date"]
    cat_pool = [c for c in cat_cols if c["name"] != exclude]
    text_pool = [c for c in text_cols if c["name"] != exclude]
    dim_pool = cat_pool or text_pool
    if not dim_pool or not num_cols:
        return {}
    dim = _pick_dimension(dim_pool, col_profiles, exclude=exclude)
    measure = _pick_measure(num_cols)
    filters = [c["name"] for c in cat_pool][:4]
    if not filters and dim != exclude:
        filters = [dim]
    return {
        "dimension": dim,
        "measure": measure,
        "time": date_cols[0]["name"] if date_cols else "",
        "filters": ",".join(filters),
    }


def _canonical_auto_shape(raw_shape: str) -> str:
    key = raw_shape.strip().lower().replace("-", "_")
    return SHAPE_ALIASES.get(key, key)


def _plan_build(
    path_str: str,
    col_profiles: list[dict[str, Any]],
    shape: str,
    *,
    title: str = "",
    out: str = "work/out.html",
    exclude_filter_col: str | None = None,
    strict: bool = False,
) -> tuple[str, list[str]]:
    """Return (builder_relpath, argv_list) for the given shape and profiled columns."""
    eff_title = title.strip() or _humanize_stem(pathlib.Path(path_str))
    top = _canonical_auto_shape(shape)

    if strict and top not in AUTO_SHAPES:
        allowed = ", ".join(s.replace("_dashboard", "") for s in AUTO_SHAPES)
        tun_core.die(f"unsupported --shape {shape!r} for tun auto. Supported: {allowed}")

    names = [c["name"] for c in col_profiles]
    num_cols = [c for c in col_profiles if c["kind"] == "numeric"]
    cat_cols = [c for c in col_profiles if c["kind"] == "categorical"]
    date_cols = [c for c in col_profiles if c["kind"] == "date"]
    text_cols = [c for c in col_profiles if c["kind"] == "text"]
    dim_pool = cat_cols or text_cols

    if top == "dashboard":
        plan = _plan_dashboard_fields(col_profiles, exclude=exclude_filter_col)
        if plan:
            args = [
                "--data", path_str,
                "--title", eff_title,
                "--dimension", plan["dimension"],
                "--measure", plan["measure"],
            ]
            if plan["time"]:
                args.extend(["--time", plan["time"]])
            if plan["filters"]:
                args.extend(["--filters", plan["filters"]])
            args.extend(["--out", out])
            return "tools/build_dashboard.py", args
        if strict:
            tun_core.die("cannot plan --shape dashboard: dataset needs at least one categorical/text column and one numeric column")

    if top == "cube_dashboard":
        if dim_pool and num_cols:
            dims = ",".join([c["name"] for c in dim_pool if c["name"] != exclude_filter_col][:4] or [dim_pool[0]["name"]])
            measure = _pick_measure(num_cols)
            args = [
                "--data", path_str,
                "--title", eff_title,
                "--dims", dims,
                "--measures", f"{measure}:sum",
            ]
            if date_cols:
                args.extend(["--time", date_cols[0]["name"]])
            args.extend(["--out", out])
            return "tools/build_cube_dashboard.py", args
        if strict:
            tun_core.die("cannot plan --shape cube: dataset needs at least one dimension column and one numeric column")

    if top == "timeline":
        complete_iso = [c["name"] for c in date_cols if c.get("format") == "YYYY-MM-DD" and c["null"] == 0]
        iso_date_names = (
            complete_iso
            if len(complete_iso) >= 2
            else [c["name"] for c in date_cols if c.get("format") == "YYYY-MM-DD"]
        )
        date_pool = iso_date_names or [c["name"] for c in date_cols]
        if date_pool:
            start_col = next((n for n in date_pool if _col_matches(n, _START_TOKENS)), date_pool[0])
            end_col = next(
                (n for n in date_pool if _col_matches(n, _END_TOKENS) and n != start_col),
                next((n for n in date_pool if n != start_col), start_col),
            )
        else:
            start_col = next((n for n in names if _col_matches(n, _START_TOKENS)), names[0])
            end_col = next(
                (n for n in names if _col_matches(n, _END_TOKENS) and n != start_col),
                names[min(1, len(names) - 1)],
            )
        used_tl = {start_col, end_col}
        group_col = next((n for n in names if n not in used_tl and _col_matches(n, _TL_GROUP_TOKENS)), "")
        if group_col:
            used_tl.add(group_col)
        owner_col = next((n for n in names if n not in used_tl and _col_matches(n, _TL_OWNER_TOKENS)), "")
        if owner_col:
            used_tl.add(owner_col)
        status_col = next((n for n in names if n not in used_tl and _col_matches(n, _TL_STATUS_TOKENS)), "")
        if status_col:
            used_tl.add(status_col)
        task_col = next(
            (n for n in names if n not in used_tl and _col_matches(n, _TL_TASK_TOKENS)),
            next((c["name"] for c in (text_cols + cat_cols) if c["name"] not in used_tl), names[0]),
        )
        args = [
            "--data", path_str,
            "--title", eff_title,
            "--task-col", task_col,
            "--start-col", start_col,
            "--end-col", end_col,
        ]
        # build_timeline.py treats non-empty default optional flags (Group/Owner/Status) as required;
        # map detected Norwegian/English columns explicitly and clear only missing ones.
        for detected, default_name, flag in (
            (group_col, "Group", "--group-col"),
            (owner_col, "Owner", "--owner-col"),
            (status_col, "Status", "--status-col"),
        ):
            if not detected:
                args.extend([flag, ""])
            elif detected != default_name:
                args.extend([flag, detected])
        args.extend(["--out", out])
        return "tools/build_timeline.py", args

    if top == "scorecard":
        period_cols = [c["name"] for c in date_cols if c.get("format") == "YYYY-MM"]
        period_col = (
            period_cols[0]
            if period_cols
            else (
                date_cols[0]["name"]
                if date_cols
                else next((n for n in names if "period" in _norm_col(n) or "maan" in _norm_col(n)), names[0])
            )
        )
        unit_col = next((n for n in names if _col_matches(n, _UNIT_TOKENS)), "")
        direction_col = next((n for n in names if _col_matches(n, _DIRECTION_TOKENS)), "")
        num_names = [c["name"] for c in num_cols]
        num_pool = num_names or names
        target_col = next((n for n in num_pool if _col_matches(n, _TARGET_TOKENS)), "")
        value_col = next(
            (n for n in num_pool if _col_matches(n, _ACTUAL_TOKENS) and n != target_col),
            next((n for n in num_pool if n != target_col), num_pool[0]),
        )
        reserved = {period_col, unit_col, direction_col, target_col, value_col}
        kpi_col = next(
            (n for n in names if n not in reserved and _col_matches(n, _METRIC_TOKENS)),
            next((c["name"] for c in (cat_cols + text_cols) if c["name"] not in reserved), names[0]),
        )
        args = [
            "--data", path_str,
            "--title", eff_title,
            "--kpi-col", kpi_col,
            "--period-col", period_col,
            "--value-col", value_col,
        ]
        if target_col:
            args.extend(["--target-col", target_col])
        if unit_col:
            args.extend(["--unit-col", unit_col])
        if direction_col:
            args.extend(["--direction-col", direction_col])
        args.extend(["--out", out])
        return "tools/build_scorecard.py", args

    if top == "survey_dashboard":
        q_col = next((n for n in names if _col_matches(n, _QUESTION_TOKENS)), names[0])
        a_col = next(
            (n for n in names if _col_matches(n, _ANSWER_TOKENS) and n != q_col),
            names[min(1, len(names) - 1)],
        )
        seg_cols = [
            c["name"]
            for c in cat_cols
            if c["name"] not in (q_col, a_col) and 2 <= c["distinct"] <= 20
        ][:3]
        args = [
            "--data", path_str,
            "--title", eff_title,
            "--question-col", q_col,
            "--answer-col", a_col,
        ]
        if seg_cols:
            args.extend(["--segments", ",".join(seg_cols)])
        args.extend(["--out", out])
        return "tools/build_survey_dashboard.py", args

    args = [
        "--data", path_str,
        "--title", eff_title,
    ]
    reg_num_cols = [c["name"] for c in num_cols if not _col_matches(c["name"], _ID_TOKENS)]
    if reg_num_cols:
        args.extend(["--numeric", ",".join(reg_num_cols)])
    args.extend(["--out", out])
    return "tools/build_register.py", args


def _build_suggested_command(
    path_str: str,
    col_profiles: list[dict[str, Any]],
    recommendations: list[dict[str, str]],
    *,
    sheet: str = "",
) -> str:
    if sheet:
        return _format_cmd(["tools/tun.py", "auto", path_str, "--sheet", sheet, "--out", "work/out.html"])
    top = recommendations[0]["shape"] if recommendations else "register"
    script, args = _plan_build(path_str, col_profiles, top)
    return _format_cmd([script, *args])


def cmd_inspect(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(
        prog="tun.py inspect",
        description="Profile a tabular dataset and recommend matching Tún artefact shapes.",
    )
    ap.add_argument("file", help="Path to .csv, .tsv, .json, or .xlsx file")
    ap.add_argument("--sheet", default="", help="Sheet name for .xlsx workbooks")
    ap.add_argument("--json", dest="as_json", action="store_true", help="Emit machine-readable JSON")
    args = ap.parse_args(argv)

    path = pathlib.Path(args.file)
    rows = _read_rows(path, sheet=args.sheet or None)
    col_names = tun_core.columns(rows)
    col_profiles = [_profile_column(name, rows) for name in col_names]
    recommendations = _recommend_shapes(len(rows), col_profiles)
    suggested_command = (
        _build_suggested_command(args.file, col_profiles, recommendations, sheet=args.sheet)
        if col_profiles
        else ""
    )

    payload = {
        "file": str(path),
        "rows": len(rows),
        "columns": col_profiles,
        "recommendations": recommendations,
        "suggested_command": suggested_command,
    }

    if args.as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    print(f"File: {path}")
    print(f"Rows: {len(rows)}   Columns: {len(col_profiles)}")
    if col_profiles:
        print()
        name_w = max(len("Column"), *(len(c["name"]) for c in col_profiles))
        print(f"{'Column':<{name_w}}  {'Kind':<11}  {'Non-null':>8}  {'Null':>6}  {'Distinct':>8}  Range / Samples")
        print("-" * (name_w + 56))
        for c in col_profiles:
            if c["kind"] in ("numeric", "date"):
                detail = f"{c['min']} .. {c['max']}"
            elif "samples" in c:
                detail = ", ".join(c["samples"])
            else:
                detail = "(empty)"
            print(
                f"{c['name']:<{name_w}}  {c['kind']:<11}  {c['non_null']:>8}  "
                f"{c['null']:>6}  {c['distinct']:>8}  {detail}"
            )

    print("\nRecommended shapes:")
    for i, rec in enumerate(recommendations, 1):
        print(f"  {i}. {rec['shape']:<12} {rec['reason']}")

    if suggested_command:
        print("\nSuggested command:")
        print(f"  {suggested_command}")
    return 0


def _first_docstring_line(path: pathlib.Path) -> str:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        doc = ast.get_docstring(tree) or ""
    except (OSError, SyntaxError):
        return ""
    for line in doc.splitlines():
        text = line.strip()
        if text:
            return text
    return ""


def discover_shapes() -> list[tuple[str, pathlib.Path, str]]:
    shapes: list[tuple[str, pathlib.Path, str]] = []
    for path in sorted(TOOLS_DIR.glob("build_*.py")):
        if path.name in tun_core.BUILDER_HELPERS:
            continue
        shape_name = path.stem[len("build_"):]
        shapes.append((shape_name, path, _first_docstring_line(path)))
    return shapes


def cmd_shapes(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(
        prog="tun.py shapes",
        description="List every available Tún artefact builder shape.",
    )
    ap.parse_args(argv)
    shapes = discover_shapes()
    if not shapes:
        tun_core.die("no builders found in tools/")
    width = max(len("Shape"), *(len(name) for name, _, _ in shapes))
    print(f"{'Shape':<{width}}  Description")
    print(f"{'-' * width}  {'-' * 60}")
    for name, _, desc in shapes:
        print(f"{name:<{width}}  {desc}")
    return 0


def resolve_builder(raw_shape: str) -> pathlib.Path | None:
    key = raw_shape.strip().lower().replace("-", "_")
    if not key:
        return None
    candidates: list[str] = []
    aliased = SHAPE_ALIASES.get(key)
    if aliased:
        candidates.append(aliased)
    if key not in candidates:
        candidates.append(key)
    for name in candidates:
        filename = f"build_{name}.py"
        if filename in tun_core.BUILDER_HELPERS:
            continue
        candidate = TOOLS_DIR / filename
        if candidate.is_file():
            return candidate
    return None


def _extract_theme_and_out(args: list[str]) -> tuple[list[str], str | None, str | None]:
    forwarded: list[str] = []
    theme_path: str | None = None
    out_path: str | None = None
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--theme":
            if i + 1 >= len(args):
                tun_core.die("--theme requires a path to a brand JSON file")
            theme_path = args[i + 1]
            i += 2
            continue
        if arg.startswith("--theme="):
            theme_path = arg.split("=", 1)[1]
            i += 1
            continue
        if arg == "--out" and i + 1 < len(args):
            out_path = args[i + 1]
        elif arg.startswith("--out="):
            out_path = arg.split("=", 1)[1]
        forwarded.append(arg)
        i += 1
    return forwarded, theme_path, out_path


def cmd_build(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print("usage: tun.py build <shape> [--theme brand.json] [builder args...]")
        print("\nRun `tun.py shapes` to list all available shapes.")
        return 0

    shape = argv[0]
    builder = resolve_builder(shape)
    if builder is None:
        available = ", ".join(name for name, _, _ in discover_shapes())
        print(f"error: unknown shape {shape!r}", file=sys.stderr)
        print(f"available shapes: {available}", file=sys.stderr)
        return 2

    forwarded, theme_arg, out_arg = _extract_theme_and_out(argv[1:])
    if theme_arg:
        theme_path = pathlib.Path(theme_arg)
        if not theme_path.is_file():
            tun_core.die(f"{theme_path}: theme file not found")
        import theme  # noqa: E402
        theme.load_theme(theme_path)

    proc = subprocess.run([sys.executable, str(builder), *forwarded])
    if proc.returncode != 0:
        return proc.returncode

    if theme_arg and out_arg:
        out_path = pathlib.Path(out_arg)
        if out_path.is_file():
            tun_split.apply_theme(out_path, pathlib.Path(theme_arg))
    return 0


def _verify_single_file(
    path: pathlib.Path,
    *,
    engines: str = "",
    no_a11y: bool = False,
    spec: pathlib.Path | None = None,
) -> int:
    kind = tun_artefact.detect_artefact_kind(path)
    cmds = tun_artefact.verifier_commands(
        path,
        kind=kind,
        engines=engines,
        no_a11y=no_a11y,
        spec=spec,
    )
    print(f"tun verify: {path.name} (detected: {kind})")
    if kind == "process_diagram" and spec is None:
        print("  note: no --spec provided; running generic core + a11y checks (pass --spec <file>.process.txt for geometry checks)")
    for cmd in cmds:
        v_tool = pathlib.Path(cmd[1])
        if not v_tool.is_file():
            tun_core.die(f"{v_tool}: verifier not found")
        proc = subprocess.run(cmd)
        if proc.returncode != 0:
            return proc.returncode
    return 0


def _verify_split_dir(
    split_dir: pathlib.Path,
    *,
    engines: str = "",
    no_a11y: bool = False,
) -> int:
    parsed = tun_split.parse_split_manifest(split_dir)
    entries = parsed["entries"]
    isolated = [e for e in entries if e["isolated"]]
    if not isolated:
        tun_core.die(f"{split_dir}: SPLIT-MANIFEST.txt lists no isolated audience folders")

    expected_top = {e["folder"] for e in entries} | {"SPLIT-MANIFEST.txt"}
    actual_top = {p.name for p in split_dir.iterdir()}
    if actual_top != expected_top:
        extra = sorted(actual_top - expected_top)
        missing = sorted(expected_top - actual_top)
        parts: list[str] = []
        if extra:
            parts.append(f"unexpected: {extra}")
        if missing:
            parts.append(f"missing: {missing}")
        tun_core.die(
            f"unexpected top-level entries in split directory {split_dir.name}/ ({'; '.join(parts)})",
            code=1,
        )

    for entry in entries:
        folder = split_dir / entry["folder"]
        if not folder.is_dir():
            tun_core.die(f"split folder missing: {folder}", code=1)
        expected_files = set(entry["files"])
        html_name = next((f for f in entry["files"] if f.endswith(".html")), "")
        if not html_name or not (folder / html_name).is_file():
            tun_core.die(f"missing HTML artefact in {folder.name}/ (expected {entry['files']})", code=1)
        html_path = folder / html_name

        if entry["isolated"]:
            try:
                tun_split.verify_folder_isolation(
                    html_path,
                    shape=parsed["shape"],
                    mode=parsed["mode"],
                    by_col=parsed["by_col"],
                    expected_audience=entry["audience"],
                    expected_count=entry["rows"],
                )
            except tun_split.OmittedSplitColumnError:
                # Register splits where --columns omitted --by cannot check the dropped column
                # without the source CSV; verify exact folder file set and mandatory SHA-256 below.
                actual_files = {p.name for p in folder.iterdir()}
                if actual_files != expected_files:
                    tun_core.die(
                        f"Rule 1 isolation check failed: unexpected files in {folder.name}/: "
                        f"found {sorted(actual_files)}, expected {sorted(expected_files)}",
                        code=1,
                    )
            except ValueError as exc:
                tun_core.die(f"Rule 1 isolation check failed: {exc}", code=1)
        else:
            actual_files = {p.name for p in folder.iterdir()}
            if actual_files != expected_files:
                tun_core.die(
                    f"unexpected files in {folder.name}/: found {sorted(actual_files)}, expected {sorted(expected_files)}",
                    code=1,
                )

        if set(entry["sha256"]) != expected_files:
            tun_core.die(
                f"SHA-256 manifest incomplete for {folder.name}/: "
                f"expected hashes for {sorted(expected_files)}, found {sorted(entry['sha256'])}",
                code=1,
            )

        for fname, expected_digest in entry["sha256"].items():
            fpath = folder / fname
            if not fpath.is_file():
                tun_core.die(f"missing file in {folder.name}/: {fname}", code=1)
            actual_digest = tun_split.sha256_file(fpath)
            if actual_digest != expected_digest:
                tun_core.die(
                    f"SHA-256 mismatch for {folder.name}/{fname}: file was modified after split",
                    code=1,
                )

    print(
        f"✓ Rule 1 isolation: {len(isolated)} isolated audience folder(s) verified "
        f"({parsed['shape']}/{parsed['mode']})"
    )

    first_iso = isolated[0]
    sample_folder = split_dir / first_iso["folder"]
    sample_name = next(f for f in first_iso["files"] if f.endswith(".html"))
    sample_html = sample_folder / sample_name
    paired_js = (sample_folder / "data.js") if parsed["mode"] == "paired" else None
    sample_rel = f"{first_iso['folder']}/{sample_name}"

    with tempfile.TemporaryDirectory(prefix="tun-verify-split-") as td:
        tun_artefact.run_verifiers_isolated(
            sample_html,
            shape=parsed["shape"],
            verify_dir=pathlib.Path(td),
            paired_data_js=paired_js,
            engines=engines,
            no_a11y=no_a11y,
            context_label=f"split sample {sample_rel}",
            capture_output=False,
        )

    print(
        f"✓ PASS — split directory verified ({len(isolated)} isolated folder(s); "
        f"sample {sample_rel} browser-checked in scratch dir)."
    )
    return 0


def cmd_verify(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(
        prog="tun.py verify",
        description="Verify any built Tún HTML artefact or Rule-1 split directory in a real browser.",
    )
    ap.add_argument("target", type=pathlib.Path, help="Built .html file or tun split directory")
    ap.add_argument(
        "--engines",
        default="",
        help="Comma-separated browser engines (chromium, firefox, webkit) or 'all' (default: chromium)",
    )
    ap.add_argument("--no-a11y", action="store_true", help="Skip WCAG accessibility check (verify_a11y.py)")
    ap.add_argument("--spec", default="", help="Optional .process.txt spec file for full process-diagram verification")
    args = ap.parse_args(argv)

    if not args.target.exists():
        tun_core.die(f"{args.target}: file or directory not found")

    if args.target.is_dir():
        if tun_artefact.detect_artefact_kind(args.target) != "split_dir":
            tun_core.die(
                f"{args.target}: directory does not contain SPLIT-MANIFEST.txt. "
                "Pass a built .html file or a directory created by tun split."
            )
        return _verify_split_dir(args.target, engines=args.engines, no_a11y=args.no_a11y)

    spec_path = pathlib.Path(args.spec) if args.spec else None
    if spec_path is not None and not spec_path.is_file():
        tun_core.die(f"{spec_path}: spec file not found")

    return _verify_single_file(args.target, engines=args.engines, no_a11y=args.no_a11y, spec=spec_path)


def cmd_compose(argv: list[str]) -> int:
    import build_workbook  # noqa: E402
    return build_workbook.main(argv, prog="tun.py compose")


def _run_auto_index(
    folder: pathlib.Path,
    *,
    out_arg: str,
    title: str,
    requested_by: str,
    lang: str,
    theme_path: pathlib.Path | None,
    verify: bool,
) -> int:
    out_path = pathlib.Path(out_arg) if out_arg else (folder / "index.html")
    builder = TOOLS_DIR / "build_index.py"
    if not builder.is_file():
        tun_core.die(f"{builder}: builder not found")

    cmd = [
        sys.executable, str(builder),
        "--dir", str(folder),
        "--lang", lang,
        "--out", str(out_path),
    ]
    if title.strip():
        cmd.extend(["--title", title.strip()])
    if requested_by.strip():
        cmd.extend(["--requested-by", requested_by.strip()])

    proc = subprocess.run(cmd)
    if proc.returncode != 0:
        return proc.returncode

    if theme_path is not None and out_path.is_file():
        tun_split.apply_theme(out_path, theme_path)

    if verify:
        return _verify_single_file(out_path)
    return 0


def _run_auto_comparison(
    after_path: pathlib.Path,
    before_path: pathlib.Path,
    *,
    out_arg: str,
    title: str,
    source: str,
    requested_by: str,
    lang: str,
    sheet: str,
    theme_path: pathlib.Path | None,
    verify: bool,
) -> int:
    if not before_path.is_file():
        tun_core.die(f"--against {before_path}: file not found")
    if not after_path.is_file():
        tun_core.die(f"{after_path}: file not found")

    before_rows = _read_rows(before_path, sheet=sheet or None)
    after_rows = _read_rows(after_path, sheet=sheet or None)
    if not before_rows:
        tun_core.die(f"{before_path.name}: earlier extract contained zero rows")
    if not after_rows:
        tun_core.die(f"{after_path.name}: later extract contained zero rows")

    before_cols = tun_core.columns(before_rows)
    after_cols = tun_core.columns(after_rows)
    before_set = set(before_cols)
    shared_cols = [c for c in after_cols if c in before_set]
    if not shared_cols:
        tun_core.die(f"no shared columns between {before_path.name} and {after_path.name}")

    combined_rows = before_rows + after_rows
    shared_profiles = [_profile_column(name, combined_rows) for name in shared_cols]
    shared_cats = [c for c in shared_profiles if c["kind"] == "categorical"]
    shared_texts = [c for c in shared_profiles if c["kind"] == "text"]
    shared_nums = [c for c in shared_profiles if c["kind"] == "numeric"]
    key_pool = shared_cats or shared_texts
    key_col = _pick_dimension(key_pool, shared_profiles) if key_pool else ""
    val_col = _pick_measure(shared_nums) if shared_nums else ""
    if not key_col or not val_col:
        tun_core.die(
            "cannot auto-plan comparison: extracts need at least one shared categorical/text key column "
            f"and one shared numeric column (shared columns: {', '.join(shared_cols)})"
        )

    before_label = _humanize_stem(before_path)
    after_label = _humanize_stem(after_path)
    eff_title = title.strip() or f"{before_label} vs {after_label}"
    source_desc = source.strip() or f"{before_path.name}, {after_path.name}"
    out_path = pathlib.Path(out_arg) if out_arg else after_path.with_name(f"{after_path.stem}-vs-{before_path.stem}.html")

    builder = TOOLS_DIR / "build_comparison.py"
    if not builder.is_file():
        tun_core.die(f"{builder}: builder not found")

    with tempfile.TemporaryDirectory(prefix="tun-auto-cmp-") as td:
        before_arg = before_path
        after_arg = after_path
        if sheet:
            tmp_dir = pathlib.Path(td)
            before_arg = tmp_dir / f"before-{before_path.stem}.csv"
            after_arg = tmp_dir / f"after-{after_path.stem}.csv"
            tun_split.write_temp_csv(before_arg, before_cols, before_rows, mtime_from=before_path)
            tun_split.write_temp_csv(after_arg, after_cols, after_rows, mtime_from=after_path)

        cmd = [
            sys.executable, str(builder),
            "--before", str(before_arg),
            "--after", str(after_arg),
            "--key", key_col,
            "--value", val_col,
            "--title", eff_title,
            "--source", source_desc,
            "--lang", lang,
            "--out", str(out_path),
        ]
        if before_label != after_label:
            cmd.extend(["--before-label", before_label, "--after-label", after_label])
        if requested_by.strip():
            cmd.extend(["--requested-by", requested_by.strip()])

        proc = subprocess.run(cmd)
        if proc.returncode != 0:
            return proc.returncode

    if theme_path is not None and out_path.is_file():
        tun_split.apply_theme(out_path, theme_path)

    if verify:
        return _verify_single_file(out_path)
    return 0


def cmd_auto(argv: list[str]) -> int:
    """Profile a data file (or folder / before-after pair), pick the best shape, and build HTML."""
    ap = argparse.ArgumentParser(
        prog="tun.py auto",
        description="Inspect a data file (or folder / comparison pair) and build the best-fit Tún HTML artefact in one step.",
    )
    ap.add_argument("file", help="Path to .csv, .tsv, .json, .xlsx file, or a folder of built HTML artefacts")
    ap.add_argument("--against", default="", help="Earlier extract to compare against (builds a comparison artefact)")
    ap.add_argument("--out", default="", help="Output HTML path (default: <stem>.html beside input, or <dir>/index.html)")
    ap.add_argument("--shape", default="", help="Override recommended shape (dashboard, register, cube, timeline, scorecard, survey, comparison)")
    ap.add_argument("--title", default="", help="Artefact title (default: derived from filename)")
    ap.add_argument("--source", default="", help="Source description for provenance block")
    ap.add_argument("--requested-by", default="", help="Requester role (not a personal name)")
    ap.add_argument("--lang", choices=("nb", "en"), default="nb", help="Page chrome language (default: nb)")
    ap.add_argument("--sheet", default="", help="Sheet name for .xlsx workbooks")
    ap.add_argument("--theme", default="", help="Path to custom brand JSON file")
    ap.add_argument("--verify", action="store_true", help="Run shape-appropriate browser + a11y verifier after building")
    args = ap.parse_args(argv)

    data_path = pathlib.Path(args.file)
    explicit_shape = args.shape.strip()
    canonical_shape = _canonical_auto_shape(explicit_shape) if explicit_shape else ""
    theme_path = pathlib.Path(args.theme) if args.theme else None
    if theme_path is not None and not theme_path.is_file():
        tun_core.die(f"{theme_path}: theme file not found")

    if data_path.is_dir():
        if (data_path / "SPLIT-MANIFEST.txt").is_file():
            tun_core.die(
                f"{data_path}: directory is a Rule-1 split parent folder (contains SPLIT-MANIFEST.txt). "
                "Do not write a shared index into a split parent folder — share each audience subfolder separately."
            )
        if args.against:
            tun_core.die("--against cannot be combined with a directory input")
        if canonical_shape and canonical_shape != "index":
            tun_core.die(f"unsupported --shape {explicit_shape!r} for a directory input (directories build an index)")
        return _run_auto_index(
            data_path,
            out_arg=args.out,
            title=args.title,
            requested_by=args.requested_by,
            lang=args.lang,
            theme_path=theme_path,
            verify=args.verify,
        )

    if args.against:
        if canonical_shape and canonical_shape != "comparison":
            tun_core.die(f"--against builds a comparison artefact; cannot combine with --shape {explicit_shape!r}")
        return _run_auto_comparison(
            data_path,
            pathlib.Path(args.against),
            out_arg=args.out,
            title=args.title,
            source=args.source,
            requested_by=args.requested_by,
            lang=args.lang,
            sheet=args.sheet,
            theme_path=theme_path,
            verify=args.verify,
        )

    if canonical_shape == "comparison":
        tun_core.die("--shape comparison requires --against <earlier_file>")
    if canonical_shape and canonical_shape not in AUTO_SHAPES:
        allowed = ", ".join(s.replace("_dashboard", "") for s in AUTO_SHAPES)
        tun_core.die(f"unsupported --shape {explicit_shape!r} for tun auto. Supported: {allowed}")

    rows = _read_rows(data_path, sheet=args.sheet or None)
    if not rows:
        tun_core.die(f"{data_path.name}: input contained zero rows")
    col_names = tun_core.columns(rows)
    col_profiles = [_profile_column(name, rows) for name in col_names]
    recs = _recommend_shapes(len(rows), col_profiles)

    chosen = explicit_shape or (recs[0]["shape"] if recs else "register")
    out_path = pathlib.Path(args.out) if args.out else (
        data_path.with_suffix(".html") if data_path.suffix.lower() != ".html"
        else data_path.with_name(f"{data_path.stem}-tun.html")
    )
    source_desc = args.source.strip() or (f"{data_path.name} ({args.sheet})" if args.sheet else data_path.name)

    script_rel, planned_args = _plan_build(
        str(data_path),
        col_profiles,
        chosen,
        title=args.title,
        out=str(out_path),
        strict=bool(explicit_shape),
    )
    builder = TOOLS_DIR / pathlib.Path(script_rel).name
    if not builder.is_file():
        tun_core.die(f"{builder}: builder not found")

    # Stage to a temp UTF-8 comma-CSV whenever reading a named .xlsx sheet or targeting
    # build_register.py (which uses raw csv.reader and expects comma-delimited CSV), while
    # preserving the real source file's mtime and provenance name.
    needs_stage = bool(args.sheet) or builder.name == "build_register.py"
    with tempfile.TemporaryDirectory(prefix="tun-auto-") as td:
        run_args = list(planned_args)
        if needs_stage:
            staged = pathlib.Path(td) / f"{data_path.stem}.csv"
            tun_split.write_temp_csv(staged, col_names, rows, mtime_from=data_path)
            idx = run_args.index("--data")
            run_args[idx + 1] = str(staged)

        run_args.extend(["--source", source_desc, "--lang", args.lang])
        if args.requested_by:
            run_args.extend(["--requested-by", args.requested_by])

        proc = subprocess.run([sys.executable, str(builder), *run_args])
        if proc.returncode != 0:
            return proc.returncode

    if theme_path is not None and out_path.is_file():
        tun_split.apply_theme(out_path, theme_path)

    if args.verify:
        return _verify_single_file(out_path)

    return 0


def cmd_split(argv: list[str]) -> int:
    """Split a dataset by audience column into isolated folders (Rule 1)."""
    ap = argparse.ArgumentParser(
        prog="tun.py split",
        description="Split data by audience column BEFORE writing files (Rule 1: folder is the security boundary).",
    )
    ap.add_argument("--data", required=True, type=pathlib.Path, help="Input .csv, .tsv, .json, or .xlsx file")
    ap.add_argument("--by", required=True, help="Column naming the audience (one folder per unique value)")
    ap.add_argument("--out", required=True, type=pathlib.Path, help="Parent directory where audience folders are written")
    ap.add_argument("--shape", choices=("dashboard", "register"), default="dashboard", help="Artefact shape per folder")
    ap.add_argument("--mode", choices=("bundled", "paired"), default="bundled", help="Dashboard data mode (default: bundled)")
    ap.add_argument("--title", default="", help="Base title (each folder gets '<title> — <audience>')")
    ap.add_argument("--source", default="", help="Source description for provenance")
    ap.add_argument("--requested-by", default="", help="Requester role (not a personal name)")
    ap.add_argument("--lang", choices=("nb", "en"), default="nb", help="Page chrome language (default: nb)")
    ap.add_argument("--sheet", default="", help="Sheet name for .xlsx workbooks")
    ap.add_argument("--dimension", default="", help="Dashboard dimension column (auto-picked if omitted)")
    ap.add_argument("--measure", default="", help="Dashboard measure column (auto-picked if omitted)")
    ap.add_argument("--time", default="", help="Dashboard time column (auto-picked if omitted)")
    ap.add_argument("--filters", default="", help="Comma-separated dashboard filter columns (auto-picked if omitted)")
    ap.add_argument("--kpis", default="", help="Comma-separated dashboard KPI cards (total,per_period,distinct,mean,rows)")
    ap.add_argument("--columns", default="", help="Register columns to keep (optional)")
    ap.add_argument("--numeric", default="", help="Register numeric columns (optional)")
    ap.add_argument("--sort", default="", help="Register sort column at open (optional)")
    ap.add_argument("--desc", action="store_true", help="Sort register descending at open")
    ap.add_argument("--group-by", default="", help="Register group-by column (optional)")
    ap.add_argument("--page-size", type=int, default=0, help="Register rows per page at open (25, 50, 100, 250)")
    ap.add_argument("--favicon", default="", help="Inline favicon path/data-URI or 'none'")
    ap.add_argument("--feedback-to", default="", help="Feedback mailto address or issue URL")
    ap.add_argument("--annotate", action="store_true", help="Enable built-in review annotation layer")
    ap.add_argument("--no-tun-hint", action="store_true", help="Omit visible Tún link; keep Origin Notice")
    ap.add_argument("--include-all", action="store_true", help="Also build a separate leadership folder (_alle / _all) with all rows")
    ap.add_argument("--clean", action="store_true", help="Clear a previous tun split --out directory (with SPLIT-MANIFEST.txt) before splitting")
    ap.add_argument("--verify", action="store_true", help="Run isolated browser + a11y verifier on a sample audience folder (zero PNG pollution)")
    ap.add_argument("--theme", default="", help="Path to custom brand JSON file")
    ap.add_argument("--json", dest="as_json", action="store_true", help="Emit machine-readable JSON manifest")
    args = ap.parse_args(argv)

    cfg = tun_split.SplitConfig(
        data_path=args.data,
        by_col=args.by,
        out_dir=args.out,
        shape=args.shape,
        mode=args.mode,
        title=args.title,
        source=args.source,
        requested_by=args.requested_by,
        lang=args.lang,
        sheet=args.sheet,
        dimension=args.dimension,
        measure=args.measure,
        time_col=args.time,
        filters=args.filters,
        kpis=args.kpis,
        columns=args.columns,
        numeric=args.numeric,
        sort=args.sort,
        desc=args.desc,
        group_by=args.group_by,
        page_size=args.page_size,
        favicon=args.favicon,
        feedback_to=args.feedback_to,
        annotate=args.annotate,
        no_tun_hint=args.no_tun_hint,
        include_all=args.include_all,
        clean=args.clean,
        verify=args.verify,
        theme_path=pathlib.Path(args.theme) if args.theme else None,
    )

    # Profile only when dashboard needs inferred column roles (skip entirely for register).
    dashboard_defaults: dict[str, str] | None = None
    preloaded_rows: list[dict[str, Any]] | None = None
    if cfg.shape == "dashboard" and not (cfg.dimension and cfg.measure and cfg.time_col and cfg.filters):
        preloaded_rows = _read_rows(cfg.data_path, sheet=cfg.sheet or None)
        col_profiles = [_profile_column(c, preloaded_rows) for c in tun_core.columns(preloaded_rows)]
        dashboard_defaults = _plan_dashboard_fields(col_profiles, exclude=cfg.by_col)

    manifest = tun_split.run_split(cfg, dashboard_defaults=dashboard_defaults, rows=preloaded_rows)

    if args.as_json:
        print(json.dumps(manifest, ensure_ascii=False, indent=2))
        return 0

    print(f"split {manifest['total_rows']} rows by {manifest['split_by']!r} into {manifest['audiences']} isolated folder(s) under {args.out}")
    for entry in manifest["folders"]:
        tag = "isolated" if entry["isolated"] else "ALL-AUDIENCES"
        print(f"  {entry['folder'] + '/':<24}  {entry['rows']:>5} rows  [{tag}]  {', '.join(entry['files'])}")
    for note in manifest["notes"]:
        print(f"  note: {note}")
    if manifest.get("verified_sample"):
        print(f"  verified sample: {manifest['verified_sample']} (browser + a11y passed in scratch dir)")
    print(f"  manifest: {args.out / 'SPLIT-MANIFEST.txt'}")
    print("  Rule 1: share each subfolder ONLY with its own audience — never share the parent folder.")
    return 0


def cmd_export_pptx(argv: list[str]) -> int:
    """Export a Tún HTML slide deck to an editable 16:9 PowerPoint (.pptx) file."""
    return export_pptx.main(argv, prog="tun.py export-pptx")


def cmd_refresh(argv: list[str]) -> int:
    """Refresh an existing dashboard, register, or split folder with fresh data and print deltas."""
    ap = argparse.ArgumentParser(
        prog="tun.py refresh",
        description=(
            "Refresh an existing Tún HTML artefact or tun split directory with fresh data "
            "(atomic, with delta summary, optional --watch or --emit-schedule)."
        ),
    )
    ap.add_argument("target", type=pathlib.Path, help="Existing dashboard/register .html file or tun split directory")
    ap.add_argument("--data", required=True, type=pathlib.Path, help="Fresh .csv, .tsv, .json, or .xlsx data file")
    ap.add_argument("--out", default="", help="Write refreshed output to a different path/dir instead of replacing in place")
    ap.add_argument("--source", default="", help="Override provenance source description (default: keep existing)")
    ap.add_argument("--requested-by", default="", help="Override requester role (default: keep existing)")
    ap.add_argument("--sheet", default="", help="Sheet name for .xlsx workbooks")
    ap.add_argument("--theme", default="", help="Override brand JSON theme (default: preserve existing theme)")
    ap.add_argument("--verify", action="store_true", help="Run browser + a11y verifier on staged output before swapping")
    tun_schedule.add_schedule_arguments(ap)
    args = ap.parse_args(argv)

    cfg = tun_refresh.RefreshConfig(
        target=args.target,
        data_path=args.data,
        out_path=pathlib.Path(args.out) if args.out else None,
        source=args.source,
        requested_by=args.requested_by,
        sheet=args.sheet,
        theme_path=pathlib.Path(args.theme) if args.theme else None,
        verify=args.verify,
    )

    scheduled_rc = tun_schedule.run_schedule_or_watch(args, cfg)
    if scheduled_rc is not None:
        return scheduled_rc

    report = tun_refresh.run_refresh(cfg)

    if args.as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    pct_str = f" ({report['row_pct']:+.1f}%)" if report["row_pct"] is not None else ""
    print(f"refreshed {report['kind']} ({report['mode']}) -> {report['target']}")
    print(f"  rows   : {report['old_rows']} -> {report['new_rows']} ({report['row_delta']:+d}{pct_str})")
    if report["kind"] == "dashboard":
        tpct = f" ({report['total_pct']:+.1f}%)" if report["total_pct"] is not None else ""
        print(
            f"  {report['measure']}: {report['old_total']:,.2f} -> {report['new_total']:,.2f} "
            f"({report['total_delta']:+,.2f}{tpct})"
        )
        if report["added_categories"]:
            print(f"  added {report['dimension']}  : {', '.join(report['added_categories'])}")
        if report["removed_categories"]:
            print(f"  removed {report['dimension']}: {', '.join(report['removed_categories'])}")
    elif report["kind"] == "split_dir":
        print(f"  audiences ({report['split_by']}): {report['old_audiences']} -> {report['new_audiences']}")
        for aud, d in report["audience_deltas"].items():
            print(f"    {aud:<24} {d['old']:>5} -> {d['new']:>5} ({d['delta']:+d})")
        if report["verified_sample"]:
            print(f"  verified sample: {report['verified_sample']}")
    if report.get("screenshot"):
        print(f"  screenshot: {report['screenshot']} (inspect before sharing)")
    for warn in report["warnings"]:
        print(f"  WARNING: {warn}", file=sys.stderr)
    return 0


def cmd_diff(argv: list[str]) -> int:
    """Compare two builds of a Tún HTML artefact and report what changed."""
    return tun_diff.main(argv, prog="tun.py diff")


def cmd_manifest(argv: list[str]) -> int:
    """Write or verify a SHA-256 sidecar manifest (tun.json) beside built artefacts."""
    return tun_manifest.main(argv, prog="tun.py manifest")


def cmd_preview_card(argv: list[str]) -> int:
    """Generate a 1200x630 social/link preview card (.svg or .png) from a built Tún artefact."""
    return build_preview_card.main(argv, prog="tun.py preview-card")


def _usage() -> str:
    return (
        "usage: tun.py <command> [args...]\n\n"
        "Commands:\n"
        "  auto <file-or-dir> [args...]            Inspect and build best-fit HTML (or index / --against compare)\n"
        "  split --data F --by COL --out DIR       Split data into isolated audience folders (Rule 1)\n"
        "  refresh <target> --data F [args...]     Refresh atomically (supports --watch and --emit-schedule)\n"
        "  diff <old.html> <new.html> [args...]    Compare two builds of an artefact and explain what changed\n"
        "  manifest <file-or-dir> [args...]        Write or --check a SHA-256 sidecar manifest (tun.json)\n"
        "  preview-card <file.html> --out F.svg    Generate a 1200x630 social/link preview card (.svg or .png)\n"
        "  export-pptx <deck.html> --out F.pptx    Export a Tún HTML slide deck to editable 16:9 PowerPoint\n"
        "  inspect <file> [--sheet NAME] [--json]  Profile data and recommend Tún shapes\n"
        "  shapes                                  List all available artefact shapes\n"
        "  build <shape> [args...]                 Build an artefact (supports --theme)\n"
        "  verify <file-or-split-dir> [args...]    Shape-aware browser + a11y + Rule-1 isolation verifier\n"
        "  compose [args...]                       Compose a multi-tab workbook\n"
    )


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args or args[0] in ("-h", "--help"):
        print(_usage(), end="")
        return 0

    cmd, rest = args[0], args[1:]
    dispatch = {
        "auto": cmd_auto,
        "split": cmd_split,
        "refresh": cmd_refresh,
        "diff": cmd_diff,
        "manifest": cmd_manifest,
        "preview-card": cmd_preview_card,
        "export-pptx": cmd_export_pptx,
        "inspect": cmd_inspect,
        "shapes": cmd_shapes,
        "build": cmd_build,
        "verify": cmd_verify,
        "compose": cmd_compose,
    }
    handler = dispatch.get(cmd)
    if handler is None:
        print(f"error: unknown command {cmd!r}\n", file=sys.stderr)
        print(_usage(), file=sys.stderr, end="")
        return 2
    return handler(rest)


if __name__ == "__main__":
    raise SystemExit(main())
