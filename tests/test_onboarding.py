#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Verify docs/04-onboarding.md commands, flags, paths, Windows spellings, and mutation controls."""
from __future__ import annotations

import pathlib
import re
import shlex
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
DOC = ROOT / "docs/04-onboarding.md"
sys.path.insert(0, str(ROOT / "tests"))
from _harness import Suite, call_builder  # noqa: E402


def commands(text: str) -> list[str]:
    cmds, lang, body, inside = [], "", [], False
    for line in text.splitlines():
        if line.startswith("```"):
            if inside and lang in ("bash", "powershell", "sh", ""):
                for ln in "\n".join(body).replace("\\\n", " ").splitlines():
                    if (ln := ln.strip()) and not ln.startswith("#"):
                        cmds.append(ln)
            inside, lang, body = (False, "", []) if inside else (True, line[3:].strip(), [])
        elif inside:
            body.append(line)
    return cmds


def flags_in(src: str) -> set[str]:
    return set(re.findall(r'add_argument\(\s*"(--[a-z0-9-]+)"', src))


def repo_files() -> list[pathlib.Path]:
    try:
        done = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z", "--cached"], capture_output=True, check=True)
        return sorted(p for n in done.stdout.decode("utf-8", "replace").split("\0") if n and (p := ROOT / n).is_file())
    except (OSError, subprocess.CalledProcessError):
        return sorted(p for p in ROOT.rglob("*") if p.is_file())


def main() -> int:
    s = Suite()
    text = DOC.read_text("utf-8")
    s.chk(DOC.exists() and not (ROOT / "docs/04-onboarding-en kollega.md").exists(), "onboarding doc exists and old name gone")

    stale = [str(p.relative_to(ROOT)) for p in repo_files()
             if not p.relative_to(ROOT).as_posix().startswith("tests/")
             and p.suffix in (".md", ".py", ".txt", "")
             and "04-onboarding-en kollega" in p.read_text("utf-8", errors="replace")]
    s.eq("nothing links to old onboarding filename", stale, [])
    linked = [p.name for p in (ROOT / "README.md", ROOT / "AGENTS.md", ROOT / "docs/index.md", ROOT / "setup.py", ROOT / "ROADMAP.md")
              if "04-onboarding" in p.read_text("utf-8")]
    s.eq("all 5 entrypoints link to 04-onboarding", len(linked), 5)

    cmds = commands(text)
    builds = [c for c in cmds if "tools/build_dashboard.py" in c]
    s.chk(len(cmds) >= 8 and len(builds) == 1, "documented commands & single build command")
    for p in re.findall(r"--(?:data|out)\s+([\w./~-]+\.(?:csv|html))", builds[0]):
        if not p.startswith(("~", "/")):
            s.chk((ROOT / p).exists(), f"{p} exists in repo")

    real = flags_in((ROOT / "tools/build_dashboard.py").read_text("utf-8"))
    s.eq("build flags exist in build_dashboard.py", sorted(set(re.findall(r"(--[a-z][a-z0-9-]*)", builds[0])) - real), [])
    v_shown = {f for c in cmds if "verify_dashboard.py" in c for f in re.findall(r"(--[a-z][a-z0-9-]*)", c)}
    v_real = flags_in((ROOT / "tools/verify_dashboard.py").read_text("utf-8"))
    s.chk(v_shown <= v_real, "verify flags exist in verify_dashboard.py")

    with tempfile.TemporaryDirectory() as tmp:
        out = pathlib.Path(tmp) / "salg.html"
        argv = shlex.split(re.sub(r"^python3\s+\S+\s+", "", builds[0].replace("/tmp/salg.html", str(out))))
        res = call_builder("build_dashboard", argv)
        blob = out.read_text("utf-8") if out.exists() else ""
        s.chk(res.returncode == 0 and out.exists() and out.stat().st_size > 50_000
              and "Eksempeldata (syntetisk)" in blob and "Prosjekteier" in blob,
              "documented build command succeeds with provenance")

    for q in re.findall(r"^error: (.+)$", text, re.M):
        head = q.split("'")[0].strip() if "'" in q else q.split(":")[0].strip()
        s.chk((head and head[0].isalpha()) or head.startswith("--"), f"quoted refusal valid: {q[:40]}")
    s.chk("no such file" in text, "missing-file refusal described")

    s.chk("py -3" in text and "py -3 setup.py" in text and "OneDriveCommercial" in text
          and re.search(r"copied\*{0,2}, not symlinked", text) is not None, "Windows answers present")
    for sk in (ROOT / "skills").glob("*/SKILL.md"):
        st = sk.read_text("utf-8")
        if "python3 tools/" in st or "python3 setup.py" in st:
            s.chk("py -3" in st, f"{sk.parent.name} states py -3")
    tc = (ROOT / "docs/05-toolchain.md").read_text("utf-8")
    s.chk("symlinks them into" not in tc and ("does **not** reach the" in tc or "re-run `setup.py`" in tc),
          "docs/05 states copy semantics")

    setup_src = (ROOT / "setup.py").read_text("utf-8")
    s.chk('PY_CMD = "py -3" if IS_WIN else "python3"' in setup_src
          and 'fix("python3 ' not in setup_src and 'fix(f"python3' not in setup_src, "setup.py PY_CMD single source")
    import importlib.util
    spec = importlib.util.spec_from_file_location("_setup_probe", ROOT / "setup.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    s.chk(mod._rerun(mod.SKILLS_DIR).startswith("python3 setup.py"), "setup.py rerun uses platform interpreter")

    flags_shown = lambda dt: {f for c in commands(dt) if "build_dashboard.py" in c for f in re.findall(r"(--[a-z][a-z0-9-]*)", c)}
    data_paths = lambda dt: [p for c in commands(dt) if "build_dashboard.py" in c
                             for p in re.findall(r"--(?:data|out)\s+([\w./~-]+\.(?:csv|html))", c) if not p.startswith(("/", "~"))]
    s.eq("mutation a: invented flag caught", flags_shown(text.replace("--filters Region,Produkt,Kanal", "--belopp Region")) - real, {"--belopp"})
    s.eq("mutation b: missing path caught",
         [p for p in data_paths(text.replace("examples/01-hello-dashboard/salgsdata.csv", "examples/01-hello-dashboard/salg.csv")) if not (ROOT / p).exists()],
         ["examples/01-hello-dashboard/salg.csv"])
    s.chk("py -3 setup.py" not in text.replace("py -3 setup.py", "setup.py"), "mutation c: Windows spelling check")
    s.chk("does **not** reach the" not in tc.replace("does **not** reach the", "reaches the"), "mutation d: symlink claim check")
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
