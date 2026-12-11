#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Atomic in-place refresh engine for Tún artefacts and Rule-1 split folders.

Reads embedded metadata (provenance, language, shape, columns, filters, KPIs,
favicon, annotate, feedback link, sort, validated brand theme) directly from an
existing dashboard HTML, paired dashboard, register HTML, or `tun split`
directory (`SPLIT-MANIFEST.txt`), rebuilds with fresh data in a private staging
directory, runs isolation and optional browser+a11y verification BEFORE touching
the destination, updates target files atomically in place (preserving POSIX file
modes and SharePoint folder identity), and reports exact before/after deltas and
anomaly warnings.

Stdlib only. Cross-platform (Linux, macOS, Windows).
"""
from __future__ import annotations

import ast
import csv
import html
import importlib
import io
import json
import os
import pathlib
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from typing import Any

TOOLS_DIR = pathlib.Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import tun_core  # noqa: E402
import tun_split  # noqa: E402

_HTML_LANG_RE = re.compile(r'<html\b[^>]*\blang="([a-z]{2})"', re.IGNORECASE)
_TITLE_RE = re.compile(r"<title>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_COMMENT_RE = re.compile(r"<!--(.*?)-->", re.DOTALL)
_FAVICON_RE = re.compile(r'<link\b[^>]*\brel="icon"[^>]*\bhref="([^"]+)"', re.IGNORECASE)
_THEME_STYLE_RE = re.compile(r'<style\s+data-tun-theme="([^"]*)">(.*?)</style>', re.IGNORECASE | re.DOTALL)
_THEME_NOTE_RE = re.compile(r'<p\s+class="tun-theme-note">(.*?)</p>', re.IGNORECASE | re.DOTALL)
_REG_SOURCE_SUFFIX_RE = re.compile(
    r"\s+—\s+[0-9 \u00a0,]+\s+(?:rader|rows),\s+[0-9 \u00a0,]+\s+(?:kolonner|columns)\s*$"
)
_MANIFEST_ENTRY_RE = re.compile(
    r"^\s{2}([^/\s]+)/\s+audience=(.+?)\s+rows=(\d+)\s+"
    r"\[(isolated|ALL-AUDIENCES \(leadership only\))\]\s+"
    r"files=([^\s,]+(?:,\s*[^\s,]+)*)\s*$"
)
_CSV_BACKTICK_RE = re.compile(r"^\s*window\.DASHBOARD_CSV\s*=\s*`(.*?)`\s*;?", re.MULTILINE | re.DOTALL)

# Reverse mapping from tools/build_dashboard.py KPI_CARDS value expressions to --kpis card names.
_KPI_EXPR_TO_KEY: tuple[tuple[str, str], ...] = (
    ("uniq(valued(rows, META.measure), META.timeColumn)", "per_period"),
    ("fmt(total)", "total"),
    ("fmt(dims)", "distinct"),
    ("fmt(avg)", "mean"),
    ("fmt(rows.length)", "rows"),
)

# Reverse mapping from tools/theme.py CSS custom properties to JSON theme keys.
_CSS_VAR_TO_THEME_KEY: dict[str, str] = {
    "--accent": "accent",
    "--accent-dark": "accent_dark",
    "--bg": "surface",
    "--ink": "text",
}


@dataclass(frozen=True)
class RefreshConfig:
    """Typed configuration for refreshing an existing artefact or split directory."""

    target: pathlib.Path
    data_path: pathlib.Path
    out_path: pathlib.Path | None = None
    source: str = ""
    requested_by: str = ""
    sheet: str = ""
    theme_path: pathlib.Path | None = None
    verify: bool = False


@dataclass(frozen=True)
class _CommonMeta:
    lang: str
    title: str
    source: str
    requested_by: str
    favicon: str
    feedback_to: str
    annotate: bool
    no_tun_hint: bool
    theme: dict[str, str] | None


@dataclass(frozen=True)
class _DashboardSpec:
    common: _CommonMeta
    mode: str
    dimension: str
    time_col: str
    measure: str
    filters: tuple[str, ...]
    kpis: tuple[str, ...]
    old_rows: int
    old_total: float
    old_categories: frozenset[str]
    inspect_warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class _RegisterSpec:
    common: _CommonMeta
    columns: tuple[str, ...]
    numeric: tuple[str, ...]
    sort: str
    desc: bool
    group_by: str
    page_size: int
    old_rows: int


@dataclass(frozen=True)
class _SplitDirSpec:
    shape: str
    mode: str
    by_col: str
    include_all: bool
    base_title: str
    base_source: str
    sample: _DashboardSpec | _RegisterSpec
    old_rows: int
    old_audiences: dict[str, int]


def _extract_provenance(html_text: str) -> dict[str, str]:
    """Read Source data / Requested by / Rows inlined from the first PROVENANCE comment."""
    out: dict[str, str] = {}
    for comment in _COMMENT_RE.findall(html_text):
        if "PROVENANCE" not in comment:
            continue
        for key, label in (
            ("source", "Source data"),
            ("requested_by", "Requested by"),
            ("rows_inlined", "Rows inlined"),
        ):
            m = re.search(rf"^\s*{re.escape(label)}\s*:\s*(.+?)\s*$", comment, re.MULTILINE)
            if m:
                out[key] = html.unescape(m.group(1).strip())
        break
    return out


def _extract_favicon(html_text: str) -> str:
    """Return 'none' for empty data:, icon, or the data URI if a custom icon link is present."""
    m = _FAVICON_RE.search(html_text)
    if not m:
        return ""
    href = html.unescape(m.group(1).strip())
    if href == "data:,":
        return "none"
    if href.startswith("data:"):
        return href
    return ""


def _extract_feedback_to(html_text: str) -> str:
    """Extract the feedback target URL / mailto from tools/feedback_link.py's embedded script."""
    if 'id="tun-feedback"' not in html_text:
        return ""
    for block in tun_split.SCRIPT_RE.findall(html_text):
        if "tun-feedback" not in block:
            continue
        try:
            cfg = tun_split.decode_assignment(block, r"^\s*var\s+C\s*=")
        except (ValueError, json.JSONDecodeError):
            continue
        if isinstance(cfg, dict) and isinstance(cfg.get("base"), str):
            return cfg["base"].strip()
    return ""


