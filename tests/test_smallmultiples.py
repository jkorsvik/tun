#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The small multiples: one panel per group, shared scale, breaks for gaps, refusals, mutations."""
from __future__ import annotations

import pathlib
import re
import tempfile

from _harness import ROOT, Suite, call_builder, call_mutated, check_en_clean, num, table_rows
import build_smallmultiples as B

DATA, PAGE = ROOT / "examples" / "45-smallmultiples" / "ko.csv", ROOT / "examples" / "45-smallmultiples" / "smaaflater.html"
PANEL = re.compile(r'<g class="sm-panel" data-group="(.*?)">(.*?)</g>', re.S)
NAME, LATEST = re.compile(r'<text class="sm-name"[^>]*>(.*?)</text>'), re.compile(r'<text class="sm-latest"[^>]*>(.*?)</text>')
RULE_TOP, RULE_LOW = re.compile(r'<line class="sm-rule-top"[^>]*y1="([-\d.]+)"'), re.compile(r'<line class="sm-rule"[^>]*y1="([-\d.]+)"')
DOT = re.compile(r'<circle class="sm-dot" data-p="(.*?)" data-v="(.*?)" cx="([-\d.]+)" cy="([-\d.]+)"')
POLY = re.compile(r'<polyline class="sm-line" points="([^"]*)"')
AXIS = re.compile(r'<text class="sm-axis" x="([-\d.]+)" y="([-\d.]+)"(?: text-anchor="end")?>(.*?)</text>')

build_args = lambda data, out, *extra, lang="nb": [
    "--data", str(data), "--group", "Enhet", "--period", "Uke", "--measure", "Saker",
    "--title", "Saker i ko, per enhet og uke", "--source", "Syntetisk eksempeldata (ko.csv)",
    "--requested-by", "Driftsavdelingen", "--lang", lang, "--out", str(out), *extra]

panels_of = lambda html_txt: [{
    "group": grp, "name": NAME.search(body).group(1), "latest": num(LATEST.search(body).group(1)),
    "rule_top": float(RULE_TOP.search(body).group(1)), "rule_low": float(RULE_LOW.search(body).group(1)),
    "dots": [{"period": p, "value": float(v), "x": float(x), "y": float(y)} for p, v, x, y in DOT.findall(body)],
    "runs": [[tuple(float(n) for n in pair.split(",")) for pair in run.split()] for run in POLY.findall(body)],
} for grp, body in PANEL.findall(html_txt)]


def axis_of(html_txt: str) -> tuple[float, float]:
    nums = [num(txt) for _, _, txt in AXIS.findall(html_txt) if re.fullmatch(r"[\d\u00a0\u202f ,]+", txt)]
    return (max(nums), min(nums)) if nums else (0.0, 0.0)


