#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Verification suite for tools/export_pptx.py and build_slide_deck.py --pptx.

Stdlib only. Validates real shipped decks, synthetic edge cases, hostile XML inputs,
OOXML package integrity (Content_Types, .rels resolution, 16:9 geometry, zero overlaps,
native tables, bullets, notes, provenance), determinism under SOURCE_DATE_EPOCH,
actionable refusals, and four mutation controls.
"""
from __future__ import annotations

import pathlib
import posixpath
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from typing import Any

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _harness  # noqa: E402
from _harness import PIN, ROOT, Suite, call_builder, call_mutated  # noqa: E402

import export_pptx  # noqa: E402

MAALEBANDET = ROOT / "examples" / "18-portable-slide-deck" / "maalebandet.html"
DETAIL_OVERLAY = ROOT / "examples" / "21-slide-deck-detail-overlay" / "detail-overlay-pattern.html"
TUN_PITCH = ROOT / "examples" / "19-tun-pitch" / "tun-pitch.html"
DASHBOARD_HTML = ROOT / "examples" / "01-hello-dashboard" / "salg-dashboard.html"

NS_A = export_pptx.NS_A
NS_P = export_pptx.NS_P
NS_R = export_pptx.NS_R
NS_CT = export_pptx.NS_CT
NS_REL = export_pptx.NS_REL
NS_DC = export_pptx.NS_DC
NS_DCTERMS = export_pptx.NS_DCTERMS
NS_EP = export_pptx.NS_EP

REQUIRED_PARTS = (
    "[Content_Types].xml",
    "_rels/.rels",
    "docProps/core.xml",
    "docProps/app.xml",
    "ppt/presentation.xml",
    "ppt/_rels/presentation.xml.rels",
    "ppt/theme/theme1.xml",
    "ppt/slideMasters/slideMaster1.xml",
    "ppt/slideMasters/_rels/slideMaster1.xml.rels",
    "ppt/slideLayouts/slideLayout1.xml",
    "ppt/slideLayouts/_rels/slideLayout1.xml.rels",
    "ppt/notesMasters/notesMaster1.xml",
    "ppt/notesMasters/_rels/notesMaster1.xml.rels",
)


def _all_text_runs(root: ET.Element) -> list[str]:
    return [el.text or "" for el in root.iter(f"{{{NS_A}}}t")]


def validate_pptx(pptx_path: pathlib.Path, *, expected_slides: int | None = None) -> tuple[list[str], dict[str, Any]]:
    """Deep OOXML audit of a `.pptx` archive; returns `(errors, details)`."""
    errors: list[str] = []
    info: dict[str, Any] = {
        "slide_count": 0,
        "slides_text": [],
        "notes_text": [],
        "slide_bgs": [],
        "tables": [],
        "bullets_per_slide": [],
        "langs": set(),
        "title": "",
        "creator": "",
        "created": "",
        "zip_times": set(),
    }

    if not pptx_path.is_file() or pptx_path.stat().st_size == 0:
        return [f"missing or empty pptx: {pptx_path}"], info

    try:
        zf = zipfile.ZipFile(pptx_path, "r")
    except zipfile.BadZipFile as exc:
        return [f"invalid zip archive: {exc}"], info

    with zf:
        bad_member = zf.testzip()
        if bad_member is not None:
            errors.append(f"corrupt zip member: {bad_member}")

        names = set(zf.namelist())
        for zi in zf.infolist():
            info["zip_times"].add(zi.date_time)

        for req in REQUIRED_PARTS:
            if req not in names:
                errors.append(f"missing required part: {req}")

        # Parse EVERY XML file in the package
        parsed: dict[str, ET.Element] = {}
        for name in sorted(names):
            raw = zf.read(name)
            try:
                parsed[name] = ET.fromstring(raw)
            except ET.ParseError as exc:
                errors.append(f"malformed XML in {name}: {exc}")

        if errors:
            return errors, info

        # Resolve EVERY relationship Target in EVERY *.rels file
        for rel_path in sorted(n for n in names if n.endswith(".rels")):
            rel_root = parsed[rel_path]
            owner_dir = posixpath.dirname(posixpath.dirname(rel_path)) if "/_rels/" in rel_path else ""
            seen_rids: set[str] = set()
            for rel in rel_root.findall(f"{{{NS_REL}}}Relationship"):
                rid = rel.attrib.get("Id", "")
                target = rel.attrib.get("Target", "")
                if not rid or rid in seen_rids:
                    errors.append(f"{rel_path}: duplicate or empty relationship Id {rid!r}")
                seen_rids.add(rid)
                if rel.attrib.get("TargetMode") == "External":
                    continue
                if target.startswith("/"):
                    resolved = target.lstrip("/")
                else:
                    resolved = posixpath.normpath(posixpath.join(owner_dir, target))
                if resolved not in names:
                    errors.append(f"{rel_path}: dangling Target {target!r} -> {resolved!r}")

        # Verify [Content_Types].xml overrides
        ct_root = parsed["[Content_Types].xml"]
        overrides = {
            ov.attrib.get("PartName", ""): ov.attrib.get("ContentType", "")
            for ov in ct_root.findall(f"{{{NS_CT}}}Override")
        }
        expected_ct = {
            "/ppt/presentation.xml": export_pptx.CT_PRES,
            "/ppt/slideMasters/slideMaster1.xml": export_pptx.CT_SLIDE_MASTER,
            "/ppt/slideLayouts/slideLayout1.xml": export_pptx.CT_SLIDE_LAYOUT,
            "/ppt/notesMasters/notesMaster1.xml": export_pptx.CT_NOTES_MASTER,
            "/ppt/theme/theme1.xml": export_pptx.CT_THEME,
            "/docProps/core.xml": export_pptx.CT_CORE_PROPS,
            "/docProps/app.xml": export_pptx.CT_EXT_PROPS,
        }
        for part, want_ct in expected_ct.items():
            if overrides.get(part) != want_ct:
                errors.append(f"[Content_Types].xml: {part} has {overrides.get(part)!r}, want {want_ct!r}")

        # Verify presentation.xml dimensions and slide list
        pres_root = parsed["ppt/presentation.xml"]
        sld_sz = pres_root.find(f"{{{NS_P}}}sldSz")
        if sld_sz is None or sld_sz.attrib.get("cx") != "12192000" or sld_sz.attrib.get("cy") != "6858000":
            errors.append(f"presentation.xml: expected 16:9 sldSz 12192000x6858000, got {sld_sz.attrib if sld_sz is not None else None}")
        notes_sz = pres_root.find(f"{{{NS_P}}}notesSz")
        if notes_sz is None or notes_sz.attrib.get("cx") != "6858000" or notes_sz.attrib.get("cy") != "9144000":
            errors.append("presentation.xml: missing or wrong notesSz")

        sld_ids = pres_root.findall(f"{{{NS_P}}}sldIdLst/{{{NS_P}}}sldId")
        n_slides = len(sld_ids)
        info["slide_count"] = n_slides
        if expected_slides is not None and n_slides != expected_slides:
            errors.append(f"slide count mismatch: got {n_slides}, want {expected_slides}")

        # Verify core.xml & app.xml metadata
        core_root = parsed["docProps/core.xml"]
        title_el = core_root.find(f"{{{NS_DC}}}title")
        creator_el = core_root.find(f"{{{NS_DC}}}creator")
        created_el = core_root.find(f"{{{NS_DCTERMS}}}created")
        info["title"] = (title_el.text or "") if title_el is not None else ""
        info["creator"] = (creator_el.text or "") if creator_el is not None else ""
        info["created"] = (created_el.text or "") if created_el is not None else ""
        if info["creator"] != export_pptx.CREATOR:
            errors.append(f"core.xml creator mismatch: {info['creator']!r}")

        app_root = parsed["docProps/app.xml"]
        expected_app_order = [
            "PresentationFormat",
            "Slides",
            "Notes",
            "HiddenSlides",
            "ScaleCrop",
            "LinksUpToDate",
            "SharedDoc",
            "HyperlinksChanged",
            "Application",
            "AppVersion",
        ]
        got_app_order = [ch.tag.rsplit("}", 1)[-1] for ch in app_root]
        if got_app_order != expected_app_order:
            errors.append(
                f"app.xml child order violates CT_Properties sequence: got {got_app_order}, want {expected_app_order}"
            )
        app_slides = app_root.find(f"{{{NS_EP}}}Slides")
        app_fmt = app_root.find(f"{{{NS_EP}}}PresentationFormat")
        if app_slides is None or app_slides.text != str(n_slides):
            errors.append(f"app.xml Slides mismatch: got {app_slides.text if app_slides is not None else None!r}, want {n_slides}")
        if app_fmt is None or app_fmt.text != "Widescreen":
            errors.append("app.xml PresentationFormat is not Widescreen")

        # Inspect every slide and notesSlide
        for i in range(1, n_slides + 1):
            sp = f"ppt/slides/slide{i}.xml"
            np = f"ppt/notesSlides/notesSlide{i}.xml"
            if sp not in names:
                errors.append(f"missing {sp}")
                continue
            if np not in names:
                errors.append(f"missing {np}")
                continue
            if overrides.get(f"/{sp}") != export_pptx.CT_SLIDE:
                errors.append(f"[Content_Types].xml missing slide Override for /{sp}")
            if overrides.get(f"/{np}") != export_pptx.CT_NOTES_SLIDE:
                errors.append(f"[Content_Types].xml missing notesSlide Override for /{np}")

            s_root = parsed[sp]
            bg_clr = s_root.find(f"{{{NS_P}}}cSld/{{{NS_P}}}bg/{{{NS_P}}}bgPr/{{{NS_A}}}solidFill/{{{NS_A}}}srgbClr")
            if bg_clr is None or not bg_clr.attrib.get("val"):
                errors.append(f"{sp}: missing explicit solid background fill")
                info["slide_bgs"].append("")
            else:
                info["slide_bgs"].append(bg_clr.attrib["val"].upper())

            # Collect text, bullets, languages, tables, shape IDs, and check non-overlapping EMU boxes
            runs = _all_text_runs(s_root)
            joined_slide = "\n".join(runs)
            info["slides_text"].append(joined_slide)
            if export_pptx.ORIGIN_NOTICE not in joined_slide:
                errors.append(f"{sp}: missing Origin Notice {export_pptx.ORIGIN_NOTICE!r}")

            for rpr in s_root.iter(f"{{{NS_A}}}rPr"):
                if "lang" in rpr.attrib:
                    info["langs"].add(rpr.attrib["lang"])

            bullets = [b.attrib.get("char", "") for b in s_root.iter(f"{{{NS_A}}}buChar")]
            info["bullets_per_slide"].append(bullets)

            slide_tables: list[dict[str, Any]] = []
            for tbl in s_root.iter(f"{{{NS_A}}}tbl"):
                grid_cols = tbl.findall(f"{{{NS_A}}}tblGrid/{{{NS_A}}}gridCol")
                trs = tbl.findall(f"{{{NS_A}}}tr")
                tbl_pr = tbl.find(f"{{{NS_A}}}tblPr")
                grid_cells: list[list[str]] = []
                for tr in trs:
                    tcs = tr.findall(f"{{{NS_A}}}tc")
                    if len(tcs) != len(grid_cols):
                        errors.append(f"{sp}: table row has {len(tcs)} cells vs {len(grid_cols)} gridCols")
                    grid_cells.append(["\n".join(_all_text_runs(tc)) for tc in tcs])
                slide_tables.append({
                    "rows": len(trs),
                    "cols": len(grid_cols),
                    "firstRow": tbl_pr.attrib.get("firstRow") if tbl_pr is not None else "",
                    "cells": grid_cells,
                })
            info["tables"].append(slide_tables)

            sp_tree = s_root.find(f"{{{NS_P}}}cSld/{{{NS_P}}}spTree")
            if sp_tree is None:
                errors.append(f"{sp}: missing spTree")
                continue
            boxes: list[tuple[str, int, int, int, int]] = []
            seen_ids: set[int] = set()
            for child in sp_tree:
                tag = child.tag.rsplit("}", 1)[-1]
                if tag not in ("sp", "graphicFrame"):
                    continue
                cnv = child.find(f".//{{{NS_P}}}cNvPr")
                if cnv is None:
                    errors.append(f"{sp}: shape missing cNvPr")
                    continue
                sid = int(cnv.attrib["id"])
                if sid in seen_ids or sid < 2:
                    errors.append(f"{sp}: invalid or duplicate shape id {sid}")
                seen_ids.add(sid)
                xfrm = child.find(f"{{{NS_P}}}spPr/{{{NS_A}}}xfrm") if tag == "sp" else child.find(f"{{{NS_P}}}xfrm")
                if xfrm is None:
                    errors.append(f"{sp}: shape {sid} missing xfrm")
                    continue
                off = xfrm.find(f"{{{NS_A}}}off")
                ext = xfrm.find(f"{{{NS_A}}}ext")
                assert off is not None and ext is not None
                x, y = int(off.attrib["x"]), int(off.attrib["y"])
                cx, cy = int(ext.attrib["cx"]), int(ext.attrib["cy"])
                if x < 0 or y < 0 or cx <= 0 or cy <= 0 or x + cx > export_pptx.SLIDE_W or y + cy > export_pptx.SLIDE_H:
                    errors.append(f"{sp}: shape {cnv.attrib.get('name')!r} out of 16:9 bounds ({x},{y},{cx},{cy})")
                if tag == "graphicFrame":
                    tbl_el = child.find(f".//{{{NS_A}}}tbl")
                    if tbl_el is not None:
                        tr_heights = [int(tr.attrib.get("h", "0")) for tr in tbl_el.findall(f"{{{NS_A}}}tr")]
                        if any(h <= 0 for h in tr_heights):
                            errors.append(f"{sp}: table {cnv.attrib.get('name')!r} has non-positive tr/@h")
                        if sum(tr_heights) > cy:
                            errors.append(
                                f"{sp}: table {cnv.attrib.get('name')!r} sum(tr/@h)={sum(tr_heights)} > frame_cy={cy}"
                            )
                boxes.append((cnv.attrib.get("name", str(sid)), x, y, x + cx, y + cy))

            for idx_a, a in enumerate(boxes):
                for b in boxes[idx_a + 1:]:
                    if a[1] < b[3] and b[1] < a[3] and a[2] < b[4] and b[2] < a[4]:
                        errors.append(f"{sp}: overlapping shapes {a[0]!r} and {b[0]!r}")

            n_root = parsed[np]
            info["notes_text"].append("\n".join(_all_text_runs(n_root)))

    return errors, info


SYNTHETIC_HTML = """<!DOCTYPE html>
<html lang="nb">
<head>
<meta charset="utf-8">
<title>Syntetisk testdekk — æøåÆØÅ</title>
<!--
  Syntetisk testdekk
  PROVENANCE
    Source data : Syntetiske tall — &lt;script&gt;alert(1)&lt;/script&gt;
    Extracted   : 2026-10-24 10:00 UTC
    Built       : 2026-10-24 10:00 UTC
    Requested by: Kvalitetsteamet
    Made with   : Tún — tun.community
