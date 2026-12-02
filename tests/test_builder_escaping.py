#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Caller inputs and cell values must never become markup or script (with in-memory mutation controls)."""
from __future__ import annotations

import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _harness  # noqa: E402
import pw_pool  # noqa: E402

ROOT = _harness.ROOT
TITLE = 'Salg <b>&"x" <img src=x onerror=alert(1)>'
COLUMN = 'Navn "sitert"'
SOURCE = 'fil med & og "tegn"'
REQUESTED_BY = "Test <i>"
MUTATIONS = (
    ("as_script_json(value)", 'f\'"{value}"\''),
    ("html.escape(args.title)", "str(args.title)"),
    ("html.escape(source_name)", "str(source_name)"),
    ("as_script_json(source_name)", 'f\'"{source_name}"\''),
)


def _call(name: str, argv: list[str]) -> _harness.RunResult:
    try:
        return _harness.call_builder(name, argv)
    except SystemExit as exc:
        msg = exc.code if isinstance(exc.code, str) else ""
        code = 1 if isinstance(exc.code, str) else (exc.code if isinstance(exc.code, int) else 2)
        return _harness.RunResult(code, "", msg)


def probe(page, path: pathlib.Path) -> dict:
    errors, dialogs = [], []
    on_err = lambda e: errors.append(str(e))
    on_dlg = lambda d: (dialogs.append(d.message), d.dismiss())
    page.on("pageerror", on_err); page.on("dialog", on_dlg)
    try:
        page.goto(path.resolve().as_uri(), wait_until="load")
        page.evaluate("() => new Promise(r => requestAnimationFrame(r))")
        out = page.evaluate("""() => ({
            h1: document.querySelector('h1') ? document.querySelector('h1').textContent : null,
            injected: !!document.querySelector('h1 b, h1 img'),
            xss: window.__xss || 0,
            meta: (typeof META !== 'undefined') ? META.dimension : null,
            headers: [...document.querySelectorAll('#tbl thead th')].map(e => e.dataset.col),
        })""")
    finally:
        page.remove_listener("pageerror", on_err); page.remove_listener("dialog", on_dlg)
    return {**out, "errors": errors, "dialogs": dialogs}


