#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build a self-contained Project Room HTML snapshot from structured project JSON.

Unites project status, chronological milestones, recorded decisions (date -> reasoning),
open risks and supporting artefacts in one offline-ready HTML file. Every milestone,
decision, reasoning block, risk and anchor cross-link is pre-rendered in semantic HTML
so the complete room stays readable without JavaScript; live search, status pills and
owner filtering enhance the view when scripting runs.

  python3 tools/build_project_room.py \\
    --data examples/59-project-room/prosjekt.json \\
    --title "Plattformskifte 2026 — Prosjektrom" \\
    --source "Syntetisk programdata (prosjekt.json)" \\
    --requested-by "Programleder" \\
    --out examples/59-project-room/prosjektrom.html

Refuses missing or empty milestones/decisions, invalid ISO dates (YYYY-MM-DD),
duplicate IDs, broken milestone/decision cross-links, unknown status or severity
values, and unsafe artefact URLs (anything other than https://, http://, or a safe
relative path without parent traversal). Stdlib only.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import html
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

TEMPLATE = ROOT / "templates" / "project-room.html"
STRINGS = "project-room"

ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")
ALLOWED_HTTP_SCHEMES = frozenset({"https", "http"})

PROJECT_STATUS_KEYS = {
    "on_track": "proj_status_on_track",
    "at_risk": "proj_status_at_risk",
    "delayed": "proj_status_delayed",
}
PROJECT_STATUS_CLASS = {
    "on_track": "b-ok",
    "at_risk": "b-bad",
    "delayed": "b-bad",
}

MILESTONE_STATUS_KEYS = {
    "done": "ms_status_done",
    "active": "ms_status_active",
    "at_risk": "ms_status_at_risk",
    "planned": "ms_status_planned",
}
MILESTONE_STATUS_CLASS = {
    "done": "b-ok",
    "active": "b-active",
    "at_risk": "b-bad",
    "planned": "b-muted",
}
MILESTONE_FILTER_GROUPS = {
    "done": "done",
    "active": "active open",
    "at_risk": "at_risk open",
    "planned": "open",
}

DECISION_STATUS_KEYS = {
    "decided": "dec_status_decided",
    "pending": "dec_status_pending",
    "superseded": "dec_status_superseded",
}
DECISION_STATUS_CLASS = {
    "decided": "b-ok",
    "pending": "b-active",
    "superseded": "b-muted",
}
DECISION_FILTER_GROUPS = {
    "decided": "done",
    "pending": "active at_risk open",
    "superseded": "",
}

RISK_STATUS_KEYS = {
    "open": "risk_status_open",
    "mitigated": "risk_status_mitigated",
}
RISK_STATUS_CLASS = {
    "open": "b-bad",
    "mitigated": "b-ok",
}

RISK_SEVERITY_KEYS = {
    "high": "sev_high",
    "medium": "sev_medium",
    "low": "sev_low",
}
RISK_SEVERITY_CLASS = {
    "high": "b-bad",
    "medium": "b-active",
    "low": "b-muted",
}
RISK_SEVERITY_RANK = {"high": 0, "medium": 1, "low": 2}
RISK_FILTER_GROUPS = {
    ("open", "high"): "at_risk open active",
    ("open", "medium"): "open active",
    ("open", "low"): "open active",
    ("mitigated", "high"): "done",
    ("mitigated", "medium"): "done",
    ("mitigated", "low"): "done",
}
RESERVED_ANCHOR_SUFFIXES = ("h", "count", "list", "empty", "table")


def _esc(value: str) -> str:
    return html.escape(str(value), quote=True)


def _req_str(obj: dict, field: str, where: str) -> str:
    val = obj.get(field)
    if not isinstance(val, str) or not val.strip():
        die(f"{where}: missing or empty required text field {field!r}")
    return val.strip()


def _opt_str(obj: dict, field: str) -> str:
    val = obj.get(field)
    if val is None:
        return ""
    if not isinstance(val, str):
        return str(val).strip()
    return val.strip()


def parse_iso_date(raw: str, where: str) -> str:
    text = raw.strip()
    if not ISO_DATE_RE.fullmatch(text):
        die(f"{where}: invalid date {raw!r}; use strict ISO format YYYY-MM-DD (e.g. 2026-05-15)")
    try:
        dt.date.fromisoformat(text)
    except ValueError as exc:
        die(f"{where}: invalid calendar date {raw!r} ({exc}); use a real YYYY-MM-DD date")
    return text


