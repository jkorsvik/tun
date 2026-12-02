#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Row register tests: column drop, numeric sort, search, paging, group bands, escaping, no-JS."""
from __future__ import annotations

import argparse
import csv
import json
import pathlib
import re
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _harness  # noqa: E402
import pw_pool  # noqa: E402

CSV_IN = _harness.ROOT / "examples" / "32-rows-register" / "avvik.csv"


def build(out: pathlib.Path, *extra: str, data: pathlib.Path = CSV_IN) -> _harness.RunResult:
    return _harness.call_builder("build_register", [
        "--data", str(data), "--title", "Avvik 2026",
        "--columns", "Saksnummer,Enhet,Avvik,Mottatt,Status,Dager,Belop",
        "--numeric", "Dager,Belop", "--sort", "Dager", "--desc",
        "--source", "Syntetisk eksempeldata (avvik.csv)", "--requested-by", "Kvalitet", "--out", str(out), *extra])


def band_numbers(meta_text: str) -> tuple[int, list[float]]:
    parts = [p.strip() for p in meta_text.split("\u00b7")]
    sums = [float(d.replace(",", ".")) if (d := re.sub(r"[^0-9,.]", "", p.split(" ", 1)[-1])) else 0.0 for p in parts[1:]]
    return int(re.sub(r"[^0-9]", "", parts[0]) or 0), sums


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engines", default="chromium,webkit")
    engines = [e.strip() for e in ap.parse_args(argv).engines.split(",") if e.strip()]
    s = _harness.Suite()
    pw_pool.activate()

    with tempfile.TemporaryDirectory(prefix="tun-register-") as td:
        work = pathlib.Path(td); page = work / "register.html"
        s.chk(build(page).returncode == 0 and page.is_file(), "example builds")
        blob = page.read_text("utf-8")

        per_group, n_rows = {}, 0
        with CSV_IN.open(newline="", encoding="utf-8-sig") as fh:
            for row in csv.DictReader(fh):
                n_rows += 1
                acc = per_group.setdefault(row["Enhet"], [0, 0.0, 0.0])
                acc[0] += 1; acc[1] += float(row["Dager"] or 0); acc[2] += float(row["Belop"] or 0)

        dec = json.JSONDecoder()
        meta = dec.raw_decode(blob, blob.index("META = ") + 7)[0]
        rows = dec.raw_decode(blob, blob.index("ROWS = ") + 7)[0]
        s.chk(n_rows > 500 and (f"{n_rows:,}".replace(",", "\u00a0") in blob or f"{n_rows}" in blob)
              and '"Saksbehandler"' not in blob and "Saksbehandler" not in blob.split("<script>")[0]
              and meta["columns"] == ["Saksnummer", "Enhet", "Avvik", "Mottatt", "Status", "Dager", "Belop"]
              and meta["numeric"] == [5, 6] and len(rows) == n_rows and any(isinstance(r[5], (int, float)) for r in rows),
              "row count, column drop, order, and typed numeric JSON")

        lc = work / "long.csv"; lc.write_text("A,B\n" + "x" * 500 + ",1\n", "utf-8")
        for lbl, av, needle in (
            ("missing column", ["--data", str(CSV_IN), "--title", "x", "--columns", "Saksnummer,NotAColumn", "--out", str(work / "n.html")], "NotAColumn"),
            ("unshown --numeric", ["--data", str(CSV_IN), "--title", "x", "--columns", "Saksnummer,Dager", "--numeric", "Saksbehandler", "--out", str(work / "n.html")], "Saksbehandler"),
            ("overlong cell", ["--data", str(lc), "--title", "x", "--out", str(work / "n.html")], "paragraph"),
            ("unshown --group-by", ["--data", str(CSV_IN), "--title", "x", "--columns", "Saksnummer,Dager", "--group-by", "Enhet", "--out", str(work / "n.html")], "Enhet"),
        ):
            r = _harness.call_builder("build_register", av)
            s.chk(r.returncode == 2 and needle in r.stderr, f"refusal: {lbl}")

        grouped, plain = work / "grouped.html", work / "plain.html"
        s.chk(build(grouped, "--columns", "Saksnummer,Enhet,Status,Dager,Belop", "--numeric", "Dager,Belop", "--group-by", "Enhet", "--page-size", "250").returncode == 0, "grouped builds")
        build(plain, "--columns", "Saksnummer,Enhet,Status,Dager,Belop", "--numeric", "Dager,Belop")
        gblob, pblob = grouped.read_text("utf-8"), plain.read_text("utf-8")
        s.chk(dec.raw_decode(gblob, gblob.index("META = ") + 7)[0].get("groupCol") == 1
              and 'class="grp"' not in pblob and '"groupCol"' not in pblob, "grouping recorded and additive")

        sbands = re.findall(r'<tr class="grp"><th scope="colgroup" colspan="5"><span class="grpname">([^<]*)</span><span class="grpmeta">([^<]*)</span>', gblob)
        nm, mt = sbands[0]; cnt, sums = band_numbers(mt)
        s.chk(nm == "Drift" and cnt == per_group[nm][0] and abs(sums[0] - per_group[nm][1]) < 0.5 and abs(sums[1] - per_group[nm][2]) < 0.5, "static group band matches CSV counts & sums")

        hostile, hostile_out = work / "hostile.csv", work / "hostile.html"
        hostile.write_text('A,B\n<script>window.__x=1</script>,1\n"<img src=x onerror=1>",2\n', "utf-8")
        s.chk(_harness.call_builder("build_register", ["--data", str(hostile), "--title", "x", "--out", str(hostile_out)]).returncode == 0, "hostile CSV builds")
        hblob = hostile_out.read_text("utf-8")
        s.chk(hblob.count("</script>") == 2 and "u003cscript" in hblob, "hostile </script> escaped")

        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            nojs_done = False
            for eng in engines:
                browser = getattr(pw, eng).launch()
                ctx = browser.new_context(viewport={"width": 1366, "height": 900}); p = ctx.new_page()
                errors: list[str] = []; p.on("pageerror", lambda e: errors.append(str(e)))
                p.goto(page.as_uri()); p.wait_for_selector("#tbl tbody tr")
                s.eq(f"{eng}: open sort & size", (p.eval_on_selector_all("#tbl tbody tr", "e => e.length"),
                     p.eval_on_selector("#tbl tbody tr td:nth-child(6)", "e => e.textContent"),
                     p.eval_on_selector("#tbl thead th:nth-child(6)", "e => e.getAttribute('aria-sort')")), (meta["pageSize"], "120", "descending"))
                p.click("#tbl thead th:nth-child(6) button")
                vals = p.eval_on_selector_all("#tbl tbody tr td:nth-child(6)", "e => e.map(x => Number(x.textContent))")
                s.chk(vals[:3] == [1, 1, 1] and vals == sorted(vals), f"{eng}: numeric ascending sort")
                p.click("#tbl thead th:nth-child(6) button")
                s.eq(f"{eng}: sort restored", p.eval_on_selector("#tbl tbody tr td:nth-child(6)", "e => e.textContent"), "120")

                p.fill("#q", "Drift"); p.wait_for_function("document.querySelector('#count').textContent.includes('av')", timeout=2500)
                s.chk(0 < p.eval_on_selector_all("#tbl tbody tr", "e => e.length") <= meta["pageSize"], f"{eng}: search filters")
                p.fill("#q", "zzzzz"); p.wait_for_function("document.querySelector('#count').textContent.trim().startsWith('0')", timeout=2500)
                s.chk(any(w in p.eval_on_selector("#tbl tbody", "e => e.textContent") for w in ("Ingen rader", "No rows")), f"{eng}: empty search row")
                p.fill("#q", ""); p.wait_for_function("document.querySelector('#count').textContent.startsWith('1\\u201350')", timeout=2500)
                p.click("#next"); p.wait_for_function("document.querySelector('#count').textContent.startsWith('51\\u2013100')", timeout=2500)
                s.chk(not p.eval_on_selector("#prev", "e => e.disabled"), f"{eng}: paging")
                p.click("#reset"); p.wait_for_function("document.querySelector('#count').textContent.startsWith('1\\u201350')", timeout=2500)
                s.eq(f"{eng}: reset", p.eval_on_selector("#count", "e => e.textContent").split()[0], "1\u201350")

                p.set_viewport_size({"width": 320, "height": 720}); p.wait_for_timeout(30)
                fl = p.evaluate("() => ({sw: document.documentElement.scrollWidth - innerWidth, mf: Math.min(...[...document.querySelectorAll('body *')].filter(e => e.textContent.trim()).map(e => parseFloat(getComputedStyle(e).fontSize))), mt: Math.min(...[...document.querySelectorAll('button,input,select')].map(e => e.getBoundingClientRect().height).filter(Boolean))})")
                s.chk(fl["sw"] == 0 and fl["mf"] >= 14 and fl["mt"] >= 44 and not errors, f"{eng}: 320px & text/touch floors")

                p.set_viewport_size({"width": 1366, "height": 900}); p.goto(grouped.as_uri()); p.wait_for_selector("#tbl tbody tr.grp")
                bands = p.eval_on_selector_all("tbody tr.grp", "els => els.map(e => [e.querySelector('.grpname').textContent, e.querySelector('.grpmeta').textContent])")
                s.chk(len(bands) >= 2 and not [nm for nm, mt in bands for c, sm in [band_numbers(mt)] if c > per_group[nm][0] or abs(sm[0] - per_group[nm][1]) > 0.5], f"{eng}: live group bands")
                p.select_option("#size", "25"); p.click("#next")
                s.eq(f"{eng}: split group full count", band_numbers(p.eval_on_selector("tbody tr.grp .grpmeta", "e => e.textContent"))[0], per_group["Drift"][0])
                p.fill("#q", "Apen"); p.wait_for_function(f"() => !document.querySelector('tbody tr.grp .grpmeta').textContent.startsWith('{per_group['Drift'][0]}')", timeout=2500)
                nc = {nm: band_numbers(mt)[0] for nm, mt in p.eval_on_selector_all("tbody tr.grp", "els => els.map(e => [e.querySelector('.grpname').textContent, e.querySelector('.grpmeta').textContent])")}
                s.chk(bool(nc) and all(v < per_group[k][0] for k, v in nc.items()), f"{eng}: search narrows bands")

                p.goto(hostile_out.as_uri()); p.wait_for_selector("#tbl tbody tr")
                s.chk(p.evaluate("() => window.__x === undefined") and "<script>window.__x=1</script>" in p.eval_on_selector("#tbl tbody", "e => e.textContent"), f"{eng}: hostile cell literal")

                if not nojs_done:
                    nctx = browser.new_context(java_script_enabled=False); np = nctx.new_page(); np.goto(page.as_uri())
                    txt = np.eval_on_selector("body", "e => e.innerText")
                    s.chk(np.eval_on_selector_all("#tbl tbody tr", "e => e.length") == 25 and "Uten skript" in txt and np.eval_on_selector("#controls", "e => e.hidden"), "no-JS fallback")
                    nctx.close(); nojs_done = True
                ctx.close(); browser.close()
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
