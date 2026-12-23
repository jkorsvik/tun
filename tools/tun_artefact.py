#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shared HTML artefact inspection, shape detection, and verifier dispatch for Tún.

Pure stdlib primitives used by `tun.py`, `tun_split.py`, and `tun_refresh.py`
(clean acyclic dependency layer above `tun_core.py`).
"""
from __future__ import annotations

import csv
import glob
import html
import io
import json
import pathlib
import re
import shutil
import subprocess
import sys
from typing import Any

TOOLS_DIR = pathlib.Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import tun_core  # noqa: E402

SCRIPT_RE = re.compile(r"<script\b[^>]*>(.*?)</script>", re.IGNORECASE | re.DOTALL)
_COMMENT_RE = re.compile(r"<!--(.*?)-->", re.DOTALL)
_TITLE_RE = re.compile(r"<title>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_H1_RE = re.compile(r"<h1[^>]*>(.*?)</h1>", re.IGNORECASE | re.DOTALL)
_TAG_RE = re.compile(r"<[^>]+>")
_HTML_LANG_RE = re.compile(
    r"""<html\b[^>]*\blang\s*=\s*(?:"([^"]+)"|'([^']+)'|([^\s>]+))""",
    re.IGNORECASE,
)
_PAIRED_DATA_SCRIPT_RE = re.compile(
    r"""<script\b[^>]*\bsrc\s*=\s*(?:"\./data\.js"|'\./data\.js')[^>]*>""",
    re.IGNORECASE,
)
_CSV_BACKTICK_RE = re.compile(
    r"^\s*window\.DASHBOARD_CSV\s*=\s*`((?:\\.|[^`\\])*)`\s*;?",
    re.MULTILINE | re.DOTALL,
)
_CSV_JSON_ASSIGN_RE = r"^\s*window\.DASHBOARD_CSV\s*="
_CUBE_SCRIPT_RE = re.compile(r"""<script\b[^>]*\bid\s*=\s*["']cube["'][^>]*>""", re.IGNORECASE)
_PAGE_A4_RE = re.compile(r"@page\s*\{[^}]*size\s*:\s*A4", re.IGNORECASE)
_SLIDE_CLASS_RE = re.compile(r"""class\s*=\s*["'][^"']*\bslide\b""", re.IGNORECASE)


def decode_assignment(script_text: str, line_pattern: str) -> Any:
    """Find a line-anchored JS assignment inside a script block and decode its JSON value."""
    m = re.search(line_pattern, script_text, re.MULTILINE)
    if m is None:
        raise ValueError(f"missing anchored payload matching {line_pattern!r}")
    start = m.end()
    while start < len(script_text) and script_text[start] in " \t\r\n":
        start += 1
    obj, _ = json.JSONDecoder().raw_decode(script_text, start)
    return obj


def extract_from_html_scripts(html_text: str, line_pattern: str) -> Any:
    """Extract a line-anchored JS JSON assignment exclusively from <script> elements."""
    for block in SCRIPT_RE.findall(html_text):
        if re.search(line_pattern, block, re.MULTILINE):
            return decode_assignment(block, line_pattern)
    raise ValueError(f"no <script> element holds {line_pattern!r}")


def _provenance_comment(html_text: str) -> str:
    """Return the first HTML comment containing PROVENANCE, or empty string."""
    for comment in _COMMENT_RE.findall(html_text):
        if "PROVENANCE" in comment:
            return comment
    return ""


def has_provenance(html_text: str) -> bool:
    """Return True when the HTML document contains a PROVENANCE comment block."""
    return bool(_provenance_comment(html_text))


def _parse_provenance_comment(comment: str) -> dict[str, str]:
    """Parse anchored key: value metadata fields from a PROVENANCE comment block."""
    if not comment:
        return {}
    out: dict[str, str] = {}
    for key, label in (
        ("source", "Source data"),
        ("extracted", "Extracted"),
        ("built", "Built"),
        ("requested_by", "Requested by"),
        ("rows_inlined", "Rows inlined"),
        ("rows", "Rows"),
        ("artefact", "Artefact"),
        ("records", "Records"),
        ("answers", "Answers"),
        ("lists", "Lists"),
        ("model", "Model"),
        ("folder", "Folder"),
        ("made_with", "Made with"),
    ):
        m = re.search(rf"^\s*{re.escape(label)}\s*:\s*(.+?)\s*$", comment, re.MULTILINE)
        if m:
            out[key] = html.unescape(m.group(1).strip())

    # Prefer explicit Generator over Made by / Built by when multiple lines appear.
    for label in ("Generator", "Made by", "Built by"):
        m = re.search(rf"^\s*{re.escape(label)}\s*:\s*(.+?)\s*$", comment, re.MULTILINE)
        if m:
            out["generator"] = html.unescape(m.group(1).strip())
            break
    return out


