#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Delete each RAIWork schema guard in tools/package_plugins.py and require the suite to notice.

Every mutation is applied to a COPY of the tree in a temp dir, so a kill between "mutate" and
"restore" cannot leave a mutated tree behind. Each mutation must turn at least one check red,
and at least one of the checks named for it (the tag prefix of the check text, V3..V8 in
tests/test_package_plugins.py). The baseline run of the unmutated copy must be green.

    python3 tests/mutate_package_plugins.py     # about 11 s per mutation
"""
from __future__ import annotations

import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
PACKAGER = "tools/package_plugins.py"
TEST = "tests/test_package_plugins.py"
COPIED_DIRS = ("tools", "templates", "tests", "plugin", "plugins", "skills",
               ".claude-plugin", ".codex-plugin", ".agents")
COPIED_FILES = ("pyproject.toml", "LICENSE", "COPYING.ARTEFACT-EXCEPTION", "README.md",
                "START-HERE.md", "INSTALL.md", "llms.txt")

# (name, check-text prefixes of which at least one must go red, fixed text, mutated text)
MUTATIONS = [
    ("source preflight does not call the schema validator", ("V7",),
     "    errors.extend(validate_raiwork_manifest(manifest, label))\n",
     "    pass\n"),
    ("user ZIP audit does not call the schema validator", ("V8 user",),
     '                    errors.extend(validate_raiwork_manifest(manifest, f"{label}: manifest.json"))\n'
     "                    check_archive_scripts",
     "                    check_archive_scripts"),
    ("dev ZIP audit does not call the schema validator", ("V8 dev",),
     '                errors.extend(validate_raiwork_manifest(manifest, f"{label}: manifest.json"))\n'
     "                check_archive_scripts",
     "                check_archive_scripts"),
    ("user ZIP audit does not check scripts/", ("V8 user",),
     "                    check_archive_scripts(manifest, name_set, label, errors)\n", ""),
    ("dev ZIP audit does not check scripts/", ("V8 dev",),
     "\n                check_archive_scripts(manifest, name_set, label, errors)\n", "\n"),
    ("undeclared scripts/ file is accepted", ("V8",),
     "if in_scripts and member not in declared:", "if False:"),
    ("scripts/ prefix match is case-sensitive", ("V8",),
     "member.casefold().startswith(RAIWORK_SCRIPTS_PREFIX) or member.casefold() == \"scripts\"",
     "member.startswith(RAIWORK_SCRIPTS_PREFIX) or member == \"scripts\""),
    ("declared script missing from archive is accepted", ("V8",),
     "for entry in sorted(declared - members):", "for entry in []:"),
    ("declared script missing on disk is accepted by preflight", ("V7",),
     "        resolved = root / entry\n        if _has_symlink_component(resolved, root)",
     "        resolved = root / entry\n        if False and _has_symlink_component(resolved, root)"),
    ("dev source icon resolves against plugin/dev/ again", ("--check-only", "V7 dev", "baseline"),
     "            icon_anchor=raiwork_path,\n", ""),
    ("unknown fields are accepted", ("V3", "V7", "V8"),
     "        if key in allowed:\n            continue", "        if True:\n            continue"),
    ("wrong-case key is reported as unknown only", ("V3", "V7", "V8"),
     "        if folded in by_fold:", "        if False:"),
    ("description cap raised to 600 bytes", ("V3", "V7", "V8"),
     "RAIWORK_MAX_DESCRIPTION_BYTES = 500", "RAIWORK_MAX_DESCRIPTION_BYTES = 600"),
    ("title cap raised", ("V3",),
     "RAIWORK_MAX_TITLE_BYTES = 120", "RAIWORK_MAX_TITLE_BYTES = 999"),
    ("byte cap counts characters", ("V3", "V7"),
     'return len(text.encode("utf-8", errors="surrogatepass"))', "return len(text)"),
    ("tag count cap raised", ("V3",), "RAIWORK_MAX_TAGS = 20", "RAIWORK_MAX_TAGS = 99"),
    ("tag byte cap raised", ("V3",), "RAIWORK_MAX_TAG_BYTES = 40", "RAIWORK_MAX_TAG_BYTES = 99"),
    ("name cap raised", ("V3",), "RAIWORK_MAX_NAME_BYTES = 64", "RAIWORK_MAX_NAME_BYTES = 999"),
    ("platform values are not checked", ("V3", "V8"),
     "                if plat not in RAIWORK_PLATFORMS:", "                if False:"),
    ("version is not checked as Go semver", ("V3",),
     "    elif not _is_go_semver(version):\n", "    elif False:\n"),
    ("unsupported components are accepted", ("V5", "V8"),
     "        if isinstance(value, list) and value:", "        if False:"),
    ("a plugin with no skills is accepted", ("V4", "V7", "V8"),
     "        if not skills:", "        if False:"),
    ("skill and script names skip the slug pattern", ("V4", "V6"),
     "RAIWORK_NAME_RE = re.compile(r\"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\")",
     "RAIWORK_NAME_RE = re.compile(r\".*\")"),
    ("script entry may sit outside scripts/", ("V6",),
     "    elif not entry.startswith(RAIWORK_SCRIPTS_PREFIX):", "    elif False:"),
    ("script entry traversal is accepted", ("V6",),
     'any(part in ("", ".", "..") for part in parts)', "False"),
    ("script runtime is not checked", ("V6", "V8"),
     "        elif runtime not in RAIWORK_RUNTIMES:", "        elif False:"),
    ("bash with win32 is accepted", ("V6", "V8"),
     '        elif runtime == "bash" and win32:', "        elif False:"),
    ("duplicate script names are accepted", ("V6",),
     "        elif name in seen:\n            errors.append(f\"{where}.name: duplicate script name",
     "        elif False:\n            errors.append(f\"{where}.name: duplicate script name"),
    ("icon traversal is accepted by the schema", ("V3", "V7", "V8"),
     '    elif ".." in norm.split("/"):', "    elif False:"),
]


def failing(stdout: str) -> list[str]:
    return [line[4:] for line in stdout.splitlines() if line.startswith("  ✗ ")]


def run_suite(tree: pathlib.Path) -> tuple[int, list[str]]:
    result = subprocess.run(
        [sys.executable, TEST], cwd=str(tree), capture_output=True, text=True, timeout=300
    )
    return result.returncode, failing(result.stdout)


def main() -> int:
    bad: list[str] = []
    with tempfile.TemporaryDirectory(prefix="tun-mutate-pkg-") as tmp:
        base = pathlib.Path(tmp) / "base"
        base.mkdir()
        for name in COPIED_DIRS:
            if (ROOT / name).is_dir():
                shutil.copytree(ROOT / name, base / name, ignore=shutil.ignore_patterns("__pycache__", ".git"))
        for name in COPIED_FILES:
            shutil.copy2(ROOT / name, base / name)

        rc, red = run_suite(base)
        print(f"baseline: exit {rc}, {len(red)} red")
        if rc != 0:
            print("baseline copy is not green; refusing to mutate")
            return 1

        source = (base / PACKAGER).read_text(encoding="utf-8")
        for name, tags, fixed, mutated in MUTATIONS:
            if source.count(fixed) != 1:
                print(f"  ERROR  {name}: anchor found {source.count(fixed)} times, expected 1")
                bad.append(name)
                continue
            work = pathlib.Path(tmp) / "work"
            if work.exists():
                shutil.rmtree(work)
            shutil.copytree(base, work)
            (work / PACKAGER).write_text(source.replace(fixed, mutated, 1), encoding="utf-8")
            rc, red = run_suite(work)
            named = [r for r in red if any(re.match(re.escape(tag), r) for tag in tags)]
            if rc != 0 and named:
                print(f"  KILLED  {name}  ({len(red)} red, {len(named)} named {'/'.join(tags)})")
            else:
                print(f"  SURVIVED  {name}  (exit {rc}, {len(red)} red, none named {'/'.join(tags)})")
                bad.append(name)

    print()
    if bad:
        print(f"FAIL: {len(bad)} of {len(MUTATIONS)} mutations not caught: {', '.join(bad)}")
        return 1
    print(f"PASS: {len(MUTATIONS)} of {len(MUTATIONS)} mutations caught")
    return 0


if __name__ == "__main__":
    sys.exit(main())
