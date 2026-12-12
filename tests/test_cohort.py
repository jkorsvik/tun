#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The cohort grid: earliest-date derivation, cohort shares, future hatches, contrast, and mutations."""
from __future__ import annotations

import pathlib
import re
import tempfile
from fractions import Fraction

from _harness import ROOT, Suite, call_builder, call_mutated, check_en_clean
import build_cohort as B  # noqa: E402

DATA, PAGE = ROOT / "examples" / "44-cohort" / "kunder.csv", ROOT / "examples" / "44-cohort" / "kohort.html"
CELL = re.compile(r'<td class="future"></td>|<td style="background:(#[0-9a-f]{3}(?:[0-9a-f]{3})?);color:(#[0-9a-f]{3}(?:[0-9a-f]{3})?)">([\d,\s\u00a0]+?)<span class="pc">([\d,\s\u00a0]+?)\s?%</span></td>')
ROW = re.compile(r'<tr><th scope="row">(.*?)<span class="sz">(.*?)</span></th>(.*?)</tr>', re.S)

build_args = lambda data, out, *extra, lang="nb": [
    "--data", str(data), "--id", "Kunde", "--date", "Dato", "--period", "month", "--title", "Hvor mange blir med videre",
    "--source", "Syntetisk eksempeldata (kunder.csv)", "--requested-by", "Kundeservice", "--lang", lang, "--out", str(out), *extra]
pct_of = lambda count, size: int(Fraction(count * 100, size) + Fraction(1, 2))


def luminance(hx: str) -> float:
    lin = [v / 12.92 if (v := int(hx[i:i + 2], 16) / 255) <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for i in (1, 3, 5)]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


contrast = lambda a, b: (max(luminance(a), luminance(b)) + 0.05) / (min(luminance(a), luminance(b)) + 0.05)


def grid_of(page: str) -> list[dict]:
    rows = []
    for label, size, rest in ROW.findall(page.split("<tbody>")[1].split("</tbody>")[0]):
        cells = [None if not fill and not ink else {"fill": fill, "ink": ink, "count": int(re.sub(r"\D", "", cnt)), "pct": int(re.sub(r"\D", "", pct))}
                 for fill, ink, cnt, pct in CELL.findall(rest)]
        assert len(cells) == rest.count("<td"), f"unparsed cell in {label}"
        rows.append({"label": label, "size": int(re.sub(r"\D", "", size)), "cells": cells})
    return rows


def own_grid(path: pathlib.Path, min_cohort: int = 5, max_periods: int = 12) -> tuple[list[dict], int]:
    lines = [ln for ln in path.read_text("utf-8-sig").splitlines() if ln.strip()]
    hdr = lines[0].split(";"); ia, da = hdr.index("Kunde"), hdr.index("Dato")
    seen: dict[str, set[int]] = {}
    for ln in lines[1:]:
        parts = ln.split(";"); yr, mo = parts[da].strip().split("-")[:2]
        seen.setdefault(parts[ia].strip(), set()).add(int(yr) * 12 + int(mo) - 1)
    groups: dict[int, dict[int, int]] = {}
    for ps in seen.values():
        f = min(ps); b = groups.setdefault(f, {})
        for p in sorted(ps):
            if 0 <= p - f < max_periods:
                b[p - f] = b.get(p - f, 0) + 1
    last = max(max(ps) for ps in seen.values())
    drawn = [{"index": f, "label": f"{f // 12:04d}-{f % 12 + 1:02d}", "size": groups[f][0], "cells": groups[f]} for f in sorted(groups) if groups[f][0] >= min_cohort]
    return drawn, min(max_periods, last - min(r["index"] for r in drawn) + 1)


