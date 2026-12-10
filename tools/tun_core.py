#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shared builder primitives: read a table, parse a number, escape inline JSON, fill a template, stop."""
from __future__ import annotations

import csv, datetime as dt, json, math, pathlib, posixpath, re, sys, zipfile
import xml.etree.ElementTree as ET
from typing import Any, NoReturn

NOT_STATED = "not stated"
SAMPLE_BYTES = 64 * 1024
MAX_XLSX_XML_BYTES = 100 * 1024 * 1024
DELIMITERS = ",;\t|"
TEXT_SUFFIXES = (".csv", ".tsv", ".txt")
BUILDER_HELPERS = frozenset({"build_size.py", "build_stamp.py"})
_TOKEN_RE = re.compile(r"\{\{([A-Z0-9_]+)\}\}")
_ANY_PLACEHOLDER_RE = re.compile(r"\{\{(?:T:[a-z0-9_]+|[A-Z0-9_]+)\}\}")
_CELL_REF_RE = re.compile(r"^([A-Za-z]+)")
_BUILTIN_DATE_FMTS = frozenset(range(14, 23)) | frozenset((45, 46, 47))


def die(message: str, code: int = 2) -> NoReturn:
    print(f"error: {message}", file=sys.stderr)
    raise SystemExit(code)


def _sniff_delimiter(fh, suffix: str) -> str:
    if suffix == ".tsv":
        return "\t"
    sample = fh.read(SAMPLE_BYTES)
    fh.seek(0)
    try:
        return csv.Sniffer().sniff(sample, delimiters=DELIMITERS).delimiter
    except csv.Error:
        return ","


def _open_json(path: pathlib.Path) -> list[dict]:
    rows = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(rows, list):
        die(f"{path.name}: expected a JSON array of objects")
    return rows


def _xml_local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _col_index(ref: str) -> int | None:
    m = _CELL_REF_RE.match(ref)
    if not m:
        return None
    idx = 0
    for ch in m.group(1).upper():
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return idx - 1


def _is_custom_date_format(fmt: str) -> bool:
    cleaned = re.sub(r'"[^"]*"', "", fmt)
    cleaned = re.sub(r"\\.", "", cleaned)
    cleaned = re.sub(r"[_*].", "", cleaned)
    cleaned = re.sub(r"\[[^\]]*\]", "", cleaned)
    low = cleaned.lower()
    if "general" in low or any(ch in cleaned for ch in "$€£¥¤#"):
        return False
    return bool(re.search(r"[ymd]", low))


def _excel_serial_to_iso(serial: float, date1904: bool = False) -> str | float | int:
    if not math.isfinite(serial) or serial < 0:
        return int(serial) if math.isfinite(serial) and serial.is_integer() and abs(serial) < 2**53 else serial
    days = int(math.floor(serial))
    try:
        if date1904:
            return (dt.date(1904, 1, 1) + dt.timedelta(days=days)).isoformat()
        if days == 60:
            return "1900-02-29"
        base = dt.date(1899, 12, 31) if days < 60 else dt.date(1899, 12, 30)
        return (base + dt.timedelta(days=days)).isoformat()
    except OverflowError:
        return int(serial) if serial.is_integer() and abs(serial) < 2**53 else serial


def _read_zip_xml(zf: zipfile.ZipFile, member: str, path: pathlib.Path) -> ET.Element:
    try:
        info = zf.getinfo(member)
    except KeyError:
        die(f"{path.name}: missing {member} in .xlsx archive")
    if info.file_size > MAX_XLSX_XML_BYTES:
        die(f"{path.name}: {member} exceeds 100 MB uncompressed limit ({info.file_size} bytes)")
    try:
        data = zf.read(info)
        return ET.fromstring(data)
    except (zipfile.BadZipFile, OSError, ET.ParseError) as exc:
        die(f"{path.name}: unreadable XML in {member}: {exc}")


