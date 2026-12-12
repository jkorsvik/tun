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

import hashlib
import pathlib
import re
import subprocess
import sys
import tempfile
import zipfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import ROOT, Suite, call_builder  # noqa: E402
import theme  # noqa: E402
import tun_refresh  # noqa: E402
import tun_split  # noqa: E402
import verify_a11y  # noqa: E402
import verify_dashboard  # noqa: E402
import verify_viewports  # noqa: E402

BUILDER = "build_studio.py"
EPOCH = "1767323045"


def _write_synthetic_xlsx(dest: pathlib.Path, *, date1904: bool = False) -> None:
    """Create a minimal valid OOXML .xlsx with sharedStrings, numbers, and date serials."""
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
    wb_pr = '<workbookPr date1904="1"/>' if date1904 else '<workbookPr/>'
    wb = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        + wb_pr
        + '<sheets><sheet name="Salg" sheetId="1" r:id="rId1"/></sheets>'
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
    # 1900 epoch: 46023/46054/46082 = 2026-01-01 / 02-01 / 03-01
    # 1904 epoch: 44561/44592/44620 = 2026-01-01 / 02-01 / 03-01
    serials = (44561, 44592, 44620) if date1904 else (46023, 46054, 46082)
    sheet = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
        '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c><c r="C1" t="s"><v>2</v></c></row>'
        f'<row r="2"><c r="A2" s="1"><v>{serials[0]}</v></c><c r="B2" t="s"><v>3</v></c><c r="C2"><v>1200</v></c></row>'
        f'<row r="3"><c r="A3" s="1"><v>{serials[1]}</v></c><c r="B3" t="s"><v>4</v></c><c r="C3"><v>2300</v></c></row>'
        f'<row r="4"><c r="A4" s="1"><v>{serials[2]}</v></c><c r="B4" t="s"><v>5</v></c><c r="C4"><v>1500</v></c></row>'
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


def _write_multisheet_xlsx(dest: pathlib.Path) -> None:
    """Create a 2-sheet .xlsx ('Cover' + 'Salg') with both relative and leading-slash targets."""
    content_types = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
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
        '<sheets>'
        '<sheet name="Cover" sheetId="1" r:id="rId1"/>'
        '<sheet name="Salg" sheetId="2" r:id="rId2"/>'
        '</sheets>'
        '</workbook>'
    )
    wb_rels = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="/xl/worksheets/sheet2.xml"/>'
        '</Relationships>'
    )
    strings = ["Info", "Verdi", "Notat", "Dato", "Region", "Belop", "Bergen", "Trondheim"]
    shared = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="8" uniqueCount="8">'
        + "".join(f"<si><t>{s}</t></si>" for s in strings)
        + "</sst>"
    )
    styles = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<cellXfs count="2"><xf numFmtId="0"/><xf numFmtId="14"/></cellXfs>'
        '</styleSheet>'
    )
    cover = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
        '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row>'
        '<row r="2"><c r="A2" t="s"><v>2</v></c><c r="B2"><v>42</v></c></row>'
        '</sheetData></worksheet>'
    )
    salg = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
        '<row r="1"><c r="A1" t="s"><v>3</v></c><c r="B1" t="s"><v>4</v></c><c r="C1" t="s"><v>5</v></c></row>'
        '<row r="2"><c r="A2" s="1"><v>46023</v></c><c r="B2" t="s"><v>6</v></c><c r="C2"><v>7700</v></c></row>'
        '<row r="3"><c r="A3" s="1"><v>46054</v></c><c r="B3" t="s"><v>7</v></c><c r="C3"><v>8800</v></c></row>'
        '</sheetData></worksheet>'
    )
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/workbook.xml", wb)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        zf.writestr("xl/sharedStrings.xml", shared)
        zf.writestr("xl/styles.xml", styles)
        zf.writestr("xl/worksheets/sheet1.xml", cover)
        zf.writestr("xl/worksheets/sheet2.xml", salg)


def _write_edge_multisheet_xlsx(dest: pathlib.Path) -> None:
    """Create a 3-sheet .xlsx exercising ../xl/ targets, backslashes, date1904='true',
    Strict OOXML booleans, HTML-special sheet name ('"Q1" & <2026>'), and an empty sheet."""
    content_types = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/worksheets/sheet3.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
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
        '<workbookPr date1904="true"/>'
        '<sheets>'
        '<sheet name="Cover" sheetId="1" r:id="rId1"/>'
        '<sheet name="&quot;Q1&quot; &amp; &lt;2026&gt;" sheetId="2" r:id="rId2"/>'
        '<sheet name="Empty" sheetId="3" r:id="rId3"/>'
        '</sheets>'
        '</workbook>'
    )
    wb_rels = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets\\sheet1.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="../xl/worksheets/sheet2.xml"/>'
        '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="/xl/worksheets/sheet3.xml"/>'
        '</Relationships>'
    )
    strings = ["Info", "Verdi", "Notat", "Dato", "Region", "Belop", "Aktiv", "Stavanger", "Drammen"]
    shared = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="9" uniqueCount="9">'
        + "".join(f"<si><t>{s}</t></si>" for s in strings)
        + "</sst>"
    )
    styles = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<cellXfs count="2"><xf numFmtId="0"/><xf numFmtId="14"/></cellXfs>'
        '</styleSheet>'
    )
    cover = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
        '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row>'
        '<row r="2"><c r="A2" t="s"><v>2</v></c><c r="B2"><v>7</v></c></row>'
        '</sheetData></worksheet>'
    )
    # 1904 epoch: 44561 = 2026-01-01, 44592 = 2026-02-01; Strict OOXML boolean 'true'/'false'
    q1 = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
        '<row r="1"><c r="A1" t="s"><v>3</v></c><c r="B1" t="s"><v>4</v></c><c r="C1" t="s"><v>5</v></c><c r="D1" t="s"><v>6</v></c></row>'
        '<row r="2"><c r="A2" s="1"><v>44561</v></c><c r="B2" t="s"><v>7</v></c><c r="C2"><v>3100</v></c><c r="D2" t="b"><v>true</v></c></row>'
        '<row r="3"><c r="A3" s="1"><v>44592</v></c><c r="B3" t="s"><v>8</v></c><c r="C3"><v>4900</v></c><c r="D3" t="b"><v>false</v></c></row>'
        '</sheetData></worksheet>'
    )
    empty = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
        '<row r="1"><c r="A1" t="s"><v>0</v></c></row>'
        '</sheetData></worksheet>'
    )
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/workbook.xml", wb)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        zf.writestr("xl/sharedStrings.xml", shared)
        zf.writestr("xl/styles.xml", styles)
        zf.writestr("xl/worksheets/sheet1.xml", cover)
        zf.writestr("xl/worksheets/sheet2.xml", q1)
        zf.writestr("xl/worksheets/sheet3.xml", empty)


