#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shared Agent Skills discovery and strict YAML frontmatter validation.

Single source of truth for both `tests/test_skill_frontmatter.py` and
`tools/package_plugins.py` (stdlib-only, cross-platform).
"""
from __future__ import annotations

import pathlib
import re

SPEC_KEYS = {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}
NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
INDICATORS = tuple("[]{}&*!|>%@`'\"#,?:") + ("- ",)


def is_skill_dir(path: pathlib.Path) -> bool:
    """True when `path` is a non-hidden skill directory holding a SKILL.md file."""
    return path.is_dir() and not path.name.startswith(".") and (path / "SKILL.md").is_file()


def discover_skill_dirs(repo: pathlib.Path) -> tuple[list[pathlib.Path], list[pathlib.Path]]:
    """Return `(user_skills, dev_skills)` under `<repo>/skills/` and `<repo>/skills/dev/`."""
    skills_root = repo / "skills"
    user = sorted(
        p for p in skills_root.iterdir()
        if p.name != "dev" and is_skill_dir(p)
    ) if skills_root.is_dir() else []
    dev_root = skills_root / "dev"
    dev = sorted(
        p for p in dev_root.iterdir()
        if is_skill_dir(p)
    ) if dev_root.is_dir() else []
    return user, dev


def check_value(where: str, raw: str) -> tuple[str | None, str | None]:
    """Return (value, error) for one scalar as written after 'key: '."""
    if raw.startswith('"'):
        if len(raw) < 2 or not raw.endswith('"'):
            return None, f"{where}: double-quoted value is not closed on its line"
        inner = raw[1:-1]
        if '"' in inner or "\\" in inner:
            return None, f"{where}: a double-quoted value may not hold '\"' or '\\'"
        return inner, None
    if raw in (">", ">-", "|", "|-", ">+", "|+"):
        return None, f"{where}: block scalars are not read correctly by every harness; use one double-quoted line"
    if raw.startswith(("[", "{")):
        return None, f"{where}: flow collections are refused by the reference validator; write a string"
    if raw.startswith(INDICATORS):
        return None, f"{where}: a plain value may not start with a YAML indicator; double-quote it"
    if ": " in raw or raw.endswith(":"):
        return None, f"{where}: a plain value may not contain ': ' (strict YAML reads a mapping); double-quote it"
    if " #" in raw:
        return None, f"{where}: a plain value may not contain ' #' (YAML reads a comment); double-quote it"
    return raw, None


def parse_frontmatter(text: str, folder: str) -> tuple[dict[str, str], dict[str, str], list[str]]:
    """Parse and validate SKILL.md frontmatter; return `(fields, metadata, errors)`."""
    normalised = text.replace("\r\n", "\n")
    m = re.match(r"---\n(.*?)\n---\n", normalised, re.S)
    if not m:
        return {}, {}, ["no frontmatter between two '---' lines at the top"]
    errors: list[str] = []
    fields: dict[str, str] = {}
    metadata: dict[str, str] = {}
    lines = m.group(1).split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        if not line.strip():
            continue
        top = re.match(r"([A-Za-z][A-Za-z0-9_-]*):(?: (.*))?$", line)
        if not top:
            errors.append(f"line not understood as 'key: value': {line[:60]!r}")
            continue
        key, raw = top.group(1), (top.group(2) or "").strip()
        if key not in SPEC_KEYS:
            errors.append(f"key '{key}' is not in the Agent Skills spec")
            continue
        if key == "metadata":
            if raw:
                errors.append("metadata: must be a map on the following lines")
            while i < len(lines) and lines[i].startswith("  "):
                sub = re.match(r"  ([A-Za-z][A-Za-z0-9_-]*): (.+)$", lines[i])
                if not sub:
                    errors.append(f"metadata: line not understood as '  key: value': {lines[i][:60]!r}")
                else:
                    val, err = check_value(f"metadata.{sub.group(1)}", sub.group(2).strip())
                    if err:
                        errors.append(err)
                    else:
                        metadata[sub.group(1)] = val or ""
                i += 1
            continue
        value, err = check_value(key, raw)
        if err:
            errors.append(err)
            while i < len(lines) and lines[i].startswith("  "):  # the refused block's own lines
                i += 1
        else:
            fields[key] = value or ""
    name = fields.get("name")
    if "name" not in fields and not any(e.startswith("name:") for e in errors):
        errors.append("name: required")
    elif name is not None:
        if not NAME.fullmatch(name) or len(name) > 64:
            errors.append(f"name: '{name}' must be lowercase letters, digits and single hyphens, at most 64")
        elif name != folder:
            errors.append(f"name: '{name}' must equal the folder name '{folder}'")
    if "description" not in fields and not any(e.startswith("description:") for e in errors):
        errors.append("description: required")
    elif "description" in fields:
        d = fields["description"]
        if not d.strip():
            errors.append("description: must not be empty")
        elif len(d) > 1024:
            errors.append(f"description: {len(d)} characters, the spec allows 1024")
    return fields, metadata, errors


def check_frontmatter(text: str, folder: str) -> list[str]:
    """Validate SKILL.md frontmatter and return a list of error strings (empty if valid)."""
    return parse_frontmatter(text, folder)[2]
