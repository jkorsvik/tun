#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Review layer on comparison artefacts: data-key identity, gone/added status, and mutation controls."""
from __future__ import annotations

import pathlib
import re
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "examples" / "33-comparison"))
sys.path.insert(0, str(ROOT / "tests"))

import generate_data  # noqa: E402
import read_review  # noqa: E402
from _harness import RunResult, Suite, call_builder  # noqa: E402


def build(before: pathlib.Path, after: pathlib.Path, out: pathlib.Path, *extra: str) -> RunResult:
    return call_builder("build_comparison", [
        "--before", str(before), "--after", str(after), "--key", "Region", "--value", "Omsetning",
        "--title", "Omsetning per region: september mot oktober", "--before-label", "September",
        "--after-label", "Oktober", "--meaning", "up",
        "--source", "Syntetisk eksempeldata (forrige.csv, denne.csv)",
        "--requested-by", "Innsikt", "--out", str(out), *extra])


def comment(page, selector: str, said: str) -> None:
    page.locator(selector).first.click()
    page.fill("#annotate-text", said)
    page.click("#annotate-add")


def main() -> int:
    s = Suite()
    with tempfile.TemporaryDirectory() as tmp:
        td = pathlib.Path(tmp)
        before, after = td / "forrige.csv", td / "denne.csv"
        generate_data.write(before, generate_data.BEFORE)
        generate_data.write(after, generate_data.AFTER)

        plain, annotated = td / "plain.html", td / "annotert.html"
        s.chk(build(before, after, plain).returncode == 0 and plain.is_file(), "plain build works")
        s.chk("TUN-REVIEW 1" not in plain.read_text("utf-8"), "layer off by default")
        s.chk(build(before, after, annotated, "--annotate").returncode == 0 and annotated.is_file(), "annotated build works")
        page_text = annotated.read_text("utf-8")
        s.chk(all(x in page_text for x in ("TUN-REVIEW 1", 'id="tbl"', 'data-col="delta"', 'data-key="Nordvest"')),
              "annotated markup has layer, table, delta col, and data-key")

        no_key = td / "utan-nokkel.html"
        no_key.write_text(page_text.replace('"keyAttr": "data-key"', '"keyAttr": ""'), "utf-8")

        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            s.chk(False, "playwright installed")
            return s.finish()

        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            pg = browser.new_page(viewport={"width": 1366, "height": 900})
            pg.goto(annotated.resolve().as_uri())
            pg.wait_for_selector("tbody tr")
            pg.click("#annotate-toggle")
            s.eq("one gone row", pg.locator('tr[data-status="gone"]').count(), 1)
            comment(pg, 'tr[data-status="gone"]', "Denne regionen forsvant fra oktober.")
            comment(pg, 'tr[data-status="added"]', "Ny region i oktober. Er den reell?")
            block = pg.input_value("#annotate-payload")

            pg.goto(no_key.resolve().as_uri())
            pg.wait_for_selector("tbody tr")
            pg.click("#annotate-toggle")
            comment(pg, 'tr[data-status="gone"]', "Denne regionen forsvant fra oktober.")
            bare = pg.input_value("#annotate-payload")
            browser.close()

        s.chk("row: Nordvest\n" in block and "Nordvest borte" not in block
              and "status: gone" in block and "status: added" in block,
              "block carries clean key and gone/added statuses")

        rep, code = read_review.report(annotated, block)
        s.chk(code == 0 and "not found" not in rep and "same (gone)" in rep and "(added)" in rep
              and "no longer holds: **0**" in rep and "differ from the file: **0**" in rep,
              "report resolves gone and added rows without false mismatch")

        s.chk("Nordvest borte" in bare and "not found" in read_review.report(annotated, bare)[0],
              "mutation 1: removing keyAttr leaks tag into key and breaks resolution")
        changed = re.sub(r"value: \u221288\s000", lambda _: "value: \u221299\u00a0000", block)
        m_rep, _ = read_review.report(annotated, changed)
        s.chk(changed != block and "**block says" in m_rep and "differ from the file: **1**" in m_rep,
              "mutation 2: altered figure caught and counted")
        ns_rep, _ = read_review.report(annotated, re.sub(r"^status: gone\n", "", block, flags=re.M))
        s.chk("(gone)" not in ns_rep, "mutation 3: removing status line removes (gone) mark")
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
