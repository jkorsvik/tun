#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build a self-contained Connected Folder Workspace HTML artefact from a seed JSON manifest.

Bundles seed notes, CSV extracts, and JSON checklists into an offline-ready HTML file
that stays fully readable without JavaScript (Quick Look / Mail preview). In Chromium
and Edge the user can connect a local folder via the File System Access API with explicit
Read-only / Read-Write status and pre-write conflict protection; in Firefox and Safari
it switches automatically to a safe fallback folder picker with download-copy export.

  python3 tools/build_folder_workspace.py \\
    --data examples/60-folder-workspace/arbeidsrom.json \\
    --title "Kvartalsavslutning Q4 — Mappearbeidsrom" \\
    --source "Syntetisk arbeidsromdata (arbeidsrom.json)" \\
    --requested-by "Økonomi- og rapporteringsgruppe" \\
    --lang nb \\
    --out examples/60-folder-workspace/mappe-arbeidsrom.html

Refuses missing or empty files list, null or non-string text fields, unsafe filenames
(path separators, parent traversal, percent-encoded traversal, hidden dotfiles, duplicate
names), unsupported file kinds, seed files over the byte ceiling, and invalid ISO dates
(YYYY-MM-DD). Stdlib only.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import html
import io
import json
import pathlib
import re
import sys
import urllib.parse

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import build_stamp  # noqa: E402
import feedback_link  # noqa: E402
import i18n  # noqa: E402
import tun_brand  # noqa: E402
import tun_core  # noqa: E402
import tun_page  # noqa: E402
from tun_core import NOT_STATED, as_script_json, die  # noqa: E402

TEMPLATE = ROOT / "templates" / "folder-workspace.html"
STRINGS = "folder-workspace"

ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
WINDOWS_RESERVED_RE = re.compile(r"^(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])$")
NUM_CELL_RE = re.compile(r"^-?\d+(?:[.,]\d+)?%?$")

ALLOWED_SEED_KINDS = ("markdown", "text", "csv", "json")
ALLOWED_SEED_EXTS = frozenset({".md", ".txt", ".csv", ".json"})
MAX_SEED_FILE_BYTES = 512 * 1024
MAX_TOTAL_SEED_BYTES = 2 * 1024 * 1024

KIND_LABEL_KEYS = {
    "markdown": "kind_markdown",
    "text": "kind_text",
    "csv": "kind_csv",
    "json": "kind_json",
    "html": "kind_html",
}


def _esc(value: str) -> str:
    return html.escape(str(value), quote=True)


def _require_str(obj: dict, field: str, where: str) -> str:
    if field not in obj:
        die(f"{where}: missing required text field {field!r}")
    val = obj[field]
    if not isinstance(val, str) or not val.strip():
        kind = "null" if val is None else type(val).__name__
        die(f"{where}: field {field!r} must be a non-empty string (got {kind})")
    return val.strip()


def _require_content(obj: dict, field: str, where: str) -> str:
    if field not in obj:
        die(f"{where}: missing required text field {field!r}")
    val = obj[field]
    if not isinstance(val, str) or not val.strip():
        kind = "null" if val is None else type(val).__name__
        die(f"{where}: field {field!r} must be a non-empty string (got {kind})")
    return val


def _optional_str(obj: dict, field: str, where: str) -> str:
    if field not in obj:
        return ""
    val = obj[field]
    if not isinstance(val, str):
        kind = "null" if val is None else type(val).__name__
        die(f"{where}: optional field {field!r} must be a string when present (got {kind}); omit it or pass text")
    return val.strip()


def parse_iso_date(raw: str, where: str) -> str:
    text = raw.strip()
    if not ISO_DATE_RE.fullmatch(text):
        die(f"{where}: invalid date {raw!r}; use strict ISO format YYYY-MM-DD (e.g. 2026-10-21)")
    try:
        dt.date.fromisoformat(text)
    except ValueError as exc:
        die(f"{where}: invalid calendar date {raw!r} ({exc}); use a real YYYY-MM-DD date")
    return text


