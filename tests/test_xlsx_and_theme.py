#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for the native stdlib .xlsx reader in tools/tun_core.py and tools/theme.py."""
from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import tempfile
import zipfile
from xml.sax.saxutils import escape as xml_escape

ROOT = pathlib.Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
PY = sys.executable

sys.path.insert(0, str(TOOLS))
import theme  # noqa: E402
import tun_core  # noqa: E402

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


def expects_die(fn, *args, **kwargs) -> tuple[bool, int | None]:
    try:
        fn(*args, **kwargs)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 1
        return True, code
    return False, None


def expects_value_error(fn, *args, **kwargs) -> tuple[bool, str]:
    try:
        fn(*args, **kwargs)
    except ValueError as exc:
        return True, str(exc)
    return False, ""


def write_xlsx(
    path: pathlib.Path,
    sheets: list[tuple[str, str]],
    *,
    shared_strings: list[str] | None = None,
    styles_xml: str | None = None,
    date1904: bool = False,
) -> pathlib.Path:
    """Build a valid OOXML .xlsx file programmatically using stdlib zipfile."""
    sheet_tags = []
    rel_tags = []
    for idx, (name, _xml) in enumerate(sheets, start=1):
        sheet_tags.append(
            f'<sheet name="{xml_escape(name)}" sheetId="{idx}" r:id="rId{idx}"/>'
        )
        rel_tags.append(
            f'<Relationship Id="rId{idx}" '
            f'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            f'Target="worksheets/sheet{idx}.xml"/>'
        )

    wb_pr = '<workbookPr date1904="1"/>' if date1904 else ""
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f"{wb_pr}<sheets>{''.join(sheet_tags)}</sheets></workbook>"
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f"{''.join(rel_tags)}</Relationships>"
    )

    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("xl/workbook.xml", workbook_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", rels_xml)
        for idx, (_name, ws_body) in enumerate(sheets, start=1):
            ws_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                f"<sheetData>{ws_body}</sheetData></worksheet>"
            )
            zf.writestr(f"xl/worksheets/sheet{idx}.xml", ws_xml)
        if shared_strings is not None:
            si_items = "".join(s if s.startswith("<si>") else f"<si><t>{xml_escape(s)}</t></si>" for s in shared_strings)
            ss_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                f"{si_items}</sst>"
            )
            zf.writestr("xl/sharedStrings.xml", ss_xml)
        if styles_xml is not None:
            zf.writestr("xl/styles.xml", styles_xml)
    return path


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = pathlib.Path(tmp)

        section("1. .xlsx cell types: shared strings, inline strings, formula strings, booleans, numbers, dates")
        styles = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<numFmts count="3">'
            '<numFmt numFmtId="164" formatCode="yyyy-mm-dd"/>'
            '<numFmt numFmtId="165" formatCode="#,##0 &quot;NOK&quot;"/>'
            '<numFmt numFmtId="166" formatCode="General"/>'
            "</numFmts>"
            '<cellXfs count="5">'
            '<xf numFmtId="0"/>'      # s=0: general
            '<xf numFmtId="14"/>'     # s=1: built-in date
            '<xf numFmtId="164"/>'    # s=2: custom date yyyy-mm-dd
            '<xf numFmtId="165"/>'    # s=3: currency/number with quoted text (NOT date)
            '<xf numFmtId="166"/>'    # s=4: General (NOT date)
            "</cellXfs>"
            "</styleSheet>"
        )
        shared = [
            "Name",
            "Inline",
            "Formula",
            "Flag",
            "Qty",
            "Price",
            "BuiltInDate",
            "CustomDate",
            "Nord",
            "<si><r><t>Sør</t></r><r><t>-Vest</t></r></si>",
        ]
        ws1 = (
            '<row r="1">'
            '<c r="A1" t="s"><v>0</v></c>'
            '<c r="B1" t="s"><v>1</v></c>'
            '<c r="C1" t="s"><v>2</v></c>'
            '<c r="D1" t="s"><v>3</v></c>'
            '<c r="E1" t="s"><v>4</v></c>'
            '<c r="F1" t="s"><v>5</v></c>'
            '<c r="G1" t="s"><v>6</v></c>'
            '<c r="H1" t="s"><v>7</v></c>'
            "</row>"
            '<row r="2">'
            '<c r="A2" t="s"><v>8</v></c>'
            '<c r="B2" t="inlineStr"><is><t>Direct text</t></is></c>'
            '<c r="C2" t="str"><v>OK-42</v></c>'
            '<c r="D2" t="b"><v>1</v></c>'
            '<c r="E2" s="0"><v>12</v></c>'
            '<c r="F2" s="3"><v>199.5</v></c>'
            '<c r="G2" s="1"><v>46023</v></c>'
            '<c r="H2" s="2"><v>61</v></c>'
            "</row>"
            '<row r="3">'
            '<c r="A3" t="s"><v>9</v></c>'
            '<c r="B3" t="inlineStr"><is><r><t>Rich </t></r><r><t>Inline</t></r></is></c>'
            '<c r="C3" t="str"><v>DONE</v></c>'
            '<c r="D3" t="b"><v>0</v></c>'
            '<c r="E3" s="4"><v>7.0</v></c>'
            '<c r="F3" s="3"><v>250</v></c>'
            '<c r="G3" s="1"><v>1</v></c>'
            '<c r="H3" s="2"><v>59</v></c>'
            "</row>"
        )
        wb_types = write_xlsx(tmpdir / "types.xlsx", [("Data", ws1)], shared_strings=shared, styles_xml=styles)
        rows = tun_core.read_rows(wb_types)
        chk(len(rows) == 2, "read_rows returns both data rows", f"got {len(rows)}")
        chk(rows[0]["Name"] == "Nord", "shared string reads", f"got {rows[0].get('Name')!r}")
        chk(rows[1]["Name"] == "Sør-Vest", "rich-text shared string concatenates runs", f"got {rows[1].get('Name')!r}")
        chk(rows[0]["Inline"] == "Direct text", "inline string reads", f"got {rows[0].get('Inline')!r}")
        chk(rows[1]["Inline"] == "Rich Inline", "rich-text inline string reads", f"got {rows[1].get('Inline')!r}")
        chk(rows[0]["Formula"] == "OK-42", "formula string (t='str') reads", f"got {rows[0].get('Formula')!r}")
        chk(rows[0]["Flag"] == "TRUE" and rows[1]["Flag"] == "FALSE",
            "boolean cells map to 'TRUE'/'FALSE'", f"got {rows[0].get('Flag')!r}, {rows[1].get('Flag')!r}")
        chk(rows[0]["Qty"] == 12 and type(rows[0]["Qty"]) is int,
            "whole number reads as int", f"got {rows[0].get('Qty')!r} ({type(rows[0].get('Qty'))})")
        chk(rows[1]["Qty"] == 7 and type(rows[1]["Qty"]) is int,
            "7.0 reads as int 7", f"got {rows[1].get('Qty')!r}")
        chk(rows[0]["Price"] == 199.5 and type(rows[0]["Price"]) is float,
            "decimal number with non-date custom format reads as float", f"got {rows[0].get('Price')!r}")
        chk(rows[0]["BuiltInDate"] == "2026-01-01",
            "built-in date serial 46023 -> 2026-01-01", f"got {rows[0].get('BuiltInDate')!r}")
        chk(rows[0]["CustomDate"] == "1900-03-01",
            "custom date serial 61 (post-Lotus leap bug) -> 1900-03-01", f"got {rows[0].get('CustomDate')!r}")
        chk(rows[1]["BuiltInDate"] == "1900-01-01",
            "date serial 1 -> 1900-01-01", f"got {rows[1].get('BuiltInDate')!r}")
        chk(rows[1]["CustomDate"] == "1900-02-28",
            "date serial 59 (pre-Lotus leap bug) -> 1900-02-28", f"got {rows[1].get('CustomDate')!r}")

        section("2. multi-sheet selection (xlsx_sheets, by name, by 0-based index)")
        ws_a = (
            '<row r="1"><c r="A1" t="inlineStr"><is><t>K</t></is></c><c r="B1" t="inlineStr"><is><t>V</t></is></c></row>'
            '<row r="2"><c r="A2" t="inlineStr"><is><t>first</t></is></c><c r="B2"><v>10</v></c></row>'
        )
        ws_b = (
            '<row r="1"><c r="A1" t="inlineStr"><is><t>K</t></is></c><c r="B1" t="inlineStr"><is><t>V</t></is></c></row>'
            '<row r="2"><c r="A2" t="inlineStr"><is><t>second</t></is></c><c r="B2"><v>20</v></c></row>'
        )
        wb_multi = write_xlsx(tmpdir / "multi.xlsx", [("Oversikt", ws_a), ("Detaljer", ws_b)])
        chk(tun_core.xlsx_sheets(wb_multi) == ["Oversikt", "Detaljer"],
            "xlsx_sheets returns sheet names in workbook order", f"got {tun_core.xlsx_sheets(wb_multi)}")
        chk(tun_core.read_rows(wb_multi) == [{"K": "first", "V": 10}],
            "default sheet is first sheet")
        chk(tun_core.read_rows(wb_multi, sheet="Detaljer") == [{"K": "second", "V": 20}],
            "sheet selection by name works")
        chk(tun_core.read_rows(wb_multi, sheet=1) == [{"K": "second", "V": 20}],
            "sheet selection by 0-based index works")
        hdr_b, tbl_b = tun_core.read_table(wb_multi, sheet="Detaljer")
        chk(hdr_b == ["K", "V"] and tbl_b == [["second", 20]],
            "read_table supports sheet selection", f"got {hdr_b}, {tbl_b}")

        section("3. sparse columns (A, C, AA)")
        ws_sparse = (
            '<row r="1">'
            '<c r="A1" t="inlineStr"><is><t>ColA</t></is></c>'
            '<c r="C1" t="inlineStr"><is><t>ColC</t></is></c>'
            '<c r="AA1" t="inlineStr"><is><t>ColAA</t></is></c>'
            "</row>"
            '<row r="2">'
            '<c r="A2" t="inlineStr"><is><t>alpha</t></is></c>'
            '<c r="C2"><v>300</v></c>'
            '<c r="AA2" t="inlineStr"><is><t>far</t></is></c>'
            "</row>"
        )
        wb_sparse = write_xlsx(tmpdir / "sparse.xlsx", [("Sparse", ws_sparse)])
        shdr, srows = tun_core.read_table(wb_sparse)
        chk(len(shdr) == 27 and shdr[0] == "ColA" and shdr[2] == "ColC" and shdr[26] == "ColAA",
            "read_table places A=0, C=2, AA=26", f"len={len(shdr)}, 0={shdr[0]!r}, 2={shdr[2]!r}, 26={shdr[26]!r}")
        chk(srows[0][0] == "alpha" and srows[0][1] == "" and srows[0][2] == 300 and srows[0][26] == "far",
            "read_table pads empty intermediate cells with ''")
        sdicts = tun_core.read_rows(wb_sparse)
        chk(sdicts == [{"ColA": "alpha", "ColC": 300, "ColAA": "far"}],
            "read_rows maps sparse named columns cleanly", f"got {sdicts}")

        section("4. end-to-end build_dashboard.py --data sample.xlsx")
        ws_sales = (
            '<row r="1">'
            '<c r="A1" t="inlineStr"><is><t>Region</t></is></c>'
            '<c r="B1" t="inlineStr"><is><t>Produkt</t></is></c>'
            '<c r="C1" t="inlineStr"><is><t>Maaned</t></is></c>'
            '<c r="D1" t="inlineStr"><is><t>Belop</t></is></c>'
            "</row>"
            '<row r="2">'
            '<c r="A2" t="inlineStr"><is><t>Nord</t></is></c>'
            '<c r="B2" t="inlineStr"><is><t>Widget</t></is></c>'
            '<c r="C2" t="inlineStr"><is><t>2026-01</t></is></c>'
            '<c r="D2"><v>1500</v></c>'
            "</row>"
            '<row r="3">'
            '<c r="A3" t="inlineStr"><is><t>Sør</t></is></c>'
            '<c r="B3" t="inlineStr"><is><t>Gadget</t></is></c>'
            '<c r="C3" t="inlineStr"><is><t>2026-02</t></is></c>'
            '<c r="D3"><v>2500.5</v></c>'
            "</row>"
        )
        sample_xlsx = write_xlsx(tmpdir / "sample.xlsx", [("Salg", ws_sales)])
        out_html = tmpdir / "sample-dashboard.html"
        res = subprocess.run(
            [
                PY, str(TOOLS / "build_dashboard.py"),
                "--data", str(sample_xlsx),
                "--title", "XLSX Salgstest",
                "--dimension", "Produkt",
                "--measure", "Belop",
                "--time", "Maaned",
                "--filters", "Region,Produkt",
                "--requested-by", "Test",
                "--out", str(out_html),
            ],
            capture_output=True,
            text=True,
            cwd=ROOT,
        )
        chk(res.returncode == 0, "build_dashboard.py succeeds on .xlsx input", res.stderr[-200:])
        html_blob = out_html.read_text(encoding="utf-8") if out_html.exists() else ""
        chk("XLSX Salgstest" in html_blob and "Widget" in html_blob and "2500.5" in html_blob,
            "generated dashboard HTML contains .xlsx data")

        section("5. .xlsx error handling & zip-bomb guard")
        corrupt = tmpdir / "corrupt.xlsx"
        corrupt.write_bytes(b"not a zip file at all")
        died, code = expects_die(tun_core.read_rows, corrupt)
        chk(died and code == 2, "corrupt .xlsx is refused via die(2)", f"died={died}, code={code}")
        died, code = expects_die(tun_core.xlsx_sheets, corrupt)
        chk(died and code == 2, "xlsx_sheets refuses corrupt .xlsx via die(2)", f"died={died}, code={code}")

        died, code = expects_die(tun_core.read_rows, wb_multi, sheet="FinnesIkke")
        chk(died and code == 2, "unknown sheet name is refused via die(2)", f"died={died}, code={code}")
        died, code = expects_die(tun_core.read_rows, wb_multi, sheet=9)
        chk(died and code == 2, "out-of-range sheet index is refused via die(2)", f"died={died}, code={code}")

        # Zip-bomb guard: simulate a ZipInfo whose uncompressed file_size > 100 MB
        class _FakeInfo:
            file_size = tun_core.MAX_XLSX_XML_BYTES + 1

        class _FakeZip:
            def getinfo(self, _name: str):
                return _FakeInfo()

            def read(self, _info):
                raise AssertionError("read() must not be called on oversized member")

        died, code = expects_die(tun_core._read_zip_xml, _FakeZip(), "xl/worksheets/sheet1.xml", tmpdir / "bomb.xlsx")
        chk(died and code == 2, "zip-bomb guard refuses member > 100 MB before reading", f"died={died}, code={code}")

        parquet = tmpdir / "table.parquet"
        parquet.write_bytes(b"PAR1")
        res_pq = subprocess.run(
            [PY, "-c", f"import sys; sys.path.insert(0, {str(TOOLS)!r}); import tun_core; tun_core.read_rows({str(parquet)!r})"],
            capture_output=True,
            text=True,
        )
        chk(res_pq.returncode == 2 and "Use .csv, .tsv, .json or .xlsx" in res_pq.stderr and ".parquet" in res_pq.stderr,
            "unsupported-format message lists .xlsx and keeps .parquet refusal", res_pq.stderr.strip())

        section("6. tools/theme.py: valid brand.json, CSS injection, footer escaping")
        brand_path = tmpdir / "brand.json"
        brand_data = {
            "name": "Nordlys AS",
            "accent": "#1E6091",
            "accent_dark": "#123",
            "surface": "#FAFAFA",
            "text": "#1A1A1A",
            "footer_note": 'Intern rapport — <script>alert("xss")</script> & "konfidensielt"',
            "logo_svg": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10"/></svg>',
        }
        brand_path.write_text(json.dumps(brand_data), encoding="utf-8")
        loaded = theme.load_theme(brand_path)
        chk(loaded["name"] == "Nordlys AS" and loaded["accent"] == "#1E6091" and loaded["accent_dark"] == "#123",
            "valid brand.json loads with #RRGGBB and #RGB colors")

        css = theme.theme_css(loaded)
        chk(css.startswith('<style data-tun-theme="Nordlys AS">:root{') and css.endswith("}</style>"),
            "theme_css emits <style data-tun-theme=\"...\">:root{...}</style>", css)
        for token in ("--accent:#1E6091", "--primary:#1E6091", "--brand:#1E6091",
                      "--on-brand:#ffffff",
                      "--bg:#FAFAFA", "--surface:#FAFAFA", "--ink:#1A1A1A", "--text:#1A1A1A"):
            chk(token in css, f"theme_css includes {token}")
        bright_css = theme.theme_css({"name": "Sun", "accent": "#FFCC00"})
        chk("--on-brand:#10161a" in bright_css,
            "bright yellow accent automatically selects dark --on-brand for WCAG contrast", bright_css)

        sample_html = (
            "<!doctype html><html><head><title>Test</title></head>"
            "<body><main>Hello</main><footer><p>Base footer</p></footer></body></html>"
        )
        themed_html = theme.apply_theme_to_html(sample_html, loaded)
        chk(css + "\n</head>" in themed_html,
            "apply_theme_to_html injects theme_css right before </head>")
        chk('<p class="tun-theme-note">Intern rapport — &lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt; &amp; &quot;konfidensielt&quot;</p></footer>'
            in themed_html,
            "apply_theme_to_html escapes footer_note and injects before </footer>")
        chk("<script>alert" not in themed_html,
            "unescaped script tag never appears in themed HTML")

        section("7. tools/theme.py: strict validation refusals")
        bad_color_file = tmpdir / "bad-color.json"
        bad_color_file.write_text(
            json.dumps({"name": "Evil", "accent": "red; } body{background:url(https://evil.test)}"}),
            encoding="utf-8",
        )
        ok_err, msg = expects_value_error(theme.load_theme, bad_color_file)
        chk(ok_err, "CSS-injection color is refused", msg)

        hostile_svgs = [
            ("script tag", "<svg><script>alert(1)</script></svg>"),
            ("onclick handler", '<svg onclick="alert(1)"><rect width="10" height="10"/></svg>'),
            ("onload handler", '<svg onload="fetch(1)"><rect/></svg>'),
            ("javascript URI", '<svg><a href="javascript:alert(1)"><rect/></a></svg>'),
            ("foreignObject", "<svg><foreignObject><div>hi</div></foreignObject></svg>"),
            ("remote https URL", '<svg><image href="https://evil.example/track.png"/></svg>'),
            ("remote http URL", '<svg><image href="http://evil.example/track.png"/></svg>'),
            ("missing svg wrapper", "<div>not an svg</div>"),
        ]
        for label, bad_svg in hostile_svgs:
            p = tmpdir / f"bad-svg-{label.replace(' ', '_')}.json"
            p.write_text(json.dumps({"name": "Bad", "logo_svg": bad_svg}), encoding="utf-8")
            ok_err, msg = expects_value_error(theme.load_theme, p)
            chk(ok_err, f"hostile logo_svg ({label}) is refused", msg)

    print()
    if FAILED:
        print(f"FAIL: {CHECKS - len(FAILED)} of {CHECKS} checks")
        for f in FAILED:
            print(f"  - {f}")
        return 1
    print(f"PASS: {CHECKS} of {CHECKS} checks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
