#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""test_setup_first_run.py — a stranger's `python3 setup.py` works without RAIWork.

The repo is public. Someone who clones it has no RAIWork, so setup.py must not fail on it,
must not tell them to install it, and must not create ~/.raiwork on their machine. They
name their tool with --tool instead. A RAIWork user's run stays as it was.

Six runs of the real setup.py, each with a throwaway HOME:

  1. no ~/.raiwork, no --tool  -> exit 0, a hint to use --tool, no ~/.raiwork, no FAIL
  2. no ~/.raiwork, --tool claude -> skills in ~/.claude/skills, still no ~/.raiwork
  3. ~/.raiwork exists          -> skills in ~/.raiwork/skills, as before
  4. a stale --tool claude copy -> --check advises "--tool claude", and that repairs it
  5. a copy with no .git (a Download ZIP) -> installs, and says the hooks are skipped
     rather than reporting a blocking FAIL for a hook you cannot have
  6. that copy extracted inside another repository -> still skipped, and the outer
     repository's core.hooksPath is left alone

Stdlib only.

    python3 tests/test_setup_first_run.py
"""
from __future__ import annotations

import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _harness  # noqa: E402

REPO = _harness.ROOT

passed = failed = 0
_PW_SHIM: pathlib.Path | None = None


def chk(label: str, ok: bool, detail: str = "") -> None:
    global passed, failed
    if ok:
        passed += 1
        print(f"  PASS {label}")
    else:
        failed += 1
        print(f"  FAIL {label}{(' — ' + detail) if detail else ''}")


def run(home: pathlib.Path, *args: str) -> tuple[int, str]:
    res = _harness.run_script_inproc(
        REPO / "setup.py",
        list(args),
        fresh=True,
        extra_env={"HOME": str(home), "USERPROFILE": str(home), "NO_COLOR": "1", "TUN_FAST_SKILL_TEST": "1"},
        stderr_to_stdout=True,
    )
    return res.returncode, re.sub(r"\033\[[0-9;]*m", "", res.stdout or "")


GIT_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE",
           "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX")


def clean_env(home: pathlib.Path) -> dict[str, str]:
    """An environment as a user's shell has it, not as a git hook passes it.

    A pre-commit hook exports GIT_DIR and GIT_INDEX_FILE. Inherited into a staged copy,
    `git -C <copy> rev-parse` resolves the copy as a work tree of the hook's repository,
    so the "no .git" premise of this test would be false precisely while it matters.
    """
    env = {k: v for k, v in os.environ.items() if k not in GIT_ENV and k != "UV_PROJECT_ENVIRONMENT"}
    env.update(HOME=str(home), USERPROFILE=str(home), NO_COLOR="1")
    if _PW_SHIM is not None:
        prev = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = str(_PW_SHIM) + (os.pathsep + prev if prev else "")
    return env


def run_in(repo: pathlib.Path, home: pathlib.Path, *args: str) -> tuple[int, str]:
    """Run a copy of the repo at `repo`. Used to stage a tree with no .git in it."""
    r = subprocess.run([sys.executable, str(repo / "setup.py"), *args],
                       capture_output=True, text=True, env=clean_env(home),
                       timeout=300, cwd=repo)
    return r.returncode, re.sub(r"\033\[[0-9;]*m", "", r.stdout + r.stderr)


def staged_copy_without_git(dest: pathlib.Path) -> None:
    """Copy the files setup.py inspects, minus `.git`, matching a Download ZIP layout."""
    def _ignore(directory: str, names: list[str]) -> set[str]:
        p = pathlib.Path(directory)
        if p == REPO:
            return {n for n in names if n in (".git", ".venv", "__pycache__", "docs", "tests", "work")}
        if p == REPO / "examples":
            return {n for n in names if n != "01-hello-dashboard"}
        return {n for n in names if n == "__pycache__" or n.endswith(".png")}
    shutil.copytree(REPO, dest, ignore=_ignore)


def main() -> int:
    global _PW_SHIM
    print("setup.py first run without RAIWork")
    print("─" * 62)
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="tun-first-run-"))
    # Shadow playwright for ZIP-layout checks (steps 5-6) to match a stranger's
    # machine without Playwright installed; setup.py still runs check_tools,
    # check_repo, install_hooks, install_skills, and the dashboard build smoke test.
    shim_pkg = tmp / "_no_pw" / "playwright"
    shim_pkg.mkdir(parents=True)
    (shim_pkg / "__init__.py").write_text('raise ImportError("no playwright in ZIP test")\n', encoding="utf-8")
    _PW_SHIM = tmp / "_no_pw"
    try:
        print("--- 1. no RAIWork, no --tool ---")
        home = tmp / "h1"
        home.mkdir()
        rc, out = run(home)
        chk("exits 0", rc == 0, f"rc={rc}\n{out[-600:]}")
        chk("creates no ~/.raiwork", not (home / ".raiwork").exists())
        chk("says how to install the skills (--tool claude)", "--tool claude" in out)
        chk("does not tell them to install RAIWork", "Install RAIWork" not in out)
        chk("no FAIL line", not re.search(r"^\s*FAIL\b", out, re.M),
            "\n".join(ln for ln in out.splitlines() if "FAIL" in ln)[:300])
        chk("does not say 'Open RAIWork'", "Open RAIWork" not in out)

        print("--- 2. no RAIWork, --tool claude ---")
        home = tmp / "h2"
        home.mkdir()
        rc, out = run(home, "--tool", "claude")
        chk("exits 0", rc == 0, f"rc={rc}\n{out[-600:]}")
        chk("tun-new installed for Claude Code",
            (home / ".claude" / "skills" / "tun-new" / "SKILL.md").is_file())
        chk("still creates no ~/.raiwork", not (home / ".raiwork").exists())

        print("--- 3. RAIWork installed ---")
        home = tmp / "h3"
        (home / ".raiwork").mkdir(parents=True)
        rc, out = run(home)
        chk("tun-new installed for RAIWork",
            (home / ".raiwork" / "skills" / "tun-new" / "SKILL.md").is_file(), out[-400:])
        chk("no hint to pick a tool", "no AI tool chosen" not in out)
        print("--- 4. a stale copy for another tool: the advice repairs it ---")
        home = tmp / "h4"
        home.mkdir()
        run(home, "--tool", "claude")
        skill = home / ".claude" / "skills" / "tun-new" / "SKILL.md"
        original = skill.read_text(encoding="utf-8")
        skill.write_text(original + "\nlocal change\n", encoding="utf-8")
        rc, out = run(home, "--tool", "claude", "--check")
        advice = [ln.strip()[2:] for ln in out.splitlines() if ln.strip().startswith("- python3 setup.py")]
        chk("--check reports the copy as stale", "stale" in out)
        chk("the advice names the tool", "python3 setup.py --tool claude" in advice, str(advice))
        if advice:
            run(home, *advice[0].split()[2:])
        chk("following the advice repairs the copy",
            skill.read_text(encoding="utf-8") == original)

        print("--- 5. a Download ZIP has no .git: install must not report a failure ---")
        zip_src = tmp / "zip-src"
        staged_copy_without_git(zip_src)
        home = tmp / "h5"
        home.mkdir()
        rc, out = run_in(zip_src, home, "--tool", "agents")
        chk("exits 0 without git", rc == 0, f"rc={rc}\n{out[-600:]}")
        chk("no FAIL line without git", not re.search(r"^\s*FAIL\b", out, re.M),
            "\n".join(ln for ln in out.splitlines() if "FAIL" in ln)[:300])
        chk("says the hooks were skipped, not that something broke",
            "no git checkout" in out)
        chk("still installs every skill", (home / ".agents" / "skills" / "tun-new"
            / "SKILL.md").is_file())
        chk("the mutation holds: the same copy WITH git does look for hooks",
            "no git checkout" not in run(home, "--tool", "agents")[1])

        print("--- 6. a ZIP extracted inside another checkout is still not a checkout ---")
        if shutil.which("git"):
            outer = tmp / "outer"
            outer.mkdir()
            zip_src = outer / "tun-zip"
            staged_copy_without_git(zip_src)
            subprocess.run(["git", "-C", str(outer), "init", "-q"], check=True,
                           capture_output=True, timeout=60)
            home = tmp / "h6"
            home.mkdir()
            rc, out = run_in(zip_src, home, "--tool", "agents")
            hooks = subprocess.run(
                ["git", "-C", str(outer), "config", "--get", "core.hooksPath"],
                capture_output=True, text=True, env=clean_env(home),
                timeout=60).stdout.strip()
            chk("exits 0 inside another checkout", rc == 0, f"rc={rc}\n{out[-600:]}")
            chk("does not write core.hooksPath into the outer repository", not hooks, hooks)
            chk("says the hooks were skipped, not that something broke",
                "no git checkout" in out)
        else:
            print("  SKIP no git on this machine (the ZIP route does not need it)")
    finally:
        _PW_SHIM = None
        shutil.rmtree(tmp, ignore_errors=True)

    print("─" * 62)
    print(f"{passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
