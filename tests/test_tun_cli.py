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
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _harness  # noqa: E402

ROOT = _harness.ROOT
TOOLS = _harness.TOOLS
TUN = TOOLS / "tun.py"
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


def run_tun(*args: str, cwd: pathlib.Path | None = None,
            force_subprocess: bool = False) -> subprocess.CompletedProcess[str]:
    if force_subprocess:
        return subprocess.run(
            [PY, str(TUN), *args],
            capture_output=True,
            text=True,
            cwd=cwd or ROOT,
        )
    return _harness.run_script_inproc(TUN, list(args), cwd=cwd or ROOT, patch_tools=True)


def run_suggested(cmd: str, out_file: pathlib.Path) -> subprocess.CompletedProcess[str]:
    parts = shlex.split(cmd)
    if parts and parts[0] in ("python3", "python"):
        parts[0] = PY
    elif len(parts) >= 2 and parts[0] == "py" and parts[1] == "-3":
        parts = [PY, *parts[2:]]
    if "--out" in parts:
        idx = parts.index("--out")
        parts[idx + 1] = str(out_file)
    if len(parts) >= 2 and parts[0] == PY:
        script = (ROOT / parts[1]).resolve()
        if script.parent == TOOLS.resolve() and script.suffix == ".py":
            return _harness.run_script_inproc(script, parts[2:], cwd=ROOT, patch_tools=True)
    return subprocess.run(parts, capture_output=True, text=True, cwd=ROOT)