def main() -> int:
    s = Suite()
    lines = DATA.read_text("utf-8").strip().splitlines()
    head = lines[0].split(";"); gi, pi, mi = head.index("Enhet"), head.index("Uke"), head.index("Saker")
    values: dict[str, dict[str, float]] = {}
    for ln in lines[1:]:
        c = ln.split(";"); values.setdefault(c[gi], {})[c[pi]] = float(c[mi])
    periods, names = sorted({p for per in values.values() for p in per}), sorted(values)
    first_of = lambda c: next(c[p] for p in periods if p in c)
    last_of = lambda c: next(c[p] for p in reversed(periods) if p in c)

    with tempfile.TemporaryDirectory() as raw:
        work, out = pathlib.Path(raw), pathlib.Path(raw) / "page.html"
        res = call_builder("build_smallmultiples", build_args(DATA, out))
        s.chk(res.returncode == 0, "builder exits 0", res.stderr[-200:])
        page = out.read_text("utf-8"); panels = panels_of(page); high, low = axis_of(page)

        s.eq("top of printed scale is max value", high, max(v for c in values.values() for v in c.values()))
        s.eq("floor of printed scale is zero", low, 0.0)
        exp_y = lambda p, v: p["rule_low"] - (v - low) / ((high - low) or 1.0) * (p["rule_low"] - p["rule_top"])
        s.chk(all(abs(exp_y(p, d["value"]) - d["y"]) <= 0.3 for p in panels for d in p["dots"]), "every dot lands on shared scale")
        s.chk(all(p["rule_top"] < p["rule_low"] for p in panels), "top rule sits above floor rule")
        s.eq("all panels share one rule span", len({round(p["rule_low"] - p["rule_top"], 1) for p in panels}), 1)
        s.eq("one panel per group in name order", [p["group"] for p in panels], names)
        s.chk(all(p["name"] == p["group"] and abs(p["latest"] - last_of(values[p["group"]])) < 1e-9 for p in panels), "each panel prints name and latest value")
        steps = [round((p["dots"][-1]["x"] - p["dots"][0]["x"]) / (periods.index(p["dots"][-1]["period"]) - periods.index(p["dots"][0]["period"])), 3) for p in panels]
        s.chk(max(steps) - min(steps) < 0.2, "one period has same width in every panel")
        s.eq("axis spans all periods", {d["period"] for p in panels for d in p["dots"]}, set(periods))

        def count_runs(cells: dict[str, float]) -> int:
            runs = cur = 0
            for pr in periods:
                if pr in cells:
                    cur += 1
                else:
                    runs += cur > 1; cur = 0
            return runs + (cur > 1)

        s.chk(any(len(p["runs"]) > 1 for p in panels) and all(len(p["runs"]) == count_runs(values[p["group"]]) for p in panels), "missing periods break line")
        s.chk(f"{sum(1 for g in names for pr in periods if pr not in values[g])} periode" in page, "page counts missing panel-periods")

        trows = table_rows(page)
        s.eq("one table row per group", len(trows), len(names))
        s.chk(all(num(r[1]) == first_of(values[r[0]]) and num(r[2]) == last_of(values[r[0]]) and num(r[4]) == min(values[r[0]].values())
                  and num(r[5]) == max(values[r[0]].values()) and r[6] == f"{len(values[r[0]])}/{len(periods)}" for r in trows), "table restates first/latest/min/max/count")
        s.eq("no unfilled template token", page.count("{{"), 0)

        bad, txt, many, short = work / "bad.csv", work / "txt.csv", work / "many.csv", work / "short.csv"
        bad.write_text("Enhet;Uke;Annet\nA;2026-W01;1\n", "utf-8")
        tlines = DATA.read_text("utf-8").splitlines(); tlines[1] = ";".join([*tlines[1].split(";")[:2], "mange"])
        txt.write_text("\n".join(tlines) + "\n", "utf-8")
        many.write_text("Enhet;Uke;Saker\n" + "\n".join(f"G{i:02d};{pr};{10 + i}" for i in range(B.MAX_PANELS + 1) for pr in periods) + "\n", "utf-8")
        short.write_text("Enhet;Uke;Saker\nA;2026-W01;1\nA;2026-W02;2\n", "utf-8")
        for label, src, args, needle in (("missing column", bad, (), "is not a column"), ("non-numeric measure", txt, (), "not a number"),
                                         ("too many groups", many, (), str(B.MAX_PANELS)), ("too few periods", short, (), str(B.MIN_PERIODS)),
                                         ("incomplete --periods", DATA, ("--periods", "2026-W24,2026-W25,2026-W26"), "does not name")):
            r = call_builder("build_smallmultiples", build_args(src, work / "x.html", *args))
            s.chk(r.returncode != 0 and needle in r.stderr, f"refuses {label}")

        for order, key in (("latest", lambda g: (-last_of(values[g]), g)), ("change", lambda g: (-(last_of(values[g]) - first_of(values[g])), g))):
            o_out = work / f"{order}.html"; call_builder("build_smallmultiples", build_args(DATA, o_out, "--order", order))
            otxt = o_out.read_text("utf-8")
            s.eq(f"--order {order} sorts panels", [p["group"] for p in panels_of(otxt)], sorted(names, key=key))
            s.chk("sortert" in otxt, f"--order {order} states sort rule")

        trunc = work / "trunc.html"; call_builder("build_smallmultiples", build_args(DATA, trunc, "--truncate"))
        ttxt = trunc.read_text("utf-8"); _, low_t = axis_of(ttxt)
        s.chk(0 < low_t < min(v for c in values.values() for v in c.values()) and "Aksen starter ikke" in ttxt and B.num_text(low_t, "nb") in ttxt, "--truncate uses data floor and warns")
        s.chk(out.read_bytes() == PAGE.read_bytes(), "pinned rebuild matches committed example byte for byte")
        s.chk("<script" not in page, "page carries no script")
        out_en = work / "en.html"; call_builder("build_smallmultiples", build_args(DATA, out_en, lang="en"))
        check_en_clean(s, out_en.read_text("utf-8"), ("Småflater", "Gruppe", "Høyest", "Perioder", "Aksen"))

        # Six mutations
        m1, m2, m3, m4, m5, m6 = (work / f"m{i}.html" for i in range(1, 7))
        call_mutated("build_smallmultiples", [("return top + PAD_T + plot_h - (value - low) / span * plot_h", "pl, ph = min([*cells.values(), 0.0]), max(cells.values()) or 1.0\n        return top + PAD_T + plot_h - (value - pl) / ((ph - pl) or 1.0) * plot_h")], build_args(DATA, m1))
        s.chk(len({round(p["rule_low"] - p["rule_top"], 1) for p in panels_of(m1.read_text("utf-8"))}) > 1, "mutation 1: per-panel scale caught")
        call_mutated("build_smallmultiples", [('cy="{y_of(cells[period], top):.1f}"', 'cy="{top + PAD_T + plot_h - (cells[period] - min(cells.values())) / ((max(cells.values()) - min(cells.values())) or 1) * plot_h:.1f}"')], build_args(DATA, m2))
        m2t = m2.read_text("utf-8"); mp2, (mh2, ml2) = panels_of(m2t), axis_of(m2t)
        s.chk(len({round(p["rule_low"] - p["rule_top"], 1) for p in mp2}) == 1 and sum(1 for p in mp2 for d in p["dots"] if abs((p["rule_low"] - (d["value"] - ml2) / ((mh2 - ml2) or 1.0) * (p["rule_low"] - p["rule_top"])) - d["y"]) > 0.3) > 10, "mutation 2: per-panel scaled dots caught")
        call_mutated("build_smallmultiples", [('                if len(run) > 1:\n                    parts.append(f\'<polyline class="sm-line" points="{" ".join(run)}"/>\')\n                run = []\n                continue', '                if run:\n                    run.append(f"{x_of(idx_p, left):.1f},{y_of(low, top):.1f}")\n                continue')], build_args(DATA, m3))
        s.eq("mutation 3: bridged gap caught", sum(len(p["runs"]) for p in panels_of(m3.read_text("utf-8"))), len(names))
        call_mutated("build_smallmultiples", [('if order == "name":', 'order = "name"\n    if order == "name":')], build_args(DATA, m4, "--order", "latest"))
        s.eq("mutation 4: ignored --order caught", [p["group"] for p in panels_of(m4.read_text("utf-8"))], names)
        call_mutated("build_smallmultiples", [("latest = last_value(cells, periods)", "latest = first_value(cells, periods)")], build_args(DATA, m5))
        s.chk(any(abs(p["latest"] - last_of(values[p["group"]])) > 1e-9 for p in panels_of(m5.read_text("utf-8"))), "mutation 5: wrong latest label caught")
        call_mutated("build_smallmultiples", [("low = min(0.0, low)", "low = low")], build_args(DATA, m6))
        s.chk(axis_of(m6.read_text("utf-8"))[1] > 0, "mutation 6: silent floor truncation caught")
    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
