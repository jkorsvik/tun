#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Audience-split engine for Tún (Rule 1: the folder is the security boundary).

Partitions a CSV, TSV, JSON, or Excel (.xlsx) dataset in memory BEFORE any
artefact is written, builds one self-contained folder per audience, verifies
folder completeness and row-level isolation on every written artefact, and
writes a sender-only SPLIT-MANIFEST.txt in the parent output directory.

Stdlib only. Cross-platform (Linux, macOS, Windows).
"""
from __future__ import annotations

import ast
import csv
import hashlib
import importlib
import math
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

TOOLS_DIR = pathlib.Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import tun_artefact  # noqa: E402
import tun_core  # noqa: E402
from tun_artefact import SCRIPT_RE, decode_assignment, extract_from_html_scripts  # noqa: E402

_TRANSLIT = str.maketrans({
    "æ": "ae", "ø": "o", "å": "a",
    "Æ": "ae", "Ø": "o", "Å": "a",
    "ä": "a", "ö": "o", "ü": "u",
    "Ä": "a", "Ö": "o", "Ü": "u",
    "é": "e", "è": "e", "ê": "e",
    "É": "e", "È": "e", "Ê": "e",
})

# Windows forbids these basenames (case-insensitive) for files and directories.
_WIN_RESERVED = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{i}" for i in range(1, 10)}
    | {f"lpt{i}" for i in range(1, 10)}
)

_MANIFEST_ENTRY_RE = re.compile(
    r"^\s{2}([^/\s]+)/\s+audience=(.+?)\s+rows=(\d+)\s+"
    r"\[(isolated|ALL-AUDIENCES \(leadership only\))\]\s+"
    r"files=([^\s,]+(?:,\s*[^\s,]+)*)\s*$"
)
_MANIFEST_FOLDER_LINE_RE = re.compile(r"^\s{2}\S+/\s+audience=")
_MANIFEST_TOTAL_RE = re.compile(r"^Total rows\s*:\s*(\d+)\s+across\s+(\d+)\s+audience folder\(s\)\s*$", re.MULTILINE)
_MANIFEST_SHA_RE = re.compile(r"^\s{6}sha256\s+([^:\s]+)\s*:\s*([0-9a-f]{64})\s*$")


class OmittedSplitColumnError(ValueError):
    """Raised when a register split omitted `by_col` from `--columns` without `expected_rows`."""


@dataclass(frozen=True)
class SplitConfig:
    """Typed configuration for a Rule-1 audience split."""

    data_path: pathlib.Path
    by_col: str
    out_dir: pathlib.Path
    shape: str = "dashboard"
    mode: str = "bundled"
    title: str = ""
    source: str = ""
    requested_by: str = ""
    lang: str = "nb"
    sheet: str = ""
    dimension: str = ""
    measure: str = ""
    time_col: str = ""
    filters: str = ""
    kpis: str = ""
    columns: str = ""
    numeric: str = ""
    sort: str = ""
    desc: bool = False
    group_by: str = ""
    page_size: int = 0
    favicon: str = ""
    feedback_to: str = ""
    annotate: bool = False
    no_tun_hint: bool = False
    include_all: bool = False
    clean: bool = False
    verify: bool = False
    theme_path: pathlib.Path | None = None


def slugify_audience(value: str) -> str:
    """Turn an audience label into a safe, cross-platform folder or file stem."""
    norm = unicodedata.normalize("NFC", value).strip().translate(_TRANSLIT).lower()
    slug = re.sub(r"[^a-z0-9]+", "-", norm).strip("-")
    if not slug or slug in (".", ".."):
        return "audience"
    slug = slug[:64].rstrip("-") or "audience"
    if slug in _WIN_RESERVED:
        slug = f"{slug}-aud"
    return slug


def partition_rows(
    rows: list[dict[str, Any]],
    by_col: str,
) -> tuple[list[tuple[str, str, list[dict[str, Any]]]], list[str]]:
    """Partition rows in memory by `by_col` (NFC-normalized).

    Refuses missing `by_col` or any blank audience cell (Rule 1: never drop or
    dump unattributed rows into a catch-all folder).
    """
    if not rows:
        tun_core.die("input contained zero rows")
    cols = tun_core.columns(rows)
    if by_col not in cols:
        tun_core.die(f"--by {by_col!r} not found. Available columns: {', '.join(cols)}")

    blanks: list[int] = []
    buckets: dict[str, list[dict[str, Any]]] = {}
    for idx, row in enumerate(rows, 1):
        raw = row.get(by_col)
        key = "" if raw is None else unicodedata.normalize("NFC", str(raw)).strip()
        if not key:
            blanks.append(idx)
            continue
        buckets.setdefault(key, []).append(row)

    if blanks:
        shown = ", ".join(str(n) for n in blanks[:10])
        more = f" (+{len(blanks) - 10} more)" if len(blanks) > 10 else ""
        tun_core.die(
            f"--by {by_col!r} is blank on data row(s) {shown}{more}. "
            "Fix or filter blank audience values before splitting (Rule 1)."
        )

    used: set[str] = set()
    notes: list[str] = []
    groups: list[tuple[str, str, list[dict[str, Any]]]] = []
    for label in sorted(buckets, key=lambda s: (s.casefold(), s)):
        base_slug = slugify_audience(label)
        slug = base_slug
        n = 2
        while slug in used:
            slug = f"{base_slug}-{n}"
            n += 1
        if slug != base_slug:
            notes.append(f"disambiguated folder slug for {label!r} -> {slug}/")
        used.add(slug)
        groups.append((label, slug, buckets[label]))
    return groups, notes


def write_temp_csv(
    dest: pathlib.Path,
    fieldnames: list[str],
    rows: list[dict[str, Any]],
    *,
    mtime_from: pathlib.Path | None = None,
) -> None:
    """Write rows as UTF-8 CSV into a temp path, preserving source mtime for Extracted provenance."""
    with dest.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: ("" if row.get(k) is None else row.get(k)) for k in fieldnames})
    if mtime_from is not None and mtime_from.exists():
        st = mtime_from.stat()
        os.utime(dest, ns=(st.st_atime_ns, st.st_mtime_ns))


def _cell_matches_audience(val: Any, expected_audience: str, expected_num: int | float | None) -> bool:
    """Compare a built cell against `expected_audience`, accounting for builder numeric coercion."""
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        if expected_num is None:
            return False
        v_f, e_f = float(val), float(expected_num)
        return (math.isnan(v_f) and math.isnan(e_f)) or v_f == e_f
    raw = "" if val is None else unicodedata.normalize("NFC", str(val)).strip()
    return raw == expected_audience


def _canonical_register_cell(val: Any, is_numeric: bool) -> Any:
    """Normalise a source or built register cell for exact projected-row multiset comparison."""
    if val is None or val == "":
        return ""
    if is_numeric:
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            return float(val)
        n = tun_core.to_number(val)
        if n is not None:
            return float(n)
    return unicodedata.normalize("NFC", str(val)).strip()


def verify_folder_isolation(
    html_file: pathlib.Path,
    *,
    shape: str,
    mode: str,
    by_col: str,
    expected_audience: str,
    expected_count: int,
    expected_rows: list[dict[str, Any]] | None = None,
) -> None:
    """Prove the audience folder holds ONLY expected files and ONLY `expected_audience` rows.

    Raises ValueError (or OmittedSplitColumnError when a register omitted `by_col` from
    `--columns` and no `expected_rows` were provided) on any stray file, count mismatch,
    missing payload, or cross-audience row.
    """
    folder = html_file.parent
    expected_files = {html_file.name} | ({"data.js"} if shape == "dashboard" and mode == "paired" else set())
    actual_files = {p.name for p in folder.iterdir()}
    if actual_files != expected_files:
        raise ValueError(
            f"unexpected files in {folder.name}/: found {sorted(actual_files)}, expected {sorted(expected_files)}"
        )

    html_text = html_file.read_text(encoding="utf-8")
    expected_num = tun_core.to_number(expected_audience)

    if shape == "dashboard":
        if mode == "paired":
            data_js = folder / "data.js"
            if '<script src="./data.js"></script>' not in html_text:
                raise ValueError(f"{html_file.name} missing paired ./data.js script tag")
            for block in SCRIPT_RE.findall(html_text):
                if re.search(r"^\s*window\.DASHBOARD_DATA\s*=", block, re.MULTILINE):
                    raise ValueError(f"{html_file.name} unexpectedly inlines DASHBOARD_DATA in paired mode")
            rows = decode_assignment(data_js.read_text(encoding="utf-8"), r"^\s*window\.DASHBOARD_DATA\s*=")
            # Verify the paired shell's provenance row count agrees with the isolated dataset.
            rc_raw = tun_artefact.extract_provenance(html_text).get("rows_inlined", "")
            if not re.fullmatch(r"[0-9 \u00a0,]+", rc_raw) or int(re.sub(r"[^0-9]", "", rc_raw)) != expected_count:
                raise ValueError(f"{html_file.name} provenance row count does not match {expected_count}")
            # Verify pre-rendered no-JS rows cannot exceed expected_count (capped at 8 in build_dashboard.py).
            nojs_m = re.search(r'<section class="nojs"[^>]*>.*?<tbody>(.*?)</tbody>', html_text, re.DOTALL)
            if nojs_m and nojs_m.group(1).count("<tr>") > min(expected_count, 8):
                raise ValueError(f"{html_file.name} no-JS preview holds more rows than audience count")
        else:
            rows = extract_from_html_scripts(html_text, r"^\s*window\.DASHBOARD_DATA\s*=")

        if not isinstance(rows, list):
            raise ValueError("DASHBOARD_DATA is not a JSON list")
        if len(rows) != expected_count:
            raise ValueError(f"row count mismatch: built {len(rows)}, expected {expected_count}")
        leaked = {
            str(r.get(by_col, "")).strip()
            for r in rows
            if not _cell_matches_audience(r.get(by_col), expected_audience, expected_num)
        }
        if leaked:
            raise ValueError(
                f"cross-audience leak in {folder.name}/: "
                f"expected only {expected_audience!r}, found {sorted(leaked)}"
            )
        return

    if shape == "register":
        meta = extract_from_html_scripts(html_text, r"^\s*const\s+META\s*=")
        rows = extract_from_html_scripts(html_text, r"^\s*const\s+ROWS\s*=")
        if not isinstance(meta, dict) or not isinstance(rows, list):
            raise ValueError("REGISTER payload malformed")
        if len(rows) != expected_count:
            raise ValueError(f"row count mismatch: built {len(rows)}, expected {expected_count}")
        cols = meta.get("columns") or []
        numeric_set = set(meta.get("numeric") or [])
        if by_col in cols:
            idx = cols.index(by_col)
            leaked = {
                (str(r[idx]).strip() if idx < len(r) else "<missing>")
                for r in rows
                if idx >= len(r) or not _cell_matches_audience(r[idx], expected_audience, expected_num)
            }
            if leaked:
                raise ValueError(
                    f"cross-audience leak in {folder.name}/: "
                    f"expected only {expected_audience!r}, found {sorted(leaked)}"
                )
        else:
            if expected_rows is None:
                raise OmittedSplitColumnError(
                    f"register omitted {by_col!r} from --columns and no expected_rows were supplied to verify isolation"
                )
            want = Counter(
                tuple(_canonical_register_cell(r.get(col), i in numeric_set) for i, col in enumerate(cols))
                for r in expected_rows
            )
            got = Counter(
                tuple(_canonical_register_cell(r[i] if i < len(r) else "", i in numeric_set) for i in range(len(cols)))
                for r in rows
            )
            if got != want:
                raise ValueError(
                    f"cross-audience row mismatch in {folder.name}/ (column {by_col!r} omitted from --columns)"
                )
        return

    raise ValueError(f"unsupported split verification shape: {shape!r}")


def sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_split_manifest(split_dir: pathlib.Path) -> dict[str, Any]:
    """Parse `SPLIT-MANIFEST.txt` inside a `tun split` directory into structured metadata."""
    manifest_path = split_dir / "SPLIT-MANIFEST.txt"
    if not manifest_path.is_file():
        tun_core.die(
            f"{split_dir}: directory does not contain SPLIT-MANIFEST.txt. "
            "Pass a dashboard/register HTML file or a directory created by tun split."
        )
    text = manifest_path.read_text(encoding="utf-8")
    source_m = re.search(r"^Source\s*:\s*(.+?)\s*$", text, re.MULTILINE)
    by_m = re.search(r"^Split by\s*:\s*(.+?)\s*$", text, re.MULTILINE)
    sm_m = re.search(r"^Shape/Mode\s*:\s*(\w+)\s*\((\w+)", text, re.MULTILINE)
    total_m = _MANIFEST_TOTAL_RE.search(text)
    if not (by_m and sm_m and total_m):
        tun_core.die(f"{manifest_path}: could not parse Split by / Shape/Mode / Total rows fields")
    declared_total_rows = int(total_m.group(1))
    declared_audiences = int(total_m.group(2))

    entries: list[dict[str, Any]] = []
    include_all = False
    current_entry: dict[str, Any] | None = None

    for lineno, line in enumerate(text.splitlines(), 1):
        m = _MANIFEST_ENTRY_RE.match(line)
        if m:
            folder_slug, raw_label, row_str, tag, files_str = m.groups()
            try:
                parsed_label = ast.literal_eval(raw_label.strip())
            except (ValueError, SyntaxError) as exc:
                tun_core.die(f"{manifest_path}:{lineno}: malformed audience label ({exc})")
            if not isinstance(parsed_label, str):
                tun_core.die(f"{manifest_path}:{lineno}: audience label must be a string")
            is_isolated = not tag.startswith("ALL-AUDIENCES")
            if not is_isolated:
                include_all = True
            current_entry = {
                "folder": folder_slug,
                "audience": parsed_label,
                "rows": int(row_str),
                "isolated": is_isolated,
                "files": [f.strip() for f in files_str.split(",") if f.strip()],
                "sha256": {},
            }
            entries.append(current_entry)
            continue
        if _MANIFEST_FOLDER_LINE_RE.match(line):
            tun_core.die(f"{manifest_path}:{lineno}: malformed audience entry line: {line.strip()!r}")
        sm = _MANIFEST_SHA_RE.match(line)
        if sm and current_entry is not None:
            current_entry["sha256"][sm.group(1)] = sm.group(2)

    isolated_entries = [e for e in entries if e["isolated"]]
    if len(isolated_entries) != declared_audiences:
        tun_core.die(
            f"{manifest_path}: header declares {declared_audiences} audience folder(s), "
            f"but parsed {len(isolated_entries)} isolated entry/entries"
        )
    parsed_total_rows = sum(e["rows"] for e in isolated_entries)
    if parsed_total_rows != declared_total_rows:
        tun_core.die(
            f"{manifest_path}: header declares {declared_total_rows} total row(s), "
            f"but isolated entries sum to {parsed_total_rows}"
        )
    if len({e["folder"] for e in entries}) != len(entries):
        tun_core.die(f"{manifest_path}: duplicate folder slug in manifest")

    return {
        "manifest_path": manifest_path,
        "source": source_m.group(1).strip() if source_m else "",
        "by_col": by_m.group(1).strip(),
        "shape": sm_m.group(1).strip(),
        "mode": sm_m.group(2).strip(),
        "include_all": include_all,
        "entries": entries,
    }


def apply_theme(out_file: pathlib.Path, theme_file: pathlib.Path) -> None:
    """Apply a brand JSON theme file to a built HTML artefact via tools/theme.py."""
    if not (TOOLS_DIR / "theme.py").is_file():
        tun_core.die("tools/theme.py is not available; cannot apply --theme")
    theme_mod = importlib.import_module("theme")
    try:
        theme_obj = theme_mod.load_theme(theme_file)
        updated = theme_mod.apply_theme_to_html(out_file.read_text(encoding="utf-8"), theme_obj)
    except (ValueError, OSError) as exc:
        tun_core.die(f"--theme: {exc}")
    out_file.write_text(updated, encoding="utf-8")


def validate_clean_target(
    out_dir: pathlib.Path,
    *,
    protected_paths: Sequence[pathlib.Path] = (),
    action: str = "--clean",
) -> None:
    """Validate that a non-empty `out_dir` is a safe previous `tun split` directory."""
    resolved_out = out_dir.resolve()
    if resolved_out == resolved_out.parent or resolved_out == pathlib.Path.home().resolve():
        tun_core.die(f"refusing {action} on filesystem root or home directory: {resolved_out}")
    for protected in protected_paths:
        resolved_p = protected.resolve()
        if resolved_p == resolved_out or resolved_p.is_relative_to(resolved_out):
            tun_core.die(
                f"refusing {action} on {out_dir}: it contains input file {protected}. "
                "Write split output to a dedicated subdirectory instead."
            )
    if not (out_dir / "SPLIT-MANIFEST.txt").is_file():
        tun_core.die(
            f"refusing {action} on {out_dir}: no SPLIT-MANIFEST.txt found. "
            f"{action} only modifies directories previously created by tun split."
        )


def _validate_output_dir(
    out_dir: pathlib.Path,
    *,
    clean: bool,
    protected_paths: Sequence[pathlib.Path] = (),
) -> None:
    """Validate that `out_dir` is safe to populate without modifying it yet."""
    if out_dir.exists():
        if not out_dir.is_dir():
            tun_core.die(f"--out {out_dir} exists and is not a directory")
        if any(out_dir.iterdir()):
            if not clean:
                tun_core.die(
                    f"--out {out_dir} is not empty. Choose a fresh directory, or pass --clean "
                    "if it is a previous tun split output directory (Rule 1)."
                )
            validate_clean_target(out_dir, protected_paths=protected_paths, action="--clean")


def _commit_staged_dir(
    staged_dir: pathlib.Path,
    out_dir: pathlib.Path,
    *,
    clean: bool,
) -> None:
    """Commit verified staged folders and SPLIT-MANIFEST.txt into `out_dir`."""
    if out_dir.exists():
        if clean:
            for child in list(out_dir.iterdir()):
                if child.is_dir() and not child.is_symlink():
                    shutil.rmtree(child)
                else:
                    child.unlink()
        elif any(out_dir.iterdir()):
            tun_core.die(
                f"--out {out_dir} became non-empty during split; refusing to overwrite (Rule 1)."
            )
    else:
        out_dir.mkdir(parents=True, exist_ok=True)

    for child in list(staged_dir.iterdir()):
        shutil.move(str(child), str(out_dir / child.name))


def run_split(
    cfg: SplitConfig,
    *,
    dashboard_defaults: dict[str, str] | None = None,
    rows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Execute a full Rule-1 audience split and return a structured manifest dict."""
    if cfg.shape not in ("dashboard", "register"):
        tun_core.die(f"--shape must be 'dashboard' or 'register' (got {cfg.shape!r})")
    if cfg.mode not in ("bundled", "paired"):
        tun_core.die(f"--mode must be 'bundled' or 'paired' (got {cfg.mode!r})")
    if cfg.page_size < 0:
        tun_core.die(f"--page-size must be non-negative (got {cfg.page_size})")
    if cfg.shape == "register":
        if cfg.mode == "paired":
            tun_core.die("--mode paired is only supported with --shape dashboard")
        bad_dash_opts = [
            flag
            for flag, val in (
                ("--dimension", cfg.dimension),
                ("--measure", cfg.measure),
                ("--time", cfg.time_col),
                ("--filters", cfg.filters),
                ("--kpis", cfg.kpis),
            )
            if val
        ]
        if bad_dash_opts:
            tun_core.die(f"{', '.join(bad_dash_opts)} is only supported with --shape dashboard")
    else:
        bad_reg_opts = [
            flag
            for flag, val in (
                ("--columns", cfg.columns),
                ("--numeric", cfg.numeric),
                ("--sort", cfg.sort),
                ("--desc", cfg.desc),
                ("--group-by", cfg.group_by),
                ("--page-size", cfg.page_size),
            )
            if val
        ]
        if bad_reg_opts:
            tun_core.die(f"{', '.join(bad_reg_opts)} is only supported with --shape register")
    if cfg.theme_path is not None and not cfg.theme_path.is_file():
        tun_core.die(f"{cfg.theme_path}: theme file not found")

    if rows is None:
        rows = tun_core.read_rows(cfg.data_path, sheet=cfg.sheet or None)
    col_names = tun_core.columns(rows)
    groups, notes = partition_rows(rows, cfg.by_col)

    base_title = cfg.title.strip() or re.sub(r"[-_]+", " ", cfg.data_path.stem).strip().title() or "Rapport"
    base_source = cfg.source.strip() or (f"{cfg.data_path.name} ({cfg.sheet})" if cfg.sheet else cfg.data_path.name)
    html_name = f"{slugify_audience(base_title)}.html"

    defaults = dashboard_defaults or {}
    eff_dim = cfg.dimension or defaults.get("dimension", "")
    eff_measure = cfg.measure or defaults.get("measure", "")
    eff_time = cfg.time_col or defaults.get("time", "")
    eff_filters = cfg.filters or defaults.get("filters", "")

    if cfg.shape == "dashboard" and (not eff_dim or not eff_measure):
        tun_core.die(
            "dashboard split needs a dimension and a numeric measure; "
            "pass --dimension and --measure, or use --shape register"
        )

    builder = TOOLS_DIR / ("build_dashboard.py" if cfg.shape == "dashboard" else "build_register.py")
    protected = [cfg.data_path] + ([cfg.theme_path] if cfg.theme_path is not None else [])
    _validate_output_dir(cfg.out_dir, clean=cfg.clean, protected_paths=protected)

    # _alle / _all begins with '_', which slugify_audience never emits, so it cannot collide with any audience.
    all_slug = "_alle" if cfg.lang == "nb" else "_all"
    build_jobs: list[tuple[str, str, list[dict[str, Any]], bool]] = [
        (label, slug, grp_rows, True) for label, slug, grp_rows in groups
    ]
    if cfg.include_all:
        all_label = "Alle" if cfg.lang == "nb" else "All"
        build_jobs.append((all_label, all_slug, rows, False))

    manifest_entries: list[dict[str, Any]] = []
    verified_sample = ""
    with tempfile.TemporaryDirectory(prefix="tun-split-") as td:
        tmp_dir = pathlib.Path(td)
        staged_dir = tmp_dir / "staged"
        staged_dir.mkdir()

        for label, slug, grp_rows, verify_isolated in build_jobs:
            csv_path = tmp_dir / f"{slug}.csv"
            write_temp_csv(csv_path, col_names, grp_rows, mtime_from=cfg.data_path)

            folder = staged_dir / slug
            folder.mkdir(parents=True, exist_ok=True)
            out_html = folder / html_name
            aud_title = f"{base_title} — {label}"
            aud_source = f"{base_source} ({cfg.by_col}={label})" if verify_isolated else f"{base_source} ({label})"

            cmd = [
                sys.executable, str(builder),
                "--data", str(csv_path),
                "--title", aud_title,
                "--source", aud_source,
                "--lang", cfg.lang,
                "--out", str(out_html),
            ]
            if cfg.requested_by:
                cmd.extend(["--requested-by", cfg.requested_by])
            if cfg.shape == "dashboard":
                cmd.extend(["--dimension", eff_dim, "--measure", eff_measure, "--mode", cfg.mode])
                if eff_time:
                    cmd.extend(["--time", eff_time])
                if eff_filters:
                    cmd.extend(["--filters", eff_filters])
                if cfg.kpis:
                    cmd.extend(["--kpis", cfg.kpis])
            else:
                if cfg.columns:
                    cmd.extend(["--columns", cfg.columns])
                if cfg.numeric:
                    cmd.extend(["--numeric", cfg.numeric])
                if cfg.sort:
                    cmd.extend(["--sort", cfg.sort])
                if cfg.desc:
                    cmd.append("--desc")
                if cfg.group_by:
                    cmd.extend(["--group-by", cfg.group_by])
                if cfg.page_size > 0:
                    cmd.extend(["--page-size", str(cfg.page_size)])

            if cfg.favicon:
                cmd.extend(["--favicon", cfg.favicon])
            if cfg.feedback_to:
                cmd.extend(["--feedback-to", cfg.feedback_to])
            if cfg.annotate:
                cmd.append("--annotate")
            if cfg.no_tun_hint:
                cmd.append("--no-tun-hint")

            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
            if proc.returncode != 0:
                tun_core.die(f"build failed for audience {label!r}: {(proc.stderr or proc.stdout).strip()}")

            if cfg.theme_path is not None:
                apply_theme(out_html, cfg.theme_path)

            if verify_isolated:
                try:
                    verify_folder_isolation(
                        out_html,
                        shape=cfg.shape,
                        mode=cfg.mode,
                        by_col=cfg.by_col,
                        expected_audience=label,
                        expected_count=len(grp_rows),
                        expected_rows=grp_rows,
                    )
                except ValueError as exc:
                    tun_core.die(f"Rule 1 isolation check failed: {exc}")

            files = [out_html.name]
            digests = {out_html.name: sha256_file(out_html)}
            data_js = folder / "data.js"
            if cfg.mode == "paired" and data_js.is_file():
                files.append(data_js.name)
                digests[data_js.name] = sha256_file(data_js)

            manifest_entries.append({
                "audience": label,
                "folder": slug,
                "rows": len(grp_rows),
                "isolated": verify_isolated,
                "files": files,
                "sha256": digests,
            })

        manifest_lines = [
            "Tún Audience Split Manifest (sender-only — DO NOT share this parent folder)",
            "=" * 74,
            f"Source     : {base_source}",
            f"Split by   : {cfg.by_col}",
            f"Shape/Mode : {cfg.shape} ({cfg.mode})",
            f"Total rows : {len(rows)} across {len(groups)} audience folder(s)",
            "",
            "Rule 1: Share each subfolder ONLY with its own audience. Never share the parent folder.",
            "",
        ]
        for entry in manifest_entries:
            tag = "isolated" if entry["isolated"] else "ALL-AUDIENCES (leadership only)"
            manifest_lines.append(
                f"  {entry['folder'] + '/':<24}  audience={entry['audience']!r:<20}  "
                f"rows={entry['rows']:<6}  [{tag}]  files={', '.join(entry['files'])}"
            )
            for fname, digest in entry["sha256"].items():
                manifest_lines.append(f"      sha256 {fname}: {digest}")
        if notes:
            manifest_lines.append("")
            manifest_lines.extend(f"Note: {n}" for n in notes)

        (staged_dir / "SPLIT-MANIFEST.txt").write_text("\n".join(manifest_lines) + "\n", encoding="utf-8")

        if cfg.verify:
            first_isolated = next((e for e in manifest_entries if e["isolated"]), None)
            if first_isolated is not None:
                sample_folder = staged_dir / first_isolated["folder"]
                sample_html = sample_folder / first_isolated["files"][0]
                paired_js = (sample_folder / "data.js") if cfg.mode == "paired" else None
                # Verify in a private scratch dir so .verify*.png never pollutes any audience folder.
                tun_artefact.run_verifiers_isolated(
                    sample_html,
                    shape=cfg.shape,
                    verify_dir=tmp_dir / "verify-sample",
                    paired_data_js=paired_js,
                    context_label=f"split sample {first_isolated['folder']}/{first_isolated['files'][0]}",
                )
                verified_sample = f"{first_isolated['folder']}/{first_isolated['files'][0]}"

        _commit_staged_dir(staged_dir, cfg.out_dir, clean=cfg.clean)

    return {
        "source": base_source,
        "split_by": cfg.by_col,
        "shape": cfg.shape,
        "mode": cfg.mode,
        "total_rows": len(rows),
        "audiences": len(groups),
        "verified": cfg.verify,
        "verified_sample": verified_sample,
        "notes": notes,
        "folders": manifest_entries,
    }