def validate_href(raw: str, where: str) -> str:
    text = raw.strip()
    if not text:
        return ""
    if any(ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in text):
        die(f"{where}: href {raw!r} contains whitespace or control characters; "
            "use an https://, http://, or clean relative path")
    parsed = urllib.parse.urlsplit(text)
    if parsed.scheme:
        scheme = parsed.scheme.lower()
        if scheme not in ALLOWED_HTTP_SCHEMES or not parsed.netloc:
            die(f"{where}: unsafe href scheme {parsed.scheme!r} in {raw!r}; "
                "only https://, http://, or relative paths without '..' are allowed")
        return text
    if text.startswith(("//", "/", "\\")):
        die(f"{where}: href {raw!r} must be https://, http://, or a relative path (not root or protocol-relative)")
    head = re.split(r"[/?#\\]", text, maxsplit=1)[0]
    if ":" in head:
        die(f"{where}: unsafe href {raw!r}; colons are not allowed in relative paths")
    decoded_path = parsed.path
    for _ in range(5):
        nxt = urllib.parse.unquote(decoded_path)
        if nxt == decoded_path:
            break
        decoded_path = nxt
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in decoded_path):
        die(f"{where}: href {raw!r} decodes to control characters; "
            "use an https://, http://, or clean relative path")
    if decoded_path.startswith(("//", "/", "\\")):
        die(f"{where}: href {raw!r} decodes to an absolute or protocol-relative path")
    for candidate_path in (parsed.path, decoded_path):
        if ".." in re.split(r"[/\\]", candidate_path):
            die(f"{where}: href {raw!r} contains parent-directory traversal ('..'); "
                "keep relative artefact links inside the project folder")
    return text


def make_anchor_map(prefix: str, items: list[dict]) -> dict[str, str]:
    anchors: dict[str, str] = {}
    used: set[str] = {f"{prefix}-{suffix}" for suffix in RESERVED_ANCHOR_SUFFIXES}
    for item in items:
        raw_id = item["id"]
        if SAFE_ID_RE.fullmatch(raw_id):
            candidate = f"{prefix}-{raw_id}"
        else:
            slug = re.sub(r"[^A-Za-z0-9_-]+", "-", raw_id).strip("-") or "item"
            digest = hashlib.sha256(raw_id.encode("utf-8")).hexdigest()[:8]
            candidate = f"{prefix}-{slug}-{digest}"
        if candidate in used:
            digest = hashlib.sha256(raw_id.encode("utf-8")).hexdigest()[:8]
            candidate = f"{candidate}-{digest}"
        used.add(candidate)
        anchors[raw_id] = candidate
    return anchors


def validate_cross_links(milestones: list[dict], decisions: list[dict], risks: list[dict], name: str) -> None:
    ms_ids = {m["id"] for m in milestones}
    dec_ids = {d["id"] for d in decisions}
    for dec in decisions:
        target = dec["milestone_id"]
        if target not in ms_ids:
            valid = ", ".join(sorted(ms_ids))
            die(f"{name}: decision {dec['id']!r} links to unknown milestone_id {target!r}; "
                f"add that milestone or point to one of: {valid}")
    for risk in risks:
        target = risk["decision_id"]
        if target and target not in dec_ids:
            valid = ", ".join(sorted(dec_ids))
            die(f"{name}: risk {risk['id']!r} links to unknown decision_id {target!r}; "
                f"leave decision_id empty or point to one of: {valid}")


