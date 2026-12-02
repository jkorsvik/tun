#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The rank change: ranked columns, competition ties, stubs, movement summary, refusals, mutations."""
from __future__ import annotations

import pathlib
import re
import tempfile

from _harness import ROOT, Suite, call_builder, call_mutated, check_en_clean, num, table_rows
import build_rank_change as B

DATA, PAGE = ROOT / "examples" / "46-rank-change" / "produkter.csv", ROOT / "examples" / "46-rank-change" / "rang.html"
FROM, TO = "2026-K1", "2026-K2"
NAME, MARK = re.compile(r'<text class="rc-name"[^>]*>(.*?)</text>'), re.compile(r'<text class="rc-mark"[^>]*>(.*?)</text>')
VALUE = re.compile(r'<text class="rc-value"[^>]*data-side="(left|right)" data-rank="(\d+)" data-value="([^"]+)">(.*?)</text>')
PATH = re.compile(r'<path class="(rc-up|rc-down|rc-flat)" data-entity="(.*?)" data-move="(-?\d+)"')
SVG = re.compile(r"<svg.*?</svg>", re.S)

build_args = lambda data, out, *extra, lang="nb": [
    "--data", str(data), "--entity", "Produkt", "--period", "Kvartal", "--measure", "Omsetning", "--from", FROM, "--to", TO,
    "--title", "Hvem klatret, hvem falt", "--source", "Syntetisk eksempeldata (produkter.csv)", "--requested-by", "Salg",
    "--lang", lang, "--out", str(out), *extra]


def parse(html_txt: str) -> dict:
    body = SVG.search(html_txt).group(0)
    vals = [(side, int(rank), item, txt) for side, rank, item, txt in VALUE.findall(body)]
    left, names = [v for v in vals if v[0] == "left"], NAME.findall(body)
    return {"names_left": names[:len(left)], "names_right": names[len(left):], "left": left, "right": [v for v in vals if v[0] == "right"],
            "paths": [(cls, ent, int(mv)) for cls, ent, mv in PATH.findall(body)], "marks": MARK.findall(body), "html": html_txt}


def ranked(values: dict[str, dict[str, float]], period: str) -> list[tuple[str, float, int]]:
    present = sorted(((e, c[period]) for e, c in values.items() if period in c), key=lambda p: (-p[1], p[0]))
    out: list[tuple[str, float, int]] = []
    for i, (e, v) in enumerate(present):
        out.append((e, v, out[-1][2] if i and v == present[i - 1][1] else i + 1))
    return out


