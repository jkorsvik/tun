#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for the unified stdlib front-door CLI (tools/tun.py)."""
from __future__ import annotations

import json
import os
import pathlib
import shlex
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
TUN = ROOT / "tools" / "tun.py"
PY = sys.executable

CHECKS = 0
FAILED: list[str] = []


def chk(ok: bool, what: str, detail: str = "") -> bool:
    global CHECKS
    CHECKS += 1
    print(f"  {'✓' if ok else '✗'} {what}" + ("" if ok else f" — {detail}"))
    if not ok:
        FAILED.append(what)
    return ok


def section(title: str) -> None:
    print(f"\n{title}")


def run_tun(*args: str, cwd: pathlib.Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [PY, str(TUN), *args],
        capture_output=True,
        text=True,
        cwd=cwd or ROOT,
    )


def run_suggested(cmd: str, out_file: pathlib.Path) -> subprocess.CompletedProcess[str]:
    parts = shlex.split(cmd)
    if parts and parts[0] in ("python3", "python"):
        parts[0] = PY
    elif len(parts) >= 2 and parts[0] == "py" and parts[1] == "-3":
        parts = [PY, *parts[2:]]
    if "--out" in parts:
        idx = parts.index("--out")
        parts[idx + 1] = str(out_file)
    return subprocess.run(parts, capture_output=True, text=True, cwd=ROOT)


