#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every verify tool supports --engines (Chromium, Firefox, WebKit) and CI covers them all."""
from __future__ import annotations

import argparse, pathlib, re, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import ROOT as REPO, Suite  # noqa: E402
import verify_documented as documented, verify_standalone_core as core  # noqa: E402


def rejects(value: str) -> bool:
    try:
        core.engines_arg(value)
        return False
    except argparse.ArgumentTypeError:
        return True


def main() -> int:
    s = Suite()
    s.eq("all means the three engines", core.engines_arg("all"), ("chromium", "firefox", "webkit"))
    s.eq("a subset keeps its order", core.engines_arg("webkit,chromium"), ("webkit", "chromium"))
    s.eq("spaces and repeats are dropped", core.engines_arg(" firefox , firefox "), ("firefox",))
    s.eq("an unknown engine is refused", rejects("chromium,safari"), True)
    s.eq("an empty list is refused", rejects(" , "), True)
    s.eq("the default is chromium alone", core.DEFAULT_ENGINES, ("chromium",))

    p = pathlib.Path("/x/deck.html")
    s.eq("chromium keeps documented name", core.shot_path(p, ".verify.png", "chromium").name, "deck.verify.png")
    s.eq("other engines get own file", core.shot_path(p, ".verify.png", "webkit").name, "deck.webkit.verify.png")
    f1, f2 = ["old", "new"], ["old", "new"]
    core.label_failures(f1, 1, "firefox", ("chromium", "firefox"))
    core.label_failures(f2, 1, "chromium", ("chromium",))
    s.eq("several engines labels new failures", f1, ["old", "firefox: new"])
    s.eq("one engine leaves text alone", f2, ["old", "new"])

    tools = sorted((REPO / "tools").glob("verify_*.py")) + sorted(REPO.glob("examples/*/verify_*.py"))
    launching = [t for t in tools if ".launch()" in t.read_text("utf-8")]
    s.chk(len(launching) >= 12, "found browser-launching tools and example verifiers", str(len(launching)))
    for t in launching:
        src, name = t.read_text("utf-8"), t.relative_to(REPO)
        s.eq(f"{name}: no hard-coded engine launch", re.findall(r"\.(chromium|firefox|webkit)\.launch\(", src), [])
        s.chk("add_engines_arg" in src or "engines_arg" in src, f"{name}: uses shared --engines parser")
        s.chk(re.search(r"^ENGINES\s*=", src, re.M) is None or t.name == "verify_standalone_core.py", f"{name}: no local ENGINES list")

    found = documented.commands()
    s.chk(len(found) >= 10, "finds documented commands", str(len(found)))
    names = {pathlib.Path(words[0]).stem for _, _, words in found}
    for tool in ("verify_dashboard", "verify_standalone_core", "verify_slide_deck", "verify_process_diagram",
                 "verify_viewports", "verify_nojs_fallback", "verify_app_shell"):
        s.chk(tool in names, f"covers {tool}")
    s.eq("covers every example verifier", sorted({t.stem for t in REPO.glob("examples/*/verify_*.py")} - names), [])

    fence = "x\n```bash\npython3 tools/verify_x.py \\\n  a.html \\\n  --out o\n```\npython3 tools/verify_y.py b.html\n"
    for given, want in ((["a.html"], ["a.html", "--engines", "all"]),
                        (["a.html", "--engines", "webkit"], ["a.html", "--engines", "all"]),
                        (["a.html", "--engines"], ["a.html", "--engines", "all"])):
        got = list(given); documented.set_flag(got, "--engines", "all")  # noqa: E702
        s.eq(f"set_flag {given}", got, want)

    log = "\n".join(["  · chromium", "  ✓ fine", "  · webkit", "Traceback (most recent call last):",
                     '  File "/repo/examples/13/verify_x.py", line 232, in run_with_js',
                     '  File "/venv/lib/python3.12/site-packages/playwright/_impl/x.py", line 9, in f',
                     *[f"  call log {i}" for i in range(14)]])
    detail = documented.failure_detail(log, pathlib.Path("/repo")).split("\n      ")
    s.eq("failure names last engine", detail[0], "· webkit")
    s.eq("failure keeps repo frame only", [d for d in detail if d.startswith("File")],
         ['File "/repo/examples/13/verify_x.py", line 232, in run_with_js'])
    s.eq("failure ends with last 12 lines", detail[-12:], [f"  call log {i}" for i in range(2, 14)])
    s.eq("joins continuations in fenced blocks", documented.fenced_lines(fence), ["python3 tools/verify_x.py a.html --out o"])
    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
