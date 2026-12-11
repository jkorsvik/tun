#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""KPI cards (--kpis / --measure-kind), sideways bar labels, and keyboard table sort."""
from __future__ import annotations

import contextlib
import json
import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import Suite, call_builder  # noqa: E402
import pw_pool  # noqa: E402

ENGINES = ("chromium", "firefox", "webkit")
QUARTERS, KINDS = ("2025-Q1", "2025-Q2", "2025-Q3", "2025-Q4"), ("Mat", "Reise", "Bolig")
LONG = ("Første kategori med et langt navn", "Andre kategori, også ganske lang", "Tredje kategori med langt navn",
        "Fjerde og femte samlet", "Sjette kategori i lista", "Syvende kategori her", "Åttende kategori", "Niende og siste")
SHORT = ("Alfa", "Beta", "Gamma", "Delta")
LEGACY_CARDS_NB = (
    '  const cards = [\n    { label: `Total ${META.measure}`, value: fmt(total) },\n'
    '    { label: "Antall rader", value: fmt(rows.length) },\n'
    '    { label: `Unike ${META.dimension}`, value: fmt(dims) },\n'
    '    { label: "Gjennomsnitt", value: fmt(avg) }\n  ];\n'
)
LABELS_JS = (
    "() => { const card = document.getElementById('chart1').closest('.card').getBoundingClientRect();"
    " return [...document.querySelectorAll('#chart1 text')].map(t => { const b = t.getBoundingClientRect(), ti = t.querySelector('title');"
    " return { text: [...t.childNodes].filter(n => n.nodeType === 3).map(n => n.data).join(''), title: ti ? ti.textContent : null,"
    " transform: t.getAttribute('transform') || '', box: [b.left, b.top, b.right, b.bottom],"
    " inCard: b.left >= card.left - 1 && b.right <= card.right + 1 && b.top >= card.top - 1 && b.bottom <= card.bottom + 1 }; }); }"
)

build = lambda data, out, *extra, measure="Kroner per person": call_builder(
    "build_dashboard", ["--data", str(data), "--title", "t", "--dimension", "Kategori", "--measure", measure,
                        "--out", str(out), "--source", "fixture", "--requested-by", "test", *extra])
cards = lambda page: [tuple(c) for c in page.evaluate(
    "() => [...document.querySelectorAll('#kpis .kpi')].map(k => [k.querySelector('.label').textContent, k.querySelector('.value').textContent])")]
overlaps = lambda a, b: a[0] < b[2] - 0.5 and b[0] < a[2] - 0.5 and a[1] < b[3] - 0.5 and b[1] < a[3] - 0.5
cat_labels = lambda page, names: [dict(t, name=(t["title"] if t["title"] is not None else t["text"]))
                                  for t in page.evaluate(LABELS_JS) if (t["title"] if t["title"] is not None else t["text"]) in names]


def nav(page, errs: list[str], path: pathlib.Path, w: int = 1280, h: int = 900) -> None:
    errs.clear(); page.set_viewport_size({"width": w, "height": h})
    page.goto(path.resolve().as_uri()); page.wait_for_selector("#kpis .kpi")