-->
</head>
<body>
<main>
  <section class="slide dark" data-sec="Oversikt" data-notes="Notat fra data-notes på lysbilde 1">
    <div class="eyebrow">Kvartalsstatus · Q4</div>
    <h1>Fremdrift &amp; sikkerhet — æøåÆØÅ</h1>
    <p>Verdi med spesialtegn: A &amp; B &lt; "C" 'D' og &lt;script&gt;alert(1)&lt;/script&gt;.</p>
    <p>Kontrolltegn strippes:\x00\x0btrygt.</p>
    <aside class="notes">Tilleggsnotat fra aside med &lt;script&gt;alert(1)&lt;/script&gt;.</aside>
  </section>

  <section class="slide" data-sec="Nøkkeltall">
    <div class="kicker">Måling &amp; tabell</div>
    <h2>Resultater per region</h2>
    <ul>
      <li>Nord økte med 18 % — æøå</li>
      <li>Sør testet A &amp; B &lt; "C" 'D'</li>
    </ul>
    <div class="grid">
      <div class="card"><strong>94,2 %</strong><span>Oppetid i Q4</span></div>
      <div class="kpi"><strong>1 240</strong><span>Fullførte saker</span></div>
      <div class="metric"><strong>0</strong><span>Kritiske avvik</span></div>
    </div>
    <table>
      <thead>
        <tr><th>Region</th><th>Omsetning</th><th>Kommentar</th></tr>
      </thead>
      <tbody>
        <tr><td>Østlandet</td><td>420 MNOK</td><td>A &amp; B &lt; "C" 'D'</td></tr>
        <tr><td>Vestlandet</td><td>315 MNOK</td><td>&lt;script&gt;alert(1)&lt;/script&gt;</td></tr>
      </tbody>
    </table>
    <div class="notes">Talernotat fra div.notes med æøåÆØÅ.</div>
    <dialog>Detaljtekst fra dialog-elementet.</dialog>
  </section>
