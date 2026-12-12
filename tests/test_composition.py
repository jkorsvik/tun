#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The composition page: largest-remainder 100.0% sums, levels, stacked bands, divergences, and mutations."""
from __future__ import annotations

import contextlib
import csv
import io
import os
import pathlib
import re
import tempfile

from _harness import ROOT, Suite, call_builder, call_mutated, check_en_clean, has_playwright, num
import build_composition as B  # noqa: E402
from verify_standalone_core import check_self_contained  # noqa: E402

EXAMPLE = ROOT / "examples" / "41-composition"
DATA = EXAMPLE / "bemanning.csv"
PAGE = EXAMPLE / "sammensetning.html"

BAND = re.compile(r'<rect class="cs-band cs-([^"]+)" x="([\d.]+)" y="([\d.]+)" width="[\d.]+" height="([\d.]+)"')


def build_args(data: pathlib.Path, out: pathlib.Path, *extra: str, lang: str = "nb") -> list[str]:
    return ["--data", str(data), "--measure", "Timer", "--cat", "Oppgave", "--period-col", "Kvartal",
            "--title", "Hva timene gikk til: 2026",
            "--source", "Syntetisk eksempeldata (bemanning.csv)",
            "--requested-by", "Bemanningskontoret", "--lang", lang, "--out", str(out), *extra]


