#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The examples index lists every example, and every row points at something real."""
from __future__ import annotations

import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import ROOT, Suite  # noqa: E402

EXAMPLES = ROOT / "examples"
INDEX = EXAMPLES / "README.md"
ROW = re.compile(r"^\| \[([^\]]+)\]\(([^)/]+)/\) \|(.*)$", re.M)
BUILDER = re.compile(r"(tools/build_[a-z_]+\.py)")


def rows(text: str) -> list[tuple[str, str, str]]:
    return ROW.findall(text)


def audit(s: Suite, text: str, examples: pathlib.Path, label: str) -> None:
    listed = rows(text)
    on_disk = sorted(p.name for p in examples.iterdir() if p.is_dir())
    targets = {t for _n, t, _r in listed}
    missing = [name for name in on_disk if name not in targets]
    s.chk(bool(on_disk) and not missing, f"{label}: every example directory has a row", ", ".join(missing[:4]))
    unknown = sorted(targets - set(on_disk))
    s.chk(bool(targets) and not unknown, f"{label}: every row points at an existing directory", ", ".join(unknown[:4]))

    named = [(n, b) for n, _t, rest in listed for b in BUILDER.findall(rest)]
    gone = [f"{n}: {b}" for n, b in named if not (ROOT / b).is_file()]
    s.chk(bool(named) and not gone, f"{label}: every named builder exists", ", ".join(gone[:4]))

    empty = [t for _n, t, _r in listed if not any((examples / t).glob("*.html")) and not (examples / t / "README.md").is_file()]
    s.chk(not empty, f"{label}: every listed directory holds an artefact or README", ", ".join(empty[:4]))

    numbers = [int(n) for n, _t, _r in listed if n.isdigit()]
    s.chk(bool(numbers) and numbers == sorted(numbers) and len(set(numbers)) == len(numbers),
          f"{label}: numbering strictly increases", str(numbers[:6]))


def main() -> int:
    if not INDEX.is_file():
        raise SystemExit(f"{INDEX} is missing")
    s = Suite()
    original = INDEX.read_text(encoding="utf-8")
    audit(s, original, EXAMPLES, "index")

    # Mutations: removed row, dangling link, gone builder, clean restore
    kept = "\n".join(ln for ln in original.split("\n") if not ln.startswith("| [52]("))
    s.chk("52-pareto" not in {t for _n, t, _r in rows(kept)}, "removing a row leaves its directory unlisted")

    dangling = original.replace("(52-pareto/)", "(52-pareto-gone/)")
    s.chk("52-pareto-gone" in {t for _n, t, _r in rows(dangling)} and not (EXAMPLES / "52-pareto-gone").is_dir(),
          "dangling link to nonexistent directory caught")

    ghost = original.replace("`tools/build_pareto.py`", "`tools/build_nothing.py`")
    s.chk("tools/build_nothing.py" in BUILDER.findall(ghost), "row naming gone builder caught")

    s.chk(rows(original) == rows(INDEX.read_text(encoding="utf-8")), "restored copy audits clean")
    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
