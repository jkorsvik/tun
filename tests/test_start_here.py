#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""START-HERE.md must work for a new reader, not only in this checkout."""
from __future__ import annotations

import os, pathlib, re, shlex, shutil, subprocess, sys, tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import PIN, ROOT, Suite  # noqa: E402


def documented_build(text: str) -> list[str]:
    cmds = [b[b.index("python3 tools/build_dashboard.py"):].replace("\\\n", " ").strip()
            for b in re.findall(r"```bash\n(.*?)```", text, re.S) if "python3 tools/build_dashboard.py" in b]
    assert len(cmds) == 1, f"expected one dashboard build, found {len(cmds)}"
    return [sys.executable, *shlex.split(cmds[0])[1:]]


def run(cmd: list[str], cwd: pathlib.Path) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(TZ="UTC", SOURCE_DATE_EPOCH=PIN, PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True)


def main() -> int:
    s = Suite()
    text = (ROOT / "START-HERE.md").read_text("utf-8")
    s.chk("[Start here](START-HERE.md)" in (ROOT / "README.md").read_text("utf-8"), "README links to START-HERE.md")
    for expected in ("setup.py --tool claude", "setup.py --tool agents", "ChatGPT, Grok", "not the tested Tún builders", "Split the data"):
        s.chk(expected in text, f"START-HERE includes {expected!r}")
    argv = documented_build(text)
    with tempfile.TemporaryDirectory(prefix="tun-start-here-") as tmp:
        clean = pathlib.Path(tmp)
        ign = shutil.ignore_patterns("__pycache__", "*.pyc", "*.png")
        for rel in ("tools", "templates", "examples/01-hello-dashboard"):
            shutil.copytree(ROOT / rel, clean / rel, ignore=ign)
        res = run(argv, clean)
        s.eq("clean-copy documented build succeeds", res.returncode, 0)
        artefact = clean / "work/demo.html"
        s.chk(artefact.is_file() and artefact.stat().st_size > 10_000, "demo.html produced")
        html = artefact.read_text("utf-8")
        for exp in ("Salg per region og produkt 2026", "Eksempeldata (syntetisk)", "Prosjekteier", "<html", "Region"):
            s.chk(exp in html, f"artefact contains {exp!r}")
        s.chk(not re.search(r"<script[^>]+src=", html, re.I) and not re.search(r"<link[^>]+href=[\"']https?://", html, re.I), "artefact is self-contained")
        (clean / "examples/01-hello-dashboard/salgsdata.csv").write_text("not,the,documented,input\n", encoding="utf-8")
        s.chk(run(argv, clean).returncode != 0, "damaged input stops the build")
    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