def _extract_validated_theme(html_text: str) -> dict[str, str] | None:
    """Parse an existing <style data-tun-theme=...> + note back into a validated theme dict."""
    style_m = _THEME_STYLE_RE.search(html_text)
    note_m = _THEME_NOTE_RE.search(html_text)
    if not style_m and not note_m:
        return None
    raw: dict[str, str] = {}
    if style_m:
        raw["name"] = html.unescape(style_m.group(1).strip()) or "custom"
        css_body = style_m.group(2)
        for decl in re.findall(r"(--[a-z-]+)\s*:\s*([^;}\s]+)", css_body, re.IGNORECASE):
            key = _CSS_VAR_TO_THEME_KEY.get(decl[0].lower())
            if key and key not in raw:
                raw[key] = decl[1].strip()
    if note_m:
        raw["footer_note"] = html.unescape(note_m.group(1).strip())
    if not (TOOLS_DIR / "theme.py").is_file():
        return None
    theme_mod = importlib.import_module("theme")
    try:
        return theme_mod.validate_theme(raw)
    except ValueError as exc:
        tun_core.die(f"preserved theme in existing artefact is invalid ({exc}); pass --theme to replace it")


def _extract_dashboard_kpis(html_text: str) -> tuple[str, ...]:
    """Reconstruct explicit --kpis card list when non-default KPI cards were built."""
    for block in tun_split.SCRIPT_RE.findall(html_text):
        m = re.search(r"function\s+renderKpis\s*\([^)]*\)\s*\{(.*?)^\s*\}", block, re.MULTILINE | re.DOTALL)
        if not m:
            continue
        body = m.group(1)
        cm = re.search(r"const\s+cards\s*=\s*\[(.*?)\]\s*;", body, re.DOTALL)
        if not cm:
            continue
        cards_src = cm.group(1)
        # Default (no --kpis / --measure-kind) cards use JS template literals (`... ${META.measure}`).
        if "`" in cards_src and "${META." in cards_src:
            return ()
        keys: list[str] = []
        for line in cards_src.splitlines():
            if "value:" not in line:
                continue
            val_expr = line.rsplit("value:", 1)[1]
            matched = ""
            for needle, key in _KPI_EXPR_TO_KEY:
                if needle in val_expr:
                    matched = key
                    break
            if not matched:
                tun_core.die(
                    "existing dashboard has custom hand-edited KPI cards that tun refresh cannot "
                    "reproduce automatically; rebuild directly with tools/build_dashboard.py"
                )
            keys.append(matched)
        return tuple(keys)
    return ()