def main() -> int:
    section("1. tun.py shapes")
    res = run_tun("shapes", force_subprocess=True)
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
    import tun_artefact  # noqa: E402
    import tun_core  # noqa: E402
    import tun_split  # noqa: E402
    from unittest import mock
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

        section("11. tun auto & tun inspect fixes (scorecard, timeline, register --numeric, survey --segments, dir index, --against, --sheet)")
        # 11a. English scorecard (KPI,Period,Actual,Target,Unit,Direction)
        en_sc_csv = td / "en-scorecard.csv"
        en_sc_csv.write_text(
            "KPI,Period,Actual,Target,Unit,Direction\n"
            "NPS,2026-01,72,75,points,up\n"
            "NPS,2026-02,76,75,points,up\n"
            "Churn,2026-01,4.5,4.0,%,down\n"
            "Churn,2026-02,3.8,4.0,%,down\n",
            encoding="utf-8",
        )
        en_sc_insp = run_tun("inspect", str(en_sc_csv), "--json")
        chk(en_sc_insp.returncode == 0, "inspect English scorecard exits 0", en_sc_insp.stderr.strip())
        en_sc_recs = [r["shape"] for r in json.loads(en_sc_insp.stdout)["recommendations"]]
        chk(en_sc_recs[0] == "scorecard", f"English scorecard recommends scorecard #1 (got {en_sc_recs})")
        en_sc_out = td / "en-scorecard.html"
        r_en_sc = run_tun("auto", str(en_sc_csv), "--out", str(en_sc_out), "--lang", "en")
        chk(r_en_sc.returncode == 0 and en_sc_out.is_file(),
            "tun auto builds English scorecard with auto-detected --unit-col and --direction-col",
            r_en_sc.stderr.strip())
        en_sc_txt = en_sc_out.read_text(encoding="utf-8") if en_sc_out.is_file() else ""
        chk('class="spark"' in en_sc_txt and "points" in en_sc_txt and "NPS" in en_sc_txt,
            "English scorecard output contains sparklines, unit, and KPI names")

        # 11b. Non-period KPI table must NOT crash as scorecard
        non_period_kpi = td / "kpi-quarterly.csv"
        non_period_kpi.write_text(
            "KPI,Quarter,Actual,Target,Unit\n"
            "NPS,2026-Q1,72,75,points\n"
            "NPS,2026-Q2,76,75,points\n"
            "Churn,2026-Q1,4.5,4.0,%\n",
            encoding="utf-8",
        )
        np_insp = run_tun("inspect", str(non_period_kpi), "--json")
        np_recs = [r["shape"] for r in json.loads(np_insp.stdout)["recommendations"]]
        chk("scorecard" not in np_recs, f"non-period KPI table does not recommend scorecard (got {np_recs})")
        np_out = td / "kpi-quarterly.html"
        r_np = run_tun("auto", str(non_period_kpi), "--out", str(np_out))
        chk(r_np.returncode == 0 and np_out.is_file(),
            "tun auto builds non-period KPI table cleanly without crashing scorecard", r_np.stderr.strip())

        # 11c. 80-row 2-date ERP table must pick dashboard, NOT crashing timeline (MAX_ROWS=60)
        erp_csv = td / "erp-80.csv"
        erp_lines = ["OrderDate,ShipDate,Region,Produkt,Belop"]
        for i in range(80):
            day = (i % 20) + 1
            reg = ("Oslo", "Bergen", "Trondheim", "Stavanger")[i % 4]
            prod = ("Bolig", "Kort", "Fond")[i % 3]
            erp_lines.append(f"2026-01-{day:02d},2026-01-{day + 3:02d},{reg},{prod},{(i + 1) * 100}")
        erp_csv.write_text("\n".join(erp_lines) + "\n", encoding="utf-8")
        erp_insp = run_tun("inspect", str(erp_csv), "--json")
        erp_recs = [r["shape"] for r in json.loads(erp_insp.stdout)["recommendations"]]
        chk(erp_recs[0] == "dashboard" and "timeline" not in erp_recs,
            f"80-row 2-date ERP table picks dashboard and skips timeline (got {erp_recs})")
        erp_out = td / "erp-80.html"
        r_erp = run_tun("auto", str(erp_csv), "--out", str(erp_out))
        chk(r_erp.returncode == 0 and erp_out.is_file() and "window.DASHBOARD_DATA=" in erp_out.read_text(encoding="utf-8"),
            "tun auto builds dashboard on 80-row 2-date ERP table without crashing timeline", r_erp.stderr.strip())

        # 11d. Norwegian timeline (Oppgave,Start,Slutt,Gruppe,Ansvarlig,Status)
        no_tl_csv = td / "no-timeline.csv"
        no_tl_csv.write_text(
            "Oppgave,Start,Slutt,Gruppe,Ansvarlig,Status\n"
            "Oppstart,2026-01-05,2026-01-20,Fase 1,Innsikt,Ferdig\n"
            "Leveranse,2026-01-21,2026-02-15,Fase 2,Utvikling,Pagaende\n",
            encoding="utf-8",
        )
        no_tl_out = td / "no-timeline.html"
        r_no_tl = run_tun("auto", str(no_tl_csv), "--out", str(no_tl_out))
        chk(r_no_tl.returncode == 0 and no_tl_out.is_file(),
            "tun auto builds Norwegian timeline with Gruppe/Ansvarlig/Status", r_no_tl.stderr.strip())
        no_tl_txt = no_tl_out.read_text(encoding="utf-8") if no_tl_out.is_file() else ""
        chk('class="tl-bar"' in no_tl_txt and "Fase 1" in no_tl_txt and "Innsikt" in no_tl_txt and "Pagaende" in no_tl_txt,
            "Norwegian timeline preserves Gruppe, Ansvarlig, and Status columns")

        # 11e. Register auto-passes --numeric so numeric columns right-align and sort numerically
        reg_num_out = td / "reg-numeric.html"
        r_reg_num = run_tun("auto", str(semi_csv), "--shape", "register", "--out", str(reg_num_out))
        chk(r_reg_num.returncode == 0 and reg_num_out.is_file(),
            "tun auto --shape register succeeds with numeric columns", r_reg_num.stderr.strip())
        reg_num_txt = reg_num_out.read_text(encoding="utf-8")
        reg_meta = tun_artefact.extract_from_html_scripts(reg_num_txt, r"^\s*const\s+META\s*=")
        chk(reg_meta.get("numeric") == [2] and 'class="num"' in reg_num_txt,
            f"tun auto --shape register passes --numeric (META.numeric={reg_meta.get('numeric')})")

        # 11f. Survey auto-passes --segments for low-cardinality categorical columns
        srv_csv = "examples/27-survey-board/survey.csv"
        srv_insp = json.loads(run_tun("inspect", srv_csv, "--json").stdout)
        chk("--segments" in srv_insp["suggested_command"] and "Enhet,Rolle" in srv_insp["suggested_command"],
            f"inspect survey.csv includes --segments Enhet,Rolle (got {srv_insp['suggested_command']})")
        srv_auto_out = td / "auto-survey.html"
        r_srv_auto = run_tun("auto", srv_csv, "--out", str(srv_auto_out))
        chk(r_srv_auto.returncode == 0 and srv_auto_out.is_file(),
            "tun auto builds survey.csv with --segments", r_srv_auto.stderr.strip())
        srv_payload = tun_artefact.extract_from_html_scripts(srv_auto_out.read_text(encoding="utf-8"), r"^\s*var\s+SURVEY\s*=")
        chk(srv_payload.get("segments") == ["Enhet", "Rolle"],
            f"survey output carries segments ['Enhet', 'Rolle'] (got {srv_payload.get('segments')})")

        # 11g. tun auto <dir> builds folder index via build_index.py
        idx_folder = td / "report-folder"
        idx_folder.mkdir()
        shutil.copy2(auto_csv_out, idx_folder / "salg.html")
        shutil.copy2(no_tl_out, idx_folder / "tidslinje.html")
        r_idx = run_tun("auto", str(idx_folder), "--title", "Rapportmappe", "--requested-by", "Ledelsen", "--lang", "en")
        idx_html = idx_folder / "index.html"
        chk(r_idx.returncode == 0 and idx_html.is_file(),
            "tun auto <dir> builds <dir>/index.html via build_index.py", r_idx.stderr.strip())
        idx_txt = idx_html.read_text(encoding="utf-8") if idx_html.is_file() else ""
        chk("Rapportmappe" in idx_txt and "salg.html" in idx_txt and "tidslinje.html" in idx_txt and '<html lang="en">' in idx_txt,
            "folder index lists artefacts with title and lang=en")

        # 11h. tun auto after.csv --against before.csv builds comparison
        before_csv = td / "september.csv"
        after_csv = td / "oktober.csv"
        before_csv.write_text("Region,Omsetning\nOslo,1000\nBergen,600\n", encoding="utf-8")
        after_csv.write_text("Region,Omsetning\nOslo,1250\nBergen,550\nTromsø,300\n", encoding="utf-8")
        cmp_out = td / "cmp.html"
        r_cmp = run_tun("auto", str(after_csv), "--against", str(before_csv), "--shape", "compare", "--out", str(cmp_out))
        chk(r_cmp.returncode == 0 and cmp_out.is_file(),
            "tun auto after.csv --against before.csv builds comparison artefact", r_cmp.stderr.strip())
        cmp_txt = cmp_out.read_text(encoding="utf-8") if cmp_out.is_file() else ""
        chk("window.COMPARISON_DATA =" in cmp_txt and "Tromsø" in cmp_txt and "September" in cmp_txt and "Oktober" in cmp_txt,
            "comparison output contains COMPARISON_DATA, new key Tromsø, and period labels")
        r_cmp_nosrc = run_tun("auto", str(after_csv), "--shape", "comparison", "--out", str(td / "bad-cmp.html"))
        chk(r_cmp_nosrc.returncode == 2, "tun auto refuses --shape comparison without --against")

        # 11i. tun inspect --sheet suggests executable tun.py auto <file> --sheet <name>
        sh_insp = run_tun("inspect", str(xlsx_file), "--sheet", "Salg", "--json")
        chk(sh_insp.returncode == 0, "tun inspect --sheet exits 0", sh_insp.stderr.strip())
        sh_cmd = json.loads(sh_insp.stdout)["suggested_command"]
        chk("tun.py auto" in sh_cmd and "--sheet Salg" in sh_cmd and "build_" not in sh_cmd,
            f"inspect --sheet suggests tun.py auto ... --sheet Salg (got {sh_cmd})")
        sh_out = td / "sheet-suggested.html"
        r_sh_exec = run_suggested(sh_cmd, sh_out)
        chk(r_sh_exec.returncode == 0 and sh_out.is_file(),
            "suggested command from tun inspect --sheet executes cleanly", r_sh_exec.stderr.strip())

        section("12. detect_artefact_kind(), shape-aware tun verify, and tun split --verify")
        kind_cases = [
            (auto_csv_out, "dashboard"),
            (reg_num_out, "register"),
            (no_tl_out, "timeline"),
            (en_sc_out, "scorecard"),
            (srv_auto_out, "survey"),
            (cmp_out, "comparison"),
            (idx_html, "index"),
            (split_dir, "split_dir"),
            (ROOT / "examples/28-one-dataset-three-artefacts/kube.html", "cube"),
            (ROOT / "examples/37-printable-onepager/ett-ark.html", "onepager"),
            (ROOT / "examples/23-process-diagram/tun-workflow.html", "process_diagram"),
            (ROOT / "examples/18-portable-slide-deck/maalebandet.html", "slide_deck"),
            (ROOT / "examples/60-folder-workspace/mappe-arbeidsrom.html", "folder_workspace"),
        ]
        for target_p, expected_kind in kind_cases:
            got_kind = tun_artefact.detect_artefact_kind(target_p)
            chk(got_kind == expected_kind, f"detect_artefact_kind({target_p.name}) == {expected_kind!r} (got {got_kind!r})")

        # 12b. Adversarial detect_html_kind tests (HIGH #1a, #1b, #1c)
        spoof_reg_csv = td / "spoof-reg.csv"
        spoof_reg_csv.write_text(
            'Note,Code,Belop\n'
            '"dimension: ""x"" measure: ""y"" filters: []",CUBE_B64,100\n'
            '"window.CUBE_META = {}",const META = {},200\n',
            encoding="utf-8",
        )
        spoof_reg_html = td / "spoof-reg.html"
        r_sreg = run_tun(
            "build", "register",
            "--data", str(spoof_reg_csv),
            "--title", "Spoof Register",
            "--source", "export from build_dashboard.py and build_cube_dashboard.py",
            "--out", str(spoof_reg_html),
        )
        chk(r_sreg.returncode == 0 and spoof_reg_html.is_file(),
            "adversarial register with dashboard/cube tokens builds", r_sreg.stderr.strip())
        got_sreg = tun_artefact.detect_artefact_kind(spoof_reg_html)
        chk(got_sreg == "register",
            f"register with dimension:/measure:/filters:/CUBE_B64/window.CUBE_META + build_dashboard.py source detects as 'register' (got {got_sreg!r})")

        scatter_csv = td / "scatter-src.csv"
        scatter_csv.write_text("Navn,X,Y\nA,10,20\nB,30,40\nC,50,60\n", encoding="utf-8")
        scatter_html = td / "scatter-spoof.html"
        r_scat = run_tun(
            "build", "scatter",
            "--data", str(scatter_csv),
            "--label", "Navn", "--x-col", "X", "--y-col", "Y",
            "--title", "Scatter Test",
            "--source", "export from build_dashboard.py",
            "--out", str(scatter_html),
        )
        chk(r_scat.returncode == 0 and scatter_html.is_file(),
            "scatter page with --source 'export from build_dashboard.py' builds", r_scat.stderr.strip())
        got_scat = tun_artefact.detect_artefact_kind(scatter_html)
        chk(got_scat != "dashboard" and got_scat == "generic",
            f"scatter with --source 'export from build_dashboard.py' is NOT detected as dashboard (got {got_scat!r})")

        # Mutation control (runs even without Playwright): tun verify catches planted leak in split dir
        leaked_split = td / "leaked-split"
        shutil.copytree(split_dir, leaked_split)
        leaked_ost = leaked_split / "ost" / "regionssalg-2026.html"
        leaked_ost.write_text(leaked_ost.read_text(encoding="utf-8").replace('"Øst"', '"LEAKED-AUD"', 1), encoding="utf-8")
        r_v_leak = run_tun("verify", str(leaked_split))
        chk(r_v_leak.returncode != 0 and "LEAKED-AUD" in (r_v_leak.stderr + r_v_leak.stdout),
            "tun verify <split-dir> catches planted cross-audience leak",
            (r_v_leak.stderr or r_v_leak.stdout).strip())

        # Mutation control: stray PNG inside audience folder caught by tun verify <split-dir>
        stray_split = td / "stray-png-split"
        shutil.copytree(split_dir, stray_split)
        (stray_split / "ost" / "stray.verify.png").write_bytes(b"fake")
        r_v_stray = run_tun("verify", str(stray_split))
        chk(r_v_stray.returncode != 0 and "unexpected files" in (r_v_stray.stderr + r_v_stray.stdout),
            "tun verify <split-dir> catches stray .png inside audience folder",
            (r_v_stray.stderr or r_v_stray.stdout).strip())

        # 12c. tun verify <split-dir> security hardening (HIGH #2)
        # Stray top-level file in split root (e.g., all-salaries.csv)
        stray_root_file = td / "stray-root-file"
        shutil.copytree(split_dir, stray_root_file)
        (stray_root_file / "all-salaries.csv").write_text("secret\n", encoding="utf-8")
        r_v_srf = run_tun("verify", str(stray_root_file))
        chk(r_v_srf.returncode != 0 and "all-salaries.csv" in (r_v_srf.stderr + r_v_srf.stdout),
            "tun verify <split-dir> catches stray top-level file in split root",
            (r_v_srf.stderr or r_v_srf.stdout).strip())

        # Stray top-level folder in split root (rogue/)
        stray_root_dir = td / "stray-root-dir"
        shutil.copytree(split_dir, stray_root_dir)
        (stray_root_dir / "rogue").mkdir()
        r_v_srd = run_tun("verify", str(stray_root_dir))
        chk(r_v_srd.returncode != 0 and "rogue" in (r_v_srd.stderr + r_v_srd.stdout),
            "tun verify <split-dir> catches rogue top-level folder in split root",
            (r_v_srd.stderr or r_v_srd.stdout).strip())

        # Deleted sha256 line in SPLIT-MANIFEST.txt
        stripped_sha = td / "stripped-sha"
        shutil.copytree(split_dir, stripped_sha)
        man_p = stripped_sha / "SPLIT-MANIFEST.txt"
        man_lines = [ln for ln in man_p.read_text(encoding="utf-8").splitlines() if "sha256 " not in ln]
        man_p.write_text("\n".join(man_lines) + "\n", encoding="utf-8")
        r_v_sha = run_tun("verify", str(stripped_sha))
        chk(r_v_sha.returncode != 0 and "SHA-256" in (r_v_sha.stderr + r_v_sha.stdout),
            "tun verify <split-dir> catches deleted sha256 line in SPLIT-MANIFEST.txt",
            (r_v_sha.stderr or r_v_sha.stdout).strip())

        # Deleted sha256 line on omitted-by register split ALSO caught
        stripped_omit = td / "stripped-omit-sha"
        shutil.copytree(omit_dir, stripped_omit)
        oman_p = stripped_omit / "SPLIT-MANIFEST.txt"
        oman_lines = [ln for ln in oman_p.read_text(encoding="utf-8").splitlines() if "sha256 " not in ln]
        oman_p.write_text("\n".join(oman_lines) + "\n", encoding="utf-8")
        r_v_osha = run_tun("verify", str(stripped_omit))
        chk(r_v_osha.returncode != 0 and "SHA-256" in (r_v_osha.stderr + r_v_osha.stdout),
            "tun verify <split-dir> catches deleted sha256 line on omitted-by register split",
            (r_v_osha.stderr or r_v_osha.stdout).strip())

        # Malformed folder entry line & header audience count mismatch in SPLIT-MANIFEST.txt
        bad_entry_dir = td / "bad-manifest-entry"
        shutil.copytree(split_dir, bad_entry_dir)
        bman_p = bad_entry_dir / "SPLIT-MANIFEST.txt"
        bman_p.write_text(
            bman_p.read_text(encoding="utf-8").replace("[isolated]", "[corrupted]", 1),
            encoding="utf-8",
        )
        r_v_bent = run_tun("verify", str(bad_entry_dir))
        chk(r_v_bent.returncode != 0 and "malformed" in (r_v_bent.stderr + r_v_bent.stdout).lower(),
            "parse_split_manifest fails loudly on malformed audience entry line",
            (r_v_bent.stderr or r_v_bent.stdout).strip())

        bad_cnt_dir = td / "bad-manifest-count"
        shutil.copytree(split_dir, bad_cnt_dir)
        cman_p = bad_cnt_dir / "SPLIT-MANIFEST.txt"
        cman_p.write_text(
            cman_p.read_text(encoding="utf-8").replace("across 2 audience folder(s)", "across 9 audience folder(s)"),
            encoding="utf-8",
        )
        r_v_bcnt = run_tun("verify", str(bad_cnt_dir))
        chk(r_v_bcnt.returncode != 0 and "declares 9 audience" in (r_v_bcnt.stderr + r_v_bcnt.stdout),
            "parse_split_manifest fails loudly when header audience count disagrees with parsed entries",
            (r_v_bcnt.stderr or r_v_bcnt.stdout).strip())

        # Audience literally named "omitted" with a planted cross-audience row MUST fail with cross-audience leak!
        omitted_aud_csv = td / "omitted-aud.csv"
        omitted_aud_csv.write_text(
            "Team,Sak,Belop\n"
            "omitted,S1,100\n"
            "other,S2,200\n",
            encoding="utf-8",
        )
        omitted_aud_dir = td / "split-omitted-aud"
        r_oa = run_tun(
            "split", "--data", str(omitted_aud_csv), "--by", "Team",
            "--shape", "register", "--out", str(omitted_aud_dir),
        )
        chk(r_oa.returncode == 0, "register split with audience named 'omitted' builds", r_oa.stderr.strip())
        omitted_html = omitted_aud_dir / "omitted" / "omitted-aud.html"
        omitted_html.write_text(
            omitted_html.read_text(encoding="utf-8").replace('"omitted"', '"other"', 1),
            encoding="utf-8",
        )
        r_v_oa = run_tun("verify", str(omitted_aud_dir))
        chk(
            r_v_oa.returncode != 0 and "cross-audience leak" in (r_v_oa.stderr + r_v_oa.stdout),
            "tun verify catches cross-audience leak for audience literally named 'omitted' (never swallowed)",
            (r_v_oa.stderr or r_v_oa.stdout).strip(),
        )

        # 12d. run_split staging on --verify failure & symmetric SplitConfig option validation
        def _fail_verify(*_a: object, **_kw: object) -> None:
            tun_core.die("simulated browser verify failure", code=1)

        fresh_vfail = td / "split-verify-fail-fresh"
        with mock.patch.object(tun_artefact, "run_verifiers_isolated", side_effect=_fail_verify):
            vfail_code = 0
            try:
                tun_split.run_split(
                    tun_split.SplitConfig(
                        data_path=collide_csv,
                        by_col="Team",
                        out_dir=fresh_vfail,
                        shape="register",
                        verify=True,
                    )
                )
            except SystemExit as exc:
                vfail_code = int(exc.code) if isinstance(exc.code, int) else 1
        chk(
            vfail_code != 0 and not fresh_vfail.exists(),
            "tun split --verify failure leaves fresh --out untouched (no partial folders without manifest)",
        )

        existing_vfail = td / "split-verify-fail-clean"
        shutil.copytree(col_dir, existing_vfail)
        orig_manifest_bytes = (existing_vfail / "SPLIT-MANIFEST.txt").read_bytes()
        with mock.patch.object(tun_artefact, "run_verifiers_isolated", side_effect=_fail_verify):
            vfail_clean_code = 0
            try:
                tun_split.run_split(
                    tun_split.SplitConfig(
                        data_path=collide_csv,
                        by_col="Team",
                        out_dir=existing_vfail,
                        shape="register",
                        clean=True,
                        verify=True,
                    )
                )
            except SystemExit as exc:
                vfail_clean_code = int(exc.code) if isinstance(exc.code, int) else 1
        chk(
            vfail_clean_code != 0 and (existing_vfail / "SPLIT-MANIFEST.txt").read_bytes() == orig_manifest_bytes,
            "tun split --clean --verify failure leaves existing split dir untouched",
        )

        # Symmetric SplitConfig option refusals
        r_dash_cols = run_tun(
            "split", "--data", str(collide_csv), "--by", "Team",
            "--shape", "dashboard", "--dimension", "Sak", "--measure", "Belop",
            "--columns", "Sak,Belop", "--out", str(td / "bad-dash-cols"),
        )
        chk(r_dash_cols.returncode == 2, "tun split refuses --columns with --shape dashboard")
        r_dash_ps = run_tun(
            "split", "--data", str(collide_csv), "--by", "Team",
            "--shape", "dashboard", "--dimension", "Sak", "--measure", "Belop",
            "--page-size", "25", "--out", str(td / "bad-dash-ps"),
        )
        chk(r_dash_ps.returncode == 2, "tun split refuses --page-size with --shape dashboard")
        r_neg_ps = run_tun(
            "split", "--data", str(collide_csv), "--by", "Team",
            "--shape", "register", "--page-size", "-10", "--out", str(td / "bad-neg-ps"),
        )
        chk(r_neg_ps.returncode == 2, "tun split refuses negative --page-size")
        r_reg_dim = run_tun(
            "split", "--data", str(collide_csv), "--by", "Team",
            "--shape", "register", "--dimension", "Sak", "--out", str(td / "bad-reg-dim"),
        )
        chk(r_reg_dim.returncode == 2, "tun split refuses --dimension with --shape register")

        section("13. cmd_auto column-role regression tests (HIGH #3 & LOW #4)")
        # 13a. --against on ID,Region,Antall,Omsetning picks Omsetning (NOT ID)
        cmp_b_id = td / "januar.csv"
        cmp_a_id = td / "februar.csv"
        cmp_b_id.write_text(
            "ID,Region,Antall,Omsetning\n"
            "101,Oslo,10,5000\n"
            "102,Bergen,8,3200\n",
            encoding="utf-8",
        )
        cmp_a_id.write_text(
            "ID,Region,Antall,Omsetning\n"
            "101,Oslo,12,6500\n"
            "102,Bergen,9,3900\n",
            encoding="utf-8",
        )
        cmp_id_out = td / "cmp-id.html"
        r_cmp_id = run_tun("auto", str(cmp_a_id), "--against", str(cmp_b_id), "--out", str(cmp_id_out))
        chk(r_cmp_id.returncode == 0 and cmp_id_out.is_file(),
            "tun auto --against on ID,Region,Antall,Omsetning succeeds", r_cmp_id.stderr.strip())
        cmp_id_data = tun_artefact.extract_from_html_scripts(
            cmp_id_out.read_text(encoding="utf-8"), r"^\s*window\.COMPARISON_DATA\s*="
        )
        cmp_by_k = {r["k"]: (r["b"], r["a"]) for r in cmp_id_data.get("rows", [])}
        chk(
            cmp_by_k == {"Oslo": (5000.0, 6500.0), "Bergen": (3200.0, 3900.0)},
            f"--against picks Region + Omsetning (not ID or Antall) (got {cmp_by_k!r})",
        )

        # --against prefers categorical Region over high-cardinality text Note
        cmp_txt_b = td / "txt-before.csv"
        cmp_txt_a = td / "txt-after.csv"
        cmp_txt_b.write_text(
            "Note,Region,Belop\n"
            + "".join(f"Long unique description for row number {i} before,{'Oslo' if i % 2 == 0 else 'Bergen'},100\n" for i in range(10)),
            encoding="utf-8",
        )
        cmp_txt_a.write_text(
            "Note,Region,Belop\n"
            + "".join(f"Long unique description for row number {i} after,{'Oslo' if i % 2 == 0 else 'Bergen'},150\n" for i in range(10)),
            encoding="utf-8",
        )
        cmp_txt_out = td / "cmp-txt-cat.html"
        r_cmp_tc = run_tun("auto", str(cmp_txt_a), "--against", str(cmp_txt_b), "--out", str(cmp_txt_out))
        chk(r_cmp_tc.returncode == 0 and cmp_txt_out.is_file(),
            "tun auto --against on Note,Region,Belop succeeds", r_cmp_tc.stderr.strip())
        cmp_tc_data = tun_artefact.extract_from_html_scripts(
            cmp_txt_out.read_text(encoding="utf-8"), r"^\s*window\.COMPARISON_DATA\s*="
        )
        cmp_tc_keys = {r["k"] for r in cmp_tc_data.get("rows", [])}
        chk(
            cmp_tc_keys == {"Oslo", "Bergen"},
            f"--against prefers categorical Region over text Note (got keys={sorted(cmp_tc_keys)})",
        )

        # 13b. Leading-zero IDs (Postnr='0150') & register --numeric excludes ID columns (Orgnr)
        id_reg_csv = td / "postnr-orgnr.csv"
        id_reg_csv.write_text(
            "Postnr,Orgnr,Navn,Belop\n"
            "0150,912345678,Nord AS,1200\n"
            "5003,987654321,Vest AS,3400\n",
            encoding="utf-8",
        )
        id_insp = json.loads(run_tun("inspect", str(id_reg_csv), "--json").stdout)
        id_cols_by_name = {c["name"]: c for c in id_insp["columns"]}
        chk(id_cols_by_name["Postnr"]["kind"] != "numeric",
            f"leading-zero Postnr ('0150') is NOT profiled as numeric (got {id_cols_by_name['Postnr']['kind']!r})")
        id_reg_out = td / "postnr-orgnr.html"
        r_id_reg = run_tun("auto", str(id_reg_csv), "--shape", "register", "--out", str(id_reg_out))
        chk(r_id_reg.returncode == 0 and id_reg_out.is_file(),
            "tun auto --shape register on Postnr,Orgnr,Navn,Belop succeeds", r_id_reg.stderr.strip())
        id_reg_txt = id_reg_out.read_text(encoding="utf-8")
        id_reg_meta = tun_artefact.extract_from_html_scripts(id_reg_txt, r"^\s*const\s+META\s*=")
        id_reg_rows = tun_artefact.extract_from_html_scripts(id_reg_txt, r"^\s*const\s+ROWS\s*=")
        chk(
            id_reg_meta.get("numeric") == [3],
            f"register --numeric includes ONLY Belop ([3]), excluding Postnr and Orgnr (got {id_reg_meta.get('numeric')})",
        )
        postnr_vals = [r[0] for r in id_reg_rows]
        chk(
            "0150" in postnr_vals and all(isinstance(v, str) for v in postnr_vals),
            f"register keeps leading-zero Postnr '0150' as string, not 150.0 (got {postnr_vals!r})",
        )

        # 13c. Timeline with Fra_Avdeling/Til_Avdeling text picks Opprettet/Ferdig dates; blank End skips timeline
        tl_tricky_csv = td / "tl-tricky.csv"
        tl_tricky_csv.write_text(
            "Aktivitet,Fra_Avdeling,Til_Avdeling,Opprettet,Ferdig\n"
            "Analyse,Innsikt,Drift,2026-01-05,2026-01-20\n"
            "Leveranse,Drift,Kunde,2026-01-21,2026-02-10\n",
            encoding="utf-8",
        )
        tl_tricky_insp = json.loads(run_tun("inspect", str(tl_tricky_csv), "--json").stdout)
        chk(
            "--start-col Opprettet" in tl_tricky_insp["suggested_command"]
            and "--end-col Ferdig" in tl_tricky_insp["suggested_command"],
            f"timeline picks Opprettet/Ferdig over Fra_Avdeling/Til_Avdeling (got {tl_tricky_insp['suggested_command']})",
        )
        tl_tricky_out = td / "tl-tricky.html"
        r_tl_tr = run_tun("auto", str(tl_tricky_csv), "--out", str(tl_tricky_out))
        chk(r_tl_tr.returncode == 0 and tl_tricky_out.is_file() and 'class="tl-bar"' in tl_tricky_out.read_text(encoding="utf-8"),
            "tun auto builds timeline cleanly when Fra_Avdeling/Til_Avdeling text columns exist", r_tl_tr.stderr.strip())

        tl_blank_csv = td / "tl-open-tasks.csv"
        tl_blank_csv.write_text(
            "Task,Start,End,Status\n"
            "Done task,2026-01-01,2026-01-15,Closed\n"
            "Open task,2026-01-10,,Open\n",
            encoding="utf-8",
        )
        tl_blank_insp = json.loads(run_tun("inspect", str(tl_blank_csv), "--json").stdout)
        tl_blank_recs = [r["shape"] for r in tl_blank_insp["recommendations"]]
        chk("timeline" not in tl_blank_recs,
            f"table with blank End date does NOT recommend crashing timeline (got {tl_blank_recs})")
        tl_blank_out = td / "tl-open-tasks.html"
        r_tl_bl = run_tun("auto", str(tl_blank_csv), "--out", str(tl_blank_out))
        chk(r_tl_bl.returncode == 0 and tl_blank_out.is_file(),
            "tun auto handles table with blank End date without crashing timeline", r_tl_bl.stderr.strip())

        # 13d. Scorecard with Resultat_Kommentar text picks numeric Verdi (NOT Resultat_Kommentar)
        sc_tricky_csv = td / "sc-tricky.csv"
        sc_tricky_csv.write_text(
            "Periode,KPI,Resultat_Kommentar,Verdi,Mal,Enhet\n"
            "2026-01,NPS,Bra trend,72,75,poeng\n"
            "2026-02,NPS,Over mal,78,75,poeng\n",
            encoding="utf-8",
        )
        sc_tricky_insp = json.loads(run_tun("inspect", str(sc_tricky_csv), "--json").stdout)
        chk(
            "--value-col Verdi" in sc_tricky_insp["suggested_command"]
            and "--target-col Mal" in sc_tricky_insp["suggested_command"],
            f"scorecard picks numeric Verdi/Mal over text Resultat_Kommentar (got {sc_tricky_insp['suggested_command']})",
        )
        sc_tricky_out = td / "sc-tricky.html"
        r_sc_tr = run_tun("auto", str(sc_tricky_csv), "--out", str(sc_tricky_out))
        chk(r_sc_tr.returncode == 0 and sc_tricky_out.is_file() and 'class="spark"' in sc_tricky_out.read_text(encoding="utf-8"),
            "tun auto builds scorecard cleanly when Resultat_Kommentar text column exists", r_sc_tr.stderr.strip())

        # 13e. tun auto <split-dir> refuses with exit 2 and does NOT write index.html into split root
        r_auto_sp = run_tun("auto", str(split_dir))
        chk(
            r_auto_sp.returncode == 2
            and "SPLIT-MANIFEST.txt" in r_auto_sp.stderr
            and not (split_dir / "index.html").exists(),
            "tun auto <split-dir> refuses with exit 2 and does not write index.html into split parent folder",
            r_auto_sp.stderr.strip(),
        )

        if os.environ.get("TUN_NO_BROWSER") != "1" and _harness.has_playwright():
            import pw_pool
            pw_pool.activate()
            for label, target_p in (
                ("dashboard", auto_csv_out),
                ("register", reg_num_out),
                ("timeline", no_tl_out),
                ("scorecard", en_sc_out),
                ("comparison", cmp_out),
                ("index", idx_html),
            ):
                rv = run_tun("verify", str(target_p), "--engines", "chromium")
                chk(rv.returncode == 0, f"tun verify passes on {label} HTML", (rv.stderr or rv.stdout).strip())

            # Cube and onepager verified on temp copies so examples/ stays clean
            cube_copy = td / "kube-copy.html"
            shutil.copy2(ROOT / "examples/28-one-dataset-three-artefacts/kube.html", cube_copy)
            rv_cube = run_tun("verify", str(cube_copy), "--engines", "chromium")
            chk(rv_cube.returncode == 0 and cube_copy.with_suffix(".verify.png").is_file(),
                "tun verify dispatches cube to verify_dashboard.py + verify_a11y.py",
                (rv_cube.stderr or rv_cube.stdout).strip())

            op_copy = td / "onepager-copy.html"
            shutil.copy2(ROOT / "examples/37-printable-onepager/ett-ark.html", op_copy)
            rv_op = run_tun("verify", str(op_copy), "--engines", "chromium")
            chk(rv_op.returncode == 0 and "verify_print: PASS" in rv_op.stdout,
                "tun verify dispatches onepager to core + verify_print.py + verify_a11y.py",
                (rv_op.stderr or rv_op.stdout).strip())

            # Clean split directory passes tun verify AND leaves ZERO .png in audience folders
            rv_sp = run_tun("verify", str(split_dir), "--engines", "chromium")
            chk(rv_sp.returncode == 0, "tun verify passes on clean split directory", (rv_sp.stderr or rv_sp.stdout).strip())
            chk(list(split_dir.rglob("*.png")) == [],
                f"tun verify <split-dir> leaves zero .png in audience folders (got {list(split_dir.rglob('*.png'))})")

            # tun split --verify passes, records verified_sample, and leaves zero .png in audience folders
            sp_ver_dir = td / "split-verified"
            r_sp_v = run_tun(
                "split", "--data", salgs, "--by", "Region", "--out", str(sp_ver_dir),
                "--title", "Verified Salg", "--verify", "--json",
            )
            chk(r_sp_v.returncode == 0, "tun split --verify exits 0", r_sp_v.stderr.strip())
            sp_v_meta = json.loads(r_sp_v.stdout) if r_sp_v.returncode == 0 else {}
            chk(sp_v_meta.get("verified") is True and bool(sp_v_meta.get("verified_sample")),
                f"tun split --verify records verified_sample in JSON manifest (got {sp_v_meta.get('verified_sample')!r})")
            chk(list(sp_ver_dir.rglob("*.png")) == [],
                f"tun split --verify leaves zero .png inside audience folders (got {list(sp_ver_dir.rglob('*.png'))})")

            # tun auto --shape cube --verify uses verify_dashboard.py + verify_a11y.py
            auto_cube_out = td / "auto-cube.html"
            r_ac = run_tun("auto", salgs, "--shape", "cube", "--out", str(auto_cube_out), "--verify")
            chk(r_ac.returncode == 0 and auto_cube_out.with_suffix(".verify.png").is_file() and "verify_a11y: PASS" in r_ac.stdout,
                "tun auto --shape cube --verify runs verify_dashboard.py + verify_a11y.py",
                (r_ac.stderr or r_ac.stdout).strip())

            # folder_workspace verified on a temp copy so examples/ stays clean
            ws_copy = td / "mappe-arbeidsrom-copy.html"
            shutil.copy2(ROOT / "examples/60-folder-workspace/mappe-arbeidsrom.html", ws_copy)
            rv_ws = run_tun("verify", str(ws_copy), "--engines", "chromium")
            chk(rv_ws.returncode == 0 and "(detected: folder_workspace)" in rv_ws.stdout,
                "tun verify detects folder_workspace and passes core + a11y",
                (rv_ws.stderr or rv_ws.stdout).strip())

        section("14. Wave 6 CLI wiring: workspace aliases, export-pptx, refresh --watch & --emit-schedule")
        for alias in ("workspace", "folder-workspace"):
            r_ws_alias = run_tun("build", alias, "--help")
            chk(r_ws_alias.returncode == 0, f"tun build {alias!r} resolves to build_folder_workspace.py",
                r_ws_alias.stderr.strip())

        # export-pptx end-to-end
        pptx_out = td / "maalebandet.pptx"
        r_pptx = run_tun(
            "export-pptx",
            "examples/18-portable-slide-deck/maalebandet.html",
            "--out", str(pptx_out),
            "--title", "CLI PPTX Test",
            "--no-provenance-notes",
        )
        chk(r_pptx.returncode == 0 and pptx_out.is_file(),
            "tun export-pptx exports valid .pptx from HTML slide deck", r_pptx.stderr.strip())
        if pptx_out.is_file():
            with zipfile.ZipFile(pptx_out, "r") as zf:
                names = set(zf.namelist())
                chk("ppt/presentation.xml" in names and "ppt/slides/slide1.xml" in names,
                    "tun export-pptx output contains valid OOXML presentation and slides")

        # refresh --emit-schedule cron & schtasks
        r_cron = run_tun(
            "refresh", str(auto_csv_out),
            "--data", salgs,
            "--emit-schedule", "cron",
            "--cadence", "weekdays",
            "--at", "07:30",
        )
        chk(r_cron.returncode == 0 and "30 7 * * 1-5" in r_cron.stdout and "refresh" in r_cron.stdout,
            "tun refresh --emit-schedule cron prints weekday crontab entry", r_cron.stderr.strip())

        r_sch = run_tun(
            "refresh", str(auto_csv_out),
            "--data", salgs,
            "--emit-schedule", "schtasks",
            "--job-name", "Salg Daglig",
        )
        chk(r_sch.returncode == 0 and 'schtasks /Create /TN "TunRefresh-salg-daglig"' in r_sch.stdout,
            "tun refresh --emit-schedule schtasks prints Windows schtasks command", r_sch.stderr.strip())

        # refresh --watch --max-cycles 1 --json
        watch_csv = td / "watch-sales.csv"
        shutil.copy2(ROOT / salgs, watch_csv)
        r_watch = run_tun(
            "refresh", str(auto_csv_out),
            "--data", str(watch_csv),
            "--watch",
            "--interval", "0.05",
            "--max-cycles", "1",
            "--json",
        )
        chk(r_watch.returncode == 0, "tun refresh --watch --max-cycles 1 --json exits 0", r_watch.stderr.strip())
        if r_watch.returncode == 0:
            w_summary = json.loads(r_watch.stdout)
            chk(w_summary.get("cycles") == 1 and w_summary.get("refreshes") == 1 and w_summary.get("failures") == 0,
                f"tun refresh --watch JSON summary reports 1 cycle, 1 refresh, 0 failures (got {w_summary})")

        # Refusal: combining --watch and --emit-schedule
        r_both = run_tun(
            "refresh", str(auto_csv_out),
            "--data", str(watch_csv),
            "--watch",
            "--emit-schedule", "cron",
        )
        chk(r_both.returncode == 2 and "cannot combine" in r_both.stderr,
            "tun refresh refuses combining --watch and --emit-schedule with exit 2", r_both.stderr.strip())

        section("15. Wave 8 CLI wiring: tun diff and tun manifest")
        diff_dir = td / "diff_case"
        diff_dir.mkdir()
        v1_csv = diff_dir / "v1.csv"
        v2_csv = diff_dir / "v2.csv"
        v1_csv.write_text(
            "Region,Produkt,Maaned,Belop\n"
            "Oslo,Bolig,2026-01,100\n"
            "Bergen,Kort,2026-01,200\n",
            encoding="utf-8",
        )
        v2_csv.write_text(
            "Region,Produkt,Maaned,Belop\n"
            "Oslo,Bolig,2026-01,150\n"
            "Bergen,Kort,2026-01,205\n",
            encoding="utf-8",
        )
        d1 = diff_dir / "d1.html"
        d2 = diff_dir / "d2.html"
        chk(run_tun("build", "dashboard", "--data", str(v1_csv), "--title", "Salg V1",
                    "--dimension", "Produkt", "--measure", "Belop", "--time", "Maaned",
                    "--out", str(d1)).returncode == 0, "built v1 dashboard for tun diff")
        chk(run_tun("build", "dashboard", "--data", str(v2_csv), "--title", "Salg V2",
                    "--dimension", "Produkt", "--measure", "Belop", "--time", "Maaned",
                    "--out", str(d2)).returncode == 0, "built v2 dashboard for tun diff")

        diff_html = diff_dir / "endringer.html"
        r_diff = run_tun(
            "diff", str(d1), str(d2), "--lang", "en", "--json", "--out", str(diff_html),
        )
        chk(r_diff.returncode == 0, "tun diff --json --out exits 0", r_diff.stderr.strip())
        if r_diff.returncode == 0:
            dj = json.loads(r_diff.stdout)
            chk(dj.get("kind") == "dashboard" and dj.get("has_major") is True,
                f"tun diff JSON detects dashboard major move (got kind={dj.get('kind')!r}, has_major={dj.get('has_major')!r})")
        chk(diff_html.is_file() and "PROVENANCE" in diff_html.read_text(encoding="utf-8"),
            "tun diff --out writes self-contained HTML report with PROVENANCE")

        r_fail_major = run_tun("diff", str(d1), str(d2), "--threshold", "10", "--fail-on-major")
        chk(r_fail_major.returncode == 1,
            f"tun diff --fail-on-major exits 1 on +50% move (got {r_fail_major.returncode})")

        # tun manifest build + --check pass + tamper failure
        r_man = run_tun("manifest", str(diff_dir), "--json")
        chk(r_man.returncode == 0 and (diff_dir / "tun.json").is_file(),
            "tun manifest writes tun.json and exits 0", r_man.stderr.strip())
        if r_man.returncode == 0:
            mj = json.loads(r_man.stdout)
            chk(mj.get("schema") == "tun.manifest.v1" and len(mj.get("artefacts", [])) >= 2,
                f"tun manifest JSON carries tun.manifest.v1 with >=2 artefacts (got {len(mj.get('artefacts', []))})")

        r_chk_ok = run_tun("manifest", str(diff_dir), "--check")
        chk(r_chk_ok.returncode == 0 and "PASS:" in r_chk_ok.stdout,
            "tun manifest --check passes on untouched folder", r_chk_ok.stderr.strip())

        d2.write_text(d2.read_text(encoding="utf-8") + "\n<!-- tampered -->\n", encoding="utf-8")
        r_chk_bad = run_tun("manifest", str(diff_dir), "--check")
        chk(r_chk_bad.returncode == 1 and "FAIL:" in r_chk_bad.stdout,
            f"tun manifest --check exits 1 after file edit (got {r_chk_bad.returncode})")

        section("16. Wave 9 CLI wiring: print-pack aliases, tun preview-card, and pack verify")
        for alias in ("pack", "print-pack", "briefing-pack"):
            r_pk = run_tun("build", alias, "--help")
            chk(r_pk.returncode == 0, f"tun build {alias!r} resolves to build_pack.py", r_pk.stderr.strip())

        card_svg = td / "salg-card.svg"
        r_card = run_tun(
            "preview-card", "examples/01-hello-dashboard/salg-dashboard.html",
            "--out", str(card_svg), "--json",
        )
        chk(r_card.returncode == 0 and card_svg.is_file(),
            "tun preview-card writes 1200x630 SVG and exits 0", r_card.stderr.strip())
        if card_svg.is_file():
            svg_txt = card_svg.read_text(encoding="utf-8")
            chk('viewBox="0 0 1200 630"' in svg_txt and "Salg per region" in svg_txt,
                "tun preview-card SVG carries 1200x630 viewBox and source artefact title")

        if os.environ.get("TUN_NO_BROWSER") != "1":
            pk_copy = td / "ledelsespack-copy.html"
            shutil.copy2(ROOT / "examples/61-print-pack/ledelsespack.html", pk_copy)
            rv_pk = run_tun("verify", str(pk_copy), "--engines", "chromium")
            chk(rv_pk.returncode == 0 and "(detected: pack)" in rv_pk.stdout and "verify_print: PASS" in rv_pk.stdout,
                "tun verify detects pack and passes core + verify_print + verify_a11y",
                (rv_pk.stderr or rv_pk.stdout).strip())

        section("17. Wave 10 CLI wiring: sparkline-register, interval-chart, dumbbell, and map")
        for alias in ("sparkline", "sparkline-register", "interval", "interval-chart", "dumbbell", "map", "county-map", "region-map", "choropleth"):
            r_w10 = run_tun("build", alias, "--help")
            chk(r_w10.returncode == 0, f"tun build {alias!r} resolves cleanly", r_w10.stderr.strip())

    print(f"\n{CHECKS - len(FAILED)}/{CHECKS} checks passed.")
    if FAILED:
        print("FAILED:", ", ".join(FAILED), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
