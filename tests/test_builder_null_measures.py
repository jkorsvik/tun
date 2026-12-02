#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Empty measure values (B1, B2) and installed-layout verify hint (B3) in build_dashboard.py."""
from __future__ import annotations

import contextlib, csv, io, json, os, pathlib, re, shutil, subprocess, sys, tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
WITH_BROWSER = "uv run --extra verify python tests/test_builder_null_measures.py"
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(ROOT / "tests"))

import build_dashboard  # noqa: E402
from _harness import PIN, RunResult  # noqa: E402

PASS = FAIL = SKIP = 0


def check(label: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    PASS += bool(ok); FAIL += not ok
    print(f"  {'PASS' if ok else 'FAIL'} {label}{(' — ' + detail) if detail and not ok else ''}")


def skip(label: str) -> None:
    global SKIP
    SKIP += 1; print(f"  SKIP {label} — playwright not installed. Run: {WITH_BROWSER}")


def build_inproc(data: pathlib.Path, out: pathlib.Path, *extra: str, measure: str, dimension: str) -> RunResult:
    argv = ["--data", str(data), "--title", "t", "--dimension", dimension, "--measure", measure,
            "--out", str(out), "--source", "fixture", "--requested-by", "test", *extra]
    ob, eb, env0, av0 = io.StringIO(), io.StringIO(), os.environ.copy(), sys.argv[:]
    try:
        os.environ.update(TZ="UTC", SOURCE_DATE_EPOCH=PIN); sys.argv = [str(TOOLS / "build_dashboard.py"), *argv]
        with contextlib.redirect_stdout(ob), contextlib.redirect_stderr(eb):
            try:
                rc = build_dashboard.main()
                code = int(rc) if isinstance(rc, int) else 0
            except SystemExit as exc:
                if isinstance(exc.code, str): eb.write(exc.code + "\n"); code = 1
                else: code = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 2)
    finally:
        os.environ.clear(); os.environ.update(env0); sys.argv = av0
    return RunResult(code, ob.getvalue(), eb.getvalue())


def case_b1(tmp: pathlib.Path, pg_errs) -> None:
    months = [f"{y}-{m:02d}" for y in (2024, 2025, 2026) for m in range(1, 13)]
    regs = ("Oslo", "Vestland", "Nordland")
    rows = [{"MAANED": m, "FYLKE": regs[i % 3], "NOK_PER_PERSON": 1000 + 10 * i} for i, m in enumerate(months)]
    rows[0]["FYLKE"], rows[0]["NOK_PER_PERSON"] = "Tomt", None
    data, out = tmp / "b1.json", tmp / "b1.html"; data.write_text(json.dumps(rows), "utf-8")

    r = build_inproc(data, out, "--time", "MAANED", "--filters", "FYLKE", measure="NOK_PER_PERSON", dimension="FYLKE")
    check("B1: builds", r.returncode == 0)
    note = "  note: 1 of 36 rows have no 'NOK_PER_PERSON' value. They show empty in the table and are left out of the charts and the average."
    check("B1: says how many rows have no value", note in r.stdout.splitlines())

    rt = build_inproc(data, tmp / "b1-t.html", measure="FYLKE", dimension="FYLKE")
    check("B1: text measure rejected & hint names NOK_PER_PERSON",
          rt.returncode != 0 and "--measure 'FYLKE' is not numeric" in rt.stderr and rt.stderr.rstrip().endswith("pick a numeric one from: NOK_PER_PERSON"))
    bad = [dict(x) for x in rows]; bad[5]["NOK_PER_PERSON"] = "n/a"
    (tmp / "b1-bad.json").write_text(json.dumps(bad), "utf-8")
    (tmp / "b1-e.json").write_text(json.dumps([dict(x, NOK_PER_PERSON=None) for x in rows]), "utf-8")
    check("B1: mixed text and all-null rejected",
          build_inproc(tmp / "b1-bad.json", tmp / "x.html", measure="NOK_PER_PERSON", dimension="FYLKE").returncode != 0
          and build_inproc(tmp / "b1-e.json", tmp / "y.html", measure="NOK_PER_PERSON", dimension="FYLKE").returncode != 0)

    if pg_errs is None: skip("B1: browser checks"); return
    page, errs = pg_errs; errs.clear(); page.goto(out.resolve().as_uri()); page.wait_for_selector("#kpis .kpi")
    fmt = lambda n: page.evaluate("n => META.numberFormat.format(n)", n)
    check("B1: bar & line charts omit NULL row", page.locator("#chart1 rect.bar").count() == 3
          and "Tomt" not in page.locator("#chart1 text").all_inner_texts() and page.locator("#chart2 circle.dot").count() == 35)
    check("B1: average over 35 values", page.locator("#kpis .kpi .value").all_inner_texts()[3] == fmt(1180))
    check("B1: numeric class & no page errors", "num" in (page.locator('#tbl th[data-col="NOK_PER_PERSON"]').get_attribute("class") or "").split() and not errs)


