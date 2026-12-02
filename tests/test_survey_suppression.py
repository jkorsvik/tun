#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Survey suppression tests: k-anonymity floor, mutation threshold, respondent PII drop, and browser filter."""
from __future__ import annotations

import json, pathlib, re, sys, tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import Suite, call_builder  # noqa: E402

CSV = ("Enhet,Rolle,Navn,Sporsmal,Svar\n"
       + "".join(f"Nord,Fag,{n} Nordmann,Q1,{a}\n" for n, a in (
           ("Anna", "5 Helt enig"), ("Bjorn", "5 Helt enig"), ("Carl", "5 Helt enig"),
           ("Dina", "4 Enig"), ("Erik", "4 Enig"), ("Frida", "5 Helt enig"),
           ("Gunn", "5 Helt enig"), ("Hans", "5 Helt enig"), ("Ivar", "4 Enig")))
       + "Nord,Fag,Anna Nordmann,Q2,3 Verken\nNord,Fag,Bjorn Nordmann,Q2,3 Verken\n"
       + "".join(f"Sør,Fag,{n} Sor, Q1,{a}\n" for n, a in (
           ("Jon", "1 Helt uenig"), ("Kim", "1 Helt uenig"), ("Lea", "2 Uenig"), ("Mo", "2 Uenig"), ("Nil", "2 Uenig"))))


def build(tmp: pathlib.Path, name: str, extra: list[str] | None = None) -> tuple[pathlib.Path, str]:
    data = tmp / f"{name}.csv"
    if not data.exists():
        data.write_text(CSV, "utf-8")
    target = tmp / f"{name}.html"
    r = call_builder("build_survey_dashboard", ["--data", str(data), "--title", "Test", "--segments", "Enhet",
                                                "--source", "synthetic test data", "--requested-by", "Test", "--out", str(target), *(extra or [])])
    return target, (r.stdout + r.stderr) if r.returncode else ""


def main() -> int:
    s = Suite()
    with tempfile.TemporaryDirectory(prefix="tun-survey-") as td:
        tmp = pathlib.Path(td)
        page, err = build(tmp, "plain")
        s.chk(page.is_file(), "builder writes survey page", err[:200])
        html = page.read_text("utf-8")
        ids = re.findall(r"<h2>(Q\d)</h2>", html)
        q1, q2 = (html.split(f"<h2>{q}</h2>", 1)[1].split("</section>", 1)[0] for q in ("Q1", "Q2"))
        s.chk("Q1" in ids and "Q2" in ids and "supp" in q2 and "suppressed_head" not in html and ("Ikke vist" in q2 or "Not shown" in q2),
              "Q2 withheld with reason, no raw token")
        s.eq("Q1 hides 3 options under threshold", q1.count('<i class="hidden">'), 3)

        p3, _ = build(tmp, "min3", ["--min-cell", "3"])
        p10, _ = build(tmp, "min10", ["--min-cell", "10"])
        ten = p10.read_text("utf-8")
        q1_ten = ten.split("<h2>Q1</h2>", 1)[1].split("</section>", 1)[0]
        s.chk(p3.read_text("utf-8") != html and ten != html, "--min-cell 3 and 10 change output")
        s.chk("supp" not in q1_ten and q1_ten.count('<i class="hidden">') == len(re.findall(r"<li>", q1_ten))
              and "supp" in ten.split("<h2>Q2</h2>", 1)[1].split("</section>", 1)[0], "--min-cell 10 keeps Q1, hides options under 10, keeps Q2 withheld")

        s.chk(not any(n in html for n in ("Anna Nordmann", "Bjorn Nordmann", "Nil Sor", "Navn")), "respondent names and Navn header dropped")
        data = json.loads(re.search(r"var SURVEY = (\{.*?\});\n", html, re.S).group(1))
        s.eq("payload keys", set(data), {"questions", "options", "segments", "segmentValues", "rows", "minCell"})
        s.chk(data["segments"] == ["Enhet"] and data["minCell"] == 5 and all(len(r) == 3 for r in data["rows"]), "payload carries segment & minCell=5")

        from playwright.sync_api import sync_playwright
        errs: list[str] = []
        with sync_playwright() as p:
            browser = p.chromium.launch()
            pg = browser.new_page(viewport={"width": 1366, "height": 1000})
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(page.resolve().as_uri()); pg.wait_for_selector("section.q")  # noqa: E702
            static_ans = pg.inner_text("#kpis").split("\n")[1]
            pg.select_option("#s0", label="Nord")
            filtered, cards = pg.inner_text("#kpis").split("\n")[1], pg.locator("section.q").count()
            pg.click("#reset")
            restored = pg.inner_text("#kpis").split("\n")[1]
            browser.close()
        s.chk(not errs and filtered != static_ans and cards >= 1 and restored == static_ans, "browser filter updates count and reset restores")
    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