def load_project(path: pathlib.Path) -> dict:
    if not path.is_file():
        die(f"{path}: no such file")
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        die(f"{path.name}: could not parse JSON ({exc})")
    if not isinstance(raw, dict):
        die(f"{path.name}: expected a top-level JSON object with summary, milestones and decisions")

    summary_raw = raw.get("summary")
    if not isinstance(summary_raw, dict):
        die(f"{path.name}: missing required 'summary' object")
    proj_status = _req_str(summary_raw, "status", f"{path.name}: summary")
    if proj_status not in PROJECT_STATUS_KEYS:
        die(f"{path.name}: summary.status {proj_status!r} is not valid; "
            f"choose one of: {', '.join(PROJECT_STATUS_KEYS)}")
    summary = {
        "status": proj_status,
        "phase": _opt_str(summary_raw, "phase"),
        "lead": _opt_str(summary_raw, "lead"),
        "period": _opt_str(summary_raw, "period"),
        "text": _req_str(summary_raw, "text", f"{path.name}: summary"),
    }

    raw_ms = raw.get("milestones")
    if not isinstance(raw_ms, list) or not raw_ms:
        die(f"{path.name}: 'milestones' must be a non-empty list of milestone objects")
    milestones: list[dict] = []
    seen_ms: set[str] = set()
    for idx, entry in enumerate(raw_ms, 1):
        where = f"{path.name}: milestones[{idx}]"
        if not isinstance(entry, dict):
            die(f"{where}: expected an object")
        mid = _req_str(entry, "id", where)
        if mid in seen_ms:
            die(f"{where}: duplicate milestone id {mid!r}; every milestone needs a unique id")
        seen_ms.add(mid)
        status = _req_str(entry, "status", where)
        if status not in MILESTONE_STATUS_KEYS:
            die(f"{where} ({mid}): invalid status {status!r}; "
                f"choose one of: {', '.join(MILESTONE_STATUS_KEYS)}")
        milestones.append({
            "id": mid,
            "title": _req_str(entry, "title", where),
            "date": parse_iso_date(_req_str(entry, "date", where), f"{where} ({mid})"),
            "owner": _req_str(entry, "owner", where),
            "status": status,
            "note": _opt_str(entry, "note"),
            "_ord": idx,
        })

    raw_dec = raw.get("decisions")
    if not isinstance(raw_dec, list) or not raw_dec:
        die(f"{path.name}: 'decisions' must be a non-empty list of decision objects")
    decisions: list[dict] = []
    seen_dec: set[str] = set()
    for idx, entry in enumerate(raw_dec, 1):
        where = f"{path.name}: decisions[{idx}]"
        if not isinstance(entry, dict):
            die(f"{where}: expected an object")
        did = _req_str(entry, "id", where)
        if did in seen_dec:
            die(f"{where}: duplicate decision id {did!r}; every decision needs a unique id")
        seen_dec.add(did)
        status = _req_str(entry, "status", where)
        if status not in DECISION_STATUS_KEYS:
            die(f"{where} ({did}): invalid status {status!r}; "
                f"choose one of: {', '.join(DECISION_STATUS_KEYS)}")
        decisions.append({
            "id": did,
            "date": parse_iso_date(_req_str(entry, "date", where), f"{where} ({did})"),
            "title": _req_str(entry, "title", where),
            "owner": _req_str(entry, "owner", where),
            "status": status,
            "milestone_id": _req_str(entry, "milestone_id", where),
            "reasoning": _req_str(entry, "reasoning", where),
            "alternatives": _opt_str(entry, "alternatives"),
            "impact": _opt_str(entry, "impact"),
            "_ord": idx,
        })

    raw_risks = raw.get("risks", [])
    if not isinstance(raw_risks, list):
        die(f"{path.name}: 'risks' must be a list of risk objects")
    risks: list[dict] = []
    seen_risk: set[str] = set()
    for idx, entry in enumerate(raw_risks, 1):
        where = f"{path.name}: risks[{idx}]"
        if not isinstance(entry, dict):
            die(f"{where}: expected an object")
        rid = _req_str(entry, "id", where)
        if rid in seen_risk:
            die(f"{where}: duplicate risk id {rid!r}; every risk needs a unique id")
        seen_risk.add(rid)
        severity = _req_str(entry, "severity", where)
        if severity not in RISK_SEVERITY_KEYS:
            die(f"{where} ({rid}): invalid severity {severity!r}; "
                f"choose one of: {', '.join(RISK_SEVERITY_KEYS)}")
        status = _req_str(entry, "status", where)
        if status not in RISK_STATUS_KEYS:
            die(f"{where} ({rid}): invalid status {status!r}; "
                f"choose one of: {', '.join(RISK_STATUS_KEYS)}")
        risks.append({
            "id": rid,
            "title": _req_str(entry, "title", where),
            "severity": severity,
            "owner": _req_str(entry, "owner", where),
            "mitigation": _req_str(entry, "mitigation", where),
            "status": status,
            "decision_id": _opt_str(entry, "decision_id"),
            "_ord": idx,
        })

    raw_art = raw.get("artefacts", [])
    if not isinstance(raw_art, list):
        die(f"{path.name}: 'artefacts' must be a list of artefact objects")
    artefacts: list[dict] = []
    for idx, entry in enumerate(raw_art, 1):
        where = f"{path.name}: artefacts[{idx}]"
        if not isinstance(entry, dict):
            die(f"{where}: expected an object")
        updated_raw = _opt_str(entry, "updated")
        artefacts.append({
            "title": _req_str(entry, "title", where),
            "kind": _req_str(entry, "kind", where),
            "href": validate_href(_opt_str(entry, "href"), where),
            "updated": parse_iso_date(updated_raw, where) if updated_raw else "",
            "note": _opt_str(entry, "note"),
        })

    validate_cross_links(milestones, decisions, risks, path.name)

    milestones.sort(key=lambda m: (m["date"], m["_ord"]))
    decisions.sort(key=lambda d: (d["date"], d["_ord"]))
    risks.sort(key=lambda r: (0 if r["status"] == "open" else 1, RISK_SEVERITY_RANK[r["severity"]], r["_ord"]))

    return {
        "project": _opt_str(raw, "project"),
        "summary": summary,
        "milestones": milestones,
        "decisions": decisions,
        "risks": risks,
        "artefacts": artefacts,
    }