def validate_filename(raw: str, where: str) -> str:
    if not raw or not raw.strip():
        die(f"{where}: filename cannot be empty")
    if raw != raw.strip():
        die(f"{where}: filename {raw!r} has leading or trailing whitespace; use a plain basename like 'notat.md'")
    name = raw
    if any(ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in name):
        die(f"{where}: filename {raw!r} contains whitespace or control characters; use a plain basename like 'notat.md'")

    decoded = name
    for _ in range(5):
        nxt = urllib.parse.unquote(decoded)
        if nxt == decoded:
            break
        decoded = nxt

    if any(ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in decoded):
        die(f"{where}: filename {raw!r} decodes to whitespace or control characters; use a plain basename")

    for candidate in (name, decoded):
        if ".." in candidate:
            die(f"{where}: filename {raw!r} contains parent-directory traversal ('..'); use a flat basename inside the folder")
        if "/" in candidate or "\\" in candidate:
            die(f"{where}: filename {raw!r} contains path separators; use a flat basename without folders")
        if candidate.startswith("."):
            die(f"{where}: filename {raw!r} starts with '.' (hidden/dotfile); hidden files are not allowed in seed manifests")
        stem = candidate.split(".", 1)[0].upper()
        if WINDOWS_RESERVED_RE.fullmatch(stem):
            die(
                f"{where}: filename {raw!r} uses reserved Windows device name {stem!r}; "
                "avoid CON, PRN, AUX, NUL, COM1-COM9, and LPT1-LPT9"
            )

    if not SAFE_FILENAME_RE.fullmatch(name):
        die(f"{where}: filename {raw!r} contains unsafe characters; use only letters (A-Z), digits, '.', '-', '_'")

    suffix = pathlib.PurePosixPath(name.lower()).suffix
    if suffix not in ALLOWED_SEED_EXTS:
        allowed = ", ".join(sorted(ALLOWED_SEED_EXTS))
        die(f"{where}: filename {raw!r} has unsupported extension {suffix or '(none)'!r}; choose one of: {allowed}")
    return name


def parse_csv_rows(text: str) -> list[list[str]]:
    cleaned = text.lstrip("\ufeff")
    if not cleaned.strip():
        return []
    first_line = next((line for line in cleaned.splitlines() if line.strip()), "")
    delim = ";" if first_line.count(";") > first_line.count(",") else ","
    reader = csv.reader(io.StringIO(cleaned), delimiter=delim)
    return [row for row in reader if any(cell.strip() for cell in row)]


def format_bytes(size: int, dec: str) -> str:
    if size < 1024:
        return f"{size} B"
    kb = size / 1024
    if kb < 1024:
        return f"{kb:.1f}".replace(".", dec) + " KB"
    return f"{kb / 1024:.2f}".replace(".", dec) + " MB"


