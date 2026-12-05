#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""release_check.py — verify the six-step release route from git state."""
from __future__ import annotations

import argparse, json, os, pathlib, shutil, subprocess, sys

DEFAULTS = {"export_dir": "~/dev/work/tun-export", "export_branch": "chore/sanitise-for-export",
            "internal": "internal,plugins/tun", "packager": "~/dev/personal/raiwork-tun-plugin"}
PUBLIC_REPO = os.environ.get("TUN_PUBLIC_REPO", "example/tun")

class Undecidable(Exception): pass
class Bad(Exception): pass

newest_output = lambda d: (outs[-1] if (outs := sorted(p for p in d.glob("out-*") if p.is_dir())) else None) if d.is_dir() else None  # noqa: E731


def git(cwd: pathlib.Path, *args: str) -> str:
    proc = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, timeout=120)
    if proc.returncode != 0: raise Bad(f"git {' '.join(args)} failed in {cwd}: {(proc.stderr or proc.stdout).strip().splitlines()[:1]}")  # noqa: E701
    return proc.stdout.strip()


def remote_tip(cwd: pathlib.Path, branch: str) -> str:
    if not (out := git(cwd, "ls-remote", "origin", f"refs/heads/{branch}")): raise Bad(f"origin has no branch {branch}")  # noqa: E701
    return out.split()[0]


def tree(repo: pathlib.Path, rev: str, drop: tuple[str, ...] = ()) -> dict[str, str]:
    return {path: parts[2] for line in git(repo, "ls-tree", "-r", rev).splitlines()
            for meta, _, path in [line.partition("\t")] if len(parts := meta.split()) >= 3 and parts[1] == "blob"
            and not any(path == d or path.startswith(d + "/") for d in drop)}


def diff_note(want: dict[str, str], got: dict[str, str], wn: str, gn: str) -> str:
    bits = [f"{lbl}: {', '.join(ps[:6])}{f' and {len(ps) - 6} more' if len(ps) > 6 else ''}"
            for lbl, ps in ((f"only in {wn}", sorted(set(want) - set(got))), (f"only in {gn}", sorted(set(got) - set(want))),
                            ("content differs", sorted(p for p in set(want) & set(got) if want[p] != got[p]))) if ps]
    return f"{len(want)} file(s) in {wn}, {len(got)} in {gn}; " + "; ".join(bits)


def step_forge(repo: pathlib.Path) -> str:
    if (br := git(repo, "rev-parse", "--abbrev-ref", "HEAD")) != "main": raise Bad(f"HEAD is {br}, not main: the route starts after the merge lands")  # noqa: E701
    if dirty := git(repo, "status", "--porcelain"): raise Bad(f"{len(dirty.splitlines())} uncommitted path(s): build from a commit, not a working tree")  # noqa: E701
    tr, ac = git(repo, "rev-parse", "origin/main"), remote_tip(repo, "main")
    if tr != ac: raise Bad(f"origin/main is {tr[:7]} locally and {ac[:7]} on the forge: fetch first")  # noqa: E701
    return f"origin/main {ac[:7]}, worktree clean"


def step_export_branch(repo: pathlib.Path, branch: str) -> str:
    tip = remote_tip(repo, branch)
    git(repo, "fetch", "-q", "origin", f"+refs/heads/{branch}:refs/remotes/origin/{branch}")
    if (local := git(repo, "rev-parse", f"origin/{branch}")) != tip: raise Bad(f"origin/{branch} is {local[:7]} locally and {tip[:7]} on the forge")  # noqa: E701
    if subprocess.run(["git", "merge-base", "--is-ancestor", "origin/main", tip], cwd=str(repo), capture_output=True).returncode != 0:
        raise Bad(f"{branch} does not contain main: {git(repo, 'rev-list', '--count', f'{tip}..origin/main')} commit(s) would not be exported")
    return f"{branch} {tip[:7]} contains origin/main"