def compute_kpis(data: dict) -> dict[str, int]:
    milestones = data["milestones"]
    decisions = data["decisions"]
    risks = data["risks"]
    artefacts = data["artefacts"]
    ms_done = sum(1 for m in milestones if m["status"] == "done")
    ms_active = sum(1 for m in milestones if m["status"] == "active")
    ms_risk = sum(1 for m in milestones if m["status"] == "at_risk")
    ms_total = len(milestones)
    ms_pct = round((ms_done * 100) / ms_total) if ms_total else 0
    dec_decided = sum(1 for d in decisions if d["status"] == "decided")
    dec_pending = sum(1 for d in decisions if d["status"] == "pending")
    dec_superseded = sum(1 for d in decisions if d["status"] == "superseded")
    risk_open = sum(1 for r in risks if r["status"] == "open")
    risk_high = sum(1 for r in risks if r["status"] == "open" and r["severity"] == "high")
    risk_mitigated = sum(1 for r in risks if r["status"] == "mitigated")
    return {
        "ms_done": ms_done,
        "ms_active": ms_active,
        "ms_risk": ms_risk,
        "ms_total": ms_total,
        "ms_pct": ms_pct,
        "dec_total": len(decisions),
        "dec_decided": dec_decided,
        "dec_pending": dec_pending,
        "dec_superseded": dec_superseded,
        "risk_open": risk_open,
        "risk_high": risk_high,
        "risk_mitigated": risk_mitigated,
        "risk_total": len(risks),
        "art_total": len(artefacts),
    }


def render_milestones(milestones: list[dict], decisions_by_ms: dict[str, list[dict]],
                      ms_anchors: dict[str, str], dec_anchors: dict[str, str],
                      t: dict[str, str]) -> str:
    out: list[str] = []
    for m in milestones:
        mid = m["id"]
        anchor = ms_anchors[mid]
        status = m["status"]
        badge_cls = MILESTONE_STATUS_CLASS[status]
        badge_txt = t[MILESTONE_STATUS_KEYS[status]]
        groups = MILESTONE_FILTER_GROUPS[status]
        links_html = ""
        attached = decisions_by_ms.get(mid, [])
        if attached:
            chips = [
                f'<a class="xref-link" href="#{_esc(dec_anchors[d["id"]])}">'
                f'{_esc(i18n.fill(t["xref_decision"], id=d["id"]))}</a>'
                for d in attached
            ]
            links_html = f'\n        <div class="xref-row">{"".join(chips)}</div>'
        note_html = f'\n        <p class="card-note">{_esc(m["note"])}</p>' if m["note"] else ""
        out.append(
            f'      <li class="ms-card st-{_esc(status)}" id="{_esc(anchor)}" '
            f'data-room-item="milestone" data-id="{_esc(mid)}" '
            f'data-status="{_esc(status)}" data-groups="{_esc(groups)}" '
            f'data-owner="{_esc(m["owner"])}">\n'
            f'        <div class="card-meta">\n'
            f'          <span class="item-id">{_esc(mid)}</span>\n'
            f'          <time class="iso-date" datetime="{_esc(m["date"])}">{_esc(m["date"])}</time>\n'
            f'          <span class="badge {badge_cls}">{_esc(badge_txt)}</span>\n'
            f'          <span class="owner-tag">{_esc(t["owner_prefix"])} {_esc(m["owner"])}</span>\n'
            f'        </div>\n'
            f'        <h3>{_esc(m["title"])}</h3>'
            f'{note_html}{links_html}\n'
            f'      </li>'
        )
    return "\n".join(out)


