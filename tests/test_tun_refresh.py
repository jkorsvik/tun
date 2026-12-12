#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for atomic in-place refresh (`tools/tun_refresh.py` and `tun.py refresh`)."""
from __future__ import annotations

import json
import os
import pathlib
import stat
import subprocess
import sys
import tempfile
import zipfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _harness  # noqa: E402

ROOT = _harness.ROOT
TOOLS = _harness.TOOLS
TUN = TOOLS / "tun.py"
PY = sys.executable

import tun_artefact  # noqa: E402
import tun_split  # noqa: E402

CHECKS = 0
FAILED: list[str] = []


def chk(ok: bool, what: str, detail: str = "") -> bool:
    global CHECKS
    CHECKS += 1
    print(f"  {'✓' if ok else '✗'} {what}" + ("" if ok else f" — {detail}"))
    if not ok:
        FAILED.append(what)
    return ok


def run_tun(*args: str, force_subprocess: bool = False) -> subprocess.CompletedProcess[str]:
    if force_subprocess:
        return subprocess.run([PY, str(TUN), *args], capture_output=True, text=True, cwd=ROOT)
    return _harness.run_script_inproc(TUN, list(args), cwd=ROOT, patch_tools=True)


def _write_mini_xlsx(dest: pathlib.Path, sheet_name: str = "Data") -> None:
    ct = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
        '</Types>'
    )
    rrels = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        '</Relationships>'
    )
    wb = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets><sheet name="{sheet_name}" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    wrels = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        '</Relationships>'
    )
    strs = ["Maaned", "Region", "Produkt", "Belop", "2026-03", "Oslo", "Fond"]
    sst = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        + "".join(f"<si><t>{s}</t></si>" for s in strs)
        + "</sst>"
    )
    sh = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
        '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c><c r="C1" t="s"><v>2</v></c><c r="D1" t="s"><v>3</v></c></row>'
        '<row r="2"><c r="A2" t="s"><v>4</v></c><c r="B2" t="s"><v>5</v></c><c r="C2" t="s"><v>6</v></c><c r="D2"><v>4200</v></c></row>'
        '</sheetData></worksheet>'
    )
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", ct)
        zf.writestr("_rels/.rels", rrels)
        zf.writestr("xl/workbook.xml", wb)
        zf.writestr("xl/_rels/workbook.xml.rels", wrels)
        zf.writestr("xl/sharedStrings.xml", sst)
        zf.writestr("xl/worksheets/sheet1.xml", sh)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="tun-refresh-test-") as td:
        work = pathlib.Path(td)

        # 1. Bundled dashboard refresh (preserves title, lang, columns, theme, --no-tun-hint, provenance, POSIX mode; computes deltas)
        print("\n1. Bundled dashboard in-place refresh + theme/feature/mode preservation + deltas")
        v1 = work / "sales-v1.csv"
        v1.write_text(
            "Maaned,Region,Produkt,Belop\n"
            "2026-01,Oslo,Bolig,1000\n"
            "2026-01,Bergen,Kort,500\n",
            encoding="utf-8",
        )
        v2 = work / "sales-v2.csv"
        v2.write_text(
            "Maaned,Region,Produkt,Belop\n"
            "2026-01,Oslo,Bolig,1200\n"
            "2026-02,Bergen,Kort,600\n"
            "2026-02,Oslo,Fond,900\n",
            encoding="utf-8",
        )
        brand = work / "brand.json"
        brand.write_text(json.dumps({"name": "Nordlys", "accent": "#115588", "footer_note": "Custom footer"}), encoding="utf-8")

        dash_html = work / "salg.html"
        r_b = run_tun(
            "build", "dashboard",
            "--data", str(v1),
            "--title", "Salg — Q1",
            "--dimension", "Produkt",
            "--measure", "Belop",
            "--time", "Maaned",
            "--filters", "Region,Produkt",
            "--source", "ERP eksport",
            "--requested-by", "Analyseteamet",
            "--measure-kind", "rate",
            "--favicon", "none",
            "--annotate",
            "--feedback-to", "team@example.com",
            "--no-tun-hint",
            "--theme", str(brand),
            "--out", str(dash_html),
        )
        chk(r_b.returncode == 0 and dash_html.is_file(), "initial full-featured dashboard builds", r_b.stderr.strip())
        if not sys.platform.startswith("win"):
            os.chmod(dash_html, 0o644)

        r_ref = run_tun("refresh", str(dash_html), "--data", str(v2), "--json")
        chk(r_ref.returncode == 0, "bundled dashboard refresh exits 0", r_ref.stderr.strip())
        rep = json.loads(r_ref.stdout)
        chk(rep["old_rows"] == 2 and rep["new_rows"] == 3 and rep["row_delta"] == 1,
            f"bundled delta reports 2 -> 3 rows (got {rep})")
        chk(rep["old_total"] == 1500.0 and rep["new_total"] == 2700.0 and rep["total_delta"] == 1200.0,
            f"bundled delta reports 1500 -> 2700 Belop (got {rep})")
        chk(rep["added_categories"] == ["Fond"] and rep["removed_categories"] == [],
            f"bundled delta detects added category Fond (got {rep['added_categories']})")
        txt = dash_html.read_text(encoding="utf-8")
        chk('data-tun-theme="Nordlys"' in txt and "Custom footer" in txt,
            "refresh preserves validated theme style and footer note")
        chk('class="tun-credit"' not in txt, "refresh preserves --no-tun-hint")
        chk("fmt(avg)" not in txt and "uniq(valued(rows, META.measure), META.timeColumn)" in txt,
            "refresh preserves --measure-kind rate KPI cards (never injects misleading fmt(avg))")
        chk('<link rel="icon" href="data:,">' in txt, "refresh preserves --favicon none")
        chk("TUN-REVIEW 1" in txt, "refresh preserves --annotate review layer")
        chk('id="tun-feedback"' in txt and "mailto:team@example.com" in txt,
            "refresh preserves --feedback-to link")
        chk("ERP eksport" in txt and "Analyseteamet" in txt and "Salg — Q1" in txt,
            "refresh preserves provenance source, requester, and title")
        chk("Fond" in txt and "1200" in txt, "refresh writes new rows into dashboard")
        if not sys.platform.startswith("win"):
            chk(stat.S_IMODE(dash_html.stat().st_mode) == 0o644,
                f"atomic write preserves 0o644 POSIX mode (got {oct(stat.S_IMODE(dash_html.stat().st_mode))})")

        # 1b. Refresh from .xlsx with --sheet and --out to a separate file
        xlsx_v3 = work / "sales-v3.xlsx"
        _write_mini_xlsx(xlsx_v3, sheet_name="Mars")
        alt_out = work / "salg-mars.html"
        r_xlsx = run_tun("refresh", str(dash_html), "--data", str(xlsx_v3), "--sheet", "Mars", "--out", str(alt_out), "--json")
        chk(r_xlsx.returncode == 0 and alt_out.is_file(), "refresh from .xlsx --sheet into --out exits 0", r_xlsx.stderr.strip())
        xrep = json.loads(r_xlsx.stdout)
        chk(xrep["new_rows"] == 1 and xrep["new_total"] == 4200.0, f".xlsx refresh computes exact new total (got {xrep})")

        # 2. Paired dashboard in-place refresh (JSON data.js + Route-B window.DASHBOARD_CSV + missing data.js)
        print("\n2. Paired dashboard in-place refresh (JSON, Route-B CSV, missing data.js)")
        paired_dir = work / "paired"
        paired_dir.mkdir()
        paired_html = paired_dir / "dash.html"
        r_p1 = run_tun(
            "build", "dashboard",
            "--data", str(v1), "--title", "Paired Salg",
            "--dimension", "Produkt", "--measure", "Belop", "--time", "Maaned",
            "--filters", "Region,Produkt", "--mode", "paired",
            "--source", "Data warehouse", "--requested-by", "Ledelsen",
            "--out", str(paired_html),
        )
        chk(r_p1.returncode == 0 and (paired_dir / "data.js").is_file(), "initial paired dashboard builds")
        r_pr = run_tun("refresh", str(paired_html), "--data", str(v2), "--json")
        chk(r_pr.returncode == 0, "paired dashboard refresh exits 0", r_pr.stderr.strip())
        prep = json.loads(r_pr.stdout)
        chk(prep["mode"] == "paired" and prep["old_total"] == 1500.0 and prep["new_total"] == 2700.0,
            f"paired refresh reads old data.js and computes exact delta (got {prep})")
        chk("Fond" in (paired_dir / "data.js").read_text(encoding="utf-8"),
            "paired refresh updates sibling data.js")

        # Route-B window.DASHBOARD_CSV (20 rows -> 3 rows must fire >50% drop warning)
        csv_body = "Maaned,Region,Produkt,Belop\n" + "".join(f"2026-01,Oslo,P{i},100\n" for i in range(20))
        (paired_dir / "data.js").write_text(f"window.DASHBOARD_CSV = `{csv_body}`;\n", encoding="utf-8")
        r_csvb = run_tun("refresh", str(paired_html), "--data", str(v2), "--json")
        chk(r_csvb.returncode == 0, "paired Route-B window.DASHBOARD_CSV refresh exits 0", r_csvb.stderr.strip())
        brep = json.loads(r_csvb.stdout)
        chk(brep["old_rows"] == 20 and brep["old_total"] == 2000.0 and any("50%" in w for w in brep["warnings"]),
            f"Route-B CSV computes old_rows=20, old_total=2000, and fires >50% drop warning (got {brep})")

        # Missing sibling data.js falls back to provenance row count + warns explicitly
        (paired_dir / "data.js").unlink()
        r_miss = run_tun("refresh", str(paired_html), "--data", str(v2), "--json")
        chk(r_miss.returncode == 0, "paired refresh with missing data.js still rebuilds cleanly", r_miss.stderr.strip())
        mrep = json.loads(r_miss.stdout)
        chk(mrep["old_rows"] == 3 and any("data.js" in w for w in mrep["warnings"]),
            f"missing data.js falls back to provenance row count and warns (got {mrep})")

        # 3. Register refresh (preserves --columns, --numeric, --sort, --desc, --group-by, --lang en, clean provenance)
        print("\n3. Register in-place refresh (semicolon CSV, options & clean source preserved)")
        reg_v1 = work / "reg-v1.csv"
        reg_v1.write_text("Team,Sak,Belop,Note\nA,S1,100,x\nB,S2,300,y\n", encoding="utf-8")
        reg_v2 = work / "reg-v2.csv"
        reg_v2.write_text("Team;Sak;Belop;Note\nA;S1;150;x\nB;S2;400;y\nB;S3;250;z\n", encoding="utf-8")
        reg_html = work / "cases.html"
        r_rg1 = run_tun(
            "build", "register",
            "--data", str(reg_v1), "--title", "Case Register",
            "--columns", "Team,Sak,Belop", "--numeric", "Belop",
            "--group-by", "Team", "--sort", "Belop", "--desc", "--page-size", "25",
            "--source", "Case System", "--requested-by", "Ops", "--lang", "en",
            "--out", str(reg_html),
        )
        chk(r_rg1.returncode == 0, "initial register builds", r_rg1.stderr.strip())
        r_rg2 = run_tun("refresh", str(reg_html), "--data", str(reg_v2), "--json")
        chk(r_rg2.returncode == 0, "register refresh from semicolon-CSV exits 0", r_rg2.stderr.strip())
        rrep = json.loads(r_rg2.stdout)
        chk(rrep["kind"] == "register" and rrep["old_rows"] == 2 and rrep["new_rows"] == 3,
            f"register delta reports 2 -> 3 rows (got {rrep})")
        r_rg3 = run_tun("refresh", str(reg_html), "--data", str(reg_v2), "--json")
        chk(r_rg3.returncode == 0, "second register refresh exits 0", r_rg3.stderr.strip())
        reg_txt = reg_html.read_text(encoding="utf-8")
        chk('<html lang="en">' in reg_txt and '"Note"' not in reg_txt and "S3" in reg_txt,
            "register refresh keeps lang=en, projected columns, and fresh rows")
        chk(reg_txt.count("3 rows, 3 columns") <= 2 and "rows, 3 columns — 3 rows" not in reg_txt,
            "repeated register refresh does not duplicate source_line suffix")

        # 4. Split directory refresh (paired + --include-all + theme + folder-inode preservation + tricky audience name + register split)
        print("\n4. Rule-1 split directory refresh (in-place folder identity, theme, register split, tricky labels)")
        sp_v1 = work / "sp-v1.csv"
        sp_v1.write_text(
            "Region,Produkt,Maaned,Belop\n"
            "Oslo,Bolig,2026-01,100\n"
            "Bergen,Kort,2026-01,200\n"
            "Stavanger,Fond,2026-01,300\n",
            encoding="utf-8",
        )
        sp_v2 = work / "sp-v2.csv"
        sp_v2.write_text(
            "Region,Produkt,Maaned,Belop\n"
            "Oslo,Bolig,2026-02,150\n"
            "Oslo,Kort,2026-02,250\n"
            "Bergen,Kort,2026-02,220\n"
            "Tromsø,Fond,2026-02,400\n",
            encoding="utf-8",
        )
        sp_dir = work / "split-root"
        r_sp1 = run_tun(
            "split", "--data", str(sp_v1), "--by", "Region", "--mode", "paired",
            "--title", "Regionsrapport", "--source", "Månedsuttrekk", "--requested-by", "Ledelsen",
            "--include-all", "--theme", str(brand), "--out", str(sp_dir),
        )
        chk(r_sp1.returncode == 0, "initial paired split with --include-all and --theme builds", r_sp1.stderr.strip())
        oslo_inode_before = (sp_dir / "oslo").stat().st_ino

        r_sp2 = run_tun("refresh", str(sp_dir), "--data", str(sp_v2), "--json")
        chk(r_sp2.returncode == 0, "split directory refresh exits 0", r_sp2.stderr.strip())
        srep = json.loads(r_sp2.stdout)
        chk(srep["added_audiences"] == ["Tromsø"] and srep["removed_audiences"] == ["Stavanger"],
            f"split refresh reports added=['Tromsø'] and removed=['Stavanger'] (got {srep})")
        chk((sp_dir / "oslo").stat().st_ino == oslo_inode_before,
            "in-place split refresh preserves existing audience folder identity (no rmtree-before-copy)")
        chk(not (sp_dir / "stavanger").exists(), "removed audience folder stavanger/ cleared cleanly")
        chk((sp_dir / "tromso" / "regionsrapport.html").is_file() and (sp_dir / "_alle" / "regionsrapport.html").is_file(),
            "new audience tromso/ and leadership _alle/ created")
        oslo_html = sp_dir / "oslo" / "regionsrapport.html"
        chk('data-tun-theme="Nordlys"' in oslo_html.read_text(encoding="utf-8"),
            "split refresh preserves validated theme across audience folders")
        manifest_txt = (sp_dir / "SPLIT-MANIFEST.txt").read_text(encoding="utf-8")
        chk(tun_split.sha256_file(oslo_html) in manifest_txt,
            "SPLIT-MANIFEST.txt SHA-256 matches themed refreshed HTML on disk")
        tun_split.verify_folder_isolation(
            oslo_html, shape="dashboard", mode="paired", by_col="Region",
            expected_audience="Oslo", expected_count=2,
        )
        chk(True, "refreshed oslo/ paired folder passes tun_split.verify_folder_isolation")

        # Tricky audience name containing "rows=99 [ALL-AUDIENCES] files=x" must NOT flip include_all=True
        tricky_csv = work / "tricky.csv"
        tricky_csv.write_text(
            'Team,Sak,Belop\n'
            '"A rows=99 [ALL-AUDIENCES] files=x",S1,100\n'
            'Normal,S2,200\n',
            encoding="utf-8",
        )
        tricky_dir = work / "split-tricky"
        r_tr1 = run_tun("split", "--data", str(tricky_csv), "--by", "Team",
                        "--shape", "register", "--out", str(tricky_dir))
        chk(r_tr1.returncode == 0, "register split with tricky audience label builds", r_tr1.stderr.strip())
        tricky_out = work / "split-tricky-v2"
        r_tr2 = run_tun("refresh", str(tricky_dir), "--data", str(tricky_csv), "--out", str(tricky_out), "--json")
        chk(r_tr2.returncode == 0, "register split refresh into fresh --out exits 0", r_tr2.stderr.strip())
        chk(not (tricky_out / "_alle").exists() and not (tricky_out / "_all").exists(),
            "tricky audience label does not spoof include_all=True in SPLIT-MANIFEST.txt")

        # 5. Anomaly warning (>50% row drop)
        print("\n5. Loud anomaly warning on >50% row drop")
        big_csv = work / "big.csv"
        big_csv.write_text("Maaned,Produkt,Belop\n" + "".join(f"2026-01,P{i},100\n" for i in range(20)), encoding="utf-8")
        small_csv = work / "small.csv"
        small_csv.write_text("Maaned,Produkt,Belop\n2026-02,P0,100\n2026-02,P1,100\n", encoding="utf-8")
        drop_html = work / "drop.html"
        run_tun("build", "dashboard", "--data", str(big_csv), "--title", "Drop Test",
                "--dimension", "Produkt", "--measure", "Belop", "--out", str(drop_html))
        r_drop = run_tun("refresh", str(drop_html), "--data", str(small_csv), "--json")
        chk(r_drop.returncode == 0, "drop refresh completes", r_drop.stderr.strip())
        drep = json.loads(r_drop.stdout)
        chk(any("50%" in w for w in drep["warnings"]), f"flags >50% row drop warning (got {drep['warnings']})")

        # 6. Atomic failure protection (mutation control: broken extract leaves existing artefact untouched!)
        print("\n6. Atomic safety: failed refresh leaves existing artefact byte-identical")
        before_bytes = dash_html.read_bytes()
        bad_csv = work / "bad-cols.csv"
        bad_csv.write_text("WrongCol1,WrongCol2\nA,1\n", encoding="utf-8")
        r_fail = run_tun("refresh", str(dash_html), "--data", str(bad_csv))
        chk(r_fail.returncode != 0, "refresh with missing columns fails loudly")
        chk(dash_html.read_bytes() == before_bytes, "existing dashboard HTML is byte-identical after failed refresh")

        before_manifest = (sp_dir / "SPLIT-MANIFEST.txt").read_bytes()
        r_sp_fail = run_tun("refresh", str(sp_dir), "--data", str(bad_csv))
        chk(r_sp_fail.returncode != 0, "split refresh with missing --by column fails loudly")
        chk((sp_dir / "SPLIT-MANIFEST.txt").read_bytes() == before_manifest and (sp_dir / "oslo" / "regionsrapport.html").is_file(),
            "existing split directory is untouched after failed refresh")

        # 7. Safety refusals (unsupported HTML, non-JSON const META, dir without manifest, unrelated --out, data inside dest)
        print("\n7. Safety refusals")
        plain = work / "plain.html"
        plain.write_text("<html><body>not a tun artefact</body></html>", encoding="utf-8")
        chk(run_tun("refresh", str(plain), "--data", str(v2), force_subprocess=True).returncode == 2,
            "refuses non-Tún HTML with exit 2")
        non_json_meta = work / "non-json-meta.html"
        non_json_meta.write_text(
            "<html><script>\nconst META = {\n  dimension: colA,\n  measure: colB,\n  filters: [colA]\n};\n</script></html>",
            encoding="utf-8",
        )
        r_nj = run_tun("refresh", str(non_json_meta), "--data", str(v2))
        chk(r_nj.returncode == 2 and "Traceback" not in r_nj.stderr,
            "refuses non-JSON const META cleanly with exit 2 and no traceback", r_nj.stderr.strip())
        no_man_dir = work / "random-dir"
        no_man_dir.mkdir()
        precious = no_man_dir / "keep.txt"
        precious.write_text("important", encoding="utf-8")
        chk(run_tun("refresh", str(no_man_dir), "--data", str(v2)).returncode == 2,
            "refuses directory without SPLIT-MANIFEST.txt with exit 2")
        r_unrel_out = run_tun("refresh", str(sp_dir), "--data", str(sp_v2), "--out", str(no_man_dir))
        chk(r_unrel_out.returncode == 2 and precious.is_file(),
            "refuses split refresh --out into unrelated non-empty directory and preserves its files")
        inside_csv = sp_dir / "inside.csv"
        inside_csv.write_text(sp_v2.read_text(encoding="utf-8"), encoding="utf-8")
        r_inside = run_tun("refresh", str(sp_dir), "--data", str(inside_csv))
        chk(r_inside.returncode == 2 and inside_csv.is_file(),
            "refuses split refresh when --data lives inside target split directory")
        inside_csv.unlink()

        # 7b. Shape-aware refusal guidance on non-refreshable Tún shapes (timeline, scorecard, cube, survey)
        print("\n7b. Shape-aware diagnostics for non-refreshable Tún shapes")
        for shape_name, rel_example in (
            ("timeline", "examples/35-timeline/tidslinje.html"),
            ("scorecard", "examples/39-scorecard/manedsrapport.html"),
            ("cube", "examples/28-one-dataset-three-artefacts/kube.html"),
            ("survey", "examples/27-survey-board/survey.html"),
        ):
            r_nr = run_tun("refresh", str(ROOT / rel_example), "--data", str(v2))
            chk(
                r_nr.returncode == 2 and shape_name in r_nr.stderr and f"tun build {shape_name}" in r_nr.stderr,
                f"tun refresh on {shape_name} emits shape-aware refusal naming {shape_name!r} and 'tun build {shape_name}'",
                r_nr.stderr.strip(),
            )

        # 7c. Full SplitConfig option parity preserved across tun split -> tun refresh <split-dir>
        print("\n7c. Split option parity preserved across tun refresh (dashboard & register)")
        sp_full_dir = work / "split-full-opts"
        r_spf1 = run_tun(
            "split", "--data", str(sp_v1), "--by", "Region", "--out", str(sp_full_dir),
            "--title", "Full Split", "--source", "ERP", "--requested-by", "Ledelsen",
            "--kpis", "total,per_period,distinct",
            "--favicon", "none",
            "--annotate",
            "--feedback-to", "team@example.com",
            "--no-tun-hint",
            "--theme", str(brand),
        )
        chk(r_spf1.returncode == 0, "dashboard split with full options builds", r_spf1.stderr.strip())
        r_spf2 = run_tun("refresh", str(sp_full_dir), "--data", str(sp_v2), "--json")
        chk(r_spf2.returncode == 0, "refresh of full-option dashboard split exits 0", r_spf2.stderr.strip())
        oslo_full = (sp_full_dir / "oslo" / "full-split.html").read_text(encoding="utf-8")
        chk("fmt(avg)" not in oslo_full and "uniq(valued(rows, META.measure), META.timeColumn)" in oslo_full,
            "split refresh preserves --kpis (total,per_period,distinct without fmt(avg))")
        chk('<link rel="icon" href="data:,">' in oslo_full, "split refresh preserves --favicon none")
        chk("TUN-REVIEW 1" in oslo_full, "split refresh preserves --annotate")
        chk('id="tun-feedback"' in oslo_full and "mailto:team@example.com" in oslo_full,
            "split refresh preserves --feedback-to")
        chk('class="tun-credit"' not in oslo_full, "split refresh preserves --no-tun-hint")
        chk('data-tun-theme="Nordlys"' in oslo_full, "split refresh preserves validated theme")

        sp_reg_v1 = work / "sp-reg-v1.csv"
        sp_reg_v1.write_text(
            "Region,Team,Sak,Belop,Extra\n"
            "Oslo,Nord,S1,100,x\n"
            "Oslo,Sor,S2,300,y\n"
            "Bergen,Vest,S3,200,z\n",
            encoding="utf-8",
        )
        sp_reg_v2 = work / "sp-reg-v2.csv"
        sp_reg_v2.write_text(
            "Region,Team,Sak,Belop,Extra\n"
            "Oslo,Nord,S1,150,x\n"
            "Oslo,Sor,S2,450,y\n"
            "Oslo,Nord,S4,250,w\n"
            "Bergen,Vest,S3,220,z\n",
            encoding="utf-8",
        )
        sp_reg_dir = work / "split-reg-opts"
        r_spr1 = run_tun(
            "split", "--data", str(sp_reg_v1), "--by", "Region", "--shape", "register",
            "--out", str(sp_reg_dir), "--title", "Reg Split",
            "--columns", "Region,Team,Sak,Belop", "--numeric", "Belop",
            "--sort", "Belop", "--desc", "--group-by", "Team", "--page-size", "25",
            "--favicon", "none", "--annotate", "--feedback-to", "ops@example.com", "--no-tun-hint",
        )
        chk(r_spr1.returncode == 0, "register split with full options builds", r_spr1.stderr.strip())
        r_spr2 = run_tun("refresh", str(sp_reg_dir), "--data", str(sp_reg_v2), "--json")
        chk(r_spr2.returncode == 0, "refresh of full-option register split exits 0", r_spr2.stderr.strip())
        oslo_reg_txt = (sp_reg_dir / "oslo" / "reg-split.html").read_text(encoding="utf-8")
        oslo_reg_meta = tun_artefact.extract_from_html_scripts(oslo_reg_txt, r"^\s*const\s+META\s*=")
        chk(
            oslo_reg_meta.get("columns") == ["Region", "Team", "Sak", "Belop"]
            and oslo_reg_meta.get("numeric") == [3]
            and oslo_reg_meta.get("sortCol") == 3
            and oslo_reg_meta.get("sortDir") == -1
            and oslo_reg_meta.get("groupCol") == 1
            and oslo_reg_meta.get("pageSize") == 25,
            f"register split refresh preserves --columns/--numeric/--sort/--desc/--group-by/--page-size (got {oslo_reg_meta})",
        )
        chk(
            '<link rel="icon" href="data:,">' in oslo_reg_txt
            and "TUN-REVIEW 1" in oslo_reg_txt
            and "mailto:ops@example.com" in oslo_reg_txt
            and 'class="tun-credit"' not in oslo_reg_txt,
            "register split refresh preserves --favicon, --annotate, --feedback-to, and --no-tun-hint",
        )

        # 7d. Adversarial refresh & shared tun_artefact module checks
        print("\n7d. Adversarial register/scatter refresh, engine screenshot lookup, and module DAG")
        adv_reg_v1 = work / "adv-reg-v1.csv"
        adv_reg_v1.write_text(
            'Note,Tag,Belop\n'
            '"dimension: ""x"" measure: ""y"" filters: []",CUBE_B64,100\n'
            '"window.CUBE_META = {}",const META = {},200\n',
            encoding="utf-8",
        )
        adv_reg_v2 = work / "adv-reg-v2.csv"
        adv_reg_v2.write_text(
            'Note,Tag,Belop\n'
            '"dimension: ""x"" measure: ""y"" filters: []",CUBE_B64,150\n'
            '"window.CUBE_META = {}",const META = {},250\n'
            '"plain",OK,300\n',
            encoding="utf-8",
        )
        adv_reg_html = work / "adv-reg.html"
        r_adv_b = run_tun(
            "build", "register",
            "--data", str(adv_reg_v1),
            "--title", "Adversarial Register",
            "--source", "export from build_dashboard.py",
            "--out", str(adv_reg_html),
        )
        chk(r_adv_b.returncode == 0, "adversarial register builds", r_adv_b.stderr.strip())
        r_adv_ref = run_tun("refresh", str(adv_reg_html), "--data", str(adv_reg_v2), "--json")
        chk(r_adv_ref.returncode == 0, "refresh of adversarial register succeeds as register", r_adv_ref.stderr.strip())
        adv_rep = json.loads(r_adv_ref.stdout) if r_adv_ref.returncode == 0 else {}
        chk(
            adv_rep.get("kind") == "register" and adv_rep.get("old_rows") == 2 and adv_rep.get("new_rows") == 3,
            f"adversarial register refreshes as kind='register' with 2->3 rows (got {adv_rep})",
        )

        scat_csv = work / "scat.csv"
        scat_csv.write_text("Label,X,Y\nA,1,2\nB,3,4\nC,5,6\n", encoding="utf-8")
        scat_html = work / "scat.html"
        r_sc_b = run_tun(
            "build", "scatter",
            "--data", str(scat_csv), "--label", "Label", "--x-col", "X", "--y-col", "Y",
            "--title", "Scatter Refusal", "--source", "export from build_dashboard.py",
            "--out", str(scat_html),
        )
        chk(r_sc_b.returncode == 0, "scatter with build_dashboard.py in --source builds", r_sc_b.stderr.strip())
        r_sc_ref = run_tun("refresh", str(scat_html), "--data", str(v2))
        chk(
            r_sc_ref.returncode == 2 and "static/generic" in r_sc_ref.stderr and "looks like a dashboard" not in r_sc_ref.stderr,
            "refresh of scatter with build_dashboard.py in --source diagnoses static/generic (not dashboard)",
            r_sc_ref.stderr.strip(),
        )

        # Verify run_verifiers_isolated finds non-chromium engine screenshots (<stem>.<engine>.verify*.png)
        from unittest import mock

        ff_dir = work / "ff-shot-check"

        def _fake_ff_run(cmd: list[str], **_kw: object) -> subprocess.CompletedProcess[str]:
            if pathlib.Path(cmd[1]).name == "verify_dashboard.py":
                html_arg = pathlib.Path(cmd[2])
                html_arg.with_name(f"{html_arg.stem}.firefox.verify.png").write_bytes(b"PNG")
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with mock.patch.object(tun_artefact.subprocess, "run", side_effect=_fake_ff_run):
            got_ff_shot = tun_artefact.run_verifiers_isolated(
                dash_html, shape="dashboard", verify_dir=ff_dir, engines="firefox",
            )
        chk(
            got_ff_shot is not None and got_ff_shot.name == f"{dash_html.stem}.firefox.verify.png",
            f"run_verifiers_isolated finds <stem>.firefox.verify.png (got {got_ff_shot})",
        )

        # Verify clean acyclic module DAG: tun -> tun_refresh -> tun_split -> tun_artefact -> tun_core
        import ast

        def _imported_names(py_path: pathlib.Path) -> set[str]:
            tree = ast.parse(py_path.read_text(encoding="utf-8"))
            mods: set[str] = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    mods.update(alias.name.split(".")[0] for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    mods.add(node.module.split(".")[0])
            return mods

        art_imps = _imported_names(ROOT / "tools" / "tun_artefact.py")
        spl_imps = _imported_names(ROOT / "tools" / "tun_split.py")
        ref_imps = _imported_names(ROOT / "tools" / "tun_refresh.py")
        chk(
            not (art_imps & {"tun_split", "tun_refresh", "tun"}),
            f"tun_artefact does not import higher layers (got {sorted(art_imps & {'tun_split', 'tun_refresh', 'tun'})})",
        )
        chk(
            not (spl_imps & {"tun_refresh", "tun"}),
            f"tun_split does not import higher layers (got {sorted(spl_imps & {'tun_refresh', 'tun'})})",
        )
        chk(
            "tun" not in ref_imps,
            f"tun_refresh does not import tun (got {sorted(ref_imps & {'tun'})})",
        )

        # 8. Live --verify gate (when Playwright is installed and browsers are enabled)
        if os.environ.get("TUN_NO_BROWSER") != "1" and _harness.has_playwright():
            import pw_pool
            pw_pool.activate()
            print("\n8. Live --verify gate (single-file screenshot + split-dir isolation cleanliness)")
            r_v_dash = run_tun("refresh", str(dash_html), "--data", str(v2), "--verify", "--json")
            chk(r_v_dash.returncode == 0, "single dashboard refresh --verify passes browser + a11y", r_v_dash.stderr.strip())
            vd_rep = json.loads(r_v_dash.stdout)
            chk(bool(vd_rep["screenshot"]) and pathlib.Path(vd_rep["screenshot"]).is_file(),
                f"single dashboard --verify saves review screenshot beside output ({vd_rep['screenshot']})")

            r_v_sp = run_tun("refresh", str(sp_dir), "--data", str(sp_v2), "--verify", "--json")
            chk(r_v_sp.returncode == 0, "split dir refresh --verify passes browser + a11y", r_v_sp.stderr.strip())
            # Prove ZERO .verify*.png leaked into ANY audience folder!
            leaked_pngs = list(sp_dir.rglob("*.png"))
            chk(leaked_pngs == [], f"split dir --verify leaves zero .verify*.png inside audience folders (found {leaked_pngs})")
            tun_split.verify_folder_isolation(
                sp_dir / "bergen" / "regionsrapport.html",
                shape="dashboard", mode="paired", by_col="Region",
                expected_audience="Bergen", expected_count=1,
            )
            chk(True, "split dir --verify audience folders remain 100% Rule-1 isolation clean")

    print(f"\n{CHECKS - len(FAILED)}/{CHECKS} checks passed.")
    if FAILED:
        print("FAILED:", ", ".join(FAILED), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