def extract_provenance(html_text: str) -> dict[str, str]:
    """Read anchored fields (source, extracted, built, requested_by, rows_inlined, generator, ...) from PROVENANCE."""
    return _parse_provenance_comment(_provenance_comment(html_text))


def extract_title(html_text: str, fallback: str = "") -> str:
    """Extract document title from `<title>` or fallback `<h1>`, unescaped and tag-stripped."""
    m = _TITLE_RE.search(html_text) or _H1_RE.search(html_text)
    if m:
        title = html.unescape(_TAG_RE.sub("", m.group(1))).strip()
        if title:
            return title
    return fallback


def extract_html_lang(html_text: str, default: str = "") -> str:
    """Extract `lang` attribute from the opening `<html>` tag (quoted or unquoted)."""
    m = _HTML_LANG_RE.search(html_text)
    if not m:
        return default
    for grp in m.groups():
        if grp:
            return grp.strip()
    return default


def has_paired_data_script(html_text: str) -> bool:
    """Return True when the HTML loads a sibling `./data.js` script outside comments."""
    no_comments = _COMMENT_RE.sub("", html_text)
    return bool(_PAIRED_DATA_SCRIPT_RE.search(no_comments))


def parse_csv_text(text: str) -> list[dict[str, str]]:
    """Parse inline/sidecar CSV or TSV text into a list of row dicts."""
    clean = text.lstrip("\ufeff").strip()
    if not clean:
        return []
    first_line = clean.splitlines()[0]
    counts = {sep: first_line.count(sep) for sep in (";", "\t", ",")}
    delim = max(counts, key=lambda s: counts[s]) if max(counts.values()) > 0 else ","
    reader = csv.DictReader(io.StringIO(clean), delimiter=delim)
    rows: list[dict[str, str]] = []
    for row in reader:
        cleaned = {str(k).strip(): ("" if v is None else v) for k, v in row.items() if k is not None}
        if any(str(v).strip() for v in cleaned.values()):
            rows.append(cleaned)
    return rows


KIND_LABELS: dict[str, tuple[str, str]] = {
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
    "pack": ("Ledelsespakke", "Briefing pack"),
    "process_diagram": ("Prosessdiagram", "Process diagram"),
    "slide_deck": ("Presentasjon", "Slide deck"),
    "index": ("Mappeoversikt", "Folder index"),
    "folder_workspace": ("Mappe-arbeidsrom", "Folder workspace"),
    "workbook": ("Arbeidsbok", "Workbook"),
    "studio": ("Studio", "Studio"),
    "generic": ("Tún-artifakt", "Tún artefact"),
}


def kind_label(kind: str, lang: str = "nb") -> str:
    """Return the canonical human-readable label for a Tún artefact kind in `nb` or `en`."""
    pair = KIND_LABELS.get(kind, KIND_LABELS["generic"])
    return pair[0] if lang == "nb" else pair[1]


def _decode_csv_assignment(script_text: str) -> list[dict[str, str]] | None:
    m_bt = _CSV_BACKTICK_RE.search(script_text)
    if m_bt:
        raw = re.sub(r"\\([`$\\])", r"\1", m_bt.group(1))
        return parse_csv_text(raw)
    if re.search(_CSV_JSON_ASSIGN_RE, script_text, re.MULTILINE):
        val = decode_assignment(script_text, _CSV_JSON_ASSIGN_RE)
        if isinstance(val, str):
            return parse_csv_text(val)
    return None