def step_export_output(repo: pathlib.Path, branch: str, out: pathlib.Path, internal: tuple[str, ...]) -> str:
    if not out.is_dir(): raise Undecidable(f"no export output at {out}")  # noqa: E701
    want = tree(repo, f"origin/{branch}", drop=internal)
    try: got = tree(out, "HEAD")  # noqa: E701
    except Bad as exc: raise Undecidable(f"{out.name} is not a git repository: {exc}") from exc  # noqa: E701
    if want != got: raise Bad(f"{out.name} is not origin/{branch}: " + diff_note(want, got, "the branch", out.name))  # noqa: E701
    return f"{out.name} == origin/{branch} minus {len(internal)} internal path(s), {len(got)} file(s)"


def step_public(export_out: pathlib.Path, public: pathlib.Path) -> str:
    if not (public / ".git").exists(): raise Undecidable(f"no public clone at {public}")  # noqa: E701
    want = tree(export_out, "HEAD")
    try: got = tree(public, "HEAD")  # noqa: E701
    except Bad as exc: raise Undecidable(f"{public} has no HEAD: {exc}") from exc  # noqa: E701
    if want != got: raise Bad(diff_note(want, got, "the export", "the public tree"))  # noqa: E701
    return f"{len(got)} file(s) identical to the export output"


def step_public_ci(public: pathlib.Path, runs: list | None = None) -> str:
    if runs is None:
        try: proc = subprocess.run(["gh", "api", f"repos/{PUBLIC_REPO}/actions/runs?per_page=20"], capture_output=True, text=True, timeout=90)  # noqa: E701
        except OSError: raise Undecidable("gh is not installed")  # noqa: E701
        if proc.returncode != 0: raise Undecidable(f"gh could not read {PUBLIC_REPO}: {(proc.stderr or '').strip()[:120]}")  # noqa: E701
        try: runs = json.loads(proc.stdout or "{}").get("workflow_runs", [])  # noqa: E701
        except (json.JSONDecodeError, AttributeError): raise Undecidable("gh returned something that is not a run list")  # noqa: E701
    if not (public / ".git").exists(): raise Undecidable("the public clone is needed to tell which commits this one contains")  # noqa: E701
    head = git(public, "rev-parse", "HEAD")
    contained = [r for r in runs if (s := r.get("head_sha")) and (s == head or subprocess.run(["git", "merge-base", "--is-ancestor", s, head], cwd=str(public), capture_output=True).returncode == 0)]
    if not contained: raise Undecidable(f"no run among the last 20 is for a commit {head[:7]} contains")  # noqa: E701
    if red := [r for r in contained if r.get("conclusion") not in ("success", "skipped")]:
        raise Bad("; ".join(f"{r.get('name')} on {r['head_sha'][:7]}: {r.get('conclusion')}" for r in red[:3]))
    return (f"{mine[0].get('name')} green on the release commit {head[:7]}" if (mine := [r for r in contained if r.get("head_sha") == head])
            else f"newest run for a contained commit is {contained[0].get('name')} on {contained[0]['head_sha'][:7]}: success")


def step_packager(packager: pathlib.Path, public: pathlib.Path) -> str:
    if not packager.is_dir() or not (public / ".git").exists():
        raise Undecidable(f"no packager at {packager}" if not packager.is_dir() else "the packager check needs the public clone")
    sha, pin_file = git(public, "rev-parse", "HEAD"), packager / "UPSTREAM_COMMIT"
    if not pin_file.is_file(): raise Bad(f"no UPSTREAM_COMMIT file in {packager.name}")  # noqa: E701
    pinned = pin_file.read_text(encoding="utf-8").strip()
    if len(pinned) != 40 or any(c not in "0123456789abcdef" for c in pinned): raise Bad(f"UPSTREAM_COMMIT holds {pinned[:20]!r}, not a 40-character SHA")  # noqa: E701
    if not sha.startswith(pinned[:7]) and not pinned.startswith(sha[:7]): raise Bad(f"UPSTREAM_COMMIT is {pinned[:7]}, public main is {sha[:7]}")  # noqa: E701
    if not (packager / "dist" / "unpacked").is_dir(): raise Undecidable("no dist/unpacked yet: build with tools/build.sh, then re-run")  # noqa: E701
    return f"UPSTREAM_COMMIT {pinned[:7]} == public main, dist/unpacked present"