def main() -> int:
    section("1. tun.py shapes")
    res = run_tun("shapes")
    chk(res.returncode == 0, "tun.py shapes exits 0", res.stderr.strip())
    lines = [ln for ln in res.stdout.splitlines() if ln.strip()]
    # Skip header and divider lines
    data_lines = [ln for ln in lines[2:] if not ln.startswith("-")]
    shape_names = {ln.split()[0] for ln in data_lines if ln.split()}
    chk(len(shape_names) >= 25, f"lists >= 25 shapes (got {len(shape_names)})")
    for required in ("dashboard", "register", "timeline", "scorecard"):
        chk(required in shape_names, f"shapes table includes {required!r}")
    for excluded in ("size", "stamp"):
        chk(excluded not in shape_names, f"shapes table excludes helper {excluded!r}")

    section("2. tun.py inspect on salgsdata.csv (text & --json)")
    salgs = "examples/01-hello-dashboard/salgsdata.csv"
    txt = run_tun("inspect", salgs)
    chk(txt.returncode == 0, "inspect salgsdata.csv (text) exits 0", txt.stderr.strip())
    chk("776" in txt.stdout, "text output shows row count 776")
    chk("Belop" in txt.stdout, "text output lists column Belop")
    chk("dashboard" in txt.stdout, "text output recommends dashboard")

    js = run_tun("inspect", salgs, "--json")
    chk(js.returncode == 0, "inspect salgsdata.csv --json exits 0", js.stderr.strip())
    data = json.loads(js.stdout)
    for key in ("file", "rows", "columns", "recommendations", "suggested_command"):
        chk(key in data, f"JSON output contains {key!r}")
    chk(data["rows"] == 776, f"rows == 776 (got {data['rows']})")
    cols_by_name = {c["name"]: c for c in data["columns"]}
    chk("Belop" in cols_by_name, "Belop column present in JSON")
    chk(cols_by_name.get("Belop", {}).get("kind") == "numeric", "Belop detected as numeric")
    chk("min" in cols_by_name.get("Belop", {}) and "max" in cols_by_name.get("Belop", {}),
        "Belop includes min/max")
    chk(cols_by_name.get("Maaned", {}).get("kind") == "date", "Maaned detected as date")
    chk(cols_by_name.get("Region", {}).get("kind") == "categorical", "Region detected as categorical")
    rec_shapes = [r["shape"] for r in data["recommendations"]]
    chk("dashboard" in rec_shapes, f"recommends dashboard (got {rec_shapes})")
    chk(rec_shapes[0] == "dashboard", f"dashboard is top recommendation (got {rec_shapes})")
    chk(bool(data["suggested_command"]), "suggested_command is non-empty")

    with tempfile.TemporaryDirectory() as tmp:
        out_html = pathlib.Path(tmp) / "salg-suggested.html"
        exec_res = run_suggested(data["suggested_command"], out_html)
        chk(exec_res.returncode == 0, "suggested command for salgsdata.csv executes cleanly", exec_res.stderr.strip())
        chk(out_html.is_file() and out_html.stat().st_size > 1000, "suggested command writes standalone HTML")

    section("3. tun.py inspect on milepaeler.csv (--json -> timeline)")
    tl_js = run_tun("inspect", "examples/35-timeline/milepaeler.csv", "--json")
    chk(tl_js.returncode == 0, "inspect milepaeler.csv --json exits 0", tl_js.stderr.strip())
    tl_data = json.loads(tl_js.stdout)
    tl_recs = [r["shape"] for r in tl_data["recommendations"]]
    chk("timeline" in tl_recs, f"recommends timeline (got {tl_recs})")
    chk(tl_recs[0] == "timeline", f"timeline is top recommendation (got {tl_recs})")
    with tempfile.TemporaryDirectory() as tmp:
        tl_out = pathlib.Path(tmp) / "timeline-suggested.html"
        tl_exec = run_suggested(tl_data["suggested_command"], tl_out)
        chk(tl_exec.returncode == 0, "suggested command for milepaeler.csv executes cleanly", tl_exec.stderr.strip())
        chk(tl_out.is_file() and tl_out.stat().st_size > 1000, "suggested timeline HTML written")

    section("4. tun.py inspect on manedstall.csv (--json -> scorecard)")
    sc_js = run_tun("inspect", "examples/39-scorecard/manedstall.csv", "--json")
    chk(sc_js.returncode == 0, "inspect manedstall.csv --json exits 0", sc_js.stderr.strip())
    sc_data = json.loads(sc_js.stdout)
    sc_recs = [r["shape"] for r in sc_data["recommendations"]]
    chk("scorecard" in sc_recs, f"recommends scorecard (got {sc_recs})")
    chk(sc_recs[0] == "scorecard", f"scorecard is top recommendation (got {sc_recs})")
    with tempfile.TemporaryDirectory() as tmp:
        sc_out = pathlib.Path(tmp) / "scorecard-suggested.html"
        sc_exec = run_suggested(sc_data["suggested_command"], sc_out)
        chk(sc_exec.returncode == 0, "suggested command for manedstall.csv executes cleanly", sc_exec.stderr.strip())
        chk(sc_out.is_file() and sc_out.stat().st_size > 1000, "suggested scorecard HTML written")

    section("5. tun.py build dashboard (+ alias & --theme)")
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = pathlib.Path(tmp)
        out_html = tmp_dir / "built.html"
        b = run_tun(
            "build", "dashboard",
            "--data", salgs,
            "--title", "CLI Test Salg",
            "--dimension", "Produkt",
            "--measure", "Belop",
            "--time", "Maaned",
            "--filters", "Region,Produkt",
            "--out", str(out_html),
        )
        chk(b.returncode == 0, "tun.py build dashboard exits 0", b.stderr.strip())
        chk(out_html.is_file(), "output HTML file exists")
        html_text = out_html.read_text(encoding="utf-8") if out_html.is_file() else ""
        chk("<!DOCTYPE html>" in html_text or "<!doctype html>" in html_text.lower(),
            "output is valid HTML document")
        chk("CLI Test Salg" in html_text, "output contains requested title")

        # Alias resolution check
        alias_res = run_tun("build", "compare", "--help")
        chk(alias_res.returncode == 0, "alias 'compare' resolves to build_comparison.py")

        # --theme integration check (if tools/theme.py is present)
        if (ROOT / "tools" / "theme.py").is_file():
            brand = tmp_dir / "brand.json"
            brand.write_text(json.dumps({
                "name": "Nordlys",
                "accent": "#114488",
                "footer_note": "Test brand footer",
            }), encoding="utf-8")
            themed_html = tmp_dir / "themed.html"
            bt = run_tun(
                "build", "dashboard",
                "--theme", str(brand),
                "--data", salgs,
                "--title", "Themed Salg",
                "--dimension", "Produkt",
                "--measure", "Belop",
                "--out", str(themed_html),
            )
            chk(bt.returncode == 0, "tun.py build dashboard --theme exits 0", bt.stderr.strip())
            themed_text = themed_html.read_text(encoding="utf-8") if themed_html.is_file() else ""
            chk('data-tun-theme="Nordlys"' in themed_text, "theme style block injected into HTML")
            chk("#114488" in themed_text, "theme accent color applied")

    section("6. refusals on unknown shape & missing input")
    bad_shape = run_tun("build", "not_a_real_shape_xyz")
    chk(bad_shape.returncode == 2, f"unknown shape exits 2 (got {bad_shape.returncode})")
    chk("available shapes" in bad_shape.stderr.lower(), "unknown shape prints available shapes")

    helper_shape = run_tun("build", "size")
    chk(helper_shape.returncode == 2, f"helper module 'size' refused with exit 2 (got {helper_shape.returncode})")

    missing = run_tun("inspect", "examples/does-not-exist-999.csv")
    chk(missing.returncode != 0, f"missing input file exits non-zero (got {missing.returncode})")

    bad_cmd = run_tun("not_a_command")
    chk(bad_cmd.returncode == 2, f"unknown subcommand exits 2 (got {bad_cmd.returncode})")

    section("7. pyproject.toml console script entry point for uvx")
    pyproj = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    chk('tun = "tools.tun:main"' in pyproj and 'build-backend = "hatchling.build"' in pyproj,
        "pyproject.toml exposes tun = tools.tun:main via hatchling for uvx")

    section("8. tun.py auto (CSV, XLSX, --shape register, --theme)")
    sys.path.insert(0, str(ROOT / "tools"))
    import tun_split  # noqa: E402
    import zipfile

    def _make_xlsx(dest: pathlib.Path, *, sheet_name: str = "Salg",
                   strs: list[str] | None = None, rows_xml: str = "") -> None:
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
        if strs is None:
            strs = ["Region", "Produkt", "Maaned", "Belop", "Øst", "Sør", "Bolig", "Kort", "2026-01", "2026-02"]
        sst = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            + "".join(f"<si><t>{s}</t></si>" for s in strs)
            + "</sst>"
        )
        if not rows_xml:
            rows_xml = (
                '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c><c r="C1" t="s"><v>2</v></c><c r="D1" t="s"><v>3</v></c></row>'
                '<row r="2"><c r="A2" t="s"><v>4</v></c><c r="B2" t="s"><v>6</v></c><c r="C2" t="s"><v>8</v></c><c r="D2"><v>1500</v></c></row>'
                '<row r="3"><c r="A3" t="s"><v>4</v></c><c r="B3" t="s"><v>7</v></c><c r="C3" t="s"><v>9</v></c><c r="D3"><v>900</v></c></row>'
                '<row r="4"><c r="A4" t="s"><v>5</v></c><c r="B4" t="s"><v>6</v></c><c r="C4" t="s"><v>8</v></c><c r="D4"><v>2100</v></c></row>'
                '<row r="5"><c r="A5" t="s"><v>5</v></c><c r="B5" t="s"><v>7</v></c><c r="C5" t="s"><v>9</v></c><c r="D5"><v>700</v></c></row>'
            )
        sh = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            f'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>{rows_xml}</sheetData></worksheet>'
        )
        with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("[Content_Types].xml", ct)
            zf.writestr("_rels/.rels", rrels)
            zf.writestr("xl/workbook.xml", wb)
            zf.writestr("xl/_rels/workbook.xml.rels", wrels)
            zf.writestr("xl/sharedStrings.xml", sst)
            zf.writestr("xl/worksheets/sheet1.xml", sh)

    with tempfile.TemporaryDirectory() as tmp:
        td = pathlib.Path(tmp)
        brand = td / "auto-brand.json"
        brand.write_text(json.dumps({"name": "Fjord", "accent": "#226699"}), encoding="utf-8")

        auto_csv_out = td / "auto-salg.html"
        r_auto = run_tun(
            "auto", salgs, "--out", str(auto_csv_out),
            "--requested-by", "Analyseteamet", "--theme", str(brand),
        )
        chk(r_auto.returncode == 0 and auto_csv_out.is_file(), "tun auto builds dashboard from CSV with --theme", r_auto.stderr.strip())
        auto_txt = auto_csv_out.read_text(encoding="utf-8")
        chk("window.DASHBOARD_DATA=" in auto_txt and "salgsdata.csv" in auto_txt,
            "tun auto CSV output carries data and real source provenance")
        chk('data-tun-theme="Fjord"' in auto_txt and "#226699" in auto_txt,
            "tun auto --theme applies brand theme to output HTML")

        xlsx_file = td / "nordisk.xlsx"
        _make_xlsx(xlsx_file)
        # Pin source mtime to 2025-06-15T12:00:00Z to prove staged CSV preserves real Extracted timestamp.
        os.utime(xlsx_file, (1749988800, 1749988800))
        auto_xlsx_reg = td / "nordisk-reg.html"
        r_reg = run_tun("auto", str(xlsx_file), "--shape", "register", "--sheet", "Salg",
                        "--out", str(auto_xlsx_reg), "--lang", "en")
        chk(r_reg.returncode == 0 and auto_xlsx_reg.is_file(), "tun auto builds register from .xlsx --sheet", r_reg.stderr.strip())
        reg_txt = auto_xlsx_reg.read_text(encoding="utf-8")
        chk("const ROWS = " in reg_txt and "nordisk.xlsx (Salg)" in reg_txt and '<html lang="en">' in reg_txt,
            "tun auto .xlsx register keeps real provenance and lang=en")
        chk("2025-06-15" in reg_txt, "tun auto staged register preserves source mtime in Extracted provenance")

        # Semicolon-delimited Norwegian CSV -> register (must stage to comma-CSV)
        semi_csv = td / "semikolon.csv"
        semi_csv.write_text("Avdeling;Sak;Belop\nOslo;Sak A;1200\nBergen;Sak B;800\n", encoding="utf-8")
        semi_out = td / "semi-reg.html"
        r_semi = run_tun("auto", str(semi_csv), "--shape", "register", "--out", str(semi_out))
        chk(r_semi.returncode == 0 and semi_out.is_file(), "tun auto handles semicolon-CSV for --shape register", r_semi.stderr.strip())
        semi_txt = semi_out.read_text(encoding="utf-8")
        chk('"Avdeling"' in semi_txt and '"Sak"' in semi_txt and "Avdeling;Sak" not in semi_txt,
            "semicolon-CSV register splits columns cleanly instead of collapsing into 1 column")

        # 3-column minimal timeline (no Group, Owner, or Status)
        tl_csv = td / "plan.csv"
        tl_csv.write_text("Task,Start,End\nKickoff,2026-01-01,2026-02-01\nLaunch,2026-02-15,2026-04-01\n", encoding="utf-8")
        tl_out = td / "plan.html"
        r_tl = run_tun("auto", str(tl_csv), "--out", str(tl_out))
        chk(r_tl.returncode == 0 and tl_out.is_file(), "tun auto builds 3-column minimal timeline without Group/Owner/Status", r_tl.stderr.strip())

        # Numeric-answer .xlsx survey (Likert 1..5 stored as Excel numeric cells)
        survey_xlsx = td / "survey.xlsx"
        _make_xlsx(
            survey_xlsx,
            sheet_name="Svar",
            strs=["Question", "Answer", "How satisfied are you?"],
            rows_xml=(
                '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row>'
                '<row r="2"><c r="A2" t="s"><v>2</v></c><c r="B2"><v>5</v></c></row>'
                '<row r="3"><c r="A3" t="s"><v>2</v></c><c r="B3"><v>4</v></c></row>'
                '<row r="4"><c r="A4" t="s"><v>2</v></c><c r="B4"><v>5</v></c></row>'
            ),
        )
        survey_out = td / "survey.html"
        r_srv = run_tun("auto", str(survey_xlsx), "--out", str(survey_out))
        chk(r_srv.returncode == 0 and survey_out.is_file(), "tun auto builds survey from .xlsx with numeric Likert answers", r_srv.stderr.strip())

        # High-cardinality (>50 unique text categories) --shape dashboard falls back to text column
        hicard_csv = td / "hicard.csv"
        hicard_lines = ["Item,Amount"] + [f"Item-{i:03d},{i * 10}" for i in range(1, 61)]
        hicard_csv.write_text("\n".join(hicard_lines) + "\n", encoding="utf-8")
        hicard_out = td / "hicard.html"
        r_hi = run_tun("auto", str(hicard_csv), "--shape", "dashboard", "--out", str(hicard_out))
        chk(r_hi.returncode == 0 and hicard_out.is_file(), "tun auto --shape dashboard works with >50 unique categories", r_hi.stderr.strip())

        # Strict --shape validation: invalid, unsupported, or unsatisfied preconditions exit 2
        r_bad_auto = run_tun("auto", salgs, "--shape", "not_real", "--out", str(td / "bad1.html"))
        chk(r_bad_auto.returncode == 2, f"tun auto refuses invalid --shape with exit 2 (got {r_bad_auto.returncode})")
        r_unsup_auto = run_tun("auto", salgs, "--shape", "waterfall", "--out", str(td / "bad2.html"))
        chk(r_unsup_auto.returncode == 2, f"tun auto refuses unsupported --shape waterfall with exit 2 (got {r_unsup_auto.returncode})")
        no_num_csv = td / "nonum.csv"
        no_num_csv.write_text("Name,Note\nAlice,Hello\nBob,World\n", encoding="utf-8")
        r_nonum = run_tun("auto", str(no_num_csv), "--shape", "dashboard", "--out", str(td / "bad3.html"))
        chk(r_nonum.returncode == 2, f"tun auto refuses --shape dashboard when dataset has no numeric column (got {r_nonum.returncode})")

        section("9. tun.py split — Rule 1 audience isolation (bundled, paired, register, xlsx, safety)")
        # 9a. Bundled dashboard split on .xlsx with Norwegian audience names (Øst -> ost, Sør -> sor)
        split_dir = td / "split-xlsx"
        r_sp = run_tun(
            "split", "--data", str(xlsx_file), "--by", "Region", "--out", str(split_dir),
            "--title", "Regionssalg 2026", "--requested-by", "Ledelsen", "--include-all", "--json",
        )
        chk(r_sp.returncode == 0, "tun split on .xlsx with --include-all exits 0", r_sp.stderr.strip())
        sp_meta = json.loads(r_sp.stdout)
        chk(sp_meta["audiences"] == 2 and sp_meta["total_rows"] == 4, "split manifest reports 2 audiences, 4 rows")
        folders = {f["folder"]: f for f in sp_meta["folders"]}
        chk(set(folders) == {"ost", "sor", "_alle"}, f"transliterated slugs + _alle created (got {sorted(folders)})")
        chk((split_dir / "SPLIT-MANIFEST.txt").is_file(), "SPLIT-MANIFEST.txt written in parent directory")
        chk(not (split_dir / "ost" / "SPLIT-MANIFEST.txt").exists(), "manifest is NOT written inside audience folders")
        ost_html = (split_dir / "ost" / "regionssalg-2026.html").read_text(encoding="utf-8")
        sor_html = (split_dir / "sor" / "regionssalg-2026.html").read_text(encoding="utf-8")
        chk("Sør" not in ost_html and "2100" not in ost_html, "ost/ HTML contains zero Sør rows")
        chk("Øst" not in sor_html and "1500" not in sor_html, "sor/ HTML contains zero Øst rows")
        chk("2025-06-15" in ost_html, "split dashboard preserves source mtime in Extracted provenance")
        chk("Øst" in (split_dir / "_alle" / "regionssalg-2026.html").read_text(encoding="utf-8")
            and "Sør" in (split_dir / "_alle" / "regionssalg-2026.html").read_text(encoding="utf-8"),
            "_alle/ leadership folder contains all audiences")

        # 9b. Paired mode split on salgsdata.csv: per-audience HTML shell linking ./data.js + isolated data.js
        paired_dir = td / "split-paired"
        r_pair = run_tun(
            "split", "--data", salgs, "--by", "Region", "--mode", "paired",
            "--out", str(paired_dir), "--title", "Salg", "--json",
        )
        chk(r_pair.returncode == 0, "tun split --mode paired exits 0", r_pair.stderr.strip())
        p_meta = json.loads(r_pair.stdout)
        chk(p_meta["audiences"] >= 4, f"salgsdata split into >=4 regions (got {p_meta['audiences']})")
        first_folder = paired_dir / p_meta["folders"][0]["folder"]
        chk((first_folder / "salg.html").is_file() and (first_folder / "data.js").is_file(),
            "paired mode writes both HTML shell and data.js per audience folder")
        shell_txt = (first_folder / "salg.html").read_text(encoding="utf-8")
        chk('<script src="./data.js"></script>' in shell_txt and "<script>\nwindow.DASHBOARD_DATA=" not in shell_txt,
            "paired HTML shell links ./data.js and holds zero inline rows")

        # 9c. Register split + slug collision disambiguation ("Team A" vs "Team-A") + --columns omitting --by
        collide_csv = td / "collide.csv"
        collide_csv.write_text(
            "Team,Sak,Belop\n"
            "Team A,Sak-1,100\n"
            "Team-A,Sak-2,200\n",
            encoding="utf-8",
        )
        col_dir = td / "split-collide"
        r_col = run_tun("split", "--data", str(collide_csv), "--by", "Team",
                        "--shape", "register", "--out", str(col_dir), "--json")
        chk(r_col.returncode == 0, "register split disambiguates colliding slugs", r_col.stderr.strip())
        c_meta = json.loads(r_col.stdout)
        c_folders = {f["audience"]: f["folder"] for f in c_meta["folders"]}
        chk(len(set(c_folders.values())) == 2, f"distinct folders for Team A and Team-A ({c_folders})")
        chk("Sak-2" not in (col_dir / c_folders["Team A"] / "collide.html").read_text(encoding="utf-8"),
            "colliding slug folders remain strictly isolated")

        omit_dir = td / "split-omit-by"
        r_omit = run_tun(
            "split", "--data", str(collide_csv), "--by", "Team",
            "--shape", "register", "--columns", "Sak,Belop", "--numeric", "Belop",
            "--out", str(omit_dir), "--json",
        )
        chk(r_omit.returncode == 0, "register split succeeds and verifies multiset when --columns omits --by", r_omit.stderr.strip())
        omit_meta = json.loads(r_omit.stdout)
        omit_map = {f["audience"]: f["folder"] for f in omit_meta["folders"]}
        omit_a_html = (omit_dir / omit_map["Team A"] / "collide.html").read_text(encoding="utf-8")
        chk("Sak-1" in omit_a_html and "Sak-2" not in omit_a_html, "omitted-by register folder keeps only its projected rows")

        # 9d. Non-empty --out refused unless --clean; regular file at --out refused cleanly
        r_reuse = run_tun("split", "--data", str(collide_csv), "--by", "Team",
                          "--shape", "register", "--out", str(col_dir))
        chk(r_reuse.returncode == 2 and "--clean" in r_reuse.stderr,
            "refuses non-empty --out without --clean (prevents stale audience leaks)", r_reuse.stderr.strip())
        stale_marker = col_dir / "stale-audience"
        stale_marker.mkdir()
        (stale_marker / "old.html").write_text("stale", encoding="utf-8")
        r_clean = run_tun("split", "--data", str(collide_csv), "--by", "Team",
                          "--shape", "register", "--out", str(col_dir), "--clean")
        chk(r_clean.returncode == 0 and not stale_marker.exists(),
            "--clean clears stale folders before splitting", r_clean.stderr.strip())
        file_as_out = td / "not-a-dir.txt"
        file_as_out.write_text("x", encoding="utf-8")
        r_file_out = run_tun("split", "--data", str(collide_csv), "--by", "Team",
                             "--shape", "register", "--out", str(file_as_out))
        chk(r_file_out.returncode == 2 and "Traceback" not in r_file_out.stderr,
            "refuses regular file at --out with exit 2 and no traceback", r_file_out.stderr.strip())

        # --clean must refuse non-split directories (no SPLIT-MANIFEST.txt) and preserve files untouched
        unrelated_dir = td / "user-docs"
        unrelated_dir.mkdir()
        precious = unrelated_dir / "budget.xlsx"
        precious.write_text("keep-me", encoding="utf-8")
        r_unrel = run_tun("split", "--data", str(collide_csv), "--by", "Team",
                          "--shape", "register", "--out", str(unrelated_dir), "--clean")
        chk(r_unrel.returncode == 2 and "SPLIT-MANIFEST.txt" in r_unrel.stderr and precious.is_file(),
            "--clean refuses directory without SPLIT-MANIFEST.txt and preserves files", r_unrel.stderr.strip())

        # --clean must refuse a directory containing --data even if SPLIT-MANIFEST.txt exists
        same_dir = td / "contains-input"
        same_dir.mkdir()
        in_csv = same_dir / "input.csv"
        in_csv.write_text("Team,Sak,Belop\nA,S1,10\n", encoding="utf-8")
        (same_dir / "SPLIT-MANIFEST.txt").write_text("fake\n", encoding="utf-8")
        r_samedir = run_tun("split", "--data", str(in_csv), "--by", "Team",
                            "--shape", "register", "--out", str(same_dir), "--clean")
        chk(r_samedir.returncode == 2 and "contains input file" in r_samedir.stderr and in_csv.is_file(),
            "--clean refuses --out enclosing --data and preserves input file", r_samedir.stderr.strip())

        # 9e. Numeric / zero-padded / NAN --by column works in both dashboard and register --numeric
        num_by_csv = td / "num-by.csv"
        num_by_csv.write_text(
            "DeptCode,Produkt,Belop\n"
            "01,Bolig,100\n"
            "02,Kort,200\n"
            "50%,Fond,300\n"
            "NAN,Sparing,400\n",
            encoding="utf-8",
        )
        r_num_dash = run_tun("split", "--data", str(num_by_csv), "--by", "DeptCode",
                             "--shape", "dashboard", "--dimension", "Produkt", "--measure", "Belop",
                             "--out", str(td / "split-num-dash"))
        chk(r_num_dash.returncode == 0, "dashboard split handles numeric/zero-padded/percent/NAN --by values", r_num_dash.stderr.strip())
        r_num_reg = run_tun("split", "--data", str(num_by_csv), "--by", "DeptCode",
                            "--shape", "register", "--numeric", "DeptCode,Belop",
                            "--out", str(td / "split-num-reg"))
        chk(r_num_reg.returncode == 0, "register --numeric split handles numeric/zero-padded/percent/NAN --by values", r_num_reg.stderr.strip())
        chk(not tun_split._cell_matches_audience("1", "01", 1),
            "uncoerced string '1' does not match distinct audience '01'")

        # 9f. Hostile cell / hostile --source string cannot hijack isolation parser
        hostile_csv = td / "hostile.csv"
        hostile_csv.write_text(
            'Team,Note,Belop\n'
            'Alpha,"const ROWS = [[1]]",10\n'
            'Beta,"window.DASHBOARD_DATA=[]",20\n',
            encoding="utf-8",
        )
        r_hos_reg = run_tun("split", "--data", str(hostile_csv), "--by", "Team",
                            "--shape", "register", "--out", str(td / "split-hostile-reg"))
        chk(r_hos_reg.returncode == 0, "hostile cell 'const ROWS = [[1]]' does not hijack register isolation", r_hos_reg.stderr.strip())
        r_hos_pair = run_tun(
            "split", "--data", str(hostile_csv), "--by", "Team",
            "--shape", "dashboard", "--mode", "paired", "--dimension", "Note", "--measure", "Belop",
            "--source", "x window.DASHBOARD_DATA=[]", "--out", str(td / "split-hostile-pair"),
        )
        chk(r_hos_pair.returncode == 0, "hostile --source containing window.DASHBOARD_DATA=[] does not hijack paired isolation", r_hos_pair.stderr.strip())

        # 9g. Windows reserved device names + Unicode NFC/NFD normalization
        win_csv = td / "win-unicode.csv"
        win_csv.write_text(
            "Aud,Sak,Belop\n"
            "CON,S1,10\n"
            "AUX,S2,20\n"
            "Ålesund,S3,30\n"
            "A\u030alesund,S4,40\n",
            encoding="utf-8",
        )
        r_win = run_tun("split", "--data", str(win_csv), "--by", "Aud",
                        "--shape", "register", "--out", str(td / "split-win"), "--json")
        chk(r_win.returncode == 0, "split handles Windows reserved device names and NFC/NFD Unicode", r_win.stderr.strip())
        w_meta = json.loads(r_win.stdout)
        w_folders = {f["folder"]: f["rows"] for f in w_meta["folders"]}
        chk(w_folders == {"con-aud": 1, "aux-aud": 1, "alesund": 2},
            f"CON/AUX suffixed and NFC/NFD Ålesund unified into one folder (got {w_folders})")

        # 9h. Refusals: blank audience values, missing --by column, register+paired
        blank_csv = td / "blank.csv"
        blank_csv.write_text("Region,Produkt,Belop\nOslo,Kort,10\n,Kort,20\n", encoding="utf-8")
        r_blank = run_tun("split", "--data", str(blank_csv), "--by", "Region", "--out", str(td / "split-blank"))
        chk(r_blank.returncode == 2 and "row(s) 2" in r_blank.stderr,
            "refuses blank audience cell with exit 2 and row number", r_blank.stderr.strip())
        r_nocol = run_tun("split", "--data", str(blank_csv), "--by", "FinnesIkke", "--out", str(td / "split-nocol"))
        chk(r_nocol.returncode == 2, "refuses unknown --by column with exit 2")
        r_regpair = run_tun("split", "--data", str(collide_csv), "--by", "Team",
                            "--shape", "register", "--mode", "paired", "--out", str(td / "split-badmode"))
        chk(r_regpair.returncode == 2, "refuses --shape register with --mode paired")

        section("10. Mutation controls: verify_folder_isolation catches leaks, stray files, and swapped rows")
        # 10a. Planted cross-audience row in paired data.js
        tampered = td / "tampered-paired"
        tampered.mkdir()
        t_html = tampered / "salg.html"
        t_data = tampered / "data.js"
        t_html.write_text((first_folder / "salg.html").read_text(encoding="utf-8"), encoding="utf-8")
        first_aud = p_meta["folders"][0]["audience"]
        first_cnt = p_meta["folders"][0]["rows"]
        orig_data = (first_folder / "data.js").read_text(encoding="utf-8")
        t_data.write_text(orig_data.replace(f'"{first_aud}"', '"LEAKED-REGION"', 1), encoding="utf-8")
        caught_paired = False
        try:
            tun_split.verify_folder_isolation(
                t_html, shape="dashboard", mode="paired", by_col="Region",
                expected_audience=first_aud, expected_count=first_cnt,
            )
        except ValueError as exc:
            caught_paired = "LEAKED-REGION" in str(exc)
        chk(caught_paired, "verify_folder_isolation catches planted cross-audience row in paired data.js")

        # 10b. Planted cross-audience row in bundled dashboard HTML
        t_bundled_dir = td / "tampered-bundled"
        t_bundled_dir.mkdir()
        tb_html = t_bundled_dir / "regionssalg-2026.html"
        tb_html.write_text(ost_html.replace('"Øst"', '"LEAKED"', 1), encoding="utf-8")
        caught_bundled = False
        try:
            tun_split.verify_folder_isolation(
                tb_html, shape="dashboard", mode="bundled", by_col="Region",
                expected_audience="Øst", expected_count=2,
            )
        except ValueError as exc:
            caught_bundled = "LEAKED" in str(exc)
        chk(caught_bundled, "verify_folder_isolation catches planted cross-audience row in bundled HTML")

        # 10c. Stray file inside audience folder (e.g. stale data.js left in a bundled folder)
        t_stray_dir = td / "tampered-stray"
        t_stray_dir.mkdir()
        ts_html = t_stray_dir / "regionssalg-2026.html"
        ts_html.write_text(ost_html, encoding="utf-8")
        (t_stray_dir / "data.js").write_text("window.DASHBOARD_DATA=[];\n", encoding="utf-8")
        caught_stray = False
        try:
            tun_split.verify_folder_isolation(
                ts_html, shape="dashboard", mode="bundled", by_col="Region",
                expected_audience="Øst", expected_count=2,
            )
        except ValueError as exc:
            caught_stray = "unexpected files" in str(exc)
        chk(caught_stray, "verify_folder_isolation catches stray file in audience folder")

        # 10d. Swapped row in register when by_col was omitted from --columns
        t_omit_dir = td / "tampered-omit"
        t_omit_dir.mkdir()
        to_html = t_omit_dir / "collide.html"
        to_html.write_text(omit_a_html.replace("Sak-1", "Sak-2"), encoding="utf-8")
        caught_omit = False
        try:
            tun_split.verify_folder_isolation(
                to_html, shape="register", mode="bundled", by_col="Team",
                expected_audience="Team A", expected_count=1,
                expected_rows=[{"Team": "Team A", "Sak": "Sak-1", "Belop": "100"}],
            )
        except ValueError as exc:
            caught_omit = "row mismatch" in str(exc)
        chk(caught_omit, "verify_folder_isolation catches swapped row when register --columns omits --by")

    print(f"\n{CHECKS - len(FAILED)}/{CHECKS} checks passed.")
    if FAILED:
        print("FAILED:", ", ".join(FAILED), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
