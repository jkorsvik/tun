#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Independent verification suite for the Project Room shape (tools/build_project_room.py).

Re-derives KPI counts, chronological ordering, risk priority order, and bidirectional
milestone <-> decision <-> risk cross-links directly from examples/59-project-room/prosjekt.json,
tests every refusal and hostile escaping boundary, proves four mutations fail their
named checks, and exercises live filtering, cross-link jumping, dark mode and no-JS
rendering in headless Chromium via pw_pool.
"""
from __future__ import annotations

import copy
import html
import json
import pathlib
import re
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _harness  # noqa: E402
import pw_pool  # noqa: E402
from _harness import PIN, ROOT, Suite, call_builder, call_mutated, check_en_clean  # noqa: E402

BUILDER = "build_project_room.py"
TEMPLATE = ROOT / "templates" / "project-room.html"
DATA = ROOT / "examples" / "59-project-room" / "prosjekt.json"
ARTEFACT = ROOT / "examples" / "59-project-room" / "prosjektrom.html"

BUILD_ARGS = [
    "--data", str(DATA),
    "--title", "Plattformskifte 2026 — Prosjektrom",
    "--source", "Syntetisk programdata (prosjekt.json)",
    "--requested-by", "Programleder",
    "--lang", "nb",
]


def load_source() -> dict:
    return json.loads(DATA.read_text(encoding="utf-8"))


def derive_expected(src: dict) -> dict:
    """Independently compute counts, ordering, and cross-links from raw JSON."""
    ms_sorted = sorted(enumerate(src["milestones"]), key=lambda p: (p[1]["date"], p[0]))
    dec_sorted = sorted(enumerate(src["decisions"]), key=lambda p: (p[1]["date"], p[0]))
    sev_rank = {"high": 0, "medium": 1, "low": 2}
    risk_sorted = sorted(
        enumerate(src.get("risks", [])),
        key=lambda p: (0 if p[1]["status"] == "open" else 1, sev_rank[p[1]["severity"]], p[0]),
    )
    milestones = [m for _, m in ms_sorted]
    decisions = [d for _, d in dec_sorted]
    risks = [r for _, r in risk_sorted]
    artefacts = list(src.get("artefacts", []))

    ms_done = sum(1 for m in milestones if m["status"] == "done")
    risk_open = sum(1 for r in risks if r["status"] == "open")
    risk_high = sum(1 for r in risks if r["status"] == "open" and r["severity"] == "high")
    return {
        "ms_done": ms_done,
        "ms_total": len(milestones),
        "dec_total": len(decisions),
        "risk_open": risk_open,
        "risk_high": risk_high,
        "risk_total": len(risks),
        "art_total": len(artefacts),
        "ms_ids": [m["id"] for m in milestones],
        "dec_ids": [d["id"] for d in decisions],
        "risk_ids": [r["id"] for r in risks],
        "milestones": milestones,
        "decisions": decisions,
        "risks": risks,
        "artefacts": artefacts,
    }


def extract_id_text(page: str, elem_id: str) -> str:
    m = re.search(rf'id="{re.escape(elem_id)}"[^>]*>(.*?)</', page, re.S)
    return html.unescape(re.sub(r"<[^>]+>", "", m.group(1)).strip()) if m else ""


def audit_html(page: str, src: dict) -> list[str]:
    """Compare built HTML independently against raw source JSON; return list of failures."""
    exp = derive_expected(src)
    errs: list[str] = []

    want_ms_kpi = f'{exp["ms_done"]} / {exp["ms_total"]}'
    got_ms_kpi = extract_id_text(page, "kpi-milestones")
    if got_ms_kpi != want_ms_kpi:
        errs.append(f"kpi-milestones mismatch: got {got_ms_kpi!r}, want {want_ms_kpi!r}")

    got_dec_kpi = extract_id_text(page, "kpi-decisions")
    if got_dec_kpi != str(exp["dec_total"]):
        errs.append(f"kpi-decisions mismatch: got {got_dec_kpi!r}, want {exp['dec_total']!r}")

    got_risk_kpi = extract_id_text(page, "kpi-risks")
    if got_risk_kpi != str(exp["risk_open"]):
        errs.append(f"kpi-risks mismatch: got {got_risk_kpi!r}, want {exp['risk_open']!r}")

    got_art_kpi = extract_id_text(page, "kpi-artefacts")
    if got_art_kpi != str(exp["art_total"]):
        errs.append(f"kpi-artefacts mismatch: got {got_art_kpi!r}, want {exp['art_total']!r}")

    got_ms_ids = re.findall(r'data-room-item="milestone"\s+data-id="([^"]+)"', page)
    if got_ms_ids != exp["ms_ids"]:
        errs.append(f"milestone chronological order mismatch: got {got_ms_ids}, want {exp['ms_ids']}")

    got_dec_ids = re.findall(r'data-room-item="decision"\s+data-id="([^"]+)"', page)
    if got_dec_ids != exp["dec_ids"]:
        errs.append(f"decision chronological order mismatch: got {got_dec_ids}, want {exp['dec_ids']}")

    got_risk_ids = re.findall(r'data-room-item="risk"\s+data-id="([^"]+)"', page)
    if got_risk_ids != exp["risk_ids"]:
        errs.append(f"risk priority order mismatch: got {got_risk_ids}, want {exp['risk_ids']}")

    for d in exp["decisions"]:
        did, mid = d["id"], d["milestone_id"]
        if f'id="dec-{did}"' not in page:
            errs.append(f"decision anchor missing: dec-{did}")
        if f'href="#dec-{did}"' not in page:
            errs.append(f"milestone->decision link missing: #dec-{did}")
        if f'href="#ms-{mid}"' not in page:
            errs.append(f"decision->milestone back-link missing: #ms-{mid}")
        if html.escape(d["reasoning"], quote=True) not in page:
            errs.append(f"decision {did} reasoning missing from static markup")

    for r in exp["risks"]:
        if r.get("decision_id"):
            did, rid = r["decision_id"], r["id"]
            if f'href="#risk-{rid}"' not in page:
                errs.append(f"decision->risk cross-link missing: #risk-{rid}")
            if f'id="risk-{rid}"' not in page:
                errs.append(f"risk anchor missing: risk-{rid}")
            if f'href="#dec-{did}"' not in page:
                errs.append(f"risk->decision cross-link missing: #dec-{did}")

    if 'document.documentElement.className+=" js"' not in page:
        errs.append("no-JS canary missing")
    return errs


def write_json(path: pathlib.Path, obj: dict) -> pathlib.Path:
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def build_english_fixture(work: pathlib.Path) -> tuple[pathlib.Path, dict]:
    en_data = {
        "project": "Core Platform Renewal 2026",
        "summary": {
            "status": "on_track",
            "phase": "Phase 2: Parallel run",
            "lead": "Programme Lead",
            "period": "Q2 2026",
            "text": "Core read traffic is live on the new platform with stable latency.",
        },
        "milestones": [
            {
                "id": "M-01",
                "title": "Target architecture approved",
                "date": "2026-02-10",
                "owner": "Lead Architect",
                "status": "done",
                "note": "API contracts locked after security review.",
            },
            {
                "id": "M-02",
                "title": "Parallel cutover window",
                "date": "2026-06-15",
                "owner": "Platform Team",
                "status": "active",
                "note": "Two-week shadow comparison before switchover.",
            },
        ],
        "decisions": [
            {
                "id": "D-01",
                "date": "2026-02-05",
                "title": "Use asynchronous event sync during migration",
                "owner": "Lead Architect",
                "status": "decided",
                "milestone_id": "M-01",
                "reasoning": "Avoids shared database locks and weekend downtime.",
                "alternatives": "Dual writes from application layer rejected due to rollback risk.",
                "impact": "Adds three weeks in phase 1 and removes cutover outage.",
            }
        ],
        "risks": [
            {
                "id": "R-01",
                "title": "External test environment delay",
                "severity": "high",
                "owner": "Platform Team",
                "mitigation": "Daily vendor sync and local contract simulator.",
                "status": "open",
                "decision_id": "D-01",
            }
        ],
        "artefacts": [
            {
                "title": "Architecture overview",
                "kind": "Document",
                "href": "docs/architecture.html",
                "updated": "2026-02-10",
                "note": "Approved interface contract specification.",
            }
        ],
    }
    return write_json(work / "en-project.json", en_data), en_data


def run(work: pathlib.Path) -> int:
    s = Suite()
    src = load_source()

    # 1. Template structural gates: zero raw hexes in <style>, print before dark
    tpl = TEMPLATE.read_text(encoding="utf-8")
    style_m = re.search(r"<style>(.*?)</style>", tpl, re.S)
    style_txt = style_m.group(1) if style_m else ""
    raw_hex = re.findall(r"#[0-9a-fA-F]{3,6}\b", style_txt)
    s.eq("template <style> has zero raw hex colours", raw_hex, [])
    s.chk(
        "@media print" in style_txt and "prefers-color-scheme:dark" in style_txt
        and style_txt.index("@media print") < style_txt.index("prefers-color-scheme:dark"),
        "@media print appears before dark media rule",
    )
    s.chk("{{TOKEN_CSS}}" in style_txt, "template uses shared {{TOKEN_CSS}} seam")

    # 2. Committed artefact independent audit & pinned reproducibility
    committed = ARTEFACT.read_text(encoding="utf-8")
    errs = audit_html(committed, src)
    s.chk(not errs, "committed prosjektrom.html matches independent source audit", "; ".join(errs))

    rebuilt_path = work / "rebuilt.html"
    r_pin = call_builder(BUILDER, [*BUILD_ARGS, "--out", str(rebuilt_path)], epoch=PIN)
    s.chk(r_pin.returncode == 0 and rebuilt_path.is_file(), "pinned rebuild succeeds", r_pin.stderr)
    s.chk(
        rebuilt_path.read_bytes() == ARTEFACT.read_bytes(),
        "pinned rebuild is byte-for-byte identical to committed prosjektrom.html",
    )

    # 3. English build + feedback-to support
    en_json, en_data = build_english_fixture(work)
    en_out = work / "room-en.html"
    r_en = call_builder(
        BUILDER,
        [
            "--data", str(en_json),
            "--title", "Core Platform Renewal 2026",
            "--source", "Synthetic test data (en-project.json)",
            "--requested-by", "Programme Lead",
            "--feedback-to", "team@example.org",
            "--lang", "en",
            "--out", str(en_out),
        ],
        epoch=PIN,
    )
    s.chk(r_en.returncode == 0 and en_out.is_file(), "builds English room with --feedback-to", r_en.stderr)
    en_html = en_out.read_text(encoding="utf-8")
    check_en_clean(s, en_html, forbidden=("Milepæler", "Beslutningslogg", "Risikoer og tiltak", "Begrunnelse", "Nullstill filter"))
    en_errs = audit_html(en_html, en_data)
    s.chk(not en_errs, "English room matches independent source audit", "; ".join(en_errs))
    s.chk("tun-feedback" in en_html and "team%40example.org" not in en_html and "mailto:team@example.org" in en_html,
          "--feedback-to renders mailto link")

    # 4. Refusals
    def expect_refusal(label: str, mutated_obj: dict, needle: str) -> pathlib.Path:
        slug = re.sub(r"[^A-Za-z0-9_-]+", "-", label).strip("-")
        p = write_json(work / f"bad-{slug}.json", mutated_obj)
        r = call_builder(BUILDER, ["--data", str(p), "--title", "Bad", "--out", str(work / "nope.html")], epoch=PIN)
        s.chk(r.returncode != 0 and needle.lower() in r.stderr.lower(), f"refuses {label}", r.stderr.strip()[-180:])
        return p

    bad_xref_ms = copy.deepcopy(src)
    bad_xref_ms["decisions"][0]["milestone_id"] = "M-999"
    bad_xref_ms_path = expect_refusal("broken decision milestone_id", bad_xref_ms, "M-999")

    bad_xref_dec = copy.deepcopy(src)
    bad_xref_dec["risks"][0]["decision_id"] = "B-999"
    expect_refusal("broken risk decision_id", bad_xref_dec, "B-999")

    bad_date_fmt = copy.deepcopy(src)
    bad_date_fmt["milestones"][0]["date"] = "12.02.2026"
    expect_refusal("non-ISO date format", bad_date_fmt, "YYYY-MM-DD")

    bad_date_cal = copy.deepcopy(src)
    bad_date_cal["decisions"][0]["date"] = "2026-02-30"
    expect_refusal("invalid calendar date", bad_date_cal, "invalid calendar date")

    bad_dup_dec = copy.deepcopy(src)
    bad_dup_dec["decisions"][1]["id"] = bad_dup_dec["decisions"][0]["id"]
    expect_refusal("duplicate decision ID", bad_dup_dec, "duplicate decision id")

    bad_dup_ms = copy.deepcopy(src)
    bad_dup_ms["milestones"][1]["id"] = bad_dup_ms["milestones"][0]["id"]
    expect_refusal("duplicate milestone ID", bad_dup_ms, "duplicate milestone id")

    bad_status = copy.deepcopy(src)
    bad_status["milestones"][0]["status"] = "maybe"
    expect_refusal("invalid milestone status", bad_status, "invalid status")

    bad_sev = copy.deepcopy(src)
    bad_sev["risks"][0]["severity"] = "critical"
    expect_refusal("invalid risk severity", bad_sev, "invalid severity")

    bad_js_url = copy.deepcopy(src)
    bad_js_url["artefacts"][0]["href"] = "javascript:alert(1)"
    bad_js_url_path = expect_refusal("javascript: artefact href", bad_js_url, "unsafe href scheme")

    bad_data_url = copy.deepcopy(src)
    bad_data_url["artefacts"][0]["href"] = "data:text/html,<script>alert(1)</script>"
    expect_refusal("data: artefact href", bad_data_url, "unsafe href scheme")

    bad_trav_url = copy.deepcopy(src)
    bad_trav_url["artefacts"][0]["href"] = "../secret/plan.html"
    expect_refusal("parent traversal artefact href", bad_trav_url, "traversal")

    for label, bad_href in (
        ("percent-encoded traversal %2e%2e/", "%2e%2e/secret.html"),
        ("mixed dot percent traversal .%2e/", ".%2e/secret.html"),
        ("uppercase percent traversal %2E%2E/", "%2E%2E/secret.html"),
        ("backslash percent traversal sub/%2e%2e%5c", "sub/%2e%2e%5csecret.html"),
        ("double-encoded traversal %252e%252e/", "%252e%252e/secret.html"),
    ):
        bad_enc = copy.deepcopy(src)
        bad_enc["artefacts"][0]["href"] = bad_href
        expect_refusal(label, bad_enc, "traversal")

    # Relative query string containing ':' and uppercase HTTPS scheme with rel=noopener noreferrer
    edge_ok = copy.deepcopy(src)
    edge_ok["artefacts"][0]["href"] = "rapport.html?time=12:00"
    edge_ok["artefacts"][1]["href"] = "HTTPS://example.org/plattformskifte/plan"
    edge_ok["milestones"][0]["id"] = "list"
    edge_ok["decisions"][0]["milestone_id"] = "list"
    edge_ok_json = write_json(work / "edge-ok.json", edge_ok)
    edge_ok_out = work / "edge-ok.html"
    r_edge = call_builder(BUILDER, ["--data", str(edge_ok_json), "--title", "Edge OK", "--out", str(edge_ok_out)], epoch=PIN)
    s.chk(r_edge.returncode == 0 and edge_ok_out.is_file(),
          "accepts relative query colon, uppercase HTTPS, and reserved id 'list'", r_edge.stderr)
    edge_html = edge_ok_out.read_text(encoding="utf-8")
    s.chk('href="rapport.html?time=12:00"' in edge_html, "relative href with query colon preserved")
    s.chk('href="HTTPS://example.org/plattformskifte/plan" rel="noopener noreferrer"' in edge_html,
          "uppercase HTTPS href gets rel=noopener noreferrer")
    s.eq("id=\"ms-list\" appears exactly once (no collision with <ol id=\"ms-list\">)",
         edge_html.count('id="ms-list"'), 1)
    disambig = re.search(r'id="(ms-list-[0-9a-f]{8})"', edge_html)
    s.chk(disambig is not None and f'href="#{disambig.group(1)}"' in edge_html,
          "milestone id 'list' is disambiguated and cross-linked cleanly")

    bad_empty_ms = copy.deepcopy(src)
    bad_empty_ms["milestones"] = []
    expect_refusal("empty milestones list", bad_empty_ms, "non-empty list")

    bad_empty_dec = copy.deepcopy(src)
    bad_empty_dec["decisions"] = []
    expect_refusal("empty decisions list", bad_empty_dec, "non-empty list")

    # 5. Hostile escaping
    hostile_str = '<script>alert(1)</script> {{LEAK}} "quoted" & \'single\''
    hostile_obj = copy.deepcopy(src)
    hostile_obj["summary"]["text"] = f"Summary {hostile_str}"
    hostile_obj["milestones"][0]["title"] = f"MS {hostile_str}"
    hostile_obj["decisions"][0]["reasoning"] = f"Why {hostile_str}"
    hostile_obj["risks"][0]["mitigation"] = f"Mit {hostile_str}"
    hostile_obj["artefacts"][0]["title"] = f"Art {hostile_str}"
    hostile_json = write_json(work / "hostile.json", hostile_obj)
    hostile_out = work / "hostile.html"
    r_hos = call_builder(
        BUILDER,
        [
            "--data", str(hostile_json),
            "--title", f"Room {hostile_str}",
            "--source", f"Src {hostile_str}",
            "--requested-by", "Role <img src=x onerror=alert(1)>",
            "--out", str(hostile_out),
        ],
        epoch=PIN,
    )
    s.chk(r_hos.returncode == 0 and hostile_out.is_file(), "builds with hostile payload", r_hos.stderr)
    hos_html = hostile_out.read_text(encoding="utf-8")
    s.chk("<script>alert(1)</script>" not in hos_html, "hostile <script> tag never appears raw")
    s.chk("&lt;script&gt;alert(1)&lt;/script&gt;" in hos_html, "hostile <script> tag is HTML-escaped")
    s.chk("{{LEAK}}" in hos_html, "hostile {{LEAK}} token stays literal text")

    # 6. Four mutation controls using _harness.call_mutated
    mut1_out = work / "mut1-xref.html"
    r_m1 = call_mutated(
        BUILDER,
        [
            ("if target not in ms_ids:", "if False:"),
            ('ms = ms_by_id[d["milestone_id"]]',
             'ms = ms_by_id.get(d["milestone_id"], {"id": d["milestone_id"], "title": "missing"})'),
            ('ms_anchors[ms["id"]]', 'ms_anchors.get(ms["id"], "ms-missing")'),
        ],
        ["--data", str(bad_xref_ms_path), "--title", "Mut1", "--out", str(mut1_out)],
        epoch=PIN,
    )
    s.chk(
        r_m1.returncode == 0 and mut1_out.is_file(),
        "mutation 1 (disable milestone_id cross-link refusal): broken fixture builds instead of refusing",
        r_m1.stderr[-160:],
    )
    m1_errs = audit_html(mut1_out.read_text(encoding="utf-8"), bad_xref_ms)
    s.chk(
        any("decision->milestone back-link missing" in e or "milestone->decision link missing" in e for e in m1_errs),
        "mutation 1 broken cross-link is caught by independent cross-link audit",
        str(m1_errs),
    )

    mut2_out = work / "mut2-kpi.html"
    r_m2 = call_mutated(
        BUILDER,
        [('ms_done = sum(1 for m in milestones if m["status"] == "done")', "ms_done = len(milestones)")],
        [*BUILD_ARGS, "--out", str(mut2_out)],
        epoch=PIN,
    )
    s.chk(r_m2.returncode == 0 and mut2_out.is_file(), "mutation 2 (corrupt KPI count) still builds", r_m2.stderr)
    m2_errs = audit_html(mut2_out.read_text(encoding="utf-8"), src)
    s.chk(any("kpi-milestones mismatch" in e for e in m2_errs),
          "mutation 2 is caught by independent kpi-milestones audit", str(m2_errs))

    mut3_out = work / "mut3-url.html"
    r_m3 = call_mutated(
        BUILDER,
        [("if scheme not in ALLOWED_HTTP_SCHEMES or not parsed.netloc:", "if False:")],
        ["--data", str(bad_js_url_path), "--title", "Mut3", "--out", str(mut3_out)],
        epoch=PIN,
    )
    s.chk(
        r_m3.returncode == 0 and 'href="javascript:alert(1)"' in mut3_out.read_text(encoding="utf-8"),
        "mutation 3 (disable unsafe URL check): javascript: href leaks into output",
        r_m3.stderr[-160:],
    )

    mut4_out = work / "mut4-order.html"
    r_m4 = call_mutated(
        BUILDER,
        [('decisions.sort(key=lambda d: (d["date"], d["_ord"]))',
          'decisions.sort(key=lambda d: (d["date"], d["_ord"]), reverse=True)')],
        [*BUILD_ARGS, "--out", str(mut4_out)],
        epoch=PIN,
    )
    s.chk(r_m4.returncode == 0 and mut4_out.is_file(), "mutation 4 (reverse decision sort) still builds", r_m4.stderr)
    m4_errs = audit_html(mut4_out.read_text(encoding="utf-8"), src)
    s.chk(any("decision chronological order mismatch" in e for e in m4_errs),
          "mutation 4 is caught by independent chronological order audit", str(m4_errs))

    # 7. Browser checks via Playwright + pw_pool
    if not _harness.has_playwright():
        s.chk(False, "playwright installed (run with: uv run --extra verify python tests/test_project_room.py)")
        return s.finish()

    pw_pool.activate()
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            # 7a. Interactive desktop test (1366x850)
            ctx = browser.new_context(viewport={"width": 1366, "height": 850}, color_scheme="light")
            page = ctx.new_page()
            console_errors: list[str] = []
            page_errors: list[str] = []
            dialogs: list[str] = []
            net_reqs: list[str] = []
            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: page_errors.append(str(e)))
            page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
            page.on("request", lambda req: net_reqs.append(req.url) if req.url.startswith(("http://", "https://")) else None)

            page.goto(ARTEFACT.resolve().as_uri(), wait_until="load")
            s.eq("desktop KPI milestones", page.locator("#kpi-milestones").inner_text().strip(), "2 / 6")
            s.eq("desktop KPI decisions", page.locator("#kpi-decisions").inner_text().strip(), "5")
            s.eq("desktop KPI open risks", page.locator("#kpi-risks").inner_text().strip(), "4")
            s.eq("desktop KPI artefacts", page.locator("#kpi-artefacts").inner_text().strip(), "4")
            s.chk(page.locator("#filter-bar").is_visible(), "filter bar is visible with JS enabled")
            s.chk(not page.locator(".nojs-note").is_visible(), "no-JS note is hidden with JS enabled")
            s.chk(page.evaluate("document.scrollingElement.scrollWidth <= window.innerWidth + 2"),
                  "desktop 1366px has zero horizontal overflow")

            # Top-nav jump to #decisions keeps section heading visible (y >= 0) and does not mark <section> targeted
            page.locator('a.nav-link[href="#decisions"]').click()
            page.wait_for_timeout(100)
            dec_h_box = page.locator("#dec-h").bounding_box()
            s.chk(dec_h_box is not None and dec_h_box["y"] >= 0,
                  "clicking top-nav #decisions keeps #dec-h inside viewport (y >= 0)", repr(dec_h_box))
            s.chk(not page.locator("#decisions").evaluate("el => el.classList.contains('is-targeted')"),
                  "clicking top-nav #decisions does not add .is-targeted to entire <section>")

            # Click milestone M-02 -> decision B-02 cross-link
            page.locator('#ms-M-02 a.xref-link[href="#dec-B-02"]').click()
            s.eq("clicking M-02 decision link sets #dec-B-02 hash",
                 page.evaluate("window.location.hash"), "#dec-B-02")
            s.chk(page.locator("#dec-B-02").evaluate("el => el.classList.contains('is-targeted')"),
                  "target decision B-02 gains .is-targeted highlight")
            s.chk(page.locator("#dec-B-02 .reasoning p").is_visible()
                  and "Automatisk sammenligning" in page.locator("#dec-B-02 .reasoning p").inner_text(),
                  "decision B-02 reasoning is visible after jump")

            # Expand <details> alternatives & impact
            page.locator("#dec-B-02 details summary").click()
            s.chk(page.locator("#dec-B-02 details").evaluate("el => el.open"),
                  "clicking decision details summary opens alternatives and impact")

            # Search filter #q
            page.locator("#q").fill("skuggelesing")
            s.eq("search 'skuggelesing' updates milestone count", page.locator("#ms-count").inner_text().strip(), "1 / 6")
            s.eq("search 'skuggelesing' updates decision count", page.locator("#dec-count").inner_text().strip(), "1 / 5")
            s.eq("search 'skuggelesing' updates risk count", page.locator("#risk-count").inner_text().strip(), "1 / 5")
            s.eq("visible milestone cards under search", page.locator("#ms-list > li:not([hidden])").count(), 1)
            s.eq("visible decision cards under search", page.locator("#dec-list > article:not([hidden])").count(), 1)
            s.eq("visible risk rows under search", page.locator("#risk-list > tr:not([hidden])").count(), 1)

            # Clear filters restores everything
            page.locator("#clear-filters").click()
            s.eq("clear filters restores milestone count", page.locator("#ms-count").inner_text().strip(), "6 / 6")
            s.eq("clear filters restores decision count", page.locator("#dec-count").inner_text().strip(), "5 / 5")
            s.eq("clear filters restores risk count", page.locator("#risk-count").inner_text().strip(), "5 / 5")

            # Owner dropdown filter
            page.locator("#owner-filter").select_option("Programleder")
            s.eq("owner 'Programleder' filters milestones to 1", page.locator("#ms-list > li:not([hidden])").count(), 1)
            s.eq("owner 'Programleder' filters decisions to 2", page.locator("#dec-list > article:not([hidden])").count(), 2)
            s.eq("owner 'Programleder' filters risks to 1", page.locator("#risk-list > tr:not([hidden])").count(), 1)
            page.locator("#clear-filters").click()

            # Status pill filter + cross-link auto-clears filter if target was hidden
            page.locator('.pill[data-status="done"]').click()
            s.eq("'done' pill shows 2 milestones", page.locator("#ms-list > li:not([hidden])").count(), 2)
            s.eq("'done' pill shows 3 decisions", page.locator("#dec-list > article:not([hidden])").count(), 3)
            s.eq("'done' pill shows 1 mitigated risk", page.locator("#risk-list > tr:not([hidden])").count(), 1)
            s.chk(page.locator("#risk-R-01").is_hidden(), "open risk R-01 is hidden under 'done' pill")
            page.locator('#dec-B-04 a.xref-link[href="#risk-R-01"]').click()
            s.chk(page.locator("#risk-R-01").is_visible(),
                  "clicking cross-link to hidden risk R-01 auto-clears filter and reveals target")
            s.chk(page.locator("#risk-R-01").evaluate("el => el.classList.contains('is-targeted')"),
                  "revealed risk R-01 gains .is-targeted highlight")

            s.eq("zero console errors", console_errors, [])
            s.eq("zero page errors", page_errors, [])
            s.eq("zero unexpected dialogs", dialogs, [])
            s.eq("zero external network requests", net_reqs, [])

            light_bg = page.evaluate("getComputedStyle(document.body).backgroundColor")
            page.emulate_media(color_scheme="dark")
            dark_bg = page.evaluate("getComputedStyle(document.body).backgroundColor")
            s.chk(light_bg != dark_bg, "prefers-color-scheme: dark switches body background", f"{light_bg} vs {dark_bg}")
            ctx.close()

            # 7b. Mobile viewport (390x844)
            m_ctx = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
            m_page = m_ctx.new_page()
            m_page.goto(ARTEFACT.resolve().as_uri(), wait_until="load")
            s.chk(m_page.evaluate("document.scrollingElement.scrollWidth <= window.innerWidth + 2"),
                  "mobile 390px has zero horizontal overflow")
            m_ctx.close()

            # 7c. No-JS mode (Quick Look / scripting disabled)
            nojs_ctx = browser.new_context(java_script_enabled=False, viewport={"width": 1366, "height": 850})
            nojs_page = nojs_ctx.new_page()
            nojs_page.goto(ARTEFACT.resolve().as_uri(), wait_until="load")
            s.chk(nojs_page.locator(".nojs-note").is_visible(), "no-JS mode shows static fallback note")
            s.chk(not nojs_page.locator("#filter-bar").is_visible(), "no-JS mode hides JS-only filter bar")
            s.eq("no-JS mode renders all 6 milestones", nojs_page.locator("#ms-list > li").count(), 6)
            s.eq("no-JS mode renders all 5 decisions", nojs_page.locator("#dec-list > article").count(), 5)
            s.eq("no-JS mode renders all 5 risks", nojs_page.locator("#risk-list > tr").count(), 5)
            s.eq("no-JS mode renders all 4 artefacts", nojs_page.locator(".art-card").count(), 4)
            s.chk(nojs_page.locator("#dec-B-04 .reasoning p").is_visible()
                  and "ufravikelig kvalitetskrav" in nojs_page.locator("#dec-B-04 .reasoning p").inner_text(),
                  "no-JS mode displays decision reasoning in full")
            s.chk(nojs_page.locator('#ms-M-02 a.xref-link[href="#dec-B-02"]').is_visible(),
                  "no-JS mode keeps milestone -> decision anchor links")
            nojs_ctx.close()

            # 7d. Hostile payload renders safely in browser with 0 dialogs & exact text
            h_ctx = browser.new_context(viewport={"width": 1280, "height": 800})
            h_page = h_ctx.new_page()
            h_dialogs: list[str] = []
            h_errors: list[str] = []
            h_page.on("dialog", lambda d: (h_dialogs.append(d.message), d.dismiss()))
            h_page.on("pageerror", lambda e: h_errors.append(str(e)))
            h_page.goto(hostile_out.resolve().as_uri(), wait_until="load")
            s.eq("hostile build opens zero dialogs", h_dialogs, [])
            s.eq("hostile build causes zero page errors", h_errors, [])
            s.chk(hostile_str in h_page.locator("h1").inner_text(),
                  "hostile title renders verbatim as inert text in <h1>")
            s.chk(hostile_str in h_page.locator("#dec-B-01 .reasoning p").inner_text(),
                  "hostile reasoning renders verbatim as inert text")
            h_ctx.close()
        finally:
            browser.close()

    return s.finish()


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="tun-project-room-") as td:
        return run(pathlib.Path(td))


if __name__ == "__main__":
    raise SystemExit(main())
