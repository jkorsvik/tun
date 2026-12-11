#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""test_studio.py — verify tools/build_studio.py and templates/studio.html.

Proves that Studio embeds and emits the real single-file-dashboard.html and
register.html templates (inheriting trend charts, pagination, dark mode, a11y,
and no-JS fallbacks), parses real .xlsx files offline via DecompressionStream,
and passes verify_dashboard, verify_a11y (light + dark), and verify_viewports.
"""
from __future__ import annotations

import pathlib
import sys
import tempfile
import zipfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import Suite, call_builder  # noqa: E402
import tun_split  # noqa: E402
import verify_a11y  # noqa: E402
import verify_dashboard  # noqa: E402
import verify_viewports  # noqa: E402

BUILDER = "build_studio.py"
EPOCH = "1767323045"


def _write_synthetic_xlsx(dest: pathlib.Path) -> None:
    """Create a minimal valid OOXML .xlsx with sharedStrings, numbers, and a date serial."""
    content_types = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        '</Types>'
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        '</Relationships>'
    )
    wb = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="Salg" sheetId="1" r:id="rId1"/></sheets>'
        '</workbook>'
    )
    wb_rels = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        '</Relationships>'
    )
    strings = ["Dato", "Avdeling", "Belop", "Nord", "Sor", "Vest"]
    shared = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="6" uniqueCount="6">'
        + "".join(f"<si><t>{s}</t></si>" for s in strings)
        + "</sst>"
    )
    # Style index 0 = general, style index 1 = built-in date format numFmtId=14
    styles = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<cellXfs count="2"><xf numFmtId="0"/><xf numFmtId="14"/></cellXfs>'
        '</styleSheet>'
    )
    # Excel serial 46023 = 2026-01-01, 46054 = 2026-02-01, 46082 = 2026-03-01
    sheet = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
        '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c><c r="C1" t="s"><v>2</v></c></row>'
        '<row r="2"><c r="A2" s="1"><v>46023</v></c><c r="B2" t="s"><v>3</v></c><c r="C2"><v>1200</v></c></row>'
        '<row r="3"><c r="A3" s="1"><v>46054</v></c><c r="B3" t="s"><v>4</v></c><c r="C3"><v>2300</v></c></row>'
        '<row r="4"><c r="A4" s="1"><v>46082</v></c><c r="B4" t="s"><v>5</v></c><c r="C4"><v>1500</v></c></row>'
        '</sheetData></worksheet>'
    )
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/workbook.xml", wb)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        zf.writestr("xl/sharedStrings.xml", shared)
        zf.writestr("xl/styles.xml", styles)
        zf.writestr("xl/worksheets/sheet1.xml", sheet)


def run(work: pathlib.Path) -> int:
    s = Suite()

    nb_out = work / "studio-nb.html"
    en_out = work / "studio-en.html"

    # 1. Build studio-nb.html and studio-en.html
    r_nb = call_builder(
        BUILDER,
        [
            "--out", str(nb_out),
            "--title", "Tún Studio",
            "--requested-by", "Analyseteamet",
            "--source", "Tún Studio testbygg",
            "--lang", "nb",
        ],
        epoch=EPOCH,
    )
    s.chk(r_nb.returncode == 0 and nb_out.is_file(), "builds studio-nb.html", r_nb.stderr)

    r_en = call_builder(
        BUILDER,
        [
            "--out", str(en_out),
            "--title", "Tun Studio",
            "--requested-by", "Analytics Team",
            "--source", "Tun Studio test build",
            "--lang", "en",
        ],
        epoch=EPOCH,
    )
    s.chk(r_en.returncode == 0 and en_out.is_file(), "builds studio-en.html", r_en.stderr)

    nb_text = nb_out.read_text(encoding="utf-8")
    en_text = en_out.read_text(encoding="utf-8")
    s.chk('<html lang="nb">' in nb_text, "studio-nb sets lang=nb")
    s.chk('<html lang="en">' in en_text, "studio-en sets lang=en")
    s.chk("PROVENANCE" in nb_text and "Analyseteamet" in nb_text, "studio-nb carries provenance block")
    s.chk("Artefact Exception v1.1" in nb_text, "studio-nb preserves Artefact Runtime licence header")
    s.chk("prefers-color-scheme: dark" in nb_text, "studio-nb includes auto dark theme CSS")

    # 2. Browser verification in headless Chromium from file://
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        s.chk(False, "playwright installed (run with: uv run --extra verify python tests/test_studio.py)")
        return s.finish()

    dash_out = work / "generated-dashboard.html"
    reg_out = work / "generated-register.html"
    xlsx_path = work / "sample.xlsx"
    _write_synthetic_xlsx(xlsx_path)

    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            # 2a. Open studio-nb.html from file://
            ctx = browser.new_context(viewport={"width": 1366, "height": 900})
            page = ctx.new_page()
            studio_console_errors: list[str] = []
            studio_page_errors: list[str] = []
            studio_ext_reqs: list[str] = []

            page.on("console", lambda m: studio_console_errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda err: studio_page_errors.append(str(err)))
            page.on(
                "request",
                lambda req: studio_ext_reqs.append(req.url)
                if req.url.startswith(("http://", "https://"))
                else None,
            )

            page.goto(nb_out.resolve().as_uri(), wait_until="load")

            # Click "Load synthetic demo"
            page.locator("#load-demo-btn").click()

            frame = page.frame_locator("#studio-preview")
            frame.locator("#kpis .kpi").first.wait_for(state="visible", timeout=5000)
            kpi_count = frame.locator("#kpis .kpi").count()
            s.chk(kpi_count >= 4, "live preview iframe renders real dashboard KPIs", f"count={kpi_count}")

            svg_bars = frame.locator("#chart1 rect").count()
            s.chk(svg_bars >= 2, "live preview iframe renders bar chart (#chart1)", f"bars={svg_bars}")

            trend_paths = frame.locator("#chart2 path").count()
            s.chk(trend_paths >= 1, "live preview iframe renders time trend chart (#chart2)", f"paths={trend_paths}")

            # Extract generated dashboard HTML
            dash_html = page.evaluate("() => window.__TUN_STUDIO_BUILD__()")
            s.chk(isinstance(dash_html, str) and len(dash_html) > 10000, "window.__TUN_STUDIO_BUILD__() returns full dashboard HTML")
            dash_out.write_text(dash_html, encoding="utf-8")

            # 2a-split: Rule-1 audience split to ZIP (dashboard mode on demo rows)
            s.chk(page.locator("#split-zip-btn").is_disabled(), "split ZIP button disabled until audience column chosen")
            page.locator("#cfg-split-by").select_option("Region")
            s.chk(not page.locator("#split-zip-btn").is_disabled(), "split ZIP button enables when Region chosen")
            dash_zip_res = page.evaluate("() => window.__TUN_STUDIO_SPLIT_ZIP__('Region')")
            s.eq("dashboard split ZIP has 4 regions", dash_zip_res["audiences"], 4)
            dash_zip_path = work / "studio-dash-split.zip"
            dash_zip_path.write_bytes(bytes(dash_zip_res["bytes"]))
            dash_extract = work / "studio-dash-split"
            with zipfile.ZipFile(dash_zip_path, "r") as zf:
                s.chk(zf.testzip() is None, "dashboard split ZIP passes CRC integrity check")
                names = set(zf.namelist())
                s.chk("SPLIT-MANIFEST.txt" in names, "split ZIP contains root SPLIT-MANIFEST.txt")
                zf.extractall(dash_extract)
            for entry in dash_zip_res["folders"]:
                aud_html = dash_extract / entry["folder"] / entry["file"]
                s.chk(aud_html.is_file(), f"split ZIP wrote {entry['folder']}/{entry['file']}")
                tun_split.verify_folder_isolation(
                    aud_html,
                    shape="dashboard",
                    mode="bundled",
                    by_col="Region",
                    expected_audience=entry["audience"],
                    expected_count=entry["rows"],
                )
            s.chk(True, "every Studio dashboard split folder passes tun_split.verify_folder_isolation")
            oslo_entry = next(f for f in dash_zip_res["folders"] if f["folder"] == "oslo")
            split_oslo_html = dash_extract / oslo_entry["folder"] / oslo_entry["file"]
            oslo_dash_text = split_oslo_html.read_text(encoding="utf-8")
            import re as _re
            s.chk(bool(_re.search(r'dimension:\s*"Produkt"', oslo_dash_text)),
                  "split dashboard promotes Produkt when splitting by Region")
            s.chk(bool(_re.search(r'filters:\s*\["Produkt"\]', oslo_dash_text)),
                  "split dashboard excludes split column Region from filters")

            # Mutation controls on Studio's browser-side Rule-1 verifier (__TUN_STUDIO_VERIFY_ISOLATION__)
            s.chk(
                page.evaluate(
                    "([h, cnt]) => { window.__TUN_STUDIO_VERIFY_ISOLATION__(h, 'dashboard', 'Region', 'Oslo', cnt); return true; }",
                    [oslo_dash_text, oslo_entry["rows"]],
                ),
                "__TUN_STUDIO_VERIFY_ISOLATION__ accepts clean split dashboard HTML",
            )
            tampered_dash = oslo_dash_text.replace('"Oslo"', '"LEAKED"', 1)
            dash_caught = page.evaluate(
                "([h, cnt]) => { try { window.__TUN_STUDIO_VERIFY_ISOLATION__(h, 'dashboard', 'Region', 'Oslo', cnt); return ''; } catch (e) { return String(e.message); } }",
                [tampered_dash, oslo_entry["rows"]],
            )
            s.chk("isolation leak" in dash_caught.lower(),
                  "__TUN_STUDIO_VERIFY_ISOLATION__ catches planted foreign row in dashboard", dash_caught)
            cnt_caught = page.evaluate(
                "([h, cnt]) => { try { window.__TUN_STUDIO_VERIFY_ISOLATION__(h, 'dashboard', 'Region', 'Oslo', cnt + 1); return ''; } catch (e) { return String(e.message); } }",
                [oslo_dash_text, oslo_entry["rows"]],
            )
            s.chk("mismatch" in cnt_caught.lower(),
                  "__TUN_STUDIO_VERIFY_ISOLATION__ catches row count mismatch", cnt_caught)
            missing_caught = page.evaluate(
                "() => { try { window.__TUN_STUDIO_VERIFY_ISOLATION__('<html><body>no script</body></html>', 'dashboard', 'Region', 'Oslo', 1); return ''; } catch (e) { return String(e.message); } }"
            )
            s.chk("missing" in missing_caught.lower(),
                  "__TUN_STUDIO_VERIFY_ISOLATION__ rejects HTML missing script payload", missing_caught)

            # Switch shape to register and verify real register.html features (search + pager) + register split ZIP
            page.locator("#cfg-shape").select_option("register")
            frame.locator("#q").wait_for(state="visible", timeout=5000)
            reg_rows = frame.locator("#tbl tbody tr").count()
            s.eq("register preview renders all 12 demo rows", reg_rows, 12)
            s.chk(frame.locator("#size option").count() >= 4, "register preview includes pagination size selector")

            reg_html = page.evaluate("() => window.__TUN_STUDIO_BUILD__()")
            s.chk(isinstance(reg_html, str) and len(reg_html) > 10000, "window.__TUN_STUDIO_BUILD__() returns full register HTML")
            reg_out.write_text(reg_html, encoding="utf-8")

            reg_zip_res = page.evaluate("() => window.__TUN_STUDIO_SPLIT_ZIP__('Region')")
            reg_zip_path = work / "studio-reg-split.zip"
            reg_zip_path.write_bytes(bytes(reg_zip_res["bytes"]))
            reg_extract = work / "studio-reg-split"
            with zipfile.ZipFile(reg_zip_path, "r") as zf:
                s.chk(zf.testzip() is None, "register split ZIP passes CRC integrity check")
                zf.extractall(reg_extract)
            for entry in reg_zip_res["folders"]:
                aud_html = reg_extract / entry["folder"] / entry["file"]
                tun_split.verify_folder_isolation(
                    aud_html,
                    shape="register",
                    mode="bundled",
                    by_col="Region",
                    expected_audience=entry["audience"],
                    expected_count=entry["rows"],
                )
            s.chk(True, "every Studio register split folder passes tun_split.verify_folder_isolation")

            oslo_reg_entry = next(f for f in reg_zip_res["folders"] if f["folder"] == "oslo")
            oslo_reg_text = (reg_extract / oslo_reg_entry["folder"] / oslo_reg_entry["file"]).read_text(encoding="utf-8")
            tampered_reg = oslo_reg_text.replace('"Oslo"', '"LEAKED"', 1)
            reg_caught = page.evaluate(
                "([h, cnt]) => { try { window.__TUN_STUDIO_VERIFY_ISOLATION__(h, 'register', 'Region', 'Oslo', cnt); return ''; } catch (e) { return String(e.message); } }",
                [tampered_reg, oslo_reg_entry["rows"]],
            )
            s.chk("isolation leak" in reg_caught.lower(),
                  "__TUN_STUDIO_VERIFY_ISOLATION__ catches planted foreign row in register", reg_caught)

            # Switch back to dashboard and upload a real .xlsx file offline
            page.locator("#cfg-shape").select_option("dashboard")
            page.locator("#file-input").set_input_files(str(xlsx_path))
            page.locator("#data-status").wait_for(state="visible", timeout=5000)
            page.wait_for_function("() => document.getElementById('data-status').textContent.includes('sample.xlsx')", timeout=5000)
            xlsx_html = page.evaluate("() => window.__TUN_STUDIO_BUILD__()")
            s.chk("2026-01-01" in xlsx_html and "Nord" in xlsx_html and "5 000" in xlsx_html,
                  "offline .xlsx reader parses sharedStrings, numbers, and date serials")

            # Edge cases: Win32 reserved names, NFC/NFD unification, __proto__, collisions, path traversal, leading-zero IDs
            edge_csv = work / "edge-split.csv"
            edge_csv.write_text(
                "Aud,Sak,Belop\n"
                "CON,S1,10\n"
                "Ålesund,S2,20\n"
                "A\u030alesund,S3,30\n"
                "__proto__,S4,40\n"
                "__proto__,S5,50\n"
                "Oslo,S6,60\n"
                "Oslo!,S7,70\n"
                "../../etc,S8,80\n",
                encoding="utf-8",
            )
            page.locator("#file-input").set_input_files(str(edge_csv))
            page.wait_for_function("() => document.getElementById('data-status').textContent.includes('edge-split.csv')", timeout=5000)
            edge_zip = page.evaluate("() => window.__TUN_STUDIO_SPLIT_ZIP__('Aud')")
            edge_folders = {f["folder"]: f["rows"] for f in edge_zip["folders"]}
            s.eq(
                "Studio split handles CON, NFC/NFD, __proto__, slug collisions, and path traversal",
                edge_folders,
                {"con-aud": 1, "alesund": 2, "proto": 2, "oslo": 1, "oslo-2": 1, "etc": 1},
            )
            edge_zip_path = work / "edge-split.zip"
            edge_zip_path.write_bytes(bytes(edge_zip["bytes"]))
            with zipfile.ZipFile(edge_zip_path, "r") as zf:
                s.chk(zf.testzip() is None, "Unicode/edge-case split ZIP passes CRC integrity check")
                manifest_txt = zf.read("SPLIT-MANIFEST.txt").decode("utf-8")
                s.chk("disambiguated folder slug" in manifest_txt, "SPLIT-MANIFEST.txt records slug disambiguation")

            # Leading-zero numeric audience codes ("007" vs "7") remain exact strings, never coerced
            num_id_csv = work / "num-ids.csv"
            num_id_csv.write_text("Code,Item,Belop\n007,A,100\n7,B,200\n", encoding="utf-8")
            page.locator("#file-input").set_input_files(str(num_id_csv))
            page.wait_for_function("() => document.getElementById('data-status').textContent.includes('num-ids.csv')", timeout=5000)
            num_zip = page.evaluate("() => window.__TUN_STUDIO_SPLIT_ZIP__('Code')")
            num_zip_path = work / "num-ids.zip"
            num_zip_path.write_bytes(bytes(num_zip["bytes"]))
            num_extract = work / "num-ids"
            with zipfile.ZipFile(num_zip_path, "r") as zf:
                zf.extractall(num_extract)
            f007 = next(f for f in num_zip["folders"] if f["audience"] == "007")
            html_007 = (num_extract / f007["folder"] / f007["file"]).read_text(encoding="utf-8")
            s.chk('"007"' in html_007, "leading-zero split column value '007' stays string (not coerced to 7)")
            for entry in num_zip["folders"]:
                tun_split.verify_folder_isolation(
                    num_extract / entry["folder"] / entry["file"],
                    shape="dashboard",
                    mode="bundled",
                    by_col="Code",
                    expected_audience=entry["audience"],
                    expected_count=entry["rows"],
                )
            s.chk(True, "leading-zero '007' and '7' split folders pass tun_split.verify_folder_isolation")

            blank_csv = work / "blank-aud.csv"
            blank_csv.write_text("Region,Produkt,Belop\nOslo,Kort,10\n,Kort,20\n", encoding="utf-8")
            page.locator("#file-input").set_input_files(str(blank_csv))
            page.wait_for_function("() => document.getElementById('data-status').textContent.includes('blank-aud.csv')", timeout=5000)
            page.locator("#cfg-split-by").select_option("Region")
            page.locator("#split-zip-btn").click()
            blank_msg = page.locator("#split-status").inner_text()
            s.chk("2" in blank_msg and "Regel 1" in blank_msg,
                  "Studio split refuses blank audience cell with row number", blank_msg)
            s.chk("is-error" in (page.locator("#split-status").get_attribute("class") or ""),
                  "Studio split marks refusal message with is-error class")

            s.eq("studio zero console errors", studio_console_errors, [])
            s.eq("studio zero page errors", studio_page_errors, [])
            s.eq("studio zero external network requests", studio_ext_reqs, [])
            ctx.close()

            # 2b. Inspect generated dashboard & register statically
            s.chk("PROVENANCE" in dash_html, "generated dashboard carries PROVENANCE comment")
            s.chk("Tún — tun.community" in dash_html, "generated dashboard carries Origin Notice")
            s.chk('src="http' not in dash_html and 'href="http://cdn' not in dash_html,
                  "generated dashboard loads zero external scripts")
            s.chk("PROVENANCE" in reg_html, "generated register carries PROVENANCE comment")
            s.chk('src="http' not in reg_html and 'href="http://cdn' not in reg_html,
                  "generated register loads zero external scripts")

            # 2c. Open generated dashboard from file:// and exercise interactive filter
            gen_ctx = browser.new_context(viewport={"width": 1366, "height": 900})
            gen_page = gen_ctx.new_page()
            gen_console_errors: list[str] = []
            gen_page_errors: list[str] = []
            gen_ext_reqs: list[str] = []

            gen_page.on("console", lambda m: gen_console_errors.append(m.text) if m.type == "error" else None)
            gen_page.on("pageerror", lambda err: gen_page_errors.append(str(err)))
            gen_page.on(
                "request",
                lambda req: gen_ext_reqs.append(req.url)
                if req.url.startswith(("http://", "https://"))
                else None,
            )

            gen_page.goto(dash_out.resolve().as_uri(), wait_until="load")
            gen_page.locator("#kpis .kpi .value").first.wait_for(state="visible", timeout=5000)
            total_before = gen_page.locator("#kpis .kpi .value").first.inner_text().strip()

            filter_sel = gen_page.locator("#controls select").first
            options = filter_sel.locator("option").all_inner_texts()
            s.chk(len(options) >= 2, "generated dashboard filter has selectable values", str(options))

            filter_sel.select_option(index=1)
            total_after = gen_page.locator("#kpis .kpi .value").first.inner_text().strip()
            s.chk(
                total_after != total_before,
                "interactive filter changes KPI total",
                f"before={total_before!r} after={total_after!r}",
            )

            s.eq("generated dashboard zero console errors", gen_console_errors, [])
            s.eq("generated dashboard zero page errors", gen_page_errors, [])
            s.eq("generated dashboard zero external network requests", gen_ext_reqs, [])
            gen_ctx.close()

            # 2d. No-JS fallback check on studio-nb.html, generated dashboard, and generated register
            nojs_ctx = browser.new_context(java_script_enabled=False, viewport={"width": 1366, "height": 820})
            nojs_page = nojs_ctx.new_page()
            nojs_page.goto(nb_out.resolve().as_uri(), wait_until="load")
            s.chk(nojs_page.locator(".nojs-fallback").is_visible(), "studio no-JS fallback is visible")
            s.chk(not nojs_page.locator(".studio-grid").is_visible(), "studio interactive grid is hidden without JS")

            nojs_page.goto(dash_out.resolve().as_uri(), wait_until="load")
            s.chk(nojs_page.locator(".nojs").is_visible(), "generated dashboard no-JS fallback is visible")

            nojs_page.goto(reg_out.resolve().as_uri(), wait_until="load")
            s.chk(nojs_page.locator("#nojs").is_visible(), "generated register no-JS fallback is visible")
            nojs_ctx.close()
        finally:
            browser.close()

    # 3. Production verifier gates on Studio, generated dashboard, split audience dashboard, and register
    saved_argv = sys.argv[:]
    try:
        sys.argv = ["verify_dashboard.py", str(dash_out)]
        s.eq("verify_dashboard passes on Studio-exported dashboard", verify_dashboard.main(), 0)
        sys.argv = ["verify_dashboard.py", str(split_oslo_html)]
        s.eq("verify_dashboard passes on Studio-split Oslo dashboard", verify_dashboard.main(), 0)
    finally:
        sys.argv = saved_argv

    for label, target in (("studio-nb", nb_out), ("generated-dashboard", dash_out), ("generated-register", reg_out)):
        s.eq(f"verify_a11y light passes on {label}", verify_a11y.check(target, ("chromium",), quiet=True, dark=False), 0)
        s.eq(f"verify_a11y dark passes on {label}", verify_a11y.check(target, ("chromium",), quiet=True, dark=True), 0)

    vp_dir = work / "vp"
    vp_dir.mkdir(exist_ok=True)
    for label, target in (("studio-nb", nb_out), ("generated-dashboard", dash_out), ("generated-register", reg_out)):
        s.eq(f"verify_viewports passes on {label}", verify_viewports.check(target, vp_dir, quiet=True, engines=("chromium",)), 0)

    return s.finish()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="tun-studio-") as td:
        sys.exit(run(pathlib.Path(td)))