def load_workspace(path: pathlib.Path) -> dict:
    if not path.is_file():
        die(f"{path}: no such file")
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        die(f"{path.name}: could not parse JSON ({exc})")
    if not isinstance(raw, dict):
        die(f"{path.name}: expected a top-level JSON object with summary, agreement, and files")

    workspace_name = _optional_str(raw, "workspace", path.name)

    summary_raw = raw.get("summary")
    if not isinstance(summary_raw, dict):
        die(f"{path.name}: missing required 'summary' object")
    summary = {
        "purpose": _require_str(summary_raw, "purpose", f"{path.name}: summary"),
        "owner": _optional_str(summary_raw, "owner", f"{path.name}: summary"),
        "period": _optional_str(summary_raw, "period", f"{path.name}: summary"),
        "folder_hint": _optional_str(summary_raw, "folder_hint", f"{path.name}: summary"),
    }

    agreement_raw = raw.get("agreement")
    if not isinstance(agreement_raw, dict):
        die(f"{path.name}: missing required 'agreement' object (access_rule, conflict_policy, browser_support)")
    agreement = {
        "access_rule": _require_str(agreement_raw, "access_rule", f"{path.name}: agreement"),
        "conflict_policy": _require_str(agreement_raw, "conflict_policy", f"{path.name}: agreement"),
        "browser_support": _require_str(agreement_raw, "browser_support", f"{path.name}: agreement"),
    }

    raw_files = raw.get("files")
    if not isinstance(raw_files, list) or not raw_files:
        die(f"{path.name}: 'files' must be a non-empty list of seed workspace file objects")

    files: list[dict] = []
    seen_names: set[str] = set()
    total_bytes = 0
    for idx, entry in enumerate(raw_files, 1):
        where = f"{path.name}: files[{idx}]"
        if not isinstance(entry, dict):
            die(f"{where}: expected an object")
        fname = validate_filename(_require_content(entry, "name", where), where)
        key = fname.lower()
        if key in seen_names:
            die(f"{where}: duplicate filename {fname!r}; every file in the seed workspace needs a unique name")
        seen_names.add(key)

        kind = _require_str(entry, "kind", where)
        if kind not in ALLOWED_SEED_KINDS:
            die(f"{where} ({fname}): unsupported file kind {kind!r}; choose one of: {', '.join(ALLOWED_SEED_KINDS)}")

        updated = parse_iso_date(_require_str(entry, "updated", where), f"{where} ({fname})")
        content = _require_content(entry, "content", f"{where} ({fname})")
        size_bytes = len(content.encode("utf-8"))
        if size_bytes > MAX_SEED_FILE_BYTES:
            die(
                f"{where} ({fname}): seed file content is {size_bytes} bytes, over the "
                f"{MAX_SEED_FILE_BYTES} byte seed limit; keep large files in the connected folder instead"
            )
        total_bytes += size_bytes
        if total_bytes > MAX_TOTAL_SEED_BYTES:
            die(
                f"{path.name}: total seed file content ({total_bytes} bytes) exceeds the "
                f"{MAX_TOTAL_SEED_BYTES} byte seed budget; trim embedded seed files"
            )

        title = _optional_str(entry, "title", where) or fname
        owner = _optional_str(entry, "owner", where)
        item_summary = _optional_str(entry, "summary", where)
        files.append({
            "name": fname,
            "kind": kind,
            "title": title,
            "updated": updated,
            "owner": owner,
            "summary": item_summary,
            "content": content,
            "size_bytes": size_bytes,
        })

    return {
        "workspace": workspace_name,
        "summary": summary,
        "agreement": agreement,
        "files": files,
    }


def compute_kpis(files: list[dict]) -> dict:
    notes = sum(1 for f in files if f["kind"] in ("markdown", "text"))
    csvs = [f for f in files if f["kind"] == "csv"]
    jsons = sum(1 for f in files if f["kind"] == "json")
    csv_rows = 0
    for f in csvs:
        parsed = parse_csv_rows(f["content"])
        if len(parsed) > 1:
            csv_rows += len(parsed) - 1
    latest = max((f["updated"] for f in files), default="")
    return {
        "total_files": len(files),
        "notes": notes,
        "csvs": len(csvs),
        "jsons": jsons,
        "htmls": 0,
        "csv_rows": csv_rows,
        "latest_updated": latest,
    }


def render_static_markdown(text: str) -> str:
    parts: list[str] = []
    in_list = False

    def close_list() -> None:
        nonlocal in_list
        if in_list:
            parts.append("      </ul>")
            in_list = False

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            close_list()
            continue
        if line.startswith("#"):
            close_list()
            heading = re.sub(r"^#+\s*", "", line)
            parts.append(f"      <h4>{_esc(heading)}</h4>")
        elif line.startswith("- ") or line.startswith("* "):
            if not in_list:
                parts.append("      <ul>")
                in_list = True
            parts.append(f"        <li>{_esc(line[2:].strip())}</li>")
        else:
            close_list()
            parts.append(f"      <p>{_esc(line)}</p>")
    close_list()
    return "\n".join(parts)


