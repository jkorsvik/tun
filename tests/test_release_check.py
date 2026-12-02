#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""test_release_check.py — verify all six steps and failure modes of tools/release_check.py."""
from __future__ import annotations

import contextlib, io, json, os, pathlib, re, shutil, subprocess, sys, tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import Suite  # noqa: E402
import release_check  # noqa: E402

GIT_ENV = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
           "GIT_AUTHOR_NAME": "T", "GIT_COMMITTER_NAME": "T",
           "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_EMAIL": "t@example.com",
           "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}


def git(cwd: pathlib.Path, *args: str) -> str:
    proc = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, env=GIT_ENV, timeout=60)
    assert proc.returncode == 0, f"git {' '.join(args)} in {cwd}: {proc.stderr}"
    return proc.stdout.strip()


def write(path: pathlib.Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def commit_all(repo: pathlib.Path, msg: str = "c") -> str:
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", msg)
    return git(repo, "rev-parse", "HEAD")


def make_scenario(base: pathlib.Path) -> str:
    forge, src, out, public, packager = base / "forge.git", base / "src", base / "out-20260101-000000", base / "public", base / "packager"
    for d in (forge, src, out, public):
        d.mkdir(parents=True)
    git(forge, "init", "-q", "--bare", "-b", "main")
    git(src, "init", "-q", "-b", "main")
    git(src, "remote", "add", "origin", "../forge.git")
    files = (("a.txt", "alpha\n"), ("docs/b.txt", "beta\n"), ("export.sh", "#!/bin/sh\nSRC=src\n"))
    for rel, body in (*files, ("internal/secret.txt", "no\n"), ("plugins/eksempel/x.txt", "no\n")):
        write(src / rel, body)
    commit_all(src, "main")
    git(src, "push", "-q", "-u", "origin", "main")
    git(src, "checkout", "-q", "-b", "chore/sanitise-for-export")
    shutil.rmtree(src / "internal")
    shutil.rmtree(src / "plugins")
    commit_all(src, "sanitise")
    git(src, "push", "-q", "origin", "chore/sanitise-for-export")
    git(src, "checkout", "-q", "main")

    for repo, msg in ((out, "Tun: initial import"), (public, "Merge pull request #1")):
        git(repo, "init", "-q", "-b", "main")
        for rel, body in files:
            write(repo / rel, body)
        pub_sha = commit_all(repo, msg)
    write(packager / "UPSTREAM_COMMIT", pub_sha + "\n")
    (packager / "dist" / "unpacked").mkdir(parents=True)
    write(packager / "tools" / "build.sh", "#!/bin/sh\n")
    return pub_sha


def clone_sc(tpl: pathlib.Path, dest: pathlib.Path) -> dict[str, pathlib.Path]:
    shutil.copytree(tpl, dest)
    return {"forge": dest / "forge.git", "src": dest / "src", "out": dest / "out-20260101-000000",
            "public": dest / "public", "packager": dest / "packager"}


step_line = lambda out, n: next((ln.strip() for ln in out.splitlines() if re.match(rf"^\s*(PASS|FAIL|SKIP)\s+{n}\s", ln)), "")  # noqa: E731


def main() -> int:
    s = Suite()
    with tempfile.TemporaryDirectory(prefix="release-check-") as _tmp:
        base = pathlib.Path(_tmp)
        tpl = base / "tpl"
        pub_sha = make_scenario(tpl)
        runs_path = base / "runs.json"
        runs_path.write_text(json.dumps({"workflow_runs": [{"head_sha": pub_sha, "conclusion": "success", "status": "completed", "name": "gates"}]}), encoding="utf-8")

        def run_tool(sc: dict[str, pathlib.Path], *extra: str, sha: str | None = None) -> tuple[int, str]:
            rpath = runs_path
            if sha:
                rpath = sc["src"].parent / "runs.json"
                rpath.write_text(json.dumps({"workflow_runs": [{"head_sha": sha, "conclusion": "success", "status": "completed", "name": "gates"}]}), encoding="utf-8")
            argv = ["--repo", str(sc["src"]), "--export-dir", str(sc["out"].parent), "--out", str(sc["out"]),
                    "--public", str(sc["public"]), "--packager", str(sc["packager"]), "--runs-json", str(rpath), *extra]
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                return release_check.main(argv), buf.getvalue()

        sc = clone_sc(tpl, base / "clean")
        code, out = run_tool(sc)
        s.chk(code == 0 and "6 passed, 0 failed" in out and all("PASS" in step_line(out, n) for n in range(1, 7)),
              "clean release route exits 0 with all 6 steps PASS")
        s.chk("green on the release commit" in release_check.step_public_ci(
            sc["public"], runs=[{"head_sha": pub_sha, "conclusion": "success", "status": "completed", "name": "gates"}]), "green CI run passes")
        for lbl, rlist, exc_cls in (
            ("no CI run is Undecidable", [], release_check.Undecidable),
            ("red CI run fails", [{"head_sha": pub_sha, "conclusion": "failure", "status": "completed", "name": "gates"}], release_check.Bad),
            ("in-progress CI run fails", [{"head_sha": pub_sha, "conclusion": None, "status": "in_progress", "name": "gates"}], release_check.Bad),
        ):
            try:
                release_check.step_public_ci(sc["public"], runs=rlist)
                s.chk(False, lbl)
            except exc_cls:
                s.chk(True, lbl)

        sc_d = clone_sc(tpl, base / "dirty")
        write(sc_d["src"] / "uncommitted.txt", "oops\n")
        c, o = run_tool(sc_d)
        s.chk(c == 1 and "uncommitted" in step_line(o, 1), "dirty tree fails step 1")

        sc_m = clone_sc(tpl, base / "moved")
        git(base, "clone", "-q", str(sc_m["forge"]), "moved-other")
        write(base / "moved-other" / "c.txt", "gamma\n")
        commit_all(base / "moved-other", "merged")
        git(base / "moved-other", "push", "-q", "origin", "main")
        c, o = run_tool(sc_m)
        s.chk(c == 1 and "fetch" in step_line(o, 1), "unfetched origin/main fails step 1")

        sc_b = clone_sc(tpl, base / "behind")
        write(sc_b["src"] / "late.txt", "late\n")
        commit_all(sc_b["src"], "ahead")
        git(sc_b["src"], "push", "-q", "origin", "main")
        c, o = run_tool(sc_b)
        s.chk(c == 1 and "1 commit(s) would not be exported" in step_line(o, 2), "export branch behind main fails step 2")

        for name, mutate_out, needle in (
            ("short-out", lambda p: (p / "docs" / "b.txt").unlink(), "only in the branch: docs/b.txt"),
            ("leak", lambda p: write(p / "internal" / "secret.txt", "leak\n"), "internal"),
            ("drift", lambda p: write(p / "a.txt", "drifted\n"), "content differs: a.txt"),
        ):
            sc_o = clone_sc(tpl, base / name)
            mutate_out(sc_o["out"])
            commit_all(sc_o["out"])
            c, o = run_tool(sc_o)
            s.chk(c == 1 and needle in step_line(o, 3), f"{name} fails step 3")

        for name, rel, body, needle in (
            ("unsynced", "new.txt", "extra\n", "only in the public tree: new.txt"),
            ("public-edit", "a.txt", "edited\n", "content differs: a.txt"),
        ):
            sc_p = clone_sc(tpl, base / name)
            write(sc_p["public"] / rel, body)
            c, o = run_tool(sc_p, sha=commit_all(sc_p["public"]))
            s.chk(c == 1 and needle in step_line(o, 4), f"{name} fails step 4")

        for name, pin, needle in (("stale-pin", "0" * 40 + "\n", "UPSTREAM_COMMIT is 0000000"),
                                  ("bad-pin", '"$(tr -d)\n', "not a 40-character SHA")):
            sc_k = clone_sc(tpl, base / name)
            write(sc_k["packager"] / "UPSTREAM_COMMIT", pin)
            c, o = run_tool(sc_k)
            s.chk(c == 1 and needle in step_line(o, 6), f"{name} fails step 6")

        sc_np = clone_sc(tpl, base / "no-packager")
        shutil.rmtree(sc_np["packager"])
        c, o = run_tool(sc_np)
        s.chk(c == 3 and "UNDECIDED" in o and "SKIP" in step_line(o, 6) and run_tool(sc_np, "--require-all")[0] == 1,
              "undecided exits 3 with SKIP and fails under --require-all")

        c, o = run_tool(sc, "--json")
        steps = json.loads(o).get("steps", [])
        s.chk(c == 0 and len(steps) == 6 and all(set(st) == {"step", "status", "detail"} for st in steps), "JSON output carries all six steps")
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
