#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A verify tool may never report success without Playwright / a real browser."""
from __future__ import annotations

import pathlib, subprocess, sys, tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import ROOT as REPO, Suite  # noqa: E402

TOOLS = [REPO / "tools" / "verify_dashboard.py", REPO / "tools" / "verify_standalone_core.py"]
CLEAN = ('<!doctype html>\n<html lang="no"><head><meta charset="utf-8"><title>t</title></head>\n<body>\n'
         '<!-- PROVENANCE\n     Source data : none — fixture\n     Built       : fixture\n-->\n'
         '<div class="kpi">1</div>\n<script>document.title = "ran";</script>\n</body></html>\n')


def _run(tool: pathlib.Path, target: pathlib.Path, shim: pathlib.Path):
    env = {"PATH": "/usr/bin:/bin", "HOME": str(target.parent), "PYTHONPATH": str(shim)}
    return subprocess.run([sys.executable, str(tool), str(target)], capture_output=True, text=True, env=env, timeout=60)


def main() -> int:
    s = Suite()
    with tempfile.TemporaryDirectory(prefix="verify-gate-browser-") as td:
        tmp = pathlib.Path(td)
        pkg = tmp / "shim" / "playwright"
        pkg.mkdir(parents=True)
        (pkg / "__init__.py").write_text('raise ImportError("playwright blocked by test_verify_gate_browser.py")\n', encoding="utf-8")
        shim = tmp / "shim"
        target = tmp / "work" / "clean.html"
        target.parent.mkdir()
        target.write_text(CLEAN, encoding="utf-8")

        for tool in TOOLS:
            r = _run(tool, target, shim)
            out = r.stdout + r.stderr
            s.eq(f"{tool.name} does not crash", "Traceback" in r.stderr, False)
            s.eq(f"{tool.name} exits non-zero", r.returncode != 0, True)
            s.eq(f"{tool.name} prints no PASS line", "✓ PASS" in out, False)
            s.eq(f"{tool.name} says browser checks were BLOCKED", "BLOCKED" in out, True)
            s.eq(f"{tool.name} names install command", "playwright install chromium" in out, True)
            s.eq(f"{tool.name} does not call it SKIPPED", "SKIPPED — playwright" in out, False)

        mutant_dir = tmp / "mutant"
        mutant_dir.mkdir()
        for tool in TOOLS:
            src = tool.read_text(encoding="utf-8")
            mutated = src.replace('failures.append("playwright not installed', 'warnings.append("playwright not installed')
            s.eq(f"{tool.name} guard text found to mutate", mutated != src, True)
            copy = mutant_dir / tool.name
            copy.write_text(mutated, encoding="utf-8")
            helper = mutant_dir / "verify_standalone_core.py"
            if not helper.exists():
                helper.write_text((REPO / "tools" / "verify_standalone_core.py").read_text("utf-8"), encoding="utf-8")
            s.eq(f"{tool.name} mutant reports success (guard is load-bearing)", _run(copy, target, shim).returncode == 0, True)
    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
