#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Comparison dashboard tests: key sums, deltas, added/gone, zero pct, escaping, i18n, and colours."""
from __future__ import annotations

import argparse
import csv
import json
import pathlib
import re
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
EX = ROOT / "examples" / "33-comparison"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(EX))
sys.path.insert(0, str(ROOT / "tests"))

import check_token_contrast as cc  # noqa: E402
import generate_data  # noqa: E402
import tun_tokens  # noqa: E402
from _harness import RunResult, Suite, call_builder  # noqa: E402


def seam_light(slot: str) -> str:
    css, _ = tun_tokens.load_token_css(auto_dark=True)
    r, g, b = cc.to_rgb(cc.resolve(cc.theme_vars(css, "light"), slot))
    return f"rgb({r}, {g}, {b})"


def build(out: pathlib.Path, before: pathlib.Path, after: pathlib.Path, *extra: str) -> RunResult:
    return call_builder("build_comparison", [
        "--before", str(before), "--after", str(after), "--key", "Region", "--value", "Omsetning",
        "--title", "Omsetning per region", "--before-label", "September", "--after-label", "Oktober",
        "--source", "Syntetisk eksempeldata", "--requested-by", "Innsikt", "--out", str(out), *extra])


def read_totals(path: pathlib.Path) -> dict[str, float]:
    totals: dict[str, float] = {}
    with path.open(newline="", encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            if k := (row.get("Region") or "").strip():
                totals[k] = totals.get(k, 0.0) + float(row["Omsetning"])
    return totals


def payload(page: str) -> dict:
    return json.loads(re.search(r"<script>window\.COMPARISON_DATA = (.*?);</script>", page, re.S).group(1))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engines", default="chromium")
    engines = [e.strip() for e in ap.parse_args(argv).engines.split(",") if e.strip()]
    s = Suite()

    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        BEFORE, AFTER = tmp / "forrige.csv", tmp / "denne.csv"
        generate_data.write(BEFORE, generate_data.BEFORE)
        generate_data.write(AFTER, generate_data.AFTER)

        nb = tmp / "nb.html"
        s.chk(build(nb, BEFORE, AFTER).returncode == 0, "builder runs")
        page = nb.read_text("utf-8")
        data = payload(page)
        before, after = read_totals(BEFORE), read_totals(AFTER)
        keys = set(before) | set(after)

        with BEFORE.open(newline="", encoding="utf-8-sig") as fh:
            s.eq("fixture shape", (len(data["rows"]), len(before), len(after), len(list(csv.DictReader(fh)))), (len(keys), 6, 6, 11))

        wrong = [r["k"] for r in data["rows"] for b, a in [(before.get(r["k"]), after.get(r["k"]))]
                 if (abs(r["d"] - (a - b)) > 1e-9 if (b is not None and a is not None)
                     else (r["s"] != "added" or abs(r["d"] - a) > 1e-9) if b is None
                     else (r["s"] != "gone" or abs(r["d"] + b) > 1e-9))]
        s.eq("every delta matches independent arithmetic", wrong, [])
        s.eq("deltas sum to total change", round(sum(after.values()) - sum(before.values()), 1),
             round(sum((r["d"] or 0) for r in data["rows"]), 1))

        states = {r["k"]: r["s"] for r in data["rows"]}
        s.chk(states.get("Sørvest") == "added" and states.get("Nordvest") == "gone"
              and "Sørvest" in page and "Nordvest" in page, "added & gone named and visible")

        zb, za, zout = tmp / "zb.csv", tmp / "za.csv", tmp / "z.html"
        zb.write_text("Region,Omsetning\nNord,0\nSør,100\n", "utf-8")
        za.write_text("Region,Omsetning\nNord,5\nSør,50\n", "utf-8")
        build(zout, zb, za)
        by = {r["k"]: r for r in payload(zout.read_text("utf-8"))["rows"]}
        s.chk(by["Nord"]["d"] == 5 and by["Nord"]["pct"] is None and round(by["Sør"]["pct"], 4) == -0.5,
              "zero denominator gives no pct; 100->50 is -50%")

        hb, ha, hout = tmp / "hb.csv", tmp / "ha.csv", tmp / "h.html"
        hb.write_text('Region,Omsetning\n"</script><b>x</b>",10\n', "utf-8")
        ha.write_text('Region,Omsetning\n"</script><b>x</b>",12\n', "utf-8")
        s.chk(build(hout, hb, ha).returncode == 0, "hostile key builds")
        hp = hout.read_text("utf-8")
        s.chk("</script><b>" not in hp and "\\u003c/script\\u003e" in hp and ("<b>x</b>" not in hp or "&lt;b&gt;" in hp),
              "hostile key escaped in JSON and markup")

        en = tmp / "en.html"
        s.chk(build(en, BEFORE, AFTER, "--lang", "en").returncode == 0, "English build runs")
        ep = en.read_text("utf-8")
        s.chk(all(w in ep for w in ("Before", "After", "Change", "Search the keys"))
              and not any(w in ep for w in ("Endring", "Nullstill", "Søk i nøklene")), "English chrome clean")

        good = tmp / "good.html"
        s.chk('data-meaning="none"' in page and build(good, BEFORE, AFTER, "--meaning", "up").returncode == 0, "verdict flag builds")
        gp = good.read_text("utf-8")
        s.chk('data-meaning="up"' in gp and "#dc2a2a" in gp and "#007b5e" in gp, "approved status tokens present")

        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            print("  ERROR: playwright is not installed")
            return 2

        url = nb.resolve().as_uri()
        with sync_playwright() as p:
            for eng in engines:
                browser = getattr(p, eng).launch()
                try:
                    nctx = browser.new_context(java_script_enabled=False, viewport={"width": 1366, "height": 900})
                    pl = nctx.new_page()
                    pl.goto(url)
                    s.chk(pl.locator("tbody tr").count() > 0 and "Sørvest" in pl.inner_text("tbody") and pl.locator("#nojs").is_visible(),
                          f"{eng}: no-JS view shows movers and note")
                    nctx.close()

                    ctx = browser.new_context(viewport={"width": 1366, "height": 900})
                    pg = ctx.new_page()
                    errs: list[str] = []
                    pg.on("pageerror", lambda e: errors_add(errs, e))
                    errors_add = lambda lst, err: lst.append(str(err))  # noqa: E731
                    pg.goto(url)
                    pg.wait_for_selector("tbody tr")
                    s.chk(not errs and pg.locator("tbody tr").count() == len(keys), f"{eng}: clean load with all keys")

                    pg.select_option("#show", "changed")
                    s.eq(f"{eng}: filter changed", pg.locator("tbody tr").count(), sum(1 for r in data["rows"] if r["s"] in ("up", "down")))
                    pg.select_option("#show", "all")
                    pg.select_option("#sort", "key")
                    s.chk(pg.locator("tbody tr td").first.inner_text().strip().startswith(sorted(keys)[0]), f"{eng}: sort by key")
                    pg.fill("#q", "Øst")
                    s.eq(f"{eng}: search narrows", pg.locator("tbody tr").count(), 1)
                    pg.fill("#q", "")
                    body = pg.inner_text("tbody")
                    s.chk("Sørvest" in body and "Nordvest" in body, f"{eng}: named keys survive reset")
                    s.eq(f"{eng}: neutral meaning uses equal colours",
                         pg.eval_on_selector("tbody tr td.delta.up", "n => getComputedStyle(n).color"),
                         pg.eval_on_selector("tbody tr td.delta.down", "n => getComputedStyle(n).color"))

                    judged = ctx.new_page()
                    judged.goto(good.resolve().as_uri())
                    judged.wait_for_selector("tbody tr")
                    s.eq(f"{eng}: --meaning up green", judged.eval_on_selector("tbody tr td.delta.up", "n => getComputedStyle(n).color"), seam_light("--ok"))
                    s.eq(f"{eng}: --meaning up red (--bad-ink)", judged.eval_on_selector("tbody tr td.delta.down", "n => getComputedStyle(n).color"), seam_light("--bad-ink"))
                    s.chk(seam_light("--bad-ink") != seam_light("--bad"), f"{eng}: --bad-ink distinct from --bad")
                    ctx.close()
                finally:
                    browser.close()
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