def main() -> int:
    s = Suite()
    lines = DATA.read_text("utf-8").strip().splitlines()
    head = lines[0].split(";"); ei, pi, mi = head.index("Produkt"), head.index("Kvartal"), head.index("Omsetning")
    values: dict[str, dict[str, float]] = {}
    for ln in lines[1:]:
        c = ln.split(";"); values.setdefault(c[ei], {})[c[pi]] = float(c[mi])
    before, after = ranked(values, FROM), ranked(values, TO)
    shared = [e for e in values if len(values[e]) > 1]
    was, now = {e: r for e, _, r in before}, {e: r for e, _, r in after}

    with tempfile.TemporaryDirectory() as raw:
        work, out = pathlib.Path(raw), pathlib.Path(raw) / "page.html"
        res = call_builder("build_rank_change", build_args(DATA, out))
        s.chk(res.returncode == 0, "builder exits 0", res.stderr[-200:])
        page = out.read_text("utf-8"); p = parse(page)

        s.eq("left column sorted best down", p["names_left"], [e for e, _, _ in before])
        s.eq("right column sorted best down", p["names_right"], [e for e, _, _ in after])
        s.eq("left competition ranks", [v[1] for v in p["left"]], [r for _, _, r in before])
        s.eq("right competition ranks", [v[1] for v in p["right"]], [r for _, _, r in after])
        s.eq("left printed values", [num(v[3]) for v in p["left"]], [v for _, v, _ in before])
        s.eq("right printed values", [num(v[3]) for v in p["right"]], [v for _, v, _ in after])
        s.chk([r for _, _, r in before] != list(range(1, len(before) + 1)) and "deler plass" in page, "shared rank skips number and stated")

        s.eq("only shared entities have lines", sorted(e for _, e, _ in p["paths"]), sorted(shared))
        s.chk(all(mv == was[e] - now[e] for _, e, mv in p["paths"]), "data-move is old rank minus new rank")
        s.chk(all((mv > 0 and cls == "rc-up") or (mv < 0 and cls == "rc-down") or (mv == 0 and cls == "rc-flat") for cls, _, mv in p["paths"]), "path class agrees with direction")
        stubs = [e for e in values if len(values[e]) < 2]
        s.eq("one marker per stub", len(p["marks"]), len(stubs))
        s.eq("leavers marked borte on left", p["marks"].count("borte"), sum(1 for e in stubs if FROM in values[e]))
        s.eq("newcomers marked ny on right", p["marks"].count("ny"), sum(1 for e in stubs if TO in values[e]))

        climbs, falls = [e for e in shared if now[e] < was[e]], [e for e in shared if now[e] > was[e]]
        summary = re.search(r'<p class="summary">(.*?)</p>', page, re.S).group(1)
        s.chk(f"{len(shared)} enheter finnes i begge" in summary and f"{len(climbs)} klatret" in summary and f"{len(falls)} falt" in summary, "summary counts shared, climbers, fallers")
        s.chk(f"Størst klatring: {max(climbs, key=lambda e: (was[e] - now[e], e))}" in summary, "summary names top climb")
        s.chk(f"Størst fall: {max(falls, key=lambda e: (now[e] - was[e], e))}" in summary, "summary names top fall")
        s.chk("uten linje" in page, "summary notes stubs have no line")

        trows = table_rows(page)
        s.eq("one table row per entity", len(trows), len(values))
        bad_tbl = [r[0] for r in trows if ("–" not in r if len(values[r[0]]) < 2 else abs(num(r[5]) - (values[r[0]][TO] - values[r[0]][FROM])) > 1e-6)]
        s.chk(not bad_tbl, "table deltas and dashes match extract", str(bad_tbl))

        raw_txt = DATA.read_text("utf-8"); tlines = raw_txt.splitlines(); tlines[1] = ";".join([*tlines[1].split(";")[:2], "mye"])
        bad_col, dup, txt, many, apart = work / "badcol.csv", work / "dup.csv", work / "txt.csv", work / "many.csv", work / "apart.csv"
        bad_col.write_text(raw_txt.replace("Omsetning", "Belop", 1), "utf-8")
        dup.write_text(raw_txt + "Fjordtjenesten;2026-K1;10\n", "utf-8")
        txt.write_text("\n".join(tlines) + "\n", "utf-8")
        many.write_text("Produkt;Kvartal;Omsetning\n" + "\n".join(f"P{i:02d};{per};{1000 - i}" for i in range(B.MAX_ROWS + 1) for per in (FROM, TO)) + "\n", "utf-8")
        apart.write_text("Produkt;Kvartal;Omsetning\nA;2026-K1;5\nB;2026-K2;7\n", "utf-8")
        for label, src, args, needle in (("missing column", bad_col, (), "is not a column"), ("missing period", DATA, ("--to", "2026-K9"), "2026-K9"),
                                         ("same period", DATA, ("--to", FROM), "same period"), ("duplicate entity-period", dup, (), "twice"),
                                         ("non-numeric measure", txt, (), "not a number"), ("above row ceiling", many, (), str(B.MAX_ROWS)), ("disjoint populations", apart, (), "both")):
            r = call_builder("build_rank_change", build_args(src, work / "x.html", *args))
            s.chk(r.returncode != 0 and needle in r.stderr, f"refuses {label}")

        s.chk(out.read_bytes() == PAGE.read_bytes(), "pinned rebuild matches committed example byte for byte")
        s.chk("<script" not in page, "page carries no script")
        out_en = work / "en.html"; call_builder("build_rank_change", build_args(DATA, out_en, lang="en"))
        page_en = out_en.read_text("utf-8")
        check_en_clean(s, page_en, ("Klatring", "Størst", "Rangendring", "deler plass", "borte"))
        s.eq("data not translated in English build", parse(page_en)["names_left"], p["names_left"])

        # Five mutations
        m1, m2, m3, m4, m5 = (work / f"m{i}.html" for i in range(1, 6))
        call_mutated("build_rank_change", [("        if len(cells) < 2:\n            continue\n        y1, y2 = y_of(left_of[entity]), y_of(right_of[entity])", "        y1, y2 = y_of(left_of.get(entity, 0)), y_of(right_of.get(entity, 0))"), ('moved = before_of[entity]["rank"] - after_of[entity]["rank"]', 'moved = before_of.get(entity, {"rank": 0})["rank"] - after_of.get(entity, {"rank": 0})["rank"]')], build_args(DATA, m1))
        s.chk(len(parse(m1.read_text("utf-8"))["paths"]) > len(shared), "mutation 1: stub line caught")
        call_mutated("build_rank_change", [('rank = out[-1]["rank"]', "rank = rank")], build_args(DATA, m2))
        mp2 = parse(m2.read_text("utf-8"))
        s.eq("mutation 2: broken tie ranks caught", [v[1] for v in mp2["left"]], list(range(1, len(mp2["left"]) + 1)))
        call_mutated("build_rank_change", [('moved = before_of[entity]["rank"] - after_of[entity]["rank"]', 'moved = after_of[entity]["rank"] - before_of[entity]["rank"]')], build_args(DATA, m3))
        s.chk(any(mv != was[e] - now[e] for _, e, mv in parse(m3.read_text("utf-8"))["paths"]), "mutation 3: flipped movement sign caught")
        call_mutated("build_rank_change", [('word = t["left"] if period == period_from else t["entered"]', 'word = t["entered"] if period == period_from else t["left"]')], build_args(DATA, m4))
        s.chk(parse(m4.read_text("utf-8"))["marks"] != p["marks"], "mutation 4: swapped stub words caught")
        call_mutated("build_rank_change", [('delta_text(now[e]["value"] - was[e]["value"], lang, t)', 'delta_text(was[e]["value"] - now[e]["value"], lang, t)')], build_args(DATA, m5))
        s.chk(table_rows(m5.read_text("utf-8"))[0][5].startswith("\u2212"), "mutation 5: backwards delta caught")
    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
