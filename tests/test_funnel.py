#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The funnel: distinct counts, stage nesting, width-only scaling, conversion rates, and mutations."""
from __future__ import annotations

import csv
import pathlib
import re
import tempfile

from _harness import ROOT, Suite, call_builder, call_mutated, check_en_clean, num, table_rows
import build_funnel as B  # noqa: E402
from verify_standalone_core import check_self_contained  # noqa: E402

EXAMPLE = ROOT / "examples" / "42-funnel"
DATA = EXAMPLE / "soknader.csv"
PAGE = EXAMPLE / "tratt.html"
STAGES = ["Mottatt", "Vurdert", "Innstilt", "Utbetalt"]

BAR = re.compile(r'<rect class="fn-bar" x="([\d.]+)" y="([\d.]+)" width="([\d.]+)" height="([\d.]+)"')


def build_args(data: pathlib.Path, out: pathlib.Path, *extra: str,
               stages: str = ",".join(STAGES), lang: str = "nb") -> list[str]:
    return ["--data", str(data), "--id", "Soknadsnr", "--stage", "Status", "--stages", stages,
            "--title", "Søknader gjennom behandlingen",
            "--source", "Syntetisk eksempeldata (soknader.csv)",
            "--requested-by", "Saksbehandlingen", "--lang", lang, "--out", str(out), *extra]


def texts_of(page: str, cls: str) -> list[str]:
    return [re.sub(r"<[^>]+>", "", m).strip()
            for m in re.findall(rf'<text class="{cls}"[^>]*>(.*?)</text>', page, re.S)]