def _extract_dashboard_meta(html_text: str) -> dict[str, Any] | None:
    """Extract {dimension, time, measure, filters} from single-file-dashboard.html's bounded const META."""
    for block in tun_split.SCRIPT_RE.findall(html_text):
        m_meta = re.search(r"^\s*const\s+META\s*=\s*\{(.*?)^\s*\}\s*;", block, re.MULTILINE | re.DOTALL)
        if not m_meta:
            continue
        meta_body = m_meta.group(1)
        dim_m = re.search(r"^\s*dimension\s*:\s*", meta_body, re.MULTILINE)
        meas_m = re.search(r"^\s*measure\s*:\s*", meta_body, re.MULTILINE)
        filt_m = re.search(r"^\s*filters\s*:\s*", meta_body, re.MULTILINE)
        if not (dim_m and meas_m and filt_m):
            continue
        dec = json.JSONDecoder()
        try:
            dim, _ = dec.raw_decode(meta_body, dim_m.end())
            meas, _ = dec.raw_decode(meta_body, meas_m.end())
            filters, _ = dec.raw_decode(meta_body, filt_m.end())
            time_col = ""
            time_m = re.search(r"^\s*timeColumn\s*:\s*", meta_body, re.MULTILINE)
            if time_m:
                time_col, _ = dec.raw_decode(meta_body, time_m.end())
        except (ValueError, json.JSONDecodeError):
            continue
        if isinstance(dim, str) and isinstance(meas, str) and isinstance(filters, list):
            return {
                "dimension": dim,
                "time": time_col if isinstance(time_col, str) else "",
                "measure": meas,
                "filters": [str(f) for f in filters],
            }
    return None


def _parse_paired_data_js(data_js: pathlib.Path) -> list[dict[str, Any]] | None:
    """Load rows from sibling data.js (both window.DASHBOARD_DATA JSON and Route-B window.DASHBOARD_CSV)."""
    if not data_js.is_file():
        return None
    raw = data_js.read_text(encoding="utf-8-sig")
    try:
        decoded = tun_split.decode_assignment(raw, r"^\s*window\.DASHBOARD_DATA\s*=")
        if isinstance(decoded, list):
            return decoded
    except (ValueError, json.JSONDecodeError):
        pass
    csv_m = _CSV_BACKTICK_RE.search(raw)
    if csv_m:
        text = csv_m.group(1).strip()
        if not text:
            return []
        first_line = text.splitlines()[0]
        delim = max(("\t", ";", ","), key=lambda d: first_line.count(d))
        if first_line.count(delim) == 0:
            delim = ","
        reader = csv.DictReader(io.StringIO(text), delimiter=delim)
        return [dict(r) for r in reader if any(v is not None and str(v).strip() for v in r.values())]
    return None