def case_k1(s: Suite, tmp: pathlib.Path, pages: dict) -> None:
    base, data, odd = {"Mat": 100, "Reise": 10, "Bolig": 1}, tmp / "k1.json", tmp / "k1-odd.json"
    data.write_text(json.dumps([{"Kategori": k, "Kvartal": q, "Kroner per person": base[k] * (i + 1)} for k in KINDS for i, q in enumerate(QUARTERS)], ensure_ascii=False), "utf-8")
    odd.write_text(json.dumps([{"Kategori": "Mat", "Kr <b>per</b> person": 5}]), "utf-8")
    tf = ("--time", "Kvartal", "--filters", "Kategori")
    outs = {k: tmp / f"k1-{k}.html" for k in ("legacy", "rate-nb", "rate-en", "amount", "picked", "odd")}

    for lbl, k, extra, d_in, m_in in (
        ("legacy", "legacy", tf, data, "Kroner per person"), ("rate nb", "rate-nb", (*tf, "--measure-kind", "rate"), data, "Kroner per person"),
        ("rate en", "rate-en", (*tf, "--measure-kind", "rate", "--lang", "en"), data, "Kroner per person"),
        ("amount", "amount", ("--measure-kind", "amount"), data, "Kroner per person"),
        ("picked", "picked", (*tf, "--kpis", "total,distinct"), data, "Kroner per person"), ("markup", "odd", ("--kpis", "total"), odd, "Kr <b>per</b> person"),
    ):
        r = build(d_in, outs[k], *extra, measure=m_in)
        s.chk(r.returncode == 0, f"K1: builds ({lbl})", r.stderr[-160:])
    s.chk(LEGACY_CARDS_NB in outs["legacy"].read_text("utf-8"), "K1: legacy cards code unchanged")

    for lbl, extra, needle in (
        ("mean refused for rate", (*tf, "--measure-kind", "rate", "--kpis", "total,mean"), "error: --kpis mean is the mean per row, which misleads for --measure-kind rate"),
        ("per_period without --time", ("--kpis", "per_period"), "error: --kpis per_period needs --time"),
        ("empty --kpis", (*tf, "--kpis", ","), "error: --kpis names no card"),
        ("unknown card", (*tf, "--kpis", "total,median"), "error: --kpis: unknown card 'median'. Choose from: total, distinct, per_period, mean, rows"),
    ):
        r = build(data, tmp / "k1-x.html", *extra)
        s.chk(r.returncode != 0 and needle in r.stderr, f"K1: {lbl}", r.stderr[-160:])

    if "chromium" not in pages:
        return
    page, errs = pages["chromium"]
    for tag, k, expected in (
        ("legacy", "legacy", [("Total Kroner per person", 1110), ("Antall rader", 12), ("Unike Kategori", 3), ("Gjennomsnitt", 92.5)]),
        ("rate nb", "rate-nb", [("Sum Kroner per person", 1110), ("Snitt per Kvartal", 277.5), ("Kategori (antall)", 3)]),
        ("rate en", "rate-en", [("Total Kroner per person", 1110), ("Average per Kvartal", 277.5), ("Kategori (count)", 3)]),
        ("amount", "amount", [("Sum Kroner per person", 1110), ("Kategori (antall)", 3), ("Snitt per rad", 92.5)]),
        ("picked", "picked", [("Sum Kroner per person", 1110), ("Kategori (antall)", 3)]), ("markup", "odd", [("Sum Kr <b>per</b> person", 5)]),
    ):
        nav(page, errs, outs[k]); fmt = lambda n: page.evaluate("n => META.numberFormat.format(n)", n)
        s.chk(cards(page) == [(l, fmt(v)) for l, v in expected], f"K1: cards match ({tag})")
        if tag == "rate nb":
            page.select_option("#f_Kategori", "Mat")
            s.chk(cards(page) == [("Sum Kroner per person", fmt(1000)), ("Snitt per Kvartal", fmt(250)), ("Kategori (antall)", fmt(1))], "K1: cards follow filter")
        s.chk(not errs, f"K1: no page errors ({tag})")


def case_l1(s: Suite, tmp: pathlib.Path, pages: dict) -> None:
    built = {}
    for name, names in (("long", LONG), ("short", SHORT)):
        d, out, n = tmp / f"l1-{name}.json", tmp / f"l1-{name}.html", len(names)
        d.write_text(json.dumps([{"Kategori": k, "Kvartal": q, "Kroner per person": (n - i) * 100 + j} for i, k in enumerate(names) for j, q in enumerate(QUARTERS)], ensure_ascii=False), "utf-8")
        s.chk(build(d, out, "--time", "Kvartal").returncode == 0, f"L1: builds ({name})"); built[name] = out
    for eng in (e for e in ENGINES if e in pages):
        page, errs = pages[eng]
        nav(page, errs, built["long"]); lbls = cat_labels(page, LONG)
        clash = [1 for i, a in enumerate(lbls) for b in lbls[i + 1:] if overlaps(a["box"], b["box"])]
        s.chk(sorted(t["text"] for t in lbls) == sorted(LONG) and not any("rotate" in t["transform"] for t in lbls)
              and [t["name"] for t in sorted(lbls, key=lambda t: t["box"][1])] == list(LONG) and not clash and all(t["inCard"] for t in lbls) and not errs,
              f"L1 [{eng}]: wide full unrotated ordered clear labels")
        nav(page, errs, built["long"], 375, 800); lbls = cat_labels(page, LONG)
        bad = [t for t in lbls if t["text"] != t["name"] and not (t["text"].endswith("…") and t["name"].startswith(t["text"][:-1]))]
        clash = [1 for i, a in enumerate(lbls) for b in lbls[i + 1:] if overlaps(a["box"], b["box"])]
        ticks = [t for t in page.evaluate(LABELS_JS) if t["text"] not in LONG and t["title"] is None]
        tclash = [1 for i, a in enumerate(ticks) for b in ticks[i + 1:] if overlaps(a["box"], b["box"])]
        widest, chart = page.evaluate("[Math.max(...[...document.querySelectorAll('#chart1 rect.bar')].map(r => r.getBoundingClientRect().width)), document.getElementById('chart1').getBoundingClientRect().width]")
        s.chk(len(lbls) == len(LONG) and not bad and not clash and all(t["inCard"] for t in lbls) and len(ticks) >= 2 and not tclash and widest >= chart / 3 and not errs,
              f"L1 [{eng}]: phone tooltip, clear ticks, >=1/3 bar width")
        nav(page, errs, built["short"]); lbls = cat_labels(page, SHORT)
        xs = page.evaluate("() => [...document.querySelectorAll('#chart1 rect.bar')].map(r => +r.getAttribute('x'))")
        s.chk(len(set(xs)) == len(SHORT) and sorted(t["text"] for t in lbls) == sorted(SHORT) and not errs, f"L1 [{eng}]: short names upright")


