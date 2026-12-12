#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Independent verification suite for the "What if?" scenario calculator (58-scenario-calculator)."""
from __future__ import annotations

import copy
import json
import pathlib
import re
import sys
import tempfile
from typing import Any

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import (  # noqa: E402
    ROOT,
    Suite,
    call_builder,
    call_mutated,
    check_en_clean,
    has_playwright,
    num,
    table_rows,
)
import pw_pool  # noqa: E402
import verify_standalone_core as core  # noqa: E402

EXAMPLE = ROOT / "examples" / "58-scenario-calculator"
DATA = EXAMPLE / "modell.json"
PAGE = EXAMPLE / "kalkulator.html"
TEMPLATE = ROOT / "templates" / "calculator.html"

VAL_RE = re.compile(r'data-val="([^"]+)">([^<]+)<')
FORMULA_RE = re.compile(r'data-formula="([^"]+)">([^<]+)<')
CALC_RE = re.compile(r'data-calc="([^"]+)">([^<]+)<')


def build_args(data: pathlib.Path, out: pathlib.Path, *extra: str, lang: str = "nb") -> list[str]:
    return [
        "--data", str(data),
        "--title", "Hva hvis? Pris- og volumkalkulator",
        "--source", "Syntetisk eksempelmodell (modell.json)",
        "--requested-by", "Prosjekteier",
        "--lang", lang,
        "--out", str(out),
        *extra,
    ]


def independent_eval(vals: dict[str, float]) -> dict[str, float]:
    """Re-derive every output of modell.json directly in Python without calling the builder."""
    brutto = vals["antall"] * vals["enhetspris"]
    netto = brutto * (1.0 - vals["rabatt"] / 100.0)
    kost = vals["faste_kostnader"] + vals["antall"] * vals["enhetskost"]
    res = netto - kost
    margin = res / max(netto, 1.0) * 100.0
    return {
        "brutto_omsetning": brutto,
        "netto_omsetning": netto,
        "totalkostnad": kost,
        "resultat": res,
        "margin_pct": margin,
    }


def extract_kpis(page: str) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    vals = dict(VAL_RE.findall(page))
    formulas = dict(FORMULA_RE.findall(page))
    calcs = dict(CALC_RE.findall(page))
    return vals, formulas, calcs


