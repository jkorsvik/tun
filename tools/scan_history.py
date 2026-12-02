#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""scan_history.py — repeatable pre-publication scan across working tree and git refs."""
from __future__ import annotations

import argparse
import pathlib
import re
import shutil
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import check_no_real_data  # noqa: E402
import tree_scan  # noqa: E402

G, R, Y, D, B, Z = ("\033[32m", "\033[31m", "\033[33m", "\033[2m", "\033[1m", "\033[0m") if sys.stdout.isatty() else ("",) * 6
INTERNAL_PATTERNS: dict[str, str] = {
    "internal host":      r"\b[a-z0-9-]+\.(?:tech\.)?eksempel\.no\b",
    "internal forge":     r"\beksempel\.ghe\.com\b",
    "internal programme": r"\b(?:plattformen|Juridisk)\b",
    "snowflake account":  r"\beksempelasa-[a-z0-9_]+\b",
    "actions run id":     r"\brun \d{6,}\b",
}


def _refs() -> list[str]:
    out = subprocess.run(["git", "-C", str(tree_scan.REPO), "for-each-ref", "--format=%(refname)"],
                         capture_output=True, text=True, env=tree_scan.clean_env())
    return [r for r in out.stdout.split() if r]


def _grep_history(pattern: str) -> list[str]:
    proc = subprocess.run(["git", "-C", str(tree_scan.REPO), "grep", "-I", "-n", "-E", pattern, "--all-match", "--"],
                          capture_output=True, text=True, env=tree_scan.clean_env())
    return [ln for ln in proc.stdout.splitlines() if ln]


def scan_working_tree() -> tuple[int, int]:
    try:
        files = check_no_real_data.tracked_text()
    except tree_scan.ScopeError as exc:
        print(f"{R}✗ scope error{Z} {exc}", file=sys.stderr)
        raise SystemExit(2)
    personal: list[str] = []
    internal: dict[str, set[str]] = {name: set() for name in INTERNAL_PATTERNS}
    compiled = {n: re.compile(p) for n, p in INTERNAL_PATTERNS.items()}
    for rel in files:
        path = tree_scan.REPO / rel
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        personal.extend(f"{rel}:{ln}  {kind}: {shown}" for ln, kind, shown in check_no_real_data.scan_text(rel, text))
        for name, rx in compiled.items():
            if rx.search(text):
                internal[name].add(rel)

    print(f"{B}category 1: personal data (working tree){Z}")
    print(f"  {R}✗ {len(personal)} finding(s){Z}" + "".join(f"\n    {ln}" for ln in personal[:15]) if personal else f"  {G}✓ none{Z}")
    print(f"\n{B}category 2: internal references (working tree){Z}")
    total_internal = sum(len(v) for v in internal.values())
    for name, hits in internal.items():
        print(f"  {Y}•{Z} {name:<20} {len(hits):3d} file(s)  {D}e.g. {sorted(hits)[0]}{Z}" if hits else f"  {G}✓{Z} {name:<20}   0")
    return len(personal), total_internal


def _find_gitleaks() -> str | None:
    return shutil.which("gitleaks") or next(
        (c for c in ("/opt/homebrew/bin/gitleaks", "/usr/local/bin/gitleaks", "/home/linuxbrew/.linuxbrew/bin/gitleaks")
         if pathlib.Path(c).is_file()), None)


def scan_history() -> int:
    refs = _refs()
    print(f"\n{B}history{Z}\n  {len(refs)} ref(s) in this clone")
    proc = subprocess.run(["git", "-C", str(tree_scan.REPO), "log", "--all", "--oneline", "--", "work/"],
                          capture_output=True, text=True, env=tree_scan.clean_env())
    work_commits = [ln for ln in proc.stdout.splitlines() if ln]
    print(f"  {R}✗ work/ appears in {len(work_commits)} commit(s){Z}" if work_commits else f"  {G}✓ work/ appears in no reachable commit{Z}")
    print(f"\n{B}category 3: secrets{Z}")
    gitleaks = _find_gitleaks()
    if gitleaks is None:
        print(f"  {Y}⚠ gitleaks not installed — category 3 is UNKNOWN, not clean{Z}")
        return 2
    proc = subprocess.run([gitleaks, "detect", "--source", str(tree_scan.REPO), "--no-banner", "--redact", "--exit-code", "1"],
                          capture_output=True, text=True)
    if proc.returncode == 0:
        print(f"  {G}✓ gitleaks found no secrets{Z}")
        return 0
    print(f"  {R}✗ gitleaks reported findings{Z}" + "".join(f"\n    {ln}" for ln in (proc.stdout + proc.stderr).splitlines()[:25]))
    return 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--working", action="store_true", help="working tree only")
    ap.add_argument("--refs", action="store_true", help="list refs and exit")
    args = ap.parse_args(argv)
    if args.refs:
        for ref in _refs():
            print(ref)
        return 0
    personal, internal = scan_working_tree()
    history_status = 0 if args.working else scan_history()
    print("\n" + "─" * 72)
    if personal:
        print(f"{R}Not publishable{Z}: personal data is present in tracked files.")
        return 1
    if history_status == 2:
        print(f"{Y}Incomplete{Z}: category 3 was not scanned; install gitleaks and re-run.")
        return 2
    if history_status == 1:
        print(f"{R}Not publishable{Z}: secrets reported.")
        return 1
    if internal:
        print(f"{Y}Decisions outstanding{Z}: {internal} internal reference(s) need review (docs/20).")
        return 1
    print(f"{G}Categories 1-3 clean in this clone.{Z}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