def case_b2(tmp: pathlib.Path, pg_errs) -> None:
    rows = [{"Region": "A", "Belop": "10", "Kode": "x"}, {"Region": "A", "Belop": "", "Kode": ""},
            {"Region": "B", "Belop": "20", "Kode": "y"}, {"Region": "B", "Belop": None, "Kode": "z"}]
    got = build_dashboard.coerce_numbers([dict(r) for r in rows])
    check("B2: coerce_numbers keeps empty as None and leaves text alone",
          [r["Belop"] for r in got] == [10, None, 20, None] and [r["Kode"] for r in got] == ["x", "", "y", "z"])

    data, out = tmp / "b2.csv", tmp / "b2.html"
    with data.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["Region", "Belop"]); w.writeheader()
        w.writerows({"Region": r["Region"], "Belop": r["Belop"] or ""} for r in rows)
    r = build_inproc(data, out, measure="Belop", dimension="Region")
    check("B2: builds & counts 2 empty cells", r.returncode == 0 and any(ln.startswith("  note: 2 of 4 rows have no 'Belop' value.") for ln in r.stdout.splitlines()))

    if pg_errs is None: skip("B2: browser checks"); return
    page, errs = pg_errs; errs.clear(); page.goto(out.resolve().as_uri()); page.wait_for_selector("#kpis .kpi")
    fmt = lambda n: page.evaluate("n => META.numberFormat.format(n)", n)
    total, _, _, avg = page.locator("#kpis .kpi .value").all_inner_texts()
    col = page.evaluate("() => { const i = [...document.querySelectorAll('#tbl th')].findIndex(th => th.dataset.col === 'Belop'); return [...document.querySelectorAll('#tbl tbody tr')].map(tr => tr.children[i].textContent); }")
    check("B2: total 30, avg 15, empty cells last, parseCSV null",
          total == fmt(30) and avg == fmt(15) and col == [fmt(20), fmt(10), "", ""]
          and page.evaluate("() => parseCSV('Region,Belop\\nA,10\\nB,\\n').map(r => r.Belop)") == [10, None] and not errs)


def next_cmd(stdout: str) -> list[str]:
    lines = [ln for ln in stdout.splitlines() if ln.startswith("  next: ")]
    return [a or b for a, b in re.findall(r'"([^"]*)"|(\S+)', lines[0][8:])] if len(lines) == 1 else []


def case_b3(tmp: pathlib.Path, _pg_errs) -> None:
    data = ROOT / "examples" / "01-hello-dashboard" / "salgsdata.csv"
    out = tmp / "b3-repo.html"
    r = build_inproc(data, out, "--time", "Maaned", measure="Belop", dimension="Produkt")
    check("B3: repo layout prints tools/verify_dashboard.py", next_cmd(r.stdout) == ["python3", "tools/verify_dashboard.py", str(out)])

    engine = tmp / "Skill dir" / "skills" / "tun-new" / "engine"
    for part in ("tools", "templates"): shutil.copytree(ROOT / part, engine / part, ignore=shutil.ignore_patterns("__pycache__"))
    work, rel_out = tmp / "Mitt arbeid", pathlib.Path("dashboards") / "salg.html"; work.mkdir()
    rp = subprocess.run([sys.executable, str(engine / "tools" / "build_dashboard.py"), "--data", str(data), "--title", "t",
                         "--dimension", "Produkt", "--measure", "Belop", "--time", "Maaned", "--out", str(rel_out)],
                        capture_output=True, text=True, cwd=work, timeout=120)
    cmd = next_cmd(rp.stdout)
    check("B3: plugin layout resolves verifier & artefact", rp.returncode == 0 and len(cmd) == 3 and cmd[0] == "python3"
          and (work / cmd[1]).resolve() == (engine / "tools" / "verify_dashboard.py").resolve()
          and (work / cmd[2]).resolve() == (work / rel_out).resolve())
    if len(cmd) == 3:
        shim = tmp / "shim" / "playwright"; shim.mkdir(parents=True)
        (shim / "__init__.py").write_text("raise ImportError('fast check')\n", "utf-8")
        v = subprocess.run([sys.executable, cmd[1], cmd[2]], capture_output=True, text=True, cwd=work,
                           env={**os.environ, "PYTHONPATH": str(tmp / "shim")}, timeout=60)
        check("B3: running printed command reaches verifier", f"verifying {rel_out.name}" in v.stdout and "can't open file" not in v.stderr)


def main() -> int:
    try: from playwright.sync_api import sync_playwright
    except ImportError: sync_playwright = None
    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        if sync_playwright is None:
            for c in (case_b1, case_b2, case_b3): c(tmp, None)
        else:
            with sync_playwright() as p:
                browser = p.chromium.launch()
                pg, errs = browser.new_page(), []
                pg.on("pageerror", lambda e: errs.append(str(e)))
                try:
                    for c in (case_b1, case_b2, case_b3): c(tmp, (pg, errs))
                finally: browser.close()
    print(f"PASS: {PASS}  FAIL: {FAIL}" + (f"  SKIP: {SKIP}" if SKIP else ""))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
