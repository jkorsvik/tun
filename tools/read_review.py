#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""read_review.py — read a "TUN-REVIEW 1" block back, and find the rows it is about."""
from __future__ import annotations

import argparse, json, pathlib, re, sys

FORMAT = "TUN-REVIEW 1"
HEADER_KEYS = ("artefact", "file", "built", "rows", "source", "keys", "measure")
BLOCK_KEYS = ("row", "status", "value", "cells", "comment")
QUOTE, FIELD = re.compile(r"^[ \t]*(?:>+[ \t]?)+"), re.compile(r"^([a-z]+):[ \t]?(.*)$")


def _json_after(text: str, needle: str):
    at = text.find(needle)
    if at < 0: return None
    i, n = at + len(needle), len(text)
    while i < n and text[i] not in "[{":
        if not text[i].isspace(): return None
        i += 1
    if i >= n: return None
    try:
        return json.JSONDecoder().raw_decode(text, i)[0]
    except ValueError:
        return None


def artefact(path: pathlib.Path) -> dict:
    page = path.read_text("utf-8")
    data, meta, config = _json_after(page, "window.DASHBOARD_DATA="), _json_after(page, "window.DASHBOARD_META="), _json_after(page, "var C = ")
    if data is None:
        rows, rmeta = _json_after(page, "const ROWS = "), _json_after(page, "const META = ")
        if isinstance(rows, list) and isinstance(rmeta, dict):
            names = rmeta.get("columns") or []
            data = [dict(zip(names, r)) for r in rows] if rows and isinstance(rows[0], list) else rows
            meta = {"rows": rmeta.get("rows", len(data)), "columns": names, "source": "", "generated": ""}
    if data is None and isinstance(comp := _json_after(page, "window.COMPARISON_DATA = "), dict) and isinstance(comp.get("rows"), list):
        nmap = {"k": "key", "b": "before", "a": "after", "d": "delta", "pct": "pct", "s": "status"}
        data = [{nmap.get(k, k): v for k, v in r.items()} for r in comp["rows"] if isinstance(r, dict)]
        m = comp.get("meta") or {}
        meta = {"rows": len(data), "source": m.get("source", ""), "generated": m.get("generated", "")}
    if data is None and (sidecar := path.parent / "data.js").exists():
        stxt = sidecar.read_text("utf-8")
        data, meta = _json_after(stxt, "window.DASHBOARD_DATA="), meta or _json_after(stxt, "window.DASHBOARD_META=")
    return {"data": data or [], "meta": meta or {}, "config": config or {}, "page": page, "page_name": path.name}


def _display(v, lang: str = "nb") -> str:
    if isinstance(v, bool): return str(v)
    if isinstance(v, (int, float)): return f"{int(round(v)):,}".replace(",", " ") if lang == "nb" else f"{int(round(v)):,}"
    return "" if v is None else str(v)


def _norm(text: str) -> str:
    return " ".join((text or "").replace("\u00a0", " ").replace("\u202f", " ").replace("\u2212", "-").split())


def _number(text: str):
    t = (text or "").replace("\u00a0", " ").replace("\u202f", " ").replace("\u2212", "-").strip().replace(" ", "").lstrip("+")
    if not t: return None
    if re.fullmatch(r"-?\d+", t): return int(t)
    if re.fullmatch(r"-?\d+\.\d+", t2 := t.replace(",", ".")):
        try: return float(t2)
        except ValueError: return None
    return None


def parse_payload(text: str) -> tuple[dict, list[dict], list[str]]:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    start = next((i for i, ln in enumerate(lines) if QUOTE.sub("", ln).strip() == FORMAT), None)
    if start is None: raise ValueError(f"no '{FORMAT}' line in the input")
    warnings, identity, blocks, block, field = [], {}, [], None, None
    for raw in lines[start + 1:]:
        s = QUOTE.sub("", raw).strip()
        if not s: field = None; continue
        if s == "--": block, field = {}, None; blocks.append(block); continue
        m = FIELD.match(s)
        key = m.group(1) if m else ""
        if m and key in HEADER_KEYS and block is None: identity[key], field = m.group(2).strip(), None
        elif m and key in BLOCK_KEYS:
            if block is None: block = {}; blocks.append(block)
            block[key], field = m.group(2).strip(), key
        elif block is not None and field: block[field] = f"{block.get(field, '')} {s}".strip()
        else: warnings.append(f"ignored{'' if block is None else ' (after a blank line)'}: {s[:80]}")
    if not blocks: warnings.append("the block carries no comments")
    for n, b in enumerate(blocks, 1):
        if not b.get("row"): warnings.append(f"comment {n} has no 'row:' line, so it cannot be placed")
        if not b.get("comment"): warnings.append(f"comment {n} has no text")
    return identity, blocks, warnings


