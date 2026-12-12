#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Independent verification suite for the printable A4 briefing pack (61-print-pack)."""
from __future__ import annotations

import copy
import csv
import json
import os
import pathlib
import re
import shutil
import sys
import tempfile
from typing import Any

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _harness  # noqa: E402
from _harness import ROOT, Suite, call_builder, call_mutated, check_en_clean  # noqa: E402
import pw_pool  # noqa: E402
import tun_artefact  # noqa: E402
import tun_manifest  # noqa: E402
import verify_a11y  # noqa: E402
import verify_print  # noqa: E402
import verify_standalone_core as core  # noqa: E402

EXAMPLE = ROOT / "examples" / "61-print-pack"
SPEC = EXAMPLE / "pakke.json"
SALG_CSV = EXAMPLE / "salg.csv"
DRIFT_CSV = EXAMPLE / "drift.csv"
ARTEFACT = EXAMPLE / "ledelsespack.html"
TEMPLATE = ROOT / "templates" / "pack.html"
BUILDER = ROOT / "tools" / "build_pack.py"


def visible_text(markup: str) -> str:
    no_style = re.sub(r"<style[^>]*>.*?</style>", " ", markup, flags=re.S | re.I)
    no_comment = re.sub(r"<!--.*?-->", " ", no_style, flags=re.S)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", no_comment).replace("\u00a0", " ")).strip()


