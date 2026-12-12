#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Verification suite for tools/tun_diff.py ("What changed since the last build").

Covers bundled & paired dashboards (JSON + Route-B CSV), registers, scenario
calculators, project rooms, generic static HTML tables, identical files,
NB/EN summaries, --json, --fail-on-major, --out diff.html (escaping, provenance,
Origin Notice, colour seam, print-before-dark, a11y light/dark/theme=dark),
refusals, acyclic module DAG, and 4 mutation controls via tests/_harness.py.

Run:
    uv run --extra verify python tests/test_tun_diff.py
    TUN_NO_BROWSER=1 python3 tests/test_tun_diff.py
"""
from __future__ import annotations

import ast
import copy
import json
import os
import pathlib
import re
import sys
import tempfile
from typing import Any

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _harness  # noqa: E402

ROOT = _harness.ROOT
TOOLS = _harness.TOOLS

import tun_diff  # noqa: E402


def _run_diff(argv: list[str], *, epoch: str | None = _harness.PIN) -> _harness.RunResult:
    return _harness.call_builder("tun_diff.py", argv, epoch=epoch)


def _build_dashboard(
    csv_path: pathlib.Path,
    out_html: pathlib.Path,
    *,
    title: str = "Salgsrapport",
    dimension: str = "Produkt",
    measure: str = "Belop",
    time_col: str = "Maaned",
    filters: str = "Region,Produkt",
    mode: str = "bundled",
    source: str = "Syntetisk testdata",
    requested_by: str = "Analyseteamet",
    lang: str = "nb",
) -> _harness.RunResult:
    argv = [
        "--data", str(csv_path),
        "--title", title,
        "--dimension", dimension,
        "--measure", measure,
        "--filters", filters,
        "--mode", mode,
        "--source", source,
        "--requested-by", requested_by,
        "--lang", lang,
        "--out", str(out_html),
    ]
    if time_col:
        argv.extend(["--time", time_col])
    return _harness.call_builder("build_dashboard.py", argv)


def _build_register(
    csv_path: pathlib.Path,
    out_html: pathlib.Path,
    *,
    title: str = "Saksregister",
    columns: str = "Team,Sak,Belop",
    numeric: str = "Belop",
    source: str = "Sakssystem",
    requested_by: str = "Drift",
    lang: str = "nb",
) -> _harness.RunResult:
    return _harness.call_builder(
        "build_register.py",
        [
            "--data", str(csv_path),
            "--title", title,
            "--columns", columns,
            "--numeric", numeric,
            "--source", source,
            "--requested-by", requested_by,
            "--lang", lang,
            "--out", str(out_html),
        ],
    )


def main() -> int:
    s = _harness.Suite()

    with tempfile.TemporaryDirectory(prefix="tun-diff-test-") as td:
        work = pathlib.Path(td)

        # ------------------------------------------------------------------
        # 1. Bundled dashboard diff: moved (>10% major + minor), added, removed,
        #    unchanged, periods, NB/EN summaries, --json, --fail-on-major
        # ------------------------------------------------------------------
        print("\n1. Bundled dashboard diff (movers, added/removed/unchanged, NB/EN, JSON, --fail-on-major)")
        dash_v1_csv = work / "sales-v1.csv"
        dash_v1_csv.write_text(
            "Maaned,Region,Produkt,Belop\n"
            "2026-01,Oslo,Produkt A,3000\n"
            "2026-01,Oslo,Produkt B,3500\n"
            "2026-01,Bergen,Produkt C,2000\n"
            "2026-01,Bergen,Produkt D,1500\n"
            "2026-01,Oslo,Produkt U,500\n"
            "2026-01,Oslo,Produkt Z,1000\n",
            encoding="utf-8",
        )
        dash_v2_csv = work / "sales-v2.csv"
        dash_v2_csv.write_text(
            "Maaned,Region,Produkt,Belop\n"
            "2026-01,Oslo,Produkt A,3150\n"       # +150 (+5.0%, minor)
            "2026-01,Oslo,Produkt B,4500\n"       # +1000 (+28.57%, major, largest abs delta)
            "2026-01,Bergen,Produkt C,1600\n"     # -400 (-20.0%, major)
            "2026-01,Bergen,Produkt D,1550\n"     # +50 (+3.33%, minor)
            "2026-01,Oslo,Produkt U,500\n"        # 0 (unchanged)
            "2026-02,Oslo,Produkt E,1600\n",      # added (and new period 2026-02)
            encoding="utf-8",
        )
        dash_v1 = work / "salg-v1.html"
        dash_v2 = work / "salg-v2.html"
        s.eq("build bundled dashboard v1", _build_dashboard(dash_v1_csv, dash_v1, source="Uttrekk jan").returncode, 0)
        s.eq("build bundled dashboard v2", _build_dashboard(dash_v2_csv, dash_v2, source="Uttrekk feb").returncode, 0)

        r_json = _run_diff([str(dash_v1), str(dash_v2), "--threshold", "10", "--json"])
        s.eq("bundled dashboard --json exits 0", r_json.returncode, 0)
        rep = json.loads(r_json.stdout)
        s.eq("report kind is dashboard", rep["kind"], "dashboard")
        s.eq("has_changes is True", rep["has_changes"], True)
        s.eq("has_major is True", rep["has_major"], True)
        s.eq("moved count is 4", len(rep["movers"]), 4)
        s.eq("major movers count is 2", len(rep["major_movers"]), 2)
        s.eq("largest mover sorted by abs(delta) is Produkt B", rep["movers"][0]["key"], "Produkt B")
        s.eq("Produkt B old/new/delta exact", (rep["movers"][0]["old"], rep["movers"][0]["new"], rep["movers"][0]["delta"]), (3500.0, 4500.0, 1000.0))
        s.chk(abs(rep["movers"][0]["pct"] - 28.57) < 0.02, "Produkt B pct is +28.57%", str(rep["movers"][0]["pct"]))
        s.eq("second mover by abs(delta) is Produkt C (-400)", (rep["movers"][1]["key"], rep["movers"][1]["delta"], rep["movers"][1]["major"]), ("Produkt C", -400.0, True))
        s.eq("added dimension is Produkt E", [x["key"] for x in rep["added"]], ["Produkt E"])
        s.eq("removed dimension is Produkt Z", [x["key"] for x in rep["removed"]], ["Produkt Z"])
        s.eq("unchanged count is 1 (Produkt U)", rep["unchanged_count"], 1)
        s.eq("measure total 11500 -> 12900", (rep["details"]["measure_total"]["old"], rep["details"]["measure_total"]["new"], rep["details"]["measure_total"]["delta"]), (11500.0, 12900.0, 1400.0))
        s.eq("per-period diff detects added 2026-02", [x["key"] for x in rep["details"]["periods"]["added"]], ["2026-02"])
        s.eq("per-period diff detects moved 2026-01", rep["details"]["periods"]["moved"][0]["key"], "2026-01")
        s.chk(any(p["field"] == "source" and p["old"] == "Uttrekk jan" and p["new"] == "Uttrekk feb" for p in rep["provenance_diff"]), "provenance diff captures source change")

        r_nb = _run_diff([str(dash_v1), str(dash_v2), "--threshold", "10", "--lang", "nb"])
        s.eq("NB summary exits 0", r_nb.returncode, 0)
        s.chk("4 dimensjoner endret seg, 2 med minst 10 % (størst: Produkt B +28,6 %)." in r_nb.stdout,
              "NB summary produces crisp reader headline", r_nb.stdout.splitlines()[0] if r_nb.stdout else "")
        s.chk("Sporbarhet:" in r_nb.stdout and "Hovedtall:" in r_nb.stdout and "Største endringer (>= 10 %):" in r_nb.stdout and "Lagt til / Fjernet:" in r_nb.stdout,
              "NB summary includes Provenance, Headline, Major movers, and Added/Removed sections")

        r_en = _run_diff([str(dash_v1), str(dash_v2), "--threshold", "10", "--lang", "en"])
        s.eq("EN summary exits 0", r_en.returncode, 0)
        s.chk("4 dimensions moved, 2 by at least 10% (largest: Produkt B +28.6%)." in r_en.stdout,
              "EN summary produces crisp English reader headline", r_en.stdout.splitlines()[0] if r_en.stdout else "")
        s.chk("Provenance:" in r_en.stdout and "Headline numbers:" in r_en.stdout and "Major movers (>= 10%):" in r_en.stdout and "Added / Removed:" in r_en.stdout,
              "EN summary includes all English sections without Norwegian chrome")
        s.chk("Sporbarhet:" not in r_en.stdout and "Hovedtall:" not in r_en.stdout,
              "EN summary keeps no Norwegian section labels")

        r_gate_fail = _run_diff([str(dash_v1), str(dash_v2), "--threshold", "10", "--fail-on-major"])
        s.eq("--fail-on-major exits 1 when major mover >= 10%", r_gate_fail.returncode, 1)
        r_gate_pass = _run_diff([str(dash_v1), str(dash_v2), "--threshold", "50", "--fail-on-major"])
        s.eq("--fail-on-major exits 0 when threshold 50% > max move 28.6%", r_gate_pass.returncode, 0)

        # ------------------------------------------------------------------
        # 2. Paired dashboard diff (JSON data.js + Route-B window.DASHBOARD_CSV + missing data.js)
        # ------------------------------------------------------------------
        print("\n2. Paired dashboard diff (JSON data.js, Route-B DASHBOARD_CSV, missing data.js)")
        p1_dir, p2_dir = work / "paired-v1", work / "paired-v2"
        p1_dir.mkdir()
        p2_dir.mkdir()
        p1_html, p2_html = p1_dir / "dash.html", p2_dir / "dash.html"
        s.eq("build paired v1", _build_dashboard(dash_v1_csv, p1_html, mode="paired").returncode, 0)
        s.eq("build paired v2", _build_dashboard(dash_v2_csv, p2_html, mode="paired").returncode, 0)
        r_paired = _run_diff([str(p1_html), str(p2_html), "--json"])
        s.eq("paired JSON diff exits 0", r_paired.returncode, 0)
        prep = json.loads(r_paired.stdout)
        s.eq("paired mode detected for both", (prep["details"]["mode_old"], prep["details"]["mode_new"]), ("paired", "paired"))
        s.eq("paired diff matches bundled total delta (1400)", prep["details"]["measure_total"]["delta"], 1400.0)
        s.eq("paired diff detects 2 major movers", len(prep["major_movers"]), 2)

        # Route-B window.DASHBOARD_CSV in data.js (semicolon CSV!)
        (p1_dir / "data.js").write_text(
            "window.DASHBOARD_CSV = `Maaned;Region;Produkt;Belop\n2026-01;Oslo;Bolig;1000\n2026-01;Bergen;Kort;500\n`;\n",
            encoding="utf-8",
        )
        (p2_dir / "data.js").write_text(
            "window.DASHBOARD_CSV = `Maaned;Region;Produkt;Belop\n2026-01;Oslo;Bolig;1500\n2026-01;Bergen;Kort;500\n`;\n",
            encoding="utf-8",
        )
        r_csvb = _run_diff([str(p1_html), str(p2_html), "--json"])
        s.eq("paired Route-B window.DASHBOARD_CSV diff exits 0", r_csvb.returncode, 0)
        brep = json.loads(r_csvb.stdout)
        s.eq("Route-B CSV detects Bolig +50% (+500)", (brep["movers"][0]["key"], brep["movers"][0]["delta"], brep["movers"][0]["pct"]), ("Bolig", 500.0, 50.0))

        # Missing sibling data.js refuses cleanly
        (p2_dir / "data.js").unlink()
        r_miss_js = _run_diff([str(p1_html), str(p2_html)])
        s.eq("missing sibling data.js exits 2", r_miss_js.returncode, 2)
        s.chk("data.js" in r_miss_js.stderr and "Traceback" not in r_miss_js.stderr, "missing data.js reports clean error")

        # ------------------------------------------------------------------
        # 3. Register diff (added/removed/changed rows + numeric column delta)
        # ------------------------------------------------------------------
        print("\n3. Register diff (added/removed/changed rows + numeric column total delta)")
        reg_v1_csv = work / "reg-v1.csv"
        reg_v1_csv.write_text(
            "Team,Sak,Belop\n"
            "Nord,S-01,100\n"
            "Nord,S-02,200\n"
            "Sor,S-03,300\n",
            encoding="utf-8",
        )
        reg_v2_csv = work / "reg-v2.csv"
        reg_v2_csv.write_text(
            "Team,Sak,Belop\n"
            "Nord,S-01,150\n"
            "Sor,S-03,300\n"
            "Vest,S-04,450\n",
            encoding="utf-8",
        )
        reg_v1, reg_v2 = work / "reg-v1.html", work / "reg-v2.html"
        s.eq("build register v1", _build_register(reg_v1_csv, reg_v1).returncode, 0)
        s.eq("build register v2", _build_register(reg_v2_csv, reg_v2).returncode, 0)

        r_reg = _run_diff([str(reg_v1), str(reg_v2), "--json"])
        s.eq("register diff exits 0", r_reg.returncode, 0)
        rg = json.loads(r_reg.stdout)
        s.eq("register kind detected", rg["kind"], "register")
        s.eq("register picks unique key column Sak (not repeating Team)", rg["details"]["key_column"], "Sak")
        s.eq("register added row is S-04", [r["key"] for r in rg["details"]["added_rows"]], ["S-04"])
        s.eq("register removed row is S-02", [r["key"] for r in rg["details"]["removed_rows"]], ["S-02"])
        s.eq("register changed row is S-01", [r["key"] for r in rg["details"]["changed_rows"]], ["S-01"])
        s.eq("register numeric column Belop 600 -> 900 (+50%)",
             (rg["movers"][0]["key"], rg["movers"][0]["old"], rg["movers"][0]["new"], rg["movers"][0]["pct"]),
             ("Belop", 600.0, 900.0, 50.0))

        # ------------------------------------------------------------------
        # 4. Scenario calculator diff (input default + formula -> output delta)
        # ------------------------------------------------------------------
        print("\n4. Scenario calculator diff (changed default & formula -> baseline output delta)")
        base_model = json.loads((ROOT / "examples" / "58-scenario-calculator" / "modell.json").read_text(encoding="utf-8"))
        mod_v2 = copy.deepcopy(base_model)
        # Raise default unit price from 250 -> 300 and add 5% surcharge in netto_omsetning formula
        for inp in mod_v2["inputs"]:
            if inp["id"] == "enhetspris":
                inp["default"] = 300
        for out in mod_v2["outputs"]:
            if out["id"] == "netto_omsetning":
                out["formula"] = "brutto_omsetning * (1 - rabatt / 100) + 1000"
        mod_v2["presets"].append({
            "id": "ekstra",
            "label": "Ekstra",
            "values": {"antall": 200, "enhetspris": 300, "rabatt": 0, "faste_kostnader": 8000, "enhetskost": 110},
        })
        m1_json, m2_json = work / "m1.json", work / "m2.json"
        m1_json.write_text(json.dumps(base_model), encoding="utf-8")
        m2_json.write_text(json.dumps(mod_v2), encoding="utf-8")
        calc_v1, calc_v2 = work / "calc-v1.html", work / "calc-v2.html"
        s.eq("build calculator v1", _harness.call_builder("build_calculator.py", ["--data", str(m1_json), "--title", "Kalk v1", "--out", str(calc_v1)]).returncode, 0)
        s.eq("build calculator v2", _harness.call_builder("build_calculator.py", ["--data", str(m2_json), "--title", "Kalk v2", "--out", str(calc_v2)]).returncode, 0)

        r_calc = _run_diff([str(calc_v1), str(calc_v2), "--json"])
        s.eq("calculator diff exits 0", r_calc.returncode, 0)
        cr = json.loads(r_calc.stdout)
        s.eq("calculator kind detected", cr["kind"], "calculator")
        s.chk(any(i["id"] == "enhetspris" and i["changes"]["default"]["old"] == 250.0 and i["changes"]["default"]["new"] == 300.0 for i in cr["details"]["inputs"]["changed"]),
              "calculator detects enhetspris default 250 -> 300")
        s.chk(any(f["id"] == "netto_omsetning" for f in cr["details"]["outputs"]["formula_changes"]),
              "calculator detects netto_omsetning formula change")
        s.chk(any(p["id"] == "ekstra" for p in cr["details"]["presets"]["added"]),
              "calculator detects added preset 'ekstra'")
        out_by_id = {m["id"]: m for m in cr["movers"]}
        # v1 resultat: 120*250 - (8000 + 120*110) = 30000 - 21200 = 8800
        # v2 resultat: (120*300 + 1000) - 21200 = 37000 - 21200 = 15800 (+7000, +79.55%)
        s.eq("calculator baseline resultat 8800 -> 15800", (out_by_id["resultat"]["old"], out_by_id["resultat"]["new"], out_by_id["resultat"]["delta"]), (8800.0, 15800.0, 7000.0))
        s.eq("calculator resultat flagged as major", out_by_id["resultat"]["major"], True)

        # ------------------------------------------------------------------
        # 5. Project room diff (milestone status + new decision + risk severity)
        # ------------------------------------------------------------------
        print("\n5. Project room diff (milestone status change, new decision, risk severity change)")
        base_room = json.loads((ROOT / "examples" / "59-project-room" / "prosjekt.json").read_text(encoding="utf-8"))
        room_v2_data = copy.deepcopy(base_room)
        for ms in room_v2_data["milestones"]:
            if ms["id"] == "M-03":
                ms["status"] = "done"
        room_v2_data["decisions"].append({
            "id": "B-06",
            "date": "2026-05-15",
            "title": "Godkjent slutt-test for kjerneintegrasjoner",
            "owner": "Programleder",
            "status": "decided",
            "milestone_id": "M-04",
            "reasoning": "Testresultatene møter alle krav til responstid og feilhåndtering.",
        })
        for rsk in room_v2_data["risks"]:
            if rsk["id"] == "R-02":
                rsk["severity"] = "medium"
                rsk["status"] = "mitigated"
        rm1_json, rm2_json = work / "rm1.json", work / "rm2.json"
        rm1_json.write_text(json.dumps(base_room), encoding="utf-8")
        rm2_json.write_text(json.dumps(room_v2_data), encoding="utf-8")
        rm1_html, rm2_html = work / "room-v1.html", work / "room-v2.html"
        s.eq("build project room v1", _harness.call_builder("build_project_room.py", ["--data", str(rm1_json), "--out", str(rm1_html)]).returncode, 0)
        s.eq("build project room v2", _harness.call_builder("build_project_room.py", ["--data", str(rm2_json), "--out", str(rm2_html)]).returncode, 0)

        r_rm = _run_diff([str(rm1_html), str(rm2_html), "--json"])
        s.eq("project room diff exits 0", r_rm.returncode, 0)
        pr = json.loads(r_rm.stdout)
        s.eq("project_room kind detected", pr["kind"], "project_room")
        s.chk(any(c["id"] == "M-03" and c["changes"]["status"] == {"old": "active", "new": "done"} for c in pr["details"]["milestones"]["changed"]),
              "project room detects M-03 status active -> done")
        s.eq("project room milestone done count 2 -> 3", (pr["details"]["milestones"]["counts_old"]["done"], pr["details"]["milestones"]["counts_new"]["done"]), (2, 3))
        s.eq("project room added decision B-06", [d["id"] for d in pr["details"]["decisions"]["added"]], ["B-06"])
        s.chk(any(c["id"] == "R-02" and c["changes"]["severity"] == {"old": "high", "new": "medium"} and c["changes"]["status"] == {"old": "open", "new": "mitigated"} for c in pr["details"]["risks"]["changed"]),
              "project room detects R-02 severity high -> medium and status open -> mitigated")
        s.eq("project room high open risks 2 -> 1", (pr["details"]["risks"]["counts_old"]["high_open"], pr["details"]["risks"]["counts_new"]["high_open"]), (2, 1))

        # ------------------------------------------------------------------
        # 6. Generic / static Tún artefact diff (visible HTML table numeric cells)
        # ------------------------------------------------------------------
        print("\n6. Generic / static Tún artefact diff (visible HTML table cells + provenance)")
        gen_v1 = work / "gen-v1.html"
        gen_v2 = work / "gen-v2.html"
        gen_tpl = (
            "<!DOCTYPE html><html lang=\"nb\"><head><meta charset=\"utf-8\"><title>Månedstabell</title>"
            "<!--\nPROVENANCE\n  Source data : {src}\n  Built       : {built}\n  Made with   : Tún — tun.community\n-->"
            "</head><body><main><table><thead><tr><th>Enhet</th><th>Beløp</th></tr></thead>"
            "<tbody><tr><th>Nord</th><td>{nord}</td></tr><tr><th>Sør</th><td>{sor}</td></tr></tbody></table></main></body></html>"
        )
        gen_v1.write_text(gen_tpl.format(src="v1.csv", built="2026-01-01", nord="1 000", sor="500"), encoding="utf-8")
        gen_v2.write_text(gen_tpl.format(src="v2.csv", built="2026-02-01", nord="1 250", sor="500"), encoding="utf-8")
        r_gen = _run_diff([str(gen_v1), str(gen_v2), "--json"])
        s.eq("generic static table diff exits 0", r_gen.returncode, 0)
        gr = json.loads(r_gen.stdout)
        s.eq("generic kind detected", gr["kind"], "generic")
        s.eq("generic table detects Nord 1000 -> 1250 (+25%)", (gr["movers"][0]["key"], gr["movers"][0]["delta"], gr["movers"][0]["pct"]), ("Nord", 250.0, 25.0))
        s.eq("generic table Sør is unchanged", gr["unchanged_count"], 1)

        # ------------------------------------------------------------------
        # 7. Identical files (0 movers, clean unchanged verdict, --fail-on-major exits 0)
        # ------------------------------------------------------------------
        print("\n7. Identical artefacts (NB/EN unchanged verdict + --fail-on-major exits 0)")
        r_id_nb = _run_diff([str(dash_v1), str(dash_v1), "--lang", "nb", "--fail-on-major"])
        s.eq("identical NB --fail-on-major exits 0", r_id_nb.returncode, 0)
        s.chk("Ingen tallendringer funnet" in r_id_nb.stdout, "identical NB says 'Ingen tallendringer funnet'", r_id_nb.stdout.splitlines()[0] if r_id_nb.stdout else "")

        r_id_en = _run_diff([str(dash_v1), str(dash_v1), "--lang", "en", "--fail-on-major"])
        s.eq("identical EN --fail-on-major exits 0", r_id_en.returncode, 0)
        s.chk("No numeric changes detected" in r_id_en.stdout, "identical EN says 'No numeric changes detected'", r_id_en.stdout.splitlines()[0] if r_id_en.stdout else "")

        r_id_json = _run_diff([str(dash_v1), str(dash_v1), "--json"])
        id_rep = json.loads(r_id_json.stdout)
        s.eq("identical JSON has 0 movers, has_changes=False, has_major=False",
             (len(id_rep["movers"]), id_rep["has_changes"], id_rep["has_major"]),
             (0, False, False))

        # ------------------------------------------------------------------
        # 8. Self-contained zero-JS --out diff.html + hostile escaping + determinism + a11y
        # ------------------------------------------------------------------
        print("\n8. Self-contained --out diff.html (PROVENANCE, Origin Notice, hostile escaping, colour seam, a11y)")
        hostile_key = '<script>alert(1)</script> & "x"'
        h1_csv, h2_csv = work / "hostile-v1.csv", work / "hostile-v2.csv"
        h1_csv.write_text(f'Maaned,Region,Produkt,Belop\n2026-01,Oslo,"{hostile_key.replace(chr(34), chr(34)*2)}",1000\n2026-01,Oslo,Normal,500\n', encoding="utf-8")
        h2_csv.write_text(f'Maaned,Region,Produkt,Belop\n2026-01,Oslo,"{hostile_key.replace(chr(34), chr(34)*2)}",1500\n2026-01,Oslo,Normal,520\n', encoding="utf-8")
        h1_html, h2_html = work / "h1.html", work / "h2.html"
        s.eq("build hostile dashboard v1", _build_dashboard(h1_csv, h1_html, title="Salg <script>x</script>").returncode, 0)
        s.eq("build hostile dashboard v2", _build_dashboard(h2_csv, h2_html, title="Salg <script>x</script>").returncode, 0)

        diff_out_1 = work / "diff-report-1.html"
        diff_out_2 = work / "diff-report-2.html"
        r_html1 = _run_diff([str(h1_html), str(h2_html), "--out", str(diff_out_1)])
        r_html2 = _run_diff([str(h1_html), str(h2_html), "--out", str(diff_out_2)])
        s.eq("--out diff.html exits 0", r_html1.returncode, 0)
        s.chk(diff_out_1.is_file(), "diff.html written to disk")
        diff_txt = diff_out_1.read_text(encoding="utf-8")
        s.eq("SOURCE_DATE_EPOCH makes diff.html byte-deterministic", diff_out_1.read_bytes(), diff_out_2.read_bytes())
        s.chk("PROVENANCE" in diff_txt and "Made with" in diff_txt and "Tún" in diff_txt and "tun.community" in diff_txt,
              "diff.html carries mandatory PROVENANCE + Origin Notice")
        diff_head = "\n".join(diff_txt.splitlines()[:15])
        s.chk("Artefact Exception v1.1" in diff_head and "SPDX-License-Identifier: AGPL-3.0-or-later" in diff_head and "Origin Notice is preserved" in diff_head,
              "emitted diff.html preserves Artefact Exception v1.1 runtime header")
        s.chk("{{" not in diff_txt, "diff.html has zero leftover '{{' placeholders")
        s.chk("<script" not in diff_txt.lower(), "diff.html has zero <script tags (zero-JS & hostile key escaped)")
        s.chk("&lt;script&gt;alert(1)&lt;/script&gt;" in diff_txt, "hostile key is HTML-escaped cleanly in diff.html")
        s.chk("@media print" in diff_txt and "@media screen and (prefers-color-scheme: dark)" in diff_txt and ':root[data-theme="dark"] header' in diff_txt,
              "diff.html includes print, system dark, and explicit data-theme=dark header rules")
        s.chk(diff_txt.index("@media print") < diff_txt.index(':root[data-theme="dark"] header'),
              "@media print precedes dark header rule")

        tpl_path = ROOT / "templates" / "diff-report.html"
        s.chk(tpl_path.is_file(), "templates/diff-report.html exists")
        tpl_txt = tpl_path.read_text(encoding="utf-8")
        tpl_head = "\n".join(tpl_txt.splitlines()[:15])
        s.chk("Artefact Exception v1.1" in tpl_head and "Origin Notice is preserved" in tpl_head,
              "templates/diff-report.html carries Artefact Exception v1.1 runtime header")
        s.chk(re.search(r"@media\s+screen\s*\{\s*:root\[data-theme=\"dark\"\]\s+header", tpl_txt) is not None,
              "templates/diff-report.html wraps :root[data-theme=\"dark\"] header inside @media screen")
        raw_hex_in_tpl = re.findall(r"#[0-9a-fA-F]{3,8}\b", tpl_txt)
        s.eq("templates/diff-report.html layout CSS has zero raw hex colours", raw_hex_in_tpl, [])

        # Also check English diff.html has lang="en" and no Norwegian chrome
        diff_en = work / "diff-en.html"
        s.eq("EN --out diff.html exits 0", _run_diff([str(dash_v1), str(dash_v2), "--lang", "en", "--out", str(diff_en)]).returncode, 0)
        _harness.check_en_clean(s, diff_en.read_text(encoding="utf-8"), forbidden=("Sporbarhet", "Stor endring", "Endringsrapport"))

        # Browser accessibility verification (light + --dark + --theme dark) when Playwright is enabled
        if os.environ.get("TUN_NO_BROWSER") != "1" and _harness.has_playwright():
            import pw_pool  # noqa: E402
            import verify_a11y  # noqa: E402
            pw_pool.activate()
            print("\n8b. Live browser verify_a11y on diff.html (light, --dark, --theme dark)")
            dash_diff_html = work / "dash-diff-a11y.html"
            s.eq("build dashboard diff.html for a11y", _run_diff([str(dash_v1), str(dash_v2), "--out", str(dash_diff_html)]).returncode, 0)
            s.eq("verify_a11y passes in light mode", verify_a11y.check(dash_diff_html, ("chromium",), quiet=True), 0)
            s.eq("verify_a11y passes in --dark mode", verify_a11y.check(dash_diff_html, ("chromium",), quiet=True, dark=True), 0)
            s.eq("verify_a11y passes in --theme dark mode", verify_a11y.check(dash_diff_html, ("chromium",), quiet=True, theme="dark"), 0)

        # ------------------------------------------------------------------
        # 9. Refusals (missing file, directory, non-UTF-8 binary, non-Tún HTML, kind mismatch, negative threshold, overwrite)
        # ------------------------------------------------------------------
        print("\n9. Safety refusals")
        r_missing = _run_diff([str(work / "does-not-exist.html"), str(dash_v2)])
        s.eq("refuses missing file with exit 2", r_missing.returncode, 2)
        s.chk("Traceback" not in r_missing.stderr, "missing file emits no traceback")

        r_dir = _run_diff([str(work), str(dash_v2)])
        s.eq("refuses directory with exit 2", r_dir.returncode, 2)

        bin_html = work / "binary.html"
        bin_html.write_bytes(b"\xff\xfe<html></html>")
        r_bin = _run_diff([str(bin_html), str(dash_v2)])
        s.eq("refuses non-UTF-8 binary input with exit 2", r_bin.returncode, 2)
        s.chk("Traceback" not in r_bin.stderr, "non-UTF-8 binary input emits no traceback", r_bin.stderr)

        plain_html = work / "plain.html"
        plain_html.write_text("<!DOCTYPE html><html><body><h1>Just a page</h1></body></html>", encoding="utf-8")
        r_plain = _run_diff([str(plain_html), str(dash_v2)])
        s.eq("refuses non-Tún HTML with exit 2", r_plain.returncode, 2)
        s.chk("Traceback" not in r_plain.stderr, "non-Tún HTML emits no traceback")

        r_mismatch = _run_diff([str(dash_v1), str(reg_v1)])
        s.eq("refuses mismatched kinds (dashboard vs register) with exit 2", r_mismatch.returncode, 2)
        s.chk("dashboard" in r_mismatch.stderr and "register" in r_mismatch.stderr,
              "kind mismatch error names both 'dashboard' and 'register'", r_mismatch.stderr.strip())

        r_neg_thr = _run_diff([str(dash_v1), str(dash_v2), "--threshold", "-5"])
        s.eq("refuses negative --threshold with exit 2", r_neg_thr.returncode, 2)

        r_overwrite = _run_diff([str(dash_v1), str(dash_v2), "--out", str(dash_v2)])
        s.eq("refuses --out overwriting input artefact with exit 2", r_overwrite.returncode, 2)

        # ------------------------------------------------------------------
        # 10. Hardening & review regression tests
        # ------------------------------------------------------------------
        print("\n10. Hardening & review regression tests")

        # 10a. Malformed calculator ASTs & fields (depth 1200, truncated nodes, round overflow, null/bool defaults & decimals)
        deep_ast: Any = ["n", 1]
        for _ in range(1200):
            deep_ast = ["u", "-", deep_ast]
        malformed_cases: list[tuple[str, Any]] = [
            ("1200-deep nested AST", deep_ast),
            ("truncated number node ['n']", ["n"]),
            ("bool in number node ['n', True]", ["n", True]),
            ("truncated unary node ['u', '-']", ["u", "-"]),
            ("truncated binary node ['b', '+', ['n', 1]]", ["b", "+", ["n", 1]]),
            ("empty args ['f', 'abs', []]", ["f", "abs", []]),
            ("bad arity ['f', 'clamp', [['n', 1]]]", ["f", "clamp", [["n", 1]]]),
            ("overflow round(1e305, 10)", ["f", "round", [["n", 1e305], ["n", 10]]]),
        ]
        for label, bad_ast in malformed_cases:
            raised = False
            try:
                tun_diff._eval_serialized_ast(bad_ast, {})
            except ValueError:
                raised = True
            s.chk(raised, f"AST evaluator rejects {label} with ValueError")

        bad_cfg = {
            "inputs": [
                {"id": "a", "label": "A", "default": None},
                {"id": "b", "label": "B", "default": True},
                {"id": "c", "label": "C", "default": float("nan")},
            ],
            "outputs": [
                {"id": "o_deep", "label": "Deep", "ast": deep_ast, "baseline": 7.0, "decimals": None},
                {"id": "o_trunc", "label": "Trunc", "ast": ["f", "abs", []], "baseline": 11.0, "decimals": None},
                {"id": "o_ovf", "label": "Ovf", "ast": ["f", "round", [["n", 1e305], ["n", 10]]], "baseline": 13.0},
                {"id": "o_badbase", "label": "BadBase", "ast": ["n"], "baseline": True},
                {"id": "o_nullbase", "label": "NullBase", "ast": ["v", "a"], "baseline": None},
            ],
        }
        base_out = tun_diff._eval_calculator_baselines(bad_cfg)
        s.eq("malformed calculator ASTs fall back cleanly without crashing",
             base_out, {"o_deep": 7.0, "o_trunc": 11.0, "o_ovf": 13.0, "o_badbase": 0.0, "o_nullbase": 0.0})

        # Full CLI diff on calculator with null/bool defaults, null decimals, overflow round, truncated AST
        calc_stub = (
            '<!DOCTYPE html><html lang="nb"><head><meta charset="utf-8"><title>Kalk test</title>'
            '<!-- PROVENANCE\n  Source data : test.json\n  Built : 2026-01-01\n  Made with : Tún — tun.community\n-->'
            '</head><body><div id="presets-row"></div><div id="inputs-list"></div><table id="sens-table"></table>'
            '<script>\nconst CFG = {cfg};\n</script></body></html>'
        )
        c_bad_1 = work / "calc-bad-1.html"
        c_bad_2 = work / "calc-bad-2.html"
        cfg_c1 = {
            "inputs": [
                {"id": "x", "label": "X", "default": None, "min": 0, "max": 10},
                {"id": "flag", "label": "Flag", "default": True, "min": False, "max": 10},
            ],
            "presets": [],
            "outputs": [
                {"id": "y", "label": "Y", "formula": "x", "ast": ["f", "round", [["n", 1e305], ["n", 10]]], "baseline": 5, "decimals": None},
            ],
        }
        cfg_c2 = {
            "inputs": [
                {"id": "x", "label": "X", "default": 2, "min": 0, "max": 10},
                {"id": "flag", "label": "Flag", "default": 1, "min": 0, "max": 10},
            ],
            "presets": [],
            "outputs": [
                {"id": "y", "label": "Y", "formula": "x", "ast": ["n"], "baseline": 10, "decimals": None},
            ],
        }
        c_bad_1.write_text(calc_stub.format(cfg=json.dumps(cfg_c1)), encoding="utf-8")
        c_bad_2.write_text(calc_stub.format(cfg=json.dumps(cfg_c2)), encoding="utf-8")
        r_cbad = _run_diff([str(c_bad_1), str(c_bad_2), "--json"])
        s.eq("calculator with null/bool defaults, null decimals, round overflow diffs cleanly", r_cbad.returncode, 0)
        cbad_rep = json.loads(r_cbad.stdout)
        s.chk(any(i["id"] == "flag" and "default" in i["changes"] for i in cbad_rep["details"]["inputs"]["changed"]),
              "bool default True vs int 1 detected cleanly (not conflated as numeric equality)")
        s.eq("calculator fallback baseline delta 5 -> 10 computed cleanly", cbad_rep["movers"][0]["delta"], 5.0)

        # 10b. Register with " · " inside cells (composite key tuple safety)
        delim_v1_csv = work / "delim-v1.csv"
        delim_v2_csv = work / "delim-v2.csv"
        delim_v1_csv.write_text('A,B,Val\n"x · y",z,10\nx,"y · z",20\n', encoding="utf-8")
        delim_v2_csv.write_text('A,B,Val\n"x · y",z,15\nx,"y · z",20\n', encoding="utf-8")
        delim_v1, delim_v2 = work / "delim-v1.html", work / "delim-v2.html"
        s.eq("build delimiter-collision register v1", _build_register(delim_v1_csv, delim_v1, columns="A,B,Val", numeric="Val").returncode, 0)
        s.eq("build delimiter-collision register v2", _build_register(delim_v2_csv, delim_v2, columns="A,B,Val", numeric="Val").returncode, 0)
        r_delim = _run_diff([str(delim_v1), str(delim_v2), "--json"])
        s.eq("register with ' · ' inside cells exits 0", r_delim.returncode, 0)
        d_rep = json.loads(r_delim.stdout)
        s.eq("register composite key tracks both ' · ' rows without collision (1 changed row)",
             (len(d_rep["details"]["added_rows"]), len(d_rep["details"]["removed_rows"]), len(d_rep["details"]["changed_rows"])),
             (0, 0, 1))
        s.eq("register detects exact cell change 10 -> 15 on ('x · y', 'z')",
             (d_rep["details"]["changed_rows"][0]["changes"][0]["old"], d_rep["details"]["changed_rows"][0]["changes"][0]["new"]),
             (10.0, 15.0))

        # 10c. Register with explicit META.numeric = [] and integer Id column + text-only +50% row count invariant
        txt_reg_v1_csv = work / "txtreg-v1.csv"
        txt_reg_v2_csv = work / "txtreg-v2.csv"
        txt_reg_v1_csv.write_text("Id,Navn,Status\n101,Alfa,Aktiv\n102,Beta,Aktiv\n", encoding="utf-8")
        txt_reg_v2_csv.write_text("Id,Navn,Status\n101,Alfa,Aktiv\n102,Beta,Aktiv\n103,Gamma,Ny\n", encoding="utf-8")
        txt_reg_v1, txt_reg_v2 = work / "txtreg-v1.html", work / "txtreg-v2.html"
        s.eq("build text-only register v1", _build_register(txt_reg_v1_csv, txt_reg_v1, columns="Id,Navn,Status", numeric="").returncode, 0)
        s.eq("build text-only register v2", _build_register(txt_reg_v2_csv, txt_reg_v2, columns="Id,Navn,Status", numeric="").returncode, 0)
        r_txt_json = _run_diff([str(txt_reg_v1), str(txt_reg_v2), "--json"])
        s.eq("text-only register diff exits 0", r_txt_json.returncode, 0)
        tr = json.loads(r_txt_json.stdout)
        s.eq("explicit META.numeric=[] does NOT sum integer Id column",
             tr["details"]["numeric_columns"]["moved"] + tr["details"]["numeric_columns"]["unchanged"], [])
        s.eq("text-only +50% row count preserves has_major == bool(major_movers)",
             (tr["has_major"], bool(tr["major_movers"]), tr["summary_counts"]["major"]),
             (True, True, 1))
        s.eq("text-only +50% row count records row_count mover (+50%)",
             (tr["movers"][0]["key"], tr["movers"][0]["old"], tr["movers"][0]["new"], tr["movers"][0]["pct"]),
             ("row_count", 2.0, 3.0, 50.0))
        txt_diff_html = work / "txt-reg-diff.html"
        r_txt_gate = _run_diff([str(txt_reg_v1), str(txt_reg_v2), "--fail-on-major", "--out", str(txt_diff_html)])
        s.eq("text-only +50% row count --fail-on-major exits 1", r_txt_gate.returncode, 1)
        s.chk("Antall rader" in r_txt_gate.stdout and "Antall rader" in txt_diff_html.read_text(encoding="utf-8"),
              "text-only row_count mover explained in both text summary and diff.html")

        # Bool in META.numeric is ignored (not treated as column 1)
        bool_reg_html = txt_reg_v1.read_text(encoding="utf-8").replace('"numeric":[]', '"numeric":[true]', 1)
        bool_reg_p = work / "bool-reg.html"
        bool_reg_p.write_text(bool_reg_html, encoding="utf-8")
        _cols, b_num, _rows = tun_diff._load_register_data(bool_reg_p, bool_reg_html)
        s.eq("bool in META.numeric is rejected (not treated as index 1)", b_num, set())

        # 10d. Register column changes + structural-change headline (NB & EN) in summary & diff.html
        col_v1_csv, col_v2_csv = work / "col-v1.csv", work / "col-v2.csv"
        col_v1_csv.write_text("Id,Navn,GammelKol\n1,Alfa,x\n", encoding="utf-8")
        col_v2_csv.write_text("Id,Navn,NyKol\n1,Alfa,y\n", encoding="utf-8")
        col_v1, col_v2 = work / "col-v1.html", work / "col-v2.html"
        s.eq("build column-change register v1", _build_register(col_v1_csv, col_v1, columns="Id,Navn,GammelKol", numeric="").returncode, 0)
        s.eq("build column-change register v2", _build_register(col_v2_csv, col_v2, columns="Id,Navn,NyKol", numeric="").returncode, 0)
        col_diff_nb, col_diff_en = work / "col-diff-nb.html", work / "col-diff-en.html"
        r_col_nb = _run_diff([str(col_v1), str(col_v2), "--lang", "nb", "--out", str(col_diff_nb)])
        r_col_en = _run_diff([str(col_v1), str(col_v2), "--lang", "en", "--out", str(col_diff_en)])
        s.eq("register column diff exits 0", (r_col_nb.returncode, r_col_en.returncode), (0, 0))
        s.chk("Strukturelle eller tekstlige endringer" in r_col_nb.stdout and "0 lagt til, 0 fjernet" not in r_col_nb.stdout,
              "NB structural headline replaces '0 lagt til, 0 fjernet'")
        s.chk("Structural or text changes detected" in r_col_en.stdout and "0 added, 0 removed" not in r_col_en.stdout,
              "EN structural headline replaces '0 added, 0 removed'")
        s.chk("NyKol" in r_col_nb.stdout and "GammelKol" in r_col_nb.stdout
              and "NyKol" in col_diff_nb.read_text(encoding="utf-8") and "GammelKol" in col_diff_nb.read_text(encoding="utf-8"),
              "register added/removed columns appear in both format_summary and diff.html")

        # 10e. Calculator input (added/removed) & preset changes in both format_summary and --out diff.html
        mod_io_v2 = copy.deepcopy(base_model)
        mod_io_v2["inputs"].append({
            "id": "ekstra_gebyr", "label": "Ekstra gebyr", "default": 500, "min": 0, "max": 2000, "step": 100, "unit": "kr",
        })
        mod_io_v2["presets"] = [p for p in mod_io_v2["presets"] if p["id"] != mod_io_v2["presets"][-1]["id"]]
        mod_io_v2["presets"][0]["values"]["antall"] = 140
        mod_io_v2["presets"].append({
            "id": "vekst_ny", "label": "Vekst ny",
            "values": {"antall": 180, "enhetspris": 250, "rabatt": 0, "faste_kostnader": 8000, "enhetskost": 110, "ekstra_gebyr": 500},
        })
        m_io_json = work / "m-io-v2.json"
        m_io_json.write_text(json.dumps(mod_io_v2), encoding="utf-8")
        calc_io_v2 = work / "calc-io-v2.html"
        s.eq("build calculator io-v2", _harness.call_builder("build_calculator.py", ["--data", str(m_io_json), "--title", "Kalk IO", "--out", str(calc_io_v2)]).returncode, 0)
        calc_diff_html = work / "calc-diff.html"
        r_calc_io = _run_diff([str(calc_v1), str(calc_io_v2), "--out", str(calc_diff_html)])
        s.eq("calculator input/preset diff exits 0", r_calc_io.returncode, 0)
        calc_diff_txt = calc_diff_html.read_text(encoding="utf-8")
        removed_preset_id = base_model["presets"][-1]["id"]
        s.chk("ekstra_gebyr" in r_calc_io.stdout and "vekst_ny" in r_calc_io.stdout and removed_preset_id in r_calc_io.stdout,
              "calculator added input & preset changes appear in format_summary")
        s.chk("ekstra_gebyr" in calc_diff_txt and "vekst_ny" in calc_diff_txt and removed_preset_id in calc_diff_txt,
              "calculator added input & preset changes appear in --out diff.html")

        # 10f. Comment injection ("--->" + "\n  Source data : FAKE" + "<script>")
        inj_title = "Rapport ---> \n  Source data : FAKE <script>alert(1)</script>"
        inj_out = work / "inj-diff.html"
        r_inj = _run_diff([str(dash_v1), str(dash_v2), "--title", inj_title, "--out", str(inj_out)])
        s.eq("comment-injection diff.html exits 0", r_inj.returncode, 0)
        inj_txt = inj_out.read_text(encoding="utf-8")
        comments = re.findall(r"<!--(.*?)-->", inj_txt, re.DOTALL)
        s.chk(bool(comments) and all("--" not in c for c in comments),
              "emitted diff.html has zero '--' inside any HTML comment")
        import tun_artefact  # noqa: E402
        import verify_standalone_core as vcore  # noqa: E402
        inj_prov = tun_artefact.extract_provenance(inj_txt)
        s.chk(inj_prov.get("source", "") != "FAKE" and "salg-v1.html" in inj_prov.get("source", ""),
              "comment injection cannot forge PROVENANCE Source data line", repr(inj_prov.get("source")))
        s.chk(vcore.check_no_stray_script_text(inj_txt)[0], "comment-injected diff.html passes Row 25 stray-<script check")
        s.chk(vcore.check_provenance(inj_txt)[0], "diff.html passes verify_standalone_core provenance check")

        # 10g. NaN / Infinity in dashboard payload cleanly refused (and allow_nan=False verified)
        nan_dash_html = dash_v2.read_text(encoding="utf-8").replace("3150", "NaN", 1)
        nan_dash_p = work / "dash-nan.html"
        nan_dash_p.write_text(nan_dash_html, encoding="utf-8")
        r_nan = _run_diff([str(dash_v1), str(nan_dash_p), "--json"])
        s.eq("NaN in dashboard payload refused with exit 2", r_nan.returncode, 2)
        s.chk("Traceback" not in r_nan.stderr and "non-finite" in r_nan.stderr.lower(),
              "NaN refusal is clean without traceback", r_nan.stderr.strip())
        inf_dash_html = dash_v2.read_text(encoding="utf-8").replace("3150", "Infinity", 1)
        inf_dash_p = work / "dash-inf.html"
        inf_dash_p.write_text(inf_dash_html, encoding="utf-8")
        r_inf = _run_diff([str(dash_v1), str(inf_dash_p), "--json"])
        s.eq("Infinity in dashboard payload refused with exit 2", r_inf.returncode, 2)
        s.chk("allow_nan=False" in (TOOLS / "tun_diff.py").read_text(encoding="utf-8"),
              "tun_diff.py passes allow_nan=False to json.dumps")

        # 10h. Dashboard flat dimension + major period shift -> has_major == bool(major_movers) == True
        per_v1_csv, per_v2_csv = work / "per-v1.csv", work / "per-v2.csv"
        per_v1_csv.write_text("Maaned,Region,Produkt,Belop\n2026-01,Oslo,Produkt A,500\n2026-02,Oslo,Produkt A,500\n", encoding="utf-8")
        per_v2_csv.write_text("Maaned,Region,Produkt,Belop\n2026-01,Oslo,Produkt A,900\n2026-02,Oslo,Produkt A,100\n", encoding="utf-8")
        per_v1, per_v2 = work / "per-v1.html", work / "per-v2.html"
        s.eq("build period-shift dashboard v1", _build_dashboard(per_v1_csv, per_v1).returncode, 0)
        s.eq("build period-shift dashboard v2", _build_dashboard(per_v2_csv, per_v2).returncode, 0)
        r_per = _run_diff([str(per_v1), str(per_v2), "--threshold", "10", "--fail-on-major", "--json"])
        s.eq("flat-dimension major period shift exits 1 under --fail-on-major", r_per.returncode, 1)
        per_rep = json.loads(r_per.stdout)
        s.eq("flat-dimension major period shift satisfies has_major == bool(major_movers)",
             (per_rep["has_major"], bool(per_rep["major_movers"]), len(per_rep["major_movers"])),
             (True, True, 2))

        # 10i. Generic table nested <table> + duplicate row labels
        nest_v1, nest_v2 = work / "nest-v1.html", work / "nest-v2.html"
        nest_tpl = (
            '<!DOCTYPE html><html lang="nb"><head><meta charset="utf-8"><title>Tabelltest</title>'
            '<!--\nPROVENANCE\n  Source data : tbl.csv\n  Built : 2026-01-01\n  Made with : Tún — tun.community\n-->'
            '</head><body><main><table><thead><tr><th>Sted</th><th>Verdi</th></tr></thead><tbody>'
            '<tr><th>Oslo<table><tr><td>mini</td></tr></table></th><td>{o1}</td></tr>'
            '<tr><th>Oslo</th><td>{o2}</td></tr>'
            '<tr><th>Bergen</th><td>{b1}</td></tr>'
            '</tbody></table></main></body></html>'
        )
        nest_v1.write_text(nest_tpl.format(o1="100", o2="200", b1="400"), encoding="utf-8")
        nest_v2.write_text(nest_tpl.format(o1="100", o2="300", b1="500"), encoding="utf-8")
        r_nest = _run_diff([str(nest_v1), str(nest_v2), "--json"])
        s.eq("nested-table + duplicate-row generic diff exits 0", r_nest.returncode, 0)
        n_rep = json.loads(r_nest.stdout)
        moved_keys = {m["key"]: m["delta"] for m in n_rep["movers"]}
        s.eq("nested <table> preserves outer rows and disambiguates duplicate 'Oslo' -> 'Oslo #2'",
             moved_keys, {"Oslo #2": 100.0, "Bergen": 100.0})

        # ------------------------------------------------------------------
        # 11. Acyclic module DAG (tun_diff must NOT import tun)
        # ------------------------------------------------------------------
        print("\n11. Acyclic module DAG")
        tree = ast.parse((TOOLS / "tun_diff.py").read_text(encoding="utf-8"))
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        forbidden_imports = sorted(imported & {"tun", "tun_refresh", "tun_split", "tun_schedule"})
        s.eq("tun_diff does not import tun or sibling orchestrators", forbidden_imports, [])

        # ------------------------------------------------------------------
        # 12. Mutation controls (4 independent mutations proving the suite catches regressions)
        # ------------------------------------------------------------------
        print("\n12. Mutation controls via _harness.call_mutated")

        # Mutation 1: break threshold classification (_is_major always returns False)
        m1 = _harness.call_mutated(
            "tun_diff.py",
            [("return abs(pct) >= threshold_pct", "return False")],
            [str(dash_v1), str(dash_v2), "--threshold", "10", "--fail-on-major"],
        )
        s.chk(m1.returncode == 0, "mutation 1 (broken threshold classification) slips --fail-on-major -> suite detects it")

        # Mutation 2: break added key detection (added_keys forced empty)
        m2 = _harness.call_mutated(
            "tun_diff.py",
            [("added_keys = new_keys - old_keys", "added_keys = set()")],
            [str(dash_v1), str(dash_v2), "--json"],
        )
        m2_rep = json.loads(m2.stdout) if m2.returncode == 0 else {}
        s.chk(m2_rep.get("added") == [], "mutation 2 (broken added-key detection) drops Produkt E -> suite detects it")

        # Mutation 3: break HTML escaping (_esc returns raw text)
        mut_diff_html = work / "mutated-diff.html"
        m3 = _harness.call_mutated(
            "tun_diff.py",
            [("return html.escape(str(text), quote=True)", "return str(text)")],
            [str(h1_html), str(h2_html), "--out", str(mut_diff_html)],
        )
        s.chk(m3.returncode == 0 and "<script>alert(1)</script>" in mut_diff_html.read_text(encoding="utf-8"),
              "mutation 3 (broken HTML escaping) leaks raw <script> -> suite detects it")

        # Mutation 4: break kind-mismatch guard
        m4 = _harness.call_mutated(
            "tun_diff.py",
            [("if old_kind != new_kind:", "if False:")],
            [str(dash_v1), str(reg_v1)],
        )
        s.chk(not ("dashboard" in m4.stderr and "register" in m4.stderr),
              "mutation 4 (disabled kind-mismatch guard) loses explicit kind refusal -> suite detects it")

    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
