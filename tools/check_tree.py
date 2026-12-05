#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""check_tree.py — run tenant-constraint, real-data, and core-boundary gates over tracked files."""
from __future__ import annotations

import argparse, contextlib, io, pathlib, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import check_core_is_generic, check_no_real_data, tree_scan  # noqa: E402

G, R, Y, D, B, Z = ("\033[32m", "\033[31m", "\033[33m", "\033[2m", "\033[1m", "\033[0m") if sys.stdout.isatty() else ("",) * 6


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--quiet", action="store_true"); ap.add_argument("--list", action="store_true")  # noqa: E702
    args = ap.parse_args(argv)
    try:
        if args.list:
            print("\n".join(tree_scan.tracked_html())); return 0  # noqa: E702
        files, failing = tree_scan.scan()
        data_text_files, all_tracked = check_no_real_data.tracked_text(), tree_scan.tracked_paths()
    except tree_scan.ScopeError as exc:
        print(f"{R}✗ scope error{Z} {exc}", file=sys.stderr); return 2  # noqa: E702

    regressions, stale = tree_scan.diff_against_debt(failing)
    shape_hits = [(rel, ln, kind, shown) for rel in data_text_files if (tree_scan.REPO / rel).exists()
                  for ln, kind, shown in check_no_real_data.scan_text(rel, (tree_scan.REPO / rel).read_text(encoding="utf-8", errors="replace"))]
    location_hits = [rel for rel in all_tracked if pathlib.Path(rel).suffix.lower() in check_no_real_data.DATA_SUFFIXES and not check_no_real_data.data_file_is_allowed(rel)]

    if not args.quiet:
        w = max(len(n) for n in tree_scan.CHECKS)
        print(f"{B}tenant-constraint gates over the tracked tree{Z}\n  scope: {len(files)} tracked .html file(s)\n" + "─" * 72)
        for name, (_, applies, row) in tree_scan.CHECKS.items():
            bad, debt = failing[name], failing[name] & tree_scan.KNOWN_DEBT.get(name, set())
            new = bad - debt
            icon, col, note = ("✗", R, f"{len(new)} NEW") if new else (("•", Y, f"{len(debt)} known debt") if debt else ("✓", G, "clean"))
            print(f"  {col}{icon}{Z} {name:<{w}}  {D}{row:<16}{Z} {sum(1 for f in files if applies(f)):2d} checked  {col}{note}{Z}")
        for name, tag, n, bad, ok_note in (("personal-data", "shapes", len(data_text_files), len(shape_hits), "clean"),
                                           ("data-files", "locations", len(all_tracked), len(location_hits), f"{len(check_no_real_data.ALLOWED_DATA)} allowed")):
            ic, cl, nt = ("✗", R, f"{bad} finding(s)" if name == "personal-data" else f"{bad} unexpected") if bad else ("✓", G, ok_note)
            print(f"  {cl}{ic}{Z} {name:<{w}}  {D}{tag:<16}{Z} {n:2d} checked  {cl}{nt}{Z}")
        print("─" * 72)

    if regressions:
        print(f"\n{R}✗ FAIL{Z} — {sum(len(v) for v in regressions.values())} new violation(s):"
              + "".join(f"\n\n  {B}{n}{Z} ({tree_scan.CHECKS[n][2]})" + "".join(f"\n    • {p}" for p in sorted(ps)) for n, ps in regressions.items()))
    if stale:
        print(f"\n{Y}✗ FAIL{Z} — known debt that now passes; remove from KNOWN_DEBT in tools/tree_scan.py:"
              + "".join(f"\n\n  {B}{n}{Z}" + "".join(f"\n    • {p}" for p in sorted(ps)) for n, ps in stale.items()))
    if shape_hits or location_hits:
        print(f"\n{R}✗ FAIL{Z} — real or personal data in tracked files."
              + "".join(f"\n    {r}:{ln}  {k}: {s}" for r, ln, k, s in shape_hits[:10])
              + "".join(f"\n    {r}  (data file outside an expected location)" for r in location_hits[:10]))

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        b_rc = check_core_is_generic.main(["--quiet"])
    if b_rc != 0:
        print(f"\n{R}✗ FAIL{Z} — core/plugin boundary:" + "".join(f"\n  {ln}" for ln in buf.getvalue().splitlines() if ln.strip()))
    if regressions or stale or shape_hits or location_hits or b_rc != 0:
        return 1
    total_debt = sum(len(v) for v in tree_scan.KNOWN_DEBT.values())
    print(f"\n{G}✓ PASS{Z} — {len(files)} tracked file(s) clean" + (f" ({total_debt} known debt in tools/tree_scan.py)." if total_debt else ", no known debt left."))
    return 0


if __name__ == "__main__":
    sys.exit(main())
