#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""test_setup_first_run.py — a stranger's `python3 setup.py` works without RAIWork."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location("_tun_setup_fr", REPO / "setup.py")
_SETUP = importlib.util.module_from_spec(_SPEC)
assert _SPEC and _SPEC.loader
_SPEC.loader.exec_module(_SETUP)

passed = failed = 0


def chk(label: str, ok: bool, detail: str = "") -> None:
    global passed, failed
    if ok:
        passed += 1
        print(f"  PASS {label}")
    else:
        failed += 1
        print(f"  FAIL {label}{(' — ' + detail) if detail else ''}")


def run(home: pathlib.Path, *args: str, subprocess_mode: bool = False) -> tuple[int, str]:
    if subprocess_mode:
        env = dict(os.environ, HOME=str(home), USERPROFILE=str(home), NO_COLOR="1", TUN_FAST_SKILL_TEST="1")
        r = subprocess.run([sys.executable, str(REPO / "setup.py"), *args],
                           capture_output=True, text=True, env=env, timeout=60, cwd=REPO)
        return r.returncode, re.sub(r"\033\[[0-9;]*m", "", r.stdout + r.stderr)
    saved = {k: os.environ.get(k) for k in ("HOME", "USERPROFILE", "TUN_FAST_SKILL_TEST")}
    buf = io.StringIO()
    try:
        os.environ["HOME"] = str(home)
        os.environ["USERPROFILE"] = str(home)
        os.environ["TUN_FAST_SKILL_TEST"] = "1"
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            rc = _SETUP.main(list(args))
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    return rc, re.sub(r"\033\[[0-9;]*m", "", buf.getvalue())


def main() -> int:
    print("setup.py first run without RAIWork")
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="tun-first-run-"))
    try:
        home = tmp / "h1"; home.mkdir()
        rc, out = run(home, subprocess_mode=True)
        chk("exits 0", rc == 0, f"rc={rc}\n{out[-400:]}")
        chk("creates no ~/.raiwork", not (home / ".raiwork").exists())
        chk("says how to install the skills (--tool claude)", "--tool claude" in out)
        chk("does not tell them to install RAIWork", "Install RAIWork" not in out)
        chk("no FAIL line", not re.search(r"^\s*FAIL\b", out, re.M))
        chk("does not say 'Open RAIWork'", "Open RAIWork" not in out)

        home = tmp / "h2"; home.mkdir()
        rc, out = run(home, "--tool", "claude")
        chk("exits 0", rc == 0)
        chk("tun-new installed for Claude Code", (home / ".claude" / "skills" / "tun-new" / "SKILL.md").is_file())
        chk("still creates no ~/.raiwork", not (home / ".raiwork").exists())

        home = tmp / "h3"; (home / ".raiwork").mkdir(parents=True)
        rc, out = run(home)
        chk("tun-new installed for RAIWork", (home / ".raiwork" / "skills" / "tun-new" / "SKILL.md").is_file())
        chk("no hint to pick a tool", "no AI tool chosen" not in out)

        home = tmp / "h4"; home.mkdir()
        run(home, "--tool", "claude")
        skill = home / ".claude" / "skills" / "tun-new" / "SKILL.md"
        original = skill.read_text(encoding="utf-8")
        skill.write_text(original + "\nlocal change\n", encoding="utf-8")
        rc, out = run(home, "--tool", "claude", "--check")
        py_cmd = "py -3" if os.name == "nt" else "python3"
        advice = [ln.strip()[2:] for ln in out.splitlines() if ln.strip().startswith(f"- {py_cmd} setup.py")]
        chk("--check reports the copy as stale", "stale" in out)
        chk("the advice names the tool", f"{py_cmd} setup.py --tool claude" in advice, str(advice))
        if advice:
            run(home, *advice[0].split("setup.py", 1)[1].split())
        chk("following the advice repairs the copy", skill.read_text(encoding="utf-8") == original)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"{passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