</main>
<script>window.__ignored = "DO_NOT_APPEAR_ON_SLIDE";</script>
</body>
</html>
"""


def run(work: pathlib.Path) -> int:
    s = Suite()

    print("1. build_slide_deck.py (--lang nb, --lang en, --pptx, byte-identical HTML)")
    nb_plain = work / "starter-nb-plain.html"
    nb_with = work / "starter-nb.html"
    nb_pptx = work / "starter-nb.pptx"
    en_html = work / "starter-en.html"
    en_pptx = work / "starter-en.pptx"

    r1 = call_builder("build_slide_deck.py", ["--out", str(nb_plain)])
    r2 = call_builder("build_slide_deck.py", ["--out", str(nb_with), "--pptx", str(nb_pptx)])
    r3 = call_builder("build_slide_deck.py", ["--out", str(en_html), "--lang", "en", "--pptx", str(en_pptx)])
    s.chk(r1.returncode == 0 and r2.returncode == 0 and r3.returncode == 0,
          "build_slide_deck.py succeeds with and without --pptx", r2.stderr or r3.stderr)
    s.chk(nb_plain.read_bytes() == nb_with.read_bytes(),
          "adding --pptx keeps starter HTML 100% byte-identical")

    nb_errs, nb_info = validate_pptx(nb_pptx, expected_slides=3)
    s.chk(not nb_errs, "starter-nb.pptx passes deep OOXML audit", "; ".join(nb_errs[:4]))
    s.eq("starter-nb dark/light/dark slide backgrounds", nb_info["slide_bgs"], ["1B2A4A", "F7F7F5", "1B2A4A"])
    s.eq("starter-nb title extracted", nb_info["title"], "Portable presentasjon")
    s.chk("Én tydelig påstand per lysbilde." in nb_info["slides_text"][0], "starter-nb slide 1 heading present")
    s.chk("48 px" in nb_info["slides_text"][1] and "Minste berøringsflate" in nb_info["slides_text"][1],
          "starter-nb slide 2 card value present")
    s.chk("Tún — tun.community" in nb_info["notes_text"][0] and "PROVENANCE" in nb_info["notes_text"][0],
          "starter-nb slide 1 notes carry PROVENANCE block")
    s.chk("nb-NO" in nb_info["langs"], "starter-nb sets nb-NO XML run language")

    en_errs, en_info = validate_pptx(en_pptx, expected_slides=3)
    s.chk(not en_errs, "starter-en.pptx passes deep OOXML audit", "; ".join(en_errs[:4]))
    s.eq("starter-en title extracted", en_info["title"], "Portable presentation")
    s.chk("One clear claim per slide." in en_info["slides_text"][0] and "Big enough to tap" in en_info["slides_text"][1],
          "starter-en English headings and cards present")
    s.chk("en-US" in en_info["langs"], "starter-en sets en-US XML run language")

    # CLI flags: --title override and --no-provenance-notes
    custom_pptx = work / "starter-custom.pptx"
    rc_cli = call_builder(
        "export_pptx.py",
        [str(nb_with), "--out", str(custom_pptx), "--title", "Egendefinert tittel", "--no-provenance-notes"],
    )
    s.chk(rc_cli.returncode == 0, "export_pptx.py CLI succeeds with --title and --no-provenance-notes", rc_cli.stderr)
    cust_errs, cust_info = validate_pptx(custom_pptx, expected_slides=3)
    s.chk(not cust_errs, "custom-flag pptx passes deep OOXML audit", "; ".join(cust_errs[:4]))
    s.eq("--title overrides core.xml title", cust_info["title"], "Egendefinert tittel")
    s.chk("PROVENANCE" not in cust_info["notes_text"][0], "--no-provenance-notes omits provenance from Slide 1 notes")

    print("\n2. Real shipped Tún slide decks in examples/")
    maal_pptx = work / "maalebandet.pptx"
    r_maal = call_builder("export_pptx.py", [str(MAALEBANDET), "--out", str(maal_pptx)])
    s.chk(r_maal.returncode == 0, "export maalebandet.html succeeds", r_maal.stderr)
    m_errs, m_info = validate_pptx(maal_pptx, expected_slides=15)
    s.chk(not m_errs, "maalebandet.pptx (15 slides) passes deep OOXML audit", "; ".join(m_errs[:4]))
    s.eq("maalebandet dark slides match HTML",
         [i + 1 for i, bg in enumerate(m_info["slide_bgs"]) if bg == "1B2A4A"],
         [1, 4, 9, 12, 15])
    s.chk("Vi har bygget et målebånd." in m_info["slides_text"][0], "maalebandet S1 cover heading verbatim")
    s.chk("Lukket" in m_info["slides_text"][1] and "Åpen vekt" in m_info["slides_text"][1],
          "maalebandet S2 split comparison cards extracted")
    s.chk(len(m_info["tables"][4]) == 1 and m_info["tables"][4][0]["rows"] == 4 and m_info["tables"][4][0]["cols"] == 6,
          "maalebandet S5 24-provider fan grid exported as 4x6 native table")
    s.chk("AkashML (bf16) $0,17" in m_info["slides_text"][4] and "Cerebras (fp16) $0,75" in m_info["slides_text"][4],
          "maalebandet S5 provider cells verbatim")
    s.chk("BF16 / FP16 · 6 av 24" in m_info["slides_text"][6] and "Trykk for detalj" not in m_info["slides_text"][6],
          "maalebandet S7 quantization card extracted without UI button text")
    s.chk("16 øre" in m_info["slides_text"][12] and "300x+" in m_info["slides_text"][12],
          "maalebandet S13 stat KPIs extracted")
    s.chk(len(m_info["bullets_per_slide"][14]) == 3 and "Bestem hvem som eier tersklene" in m_info["slides_text"][14],
          "maalebandet S15 closing ask bullets extracted")
    s.chk("Open-weight model study" in m_info["notes_text"][0] and "vedlikeholderen" in m_info["notes_text"][0]
          and "Tún — tun.community" in m_info["notes_text"][0],
          "maalebandet S1 notes preserve full PROVENANCE + attribution + Origin Notice")

    ov_pptx = work / "detail-overlay.pptx"
    r_ov = call_builder("export_pptx.py", [str(DETAIL_OVERLAY), "--out", str(ov_pptx)])
    s.chk(r_ov.returncode == 0, "export detail-overlay-pattern.html succeeds", r_ov.stderr)
    ov_errs, ov_info = validate_pptx(ov_pptx, expected_slides=4)
    s.chk(not ov_errs, "detail-overlay.pptx (4 slides) passes deep OOXML audit", "; ".join(ov_errs[:4]))
    s.eq("detail-overlay dark/light pattern", ov_info["slide_bgs"], ["1B2A4A", "F7F7F5", "F7F7F5", "1B2A4A"])
    s.chk("vmin" in ov_info["slides_text"][1] and "36 %" in ov_info["slides_text"][1],
          "detail-overlay S2 cards extracted")
    s.chk("Vis kildetekst" not in ov_info["slides_text"][1] and "Vis kildetekst" not in ov_info["slides_text"][2],
          "detail-overlay button chrome excluded from slide body")
    s.chk("Mønster 1 — kildetekst" in ov_info["notes_text"][1]
          and "Mønster 2 — kildetekst" in ov_info["notes_text"][2]
          and "Mønster 3 — kildetekst" in ov_info["notes_text"][3],
          "detail-overlay detailData attached to matching slide speaker notes")
    s.chk("syntetisk eksempelinnhold" in ov_info["notes_text"][0],
          "detail-overlay S1 notes carry PROVENANCE block")

    print("\n3. Synthetic all-features + hostile-character deck")
    syn_html = work / "synthetic.html"
    syn_pptx = work / "synthetic.pptx"
    syn_html.write_text(SYNTHETIC_HTML, encoding="utf-8")
    r_syn = call_builder("export_pptx.py", [str(syn_html), "--out", str(syn_pptx)])
    s.chk(r_syn.returncode == 0, "export synthetic hostile deck succeeds", r_syn.stderr)
    syn_errs, syn_info = validate_pptx(syn_pptx, expected_slides=2)
    s.chk(not syn_errs, "synthetic.pptx passes deep OOXML audit", "; ".join(syn_errs[:4]))
    s.eq("synthetic dark + light backgrounds", syn_info["slide_bgs"], ["1B2A4A", "F7F7F5"])
    s.chk("Kvartalsstatus · Q4" in syn_info["slides_text"][0], "eyebrow text verbatim in XML runs")
    s.chk('Fremdrift & sikkerhet — æøåÆØÅ' in syn_info["slides_text"][0], "Norwegian & ampersand heading verbatim")
    s.chk('A & B < "C" \'D\'' in syn_info["slides_text"][0], "hostile quotes/angles/ampersand verbatim in paragraph")
    s.chk("<script>alert(1)</script>" in syn_info["slides_text"][0], "escaped <script> text verbatim after XML parse")
    s.chk("Kontrolltegn strippes:trygt." in syn_info["slides_text"][0], "XML 1.0 control chars stripped cleanly")
    s.chk("DO_NOT_APPEAR_ON_SLIDE" not in "\n".join(syn_info["slides_text"]), "actual <script> body never leaks into slides")

    s.chk(len(syn_info["bullets_per_slide"][1]) == 2 and all(c == "•" for c in syn_info["bullets_per_slide"][1]),
          "synthetic S2 emits native <a:buChar char='•'/> bullets")
    s.chk("Nord økte med 18 % — æøå" in syn_info["slides_text"][1]
          and 'Sør testet A & B < "C" \'D\'' in syn_info["slides_text"][1],
          "synthetic S2 bullet text verbatim")
    s.chk("94,2 %" in syn_info["slides_text"][1] and "1 240" in syn_info["slides_text"][1]
          and "Kritiske avvik" in syn_info["slides_text"][1],
          "synthetic S2 .card/.kpi/.metric boxes verbatim")

    s2_tables = syn_info["tables"][1]
    s.chk(len(s2_tables) == 1 and s2_tables[0]["rows"] == 3 and s2_tables[0]["cols"] == 3
          and s2_tables[0]["firstRow"] == "1",
          "synthetic S2 HTML <table> emits native 3x3 <a:tbl> with header row", str(s2_tables))
    if s2_tables:
        cells = s2_tables[0]["cells"]
        s.eq("table header row preserved", cells[0], ["Region", "Omsetning", "Kommentar"])
        s.eq("table row 1 hostile chars verbatim", cells[1], ["Østlandet", "420 MNOK", 'A & B < "C" \'D\''])
        s.eq("table row 2 script text verbatim", cells[2], ["Vestlandet", "315 MNOK", "<script>alert(1)</script>"])

    s.chk("Notat fra data-notes på lysbilde 1" in syn_info["notes_text"][0]
          and "Tilleggsnotat fra aside med <script>alert(1)</script>." in syn_info["notes_text"][0]
          and "Syntetiske tall" in syn_info["notes_text"][0]
          and "Kvalitetsteamet" in syn_info["notes_text"][0]
          and "Tún — tun.community" in syn_info["notes_text"][0],
          "synthetic S1 notes combine data-notes, <aside class='notes'>, and PROVENANCE")
    s.chk("Talernotat fra div.notes med æøåÆØÅ." in syn_info["notes_text"][1]
          and "Detaljtekst fra dialog-elementet." in syn_info["notes_text"][1],
          "synthetic S2 notes combine div.notes and <dialog>")

    print("\n4. Byte-for-byte determinism under SOURCE_DATE_EPOCH")
    det_a = work / "det-a.pptx"
    det_b = work / "det-b.pptx"
    ra = call_builder("export_pptx.py", [str(syn_html), "--out", str(det_a)], epoch=PIN)
    rb = call_builder("export_pptx.py", [str(syn_html), "--out", str(det_b)], epoch=PIN)
    s.chk(ra.returncode == 0 and rb.returncode == 0, "deterministic exports succeed")
    s.chk(det_a.read_bytes() == det_b.read_bytes(), "identical inputs yield byte-identical .pptx under SOURCE_DATE_EPOCH")
    _, det_info = validate_pptx(det_a, expected_slides=2)
    s.eq("core.xml created honors SOURCE_DATE_EPOCH=1792836000", det_info["created"], "2026-10-24T10:00:00Z")
    s.eq("ZipInfo timestamps honor SOURCE_DATE_EPOCH=1792836000", det_info["zip_times"], {(2026, 10, 24, 10, 0, 0)})

    print("\n5. Actionable refusals")
    ref_missing = call_builder("export_pptx.py", [str(work / "does-not-exist.html"), "--out", str(work / "x.pptx")])
    s.chk(ref_missing.returncode != 0 and "not found" in ref_missing.stderr.lower(),
          "missing input file refused with actionable message", ref_missing.stderr.strip())

    ref_dash = call_builder("export_pptx.py", [str(DASHBOARD_HTML), "--out", str(work / "dash.pptx")])
    s.chk(ref_dash.returncode != 0 and ".slide" in ref_dash.stderr and "build_slide_deck.py" in ref_dash.stderr,
          "non-deck dashboard HTML refused mentioning .slide and build_slide_deck.py", ref_dash.stderr.strip())

    ref_pitch = call_builder("export_pptx.py", [str(TUN_PITCH), "--out", str(work / "pitch.pptx")])
    s.chk(ref_pitch.returncode != 0 and ".slide" in ref_pitch.stderr and "build_slide_deck.py" in ref_pitch.stderr,
          "one-page pitch HTML (0 .slide sections) refused cleanly", ref_pitch.stderr.strip())

    zero_html = work / "zero.html"
    zero_html.write_text("<!doctype html><html><body><h1>No slides here</h1></body></html>", encoding="utf-8")
    ref_zero = call_builder("export_pptx.py", [str(zero_html), "--out", str(work / "zero.pptx")])
    s.chk(ref_zero.returncode != 0 and ".slide" in ref_zero.stderr,
          "zero-slide HTML refused", ref_zero.stderr.strip())

    ref_ext = call_builder("export_pptx.py", [str(syn_html), "--out", str(work / "wrong.pdf")])
    s.chk(ref_ext.returncode != 0 and ".pptx" in ref_ext.stderr,
          "non-.pptx output suffix refused", ref_ext.stderr.strip())

    empty_html = work / "empty.html"
    empty_html.write_text("   \n", encoding="utf-8")
    ref_empty = call_builder("export_pptx.py", [str(empty_html), "--out", str(work / "empty.pptx")])
    s.chk(ref_empty.returncode != 0 and "empty" in ref_empty.stderr.lower(),
          "empty HTML file refused", ref_empty.stderr.strip())

    print("\n6. Mutation controls (proving the OOXML gate actually catches defects)")
    # Mutation 1: drop slide Override from [Content_Types].xml
    m1_out = work / "mut-ct.pptx"
    r_m1 = call_mutated(
        "export_pptx.py",
        [('overrides.append((f"/ppt/slides/slide{i}.xml", CT_SLIDE))', "pass")],
        [str(syn_html), "--out", str(m1_out)],
    )
    m1_errs, _ = validate_pptx(m1_out, expected_slides=2)
    s.chk(r_m1.returncode == 0 and any("[Content_Types].xml" in e and "slide1.xml" in e for e in m1_errs),
          "mutation control 1: missing [Content_Types].xml slide entry is caught", "; ".join(m1_errs[:3]))

    # Mutation 2: drop HTML <table> extraction
    m2_out = work / "mut-tbl.pptx"
    r_m2 = call_mutated(
        "export_pptx.py",
        [('if node.tag == "table":', 'if False and node.tag == "table":')],
        [str(syn_html), "--out", str(m2_out)],
    )
    _, m2_info = validate_pptx(m2_out, expected_slides=2)
    s.chk(r_m2.returncode == 0 and len(m2_info["tables"][1]) == 0,
          "mutation control 2: dropped HTML <table> extraction is caught", str(m2_info["tables"]))

    # Mutation 3: disable XML 1.0 control-character stripping
    m3_out = work / "mut-ctrl.pptx"
    r_m3 = call_mutated(
        "export_pptx.py",
        [('return _ILLEGAL_XML_RE.sub("", text)', "return text")],
        [str(syn_html), "--out", str(m3_out)],
    )
    m3_errs, _ = validate_pptx(m3_out, expected_slides=2)
    s.chk(r_m3.returncode == 0 and any("malformed XML" in e for e in m3_errs),
          "mutation control 3: broken control-char stripping fails XML parse", "; ".join(m3_errs[:3]))

    # Mutation 4: plant a dangling relationship Target in slide1.xml.rels
    m4_out = work / "mut-rels.pptx"
    r_m4 = call_mutated(
        "export_pptx.py",
        [('("rId2", REL_NOTES_SLIDE, f"../notesSlides/notesSlide{i}.xml"),',
          '("rId2", REL_NOTES_SLIDE, f"../notesSlides/missing{i}.xml"),')],
        [str(syn_html), "--out", str(m4_out)],
    )
    m4_errs, _ = validate_pptx(m4_out, expected_slides=2)
    s.chk(r_m4.returncode == 0 and any("dangling Target" in e for e in m4_errs),
          "mutation control 4: dangling .rels Target is caught", "; ".join(m4_errs[:3]))

    print("\n7. Dense layouts, TableBlock API, and detailData string-literal injection regressions")
    cards_36 = "".join(f'<div class="card"><strong>K{n}</strong><span>Beskrivelse {n}</span></div>' for n in range(1, 37))
    tables_5 = "".join(
        f'<table><thead><tr><th>T{t}A</th><th>T{t}B</th></tr></thead>'
        f'<tbody><tr><td>R{t}1</td><td>V{t}1</td></tr><tr><td>R{t}2</td><td>V{t}2</td></tr></tbody></table>'
        for t in range(1, 6)
    )
    rows_36 = "".join(f'<tr><td>Rad {r}</td><td>{r * 10}</td></tr>' for r in range(1, 36))
    dense_html_text = f"""<!DOCTYPE html>