def _xlsx_workbook_sheets(zf: zipfile.ZipFile, path: pathlib.Path) -> tuple[list[tuple[str, str]], bool]:
    wb = _read_zip_xml(zf, "xl/workbook.xml", path)
    date1904 = False
    for el in wb.iter():
        if _xml_local(el.tag) == "workbookPr":
            if el.attrib.get("date1904", "").lower() in ("1", "true"):
                date1904 = True
            break

    rels: dict[str, str] = {}
    if "xl/_rels/workbook.xml.rels" in zf.namelist():
        rel_root = _read_zip_xml(zf, "xl/_rels/workbook.xml.rels", path)
        for el in rel_root.iter():
            if _xml_local(el.tag) == "Relationship":
                rid = el.attrib.get("Id")
                target = el.attrib.get("Target")
                if rid and target:
                    if target.startswith("/"):
                        rels[rid] = target.lstrip("/")
                    else:
                        rels[rid] = posixpath.normpath(posixpath.join("xl", target))

    sheets: list[tuple[str, str]] = []
    for idx, el in enumerate(wb.iter()):
        if _xml_local(el.tag) != "sheet":
            continue
        name = el.attrib.get("name", f"Sheet{idx + 1}")
        rid = None
        for k, v in el.attrib.items():
            if k == "r:id" or k.endswith("}id"):
                rid = v
                break
        target = rels.get(rid, f"xl/worksheets/sheet{idx + 1}.xml") if rid else f"xl/worksheets/sheet{idx + 1}.xml"
        sheets.append((name, target))
    if not sheets:
        die(f"{path.name}: workbook contains no sheets")
    return sheets, date1904


def xlsx_sheets(path: pathlib.Path) -> list[str]:
    path = pathlib.Path(path)
    if not path.exists():
        die(f"{path}: no such file")
    try:
        with zipfile.ZipFile(path, "r") as zf:
            sheets, _ = _xlsx_workbook_sheets(zf, path)
            return [name for name, _ in sheets]
    except (zipfile.BadZipFile, OSError) as exc:
        die(f"{path.name}: not a valid .xlsx file ({exc})")


def _xlsx_shared_strings(zf: zipfile.ZipFile, path: pathlib.Path) -> list[str]:
    if "xl/sharedStrings.xml" not in zf.namelist():
        return []
    root = _read_zip_xml(zf, "xl/sharedStrings.xml", path)
    out: list[str] = []
    for el in root:
        if _xml_local(el.tag) != "si":
            continue
        parts = [t.text or "" for t in el.iter() if _xml_local(t.tag) == "t"]
        out.append("".join(parts))
    return out


def _xlsx_date_style_indices(zf: zipfile.ZipFile, path: pathlib.Path) -> set[int]:
    if "xl/styles.xml" not in zf.namelist():
        return set()
    root = _read_zip_xml(zf, "xl/styles.xml", path)
    custom_date_fmts: set[int] = set()
    for el in root.iter():
        if _xml_local(el.tag) == "numFmt":
            try:
                fid = int(el.attrib.get("numFmtId", "-1"))
            except ValueError:
                continue
            code = el.attrib.get("formatCode", "")
            if _is_custom_date_format(code):
                custom_date_fmts.add(fid)
    date_styles: set[int] = set()
    for el in root:
        if _xml_local(el.tag) == "cellXfs":
            xf_idx = 0
            for xf in el:
                if _xml_local(xf.tag) != "xf":
                    continue
                try:
                    fid = int(xf.attrib.get("numFmtId", "0"))
                except ValueError:
                    fid = 0
                if fid in _BUILTIN_DATE_FMTS or fid in custom_date_fmts:
                    date_styles.add(xf_idx)
                xf_idx += 1
            break
    return date_styles