def main() -> int:
    s = _harness.Suite()
    if not pw_pool.activate():
        s.chk(False, "playwright is installed")
        return s.finish()
    from playwright.sync_api import sync_playwright

    breakout = "</script><script>window.__xss=(window.__xss||0)+1;</script>"
    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        data = tmp / "nasty.csv"
        data.write_text(f'{COLUMN},Maaned,Belop\n"{breakout}",2026-01,10\nB,2026-02,20\n', "utf-8")
        dash_args = ["--data", str(data), "--title", TITLE, "--dimension", COLUMN, "--measure", "Belop",
                     "--time", "Maaned", "--source", SOURCE, "--requested-by", REQUESTED_BY]
        new_out = tmp / "new.html"
        r = _call("build_dashboard", [*dash_args, "--out", str(new_out)])
        s.chk(r.returncode == 0 and new_out.is_file(), "hostile dashboard build succeeds", r.stderr)

        kpi_col = "Region<img src=x onerror=window.__xss=(window.__xss||0)+1>"
        kpi_csv, kpi_out = tmp / "kpi.csv", tmp / "kpi.html"
        kpi_csv.write_text(f'"{kpi_col}",Maaned,Belop\nOslo,2026-01,10\nBergen,2026-02,20\n', "utf-8")
        s.chk(_call("build_dashboard", ["--data", str(kpi_csv), "--title", "KPI", "--dimension", kpi_col,
              "--measure", "Belop", "--time", "Maaned", "--source", SOURCE, "--requested-by", REQUESTED_BY,
              "--out", str(kpi_out)]).returncode == 0 and kpi_out.is_file(), "hostile default KPI column build succeeds")

        coll_csv, coll_out = tmp / "coll.csv", tmp / "coll.html"
        coll_csv.write_text('"Col {{DATA_BLOCK}}",Maaned,Belop\n"{{FEEDBACK_BLOCK}}",2026-01,10\n', "utf-8")
        rc = _call("build_dashboard", ["--data", str(coll_csv), "--title", "Collision",
             "--dimension", "Col {{DATA_BLOCK}}", "--measure", "Belop", "--time", "Maaned",
             "--feedback-to", "feedback@example.com", "--out", str(coll_out)])
        s.chk(rc.returncode != 0 and not coll_out.exists(), "dashboard {{DATA_BLOCK}}/{{FEEDBACK_BLOCK}} collision refused")

        cube_csv, cube_out = tmp / "cube.csv", tmp / "cube.html"
        cube_csv.write_text(f'Region,Produkt,Belop\n"{breakout}",A,100\nBergen,B,200\n', "utf-8")
        s.chk(_call("build_cube_dashboard", ["--data", str(cube_csv), "--title", "Cube", "--dims", "Region,Produkt",
              "--measures", "Belop", "--feedback-to", "feedback@example.com", "--source", SOURCE,
              "--requested-by", REQUESTED_BY, "--out", str(cube_out)]).returncode == 0 and cube_out.is_file(),
              "cube hostile </script> build succeeds")

        cc_csv, cc_out = tmp / "cc.csv", tmp / "cc.html"
        cc_csv.write_text('Region,Produkt,Belop\n"{{FEEDBACK_BLOCK}}",A,100\n', "utf-8")
        rcc = _call("build_cube_dashboard", ["--data", str(cc_csv), "--title", "CC", "--dims", "Region,Produkt",
              "--measures", "Belop", "--feedback-to", "feedback@example.com", "--out", str(cc_out)])
        s.chk(rcc.returncode != 0 and not cc_out.exists(), "cube {{FEEDBACK_BLOCK}} refused")

        surv_csv, surv_out = tmp / "surv.csv", tmp / "surv.html"
        surv_csv.write_text("Sporsmal,Svar,Enhet\n" + f'Q1,5,"{breakout}"\n' * 6 + "Q1,4,Bergen\n" * 6, "utf-8")
        s.chk(_call("build_survey_dashboard", ["--data", str(surv_csv), "--title", "Survey", "--segments", "Enhet",
              "--feedback-to", "feedback@example.com", "--source", SOURCE, "--requested-by", REQUESTED_BY,
              "--out", str(surv_out)]).returncode == 0 and surv_out.is_file(), "survey hostile </script> build succeeds")

        reg_csv, reg_out = tmp / "reg.csv", tmp / "reg.html"
        reg_csv.write_text("Navn,Belop\nAlfa,100\nBeta,200\n", "utf-8")
        s.chk(_call("build_register", ["--data", str(reg_csv), "--title", "Reg", "--numeric", "Belop",
              "--source", SOURCE, "--requested-by", "Role --><script>window.__xss=(window.__xss||0)+1;</script><!--",
              "--out", str(reg_out)]).returncode == 0 and reg_out.is_file(), "register comment-breakout build succeeds")

        op_csv, op_out = tmp / "op.csv", tmp / "op.html"
        op_csv.write_text('Region,Periode,Belop\nNord,"2025 <img src=x onerror=window.__xss=(window.__xss||0)+1>",100\n'
                          'Nord,"2026 --><script>window.__xss=(window.__xss||0)+1;</script><!--",120\n', "utf-8")
        s.chk(_call("build_onepager", ["--data", str(op_csv), "--title", "OP", "--dimension", "Region",
              "--measure", "Belop", "--period", "Periode", "--source", SOURCE, "--requested-by", REQUESTED_BY,
              "--out", str(op_out)]).returncode == 0 and op_out.is_file(), "onepager hostile period build succeeds")

        bp_csv, bp_out = tmp / "bp.csv", tmp / "bp.html"
        bp_csv.write_text('Enhet,Dager\n"Nord {{FEEDBACK_BLOCK}}",10\n"Nord {{FEEDBACK_BLOCK}}",15\n"Nord {{FEEDBACK_BLOCK}}",20\n'
                          "Sor,5\nSor,8\nSor,12\n", "utf-8")
        rbp = _call("build_boxplot", ["--data", str(bp_csv), "--value", "Dager", "--group", "Enhet",
              "--title", "BP", "--feedback-to", "feedback@example.com", "--out", str(bp_out)])
        s.chk(rbp.returncode == 2 and not bp_out.exists() and "FEEDBACK_BLOCK" in rbp.stderr, "boxplot {{FEEDBACK_BLOCK}} refused")

        src = (ROOT / "tools" / "build_dashboard.py").read_text("utf-8")
        s.chk(all(src.count(old) == 1 for old, _ in MUTATIONS) and src.count("as_script_json(rows)") == 1,
              "every mutation anchor occurs exactly once in build_dashboard.py")
        old_out, rows_out = tmp / "mutant.html", tmp / "mutant-rows.html"
        _harness.call_mutated("build_dashboard", MUTATIONS, [*dash_args, "--out", str(old_out)])
        _harness.call_mutated("build_dashboard", (("as_script_json(rows)", "json.dumps(rows)"),), [*dash_args, "--out", str(rows_out)])

        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            pg = browser.new_page()
            try:
                got = probe(pg, new_out)
                s.eq("current: h1 reads title back", got["h1"], TITLE)
                s.chk(not got["injected"] and got["xss"] == 0 and not got["dialogs"] and not got["errors"],
                      "current: no injected element, xss, dialog, or page error")
                s.chk(got["meta"] == COLUMN and COLUMN in got["headers"], "current: column name survived JS and table header")

                for label, target in (("dashboard-kpi", kpi_out), ("cube", cube_out), ("survey", surv_out),
                                      ("register", reg_out), ("onepager", op_out)):
                    res = probe(pg, target)
                    s.chk(res["xss"] == 0 and not res["errors"], f"{label}: hostile payload inert", str(res["errors"]))

                was = probe(pg, old_out)
                fired = [k for k in ("h1", "injected", "meta", "errors", "dialogs", "xss")
                         if (was[k] != TITLE if k == "h1" else was[k] != COLUMN if k == "meta" else bool(was[k]))]
                s.chk(bool(fired), "mutation: unescaped builder fails checks")
                s.chk(probe(pg, rows_out)["xss"] > 0, "mutation: json.dumps(rows) fires xss")
            finally:
                pg.close(); browser.close()
    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