<html lang="nb"><head><meta charset="utf-8"><title>Tett oppsett</title></head>
<body><main>
  <section class="slide" data-sec="Tett 1">
    <div class="eyebrow">Stresstest</div>
    <h2>36 kort pluss tabell på ett lysbilde</h2>
    <div class="grid">{cards_36}</div>
    <table><thead><tr><th>Kol A</th><th>Kol B</th></tr></thead>
      <tbody><tr><td>A1</td><td>B1</td></tr><tr><td>A2</td><td>B2</td></tr></tbody></table>
  </section>
  <section class="slide" data-sec="Tett 2">
    <h2>5 stablede tabeller pluss kort</h2>
    <div class="card"><strong>5</strong><span>Tabeller under</span></div>
    {tables_5}
  </section>
  <section class="slide" data-sec="Tett 3">
    <h2>36-raders høy tabell</h2>
    <table><thead><tr><th>Navn</th><th>Verdi</th></tr></thead><tbody>{rows_36}</tbody></table>
  </section>
</main></body></html>"""
    dense_html = work / "dense.html"
    dense_pptx = work / "dense.pptx"
    dense_html.write_text(dense_html_text, encoding="utf-8")
    r_dense = call_builder("export_pptx.py", [str(dense_html), "--out", str(dense_pptx)])
    s.chk(r_dense.returncode == 0, "dense stress deck exports cleanly", r_dense.stderr)
    d_errs, d_info = validate_pptx(dense_pptx, expected_slides=3)
    s.chk(not d_errs, "dense deck (36 cards+table, 5 tables+card, 36-row table) has 0 overlaps and 0 overflow", "; ".join(d_errs[:4]))
    s.chk("K1" in d_info["slides_text"][0] and "K36" in d_info["slides_text"][0] and len(d_info["tables"][0]) == 1,
          "dense S1 preserves all 36 cards and its table")
    s.eq("dense S2 preserves all 5 stacked tables", len(d_info["tables"][1]), 5)
    s.chk(len(d_info["tables"][2]) == 1 and d_info["tables"][2][0]["rows"] == 36
          and "Rad 35" in d_info["slides_text"][2],
          "dense S3 preserves all 36 table rows within frame height")

    # detailData string-literal & comment injection regression
    inj_html_text = """<!DOCTYPE html>