def write_json(path: pathlib.Path, obj: Any) -> pathlib.Path:
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def main() -> int:
    s = Suite()
    model = json.loads(DATA.read_text(encoding="utf-8"))
    base_inputs = {inp["id"]: float(inp["default"]) for inp in model["inputs"]}
    expected_base = independent_eval(base_inputs)

    # 1. Template discipline: zero raw hex colors in <style>, zero eval / new Function / innerHTML.
    tmpl_text = TEMPLATE.read_text(encoding="utf-8")
    style_match = re.search(r"<style>(.*?)</style>", tmpl_text, re.S)
    style_css = style_match.group(1) if style_match else ""
    raw_hex = re.findall(r"#[0-9a-fA-F]{3,8}\b", style_css)
    s.chk(not raw_hex, "template <style> carries zero raw hex colors", str(raw_hex))
    s.chk("@media print" in style_css and "@media screen and (prefers-color-scheme:dark)" in style_css
          and style_css.index("@media print") < style_css.index("@media screen and (prefers-color-scheme:dark)"),
          "@media print precedes dark media block")
    s.chk("eval(" not in tmpl_text and "new Function" not in tmpl_text and "innerHTML" not in tmpl_text,
          "template contains zero eval(), new Function, or innerHTML")
    s.chk("function tokenize" not in tmpl_text and "function parseTokens" not in tmpl_text,
          "template carries no duplicate JS tokenizer/parser (uses pre-validated AST)")

    with tempfile.TemporaryDirectory(prefix="tun-calc-") as raw_tmp:
        work = pathlib.Path(raw_tmp)

        # 2. Pinned rebuild & byte-for-byte reproducibility against committed example.
        rebuilt = work / "kalkulator.html"
        res = call_builder("build_calculator", build_args(DATA, rebuilt))
        s.chk(res.returncode == 0, "builder exits 0 on modell.json", res.stderr[-300:])
        page = rebuilt.read_text(encoding="utf-8")
        s.chk(rebuilt.read_bytes() == PAGE.read_bytes(), "pinned rebuild matches committed kalkulator.html byte for byte")
        s.chk("eval(" not in page and "new Function" not in page, "built artefact contains zero eval() or new Function")

        # 3. Independently verify every baseline KPI, formula, substituted calc, and sensitivity row.
        vals, formulas, calcs = extract_kpis(page)
        s.eq("all five outputs pre-rendered in static HTML", len(vals), 5)
        for out in model["outputs"]:
            oid = out["id"]
            dec = out["decimals"]
            unit = out["unit"]
            got_num = num(vals[oid].replace(unit, "").strip())
            want_num = round(expected_base[oid], dec)
            s.chk(abs(got_num - want_num) <= 10 ** (-dec) * 0.51,
                  f"baseline KPI {oid} matches independent calculation",
                  f"got {vals[oid]!r} ({got_num}), want {want_num}")
            s.eq(f"symbolic formula printed for {oid}", formulas.get(oid), out["formula"])
            s.chk(vals[oid] in calcs.get(oid, ""), f"substituted calculation for {oid} ends with computed value",
                  calcs.get(oid, ""))

        s.eq("baseline brutto_omsetning formatted as 30 000 kr", vals["brutto_omsetning"], "30 000 kr")
        s.eq("baseline brutto_omsetning calculation reads 120 * 250 = 30 000 kr",
             calcs["brutto_omsetning"], "120 * 250 = 30 000 kr")
        s.eq("baseline resultat formatted as 8 800 kr", vals["resultat"], "8 800 kr")
        s.eq("baseline margin_pct formatted as 29,3 %", vals["margin_pct"], "29,3 %")

        tbl = table_rows(page)
        sens_steps = model["sensitivity"]["steps"]
        s.eq("sensitivity table has one row per declared step", len(tbl), len(sens_steps))
        sens_ok = True
        sens_detail = ""
        for row_cells, step_val in zip(tbl, sens_steps):
            row_in = dict(base_inputs)
            row_in["antall"] = float(step_val)
            want = independent_eval(row_in)
            got_step = num(row_cells[0].split("stk")[0])
            got_net = num(row_cells[1].replace("kr", ""))
            got_res = num(row_cells[2].replace("kr", ""))
            got_mgn = num(row_cells[3].replace("%", ""))
            if (abs(got_step - step_val) > 1e-6 or abs(got_net - round(want["netto_omsetning"])) > 0.51
                    or abs(got_res - round(want["resultat"])) > 0.51
                    or abs(got_mgn - round(want["margin_pct"], 1)) > 0.06):
                sens_ok = False
                sens_detail = f"step {step_val}: got {row_cells}, want {want}"
                break
        s.chk(sens_ok, "every sensitivity table row matches independent calculation", sens_detail)
        s.chk("(valgt)" in tbl[2][0], "active baseline row (120 stk) is marked in static HTML", tbl[2][0])

        # 4. Bilingual checks (--lang en with check_en_clean + English model with zero Norwegian letters).
        out_en = work / "calc-en.html"
        r_en = call_builder("build_calculator", build_args(DATA, out_en, "--feedback-to", "hei@example.org", lang="en"))
        s.chk(r_en.returncode == 0, "builds cleanly with --lang en and --feedback-to", r_en.stderr[-200:])
        en_page = out_en.read_text(encoding="utf-8")
        check_en_clean(
            s,
            en_page,
            ("Forutsetninger", "Beregnede resultater", "Sensitivitetsanalyse",
             "Nullstill til basis", "Formel:", "Utregning:", "Basisverdi", "(valgt)"),
        )
        en_vals, _, _ = extract_kpis(en_page)
        s.eq("English build formats thousands with comma (30,000 kr)", en_vals["brutto_omsetning"], "30,000 kr")
        s.eq("English build formats decimal with dot (29.3 %)", en_vals["margin_pct"], "29.3 %")

        en_model = {
            "description": "Synthetic pricing scenario.",
            "inputs": [
                {"id": "units", "label": "Units", "default": 100, "min": 10, "max": 300, "step": 10, "unit": "pcs"},
                {"id": "price", "label": "Unit price", "default": 50, "min": 10, "max": 200, "step": 5, "unit": "USD"},
            ],
            "outputs": [
                # Deliberately out-of-order dependency: net declared before gross + pure functions round/clamp/abs/min
                {"id": "net", "label": "Net revenue", "formula": "round(clamp(gross - abs(-50), 0, 999999), 0)", "unit": "USD", "decimals": 0},
                {"id": "gross", "label": "Gross revenue", "formula": "min(units * price, 100000)", "unit": "USD", "decimals": 0},
            ],
        }
        en_json = write_json(work / "en-model.json", en_model)
        en_pure = work / "en-pure.html"
        r_pure = call_builder("build_calculator", [
            "--data", str(en_json), "--title", "Pricing model",
            "--source", "Synthetic fixture", "--requested-by", "Product team",
            "--lang", "en", "--out", str(en_pure),
        ])
        s.chk(r_pure.returncode == 0, "topological out-of-order outputs & pure functions build cleanly", r_pure.stderr[-200:])
        en_pure_text = en_pure.read_text(encoding="utf-8")
        en_pure_vals, _, _ = extract_kpis(en_pure_text)
        s.eq("out-of-order net computed as 4,950 USD", en_pure_vals["net"], "4,950 USD")
        s.chk(not re.search(r"[æøåÆØÅ]", en_pure_text), "English fixture output contains zero Norwegian letters")

        # 5. Optional --theme support.
        theme_json = write_json(work / "brand.json", {"name": "TestBrand", "accent": "#1f5f4a", "footer_note": "Custom note"})
        themed = work / "themed.html"
        r_theme = call_builder("build_calculator", build_args(DATA, themed, "--theme", str(theme_json)))
        s.chk(r_theme.returncode == 0 and 'data-tun-theme="TestBrand"' in themed.read_text(encoding="utf-8"),
              "--theme injects validated brand override")

        # 6. Refusals: every invalid model must be rejected cleanly with actionable stderr.
        bad_cases: list[tuple[str, dict[str, Any], str]] = []

        # Missing/empty inputs & outputs
        c_no_in = copy.deepcopy(model)
        c_no_in["inputs"] = []
        bad_cases.append(("empty inputs", c_no_in, "non-empty list"))

        c_no_out = copy.deepcopy(model)
        c_no_out["outputs"] = []
        bad_cases.append(("empty outputs", c_no_out, "non-empty list"))

        # Range & step violations
        c_minmax = copy.deepcopy(model)
        c_minmax["inputs"][0]["min"] = 600
        bad_cases.append(("min > max", c_minmax, "greater than max"))

        c_oob = copy.deepcopy(model)
        c_oob["inputs"][0]["default"] = 999
        bad_cases.append(("default outside [min, max]", c_oob, "outside"))

        c_step = copy.deepcopy(model)
        c_step["inputs"][0]["step"] = 0
        bad_cases.append(("step <= 0", c_step, "must be a finite number > 0"))

        # Duplicate ID
        c_dup = copy.deepcopy(model)
        c_dup["outputs"][0]["id"] = "antall"
        bad_cases.append(("duplicate input/output id", c_dup, "duplicate id"))

        # Unknown variable in formula & preset
        c_unk = copy.deepcopy(model)
        c_unk["outputs"][0]["formula"] = "antall * ghost_var"
        bad_cases.append(("unknown variable in formula", c_unk, "unknown variable"))

        c_unk_preset = copy.deepcopy(model)
        c_unk_preset["presets"][0]["values"]["ghost_var"] = 10
        bad_cases.append(("unknown variable in preset", c_unk_preset, "unknown variable"))

        # Unsafe expressions, Unicode digits, and excessive token chains
        for label, bad_expr in (
            ("unsafe __import__", "__import__('os')"),
            ("unsafe eval", "eval('1+1')"),
            ("unsafe window", "window.alert(1)"),
            ("unsafe semicolon", "antall; 1"),
            ("unicode arabic digit ٣", "1 + \u0663"),
            ("unicode superscript ²", "1 + \u00b2"),
            ("excessive flat token chain", "1" + " + 1" * 1500),
        ):
            c_inj = copy.deepcopy(model)
            c_inj["outputs"][0]["formula"] = bad_expr
            bad_cases.append((label, c_inj, "invalid formula"))

        # JSON null / non-string labels and units must be refused cleanly, never str(None) -> "None"
        c_null_lbl = copy.deepcopy(model)
        c_null_lbl["inputs"][0]["label"] = None
        bad_cases.append(("null input label", c_null_lbl, "non-empty string"))

        c_null_unit = copy.deepcopy(model)
        c_null_unit["inputs"][0]["unit"] = None
        bad_cases.append(("null input unit", c_null_unit, "must be a string"))

        c_int_unit = copy.deepcopy(model)
        c_int_unit["outputs"][0]["unit"] = 123
        bad_cases.append(("non-string output unit", c_int_unit, "must be a string"))

        c_null_preset = copy.deepcopy(model)
        c_null_preset["presets"][0]["label"] = None
        bad_cases.append(("null preset label", c_null_preset, "non-empty string"))

        # Cyclic dependency (mutual cycle a -> b -> a)
        c_cycle = {
            "inputs": [{"id": "x", "label": "X", "default": 10, "min": 0, "max": 100, "step": 1}],
            "outputs": [
                {"id": "a", "label": "A", "formula": "b + x"},
                {"id": "b", "label": "B", "formula": "a + 1"},
            ],
        }
        bad_cases.append(("cyclic dependency", c_cycle, "cyclic dependency"))

        # Division by zero on baseline
        c_div0 = copy.deepcopy(model)
        c_div0["outputs"][0]["formula"] = "antall / rabatt"  # rabatt default is 0
        bad_cases.append(("division by zero on baseline", c_div0, "division by zero"))

        for name, bad_model, needle in bad_cases:
            bad_path = write_json(work / f"bad-{re.sub(r'[^a-z0-9]+', '-', name.lower())}.json", bad_model)
            r_bad = call_builder("build_calculator", build_args(bad_path, work / "nope.html"))
            s.chk(r_bad.returncode != 0 and needle in r_bad.stderr,
                  f"refuses {name}", f"rc={r_bad.returncode}, stderr={r_bad.stderr.strip()[:120]}")

        # 6b. High-precision HTML attributes (_fmt_attr, no :g truncation or scientific notation)
        #     and binary-followed-by-unary Utregning spacing (10 - -3).
        prec_model = {
            "inputs": [
                {"id": "big_int", "label": "Big integer", "default": 1234567, "min": 1000000, "max": 2500000, "step": 1, "unit": "kr"},
                {"id": "big_dec", "label": "Big decimal", "default": 123456.78, "min": 0, "max": 500000, "step": 0.01, "unit": "kr"},
            ],
            "outputs": [
                {"id": "sum_big", "label": "Total", "formula": "big_int + big_dec", "unit": "kr", "decimals": 2},
                {"id": "neg_sub", "label": "Signed delta", "formula": "10 - -3", "unit": "kr", "decimals": 0},
            ],
            "sensitivity": {
                "driver": "big_int",
                "steps": [1000000, 1234567, 2500000],
                "outputs": ["sum_big"],
            },
        }
        prec_path = write_json(work / "precision.json", prec_model)
        prec_html = work / "precision.html"
        r_prec = call_builder("build_calculator", [
            "--data", str(prec_path), "--title", "Precision check",
            "--source", "Synthetic", "--requested-by", "QA",
            "--lang", "en", "--out", str(prec_html),
        ])
        s.chk(r_prec.returncode == 0, "high-precision model builds cleanly", r_prec.stderr[-200:])
        prec_text = prec_html.read_text(encoding="utf-8")
        s.chk('id="num-big_int"' in prec_text and 'max="2500000"' in prec_text and 'value="1234567"' in prec_text,
              "large integer attributes keep exact precision without scientific notation")
        s.chk('id="num-big_dec"' in prec_text and 'value="123456.78"' in prec_text,
              "high-precision decimal attribute keeps .78 without :g truncation")
        s.chk('data-step="1234567"' in prec_text and 'data-step="2500000"' in prec_text,
              "sensitivity data-step attributes keep exact precision")
        s.chk("1.23457e+06" not in prec_text and "2.5e+06" not in prec_text,
              "no scientific notation leaks into HTML attributes")
        _, _, prec_calcs = extract_kpis(prec_text)
        s.eq("binary-followed-by-unary Utregning spaces cleanly (10 - -3 = 13 kr)",
             prec_calcs.get("neg_sub"), "10 - -3 = 13 kr")

        # 6c. Two partial presets fixture (omitted inputs must reset to baseline, never hybridize).
        partial_model = copy.deepcopy(model)
        partial_model["presets"] = [
            {"id": "vol_only", "label": "Volume 200", "values": {"antall": 200}},
            {"id": "disc_only", "label": "Discount 15%", "values": {"rabatt": 15}},
        ]
        partial_path = write_json(work / "partial-presets.json", partial_model)
        partial_html = work / "partial-presets.html"
        r_partial = call_builder("build_calculator", build_args(partial_path, partial_html))
        s.chk(r_partial.returncode == 0, "partial-presets model builds cleanly", r_partial.stderr[-200:])

        # 7. Hostile labels (<img src=x onerror=1>, </script>, {{BAD}}) safely escaped.
        hostile_str = 'Pris <img src=x onerror=alert(1)> </script> {{BAD}} "q"'
        hostile_model = copy.deepcopy(model)
        hostile_model["inputs"][0]["label"] = hostile_str
        hostile_model["outputs"][0]["label"] = hostile_str
        hostile_model["presets"][0]["label"] = hostile_str
        hostile_path = write_json(work / "hostile.json", hostile_model)
        hostile_html = work / "hostile.html"
        r_hostile = call_builder("build_calculator", [
            "--data", str(hostile_path), "--title", hostile_str,
            "--source", hostile_str, "--requested-by", "QA",
            "--out", str(hostile_html),
        ])
        s.chk(r_hostile.returncode == 0, "hostile labels build cleanly", r_hostile.stderr[-200:])
        hostile_text = hostile_html.read_text(encoding="utf-8")
        s.chk(core.check_no_stray_script_text(hostile_text)[0], "hostile build passes Row 25 no-stray-script check")
        s.chk(core.check_script_tag_balance(hostile_text)[0], "hostile build passes balanced <script> tag check")
        s.chk("<img src=x onerror=" not in hostile_text, "hostile <img> tag is escaped in HTML")

        # 8. Four mutation controls proving checks genuinely fail when builder logic breaks.
        # Mutation 1: break multiplication in eval_ast (* -> +)
        m1_out = work / "m1.html"
        r_m1 = call_mutated(
            "build_calculator",
            [('        elif op == "*":\n            val = a * b', '        elif op == "*":\n            val = a + b')],
            build_args(DATA, m1_out),
        )
        s.chk(r_m1.returncode == 0, "mutation 1 builds")
        m1_vals, _, _ = extract_kpis(m1_out.read_text(encoding="utf-8"))
        s.chk(num(m1_vals["brutto_omsetning"].replace("kr", "")) != expected_base["brutto_omsetning"],
              "mutation 1: broken formula arithmetic caught by KPI check", m1_vals["brutto_omsetning"])

        # Mutation 2: break cycle detection in toposort_outputs
        cycle_path = write_json(work / "cycle-mut.json", c_cycle)
        r_m2 = call_mutated(
            "build_calculator",
            [("            if color[dep] == 1:", "            if color[dep] == 99:")],
            build_args(cycle_path, work / "m2.html"),
        )
        s.chk("cyclic dependency" not in r_m2.stderr,
              "mutation 2: disabled cycle detection misses cyclic dependency error", r_m2.stderr[:120])

        # Mutation 3: drop static no-JS output pre-rendering
        m3_out = work / "m3.html"
        r_m3 = call_mutated(
            "build_calculator",
            [('        "OUTPUT_CARDS": render_outputs(\n            outputs, model["baseline_env"], model["parsed_outputs"], decimals_map, lang, t\n        ),',
              '        "OUTPUT_CARDS": "",')],
            build_args(DATA, m3_out),
        )
        s.chk(r_m3.returncode == 0, "mutation 3 builds")
        m3_vals, _, _ = extract_kpis(m3_out.read_text(encoding="utf-8"))
        s.eq("mutation 3: stripped no-JS pre-rendering caught", len(m3_vals), 0)

        # Mutation 4: remove as_script_json escaping on hostile </script> input
        m4_out = work / "m4.html"
        r_m4 = call_mutated(
            "build_calculator",
            [('        "MODEL_JSON": as_script_json(payload),',
              '        "MODEL_JSON": json.dumps(payload, ensure_ascii=False),')],
            ["--data", str(hostile_path), "--title", "t", "--source", "s", "--requested-by", "QA", "--out", str(m4_out)],
        )
        s.chk(r_m4.returncode == 0, "mutation 4 builds")
        s.chk(not core.check_script_tag_balance(m4_out.read_text(encoding="utf-8"))[0],
              "mutation 4: unescaped </script> in payload caught by script-balance check")

        # 9. Browser checks via Playwright + pw_pool.
        if not has_playwright():
            s.chk(False, "playwright is installed for browser verification")
            return s.finish()

        pw_pool.activate()
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            browser = pw.chromium.launch()

            # 9a. Interactive desktop checks on committed kalkulator.html
            ctx = browser.new_context(viewport={"width": 1366, "height": 850})
            pg = ctx.new_page()
            console_errs: list[str] = []
            page_errs: list[str] = []
            dialogs: list[str] = []
            net_reqs: list[str] = []
            pg.on("console", lambda m: console_errs.append(m.text) if m.type == "error" else None)
            pg.on("pageerror", lambda e: page_errs.append(str(e)))
            pg.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
            pg.on("request", lambda req: net_reqs.append(req.url) if not req.url.startswith(("file://", "data:")) else None)

            pg.goto(PAGE.resolve().as_uri(), wait_until="load")
            s.chk(not console_errs and not page_errs and not dialogs,
                  "loads cleanly with zero console errors, page errors, or dialogs",
                  str((console_errs, page_errs, dialogs)))
            s.chk(not net_reqs, "makes zero external network requests", str(net_reqs))
            s.chk(pg.evaluate("document.scrollingElement.scrollWidth <= window.innerWidth"),
                  "no horizontal overflow at 1366x850")
            s.eq("browser baseline brutto_omsetning is 30 000 kr",
                 pg.locator('[data-val="brutto_omsetning"]').text_content(), "30 000 kr")
            s.eq("browser baseline resultat is 8 800 kr",
                 pg.locator('[data-val="resultat"]').text_content(), "8 800 kr")
            s.eq("browser baseline formula calc is 120 * 250 = 30 000 kr",
                 pg.locator('[data-calc="brutto_omsetning"]').text_content(), "120 * 250 = 30 000 kr")
            s.chk(not pg.locator(".nojs-note").is_visible(), "no-JS note is hidden when JS runs")

            # Change antall -> 200 and rabatt -> 10
            pg.locator("#num-antall").fill("200")
            pg.locator("#num-rabatt").fill("10")
            want_changed = independent_eval({**base_inputs, "antall": 200.0, "rabatt": 10.0})
            s.eq("live brutto_omsetning updates to 50 000 kr",
                 pg.locator('[data-val="brutto_omsetning"]').text_content(), "50 000 kr")
            s.eq("live formula calc updates to 200 * 250 = 50 000 kr",
                 pg.locator('[data-calc="brutto_omsetning"]').text_content(), "200 * 250 = 50 000 kr")
            s.eq("live netto_omsetning updates to 45 000 kr",
                 pg.locator('[data-val="netto_omsetning"]').text_content(), "45 000 kr")
            s.eq("live totalkostnad updates to 30 000 kr",
                 pg.locator('[data-val="totalkostnad"]').text_content(), "30 000 kr")
            s.eq("live resultat updates to 15 000 kr",
                 pg.locator('[data-val="resultat"]').text_content(), "15 000 kr")
            s.eq("live margin_pct updates to 33,3 %",
                 pg.locator('[data-val="margin_pct"]').text_content(), "33,3 %")
            s.chk("+6 200 kr" in (pg.locator('[data-delta="resultat"]').text_content() or ""),
                  "live delta vs baseline updates for resultat")
            # Sensitivity table must reflect rabatt = 10% (row 120 stk: netto 27 000 kr, resultat 5 800 kr)
            row120_cells = pg.locator('#sens-body tr[data-step="120"] td').all_text_contents()
            s.eq("sensitivity table updates live for rabatt=10% (netto at 120 stk)", row120_cells[1], "27 000 kr")
            s.eq("sensitivity table updates live for rabatt=10% (resultat at 120 stk)", row120_cells[2], "5 800 kr")
            s.chk(abs(num(pg.locator('[data-val="resultat"]').text_content().replace("kr", "")) - want_changed["resultat"]) < 0.01,
                  "live resultat matches independent Python formula")

            # Click Vekst preset -> verify inputs & outputs
            pg.locator('[data-preset="vekst"]').click()
            vekst_vals = next(p["values"] for p in model["presets"] if p["id"] == "vekst")
            want_vekst = independent_eval({k: float(v) for k, v in vekst_vals.items()})
            s.eq("Vekst preset updates antall input to 260", pg.locator("#num-antall").input_value(), "260")
            s.eq("Vekst preset updates rabatt input to 10", pg.locator("#num-rabatt").input_value(), "10")
            s.eq("Vekst preset button marked aria-pressed=true",
                 pg.locator('[data-preset="vekst"]').get_attribute("aria-pressed"), "true")
            s.eq("Vekst preset brutto_omsetning is 67 600 kr",
                 pg.locator('[data-val="brutto_omsetning"]').text_content(), "67 600 kr")
            s.eq("Vekst preset resultat is 24 840 kr",
                 pg.locator('[data-val="resultat"]').text_content(), "24 840 kr")
            s.chk(abs(num(pg.locator('[data-val="margin_pct"]').text_content().replace("%", "")) - round(want_vekst["margin_pct"], 1)) < 0.06,
                  "Vekst preset margin matches independent formula")

            # Click Reset -> exact return to baseline
            pg.locator("#reset-btn").click()
            s.eq("Reset restores antall to 120", pg.locator("#num-antall").input_value(), "120")
            s.eq("Reset restores rabatt to 0", pg.locator("#num-rabatt").input_value(), "0")
            s.eq("Reset restores brutto_omsetning to 30 000 kr",
                 pg.locator('[data-val="brutto_omsetning"]').text_content(), "30 000 kr")
            s.eq("Reset restores resultat to 8 800 kr",
                 pg.locator('[data-val="resultat"]').text_content(), "8 800 kr")
            s.eq("Reset restores Basis preset active",
                 pg.locator('[data-preset="basis"]').get_attribute("aria-pressed"), "true")

            # Empty numeric input change event must restore previous value (120), NOT slam to min (10)
            pg.locator("#num-antall").fill("")
            pg.locator("#num-antall").dispatch_event("change")
            s.eq("clearing #num-antall and triggering change restores 120",
                 pg.locator("#num-antall").input_value(), "120")
            s.eq("clearing #num-antall keeps brutto_omsetning at 30 000 kr",
                 pg.locator('[data-val="brutto_omsetning"]').text_content(), "30 000 kr")
            ctx.close()

            # 9a2. Partial presets switch cleanly without creating a hybrid or activating both buttons
            pctx = browser.new_context(viewport={"width": 1200, "height": 800})
            ppg = pctx.new_page()
            ppg.goto(partial_html.resolve().as_uri(), wait_until="load")
            ppg.locator('[data-preset="vol_only"]').click()
            s.eq("partial preset A sets antall to 200", ppg.locator("#num-antall").input_value(), "200")
            s.eq("partial preset A keeps rabatt at 0", ppg.locator("#num-rabatt").input_value(), "0")
            s.eq("only partial preset A has aria-pressed=true",
                 ppg.locator('.preset-btn[aria-pressed="true"]').count(), 1)
            ppg.locator('[data-preset="disc_only"]').click()
            s.eq("partial preset B resets omitted antall back to baseline 120",
                 ppg.locator("#num-antall").input_value(), "120")
            s.eq("partial preset B sets rabatt to 15", ppg.locator("#num-rabatt").input_value(), "15")
            s.eq("only partial preset B has aria-pressed=true",
                 ppg.locator('.preset-btn[aria-pressed="true"]').count(), 1)
            s.eq("partial preset B button is active",
                 ppg.locator('[data-preset="disc_only"]').get_attribute("aria-pressed"), "true")
            ppg.goto(prec_html.resolve().as_uri(), wait_until="load")
            s.eq("browser JS evalAst computes high-precision sum 1,358,023.78 kr",
                 ppg.locator('[data-val="sum_big"]').text_content(), "1,358,023.78 kr")
            s.eq("browser JS formatCalc spaces binary+unary cleanly (10 - -3 = 13 kr)",
                 ppg.locator('[data-calc="neg_sub"]').text_content(), "10 - -3 = 13 kr")
            pctx.close()

            # 9b. Mobile viewport overflow check (390x844)
            mctx = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
            mpg = mctx.new_page()
            mpg.goto(PAGE.resolve().as_uri(), wait_until="load")
            s.chk(mpg.evaluate("document.scrollingElement.scrollWidth <= window.innerWidth"),
                  "no horizontal overflow at 390x844")
            mctx.close()

            # 9c. No-JS render check (java_script_enabled=False)
            nj_ctx = browser.new_context(java_script_enabled=False, viewport={"width": 1200, "height": 800})
            nj_pg = nj_ctx.new_page()
            nj_pg.goto(PAGE.resolve().as_uri(), wait_until="load")
            s.chk(nj_pg.locator(".nojs-note").is_visible(), "no-JS note is visible when JS is disabled")
            s.eq("no-JS view shows baseline brutto_omsetning 30 000 kr",
                 nj_pg.locator('[data-val="brutto_omsetning"]').text_content(), "30 000 kr")
            s.eq("no-JS view shows symbolic formula antall * enhetspris",
                 nj_pg.locator('[data-formula="brutto_omsetning"]').text_content(), "antall * enhetspris")
            s.eq("no-JS view shows substituted calculation 120 * 250 = 30 000 kr",
                 nj_pg.locator('[data-calc="brutto_omsetning"]').text_content(), "120 * 250 = 30 000 kr")
            s.eq("no-JS view shows all 7 sensitivity rows", nj_pg.locator("#sens-body tr").count(), 7)
            nj_ctx.close()

            # 9d. Hostile labels rendered safely in browser (zero dialogs, zero injected elements)
            h_ctx = browser.new_context(viewport={"width": 1200, "height": 800})
            h_pg = h_ctx.new_page()
            h_dialogs: list[str] = []
            h_errs: list[str] = []
            h_pg.on("dialog", lambda d: (h_dialogs.append(d.message), d.dismiss()))
            h_pg.on("pageerror", lambda e: h_errs.append(str(e)))
            h_pg.goto(hostile_html.resolve().as_uri(), wait_until="load")
            s.chk(not h_dialogs and not h_errs, "hostile labels open cleanly with zero dialogs or errors",
                  str((h_dialogs, h_errs)))
            s.eq("hostile labels inject zero <img> elements", h_pg.locator("img").count(), 0)
            s.eq("hostile label renders verbatim in <h1>", h_pg.locator("h1").text_content(), hostile_str)
            h_ctx.close()

            browser.close()

    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
