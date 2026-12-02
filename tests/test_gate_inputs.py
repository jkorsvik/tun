#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Check that documented verify commands, AST example paths, and mutation anchors resolve."""
from __future__ import annotations

import ast
import pathlib
import shlex
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SOURCES = ("AGENTS.md", "examples/*/README.md")
DELIBERATE_ABSENT = {
    "examples/99-not-there/ny.html":
        "tests/test_gate_coverage.py invents it to check unverified artefact detection",
    "examples/99-not-there/index.html":
        "tests/test_gate_coverage.py invents it to prove index.html is folder-scoped",
}

passed = failed = 0


def chk(label: str, ok: bool, detail: str = "", n: int | None = None) -> bool:
    global passed, failed
    if n == 0:
        ok, detail = False, "resolved 0 items"
    if ok:
        passed += 1
        print(f"  PASS {label}" + (f" ({n})" if n is not None else ""))
    else:
        failed += 1
        print(f"  FAIL {label}" + (f": {detail}" if detail else ""))
    return ok


def fenced_lines(text: str) -> list[str]:
    out, inside, pending = [], False, ""
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            inside = not inside
            continue
        if inside:
            pending += line.rstrip("\\").rstrip()
            if line.rstrip().endswith("\\"):
                pending += " "
            else:
                out.append(pending)
                pending = ""
    return out


def documented_commands() -> list[tuple[pathlib.Path, list[str]]]:
    found = []
    for pat in SOURCES:
        for doc in sorted(ROOT.glob(pat)):
            for line in fenced_lines(doc.read_text("utf-8")):
                try:
                    words = shlex.split(line, comments=True)
                except ValueError:
                    continue
                for i, w in enumerate(words):
                    if w.endswith(".py") and "verify_" in w:
                        if i == 0 or words[i - 1] in {"python", "python3", "py"}:
                            found.append((doc, words))
                        break
    return found


def _path_parts(node: ast.expr, names: dict[str, tuple[str, ...]]) -> tuple[str, ...] | None:
    text = ast.unparse(node)
    if "__file__" in text:
        return ("",)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        l, r = _path_parts(node.left, names), _path_parts(node.right, names)
        return (l + r) if (l is not None and r is not None) else None
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return (node.value,)
    return names.get(node.id) if isinstance(node, ast.Name) else names.get(text)


def _module_paths(tree: ast.Module) -> dict[str, tuple[str, ...]]:
    names: dict[str, tuple[str, ...]] = {}
    for s in tree.body:
        if isinstance(s, ast.Assign) and len(s.targets) == 1 and isinstance(s.targets[0], ast.Name):
            if (got := _path_parts(s.value, names)) is not None:
                names[s.targets[0].id] = got
    return names