def decode_dashboard_js(script_text: str) -> list[dict[str, Any]] | None:
    """Decode `window.DASHBOARD_DATA = [...]` or Route-B `window.DASHBOARD_CSV` from JS text."""
    try:
        rows = decode_assignment(script_text, r"^\s*window\.DASHBOARD_DATA\s*=")
        if isinstance(rows, list):
            return [r for r in rows if isinstance(r, dict)]
    except (ValueError, json.JSONDecodeError):
        pass
    try:
        csv_rows = _decode_csv_assignment(script_text)
    except (ValueError, json.JSONDecodeError):
        csv_rows = None
    if csv_rows is not None:
        return csv_rows
    return None


def load_dashboard_rows(html_path: pathlib.Path, html_text: str) -> tuple[list[dict[str, Any]], str]:
    """Load dashboard rows from bundled HTML or paired sibling `./data.js` (JSON or Route-B CSV).

    Returns `(rows, mode)` where `mode` is `"bundled"` or `"paired"`.
    Calls `tun_core.die` on missing/unreadable/non-UTF-8 `data.js`.
    """
    # 1. Bundled JSON or Route-B CSV inside <script>
    for block in SCRIPT_RE.findall(html_text):
        rows = decode_dashboard_js(block)
        if rows is not None:
            return rows, "bundled"

    # 2. Paired sibling ./data.js (hardcoded to html_path.parent — never trust script src path)
    if has_paired_data_script(html_text):
        data_js = html_path.parent / "data.js"
        if not data_js.is_file():
            tun_core.die(f"{html_path}: paired dashboard is missing sibling {data_js.name}")
        try:
            js_text = data_js.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError) as exc:
            tun_core.die(f"{data_js}: cannot read paired data file as UTF-8: {exc}")
        rows = decode_dashboard_js(js_text)
        if rows is not None:
            return rows, "paired"
        tun_core.die(f"{data_js}: paired data file holds neither window.DASHBOARD_DATA nor window.DASHBOARD_CSV")

    raise ValueError(f"{html_path}: dashboard holds no readable data payload")


def _find_balanced_object(text: str, open_idx: int) -> str | None:
    """Return text inside balanced `{...}` starting at `open_idx`, skipping JS strings and comments."""
    if open_idx >= len(text) or text[open_idx] != "{":
        return None
    depth = 0
    i = open_idx
    n = len(text)
    in_str: str | None = None
    while i < n:
        ch = text[i]
        if in_str is not None:
            if ch == "\\":
                i += 2
                continue
            if ch == in_str:
                in_str = None
            i += 1
            continue
        if ch in ('"', "'", "`"):
            in_str = ch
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
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[open_idx + 1 : i]
        i += 1
    return None


def extract_dashboard_meta(html_text: str) -> dict[str, Any] | None:
    """Extract {dimension, time, measure, filters} from single-file-dashboard.html's bounded const META."""
    for block in SCRIPT_RE.findall(html_text):
        for m_meta in re.finditer(r"^\s*const\s+META\s*=\s*\{", block, re.MULTILINE):
            meta_body = _find_balanced_object(block, m_meta.end() - 1)
            if meta_body is None:
                continue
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


