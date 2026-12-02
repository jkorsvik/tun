#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""test_review_roundtrip.py — review layer, TUN-REVIEW 1 parser, resolution, and browser flow."""
from __future__ import annotations

import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
DATA = ROOT / "examples" / "01-hello-dashboard" / "salgsdata.csv"
AVVIK = ROOT / "examples" / "32-rows-register" / "avvik.csv"
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(ROOT / "tests"))

import read_review  # noqa: E402
from _harness import RunResult, Suite, call_builder  # noqa: E402


def build(out: pathlib.Path, *extra: str) -> RunResult:
    return call_builder("build_dashboard", [
        "--data", str(DATA), "--title", "Salg per region og produkt 2026",
        "--dimension", "Produkt", "--measure", "Belop", "--time", "Maaned",
        "--filters", "Region,Produkt,Kanal", "--source", "Eksempeldata (syntetisk) — salgsdata.csv",
        "--requested-by", "Prosjekteier", "--out", str(out), *extra], epoch="1761300000")


def build_register(out: pathlib.Path, *extra: str) -> RunResult:
    return call_builder("build_register", [
        "--data", str(AVVIK), "--title", "Avvik per enhet",
        "--columns", "Enhet,Status,Dager,Belop", "--numeric", "Dager,Belop",
        "--group-by", "Enhet", "--sort", "Dager", "--desc",
        "--source", "Syntetisk eksempeldata (avvik.csv)", "--requested-by", "Kvalitet",
        "--out", str(out), *extra], epoch="1792836000")


def payload(**over) -> str:
    hdr = {"artefact": "Salg per region og produkt 2026", "file": "annotert.html",
           "built": over.get("built", "2026-10-24 09:00 UTC"), "rows": "776",
           "source": "Eksempeldata (syntetisk) — salgsdata.csv",
           "keys": "Maaned, Region, Produkt, Kanal", "measure": "Belop"}
    out = ["TUN-REVIEW 1", *(f"{k}: {v}" for k, v in hdr.items())]
    for row, val, comment in over.get("blocks", [("2026-01 | Oslo | Boliglån | Nettbank", "4 664 226", "Dobbelt av det vi solgte.")]):
        out += ["--", f"row: {row}", f"value: {val}", f"comment: {comment}"]
    return "\n".join(out) + "\n"