def _inspect_single_html(path: pathlib.Path, *, skip_theme: bool = False) -> _DashboardSpec | _RegisterSpec:
    """Inspect a dashboard or register HTML artefact and return its typed rebuild spec + baseline."""
    html_text = path.read_text(encoding="utf-8")
    lang_m = _HTML_LANG_RE.search(html_text)
    lang = lang_m.group(1).lower() if lang_m and lang_m.group(1).lower() in ("nb", "en") else "nb"
    title_m = _TITLE_RE.search(html_text)
    title = html.unescape(title_m.group(1).strip()) if title_m else path.stem
    prov = _extract_provenance(html_text)
    common = _CommonMeta(
        lang=lang,
        title=title,
        source=prov.get("source", ""),
        requested_by=prov.get("requested_by", ""),
        favicon=_extract_favicon(html_text),
        feedback_to=_extract_feedback_to(html_text),
        annotate=any("TUN-REVIEW 1" in b for b in tun_split.SCRIPT_RE.findall(html_text)),
        no_tun_hint='class="tun-credit"' not in html_text,
        theme=None if skip_theme else _extract_validated_theme(html_text),
    )

    dash_meta = _extract_dashboard_meta(html_text)
    if dash_meta is not None:
        is_paired = '<script src="./data.js"></script>' in html_text
        mode = "paired" if is_paired else "bundled"
        inspect_warnings: list[str] = []
        old_rows: list[dict[str, Any]] | None
        if is_paired:
            old_rows = _parse_paired_data_js(path.parent / "data.js")
            if old_rows is None:
                inspect_warnings.append(
                    f"could not read previous rows from {path.parent / 'data.js'}; "
                    "falling back to provenance row count (old measure total unavailable)"
                )
        else:
            try:
                decoded = tun_split.extract_from_html_scripts(html_text, r"^\s*window\.DASHBOARD_DATA\s*=")
                old_rows = decoded if isinstance(decoded, list) else None
            except (ValueError, json.JSONDecodeError):
                old_rows = None

        meas = dash_meta["measure"]
        dim = dash_meta["dimension"]
        if old_rows is not None:
            old_count = len(old_rows)
            old_total = _sum_measure(old_rows, meas)
            old_cats = frozenset(str(r.get(dim, "")).strip() for r in old_rows if r.get(dim) not in (None, ""))
        else:
            rc_str = re.sub(r"[^0-9]", "", prov.get("rows_inlined", ""))
            old_count = int(rc_str) if rc_str else 0
            old_total = 0.0
            old_cats = frozenset()

        return _DashboardSpec(
            common=common,
            mode=mode,
            dimension=dim,
            time_col=dash_meta["time"],
            measure=meas,
            filters=tuple(dash_meta["filters"]),
            kpis=_extract_dashboard_kpis(html_text),
            old_rows=old_count,
            old_total=old_total,
            old_categories=old_cats,
            inspect_warnings=tuple(inspect_warnings),
        )

    try:
        reg_meta = tun_split.extract_from_html_scripts(html_text, r"^\s*const\s+META\s*=")
        reg_rows = tun_split.extract_from_html_scripts(html_text, r"^\s*const\s+ROWS\s*=")
    except (ValueError, json.JSONDecodeError):
        reg_meta, reg_rows = None, None

    if isinstance(reg_meta, dict) and isinstance(reg_rows, list) and "columns" in reg_meta:
        cols = tuple(str(c) for c in (reg_meta.get("columns") or []))
        num_idx = set(reg_meta.get("numeric") or [])
        numeric_cols = tuple(c for i, c in enumerate(cols) if i in num_idx)
        sort_idx = reg_meta.get("sortCol", 0)
        sort_col = cols[sort_idx] if isinstance(sort_idx, int) and 0 <= sort_idx < len(cols) else ""
        sort_desc = bool(reg_meta.get("sortDir", 1) < 0)
        group_idx = reg_meta.get("groupCol")
        group_col = cols[group_idx] if isinstance(group_idx, int) and 0 <= group_idx < len(cols) else ""
        page_size = int(reg_meta.get("pageSize", 50))
        clean_source = _REG_SOURCE_SUFFIX_RE.sub("", common.source).strip()
        reg_common = _CommonMeta(
            lang=common.lang,
            title=common.title,
            source=clean_source,
            requested_by=common.requested_by,
            favicon=common.favicon,
            feedback_to=common.feedback_to,
            annotate=common.annotate,
            no_tun_hint=common.no_tun_hint,
            theme=common.theme,
        )
        return _RegisterSpec(
            common=reg_common,
            columns=cols,
            numeric=numeric_cols,
            sort=sort_col,
            desc=sort_desc,
            group_by=group_col,
            page_size=page_size,
            old_rows=len(reg_rows),
        )

    tun_core.die(
        f"{path}: unsupported artefact for tun refresh. "
        "Supported targets: Tún dashboard HTML, register HTML, or a tun split directory containing SPLIT-MANIFEST.txt."
    )


