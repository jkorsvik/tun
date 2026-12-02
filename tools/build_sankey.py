#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build a standalone Sankey: where the volume went between stages, and that it balances."""
from __future__ import annotations

import html
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import i18n  # noqa: E402
import static_page  # noqa: E402
import tun_core  # noqa: E402
from static_page import decimals_of, fmt  # noqa: E402
from tun_core import NOT_STATED, die  # noqa: E402

TEMPLATE = ROOT / "templates" / "static-page.html"
STRINGS = "sankey"
MAX_NODES, MAX_EDGES, MAX_LABEL, TOL = 40, 90, 26, 1e-6
W, NODE_W, PAD_T, PAD_B, GAP_MIN, SIDE = 860, 16, 52, 44, 10, 6

SHAPE_CSS = """.sk-flow{fill:var(--brand);fill-opacity:.42}
.sk-flow:hover{fill-opacity:.62}
.sk-node{fill:var(--brand-dark)}
.sk-label{fill:var(--ink);font-size:14px;paint-order:stroke;stroke:var(--panel);stroke-width:4px;stroke-linejoin:round}
.sk-stage{fill:var(--muted);font-size:14px}
table{margin-bottom:1.5rem}"""
DARK_CSS = "  :root:not([data-theme]) .sk-node{fill:var(--ink)}"


def load(path: pathlib.Path, src_col: str, dst_col: str, value_col: str) -> tuple[list[dict], list[str]]:
    rows, _ = static_page.load_rows(path, ((src_col, "--from"), (dst_col, "--to"), (value_col, "--value")))
    if not tun_core.is_numeric_column(rows, value_col):
        die(f"--value names {value_col!r}, and that column is not numeric in every row.")
    edges: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for i, row in enumerate(rows, 2):
        src = str(row.get(src_col) or "").strip()
        dst = str(row.get(dst_col) or "").strip()
        if not src or not dst:
            continue
        if src == dst:
            die(f"{path.name}:{i}: {src!r} flows to itself.")
        value = tun_core.to_number(row.get(value_col))
        if value is None:
            die(f"{path.name}:{i}: the flow {src!r} to {dst!r} has no number.")
        if float(value) <= 0:
            die(f"{path.name}:{i}: the flow {src!r} to {dst!r} is {value}. A Sankey needs positive flows.")
        if (src, dst) in seen:
            die(f"{path.name}: the flow {src!r} to {dst!r} appears twice.")
        seen.add((src, dst))
        for label in (src, dst):
            if len(label) > MAX_LABEL:
                die(f"{path.name}:{i}: node {label!r} is {len(label)} characters, past {MAX_LABEL}.")
        edges.append({"src": src, "dst": dst, "value": float(value)})
    if not edges:
        die(f"no row in {path.name} has both ends of a flow and a number.")
    nodes = sorted({e["src"] for e in edges} | {e["dst"] for e in edges})
    if len(nodes) > MAX_NODES:
        die(f"{len(nodes)} nodes is past the {MAX_NODES}-node ceiling.")
    if len(edges) > MAX_EDGES:
        die(f"{len(edges)} flows is past the {MAX_EDGES}-flow ceiling.")
    return edges, nodes


def layers_of(nodes: list[str], edges: list[dict]) -> dict[str, int]:
    incoming: dict[str, list[str]] = {n: [] for n in nodes}
    for e in edges:
        incoming[e["dst"]].append(e["src"])
    layer: dict[str, int] = {}

    def depth(node: str, trail: tuple[str, ...]) -> int:
        if node in layer:
            return layer[node]
        if node in trail:
            die(f"the flows contain a cycle: {' → '.join(trail[trail.index(node):] + (node,))}.")
        layer[node] = 0 if not incoming[node] else 1 + max(depth(p, trail + (node,)) for p in incoming[node])
        return layer[node]

    for n in nodes:
        depth(n, ())
    return layer


