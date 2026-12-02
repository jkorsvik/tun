#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every SKILL.md frontmatter must pass strict Agent Skills YAML validation."""
from __future__ import annotations

import pathlib, re, subprocess, sys, tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import ROOT as REPO, Suite  # noqa: E402

SPEC_KEYS = {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}
NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
INDICATORS = tuple("[]{}&*!|>%@`'\"#,?:") + ("- ",)


def check_value(where: str, raw: str) -> tuple[str | None, str | None]:
    if raw.startswith('"'):
        if len(raw) < 2 or not raw.endswith('"'):
            return None, f"{where}: double-quoted value is not closed on its line"
        if '"' in raw[1:-1] or "\\" in raw[1:-1]:
            return None, f"{where}: a double-quoted value may not hold '\"' or '\\'"
        return raw[1:-1], None
    if raw in (">", ">-", "|", "|-", ">+", "|+"):
        return None, f"{where}: block scafagfelle are not read correctly by every harness; use one double-quoted line"
    if raw.startswith(("[", "{")):
        return None, f"{where}: flow collections are refused by the reference validator; write a string"
    if raw.startswith(INDICATORS):
        return None, f"{where}: a plain value may not start with a YAML indicator; double-quote it"
    if ": " in raw or raw.endswith(":"):
        return None, f"{where}: a plain value may not contain ': ' (strict YAML reads a mapping); double-quote it"
    if " #" in raw:
        return None, f"{where}: a plain value may not contain ' #' (YAML reads a comment); double-quote it"
    return raw, None


def check_frontmatter(text: str, folder: str) -> list[str]:
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if not m:
        return ["no frontmatter between two '---' lines at the top"]
    errors: list[str] = []
    fields: dict[str, str] = {}
    lines, i = m.group(1).split("\n"), 0
    while i < len(lines):
        line = lines[i]; i += 1  # noqa: E702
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
                elif (err := check_value(f"metadata.{sub.group(1)}", sub.group(2).strip())[1]):
                    errors.append(err)
                i += 1
            continue
        value, err = check_value(key, raw)
        if err:
            errors.append(err)
            while i < len(lines) and lines[i].startswith("  "):
                i += 1
        else:
            fields[key] = value or ""
    if "name" not in fields and not any(e.startswith("name:") for e in errors):
        errors.append("name: required")
    elif (name := fields.get("name")) is not None:
        if not NAME.fullmatch(name) or len(name) > 64:
            errors.append(f"name: '{name}' must be lowercase letters, digits and single hyphens, at most 64")
        elif name != folder:
            errors.append(f"name: '{name}' must equal the folder name '{folder}'")
    if "description" not in fields and not any(e.startswith("description:") for e in errors):
        errors.append("description: required")
    elif "description" in fields:
        if not fields["description"].strip():
            errors.append("description: must not be empty")
        elif len(fields["description"]) > 1024:
            errors.append(f"description: {len(fields['description'])} characters, the spec allows 1024")
    return errors


GOOD = '---\nname: demo\ndescription: "Do a thing: carefully. Use when asked."\n---\n'
SELF_TEST = [
    ("---\nname: demo\ndescription: Draw it in one file: who does what.\n---\n", "demo", "a plain value may not contain ': '"),
    ("---\nname: demo\ndescription: ok\nmetadata:\n  tags: [a, b]\n---\n", "demo", "flow collections are refused"),
    ("---\nname: demo\ndescription: >-\n  folded\n---\n", "demo", "block scafagfelle are not read"),
    ("---\nname: demo\ndescription: \"say \"hi\" now\"\n---\n", "demo", "may not hold '\"'"),
    ("---\nname: Demo\ndescription: ok\n---\n", "Demo", "must be lowercase"),
    ("---\nname: demo\ndescription: ok\n---\n", "other", "must equal the folder name"),
    ("---\nname: demo\ndescription: " + "x" * 1025 + "\n---\n", "demo", "the spec allows 1024"),
    ("---\nname: demo\ndescription: ok\ntitle: x\n---\n", "demo", "not in the Agent Skills spec"),
    ("---\nname: demo\n---\n", "demo", "description: required"),
    ("---\nname: demo\ndescription: see #3 now\n---\n", "demo", "may not contain ' #'"),
    ("# no frontmatter\n", "demo", "no frontmatter"),
    ("---\nname: demo\ndescription: \"never closed\n---\n", "demo", "is not closed on its line"),
    ("---\nname: demo\ndescription: *star\n---\n", "demo", "may not start with a YAML indicator"),
    ("---\nname: demo\ndescription: ok\njust words\n---\n", "demo", "line not understood as 'key: value'"),
    ("---\nname: demo\ndescription: ok\nmetadata: x\n---\n", "demo", "must be a map on the following lines"),
    ("---\nname: demo\ndescription: ok\nmetadata:\n  - a\n---\n", "demo", "line not understood as '  key: value'"),
    ("---\ndescription: ok\n---\n", "demo", "name: required"),
    ("---\nname: demo\ndescription: \"\"\n---\n", "demo", "must not be empty"),
]


def mutation_check() -> int:
    lines = pathlib.Path(__file__).read_text(encoding="utf-8").split("\n")
    end = next(k for k, l in enumerate(lines) if l.startswith("GOOD = "))
    rules = [k for k, l in enumerate(lines[:end]) if 'return None, f"' in l or "errors.append(" in l]
    survived = []
    with tempfile.TemporaryDirectory() as tmp:
        for k in rules:
            mutant = lines[:]
            indent = mutant[k][: len(mutant[k]) - len(mutant[k].lstrip())]
            mutant[k] = indent + ("return raw, None" if "return None" in mutant[k] else "pass")
            f = pathlib.Path(tmp) / "mutant.py"
            f.write_text("\n".join(mutant).replace("pathlib.Path(__file__).resolve().parent", repr(str(REPO / "tests"))), encoding="utf-8")
            if subprocess.run([sys.executable, str(f)], capture_output=True).returncode == 0:
                survived.append(f"line {k + 1}: {lines[k].strip()[:70]}")
    print(f"rules deleted one at a time: {len(rules)}, noticed: {len(rules) - len(survived)}")
    for item in survived:
        print(f"  SURVIVED {item}")
    return 1 if (not rules or survived) else 0


def main() -> int:
    if "--mutation-check" in sys.argv:
        return mutation_check()
    s = Suite()
    s.chk(not check_frontmatter(GOOD, "demo"), "valid frontmatter accepted")
    for text, folder, want in SELF_TEST:
        got = check_frontmatter(text, folder)
        s.chk(len(got) == 1 and want in got[0], f"rejects: {want}", str(got))
    skills = sorted((REPO / "skills").rglob("SKILL.md"))
    s.chk(bool(skills), f"found {len(skills)} SKILL.md files")
    for p in skills:
        errs = check_frontmatter(p.read_text(encoding="utf-8"), p.parent.name)
        s.chk(not errs, str(p.relative_to(REPO)), "; ".join(errs))
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