def derive_csv_period_totals(path: pathlib.Path, period_col: str, dim_col: str, measure_col: str) -> tuple[str, str, dict[str, float], dict[str, float]]:
    """Re-derive totals directly from the raw CSV without importing build_pack."""
    per: dict[str, dict[str, float]] = {}
    with path.open(encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            p = row[period_col].strip()
            d = row[dim_col].strip()
            v = float(row[measure_col])
            per.setdefault(p, {})
            per[p][d] = per[p].get(d, 0.0) + v
    months = sorted(per)
    return months[-2], months[-1], per[months[-2]], per[months[-1]]


def extract_sheet_html(page: str, sheet_id: str) -> str:
    m = re.search(rf'<article[^>]+id="{re.escape(sheet_id)}"[^>]*>(.*?)</article>', page, re.S)
    return m.group(1) if m else ""


def write_json(path: pathlib.Path, obj: Any) -> pathlib.Path:
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def minimal_inline_sheet(title: str, val: str = "42") -> dict[str, Any]:
    return {
        "title": title,
        "kpis": [{"label": "Metric", "value": val, "delta": "▲ +2.0 %", "kind": "up"}],
        "bars": [{"label": "Alpha", "value": 80}, {"label": "Beta", "value": 40}],
        "highlights": [{"text": "Alpha leads the period.", "kind": "up"}],
    }


def main() -> int:
    s = Suite()
    pw_pool.activate()

    # 1. Template, builder, and artefact runtime discipline
    tmpl_text = TEMPLATE.read_text(encoding="utf-8")
    builder_text = BUILDER.read_text(encoding="utf-8")
    for label, text in (("templates/pack.html", tmpl_text), ("tools/build_pack.py", builder_text)):
        head = "\n".join(text.splitlines()[:15])
        s.chk("Artefact Exception v1.1" in head and "Origin Notice is preserved" in head
              and "SPDX-License-Identifier: AGPL-3.0-or-later" in head,
              f"{label} carries canonical Artefact Runtime header")
    style_m = re.search(r"<style>(.*?)</style>", tmpl_text, re.S)
    style_css = style_m.group(1) if style_m else ""
    raw_hex = re.findall(r"#[0-9a-fA-F]{3,8}\b", style_css)
    s.chk(not raw_hex, "templates/pack.html <style> carries zero raw hex colours", str(raw_hex))
    s.chk("{{TOKEN_CSS}}" in style_css, "templates/pack.html lives on the shared {{TOKEN_CSS}} seam")
    s.chk("@media print" in style_css and "@media screen and (prefers-color-scheme:dark)" in style_css,
          "templates/pack.html has screen dark mode and @media print reset")
    s.chk("<script" not in tmpl_text.lower(), "templates/pack.html carries zero <script> tags")
    for slot in ("TUN_FAVICON", "TUN_CREDIT", "TUN_CREDIT_CSS"):
        s.eq(f"templates/pack.html has exactly one {{{{{slot}}}}}", tmpl_text.count("{{" + slot + "}}"), 1)

    with tempfile.TemporaryDirectory(prefix="tun-pack-") as raw_tmp:
        tmp = pathlib.Path(raw_tmp)

        # 2. Build committed example with pinned SOURCE_DATE_EPOCH and check determinism
        out1 = tmp / "pack1.html"
        out2 = tmp / "pack2.html"
        r1 = call_builder("build_pack", ["--spec", str(SPEC), "--out", str(out1)])
        s.chk(r1.returncode == 0, "committed pakke.json builds cleanly", (r1.stderr or r1.stdout)[-300:])
        r2 = call_builder("build_pack", ["--spec", str(SPEC), "--out", str(out2)])
        s.chk(r2.returncode == 0 and out1.read_bytes() == out2.read_bytes(),
              "two pinned builds match byte for byte")
        s.chk(ARTEFACT.is_file(), "committed example ledelsespack.html exists")
        if ARTEFACT.is_file():
            s.chk(ARTEFACT.read_bytes() == out1.read_bytes(),
                  "committed ledelsespack.html matches pinned rebuild byte for byte")

        page = out1.read_text(encoding="utf-8")
        s.chk("<script" not in page.lower(), "built pack contains zero <script> tags")
        s.chk(out1.stat().st_size < 200 * 1024, "built pack stays compact", f"{out1.stat().st_size} bytes")

        # Core static safety gates (self-contained, placeholders, provenance, rows 24-26, origin notice)
        for name, fn in (
            ("self-contained", core.check_self_contained),
            ("no leftover placeholders", core.check_no_leftover_placeholders),
            ("provenance block", core.check_provenance),
            ("row 25 no stray script text", core.check_no_stray_script_text),
            ("row 24 no :target visibility", core.check_no_target_driven_visibility),
            ("row 26 no fixed/sticky header", core.check_no_scroll_persistent_positioning),
        ):
            ok, msg = fn(page)
            s.chk(ok, f"core gate passes: {name}", msg)
        s.chk("Made with   : Tún — tun.community" in page, "HTML provenance carries Origin Notice")
        s.chk("Artefact Exception v1.1" in "\n".join(page.splitlines()[:15]),
              "built pack preserves Artefact Exception header")
        s.eq("verify_print static_findings is empty", verify_print.static_findings(out1), [])

        # Shared PROVENANCE & manifest contract (tun_artefact + tun_manifest)
        prov = tun_artefact.extract_provenance(page)
        s.eq("extract_provenance records generator tools/build_pack.py", prov.get("generator"), "tools/build_pack.py")
        s.chk(prov.get("artefact", "").startswith("printable briefing pack"),
              "extract_provenance records printable briefing pack artefact", prov.get("artefact", ""))
        s.chk(bool(prov.get("records")) and "5 A4 pages" in prov.get("records", ""),
              "extract_provenance records non-empty page/sheet count", prov.get("records", ""))
        s.eq("detect_html_kind detects pack", tun_artefact.detect_html_kind(page), "pack")
        if ARTEFACT.is_file():
            minfo = tun_manifest.inspect_file(ARTEFACT)
            s.eq("tun_manifest.inspect_file detects kind=pack", minfo["kind"], "pack")
            s.chk(minfo["has_provenance"] and bool(minfo["records"]),
                  "tun_manifest.inspect_file populates non-empty records", str(minfo))

        # --no-tun-hint removes hyperlink while keeping Origin Notice
        no_hint_out = tmp / "no-hint.html"
        r_nh = call_builder("build_pack", ["--spec", str(SPEC), "--no-tun-hint", "--out", str(no_hint_out)])
        nh_html = no_hint_out.read_text(encoding="utf-8") if r_nh.returncode == 0 else ""
        s.chk(r_nh.returncode == 0 and 'href="https://tun.community"' not in nh_html
              and "Tún — tun.community" in nh_html,
              "--no-tun-hint omits visible link while preserving Origin Notice")

        # 3. Cover TOC, page numbers (2..5), shared provenance block
        cover_html = extract_sheet_html(page, "sheet-1")
        cover_txt = visible_text(cover_html)
        for pnum, title in (
            (2, "Salg per produkt i september 2026"),
            (3, "Løste kundesaker per region"),
            (4, "Fremdrift i prioriterte tiltak"),
            (5, "Risikovurdering og beslutningspunkter"),
        ):
            s.chk(f'href="#sheet-{pnum}"' in cover_html, f"TOC links to #sheet-{pnum}")
            s.chk(title in cover_txt, f"TOC lists sheet {pnum} title")
            s.chk(f"Side {pnum}" in cover_txt, f"TOC shows printed page number Side {pnum}")
            s.chk(f'id="sheet-{pnum}"' in page, f"briefing sheet #sheet-{pnum} exists")
        s.chk("Opprinnelse og sporbarhet" in cover_txt and "Ledergruppen" in cover_txt
              and "5 A4-sider (forside + 4 ark)" in cover_txt and "Tún — tun.community" in cover_txt,
              "cover carries shared provenance block with scope, requester, and Origin Notice")

        # 4. Independent CSV re-derivation (salg.csv -> #sheet-2, drift.csv -> #sheet-3)
        for sheet_id, csv_path, dim_col, meas_col, unit in (
            ("sheet-2", SALG_CSV, "Produkt", "Belop", "kr"),
            ("sheet-3", DRIFT_CSV, "Region", "Saker", "saker"),
        ):
            prev_p, latest_p, prev_map, latest_map = derive_csv_period_totals(csv_path, "Maaned", dim_col, meas_col)
            want_total = sum(latest_map.values())
            want_prev = sum(prev_map.values())
            want_delta = 100.0 * (want_total - want_prev) / want_prev
            ranked = sorted(latest_map.items(), key=lambda kv: (-kv[1], kv[0]))
            top_name, top_val = ranked[0]
            top_share = round(100.0 * top_val / want_total)

            sh_html = extract_sheet_html(page, sheet_id)
            sh_txt = visible_text(sh_html)
            want_total_str = f"{round(want_total):,}".replace(",", " ") + f" {unit}"
            want_delta_str = f"{abs(want_delta):.1f}".replace(".", ",") + " %"

            s.chk(want_total_str in sh_txt, f"{sheet_id} total matches raw {csv_path.name} ({want_total_str})")
            s.chk(want_delta_str in sh_txt and f"mot {prev_p}" in sh_txt,
                  f"{sheet_id} delta matches raw {csv_path.name} ({want_delta_str} vs {prev_p})")
            s.chk(top_name in sh_txt and f"{top_share} % av totalen" in sh_txt,
                  f"{sheet_id} largest category & share match raw {csv_path.name} ({top_name}, {top_share}%)")
            s.chk(latest_p in sh_txt, f"{sheet_id} displays latest period {latest_p}")

            # Verify every bar width percentage matches independently derived ratio to largest
            widths = [float(w) for w in re.findall(r'class="bar-fill" style="width:([0-9.]+)%"', sh_html)]
            want_widths = [round(100.0 * v / top_val, 1) for _, v in ranked]
            s.eq(f"{sheet_id} bar widths match raw CSV shares", widths, want_widths)

        # Verify movers include both positive and negative arrows/signs on both CSV sheets
        s2_txt = visible_text(extract_sheet_html(page, "sheet-2"))
        s.chk("Fondssparing" in s2_txt and "▲ +38,1 %" in s2_txt and "Kredittkort" in s2_txt and "▼ −12,7 %" in s2_txt,
              "sheet-2 movers show both positive (Fondssparing) and negative (Kredittkort) shifts with arrows")
        s3_txt = visible_text(extract_sheet_html(page, "sheet-3"))
        s.chk("Øst" in s3_txt and "▲ +8,4 %" in s3_txt and "Nord" in s3_txt and "▼ −12,7 %" in s3_txt,
              "sheet-3 movers show both positive (Øst) and negative (Nord) shifts with arrows")

        # Verify bar_max: 100 on inline sheets 4 and 5
        s4_widths = [float(w) for w in re.findall(r'class="bar-fill" style="width:([0-9.]+)%"', extract_sheet_html(page, "sheet-4"))]
        s5_widths = [float(w) for w in re.findall(r'class="bar-fill" style="width:([0-9.]+)%"', extract_sheet_html(page, "sheet-5"))]
        s.eq("sheet-4 inline bars scale to bar_max=100", s4_widths, [92.0, 84.0, 78.0, 66.0, 50.0])
        s.eq("sheet-5 inline bars scale to bar_max=100", s5_widths, [78.0, 64.0, 55.0, 38.0])

        # 5. English build & clean chrome check
        en_dir = tmp / "en_pack"
        en_dir.mkdir()
        (en_dir / "sales.csv").write_text(
            "Month,Product,Revenue\n2026-08,Loans,1000\n2026-08,Cards,500\n2026-09,Loans,1200\n2026-09,Cards,420\n",
            encoding="utf-8",
        )
        en_spec = write_json(en_dir / "pack-en.json", {
            "title": "Quarterly Executive Pack Q3 2026",
            "subtitle": "Board summary of commercial and delivery performance",
            "period": "Q3 2026",
            "summary": "Revenue rose solidly while card volume softened.",
            "source": "Synthetic English test pack",
            "requested_by": "Executive team",
            "sheets": [
                {
                    "eyebrow": "01 · Revenue",
                    "title": "Sales by product",
                    "data": "sales.csv",
                    "dimension": "Product",
                    "measure": "Revenue",
                    "period_col": "Month",
                    "unit": "USD",
                    "top": 2,
                },
                minimal_inline_sheet("Delivery status", "95 %"),
            ],
        })
        en_out = tmp / "pack-en.html"
        r_en = call_builder("build_pack", ["--spec", str(en_spec), "--lang", "en", "--out", str(en_out)])
        s.eq("English pack builds cleanly", r_en.returncode, 0)
        en_html = en_out.read_text(encoding="utf-8")
        check_en_clean(s, en_html, forbidden=("Innhold", "Side 2", "Sammendrag", "Opprinnelse", "Hva som endret seg"))
        s.chk("Page 2 of 3" in en_html and "Contents" in en_html and "What moved" in en_html,
              "English pack uses English pagination and headings")

        # 6. Hostile text escaping
        hostile = '<script>alert(1)</script> & "--->"'
        hostile_dir = tmp / "hostile"
        hostile_dir.mkdir()
        hostile_spec = write_json(hostile_dir / "hostile.json", {
            "title": hostile,
            "subtitle": hostile,
            "period": hostile,
            "summary": hostile,
            "source": hostile,
            "requested_by": hostile,
            "sheets": [
                {
                    "eyebrow": hostile,
                    "title": hostile,
                    "standfirst": hostile,
                    "kpis": [{"label": hostile, "value": hostile, "delta": hostile, "kind": "up"}],
                    "bars": [{"label": hostile, "value": 50, "display": hostile}],
                    "highlights": [{"text": hostile, "kind": "down"}],
                    "source": hostile,
                },
                minimal_inline_sheet("Safe sheet 2"),
            ],
        })
        hostile_out = tmp / "hostile.html"
        r_h = call_builder("build_pack", ["--spec", str(hostile_spec), "--out", str(hostile_out)])
        s.eq("hostile spec builds safely", r_h.returncode, 0)
        h_html = hostile_out.read_text(encoding="utf-8")
        s.chk("<script" not in h_html.lower(), "hostile build contains zero literal <script substrings")
        ok_r25, msg_r25 = core.check_no_stray_script_text(h_html)
        s.chk(ok_r25, "hostile build passes Row 25 no-stray-script gate", msg_r25)
        s.chk("&lt;script&gt;alert(1)&lt;/script&gt; &amp; &quot;---&gt;&quot;" in h_html,
              "hostile HTML entities are escaped in document markup")
        # Provenance comment must not be closed prematurely by '--->'
        comments = re.findall(r"<!--(.*?)-->", h_html, re.S)
        prov_comment = next((c for c in comments if "PROVENANCE" in c), "")
        s.chk("Made with" in prov_comment and "Built by tools/build_pack.py" in prov_comment,
              "hostile '--->' did not truncate the HTML provenance comment")

        # 6b. Inline float KPI formatting (12.4, -2.4), no double source prefix, and CLI --title override
        fmt_dir = tmp / "fmt_cases"
        fmt_dir.mkdir()
        fmt_spec = write_json(fmt_dir / "fmt.json", {
            "source": "Kilde: Økonomiavdelingen",
            "sheets": [
                {
                    "title": "Nøkkeltall med desimaler",
                    "kpis": [
                        {"label": "Margin", "value": 12.4},
                        {"label": "Avvik", "value": -2.4},
                        {"label": "Volum", "value": 1568000000},
                    ],
                    "bars": [{"label": "Konsern", "value": 1568000000, "display": "1 568 000 000 kr"}],
                },
                minimal_inline_sheet("Andre ark"),
            ],
        })
        fmt_nb_out = tmp / "fmt-nb.html"
        r_fmt_nb = call_builder("build_pack", ["--spec", str(fmt_spec), "--title", "CLI Overskrift", "--out", str(fmt_nb_out)])
        s.eq("omitted spec title with --title override and float KPIs builds (nb)", r_fmt_nb.returncode, 0)
        fmt_nb_html = fmt_nb_out.read_text(encoding="utf-8")
        fmt_nb_txt = visible_text(fmt_nb_html)
        fmt_nb_s2 = extract_sheet_html(fmt_nb_html, "sheet-2")
        s.chk("CLI Overskrift" in fmt_nb_txt, "--title CLI override supplies pack title when omitted in spec")
        s.chk('<p class="value">12,4</p>' in fmt_nb_s2 and '<p class="value">\u22122,4</p>' in fmt_nb_s2
              and '<p class="value">-2' not in fmt_nb_s2,
              "nb float inline KPIs preserve decimals (12,4) and typographic minus (\u22122,4)", visible_text(fmt_nb_s2)[:200])
        s.chk("Kilde: Kilde:" not in fmt_nb_txt and "Kilde: Økonomiavdelingen" in fmt_nb_txt,
              "inline sheet avoids double-prefixing pack_source starting with Kilde:")

        fmt_en_out = tmp / "fmt-en.html"
        r_fmt_en = call_builder("build_pack", ["--spec", str(fmt_spec), "--title", "CLI Title", "--lang", "en", "--out", str(fmt_en_out)])
        s.eq("float inline KPIs build cleanly (en)", r_fmt_en.returncode, 0)
        fmt_en_s2 = extract_sheet_html(fmt_en_out.read_text(encoding="utf-8"), "sheet-2")
        s.chk('<p class="value">12.4</p>' in fmt_en_s2 and '<p class="value">\u22122.4</p>' in fmt_en_s2,
              "en float inline KPIs preserve decimals (12.4) and typographic minus (\u22122.4)")

        # 6c. Hardened verify_print._pdf_page_count unit tests (forward, reversed, nested dicts, streams)
        s.eq("_pdf_page_count standard /Type /Pages ... /Count 5",
             verify_print._pdf_page_count(b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 5 >>\nendobj"), 5)
        s.eq("_pdf_page_count reversed /Count 5 /Kids [...] /Type /Pages",
             verify_print._pdf_page_count(b"2 0 obj\n<< /Count 5 /Kids [3 0 R 4 0 R] /Type /Pages >>\nendobj"), 5)
        s.eq("_pdf_page_count nested /Resources << ... >> before /Count",
             verify_print._pdf_page_count(
                 b"2 0 obj\n<< /Type /Pages /Resources << /Font << /F1 10 0 R >> >> /Kids [3 0 R] /Count 7 >>\nendobj"
             ), 7)
        s.eq("_pdf_page_count ignores /Outlines, /PagesExtra, and stream content while picking max /Pages count",
             verify_print._pdf_page_count(
                 b"1 0 obj\n<< /Type /Outlines /Count 99 >>\nendobj\n"
                 b"2 0 obj\n<< /Type /PagesExtra /Count 88 >>\nendobj\n"
                 b"3 0 obj\n<< /Length 40 >>\nstream\n1 0 obj << /Type /Pages /Count 77 >> endobj\nendstream\nendobj\n"
                 b"4 0 obj\n<< /Count 2 /Type /Pages /Kids [6 0 R] >>\nendobj\n"
                 b"5 0 obj\n<< /Type /Pages /Resources << /ProcSet [/PDF] >> /Count 9 /Kids [4 0 R] >>\nendobj\n"
             ), 9)
        s.eq("_pdf_page_count returns 0 when no /Type /Pages object exists",
             verify_print._pdf_page_count(b"1 0 obj << /Type /Catalog >> endobj"), 0)

        # 7. Refusal suite (every invalid input exits 2 with a clear message)
        ref_dir = tmp / "refusals"
        ref_dir.mkdir()
        shutil.copyfile(SALG_CSV, ref_dir / "salg.csv")
        base_spec = json.loads(SPEC.read_text(encoding="utf-8"))
        base_spec["sheets"] = [base_spec["sheets"][0], minimal_inline_sheet("Second sheet")]

        def expect_refusal(label: str, spec_obj: Any, *, filename: str = "spec.json", extra_args: list[str] = []) -> None:
            p = ref_dir / filename
            if isinstance(spec_obj, bytes):
                p.write_bytes(spec_obj)
            elif isinstance(spec_obj, str):
                p.write_text(spec_obj, encoding="utf-8")
            else:
                write_json(p, spec_obj)
            res = call_builder("build_pack", ["--spec", str(p), "--out", str(tmp / "refused.html"), *extra_args])
            s.eq(f"refuses {label}", res.returncode, 2)

        s.eq("refuses missing spec file",
             call_builder("build_pack", ["--spec", str(ref_dir / "missing.json"), "--out", str(tmp / "x.html")]).returncode, 2)
        expect_refusal("invalid JSON", "{not valid json", filename="bad.json")
        expect_refusal("non-UTF-8 spec bytes", b"\xff\xfe{\"title\": \"Bad\"}\n", filename="latin1-spec.json")
        expect_refusal("non-object JSON", ["not", "an", "object"], filename="arr.json")

        no_title = copy.deepcopy(base_spec); no_title["title"] = "   "
        expect_refusal("missing pack title", no_title)

        for bad_tlabel, bad_tval in (("int 2026", 2026), ("bool true", True), ("list", ["a"]), ("dict", {"a": 1})):
            bad_pt = copy.deepcopy(base_spec); bad_pt["title"] = bad_tval
            expect_refusal(f"non-string pack title ({bad_tlabel})", bad_pt)
            bad_st = copy.deepcopy(base_spec); bad_st["sheets"][1]["title"] = bad_tval
            expect_refusal(f"non-string sheet title ({bad_tlabel})", bad_st)

        no_sheet_title = copy.deepcopy(base_spec); no_sheet_title["sheets"][1]["title"] = ""
        expect_refusal("missing sheet title", no_sheet_title)

        too_few = copy.deepcopy(base_spec); too_few["sheets"] = [minimal_inline_sheet("Only one")]
        expect_refusal("< 2 sheets (1 sheet)", too_few)

        too_many = copy.deepcopy(base_spec); too_many["sheets"] = [minimal_inline_sheet(f"S{i}") for i in range(9)]
        expect_refusal("> 8 sheets (9 sheets)", too_many)

        bad_top_low = copy.deepcopy(base_spec); bad_top_low["sheets"][0]["top"] = 0
        expect_refusal("CSV top < 1", bad_top_low)

        bad_top_high = copy.deepcopy(base_spec); bad_top_high["sheets"][0]["top"] = 7
        expect_refusal("CSV top > 6", bad_top_high)

        too_many_kpis = copy.deepcopy(base_spec)
        too_many_kpis["sheets"][1]["kpis"] = [{"label": f"K{i}", "value": str(i)} for i in range(5)]
        expect_refusal("> 4 KPIs on inline sheet", too_many_kpis)

        for bad_klabel, bad_kval in (("dict", {"v": 1}), ("list", [1, 2]), ("bool", True), ("null", None)):
            bad_kpi = copy.deepcopy(base_spec)
            bad_kpi["sheets"][1]["kpis"] = [{"label": "Bad", "value": bad_kval}]
            expect_refusal(f"non-scalar inline KPI value ({bad_klabel})", bad_kpi)

        for bad_blabel, bad_bval in (("false", False), ("0", 0), ("empty string", ""), ("dict", {})):
            bad_bars = copy.deepcopy(base_spec)
            bad_bars["sheets"][1]["bars"] = bad_bval
            expect_refusal(f"wrong 'bars' type ({bad_blabel})", bad_bars)

        too_many_bars = copy.deepcopy(base_spec)
        too_many_bars["sheets"][1]["bars"] = [{"label": f"B{i}", "value": i + 1} for i in range(7)]
        expect_refusal("> 6 bars on inline sheet", too_many_bars)

        too_many_hl = copy.deepcopy(base_spec)
        too_many_hl["sheets"][1]["highlights"] = [f"Bullet {i}" for i in range(5)]
        expect_refusal("> 4 highlights on inline sheet", too_many_hl)

        bad_col = copy.deepcopy(base_spec); bad_col["sheets"][0]["measure"] = "FinnesIkke"
        expect_refusal("missing CSV column", bad_col)

        missing_csv = copy.deepcopy(base_spec); missing_csv["sheets"][0]["data"] = "missing.csv"
        expect_refusal("missing CSV file", missing_csv)

        # Path traversal (sibling file outside spec dir + absolute path + Windows root-relative)
        outside = tmp / "outside.csv"
        shutil.copyfile(SALG_CSV, outside)
        trav = copy.deepcopy(base_spec); trav["sheets"][0]["data"] = "../outside.csv"
        expect_refusal("path traversal escaping spec dir", trav)

        abs_trav = copy.deepcopy(base_spec); abs_trav["sheets"][0]["data"] = str(outside)
        expect_refusal("absolute CSV path", abs_trav)

        win_root = copy.deepcopy(base_spec); win_root["sheets"][0]["data"] = r"\foo.csv"
        expect_refusal("Windows root-relative CSV path", win_root)

        win_drive = copy.deepcopy(base_spec); win_drive["sheets"][0]["data"] = r"C:foo.csv"
        expect_refusal("Windows drive-relative CSV path", win_drive)

        # Corrupt / non-UTF-8 Latin-1 / NUL-byte CSV / non-dict JSON data
        (ref_dir / "latin1.csv").write_bytes("Maaned,Produkt,Belop\n2026-09,Bølgen,100\n".encode("latin-1"))
        latin1_spec = copy.deepcopy(base_spec); latin1_spec["sheets"][0]["data"] = "latin1.csv"
        expect_refusal("non-UTF-8 Latin-1 CSV", latin1_spec)

        (ref_dir / "nul.csv").write_bytes(b"Maaned,Produkt,Belop\n2026-09,A\x00B,100\n")
        nul_spec = copy.deepcopy(base_spec); nul_spec["sheets"][0]["data"] = "nul.csv"
        expect_refusal("NUL-byte CSV", nul_spec)

        (ref_dir / "nondict.json").write_text("[1, 2, 3]", encoding="utf-8")
        nondict_spec = copy.deepcopy(base_spec); nondict_spec["sheets"][0]["data"] = "nondict.json"
        expect_refusal("non-dict JSON data file", nondict_spec)

        # Zero-total, non-finite, negative prior-period, empty-category, and overflow CSV values
        (ref_dir / "zero.csv").write_text("Maaned,Produkt,Belop\n2026-09,A,0\n2026-09,B,0\n", encoding="utf-8")
        zero_spec = copy.deepcopy(base_spec); zero_spec["sheets"][0]["data"] = "zero.csv"
        expect_refusal("zero-total period CSV", zero_spec)

        (ref_dir / "nan.csv").write_text("Maaned,Produkt,Belop\n2026-09,A,NaN\n2026-09,B,10\n", encoding="utf-8")
        nan_spec = copy.deepcopy(base_spec); nan_spec["sheets"][0]["data"] = "nan.csv"
        expect_refusal("non-finite NaN CSV value", nan_spec)

        (ref_dir / "neg_prior.csv").write_text(
            "Maaned,Produkt,Belop\n2026-08,A,-500\n2026-08,B,100\n2026-09,A,600\n2026-09,B,200\n",
            encoding="utf-8",
        )
        neg_prior_spec = copy.deepcopy(base_spec); neg_prior_spec["sheets"][0]["data"] = "neg_prior.csv"
        expect_refusal("negative prior-period CSV value", neg_prior_spec)

        (ref_dir / "empty_cat.csv").write_text(
            "Maaned,Produkt,Belop\n2026-08,A,100\n2026-09,,500\n2026-09,A,\n",
            encoding="utf-8",
        )
        empty_cat_spec = copy.deepcopy(base_spec); empty_cat_spec["sheets"][0]["data"] = "empty_cat.csv"
        expect_refusal("latest period with values only on empty-category rows", empty_cat_spec)

        (ref_dir / "overflow_sum.csv").write_text(
            "Maaned,Produkt,Belop\n2026-09,A,1e308\n2026-09,A,1e308\n",
            encoding="utf-8",
        )
        ov_sum_spec = copy.deepcopy(base_spec); ov_sum_spec["sheets"][0]["data"] = "overflow_sum.csv"
        expect_refusal("CSV sum overflowing to inf", ov_sum_spec)

        bad_bar_max = copy.deepcopy(base_spec); bad_bar_max["sheets"][1]["bar_max"] = 10
        expect_refusal("bar_max smaller than max bar", bad_bar_max)

        # 8. Four mutation controls proving the suite and builder gates can fail
        nine_spec = write_json(ref_dir / "nine.json", too_many)
        m1 = call_mutated(
            "build_pack.py",
            [("if not (MIN_SHEETS <= len(raw_sheets) <= MAX_SHEETS):", "if False:")],
            ["--spec", str(nine_spec), "--out", str(tmp / "mut1.html")],
        )
        s.eq("mutation 1: removing sheet-count cap lets 9-sheet pack build", m1.returncode, 0)

        trav_spec = write_json(ref_dir / "trav.json", trav)
        m2 = call_mutated(
            "build_pack.py",
            [("if not candidate.is_relative_to(spec_dir):", "if False:")],
            ["--spec", str(trav_spec), "--out", str(tmp / "mut2.html")],
        )
        s.eq("mutation 2: removing path-traversal check lets ../outside.csv build", m2.returncode, 0)

        m3_out = tmp / "mut3.html"
        m3 = call_mutated(
            "build_pack.py",
            [("return html.escape(str(value), quote=True)", "return str(value)")],
            ["--spec", str(hostile_spec), "--out", str(m3_out)],
        )
        m3_html = m3_out.read_text(encoding="utf-8") if m3.returncode == 0 else ""
        s.chk(m3.returncode == 0 and not core.check_no_stray_script_text(m3_html)[0],
              "mutation 3: removing html.escape trips Row 25 stray-script gate")

        m4_out = tmp / "mut4.html"
        m4 = call_mutated(
            "build_pack.py",
            [("bucket[cat] = bucket.get(cat, 0.0) + num_val", "bucket[cat] = bucket.get(cat, 0.0) + (num_val * 2.0)")],
            ["--spec", str(SPEC), "--out", str(m4_out)],
        )
        m4_s2 = visible_text(extract_sheet_html(m4_out.read_text(encoding="utf-8"), "sheet-2")) if m4.returncode == 0 else ""
        s.chk(m4.returncode == 0 and "4 885 000 kr" not in m4_s2,
              "mutation 4: doubling CSV sum breaks independent total check")

        # 9. Browser, print PDF, 7- & 8-sheet full-cover packs, overflow fault injection, and a11y checks
        if os.environ.get("TUN_NO_BROWSER") != "1" and _harness.has_playwright():
            vp_ok = call_builder("verify_print", [str(ARTEFACT)])
            s.chk(vp_ok.returncode == 0 and "5/5 PDF page(s)" in vp_ok.stdout,
                  "verify_print passes committed 5-page pack (exact 5/5 PDF pages)",
                  (vp_ok.stdout or vp_ok.stderr)[-300:])

            vp_pin = call_builder("verify_print", [str(ARTEFACT), "--pages", "5"])
            s.eq("verify_print --pages 5 passes on 5-page pack", vp_pin.returncode, 0)

            vp_wrong = call_builder("verify_print", [str(ARTEFACT), "--pages", "4"])
            s.chk(vp_wrong.returncode == 1 and "page count" in vp_wrong.stdout,
                  "verify_print --pages 4 fails loudly on 5-page pack", vp_wrong.stdout[-300:])

            # 7-sheet (8 pages) AND 8-sheet MAX_SHEETS (9 pages) full-cover packs must fit 1 A4 cover with 0 findings
            dense_dir = tmp / "dense_packs"
            dense_dir.mkdir()
            shutil.copyfile(SALG_CSV, dense_dir / "salg.csv")
            shutil.copyfile(DRIFT_CSV, dense_dir / "drift.csv")
            full_base = json.loads(SPEC.read_text(encoding="utf-8"))
            extra_sheets = [
                {
                    "eyebrow": "05 · Likviditet og kapital",
                    "title": "Kontantstrøm og soliditet per forretningsområde",
                    "standfirst": "Status per 30. september 2026 — målt mot vedtatt årsplan",
                    "headline": "1 568 000 000 kr",
                    "kpis": [
                        {"label": "Likviditetsreserve", "value": "1 568 000 000 kr", "delta": "▲ +4,2 %", "kind": "up"},
                        {"label": "Avvik mot plan", "value": -2.4, "delta": "▲ Under ramme", "kind": "up"},
                        {"label": "Dekningsgrad", "value": 12.4, "delta": "● Stabil", "kind": "neutral"},
                    ],
                    "bars": [
                        {"label": "Kjernevirksomhet konsern", "value": 1568000000, "display": "1 568 000 000 kr"},
                        {"label": "Støttetjenester", "value": 640000000, "display": "640 000 000 kr"},
                    ],
                    "highlights": [{"text": "Solid kapitaldekning gjennom hele kvartalet.", "kind": "up"}],
                },
                {
                    "eyebrow": "06 · Kundetilfredshet",
                    "title": "Utvikling i NPS og kundelojalitet i privatmarkedet",
                    "headline": "NPS +44 (+6)",
                    "kpis": [{"label": "NPS", "value": "+44", "delta": "▲ +6 mot Q2", "kind": "up"}],
                },
                {
                    "eyebrow": "07 · Organisasjon",
                    "title": "Sykefravær, bemanning og kompetanseutvikling Q3",
                    "headline": "3,8 % fravær",
                    "kpis": [{"label": "Sykefravær", "value": "3,8 %", "delta": "▲ −0,4 pp", "kind": "up"}],
                },
                {
                    "eyebrow": "08 · Bærekraft",
                    "title": "Utslippsintensitet og grønn utlånsportefølje 2026",
                    "headline": "41 % grønn andel",
                    "kpis": [{"label": "Grønn andel", "value": "41 %", "delta": "▲ +5 pp i Q3", "kind": "up"}],
                },
            ]
            pack8_out = dense_dir / "pack-8.html"
            for n_sheets in (7, 8):
                want_pages = n_sheets + 1
                sp_obj = copy.deepcopy(full_base)
                sp_obj["sheets"].extend(extra_sheets[: n_sheets - 4])
                sp_path = write_json(dense_dir / f"pack-{n_sheets}.json", sp_obj)
                out_p = dense_dir / f"pack-{n_sheets}.html"
                rb = call_builder("build_pack", ["--spec", str(sp_path), "--out", str(out_p)])
                s.eq(f"{n_sheets}-sheet full-cover pack builds cleanly", rb.returncode, 0)
                vp_n = call_builder("verify_print", [str(out_p), "--pages", str(want_pages)])
                s.chk(vp_n.returncode == 0 and f"{want_pages}/{want_pages} PDF page(s)" in vp_n.stdout,
                      f"{n_sheets}-sheet full-cover pack passes verify_print with exact {want_pages}/{want_pages} PDF pages",
                      (vp_n.stdout or vp_n.stderr)[-400:])

            # Plant overflow inside Sheet 2 (forcing 6 PDF pages)
            overflow_html = tmp / "overflow.html"
            overflow_html.write_text(
                page.replace(
                    '<footer class="sheet-foot">',
                    '<div style="height:700px">overflow-block</div><footer class="sheet-foot">',
                    2,
                ).replace('<div style="height:700px">overflow-block</div><footer class="sheet-foot">', '<footer class="sheet-foot">', 1),
                encoding="utf-8",
            )
            vp_ov = call_builder("verify_print", [str(overflow_html)])
            s.eq("planted overflow sheet fails verify_print", vp_ov.returncode, 1)
            s.chk("sheet overflow" in vp_ov.stdout and "sheet 2" in vp_ov.stdout,
                  "verify_print names overflowing sheet 2", vp_ov.stdout[-400:])
            s.chk("page count" in vp_ov.stdout and "6 pages, expected 5" in vp_ov.stdout,
                  "verify_print catches 6-page PDF mismatch against expected 5", vp_ov.stdout[-400:])

            # Plant sub-floor text
            tiny_html = tmp / "tiny.html"
            tiny_html.write_text(page.replace("font-size:10.5pt", "font-size:6pt"), encoding="utf-8")
            vp_tiny = call_builder("verify_print", [str(tiny_html)])
            s.chk(vp_tiny.returncode == 1 and "type floor" in vp_tiny.stdout,
                  "verify_print refuses text under 12 px print floor", vp_tiny.stdout[-300:])

            # Accessibility checks in light, --dark, and --theme dark
            for label, kwargs in (
                ("light", {"dark": False, "theme": ""}),
                ("--dark", {"dark": True, "theme": ""}),
                ("--theme dark", {"dark": False, "theme": "dark"}),
            ):
                rc = verify_a11y.check(ARTEFACT, ("chromium",), quiet=True, **kwargs)
                s.eq(f"verify_a11y passes ({label})", rc, 0)

            # Dark scheme screen transition + print white-paper reset + dense touch target + billion bar + hostile safety
            from playwright.sync_api import sync_playwright
            with sync_playwright() as pw:
                browser = pw.chromium.launch()
                try:
                    ctx_l = browser.new_context(viewport={"width": 1200, "height": 900}, color_scheme="light")
                    p_l = ctx_l.new_page()
                    p_l.goto(ARTEFACT.resolve().as_uri(), wait_until="load")
                    light_cols = p_l.evaluate("() => ({bg: getComputedStyle(document.body).backgroundColor, ink: getComputedStyle(document.body).color})")
                    # Explicit data-theme="light" must still reset --panel to pure white in @media print
                    p_l.evaluate('() => document.documentElement.setAttribute("data-theme", "light")')
                    p_l.emulate_media(media="print")
                    light_print = p_l.evaluate("() => ({kpiBg: getComputedStyle(document.querySelector('.kpi')).backgroundColor, provBg: getComputedStyle(document.querySelector('.prov-box')).backgroundColor})")
                    ctx_l.close()

                    ctx_d = browser.new_context(viewport={"width": 1200, "height": 900}, color_scheme="dark")
                    p_d = ctx_d.new_page()
                    p_d.goto(ARTEFACT.resolve().as_uri(), wait_until="load")
                    dark_cols = p_d.evaluate("() => ({bg: getComputedStyle(document.body).backgroundColor, ink: getComputedStyle(document.body).color})")
                    p_d.emulate_media(media="print")
                    print_cols = p_d.evaluate("() => ({bodyBg: getComputedStyle(document.body).backgroundColor, sheetBg: getComputedStyle(document.querySelector('.sheet')).backgroundColor})")
                    ctx_d.close()

                    s.chk(light_cols["bg"] != dark_cols["bg"] and light_cols["ink"] != dark_cols["ink"],
                          "screen colours follow prefers-color-scheme: dark without script",
                          f"light={light_cols} dark={dark_cols}")
                    s.chk(print_cols["bodyBg"] == "rgb(255, 255, 255)" and print_cols["sheetBg"] == "rgb(255, 255, 255)",
                          "print media resets to white paper even under dark OS scheme", str(print_cols))
                    s.chk(light_print["kpiBg"] == "rgb(255, 255, 255)" and light_print["provBg"] == "rgb(255, 255, 255)",
                          "print media resets --panel to pure white even with data-theme='light'", str(light_print))

                    # Verify 8-sheet pack keeps >= 44px touch targets on screen and billion-scale bar value never clips
                    ctx_8 = browser.new_context(viewport={"width": 1200, "height": 900})
                    p_8 = ctx_8.new_page()
                    p_8.goto(pack8_out.resolve().as_uri(), wait_until="load")
                    m8 = p_8.evaluate("""() => {
                        const tocMin = Math.min(...Array.from(document.querySelectorAll('.toc-link')).map(e => e.getBoundingClientRect().height));
                        const bv = document.querySelector('#sheet-6 .bar-value');
                        const clipped = bv ? (bv.scrollWidth > bv.clientWidth + 1) : true;
                        return {tocMin, clipped};
                    }""")
                    ctx_8.close()
                    s.chk(m8["tocMin"] >= 44.0, "8-sheet cover preserves >= 44px touch targets on .toc-link on screen", str(m8))
                    s.eq("billion-scale .bar-value does not clip", m8["clipped"], False)

                    # Hostile pack renders cleanly with zero dialogs or injected elements
                    ctx_h = browser.new_context(viewport={"width": 1000, "height": 900})
                    p_h = ctx_h.new_page()
                    dialogs: list[str] = []
                    errs: list[str] = []
                    p_h.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
                    p_h.on("pageerror", lambda e: errs.append(str(e)))
                    p_h.goto(hostile_out.resolve().as_uri(), wait_until="load")
                    s.chk(not dialogs and not errs, "hostile pack opens with zero dialogs/errors", str((dialogs, errs)))
                    s.eq("hostile pack injects zero <script> elements", p_h.locator("script").count(), 0)
                    s.eq("hostile pack renders exact title in <h1>", p_h.locator("h1").text_content(), hostile)
                    ctx_h.close()
                finally:
                    browser.close()
        else:
            print("  ~ browser checks skipped (TUN_NO_BROWSER=1 or playwright unavailable)")

    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