def run(args) -> int:
    repo, export_dir, public = pathlib.Path(args.repo).expanduser().resolve(), pathlib.Path(args.export_dir).expanduser(), pathlib.Path(args.public).expanduser()
    internal, steps = tuple(p.strip() for p in args.internal.split(",") if p.strip()), []

    def rec(name: str, fn, *fargs):
        try: steps.append((name, "PASS", fn(*fargs)))  # noqa: E701
        except Bad as exc: steps.append((name, "FAIL", str(exc)))  # noqa: E701
        except Undecidable as exc: steps.append((name, "SKIP", str(exc)))  # noqa: E701

    rec("1 internal forge at the release state", step_forge, repo)
    rec("2 the export branch carries that main", step_export_branch, repo, args.export_branch)
    out = pathlib.Path(args.out).expanduser() if args.out else newest_output(export_dir)
    if out is None:
        steps.extend((("3 the export output is that export branch", "SKIP", f"no out-* directory in {export_dir}"), ("4 the public tree is that output, byte for byte", "SKIP", "no export output to compare")))
    else:
        rec("3 the export output is that export branch", step_export_output, repo, args.export_branch, out, internal)
        rec("4 the public tree is that output, byte for byte", step_public, out, public)
    runs = None
    if args.runs_json:
        try:
            raw = json.loads(pathlib.Path(args.runs_json).expanduser().read_text(encoding="utf-8"))
            runs = raw.get("workflow_runs", []) if isinstance(raw, dict) else raw
            if not isinstance(runs, list): raise ValueError("expected a run list")  # noqa: E701
        except (OSError, ValueError) as exc:
            steps.append(("5 public CI is green on that commit", "FAIL", f"--runs-json could not be read: {exc}")); runs = "unreadable"  # noqa: E702
    if runs != "unreadable": rec("5 public CI is green on that commit", step_public_ci, public, runs)  # noqa: E701
    rec("6 the Marketplace packager names that commit", step_packager, pathlib.Path(args.packager).expanduser(), public)
    if args.json: print(json.dumps({"repo": str(repo), "steps": [{"step": n, "status": s, "detail": d} for n, s, d in steps]}, indent=2))  # noqa: E701
    else:
        w, c = max(len(n) for n, _, _ in steps), {s: sum(1 for _, st, _ in steps if st == s) for s in ("PASS", "FAIL", "SKIP")}
        print("".join(f"\n  {s:4}  {n.ljust(w)}  {d}" for n, s, d in steps))
        print(f"\nrelease check: {c['PASS']} passed, {c['FAIL']} failed, {c['SKIP']} undecided"
              + ("\nrelease check: FAIL - do not ship" if c["FAIL"] else ("\nrelease check: UNDECIDED - nothing here says this is releasable" if c["SKIP"] else "")))
    if any(s == "FAIL" for _, s, _ in steps): return 1  # noqa: E701
    if args.require_all and any(s == "SKIP" for _, s, _ in steps):
        print("release check: FAIL - --require-all and a step was undecided", file=sys.stderr); return 1  # noqa: E702
    return 3 if any(s == "SKIP" for _, s, _ in steps) else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    for f, k in (("--repo", None), ("--export-dir", "export_dir"), ("--export-branch", "export_branch"), ("--out", None), ("--public", None), ("--packager", "packager"), ("--internal", "internal"), ("--runs-json", None)):
        ap.add_argument(f, default="." if f == "--repo" else (DEFAULTS[k] if k else None))
    ap.add_argument("--require-all", action="store_true"); ap.add_argument("--json", action="store_true")  # noqa: E702
    args = ap.parse_args(argv)
    args.public = args.public or str(pathlib.Path(args.export_dir).expanduser() / "jk-tun")
    if shutil.which("git") is None:
        print("release check: FAIL - git is not on PATH", file=sys.stderr); return 2  # noqa: E702
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