def _read_xlsx_table(path: pathlib.Path, sheet: str | int | None = None) -> tuple[list[str], list[list[Any]]]:
    try:
        zf = zipfile.ZipFile(path, "r")
    except (zipfile.BadZipFile, OSError) as exc:
        die(f"{path.name}: not a valid .xlsx file ({exc})")
    with zf:
        sheets, date1904 = _xlsx_workbook_sheets(zf, path)
        names = [n for n, _ in sheets]
        if sheet is None:
            target = sheets[0][1]
        elif isinstance(sheet, bool):
            die(f"{path.name}: sheet must be a sheet name or 0-based integer index")
        elif isinstance(sheet, int):
            if sheet < 0 or sheet >= len(sheets):
                die(f"{path.name}: sheet index {sheet} out of range (available: {', '.join(names)})")
            target = sheets[sheet][1]
        elif isinstance(sheet, str):
            matches = [t for n, t in sheets if n == sheet]
            if not matches:
                die(f"{path.name}: unknown sheet {sheet!r} (available: {', '.join(names)})")
            target = matches[0]
        else:
            die(f"{path.name}: sheet must be a sheet name or 0-based integer index")

        shared = _xlsx_shared_strings(zf, path)
        date_styles = _xlsx_date_style_indices(zf, path)
        ws = _read_zip_xml(zf, target, path)

    raw_rows: list[dict[int, Any]] = []
    max_col = -1
    for el in ws.iter():
        if _xml_local(el.tag) != "row":
            continue
        row_cells: dict[int, Any] = {}
        next_col = 0
        for c in el:
            if _xml_local(c.tag) != "c":
                continue
            col = _col_index(c.attrib.get("r", ""))
            if col is None:
                col = next_col
            next_col = col + 1

            ctype = c.attrib.get("t", "")
            style_attr = c.attrib.get("s")
            val: Any = ""

            if ctype == "inlineStr":
                parts = [t.text or "" for t in c.iter() if _xml_local(t.tag) == "t"]
                val = "".join(parts)
            else:
                v_el = next((ch for ch in c if _xml_local(ch.tag) == "v"), None)
                raw = v_el.text if (v_el is not None and v_el.text is not None) else ""
                if ctype == "s":
                    try:
                        s_idx = int(raw)
                        val = shared[s_idx] if 0 <= s_idx < len(shared) else ""
                    except ValueError:
                        val = ""
                elif ctype == "str":
                    val = raw
                elif ctype == "b":
                    if raw == "1" or raw.lower() == "true":
                        val = "TRUE"
                    elif raw == "0" or raw.lower() == "false":
                        val = "FALSE"
                    else:
                        val = raw
                elif ctype == "e":
                    val = raw
                elif raw != "":
                    try:
                        num = float(raw)
                    except ValueError:
                        val = raw
                    else:
                        is_date = False
                        if style_attr is not None:
                            try:
                                is_date = int(style_attr) in date_styles
                            except ValueError:
                                is_date = False
                        if is_date:
                            val = _excel_serial_to_iso(num, date1904=date1904)
                        elif num.is_integer() and abs(num) < 2**53:
                            val = int(num)
                        else:
                            val = num

            if val != "":
                row_cells[col] = val
                if col > max_col:
                    max_col = col

        if row_cells:
            raw_rows.append(row_cells)

    if not raw_rows or max_col < 0:
        return [], []
    width = max_col + 1
    header_map = raw_rows[0]
    headers = [("" if header_map.get(i, "") == "" else str(header_map[i])) for i in range(width)]
    data_rows = [[r.get(i, "") for i in range(width)] for r in raw_rows[1:]]
    return headers, data_rows


def read_rows(path: pathlib.Path, *, sheet: str | int | None = None) -> list[dict]:
    path = pathlib.Path(path)
    if not path.exists(): die(f"{path}: no such file")  # noqa: E701
    suffix = path.suffix.lower()
    if suffix == ".json": return _open_json(path)  # noqa: E701
    if suffix == ".xlsx":
        headers, data_rows = _read_xlsx_table(path, sheet=sheet)
        cols = [(i, h) for i, h in enumerate(headers) if h != ""]
        return [{h: row[i] for i, h in cols} for row in data_rows]
    if suffix in TEXT_SUFFIXES:
        with path.open(newline="", encoding="utf-8-sig") as fh:
            return list(csv.DictReader(fh, delimiter=_sniff_delimiter(fh, suffix)))
    die(f"{path.name}: unsupported input. Use .csv, .tsv, .json or .xlsx (convert .parquet first, see the tun-data skill)")


def read_table(path: pathlib.Path, *, sheet: str | int | None = None) -> tuple[list[str], list[list[Any]]]:
    path = pathlib.Path(path)
    if not path.exists(): die(f"{path}: no such file")  # noqa: E701
    suffix = path.suffix.lower()
    if suffix == ".json":
        rows = _open_json(path)
        if not rows: return [], []  # noqa: E701
        hdr = list(rows[0].keys())
        return hdr, [[r.get(c) for c in hdr] for r in rows]
    if suffix == ".xlsx":
        return _read_xlsx_table(path, sheet=sheet)
    if suffix in TEXT_SUFFIXES:
        with path.open(newline="", encoding="utf-8-sig") as fh:
            it = csv.reader(fh, delimiter=_sniff_delimiter(fh, suffix))
            return next(it, []), [r for r in it if r]
    die(f"{path.name}: unsupported input. Use .csv, .tsv, .json or .xlsx (convert .parquet first, see the tun-data skill)")