def parse_table(page: str) -> list[list[str]]:
    start = page.index('aria-labelledby="tbl-h"')
    block = page[start:page.index("</table>", start)]
    return [[re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", c)).strip()
             for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", row, re.S)]
            for row in re.findall(r"<tr[^>]*>(.*?)</tr>", block, re.S)]


def figures(text: str) -> list[float]:
    return [num(m) for m in re.findall(r"[\d\u00a0\u2009 ]*,\d|\d[\d\u00a0\u2009 ]*", text) if m.strip()]


def main() -> int:
    s = Suite()
    grid: dict[str, dict[str, float]] = {}
    periods: list[str] = []
    with DATA.open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            p, n = row["Kvartal"].strip(), row["Oppgave"].strip()
            if p not in periods:
                periods.append(p)
            grid.setdefault(n, {}).setdefault(p, 0.0)
            grid[n][p] += float(row["Timer"])
    totals = {p: sum(per[p] for per in grid.values()) for p in periods}

    with tempfile.TemporaryDirectory() as raw:
        work = pathlib.Path(raw)
        out = work / "cs.html"
        done = call_builder("build_composition", build_args(DATA, out))
        s.chk(done.returncode == 0, "the builder exits 0", done.stderr[-200:])
        page = out.read_text(encoding="utf-8")

        s.chk(f"periods       : {len(periods)}" in done.stdout, "build prints period count")
        rows = parse_table(page)
        s.eq("table columns match periods in order", rows[0][1:], periods)
        body = [r for r in rows[1:] if r and r[0] != "Totalt"]
        tot_row = next((r for r in rows if r and r[0] == "Totalt"), [])

        s.chk(all(abs(sum(figures(r[i + 1])[0] for r in body) - 100.0) <= 1e-4 for i in range(len(periods))),
              "every column of shares sums to 100.0")
        s.chk(all(abs(figures(r[i + 1])[0] - grid[next(n for n in grid if r[0].startswith(n))][p] / totals[p] * 100) < 0.1000001
                  for i, p in enumerate(periods) for r in body),
              "every share within 0.1 rounding unit of exact value")
        s.chk(any(abs(sum(round(grid[n][p] / totals[p] * 100, 1) for n in grid) - 100.0) > 1e-4 for p in periods),
              "dataset exercises largest-remainder over naive rounding")
        s.chk(bool(tot_row) and all(abs(figures(c)[0] - 100.0) < 1e-4 for c in tot_row[1:]),
              "total row prints 100.0% per column")

        s.eq("table lists every category", len(body), len(grid))
        s.chk(all(abs(figures(r[i + 1])[1] - grid[next(n for n in grid if r[0].startswith(n))][p]) < 0.01
                  for i, p in enumerate(periods) for r in body)
              and all(abs(sum(figures(r[i + 1])[1] for r in body) - totals[p]) < 0.01 for i, p in enumerate(periods)),
              "every level matches source sum and column total")
        printed_tot = [num(t) for t in re.findall(r'<text class="cs-total"[^>]*>(.*?)</text>', page, re.S)]
        s.eq("column top totals match period totals", printed_tot, [totals[p] for p in periods])

        bands = [{"slot": sl, "x": float(x), "y": float(y), "h": float(h)} for sl, x, y, h in BAND.findall(page)]
        per_col = len(bands) // len(periods)
        base_y = float(re.search(r'<line class="cs-base"[^>]*y1="([\d.]+)"', page).group(1))
        s.chk(len(bands) % len(periods) == 0
              and all(abs(sum(b["h"] for b in bands[i * per_col:(i + 1) * per_col]) - B.PLOT_H) <= 0.6
                      and sum(round(b["h"] / B.PLOT_H * 1000) for b in bands[i * per_col:(i + 1) * per_col]) == 1000
                      and abs(max(b["y"] + b["h"] for b in bands[i * per_col:(i + 1) * per_col]) - base_y) <= 0.6
                      and abs(min(b["y"] for b in bands[i * per_col:(i + 1) * per_col]) - (base_y - B.PLOT_H)) <= 0.6
                      for i in range(len(periods))),
              "stacked bands span base to top in exact per-mille shares")
        share_txts = re.findall(r'<text class="cs-share[^"]*"[^>]*>(.*?)</text>', page, re.S)
        s.chk(bool(share_txts) and all(num(t) <= 100.0 for t in share_txts), "in-band share labels valid")

        slots = [b["slot"] for b in bands[:per_col]]
        ramp = re.findall(r"--(?:s[1-4]|srest)\s*:\s*([^;}]+)", page)
        s.chk(len(set(slots)) == len(slots) and "rest" in slots and len([x for x in slots if x != "rest"]) <= B.MAX_BANDS
              and len(ramp) >= 5 and "s5" not in page
              and all("bad" not in v and "negative" not in v and "#dc2a2a" not in v.lower() for v in ramp),
              "distinct non-verdict band slots plus neutral rest")

        moves = [re.sub(r"<[^>]+>", "", m).strip()
                 for m in re.findall(r"<li>(.*?)</li>", page[page.index('aria-labelledby="moves-h"'):page.index('aria-labelledby="tbl-h"')], re.S)]
        p0, p1 = periods[0], periods[-1]
        diverging = {n for n, per in grid.items()
                     if abs(per[p1] / totals[p1] - per[p0] / totals[p0]) * 100 >= 0.5
                     and ((per[p1] / totals[p1] > per[p0] / totals[p0]) != (per[p1] > per[p0]))}
        s.eq("divergence list names exact diverging categories",
             {n for n in grid if any(m.startswith(n) for m in moves)}, diverging)
        s.chk(any("Saksbehandling" in m for m in moves) and all("{" not in m and re.search(r"\d", m) for m in moves),
              "divergence sentences formatted with numbers")

        many_rows = "\n".join(f"2026-M{i:02d},Saksbehandling,10" for i in range(B.MAX_PERIODS + 1))
        for tag, csv_txt, extra, msg in (
            ("badcol", None, ("--cat", "Oppgavenavn"), "not a column"),
            ("top0", None, ("--top", "0"), "at least 1"),
            ("top9", None, ("--top", "9"), f"more than the {B.MAX_BANDS} slots"),
            ("badp", None, ("--period", "2027-Q1"), "not a value"),
            ("neg", "Kvartal,Oppgave,Timer\n2026-Q1,Saksbehandling,100\n2026-Q1,Møter,-5\n", (), "negative share"),
            ("nocat", "Kvartal,Oppgave,Timer\n2026-Q1,,100\n2026-Q1,Møter,10\n", (), "belongs to nothing"),
            ("noper", "Kvartal,Oppgave,Timer\n,Saksbehandling,100\n", (), "has no period"),
            ("many", f"Kvartal,Oppgave,Timer\n{many_rows}\n", (), "is more than the"),
            ("empty", "Kvartal,Oppgave,Timer\n2026-Q1,Saksbehandling,\n", (), "no row"),
        ):
            src = DATA if csv_txt is None else work / f"{tag}.csv"
            if csv_txt is not None:
                src.write_text(csv_txt, encoding="utf-8")
            r = call_builder("build_composition", build_args(src, work / f"{tag}.html", *extra))
            s.chk(r.returncode != 0 and msg in r.stderr, f"refuses {tag}")

        s.chk(out.read_bytes() == PAGE.read_bytes(), "pinned rebuild matches committed example byte for byte")
        s.chk("<script" not in page.lower() and check_self_contained(page)[0], "script-free and self-contained")
        en_out = work / "en.html"
        call_builder("build_composition", ["--data", str(DATA), "--measure", "Timer", "--cat", "Oppgave",
                                           "--period-col", "Kvartal", "--title", "Where the hours went",
                                           "--source", "Synthetic example data", "--lang", "en", "--out", str(en_out)])
        check_en_clean(s, en_out.read_text(encoding="utf-8"), ("Andel av totalen", "Sammensetningen", "Kategori", "Selvstendig"))

        # Mutations: naive rounding, misprinted share, stretched band, reused slot, and short rest band.
        r_m1 = call_mutated("build_composition", [
            ("units = largest_remainder([grid[n][when] for n in names_all], totals[when], SHARE_DP)",
             "units = [round(grid[n][when] / totals[when] * 1000) for n in names_all]"),
        ], build_args(DATA, work / "m1.html"))
        s.chk(r_m1.returncode != 0 and "not 100,0" in r_m1.stderr, "mutation 1: naive rounding caught by sum guard")

        m1b = work / "m1b.html"
        call_mutated("build_composition", [('text = f"{share:.{SHARE_DP}f}"', 'text = f"{share * 0.99:.{SHARE_DP}f}"')],
                     build_args(DATA, m1b))
        mbody = [r for r in parse_table(m1b.read_text(encoding="utf-8"))[1:] if r and r[0] != "Totalt"]
        s.chk(any(abs(sum(figures(r[i + 1])[0] for r in mbody) - 100.0) > 1e-4 for i in range(len(periods))),
              "mutation 1b: misprinted share caught by column sum")

        m2 = work / "m2.html"
        call_mutated("build_composition", [("h = u / 1000 * PLOT_H", "h = u / 900 * PLOT_H")], build_args(DATA, m2))
        mb2 = [float(h) for _, _, _, h in BAND.findall(m2.read_text(encoding="utf-8"))]
        s.chk(abs(sum(mb2[:len(mb2) // len(periods)]) - B.PLOT_H) > 0.6, "mutation 2: stretched band caught")

        m3 = work / "m3.html"
        call_mutated("build_composition", [('band["slot"] = i + 1 if i < len(drawn) else "rest"', 'band["slot"] = 1')],
                     build_args(DATA, m3))
        mslots = [sl for sl, *_ in BAND.findall(m3.read_text(encoding="utf-8"))][:4]
        s.chk(len(set(mslots)) < len(mslots), "mutation 3: reused colour slot caught")

        r_m4 = call_mutated("build_composition", [
            ('bands[-1]["shares"][when] = 1000 - sum(b["shares"][when] for b in bands[:-1])',
             'bands[-1]["shares"][when] = 999 - sum(b["shares"][when] for b in bands[:-1])'),
        ], build_args(DATA, work / "m4.html"))
        s.chk(r_m4.returncode != 0 and "do not add to 100,0" in r_m4.stderr, "mutation 4: short rest band refused")

        if os.environ.get("TUN_NO_BROWSER") != "1" and has_playwright():
            import pw_pool
            import verify_a11y

            pw_pool.activate()
            for mode_lbl, dark, theme in (
                ("light", False, ""),
                ("dark scheme", True, ""),
                ("data-theme=dark", False, "dark"),
            ):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc = verify_a11y.check(out, ("chromium",), quiet=False, dark=dark, theme=theme, cvd=True)
                cvd_out = buf.getvalue()
                s.chk(rc == 0 and "5 series colour(s) checked (10 pair(s)), 0 finding(s)" in cvd_out,
                      f"verify_a11y --cvd passes in {mode_lbl} (all 5 bands / 10 pairs)", cvd_out.strip())

    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
