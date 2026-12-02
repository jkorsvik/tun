#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every committed example must equal a rebuild of itself."""
from __future__ import annotations

import os
import pathlib
import re
import shlex
import subprocess
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _harness  # noqa: E402

ROOT = _harness.ROOT
PIN = _harness.PIN
BASH = re.compile(r"```bash\n(.*?)```", re.S)
SKIP = {
    "54-showcase": "assembles every other example and needs a browser to photograph them",
    "03-cube-dashboard": "its input CSV is generated at full size and is deliberately not committed",
}


def tracked_set(root: pathlib.Path) -> set[str]:
    out = subprocess.run(["git", "-C", str(root), "ls-files"], capture_output=True, text=True)
    return set(out.stdout.splitlines()) if out.returncode == 0 else set()


def build_commands(readme: pathlib.Path) -> list[str]:
    commands: list[str] = []
    for block in BASH.findall(readme.read_text("utf-8", errors="replace")):
        if "build_" not in block:
            continue
        cur: list[str] = []
        for line in block.splitlines():
            s = line.rstrip()
            cur.append(s.rstrip("\\").strip())
            if s.endswith("\\"):
                continue
            cmd = " ".join(p for p in cur if p)
            cur = []
            if cmd and not cmd.startswith("#") and "build_" in cmd and "--out" in cmd:
                commands.append(cmd)
    return commands


def outs_of(command: str) -> list[str]:
    words = shlex.split(command)
    return [words[i + 1] for i, w in enumerate(words) if w == "--out" and i + 1 < len(words)]


def compare(root: pathlib.Path, out_rel: str, words: list[str], quiet: bool) -> str | None:
    with tempfile.TemporaryDirectory() as tmp:
        rebuilt = pathlib.Path(tmp) / pathlib.Path(out_rel).name
        argv = list(words)
        argv[argv.index("--out") + 1] = str(rebuilt)
        inproc = (root.resolve() == ROOT.resolve() and len(argv) >= 2
                  and argv[0] in ("python3", "python")
                  and argv[1].startswith("tools/build_") and argv[1].endswith(".py"))
        if inproc:
            saved_cwd = os.getcwd()
            try:
                os.chdir(root)
                try:
                    r = _harness.call_builder(pathlib.Path(argv[1]).stem, argv[2:], epoch=PIN)
                    rc, err = r.returncode, r.stderr
                except SystemExit as exc:
                    rc = 1 if isinstance(exc.code, str) else (exc.code if isinstance(exc.code, int) else 2)
                    err = exc.code if isinstance(exc.code, str) else ""
            finally:
                os.chdir(saved_cwd)
        else:
            if argv and argv[0] in ("python3", "python"):
                argv[0] = sys.executable
            r = subprocess.run(argv, cwd=root, capture_output=True, text=True,
                               env=dict(os.environ, TZ="UTC", SOURCE_DATE_EPOCH=PIN))
            rc, err = r.returncode, r.stderr
        if rc != 0:
            last = err.strip().splitlines()[-1][:110] if err.strip() else "build failed"
            return f"broke: {out_rel}: {last}"
        if not rebuilt.is_file():
            return f"broke: {out_rel}: the command wrote no artefact"
        if rebuilt.read_bytes() != (root / out_rel).read_bytes():
            return f"stale: {out_rel}"
        if not quiet:
            print(f"  ok   {out_rel}")
        return None


def run(root: pathlib.Path, quiet: bool = False) -> int:
    examples = root / "examples"
    if not examples.is_dir():
        print("FAIL: no examples directory")
        return 1
    tracked = tracked_set(root)
    checked, skipped, problems = 0, [], []
    for folder in sorted(p for p in examples.iterdir() if p.is_dir()):
        readme = folder / "README.md"
        if not readme.is_file():
            skipped.append((folder.name, "no README to take a build command from")); continue
        if folder.name in SKIP:
            skipped.append((folder.name, SKIP[folder.name])); continue
        commands = build_commands(readme)
        if not commands:
            skipped.append((folder.name, "no fenced bash build command in its README")); continue
        compared_here = 0
        for command in commands:
            words = shlex.split(command)
            inputs = [
                val for i, tok in enumerate(words)
                for val in ([words[i + 1]] if tok in ("--data", "--before", "--after") and i + 1 < len(words)
                            else [tok.split("=", 1)[1]] if tok.startswith(("--data=", "--before=", "--after=")) else [])
                if val.endswith((".csv", ".json")) and not val.startswith("-")
            ]
            for out_rel in outs_of(command):
                if out_rel not in tracked:
                    skipped.append((folder.name, f"{out_rel} is not committed")); continue
                missing = [t for t in inputs if not (root / t).is_file()]
                if missing:
                    skipped.append((folder.name, f"input not in the tree: {missing[0]}")); continue
                untracked = [t for t in inputs if t not in tracked]
                if untracked:
                    skipped.append((folder.name, f"input is generated, not committed: {untracked[0]}")); continue
                checked += 1; compared_here += 1
                verdict = compare(root, out_rel, words, quiet)
                if verdict:
                    problems.append(verdict)
        if not compared_here:
            skipped.append((folder.name, "no comparable artefact in its build commands"))

    print(f"rebuilt and compared: {checked} artefact(s)\nskipped: {len(skipped)}")
    for name, why in skipped:
        print(f"  - {name}: {why}")
    for row in problems:
        print(f"  ✗ {row}")
    if not checked:
        print("FAIL: nothing was compared, so this gate proves nothing"); return 1
    if problems:
        print(f"FAIL: {len(problems)} artefact(s) do not match their own pinned rebuild"); return 1
    print(f"PASS: every compared artefact equals its own pinned rebuild ({checked})")
    return 0


def mutation_control() -> int:
    s = _harness.Suite()
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        ex = root / "examples" / "99-mutation"; ex.mkdir(parents=True)
        builder = root / "tools" / "build_two.py"; builder.parent.mkdir(parents=True)
        builder.write_text(
            "import argparse, pathlib\np = argparse.ArgumentParser()\n"
            "p.add_argument('--out'); p.add_argument('--word'); p.add_argument('--source', default='')\n"
            "a = p.parse_args(); pathlib.Path(a.out).parent.mkdir(parents=True, exist_ok=True)\n"
            "pathlib.Path(a.out).write_text(a.word, encoding='utf-8')\n", "utf-8")
        (ex / "README.md").write_text(
            '```bash\npython3 tools/build_two.py --source "Synthetic — salgsdata.csv" --word first --out examples/99-mutation/a.html\n'
            'python3 tools/build_two.py --source "Synthetic — salgsdata.csv" --word second --out examples/99-mutation/b.html\n```\n', "utf-8")
        (ex / "a.html").write_text("first", "utf-8")
        (ex / "b.html").write_text("STALE", "utf-8")
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
        cmds = build_commands(ex / "README.md")
        s.eq("both build commands are read", len(cmds), 2)
        s.eq("both --out paths are found", [o for c in cmds for o in outs_of(c)],
             ["examples/99-mutation/a.html", "examples/99-mutation/b.html"])
        verdicts = [compare(root, o, shlex.split(c), quiet=True) for c in cmds for o in outs_of(c)]
        s.eq("the fresh artefact matches", verdicts[0], None)
        s.eq("the stale one is named", verdicts[1], "stale: examples/99-mutation/b.html")
        s.eq("the gate fails the tree even when --source ends in .csv", run(root, quiet=True), 1)
    return s.finish()


if __name__ == "__main__":
    raise SystemExit(mutation_control() if "--mutation-control" in sys.argv else run(ROOT))