def render_decisions(decisions: list[dict], ms_by_id: dict[str, dict],
                     risks_by_dec: dict[str, list[dict]], ms_anchors: dict[str, str],
                     dec_anchors: dict[str, str], risk_anchors: dict[str, str],
                     t: dict[str, str]) -> str:
    out: list[str] = []
    for d in decisions:
        did = d["id"]
        anchor = dec_anchors[did]
        status = d["status"]
        badge_cls = DECISION_STATUS_CLASS[status]
        badge_txt = t[DECISION_STATUS_KEYS[status]]
        groups = DECISION_FILTER_GROUPS[status]
        ms = ms_by_id[d["milestone_id"]]
        chips = [
            f'<a class="xref-link" href="#{_esc(ms_anchors[ms["id"]])}">'
            f'{_esc(i18n.fill(t["xref_milestone"], id=ms["id"], title=ms["title"]))}</a>'
        ]
        for r in risks_by_dec.get(did, []):
            chips.append(
                f'<a class="xref-link" href="#{_esc(risk_anchors[r["id"]])}">'
                f'{_esc(i18n.fill(t["xref_risk"], id=r["id"]))}</a>'
            )
        details_html = ""
        if d["alternatives"] or d["impact"]:
            dl_parts: list[str] = []
            if d["alternatives"]:
                dl_parts.append(
                    f'            <div><dt>{_esc(t["label_alternatives"])}</dt>'
                    f'<dd>{_esc(d["alternatives"])}</dd></div>'
                )
            if d["impact"]:
                dl_parts.append(
                    f'            <div><dt>{_esc(t["label_impact"])}</dt>'
                    f'<dd>{_esc(d["impact"])}</dd></div>'
                )
            details_html = (
                f'\n        <details class="dec-more">\n'
                f'          <summary>{_esc(t["details_more"])}</summary>\n'
                f'          <dl class="dec-dl">\n'
                + "\n".join(dl_parts)
                + "\n          </dl>\n        </details>"
            )
        out.append(
            f'      <article class="dec-card st-{_esc(status)}" id="{_esc(anchor)}" '
            f'data-room-item="decision" data-id="{_esc(did)}" '
            f'data-status="{_esc(status)}" data-groups="{_esc(groups)}" '
            f'data-owner="{_esc(d["owner"])}" data-milestone="{_esc(d["milestone_id"])}">\n'
            f'        <div class="card-meta">\n'
            f'          <span class="item-id">{_esc(did)}</span>\n'
            f'          <time class="iso-date" datetime="{_esc(d["date"])}">{_esc(d["date"])}</time>\n'
            f'          <span class="badge {badge_cls}">{_esc(badge_txt)}</span>\n'
            f'          <span class="owner-tag">{_esc(t["owner_prefix"])} {_esc(d["owner"])}</span>\n'
            f'        </div>\n'
            f'        <h3>{_esc(d["title"])}</h3>\n'
            f'        <div class="reasoning">\n'
            f'          <span class="reasoning-label">{_esc(t["label_reasoning"])}</span>\n'
            f'          <p>{_esc(d["reasoning"])}</p>\n'
            f'        </div>\n'
            f'        <div class="xref-row">{"".join(chips)}</div>'
            f'{details_html}\n'
            f'      </article>'
        )
    return "\n".join(out)