def case_t1(s: Suite, tmp: pathlib.Path, pages: dict) -> None:
    data, out = tmp / "t1.csv", tmp / "t1.html"
    data.write_text("Kategori,Maaned,Kroner per person\nMat,2026-01,120\nReise,2026-01,90\nBolig,2026-01,300\nMat,2026-02,140\n", "utf-8")
    build(data, out, "--time", "Maaned"); s.chk(out.is_file(), "T1: fixture builds")
    for eng, (page, errs) in pages.items():
        nav(page, errs, out)
        head = page.evaluate("() => [...document.querySelectorAll('#tbl thead th')].map(th => ({sort: th.getAttribute('aria-sort'), btn: !!th.querySelector('button'), h: th.querySelector('button')?.getBoundingClientRect().height || 0}))")
        sc = [c["sort"] for c in head if c["sort"] != "none"]
        before, bsort = page.eval_on_selector_all("#tbl tbody tr td:first-child", "els => els.map(e => e.textContent)"), page.eval_on_selector("#tbl thead th", "e => e.getAttribute('aria-sort')")
        page.locator("#tbl thead th button").first.focus(); page.keyboard.press("Enter")
        after, asort = page.eval_on_selector_all("#tbl tbody tr td:first-child", "els => els.map(e => e.textContent)"), page.eval_on_selector("#tbl thead th", "e => e.getAttribute('aria-sort')")
        s.chk(all(c["btn"] and c["h"] >= 43.5 for c in head) and len(sc) == 1 and sc[0] in ("ascending", "descending") and before != after and asort in ("ascending", "descending") and asort != bsort and not errs,
              f"T1 [{eng}]: keyboard sort & 44px button headers")
        parsed = page.evaluate("""() => ({
            en: parseNum('1,234.56'), nb: parseNum('1.234,56'), pct: parseNum('1 234,50%'),
            rows: parseCSV('Produkt,Note,Belop\\n"A","line1\\nline2","1,234.56"\\n"B","ok","2,000.00"')
        })""")
        s.chk(parsed["en"] == 1234.56 and parsed["nb"] == 1234.56 and parsed["pct"] == 1234.5
              and len(parsed["rows"]) == 2 and parsed["rows"][0]["Note"] == "line1\nline2"
              and parsed["rows"][0]["Belop"] == 1234.56,
              f"T1 [{eng}]: parseNum('1,234.56') and multiline parseCSV", str(parsed))


def main() -> int:
    s, has_pw = Suite(), pw_pool.activate()
    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        if not has_pw:
            for c in (case_k1, case_l1, case_t1):
                c(s, tmp, {})
        else:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                browsers, pages = [], {}
                try:
                    for name in ENGINES:
                        with contextlib.suppress(Exception):
                            b = getattr(p, name).launch(); browsers.append(b); pg, errs = b.new_page(), []
                            pg.on("pageerror", lambda e, errs=errs: errs.append(str(e))); pages[name] = (pg, errs)
                    for c in (case_k1, case_l1, case_t1):
                        c(s, tmp, pages)
                finally:
                    for b in browsers:
                        b.close()
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