def columns(rows: list[dict]) -> list[str]:
    return list(rows[0].keys()) if rows else []


def to_number(value: Any) -> float | int | None:
    t = type(value)
    if t is int or t is float: return value  # noqa: E701
    if t is bool or t is not str: return None  # noqa: E701
    if value.isascii() and value.isdigit():
        n = int(value)
        return n if n < 2**53 else float(n)
    text = value.strip()
    if not text: return None  # noqa: E701
    if "," not in text and " " not in text and "\u00a0" not in text and not text.endswith("%"):
        try:
            number = float(text)
            return int(number) if number.is_integer() and abs(number) < 2**53 else number
        except ValueError:
            return None
    text = text.replace("\u00a0", "").replace(" ", "").rstrip("%")
    if not text: return None  # noqa: E701
    has_comma, has_dot = "," in text, "." in text
    if has_comma and has_dot:
        decimal = "," if text.rindex(",") > text.rindex(".") else "."
        thousands = "." if decimal == "," else ","
        text = text.replace(thousands, "").replace(decimal, ".")
    elif has_comma:
        text = text.replace(",", ".")
    try:
        number = float(text)
    except ValueError:
        return None
    return int(number) if number.is_integer() and abs(number) < 2**53 else number


def number_or_zero(value: Any) -> float:
    t = type(value)
    if t is float: return value  # noqa: E701
    if t is int: return float(value)  # noqa: E701
    if t is str and value and "," not in value and " " not in value and "\u00a0" not in value and not value.endswith("%"):
        try: return float(value)  # noqa: E701
        except ValueError: pass  # noqa: E701
    number = to_number(value)
    return 0.0 if number is None else float(number)


def coerce_numbers(rows: list[dict]) -> list[dict]:
    if not rows:
        return rows
    for col in columns(rows):
        parsed: list[tuple[dict, float | int]] = []
        ok = False
        for r in rows:
            v = r.get(col)
            if v in (None, ""): continue  # noqa: E701
            if type(v) is int or type(v) is float:
                parsed.append((r, v)); ok = True; continue  # noqa: E702
            if type(v) is not str or (num := to_number(v)) is None:
                ok = False; break  # noqa: E702
            parsed.append((r, num)); ok = True  # noqa: E702
        if ok:
            for r in rows:
                if col in r and r[col] in (None, ""): r[col] = None  # noqa: E701
            for r, num in parsed: r[col] = num  # noqa: E701
    return rows


def is_numeric_column(rows: list[dict], col: str) -> bool:
    values = [r.get(col) for r in rows if r.get(col) not in (None, "")]
    return bool(values) and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values)


def as_script_json(value) -> str:
    return (json.dumps(value, ensure_ascii=False, separators=(",", ":"))
            .replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
            .replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
            .replace("{{", "{\\u007b"))


def strip_licence_header(text: str) -> str:
    stripped = text.lstrip("\ufeff \t\r\n")
    if stripped.startswith("<!--"):
        end = stripped.find("-->")
        if end != -1 and re.search(r"SPDX-License-Identifier|Copyright \(C\)|Artefact Exception", stripped[:end]):
            return stripped[end + 3:].lstrip("\r\n")
    return text


def fill_template(template: str, mapping: dict[str, object], *, check_leftover: bool = True,
                  check_unused: bool = False, on_error: str = "die") -> str:
    norm = {(k[2:-2] if k.startswith("{{") and k.endswith("}}") else k): str(v) for k, v in mapping.items()}
    if check_unused and (extra := sorted(set(norm) - set(_TOKEN_RE.findall(template)))):
        msg = f"builder placeholders missing from template: {['{{' + x + '}}' for x in extra]}"
        if on_error == "die": die(msg)  # noqa: E701
        raise ValueError(msg)
    if check_leftover and (leftover := sorted({m.group(0) for m in _ANY_PLACEHOLDER_RE.finditer(template) if m.group(0)[2:-2] not in norm})):
        msg = f"template placeholders not substituted: {leftover}"
        if on_error == "die": die(msg)  # noqa: E701
        raise ValueError(msg)
    return _TOKEN_RE.sub(lambda m: norm.get(m.group(1), m.group(0)), template)
