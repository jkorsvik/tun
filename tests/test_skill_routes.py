#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Prove every artefact builder is routed from a skill with real flags, and tun-host hand-offs hold."""
from __future__ import annotations

import pathlib, re, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import ROOT, TOOLS, Suite  # noqa: E402
import tun_core  # noqa: E402

SKILLS = ROOT / "skills"
NOT_A_ROUTE = {
    "build_size.py": "post-build size check called by builders",
    "build_stamp.py": "shared provenance clock, never invoked directly",
}
FLAG = re.compile(r"(--[a-z][a-z0-9-]+)")


def route_text(name: str, texts: dict[pathlib.Path, str]) -> list[tuple[pathlib.Path, str]]:
    return [
        (p, block)
        for p, text in texts.items() if name in text
        for block in re.findall(r"```bash\n(.*?)```", text, re.S) if name in block
    ]


def unlinked_references(texts: dict[pathlib.Path, str]) -> list[str]:
    return [
        f"{p.parent.name}/{p.name}" for p in sorted(texts)
        if p.name != "SKILL.md" and p.name not in texts.get(p.parent / "SKILL.md", "")
    ]


def hosting_route_gaps(help_text: str, publish_text: str) -> list[str]:
    gaps = []
    if "`tun-host`" not in help_text:
        gaps.append("tun-help does not route hosting requests to tun-host")
    if "`tun-host`" not in publish_text:
        gaps.append("tun-publish does not hand real web origins and backends to tun-host")
    return gaps


def flags_of(builder: pathlib.Path) -> set[str]:
    src = builder.read_text(encoding="utf-8")
    found = set(re.findall(r'(?:add_argument\(|add\(|\()[\s]*"(--[a-z][a-z0-9-]*)"', src))
    if "i18n.add_lang_argument(" in src:
        found.add("--lang")
    if "static_page.parser(" in src:
        found.update({"--data", "--title", "--source", "--requested-by", "--out", "--feedback-to", "--lang", "--no-tun-brand"})
    if "tun_brand.add_arguments(" in src:
        found.add("--no-tun-brand")
    return found


def main() -> int:
    s = Suite()
    texts = {p: p.read_text(encoding="utf-8") for p in sorted(SKILLS.glob("*/*.md")) if p.parent.name != "dev"}
    found_builders = sorted(TOOLS.glob("build_*.py"))

    s.chk(len(texts) >= 11, "every skill and reference file was read", f"{len(texts)} file(s)")
    s.chk(len(found_builders) >= 15, "every builder was found", f"{len(found_builders)} builder(s)")
    s.chk(all(len(t) > 200 for t in texts.values()), "no skill file came back empty")
    s.chk(set(NOT_A_ROUTE) == tun_core.BUILDER_HELPERS, "NOT_A_ROUTE matches tun_core.BUILDER_HELPERS")
    orphans = unlinked_references(texts)
    s.chk(not orphans, "every supporting skill doc is linked from its SKILL.md", ", ".join(orphans))
    fake_orphan = {**texts, SKILLS / "tun-new" / "SKILL.md": texts[SKILLS / "tun-new" / "SKILL.md"].replace("shapes.md", "gone.md")}
    s.chk(unlinked_references(fake_orphan) == ["tun-new/shapes.md"], "an unlinked supporting doc is reported at once")

    unrouted = [b.name for b in found_builders if b.name not in NOT_A_ROUTE and not route_text(b.name, texts)]
    s.chk(not unrouted, "no artefact kind is missing a route", ", ".join(unrouted))
    for b in found_builders:
        if b.name not in NOT_A_ROUTE:
            routes = route_text(b.name, texts)
            s.chk(bool(routes), f"{b.name} is named by a skill with a runnable block", "named in prose but in no bash block")

    for name, reason in NOT_A_ROUTE.items():
        s.chk((TOOLS / name).exists(), f"{name} still exists", reason)
        s.chk(not route_text(name, texts), f"{name} is still named by no skill, so its entry is still needed", reason)

    checked = 0
    for b in found_builders:
        declared = flags_of(b)
        if not declared:
            continue
        for path, block in route_text(b.name, texts):
            for flag in FLAG.findall(block):
                checked += 1
                if flag not in declared:
                    s.chk(False, f"{b.name}: {path.parent.name} documents a real flag", f"{flag} is not in {b.name}'s argparse")
    s.chk(checked >= 40, "the flag scan found the routes it was meant to read", f"{checked} flag(s)")

    unrouted_new = [p.name for p in [*found_builders, TOOLS / "build_zzz_probe.py"]
                    if p.name not in NOT_A_ROUTE and not route_text(p.name, texts)]
    s.chk("build_zzz_probe.py" in unrouted_new, "a new builder with no route is reported at once", str(unrouted_new[-2:]))
    victim = "build_cohort.py"
    stripped = {p: t.replace(victim, "build_the_thing") for p, t in texts.items()}
    s.chk(victim in [b.name for b in found_builders if b.name not in NOT_A_ROUTE and not route_text(b.name, stripped)],
          "deleting a route is reported")
    s.chk(not route_text("build_cohort.py", {}), "an empty skill tree routes nothing")

    help_text, publish_text = texts[SKILLS / "tun-help" / "SKILL.md"], texts[SKILLS / "tun-publish" / "SKILL.md"]
    host_text = (SKILLS / "tun-host" / "SKILL.md").read_text(encoding="utf-8")
    doc_text = (ROOT / "docs" / "36-hosting-and-functional-apps.md").read_text(encoding="utf-8")
    gaps = hosting_route_gaps(help_text, publish_text)
    s.chk(not gaps, "tun-help and tun-publish both hand hosting requests to tun-host", "; ".join(gaps))
    s.chk("docs/36-hosting-and-functional-apps.md" in host_text, "tun-host links its architecture and host checks")
    s.chk(all(t in doc_text for t in ("08-generic-artifact-model.md", "23-hosted-route-it-brief.md")) and "connected" in host_text,
          "the new guide preserves the existing artefact-model and hosted-route boundaries")
    s.chk(all(t in host_text for t in ("read-only snapshot", "Static interactive app", "Backend application", "Hybrid")),
          "tun-host names the snapshot, static, backend and hybrid routes")
    s.chk(all(h in doc_text for h in ("GitHub Pages", "Cloudflare static assets", "Azure Static Web Apps", "Ordinary static file server")),
          "the architecture covers the four static host shapes")
    s.chk(all(r in doc_text for r in ("The folder boundary remains for shared static data", "No hidden row-level security", "Nothing secret goes to the browser")),
          "the architecture keeps the access and secret boundaries explicit")
    s.chk("No server, backend framework, database or job runner enters the toolkit core" in doc_text,
          "the architecture keeps servers out of the toolkit core")
    s.chk(hosting_route_gaps(help_text.replace("`tun-host`", "`tun-removed`"), publish_text)
          == ["tun-help does not route hosting requests to tun-host"], "deleting the tun-help hand-off is reported")
    s.chk(hosting_route_gaps(help_text, publish_text.replace("`tun-host`", "`tun-removed`"))
          == ["tun-publish does not hand real web origins and backends to tun-host"], "deleting the tun-publish hand-off is reported")
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