def detect_html_kind(html_text: str) -> str:
    """Identify the Tún artefact shape of an HTML document from bounded structural markers."""
    prov_raw = _provenance_comment(html_text)
    prov = _parse_provenance_comment(prov_raw)
    gen = prov.get("generator", "")
    artefact = prov.get("artefact", "")
    records = prov.get("records", "")
    folder_line = prov.get("folder", "")
    scripts = SCRIPT_RE.findall(html_text)

    # 1. Dense OLAP cube dashboard (checked before standard dashboard; both declare const META)
    if _CUBE_SCRIPT_RE.search(html_text) or "build_cube_dashboard.py" in gen:
        return "cube"

    # 2. Standard bundled or paired dashboard (single-file-dashboard.html)
    has_dash_payload = (
        any(re.search(r"^\s*window\.DASHBOARD_DATA\s*=", b, re.MULTILINE) for b in scripts)
        or has_paired_data_script(html_text)
    )
    if (
        extract_dashboard_meta(html_text) is not None
        or "build_dashboard.py" in gen
        or (has_dash_payload and 'id="chart1"' in html_text and 'id="controls"' in html_text)
    ):
        return "dashboard"

    # 3. Row register
    has_reg_meta = False
    for b in scripts:
        if re.search(r"^\s*const\s+META\s*=", b, re.MULTILINE):
            try:
                m_obj = decode_assignment(b, r"^\s*const\s+META\s*=")
                if isinstance(m_obj, dict) and "columns" in m_obj:
                    has_reg_meta = True
                    break
            except (ValueError, json.JSONDecodeError):
                pass
    has_reg_rows = any(re.search(r"^\s*const\s+ROWS\s*=", b, re.MULTILINE) for b in scripts)
    if (has_reg_meta and has_reg_rows) or "build_register.py" in gen:
        return "register"

    # 4. Survey dashboard
    if any(re.search(r"^\s*var\s+SURVEY\s*=", b, re.MULTILINE) for b in scripts) or "build_survey_dashboard.py" in gen:
        return "survey"

    # 5. Comparison dashboard
    if (
        any(re.search(r"^\s*window\.COMPARISON_DATA\s*=", b, re.MULTILINE) for b in scripts)
        or "build_comparison.py" in gen
    ):
        return "comparison"

    # 6. Browser studio
    if any(re.search(r"^\s*var\s+STUDIO_TEMPLATES\s*=", b, re.MULTILINE) for b in scripts) or "build_studio.py" in gen:
        return "studio"

    # 7. Multi-tab workbook
    if (
        (any(re.search(r"^\s*var\s+VIEWS\s*=", b, re.MULTILINE) for b in scripts) and 'class="wb-stage"' in html_text)
        or "build_workbook.py" in gen
    ):
        return "workbook"

    # 8. Process diagram (checked before onepager because process-diagram also has @page size:A4)
    if (
        "build_process_diagram.py" in gen
        or re.match(r"^process diagram\b", artefact, re.IGNORECASE)
        or ('id="panel-flyt"' in html_text and 'class="pd' in html_text)
    ):
        return "process_diagram"

    # 9. Portable slide deck
    if (
        re.match(r"^portable slide deck\b", artefact, re.IGNORECASE)
        or ('id="controls"' in html_text and 'id="nnext"' in html_text and _SLIDE_CLASS_RE.search(html_text))
    ):
        return "slide_deck"

    # 10. Printable multi-sheet A4 briefing pack (checked before onepager — both have @page size:A4)
    if (
        "build_pack.py" in gen
        or re.match(r"^printable briefing pack\b", artefact, re.IGNORECASE)
        or ('class="sheet cover"' in html_text and _PAGE_A4_RE.search(html_text))
    ):
        return "pack"

    # 11. Printable A4 one-pager
    if (
        "build_onepager.py" in gen
        or re.match(r"^one A4 sheet\b", artefact, re.IGNORECASE)
        or ('class="paper"' in html_text and 'class="sheet"' in html_text and _PAGE_A4_RE.search(html_text))
    ):
        return "onepager"

    # 11. Timeline
    if (
        re.search(r"\brows on the timeline\b", records, re.IGNORECASE)
        or ('class="tl-bar"' in html_text and ".tl-grid{" in html_text)
    ):
        return "timeline"

    # 12. Scorecard
    if (".spark-line{" in html_text and ".spark-target{" in html_text) or (
        'class="spark"' in html_text and 'class="cards"' in html_text
    ):
        return "scorecard"

    # 13. Folder index
    if "build_index.py" in gen or (bool(folder_line) and 'id="built"' in html_text and 'class="list"' in html_text):
        return "index"

    # 14. Scenario calculator
    if (
        'id="presets-row"' in html_text
        and 'id="inputs-list"' in html_text
        and 'id="sens-table"' in html_text
    ):
        return "calculator"

    # 15. Project room
    if (
        'class="room-nav"' in html_text
        and 'id="ms-list"' in html_text
        and 'id="dec-list"' in html_text
    ):
        return "project_room"

    # 16. Connected folder workspace
    if (
        'id="workspace-grid"' in html_text
        and 'id="pick-dir-btn"' in html_text
        and 'id="static-seed-view"' in html_text
    ):
        return "folder_workspace"

    # 17. Any other Tún artefact with a PROVENANCE block
    if prov_raw:
        return "generic"

    return "unknown"


def detect_artefact_kind(path: pathlib.Path) -> str:
    """Detect whether `path` is a `split_dir` or a specific Tún HTML artefact shape."""
    if path.is_dir():
        return "split_dir" if (path / "SPLIT-MANIFEST.txt").is_file() else "unknown"
    if not path.is_file():
        return "unknown"
    try:
        html_text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "unknown"
    return detect_html_kind(html_text)


