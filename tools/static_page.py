#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shared static-artefact assembly engine for script-free SVG/table builders."""
from __future__ import annotations

import argparse, csv, datetime as dt, html, math, pathlib
from typing import Iterable, Sequence

import build_stamp, feedback_link, i18n, tun_brand, tun_core, tun_page
from tun_core import NOT_STATED, die

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
STATIC_TEMPLATE = ROOT / "templates" / "static-page.html"
MAX_BYTES = 40 * 1024 * 1024
MONTH_NB = ("jan", "feb", "mar", "apr", "mai", "jun", "jul", "aug", "sep", "okt", "nov", "des")
MONTH_EN = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def parser(description: str, *, with_data: bool = True, title_required: bool = True, default_title: str = "") -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=description.splitlines()[0] if description else "")
    if with_data: ap.add_argument("--data", type=pathlib.Path, required=True)  # noqa: E701
    ap.add_argument("--title", required=True) if title_required else ap.add_argument("--title", default=default_title)
    ap.add_argument("--source", default=""); ap.add_argument("--requested-by", default="")  # noqa: E702
    ap.add_argument("--out", type=pathlib.Path, required=True)
    ap.add_argument("--feedback-to", default="", metavar="ADDRESS_OR_ISSUE_URL", help=feedback_link.FLAG_HELP)
    i18n.add_lang_argument(ap); tun_brand.add_arguments(ap)  # noqa: E702
    return ap


MAX_MAGNITUDE = 1e15
_TEXT_TABLE_SUFFIXES = {".csv", ".tsv", ".txt"}


def load_rows(path: pathlib.Path, required_cols: Sequence[tuple[str, str]] = (), *, coerce: bool = True) -> tuple[list[dict], list[str]]:
    if not path.is_file(): die(f"{path} does not exist")  # noqa: E701
    try:
        raw = tun_core.read_rows(path)
    except (OSError, UnicodeDecodeError, ValueError, csv.Error) as exc:
        die(f"could not read {path.name}: {exc}")
    rows = tun_core.coerce_numbers(raw) if coerce else raw
    if not rows: die(f"{path.name} has no rows")  # noqa: E701
    hdr = tun_core.columns(rows)
    for col, flag in required_cols:
        if col and col not in hdr: die(f"{flag} names {col!r}, which is not a column in {path.name}. Columns: {', '.join(hdr)}")  # noqa: E701
    return rows, hdr


def check_row_shape(row: dict, path: pathlib.Path, row_num: int) -> None:
    if None in row:
        die(f"{path.name}:{row_num}: malformed CSV row (extra columns).")
    if path.suffix.lower() in _TEXT_TABLE_SUFFIXES and any(v is None for v in row.values()):
        die(f"{path.name}:{row_num}: malformed CSV row (missing columns).")


def cell_text(row: dict, col: str, *, where: str = "") -> str:
    raw = row.get(col)
    if raw is None:
        return ""
    text = str(raw)
    if "\x00" in text:
        prefix = f"{where}: " if where else ""
        die(f"{prefix}{col!r} contains a NUL byte.")
    return text.strip()


def parse_finite(raw, where: str, col: str, flag: str = "", *, context: str = "", max_abs: float = MAX_MAGNITUDE) -> float:
    if isinstance(raw, str) and "\x00" in raw:
        die(f"{where}: {col!r} contains a NUL byte.")
    text = "" if raw is None else str(raw).strip()
    if "\x00" in text:
        die(f"{where}: {col!r} contains a NUL byte.")
    val = tun_core.to_number(raw) if text else None
    if val is None or not math.isfinite(val):
        extra = f" for {context!r}" if context else ""
        hint = f" ({flag})" if flag else ""
        die(f"{where}: {col!r}{hint} holds {raw!r}{extra}, which is not a finite number.")
    if abs(val) > max_abs:
        extra = f" for {context!r}" if context else ""
        die(f"{where}: {col!r} holds {raw!r}{extra}, which exceeds the safe magnitude ceiling ({max_abs:g}).")
    return float(val)


def decimals_of(values: Iterable[float]) -> int:
    vals = [float(v) for v in values]
    if not vals or all(v.is_integer() for v in vals): return 0  # noqa: E701
    return 2 if any(round(v, 1) != round(v, 2) for v in vals) else 1


def fmt(value: float, lang: str, dec: int = 0) -> str:
    text = f"{value:,.{dec}f}"
    return text.replace(",", "\u00a0").replace(".", ",") if lang == "nb" else text.replace(",", "\u2009")


def num_text(value: float, lang: str) -> str:
    if float(value).is_integer():
        return i18n.group_int(int(value), lang)
    text = f"{value:.1f}"
    return text.replace(".", ",") if lang == "nb" else text


def signed(value: float, lang: str, dec: int = 0) -> str:
    if value > 0: return "+" + fmt(value, lang, dec)  # noqa: E701
    return ("\u2212" + fmt(abs(value), lang, dec)) if value < 0 else fmt(0.0, lang, dec)


def largest_remainder(values: Sequence[float], total: float, places: int = 1) -> list[int]:
    if total <= 0: return [0] * len(values)  # noqa: E701
    scale = 10 ** places
    exact = [v / total * 100 * scale for v in values]
    floors = [math.floor(x) for x in exact]
    for i in sorted(range(len(values)), key=lambda i: (-(exact[i] - floors[i]), i))[:max(0, round(100 * scale) - sum(floors))]:
        floors[i] += 1
    return floors


