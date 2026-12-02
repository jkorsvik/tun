#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""test_gate_coverage.py — is every shipped artefact actually measured by something?"""
from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import Suite  # noqa: E402
import verify_documented as documented  # noqa: E402

KNOWN_UNDOCUMENTED = {
    "examples/16-embedding-mode-comparison-poc/embedding-mode-comparison-poc.html":
        "the README names it but runs no verify command; embedding question answered in docs/11",
    "examples/22-xlsx-from-file/xlsx-from-file.html":
        "measured by verify_xlsx_from_file.py, which locates the file itself",
    "examples/27-survey-board/survey-en.html":
        "same build as survey.html with --lang en, and the README verifies that one",
    "examples/34-folder-index/saker-dashboard.html":
        "one of three artefacts the index lists; tests/test_folder_index.py builds its own copies",
    "examples/34-folder-index/saker-register.html":
        "one of three artefacts the index lists; see saker-dashboard.html",
    "examples/34-folder-index/saker-sammenligning.html":
        "one of three artefacts the index lists; see saker-dashboard.html",
    "examples/31-survey-crosstab/survey-crosstab.html":
        "tests/test_survey_crosstab.py builds and walks it in a browser; fixture for that suite",
    "examples/56-functional-app/snapshot.html":
        "verify_functional_app.py opens an equivalent snapshot; test_functional_app.py checks parity",
}


def named_by_commands(commands) -> tuple[set[str], list[str]]:
    named, missing = set(), []
    for entry in commands:
        base = pathlib.Path(entry[1])
        words = entry[2] if isinstance(entry[2], (list, tuple)) else [entry[2]]
        for word in map(str, words):
            if not word.endswith(".html"):
                continue
            path = base / word if (base / word).exists() else ROOT / word
            if path.exists():
                named.add(path.resolve().relative_to(ROOT).as_posix())
            else:
                missing.append(word)
    return named, missing


def shipped() -> list[pathlib.Path]:
    return [p for p in sorted((ROOT / "examples").rglob("*.html"))
            if not p.name.endswith((".template.html", ".fragment.html"))]


def audit(named: set[str], files: list[pathlib.Path]) -> tuple[list[str], list[str]]:
    unmeasured = [rel for p in files if (rel := p.relative_to(ROOT).as_posix()) not in named and rel not in KNOWN_UNDOCUMENTED]
    stale = [f"{rel}: gone" if not (ROOT / rel).exists() else f"{rel}: now documented, so the entry must go"
             for rel in KNOWN_UNDOCUMENTED if not (ROOT / rel).exists() or rel in named]
    return unmeasured, stale


def main() -> int:
    s = Suite()
    commands = documented.commands()
    s.chk(len(commands) >= 20, "documented commands are found", f"only {len(commands)}")
    named, missing = named_by_commands(commands)
    s.chk(not missing, "every artefact a documented command names exists", ", ".join(missing))
    s.chk(len(named) >= 20, "documented set is larger than undocumented one", f"{len(named)} named")

    files = shipped()
    s.chk(len(files) >= 30, "shipped artefacts are found", f"only {len(files)}")
    unmeasured, stale = audit(named, files)
    s.chk(not unmeasured, "every shipped artefact is named by a documented command or listed", "; ".join(unmeasured))
    s.chk(not stale, "no entry on the list has gone stale", "; ".join(stale))
    measured = [p for p in files if p.relative_to(ROOT).as_posix() in named]
    debt = [p for p in files if p.relative_to(ROOT).as_posix() not in named]
    s.chk(len(measured) + len(debt) == len(files), "accounting adds up", f"{len(measured)}+{len(debt)}!={len(files)}")
    s.chk(len(debt) == len(KNOWN_UNDOCUMENTED), "every unmeasured file is on the list once", f"{len(debt)} vs {len(KNOWN_UNDOCUMENTED)}")

    # Mutation controls (keep ROOT / ... path expressions for test_gate_inputs.py)
    unmeasured_m, _ = audit(named, files + [ROOT / "examples" / "99-not-there" / "ny.html"])
    s.chk("examples/99-not-there/ny.html" in unmeasured_m, "new unverified artefact reported", str(unmeasured_m))
    unmeasured_twin, _ = audit({"examples/34-folder-index/index.html"}, [ROOT / "examples" / "99-not-there" / "index.html"])
    s.chk("examples/99-not-there/index.html" in unmeasured_twin, "another example's index.html does not count", str(unmeasured_twin))
    KNOWN_UNDOCUMENTED["examples/99-not-there/ny.html"] = "invented"
    _, stale_m = audit(named, files)
    s.chk(any("99-not-there" in x for x in stale_m), "entry pointing at nothing is reported", str(stale_m))
    del KNOWN_UNDOCUMENTED["examples/99-not-there/ny.html"]
    s.chk(len(KNOWN_UNDOCUMENTED) == len(set(KNOWN_UNDOCUMENTED)) == 8, "list is back as it was", str(len(KNOWN_UNDOCUMENTED)))
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
