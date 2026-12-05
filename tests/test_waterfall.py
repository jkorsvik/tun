#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The waterfall: bridge closes, per-contributor sums, level chain, top-N fold, layout, mutations."""
from __future__ import annotations

import csv
import pathlib
import re
import tempfile

from _harness import ROOT, Suite, call_builder, call_mutated, check_en_clean, num
from verify_standalone_core import check_self_contained
import build_waterfall as B

TEMPLATE = ROOT / "templates" / "static-page.html"
DATA, PAGE = ROOT / "examples" / "40-waterfall" / "omsetning.csv", ROOT / "examples" / "40-waterfall" / "bro.html"
FIG = re.compile(r"[\u2212+\-]?\d[\d\u00a0\u2009 ]*(?:,\d+)?")


def build_args(data: pathlib.Path, out: pathlib.Path, *extra: str, with_periods: bool = True) -> list[str]:
    return ["--data", str(data), "--measure", "Omsetning", "--dim", "Produkt", "--period-col", "Måned",
            *(["--from", "September", "--to", "Oktober"] if with_periods else []),
            "--title", "Omsetning per produkt: september mot oktober",
            "--source", "Syntetisk eksempeldata (omsetning.csv)", "--requested-by", "Innsikt", "--out", str(out), *extra]


def cells(page: str, marker: str) -> list[list[str]]:
    st = page.index(marker); blk = page[st:page.index("</table>", st)]
    return [[re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", r, re.S)]
            for r in re.findall(r"<tr[^>]*>(.*?)</tr>", blk, re.S)]


def page_parts(page: str) -> dict:
    return {
        "identity": re.search(r'class="identity"><strong>(.*?)</strong>', page, re.S).group(1),
        "axis": re.search(r'class="wf-axis"[^>]*>(.*?)</text>', page, re.S).group(1),
        "bars": [{"cls": m.group(1), "y": float(m.group(2)), "h": float(m.group(3))}
                 for m in re.finditer(r'<rect class="wf-step([^"]*)" x="[\d.]+" y="([\d.]+)" width="[\d.]+" height="([\d.]+)">', page)],
        "levels": [float(v) for v in re.findall(r'<line class="wf-level" x1="[\d.]+" y1="([\d.]+)"', page)],
        "numbers": re.findall(r'<text class="wf-num"[^>]*>(.*?)</text>', page, re.S),
        "base": float(re.search(r'<line class="wf-base" x1="[\d.]+" y1="([\d.]+)"', page).group(1)),
    }


def write_csv(path: pathlib.Path, rows: list[list]) -> pathlib.Path:
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh); w.writerow(["Måned", "Produkt", "Omsetning"]); w.writerows(rows)
    return path