def render_static_csv(item: dict, t: dict[str, str]) -> str:
    rows = parse_csv_rows(item["content"])
    if not rows:
        return f'      <p class="empty-msg">{_esc(t["csv_empty"])}</p>'
    headers = rows[0]
    body_rows = rows[1:]
    cap = (
        f'{i18n.fill(t["csv_caption"], name=item["name"])} '
        f'({i18n.fill(t["csv_stats"], rows=len(body_rows), cols=len(headers))})'
    )
    head_cells = "".join(f'<th scope="col">{_esc(h)}</th>' for h in headers)
    tr_html: list[str] = []
    for row in body_rows:
        cells: list[str] = []
        for idx, hdr in enumerate(headers):
            val = row[idx] if idx < len(row) else ""
            compact = val.strip().replace(" ", "").replace("\u00a0", "")
            cls = ' class="num-cell"' if compact and NUM_CELL_RE.fullmatch(compact) else ""
            cells.append(f'<td data-label="{_esc(hdr)}"{cls}>{_esc(val)}</td>')
        tr_html.append("          <tr>" + "".join(cells) + "</tr>")
    return (
        '      <div class="table-wrap static-table-wrap">\n'
        '        <table class="static-table">\n'
        f'          <caption>{_esc(cap)}</caption>\n'
        f'          <thead><tr>{head_cells}</tr></thead>\n'
        '          <tbody>\n'
        + "\n".join(tr_html)
        + "\n          </tbody>\n"
        '        </table>\n'
        '      </div>'
    )


def render_static_json(content: str) -> str:
    display = content
    try:
        display = json.dumps(json.loads(content), ensure_ascii=False, indent=2)
    except ValueError:
        pass
    return f'      <pre class="code-block"><code>{_esc(display)}</code></pre>'


def render_static_nav(files: list[dict], t: dict[str, str]) -> str:
    links: list[str] = []
    for idx, f in enumerate(files):
        kind_label = t[KIND_LABEL_KEYS[f["kind"]]]
        links.append(
            f'      <a class="file-link" href="#seed-file-{idx}">'
            f'<span>{_esc(f["name"])}</span>'
            f'<span class="badge {"b-ok" if f["kind"] == "csv" else "b-active"}">{_esc(kind_label)}</span></a>'
        )
    return "\n".join(links)


def render_static_cards(files: list[dict], t: dict[str, str]) -> str:
    cards: list[str] = []
    for idx, f in enumerate(files):
        kind_label = t[KIND_LABEL_KEYS[f["kind"]]]
        badge_cls = "b-ok" if f["kind"] == "csv" else "b-active"
        meta_parts: list[str] = []
        if f["owner"]:
            meta_parts.append(f'{t["meta_owner"]}: {f["owner"]}')
        meta_parts.append(f'{t["meta_updated"]}: {f["updated"]}')
        meta_parts.append(f'{t["meta_size"]}: {format_bytes(f["size_bytes"], t["dec"])}')
        meta_line = " · ".join(meta_parts)

        if f["kind"] == "csv":
            body_html = render_static_csv(f, t)
        elif f["kind"] == "json":
            body_html = render_static_json(f["content"])
        else:
            body_html = render_static_markdown(f["content"])

        summary_html = f'      <p class="doc-meta">{_esc(f["summary"])}</p>\n' if f["summary"] else ""
        cards.append(
            f'    <article class="static-card" id="seed-file-{idx}" data-seed-file="{_esc(f["name"])}" '
            f'data-seed-kind="{_esc(f["kind"])}">\n'
            f'      <div class="static-card-head">\n'
            f'        <h3>{_esc(f["name"])} — {_esc(f["title"])}</h3>\n'
            f'        <span class="badge {badge_cls}">{_esc(kind_label)}</span>\n'
            f'      </div>\n'
            f'      <p class="doc-meta">{_esc(meta_line)}</p>\n'
            f'{summary_html}'
            f'{body_html}\n'
            f'    </article>'
        )
    return "\n".join(cards)


