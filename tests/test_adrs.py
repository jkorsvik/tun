#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every Architecture Decision Record is indexed, structured, and verifiable."""
from __future__ import annotations

import pathlib, re, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import ROOT, Suite  # noqa: E402

ADR_DIR = ROOT / "docs" / "adr"
INDEX, TEMPLATE = ADR_DIR / "README.md", ADR_DIR / "0000-template.md"
REQUIRED_SECTIONS = ("## Context", "## Decision", "## Consequences", "## Enforcement")
ADR_NAME = re.compile(r"^\d{4}-[a-z0-9-]+\.md$")
MD_LINK = re.compile(r"\[[^\]]+\]\(([^)]+)\)")


def broken_links_in_text(name: str, base_dir: pathlib.Path, text: str) -> list[str]:
    return [
        f"{name} -> {raw}" for raw in MD_LINK.findall(text)
        if (t := raw.split("#", 1)[0].strip()) and not t.startswith(("http://", "https://", "mailto:"))
        and not (base_dir / t).resolve().is_file()
    ]


def check_adr_tree(adr_files: list[pathlib.Path], index_text: str) -> list[str]:
    if not adr_files:
        return ["no numbered ADR files found"]
    problems: list[str] = []
    for path in adr_files:
        if path.name not in index_text:
            problems.append(f"{path.name} is not listed in docs/adr/README.md")
        text = path.read_text(encoding="utf-8")
        if not re.search(r"^\- \*\*Status:\*\*\s*(Proposed|Accepted|Superseded by \d{4})\b", text, re.M):
            problems.append(f"{path.name} is missing a valid Status line")
        problems.extend(f"{path.name} is missing {h}" for h in REQUIRED_SECTIONS if h not in text)
    return problems


def main() -> int:
    s = Suite()
    s.chk(ADR_DIR.is_dir(), "docs/adr/ exists")
    s.chk(INDEX.is_file(), "docs/adr/README.md exists")
    s.chk(TEMPLATE.is_file(), "docs/adr/0000-template.md exists")
    adrs = sorted(p for p in ADR_DIR.glob("*.md") if ADR_NAME.match(p.name) and p.name != TEMPLATE.name)
    s.chk(len(adrs) >= 5, "numbered ADRs were found", f"{len(adrs)} file(s)")
    index_text = INDEX.read_text(encoding="utf-8")
    problems = check_adr_tree(adrs, index_text)
    s.chk(not problems, "every ADR is indexed with Status and required sections", "; ".join(problems[:4]))
    bad_links = [b for p in (INDEX, *adrs) for b in broken_links_in_text(p.name, p.parent, p.read_text("utf-8"))]
    s.chk(not bad_links, "every relative link in docs/adr/ resolves to a file", "; ".join(bad_links[:4]))
    for rel in ("AGENTS.md", "CONTRIBUTING.md", "docs/index.md"):
        s.chk("adr/README.md" in (ROOT / rel).read_text("utf-8"), f"{rel} links to docs/adr/README.md")
    victim = adrs[0].name
    s.chk(any(victim in p for p in check_adr_tree(adrs, index_text.replace(victim, "0000-removed.md"))),
          "mutation: removing an ADR from the index is caught")
    s.chk(bool(check_adr_tree([], index_text)), "mutation: an empty ADR directory fails")
    s.eq("mutation: a broken relative link inside an ADR is caught",
         broken_links_in_text("0001.md", ADR_DIR, "See [missing](../99-does-not-exist.md)."),
         ["0001.md -> ../99-does-not-exist.md"])
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
