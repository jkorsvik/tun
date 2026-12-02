#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Independent checks for the CSV-driven task space, including three mutation controls."""
from __future__ import annotations

import csv, json, pathlib, re, sys, tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import PIN, ROOT, Suite, call_builder  # noqa: E402

DATA = ROOT / "examples" / "55-task-space" / "trinn.csv"
ARTEFACT = ROOT / "examples" / "55-task-space" / "arbeidsflyt.html"


def project(pos: list[float]) -> tuple[float, float]:
    x, y, z = pos
    return round(400 + x * 110 + z * 35, 1), round(205 - y * 82 + z * 24, 1)


def audit(page: str, rows: list[dict]) -> None:
    m = re.search(r"var tasks=(.*?),root=document\.documentElement", page, re.S)
    assert m is not None, "task payload is missing"
    tasks = json.loads(m.group(1))
    assert len(tasks) == len(rows) == 7, "the payload does not have all seven steps"
    for t, r in zip(tasks, rows):
        assert (t["step"], t["label"], t["text"], t["pos"]) == (
            r["Step"], r["Title_nb"], r["Description_nb"], [float(r[a]) for a in ("X", "Y", "Z")]
        ), "payload differs from CSV"
    circles = re.findall(r'<circle class="fb-node" cx="([\d.]+)" cy="([\d.]+)"', page)
    assert len(circles) == len(rows) and all((float(cx), float(cy)) == project([float(r[a]) for a in ("X", "Y", "Z")]) for (cx, cy), r in zip(circles, rows)), "fallback geometry differs from source coordinate"
    table = re.findall(r'<tr data-step="([^"]+)"><td>\d+</td><td>.*?</td><td>.*?</td>'
                       r'<td class="num" data-x="([^"]+)">.*?</td><td class="num" data-y="([^"]+)">.*?</td>'
                       r'<td class="num" data-z="([^"]+)">.*?</td></tr>', page, re.S)
    assert len(table) == len(rows) and all(st == r["Step"] and [float(x), float(y), float(z)] == [float(r[a]) for a in ("X", "Y", "Z")] for (st, x, y, z), r in zip(table, rows)), "table coordinate differs from CSV"
    assert 'document.documentElement.className += " js"' in page, "no-JS canary is missing"
    assert "html.js.no-webgl .fallback{display:block}" in page, "no-WebGL selector regressed"


def build(data: pathlib.Path, out: pathlib.Path, lang: str = "nb"):
    title = "Fra spørsmål til leser" if lang == "nb" else "From question to reader"
    source = "Syntetisk arbeidsflyt (trinn.csv)" if lang == "nb" else "Synthetic workflow (trinn.csv)"
    return call_builder("build_task_space", ["--data", str(data), "--step", "Step", "--label", "Title",
                                             "--description", "Description", "--x", "X", "--y", "Y", "--z", "Z",
                                             "--title", title, "--source", source, "--requested-by", "Prosjekteier",
                                             "--lang", lang, "--out", str(out)], epoch=PIN)


def write_variant(path: pathlib.Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["Step", "Title_nb", "Title_en", "Description_nb", "Description_en", "X", "Y", "Z"])
        w.writeheader(); w.writerows(rows)  # noqa: E702


def main() -> int:
    s = Suite()
    with DATA.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    page = ARTEFACT.read_text("utf-8")
    audit(page, rows)
    s.chk(True, "committed artefact passes full payload, SVG fallback, table, and canary audit")
    view, minimum = re.search(r'viewBox="0 0 (\d+) 410"', page), re.search(r'\.fallback-svg\{[^}]*min-width:([\d.]+)rem', page)
    s.chk(bool(view and minimum and float(minimum.group(1)) * 16 == int(view.group(1))), "fallback SVG min-width matches viewBox")

    with tempfile.TemporaryDirectory() as raw:
        work = pathlib.Path(raw)
        rebuilt, english = work / "rebuilt.html", work / "english.html"
        r1 = build(DATA, rebuilt)
        s.chk(r1.returncode == 0 and rebuilt.read_bytes() == ARTEFACT.read_bytes(), "pinned example is reproducible", r1.stderr[-200:])
        r2 = build(DATA, english, "en")
        en = english.read_text("utf-8") if english.exists() else ""
        s.chk(r2.returncode == 0 and 'lang="en"' in en and "Question" in en and "Start with the reader" in en, "English build uses English columns")

        dup = [dict(r) for r in rows]; dup[1]["Step"] = dup[0]["Step"]  # noqa: E702
        ovl = [dict(r) for r in rows]
        for a in ("X", "Y", "Z"):
            ovl[1][a] = ovl[0][a]
        out_r = [dict(r) for r in rows]; out_r[2]["X"] = "3.5"  # noqa: E702
        for name, variant, expected in (("duplicate step id", dup, "duplicate step id"),
                                        ("duplicate coordinate", ovl, "already occupies"),
                                        ("outside display volume", out_r, "outside [-3, 3]")):
            p = work / (name.replace(" ", "-") + ".csv")
            write_variant(p, variant)
            res = build(p, work / "refused.html")
            s.chk(res.returncode != 0 and expected in res.stderr, f"refusal: {name}", res.stderr[:120])

        for idx, (mut, exp) in enumerate((
            (page.replace('cx="136.0"', 'cx="999.0"', 1), "fallback geometry"),
            (page.replace('data-x="-2.4"', 'data-x="-9.9"', 1), "table coordinate"),
            (page.replace('document.documentElement.className += " js";', "", 1), "canary"),
        ), 1):
            s.chk(mut != page, f"mutation {idx} applied")
            try:
                audit(mut, rows)
                s.chk(False, f"mutation {idx} detected")
            except AssertionError as exc:
                s.chk(exp in str(exc), f"mutation {idx} caught ({exp})", str(exc))

    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for width, height in ((1280, 900), (390, 844)):
            pg = browser.new_page(viewport={"width": width, "height": height})
            errs: list[str] = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(ARTEFACT.as_uri(), wait_until="load")
            labels = pg.locator(".task-label")
            pg.locator(".task-label").nth(4).click()
            clipped = [i for i in range(labels.count())
                       if not ((b := labels.nth(i).bounding_box()) and b["width"] > 0 and b["x"] >= 0 and b["x"] + b["width"] <= width)]
            s.chk(labels.count() == 7 and pg.locator("#step-title").text_content() == "Kontroller"
                  and pg.evaluate("document.scrollingElement.scrollWidth <= innerWidth") and not clipped and not errs,
                  f"live view at {width}x{height}: 7 labels, selection, no overflow/clip/errors")
            pg.close()
        ctx = browser.new_context(java_script_enabled=False)
        pg = ctx.new_page(); pg.goto(ARTEFACT.as_uri())  # noqa: E702
        s.chk(pg.locator(".fallback-svg").is_visible() and pg.locator("tbody tr").count() == 7, "no-JS fallback & 7-row table")
        ctx.close()
        ctx = browser.new_context()
        ctx.add_init_script("const o=HTMLCanvasElement.prototype.getContext;HTMLCanvasElement.prototype.getContext=function(t,...a){return t==='webgl'?null:o.call(this,t,...a)}")
        pg = ctx.new_page(); pg.goto(ARTEFACT.as_uri())  # noqa: E702
        s.chk(pg.locator("html").evaluate("el => el.classList.contains('no-webgl')") and pg.locator(".fallback-svg").is_visible(), "no-WebGL fallback")
        ctx.close(); browser.close()  # noqa: E702
    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
