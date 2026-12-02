#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Delete each fix covered by tests/test_builder_null_measures.py and require it to notice."""
from __future__ import annotations

import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
TEST = "tests/test_builder_null_measures.py"
BUILDER, TEMPLATE = "tools/build_dashboard.py", "templates/single-file-dashboard.html"
COPIED = ("tools", "templates", "tests", "plugins", "examples")
SKIPPED = 2
WITH_BROWSER = "uv run --extra verify python tests/mutate_builder_null_measures.py"

MUTATIONS = [
    ("B1 numeric check on rows[0] again", ("B1",), BUILDER,
     "    if not is_numeric_column(rows, args.measure):",
     "    if not isinstance(rows[0].get(args.measure), (int, float)):"),
    ("B1 hint list from rows[0] again", ("B1",), BUILDER,
     "{', '.join(c for c in cols if is_numeric_column(rows, c)) or '(none found)'}",
     "{', '.join(c for c in cols if isinstance(rows[0].get(c), (int, float))) or '(none found)'}"),
    ("B1 numeric check ignores a text value", ("B1",), BUILDER,
     "return bool(values) and all(isinstance(v, (int, float)) and not isinstance(v, bool)\n                                for v in values)",
     "return bool(values) and any(isinstance(v, (int, float)) and not isinstance(v, bool)\n                                for v in values)"),
    ("B1+B2 no note about rows without a value", ("B1", "B2"), BUILDER, "    if no_value:\n", "    if False:\n"),
    ("B1 charts sum NULL as 0 again", ("B1",), TEMPLATE,
     "for (const r of valued(rows, measure)) m.set(r[key], (m.get(r[key]) || 0) + val(r[measure]));",
     "for (const r of rows) m.set(r[key], (m.get(r[key]) || 0) + (Number(r[measure]) || 0));"),
    ("B1+B2 average over all rows again", ("B1", "B2"), TEMPLATE,
     "  const avg = n ? total / n : 0;", "  const avg = rows.length ? total / rows.length : 0;"),
    ("B1 table decides numeric on rows[0] again", ("B1",), TEMPLATE,
     "  const isNum = c => numCols.has(c);", '  const isNum = c => rows.length && typeof rows[0][c] === "number";'),
    ("B2 coerce_numbers writes 0 again", ("B2",), BUILDER,
     'row[col] = _parse_num(row[col]) if row[col] not in (None, "") else None',
     'row[col] = _parse_num(row[col]) if row[col] not in (None, "") else 0'),
    ("B2 page CSV reader writes 0 again", ("B2",), TEMPLATE,
     'rows.forEach(r => r[col] = r[col] === "" ? null : parseNum(r[col]));',
     'rows.forEach(r => r[col] = r[col] === "" ? 0 : parseNum(r[col]));'),
    ("B3 fixed tools/ path again", ("B3",), BUILDER,
     '    print("  next: python3 " + _shell_arg(_verifier_path()) + " " + _shell_arg(args.out.as_posix()))',
     '    print("  next: python3 tools/verify_dashboard.py " + str(args.out))'),
    ("B3 always absolute", ("B3",), BUILDER,
     "        return verifier.relative_to(pathlib.Path.cwd().resolve()).as_posix()",
     "        return verifier.as_posix()"),
    ("B3 no quoting", ("B3",), BUILDER, '    return f\'"{arg}"\' if " " in arg else arg', "    return arg"),
]


def copy_tree(dest: pathlib.Path) -> None:
    for part in COPIED:
        shutil.copytree(ROOT / part, dest / part, ignore=shutil.ignore_patterns("__pycache__"))


def run_mutations(test: str, mutations: list, fail_pat: str, with_browser: str) -> int:
    try:
        import playwright.sync_api  # noqa: F401
    except ImportError:
        print(f"SKIP playwright not installed. No mutation was run. Run: {with_browser}")
        return SKIPPED
    run = lambda tree: subprocess.run([sys.executable, str(tree / test)], capture_output=True, text=True, cwd=tree, timeout=600)
    failing = lambda out: re.findall(fail_pat, out, re.M)
    bad = 0
    with tempfile.TemporaryDirectory() as td:
        base = pathlib.Path(td) / "control"; copy_tree(base); r = run(base)
        if re.search(r"^  SKIP ", r.stdout, re.M):
            print(f"SKIP test skipped its browser half. Run: {with_browser}")
            return SKIPPED
        ok = r.returncode == 0 and not failing(r.stdout)
        print(f"{'ok  ' if ok else 'BAD '} control: unmutated copy is green")
        if not ok:
            print(r.stdout[-600:] + r.stderr[-300:]); return 1
        for i, (name, want, rel, fixed, before) in enumerate(mutations):
            tree = pathlib.Path(td) / f"m{i}"; copy_tree(tree); f = tree / rel
            text = f.read_text(encoding="utf-8")
            if text.count(fixed) != 1:
                print(f"BAD  {name}: expected fixed text once in {rel}, found {text.count(fixed)}")
                bad += 1; continue
            f.write_text(text.replace(fixed, before), encoding="utf-8")
            r = run(tree); hits = failing(r.stdout); cases = sorted(set(hits))
            want_list = sorted([want] if isinstance(want, str) else want)
            ok = r.returncode != 0 and cases == want_list; bad += not ok
            print(f"{'ok  ' if ok else 'BAD '} {name}: {len(hits)} check(s) red, in {cases or 'none'}")
    print(f"{len(mutations) - bad}/{len(mutations)} mutations caught")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(run_mutations(TEST, MUTATIONS, r"^  (?:FAIL|✗) (B\d):", WITH_BROWSER))