def _inspect_split_dir(split_dir: pathlib.Path, *, skip_theme: bool = False) -> _SplitDirSpec:
    """Read SPLIT-MANIFEST.txt and one existing audience HTML to reconstruct the split config."""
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
    if not (by_m and sm_m):
        tun_core.die(f"{manifest_path}: could not parse Split by / Shape/Mode fields")

    by_col = by_m.group(1).strip()
    shape = sm_m.group(1).strip()
    mode = sm_m.group(2).strip()
    base_source = source_m.group(1).strip() if source_m else ""

    old_audiences: dict[str, int] = {}
    include_all = False
    sample_html: pathlib.Path | None = None
    sample_label = ""
    old_total_rows = 0

    for line in text.splitlines():
        m = _MANIFEST_ENTRY_RE.match(line)
        if not m:
            continue
        folder_slug, raw_label, row_str, tag, files_str = m.groups()
        try:
            parsed_label = ast.literal_eval(raw_label.strip())
        except (ValueError, SyntaxError):
            continue
        if not isinstance(parsed_label, str):
            continue
        label = parsed_label
        row_cnt = int(row_str)
        if tag.startswith("ALL-AUDIENCES"):
            include_all = True
            continue
        old_audiences[label] = row_cnt
        old_total_rows += row_cnt
        if sample_html is None:
            first_html = next((f.strip() for f in files_str.split(",") if f.strip().endswith(".html")), "")
            if first_html:
                cand = split_dir / folder_slug / first_html
                if cand.is_file():
                    sample_html = cand
                    sample_label = label

    if sample_html is None:
        tun_core.die(f"{split_dir}: no existing audience HTML artefact found to inspect")

    sample = _inspect_single_html(sample_html, skip_theme=skip_theme)
    title_suffix = f" — {sample_label}"
    sample_title = sample.common.title
    base_title = sample_title[:-len(title_suffix)] if sample_title.endswith(title_suffix) else sample_title
    return _SplitDirSpec(
        shape=shape,
        mode=mode,
        by_col=by_col,
        include_all=include_all,
        base_title=base_title,
        base_source=base_source,
        sample=sample,
        old_rows=old_total_rows,
        old_audiences=old_audiences,
    )


def _sum_measure(rows: list[dict[str, Any]], measure: str) -> float:
    total = 0.0
    for r in rows:
        v = r.get(measure)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            total += float(v)
        elif v not in (None, ""):
            n = tun_core.to_number(v)
            if n is not None:
                total += float(n)
    return total


def _pct_change(old: float, new: float) -> float | None:
    if old == 0:
        return None
    return round(((new - old) / old) * 100.0, 2)


def _default_file_mode() -> int:
    umask = os.umask(0o022)
    os.umask(umask)
    return 0o666 & ~umask


