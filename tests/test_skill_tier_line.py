#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every SKILL.md states its tier and governance cost before its first ## heading."""
from __future__ import annotations

import pathlib, re, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import ROOT, Suite  # noqa: E402

MARKER = "**Tier and cost, for the first reply:**"


def problems(text: str) -> list[str]:
    count = text.count(MARKER)
    if count == 0:
        return ["no tier line"]
    out = [f"{count} tier lines, one is the rule"] if count > 1 else []
    line_at, heading = text.index(MARKER), text.find("\n## ")
    if heading != -1 and line_at > heading:
        out.append("the tier line is below the first section, so it is not in the first reply")
    flat = " ".join(text[line_at + len(MARKER):].split("\n\n")[0].split())
    if len(flat) < 40:
        out.append(f"the cost is too short to mean anything ({len(flat)} chars)")
    if not re.search(r"\bnone\b|\bTier [123]\b", flat):
        out.append("the line names neither a tier nor 'none'")
    return out


def main() -> int:
    s = Suite()
    found = sorted(ROOT.glob("skills/*/SKILL.md")) + sorted(ROOT.glob("skills/dev/*/SKILL.md"))
    s.chk(bool(found), f"skills were found ({len(found)})")
    bad = [f"{p.parent.name}: {', '.join(why)}" for p in found if (why := problems(p.read_text("utf-8")))]
    s.chk(bool(found) and not bad, f"all {len(found)} skills state tier and cost before first section", "; ".join(bad[:4]))

    text = (ROOT / "skills" / "tun-publish" / "SKILL.md").read_text("utf-8")
    s.chk(not problems(text), "sample skill is clean before mutation")
    s.eq("deleted tier line is reported", problems(re.sub(r"\*\*Tier and cost, for the first reply:\*\*.*?(?=\n)", "", text, count=1)), ["no tier line"])

    paras = text.split("\n\n")
    idx = next(i for i, p in enumerate(paras) if MARKER in p)
    moved = "\n\n".join(p for i, p in enumerate(paras) if i != idx)
    he = moved.index("\n", moved.index("\n## ") + 1) + 1
    s.chk(any("not in the first reply" in w for w in problems(moved[:he] + "\n" + paras[idx] + "\n" + moved[he:])),
          "tier line moved below first section is reported")
    thin = "\n\n".join(MARKER + " Tier 1." if i == idx else p for i, p in enumerate(paras))
    s.chk(any("too short" in w or "neither" in w for w in problems(thin)), "thin tier line is reported")
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
