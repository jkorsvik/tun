#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Prove tun_core is the single table/number reader and every builder routes through it."""
from __future__ import annotations

import json, pathlib, re, sys, tempfile, types

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import ROOT, TOOLS, Suite, call_builder  # noqa: E402
import tun_core as core  # noqa: E402

BUILDERS = {
    "build_dashboard.py": ["--dimension", "A", "--measure", "B"],
    "build_cube_dashboard.py": ["--dims", "A", "--measures", "B:sum"],
    "build_survey_dashboard.py": [],
    "build_register.py": [],
}


def main() -> int:
    s = Suite()

    for text, want in (("1,234.56", 1234.56), ("1.234,56", 1234.56), ("1 234,56", 1234.56),
                       ("1234,56", 1234.56), ("1234.56", 1234.56), ("2 500", 2500),
                       ("12%", 12), ("-7,5", -7.5), ("  42  ", 42), ("1.234", 1.234)):
        s.eq(f"{text!r} reads as {want}", core.to_number(text), want)
    for bad, lbl in (("", "empty"), (None, "missing"), ("12A", "text"), (True, "bool")):
        s.chk(core.to_number(bad) is None, f"{lbl} cell returns None")
    s.eq("cube number_or_zero('') is 0.0", core.number_or_zero(""), 0.0)

    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = pathlib.Path(tmp)
        table, out = tmpdir / "en.csv", tmpdir / "en.html"
        table.write_text('Enhet,Belop\nNord,"1,234.56"\nSør,"2,469.12"\n', encoding="utf-8")
        res = call_builder("build_dashboard", ["--data", str(table), "--title", "Test", "--dimension", "Enhet",
                                               "--measure", "Belop", "--requested-by", "Test", "--out", str(out)])
        s.chk(res.returncode == 0, "an en-US formatted amount builds", res.stderr[-200:])
        blob = out.read_text(encoding="utf-8")
        s.chk(re.search(r"3\s?703", blob) is not None, "the two amounts add up to ~3 703")
        s.chk("1.23456" not in blob, "no cell was read as a thousandth of itself")
        s.eq("each cell kept its value", [float(v) for v in re.findall(r'"Belop":([0-9.]+)', blob)], [1234.56, 2469.12])

    for name in BUILDERS:
        src = (TOOLS / name).read_text(encoding="utf-8")
        s.chk("import tun_core" in src or "from tun_core import" in src, f"{name} imports tun_core")
        s.chk("def to_number" not in src and "def _parse_num" not in src, f"{name} has no local numeric parser")
        s.chk("csv.DictReader" not in src, f"{name} uses tun_core rather than csv.DictReader")
        s.chk("def die" not in src, f"{name} refuses through shared die()")
        s.chk(not any(k in src for k in ("8192", "64 * 1024", "64*1024")), f"{name} sets no local sniffer sample size")
    s.chk((TOOLS / "tun_core.py").read_text("utf-8").count("NOT_STATED = ") == 1, "NOT_STATED has one definition")
    all_builders = sorted(p for p in TOOLS.glob("build_*.py") if p.name not in core.BUILDER_HELPERS)
    bad_replace = [p.name for p in all_builders if '.replace("{{' in (t := p.read_text("utf-8")) or "page = page.replace(" in t]
    s.chk(not bad_replace, f"all {len(all_builders)} builders avoid multi-pass .replace loops", ", ".join(bad_replace))
    missing_fill = [p.name for p in all_builders if 'ROOT / "templates"' in (t := p.read_text("utf-8"))
                    and "fill_template(" not in t and "static_page.finish_page(" not in t]
    s.chk(not missing_fill, "every template-backed builder uses fill_template()", ", ".join(missing_fill))

    import subprocess
    for name, req in BUILDERS.items():
        res = subprocess.run([sys.executable, str(TOOLS / name), "--data", "/nonexistent/none.csv", "--title", "x", *req, "--out", "/tmp/none.html"], capture_output=True, text=True, cwd=ROOT)
        s.eq(f"{name} exits 2 on missing file", res.returncode, 2)
        s.chk(res.stderr.startswith("error: "), f"{name} says error: on one line", res.stderr[:80].replace("\n", " "))

    # Mutation controls (in memory)
    orig_core = (TOOLS / "tun_core.py").read_text(encoding="utf-8")
    anchor = ('    has_comma, has_dot = "," in text, "." in text\n'
              '    if has_comma and has_dot:\n'
              '        decimal = "," if text.rindex(",") > text.rindex(".") else "."\n'
              '        thousands = "." if decimal == "," else ","\n'
              '        text = text.replace(thousands, "").replace(decimal, ".")')
    mut_src = orig_core.replace(anchor, '    has_comma, has_dot = "," in text, "." in text\n    if has_comma and has_dot:\n        text = text.replace(".", "").replace(",", ".")', 1)
    s.chk(mut_src != orig_core, "mutation anchor in tun_core.py applied")
    mut_mod = types.ModuleType("_mut_tun_core")
    exec(compile(mut_src, str(TOOLS / "tun_core.py"), "exec"), mut_mod.__dict__)
    s.chk(mut_mod.to_number("1,234.56") != 1234.56, "naive parse breaks en-US 1,234.56", f"got {mut_mod.to_number('1,234.56')!r}")
    s.chk("def die" in ((TOOLS / "build_register.py").read_text("utf-8") + "\ndef die(msg): pass\n"), "scan detects local def die")
    s.chk("8192" in ((TOOLS / "build_dashboard.py").read_text("utf-8") + "\nSAMPLE = 8192\n"), "scan detects local sample size")

    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = pathlib.Path(tmp)
        for name, text in (("semicolon.csv", "Enhet;Belop\nNord;10\nSør;20\n"), ("pipe.txt", "Enhet|Belop\nNord|10\nSør|20\n"),
                           ("bom.csv", "\ufeffEnhet,Belop\nNord,10\nSør,20\n"), ("tab.tsv", "Enhet\tBelop\nNord\t10\nSør\t20\n")):
            p = tmpdir / name; p.write_text(text, encoding="utf-8")  # noqa: E702
            rows = core.read_rows(p)
            s.eq(f"{name} columns", list(rows[0].keys()), ["Enhet", "Belop"])
            s.eq(f"{name} row count", len(rows), 2)
        js = tmpdir / "rows.json"; js.write_text(json.dumps([{"Enhet": "Nord", "Belop": 10}]), encoding="utf-8")  # noqa: E702
        s.eq("JSON array of objects reads", core.read_rows(js), [{"Enhet": "Nord", "Belop": 10}])
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
