#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Live instructions use current names, not renamed-away repo or skill names."""
from __future__ import annotations

import pathlib, re, subprocess, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import ROOT, Suite  # noqa: E402

OLD_REPO = "onedrive" + "-native-dashboards"
OLD = re.compile(
    r"(?<!\w)(" + OLD_REPO + r")(?![\w-])|(?<![\w-])("
    r"dashboard-(?:new|data|help|publish|verify|\*)|(?<!tun-)powerbi-escape|sirkushest-kommunikasjon)(?![\w-])")
ANY = None
ALLOWED = {
    "internal/": ANY, "docs/18-naming.md": ANY, "tests/test_no_old_names.py": ANY,
    "docs/findings-index.md": {OLD_REPO},
    "setup.py": {OLD_REPO, "dashboard-new"},
    "tests/test_skill_links.py": {OLD_REPO, "dashboard-new", "dashboard-verify", "dashboard-publish"},
    ".claude-plugin/": {"tun"},
}
TEXT_SUFFIXES = {".md", ".py", ".html", ".toml", ".json", ".js", ".css", ".txt", ".yml", ".yaml", ".sh", ""}


def allowed(rel: str, name: str) -> bool:
    return any(rel.startswith(p) and (names is ANY or name in names) for p, names in ALLOWED.items())


def hits(text: str) -> list[tuple[int, str]]:
    return [(n, m.group(1) or m.group(2)) for n, ln in enumerate(text.splitlines(), 1) for m in OLD.finditer(ln)]


def main() -> int:
    s = Suite()
    files = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], capture_output=True, text=True, check=True).stdout.split("\0")
    scanned, found = 0, []
    for rel in filter(None, files):
        if pathlib.Path(rel).suffix.lower() not in TEXT_SUFFIXES or not (p := ROOT / rel).is_file():
            continue
        scanned += 1
        found.extend(f"{rel}:{n} {name}" for n, name in hits(p.read_text("utf-8", errors="replace")) if not allowed(rel, name))
    s.chk(scanned > 50, "scan resolved a real file list", f"only {scanned}")
    s.chk(not found, "no old name outside allowed places", "; ".join(found[:8]))

    for old in (OLD_REPO, ".installed-by-" + OLD_REPO, "`dashboard-new`", "dashboard-verify skill",
                "skills/dashboard-*", "powerbi-escape", "sirkushest-kommunikasjon"):
        s.chk(bool(hits(old)), f"control: flags {old!r}")
    s.chk(not allowed("setup.py", "sirkushest-kommunikasjon"), "control: allowed file still checked for other old names")
    for new in ("tun-new", "tun-powerbi-escape", "single-file-dashboard-new.html", "sirkushest"):
        s.chk(not hits(new), f"control: leaves {new!r} alone")
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
