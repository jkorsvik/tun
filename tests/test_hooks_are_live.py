#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Prove git hooks are tracked as 100755, executable, and refuse direct pushes/commits to main."""
from __future__ import annotations

import os, pathlib, subprocess, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import ROOT as REPO, Suite  # noqa: E402

HOOKS = REPO / "tools" / "hooks"
CLEAN_ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True, env=CLEAN_ENV).stdout.strip()


def main() -> int:
    s = Suite()
    index = {ln.split(None, 2)[2].split("\t", 1)[1]: ln.split(None, 2)[0] for ln in git("ls-files", "-s", "tools/hooks").splitlines()}
    for name in ("pre-commit", "pre-push"):
        rel = f"tools/hooks/{name}"
        s.eq(f"{name} is tracked", rel in index, True)
        s.eq(f"{name} is mode 100755 in index", index.get(rel), "100755")
        s.eq(f"{name} is executable on disk", os.access(HOOKS / name, os.X_OK), True)
        text = (HOOKS / name).read_text("utf-8")
        s.chk("refs/remotes/origin/HEAD" in text, f"{name} reads origin/HEAD")
        s.chk("PROTECTED=main" in text, f"{name} falls back to PROTECTED=main")

    sha = git("rev-parse", "HEAD")
    base = git("rev-parse", "origin/main") or sha
    pre_push = lambda ref, lsha=None: subprocess.run(  # noqa: E731
        [str(HOOKS / "pre-push"), "origin", "https://example.com/x.git"],
        input=f"refs/heads/work {lsha or sha} {ref} {base}\n",
        capture_output=True, text=True, cwd=str(REPO), env=CLEAN_ENV).returncode
    s.eq("push to refs/heads/main is refused", pre_push("refs/heads/main"), 1)
    s.eq("deleting main is refused", pre_push("refs/heads/main", "0" * 40), 1)
    s.eq("pushing a feature branch is allowed", pre_push("refs/heads/feat/thing"), 0)
    s.eq("pushing a tag is allowed", pre_push("refs/tags/v1"), 0)

    pc = (HOOKS / "pre-commit").read_text("utf-8")
    s.chk('if [ "$BRANCH" = "$PROTECTED" ]' in pc, "pre-commit compares HEAD against PROTECTED")
    s.eq("pre-commit exits 1 on protected branch", pc.split('if [ "$BRANCH" = "$PROTECTED" ]')[1].split("fi")[0].count("exit 1"), 1)
    s.chk("git switch -c" in pc, "pre-commit tells user how to recover staged work")

    setup = (REPO / "setup.py").read_text("utf-8")
    s.chk("core.hooksPath" in setup, "setup.py sets core.hooksPath")
    s.chk("tools/hooks" in setup, "setup.py points core.hooksPath at tools/hooks")
    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
