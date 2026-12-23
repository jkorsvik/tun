#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""build_cube_dashboard.py — build a single-file dashboard backed by a dense OLAP cube.

Stdlib only. Read docs/07-portable-cube.md before changing the binary encoding —
templates/cube-dashboard.html must agree byte for byte.
"""
from __future__ import annotations

import argparse, array, base64, datetime as dt, html, pathlib, struct, sys, zlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import build_stamp, feedback_link, i18n, tun_brand, tun_core, tun_page  # noqa: E402
from tun_core import NOT_STATED, as_script_json, die, number_or_zero  # noqa: E402

TEMPLATE = pathlib.Path(__file__).resolve().parents[1] / "templates" / "cube-dashboard.html"
STRINGS, MAX_CELLS_DEFAULT, INT32_MAX = "cube-dashboard", 2_000_000, 2_147_483_647
TIME_GRAINS = ("month", "quarter", "year", "day", "week")
GZIP_HEADER = bytes((0x1F, 0x8B, 8, 0, 0, 0, 0, 0, 2, 0xFF))
to_number = number_or_zero
_BUCKET_MEMO: dict[tuple, str] = {}
_DATE_FMTS = ("%Y-%m-%d", "%d.%m.%Y", "%Y/%m/%d", "%d/%m/%Y", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S")


def bucket_time(raw, grain: str, unknown_label: str = "(ukjent)") -> str:
    """Normalise a date-ish value to a sortable bucket label (memoised)."""
    key = (raw, grain, unknown_label)
    if key in _BUCKET_MEMO:
        return _BUCKET_MEMO[key]
    s = str(raw or "").strip()
    if not s:
        out = unknown_label
    else:
        d = None
        for fmt in _DATE_FMTS:
            try:
                d = dt.datetime.strptime(s[:len(fmt) + 2].rstrip("Z"), fmt)
                break
            except ValueError:
                pass
        if d is None:
            out = s[:10]
        elif grain == "year":
            out = f"{d.year}"
        elif grain == "quarter":
            out = f"{d.year}-Q{(d.month - 1) // 3 + 1}"
        elif grain == "week":
            iso = d.isocalendar()
            out = f"{iso[0]}-W{iso[1]:02d}"
        else:
            out = d.strftime("%Y-%m-%d" if grain == "day" else "%Y-%m")
    _BUCKET_MEMO[key] = out
    return out


class Measure:
    def __init__(self, spec: str):
        parts = spec.split(":")
        self.field = parts[0].strip()
        self.agg = parts[1].strip().lower() if len(parts) > 1 else "sum"
        self.unit = parts[2].strip() if len(parts) > 2 else ""
        if self.agg not in ("sum", "count"):
            die(f"measure {spec!r}: only sum and count are additive over a cube (avg is derived in the browser as sum/count)")
        if not self.field:
            die(f"measure {spec!r}: missing field name")
        self.scale, self.dtype = 1, "i"


def build_cube_table(header: list[str], raw_rows: list[list], dim_fields: list[str],
                     time_field: str | None, grain: str, measures: list[Measure], max_cells: int,
                     lang: str = "nb"):
    dims = list(dim_fields) + ([time_field] if time_field else [])
    if not dims:
        die("need at least one --dims entry or a --time field")
    empty_label = "(empty)" if lang == "en" else "(tom)"
    unknown_label = "(unknown)" if lang == "en" else "(ukjent)"
    col_ix = {name: i for i, name in enumerate(header)}
    dim_ix = [col_ix[d] for d in dims]
    time_pos, n_meas = (len(dim_fields) if time_field else -1), len(measures)
    sum_ix = [(m_i, col_ix[m.field]) for m_i, m in enumerate(measures) if m.agg == "sum"]
    count_ix = [m_i for m_i, m in enumerate(measures) if m.agg == "count"]

    raw_groups: dict[tuple, list] = {}
    get_group, num_parse, parse_strict = raw_groups.get, to_number, tun_core.to_number
    skipped_rows = 0
    for r in raw_rows:
        n_r = len(r)
        coord = tuple(r[ix] if ix < n_r else "" for ix in dim_ix)
        slot = get_group(coord)
        if slot is None:
            slot = raw_groups[coord] = [0, *[0.0] * n_meas]
        slot[0] += 1
        for m_i in count_ix:
            slot[m_i + 1] += 1.0
        row_bad = False
        for m_i, c_i in sum_ix:
            v = r[c_i] if c_i < n_r else ""
            if type(v) is str and v and "," not in v and " " not in v and "\u00a0" not in v and not v.endswith("%"):
                try:
                    slot[m_i + 1] += float(v)
                    continue
                except ValueError:
                    pass
            if v is not None and not (type(v) is str and not v.strip()) and parse_strict(v) is None:
                row_bad = True
            slot[m_i + 1] += num_parse(v)
        if row_bad:
            skipped_rows += 1

    norm_groups: list[tuple[tuple[str, ...], list]] = []
    seen: list[set[str]] = [set() for _ in dims]
    for coord, slot in raw_groups.items():
        norm = tuple(
            bucket_time(v, grain, unknown_label) if k == time_pos
            else (empty_label if (v is None or v == "") else str(v))
            for k, v in enumerate(coord)
        )
        for k, val in enumerate(norm):
            seen[k].add(val)
        norm_groups.append((norm, slot))

    labels = {d: sorted(seen[k]) for k, d in enumerate(dims)}
    shape = [len(labels[d]) for d in dims]
    n_cells = 1
    for s in shape:
        n_cells *= s
    if n_cells > max_cells:
        worst = max(zip(shape, dims))
        die(f"cube would be {n_cells:,} cells (limit {max_cells:,}). Largest dimension is {worst[1]!r} "
            f"with {worst[0]} values. Drop a dimension, or coarsen it (e.g. --time-grain quarter).")

    strides = [1] * len(shape)
    for i in range(len(shape) - 2, -1, -1):
        strides[i] = strides[i + 1] * shape[i + 1]
    index = [{v: i for i, v in enumerate(labels[d])} for d in dims]
    acc, cnt = [[0.0] * n_cells for _ in measures], array.array("I", bytes(4 * n_cells))
    for norm, slot in norm_groups:
        pos = sum(index[k][norm[k]] * strides[k] for k in range(len(dims)))
        cnt[pos] += slot[0]
        for m_i in range(n_meas):
            acc[m_i][pos] += slot[m_i + 1]

    payload = bytearray()
    for m, meas in enumerate(measures):
        vals = acc[m]
        peak = max((abs(v) for v in vals), default=0.0)
        chosen = None
        for scale in (1, 10, 100):
            if peak * scale > INT32_MAX:
                break
            scaled = [v * scale for v in vals]
            if all(abs(v - round(v)) < 1e-6 for v in scaled):
                chosen = (scale, array.array("i", (int(round(v)) for v in scaled)))
                break
        if chosen is None:
            meas.dtype, meas.scale = "d", 1
            payload += array.array("d", vals).tobytes()
        else:
            meas.scale, buf = chosen
            meas.dtype = "i"
            payload += buf.tobytes()
    payload += cnt.tobytes()

    density = sum(1 for c in cnt if c) / n_cells if n_cells else 0
    return {
        "dims": dims, "shape": shape, "labels": labels, "n": n_cells,
        "measures": [{"field": m.field, "agg": m.agg, "unit": m.unit, "scale": m.scale, "dtype": m.dtype} for m in measures],
        "time_dim": time_field or None, "source_rows": len(raw_rows), "skipped_rows": skipped_rows,
        "density": round(density, 4), "raw_bytes": len(payload),
    }, bytes(payload)


def build_cube(rows, dim_fields, time_field, grain, measures, max_cells, lang: str = "nb"):
    hdr = list(rows[0].keys()) if rows else []
    return build_cube_table(hdr, [[r.get(c, "") for c in hdr] for r in rows], dim_fields, time_field, grain, measures, max_cells, lang=lang)


def deterministic_gzip(data: bytes) -> bytes:
    """One gzip member: fixed header, raw deflate at level 9, CRC32 and size."""
    deflate = zlib.compressobj(9, zlib.DEFLATED, -zlib.MAX_WBITS)
    return GZIP_HEADER + deflate.compress(data) + deflate.flush() + struct.pack("<II", zlib.crc32(data), len(data) & 0xFFFFFFFF)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True, type=pathlib.Path)
    ap.add_argument("--out", required=True, type=pathlib.Path)
    ap.add_argument("--title", default="Dashboard")
    ap.add_argument("--dims", "--dimension", dest="dims", default="", help="comma-separated filterable dimension columns")
    ap.add_argument("--time", default="", help="date column, becomes the trend axis")
    ap.add_argument("--time-grain", default="month", choices=TIME_GRAINS)
    ap.add_argument("--measures", "--measure", dest="measures", default="", help="field:agg[:unit], comma-separated. agg = sum|count")
    ap.add_argument("--max-cells", type=int, default=MAX_CELLS_DEFAULT)
    ap.add_argument("--requested-by", default="", help='a role, e.g. "Salgsavdelingen". Not a person\'s name.')
    ap.add_argument("--source", default="", help="human description of where the data came from")
    ap.add_argument("--feedback-to", default="", metavar="ADDRESS_OR_ISSUE_URL", help=feedback_link.FLAG_HELP)
    i18n.add_lang_argument(ap); tun_brand.add_arguments(ap)
    args = ap.parse_args(argv)
    t = i18n.load(STRINGS, args.lang)
    if not args.data.exists():
        die(f"{args.data} not found")
    if not TEMPLATE.exists():
        die(f"template missing: {TEMPLATE}")

    header, raw_rows = tun_core.read_table(args.data)
    if not raw_rows:
        die(f"{args.data.name} has no rows")
    dim_fields = [d.strip() for d in args.dims.split(",") if d.strip()]
    measures = [Measure(s) for s in args.measures.split(",") if s.strip()] or [Measure("rader:count")]
    have = set(header)
    for f in dim_fields + ([args.time] if args.time else []):
        if f not in have:
            die(f"column {f!r} not in {args.data.name}. Available: {', '.join(sorted(have))}")
    for m in measures:
        if m.agg == "sum" and m.field not in have:
            die(f"measure column {m.field!r} not in {args.data.name}")

    meta, payload = build_cube_table(header, raw_rows, dim_fields, args.time or None, args.time_grain, measures, args.max_cells, lang=args.lang)
    gz = deterministic_gzip(payload)
    b64 = base64.b64encode(gz).decode("ascii")
    meta.update(title=args.title, built=build_stamp.naive(), requested_by=args.requested_by, source=args.source or args.data.name)
    source = i18n.fill(t["source_line"], name=args.source or args.data.name, rows=f"{meta['source_rows']:,}", cells=f"{meta['n']:,}", dims=", ".join(meta["dims"]))
    feedback = tun_page.make_feedback(args, title=args.title, built=meta["built"], source=source)

    grouped = lambda n: i18n.group_int(n, args.lang)
    nojs_facts = "".join(f"<div><dt>{html.escape(lbl)}</dt><dd>{val}</dd></div>" for lbl, val in (
        (t["rows_word"], grouped(meta["source_rows"])), (t["cells"], grouped(meta["n"])),
        (t["nojs_dims"], grouped(len(meta["dims"]))), (t["nojs_density"], f"{meta['density'] * 100:.0f}%")))
    nojs_dims = "".join(f"<li>{html.escape(d)}</li>" for d in meta["dims"])

    skeleton, token_css = tun_page.prepare_template(TEMPLATE, args, t)
    page = tun_core.fill_template(skeleton, {
        "{{TOKEN_CSS}}": token_css, "{{META}}": as_script_json(meta), "{{DATA}}": b64,
        "{{NOJS_FACTS}}": nojs_facts, "{{NOJS_DIMS}}": nojs_dims, "{{TITLE}}": html.escape(args.title),
        "{{SOURCE_DESCRIPTION}}": html.escape(source), "{{BUILD_TIMESTAMP}}": meta["built"],
        "{{REQUESTED_BY}}": html.escape(args.requested_by or NOT_STATED), "{{FEEDBACK_BLOCK}}": feedback,
    })
    tun_page.write_page(args.out, page)

    mb = args.out.stat().st_size / 1e6
    print(f"source rows   : {meta['source_rows']:,}" + (f"  ({meta['skipped_rows']:,} skipped)" if meta["skipped_rows"] else ""))
    print(f"cube cells    : {meta['n']:,}  ({meta['density'] * 100:.0f}% populated)\ncube raw      : {meta['raw_bytes'] / 1e6:.2f} MB")
    print(f"gzip          : {len(gz) / 1e6:.2f} MB\nbase64 inlined: {len(b64) / 1e6:.2f} MB\n{args.out.name:14}: {mb:.2f} MB")
    if meta["source_rows"]:
        ratio = meta["source_rows"] / max(1, meta["n"])
        if ratio >= 2:
            print(f"reduction     : {ratio:.0f}x fewer cells than source rows")
        else:
            print(f"reduction     : none — {meta['n']:,} cells for {meta['source_rows']:,} rows")
            print(f"\nwarning: the cube is not smaller than the data ({meta['density'] * 100:.0f}% of cells populated). "
                  f"Drop a dimension / coarsen --time-grain, or use tools/build_dashboard.py.", file=sys.stderr)
    print(f"\nverify it renders before sharing:\n  python3 tools/verify_dashboard.py {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