def main() -> int:
    s = Suite()
    s.chk(TEMPLATE.is_file(), "shared static template exists")
    sums, names = {}, set()
    with DATA.open(encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            nm, mo = r["Produkt"].strip(), r["Måned"].strip(); names.add(nm)
            sums[(nm, mo)] = sums.get((nm, mo), 0.0) + float(r["Omsetning"])
    opening = sum(v for (_, m), v in sums.items() if m == "September")
    closing = sum(v for (_, m), v in sums.items() if m == "Oktober")
    deltas = {n: sums.get((n, "Oktober"), 0.0) - sums.get((n, "September"), 0.0) for n in names}

    with tempfile.TemporaryDirectory() as raw:
        work, out = pathlib.Path(raw), pathlib.Path(raw) / "bro.html"
        done = call_builder("build_waterfall", build_args(DATA, out))
        s.chk(done.returncode == 0, "builder exits 0", done.stderr[-200:])
        s.chk(f"opening       : {opening:,.0f}".replace(",", "\u00a0") in done.stdout and "not in bridge : 16 row(s)" in done.stdout, "stdout reports opening and dropped rows")
        page = out.read_text("utf-8"); parts = page_parts(page)

        ident = [num(m) for m in FIG.findall(parts["identity"]) if m.strip()][:3]
        s.chk(len(ident) == 3 and abs(ident[0] - opening) < 0.01 and abs(ident[2] - closing) < 0.01 and abs(ident[0] + ident[1] - ident[2]) < 0.01 and "+" in parts["identity"], "identity line closes opening + change = closing")

        tbl = cells(page, 'aria-labelledby="tbl-h"'); body = [r for r in tbl[1:] if r and r[0] != "Totalt"]
        s.eq("table lists all contributors", len(body), len(names))
        bad_tbl = [row[0] for row in body if (nm := next((n for n in names if row[0].startswith(n)), None)) is None
                   or abs((chg := num(row[2])) - deltas[nm]) > 0.01
                   or ((frm := None if row[1] in ("\u2013", "-") else num(row[1])) is not None and (to := None if row[4] in ("\u2013", "-") else num(row[4])) is not None and abs((to - frm) - chg) > 0.01)]
        s.chk(not bad_tbl, "table row changes equal subtracted summed figures", str(bad_tbl[:2]))
        s.chk(any("ny" in r[0] for r in body) and any("borte" in r[0] for r in body), "new and gone contributors tagged")
        s.chk(abs(num(next(r for r in tbl if r and r[0] == "Totalt")[2]) - (closing - opening)) < 0.01, "total row matches bridge change")

        chain = cells(page, 'aria-labelledby="chain-h"')[1:]
        s.chk(len(chain) >= 4 and all(abs(num(chain[i][3]) - num(chain[i + 1][1])) < 0.01 for i in range(len(chain) - 1))
              and all(abs(num(r[1]) + num(r[2]) - num(r[3])) < 0.01 for r in chain[1:-1])
              and abs(num(chain[0][3]) - opening) < 0.01 and abs(num(chain[-1][3]) - closing) < 0.01, "level chain steps connect and close")

        low, high = [num(m) for m in FIG.findall(parts["axis"]) if m.strip()][:2]
        y_of = lambda lvl: parts["base"] - (lvl - low) / (high - low) * B.PLOT_H
        steps = chain[1:-1]
        s.eq("one bar per step in chain", len(parts["bars"]), len(steps))
        s.chk(all(abs(b["y"] - y_of(max(num(r[1]), num(r[3])))) <= 0.6 and abs(b["h"] - abs(y_of(num(r[3])) - y_of(num(r[1])))) <= 0.6 for b, r in zip(parts["bars"], steps)), "bar top and height match printed axis")
        s.chk(len(parts["levels"]) == 2 and abs(parts["levels"][0] - y_of(opening)) <= 0.6 and abs(parts["levels"][1] - y_of(closing)) <= 0.6 and "ikke fra null" in parts["axis"], "totals drawn as level rules and non-zero axis stated")
        s.chk(all(not b["cls"].strip() for b in parts["bars"]) and all(parts["numbers"][i + 1].startswith(("+", "\u2212")) for i in range(len(steps)) if abs(num(chain[i + 1][2])) > 0.005), "neutral class without --meaning and signed numbers")

        up, narrow = work / "up.html", work / "narrow.html"
        call_builder("build_waterfall", build_args(DATA, up, "--meaning", "up"))
        up_cls = [b["cls"].strip() for b in page_parts(up.read_text("utf-8"))["bars"]]
        s.chk(up_cls.count("wf-good") >= 3 and all(c == ("wf-good" if num(r[2]) > 0 else "wf-bad") for c, r in zip(up_cls, steps)), "--meaning up colours steps by direction")
        call_builder("build_waterfall", build_args(DATA, narrow, "--top", "3"))
        npage = narrow.read_text("utf-8"); nchain = cells(npage, 'aria-labelledby="chain-h"')[1:]
        rest = [d for n, d in deltas.items() if n not in {r[0] for r in nchain[1:4]} and abs(d) > 0.005]
        s.chk(len(nchain) == 6 and abs(num(nchain[-1][3]) - closing) < 0.01 and abs(num(nchain[-2][2]) - sum(rest)) < 0.01 and f"({len(rest)} trinn)" in nchain[-2][0] and len(cells(npage, 'aria-labelledby="tbl-h"')) - 2 == len(names), "--top 3 folds remaining into Andre and keeps full table")

        for label, src, extra, wp, needle in (
            ("missing col", DATA, ("--dim", "Produktnavn"), True, "is not a column in"),
            ("top 0", DATA, ("--top", "0"), True, "--top must be at least 1"),
            ("same period", DATA, ("--to", "September"), True, "same period"),
            ("absent period", DATA, ("--from", "Desember"), True, "is not a value in"),
            ("half period pair", DATA, ("--to", ""), True, "both --from and --to"),
            ("3 periods no --from", write_csv(work / "3p.csv", [["Januar", "A", 10], ["Februar", "A", 12], ["Mars", "A", 14]]), (), False, "holds 3 periods"),
            ("non-numeric", write_csv(work / "nn.csv", [["September", "A", 10], ["Oktober", "A", "elleve"]]), (), True, "which is not a number"),
            ("empty contributor", write_csv(work / "un.csv", [["September", "", 10], ["Oktober", "A", 12]]), (), True, "no contributor"),
        ):
            r = call_builder("build_waterfall", build_args(src, work / "r.html", *extra, with_periods=wp))
            s.chk(r.returncode != 0 and needle in r.stderr, f"refuses {label}")

        s.chk("<script" not in page.lower() and check_self_contained(page)[0], "self-contained with no script")
        en_out = work / "en.html"
        call_builder("build_waterfall", ["--data", str(DATA), "--measure", "Omsetning", "--dim", "Produkt", "--period-col", "Måned", "--from", "September", "--to", "Oktober", "--title", "Revenue per product", "--source", "Synthetic example data", "--lang", "en", "--out", str(en_out)])
        check_en_clean(s, en_out.read_text("utf-8"), ("Lukking", "Aksen", "Trinn", "endring", "Selvstendig"))
        s.chk(out.read_bytes() == PAGE.read_bytes(), "pinned rebuild matches committed example byte for byte")

        from playwright.sync_api import sync_playwright
        longnames = write_csv(work / "longnames.csv", [row for i, amt in enumerate((420, 370, 310, 260, 165, 155, 116, 80, 30, 5)) for row in (["September", f"Produktnummer {i} med langt navn", amt * 10], ["Oktober", f"Produktnummer {i} med langt navn", amt * 10 + 7])])
        m1, m2, m3 = work / "m1.html", work / "m2.html", work / "m3.html"
        call_mutated("build_waterfall", [('lines = wrap(c["name"], chars)', 'lines = wrap(c["name"], 400)')], build_args(longnames, m2, "--top", "7"))
        box_js = "(sel) => [...document.querySelectorAll(sel)].map(n => { const b = n.getBoundingClientRect(); return {t: n.textContent, x: b.x, y: b.y, w: b.width, size: parseFloat(getComputedStyle(n).fontSize)}; })"
        clashes = lambda bs: [a["t"] for i, a in enumerate(bs) for b in bs[i + 1:] if abs(a["y"] - b["y"]) < 4 and a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"]]
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            for w, h in ((1366, 900), (390, 844)):
                pg = browser.new_page(viewport={"width": w, "height": h}); pg.goto(out.resolve().as_uri())
                boxes = pg.evaluate(box_js, ".wf-name, .wf-num")
                s.chk(not [b for b in boxes if b["size"] < 14], f"{w}px: every label >= 14 px")
                s.chk(not clashes(boxes), f"{w}px: no labels in one band overlap", str(clashes(boxes)[:2]))
                pg.close()
            pg_m = browser.new_page(viewport={"width": 1366, "height": 900}); pg_m.goto(m2.resolve().as_uri())
            s.chk(bool(clashes(pg_m.evaluate(box_js, ".wf-name"))), "mutation 2: wide wrap budget collision caught in browser")
            pg_m.close(); browser.close()

        call_mutated("build_waterfall", [('"printed": signed(s["delta"], lang, 0),', '"printed": signed(s["delta"] * 2, lang, 0),')], build_args(DATA, m1))
        m1t = m1.read_text("utf-8")
        s.chk(not all(abs(num(n) - num(r[2])) < 0.01 for n, r in zip(page_parts(m1t)["numbers"][1:-1], cells(m1t, 'aria-labelledby="chain-h"')[1:][1:-1])), "mutation 1: doubled bar number caught")
        call_mutated("build_waterfall", [('    if meaning == "none":\n        return "step"', '    if meaning == "none":\n        return "good"')], build_args(DATA, m3))
        s.chk(any(b["cls"].strip() for b in page_parts(m3.read_text("utf-8"))["bars"]), "mutation 3: verdict colour without direction caught")
        m4 = call_mutated("build_waterfall", [('    if rest:\n        net = sum(s["delta"] for s in rest)', '    if False:\n        net = sum(s["delta"] for s in rest)')], build_args(DATA, work / "m4.html"))
        s.chk(m4.returncode != 0 and "but the closing figure is" in m4.stderr, "mutation 4: dropped step refused by closure guard")
    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
