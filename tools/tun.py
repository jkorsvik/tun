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

import tun_core  # noqa: E402
import tun_refresh  # noqa: E402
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

_START_TOKENS = ("start", "fra", "from", "begin", "startdato", "start_date")
_END_TOKENS = ("end", "slutt", "til", "to", "finish", "sluttdato", "end_date", "due")
_TARGET_TOKENS = ("maal", "mal", "mål", "target", "budsj", "budget", "goal")
_ACTUAL_TOKENS = ("faktisk", "actual", "verdi", "value", "resultat", "result", "tall")
_METRIC_TOKENS = ("kpi", "metric", "indikator", "indicator", "maaltall", "måltall")
_STATUS_TOKENS = ("status", "retning", "direction", "ampel", "rag")
_QUESTION_TOKENS = ("sporsmal", "spørsmål", "question", "spm")
_ANSWER_TOKENS = ("svar", "answer", "response", "valg")
_MEASURE_PREF_TOKENS = ("belop", "beløp", "amount", "verdi", "value", "sum", "total", "salg", "sales", "revenue", "kost", "cost")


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
        return {
            "name": name,
            "kind": "date",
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

    # 1. Cube for large analytical datasets
    if row_count > 20_000 and num_cols and cat_cols:
        add("cube", f"{row_count:,} rows with categorical and numeric columns — dense OLAP cube stays fast and compact.")

    # 2. Timeline for start/end date spans or >= 2 date columns
    start_cols = [n for n in names if _col_matches(n, _START_TOKENS)]
    end_cols = [n for n in names if _col_matches(n, _END_TOKENS)]
    if len(date_cols) >= 2 or (start_cols and end_cols and any(c["name"] in start_cols + end_cols for c in date_cols)):
        pair = [c["name"] for c in date_cols[:2]]
        add("timeline", f"Date range columns detected ({', '.join(pair) if pair else ', '.join(start_cols[:1] + end_cols[:1])}).")

    # 3. Scorecard for target/actual or metric/status columns
    has_target = any(_col_matches(n, _TARGET_TOKENS) for n in names)
    has_actual = any(_col_matches(n, _ACTUAL_TOKENS) for n in names)
    has_metric = any(_col_matches(n, _METRIC_TOKENS) for n in names)
    has_status = any(_col_matches(n, _STATUS_TOKENS) for n in names)
    if (has_target and (has_actual or has_metric)) or (has_metric and has_status):
        matched = [n for n in names if _col_matches(n, _TARGET_TOKENS + _ACTUAL_TOKENS + _METRIC_TOKENS + _STATUS_TOKENS)]
        add("scorecard", f"Target/metric columns detected ({', '.join(matched[:4])}).")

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
    for c in num_cols:
        if _col_matches(c["name"], _MEASURE_PREF_TOKENS):
            return c["name"]
    return num_cols[-1]["name"]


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
    stem = pathlib.Path(path_str).stem
    eff_title = title.strip() or re.sub(r"[-_]+", " ", stem).strip().title() or "Rapport"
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
        start_col = next((n for n in names if _col_matches(n, _START_TOKENS)), date_cols[0]["name"] if date_cols else names[0])
        end_col = next(
            (n for n in names if _col_matches(n, _END_TOKENS) and n != start_col),
            date_cols[1]["name"] if len(date_cols) > 1 else start_col,
        )
        task_col = next(
            (c["name"] for c in (text_cols + cat_cols) if c["name"] not in (start_col, end_col)),
            names[0],
        )
        args = [
            "--data", path_str,
            "--title", eff_title,
            "--task-col", task_col,
            "--start-col", start_col,
            "--end-col", end_col,
        ]
        # build_timeline.py treats non-empty default optional flags (Group/Owner/Status) as required;
        # clear any default that the dataset does not actually contain.
        for default_name, flag in (("Group", "--group-col"), ("Owner", "--owner-col"), ("Status", "--status-col")):
            if default_name not in names:
                args.extend([flag, ""])
        args.extend(["--out", out])
        return "tools/build_timeline.py", args

    if top == "scorecard":
        kpi_col = next((n for n in names if _col_matches(n, _METRIC_TOKENS)), cat_cols[0]["name"] if cat_cols else names[0])
        period_col = date_cols[0]["name"] if date_cols else next((n for n in names if "period" in _norm_col(n) or "maan" in _norm_col(n)), names[0])
        target_col = next((n for n in names if _col_matches(n, _TARGET_TOKENS)), "")
        value_col = next(
            (n for n in names if _col_matches(n, _ACTUAL_TOKENS) and n != target_col),
            next((c["name"] for c in num_cols if c["name"] != target_col), num_cols[0]["name"] if num_cols else names[0]),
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
        args.extend(["--out", out])
        return "tools/build_scorecard.py", args

    if top == "survey_dashboard":
        q_col = next((n for n in names if _col_matches(n, _QUESTION_TOKENS)), names[0])
        a_col = next((n for n in names if _col_matches(n, _ANSWER_TOKENS)), names[min(1, len(names) - 1)])
        return "tools/build_survey_dashboard.py", [
            "--data", path_str,
            "--title", eff_title,
            "--question-col", q_col,
            "--answer-col", a_col,
            "--out", out,
        ]

    args = [
        "--data", path_str,
        "--title", eff_title,
        "--out", out,
    ]
    return "tools/build_register.py", args


def _build_suggested_command(
    path_str: str,
    col_profiles: list[dict[str, Any]],
    recommendations: list[dict[str, str]],
) -> str:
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
    suggested_command = _build_suggested_command(args.file, col_profiles, recommendations) if col_profiles else ""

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
    proc = subprocess.run([sys.executable, str(builder), *forwarded])
    if proc.returncode != 0:
        return proc.returncode

    if theme_arg and out_arg:
        out_path = pathlib.Path(out_arg)
        theme_path = pathlib.Path(theme_arg)
        if not theme_path.is_file():
            tun_core.die(f"{theme_path}: theme file not found")
        if out_path.is_file():
            tun_split.apply_theme(out_path, theme_path)
    return 0


def cmd_verify(argv: list[str]) -> int:
    verifier = TOOLS_DIR / "verify_dashboard.py"
    if not verifier.is_file():
        tun_core.die(f"{verifier}: verifier not found")
    proc = subprocess.run([sys.executable, str(verifier), *argv])
    return proc.returncode


def cmd_compose(argv: list[str]) -> int:
    composer = TOOLS_DIR / "build_workbook.py"
    if not composer.is_file():
        tun_core.die(f"{composer}: workbook builder not found")
    proc = subprocess.run([sys.executable, str(composer), *argv])
    return proc.returncode


def cmd_auto(argv: list[str]) -> int:
    """Profile a data file, pick the best shape, and build a self-contained HTML artefact."""
    ap = argparse.ArgumentParser(
        prog="tun.py auto",
        description="Inspect a data file and build the best-fit Tún HTML artefact in one step.",
    )
    ap.add_argument("file", help="Path to .csv, .tsv, .json, or .xlsx file")
    ap.add_argument("--out", default="", help="Output HTML path (default: <stem>.html beside input)")
    ap.add_argument("--shape", default="", help="Override recommended shape (dashboard, register, cube, timeline, scorecard, survey)")
    ap.add_argument("--title", default="", help="Artefact title (default: derived from filename)")
    ap.add_argument("--source", default="", help="Source description for provenance block")
    ap.add_argument("--requested-by", default="", help="Requester role (not a personal name)")
    ap.add_argument("--lang", choices=("nb", "en"), default="nb", help="Page chrome language (default: nb)")
    ap.add_argument("--sheet", default="", help="Sheet name for .xlsx workbooks")
    ap.add_argument("--theme", default="", help="Path to custom brand JSON file")
    ap.add_argument("--verify", action="store_true", help="Run verifier after building")
    args = ap.parse_args(argv)

    explicit_shape = args.shape.strip()
    if explicit_shape and _canonical_auto_shape(explicit_shape) not in AUTO_SHAPES:
        allowed = ", ".join(s.replace("_dashboard", "") for s in AUTO_SHAPES)
        tun_core.die(f"unsupported --shape {explicit_shape!r} for tun auto. Supported: {allowed}")

    data_path = pathlib.Path(args.file)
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
    theme_path = pathlib.Path(args.theme) if args.theme else None
    if theme_path is not None and not theme_path.is_file():
        tun_core.die(f"{theme_path}: theme file not found")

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
        verifiers = (
            [TOOLS_DIR / "verify_dashboard.py"]
            if builder.name == "build_dashboard.py"
            else [TOOLS_DIR / "verify_standalone_core.py", TOOLS_DIR / "verify_a11y.py"]
        )
        for v_tool in verifiers:
            v_proc = subprocess.run([sys.executable, str(v_tool), str(out_path)])
            if v_proc.returncode != 0:
                return v_proc.returncode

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
    ap.add_argument("--columns", default="", help="Register columns to keep (optional)")
    ap.add_argument("--numeric", default="", help="Register numeric columns (optional)")
    ap.add_argument("--include-all", action="store_true", help="Also build a separate leadership folder (_alle / _all) with all rows")
    ap.add_argument("--clean", action="store_true", help="Clear a previous tun split --out directory (with SPLIT-MANIFEST.txt) before splitting")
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
        columns=args.columns,
        numeric=args.numeric,
        include_all=args.include_all,
        clean=args.clean,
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
    print(f"  manifest: {args.out / 'SPLIT-MANIFEST.txt'}")
    print("  Rule 1: share each subfolder ONLY with its own audience — never share the parent folder.")
    return 0


def cmd_refresh(argv: list[str]) -> int:
    """Refresh an existing dashboard, register, or split folder with fresh data and print deltas."""
    ap = argparse.ArgumentParser(
        prog="tun.py refresh",
        description="Refresh an existing Tún HTML artefact or tun split directory with fresh data (atomic, with delta summary).",
    )
    ap.add_argument("target", type=pathlib.Path, help="Existing dashboard/register .html file or tun split directory")
    ap.add_argument("--data", required=True, type=pathlib.Path, help="Fresh .csv, .tsv, .json, or .xlsx data file")
    ap.add_argument("--out", default="", help="Write refreshed output to a different path/dir instead of replacing in place")
    ap.add_argument("--source", default="", help="Override provenance source description (default: keep existing)")
    ap.add_argument("--requested-by", default="", help="Override requester role (default: keep existing)")
    ap.add_argument("--sheet", default="", help="Sheet name for .xlsx workbooks")
    ap.add_argument("--theme", default="", help="Override brand JSON theme (default: preserve existing theme)")
    ap.add_argument("--verify", action="store_true", help="Run browser + a11y verifier on staged output before swapping")
    ap.add_argument("--json", dest="as_json", action="store_true", help="Emit machine-readable JSON delta report")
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


def _usage() -> str:
    return (
        "usage: tun.py <command> [args...]\n\n"
        "Commands:\n"
        "  auto <file> [args...]                   Inspect and build best-fit HTML in one step\n"
        "  split --data F --by COL --out DIR       Split data into isolated audience folders (Rule 1)\n"
        "  refresh <target> --data F [args...]     Refresh an existing artefact or split dir atomically\n"
        "  inspect <file> [--sheet NAME] [--json]  Profile data and recommend Tún shapes\n"
        "  shapes                                  List all available artefact shapes\n"
        "  build <shape> [args...]                 Build an artefact (supports --theme)\n"
        "  verify <file> [args...]                 Verify a built artefact\n"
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