def main() -> int:
    s = Suite()
    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        plain, note = tmp / "plain.html", tmp / "annotert.html"
        s.chk(build(plain).returncode == 0 and build(note, "--annotate").returncode == 0, "dashboard builds succeed")
        p_txt, page = plain.read_text("utf-8"), note.read_text("utf-8")

        s.chk("TUN-REVIEW 1" not in p_txt and 'id="annotate-toggle"' not in p_txt, "without --annotate no layer")
        s.chk("TUN-REVIEW 1" in page and "keys: Maaned, Region, Produkt, Kanal" in page
              and page.index(".annotate-bar{display:none}") < page.index("</head>")
              and page.index('id="annotate-toggle"') < page.index("</body>")
              and "row: 2026-01 | Oslo | Boliglån | Nettbank" in page, "annotated dashboard structure & sample row")
        first = note.read_bytes()
        build(note, "--annotate")
        s.eq("annotated dashboard reproducible", note.read_bytes(), first)

        ident, blocks, _ = read_review.parse_payload(payload())
        s.eq("plain block parses", (len(blocks), ident.get("keys")), (1, "Maaned, Region, Produkt, Kanal"))
        quoted = "\n".join("> " + ln if ln else ln for ln in payload().splitlines())
        s.eq("quoted block parses", read_review.parse_payload("Her er det:\n\n" + quoted)[1], blocks)
        wrapped = payload(blocks=[("2026-01 | Oslo | Boliglån | Nettbank", "4 664 226", "Dette tallet ser dobbelt ut.\nVi hadde to selgere.")])
        s.eq("wrapped comment joined", read_review.parse_payload(wrapped)[1][0]["comment"], "Dette tallet ser dobbelt ut. Vi hadde to selgere.")
        _, b2, w2 = read_review.parse_payload("Hei!\n\n" + payload() + "\nMvh Enhetsleder Nord\n")
        s.chk(b2[0]["comment"] == "Dobbelt av det vi solgte." and any("Enhetsleder" in w for w in w2), "greeting/signature ignored & warned")
        try:
            read_review.parse_payload("Bare en e-post")
            s.chk(False, "missing block raises")
        except ValueError as exc:
            s.chk("TUN-REVIEW 1" in str(exc), "missing block raises ValueError")
        s.chk(any("no comments" in w for w in read_review.parse_payload(payload(blocks=[]))[2]), "empty block warned")

        rep = lambda txt: read_review.report(note, txt)
        body, code = rep(payload(built=""))
        s.chk(code == 0 and "| same |" in body and "4 664 226" in body, "identical build resolves row & value")
        b_diff, _ = rep(payload(blocks=[("2026-01 | Oslo | Boliglån | Nettbank", "1", "Feil.")]))
        s.chk("**block says 1**" in b_diff and "differ from the file: **1**" in b_diff, "moved figure reported")
        b_miss, _ = rep(payload(blocks=[("2026-01 | Oslo | BSU | Nettbank", "1", "Mangler.")]))
        s.chk("**not found**" in b_miss and "no longer holds: **1**" in b_miss, "missing row reported")
        s.chk("value(s)" in rep(payload(blocks=[("2026-01 | Oslo | Boliglån", "1", "Faa.")]))[0], "arity mismatch reported")
        b_old, _ = rep(payload(built="2020-01-01 00:00 UTC"))
        s.chk("not the same build the reader looked at" in b_old and "2020-01-01" in b_old, "stale build flagged")
        b_col, _ = rep(payload(blocks=[("2026-01 | Oslo | Boliglån | Nettbank | nei", "1", "x")]).replace(
            "keys: Maaned, Region, Produkt, Kanal", "keys: Maaned, Region, Produkt, Kanal, FinnesIkke"))
        s.chk("has no column" in b_col, "unknown column reported")
        b_bad, c_bad = rep("ingenting")
        s.chk(c_bad == 2 and "Could not read" in b_bad, "invalid payload exits 2")
        s.chk("| same |" in rep(payload(blocks=[("2026-01 | Oslo | Boliglån | Nettbank", "", "Uten tall.")]))[0], "empty value comment placed")

        pair = tmp / "parr" / "p.html"
        pair.parent.mkdir()
        build(pair, "--annotate", "--mode", "paired")
        s.chk((pair.parent / "data.js").exists() and "| same |" in read_review.report(
            pair, payload(blocks=[("2026-01 | Oslo | Boliglån | Nettbank", "4 664 226", "Ok.")]))[0], "paired mode resolves via sidecar")

        reg_plain, reg = tmp / "reg-plain.html", tmp / "avvik.html"
        s.chk(build_register(reg_plain).returncode == 0 and build_register(reg, "--annotate").returncode == 0, "register builds succeed")
        regpage = reg.read_text("utf-8")
        s.chk('id="annotate-toggle"' not in reg_plain.read_text("utf-8") and "keys: Enhet, Status" in regpage
              and '"measure": ""' in regpage and '"cellAttr": "data-label"' in regpage, "register annotate config")
        rf = reg.read_bytes()
        build_register(reg, "--annotate")
        s.eq("annotated register reproducible", reg.read_bytes(), rf)
        r_art = read_review.artefact(reg)
        s.chk(len(r_art["data"]) > 100 and "Enhet" in r_art["data"][0], "reader loads register shape")

        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            s.chk(False, "playwright importable")
            return s.finish()

        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            ctx = browser.new_context(viewport={"width": 1280, "height": 900})
            pg = ctx.new_page()
            errs: list[str] = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(note.as_uri())
            pg.wait_for_selector("#tbl tbody tr")

            s.chk(pg.locator("#annotate-toggle").is_visible() and not pg.locator("#annotate-out").is_visible()
                  and pg.locator("#annotate-count").inner_text().strip() == "Ingen kommentarer", "initial annotate UI")
            pg.locator("#annotate-toggle").click()
            s.chk(pg.locator("#annotate-hint").is_visible() and pg.evaluate("document.body.classList.contains('annotate-on')"), "annotate toggled on")

            row = pg.locator("#tbl tbody tr").first
            cells = [row.locator("td").nth(i).inner_text().strip() for i in range(4)]
            measure = row.locator("td").nth(5).inner_text().strip()
            row.click()
            target = pg.locator("#annotate-target").inner_text()
            s.chk(pg.locator("#annotate-form").is_visible() and all(c in target for c in cells) and measure in target, "clicking row populates form")

            pg.locator("#annotate-add").click()
            s.chk(not pg.locator("#annotate-out").is_visible(), "empty comment refused")

            said = "Dette tallet ser dobbelt ut — vi hadde to selgere."
            pg.locator("#annotate-text").fill(said)
            pg.locator("#annotate-add").click()
            got = pg.locator("#annotate-payload").input_value()
            s.chk(pg.locator("#annotate-out").is_visible() and got.splitlines()[0] == "TUN-REVIEW 1"
                  and "keys: Maaned, Region, Produkt, Kanal" in got and ("row: " + " | ".join(cells)) in got
                  and f"value: {measure}" in got and f"comment: {said}" in got
                  and pg.locator("#annotate-count").inner_text().strip() == "1 kommentar", "browser block complete")

            body, code = rep(got)
            s.chk(code == 0 and "| same |" in body and said in body and "no longer holds: **0**" in body, "browser block resolves cleanly")
            s.chk(pg.locator("#tbl tbody tr.annotate-done").count() == 1, "commented row marked")
            pg.locator("#tbl thead th button").first.click()
            s.chk(pg.locator("#tbl tbody tr.annotate-done").count() == 1, "marker survives sort")

            pg.locator("#annotate-toggle").click()
            s.chk(not pg.evaluate("document.body.classList.contains('annotate-on')") and pg.locator("#annotate-out").is_visible(), "toggle off keeps block")
            pg.locator("#annotate-list button").first.click()
            s.chk(not pg.locator("#annotate-out").is_visible() and not errs, "comment removable & no errors")
            ctx.close()

            nctx = browser.new_context(java_script_enabled=False)
            np = nctx.new_page()
            np.goto(note.as_uri())
            sheet = np.locator("#annotate-sheet").inner_text()
            s.chk(np.locator("#annotate-sheet").is_visible() and not np.locator("#annotate-toggle").is_visible()
                  and "TUN-REVIEW 1" in sheet and "row: 2026-01 | Oslo" in sheet and "Kopier linjen" in sheet, "no-JS fallback sheet")
            nctx.close()

            rctx = browser.new_context(viewport={"width": 1280, "height": 900})
            rpg = rctx.new_page()
            errs2: list[str] = []
            rpg.on("pageerror", lambda e: errs2.append(str(e)))
            rpg.goto(reg.as_uri())
            rpg.wait_for_selector("#tbl tbody tr.grp")
            rpg.locator("#annotate-toggle").click()
            rpg.locator("#tbl tbody tr.grp").first.click()
            s.chk(not rpg.locator("#annotate-form").is_visible(), "group band does not open form")

            rec_row = rpg.locator("#tbl tbody tr:not(.grp)").first
            rcells = [rec_row.locator("td").nth(i).inner_text().strip() for i in range(2)]
            rec_row.click()
            s.chk(rpg.locator("#annotate-form").is_visible(), "register record opens form")
            rpg.locator("#annotate-text").fill("Status er feil: denne er lukket.")
            rpg.locator("#annotate-add").click()
            rgot = rpg.locator("#annotate-payload").input_value()
            s.chk(("row: " + " | ".join(rcells)) in rgot and "value:" not in rgot, "register block keys only")

            rbody, rcode = read_review.report(reg, rgot)
            s.chk(rcode == 0 and "| same" in rbody and "Dager=" in rbody and "Belop=" in rbody
                  and "narrowed by the figures" in rbody, "register block resolves & narrows by figures")

            rpg.locator("#q").fill("zzzz-ingenting")
            rpg.wait_for_function("document.querySelector('#count').textContent.trim().startsWith('0')", timeout=2500)
            rpg.locator("#tbl tbody tr").first.click()
            s.chk(not rpg.locator("#annotate-form").is_visible() and not errs2, "empty-search row ignored & no errors")
            rctx.close()
            browser.close()
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