def render_risks(risks: list[dict], risk_anchors: dict[str, str],
                 dec_anchors: dict[str, str], t: dict[str, str]) -> str:
    if not risks:
        return f'    <p class="empty-msg">{_esc(t["empty_risks"])}</p>'
    rows: list[str] = []
    for r in risks:
        rid = r["id"]
        anchor = risk_anchors[rid]
        sev = r["severity"]
        status = r["status"]
        groups = RISK_FILTER_GROUPS[(status, sev)]
        dec_cell = _esc(t["dash"])
        if r["decision_id"]:
            did = r["decision_id"]
            dec_cell = (
                f'<a class="xref-link" href="#{_esc(dec_anchors[did])}">'
                f'{_esc(i18n.fill(t["xref_decision"], id=did))}</a>'
            )
        rows.append(
            f'        <tr id="{_esc(anchor)}" data-room-item="risk" data-id="{_esc(rid)}" '
            f'data-status="{_esc(status)}" data-severity="{_esc(sev)}" '
            f'data-groups="{_esc(groups)}" data-owner="{_esc(r["owner"])}">\n'
            f'          <td data-label="{_esc(t["col_risk"])}">'
            f'<div class="risk-cell"><span class="item-id">{_esc(rid)}</span>'
            f'<div class="risk-title">{_esc(r["title"])}</div></div></td>\n'
            f'          <td data-label="{_esc(t["col_severity"])}">'
            f'<span class="badge {RISK_SEVERITY_CLASS[sev]}">{_esc(t[RISK_SEVERITY_KEYS[sev]])}</span></td>\n'
            f'          <td data-label="{_esc(t["col_status"])}">'
            f'<span class="badge {RISK_STATUS_CLASS[status]}">{_esc(t[RISK_STATUS_KEYS[status]])}</span></td>\n'
            f'          <td data-label="{_esc(t["col_owner"])}">{_esc(r["owner"])}</td>\n'
            f'          <td data-label="{_esc(t["col_mitigation"])}">{_esc(r["mitigation"])}</td>\n'
            f'          <td data-label="{_esc(t["col_decision"])}">{dec_cell}</td>\n'
            f'        </tr>'
        )
    return (
        f'    <div class="table-wrap">\n'
        f'      <table id="risk-table" aria-labelledby="risk-h">\n'
        f'        <caption>{_esc(t["risks_caption"])}</caption>\n'
        f'        <thead><tr>'
        f'<th scope="col">{_esc(t["col_risk"])}</th>'
        f'<th scope="col">{_esc(t["col_severity"])}</th>'
        f'<th scope="col">{_esc(t["col_status"])}</th>'
        f'<th scope="col">{_esc(t["col_owner"])}</th>'
        f'<th scope="col">{_esc(t["col_mitigation"])}</th>'
        f'<th scope="col">{_esc(t["col_decision"])}</th>'
        f'</tr></thead>\n'
        f'        <tbody id="risk-list">\n'
        + "\n".join(rows)
        + "\n        </tbody>\n      </table>\n    </div>"
    )