def example_reads(scripts: list[pathlib.Path], tracked: set[str]) -> tuple[list[str], int]:
    untracked, resolved = [], 0
    for sc in scripts:
        tree = ast.parse(sc.read_text("utf-8"))
        names = _module_paths(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
                got = _path_parts(node, names)
                if got and "examples" in got:
                    rel = "/".join(p for p in got if p).strip("/")
                    if rel.startswith("examples/") and pathlib.PurePosixPath(rel).suffix:
                        resolved += 1
                        if rel not in tracked:
                            untracked.append(f"{sc.name} -> {rel}")
    return sorted(set(untracked)), resolved


def artefacts_and_anchors(script: pathlib.Path) -> tuple[list[str], list[tuple[str, str]], bool]:
    tree = ast.parse(script.read_text("utf-8"))
    assigns = {t.id: n.value for n in tree.body if isinstance(n, ast.Assign)
               for t in n.targets if isinstance(t, ast.Name)}
    html = assigns.get("HTML")
    arts = [html.right.value] if (isinstance(html, ast.BinOp) and isinstance(html.right, ast.Constant)
                                  and isinstance(html.right.value, str)) else []
    anchors, has_fn, mut = [], False, assigns.get("MUTATIONS")
    if isinstance(mut, ast.Dict):
        for k, v in zip(mut.keys, mut.values):
            if isinstance(k, ast.Constant) and isinstance(v, ast.Tuple) and len(v.elts) >= 2 \
                    and all(isinstance(e, ast.Constant) and isinstance(e.value, str) for e in v.elts[:2]):
                anchors.append((k.value, v.elts[0].value))
    elif isinstance(mut, (ast.Tuple, ast.List)):
        has_fn = True
    return arts, anchors, has_fn


def main() -> int:
    cmds = documented_commands()
    chk("documented verify commands found", bool(cmds), n=len(cmds))
    missing = [f"{doc.relative_to(ROOT)}: {w}" for doc, words in cmds for w in words
               if (w.endswith(".py") or w.endswith(".html"))
               and not any((b / w).resolve().exists() for b in ((doc.parent, ROOT) if doc.parent != ROOT else (ROOT,)))]
    chk("every documented verify tool and artefact exists", not missing, "; ".join(missing[:4]), n=len(cmds))

    tracked = {ln for ln in subprocess.run(["git", "-C", str(ROOT), "ls-files"], capture_output=True, text=True).stdout.splitlines() if ln.strip()}
    suites = sorted((ROOT / "tests").glob("test_*.py"))
    chk("suites found", bool(suites), n=len(suites))
    untracked, resolved = example_reads(suites, tracked)
    named = {e.split(" -> ", 1)[1] for e in untracked}
    unexplained = [e for e in untracked if e.split(" -> ", 1)[1] not in DELIBERATE_ABSENT]
    chk("every resolved example path is tracked or declared absent", not unexplained, "; ".join(unexplained[:4]), n=resolved)
    stale = [rel for rel in DELIBERATE_ABSENT if rel not in named]
    chk("no declared absence is stale", not stale, "; ".join(stale), n=len(DELIBERATE_ABSENT))

    probe = ROOT / "tests" / "_probe_untracked.py"
    probe.write_text('import pathlib\nROOT = pathlib.Path(__file__).resolve().parents[1]\n'
                     'EXAMPLE = ROOT / "examples" / "33-comparison"\nDATA = str(EXAMPLE / "forrige.csv")\n', "utf-8")
    try:
        caught, _ = example_reads([probe], tracked)
    finally:
        probe.unlink()
    chk("AST reader notices gitignored example read (mutation control)", any("forrige.csv" in c for c in caught), n=1)

    mscripts = []
    for sc in sorted(ROOT.glob("examples/*/verify_*.py")) + sorted(ROOT.glob("tools/verify_*.py")):
        try:
            _, anc, fn = artefacts_and_anchors(sc)
            if anc or fn:
                mscripts.append(sc)
        except SyntaxError:
            pass
    chk("verifiers with mutation controls found", bool(mscripts), n=len(mscripts))
    broken, anc_n = [], 0
    for sc in mscripts:
        arts, anc, _ = artefacts_and_anchors(sc)
        for rel in arts:
            target = sc.parent / rel
            if not target.is_file():
                broken.append(f"{sc.name}: missing {rel}")
                continue
            txt = target.read_text("utf-8")
            for lbl, needle in anc:
                anc_n += 1
                if (c := txt.count(needle)) != 1:
                    broken.append(f"{sc.name}: '{lbl}' occurs {c}x")
    chk("every mutation anchor occurs once", not broken, "; ".join(broken[:4]), n=anc_n)

    sc0 = next(s for s in mscripts if artefacts_and_anchors(s)[1])
    arts, anc, _ = artefacts_and_anchors(sc0)
    lbl, needle = anc[0]
    txt = (sc0.parent / arts[0]).read_text("utf-8")
    chk("chosen control anchor unique", txt.count(needle) == 1)
    chk("deleted anchor detected (0)", txt.replace(needle, "", 1).count(needle) == 0, n=1)
    chk("duplicated anchor detected (2)", txt.replace(needle, needle + needle, 1).count(needle) == 2, n=1)

    print(f"\nPASS: {passed}  FAIL: {failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