<html lang="nb"><head><meta charset="utf-8"><title>DetailData test</title></head>
<body><main>
  <section class="slide dark" data-sec="Start"><h1>Første lysbilde</h1></section>
  <section class="slide" data-sec="Neste"><h2>Andre lysbilde uten notat</h2></section>
</main>
<script>
// detailData = { "1": { title: "COMMENT_DECOY", html: "NOPE" } };
var detailData = {
  "0": {
    title: "Ekte notat på lysbilde 1",
    html: "<p>Trygg intro</p><pre>1: { title: 'INJECTED', html: 'OOPS' }</pre>"
  }
  /* 1: { title: "BLOCK_COMMENT_DECOY", html: "NOPE" } */
};
</script></body></html>"""
    inj_html = work / "detail-inj.html"
    inj_pptx = work / "detail-inj.pptx"
    inj_html.write_text(inj_html_text, encoding="utf-8")
    r_inj = call_builder("export_pptx.py", [str(inj_html), "--out", str(inj_pptx)])
    s.chk(r_inj.returncode == 0, "detailData injection fixture exports cleanly", r_inj.stderr)
    inj_errs, inj_info = validate_pptx(inj_pptx, expected_slides=2)
    s.chk(not inj_errs, "detailData injection pptx passes deep OOXML audit", "; ".join(inj_errs[:4]))
    s.chk("Ekte notat på lysbilde 1" in inj_info["notes_text"][0] and "Trygg intro" in inj_info["notes_text"][0],
          "detailData slide 0 real note is attached to Slide 1")
    s.chk("INJECTED" not in inj_info["notes_text"][1] and "OOPS" not in inj_info["notes_text"][1]
          and "DECOY" not in inj_info["notes_text"][1] and inj_info["notes_text"][1].strip() == "",
          "detailData inside <pre> string literal or comments never injects into Slide 2 notes",
          repr(inj_info["notes_text"][1]))

    # TableBlock structured API check
    syn_deck = export_pptx.parse_deck_html(SYNTHETIC_HTML)
    maal_deck = export_pptx.parse_deck_html(MAALEBANDET.read_text(encoding="utf-8"))
    s.chk(
        len(syn_deck.slides[1].tables) == 1
        and isinstance(syn_deck.slides[1].tables[0], export_pptx.TableBlock)
        and syn_deck.slides[1].tables[0].has_header is True
        and isinstance(maal_deck.slides[4].tables[0], export_pptx.TableBlock)
        and maal_deck.slides[4].tables[0].has_header is False,
        "Slide.tables holds TableBlock(rows, has_header) cleanly for HTML tables and tile grids",
    )

    # Malformed detailData termination regression (stray delimiters must never hang)
    for label, snippet in (
        ("stray ]", "const detailData = { ] };"),
        ("stray ) after key", "const detailData = { foo ) };"),
        ("stray ] as value", "const detailData = { 0: ] };"),
        ("stray ] before valid entry", 'const detailData = { ], "0": { title: "OK", html: "<p>Etter feil</p>" } };'),
    ):
        parsed_bad = export_pptx._extract_detail_data([snippet])
        s.chk(isinstance(parsed_bad, dict), f"malformed detailData ({label}) terminates cleanly")
    s.chk("Etter feil" in export_pptx._extract_detail_data(
        ['const detailData = { ], "0": { title: "OK", html: "<p>Etter feil</p>" } };']
    ).get(0, ""), "detailData recovers cleanly after malformed token")

    return s.finish()


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="tun-export-pptx-") as td:
        return run(pathlib.Path(td))


if __name__ == "__main__":
    sys.exit(main())
