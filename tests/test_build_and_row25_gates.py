#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Mutation tests for builder {{TOKEN}} scan and verify_dashboard row-25 stray-script gate."""
from __future__ import annotations

import contextlib
import io
import pathlib
import re
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
TEMPLATE = ROOT / "templates" / "single-file-dashboard.html"
CSV = ROOT / "examples" / "01-hello-dashboard" / "salgsdata.csv"
BLOCKED = "BLOCKED — playwright not installed"
WITH_BROWSER = "uv run --extra verify python tests/test_build_and_row25_gates.py"

sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(ROOT / "tests"))
import tun_brand  # noqa: E402
import verify_dashboard  # noqa: E402
import verify_standalone_core  # noqa: E402
import os
import types
from _harness import PIN, RunResult  # noqa: E402

PASS = FAIL = SKIP = 0


def check(label: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  PASS {label}")
    else:
        FAIL += 1
        print(f"  FAIL {label}{(' — ' + detail) if detail else ''}")


def skip(label: str) -> None:
    global SKIP
    SKIP += 1
    print(f"  SKIP {label} — playwright not installed. Run: {WITH_BROWSER}")


def build_from_tpl(tpl: pathlib.Path, out: pathlib.Path) -> RunResult:
    path = TOOLS / "build_dashboard.py"
    old = 'TEMPLATE = pathlib.Path(__file__).resolve().parents[1] / "templates" / "single-file-dashboard.html"'
    src = path.read_text("utf-8")
    assert src.count(old) == 1, f"missing anchor in {path.name}"
    mod = types.ModuleType("_mut_dash_tpl")
    mod.__file__ = str(path)
    exec(compile(src.replace(old, f"TEMPLATE = pathlib.Path({str(tpl)!r})", 1), str(path), "exec"), mod.__dict__)
    argv = ["--data", str(CSV), "--title", "t", "--dimension", "Produkt", "--measure", "Belop",
            "--time", "Maaned", "--out", str(out)]
    ob, eb, env0, av0 = io.StringIO(), io.StringIO(), os.environ.copy(), sys.argv[:]
    try:
        os.environ.update(TZ="UTC", SOURCE_DATE_EPOCH=PIN)
        sys.argv = [str(path), *argv]
        with contextlib.redirect_stdout(ob), contextlib.redirect_stderr(eb):
            try:
                rc = mod.main()
                code = int(rc) if isinstance(rc, int) else 0
            except SystemExit as exc:
                code = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 2)
    finally:
        os.environ.clear()
        os.environ.update(env0)
        sys.argv = av0
    return RunResult(code, ob.getvalue(), eb.getvalue())


def run_verifier(mod, target: pathlib.Path) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = mod.main([str(target)])
    return rc, buf.getvalue()


def failure_lines(stdout: str) -> list[str]:
    return [ln.strip() for ln in stdout.splitlines() if "✗" in ln and "blocking issue" not in ln]


def verdict(rc: int, stdout: str) -> tuple[str, list[str]]:
    bullets = failure_lines(stdout)
    real = [b for b in bullets if BLOCKED not in b]
    if rc == 0:
        return "pass", real
    if not real and len(bullets) > len(real):
        return "blocked", real
    return "fail", real


def main() -> int:
    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        original = TEMPLATE.read_text("utf-8")

        clean_tpl, clean = tmp / "clean-tpl.html", tmp / "clean.html"
        clean_tpl.write_text(original, "utf-8")
        r = build_from_tpl(clean_tpl, clean)
        check("baseline: unmutated template builds", r.returncode == 0, r.stderr[:120])

        rc, out = run_verifier(verify_standalone_core, clean)
        v, _ = verdict(rc, out)
        if v == "blocked":
            check("baseline: passes static generic checks", True)
            skip("baseline: browser generic checks")
        else:
            check("baseline: passes generic checks", v == "pass", out[-160:])

        m1_tpl = tmp / "m1.html"
        m1_tpl.write_text(original.replace("<title>", "<title>{{UNKNOWN_TOKEN}}", 1), "utf-8")
        r1 = build_from_tpl(m1_tpl, tmp / "m1-out.html")
        check("M1: builder rejects unknown {{TOKEN}}", r1.returncode != 0 and "UNKNOWN_TOKEN" in (r1.stdout + r1.stderr))

        marker = "</body>"
        check("M2: fixture marker in template", marker in original)
        if marker in original:
            m2_tpl, m2_out = tmp / "m2-tpl.html", tmp / "m2.html"
            m2_tpl.write_text(original.replace(marker, "<!-- A <script src> works -->\n" + marker, 1), "utf-8")
            check("M2: trap builds cleanly", build_from_tpl(m2_tpl, m2_out).returncode == 0)
            rc2, out2 = run_verifier(verify_dashboard, m2_out)
            v2, bullets = verdict(rc2, out2)
            check("M2: publish gate rejects it", v2 == "fail")
            check("M2: no-stray-script fired alone", len(bullets) == 1 and "no-stray-script" in bullets[0], str(bullets))
            if BLOCKED in out2:
                skip("M2: browser checks")

        rc3, out3 = run_verifier(verify_dashboard, clean)
        check("M3: no false positive on clean artefact", rc3 == 0 or not any("no-stray-script" in b for b in failure_lines(out3)))

        blocked = f"  ✗ render             {BLOCKED}, browser checks could not run"
        stray = '  ✗ no-stray-script    found "<script" 3 time(s)'
        check("M3b: verdict logic", (
            verdict(1, blocked)[0] == "blocked"
            and verdict(1, blocked + "\n" + stray) == ("fail", [stray.strip()])
            and verdict(1, "Traceback:")[0] == "fail"
            and verdict(0, "")[0] == "pass"))

        gate_src = (TOOLS / "verify_dashboard.py").read_text("utf-8")
        check("M4: verify_dashboard imports and calls check_no_stray_script_text",
              bool(re.search(r"check_no_stray_script_text\s*\(", gate_src)))
        check("M5: real template untouched", TEMPLATE.read_text("utf-8") == original)

        cube_tpl = tun_brand.apply((ROOT / "templates" / "cube-dashboard.html").read_text("utf-8"))
        cube_build = (TOOLS / "build_cube_dashboard.py").read_text("utf-8")
        substituted = set(re.findall(r'"(\{\{[A-Z0-9_]+\}\})"\s*[,:]', cube_build))
        unknown = sorted(set(re.findall(r"\{\{[A-Z0-9_]+\}\}", cube_tpl)) - substituted)
        check("M6: cube template uses only {{TOKEN}} and all substituted", not unknown and '.replace("__' not in cube_build, str(unknown))

    print(f"PASS: {PASS}  FAIL: {FAIL}" + (f"  SKIP: {SKIP}" if SKIP else ""))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
