#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Verification suite for tools/build_preview_card.py (1200x630 social / link preview cards).

Independently re-derives headline figures from shipped example sources, verifies 1200x630
SVG structure, XML well-formedness, zero external URLs or scripts, NB/EN localisation,
dark/light themes, hostile XML escaping, refusals, Playwright PNG rasterisation (skipped
only when TUN_NO_BROWSER=1), and four load-bearing mutation controls.

    python3 tests/test_preview_card.py
    TUN_NO_BROWSER=1 python3 tests/test_preview_card.py
    uv run --extra verify python tests/test_preview_card.py
"""
from __future__ import annotations

import csv
import json
import os
import pathlib
import re
import struct
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _harness  # noqa: E402
from _harness import PIN, ROOT, Suite, call_builder, call_mutated  # noqa: E402

TOOLS = ROOT / "tools"
BUILDER = "build_preview_card.py"
BUILDER_PATH = TOOLS / BUILDER

EX_DASH = ROOT / "examples" / "01-hello-dashboard" / "salg-dashboard.html"
EX_DASH_CSV = ROOT / "examples" / "01-hello-dashboard" / "salgsdata.csv"
EX_PAIRED = ROOT / "examples" / "02-paired-dashboard" / "dash.html"
EX_DASH_EN = ROOT / "examples" / "26-kpi-board" / "sick-leave.html"
EX_REG = ROOT / "examples" / "32-rows-register" / "register.html"
EX_REG_CSV = ROOT / "examples" / "32-rows-register" / "avvik.csv"
EX_CALC = ROOT / "examples" / "58-scenario-calculator" / "kalkulator.html"
EX_CALC_JSON = ROOT / "examples" / "58-scenario-calculator" / "modell.json"
EX_ROOM = ROOT / "examples" / "59-project-room" / "prosjektrom.html"
EX_ROOM_JSON = ROOT / "examples" / "59-project-room" / "prosjekt.json"
EX_SCORE = ROOT / "examples" / "39-scorecard" / "manedsrapport.html"
EX_PACK = ROOT / "examples" / "61-print-pack" / "ledelsespack.html"

SVG_NS = "{http://www.w3.org/2000/svg}"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
EXT_URL_RE = re.compile(r"https?://", re.IGNORECASE)


def parse_svg_and_audit(s: Suite, svg_text: str, label: str) -> ET.Element | None:
    """Verify XML well-formedness, 1200x630 dimensions, accessibility, and zero active/external content."""
    try:
        root = ET.fromstring(svg_text.encode("utf-8"))
    except ET.ParseError as exc:
        s.chk(False, f"{label}: SVG is well-formed XML", str(exc))
        return None

    s.chk(root.tag == f"{SVG_NS}svg", f"{label}: root element is <svg> in SVG namespace", root.tag)
    s.eq(f"{label}: viewBox is 0 0 1200 630", root.get("viewBox"), "0 0 1200 630")
    s.eq(f"{label}: width is 1200", root.get("width"), "1200")
    s.eq(f"{label}: height is 630", root.get("height"), "630")
    s.eq(f"{label}: role is img", root.get("role"), "img")
    s.chk(bool((root.get("aria-label") or "").strip()), f"{label}: carries non-empty aria-label")

    title_el = root.find(f"{SVG_NS}title")
    desc_el = root.find(f"{SVG_NS}desc")
    s.chk(title_el is not None and bool((title_el.text or "").strip()), f"{label}: carries <title>")
    s.chk(desc_el is not None and bool((desc_el.text or "").strip()), f"{label}: carries <desc>")

    # Zero scripts, zero embedded external images/foreignObject, zero event handlers
    bad_tags = [
        el.tag for el in root.iter()
        if el.tag.rsplit("}", 1)[-1].lower() in ("script", "image", "foreignobject", "iframe", "object")
    ]
    s.chk(not bad_tags, f"{label}: zero <script>/<image>/<foreignObject> elements", str(bad_tags))
    bad_attrs = [
        f"{k}={v!r}"
        for el in root.iter()
        for k, v in el.attrib.items()
        if k.rsplit("}", 1)[-1].lower().startswith("on")
    ]
    s.chk(not bad_attrs, f"{label}: zero inline event attributes", str(bad_attrs))

    # Zero external http:// or https:// references outside the required SVG xmlns URI
    stripped_ns = svg_text.replace("http://www.w3.org/2000/svg", "")
    ext_hits = EXT_URL_RE.findall(stripped_ns)
    s.chk(not ext_hits, f"{label}: zero external http(s):// URLs in SVG", str(ext_hits))

    # Required Origin Notice & PROVENANCE in XML comment
    s.chk("Artefact Exception v1.1" in svg_text, f"{label}: XML comment carries Artefact Exception v1.1")
    s.chk("PROVENANCE" in svg_text, f"{label}: XML comment carries PROVENANCE block")
    s.chk("Made with" in svg_text and "tun.community" in svg_text, f"{label}: XML comment preserves Origin Notice")
    return root


def all_svg_text(root: ET.Element) -> str:
    return " ".join(" ".join(el.itertext()) for el in root.iter() if el.tag == f"{SVG_NS}text")


def derive_sales_csv() -> tuple[int, int, int]:
    """Independently compute rounded Belop total, row count, and distinct Produkt count from salgsdata.csv."""
    text = EX_DASH_CSV.read_text(encoding="utf-8-sig")
    first_line = text.splitlines()[0]
    delim = ";" if first_line.count(";") > first_line.count(",") else ","
    rows = list(csv.DictReader(text.splitlines(), delimiter=delim))
    total = sum(_harness.num(r["Belop"]) for r in rows if r.get("Belop", "").strip())
    cats = {r["Produkt"].strip() for r in rows if r.get("Produkt", "").strip()}
    return int(round(total)), len(rows), len(cats)


def derive_register_csv() -> tuple[int, int]:
    """Independently count non-blank rows in avvik.csv and published <th> columns in register.html."""
    with EX_REG_CSV.open(newline="", encoding="utf-8-sig") as fh:
        reader = csv.reader(fh)
        next(reader)
        data_rows = [r for r in reader if any(c.strip() for c in r)]
    reg_html = EX_REG.read_text(encoding="utf-8")
    th_cols = re.findall(r'<th\s+scope="col"[^>]*>', reg_html)
    return len(data_rows), len(th_cols)


def derive_calculator_baseline() -> int:
    """Independently evaluate modell.json highlight output ('resultat') without calling the builder."""
    model = json.loads(EX_CALC_JSON.read_text(encoding="utf-8"))
    v = {inp["id"]: float(inp["default"]) for inp in model["inputs"]}
    brutto = v["antall"] * v["enhetspris"]
    netto = brutto * (1.0 - v["rabatt"] / 100.0)
    kost = v["faste_kostnader"] + v["antall"] * v["enhetskost"]
    return int(round(netto - kost))


def derive_project_room_counts() -> tuple[int, int, int, int]:
    """Independently compute (ms_done, ms_total, risk_open, dec_total) from prosjekt.json."""
    src = json.loads(EX_ROOM_JSON.read_text(encoding="utf-8"))
    ms = src["milestones"]
    ms_done = sum(1 for m in ms if m["status"] == "done")
    risk_open = sum(1 for r in src.get("risks", []) if r["status"] == "open")
    return ms_done, len(ms), risk_open, len(src["decisions"])


def fmt_nb_int(n: int) -> str:
    return f"{n:,}".replace(",", " ")


def fmt_en_int(n: int) -> str:
    return f"{n:,}"


def main() -> int:
    s = Suite()

    # 1. Source hygiene: Artefact Runtime header + acyclic dependency DAG (never imports tun).
    src_text = BUILDER_PATH.read_text(encoding="utf-8")
    head10 = "\n".join(src_text.splitlines()[:10])
    s.chk("Artefact Exception v1.1" in head10 and "Origin Notice is preserved" in head10,
          "build_preview_card.py carries the Artefact Runtime Exception v1.1 header")
    s.chk("SPDX-License-Identifier: AGPL-3.0-or-later" in head10,
          "build_preview_card.py carries AGPL SPDX line")
    s.chk(re.search(r"^\s*(?:import\s+tun\b|from\s+tun\s+import\b)", src_text, re.M) is None,
          "build_preview_card.py never imports tun (acyclic DAG)")
    s.chk("def to_number" not in src_text and "def die(" not in src_text,
          "build_preview_card.py reuses tun_core.to_number and tun_core.die")
    s.chk("KIND_LABELS" not in src_text and "tun_artefact.kind_label(" in src_text,
          "build_preview_card.py delegates kind labels to tun_artefact.kind_label (no duplicate KIND_LABELS)")

    with tempfile.TemporaryDirectory(prefix="tun-preview-card-") as raw_tmp:
        work = pathlib.Path(raw_tmp)

        # 2. Dashboard (bundled) + independent re-derivation from salgsdata.csv
        want_total, want_rows, want_cats = derive_sales_csv()
        dash_svg_path = work / "dash-dark.svg"
        res = call_builder(BUILDER, [str(EX_DASH), "--out", str(dash_svg_path), "--json"])
        s.chk(res.returncode == 0, "dashboard dark SVG builds cleanly", res.stderr[-300:])
        meta_json = json.loads(res.stdout) if res.returncode == 0 and res.stdout.strip() else {}
        s.eq("dashboard --json format", meta_json.get("format"), "svg")
        s.eq("dashboard --json dimensions", (meta_json.get("width"), meta_json.get("height")), (1200, 630))
        s.eq("dashboard --json kind", meta_json.get("kind"), "dashboard")
        s.eq("dashboard --json lang", meta_json.get("lang"), "nb")
        s.eq("dashboard --json headline matches independent CSV sum",
             meta_json.get("headline"), fmt_nb_int(want_total))
        dash_svg = dash_svg_path.read_text(encoding="utf-8")
        root = parse_svg_and_audit(s, dash_svg, "dashboard-dark")
        if root is not None:
            txt = all_svg_text(root)
            s.chk(fmt_nb_int(want_total) in txt, "dashboard SVG contains independently derived Belop total")
            s.chk("BELOP TOTALT" in txt, "dashboard SVG shows Norwegian metric label")
            s.chk(f"{want_rows} rader" in txt and f"{want_cats} kategorier" in txt,
                  "dashboard SVG subtitle carries exact row and category counts")
            s.chk("DASHBORD" in txt, "dashboard SVG carries Norwegian kind badge")
            s.chk("Kilde:" in txt and "Prosjekteier" in txt, "dashboard SVG footer carries provenance")
            s.chk("#0D1C2E" in dash_svg and "#132338" in dash_svg, "dark theme uses dark slate palette")

        # 3. Dashboard (paired ./data.js) matches bundled dashboard headline exactly
        paired_svg_path = work / "paired.svg"
        res_p = call_builder(BUILDER, [str(EX_PAIRED), "--out", str(paired_svg_path)])
        s.chk(res_p.returncode == 0, "paired dashboard SVG builds cleanly", res_p.stderr[-300:])
        if paired_svg_path.is_file():
            paired_root = parse_svg_and_audit(s, paired_svg_path.read_text(encoding="utf-8"), "paired-dashboard")
            if paired_root is not None:
                s.chk(fmt_nb_int(want_total) in all_svg_text(paired_root),
                      "paired dashboard card extracts same CSV sum from sibling data.js")

        # 4. English output & light theme + auto-detected English artefact
        dash_en_path = work / "dash-en-light.svg"
        res_en = call_builder(BUILDER, [
            str(EX_DASH), "--out", str(dash_en_path), "--lang", "en", "--theme", "light",
        ])
        s.chk(res_en.returncode == 0, "dashboard English light SVG builds cleanly", res_en.stderr[-300:])
        en_svg = dash_en_path.read_text(encoding="utf-8")
        en_root = parse_svg_and_audit(s, en_svg, "dashboard-en-light")
        if en_root is not None:
            en_txt = all_svg_text(en_root)
            s.chk(fmt_en_int(want_total) in en_txt, "English dashboard formats headline with comma grouping")
            s.chk("TOTAL BELOP" in en_txt and "DASHBOARD" in en_txt, "English chrome uses English labels")
            s.chk(f"{want_rows} rows" in en_txt and f"{want_cats} categories" in en_txt,
                  "English subtitle uses rows and categories")
            s.chk("Source:" in en_txt, "English footer uses 'Source:'")
            leaked_nb = [w for w in ("Kilde:", "DASHBORD", "rader", "kategorier", "BELOP TOTALT") if w in en_txt]
            s.chk(not leaked_nb, "English card leaks zero Norwegian chrome", str(leaked_nb))
            s.chk("#FAFBFC" in en_svg and "#FFFFFF" in en_svg, "light theme uses paper palette")

        en_auto_path = work / "sick-leave-auto.svg"
        res_auto = call_builder(BUILDER, [str(EX_DASH_EN), "--out", str(en_auto_path), "--json"])
        s.chk(res_auto.returncode == 0, "auto-detected English dashboard builds cleanly", res_auto.stderr[-300:])
        auto_meta = json.loads(res_auto.stdout) if res_auto.returncode == 0 else {}
        s.eq("auto-detected lang from <html lang='en'> is 'en'", auto_meta.get("lang"), "en")

        # 5. Register (independent re-derivation from avvik.csv)
        reg_rows, reg_cols = derive_register_csv()
        reg_svg_path = work / "register.svg"
        res_reg = call_builder(BUILDER, [str(EX_REG), "--out", str(reg_svg_path), "--json"])
        s.chk(res_reg.returncode == 0, "register SVG builds cleanly", res_reg.stderr[-300:])
        reg_meta = json.loads(res_reg.stdout) if res_reg.returncode == 0 else {}
        s.eq("register kind", reg_meta.get("kind"), "register")
        s.eq("register headline matches avvik.csv row count", reg_meta.get("headline"), f"{fmt_nb_int(reg_rows)} rader")
        s.chk(f"{reg_cols} kolonner" in reg_meta.get("subtitle", ""),
              "register subtitle reports exact column count", reg_meta.get("subtitle", ""))
        parse_svg_and_audit(s, reg_svg_path.read_text(encoding="utf-8"), "register")

        # 6. Scenario Calculator (independent re-derivation of highlight baseline from modell.json)
        want_res = derive_calculator_baseline()
        calc_svg_path = work / "calc.svg"
        res_calc = call_builder(BUILDER, [str(EX_CALC), "--out", str(calc_svg_path), "--json"])
        s.chk(res_calc.returncode == 0, "calculator SVG builds cleanly", res_calc.stderr[-300:])
        calc_meta = json.loads(res_calc.stdout) if res_calc.returncode == 0 else {}
        s.eq("calculator kind", calc_meta.get("kind"), "calculator")
        s.eq("calculator metric label picks highlight output", calc_meta.get("metric_label"), "Resultat")
        s.eq("calculator headline matches independently derived baseline",
             calc_meta.get("headline"), f"{fmt_nb_int(want_res)} kr")
        calc_root = parse_svg_and_audit(s, calc_svg_path.read_text(encoding="utf-8"), "calculator")
        if calc_root is not None:
            s.chk("SCENARIOKALKULATOR" in all_svg_text(calc_root), "calculator badge rendered")

        # 7. Project Room (independent re-derivation from prosjekt.json + partial markup tolerance)
        ms_done, ms_tot, r_open, dec_tot = derive_project_room_counts()
        room_svg_path = work / "room.svg"
        res_room = call_builder(BUILDER, [str(EX_ROOM), "--out", str(room_svg_path), "--json"])
        s.chk(res_room.returncode == 0, "project room SVG builds cleanly", res_room.stderr[-300:])
        room_meta = json.loads(res_room.stdout) if res_room.returncode == 0 else {}
        s.eq("project room kind", room_meta.get("kind"), "project_room")
        s.eq("project room headline matches milestone done/total", room_meta.get("headline"), f"{ms_done} / {ms_tot}")
        s.chk(f"{r_open} åpne risikoer" in room_meta.get("subtitle", "")
              and f"{dec_tot} beslutninger" in room_meta.get("subtitle", ""),
              "project room subtitle carries open risks and decisions summary", room_meta.get("subtitle", ""))
        parse_svg_and_audit(s, room_svg_path.read_text(encoding="utf-8"), "project-room")

        # Partial/unclosed Project Room markup must still parse without crashing
        partial_room = work / "partial-room.html"
        partial_room.write_text(
            '<!DOCTYPE html><html lang="nb"><head><title>Delvis rom</title></head><body>'
            '<!-- PROVENANCE\n  Source data: delvis.json\n  Built: 2026-10-24\n-->'
            '<nav class="room-nav"></nav><div id="ms-list">'
            '<article data-room-item="milestone" data-status="done">M1'
            '<article data-room-item="milestone" data-status="active">M2'
            '</div><div id="dec-list"><article data-room-item="decision">D1</div>'
            '<article data-room-item="risk" data-status="open">R1',
            encoding="utf-8",
        )
        partial_out = work / "partial-room.svg"
        res_part = call_builder(BUILDER, [str(partial_room), "--out", str(partial_out), "--json"])
        s.chk(res_part.returncode == 0, "partial/unclosed project room HTML parses without crash", res_part.stderr[-300:])
        part_meta = json.loads(res_part.stdout) if res_part.returncode == 0 else {}
        s.eq("partial project room fallback extracts 1 / 2 milestones", part_meta.get("headline"), "1 / 2")

        # 8. Scorecard (also verifies canonical 'Styringskort' badge from tun_artefact)
        sc_svg_path = work / "scorecard.svg"
        res_sc = call_builder(BUILDER, [str(EX_SCORE), "--out", str(sc_svg_path), "--json"])
        s.chk(res_sc.returncode == 0, "scorecard SVG builds cleanly", res_sc.stderr[-300:])
        sc_meta = json.loads(res_sc.stdout) if res_sc.returncode == 0 else {}
        s.eq("scorecard kind", sc_meta.get("kind"), "scorecard")
        s.eq("scorecard canonical NB kind_label", sc_meta.get("kind_label"), "Styringskort")
        s.eq("scorecard headline extracts first KPI with unit", sc_meta.get("headline"), "80 poeng")
        s.eq("scorecard metric_label extracts first KPI title", sc_meta.get("metric_label"), "Kundetilfredshet")
        sc_root = parse_svg_and_audit(s, sc_svg_path.read_text(encoding="utf-8"), "scorecard")
        if sc_root is not None:
            s.chk("STYRINGSKORT" in all_svg_text(sc_root), "scorecard SVG carries canonical STYRINGSKORT badge")

        # 8b. Print pack (examples/61-print-pack/ledelsespack.html — NB + EN + no-period fallback)
        pack_nb_path = work / "pack-nb.svg"
        res_pnb = call_builder(BUILDER, [str(EX_PACK), "--out", str(pack_nb_path), "--json"])
        s.chk(res_pnb.returncode == 0, "pack NB SVG builds cleanly", res_pnb.stderr[-300:])
        pnb_meta = json.loads(res_pnb.stdout) if res_pnb.returncode == 0 else {}
        s.eq("pack NB kind", pnb_meta.get("kind"), "pack")
        s.eq("pack NB kind_label", pnb_meta.get("kind_label"), "Ledelsespakke")
        s.eq("pack NB headline reports 5 A4 pages", pnb_meta.get("headline"), "5 A4-sider")
        s.eq("pack NB metric_label is Ledelsespakke", pnb_meta.get("metric_label"), "Ledelsespakke")
        s.eq("pack NB subtitle lists cover + 4 sheets + period",
             pnb_meta.get("subtitle"), "Forside + 4 ark · Q3 2026 (juli–september)")
        pnb_root = parse_svg_and_audit(s, pack_nb_path.read_text(encoding="utf-8"), "pack-nb")
        if pnb_root is not None:
            pnb_txt = all_svg_text(pnb_root)
            s.chk("LEDELSESPAKKE" in pnb_txt, "pack NB SVG carries canonical LEDELSESPAKKE badge")
            s.chk("5 A4-sider" in pnb_txt and "Forside + 4 ark" in pnb_txt,
                  "pack NB SVG renders pack page/sheet summary")
            s.chk("4 885 000" not in pnb_txt,
                  "pack NB SVG does not misrepresent entire pack with Sheet 2's single KPI")

        pack_en_path = work / "pack-en.svg"
        res_pen = call_builder(BUILDER, [str(EX_PACK), "--out", str(pack_en_path), "--lang", "en", "--json"])
        s.chk(res_pen.returncode == 0, "pack EN SVG builds cleanly", res_pen.stderr[-300:])
        pen_meta = json.loads(res_pen.stdout) if res_pen.returncode == 0 else {}
        s.eq("pack EN kind_label", pen_meta.get("kind_label"), "Briefing pack")
        s.eq("pack EN headline reports 5 A4 pages", pen_meta.get("headline"), "5 A4 pages")
        s.eq("pack EN metric_label is Briefing pack", pen_meta.get("metric_label"), "Briefing pack")
        s.eq("pack EN subtitle lists cover + 4 sheets + period",
             pen_meta.get("subtitle"), "Cover + 4 sheets · Q3 2026 (juli–september)")
        pen_root = parse_svg_and_audit(s, pack_en_path.read_text(encoding="utf-8"), "pack-en")
        if pen_root is not None:
            pen_txt = all_svg_text(pen_root)
            s.chk("BRIEFING PACK" in pen_txt and "5 A4 pages" in pen_txt and "Cover + 4 sheets" in pen_txt,
                  "pack EN SVG renders canonical English pack badge and summary")

        pack_no_period = work / "pack-no-period.html"
        pack_no_period.write_text(
            '<!DOCTYPE html><html lang="nb"><head><title>Kort pakke</title>'
            '<style>@page{size:A4;margin:0}</style></head><body>'
            '<!-- PROVENANCE\n  Source data: p.json\n  Built: 2026-10-24\n  Built by: tools/build_pack.py\n-->'
            '<article class="sheet cover"><h1>Kort pakke</h1></article>'
            '<article class="sheet brief"><h2>Ark 1</h2></article>'
            '<article class="sheet brief"><h2>Ark 2</h2></article></body></html>',
            encoding="utf-8",
        )
        pnp_out = work / "pack-no-period.svg"
        res_pnp = call_builder(BUILDER, [str(pack_no_period), "--out", str(pnp_out), "--json"])
        s.chk(res_pnp.returncode == 0, "pack without .period-badge builds cleanly", res_pnp.stderr[-300:])
        pnp_meta = json.loads(res_pnp.stdout) if res_pnp.returncode == 0 else {}
        s.eq("pack without period headline", pnp_meta.get("headline"), "3 A4-sider")
        s.eq("pack without period subtitle", pnp_meta.get("subtitle"), "Forside + 2 ark")

        # 9. Generic minimal Tún artefact fallback (never blank!)
        minimal_html = work / "minimal.html"
        minimal_html.write_text(
            '<!DOCTYPE html><html lang="nb"><head><title>Kort notat</title></head><body>'
            '<!-- PROVENANCE\n  Source data: syntetisk.csv\n  Built: 2026-10-24 10:00\n-->'
            '<p>Kun tekst.</p></body></html>',
            encoding="utf-8",
        )
        minimal_svg_path = work / "minimal.svg"
        res_min = call_builder(BUILDER, [str(minimal_html), "--out", str(minimal_svg_path), "--json"])
        s.chk(res_min.returncode == 0, "minimal generic Tún artefact builds cleanly", res_min.stderr[-300:])
        min_meta = json.loads(res_min.stdout) if res_min.returncode == 0 else {}
        s.chk(bool(min_meta.get("headline")) and bool(min_meta.get("metric_label")),
              "generic fallback headline and label are non-empty", str(min_meta))
        parse_svg_and_audit(s, minimal_svg_path.read_text(encoding="utf-8"), "minimal-generic")

        # 9b. Single-comma provenance counts (1000x regression: NEVER misparse "4,000" as 4.0!)
        prov_cases = [
            ("src-4000", "Source data: 4,000 rows aggregated from export.csv", "4 000 rader", "4,000 rows"),
            ("rows-1250", "Source data: s.csv\n  Rows: 1,250 rows", "1 250 rader", "1,250 rows"),
            ("rec-12345", "Source data: s.csv\n  Records: 12,345", "12 345", "12,345"),
            ("rec-4m", "Source data: s.csv\n  Records: 4,000,000 rows aggregated", "4 000 000 rader", "4,000,000 rows"),
            ("rec-dec-nb", "Source data: s.csv\n  Records: 12,5", "12,5", "12.5"),
        ]
        for case_id, prov_body, want_nb, want_en in prov_cases:
            c_html = work / f"prov-{case_id}.html"
            c_html.write_text(
                f'<!DOCTYPE html><html lang="nb"><head><title>Prov {case_id}</title></head><body>'
                f'<!-- PROVENANCE\n  {prov_body}\n  Built: 2026-10-24\n--></body></html>',
                encoding="utf-8",
            )
            r_nb = call_builder(BUILDER, [str(c_html), "--out", str(work / f"prov-{case_id}-nb.svg"), "--lang", "nb", "--json"])
            r_en = call_builder(BUILDER, [str(c_html), "--out", str(work / f"prov-{case_id}-en.svg"), "--lang", "en", "--json"])
            m_nb = json.loads(r_nb.stdout) if r_nb.returncode == 0 else {}
            m_en = json.loads(r_en.stdout) if r_en.returncode == 0 else {}
            s.eq(f"provenance {case_id} NB headline", m_nb.get("headline"), want_nb)
            s.eq(f"provenance {case_id} EN headline", m_en.get("headline"), want_en)

        # 10. Custom flags: --headline, --metric-label, --subtitle, --accent, --no-tun-hint
        custom_path = work / "custom.svg"
        res_cust = call_builder(BUILDER, [
            str(EX_DASH), "--out", str(custom_path),
            "--headline", "NOK 1 100 000",
            "--metric-label", "Kvartalsmål",
            "--subtitle", "Egendefinert undertittel for styremøtet",
            "--accent", "#6B3FA0",
            "--no-tun-hint",
        ])
        s.chk(res_cust.returncode == 0, "custom flag overrides build cleanly", res_cust.stderr[-300:])
        cust_svg = custom_path.read_text(encoding="utf-8")
        cust_root = parse_svg_and_audit(s, cust_svg, "custom-overrides")
        if cust_root is not None:
            cust_txt = all_svg_text(cust_root)
            s.chk("NOK 1 100 000" in cust_txt, "--headline override appears in SVG")
            s.chk("KVARTALSMÅL" in cust_txt, "--metric-label override appears in SVG")
            s.chk("Egendefinert undertittel for styremøtet" in cust_txt, "--subtitle override appears in SVG")
            s.chk("#6B3FA0" in cust_svg, "--accent hex applied to SVG")
            s.chk(">Tún<" not in cust_svg, "--no-tun-hint omits visible Tún wordmark")
            s.chk("Made with" in cust_svg and "tun.community" in cust_svg,
                  "--no-tun-hint preserves XML Origin Notice")

        # 11. SOURCE_DATE_EPOCH byte-for-byte determinism
        det_a = work / "det-a.svg"
        det_b = work / "det-b.svg"
        det_c = work / "det-c.svg"
        r_a = call_builder(BUILDER, [str(EX_DASH), "--out", str(det_a)], epoch=PIN)
        r_b = call_builder(BUILDER, [str(EX_DASH), "--out", str(det_b)], epoch=PIN)
        r_c = call_builder(BUILDER, [str(EX_DASH), "--out", str(det_c)], epoch="1792922400")
        s.chk(r_a.returncode == 0 and r_b.returncode == 0 and r_c.returncode == 0,
              "SOURCE_DATE_EPOCH builds succeed")
        s.chk(det_a.read_bytes() == det_b.read_bytes(),
              "same SOURCE_DATE_EPOCH produces byte-for-byte identical SVG")
        s.chk(det_a.read_bytes() != det_c.read_bytes(),
              "different SOURCE_DATE_EPOCH updates provenance Built stamp")

        # 12. Hostile XML & comment injection safety
        hostile_html = work / "hostile.html"
        hostile_payload = '<script>alert(1)</script> & "--->"'
        hostile_html.write_text(
            "<!DOCTYPE html><html lang=\"nb\"><head>"
            "<title>&lt;script&gt;alert(1)&lt;/script&gt; &amp; &quot;---&gt;&quot;</title>"
            "</head><body>"
            "<!-- PROVENANCE\n"
            "  Source data: &lt;script&gt;alert(1)&lt;/script&gt; &amp; &quot;- - -&gt;&quot;\n"
            "  Built: 2026-10-24\n"
            "  Requested by: Team &lt;A&gt;\n"
            "--></body></html>",
            encoding="utf-8",
        )
        hostile_svg_path = work / "hostile.svg"
        res_h = call_builder(BUILDER, [
            str(hostile_html), "--out", str(hostile_svg_path),
            "--headline", hostile_payload,
            "--subtitle", hostile_payload,
        ])
        s.chk(res_h.returncode == 0, "hostile XML/comment payload builds cleanly", res_h.stderr[-300:])
        hostile_svg = hostile_svg_path.read_text(encoding="utf-8")
        h_root = parse_svg_and_audit(s, hostile_svg, "hostile-input")
        if h_root is not None:
            s.chk("<script>" not in hostile_svg.lower(), "hostile SVG contains zero raw <script> tags")
            s.chk(hostile_payload in (h_root.find(f"{SVG_NS}title").text or ""),
                  "escaped hostile title survives round-trip as plain XML text")
            # Ensure XML comment block itself contains no double-hyphen sequence
            m_cmt = re.search(r"<!--(.*?)-->", hostile_svg, re.S)
            s.chk(m_cmt is not None and "--" not in m_cmt.group(1),
                  "XML comment body contains zero raw '--' sequences")

        # 12b. XML 1.0 illegal noncharacters (U+FFFE, U+FFFF) must be stripped before XML emit
        xml_bad_html = work / "xml-nonchars.html"
        xml_bad_html.write_text(
            '<!DOCTYPE html><html lang="nb"><head><title>Rapport\ufffe2026\uffff</title></head><body>'
            '<!-- PROVENANCE\n'
            '  Source data: kilde\ufffe.csv\uffff\n'
            '  Built: 2026-10-24\n'
            '--></body></html>',
            encoding="utf-8",
        )
        xml_bad_svg_path = work / "xml-nonchars.svg"
        res_xb = call_builder(BUILDER, [
            str(xml_bad_html), "--out", str(xml_bad_svg_path),
            "--headline", "KPI\ufffe123\uffff",
            "--subtitle", "Sub\ufffe\uffff",
        ])
        s.chk(res_xb.returncode == 0, "U+FFFE/U+FFFF payload builds cleanly", res_xb.stderr[-300:])
        xb_svg = xml_bad_svg_path.read_text(encoding="utf-8")
        xb_root = parse_svg_and_audit(s, xb_svg, "xml-nonchars")
        s.chk("\ufffe" not in xb_svg and "\uffff" not in xb_svg,
              "U+FFFE and U+FFFF are stripped from emitted SVG")
        if xb_root is not None:
            s.chk("KPI123" in all_svg_text(xb_root), "cleaned headline survives U+FFFE/U+FFFF stripping")

        # 12c. 350-digit integer ("9" * 350) in provenance, KPI, and dashboard payload must never OverflowError
        huge_int = "9" * 350
        huge_prov_html = work / "huge-prov.html"
        huge_prov_html.write_text(
            f'<!DOCTYPE html><html lang="nb"><head><title>Stor prov</title></head><body>'
            f'<!-- PROVENANCE\n  Source data: {huge_int} rows\n  Records: {huge_int}\n  Built: 2026-10-24\n-->'
            f'</body></html>',
            encoding="utf-8",
        )
        r_hp = call_builder(BUILDER, [str(huge_prov_html), "--out", str(work / "huge-prov.svg")])
        s.chk(r_hp.returncode == 0 and "OverflowError" not in r_hp.stderr,
              "350-digit integer in provenance builds without OverflowError", r_hp.stderr[-300:])
        if r_hp.returncode == 0:
            parse_svg_and_audit(s, (work / "huge-prov.svg").read_text(encoding="utf-8"), "huge-prov")

        huge_kpi_html = work / "huge-kpi.html"
        huge_kpi_html.write_text(
            f'<!DOCTYPE html><html lang="nb"><head><title>Stor KPI</title></head><body>'
            f'<!-- PROVENANCE\n  Source data: kpi.json\n  Built: 2026-10-24\n-->'
            f'<nav class="room-nav"></nav><div id="ms-list"></div><div id="dec-list"></div>'
            f'<div class="kpis"><div class="kpi" data-kpi="milestones"><span class="label">Mål</span>'
            f'<span class="value" id="kpi-milestones">1 / 2</span></div>'
            f'<div class="kpi" data-kpi="risks"><span class="value" id="kpi-risks">{huge_int}</span></div></div>'
            f'</body></html>',
            encoding="utf-8",
        )
        r_hk = call_builder(BUILDER, [str(huge_kpi_html), "--out", str(work / "huge-kpi.svg")])
        s.chk(r_hk.returncode == 0 and "OverflowError" not in r_hk.stderr,
              "350-digit integer in KPI markup builds without OverflowError", r_hk.stderr[-300:])
        if r_hk.returncode == 0:
            parse_svg_and_audit(s, (work / "huge-kpi.svg").read_text(encoding="utf-8"), "huge-kpi")

        huge_dash_html = work / "huge-dash.html"
        huge_dash_html.write_text(
            '<!DOCTYPE html><html lang="nb"><head><title>Stor dash</title></head><body>'
            '<!-- PROVENANCE\n  Source data: big.csv\n  Built: 2026-10-24\n-->'
            '<div id="controls"></div><div id="chart1"></div><script>\n'
            'const META = {\n  dimension: "Produkt",\n  measure: "Belop",\n  filters: ["Produkt"]\n};\n'
            f'window.DASHBOARD_DATA = [{{"Produkt": "A", "Belop": {huge_int}}}, {{"Produkt": "B", "Belop": "{huge_int}"}}];\n'
            '</script></body></html>',
            encoding="utf-8",
        )
        r_hd = call_builder(BUILDER, [str(huge_dash_html), "--out", str(work / "huge-dash.svg")])
        s.chk(r_hd.returncode == 0 and "OverflowError" not in r_hd.stderr,
              "350-digit integer in dashboard payload builds without OverflowError", r_hd.stderr[-300:])
        if r_hd.returncode == 0:
            parse_svg_and_audit(s, (work / "huge-dash.svg").read_text(encoding="utf-8"), "huge-dash")

        # 13. Refusal tests (every refusal must exit 2 via tun_core.die)
        missing_path = work / "does-not-exist.html"
        r_miss = call_builder(BUILDER, [str(missing_path), "--out", str(work / "r1.svg")])
        s.eq("missing artefact refused with exit 2", r_miss.returncode, 2)

        r_dir = call_builder(BUILDER, [str(work), "--out", str(work / "r2.svg")])
        s.eq("directory input refused with exit 2", r_dir.returncode, 2)

        bin_file = work / "binary.html"
        bin_file.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\xff\xfe")
        r_bin = call_builder(BUILDER, [str(bin_file), "--out", str(work / "r3.svg")])
        s.eq("binary file refused with exit 2", r_bin.returncode, 2)

        bad_utf8 = work / "bad-utf8.html"
        bad_utf8.write_bytes(b"<!DOCTYPE html><html><title>\xff\xfe</title></html>")
        r_utf = call_builder(BUILDER, [str(bad_utf8), "--out", str(work / "r4.svg")])
        s.eq("non-UTF-8 file refused with exit 2", r_utf.returncode, 2)

        bare_html = work / "bare.html"
        bare_html.write_text("<!DOCTYPE html><html><head><title>Plain</title></head><body>Hi</body></html>", encoding="utf-8")
        r_bare = call_builder(BUILDER, [str(bare_html), "--out", str(work / "r5.svg")])
        s.eq("bare non-Tún HTML refused with exit 2", r_bare.returncode, 2)

        for bad_acc in ("red", "#fff", "#2F5D9E;fill:url(http://evil.invalid)", "rgb(1,2,3)"):
            r_acc = call_builder(BUILDER, [str(EX_DASH), "--out", str(work / "r6.svg"), "--accent", bad_acc])
            s.eq(f"invalid --accent {bad_acc!r} refused with exit 2", r_acc.returncode, 2)

        for bad_ext in ("card.jpg", "card.pdf", "card"):
            r_ext = call_builder(BUILDER, [str(EX_DASH), "--out", str(work / bad_ext)])
            s.eq(f"unsupported output extension {bad_ext!r} refused with exit 2", r_ext.returncode, 2)

        # --out pointing to an existing directory (bare or ending in .svg) or unwritable parent exits 2 cleanly
        out_dir_svg = work / "existing-dir.svg"
        out_dir_svg.mkdir()
        for lbl, out_bad in (("existing directory", work), ("existing .svg directory", out_dir_svg)):
            r_od = call_builder(BUILDER, [str(EX_DASH), "--out", str(out_bad)])
            s.eq(f"--out {lbl} refused with exit 2", r_od.returncode, 2)
            s.chk("Traceback" not in r_od.stderr, f"--out {lbl} prints clean error without traceback", r_od.stderr[-200:])

        parent_blocker = work / "file-not-dir"
        parent_blocker.write_text("x", encoding="utf-8")
        r_ose = call_builder(BUILDER, [str(EX_DASH), "--out", str(parent_blocker / "card.svg")])
        s.eq("--out under non-directory parent refused with exit 2", r_ose.returncode, 2)
        s.chk("Traceback" not in r_ose.stderr, "--out OSError prints clean error without traceback", r_ose.stderr[-200:])

        # Missing Playwright must fail loudly with exit 2 and install hint (never write SVG to .png)
        shim_dir = work / "no_pw_shim"
        shim_dir.mkdir()
        (shim_dir / "playwright.py").write_text('raise ImportError("simulated missing playwright")\n', encoding="utf-8")
        no_pw_png = work / "should-not-exist.png"
        env_no_pw = dict(os.environ)
        env_no_pw["PYTHONPATH"] = str(shim_dir) + (os.pathsep + env_no_pw["PYTHONPATH"] if env_no_pw.get("PYTHONPATH") else "")
        proc_no_pw = subprocess.run(
            [sys.executable, str(BUILDER_PATH), str(EX_DASH), "--out", str(no_pw_png)],
            capture_output=True, text=True, env=env_no_pw,
        )
        s.eq("missing Playwright for .png exits 2", proc_no_pw.returncode, 2)
        s.chk("uv sync --extra verify" in proc_no_pw.stderr,
              "missing Playwright prints exact install hint", proc_no_pw.stderr[-200:])
        s.chk(not no_pw_png.exists(), "missing Playwright does not leave a bogus .png file behind")

        # 14. Four load-bearing mutation controls via _harness.call_mutated
        # M1: Deleting strict --accent regex check must allow an injection string through.
        r_m1 = call_mutated(
            BUILDER,
            [('if not _HEX_COLOR_RE.fullmatch(val):', 'if False:')],
            [str(EX_DASH), "--out", str(work / "m1.svg"), "--accent", "#2F5D9E;bad"],
        )
        s.chk(r_m1.returncode == 0, "mutation 1: disabling --accent validation allows invalid accent (refusal test is load-bearing)")

        # M2: Deleting XML comment hyphen sanitization must break XML parsing on "---" input.
        m2_bad_html = work / "bad---name.html"
        m2_bad_html.write_text(
            '<!DOCTYPE html><html lang="nb"><head><title>X</title></head><body>'
            '<!-- PROVENANCE\n  Source data: a\n  Built: 2026-10-24\n--></body></html>',
            encoding="utf-8",
        )
        m2_clean_svg = work / "m2-clean.svg"
        r_m2_ok = call_builder(BUILDER, [str(m2_bad_html), "--out", str(m2_clean_svg)])
        s.chk(r_m2_ok.returncode == 0 and ET.fromstring(m2_clean_svg.read_bytes()) is not None,
              "unmutated builder produces valid XML even for '---' filename")
        m2_bad_svg = work / "m2-bad.svg"
        r_m2b = call_mutated(
            BUILDER,
            [('text = _HYPHEN_RUN_RE.sub(lambda m: " ".join("-" * len(m.group(0))), text)', 'pass')],
            [str(m2_bad_html), "--out", str(m2_bad_svg)],
        )
        m2_broken = False
        if r_m2b.returncode == 0 and m2_bad_svg.is_file():
            try:
                ET.fromstring(m2_bad_svg.read_bytes())
            except ET.ParseError:
                m2_broken = True
        s.chk(m2_broken, "mutation 2: disabling comment '--' sanitization makes '---' artefact fail ET.fromstring")

        # M3: Deleting kind == "unknown" refusal must accept bare non-Tún HTML.
        r_m3 = call_mutated(
            BUILDER,
            [('if kind == "unknown":', 'if False:')],
            [str(bare_html), "--out", str(work / "m3.svg")],
        )
        s.chk(r_m3.returncode == 0, "mutation 3: disabling unknown-artefact gate accepts bare HTML (gate is load-bearing)")

        # M4: Breaking dashboard sum accumulation must break independent CSV total match.
        m4_svg_path = work / "m4.svg"
        r_m4 = call_mutated(
            BUILDER,
            [('total += float(num)', 'total = float(num)')],
            [str(EX_DASH), "--out", str(m4_svg_path), "--json"],
        )
        m4_meta = json.loads(r_m4.stdout) if r_m4.returncode == 0 and r_m4.stdout.strip() else {}
        s.chk(m4_meta.get("headline") != fmt_nb_int(want_total),
              "mutation 4: corrupting sum accumulation diverges from independent CSV total",
              str(m4_meta.get("headline")))

        # 15. Optional Playwright PNG rasterisation (skipped cleanly under TUN_NO_BROWSER=1)
        if os.environ.get("TUN_NO_BROWSER") != "1" and _harness.has_playwright():
            for theme in ("dark", "light"):
                png_path = work / f"card-{theme}.png"
                r_png = call_builder(BUILDER, [
                    str(EX_DASH), "--theme", theme, "--out", str(png_path), "--json",
                ])
                s.chk(r_png.returncode == 0, f"Playwright PNG ({theme}) builds cleanly", r_png.stderr[-300:])
                if png_path.is_file():
                    raw_png = png_path.read_bytes()
                    s.chk(raw_png.startswith(PNG_MAGIC), f"Playwright PNG ({theme}) starts with valid PNG magic bytes")
                    ihdr_w, ihdr_h = struct.unpack(">II", raw_png[16:24])
                    s.eq(f"Playwright PNG ({theme}) IHDR dimensions are 1200x630", (ihdr_w, ihdr_h), (1200, 630))
                    s.chk(len(raw_png) > 10_000, f"Playwright PNG ({theme}) is non-trivial rendered image", str(len(raw_png)))
            dark_bytes = (work / "card-dark.png").read_bytes()
            light_bytes = (work / "card-light.png").read_bytes()
            s.chk(dark_bytes != light_bytes, "dark and light rendered PNGs are visually distinct")
        else:
            print("  (skipping Playwright PNG sub-test: TUN_NO_BROWSER=1 or Playwright unavailable)")

    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
