#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Sankey: flows that balance, one scale, ribbons that tile nodes, refusals, layout, mutations."""
from __future__ import annotations

import csv
import pathlib
import re
import tempfile

from _harness import ROOT, Suite, call_builder, call_mutated, check_en_clean, num, table_rows

EXAMPLE = ROOT / "examples" / "53-sankey"
DATA = EXAMPLE / "kanaler.csv"
PAGE = EXAMPLE / "kanaler.html"

NODE = re.compile(r'<rect class="sk-node" data-node="([^"]*)" x="([-\d.]+)" y="([-\d.]+)" width="[-\d.]+" height="([-\d.]+)"')
FLOW = re.compile(r'<path class="sk-flow" data-src="([^"]*)" data-dst="([^"]*)" data-value="([\d.]+)" data-y0="([\d.]+)" data-y1="([\d.]+)" data-thick="([\d.]+)" d="([^"]*)"')


def build_args(data: pathlib.Path, out: pathlib.Path, *extra: str, lang: str = "nb") -> list[str]:
    return ["--data", str(data), "--from", "Kanal", "--to", "Utfall", "--value", "Antall",
            "--title", "Hvor ble henvendelsene av", "--source", "Syntetisk eksempeldata (kanaler.csv)",
            "--requested-by", "Kundesenteret", "--lang", lang, "--out", str(out), *extra]


