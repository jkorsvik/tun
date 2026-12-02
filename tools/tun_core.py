#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shared builder primitives: read a table, parse a number, escape inline JSON, fill a template, stop."""
from __future__ import annotations

import csv, json, pathlib, re, sys
from typing import Any, NoReturn

NOT_STATED = "not stated"
SAMPLE_BYTES = 64 * 1024
DELIMITERS = ",;\t|"
TEXT_SUFFIXES = (".csv", ".tsv", ".txt")
BUILDER_HELPERS = frozenset({"build_size.py", "build_stamp.py"})
_TOKEN_RE = re.compile(r"\{\{([A-Z0-9_]+)\}\}")
_ANY_PLACEHOLDER_RE = re.compile(r"\{\{(?:T:[a-z0-9_]+|[A-Z0-9_]+)\}\}")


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


def read_rows(path: pathlib.Path) -> list[dict]:
    path = pathlib.Path(path)
    if not path.exists(): die(f"{path}: no such file")  # noqa: E701
    suffix = path.suffix.lower()
    if suffix == ".json": return _open_json(path)  # noqa: E701
    if suffix in TEXT_SUFFIXES:
        with path.open(newline="", encoding="utf-8-sig") as fh:
            return list(csv.DictReader(fh, delimiter=_sniff_delimiter(fh, suffix)))
    die(f"{path.name}: unsupported input. Use .csv, .tsv or .json (convert .xlsx/.parquet first, see the tun-data skill)")


def read_table(path: pathlib.Path) -> tuple[list[str], list[list[Any]]]:
    path = pathlib.Path(path)
    if not path.exists(): die(f"{path}: no such file")  # noqa: E701
    suffix = path.suffix.lower()
    if suffix == ".json":
        rows = _open_json(path)
        if not rows: return [], []  # noqa: E701
        hdr = list(rows[0].keys())
        return hdr, [[r.get(c) for c in hdr] for r in rows]
    if suffix in TEXT_SUFFIXES:
        with path.open(newline="", encoding="utf-8-sig") as fh:
            it = csv.reader(fh, delimiter=_sniff_delimiter(fh, suffix))
            return next(it, []), [r for r in it if r]
    die(f"{path.name}: unsupported input. Use .csv, .tsv or .json (convert .xlsx/.parquet first, see the tun-data skill)")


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
            .replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))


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
    rendered = _TOKEN_RE.sub(lambda m: norm.get(m.group(1), m.group(0)), template)
    if check_leftover and (leftover := sorted({f"{{{{{k}}}}}" for k in _TOKEN_RE.findall(rendered)})):
        msg = f"template placeholders not substituted: {leftover}"
        if on_error == "die": die(msg)  # noqa: E701
        raise ValueError(msg)
    return rendered
