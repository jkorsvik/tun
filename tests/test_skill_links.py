#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""test_skill_links.py — prove setup.py's skill installer never destroys someone else's skill."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import ROOT as REPO, Suite  # noqa: E402

MARKER = ".installed-by-tun"
OLD_MARKER = ".installed-by-" + "onedrive" + "-native-dashboards"
PY_CMD = "py -3" if os.name == "nt" else "python3"

_SPEC = importlib.util.spec_from_file_location("_tun_setup", REPO / "setup.py")
assert _SPEC and _SPEC.loader
_SETUP = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_SETUP)


def _can_symlink(root: pathlib.Path) -> bool:
    target, probe = root / "_sym_target", root / "_sym_probe"
    target.mkdir(exist_ok=True)
    try:
        probe.symlink_to(target, target_is_directory=True); probe.unlink(); return True
    except OSError:
        return False
    finally:
        shutil.rmtree(target, ignore_errors=True)


def run_setup(home: pathlib.Path, *flags: str, subprocess_mode: bool = False) -> str:
    if subprocess_mode:
        env = dict(os.environ, HOME=str(home), USERPROFILE=str(home), TUN_FAST_SKILL_TEST="1")
        r = subprocess.run([sys.executable, str(REPO / "setup.py"), *flags], capture_output=True, text=True, env=env, cwd=REPO)
        return r.stdout + r.stderr
    saved = {k: os.environ.get(k) for k in ("HOME", "USERPROFILE", "TUN_FAST_SKILL_TEST")}
    buf = io.StringIO()
    try:
        os.environ.update(HOME=str(home), USERPROFILE=str(home), TUN_FAST_SKILL_TEST="1")
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            with contextlib.suppress(SystemExit):
                _SETUP.main(list(flags))
    finally:
        for k, v in saved.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
    return buf.getvalue()


