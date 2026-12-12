#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Independent verification suite for the Connected Folder Workspace shape.

Re-derives seed file counts, kinds, CSV row/column rendering, agreement text, and
provenance directly from examples/60-folder-workspace/arbeidsrom.json, verifies every
refusal and hostile escaping boundary, proves four mutations break their named checks
(including a live Playwright mutation control for the save conflict guard), and tests
snapshot mode, mocked File System Access API read/write + conflict blocking + HTML
safety, Firefox/Safari fallback mode, dark mode, mobile layout, and no-JS rendering
via Playwright + pw_pool.
"""
from __future__ import annotations

import copy
import csv
import html
import io
import json
import pathlib
import re
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _harness  # noqa: E402
import pw_pool  # noqa: E402
from _harness import PIN, ROOT, Suite, call_builder, call_mutated, check_en_clean  # noqa: E402

BUILDER = "build_folder_workspace.py"
TEMPLATE = ROOT / "templates" / "folder-workspace.html"
DATA = ROOT / "examples" / "60-folder-workspace" / "arbeidsrom.json"
ARTEFACT = ROOT / "examples" / "60-folder-workspace" / "mappe-arbeidsrom.html"

BUILD_ARGS = [
    "--data", str(DATA),
    "--title", "Kvartalsavslutning Q4 — Mappearbeidsrom",
    "--source", "Syntetisk arbeidsromdata (arbeidsrom.json)",
    "--requested-by", "Økonomi- og rapporteringsgruppe",
    "--lang", "nb",
]


def load_source() -> dict:
    return json.loads(DATA.read_text(encoding="utf-8"))


def parse_csv_independent(text: str) -> list[list[str]]:
    cleaned = text.lstrip("\ufeff")
    if not cleaned.strip():
        return []
    first = cleaned.splitlines()[0]
    delim = ";" if first.count(";") > first.count(",") else ","
    return [r for r in csv.reader(io.StringIO(cleaned), delimiter=delim) if any(c.strip() for c in r)]


def derive_expected(src: dict) -> dict:
    files = list(src["files"])
    csv_tables: dict[str, tuple[list[str], list[list[str]]]] = {}
    csv_rows_total = 0
    for f in files:
        if f["kind"] == "csv":
            parsed = parse_csv_independent(f["content"])
            hdr = parsed[0] if parsed else []
            body = parsed[1:] if len(parsed) > 1 else []
            csv_tables[f["name"]] = (hdr, body)
            csv_rows_total += len(body)
    latest = max(f["updated"] for f in files)
    return {
        "total_files": len(files),
        "names": [f["name"] for f in files],
        "kinds": {f["name"]: f["kind"] for f in files},
        "csv_rows": csv_rows_total,
        "csv_tables": csv_tables,
        "latest_updated": latest,
        "agreement": dict(src["agreement"]),
    }


def extract_id_text(page: str, elem_id: str) -> str:
    m = re.search(rf'id="{re.escape(elem_id)}"[^>]*>(.*?)</', page, re.S)
    return html.unescape(re.sub(r"<[^>]+>", "", m.group(1)).strip()) if m else ""


def audit_html(page: str, src: dict) -> list[str]:
    exp = derive_expected(src)
    errs: list[str] = []

    got_files = extract_id_text(page, "kpi-files")
    if got_files != str(exp["total_files"]):
        errs.append(f"kpi-files mismatch: got {got_files!r}, want {exp['total_files']!r}")

    got_rows = extract_id_text(page, "kpi-csv-rows")
    if got_rows != str(exp["csv_rows"]):
        errs.append(f"kpi-csv-rows mismatch: got {got_rows!r}, want {exp['csv_rows']!r}")

    got_upd = extract_id_text(page, "kpi-updated")
    if got_upd != exp["latest_updated"]:
        errs.append(f"kpi-updated mismatch: got {got_upd!r}, want {exp['latest_updated']!r}")

    got_static_files = re.findall(r'data-seed-file="([^"]+)"\s+data-seed-kind="([^"]+)"', page)
    want_pairs = [(f["name"], f["kind"]) for f in src["files"]]
    if [(html.unescape(n), html.unescape(k)) for n, k in got_static_files] != want_pairs:
        errs.append(f"static seed files mismatch: got {got_static_files}, want {want_pairs}")

    for fname, (hdr, body) in exp["csv_tables"].items():
        for h in hdr:
            if f'<th scope="col">{html.escape(h, quote=True)}</th>' not in page:
                errs.append(f"CSV header {h!r} from {fname} missing in static table")
        for row in body:
            for cell in row:
                if html.escape(cell, quote=True) not in page:
                    errs.append(f"CSV cell {cell!r} from {fname} missing in static table")

    for field, elem_id in (
        ("access_rule", "agree-access"),
        ("conflict_policy", "agree-conflict"),
        ("browser_support", "agree-browser"),
    ):
        got = extract_id_text(page, elem_id)
        if got != exp["agreement"][field]:
            errs.append(f"agreement {field} mismatch: got {got!r}")

    for marker in ("PROVENANCE", "Source data :", "Built       :", "Requested by:", "Records     :"):
        if marker not in page:
            errs.append(f"provenance marker missing: {marker}")

    if 'document.documentElement.className+=" js"' not in page:
        errs.append("no-JS canary missing")
    return errs


def write_json(path: pathlib.Path, obj: object) -> pathlib.Path:
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def build_english_fixture(work: pathlib.Path) -> tuple[pathlib.Path, dict]:
    en_data = {
        "workspace": "Quarter Close Q4 — Folder Workspace",
        "summary": {
            "purpose": "Single-file workspace for notes, tabular extracts, and checklist items linked to a local folder.",
            "owner": "Finance Reporting Team",
            "period": "Q4 2026",
            "folder_hint": "OneDrive / Quarter-Close-Q4",
        },
        "agreement": {
            "access_rule": "Folder permissions are the access boundary — no cloud upload and no hidden server.",
            "conflict_policy": "Before writing back, the workspace compares disk timestamp, size, and digest to block silent overwrites.",
            "browser_support": "Chromium and Edge connect directly through the File System Access API. Firefox and Safari use fallback mode with download copy.",
        },
        "files": [
            {
                "name": "status-note.md",
                "kind": "markdown",
                "title": "Close status note",
                "updated": "2026-10-21",
                "owner": "Controller",
                "summary": "Key milestones and open reconciliations.",
                "content": "# Close status\n\n- Three units reconciled cleanly.\n- Review variance-extract.csv before signoff.",
            },
            {
                "name": "variance-extract.csv",
                "kind": "csv",
                "title": "Open variance lines",
                "updated": "2026-10-22",
                "owner": "Accounting",
                "summary": "Two synthetic variance lines for review.",
                "content": "Unit,Account,Variance,Status\nNorth,3120 Revenue,-18500,In review\nSouth,6340 Systems,14200,Approved",
            },
            {
                "name": "checklist.json",
                "kind": "json",
                "title": "Signoff checklist",
                "updated": "2026-10-23",
                "owner": "Reporting Lead",
                "summary": "Structured close items.",
                "content": '{\n  "period": "2026-Q4",\n  "ready": false\n}',
            },
        ],
    }
    return write_json(work / "en-workspace.json", en_data), en_data


MOCK_FS_INIT_SCRIPT = r"""
(() => {
  const initialFiles = {
    "notat.md": {
      text: "# Lokal arbeidsnote\n\nOpprinnelig tekst fra lokal mappe.",
      lastModified: 1760000000000
    },
    "uttrekk.csv": {
      text: "\nEnhet;Belop;Status\nNord;12500;Klar\nVest;8400;Kontroll",
      lastModified: 1760000010000
    },
    "side.html": {
      text: "<script>window.__UNTRUSTED_XSS = 1; alert(99);</" + "script><h1>Utrygg HTML</h1>",
      lastModified: 1760000020000
    },
    "stor-fil.csv": {
      text: "A,B\n1,2",
      sizeOverride: 6 * 1024 * 1024,
      lastModified: 1760000030000
    },
    "stor-notat.md": {
      text: "# ORIGINAL HUGE NOTE",
      sizeOverride: 6 * 1024 * 1024,
      lastModified: 1760000035000
    },
    "laast.md": {
      text: "# LOCKED",
      unreadable: true,
      lastModified: 1760000038000
    },
    "bilde.png": {
      text: "PNGDATA",
      lastModified: 1760000040000
    }
  };

  const state = {
    folderName: "LokalMappe",
    permission: "granted",
    files: initialFiles,
    writeCount: 0,
    createWritableCount: 0,
    abortCount: 0,
    holdClose: false,
    closePending: false,
    releaseClose: null
  };
  window.__MOCK_FS__ = state;

  function makeFileHandle(name) {
    return {
      kind: "file",
      name,
      async getFile() {
        const entry = state.files[name];
        if (entry && entry.unreadable) {
          throw new DOMException("File is locked", "NotReadableError");
        }
        const raw = entry.text;
        const size = entry.sizeOverride != null ? entry.sizeOverride : new TextEncoder().encode(raw).length;
        return {
          name,
          size,
          lastModified: entry.lastModified,
          async text() { return raw; }
        };
      },
      async createWritable() {
        state.createWritableCount += 1;
        let pending = "";
        return {
          async write(chunk) { pending += String(chunk); },
          async abort() { state.abortCount += 1; },
          async close() {
            if (state.holdClose) {
              state.closePending = true;
              await new Promise((resolve) => {
                state.releaseClose = () => {
                  state.closePending = false;
                  state.releaseClose = null;
                  resolve();
                };
              });
            }
            state.writeCount += 1;
            const prev = state.files[name] ? state.files[name].lastModified : 1760000000000;
            state.files[name] = {
              text: pending,
              lastModified: prev + 1000
            };
          }
        };
      }
    };
  }

  const dirHandle = {
    kind: "directory",
    get name() { return state.folderName; },
    async queryPermission() { return state.permission; },
    async requestPermission() { return state.permission; },
    async *entries() {
      yield [".git", { kind: "directory", name: ".git" }];
      for (const fname of Object.keys(state.files)) {
        yield [fname, makeFileHandle(fname)];
      }
    },
    async getFileHandle(name, opts) {
      if (!state.files[name]) {
        if (opts && opts.create) {
          state.files[name] = { text: "", lastModified: 1760000050000 };
        } else {
          throw new DOMException("File not found", "NotFoundError");
        }
      }
      return makeFileHandle(name);
    }
  };

  window.showDirectoryPicker = async () => dirHandle;
})();
"""


def run(work: pathlib.Path) -> int:
    s = Suite()
    src = load_source()

    # 1. Template structural, colour-seam & zero-unsafe-API gates
    tpl = TEMPLATE.read_text(encoding="utf-8")
    style_m = re.search(r"<style>(.*?)</style>", tpl, re.S)
    style_txt = style_m.group(1) if style_m else ""
    raw_hex = re.findall(r"#[0-9a-fA-F]{3,6}\b", style_txt)
    s.eq("template <style> has zero raw hex colours", raw_hex, [])
    s.chk("{{TOKEN_CSS}}" in style_txt, "template uses shared {{TOKEN_CSS}} seam")
    s.chk(
        "@media print" in style_txt and "prefers-color-scheme:dark" in style_txt
        and style_txt.index("@media print") < style_txt.index("prefers-color-scheme:dark"),
        "@media print appears before dark media rule",
    )
    s.chk(
        ':root[data-theme="dark"] header{color:var(--ink);border-bottom:1px solid var(--line)}' in style_txt,
        "explicit [data-theme=dark] header contrast rule present",
    )
    unsafe_hits = [
        tok for tok in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function")
        if tok in tpl
    ]
    s.eq("template contains zero eval/new Function/innerHTML calls", unsafe_hits, [])

    # 2. Committed artefact independent audit & pinned reproducibility
    committed = ARTEFACT.read_text(encoding="utf-8")
    errs = audit_html(committed, src)
    s.chk(not errs, "committed mappe-arbeidsrom.html matches independent source audit", "; ".join(errs))

    rebuilt_path = work / "rebuilt.html"
    r_pin = call_builder(BUILDER, [*BUILD_ARGS, "--out", str(rebuilt_path)], epoch=PIN)
    s.chk(r_pin.returncode == 0 and rebuilt_path.is_file(), "pinned rebuild succeeds", r_pin.stderr)
    s.chk(
        rebuilt_path.read_bytes() == ARTEFACT.read_bytes(),
        "pinned rebuild is byte-for-byte identical to committed mappe-arbeidsrom.html",
    )

    # 3. English build + --feedback-to support
    en_json, en_data = build_english_fixture(work)
    en_out = work / "workspace-en.html"
    r_en = call_builder(
        BUILDER,
        [
            "--data", str(en_json),
            "--title", "Quarter Close Q4 — Folder Workspace",
            "--source", "Synthetic test data (en-workspace.json)",
            "--requested-by", "Finance Reporting Team",
            "--feedback-to", "team@example.org",
            "--lang", "en",
            "--out", str(en_out),
        ],
        epoch=PIN,
    )
    s.chk(r_en.returncode == 0 and en_out.is_file(), "builds English workspace with --feedback-to", r_en.stderr)
    en_html = en_out.read_text(encoding="utf-8")
    check_en_clean(
        s,
        en_html,
        forbidden=(
            "Innebygd øyeblikksbilde", "Koble til mappe", "Spilleregler",
            "Filer i mappen", "Lagre til mappe", "Last ned kopi",
        ),
    )
    en_errs = audit_html(en_html, en_data)
    s.chk(not en_errs, "English workspace matches independent source audit", "; ".join(en_errs))
    s.chk("tun-feedback" in en_html and "mailto:team@example.org" in en_html, "--feedback-to renders mailto link")

    # 4. Refusals
    def expect_refusal(label: str, mutated_obj: object, needle: str) -> pathlib.Path:
        slug = re.sub(r"[^A-Za-z0-9_-]+", "-", label).strip("-")
        p = write_json(work / f"bad-{slug}.json", mutated_obj)
        r = call_builder(BUILDER, ["--data", str(p), "--title", "Bad", "--out", str(work / "nope.html")], epoch=PIN)
        s.chk(r.returncode != 0 and needle.lower() in r.stderr.lower(), f"refuses {label}", r.stderr.strip()[-180:])
        return p

    bad_empty = copy.deepcopy(src)
    bad_empty["files"] = []
    expect_refusal("empty files list", bad_empty, "non-empty list")

    expect_refusal("non-object JSON top level", [1, 2, 3], "top-level json object")

    bad_dup = copy.deepcopy(src)
    bad_dup["files"][1]["name"] = bad_dup["files"][0]["name"]
    expect_refusal("duplicate filename", bad_dup, "duplicate filename")

    bad_dup_case = copy.deepcopy(src)
    bad_dup_case["files"][1]["name"] = bad_dup_case["files"][0]["name"].upper()
    expect_refusal("case-insensitive duplicate filename", bad_dup_case, "duplicate filename")

    bad_trav = copy.deepcopy(src)
    bad_trav["files"][0]["name"] = "../secret.md"
    bad_trav_path = expect_refusal("parent traversal ../secret.md", bad_trav, "traversal")

    bad_pct = copy.deepcopy(src)
    bad_pct["files"][0]["name"] = "%2e%2e/a.md"
    expect_refusal("percent-encoded traversal %2e%2e/a.md", bad_pct, "traversal")

    bad_dbl_pct = copy.deepcopy(src)
    bad_dbl_pct["files"][0]["name"] = "%252e%252e/a.md"
    expect_refusal("double-encoded traversal %252e%252e/a.md", bad_dbl_pct, "traversal")

    bad_git = copy.deepcopy(src)
    bad_git["files"][0]["name"] = ".git/config"
    expect_refusal("hidden .git/config path", bad_git, "path separators")

    bad_dot = copy.deepcopy(src)
    bad_dot["files"][0]["name"] = ".hidden.md"
    expect_refusal("leading dot hidden file", bad_dot, "hidden/dotfile")

    bad_null_req = copy.deepcopy(src)
    bad_null_req["summary"]["purpose"] = None
    expect_refusal("null required summary.purpose", bad_null_req, "non-empty string")

    bad_null_opt = copy.deepcopy(src)
    bad_null_opt["summary"]["owner"] = None
    expect_refusal("null optional summary.owner", bad_null_opt, "must be a string")

    bad_int_opt = copy.deepcopy(src)
    bad_int_opt["files"][0]["title"] = 123
    expect_refusal("non-string optional files[0].title", bad_int_opt, "must be a string")

    bad_null_content = copy.deepcopy(src)
    bad_null_content["files"][0]["content"] = None
    expect_refusal("null files[0].content", bad_null_content, "non-empty string")

    bad_kind = copy.deepcopy(src)
    bad_kind["files"][0]["kind"] = "html"
    expect_refusal("unsupported seed file kind 'html'", bad_kind, "unsupported file kind")

    bad_date_fmt = copy.deepcopy(src)
    bad_date_fmt["files"][0]["updated"] = "21.10.2026"
    expect_refusal("non-ISO updated date", bad_date_fmt, "YYYY-MM-DD")

    bad_date_cal = copy.deepcopy(src)
    bad_date_cal["files"][0]["updated"] = "2026-02-30"
    expect_refusal("invalid calendar date", bad_date_cal, "invalid calendar date")

    bad_big = copy.deepcopy(src)
    bad_big["files"][0]["content"] = "x" * (513 * 1024)
    expect_refusal("seed file over 512 KB byte ceiling", bad_big, "seed limit")

    for reserved_name in ("CON.md", "PRN.txt", "AUX.csv", "NUL.json", "COM1.md", "LPT9.csv", "con.notes.md"):
        bad_res = copy.deepcopy(src)
        bad_res["files"][0]["name"] = reserved_name
        expect_refusal(f"Windows reserved device name {reserved_name}", bad_res, "reserved windows device name")

    for ws_label, ws_name in (("trailing whitespace note.md ", "note.md "), ("leading whitespace  note.md", " note.md")):
        bad_ws = copy.deepcopy(src)
        bad_ws["files"][0]["name"] = ws_name
        expect_refusal(ws_label, bad_ws, "whitespace")

    # 5. Hostile content escaping
    hostile_str = '<script>alert(1)</script> <img src=x onerror=alert(1)> {{LEAK}} "quoted" & \'single\''
    hostile_obj = copy.deepcopy(src)
    hostile_obj["summary"]["purpose"] = f"Purpose {hostile_str}"
    hostile_obj["agreement"]["access_rule"] = f"Rule {hostile_str}"
    hostile_obj["files"][0]["title"] = f"Title {hostile_str}"
    hostile_obj["files"][0]["content"] = f"# Heading {hostile_str}\n\n- Bullet {hostile_str}"
    hostile_obj["files"][1]["content"] = f"ColA,ColB\nVal1,{hostile_str}"
    hostile_json = write_json(work / "hostile.json", hostile_obj)
    hostile_out = work / "hostile.html"
    r_hos = call_builder(
        BUILDER,
        [
            "--data", str(hostile_json),
            "--title", f"Workspace {hostile_str}",
            "--source", f"Source {hostile_str}",
            "--requested-by", "Role <img src=x onerror=alert(1)>",
            "--out", str(hostile_out),
        ],
        epoch=PIN,
    )
    s.chk(r_hos.returncode == 0 and hostile_out.is_file(), "builds with hostile payload", r_hos.stderr)
    hos_html = hostile_out.read_text(encoding="utf-8")
    s.chk("<script>alert(1)</script>" not in hos_html, "hostile <script> never appears raw in HTML")
    s.chk("<img src=x onerror=alert(1)>" not in hos_html, "hostile <img> never appears raw in HTML")
    s.chk("&lt;script&gt;alert(1)&lt;/script&gt;" in hos_html, "hostile <script> is HTML-escaped")
    s.chk("{{LEAK}}" in hos_html, "hostile {{LEAK}} stays literal text")

    # 6. Four mutation controls via _harness.call_mutated
    # Mutation 1: disable traversal / path-separator refusal in validate_filename
    mut1_out = work / "mut1-trav.html"
    r_m1 = call_mutated(
        BUILDER,
        [
            ('if ".." in candidate:', "if False:"),
            ('if "/" in candidate or "\\\\" in candidate:', "if False:"),
            ('if candidate.startswith("."):', "if False:"),
            ('SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")',
             'SAFE_FILENAME_RE = re.compile(r"^.+$")'),
        ],
        ["--data", str(bad_trav_path), "--title", "Mut1", "--out", str(mut1_out)],
        epoch=PIN,
    )
    s.chk(
        r_m1.returncode == 0 and 'data-seed-file="../secret.md"' in mut1_out.read_text(encoding="utf-8"),
        "mutation 1 (disable traversal check): ../secret.md builds and leaks into HTML instead of refusing",
        r_m1.stderr[-160:],
    )

    # Mutation 2: disable client-side conflict guard in template (tested live in Playwright below!)
    mut2_out = work / "mut2-noconflict.html"
    r_m2 = call_mutated(
        BUILDER,
        [(
            "template, token_css = tun_page.prepare_template(TEMPLATE, args, t)",
            "template, token_css = tun_page.prepare_template(TEMPLATE, args, t)\n"
            "    template = template.replace('if(!forceOverwrite&&hasConflict){', 'if(false){', 1)",
        )],
        [*BUILD_ARGS, "--out", str(mut2_out)],
        epoch=PIN,
    )
    s.chk(
        r_m2.returncode == 0 and "if(false){" in mut2_out.read_text(encoding="utf-8"),
        "mutation 2 (disable conflict guard) builds cleanly for live Playwright control",
        r_m2.stderr[-160:],
    )

    # Mutation 3: strip static no-JS pre-render cards
    mut3_out = work / "mut3-nojs.html"
    r_m3 = call_mutated(
        BUILDER,
        [('return "\\n".join(cards)', 'return ""')],
        [*BUILD_ARGS, "--out", str(mut3_out)],
        epoch=PIN,
    )
    s.chk(r_m3.returncode == 0 and mut3_out.is_file(), "mutation 3 (strip static no-JS cards) still builds", r_m3.stderr)
    m3_errs = audit_html(mut3_out.read_text(encoding="utf-8"), src)
    s.chk(
        any("static seed files mismatch" in e for e in m3_errs),
        "mutation 3 is caught by independent static seed-file audit",
        str(m3_errs),
    )

    # Mutation 4: disable HTML escaping in _esc
    mut4_out = work / "mut4-esc.html"
    r_m4 = call_mutated(
        BUILDER,
        [("return html.escape(str(value), quote=True)", "return str(value)")],
        ["--data", str(hostile_json), "--title", f"Workspace {hostile_str}", "--out", str(mut4_out)],
        epoch=PIN,
    )
    s.chk(
        r_m4.returncode == 0 and "<script>alert(1)</script>" in mut4_out.read_text(encoding="utf-8"),
        "mutation 4 (disable _esc): raw <script> tag leaks into HTML and would trip escaping check",
        r_m4.stderr[-160:],
    )

    # 7. Live Playwright browser verification via pw_pool
    if not _harness.has_playwright():
        s.chk(False, "playwright installed (run with: uv run --extra verify python tests/test_folder_workspace.py)")
        return s.finish()

    pw_pool.activate()
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            # 7a. Snapshot mode on desktop (1366x850)
            ctx = browser.new_context(viewport={"width": 1366, "height": 850}, accept_downloads=True, color_scheme="light")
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
            s.eq("desktop mode badge starts in snapshot mode", page.locator("#mode-badge").inner_text().strip(), "Innebygd øyeblikksbilde")
            s.eq("desktop KPI files count", page.locator("#kpi-files").inner_text().strip(), "4")
            s.eq("desktop KPI CSV rows", page.locator("#kpi-csv-rows").inner_text().strip(), "5")
            s.eq("desktop KPI latest date", page.locator("#kpi-updated").inner_text().strip(), "2026-10-23")
            s.chk(page.locator("#workspace-grid").is_visible(), "interactive workspace grid visible with JS")
            s.chk(not page.locator(".nojs-note").is_visible(), "no-JS note hidden with JS")
            s.chk(not page.locator("#static-seed-view").is_visible(), "static-only view hidden with JS")
            s.chk(page.evaluate("document.scrollingElement.scrollWidth <= window.innerWidth + 2"),
                  "desktop 1366px has zero horizontal overflow")

            # Browse CSV seed file -> formatted table
            page.locator('.file-btn[data-file-name="avvik-uttrekk.csv"]').click()
            s.chk(page.locator("#csv-table-wrap table").is_visible(), "selecting CSV renders formatted table")
            s.eq("CSV table has 5 body rows", page.locator("#csv-table-wrap tbody tr").count(), 5)
            s.eq("CSV table has 5 header columns", page.locator("#csv-table-wrap thead th").count(), 5)
            s.chk("3120 Salgsinntekt" in page.locator("#csv-table-wrap tbody").inner_text(), "CSV cell content renders accurately")

            # Switch to Markdown seed file, preview, edit locally, download copy
            page.locator('.file-btn[data-file-name="statusnotat.md"]').click()
            page.locator("#view-preview-btn").click()
            s.chk(page.locator("#md-preview h3").is_visible() and page.locator("#md-preview li").count() >= 4,
                  "markdown preview renders headings and bullet items")
            page.locator("#view-edit-btn").click()
            before_meta = page.locator("#doc-meta").inner_text()
            edited_local = "# Statusnotat — Redigert lokalt\n\nLokal kladd testet."
            page.locator("#file-editor").fill(edited_local)
            after_meta = page.locator("#doc-meta").inner_text()
            s.chk("Ulagret" in page.locator("#doc-badges").inner_text(), "editing note shows Unsaved badge")
            s.chk(after_meta != before_meta and "Linjer: 3" in after_meta,
                  "editing note updates #doc-meta size and line count live", f"{before_meta!r} -> {after_meta!r}")
            with page.expect_download() as dl_info:
                page.locator("#download-file-btn").click()
            dl = dl_info.value
            s.eq("Download copy preserves filename", dl.suggested_filename, "statusnotat.md")
            dl_path = work / "dl-statusnotat.md"
            dl.save_as(str(dl_path))
            s.eq("Download copy contains edited bytes", dl_path.read_text(encoding="utf-8"), edited_local)

            # New note validation + creation
            page.locator("#new-note-toggle").click()
            page.locator("#new-note-name").fill("../escape.md")
            page.locator("#new-note-create-btn").click()
            s.chk(page.locator("#new-note-err").is_visible(), "new note refuses ../escape.md")
            page.locator("#new-note-name").fill("bad.exe")
            page.locator("#new-note-create-btn").click()
            s.chk(page.locator("#new-note-err").is_visible(), "new note refuses non-.md/.txt extension")
            page.locator("#new-note-name").fill("CON.md")
            page.locator("#new-note-create-btn").click()
            s.chk(page.locator("#new-note-err").is_visible() and "Windows" in page.locator("#new-note-err").inner_text(),
                  "new note refuses Windows reserved device name CON.md")
            page.locator("#new-note-name").fill("note.md ")
            page.locator("#new-note-create-btn").click()
            s.chk(page.locator("#new-note-err").is_visible(), "new note refuses trailing whitespace in filename")
            page.locator("#new-note-name").fill("motenotat.md")
            page.locator("#new-note-create-btn").click()
            s.chk(page.locator('.file-btn[data-file-name="motenotat.md"]').is_visible(),
                  "valid new note motenotat.md created in workspace")

            # Export JSON bundle
            with page.expect_download() as exp_info:
                page.locator("#export-bundle-btn").click()
            exp_dl = exp_info.value
            exp_path = work / "export.json"
            exp_dl.save_as(str(exp_path))
            exp_payload = json.loads(exp_path.read_text(encoding="utf-8"))
            s.chk(any(f["name"] == "motenotat.md" for f in exp_payload["files"]),
                  "exported JSON workspace snapshot includes newly created note")

            # Filter pills & search
            page.locator('.pill[data-kind="csv"]').click()
            s.eq("CSV filter pill shows 1 file", page.locator("#file-list .file-btn").count(), 1)
            page.locator('.pill[data-kind="all"]').click()

            # Dark scheme check
            light_bg = page.evaluate("getComputedStyle(document.body).backgroundColor")
            page.emulate_media(color_scheme="dark")
            dark_bg = page.evaluate("getComputedStyle(document.body).backgroundColor")
            s.chk(light_bg != dark_bg, "prefers-color-scheme: dark switches body background", f"{light_bg} vs {dark_bg}")

            s.eq("snapshot mode zero console errors", console_errors, [])
            s.eq("snapshot mode zero page errors", page_errors, [])
            s.eq("snapshot mode zero unexpected dialogs", dialogs, [])
            s.eq("snapshot mode zero external network requests", net_reqs, [])
            ctx.close()

            # 7b. Mock window.showDirectoryPicker() — Read/Write, Save, Conflict Guard, TOCTOU, HTML safety, Read-only
            fs_ctx = browser.new_context(viewport={"width": 1366, "height": 850})
            fs_page = fs_ctx.new_page()
            fs_errors: list[str] = []
            fs_dialogs: list[str] = []
            fs_page.on("pageerror", lambda e: fs_errors.append(str(e)))
            fs_page.on("dialog", lambda d: (fs_dialogs.append(d.message), d.dismiss()))
            fs_page.add_init_script(MOCK_FS_INIT_SCRIPT)
            fs_page.goto(ARTEFACT.resolve().as_uri(), wait_until="load")

            s.chk(fs_page.locator("#pick-dir-btn").is_visible(), "Connect folder button visible when showDirectoryPicker exists")
            s.chk(not fs_page.locator("#compat-notice").is_visible(), "compat notice hidden when showDirectoryPicker exists")
            fs_page.locator("#pick-dir-btn").click()
            fs_page.wait_for_selector('.file-btn[data-file-name="notat.md"]')

            s.eq("connected mode badge names folder", fs_page.locator("#mode-badge").inner_text().strip(), "Tilkoblet mappe: LokalMappe")
            s.eq("connected permission badge shows Read/Write", fs_page.locator("#perm-badge").inner_text().strip(), "Lese- og skrivetilgang")
            s.eq("connected folder lists 3 allowed files (locked/hidden/>5MB/.png skipped)",
                 fs_page.locator("#file-list .file-btn").count(), 3)
            s.chk(fs_page.locator("#skipped-box").is_visible() and "5" in fs_page.locator("#skipped-summary").inner_text(),
                  "skipped disclosure reports 5 skipped entries (.git, stor-fil.csv, stor-notat.md, laast.md, bilde.png)")

            # Semicolon CSV with leading blank line parses cleanly on first non-empty line
            fs_page.locator('.file-btn[data-file-name="uttrekk.csv"]').click()
            s.eq("semicolon CSV with leading blank line renders 3 columns",
                 fs_page.locator("#csv-table-wrap thead th").count(), 3)
            s.eq("semicolon CSV with leading blank line renders 2 rows",
                 fs_page.locator("#csv-table-wrap tbody tr").count(), 2)

            # Untrusted .html file stays inert read-only escaped text
            fs_page.locator('.file-btn[data-file-name="side.html"]').click()
            s.chk(fs_page.locator("#html-safety-wrap").is_visible(), "HTML file displays read-only safety banner")
            s.chk("Utrygg HTML" in fs_page.locator("#html-source-preview").inner_text(),
                  "HTML file renders escaped source snippet via textContent")
            s.chk(not fs_page.locator("#save-file-btn").is_visible(), "HTML file hides Save button (read-only)")
            s.eq("untrusted HTML never executes script", fs_page.evaluate("window.__UNTRUSTED_XSS"), None)
            s.eq("untrusted HTML opens zero dialogs", fs_dialogs, [])

            # Clean edit & save to connected folder
            fs_page.locator('.file-btn[data-file-name="notat.md"]').click()
            clean_save_text = "# Lokal arbeidsnote\n\nLagret trygt til mappe."
            fs_page.locator("#file-editor").fill(clean_save_text)
            fs_page.locator("#save-file-btn").click()
            fs_page.wait_for_function("() => window.__MOCK_FS__.writeCount === 1")
            s.eq("clean save writes exact bytes to mock FileSystemFileHandle",
                 fs_page.evaluate("window.__MOCK_FS__.files['notat.md'].text"), clean_save_text)
            s.chk(not fs_page.locator("#conflict-banner").is_visible(), "clean save keeps conflict banner hidden")

            # External simultaneous modification -> conflict guard MUST block silent overwrite!
            fs_page.locator("#file-editor").fill("# Lokal endring som ikke skal overskrive stille")
            fs_page.evaluate("""() => {
              window.__MOCK_FS__.files["notat.md"].text = "# Endret eksternt på disk";
              window.__MOCK_FS__.files["notat.md"].lastModified += 60000;
            }""")
            fs_page.locator("#save-file-btn").click()
            fs_page.wait_for_selector("#conflict-banner", state="visible")
            s.chk(fs_page.locator("#conflict-banner").is_visible(), "conflict banner appears on external lastModified change")
            s.eq("conflict guard BLOCKS silent overwrite (writeCount stays 1)",
                 fs_page.evaluate("window.__MOCK_FS__.writeCount"), 1)
            s.eq("disk content remains untouched after blocked save",
                 fs_page.evaluate("window.__MOCK_FS__.files['notat.md'].text"), "# Endret eksternt på disk")

            # Click Reload from disk -> restores disk content and hides conflict banner
            fs_page.locator("#conflict-reload-btn").click()
            fs_page.wait_for_selector("#conflict-banner", state="hidden")
            s.eq("Reload from disk loads fresh disk text into editor",
                 fs_page.locator("#file-editor").input_value(), "# Endret eksternt på disk")

            # Trigger conflict again, then click Overwrite anyway -> writes explicitly
            force_text = "# Bevisst overskriving etter konflikt"
            fs_page.locator("#file-editor").fill(force_text)
            fs_page.evaluate("""() => {
              window.__MOCK_FS__.files["notat.md"].text = "# Enda en ekstern endring";
              window.__MOCK_FS__.files["notat.md"].lastModified += 60000;
            }""")
            fs_page.locator("#save-file-btn").click()
            fs_page.wait_for_selector("#conflict-banner", state="visible")
            fs_page.locator("#conflict-force-btn").click()
            fs_page.wait_for_function("() => window.__MOCK_FS__.writeCount === 2")
            fs_page.wait_for_selector("#conflict-banner", state="hidden")
            s.eq("Overwrite anyway writes editor text explicitly to disk",
                 fs_page.evaluate("window.__MOCK_FS__.files['notat.md'].text"), force_text)

            # TOCTOU regression: typing V2 while V1 close() is pending preserves V2 as dirty, writes V1, and next Save succeeds without false conflict
            fs_page.locator("#file-editor").fill("V1")
            fs_page.evaluate("() => { window.__MOCK_FS__.holdClose = true; }")
            fs_page.locator("#save-file-btn").click()
            fs_page.wait_for_function("() => window.__MOCK_FS__.closePending === true")
            s.chk(fs_page.locator("#save-file-btn").is_disabled(),
                  "save button is disabled while async write is in flight")
            fs_page.locator("#file-editor").fill("V2")
            fs_page.evaluate("() => { window.__MOCK_FS__.releaseClose(); }")
            fs_page.wait_for_function("() => window.__MOCK_FS__.writeCount === 3 && !document.getElementById('save-file-btn').disabled")
            s.eq("TOCTOU: disk holds snapshotted V1 after pending close resolves",
                 fs_page.evaluate("window.__MOCK_FS__.files['notat.md'].text"), "V1")
            s.eq("TOCTOU: editor preserves V2 typed during pending close",
                 fs_page.locator("#file-editor").input_value(), "V2")
            s.chk("Ulagret" in fs_page.locator("#doc-badges").inner_text(),
                  "TOCTOU: dirty badge stays visible for post-click V2 edit")
            fs_page.evaluate("() => { window.__MOCK_FS__.holdClose = false; }")
            fs_page.locator("#save-file-btn").click()
            fs_page.wait_for_function("() => window.__MOCK_FS__.writeCount === 4")
            s.chk(not fs_page.locator("#conflict-banner").is_visible(),
                  "TOCTOU: saving V2 immediately after V1 triggers NO false conflict")
            s.eq("TOCTOU: second save writes V2 cleanly to disk",
                 fs_page.evaluate("window.__MOCK_FS__.files['notat.md'].text"), "V2")
            s.chk("Ulagret" not in fs_page.locator("#doc-badges").inner_text(),
                  "TOCTOU: dirty badge clears after V2 is saved")

            # Double-click lock regression: rapid double-click invokes createWritable() only ONCE
            fs_page.locator("#file-editor").fill("V3")
            before_cw = fs_page.evaluate("window.__MOCK_FS__.createWritableCount")
            fs_page.evaluate("""() => {
              window.__MOCK_FS__.holdClose = true;
              const btn = document.getElementById("save-file-btn");
              btn.click();
              btn.disabled = false;
              btn.click();
            }""")
            fs_page.wait_for_function("() => window.__MOCK_FS__.closePending === true")
            fs_page.evaluate("() => { window.__MOCK_FS__.holdClose = false; window.__MOCK_FS__.releaseClose(); }")
            fs_page.wait_for_function("() => window.__MOCK_FS__.writeCount === 5 && !document.getElementById('save-file-btn').disabled")
            after_cw = fs_page.evaluate("window.__MOCK_FS__.createWritableCount")
            s.eq("rapid double-click on Save invokes createWritable() only once", after_cw - before_cw, 1)

            # createNewNote() MUST refuse overwriting skipped >5 MB file (case-insensitive)
            fs_page.locator("#new-note-toggle").click()
            fs_page.locator("#new-note-name").fill("stor-notat.md")
            fs_page.locator("#new-note-create-btn").click()
            s.chk(fs_page.locator("#new-note-err").is_visible(),
                  "createNewNote refuses name matching skipped >5 MB file stor-notat.md")
            s.eq("skipped >5 MB file stor-notat.md stays intact on disk",
                 fs_page.evaluate("window.__MOCK_FS__.files['stor-notat.md'].text"), "# ORIGINAL HUGE NOTE")
            fs_page.locator("#new-note-name").fill("STOR-NOTAT.MD")
            fs_page.locator("#new-note-create-btn").click()
            s.chk(fs_page.locator("#new-note-err").is_visible(),
                  "createNewNote refuses case-variant of skipped >5 MB file STOR-NOTAT.MD")

            # createNewNote() MUST refuse overwriting file added externally AFTER connect
            fs_page.evaluate("""() => {
              window.__MOCK_FS__.files["ekstern.md"] = {
                text: "# EXTERNAL CONTENT ON DISK",
                lastModified: 1760000099000
              };
            }""")
            fs_page.locator("#new-note-name").fill("ekstern.md")
            fs_page.locator("#new-note-create-btn").click()
            fs_page.wait_for_selector("#new-note-err", state="visible")
            s.chk(fs_page.locator("#new-note-err").is_visible(),
                  "createNewNote probes disk and refuses file added externally after connect")
            s.eq("externally added ekstern.md stays intact on disk",
                 fs_page.evaluate("window.__MOCK_FS__.files['ekstern.md'].text"), "# EXTERNAL CONTENT ON DISK")

            # Create new .md note directly in connected folder (genuinely new file)
            fs_page.locator("#new-note-name").fill("referat.md")
            fs_page.locator("#new-note-create-btn").click()
            fs_page.wait_for_function("() => Boolean(window.__MOCK_FS__.files['referat.md'])")
            s.chk("# referat" in fs_page.evaluate("window.__MOCK_FS__.files['referat.md'].text"),
                  "new note in connected Read/Write folder writes file to mock dirHandle")

            # Switch mock permission to read-only and refresh -> badge switches to Read-only, Save hidden
            fs_page.evaluate("() => { window.__MOCK_FS__.permission = 'denied'; }")
            fs_page.locator("#refresh-dir-btn").click()
            fs_page.wait_for_function("() => document.getElementById('perm-badge').textContent.trim() === 'Kun lesetilgang'")
            s.eq("read-only folder displays Read-only permission badge",
                 fs_page.locator("#perm-badge").inner_text().strip(), "Kun lesetilgang")
            s.chk(not fs_page.locator("#save-file-btn").is_visible(), "read-only folder hides Save to folder button")
            s.eq("connected folder flow causes zero page errors", fs_errors, [])
            fs_ctx.close()

            # 7c. Mutation 2 live control: mutated build WITHOUT conflict guard silently overwrites!
            m2_ctx = browser.new_context(viewport={"width": 1366, "height": 850})
            m2_page = m2_ctx.new_page()
            m2_page.add_init_script(MOCK_FS_INIT_SCRIPT)
            m2_page.goto(mut2_out.resolve().as_uri(), wait_until="load")
            m2_page.locator("#pick-dir-btn").click()
            m2_page.wait_for_selector('.file-btn[data-file-name="notat.md"]')
            m2_page.locator('.file-btn[data-file-name="notat.md"]').click()
            m2_page.locator("#file-editor").fill("# Stille overskriving i mutasjon")
            m2_page.evaluate("""() => {
              window.__MOCK_FS__.files["notat.md"].text = "# Ekstern endring som blir tapt";
              window.__MOCK_FS__.files["notat.md"].lastModified += 60000;
            }""")
            m2_page.locator("#save-file-btn").click()
            m2_page.wait_for_function("() => window.__MOCK_FS__.writeCount === 1")
            s.chk(
                not m2_page.locator("#conflict-banner").is_visible()
                and m2_page.evaluate("window.__MOCK_FS__.files['notat.md'].text") == "# Stille overskriving i mutasjon",
                "mutation 2 control: deleting conflict guard allows silent overwrite without showing #conflict-banner",
            )
            m2_ctx.close()

            # 7d. Fallback mode test (delete window.showDirectoryPicker — Firefox / Safari)
            fb_ctx = browser.new_context(viewport={"width": 1366, "height": 850}, accept_downloads=True)
            fb_page = fb_ctx.new_page()
            fb_errors: list[str] = []
            fb_page.on("pageerror", lambda e: fb_errors.append(str(e)))
            fb_page.add_init_script(
                "try { delete window.showDirectoryPicker; } catch (e) {} "
                "Object.defineProperty(window, 'showDirectoryPicker', { value: undefined, configurable: true });"
            )
            fb_page.goto(ARTEFACT.resolve().as_uri(), wait_until="load")
            s.chk(not fb_page.locator("#pick-dir-btn").is_visible(),
                  "fallback mode hides unsupported Connect folder button (zero broken buttons)")
            s.chk(fb_page.locator("#compat-notice").is_visible(),
                  "fallback mode shows clear compatibility notice")
            s.chk(fb_page.locator("#fallback-dir-btn").is_visible(),
                  "fallback mode enables #fallback-dir-btn")
            fb_sample = work / "fb-folder"
            fb_sample.mkdir(exist_ok=True)
            (fb_sample / "notis.md").write_text("# Reservemodus\n\nLest lokalt.", encoding="utf-8")
            fb_page.locator("#fallback-dir-input").set_input_files(str(fb_sample))
            fb_page.wait_for_selector('.file-btn[data-file-name="notis.md"]')
            s.chk("Reservemodus" in fb_page.locator("#mode-badge").inner_text(),
                  "fallback folder chooser switches mode badge to fallback mode")
            s.eq("fallback mode shows read-only + download permission badge",
                 fb_page.locator("#perm-badge").inner_text().strip(), "Kun lesing + last ned kopi")
            s.eq("fallback mode causes zero page errors", fb_errors, [])
            fb_ctx.close()

            # 7e. No-JS mode (Quick Look / scripting disabled)
            nojs_ctx = browser.new_context(java_script_enabled=False, viewport={"width": 1366, "height": 850})
            nojs_page = nojs_ctx.new_page()
            nojs_page.goto(ARTEFACT.resolve().as_uri(), wait_until="load")
            s.chk(nojs_page.locator(".nojs-note").is_visible(), "no-JS mode shows static fallback note")
            s.chk(not nojs_page.locator("#workspace-grid").is_visible(), "no-JS mode hides JS-only interactive workspace")
            s.chk(nojs_page.locator("#static-seed-view").is_visible(), "no-JS mode reveals pre-rendered seed files")
            s.eq("no-JS mode renders all 4 seed file cards", nojs_page.locator(".static-card").count(), 4)
            s.eq("no-JS mode renders all 5 CSV table rows", nojs_page.locator(".static-table tbody tr").count(), 5)
            s.eq("no-JS mode renders all 3 agreement cards", nojs_page.locator(".agree-card").count(), 3)
            s.chk(len(nojs_page.locator("body").inner_text().strip()) > 800, "no-JS body text stays rich and readable")
            nojs_ctx.close()

            # 7f. Mobile viewport (390x844)
            m_ctx = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
            m_page = m_ctx.new_page()
            m_page.goto(ARTEFACT.resolve().as_uri(), wait_until="load")
            s.chk(m_page.evaluate("document.scrollingElement.scrollWidth <= window.innerWidth + 2"),
                  "mobile 390px has zero horizontal overflow")
            m_ctx.close()

            # 7g. Hostile payload renders safely in live browser
            h_ctx = browser.new_context(viewport={"width": 1280, "height": 800})
            h_page = h_ctx.new_page()
            h_dialogs: list[str] = []
            h_errors: list[str] = []
            h_page.on("dialog", lambda d: (h_dialogs.append(d.message), d.dismiss()))
            h_page.on("pageerror", lambda e: h_errors.append(str(e)))
            h_page.goto(hostile_out.resolve().as_uri(), wait_until="load")
            s.eq("hostile build opens zero dialogs", h_dialogs, [])
            s.eq("hostile build causes zero page errors", h_errors, [])
            s.chk(hostile_str in h_page.locator("h1").inner_text(), "hostile title renders verbatim as inert text in <h1>")
            h_page.locator("#view-preview-btn").click()
            s.chk(hostile_str in h_page.locator("#md-preview").inner_text(), "hostile markdown preview renders verbatim inert text")
            h_page.locator('.file-btn[data-file-name="avvik-uttrekk.csv"]').click()
            s.chk(hostile_str in h_page.locator("#csv-table-wrap tbody").inner_text(), "hostile CSV cell renders verbatim inert text")
            h_ctx.close()
        finally:
            browser.close()

    return s.finish()


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="tun-folder-workspace-") as td:
        return run(pathlib.Path(td))


if __name__ == "__main__":
    raise SystemExit(main())
