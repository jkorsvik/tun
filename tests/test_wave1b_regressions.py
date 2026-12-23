#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Regression tests for Wave 1B core bugs, CLI validation, and setup resilience."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import pathlib
import re
import subprocess
import sys
import tempfile
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _harness  # noqa: E402

ROOT = _harness.ROOT
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))
import build_cube_dashboard  # noqa: E402


def _load_setup():
    spec = importlib.util.spec_from_file_location("tun_setup_wave1b", ROOT / "setup.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main() -> int:
    s = _harness.Suite()

    # 1. build_cube_dashboard: numeric 0 stays "0", lang="en" labels, skipped_rows counted
    measures = [build_cube_dashboard.Measure("Belop:sum:kr")]
    meta_nb, _ = build_cube_dashboard.build_cube_table(
        ["Kode", "Dato", "Belop"],
        [
            [0, "2026-01-15", "100"],
            ["", "", "200"],
            ["A", "bad-date", "not-a-number"],
            ["B", "2026-02-01", ""],
        ],
        ["Kode"],
        "Dato",
        "month",
        measures,
        1000,
        lang="nb",
    )
    s.eq("cube nb keeps numeric 0 as '0'", "0" in meta_nb["labels"]["Kode"], True)
    s.eq("cube nb labels empty string as '(tom)'", "(tom)" in meta_nb["labels"]["Kode"], True)
    s.eq("cube nb labels bad date as '(ukjent)'", "(ukjent)" in meta_nb["labels"]["Dato"], True)
    s.eq("cube counts unparseable non-empty measure cell in skipped_rows", meta_nb["skipped_rows"], 1)

    measures_en = [build_cube_dashboard.Measure("Amount:sum:kr")]
    meta_en, _ = build_cube_dashboard.build_cube_table(
        ["Code", "Date", "Amount"],
        [
            [0, "2026-01-15", "100"],
            [None, "", "200"],
            ["A", "bad-date", "50"],
        ],
        ["Code"],
        "Date",
        "month",
        measures_en,
        1000,
        lang="en",
    )
    s.eq("cube en keeps numeric 0 as '0'", "0" in meta_en["labels"]["Code"], True)
    s.eq("cube en labels missing value as '(empty)'", "(empty)" in meta_en["labels"]["Code"], True)
    s.eq("cube en labels bad date as '(unknown)'", "(unknown)" in meta_en["labels"]["Date"], True)
    s.eq("cube en leaves skipped_rows at 0 when all numbers parse", meta_en["skipped_rows"], 0)

    # 2. templates/cube-dashboard.html: 6-col CSV header & row match, accessible filter chip buttons
    tpl = (ROOT / "templates" / "cube-dashboard.html").read_text(encoding="utf-8")
    head_m = re.search(r"const head\s*=\s*\[([^\]]+)\]", tpl)
    s.eq("cube template defines CSV head array", head_m is not None, True)
    head_cols = len([p for p in head_m.group(1).split(",") if p.strip()]) if head_m else 0
    s.eq("cube CSV header has 6 columns", head_cols, 6)
    s.eq("cube CSV header includes csv_measure", "{{T:csv_measure}}" in (head_m.group(1) if head_m else ""), True)
    total_m = re.search(r'lines\.push\(\["\{\{T:csv_total\}\}",\s*([^\]]+)\]\.map\(csvField\)', tpl)
    s.eq("cube CSV total row found", total_m is not None, True)
    # Total row has csv_total + 5 elements = 6
    total_parts = total_m.group(1).split("csvNumber(") if total_m else []
    s.eq("cube CSV total row has 3 numeric values (6 cols total)", len(total_parts) - 1, 3)
    s.eq("cube filter chips are <button type=\"button\" class=\"chip\" aria-pressed=\"false\">",
         '<button type="button" class="chip" aria-pressed="false"' in tpl, True)
    s.eq("cube filter chip click syncs aria-pressed",
         'setAttribute("aria-pressed"' in tpl, True)

    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)

        # 3. build_workbook refuses paired-mode dashboard referencing sibling data.js with exit 2
        paired = tmp / "paired.html"
        paired.write_text(
            '<!doctype html><html><body><script src="./data.js"></script></body></html>',
            encoding="utf-8",
        )
        plain = tmp / "plain.html"
        plain.write_text("<!doctype html><html><body><p>ok</p></body></html>", encoding="utf-8")
        out_wb = tmp / "wb.html"
        proc_wb = subprocess.run(
            [
                sys.executable, str(TOOLS / "build_workbook.py"),
                "--title", "Test",
                "--tab", f"Paired={paired}",
                "--tab", f"Plain={plain}",
                "--out", str(out_wb),
            ],
            capture_output=True, text=True,
        )
        s.eq("build_workbook refuses paired data.js with exit 2", proc_wb.returncode, 2)
        s.eq("build_workbook explains why data.js is refused",
             "data.js" in (proc_wb.stderr + proc_wb.stdout), True)
        s.eq("build_workbook does not emit output on refusal", out_wb.exists(), False)

        # 4. setup.py: missing git on ZIP-like tree warns instead of blocking smoke() and exits 0
        setup_mod = _load_setup()
        zip_repo = tmp / "zip-repo"
        (zip_repo / "skills").mkdir(parents=True)
        (zip_repo / "setup.py").write_text("# stub\n", encoding="utf-8")
        fake_home = tmp / "home"
        fake_home.mkdir()
        buf = io.StringIO()
        setup_mod.REPO = zip_repo
        setup_mod.blocking = 0
        setup_mod.fixes.clear()
        with mock.patch.object(setup_mod, "which", side_effect=lambda cmd: None if cmd == "git" else "/usr/bin/python3"), \
             mock.patch.object(setup_mod, "smoke", return_value=None) as smoke_mock, \
             mock.patch.object(setup_mod, "check_repo", return_value=None), \
             mock.patch.object(setup_mod, "install_hooks", return_value=None), \
             mock.patch.object(setup_mod, "check_mcp", return_value=None), \
             mock.patch.object(setup_mod, "check_onedrive", return_value=None), \
             mock.patch.dict(os.environ, {"HOME": str(fake_home), "USERPROFILE": str(fake_home)}, clear=False), \
             contextlib.redirect_stdout(buf):
            rc = setup_mod.main(["--check", "--tool", "agents"])
        out_setup = buf.getvalue()
        s.eq("setup.py exits 0 when git is missing on ZIP install", rc, 0)
        s.eq("setup.py warns that git is optional for ZIP installs",
             "optional for ZIP installs" in out_setup, True)
        s.eq("setup.py still runs smoke() when git is missing", smoke_mock.called, True)

        # 5. tun.py build --theme bogus fails fast before invoking builder
        data_csv = tmp / "tiny.csv"
        data_csv.write_text("Kategori,Belop\nA,10\n", encoding="utf-8")
        out_dash = tmp / "dash.html"
        proc_theme = subprocess.run(
            [
                sys.executable, str(TOOLS / "tun.py"),
                "build", "dashboard",
                "--data", str(data_csv),
                "--title", "Bogus Theme",
                "--dimension", "Kategori",
                "--measure", "Belop",
                "--theme", str(tmp / "does-not-exist-theme.json"),
                "--out", str(out_dash),
            ],
            capture_output=True, text=True,
        )
        s.eq("tun.py build --theme bogus exits non-zero", proc_theme.returncode != 0, True)
        s.eq("tun.py build --theme bogus fails before writing output", out_dash.exists(), False)
        s.eq("tun.py build --theme bogus reports theme file not found",
             "theme file not found" in (proc_theme.stderr + proc_theme.stdout), True)

    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
