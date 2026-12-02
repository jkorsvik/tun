#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The printable sheet: it builds, its numbers are the data's, and it is one page."""
from __future__ import annotations

import csv
import pathlib
import re
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _harness  # noqa: E402
import pw_pool  # noqa: E402
from verify_print import static_findings  # noqa: E402
from verify_standalone_core import check_self_contained  # noqa: E402

ROOT = _harness.ROOT
EXAMPLE = ROOT / "examples" / "37-printable-onepager"
DATA = EXAMPLE / "salgsdata.csv"
ARTEFACT = EXAMPLE / "ett-ark.html"


def build(out: pathlib.Path, *extra: str) -> _harness.RunResult:
    return _harness.call_builder("build_onepager", [
        "--data", str(DATA), "--title", "Salg per produkt, september 2026",
        "--dimension", "Produkt", "--measure", "Belop", "--period", "Maaned",
        "--source", "Syntetisk eksempeldata (salgsdata.csv)",
        "--requested-by", "Salgsavdelingen", "--out", str(out), *extra])


def source_totals() -> tuple[dict[str, float], dict[str, float]]:
    per: dict[str, dict[str, float]] = {}
    with DATA.open(encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            per.setdefault(row["Maaned"], {})
            per[row["Maaned"]][row["Produkt"]] = per[row["Maaned"]].get(row["Produkt"], 0.0) + float(row["Belop"])
    months = sorted(per)
    return per[months[-2]], per[months[-1]]


def visible(markup: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", markup).replace("\u00a0", " ")).strip()


def main() -> int:
    s = _harness.Suite()
    pw_pool.activate()
    before, latest = source_totals()
    total = sum(latest.values())
    change = 100.0 * (total - sum(before.values())) / sum(before.values())

    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = pathlib.Path(tmp)
        out = tmpdir / "sheet.html"
        run = build(out)
        s.chk(run.returncode == 0, "it builds", (run.stderr or run.stdout)[-400:])
        page = out.read_text("utf-8")
        text = visible(page)

        s.chk(f"{round(total):,}".replace(",", " ") in text or f"{round(total):,}".replace(",", "\u00a0") in text,
              "the total is the data's own sum", f"expected {total:,.0f}")
        s.chk(f"{abs(change):.1f} %" in text.replace("\u00a0", " "), "the change is measured against the period before", f"expected {change:+.1f} %")
        s.chk("2026-09" in text, "the sheet says which period it prints")
        s.chk("Forsikring" in text and "Boliglån" in text, "every category in the latest period is drawn")
        s.chk("Fondssparing" in text, "what moved names the biggest riser")
        s.chk("+38" in text.replace("\u2212", "-") and "\u2212" in text, "what moved carries both directions")

        s.eq("the period column is required to exist", build(tmpdir / "x.html", "--period", "FinnesIkke").returncode, 2)
        s.eq("--top is bounded", build(tmpdir / "y.html", "--top", "13").returncode, 2)
        three = build(tmpdir / "z.html", "--top", "3")
        bars_all = page.count('class="bar-row"')
        bars_three = (tmpdir / "z.html").read_text("utf-8").count('class="bar-row"') if three.returncode == 0 else -1
        s.chk(three.returncode == 0 and bars_all == 6 and bars_three == 3, "--top changes how many bars are drawn")

        s.chk(all(k in page for k in ("PROVENANCE", "Source data", "Extracted", "Built", "Requested by", "Rows")),
              "it names its source, extract, build and requester")
        s.chk(not re.search(r"<script[^>]+src=", page, re.I), "no script is loaded from a file")
        s.chk(check_self_contained(page)[0], "nothing is fetched over the network")
        s.chk(re.search(r"@page\s*{[^}]*size\s*:\s*A4", page, re.I) is not None, "the paper size is declared")
        s.chk(out.stat().st_size < 200 * 1024, "it stays small", f"{out.stat().st_size} bytes")

        first = out.read_bytes()
        build(out)
        s.chk(out.read_bytes() == first, "two builds of the same data agree byte for byte")

        en = tmpdir / "sheet-en.html"
        s.eq("the English build works too", build(en, "--lang", "en").returncode, 0)
        s.chk("Source:" in visible(en.read_text("utf-8")), "and it is in English")

        if not ARTEFACT.is_file():
            s.chk(False, "the committed artefact exists", str(ARTEFACT))
        else:
            ok = _harness.call_builder("verify_print", [str(ARTEFACT)])
            s.chk(ok.returncode == 0, "verify_print passes on the committed sheet", (ok.stdout or ok.stderr)[-400:])

        for label, fname, mutated, needle in (
            ("a sheet that grew past A4 is refused", "for-lang.html",
             page.replace("<footer>", '<div style="height:700px">mer</div><footer>'), "one page"),
            ("text under the floor is refused", "for-lite.html",
             page.replace("font-size:9pt", "font-size:6pt"), "type floor"),
            ("a remote resource is refused", "for-nett.html",
             page.replace("</head>", '<link rel="stylesheet" href="https://example.invalid/x.css"></head>'), "self-contained"),
        ):
            copy = tmpdir / fname
            copy.write_text(mutated, "utf-8")
            res = _harness.call_builder("verify_print", [str(copy)])
            s.eq(label, res.returncode, 1)
            s.chk(needle in res.stdout, f"  and the rule that fires is {needle}", res.stdout[-300:])

        probe = tmpdir / "remote-resource.html"
        for tag in ('<svg><image href="https://example.invalid/icon.png"/></svg>',
                    '<video src="https://example.invalid/clip.mp4"></video>',
                    '<embed src="https://example.invalid/doc.pdf">',
                    '<svg><use href="//example.invalid/shape.svg#x"/></svg>'):
            probe.write_text(page.replace("</body>", tag + "</body>"), "utf-8")
            s.eq("remote SVG/media is refused: " + tag.split()[0], [f["rule"] for f in static_findings(probe)], ["self-contained"])
        probe.write_text(page + '<a href="https://tun.community">Tún</a>', "utf-8")
        s.eq("a navigation link does not become a resource request", static_findings(probe), [])
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