def _write_corrupt_deflate_xlsx(dest: pathlib.Path) -> None:
    """Create a ZIP-structured .xlsx whose compressed worksheet bytes corrupt inflate-raw."""
    _write_synthetic_xlsx(dest, date1904=False)
    with zipfile.ZipFile(dest, "r") as zf:
        info = zf.getinfo("xl/worksheets/sheet1.xml")
        hdr_off = info.header_offset
        comp_size = info.compress_size
    raw = bytearray(dest.read_bytes())
    name_len = int.from_bytes(raw[hdr_off + 26:hdr_off + 28], "little")
    extra_len = int.from_bytes(raw[hdr_off + 28:hdr_off + 30], "little")
    data_off = hdr_off + 30 + name_len + extra_len
    raw[data_off:data_off + comp_size] = b"\xff" * comp_size
    dest.write_bytes(bytes(raw))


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
    themed_dark_dash = work / "themed-dark-dashboard.html"
    themed_dark_reg = work / "themed-dark-register.html"
    themed_bright_dash = work / "themed-bright-dashboard.html"
    themed_bright_reg = work / "themed-bright-register.html"
    xlsx_path = work / "sample.xlsx"
    xlsx_1904_path = work / "sample-1904.xlsx"
    xlsx_multi_path = work / "multi-sheet.xlsx"
    xlsx_edge_path = work / "edge-multi.xlsx"
    xlsx_corrupt_header_path = work / "corrupt-header.xlsx"
    xlsx_corrupt_deflate_path = work / "corrupt-deflate.xlsx"
    _write_synthetic_xlsx(xlsx_path, date1904=False)
    _write_synthetic_xlsx(xlsx_1904_path, date1904=True)
    _write_multisheet_xlsx(xlsx_multi_path)
    _write_edge_multisheet_xlsx(xlsx_edge_path)
    xlsx_corrupt_header_path.write_bytes(b"not a zip archive at all")
    _write_corrupt_deflate_xlsx(xlsx_corrupt_deflate_path)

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

            # Multi-filter checkboxes: demo auto-checks 3 low-cardinality categorical columns
            checked_filters = page.evaluate(
                "() => Array.from(document.querySelectorAll('#filter-list input[type=checkbox]:checked')).map(el => el.value)"
            )
            s.eq("demo auto-checks 3 categorical filter pills", checked_filters, ["Region", "Produkt", "Kanal"])

            # Extract generated dashboard HTML
            dash_html = page.evaluate("() => window.__TUN_STUDIO_BUILD__()")
            s.chk(isinstance(dash_html, str) and len(dash_html) > 10000, "window.__TUN_STUDIO_BUILD__() returns full dashboard HTML")
            s.chk(bool(re.search(r'filters:\s*\["Region",\s*"Produkt",\s*"Kanal"\]', dash_html)),
                  "generated dashboard emits all 3 checked filters in META.filters")
            s.chk("<dt>Total Belop</dt>" in dash_html and "<dt>Unike Region</dt>" in dash_html,
                  "no-JS <dt> labels include measure and dimension column names (nb)")
            s.chk("data-tun-theme=" not in dash_html, "default generated dashboard has no custom theme override")
            dash_out.write_text(dash_html, encoding="utf-8")

            # Check English no-JS <dt> label fix as well
            page.locator("#cfg-lang").select_option("en")
            dash_en_html = page.evaluate("() => window.__TUN_STUDIO_BUILD__()")
            s.chk("<dt>Total Belop</dt>" in dash_en_html and "<dt>Unique values in Region</dt>" in dash_en_html,
                  "no-JS <dt> labels include measure and dimension column names (en)")
            page.locator("#cfg-lang").select_option("nb")

            # Uncheck one filter pill and confirm META.filters updates, then re-check it
            page.locator('#filter-list input[value="Kanal"]').uncheck()
            dash_2f = page.evaluate("() => window.__TUN_STUDIO_BUILD__()")
            s.chk(bool(re.search(r'filters:\s*\["Region",\s*"Produkt"\]', dash_2f)),
                  "unchecking a filter pill removes it from META.filters")
            page.locator('#filter-list input[value="Kanal"]').check()

            # Preview toolbar: mobile 390px + dark preview toggle (must NOT leak into __TUN_STUDIO_BUILD__)
            page.locator("#preview-mobile-btn").click()
            s.eq("preview mobile button sets aria-pressed=true",
                 page.locator("#preview-mobile-btn").get_attribute("aria-pressed"), "true")
            iframe_w = page.locator("#studio-preview").bounding_box()["width"]
            s.chk(388 <= iframe_w <= 392, "mobile preview constrains iframe width to 390px", f"width={iframe_w}")
            page.locator("#preview-mobile-btn").click()
            s.eq("preview mobile button toggles back to aria-pressed=false",
                 page.locator("#preview-mobile-btn").get_attribute("aria-pressed"), "false")

            page.locator("#preview-dark-btn").click()
            s.eq("preview dark button sets aria-pressed=true",
                 page.locator("#preview-dark-btn").get_attribute("aria-pressed"), "true")
            srcdoc_dark = page.locator("#studio-preview").get_attribute("srcdoc") or ""
            s.chk('data-theme="dark"' in srcdoc_dark and 'data-tun-studio-preview="dark"' in srcdoc_dark,
                  "dark preview injects preview-only dark tokens into iframe srcdoc")
            frame.locator("#kpis .kpi").first.wait_for(state="visible", timeout=5000)
            iframe_bg = frame.locator("body").evaluate("el => getComputedStyle(el).backgroundColor")
            s.eq("dark preview iframe renders real Tún dark bg (#1B3559)", iframe_bg, "rgb(27, 53, 89)")
            clean_export = page.evaluate("() => window.__TUN_STUDIO_BUILD__()")
            s.chk(
                "data-tun-studio-preview" not in clean_export
                and not re.search(r'<html\b[^>]*data-theme="dark"', clean_export),
                "dark preview toggle never leaks into exported HTML",
            )
            page.locator("#preview-dark-btn").click()
            s.eq("preview dark button toggles back to aria-pressed=false",
                 page.locator("#preview-dark-btn").get_attribute("aria-pressed"), "false")

            # Brand accent color picker: WCAG --on-brand, #accent-warn, tools/theme.py & tun_refresh compatibility
            page.locator("#cfg-accent-on").check()
            s.chk(page.locator("#accent-controls").is_visible(), "accent controls become visible when toggled on")
            page.locator("#cfg-accent").fill("#007b5e")
            page.locator("#cfg-accent").dispatch_event("change")
            s.chk(not page.locator("#accent-warn").is_visible(),
                  "#accent-warn stays hidden for WCAG-AA dark accent (#007b5e)")
            themed_html = page.evaluate("() => window.__TUN_STUDIO_BUILD__()")
            expected_on_dark = theme._on_color("#007b5e")
            s.chk(
                '<style data-tun-theme="Studio">' in themed_html
                and "--accent:#007b5e" in themed_html
                and f"--on-brand:{expected_on_dark}" in themed_html
                and "header{background:var(--brand);color:var(--on-brand)}" in themed_html,
                "brand accent injects <style data-tun-theme='Studio'> with WCAG --on-brand (#ffffff) and header rule",
            )
            s.eq("tun_refresh extracts validated #007b5e Studio theme from dashboard",
                 tun_refresh._extract_validated_theme(themed_html), {"name": "Studio", "accent": "#007b5e"})
            themed_dark_dash.write_text(themed_html, encoding="utf-8")

            page.locator("#cfg-shape").select_option("register")
            themed_dark_reg_html = page.evaluate("() => window.__TUN_STUDIO_BUILD__()")
            s.eq("tun_refresh extracts validated #007b5e Studio theme from register",
                 tun_refresh._extract_validated_theme(themed_dark_reg_html), {"name": "Studio", "accent": "#007b5e"})
            themed_dark_reg.write_text(themed_dark_reg_html, encoding="utf-8")
            page.locator("#cfg-shape").select_option("dashboard")

            # Bright accent (#f5d000) shows #accent-warn, picks dark ink (#10161a), and themes both shapes
            page.locator("#cfg-accent").fill("#f5d000")
            page.locator("#cfg-accent").dispatch_event("change")
            s.chk(page.locator("#accent-warn").is_visible(),
                  "#accent-warn becomes visible for bright low-contrast accent (#f5d000)")
            bright_html = page.evaluate("() => window.__TUN_STUDIO_BUILD__()")
            s.chk(f"--on-brand:{theme._on_color('#f5d000')}" in bright_html,
                  "bright brand accent computes dark --on-brand (#10161a)")
            s.eq("tun_refresh extracts validated #f5d000 Studio theme from dashboard",
                 tun_refresh._extract_validated_theme(bright_html), {"name": "Studio", "accent": "#f5d000"})
            themed_bright_dash.write_text(bright_html, encoding="utf-8")

            page.locator("#cfg-shape").select_option("register")
            themed_reg_html = page.evaluate("() => window.__TUN_STUDIO_BUILD__()")
            s.chk('<style data-tun-theme="Studio">' in themed_reg_html and "--accent:#f5d000" in themed_reg_html,
                  "brand accent also injects into exported register HTML")
            s.eq("tun_refresh extracts validated #f5d000 Studio theme from register",
                 tun_refresh._extract_validated_theme(themed_reg_html), {"name": "Studio", "accent": "#f5d000"})
            themed_bright_reg.write_text(themed_reg_html, encoding="utf-8")
            page.locator("#cfg-shape").select_option("dashboard")
            page.locator("#cfg-accent-reset").click()
            s.chk(not page.locator("#cfg-accent-on").is_checked(), "accent reset turns off custom accent")
            s.chk(not page.locator("#accent-warn").is_visible(), "accent reset hides #accent-warn")
            s.chk("data-tun-theme=" not in page.evaluate("() => window.__TUN_STUDIO_BUILD__()"),
                  "accent reset removes data-tun-theme from exported HTML")

            # Tier-1 size budget exact boundaries (20 MiB warn, 50 MiB ceiling, UTF-8 multibyte count)
            budget_res = page.evaluate(
                """() => {
                  const MB = 1024 * 1024;
                  const at20 = window.__TUN_STUDIO_CHECK_BUDGET__(20 * MB, 'a.html');
                  const over20 = window.__TUN_STUDIO_CHECK_BUDGET__(20 * MB + 1, 'a.html');
                  const at50 = window.__TUN_STUDIO_CHECK_BUDGET__(50 * MB, 'a.html');
                  const utf8 = window.__TUN_STUDIO_CHECK_BUDGET__('æøå', 'a.html');
                  let over50Err = '';
                  try {
                    window.__TUN_STUDIO_CHECK_BUDGET__(50 * MB + 1, 'a.html');
                  } catch (e) {
                    over50Err = String(e.message);
                  }
                  return { at20, over20, at50, utf8, over50Err };
                }"""
            )
            s.eq("Tier-1 budget at exact 20 MiB emits no warning", budget_res["at20"]["warning"], "")
            s.chk(bool(budget_res["over20"]["warning"]) and "20 MB" in budget_res["over20"]["warning"],
                  "Tier-1 budget at 20 MiB + 1 emits 20 MB warning", budget_res["over20"]["warning"])
            s.chk(bool(budget_res["at50"]["warning"]) and "20 MB" in budget_res["at50"]["warning"],
                  "Tier-1 budget at exact 50 MiB warns without throwing", budget_res["at50"]["warning"])
            s.chk("50 MB" in budget_res["over50Err"],
                  "Tier-1 budget at 50 MiB + 1 throws 50 MB ceiling error", budget_res["over50Err"])
            s.eq("utf8ByteLength counts 'æøå' as 6 UTF-8 bytes", budget_res["utf8"]["bytes"], 6)

            # Debounced text inputs reflect synchronously and safeJson escapes '{{' sequences
            orig_title = page.locator("#cfg-title").input_value()
            orig_source = page.locator("#cfg-source").input_value()
            page.locator("#cfg-title").fill("Synkron Tittel Test")
            page.locator("#cfg-source").fill("Kilde {{T:reset}} 2026")
            sync_html = page.evaluate("() => window.__TUN_STUDIO_BUILD__()")
            s.chk("<title>Synkron Tittel Test</title>" in sync_html,
                  "window.__TUN_STUDIO_BUILD__() reads debounced title input synchronously")
            s.chk(r"{\u007bT:reset}}" in sync_html,
                  "safeJson escapes '{{' as '{\\u007b' matching tun_core.as_script_json")
            page.locator("#cfg-title").fill(orig_title)
            page.locator("#cfg-source").fill(orig_source)
            page.wait_for_timeout(200)

            # 2a-paired: Paired-mode single ZIP export (#cfg-mode -> paired)
            page.locator("#cfg-mode").select_option("paired")
            s.chk("ZIP" in page.locator("#download-btn").inner_text(),
                  "download button text updates for paired ZIP mode")
            frame.locator("#kpis .kpi").first.wait_for(state="visible", timeout=5000)
            s.chk(frame.locator("#kpis .kpi").count() >= 4,
                  "live preview stays bundled and renders KPIs when paired mode is selected")
            paired_single = page.evaluate("() => window.__TUN_STUDIO_BUILD_PAIRED_ZIP__()")
            s.chk(paired_single["filename"].endswith("-paired.zip"),
                  "paired single export uses -paired.zip suffix", paired_single["filename"])
            paired_single_zip = work / paired_single["filename"]
            paired_single_zip.write_bytes(bytes(paired_single["bytes"]))
            paired_single_dir = work / "paired-single"
            with zipfile.ZipFile(paired_single_zip, "r") as zf:
                s.chk(zf.testzip() is None, "paired single ZIP passes CRC integrity check")
                s.eq("paired single ZIP holds shell HTML + data.js",
                     sorted(zf.namelist()), sorted([paired_single["htmlName"], "data.js"]))
                zf.extractall(paired_single_dir)
            paired_single_html = paired_single_dir / paired_single["htmlName"]
            paired_single_text = paired_single_html.read_text(encoding="utf-8")
            s.chk('<script src="./data.js"></script>' in paired_single_text
                  and 'const mode = "paired";' in paired_single_text
                  and not re.search(r"^\s*window\.DASHBOARD_DATA\s*=", paired_single_text, re.MULTILINE),
                  "paired single shell references ./data.js with zero inline DASHBOARD_DATA")

            # 2a-paired-split: Paired-mode Split-to-ZIP + _alle leadership folder (and _all in en)
            page.locator("#cfg-split-by").select_option("Region")
            page.locator("#cfg-split-include-all").check()
            page.locator("#cfg-lang").select_option("en")
            en_all_split = page.evaluate("() => window.__TUN_STUDIO_SPLIT_ZIP__('Region')")
            s.chk(any(f["folder"] == "_all" and not f["isolated"] for f in en_all_split["folders"]),
                  "en split with include-all emits _all leadership folder")
            page.locator("#cfg-lang").select_option("nb")

            paired_split = page.evaluate("() => window.__TUN_STUDIO_SPLIT_ZIP__('Region')")
            s.eq("paired split ZIP has 4 isolated regions", paired_split["audiences"], 4)
            s.eq("paired split ZIP reports mode=paired", paired_split["mode"], "paired")
            s.chk(paired_split["includeAll"], "paired split ZIP reports includeAll=True")
            paired_split_zip = work / "studio-paired-split.zip"
            paired_split_zip.write_bytes(bytes(paired_split["bytes"]))
            paired_split_dir = work / "studio-paired-split"
            with zipfile.ZipFile(paired_split_zip, "r") as zf:
                s.chk(zf.testzip() is None, "paired split ZIP passes CRC integrity check")
                paired_manifest = zf.read("SPLIT-MANIFEST.txt").decode("utf-8")
                s.chk("Shape/Mode : dashboard (paired)" in paired_manifest,
                      "paired SPLIT-MANIFEST.txt declares Shape/Mode : dashboard (paired)")
                s.chk(", data.js" in paired_manifest,
                      "paired SPLIT-MANIFEST.txt lists data.js in folder files")
                s.chk("_alle/" in paired_manifest and "[ALL-AUDIENCES (leadership only)]" in paired_manifest,
                      "paired SPLIT-MANIFEST.txt tags _alle/ as ALL-AUDIENCES (leadership only)")
                zf.extractall(paired_split_dir)

            parsed_manifest = tun_split.parse_split_manifest(paired_split_dir)
            s.eq("tun_split.parse_split_manifest parses Studio paired manifest",
                 (parsed_manifest["shape"], parsed_manifest["mode"], parsed_manifest["include_all"]),
                 ("dashboard", "paired", True))

            paired_sha_by_folder = {e["folder"]: e["sha256"] for e in parsed_manifest["entries"]}
            for entry in paired_split["folders"]:
                aud_html = paired_split_dir / entry["folder"] / entry["file"]
                aud_js = paired_split_dir / entry["folder"] / "data.js"
                s.chk(aud_html.is_file() and aud_js.is_file(),
                      f"paired split wrote {entry['folder']}/{entry['file']} + data.js")
                want_html_sha = hashlib.sha256(aud_html.read_bytes()).hexdigest()
                want_js_sha = hashlib.sha256(aud_js.read_bytes()).hexdigest()
                s.eq(f"paired manifest sha256 matches Python hashlib for {entry['folder']}/",
                     paired_sha_by_folder.get(entry["folder"]),
                     {entry["file"]: want_html_sha, "data.js": want_js_sha})
                if entry["isolated"]:
                    tun_split.verify_folder_isolation(
                        aud_html,
                        shape="dashboard",
                        mode="paired",
                        by_col="Region",
                        expected_audience=entry["audience"],
                        expected_count=entry["rows"],
                    )
            s.chk(True, "every Studio paired split folder passes tun_split.verify_folder_isolation(mode='paired')")

            alle_entry = next(f for f in paired_split["folders"] if f["folder"] == "_alle")
            s.eq("_alle leadership folder holds all 12 rows", alle_entry["rows"], 12)
            alle_js = (paired_split_dir / "_alle" / "data.js").read_text(encoding="utf-8")
            s.chk('"Oslo"' in alle_js and '"Bergen"' in alle_js and '"Trondheim"' in alle_js and '"Tromso"' in alle_js,
                  "_alle/data.js contains all regions for leadership overview")

            paired_oslo_entry = next(f for f in paired_split["folders"] if f["folder"] == "oslo")
            paired_oslo_html = paired_split_dir / paired_oslo_entry["folder"] / paired_oslo_entry["file"]
            paired_oslo_shell = paired_oslo_html.read_text(encoding="utf-8")
            paired_oslo_js = (paired_split_dir / paired_oslo_entry["folder"] / "data.js").read_text(encoding="utf-8")

            # Paired-mode mutation controls on __TUN_STUDIO_VERIFY_ISOLATION__
            s.chk(
                page.evaluate(
                    "([h, cnt, js]) => { window.__TUN_STUDIO_VERIFY_ISOLATION__(h, 'dashboard', 'Region', 'Oslo', cnt, js); return true; }",
                    [paired_oslo_shell, paired_oslo_entry["rows"], paired_oslo_js],
                ),
                "__TUN_STUDIO_VERIFY_ISOLATION__ accepts clean paired shell + data.js",
            )
            tampered_paired_js = paired_oslo_js.replace('"Oslo"', '"LEAKED"', 1)
            paired_js_caught = page.evaluate(
                "([h, cnt, js]) => { try { window.__TUN_STUDIO_VERIFY_ISOLATION__(h, 'dashboard', 'Region', 'Oslo', cnt, js); return ''; } catch (e) { return String(e.message); } }",
                [paired_oslo_shell, paired_oslo_entry["rows"], tampered_paired_js],
            )
            s.chk("isolation leak" in paired_js_caught.lower(),
                  "__TUN_STUDIO_VERIFY_ISOLATION__ catches foreign row in paired data.js", paired_js_caught)

            inline_leak_shell = paired_oslo_shell.replace(
                "</body>",
                "<script>\nwindow.DASHBOARD_DATA=[{\"Region\":\"Oslo\"}];\n</script>\n</body>",
            )
            paired_shell_caught = page.evaluate(
                "([h, cnt, js]) => { try { window.__TUN_STUDIO_VERIFY_ISOLATION__(h, 'dashboard', 'Region', 'Oslo', cnt, js); return ''; } catch (e) { return String(e.message); } }",
                [inline_leak_shell, paired_oslo_entry["rows"], paired_oslo_js],
            )
            s.chk("inlines dashboard_data" in paired_shell_caught.lower(),
                  "__TUN_STUDIO_VERIFY_ISOLATION__ catches inline DASHBOARD_DATA leak in paired shell",
                  paired_shell_caught)

            bad_prov_shell = re.sub(r"Rows inlined:\s*\d+", "Rows inlined: 99", paired_oslo_shell)
            paired_prov_caught = page.evaluate(
                "([h, cnt, js]) => { try { window.__TUN_STUDIO_VERIFY_ISOLATION__(h, 'dashboard', 'Region', 'Oslo', cnt, js); return ''; } catch (e) { return String(e.message); } }",
                [bad_prov_shell, paired_oslo_entry["rows"], paired_oslo_js],
            )
            s.chk("provenance" in paired_prov_caught.lower(),
                  "__TUN_STUDIO_VERIFY_ISOLATION__ catches paired provenance row count mismatch",
                  paired_prov_caught)

            no_tag_shell = paired_oslo_shell.replace('<script src="./data.js"></script>', "")
            paired_notag_caught = page.evaluate(
                "([h, cnt, js]) => { try { window.__TUN_STUDIO_VERIFY_ISOLATION__(h, 'dashboard', 'Region', 'Oslo', cnt, js); return ''; } catch (e) { return String(e.message); } }",
                [no_tag_shell, paired_oslo_entry["rows"], paired_oslo_js],
            )
            s.chk("./data.js" in paired_notag_caught.lower(),
                  "__TUN_STUDIO_VERIFY_ISOLATION__ catches missing ./data.js script tag in paired shell",
                  paired_notag_caught)

            overflow_nojs_shell = re.sub(
                r"(<section class=\"nojs\"[^>]*>[\s\S]*?<tbody>)",
                r"\1<tr><td>LEAK</td><td>2026-01</td><td>1</td></tr>",
                paired_oslo_shell,
                count=1,
            )
            paired_nojs_caught = page.evaluate(
                "([h, cnt, js]) => { try { window.__TUN_STUDIO_VERIFY_ISOLATION__(h, 'dashboard', 'Region', 'Oslo', cnt, js); return ''; } catch (e) { return String(e.message); } }",
                [overflow_nojs_shell, paired_oslo_entry["rows"], paired_oslo_js],
            )
            s.chk("no-js" in paired_nojs_caught.lower(),
                  "__TUN_STUDIO_VERIFY_ISOLATION__ catches paired no-JS <tbody> row overflow",
                  paired_nojs_caught)

            missing_js_caught = page.evaluate(
                "([h, cnt]) => { try { window.__TUN_STUDIO_VERIFY_ISOLATION__(h, 'dashboard', 'Region', 'Oslo', cnt, 'window.OTHER = [];'); return ''; } catch (e) { return String(e.message); } }",
                [paired_oslo_shell, paired_oslo_entry["rows"]],
            )
            s.chk("dashboard_data" in missing_js_caught.lower(),
                  "__TUN_STUDIO_VERIFY_ISOLATION__ catches missing window.DASHBOARD_DATA in paired data.js",
                  missing_js_caught)

            # Reset mode to bundled and uncheck include-all for bundled split verification
            page.locator("#cfg-mode").select_option("bundled")
            page.locator("#cfg-split-include-all").uncheck()

            # 2a-split: Rule-1 audience split to ZIP (bundled dashboard mode on demo rows)
            s.chk(not page.locator("#split-zip-btn").is_disabled(), "split ZIP button enabled when Region chosen")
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
            bundled_manifest = tun_split.parse_split_manifest(dash_extract)
            bundled_sha_by_folder = {e["folder"]: e["sha256"] for e in bundled_manifest["entries"]}
            for entry in dash_zip_res["folders"]:
                aud_html = dash_extract / entry["folder"] / entry["file"]
                s.chk(aud_html.is_file(), f"split ZIP wrote {entry['folder']}/{entry['file']}")
                s.eq(f"bundled manifest sha256 matches Python hashlib for {entry['folder']}/",
                     bundled_sha_by_folder.get(entry["folder"]),
                     {entry["file"]: hashlib.sha256(aud_html.read_bytes()).hexdigest()})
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
            s.chk(bool(re.search(r'dimension:\s*"Produkt"', oslo_dash_text)),
                  "split dashboard promotes Produkt when splitting by Region")
            s.chk(bool(re.search(r'filters:\s*\["Produkt",\s*"Kanal"\]', oslo_dash_text)),
                  "split dashboard keeps multiple filters while excluding split column Region")

            # Bundled mutation controls on __TUN_STUDIO_VERIFY_ISOLATION__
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
            s.chk(not page.locator("#field-mode").is_visible(), "delivery mode field hidden in register shape")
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

            # Switch back to dashboard and upload single-sheet .xlsx (1900 epoch)
            page.locator("#cfg-shape").select_option("dashboard")
            page.locator("#file-input").set_input_files(str(xlsx_path))
            page.wait_for_function("() => document.getElementById('data-status').textContent.includes('sample.xlsx')", timeout=5000)
            s.chk(not page.locator("#field-sheet").is_visible(), "sheet picker stays hidden for single-sheet .xlsx")
            s.eq("file input value resets after upload", page.evaluate("() => document.getElementById('file-input').value"), "")
            xlsx_html = page.evaluate("() => window.__TUN_STUDIO_BUILD__()")
            s.chk("2026-01-01" in xlsx_html and "Nord" in xlsx_html and "5 000" in xlsx_html,
                  "offline .xlsx reader parses sharedStrings, numbers, and 1900-epoch date serials")

            # Upload 1904-epoch .xlsx and prove date1904="1" converts accurately
            page.locator("#file-input").set_input_files(str(xlsx_1904_path))
            page.wait_for_function("() => document.getElementById('data-status').textContent.includes('sample-1904.xlsx')", timeout=5000)
            xlsx_1904_html = page.evaluate("() => window.__TUN_STUDIO_BUILD__()")
            s.chk("2026-01-01" in xlsx_1904_html and "2026-02-01" in xlsx_1904_html and "2026-03-01" in xlsx_1904_html,
                  "offline .xlsx reader detects workbookPr date1904='1' and converts 1904-epoch dates accurately")

            # Upload multi-sheet .xlsx ('Cover' + 'Salg') and switch sheets without re-unzipping
            page.locator("#file-input").set_input_files(str(xlsx_multi_path))
            page.wait_for_function("() => document.getElementById('data-status').textContent.includes('multi-sheet.xlsx (Cover)')", timeout=5000)
            s.chk(page.locator("#field-sheet").is_visible(), "sheet picker becomes visible for multi-sheet .xlsx")
            sheet_opts = page.locator("#cfg-sheet option").all_inner_texts()
            s.eq("sheet picker lists Cover and Salg", sheet_opts, ["Cover", "Salg"])
            page.locator("#cfg-sheet").select_option(label="Salg")
            page.wait_for_function("() => document.getElementById('data-status').textContent.includes('multi-sheet.xlsx (Salg)')", timeout=5000)
            salg_html = page.evaluate("() => window.__TUN_STUDIO_BUILD__()")
            s.chk("Bergen" in salg_html and "Trondheim" in salg_html and "16 500" in salg_html and "2026-01-01" in salg_html,
                  "switching #cfg-sheet to Salg parses cached worksheet accurately")

            # Edge-case .xlsx: ../xl/ target, backslash target, date1904='true', Strict OOXML booleans,
            # quoted/HTML-special sheet name ('"Q1" & <2026>'), and failed switch to Empty reverting #cfg-sheet
            page.locator("#file-input").set_input_files(str(xlsx_edge_path))
            page.wait_for_function("() => document.getElementById('data-status').textContent.includes('edge-multi.xlsx (Cover)')", timeout=5000)
            s.eq("edge .xlsx sheet picker lists Cover, quoted/HTML sheet, and Empty",
                 page.locator("#cfg-sheet option").all_inner_texts(),
                 ["Cover", '"Q1" & <2026>', "Empty"])
            page.locator("#cfg-sheet").select_option("1")
            page.wait_for_function("() => document.getElementById('data-status').textContent.includes('\"Q1\" & <2026>')", timeout=5000)
            edge_sheet_html = page.evaluate("() => window.__TUN_STUDIO_BUILD__()")
            s.chk(
                "Stavanger" in edge_sheet_html
                and "Drammen" in edge_sheet_html
                and "2026-01-01" in edge_sheet_html
                and "2026-02-01" in edge_sheet_html
                and '"TRUE"' in edge_sheet_html
                and '"FALSE"' in edge_sheet_html,
                "edge .xlsx resolves ../xl/ target, date1904='true', and Strict OOXML booleans",
            )
            s.chk(
                "&lt;2026&gt;" in edge_sheet_html and "<2026>" not in edge_sheet_html,
                "HTML-special sheet name '\"Q1\" & <2026>' is escaped safely in exported HTML",
            )
            page.locator("#cfg-sheet").select_option("2")
            page.wait_for_function("() => document.getElementById('data-status').classList.contains('is-error')", timeout=5000)
            s.eq("failed sheet switch reverts #cfg-sheet back to last valid sheet index",
                 page.locator("#cfg-sheet").input_value(), "1")

            # Corrupt .xlsx uploads (non-ZIP header AND corrupt deflate stream) set .is-error, hide picker, zero pageerror
            for label, bad_xlsx in (
                ("non-ZIP .xlsx", xlsx_corrupt_header_path),
                ("corrupt-deflate .xlsx", xlsx_corrupt_deflate_path),
            ):
                page.locator("#file-input").set_input_files(str(xlsx_multi_path))
                page.wait_for_function("() => document.getElementById('data-status').textContent.includes('multi-sheet.xlsx (Cover)')", timeout=5000)
                page.locator("#file-input").set_input_files(str(bad_xlsx))
                page.wait_for_function("() => document.getElementById('data-status').classList.contains('is-error')", timeout=5000)
                s.chk(not page.locator("#field-sheet").is_visible(), f"{label} hides sheet picker")
                s.chk("is-error" in (page.locator("#data-status").get_attribute("class") or ""),
                      f"{label} marks #data-status with is-error class")

            # Invalid CSV adds .is-error on #data-status and hides sheet picker; valid CSV clears .is-error
            bad_csv = work / "bad.csv"
            bad_csv.write_text("OnlyHeader\n", encoding="utf-8")
            page.locator("#file-input").set_input_files(str(bad_csv))
            page.wait_for_function("() => document.getElementById('data-status').classList.contains('is-error')", timeout=5000)
            s.chk(not page.locator("#field-sheet").is_visible(), "loading non-xlsx file hides sheet picker")
            s.chk("is-error" in (page.locator("#data-status").get_attribute("class") or ""),
                  "failed file upload adds is-error class to #data-status")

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
            s.chk("is-error" not in (page.locator("#data-status").get_attribute("class") or ""),
                  "successful file upload clears is-error class from #data-status")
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

            # Narrow phone viewport: jump button visible + keyboard focus + active controls pass touch/overflow/a11y
            page.set_viewport_size({"width": 390, "height": 844})
            page.locator("#load-demo-btn").click()
            page.locator("#cfg-accent-on").check()
            page.locator("#cfg-accent").fill("#f5d000")
            page.locator("#cfg-accent").dispatch_event("change")
            s.chk(page.locator("#accent-warn").is_visible(), "accent contrast warning visible on 390px phone")
            s.chk(page.locator("#jump-preview-btn").is_visible(), "mobile jump button visible at 390px width")
            jump_box = page.locator("#jump-preview-btn").bounding_box()
            s.chk(jump_box is not None and jump_box["height"] >= 44,
                  "mobile jump button meets 44px touch target", str(jump_box))
            page.locator("#jump-preview-btn").click()
            s.eq("clicking #jump-preview-btn moves keyboard focus to #preview-heading",
                 page.evaluate("() => document.activeElement && document.activeElement.id"),
                 "preview-heading")
            phone_metrics = page.evaluate(verify_viewports.MEASURE_JS, verify_viewports.MIN_TOUCH_PX)
            s.chk(
                phone_metrics["scrollWidth"] - (phone_metrics["clientWidth"] or 390) <= verify_viewports.OVERFLOW_SLACK_PX,
                "active Studio with filter pills + accent picker + warn has zero horizontal overflow at 390px",
                str(phone_metrics),
            )
            s.eq("active Studio with filter pills + accent picker + warn has zero small touch targets at 390px",
                 phone_metrics["smallTargets"], [])
            page.locator("#preview-dark-btn").click()
            page.add_style_tag(content=verify_a11y.FREEZE_CSS)
            for scheme in ("light", "dark"):
                page.emulate_media(color_scheme=scheme)
                a11y_res = page.evaluate(verify_a11y.PROBE_JS)
                s.eq(f"active Studio (filter pills + accent + warn + jump) passes a11y in {scheme} mode",
                     a11y_res["findings"], [])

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

            s.chk(gen_page.locator("#controls select").count() == 3,
                  "generated dashboard renders all 3 multi-filter dropdowns")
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

    # 3. End-to-end CLI compatibility: `tools/tun.py verify` on clean extracted Studio split ZIP directories
    # Run before verify_dashboard below (which writes *.verify.png beside the verified .html file).
    tun_cli = str(ROOT / "tools" / "tun.py")
    for label, split_dir in (
        ("bundled dashboard split", dash_extract),
        ("paired dashboard split (+_alle)", paired_split_dir),
        ("bundled register split", reg_extract),
    ):
        res = subprocess.run(
            [sys.executable, tun_cli, "verify", str(split_dir)],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        s.chk(
            res.returncode == 0 and "✓ PASS" in res.stdout,
            f"tun.py verify passes end-to-end on Studio {label}",
            f"rc={res.returncode}\nstdout={res.stdout}\nstderr={res.stderr}",
        )

    # Negative SHA-256 tamper control: modifying one byte in bergen/ fails `tun.py verify`
    bergen_entry = next(f for f in dash_zip_res["folders"] if f["folder"] == "bergen")
    bergen_html = dash_extract / bergen_entry["folder"] / bergen_entry["file"]
    bergen_html.write_text(bergen_html.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    tamper_res = subprocess.run(
        [sys.executable, tun_cli, "verify", str(dash_extract)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    s.chk(
        tamper_res.returncode != 0 and "SHA-256 mismatch" in (tamper_res.stderr + tamper_res.stdout),
        "tun.py verify rejects Studio split directory after single-byte SHA-256 tamper",
        f"rc={tamper_res.returncode} err={tamper_res.stderr}",
    )

    # 4. Production verifier gates on Studio, generated dashboards (bundled, paired, split, themed), and register
    saved_argv = sys.argv[:]
    try:
        for label, target in (
            ("Studio-exported bundled dashboard", dash_out),
            ("Studio-exported paired single dashboard", paired_single_html),
            ("Studio-split bundled Oslo dashboard", split_oslo_html),
            ("Studio-split paired Oslo dashboard", paired_oslo_html),
            ("Studio-exported #007b5e themed dashboard", themed_dark_dash),
            ("Studio-exported #f5d000 themed dashboard", themed_bright_dash),
        ):
            sys.argv = ["verify_dashboard.py", str(target)]
            s.eq(f"verify_dashboard passes on {label}", verify_dashboard.main(), 0)
    finally:
        sys.argv = saved_argv

    for label, target in (
        ("studio-nb", nb_out),
        ("studio-en", en_out),
        ("generated-dashboard", dash_out),
        ("generated-register", reg_out),
        ("themed-dashboard-#007b5e", themed_dark_dash),
        ("themed-register-#007b5e", themed_dark_reg),
        ("themed-dashboard-#f5d000", themed_bright_dash),
        ("themed-register-#f5d000", themed_bright_reg),
    ):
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