def main() -> int:
    s = Suite()
    body_lines = [ln for ln in DATA.read_text("utf-8-sig").splitlines()[1:] if ln.strip()]
    with tempfile.TemporaryDirectory() as raw:
        work, out = pathlib.Path(raw), pathlib.Path(raw) / "main.html"
        done = call_builder("build_cohort", build_args(DATA, out))
        s.chk(done.returncode == 0, "builder exits 0", done.stderr[-200:])
        page = out.read_text("utf-8"); rows = grid_of(page); own, periods = own_grid(DATA)

        s.eq("drawn cohorts match derivation", [r["label"] for r in rows], [r["label"] for r in own])
        bad = [f"{m['label']}+{k}" for m, o in zip(rows, own) for k in range(periods)
               if m["size"] != o["size"] or ((k in o["cells"]) != (m["cells"][k] is not None))
               or (m["cells"][k] is not None and (m["cells"][k]["count"] != o["cells"][k] or m["cells"][k]["pct"] != pct_of(o["cells"][k], o["size"])))]
        s.chk(not bad, "every cell count, share, and future hatch matches derivation", str(bad[:3]))
        s.chk(all(r["cells"][0] and r["cells"][0]["count"] == r["size"] and r["cells"][0]["pct"] == 100 for r in rows), "+0 equals cohort size and 100%")
        s.chk(page.count('<td class="future"></td>') > 0 and "Ikke mulig" in page, "future cells hatched with legend")

        twice, two_out = work / "twice.csv", work / "twice.html"
        twice.write_text("Kunde;Dato\n" + "\n".join(["A;2026-01-05", "A;2026-01-06", "A;2026-01-31", "A;2026-02-02", "B;2026-01-09", "B;2026-02-11", "B;2026-02-12", "C;2026-01-10", "C;2026-01-11", "C;2026-03-01", "D;2026-01-12", "E;2026-01-13"]) + "\n", "utf-8")
        call_builder("build_cohort", build_args(twice, two_out, "--min-cohort", "1"))
        jan = grid_of(two_out.read_text("utf-8"))[0]
        s.eq("distinct people counted once per period", (jan["size"], jan["cells"][0]["count"], jan["cells"][1]["count"], jan["cells"][2]["count"]), (5, 5, 2, 1))

        flipped, flip_out = work / "flipped.csv", work / "flipped.html"
        flipped.write_text("Kunde;Dato\n" + "\n".join(reversed(body_lines)) + "\n", "utf-8")
        call_builder("build_cohort", build_args(flipped, flip_out))
        s.eq("reversed extract produces identical grid", grid_of(flip_out.read_text("utf-8")), rows)

        wk_csv, wk_out = work / "week_year.csv", work / "week_year.html"
        wk_csv.write_text("Kunde;Dato\n" + "\n".join([
            "A;2025-12-22", "A;2025-12-29", "A;2026-01-06",
            "B;2025-12-28", "B;2026-01-01",
        ]) + "\n", "utf-8")
        wk_r = call_builder("build_cohort", build_args(wk_csv, wk_out, "--period", "week", "--min-cohort", "1"))
        s.chk(wk_r.returncode == 0, "--period week across year boundary exits 0", wk_r.stderr[-200:])
        wk_row = grid_of(wk_out.read_text("utf-8"))[0]
        s.eq("2025-W52 -> 2026-W01 lands at offset +1 (100% retained)",
             (wk_row["label"], wk_row["size"],
              wk_row["cells"][0]["count"], wk_row["cells"][0]["pct"],
              wk_row["cells"][1]["count"], wk_row["cells"][1]["pct"],
              wk_row["cells"][2]["count"], wk_row["cells"][2]["pct"]),
             ("2025-W52", 2, 2, 100, 2, 100, 1, 50))
        wk53_csv, wk53_out = work / "week53.csv", work / "week53.html"
        wk53_csv.write_text("Kunde;Dato\n" + "\n".join([
            "C;2020-12-31", "C;2021-01-04",
            "D;2021-01-03", "D;2021-01-05",
        ]) + "\n", "utf-8")
        wk53_r = call_builder("build_cohort", build_args(wk53_csv, wk53_out, "--period", "week", "--min-cohort", "1"))
        s.chk(wk53_r.returncode == 0, "--period week across 53-week year boundary exits 0", wk53_r.stderr[-200:])
        wk53_row = grid_of(wk53_out.read_text("utf-8"))[0]
        s.eq("2020-W53 -> 2021-W01 lands at offset +1 (100% retained)",
             (wk53_row["label"], wk53_row["size"],
              wk53_row["cells"][0]["count"], wk53_row["cells"][1]["count"], wk53_row["cells"][1]["pct"]),
             ("2020-W53", 2, 2, 2, 100))
        p_w53, p_w01 = B.period_of("2020-12-31", 2, "Dato", "week"), B.period_of("2021-01-04", 3, "Dato", "week")
        p_w52, p_26w01 = B.period_of("2025-12-28", 2, "Dato", "week"), B.period_of("2025-12-29", 3, "Dato", "week")
        s.eq("ISO week period/label round-trips across year boundaries",
             (p_w01 - p_w53, B.label_of(p_w53, "week"), B.label_of(p_w01, "week"),
              p_26w01 - p_w52, B.label_of(p_w52, "week"), B.label_of(p_26w01, "week")),
             (1, "2020-W53", "2021-W01", 1, "2025-W52", "2026-W01"))

        lums = [luminance(c) for c in B.RAMP]
        s.chk(all(a > b for a, b in zip(lums, lums[1:])) and len({B.band_of(sh) for sh in range(101)}) == 5, "ramp strictly darkens across 5 bands")
        s.chk(all(c["fill"] == B.RAMP[B.band_of(c["pct"])] and contrast(c["ink"], c["fill"]) >= 4.5 for r in rows for c in r["cells"] if c), "every cell fill matches band and ink >= 4.5:1")

        big = work / "big.html"; call_builder("build_cohort", build_args(DATA, big, "--min-cohort", "60"))
        big_page = big.read_text("utf-8"); kept = grid_of(big_page)
        hidden = [r["label"] for r in rows if r["label"] not in {k["label"] for k in kept}]
        s.chk(all(r["size"] >= 60 for r in kept) and len(kept) < len(rows) and all(h in big_page for h in hidden), "cohorts under --min-cohort withheld and named")

        for tag, csv_lines, extra, msg in (("baddate", ["A;05.01.2026", "B;2026-01-02"], ("--min-cohort", "1"), "YYYY-MM-DD"),
                                           ("badcol", None, ("--id", "FinnesIkke"), "FinnesIkke"), ("toobig", None, ("--min-cohort", "100000"), "largest holds"),
                                           ("maxp", None, ("--max-periods", "999"), "--max-periods"), ("week", ["A;2026-01", "B;2026-01-05"], ("--period", "week"), "full date")):
            src = DATA if csv_lines is None else work / f"{tag}.csv"
            if csv_lines is not None:
                src.write_text("Kunde;Dato\n" + "\n".join(csv_lines) + "\n", "utf-8")
            r = call_builder("build_cohort", build_args(src, work / f"{tag}.html", *extra))
            s.chk(r.returncode != 0 and msg in r.stderr, f"refuses {tag}")

        s.chk(out.read_bytes() == PAGE.read_bytes(), "pinned rebuild matches committed example byte for byte")
        s.chk("<script" not in page.lower(), "page carries no script")
        en_out = work / "en.html"; call_builder("build_cohort", build_args(DATA, en_out, lang="en"))
        check_en_clean(s, en_out.read_text("utf-8"), ("Kohort", "personer", "Ikke mulig", "Slik er"))

        # Five mutations
        m1, m2, m3, m4, m5 = (work / f"m{i}.html" for i in range(1, 6))
        call_mutated("build_cohort", [("first = min(periods_map)", "first = max(periods_map)")], build_args(DATA, m1))
        s.chk({r["label"]: r for r in grid_of(m1.read_text("utf-8"))}.get(own[0]["label"], {}).get("cells") != rows[0]["cells"], "mutation 1: last-period cohort caught")
        call_mutated("build_cohort", [('pct_txt = pct_str(share_pct(cnt, row["size"]))', 'pct_txt = pct_str(share_pct(cnt, row["size"] * 2))')], build_args(DATA, m2))
        s.chk(any(c and c["pct"] != pct_of(c["count"], r["size"]) for r, mr in zip(rows, grid_of(m2.read_text("utf-8"))) for c in mr["cells"]), "mutation 2: wrong share denominator caught")
        call_mutated("build_cohort", [("cells.append('<td class=\"future\"></td>')", "cells.append('<td style=\"background:#eee;color:#000\">0<span class=\"pc\">0 %</span></td>')")], build_args(DATA, m3))
        mp3 = m3.read_text("utf-8")
        s.chk(mp3.count('<td class="future"></td>') == 0 and mp3.count("<td") == page.count("<td"), "mutation 3: zeroed future cells caught")
        call_mutated("build_cohort", [("counts[offset] = counts.get(offset, 0) + 1", "counts[offset] = counts.get(offset, 0) + 2")], build_args(twice, m4, "--min-cohort", "1"))
        s.eq("mutation 4: double-counted returners caught", grid_of(m4.read_text("utf-8"))[0]["cells"][1]["count"], 4)
        call_mutated("build_cohort", [('return ink_on(fill, "#0a0a0a", "#ffffff")', 'return "#0a0a0a"')], build_args(DATA, m5))
        s.chk(min(contrast(c["ink"], c["fill"]) for r in grid_of(m5.read_text("utf-8")) for c in r["cells"] if c) < 4.5, "mutation 5: low-contrast ink caught")
    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