def build_js_config(title: str, files: list[dict], t: dict[str, str]) -> dict:
    return {
        "workspace": title,
        "dec": t["dec"],
        "dash": t["dash"],
        "seedFiles": [
            {
                "name": f["name"],
                "kind": f["kind"],
                "title": f["title"],
                "updated": f["updated"],
                "owner": f["owner"],
                "summary": f["summary"],
                "content": f["content"],
            }
            for f in files
        ],
        "strings": {
            "modeLabel": t["mode_label"],
            "permLabel": t["perm_label"],
            "modeSnapshot": t["mode_snapshot"],
            "modeConnected": t["mode_connected"],
            "modeFallback": t["mode_fallback"],
            "permSnapshot": t["perm_snapshot"],
            "permReadWrite": t["perm_readwrite"],
            "permReadOnly": t["perm_readonly"],
            "permFallback": t["perm_fallback"],
            "kpiFiles": t["kpi_files"],
            "kpiFilesSub": t["kpi_files_sub"],
            "kpiSourceSnapshot": t["kpi_source_snapshot"],
            "kpiCsvRowsSub": t["kpi_csv_rows_sub"],
            "fileCount": t["file_count"],
            "skippedSummary": t["skipped_summary"],
            "skippedReasons": {
                "hidden": t["skipped_hidden"],
                "unsupported": t["skipped_unsupported"],
                "too_large": t["skipped_too_large"],
                "subfolder": t["skipped_subfolder"],
                "unreadable": t["skipped_unreadable"],
            },
            "badgeDirty": t["badge_dirty"],
            "badgeReadOnly": t["badge_readonly"],
            "kindMarkdown": t["kind_markdown"],
            "kindText": t["kind_text"],
            "kindCsv": t["kind_csv"],
            "kindJson": t["kind_json"],
            "kindHtml": t["kind_html"],
            "metaOwner": t["meta_owner"],
            "metaUpdated": t["meta_updated"],
            "metaSize": t["meta_size"],
            "metaLines": t["meta_lines"],
            "conflictTitle": t["conflict_title"],
            "conflictTimes": t["conflict_times"],
            "htmlSafetyBody": t["html_safety_body"],
            "htmlTruncated": t["html_truncated"],
            "csvCaption": t["csv_caption"],
            "csvEmpty": t["csv_empty"],
            "csvStats": t["csv_stats"],
            "jsonValid": t["json_valid"],
            "jsonInvalid": t["json_invalid"],
            "statusSnapshotLoaded": t["status_snapshot_loaded"],
            "statusFolderConnected": t["status_folder_connected"],
            "statusFolderFallback": t["status_folder_fallback"],
            "statusFolderCancelled": t["status_folder_cancelled"],
            "statusFolderError": t["status_folder_error"],
            "statusSaved": t["status_saved"],
            "statusForced": t["status_forced"],
            "statusReloaded": t["status_reloaded"],
            "statusReverted": t["status_reverted"],
            "statusDownloaded": t["status_downloaded"],
            "statusExported": t["status_exported"],
            "statusCreated": t["status_created"],
            "statusSaveBlockedRo": t["status_save_blocked_ro"],
            "statusSaveBlockedMode": t["status_save_blocked_mode"],
            "statusSaveError": t["status_save_error"],
            "errNameEmpty": t["err_name_empty"],
            "errNameInvalid": t["err_name_invalid"],
            "errNameExt": t["err_name_ext"],
            "errNameDup": t["err_name_dup"],
            "errNameReserved": t["err_name_reserved"],
        },
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--data", type=pathlib.Path, required=True,
                    help="JSON manifest with summary, agreement, and seed workspace files")
    ap.add_argument("--title", default="",
                    help="page title (defaults to 'workspace' field in JSON)")
    ap.add_argument("--source", default="", help="human-readable provenance description")
    ap.add_argument("--requested-by", default="", help="requester role, not a personal name")
    ap.add_argument("--out", type=pathlib.Path, required=True, help="output HTML file path")
    ap.add_argument("--feedback-to", default="", metavar="ADDRESS_OR_ISSUE_URL",
                    help=feedback_link.FLAG_HELP)
    i18n.add_lang_argument(ap)
    tun_brand.add_arguments(ap)
    args = ap.parse_args(argv)

    t = i18n.load(STRINGS, args.lang)
    data = load_workspace(args.data)
    title = args.title.strip() or data["workspace"]
    if not title:
        die("no title provided; pass --title or set 'workspace' in the JSON manifest")

    source = args.source.strip() or NOT_STATED
    requested_by = args.requested_by.strip() or NOT_STATED
    built = build_stamp.naive()
    extracted = build_stamp.from_mtime(args.data, "%Y-%m-%d %H:%M", aware=False)
    feedback = tun_page.make_feedback(args, title=title, built=built, source=source)

    summary = data["summary"]
    agreement = data["agreement"]
    files = data["files"]
    kpi = compute_kpis(files)

    sub_parts = [p for p in (summary["owner"], summary["period"], summary["folder_hint"]) if p]
    subtitle = " · ".join(sub_parts) if sub_parts else source

    kpi_files_sub = i18n.fill(
        t["kpi_files_sub"],
        notes=kpi["notes"],
        csvs=kpi["csvs"],
        jsons=kpi["jsons"],
        htmls=kpi["htmls"],
    )
    kpi_csv_rows_sub = i18n.fill(t["kpi_csv_rows_sub"], csvs=kpi["csvs"])
    file_count_label = i18n.fill(t["file_count"], shown=kpi["total_files"], total=kpi["total_files"])

    records_summary = (
        f'{kpi["total_files"]} seed files '
        f'({kpi["notes"]} notes, {kpi["csvs"]} CSV with {kpi["csv_rows"]} rows, {kpi["jsons"]} JSON)'
    )
    source_line = i18n.fill(t["source_line"], name=source, files=kpi["total_files"])

    ws_cfg = build_js_config(title, files, t)

    template, token_css = tun_page.prepare_template(TEMPLATE, args, t)
    page = tun_core.fill_template(template, {
        "TOKEN_CSS": token_css,
        "TITLE": _esc(title),
        "SUBTITLE": _esc(subtitle),
        "PURPOSE": _esc(summary["purpose"]),
        "SOURCE_DESCRIPTION": _esc(source),
        "EXTRACT_TIMESTAMP": _esc(extracted),
        "BUILD_TIMESTAMP": _esc(built),
        "REQUESTED_BY": _esc(requested_by),
        "RECORDS_SUMMARY": _esc(records_summary),
        "KPI_FILES_VAL": str(kpi["total_files"]),
        "KPI_FILES_SUB": _esc(kpi_files_sub),
        "KPI_CSV_ROWS_VAL": str(kpi["csv_rows"]),
        "KPI_CSV_ROWS_SUB": _esc(kpi_csv_rows_sub),
        "KPI_UPDATED_VAL": _esc(kpi["latest_updated"] or t["dash"]),
        "FILE_COUNT_LABEL": _esc(file_count_label),
        "STATIC_NAV_HTML": render_static_nav(files, t),
        "STATIC_CARDS_HTML": render_static_cards(files, t),
        "AGREE_ACCESS": _esc(agreement["access_rule"]),
        "AGREE_CONFLICT": _esc(agreement["conflict_policy"]),
        "AGREE_BROWSER": _esc(agreement["browser_support"]),
        "SOURCE_LINE": _esc(source_line),
        "FEEDBACK_BLOCK": feedback,
        "WS_CONFIG_JSON": as_script_json(ws_cfg),
    })

    tun_page.write_page(args.out, page)
    print(f"seed files    : {kpi['total_files']} ({kpi['notes']} notes, {kpi['csvs']} CSV, {kpi['jsons']} JSON)")
    print(f"csv rows      : {kpi['csv_rows']}")
    print(f"latest date   : {kpi['latest_updated']}")
    print(f"wrote         : {args.out} ({args.out.stat().st_size / 1024:.1f} KB)")
    print(f"  next: python3 {ROOT / 'tools' / 'verify_a11y.py'} {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