def main() -> int:
    s = Suite()
    with DATA.open(newline="", encoding="utf-8-sig") as fh:
        edges = [{"src": r["Kanal"], "dst": r["Utfall"], "value": float(r["Antall"])}
                 for r in csv.DictReader(fh, delimiter=";")]
    nodes = sorted({e["src"] for e in edges} | {e["dst"] for e in edges})
    inflow, outflow = {n: 0.0 for n in nodes}, {n: 0.0 for n in nodes}
    incoming = {n: [] for n in nodes}
    for e in edges:
        outflow[e["src"]] += e["value"]
        inflow[e["dst"]] += e["value"]
        incoming[e["dst"]].append(e["src"])
    layer: dict[str, int] = {}
    walk = lambda n: layer[n] if n in layer else layer.setdefault(n, 0 if not incoming[n] else 1 + max(walk(p) for p in incoming[n]))
    for n in nodes:
        walk(n)

    with tempfile.TemporaryDirectory() as raw:
        work = pathlib.Path(raw)
        out = work / "s.html"
        done = call_builder("build_sankey", build_args(DATA, out))
        s.chk(done.returncode == 0, "the builder exits 0", done.stderr[-200:])
        page = out.read_text(encoding="utf-8")

        bars = {name: (float(x), float(y), float(h)) for name, x, y, h in NODE.findall(page)}
        flows = [{"src": sc, "dst": ds, "value": float(v), "y0": float(y0), "y1": float(y1), "thick": float(t), "d": d}
                 for sc, ds, v, y0, y1, t, d in FLOW.findall(page)]
        s.eq("one bar per node", sorted(bars), nodes)
        s.eq("one ribbon per flow", len(flows), len(edges))

        scale = max(bars[n][2] for n in nodes) / max((outflow[n] or inflow[n]) for n in nodes)
        s.chk(all(abs(bars[n][2] - (outflow[n] or inflow[n]) * scale) <= 0.6 for n in nodes), "node bars share one scale")
        s.chk(all(abs(f["thick"] - f["value"] * scale) <= 0.6 for f in flows), "ribbons share the same scale")

        bad_path = []
        for f in flows:
            pts = [float(v) for v in re.findall(r"-?\d+\.\d+", f["d"])]
            if len(pts) < 14 or abs(pts[1] - f["y0"]) > 0.05 or abs(pts[5] - f["y1"]) > 0.05 \
                    or abs((pts[9] - pts[5]) - f["thick"]) > 0.05 or abs((pts[13] - pts[1]) - f["thick"]) > 0.05:
                bad_path.append(f"{f['src']}→{f['dst']}")
        s.chk(not bad_path, "curve thickness matches geometry at both ends", str(bad_path[:3]))

        tile_bad = []
        for n in nodes:
            for attr in ("y0", "y1"):
                mine = sorted((f for f in flows if (f["src"] if attr == "y0" else f["dst"]) == n), key=lambda f: f[attr])
                if not mine:
                    continue
                top, span = bars[n][1], bars[n][2]
                if abs(mine[0][attr] - top) > 0.6 or abs((mine[-1][attr] + mine[-1]["thick"]) - (top + span)) > 0.6 \
                        or any(abs((a[attr] + a["thick"]) - b[attr]) > 0.6 for a, b in zip(mine, mine[1:])):
                    tile_bad.append(n)
        s.chk(not tile_bad, "ribbons tile their node at both ends with no gap or overflow", str(tile_bad[:3]))

        middle = [n for n in nodes if inflow[n] > 0 and outflow[n] > 0]
        s.chk(bool(middle) and all(abs(inflow[n] - outflow[n]) < 1e-6 for n in middle), "intermediate nodes balance")
        node_tbl = {c[0]: c for c in table_rows(page, 1)}
        s.chk(all(abs(num(node_tbl[n][2]) - inflow[n]) < 0.001 and abs(num(node_tbl[n][3]) - outflow[n]) < 0.001
                  and int(node_tbl[n][1]) == layer[n] + 1 for n in nodes), "node table repeats stage, in and out")
        flow_tbl = {f"{c[0]}→{c[1]}": num(c[2]) for c in table_rows(page, 0)}
        s.chk(all(abs(flow_tbl[f"{e['src']}→{e['dst']}"] - e["value"]) < 0.001 for e in edges), "flow table repeats quantities")
        s.chk(max(layer.values()) >= 2, "at least three stages")

        unbalanced = work / "unbalanced.csv"
        for name, txt, msg in (
            ("unbalanced", "Kanal;Utfall;Antall\nA;Midt;10\nMidt;B;7\n", "do not balance"),
            ("cycle", "Kanal;Utfall;Antall\nA;B;5\nB;C;3\nC;A;2\n", "cycle"),
            ("zero", "Kanal;Utfall;Antall\nA;B;0\n", "positive flows"),
            ("twice", "Kanal;Utfall;Antall\nA;B;4\nA;B;6\n", "appears twice"),
            ("loop", "Kanal;Utfall;Antall\nA;A;4\n", "itself"),
        ):
            src = unbalanced if name == "unbalanced" else work / f"{name}.csv"
            src.write_text(txt, encoding="utf-8")
            r = call_builder("build_sankey", build_args(src, work / f"{name}.html"))
            s.chk(r.returncode != 0 and msg in r.stderr, f"refuses {name}")

        s.chk(out.read_bytes() == PAGE.read_bytes(), "pinned rebuild matches committed example byte for byte")
        s.chk("<script" not in page, "page carries no script")
        out_en = work / "en.html"
        call_builder("build_sankey", build_args(DATA, out_en, lang="en"))
        check_en_clean(s, out_en.read_text(encoding="utf-8"), ("Trinn", "kollega", "Noder"))

        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            for width in (1100, 1500):
                ctx = browser.new_context(viewport={"width": width, "height": 1000})
                view = ctx.new_page()
                view.goto(PAGE.resolve().as_uri())
                view.wait_for_selector(".sk-node")
                measured = view.evaluate("""() => {
                    const svg = document.querySelector('.figure svg').getBoundingClientRect();
                    return [...document.querySelectorAll('.sk-label, .sk-stage')].map(e => {
                        const r = e.getBoundingClientRect();
                        return {t: e.textContent.trim(), x: r.x, right: r.right, svgX: svg.x, svgRight: svg.right,
                                size: parseFloat(getComputedStyle(e).fontSize)}; }); }""")
                s.chk(not [m["t"] for m in measured if m["x"] < m["svgX"] - 1 or m["right"] > m["svgRight"] + 1],
                      f"no label runs past canvas at {width} px")
                s.chk(not [m["t"] for m in measured if m["size"] < 14], f"every label >= 14 px at {width} px")
                ctx.close()
            browser.close()

        m1 = work / "m1.html"
        call_mutated("build_sankey", [('thickness = max(1.0, edge["value"] * scale)', 'thickness = max(1.0, edge["value"] * scale * 1.3)')],
                     build_args(DATA, m1))
        s.chk(any(abs(float(t) - float(v) * scale) > 0.6 for _, _, v, _, _, t, _ in FLOW.findall(m1.read_text(encoding="utf-8"))),
              "mutation 1: wrong band scale caught")

        m2 = work / "m2.html"
        call_mutated("build_sankey", [('y0 = s["y"] + out_used[edge["src"]]', 'y0 = s["y"]')], build_args(DATA, m2))
        m2f = [(sc, float(y0)) for sc, _, _, y0, _, _, _ in FLOW.findall(m2.read_text(encoding="utf-8"))]
        s.chk(any(len([y for sc, y in m2f if sc == n]) > 1 and len({round(y, 2) for sc, y in m2f if sc == n}) == 1 for n in nodes),
              "mutation 2: unstacked bands caught")

        m3 = call_mutated("build_sankey", [("if unbalanced:", "if False:")], build_args(unbalanced, work / "m3.html"))
        s.chk(m3.returncode == 0, "mutation 3: disabled balance check lets unbalanced extract build")

    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
