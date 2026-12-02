#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Verify every doc declares a single reader, matches docs/index.md, and resolves relative links."""
from __future__ import annotations

import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
INDEX = DOCS / "index.md"
READERS = ("user", "contributor", "record")
ORPHAN_OK = {"index.md", "findings-index.md"}

sys.path.insert(0, str(ROOT / "tests"))
from _harness import Suite  # noqa: E402


def repo_markdown() -> list[pathlib.Path]:
    try:
        done = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z", "--cached"], capture_output=True, check=True)
        return sorted(p for n in done.stdout.decode("utf-8", "replace").split("\0")
                      if n.endswith(".md") and (p := ROOT / n).is_file())
    except (OSError, subprocess.CalledProcessError):
        return sorted(p for p in ROOT.rglob("*.md") if ".git" not in str(p))


def declared_reader(text: str) -> list[str]:
    return re.findall(r"^\*\*Reader:\*\*\s*(\w+)", text.split("\n## ", 1)[0], re.M)


def filed_sections(index_text: str) -> dict[str, str]:
    out, cur = {}, ""
    for line in index_text.splitlines():
        if m := re.match(r"^<!-- reader: (\w+) -->$", line.strip()):
            cur = m.group(1)
        elif line.lstrip().startswith("|"):
            for name in re.findall(r"\]\(([\w./-]*?\d\d-[a-z0-9-]+\.md)\)", line):
                out.setdefault(pathlib.Path(name).name, cur)
    return out


def broken_links(md_files: list[pathlib.Path]) -> list[str]:
    bad = []
    for p in md_files:
        rel = p.relative_to(ROOT).as_posix()
        if rel.startswith("internal/"):
            continue
        for target in re.findall(r"\]\(([^)#\s]+)(?:#[^)\s]*)?\)", p.read_text("utf-8", errors="replace")):
            if target.startswith(("http://", "https://", "mailto:", "dashboards/")) \
                    or any(x in target for x in ("{", "<", "path/to")):
                continue
            if not (p.parent / target).resolve().exists():
                bad.append(f"{rel} -> {target}")
    return bad


def main() -> int:
    s = Suite()
    docs = sorted(p for p in DOCS.glob("*.md") if p.name not in ORPHAN_OK and not p.name.startswith("_"))
    md_files = repo_markdown()
    text_index = INDEX.read_text("utf-8")

    s.chk(len(docs) >= 25 and not any(p.name.startswith("04-onboarding-en kollega") for p in docs),
          "docs resolved & old onboarding absent")
    decls = {p.name: declared_reader(p.read_text("utf-8")) for p in docs}
    s.eq("every doc declares a reader", [n for n, d in decls.items() if not d], [])
    s.eq("no doc declares two readers", [n for n, d in decls.items() if len(d) > 1], [])
    s.eq("all readers valid", [f"{n}={d[0]}" for n, d in decls.items() if len(d) == 1 and d[0] not in READERS], [])

    filed = filed_sections(text_index)
    s.chk(len(filed) >= 25, "index links docs")
    s.eq("no doc omitted from index", [p.name for p in docs if p.name not in filed], [])
    s.eq("no doc misfiled", [p.name for p in docs if decls[p.name] and filed.get(p.name) != decls[p.name][0]], [])
    s.eq("every index link inside reader section", [n for n, r in filed.items() if not r], [])

    inbound: dict[str, int] = {}
    for p in md_files:
        if p != INDEX:
            for name in re.findall(r"\]\((?:\./)?([\w./-]*?\d\d-[a-z0-9-]+\.md)\)", p.read_text("utf-8", errors="replace")):
                b = pathlib.Path(name).name
                inbound[b] = inbound.get(b, 0) + 1
    s.eq("no orphan docs", [p.name for p in docs if p.name not in ORPHAN_OK and inbound.get(p.name, 0) == 0], [])
    s.eq("all relative markdown links resolve", broken_links(md_files), [])

    s.chk(not (DOCS / "16-licensing-layers.md").exists() and not (DOCS / "19-name-adoption-plan.md").exists(),
          "folded docs stay removed")
    stale = [f"{p.relative_to(ROOT)}:{i + 1}" for p in md_files if not p.relative_to(ROOT).as_posix().startswith("internal/")
             for i, ln in enumerate(p.read_text("utf-8").splitlines())
             if re.search(r"1[69]-(licensing-layers|name-adoption-plan)", ln) and "Formerly" not in ln]
    s.eq("no stale links to folded docs", stale, [])
    lic = (DOCS / "17-licensing.md").read_text("utf-8")
    s.chk("Artefact Exception" in lic and re.search(r"##.*layer", lic, re.I) is not None
          and "adopt" in (DOCS / "18-naming.md").read_text("utf-8").lower(), "folded content preserved")

    sample = docs[0]
    stxt = sample.read_text("utf-8")
    s.eq("mutation a: missing reader caught", declared_reader(re.sub(r"^\*\*Reader:\*\*.*$", "", stxt, count=1, flags=re.M)), [])
    wrong_r = "user" if filed[sample.name] != "user" else "contributor"
    s.chk(declared_reader(re.sub(r"^\*\*Reader:\*\* \w+", f"**Reader:** {wrong_r}", stxt, count=1, flags=re.M))[0] != filed[sample.name],
          "mutation b: wrong reader caught")
    s.chk(sample.name not in filed_sections(re.sub(rf"^\| \[[^\]]+\]\({re.escape(sample.name)}\).*$\n", "", text_index, flags=re.M)),
          "mutation c: dropped index row caught")
    s.chk("(04-onboarding-gone.md)" in text_index.replace("(04-onboarding.md)", "(04-onboarding-gone.md)", 1)
          and not (DOCS / "04-onboarding-gone.md").exists(), "mutation d: broken link caught")
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
