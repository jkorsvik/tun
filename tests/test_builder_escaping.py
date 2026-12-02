#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the caller types must not become markup or code.

ROADMAP A0b. The dashboard builder pasted its own arguments into the template: the
title into `<h1>` and `<title>`, a column name into a JavaScript string. So a title of
`<img src=x onerror=…>` ran script in a file people open in a tenant's document store,
and a column named `Navn "sitert"` ended the string literal it was pasted into and
stopped the page (`Unexpected identifier`).

Three assertions, on one hostile build, then a mutation that proves they can fail:

  1. the `<h1>` reads the title back, character for character;
  2. no element made of the title exists (nothing was parsed as markup);
  3. `META` is defined and `META.dimension` is the column name, so the JavaScript
     string survived a quote.

The mutation is not a patched copy of the test: it copies today's tree, strips the
four calls that make a value safe, rebuilds the same input, and requires the checks to
fail. A gate that cannot fail proves nothing, and this one shipped broken twice: once
because no mutation existed, and once because the mutant was pinned to `origin/main`,
so the day the fix merged the control could no longer fail. Any mutation that does not
land exactly once aborts the run instead of passing quietly.

    uv run --extra verify python tests/test_builder_escaping.py
"""
from __future__ import annotations

import pathlib
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
BUILDER = ROOT / "tools" / "build_dashboard.py"
ORIGINAL = BUILDER.read_text(encoding="utf-8")
TITLE = 'Salg <b>&"x" <img src=x onerror=alert(1)>'
COLUMN = 'Navn "sitert"'
SOURCE = 'fil med & og "tegn"'
REQUESTED_BY = "Test <i>"

checks = failed = 0


def check(ok: bool, what: str, detail: str = "") -> None:
    global checks, failed
    checks += 1
    print(f"  {'✓' if ok else '✗'} {what}" + ("" if ok else f" — {detail}"))
    if not ok:
        failed += 1


def build(builder: pathlib.Path, data: pathlib.Path, out: pathlib.Path,
          tools_dir: pathlib.Path | None = None) -> subprocess.CompletedProcess:
    """Build with one builder. `tools_dir` is a tree to import from (tokens, i18n)."""
    env = {"PATH": "/usr/bin:/bin:/usr/local/bin",
           "TUN_TOKENS": "", "PYTHONPATH": str(tools_dir) if tools_dir else ""}
    return subprocess.run(
        [sys.executable, str(builder), "--data", str(data), "--title", TITLE,
         "--dimension", COLUMN, "--measure", "Belop", "--time", "Maaned",
         "--source", SOURCE, "--requested-by", REQUESTED_BY, "--out", str(out)],
        capture_output=True, text=True, cwd=ROOT, env=env, timeout=120)


# The mutation is the bug itself, re-applied to today's source: each entry is the call
# that makes the value safe, and what the builder did before it existed. Pinning a commit
# instead (this test did, to `origin/main`) dies the day the fix merges: the mutant then
# carries the fix too and the control can never fail again.
MUTATIONS = (
    ("as_script_json(value)", 'f\'"{value}"\''),
    ("html.escape(args.title)", "str(args.title)"),
    ("html.escape(source_name)", "str(source_name)"),
    ("as_script_json(source_name)", 'f\'"{source_name}"\''),
)


def mutated_builder(tmp: pathlib.Path,
                    mutations: tuple[tuple[str, str], ...] = MUTATIONS,
                    subdir: str = "mutant") -> tuple[pathlib.Path, pathlib.Path, list[str]]:
    """A copy of today's builder with escaping calls removed, in a tree it can run from.

    Returns the tree, the builder, and one line per mutation that applied."""
    tree = tmp / subdir
    for name in ("tools", "templates", "plugins"):
        src = ROOT / name
        if src.is_dir():
            shutil.copytree(src, tree / name,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    builder = tree / "tools" / "build_dashboard.py"
    if not builder.is_file():
        return tree, builder, []
    source = builder.read_text(encoding="utf-8")
    applied, missing = [], []
    for old, new in mutations:
        count = source.count(old)
        if count != 1:
            missing.append(f"{old!r} appears {count} times")
        source = source.replace(old, new)
        applied.append(f"{old} -> {new}")
    if missing:
        # A mutation that did not land leaves the safe builder in place, and the control
        # then "passes" while proving nothing. Refuse to run it.
        sys.exit("error: the mutation did not apply: " + "; ".join(missing))
    builder.write_text(source, encoding="utf-8")
    return tree, builder, applied


def probe(page, path: pathlib.Path) -> dict:
    errors: list[str] = []
    dialogs: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
    page.goto(path.resolve().as_uri())
    page.wait_for_timeout(300)
    out = page.evaluate("""() => ({
        h1: document.querySelector('h1') ? document.querySelector('h1').textContent : null,
        injected: !!document.querySelector('h1 b, h1 img'),
        xss: window.__xss || 0,
        meta: (typeof META !== 'undefined') ? META.dimension : null,
        headers: [...document.querySelectorAll('#tbl thead th')].map(e => e.dataset.col),
        chart: !!document.querySelector('#chart1 svg text, #chart1 svg rect'),
    })""")
    out["errors"] = errors
    out["dialogs"] = dialogs
    return out


def assertions(name: str, got: dict) -> None:
    check(got["h1"] == TITLE, f"{name}: the heading reads the title back", repr(got["h1"])[:120])
    check(not got["injected"], f"{name}: nothing in the title became an element")
    check(got["xss"] == 0, f"{name}: </script> cell did not break out of script", repr(got["xss"]))
    check(got["meta"] == COLUMN, f"{name}: the column name survived its JavaScript string",
          repr(got["meta"]))
    check(COLUMN in got["headers"], f"{name}: the table header shows the column name",
          str(got["headers"]))
    check(not got["errors"], f"{name}: no page error", "; ".join(got["errors"])[:160])
    check(not got["dialogs"], f"{name}: nothing in the title ran script", str(got["dialogs"])[:120])


def main() -> int:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("  ✗ playwright is not installed, so nothing was measured")
        print("    install: uv sync --extra verify && uv run playwright install chromium")
        return 1

    breakout = "</script><script>window.__xss=(window.__xss||0)+1;</script>"

    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        data = tmp / "nasty.csv"
        data.write_text(
            f'{COLUMN},Maaned,Belop\n'
            f'"{breakout}",2026-01,10\n'
            f'B,2026-02,20\n',
            encoding="utf-8",
        )
        new_out = tmp / "new.html"
        r = build(BUILDER, data, new_out)
        check(new_out.is_file(), "the hostile build succeeds", (r.stderr or r.stdout)[-200:])
        if not new_out.is_file():
            print(f"\n{checks - failed}/{checks} checks passed")
            return 1

        # Default KPI cards (no --kpis / --measure-kind) must escape hostile column names.
        kpi_col = 'Region<img src=x onerror=window.__xss=(window.__xss||0)+1>'
        kpi_csv = tmp / "kpi.csv"
        kpi_csv.write_text(
            f'"{kpi_col}",Maaned,Belop\nOslo,2026-01,10\nBergen,2026-02,20\n',
            encoding="utf-8",
        )
        kpi_out = tmp / "kpi.html"
        rc_kpi = subprocess.run(
            [sys.executable, str(BUILDER), "--data", str(kpi_csv), "--title", "KPI Escaping",
             "--dimension", kpi_col, "--measure", "Belop", "--time", "Maaned",
             "--source", SOURCE, "--requested-by", REQUESTED_BY, "--out", str(kpi_out)],
            capture_output=True, text=True, cwd=ROOT, timeout=120,
        )
        check(rc_kpi.returncode == 0 and kpi_out.is_file(),
              "dashboard: hostile default KPI column build succeeds",
              (rc_kpi.stderr or rc_kpi.stdout)[-200:])

        # Single-pass fill_template() must never expand {{DATA_BLOCK}} or {{FEEDBACK_BLOCK}}
        # inside user data into <script>, and must refuse any {{UPPER}} token before writing.
        coll_csv = tmp / "collision.csv"
        coll_csv.write_text(
            '"Col {{DATA_BLOCK}}",Maaned,Belop\n"{{FEEDBACK_BLOCK}}",2026-01,10\n',
            encoding="utf-8",
        )
        coll_out = tmp / "collision.html"
        rc_coll = subprocess.run(
            [sys.executable, str(BUILDER), "--data", str(coll_csv), "--title", "Collision",
             "--dimension", "Col {{DATA_BLOCK}}", "--measure", "Belop", "--time", "Maaned",
             "--feedback-to", "feedback@example.com",
             "--source", SOURCE, "--requested-by", REQUESTED_BY, "--out", str(coll_out)],
            capture_output=True, text=True, cwd=ROOT, timeout=120,
        )
        check(rc_coll.returncode != 0 and not coll_out.exists()
              and "template placeholders not substituted" in rc_coll.stderr,
              "dashboard: {{DATA_BLOCK}}/{{FEEDBACK_BLOCK}} in data is not expanded and is refused",
              (rc_coll.stderr or rc_coll.stdout)[-200:])

        # Cube and survey builders inline JSON in <script>; verify </script> stays inert and
        # {{FEEDBACK_BLOCK}} in a cell is never expanded into <script>.
        cube_csv = tmp / "cube.csv"
        cube_csv.write_text(
            f'Region,Produkt,Belop\n"{breakout}",A,100\nBergen,B,200\n',
            encoding="utf-8",
        )
        cube_out = tmp / "cube.html"
        rc_cube = subprocess.run(
            [sys.executable, str(ROOT / "tools" / "build_cube_dashboard.py"),
             "--data", str(cube_csv), "--title", "Hostile Cube",
             "--dims", "Region,Produkt", "--measures", "Belop",
             "--feedback-to", "feedback@example.com",
             "--source", SOURCE, "--requested-by", REQUESTED_BY, "--out", str(cube_out)],
            capture_output=True, text=True, cwd=ROOT, timeout=120,
        )
        check(rc_cube.returncode == 0 and cube_out.is_file(),
              "cube: hostile </script> build succeeds",
              (rc_cube.stderr or rc_cube.stdout)[-200:])

        cube_coll = tmp / "cube-coll.csv"
        cube_coll.write_text('Region,Produkt,Belop\n"{{FEEDBACK_BLOCK}}",A,100\n', encoding="utf-8")
        cube_coll_out = tmp / "cube-coll.html"
        rc_cube_coll = subprocess.run(
            [sys.executable, str(ROOT / "tools" / "build_cube_dashboard.py"),
             "--data", str(cube_coll), "--title", "Cube Collision",
             "--dims", "Region,Produkt", "--measures", "Belop",
             "--feedback-to", "feedback@example.com", "--out", str(cube_coll_out)],
            capture_output=True, text=True, cwd=ROOT, timeout=120,
        )
        check(rc_cube_coll.returncode != 0 and not cube_coll_out.exists()
              and "FEEDBACK_BLOCK" in rc_cube_coll.stderr,
              "cube: {{FEEDBACK_BLOCK}} cell is not expanded and is refused cleanly",
              (rc_cube_coll.stderr or rc_cube_coll.stdout)[-200:])

        survey_csv = tmp / "survey.csv"
        survey_csv.write_text(
            'Sporsmal,Svar,Enhet\n'
            + (f'Q1,5,"{breakout}"\n' * 6)
            + ('Q1,4,Bergen\n' * 6),
            encoding="utf-8",
        )
        survey_out = tmp / "survey.html"
        rc_survey = subprocess.run(
            [sys.executable, str(ROOT / "tools" / "build_survey_dashboard.py"),
             "--data", str(survey_csv), "--title", "Hostile Survey",
             "--segments", "Enhet", "--feedback-to", "feedback@example.com",
             "--source", SOURCE, "--requested-by", REQUESTED_BY, "--out", str(survey_out)],
            capture_output=True, text=True, cwd=ROOT, timeout=120,
        )
        check(rc_survey.returncode == 0 and survey_out.is_file(),
              "survey: hostile </script> build succeeds",
              (rc_survey.stderr or rc_survey.stdout)[-200:])

        # Register provenance comment breakout (--requested-by) and onepager --period XSS.
        reg_csv = tmp / "reg.csv"
        reg_csv.write_text("Navn,Belop\nAlfa,100\nBeta,200\n", encoding="utf-8")
        reg_out = tmp / "reg.html"
        rc_reg = subprocess.run(
            [sys.executable, str(ROOT / "tools" / "build_register.py"),
             "--data", str(reg_csv), "--title", "Hostile Register",
             "--numeric", "Belop", "--source", SOURCE,
             "--requested-by", "Role --><script>window.__xss=(window.__xss||0)+1;</script><!--",
             "--out", str(reg_out)],
            capture_output=True, text=True, cwd=ROOT, timeout=120,
        )
        check(rc_reg.returncode == 0 and reg_out.is_file(),
              "register: hostile --requested-by comment breakout build succeeds",
              (rc_reg.stderr or rc_reg.stdout)[-200:])

        op_csv = tmp / "op.csv"
        op_csv.write_text(
            'Region,Periode,Belop\n'
            'Nord,"2025 <img src=x onerror=window.__xss=(window.__xss||0)+1>",100\n'
            'Nord,"2026 --><script>window.__xss=(window.__xss||0)+1;</script><!--",120\n',
            encoding="utf-8",
        )
        op_out = tmp / "op.html"
        rc_op = subprocess.run(
            [sys.executable, str(ROOT / "tools" / "build_onepager.py"),
             "--data", str(op_csv), "--title", "Hostile Onepager",
             "--dimension", "Region", "--measure", "Belop", "--period", "Periode",
             "--source", SOURCE, "--requested-by", REQUESTED_BY, "--out", str(op_out)],
            capture_output=True, text=True, cwd=ROOT, timeout=120,
        )
        check(rc_op.returncode == 0 and op_out.is_file(),
              "onepager: hostile --period values build succeeds",
              (rc_op.stderr or rc_op.stdout)[-200:])

        bp_csv = tmp / "bp.csv"
        bp_csv.write_text(
            'Enhet,Dager\n'
            '"Nord {{FEEDBACK_BLOCK}}",10\n"Nord {{FEEDBACK_BLOCK}}",15\n"Nord {{FEEDBACK_BLOCK}}",20\n'
            'Sor,5\nSor,8\nSor,12\n',
            encoding="utf-8",
        )
        bp_out = tmp / "bp.html"
        rc_bp = subprocess.run(
            [sys.executable, str(ROOT / "tools" / "build_boxplot.py"),
             "--data", str(bp_csv), "--value", "Dager", "--group", "Enhet",
             "--title", "Hostile Boxplot", "--feedback-to", "feedback@example.com",
             "--source", SOURCE, "--requested-by", REQUESTED_BY, "--out", str(bp_out)],
            capture_output=True, text=True, cwd=ROOT, timeout=120,
        )
        check(rc_bp.returncode == 2 and not bp_out.exists()
              and "FEEDBACK_BLOCK" in rc_bp.stderr,
              "boxplot: {{FEEDBACK_BLOCK}} in group label is not expanded into <script> and exits 2",
              (rc_bp.stderr or rc_bp.stdout)[-200:])

        tree, mutant, applied = mutated_builder(tmp)
        old_out = tmp / "mutant.html"
        if mutant.is_file():
            check(mutant.read_text(encoding="utf-8") != ORIGINAL,
                  "mutation: the mutant builder is not today's builder",
                  f"{len(applied)} mutation(s) applied")
            build(mutant, data, old_out, tree / "tools")

        rows_tree, rows_mutant, _ = mutated_builder(
            tmp, (("as_script_json(rows)", "json.dumps(rows)"),), subdir="mutant-rows"
        )
        rows_out = tmp / "mutant-rows.html"
        if rows_mutant.is_file():
            build(rows_mutant, data, rows_out, rows_tree / "tools")

        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page()
            assertions("current", probe(page, new_out))
            page.close()
            for label, target in (("dashboard-kpi", kpi_out), ("cube", cube_out),
                                  ("survey", survey_out), ("register", reg_out),
                                  ("onepager", op_out)):
                if not target.is_file():
                    continue
                page = browser.new_page()
                errs: list[str] = []
                page.on("pageerror", lambda e: errs.append(str(e)))
                page.goto(target.resolve().as_uri())
                page.wait_for_timeout(300)
                xss = page.evaluate("() => window.__xss || 0")
                check(xss == 0 and not errs,
                      f"{label}: hostile payload stays inert with no page error",
                      f"xss={xss} errors={errs[:2]}")
                page.close()
            if mutant.is_file() and old_out.is_file():
                page = browser.new_page()
                was = probe(page, old_out)
                page.close()
                fired = [k for k in ("h1", "injected", "meta", "errors", "dialogs", "xss")
                         if (was[k] != TITLE if k == "h1" else
                             was[k] != COLUMN if k == "meta" else bool(was[k]))]
                check(bool(fired),
                      "mutation: the unescaped builder fails these checks, so the gate can fail",
                      f"the mutant survived; signals checked: {fired}")
            else:
                check(False, "mutation: the mutant builder could be built",
                      f"tree={tree} builder={mutant} out={old_out}")
            if rows_mutant.is_file() and rows_out.is_file():
                page = browser.new_page()
                rows_was = probe(page, rows_out)
                page.close()
                check(rows_was["xss"] > 0,
                      "mutation: replacing as_script_json(rows) with json.dumps(rows) fires xss",
                      f"xss={rows_was['xss']}")
            else:
                check(False, "mutation: the rows-json mutant builder could be built",
                      f"builder={rows_mutant} out={rows_out}")
            browser.close()

    print()
    print(f"{checks - failed}/{checks} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