def resolve(block: dict, keys: list[str], data: list[dict]) -> tuple[list[dict], str]:
    vals = [_norm(v) for v in (block.get("row") or "").split("|")]
    if not keys: return [], "the block names no key columns"
    if len(vals) != len(keys): return [], f"the block names {len(keys)} column(s) ({', '.join(keys)}) but the row line has {len(vals)} value(s)"
    if miss := [k for k in keys if not any(k in r for r in data)]: return [], f"this file has no column {', '.join(miss)}"
    hits = [r for r in data if any([_norm(_display(r.get(k), lg)) for k in keys] == vals for lg in ("nb", "en"))]
    return hits, "" if hits else "no row in this file has that combination"


def report(path: pathlib.Path, payload_text: str) -> tuple[str, int]:
    art = artefact(path)
    try: identity, blocks, warnings = parse_payload(payload_text)
    except ValueError as exc: return f"# Review of {path.name}\n\nCould not read the block: {exc}\n", 2
    data, cfg = art["data"], art["config"] or {}
    keys = [k.strip() for k in (identity.get("keys") or ", ".join(cfg.get("keys") or [])).split(",") if k.strip()]
    f_built = cfg.get("built") or (art["meta"] or {}).get("generated") or ""
    f_rows = cfg.get("rows") or (art["meta"] or {}).get("rows") or len(data)
    out = [f"# Review of {identity.get('artefact') or path.name}", ""]
    mis = []
    if (sb := identity.get("built", "")) and f_built and sb != f_built: mis.append(f"written against **{sb}**; this file built **{f_built}**")
    if (sr := identity.get("rows", "")) and str(f_rows) and sr.strip() != str(f_rows): mis.append(f"comments saw **{sr}** rows; this file has **{f_rows}**")
    if (sn := identity.get("file", "")) and sn != path.name: mis.append(f"comments name `{sn}`; this is `{path.name}`")
    out.append(f"**{len(blocks)} comment(s)**" + (f" on `{path.name}`" if path.name else "") + (f", built {f_built}" if f_built else "") + ".")
    if mis:
        out += ["", "> **This is not the same build the reader looked at.**", *[f"> - {m}" for m in mis], ""]
    out += ["", "| # | row | comment | the file says | check |", "|---|---|---|---|---|"]

    measure, moved, missing = identity.get("measure") or cfg.get("measure") or "", 0, 0
    same_val = lambda a, b: (round(na) == round(nb)) if ((na := _number(a)) is not None and (nb := _number(b)) is not None) else (_norm(a) == _norm(b))
    for n, b in enumerate(blocks, 1):
        hits, why = resolve(b, keys, data)
        coord, comment = (b.get("row") or "(no row)").replace("|", "/"), (b.get("comment") or "").replace("|", "/").replace("\n", " ")
        if not hits:
            missing += 1; out.append(f"| {n} | {coord} | {comment} | (none) | **not found**: {why} |"); continue
        note = ""
        if len(hits) > 1:
            sc = {k.strip(): v.strip() for p in (b.get("cells", "") or "").split("; ") for k, sep, v in [p.partition("=")] if sep and k.strip()}
            if sc and (nar := [r for r in hits if all(same_val(_display(r.get(k), "nb"), v) for k, v in sc.items() if k in r)]):
                hits, note = nar, f"; narrowed by the figures to {len(nar)}"
            if len(hits) > 1: note += f"; {len(hits)} rows share that key, first shown"
        row = hits[0]
        nums = ", ".join(f"{k}={_display(v, 'nb')}" for k, v in row.items() if isinstance(v, (int, float)) and not isinstance(v, bool))
        now = _display(row.get(measure), "nb") if measure else (nums if len(nums) <= 160 else nums[:157] + "...")
        if b.get("status") and not now: now = f"({b['status']})"
        said = b.get("value", "")
        if said and _number(said) is not None and _number(now) is not None:
            same = round(_number(said)) == round(_number(now))
            check = "same" if same else f"**block says {said}**"; moved += not same
        elif said and said != now:
            check = f"**block says {said}**"; moved += 1
        else:
            check = "same"
        st_suffix = f" ({b['status']})" if b.get("status") else ""
        out.append(f"| {n} | {coord} | {comment} | {now or '(none)'} | {check}{note}{st_suffix} |")

    out += ["", "---", "", f"- rows the file no longer holds: **{missing}**", f"- figures in the block that differ from the file: **{moved}**"]
    if warnings: out += [f"- notes from the block: {len(warnings)}", *[f"  - {w}" for w in warnings]]
    return "\n".join(out) + "\n", 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("artefact", type=pathlib.Path); ap.add_argument("payload", nargs="?", default="-")
    ap.add_argument("--out", type=pathlib.Path, default=None)
    args = ap.parse_args(argv)
    if not args.artefact.exists(): raise SystemExit(f"read_review: no such file: {args.artefact}")
    text = sys.stdin.read() if args.payload == "-" else pathlib.Path(args.payload).read_text("utf-8")
    body, code = report(args.artefact, text)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True); args.out.write_text(body, "utf-8")
        print(f"wrote {args.out}")
    else:
        sys.stdout.write(body)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