def verifier_commands(
    html_file: pathlib.Path,
    *,
    kind: str,
    engines: str = "",
    no_a11y: bool = False,
    spec: pathlib.Path | None = None,
    slide_out: pathlib.Path | None = None,
) -> list[list[str]]:
    """Build the ordered list of verifier subprocess commands for a given HTML artefact shape."""
    eng_args = ["--engines", engines] if engines else []
    cmds: list[list[str]] = []

    if kind in ("dashboard", "cube"):
        cmds.append([sys.executable, str(TOOLS_DIR / "verify_dashboard.py"), str(html_file), *eng_args])
    elif kind == "slide_deck":
        out_dir = slide_out or (html_file.parent / f"{html_file.stem}.verify-slides")
        deck_eng = engines or "chromium"
        cmds.append([
            sys.executable, str(TOOLS_DIR / "verify_slide_deck.py"),
            str(html_file), "--out", str(out_dir), "--engines", deck_eng,
        ])
    elif kind in ("onepager", "pack"):
        cmds.append([sys.executable, str(TOOLS_DIR / "verify_standalone_core.py"), str(html_file), *eng_args])
        cmds.append([sys.executable, str(TOOLS_DIR / "verify_print.py"), str(html_file), *eng_args])
    elif kind == "process_diagram" and spec is not None:
        pd_eng = engines or "chromium"
        cmds.append([
            sys.executable, str(TOOLS_DIR / "verify_process_diagram.py"),
            str(html_file), "--spec", str(spec), "--engines", pd_eng,
        ])
    else:
        cmds.append([sys.executable, str(TOOLS_DIR / "verify_standalone_core.py"), str(html_file), *eng_args])

    if not no_a11y:
        cmds.append([sys.executable, str(TOOLS_DIR / "verify_a11y.py"), str(html_file), *eng_args])
    if kind in ("dashboard", "cube", "register", "comparison", "survey"):
        cmds.append([sys.executable, str(TOOLS_DIR / "verify_nojs_fallback.py"), str(html_file), *eng_args])
    return cmds


def run_verifiers_isolated(
    html_file: pathlib.Path,
    *,
    shape: str = "",
    verify_dir: pathlib.Path,
    paired_data_js: pathlib.Path | None = None,
    engines: str = "",
    no_a11y: bool = False,
    spec: pathlib.Path | None = None,
    context_label: str = "artefact",
    capture_output: bool = True,
) -> pathlib.Path | None:
    """Run shape-appropriate verifiers in an isolated scratch dir so screenshots never pollute target folders.

    Returns the generated primary screenshot path inside `verify_dir`, if one was produced.
    """
    verify_dir.mkdir(parents=True, exist_ok=True)
    copy_html = verify_dir / html_file.name
    shutil.copy2(html_file, copy_html)

    eff_paired = paired_data_js
    if eff_paired is None:
        sibling = html_file.parent / "data.js"
        if sibling.is_file() and has_paired_data_script(html_file.read_text(encoding="utf-8", errors="replace")):
            eff_paired = sibling
    if eff_paired is not None and eff_paired.is_file():
        shutil.copy2(eff_paired, verify_dir / "data.js")

    kind = shape or detect_artefact_kind(copy_html)
    cmds = verifier_commands(
        copy_html,
        kind=kind,
        engines=engines,
        no_a11y=no_a11y,
        spec=spec,
        slide_out=verify_dir / "slides",
    )
    for cmd in cmds:
        v_name = pathlib.Path(cmd[1]).name
        proc = subprocess.run(
            cmd,
            capture_output=capture_output,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if proc.returncode != 0:
            if capture_output:
                detail = (proc.stderr or proc.stdout or "").strip()
                tun_core.die(f"{v_name} failed on {context_label}:\n{detail}", code=proc.returncode or 1)
            tun_core.die(f"{v_name} failed on {context_label}", code=proc.returncode or 1)

    for suffix in (".verify.png", ".verify-core.png"):
        cand = copy_html.with_name(copy_html.stem + suffix)
        if cand.is_file():
            return cand
    for cand in sorted(verify_dir.glob(f"{glob.escape(copy_html.stem)}.*.verify*.png")):
        if cand.is_file():
            return cand
    return None