def main(argv: list[str] | None = None) -> int:
    ap = static_page.parser(__doc__)
    ap.add_argument("--from", dest="src", required=True)
    ap.add_argument("--to", dest="dst", required=True)
    ap.add_argument("--value", required=True)
    args = ap.parse_args(argv)
    t = i18n.load(STRINGS, args.lang)
    lang = args.lang

    edges, nodes = load(args.data, args.src, args.dst, args.value)
    layer = layers_of(nodes, edges)
    inflow = {n: 0.0 for n in nodes}
    outflow = {n: 0.0 for n in nodes}
    for e in edges:
        outflow[e["src"]] += e["value"]
        inflow[e["dst"]] += e["value"]

    unbalanced = [(n, inflow[n], outflow[n]) for n in nodes
                  if inflow[n] > TOL and outflow[n] > TOL and abs(inflow[n] - outflow[n]) > TOL]
    if unbalanced:
        listed = "; ".join(f"{n} ({fmt(i, 'nb', 0)} in, {fmt(o, 'nb', 0)} out)" for n, i, o in unbalanced[:4])
        die(f"{len(unbalanced)} node(s) do not balance: {listed}.")

    sources = [n for n in nodes if inflow[n] <= TOL]
    sinks = [n for n in nodes if outflow[n] <= TOL]
    total = sum(outflow[n] for n in sources)

    columns: dict[int, list[str]] = {}
    for n in nodes:
        columns.setdefault(layer[n], []).append(n)
    width_stage = max(columns) + 1
    tallest = max(sum(outflow[n] or inflow[n] for n in members) for members in columns.values())
    plot_h = 460
    scale = (plot_h - GAP_MIN * (max(len(m) for m in columns.values()) - 1)) / tallest

    positions: dict[str, dict] = {}
    step = (W - 2 * SIDE - NODE_W) / max(1, width_stage - 1)
    for stage in sorted(columns):
        members = sorted(columns[stage], key=lambda n: (-(outflow[n] or inflow[n]), n))
        gaps = (plot_h - sum((outflow[n] or inflow[n]) * scale for n in members)) / (len(members) + 1)
        y = PAD_T + gaps
        for n in members:
            h = max(2.0, (outflow[n] or inflow[n]) * scale)
            positions[n] = {"x": SIDE + stage * step, "y": y, "h": h}
            y += h + gaps

    height = PAD_T + plot_h + PAD_B
    svg = [
        f'<svg viewBox="0 0 {W} {height}" role="img" aria-labelledby="sk-t sk-d">',
        f'<title id="sk-t">{html.escape(t["svg_title"])}</title>',
        f'<desc id="sk-d">{html.escape(i18n.fill(t["svg_desc"], nodes=len(nodes), edges=len(edges), value=args.value, total=fmt(total, lang, decimals_of([total]))))}</desc>',
    ]
    out_used, in_used = {n: 0.0 for n in nodes}, {n: 0.0 for n in nodes}
    for edge in sorted(edges, key=lambda e: (layer[e["src"]], positions[e["src"]]["y"], positions[e["dst"]]["y"])):
        s, d = positions[edge["src"]], positions[edge["dst"]]
        thickness = max(1.0, edge["value"] * scale)
        y0 = s["y"] + out_used[edge["src"]]
        y1 = d["y"] + in_used[edge["dst"]]
        out_used[edge["src"]] += thickness
        in_used[edge["dst"]] += thickness
        x0, x1 = s["x"] + NODE_W, d["x"]
        mid = (x0 + x1) / 2
        d_attr = (f"M{x0:.2f},{y0:.2f} C{mid:.2f},{y0:.2f} {mid:.2f},{y1:.2f} {x1:.2f},{y1:.2f} "
                  f"L{x1:.2f},{y1 + thickness:.2f} C{mid:.2f},{y1 + thickness:.2f} "
                  f"{mid:.2f},{y0 + thickness:.2f} {x0:.2f},{y0 + thickness:.2f} Z")
        svg.append(
            f'<path class="sk-flow" data-src="{html.escape(edge["src"])}" data-dst="{html.escape(edge["dst"])}" '
            f'data-value="{edge["value"]:g}" data-y0="{y0:.2f}" data-y1="{y1:.2f}" data-thick="{thickness:.2f}" d="{d_attr}">'
            f'<title>{html.escape(edge["src"])} → {html.escape(edge["dst"])}: '
            f'{html.escape(fmt(edge["value"], lang, decimals_of([edge["value"]])))}</title></path>'
        )
    for n in nodes:
        p = positions[n]
        svg.append(f'<rect class="sk-node" data-node="{html.escape(n)}" x="{p["x"]:.2f}" y="{p["y"]:.2f}" width="{NODE_W}" height="{p["h"]:.2f}" rx="2"/>')
        lx, anchor = (p["x"] - 8, "end") if layer[n] > 0 else (p["x"] + NODE_W + 8, "start")
        svg.append(f'<text class="sk-label" x="{lx:.2f}" y="{p["y"] + p["h"] / 2 + 5:.2f}" text-anchor="{anchor}">{html.escape(n)}</text>')
    for stage in sorted(columns):
        x = min(SIDE + stage * step + NODE_W / 2, W - 34)
        anchor, x = ("start", 2.0) if x <= 40 else (("end", x) if x >= W - 36 else ("middle", x))
        svg.append(f'<text class="sk-stage" x="{x:.2f}" y="{PAD_T - 18}" text-anchor="{anchor}">{html.escape(i18n.fill(t["stage_label"], n=stage + 1))}</text>')
    svg.append("</svg>")

    dec = decimals_of([e["value"] for e in edges] + [total])
    biggest = max(edges, key=lambda e: e["value"])
    summary = " ".join([
        i18n.fill(t["summary_line"], nodes=len(nodes), edges=len(edges), start=len(sources), end=len(sinks), total=fmt(total, lang, dec)),
        i18n.fill(t["summary_biggest"], src=biggest["src"], dst=biggest["dst"], value=fmt(biggest["value"], lang, dec)),
        t["summary_balanced"],
    ])
    notes = "".join(f"<li>{html.escape(t[k])}</li>" for k in ("note_balance", "note_scale", "note_layers", "note_positive", "note_table"))
    flow_rows = [
        f"<tr><td>{html.escape(e['src'])}</td><td>{html.escape(e['dst'])}</td>"
        f'<td class="num">{html.escape(fmt(e["value"], lang, dec))}</td>'
        f'<td class="num">{html.escape(fmt(e["value"] / total * 100 if total else 0.0, lang, 1))}</td></tr>'
        for e in sorted(edges, key=lambda e: (-e["value"], e["src"], e["dst"]))
    ]
    node_rows = [
        f"<tr><td>{html.escape(n)}</td><td class=\"num\">{layer[n] + 1}</td>"
        f'<td class="num">{html.escape(fmt(inflow[n], lang, dec))}</td>'
        f'<td class="num">{html.escape(fmt(outflow[n], lang, dec))}</td></tr>'
        for n in sorted(nodes, key=lambda n: (layer[n], -outflow[n], n))
    ]
    main_html = "\n".join([
        static_page.figure_block("\n".join(svg), t["caption"]),
        f'  <p class="summary">{html.escape(summary)}</p>',
        f'  <ul class="notes">{notes}</ul>',
        static_page.table_section(
            t["head_flows"],
            [(t["col_src"], False), (t["col_dst"], False), (t["col_value"], True), (t["col_share"], True)],
            flow_rows, caption=t["flow_caption"], table_id="fl-h",
        ),
        static_page.table_section(
            t["head_nodes"],
            [(t["col_node"], False), (t["col_stage"], True), (t["col_in"], True), (t["col_out"], True)],
            node_rows, caption=t["node_caption"], table_id="nd-h",
        ),
    ])
    data = static_page.finish_page(
        args, t,
        subtitle=i18n.fill(t["sub_line"], nodes=len(nodes), edges=len(edges), total=fmt(total, lang, dec)),
        records_line=f"{len(edges)} flows between nodes",
        source_line=i18n.fill(t["source_line"], name=args.source or NOT_STATED, rows=len(edges)),
        main_html=main_html,
        shape_css=SHAPE_CSS,
        dark_css=DARK_CSS,
        svg_min_width="53.75rem",
        max_width="60rem",
        template_path=TEMPLATE,
    )
    print(f"wrote {args.out} ({len(data) / 1024:.1f} KB, {len(nodes)} nodes, {len(edges)} flows)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
