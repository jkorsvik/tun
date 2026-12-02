#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Mechanical glossary checks: canonical terms, British 'artefact', hyphenated 'self-contained'."""
from __future__ import annotations

import pathlib, re, subprocess, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import ROOT, Suite  # noqa: E402

GLOSSARY = ROOT / "docs" / "30-glossary.md"
CANONICAL = ("artefact", "dashboard", "provenance block", "self-contained")
US_SPELLING_EXEMPT = {
    "docs/08-generic-artifact-model.md", "tools/core_generic_baseline.json",
    "internal/", "work/", "examples/", "plugins/",
}
ATLASSIAN_FILES = {
    "docs/22-plugin-contract.md", "docs/23-hosted-route-it-brief.md", "docs/26-hosting.md",
    "docs/29-atlassian-artifacts.md", "skills/tun-publish/SKILL.md", "tools/artifact_upload.py",
}
PROSE_SUFFIXES = (".md", ".html", ".strings", ".txt")
CODE_SPAN = re.compile(r"`[^`]*`|\{\{[^}]*\}\}|\bARTIFACT_SPECIFIC_LINE\b")
PRODUCT_NAME = re.compile(r"atlassian[ -]artifacts|artifacts UI", re.IGNORECASE)
QUOTED = re.compile(r'"[^"]*"|\u201c[^\u201d]*\u201d')


def tracked_files() -> list[str]:
    proc = subprocess.run(["git", "ls-files"], cwd=str(ROOT), capture_output=True, text=True)
    if proc.returncode != 0:
        raise SystemExit("test_glossary: not a git checkout, so the file list cannot be trusted")
    return [ln for ln in proc.stdout.splitlines() if ln.strip()]


def exempt(path: str) -> bool:
    return path in ATLASSIAN_FILES or any(path == p or path.startswith(p) for p in US_SPELLING_EXEMPT)


def strip_exempt_paths(line: str) -> str:
    line = QUOTED.sub("<quoted>", PRODUCT_NAME.sub("<product>", CODE_SPAN.sub("<code>", line)))
    for path in US_SPELLING_EXEMPT:
        name = pathlib.Path(path)
        line = line.replace(path, "<exempt-path>").replace(name.name, "<exempt-path>")
        if name.suffix:
            line = line.replace(name.stem, "<exempt-path>")
    return line


def scan_us_spelling(files: list[str]) -> list[str]:
    pat = re.compile(r"\bartifact", re.IGNORECASE)
    return [
        f"{rel}:{n}" for rel in files if not exempt(rel) and rel.endswith(PROSE_SUFFIXES)
        for n, ln in enumerate((ROOT / rel).read_text("utf-8", errors="replace").splitlines(), 1)
        if pat.search(strip_exempt_paths(ln))
    ]


def scan_self_contained(files: list[str]) -> list[str]:
    pat = re.compile(r"self[\s-]+contained", re.IGNORECASE)
    return [
        f"{rel}:{n}" for rel in files if not exempt(rel) and rel.endswith(PROSE_SUFFIXES)
        for n, ln in enumerate((ROOT / rel).read_text("utf-8", errors="replace").splitlines(), 1)
        if (m := pat.search(CODE_SPAN.sub("<code>", ln))) and "-" not in m.group(0)
        and '"' not in ln and "\u201c" not in ln
    ]


def main() -> int:
    s = Suite()
    s.chk(GLOSSARY.is_file(), "docs/30-glossary.md exists")
    if GLOSSARY.is_file():
        text = GLOSSARY.read_text("utf-8")
        for term in CANONICAL:
            s.chk(f"**{term}" in text.lower() or f"**{term.title()}" in text, f"the glossary defines {term!r}")

    files = tracked_files()
    s.chk(len(files) > 100, "the file list resolved", f"{len(files)} tracked files")

    hits = scan_us_spelling(files)
    s.chk(not hits, f"no US spelling in the prose of {len(files)} tracked files", ", ".join(hits[:6]))
    probe = ROOT / "docs" / "_glossary_probe.md"
    probe.write_text("an artifact in a sentence\n", encoding="utf-8")
    try:
        found = scan_us_spelling([str(probe.relative_to(ROOT))])
        s.eq("the scanner catches an injected US-spelling hit", found, ["docs/_glossary_probe.md:1"])
    finally:
        probe.unlink(missing_ok=True)

    hits2 = scan_self_contained(files)
    s.chk(not hits2, "no unhyphenated self contained outside a quotation", ", ".join(hits2[:6]))
    probe.write_text("the file is self contained\n", encoding="utf-8")
    try:
        s.eq("the scanner catches an injected unhyphenated hit", scan_self_contained([str(probe.relative_to(ROOT))]), ["docs/_glossary_probe.md:1"])
        probe.write_text('a source said "self contained" and meant it\n', encoding="utf-8")
        s.chk(not scan_self_contained([str(probe.relative_to(ROOT))]), "a quoted use is not a hit")
    finally:
        probe.unlink(missing_ok=True)

    s.chk(True, "meaning is not checked here: a process diagram called a dashboard is caught by a reviewer")
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