def _atomic_write_file(src: pathlib.Path, dest: pathlib.Path) -> None:
    """Replace `dest` atomically from `src`, preserving existing POSIX mode across mount points."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    target_mode = stat.S_IMODE(dest.stat().st_mode) if dest.exists() else _default_file_mode()
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dest.name}.", suffix=".tmp", dir=str(dest.parent))
    tmp_path = pathlib.Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as dst_fh, src.open("rb") as src_fh:
            shutil.copyfileobj(src_fh, dst_fh)
        if not sys.platform.startswith("win"):
            os.chmod(tmp_path, target_mode)
        os.replace(tmp_path, dest)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def _run_verifiers_isolated(
    html_file: pathlib.Path,
    *,
    shape: str,
    verify_dir: pathlib.Path,
    paired_data_js: pathlib.Path | None = None,
) -> pathlib.Path | None:
    """Run browser + a11y verifiers in an isolated scratch dir so screenshots never pollute staging.

    Returns the generated screenshot path inside `verify_dir`, if one was produced.
    """
    verify_dir.mkdir(parents=True, exist_ok=True)
    copy_html = verify_dir / html_file.name
    shutil.copy2(html_file, copy_html)
    if paired_data_js is not None and paired_data_js.is_file():
        shutil.copy2(paired_data_js, verify_dir / "data.js")

    verifiers = (
        [TOOLS_DIR / "verify_dashboard.py", TOOLS_DIR / "verify_a11y.py"]
        if shape == "dashboard"
        else [TOOLS_DIR / "verify_standalone_core.py", TOOLS_DIR / "verify_a11y.py"]
    )
    for v_tool in verifiers:
        proc = subprocess.run([sys.executable, str(v_tool), str(copy_html)], capture_output=True, text=True)
        if proc.returncode != 0:
            tun_core.die(f"{v_tool.name} failed on refreshed artefact:\n{(proc.stderr or proc.stdout).strip()}")

    for suffix in (".verify.png", ".verify-core.png"):
        cand = copy_html.with_suffix(suffix)
        if cand.is_file():
            return cand
    return None


def _stage_theme_json(
    tmp_dir: pathlib.Path,
    explicit_theme: pathlib.Path | None,
    preserved_theme: dict[str, str] | None,
) -> pathlib.Path | None:
    """Return an explicit --theme path or a staged validated JSON file for a preserved theme."""
    if explicit_theme is not None:
        return explicit_theme
    if preserved_theme:
        p = tmp_dir / "preserved-theme.json"
        p.write_text(json.dumps(preserved_theme, ensure_ascii=False), encoding="utf-8")
        return p
    return None


def _refresh_single(cfg: RefreshConfig, spec: _DashboardSpec | _RegisterSpec) -> dict[str, Any]:
    dest = cfg.out_path or cfg.target
    if dest.exists() and dest.is_dir():
        tun_core.die(f"--out {dest} is a directory; pass an .html file path")

    rows = tun_core.read_rows(cfg.data_path, sheet=cfg.sheet or None)
    if not rows:
        tun_core.die(f"{cfg.data_path.name}: new data file contained zero rows")
    col_names = tun_core.columns(rows)

    is_dash = isinstance(spec, _DashboardSpec)
    kind = "dashboard" if is_dash else "register"
    mode = spec.mode if is_dash else "bundled"
    common = spec.common
    eff_source = cfg.source.strip() or common.source or (
        f"{cfg.data_path.name} ({cfg.sheet})" if cfg.sheet else cfg.data_path.name
    )
    eff_req = cfg.requested_by.strip() or common.requested_by

    screenshot_dest = ""
    with tempfile.TemporaryDirectory(prefix="tun-refresh-") as td:
        tmp_dir = pathlib.Path(td)
        staged_html = tmp_dir / dest.name
        needs_stage_csv = bool(cfg.sheet) or not is_dash
        data_arg = cfg.data_path
        if needs_stage_csv:
            staged_csv = tmp_dir / f"{cfg.data_path.stem}.csv"
            tun_split.write_temp_csv(staged_csv, col_names, rows, mtime_from=cfg.data_path)
            data_arg = staged_csv

        if is_dash:
            cmd = [
                sys.executable, str(TOOLS_DIR / "build_dashboard.py"),
                "--data", str(data_arg),
                "--title", common.title,
                "--dimension", spec.dimension,
                "--measure", spec.measure,
                "--mode", spec.mode,
                "--source", eff_source,
                "--lang", common.lang,
                "--out", str(staged_html),
            ]
            if spec.time_col:
                cmd.extend(["--time", spec.time_col])
            if spec.filters:
                cmd.extend(["--filters", ",".join(spec.filters)])
            if spec.kpis:
                cmd.extend(["--kpis", ",".join(spec.kpis)])
        else:
            cmd = [
                sys.executable, str(TOOLS_DIR / "build_register.py"),
                "--data", str(data_arg),
                "--title", common.title,
                "--source", eff_source,
                "--lang", common.lang,
                "--page-size", str(spec.page_size),
                "--out", str(staged_html),
            ]
            if spec.columns:
                cmd.extend(["--columns", ",".join(spec.columns)])
            if spec.numeric:
                cmd.extend(["--numeric", ",".join(spec.numeric)])
            if spec.sort:
                cmd.extend(["--sort", spec.sort])
            if spec.desc:
                cmd.append("--desc")
            if spec.group_by:
                cmd.extend(["--group-by", spec.group_by])

        if eff_req and eff_req != tun_core.NOT_STATED:
            cmd.extend(["--requested-by", eff_req])
        if common.favicon:
            cmd.extend(["--favicon", common.favicon])
        if common.feedback_to:
            cmd.extend(["--feedback-to", common.feedback_to])
        if common.annotate:
            cmd.append("--annotate")
        if common.no_tun_hint:
            cmd.append("--no-tun-hint")

        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            tun_core.die(f"refresh build failed (existing file left untouched): {(proc.stderr or proc.stdout).strip()}")

        theme_file = _stage_theme_json(tmp_dir, cfg.theme_path, common.theme)
        if theme_file is not None:
            tun_split.apply_theme(staged_html, theme_file)

        staged_data_js = (tmp_dir / "data.js") if (is_dash and spec.mode == "paired") else None
        if staged_data_js is not None and not staged_data_js.is_file():
            tun_core.die("paired dashboard build did not emit sibling data.js")

        shot_path: pathlib.Path | None = None
        if cfg.verify:
            shot_path = _run_verifiers_isolated(
                staged_html,
                shape=kind,
                verify_dir=tmp_dir / "verify-check",
                paired_data_js=staged_data_js,
            )

        # Atomic swap ONLY after build + theme + optional verification passed.
        if staged_data_js is not None:
            _atomic_write_file(staged_data_js, dest.parent / "data.js")
        _atomic_write_file(staged_html, dest)
        if shot_path is not None:
            shot_target = dest.parent / shot_path.name
            _atomic_write_file(shot_path, shot_target)
            screenshot_dest = str(shot_target)

    old_rows = spec.old_rows
    new_rows = len(rows)
    warnings: list[str] = list(spec.inspect_warnings) if is_dash else []
    if old_rows >= 10 and new_rows < old_rows * 0.5:
        warnings.append(
            f"row count dropped by more than 50% ({old_rows} -> {new_rows}) — verify the new extract before publishing"
        )

    report: dict[str, Any] = {
        "kind": kind,
        "mode": mode,
        "target": str(dest),
        "data": str(cfg.data_path),
        "verified": cfg.verify,
        "screenshot": screenshot_dest,
        "old_rows": old_rows,
        "new_rows": new_rows,
        "row_delta": new_rows - old_rows,
        "row_pct": _pct_change(old_rows, new_rows),
        "warnings": warnings,
    }
    if is_dash:
        meas = spec.measure
        dim = spec.dimension
        new_total = _sum_measure(rows, meas)
        old_total = spec.old_total
        new_cats = {str(r.get(dim, "")).strip() for r in rows if r.get(dim) not in (None, "")}
        report.update({
            "measure": meas,
            "old_total": old_total,
            "new_total": new_total,
            "total_delta": new_total - old_total,
            "total_pct": _pct_change(old_total, new_total),
            "dimension": dim,
            "added_categories": sorted(new_cats - spec.old_categories),
            "removed_categories": sorted(spec.old_categories - new_cats),
        })
    return report


def _refresh_split_dir(cfg: RefreshConfig, spec: _SplitDirSpec) -> dict[str, Any]:
    dest_dir = cfg.out_path or cfg.target
    if dest_dir.exists() and not dest_dir.is_dir():
        tun_core.die(f"--out {dest_dir} exists and is not a directory")

    protected = [cfg.data_path] + ([cfg.theme_path] if cfg.theme_path is not None else [])
    if dest_dir.exists() and any(dest_dir.iterdir()):
        tun_split.validate_clean_target(dest_dir, protected_paths=protected, action="tun refresh")

    sample = spec.sample
    common = sample.common
    eff_source = cfg.source.strip() or spec.base_source or (
        f"{cfg.data_path.name} ({cfg.sheet})" if cfg.sheet else cfg.data_path.name
    )
    eff_req = cfg.requested_by.strip() or common.requested_by
    if eff_req == tun_core.NOT_STATED:
        eff_req = ""

    with tempfile.TemporaryDirectory(prefix="tun-refresh-split-") as td:
        tmp_dir = pathlib.Path(td)
        staged_dir = tmp_dir / "staged"
        theme_file = _stage_theme_json(tmp_dir, cfg.theme_path, common.theme)

        is_dash = isinstance(sample, _DashboardSpec)
        split_cfg = tun_split.SplitConfig(
            data_path=cfg.data_path,
            by_col=spec.by_col,
            out_dir=staged_dir,
            shape=spec.shape,
            mode=spec.mode,
            title=spec.base_title,
            source=eff_source,
            requested_by=eff_req,
            lang=common.lang,
            sheet=cfg.sheet,
            dimension=sample.dimension if is_dash else "",
            measure=sample.measure if is_dash else "",
            time_col=sample.time_col if is_dash else "",
            filters=",".join(sample.filters) if is_dash else "",
            columns=",".join(sample.columns) if not is_dash else "",
            numeric=",".join(sample.numeric) if not is_dash else "",
            include_all=spec.include_all,
            clean=False,
            theme_path=theme_file,
        )
        # run_split applies validated theme_file BEFORE verify_folder_isolation and SHA-256 hashing.
        manifest = tun_split.run_split(split_cfg)

        verified_sample = ""
        if cfg.verify:
            first_isolated = next((e for e in manifest["folders"] if e["isolated"]), None)
            if first_isolated is not None:
                sample_folder = staged_dir / first_isolated["folder"]
                sample_html = sample_folder / first_isolated["files"][0]
                paired_js = (sample_folder / "data.js") if spec.mode == "paired" else None
                # Verify in a separate scratch dir so .verify*.png never enters staged_dir or dest_dir.
                _run_verifiers_isolated(
                    sample_html,
                    shape=spec.shape,
                    verify_dir=tmp_dir / "verify-sample",
                    paired_data_js=paired_js,
                )
                verified_sample = f"{first_isolated['folder']}/{first_isolated['files'][0]}"

        # In-place atomic update: preserve existing audience folder identity (SharePoint permissions),
        # write SPLIT-MANIFEST.txt atomically, and remove retired folders LAST.
        dest_dir.mkdir(parents=True, exist_ok=True)
        active_slugs: set[str] = set()
        for entry in manifest["folders"]:
            slug = entry["folder"]
            active_slugs.add(slug)
            staged_folder = staged_dir / slug
            aud_dest = dest_dir / slug
            aud_dest.mkdir(exist_ok=True)
            expected_names = set(entry["files"])
            for fname in entry["files"]:
                _atomic_write_file(staged_folder / fname, aud_dest / fname)
            for existing in list(aud_dest.iterdir()):
                if existing.name not in expected_names:
                    if existing.is_dir() and not existing.is_symlink():
                        shutil.rmtree(existing)
                    else:
                        existing.unlink()

        _atomic_write_file(staged_dir / "SPLIT-MANIFEST.txt", dest_dir / "SPLIT-MANIFEST.txt")

        keep_top = active_slugs | {"SPLIT-MANIFEST.txt"}
        for child in list(dest_dir.iterdir()):
            if child.name not in keep_top:
                if child.is_dir() and not child.is_symlink():
                    shutil.rmtree(child)
                else:
                    child.unlink()

    old_auds = spec.old_audiences
    new_auds = {e["audience"]: e["rows"] for e in manifest["folders"] if e["isolated"]}
    added = sorted(set(new_auds) - set(old_auds))
    removed = sorted(set(old_auds) - set(new_auds))
    old_rows = spec.old_rows
    new_rows = manifest["total_rows"]

    warnings: list[str] = []
    if old_rows >= 10 and new_rows < old_rows * 0.5:
        warnings.append(
            f"total row count dropped by more than 50% ({old_rows} -> {new_rows}) — verify the new extract before publishing"
        )
    if added:
        warnings.append(
            f"new audience folder(s) created ({', '.join(added)}) — set SharePoint folder permissions before sharing"
        )
    if removed:
        warnings.append(
            f"audience(s) removed from new extract ({', '.join(removed)}) — stale folders cleared locally; remove old SharePoint folders if retired"
        )

    return {
        "kind": "split_dir",
        "shape": spec.shape,
        "mode": spec.mode,
        "split_by": spec.by_col,
        "target": str(dest_dir),
        "data": str(cfg.data_path),
        "verified": cfg.verify,
        "verified_sample": verified_sample,
        "old_rows": old_rows,
        "new_rows": new_rows,
        "row_delta": new_rows - old_rows,
        "row_pct": _pct_change(old_rows, new_rows),
        "old_audiences": len(old_auds),
        "new_audiences": len(new_auds),
        "added_audiences": added,
        "removed_audiences": removed,
        "audience_deltas": {
            aud: {"old": old_auds.get(aud, 0), "new": new_auds.get(aud, 0), "delta": new_auds.get(aud, 0) - old_auds.get(aud, 0)}
            for aud in sorted(set(old_auds) | set(new_auds))
        },
        "warnings": warnings,
    }


def run_refresh(cfg: RefreshConfig) -> dict[str, Any]:
    """Inspect `cfg.target`, rebuild with `cfg.data_path`, verify, swap atomically, and return delta report."""
    if not cfg.target.exists():
        tun_core.die(f"{cfg.target}: target artefact or split directory not found")
    if not cfg.data_path.is_file():
        tun_core.die(f"{cfg.data_path}: new data file not found")
    if cfg.theme_path is not None and not cfg.theme_path.is_file():
        tun_core.die(f"{cfg.theme_path}: theme file not found")

    skip_theme = cfg.theme_path is not None
    if cfg.target.is_dir():
        spec = _inspect_split_dir(cfg.target, skip_theme=skip_theme)
        return _refresh_split_dir(cfg, spec)
    spec = _inspect_single_html(cfg.target, skip_theme=skip_theme)
    return _refresh_single(cfg, spec)