def render_artefacts(artefacts: list[dict], t: dict[str, str]) -> str:
    if not artefacts:
        return f'    <p class="empty-msg">{_esc(t["empty_artefacts"])}</p>'
    cards: list[str] = []
    for a in artefacts:
        updated_html = ""
        if a["updated"]:
            updated_html = (
                f'<span class="iso-date">'
                f'{_esc(i18n.fill(t["art_updated"], date=a["updated"]))}</span>'
            )
        note_html = f'<p class="card-note">{_esc(a["note"])}</p>' if a["note"] else ""
        link_html = ""
        if a["href"]:
            rel_attr = ' rel="noopener noreferrer"' if a["href"].lower().startswith(("https://", "http://")) else ""
            link_html = (
                f'        <div>\n'
                f'          <a class="art-link" href="{_esc(a["href"])}"{rel_attr}>{_esc(t["art_open"])}</a>\n'
                f'          <p class="art-href">{_esc(a["href"])}</p>\n'
                f'        </div>\n'
            )
        cards.append(
            f'      <article class="art-card">\n'
            f'        <div>\n'
            f'          <div class="card-meta">\n'
            f'            <span class="badge b-active">{_esc(a["kind"])}</span>\n'
            f'            {updated_html}\n'
            f'          </div>\n'
            f'          <h3>{_esc(a["title"])}</h3>\n'
            f'          {note_html}\n'
            f'        </div>\n'
            f'{link_html}'
            f'      </article>'
        )
    return '    <div class="art-grid">\n' + "\n".join(cards) + "\n    </div>"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--data", type=pathlib.Path, required=True,
                    help="JSON file with summary, milestones, decisions, risks and artefacts")
    ap.add_argument("--title", default="",
                    help="page title (defaults to 'project' field in JSON)")
    ap.add_argument("--source", default="", help="human-readable provenance description")
    ap.add_argument("--requested-by", default="", help="requester role, not a personal name")
    ap.add_argument("--out", type=pathlib.Path, required=True, help="output HTML file path")
    ap.add_argument("--feedback-to", default="", metavar="ADDRESS_OR_ISSUE_URL",
                    help=feedback_link.FLAG_HELP)
    i18n.add_lang_argument(ap)
    tun_brand.add_arguments(ap)
    args = ap.parse_args(argv)

    t = i18n.load(STRINGS, args.lang)
    data = load_project(args.data)
    title = args.title.strip() or data["project"]
    if not title:
        die("no title provided; pass --title or set 'project' in the JSON file")

    source = args.source.strip() or NOT_STATED
    requested_by = args.requested_by.strip() or NOT_STATED
    built = build_stamp.naive()
    extracted = build_stamp.from_mtime(args.data, "%Y-%m-%d %H:%M", aware=False)
    feedback = tun_page.make_feedback(args, title=title, built=built, source=source)

    milestones = data["milestones"]
    decisions = data["decisions"]
    risks = data["risks"]
    artefacts = data["artefacts"]
    summary = data["summary"]
    kpi = compute_kpis(data)

    ms_anchors = make_anchor_map("ms", milestones)
    dec_anchors = make_anchor_map("dec", decisions)
    risk_anchors = make_anchor_map("risk", risks)
    ms_by_id = {m["id"]: m for m in milestones}
    decisions_by_ms: dict[str, list[dict]] = {}
    for d in decisions:
        decisions_by_ms.setdefault(d["milestone_id"], []).append(d)
    risks_by_dec: dict[str, list[dict]] = {}
    for r in risks:
        if r["decision_id"]:
            risks_by_dec.setdefault(r["decision_id"], []).append(r)

    owners = sorted({item["owner"] for group in (milestones, decisions, risks) for item in group})
    owner_options = (
        f'<option value="">{_esc(t["owner_all"])}</option>'
        + "".join(f'<option value="{_esc(o)}">{_esc(o)}</option>' for o in owners)
    )

    dash = t["dash"]
    phase = summary["phase"] or dash
    period = summary["period"] or dash
    lead = summary["lead"] or dash
    sub_parts = [p for p in (summary["phase"], summary["period"], summary["lead"]) if p]
    subtitle = " · ".join(sub_parts) if sub_parts else source

    proj_badge = (
        f'<span class="badge {PROJECT_STATUS_CLASS[summary["status"]]}">'
        f'{_esc(t[PROJECT_STATUS_KEYS[summary["status"]]])}</span>'
    )
    kpi_ms_val = f'{kpi["ms_done"]} / {kpi["ms_total"]}'
    kpi_ms_sub = i18n.fill(t["kpi_milestones_sub"], pct=kpi["ms_pct"], active=kpi["ms_active"], risk=kpi["ms_risk"])
    kpi_dec_sub = i18n.fill(
        t["kpi_decisions_sub"],
        decided=kpi["dec_decided"],
        pending=kpi["dec_pending"],
        superseded=kpi["dec_superseded"],
    )
    kpi_risk_sub = i18n.fill(t["kpi_risks_sub"], high=kpi["risk_high"], mitigated=kpi["risk_mitigated"])
    kpi_risk_class = "kpi-bad" if kpi["risk_high"] > 0 else ("kpi-ok" if kpi["risk_open"] == 0 else "")

    initial_filter_status = i18n.fill(
        t["filter_showing"],
        ms=kpi["ms_total"], mstotal=kpi["ms_total"],
        dec=kpi["dec_total"], dectotal=kpi["dec_total"],
        risk=kpi["risk_total"], risktotal=kpi["risk_total"],
    )
    room_cfg = {
        "countOf": t["count_of"],
        "filterShowing": t["filter_showing"],
        "msTotal": kpi["ms_total"],
        "decTotal": kpi["dec_total"],
        "riskTotal": kpi["risk_total"],
    }

    records_summary = (
        f'{kpi["ms_total"]} milestones, {kpi["dec_total"]} decisions, '
        f'{kpi["risk_total"]} risks, {kpi["art_total"]} artefacts'
    )
    source_line = i18n.fill(
        t["source_line"],
        name=source,
        milestones=kpi["ms_total"],
        decisions=kpi["dec_total"],
        risks=kpi["risk_total"],
    )

    template, token_css = tun_page.prepare_template(TEMPLATE, args, t)
    page = tun_core.fill_template(template, {
        "TOKEN_CSS": token_css,
        "TITLE": _esc(title),
        "SUBTITLE": _esc(subtitle),
        "SOURCE_DESCRIPTION": _esc(source),
        "EXTRACT_TIMESTAMP": _esc(extracted),
        "BUILD_TIMESTAMP": _esc(built),
        "REQUESTED_BY": _esc(requested_by),
        "RECORDS_SUMMARY": _esc(records_summary),
        "MS_TOTAL": str(kpi["ms_total"]),
        "DEC_TOTAL": str(kpi["dec_total"]),
        "RISK_TOTAL": str(kpi["risk_total"]),
        "ART_TOTAL": str(kpi["art_total"]),
        "PROJECT_STATUS_BADGE": proj_badge,
        "PHASE": _esc(phase),
        "PERIOD": _esc(period),
        "LEAD": _esc(lead),
        "SUMMARY_TEXT": _esc(summary["text"]),
        "KPI_MS_VAL": _esc(kpi_ms_val),
        "KPI_MS_SUB": _esc(kpi_ms_sub),
        "KPI_DEC_VAL": str(kpi["dec_total"]),
        "KPI_DEC_SUB": _esc(kpi_dec_sub),
        "KPI_RISK_CLASS": kpi_risk_class,
        "KPI_RISK_VAL": str(kpi["risk_open"]),
        "KPI_RISK_SUB": _esc(kpi_risk_sub),
        "KPI_ART_VAL": str(kpi["art_total"]),
        "OWNER_OPTIONS": owner_options,
        "INITIAL_FILTER_STATUS": _esc(initial_filter_status),
        "MS_COUNT_LABEL": _esc(i18n.fill(t["count_of"], shown=kpi["ms_total"], total=kpi["ms_total"])),
        "DEC_COUNT_LABEL": _esc(i18n.fill(t["count_of"], shown=kpi["dec_total"], total=kpi["dec_total"])),
        "RISK_COUNT_LABEL": _esc(i18n.fill(t["count_of"], shown=kpi["risk_total"], total=kpi["risk_total"])),
        "ART_COUNT_LABEL": str(kpi["art_total"]),
        "MILESTONES_HTML": render_milestones(milestones, decisions_by_ms, ms_anchors, dec_anchors, t),
        "DECISIONS_HTML": render_decisions(decisions, ms_by_id, risks_by_dec, ms_anchors, dec_anchors, risk_anchors, t),
        "RISKS_SECTION_HTML": render_risks(risks, risk_anchors, dec_anchors, t),
        "ARTEFACTS_SECTION_HTML": render_artefacts(artefacts, t),
        "SOURCE_LINE": _esc(source_line),
        "FEEDBACK_BLOCK": feedback,
        "ROOM_CONFIG_JSON": as_script_json(room_cfg),
    })

    tun_page.write_page(args.out, page)
    print(f"milestones    : {kpi['ms_done']}/{kpi['ms_total']} done")
    print(f"decisions     : {kpi['dec_total']} ({kpi['dec_decided']} decided)")
    print(f"open risks    : {kpi['risk_open']} ({kpi['risk_high']} high)")
    print(f"artefacts     : {kpi['art_total']}")
    print(f"wrote         : {args.out} ({args.out.stat().st_size / 1024:.1f} KB)")
    print(f"  next: python3 {ROOT / 'tools' / 'verify_a11y.py'} {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
