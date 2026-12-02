#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""setup.py probes Playwright in this Python then the uv environment, and never FAILs on it."""
from __future__ import annotations

import os, pathlib, re, shutil, subprocess, sys, tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import ROOT as REPO, Suite  # noqa: E402

FIX = "uv sync --extra verify && uv run playwright install chromium"


def playwright_line(out: str) -> str:
    plain = re.sub(r"\033\[[0-9;]*m", "", out)
    return next((ln.strip() for ln in plain.splitlines() if re.match(r"\s*(OK|WARN|FAIL)\b.*playwright", ln)), "")


def main() -> int:
    if os.name == "nt":
        print("  SKIP the uv spy is a POSIX shell script.")
        return 0
    s = Suite()
    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        (tmp / "home" / ".raiwork" / "skills").mkdir(parents=True)
        shadow = tmp / "shadow" / "playwright"
        shadow.mkdir(parents=True)
        (shadow / "__init__.py").write_text('raise ImportError("hidden by the test")\n', encoding="utf-8")
        bin_dir, log, venv_marker = tmp / "bin", tmp / "uv.log", tmp / "env"
        bin_dir.mkdir(); venv_marker.mkdir()  # noqa: E702
        spy = bin_dir / "uv"
        spy.write_text(f'#!/bin/sh\necho "$*" >> "{log}"\nexit ${{FAKE_UV_RC:-1}}\n', encoding="utf-8")
        spy.chmod(0o755)

        def run(rc: int, with_env: bool) -> str:
            env = {k: v for k, v in os.environ.items() if k not in ("UV_PROJECT_ENVIRONMENT", "VIRTUAL_ENV")}
            env.update(HOME=str(tmp / "home"), USERPROFILE=str(tmp / "home"), PYTHONPATH=str(tmp / "shadow"),
                       PATH=f"{bin_dir}{os.pathsep}{env.get('PATH', '')}", FAKE_UV_RC=str(rc))
            if with_env:
                env["UV_PROJECT_ENVIRONMENT"] = str(venv_marker)
            log.unlink(missing_ok=True)
            work = tmp / "repo"
            shutil.rmtree(work, ignore_errors=True); work.mkdir()  # noqa: E702
            shutil.copy2(REPO / "setup.py", work / "setup.py")
            (work / "skills" / "dev").mkdir(parents=True)
            r = subprocess.run([sys.executable, str(work / "setup.py"), "--check"], capture_output=True, text=True, env=env, timeout=300)
            return r.stdout + r.stderr

        r = subprocess.run([sys.executable, "-c", "import playwright"], capture_output=True, env=dict(os.environ, PYTHONPATH=str(tmp / "shadow")))
        s.chk(r.returncode != 0, "control: shadow package hides Playwright")

        line = playwright_line(run(0, with_env=True))
        s.chk(line.startswith("OK"), "uv ok: reports OK", line)
        s.chk("uv environment" in line, "uv ok: names uv environment", line)
        asked = log.read_text("utf-8") if log.exists() else ""
        s.chk("run --no-sync" in asked, "uv ok: asked uv with --no-sync", asked[:120])

        out = run(1, with_env=True)
        line = playwright_line(out)
        s.chk(line.startswith("WARN"), "uv fail: reports WARN, not FAIL", line)
        s.chk(not re.search(r"FAIL.*playwright", out), "uv fail: no FAIL line for playwright")
        s.chk(FIX in out, "uv fail: gives install command")

        line = playwright_line(run(0, with_env=False))
        s.chk(line.startswith("WARN"), "no env: reports WARN", line)
        s.chk(not log.exists(), "no env: uv was never asked", log.read_text("utf-8")[:120] if log.exists() else "")
        s.chk(not (tmp / "repo" / ".venv").exists(), "no env: --check created no .venv")
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