def parse_date(value: str, where: str = "date", *, hint: str = "Write it as YYYY-MM-DD.") -> dt.date:
    try: return dt.date.fromisoformat(value.strip())  # noqa: E701
    except ValueError: die(f"{where}: {value!r} is not a date. {hint}")  # noqa: E701


def fmt_date(day: dt.date, lang: str = "nb") -> str:
    return f"{day.day:02d}.{day.month:02d}.{day.year}" if lang == "nb" else f"{day.day} {MONTH_EN[day.month - 1]} {day.year}"


def hex_rgb(h: str) -> tuple[int, int, int]:
    s = h.strip().lstrip("#")
    if len(s) == 3: s = "".join(c * 2 for c in s)  # noqa: E701
    return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)


def mix_hex(bg: str, fg: str, t: float) -> str:
    return "#{:02x}{:02x}{:02x}".format(*(round(b + (f - b) * t) for b, f in zip(hex_rgb(bg), hex_rgb(fg))))


def ink_on(hex_bg: str, light_ink: str = "#10161a", dark_ink: str = "#ffffff") -> str:
    def lum(c: str) -> float:
        lin = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in (v / 255.0 for v in hex_rgb(c))]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]
    bg_l, l_l, d_l = lum(hex_bg), lum(light_ink), lum(dark_ink)
    return light_ink if (max(bg_l, l_l) + 0.05) / (min(bg_l, l_l) + 0.05) >= (max(bg_l, d_l) + 0.05) / (min(bg_l, d_l) + 0.05) else dark_ink


def figure_block(drawing: str, caption: str = "", legend_html: str = "") -> str:
    cap = f"\n    <figcaption>{html.escape(caption)}</figcaption>" if caption else ""
    leg = f"\n  {legend_html}" if legend_html else ""
    return f'  <figure class="figure">\n{drawing}{cap}\n  </figure>{leg}'


def summary_notes(summary: str, notes: Sequence[str]) -> str:
    items = "".join(f"<li>{html.escape(n)}</li>" for n in notes)
    return f'  <p class="summary">{html.escape(summary)}</p>\n  <ul class="notes">{items}</ul>'


def table_section(heading: str, headers: Sequence[tuple[str, bool]], rows_html: Sequence[str],
                  *, caption: str = "", table_id: str = "tbl-h",
                  intro_html: str = "", foot_html: str = "") -> str:
    ths = "".join(f'<th scope="col"{" class=\"num\"" if is_num else ""}>{html.escape(label)}</th>' for label, is_num in headers)
    cap = f"\n    <caption>{html.escape(caption)}</caption>" if caption else ""
    intro = f"\n  {intro_html}" if intro_html else ""
    foot = f"\n    <tfoot>{foot_html}</tfoot>" if foot_html else ""
    return (f'  <h2 id="{table_id}">{html.escape(heading)}</h2>{intro}\n'
            f'  <table aria-labelledby="{table_id}">{cap}\n'
            f'    <thead><tr>{ths}</tr></thead>\n'
            f'    <tbody>\n' + "\n".join(rows_html) + f'\n    </tbody>{foot}\n  </table>')


def finish_page(
    args: argparse.Namespace, t: dict[str, str], *, subtitle: str, records_line: str, source_line: str, main_html: str,
    shape_css: str = "", dark_css: str = "", print_css: str = "", svg_min_width: str = "47.5rem", max_width: str = "58rem",
    provenance_extra: str = "", footer_notes: Sequence[str] | None = None, data_path: pathlib.Path | None = None,
    template_path: pathlib.Path = STATIC_TEMPLATE,
) -> bytes:
    source, built = args.source or NOT_STATED, build_stamp.naive()
    ref_path = data_path or getattr(args, "data", None)
    extracted = build_stamp.from_mtime(ref_path, "%Y-%m-%d %H:%M", aware=False) if ref_path and pathlib.Path(ref_path).exists() else built
    feedback = tun_page.make_feedback(args, title=args.title, built=built, source=source)
    notes = list(footer_notes) if footer_notes is not None else [t[k] for k in ("footer_a", "footer_b", "footer_c") if k in t and t[k]]
    token_css = tun_page.load_token_css(auto_dark=True)
    skeleton = tun_brand.prepare(template_path.read_text(encoding="utf-8"), args)
    page = tun_core.fill_template(skeleton, {
        "HTML_LANG": html.escape(t.get("html_lang", args.lang)), "TOKEN_CSS": token_css,
        "TITLE": html.escape(args.title), "SUBTITLE": html.escape(subtitle), "SOURCE_DESCRIPTION": html.escape(source),
        "EXTRACT_TIMESTAMP": html.escape(extracted), "BUILD_TIMESTAMP": html.escape(built),
        "REQUESTED_BY": html.escape(args.requested_by or NOT_STATED), "RECORDS_LINE": html.escape(records_line),
        "PROVENANCE_EXTRA": provenance_extra, "MAX_WIDTH": max_width, "SVG_MIN_WIDTH": svg_min_width,
        "SHAPE_CSS": shape_css, "DARK_CSS": dark_css, "PRINT_CSS": print_css, "MAIN_HTML": main_html,
        "FOOTER_NOTES": "\n".join(f"  <p>{html.escape(line)}</p>" for line in notes),
        "SOURCE_LINE": html.escape(source_line), "FOOTER_BUILT": html.escape(t.get("footer_built", "Bygget" if args.lang == "nb" else "Built")),
        "FEEDBACK_BLOCK": feedback,
    })
    encoded = page.encode("utf-8")
    tun_page.write_page(args.out, encoded, max_bytes=MAX_BYTES,
                        max_bytes_msg=f"the file is {len(encoded) / 1048576:.1f} MB, over the 40 MB ceiling")
    return encoded
