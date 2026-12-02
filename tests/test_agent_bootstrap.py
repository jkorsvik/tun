#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Prove any AI agent pointed at the webpage or the repo finds the install recipe and verbs."""
from __future__ import annotations

import json, pathlib, re, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import ROOT, Suite  # noqa: E402

MD_LINK = re.compile(r"\[[^\]]+\]\(([^)]+)\)")


def missing_verbs(text: str, verbs: list[str]) -> list[str]:
    return [v for v in verbs if v not in text]


def manifest_missing(manifest_doc: dict, want: set[str]) -> tuple[list[str], list[str]]:
    listed = {item["name"] for item in manifest_doc.get("contents", {}).get("skills", [])}
    return sorted(want - listed), sorted(listed - want)


def showcase_bootstrap_ok(html_text: str) -> bool:
    cards_at, guide_at, llms_at = html_text.find("{{CARDS}}"), html_text.find('class="agent-guide"'), html_text.find("llms.txt")
    return 0 < guide_at < cards_at and 0 < llms_at < cards_at and guide_at < 25_000


def root_md_links(text: str) -> set[str]:
    return {
        t for raw in MD_LINK.findall(text)
        if (t := raw.split("#", 1)[0].strip()) and "/" not in t and t.endswith(".md")
        and not t.startswith(("http://", "https://", "mailto:"))
    }


