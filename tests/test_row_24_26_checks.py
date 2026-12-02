#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""test_row_24_26_checks.py — prove row-24 and row-26 static gates fire alone and survive mutation."""
from __future__ import annotations

import os
import pathlib
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import ROOT as REPO, Suite  # noqa: E402

import tree_scan  # noqa: E402
import verify_standalone_core as core  # noqa: E402

s = Suite()
chk = lambda label, got, want: s.eq(label, got, want)  # noqa: E731
PROVENANCE = "<!-- PROVENANCE\n     Source data: fixture\n     Built: 2026-09-19\n     Built by: tests/test_row_24_26_checks.py\n-->"
doc = lambda css, body="<p>x</p>": f'<!doctype html>\n<html lang="nb">{PROVENANCE}<style>\n{css}\n</style>{body}</html>'  # noqa: E731

GATES = {
    "self-contained": core.check_self_contained,
    "placeholders": core.check_no_leftover_placeholders,
    "stray-script": core.check_no_stray_script_text,
    "row24": core.check_no_target_driven_visibility,
    "row26": core.check_no_scroll_persistent_positioning,
}


def fires_alone(label: str, html: str, gate: str, needles: list[str]) -> None:
    ok, msg = GATES[gate](html)
    chk(f"{label}: {gate} rejects with expected reason",
        (ok, all(n in msg for n in needles), {k: fn(html)[0] for k, fn in GATES.items() if k != gate}),
        (False, True, {k: True for k in GATES if k != gate}))


def all_clean(label: str, html: str) -> None:
    chk(f"{label}: all gates accept", {k: fn(html)[0] for k, fn in GATES.items()}, {k: True for k in GATES})


# Row 24 — :target must not control visibility
fires_alone("examples/13 shape", doc(".page{display:none}\n.page:target{display:block}\n#page-b:target ~ #page-a{display:none}"), "row24", ["row 24", ":checked"])
fires_alone("visibility variant", doc("#a:target{visibility:visible}"), "row24", ["row 24"])
fires_alone("opacity variant", doc("#a:target{opacity:1}"), "row24", ["row 24"])
fires_alone("inside @media", doc("@media (min-width:40em){.p:target{display:block}}"), "row24", ["row 24"])
for label, css in (
    ("cosmetic colour", "#a:target{color:red;outline:2px solid}"),
    ("cosmetic scroll-margin", "#a:target{scroll-margin-top:4rem}"),
    ("comment describing :target", "/* .page:target{display:none} — unsafe, row 24 */\n.x{color:red}"),
    ("comment inside block", ".x{color:red /* :target;display:none */}"),
):
    all_clean(label, doc(css))

# Row 26 — no scroll-persistent pinned header
fires_alone("structural var compensation", doc("#bar{position:fixed;top:0;min-height:var(--h)}\n#below{padding-top:calc(var(--h) + 1rem)}"), "row26", ["row 26", "flex"])
fires_alone("structural padding shorthand", doc("#bar{position:fixed;top:0;min-height:var(--h)}\nmain{padding:calc(var(--h) + 1rem) 1rem 1rem}"), "row26", ["row 26"])
fires_alone("named #topbar", doc("#topbar{position:fixed;top:0}"), "row26", ["row 26"])
fires_alone("named .site-header", doc(".site-header{position:sticky;top:0}"), "row26", ["row 26"])
for label, css in (
    ("sticky th inside bounded scroll container", ".table-wrap{max-height:26rem;overflow:auto}\nth{position:sticky;top:0;background:#fff}"),
    ("fixed tooltip", ".tooltip{position:fixed;opacity:0}"),
    ("fixed offset control", ".toggle{position:fixed;top:9px;right:9px}"),
    ("comment describing pinned header", "/* #topbar{position:fixed;top:0} was wrong */\n.x{color:red}"),
):
    all_clean(label, doc(css))

# Real tree & scope
tree_files, tree_failing = tree_scan.scan()
for name in ("target-nav", "pinned-header", "stray-script"):
    chk(f"{name} offenders match KNOWN_DEBT", tree_failing[name], tree_scan.KNOWN_DEBT[name])
chk("scope non-empty and excludes gitignored dirs",
    (bool(tree_files), [f for f in tree_files if f.startswith(("work/", "dashboards/"))]), (True, []))

with tempfile.TemporaryDirectory() as tmp:
    subprocess.run(["git", "init", "-q", tmp], check=True, env=tree_scan.clean_env())
    for with_git_dir in (False, True):
        saved = os.environ.copy()
        if with_git_dir:
            os.environ.update(GIT_DIR=str(REPO / ".git"), GIT_INDEX_FILE=str(REPO / ".git" / "index"))
        try:
            tree_scan.tracked_html(pathlib.Path(tmp))
            raised = False
        except tree_scan.ScopeError:
            raised = True
        finally:
            os.environ.clear()
            os.environ.update(saved)
        chk(f"empty scope raises ScopeError (GIT_DIR={with_git_dir})", raised, True)

for rel, want in (
    ("templates/single-file-dashboard.html", False),
    ("examples/01-hello-dashboard/salg-dashboard.html", True),
    ("examples/17-multi-regime-day-board/oversikt.template.html", False),
    ("examples/09-x/template-notes.html", True),
    ("examples/17-multi-regime-day-board/oversikt.html", True),
):
    chk(f"placeholders_applies({rel!r})", tree_scan.placeholders_applies(rel), want)

# Mutation pass — delete each gate from source in memory
SOURCE = (REPO / "tools" / "verify_standalone_core.py").read_text(encoding="utf-8")


def without_gate(name: str) -> dict:
    start = SOURCE.index(f"def {name}(")
    nl = start + SOURCE[start:].index("\n")
    end_rel = re.search(r"\n(?=\w|@)", SOURCE[nl:])
    end = nl + (end_rel.start() if end_rel else len(SOURCE) - nl)
    body = SOURCE[start:end]
    mutated = body.replace("return False, (", 'return True, ("MUTANT" or ').replace("return False, ", 'return True, "MUTANT: ')
    assert mutated != body, f"mutation produced no change in {name}"
    ns: dict = {}
    exec(SOURCE[:start] + mutated + SOURCE[end:], ns)  # noqa: S102
    return ns


for fn_name, fixture_css in (
    ("check_no_target_driven_visibility", ".page:target{display:block}"),
    ("check_no_scroll_persistent_positioning", "#topbar{position:fixed;top:0}"),
):
    fixture = doc(fixture_css)
    chk(f"{fn_name}: live rejects and mutant passes",
        (getattr(core, fn_name)(fixture)[0], without_gate(fn_name)[fn_name](fixture)[0]), (False, True))

sys.exit(s.finish())