def main() -> int:
    s = Suite()
    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        can_link = _can_symlink(tmp)
        skills = tmp / ".raiwork" / "skills"; skills.mkdir(parents=True)
        want = ({p.name for p in (REPO / "skills").iterdir() if p.is_dir() and p.name != "dev"}
                | {p.name for p in (REPO / "skills" / "dev").iterdir() if p.is_dir()})

        # 1. fresh subprocess install
        run_setup(tmp, subprocess_mode=True)
        s.eq("all installed", {p.name for p in skills.iterdir()}, want)
        s.chk((skills / "hotshot").is_dir() and not (skills / "hotshot").is_symlink(), "installed as real dir, not symlink")
        s.chk((skills / "hotshot" / MARKER).is_file(), "marker written")
        s.chk(str(REPO / "skills" / "dev" / "hotshot") in (skills / "hotshot" / MARKER).read_text(), "marker names source")
        s.chk((skills / "writing-for-agents" / "SKILL-MECHANICS.md").is_file(), "supporting file copied")
        s.eq("no skill is a symlink", [p.name for p in skills.iterdir() if p.is_symlink()], [])

        # 2. idempotent
        stamp = (skills / "hotshot" / "SKILL.md").stat().st_mtime_ns
        out = run_setup(tmp)
        s.eq("file not rewritten", (skills / "hotshot" / "SKILL.md").stat().st_mtime_ns, stamp)
        s.chk("already installed" in out, "says already installed")

        # 3. user's own real directory survives
        own = skills / "tun-new"; shutil.rmtree(own); own.mkdir()
        (own / "SKILL.md").write_text("mine"); (own / "NOTES.md").write_text("keep me")
        out = run_setup(tmp)
        s.eq("user skill content untouched", (own / "SKILL.md").read_text(), "mine")
        s.chk((own / "NOTES.md").is_file(), "extra file kept")
        s.chk("already have a skill with this name" in out, "warns about collision")

        # 4. foreign symlink survives
        foreign_src = tmp / "dotfiles" / "skills" / "magnus-review"; foreign_src.mkdir(parents=True)
        (foreign_src / "SKILL.md").write_text("from dotfiles")
        link = skills / "magnus-review"
        if can_link:
            shutil.rmtree(link); link.symlink_to(foreign_src, target_is_directory=True)
            out = run_setup(tmp)
            s.eq("foreign link still points at dotfiles", os.readlink(link), str(foreign_src))
            s.eq("foreign link content is dotfiles'", (link / "SKILL.md").read_text(), "from dotfiles")
            s.chk("provided by" in out, "reports who provides it")
            s.chk(not any("magnus-review" in l for l in out.splitlines() if l.strip().startswith("-")), "no fix suggested for foreign link")

        # 5. our own earlier copy refreshed
        copied = skills / "tun-verify"; (copied / "STALE.md").write_text("should not survive")
        run_setup(tmp)
        s.chk(copied.is_dir() and not copied.is_symlink(), "still a copy")
        s.chk(not (copied / "STALE.md").exists(), "stale file gone")
        s.chk((copied / MARKER).is_file(), "marker still there")

        # 6. older symlink migrated to copy
        linked = skills / "tun-help"
        if can_link:
            shutil.rmtree(linked); linked.symlink_to(REPO / "skills" / "tun-help", target_is_directory=True)
            out = run_setup(tmp)
            s.chk(not linked.is_symlink(), "no longer a symlink")
            s.chk((linked / MARKER).is_file(), "is a copy with our marker")
            s.chk("migrated from symlink to copy" in out, "says it migrated")

        # 7. drift detection via --check and repair
        edited = skills / "tun-verify" / "SKILL.md"
        edited.write_text(edited.read_text() + "\n<!-- edited in place -->\n")
        out = run_setup(tmp, "--check")
        s.chk("stale" in out, "--check reports drift")
        s.chk(f"{PY_CMD} setup.py" in out, "--check tells how to fix it")
        s.chk("<!-- edited in place -->" in edited.read_text(), "--check changed nothing")
        run_setup(tmp)
        s.chk("<!-- edited in place -->" not in edited.read_text(), "real run repairs drift")

        # 8. --link opt-in
        if can_link:
            out = run_setup(tmp, "--link")
            s.eq("--link creates symlink into repo", os.readlink(skills / "tun-verify"), str(REPO / "skills" / "tun-verify"))
            s.chk("edits here change the repo" in out, "--link warns edits hit repo")
            s.chk((skills / "tun-new" / "NOTES.md").is_file(), "user skill survives --link")
            s.eq("foreign link survives --link", os.readlink(skills / "magnus-review"), str(foreign_src))

        # 9-10. renamed/removed skill cleaned up; unmarked coincidence survives
        renamed = skills / "dashboard-new"; renamed.mkdir()
        (renamed / "SKILL.md").write_text("old"); (renamed / MARKER).write_text(f"source: {REPO / 'skills' / 'dashboard-new'}\n")
        out = run_setup(tmp, "--check")
        s.chk("no longer in this repo" in out and renamed.is_dir(), "--check flags renamed skill without removing it")
        out = run_setup(tmp)
        s.chk(not renamed.exists() and "removed" in out and "dashboard-new" in out and (skills / "tun-new").is_dir(),
              "real run removes renamed skill and keeps live skills")
        coinc = skills / "dashboard-verify"; shutil.rmtree(coinc, ignore_errors=True); coinc.mkdir()
        (coinc / "SKILL.md").write_text("not ours, never was")
        run_setup(tmp)
        s.eq("unmarked dir survives", (coinc / "SKILL.md").read_text(), "not ours, never was")

        # 11-12. old marker upgraded; renamed copy under old marker removed
        old = skills / "tun-help"; shutil.rmtree(old); shutil.copytree(REPO / "skills" / "tun-help", old)
        (old / OLD_MARKER).write_text("Installed by python3 setup.py. Safe to delete.\n")
        out = run_setup(tmp, "--check")
        s.chk(not any("tun-help" in l and "your own skill" in l for l in out.splitlines())
              and "old install marker" in out and (old / OLD_MARKER).is_file(), "--check identifies old marker without modifying")
        out = run_setup(tmp)
        s.chk(not any("tun-help" in l and "already have a skill" in l for l in out.splitlines())
              and not (old / OLD_MARKER).exists() and (old / MARKER).is_file()
              and "upgraded from the old install marker" in out, "real run upgrades old marker")
        gone = skills / "dashboard-publish"; gone.mkdir()
        (gone / "SKILL.md").write_text("old"); (gone / OLD_MARKER).write_text("source: somewhere\n")
        run_setup(tmp)
        s.chk(not gone.exists(), "renamed copy under old marker removed")

        # 13-14. --help and --tool
        out = run_setup(tmp, "--help")
        s.chk("Tún" in out and "the dashboard skills" not in out, "--help names Tún")
        agents, claude = tmp / ".agents" / "skills", tmp / ".claude" / "skills"
        (claude / "hotshot").mkdir(parents=True); (claude / "hotshot" / "SKILL.md").write_text("mine\n")
        run_setup(tmp)
        s.chk(not agents.exists(), "without --tool no other folder created")
        out = run_setup(tmp, "--tool", "agents", "--tool", "claude")
        s.eq("agents has every skill", {p.name for p in agents.iterdir()} if agents.is_dir() else set(), want)
        s.chk((agents / "tun-new" / MARKER).is_file() and not (agents / "tun-new").is_symlink()
              and f"repo: {REPO}\n" in (agents / "tun-new" / MARKER).read_text(), "agents copy has marker with repo root")
        s.eq("claude has every skill", {p.name for p in claude.iterdir()} if claude.is_dir() else set(), want)
        s.eq("claude leaves user skill alone", (claude / "hotshot" / "SKILL.md").read_text(), "mine\n")
        s.chk("~/.claude/skills/hotshot" in out and "Tún skills are ready" in out and "tun-new" in out and "tun-verify" in out,
              "output reports collision and installed Tún verbs")
        s.chk("not installed" not in run_setup(tmp, "--tool", "agents", "--check"), "--check reports extra folder up to date")

        # 15. dedicated folders, aliases, --tool auto, bare --check/refresh
        with tempfile.TemporaryDirectory() as td2:
            tmp2 = pathlib.Path(td2)
            run_setup(tmp2, "--tool", "auto")
            s.eq("auto on fresh home installs ~/.agents/skills", {p.name for p in (tmp2 / ".agents" / "skills").iterdir()}, want)
            s.chk(not (tmp2 / ".claude").exists(), "auto on fresh home leaves ~/.claude untouched")
            shutil.rmtree(tmp2 / ".agents")
            run_setup(tmp2, "--tool", "codex", "--tool", "cursor", "--tool", "windsurf")
            for lbl, p in (("codex", tmp2 / ".agents" / "skills"), ("cursor", tmp2 / ".cursor" / "skills"),
                           ("windsurf", tmp2 / ".codeium" / "windsurf" / "skills")):
                s.chk((p / "tun-new" / MARKER).is_file(), f"{lbl} installs {p.relative_to(tmp2)}")
            shutil.rmtree(tmp2 / ".agents"); (tmp2 / ".agents" / "skills" / "third-party").mkdir(parents=True)
            run_setup(tmp2, "--tool", "auto")
            s.chk(not (tmp2 / ".agents" / "skills" / "tun-new").exists() and (tmp2 / ".cursor" / "skills" / "tun-new" / MARKER).is_file(),
                  "auto after cursor ignores unrelated ~/.agents/skills and keeps cursor")
            stale_m = tmp2 / ".cursor" / "skills" / "tun-new" / MARKER
            stale_m.write_text(f"Installed by python3 setup.py. Safe to delete.\nsource: {REPO / 'skills' / 'tun-new'}\n", "utf-8")
            out = run_setup(tmp2, "--check")
            s.chk("no AI tool chosen" not in out and "lacks repo:" in out, "bare --check inspects existing installs and flags missing repo:")
            run_setup(tmp2)
            s.chk(f"repo: {REPO}\n" in stale_m.read_text("utf-8"), "bare setup.py refreshes stale marker")
            for dirs, ec, ea in (((".claude", ".vscode"), True, False), ((".claude", ".gemini"), True, True)):
                with tempfile.TemporaryDirectory() as td3:
                    sub = pathlib.Path(td3)
                    for d in dirs:
                        (sub / d).mkdir()
                    run_setup(sub, "--tool", "auto")
                    s.eq(f"auto with {'+'.join(dirs)}",
                         ((sub / ".claude" / "skills" / "tun-new" / MARKER).is_file(),
                          (sub / ".agents" / "skills" / "tun-new" / MARKER).is_file()), (ec, ea))
    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