def main() -> int:
    s = Suite()
    verbs = sorted(p.name for p in (ROOT / "skills").iterdir() if p.is_dir() and p.name != "dev" and (p / "SKILL.md").is_file())
    devs = sorted(p.name for p in (ROOT / "skills" / "dev").iterdir() if p.is_dir() and (p / "SKILL.md").is_file())
    s.chk(len(verbs) >= 11, "discovered project verb skills", f"got {len(verbs)}")
    s.chk(len(devs) >= 6, "discovered dev skills", f"got {len(devs)}")

    paths = {
        k: ROOT / rel for k, rel in (
            ("llms", "llms.txt"), ("start", "START-HERE.md"), ("copilot", ".github/copilot-instructions.md"),
            ("pages", ".github/workflows/pages.yml"), ("showcase", "templates/showcase.html"),
            ("manifest", "plugin/manifest.json"), ("claude", ".claude-plugin/plugin.json"),
        )
    }
    for p in paths.values():
        s.chk(p.is_file(), f"{p.relative_to(ROOT)} exists")

    llms, start = paths["llms"].read_text("utf-8"), paths["start"].read_text("utf-8")
    copilot, pages = paths["copilot"].read_text("utf-8"), paths["pages"].read_text("utf-8")
    showcase = paths["showcase"].read_text("utf-8")
    strings = (ROOT / "templates" / "i18n" / "showcase.strings").read_text("utf-8")
    manifest = json.loads(paths["manifest"].read_text("utf-8"))
    claude_plugin = json.loads(paths["claude"].read_text("utf-8"))

    for label, body in (("llms.txt", llms), ("START-HERE.md", start)):
        gone = missing_verbs(body, verbs)
        s.chk(not gone, f"{label} names all {len(verbs)} user-facing verbs", ", ".join(gone))
        for token in ("setup.py --tool auto", "setup.py --tool claude", "setup.py --tool agents",
                      "setup.py --tool cursor", "setup.py --tool windsurf", "py -3",
                      "https://github.com/jkorsvik/tun", "https://jkorsvik.github.io/tun/"):
            s.chk(token in body, f"{label} includes {token!r}")

    for rel in ("setup.py", ".github/copilot-instructions.md", "skills/tun-help/SKILL.md", "skills/README.md"):
        gone = missing_verbs((ROOT / rel).read_text("utf-8"), verbs)
        s.chk(not gone, f"{rel} names all {len(verbs)} user-facing verbs", ", ".join(gone))
    s.chk(all(k in copilot for k in ("AGENTS.md", "START-HERE.md", "llms.txt")),
          ".github/copilot-instructions.md routes Copilot to START-HERE.md, llms.txt and AGENTS.md")

    s.chk(showcase_bootstrap_ok(showcase), "showcase.html places .agent-guide and llms.txt link before {{CARDS}} (< 25 KB)")
    s.chk(all(t in strings for t in ("setup.py --tool auto", "tun-new", "py -3")),
          "showcase.strings carries the cross-platform setup command and verbs in both languages")
    s.chk("llms.txt" in pages and "START-HERE.md" in pages, "pages.yml copies llms.txt and START-HERE.md to the published site")
    uncopied = sorted(md for md in (root_md_links(llms) | root_md_links(start) | root_md_links((ROOT / "README.md").read_text("utf-8"))) if md not in pages)
    s.chk(not uncopied, "pages.yml copies every root .md linked from README.md, START-HERE.md and llms.txt", ", ".join(uncopied))

    want_all = set(verbs) | set(devs)
    absent, extra = manifest_missing(manifest, want_all)
    s.chk(not absent and not extra, "plugin/manifest.json lists every project and dev skill", f"missing={absent}, extra={extra}")
    for entry in manifest["contents"]["skills"]:
        s.chk((ROOT / entry["path"] / "SKILL.md").is_file(), f"manifest skill path resolves: {entry['path']}")
    claude_skills = claude_plugin.get("skills", [])
    s.chk(claude_skills == ["./skills/dev"] and (ROOT / "skills").is_dir() and all((ROOT / r).is_dir() for r in claude_skills),
          ".claude-plugin/plugin.json adds ./skills/dev alongside default ./skills", str(claude_skills))
    mp_path = ROOT / ".claude-plugin" / "marketplace.json"
    s.chk(mp_path.is_file(), ".claude-plugin/marketplace.json exists")
    mp = json.loads(mp_path.read_text("utf-8"))
    s.chk(mp.get("name") == "tun" and "tun" in {p.get("name") for p in mp.get("plugins", [])},
          ".claude-plugin/marketplace.json declares marketplace 'tun' and plugin 'tun'", str(mp))

    published_roots = {"index.html", "llms.txt", "LICENSE", "COPYING.ARTEFACT-EXCEPTION", "AUTHORS.md", *re.findall(r"\b([A-Z0-9_-]+\.md)\b", pages)}
    bad_links: list[str] = []
    for doc in (paths["llms"], paths["start"], ROOT / "README.md", ROOT / "CONTRIBUTING.md", ROOT / "AGENTS.md", *(ROOT / "docs" / "adr").glob("*.md")):
        for raw in MD_LINK.findall(doc.read_text("utf-8")):
            target = raw.split("#", 1)[0].strip()
            if not target or target.startswith(("http://", "https://", "mailto:")):
                continue
            resolved = (doc.parent / target).resolve()
            try:
                rel_t = resolved.relative_to(ROOT.resolve())
            except ValueError:
                bad_links.append(f"{doc.relative_to(ROOT)} -> {raw}")
                continue
            if not resolved.exists() or not ((len(rel_t.parts) == 1 and rel_t.parts[0] in published_roots) or rel_t.parts[0] in {"examples", "docs", "skills"}):
                bad_links.append(f"{doc.relative_to(ROOT)} -> {raw}")
    s.chk(not bad_links, "every relative link in root docs and ADRs resolves in Pages _site/", "; ".join(bad_links[:5]))

    for v in verbs:
        s.chk(((ROOT / "skills" / v / "SKILL.md").parents[2] / "tools" / "tun_core.py").is_file(), f"skills/{v}/SKILL.md is 3 levels below repo root")
    for d in devs:
        s.chk(((ROOT / "skills" / "dev" / d / "SKILL.md").parents[3] / "tools" / "tun_core.py").is_file(), f"skills/dev/{d}/SKILL.md is 4 levels below repo root")
    bad_skill_docs = [
        str(p.relative_to(ROOT)) for p in (ROOT / "skills").rglob("*.md")
        if any(bad in p.read_text("utf-8") for bad in ("../../docs/", "../../examples/", "two levels above `SKILL.md`"))
    ]
    s.chk(not bad_skill_docs, "no skill file uses broken ../../docs/ or ../../examples/ links or off-by-one traversal", ", ".join(bad_skill_docs))

    s.chk(missing_verbs(llms.replace("tun-review", "removed"), verbs) == ["tun-review"], "mutation a: dropping a verb from llms.txt is caught")
    s.chk(not showcase_bootstrap_ok(showcase.replace('class="agent-guide"', 'class="other"')), "mutation b: removing .agent-guide from showcase.html is caught")
    mut_manifest = {"contents": {"skills": [x for x in manifest["contents"]["skills"] if x["name"] != "tun-host"]}}
    s.chk(manifest_missing(mut_manifest, want_all) == (["tun-host"], []), "mutation c: omitting a skill from plugin/manifest.json is caught")
    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
