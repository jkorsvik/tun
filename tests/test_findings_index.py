#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 The Tún authors
"""Every row in docs/findings-index.md must point to a file that still holds its anchor."""
from __future__ import annotations

import pathlib, re, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import ROOT, Suite  # noqa: E402

INDEX = ROOT / "docs" / "findings-index.md"
ROW = re.compile(r"^\| (F\d{3}(?: F\d{3})*) \| (.+?) \| \[`[^`]+`\]\(([^)]+)\) \| (``? .+? ``?|`[^`]+`) \|$")


def check(index_text: str, root: pathlib.Path) -> tuple[int, list[str]]:
    rows, errs, seen = 0, [], set()
    for n, line in enumerate(index_text.splitlines(), 1):
        if not line.startswith("| F"):
            continue
        m = ROW.match(line)
        if not m:
            errs.append(f"line {n}: row does not parse")
            continue
        rows += 1
        ids, _, home, cell = m.groups()
        for i in ids.split():
            if i in seen:
                errs.append(f"line {n}: {i} listed twice")
            seen.add(i)
        target = (root / "docs" / home).resolve()
        anchor = cell.strip()[3:-3] if cell.strip().startswith("`` ") else cell.strip()[1:-1]
        if not target.is_file():
            errs.append(f"line {n}: {home} does not exist")
        elif anchor not in target.read_text(encoding="utf-8"):
            errs.append(f"line {n}: anchor not found in {home}: {anchor!r}")
    if rows == 0:
        errs.append("no rows parsed: the index or the parser is broken")
    return rows, errs


def main() -> int:
    s = Suite()
    good = INDEX.read_text(encoding="utf-8")
    rows, errs = check(good, ROOT)
    s.chk(not errs and rows > 0, f"all {rows} findings-index rows resolve", "; ".join(errs[:5]))
    first = next(ln for ln in good.splitlines() if ln.startswith("| F"))
    for name, text in (
        ("missing anchor", good.replace(first, first.rsplit("|", 2)[0] + "| `zz-no-such-anchor-zz` |", 1)),
        ("missing file", re.sub(r"\]\(([^)]+)\)", "](no-such-file.md)", good, count=1)),
        ("empty index", "# nothing\n"),
    ):
        s.chk(bool(check(text, ROOT)[1]), f"mutation control '{name}' caught")
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