def main() -> int:
    s = Suite()
    ids: dict[str, set[str]] = {st: set() for st in STAGES}
    with DATA.open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            ids[row["Status"].strip()].add(row["Soknadsnr"].strip())
    counts = [len(ids[st]) for st in STAGES]
    records = len({r for st_ids in ids.values() for r in st_ids})

    with tempfile.TemporaryDirectory() as raw:
        work = pathlib.Path(raw)
        out = work / "fn.html"
        done = call_builder("build_funnel", build_args(DATA, out))
        s.chk(done.returncode == 0, "the builder exits 0", done.stderr[-200:])
        page = out.read_text(encoding="utf-8")

        s.chk(f"records       : {records} distinct" in done.stdout, "build prints distinct record count")
        s.eq("every bar carries distinct count", [int(num(t)) for t in texts_of(page, "fn-count")], counts)
        s.chk(not any(ids[a] - ids[b] for b, a in zip(STAGES, STAGES[1:])) and counts == sorted(counts, reverse=True),
              "stages are nested and counts never grow")

        bars = [(float(x), float(y), float(w), float(h)) for x, y, w, h in BAR.findall(page)]
        s.eq("one bar per stage with uniform height", (len(bars), len({b[3] for b in bars})), (len(STAGES), 1))
        s.chk(all(abs(b[2] - n / counts[0] * B.LONGEST) <= 0.6 and abs(b[0] - bars[0][0]) < 0.01
                  for b, n in zip(bars, counts)), "width alone carries count from shared left edge")

        figs = texts_of(page, "fn-fig")
        firsts = [num(t) for t in figs if "\u00b7" not in t]
        rest = [t for t in figs if "\u00b7" in t]
        s.chk(all(abs(f - c / counts[0] * 100) < 0.051 for f, c in zip(firsts, counts)), "share of first stage exact")
        s.eq("previous-stage share omitted on first stage", len(rest), len(STAGES) - 1)
        s.chk(all(abs(num(t.split("\u00b7")[0]) - counts[i] / counts[i - 1] * 100) < 0.051
                  and abs(num(t.split("\u2212")[-1]) - (counts[i - 1] - counts[i])) < 0.01
                  for i, t in enumerate(rest, 1)), "previous-stage share and lost count exact")

        tbl = table_rows(page)
        s.eq("table counts match drawing", [int(num(r[1])) for r in tbl], counts)

        losses = [(counts[i - 1] - counts[i]) / counts[i - 1] for i in range(1, len(STAGES))]
        wi = losses.index(max(losses))
        worst_txt = re.sub(r"<[^>]+>", "", re.search(r'<p class="worst">(.*?)</p>', page, re.S).group(1)).strip()
        s.chk(STAGES[wi] in worst_txt and STAGES[wi + 1] in worst_txt
              and f"{counts[wi] - counts[wi + 1]:,}".replace(",", "\u00a0") in worst_txt,
              "worst step names both stages and lost count")

        unnested = work / "unnested.csv"
        unnested.write_text("Soknadsnr,Status\nA,Mottatt\nA,Vurdert\nA,Innstilt\nB,Mottatt\nB,Vurdert\n"
                            "C,Innstilt\nC,Utbetalt\nD,Mottatt\nD,Vurdert\nD,Innstilt\n", encoding="utf-8")
        ru = call_builder("build_funnel", build_args(unnested, work / "u.html"))
        s.chk(ru.returncode != 0 and "reach 'Innstilt' without reaching 'Vurdert'" in ru.stderr,
              "unnested extract refused naming pair")
        u_ok = work / "u2.html"
        call_builder("build_funnel", build_args(unnested, u_ok, "--allow-skips"))
        warned = u_ok.read_text(encoding="utf-8")
        s.chk('class="warn"' in warned and "Innstilt uten å ha nådd Vurdert" in warned,
              "--allow-skips renders warning naming pair")

        for tag, csv_txt, stg, msg in (
            ("omitted", None, "Mottatt,Vurdert,Innstilt", "does not name"),
            ("one", None, "Mottatt", "needs at least two stages"),
            ("twice", None, "Mottatt,Vurdert,Vurdert,Utbetalt", "names the same stage twice"),
            ("many", None, ",".join(f"Trinn{i}" for i in range(B.MAX_STAGES + 1)), "without the names running together"),
            ("empty", "Soknadsnr,Status\nA,Mottatt\nA,Vurdert\nA,Innstilt\n", ",".join(STAGES), "A funnel that stops"),
            ("noid", "Soknadsnr,Status\n,Mottatt\nA,Mottatt\nA,Vurdert\n", ",".join(STAGES), "cannot be counted at any stage"),
        ):
            src = DATA if csv_txt is None else work / f"{tag}.csv"
            if csv_txt is not None:
                src.write_text(csv_txt, encoding="utf-8")
            r = call_builder("build_funnel", build_args(src, work / f"{tag}.html", stages=stg))
            s.chk(r.returncode != 0 and msg in r.stderr, f"refuses {tag}")

        dup = work / "dup.csv"
        dup.write_text("Soknadsnr,Status\nA,Mottatt\nA,Mottatt\nA,Vurdert\nA,Innstilt\nA,Utbetalt\n"
                       "B,Mottatt\nB,Vurdert\nB,Innstilt\nB,Utbetalt\n", encoding="utf-8")
        dup_out = work / "dup.html"
        call_builder("build_funnel", build_args(dup, dup_out))
        dup_page = dup_out.read_text(encoding="utf-8")
        s.chk([int(num(t)) for t in texts_of(dup_page, "fn-count")] == [2, 2, 2, 2]
              and "1 dupliserte rad" in dup_page, "duplicate row counted once and disclosed")

        s.chk(out.read_bytes() == PAGE.read_bytes(), "pinned rebuild matches committed example byte for byte")
        s.chk("<script" not in page.lower() and check_self_contained(page)[0], "script-free and self-contained")
        en_out = work / "en.html"
        call_builder("build_funnel", ["--data", str(DATA), "--id", "Soknadsnr", "--stage", "Status",
                                      "--stages", ",".join(STAGES), "--title", "Applications",
                                      "--source", "Synthetic example data", "--lang", "en", "--out", str(en_out)])
        check_en_clean(s, en_out.read_text(encoding="utf-8"), ("Trinn", "Antall", "Selvstendig", "største fallet"))

        # Mutations: sqrt width exaggeration, wrong share denominator, wrong lost baseline, and removed nesting guard.
        m1 = work / "m1.html"
        call_mutated("build_funnel", [('width = max(step["n"] / top * LONGEST, 3.0)',
                                       'width = max((step["n"] / top) ** 0.5 * LONGEST, 3.0)')],
                     build_args(DATA, m1))
        s.chk(any(abs(float(w) - n / counts[0] * B.LONGEST) > 0.6
                  for (_, _, w, _), n in zip(BAR.findall(m1.read_text(encoding="utf-8")), counts)),
              "mutation 1: area-scaled width caught")

        m2 = work / "m2.html"
        call_mutated("build_funnel", [('"of_previous": (st["n"] / previous) if previous else 0.0,',
                                       '"of_previous": (st["n"] / first) if previous else 0.0,')],
                     build_args(DATA, m2))
        rest2 = [num(t.split("\u00b7")[0]) for t in texts_of(m2.read_text(encoding="utf-8"), "fn-fig") if "\u00b7" in t]
        s.chk(any(abs(a - counts[i] / counts[i - 1] * 100) > 0.051 for i, a in enumerate(rest2, 1)),
              "mutation 2: wrong previous-share denominator caught")

        m3 = work / "m3.html"
        call_mutated("build_funnel", [('"lost": (previous - st["n"]) if i else 0,',
                                       '"lost": (first - st["n"]) if i else 0,')],
                     build_args(DATA, m3))
        rest3 = [t for t in texts_of(m3.read_text(encoding="utf-8"), "fn-fig") if "\u00b7" in t]
        s.chk(abs(num(rest3[-1].split("\u2212")[-1]) - (counts[-2] - counts[-1])) > 0.01,
              "mutation 3: wrong lost baseline caught")

        m4 = work / "m4.html"
        r4 = call_mutated("build_funnel", [("if skips and not args.allow_skips:", "if False:")],
                          build_args(unnested, m4))
        s.chk(r4.returncode == 0 and 'class="warn"' in m4.read_text(encoding="utf-8"),
              "mutation 4: removed nesting guard lets bad file build")

    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
