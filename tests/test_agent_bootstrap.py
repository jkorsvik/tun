#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Prove any AI agent pointed at the webpage or the repo finds the install recipe and verbs.

Covers four things that otherwise drift silently:

1. `llms.txt` and `START-HERE.md` exist, name every supported `--tool` target (including
   `auto`, `claude`, `agents`, `cursor`, `windsurf` and the Windows `py -3` spelling),
   name every user-facing `tun-*` verb in `skills/`, and tell the agent to introduce Tún
   and keep the folder boundary.
2. `templates/showcase.html` (which becomes `https://jkorsvik.github.io/tun/index.html`)
   places the AI bootstrap panel *before* `{{CARDS}}` so web-fetching agents see it within
   the first few kilobytes instead of truncating inside megabytes of base64 screenshots,
   and `.github/workflows/pages.yml` publishes `llms.txt` and `START-HERE.md` to `_site/`.
3. `plugin/manifest.json` lists every skill directory in `skills/` and `skills/dev/` so a
   newly added verb or contributor skill cannot be omitted from the manifest.
4. Mutation controls prove each check fails when a verb, manifest entry or bootstrap block
   is removed.

Stdlib only, no browser.

    python3 tests/test_agent_bootstrap.py
"""
from __future__ import annotations

import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
CHECKS = 0
FAILURES: list[str] = []


def chk(ok: bool, what: str, detail: str = "") -> None:
    global CHECKS
    CHECKS += 1
    mark = "\u2713" if ok else "\u2717"
    print(f"  {mark} {what}" + (f" — {detail}" if detail and not ok else ""))
    if not ok:
        FAILURES.append(what)


def project_verbs() -> list[str]:
    return sorted(
        p.name for p in (ROOT / "skills").iterdir()
        if p.is_dir() and p.name != "dev" and (p / "SKILL.md").is_file()
    )


def dev_skills() -> list[str]:
    return sorted(
        p.name for p in (ROOT / "skills" / "dev").iterdir()
        if p.is_dir() and (p / "SKILL.md").is_file()
    )


def missing_verbs(text: str, verbs: list[str]) -> list[str]:
    return [v for v in verbs if v not in text]


def manifest_missing(manifest_doc: dict, want: set[str]) -> tuple[list[str], list[str]]:
    listed = {item["name"] for item in manifest_doc.get("contents", {}).get("skills", [])}
    return sorted(want - listed), sorted(listed - want)


def showcase_bootstrap_ok(html_text: str) -> bool:
    cards_at = html_text.find("{{CARDS}}")
    guide_at = html_text.find('class="agent-guide"')
    llms_at = html_text.find("llms.txt")
    install_at = html_text.find("INSTALL.md")
    recipes_at = html_text.find("docs/ai-recipes/README.md")
    return (
        0 < guide_at < cards_at
        and 0 < llms_at < cards_at
        and 0 < install_at < cards_at
        and 0 < recipes_at < cards_at
        and guide_at < 25_000
    )


def main() -> int:
    import setup as tun_setup  # noqa: E402

    verbs = project_verbs()
    devs = dev_skills()
    chk(len(verbs) >= 11, "discovered project verb skills", f"got {len(verbs)}")
    chk(len(devs) >= 6, "discovered dev skills", f"got {len(devs)}")

    llms_path = ROOT / "llms.txt"
    start_path = ROOT / "START-HERE.md"
    install_path = ROOT / "INSTALL.md"
    copilot_path = ROOT / ".github" / "copilot-instructions.md"
    pages_path = ROOT / ".github" / "workflows" / "pages.yml"
    showcase_path = ROOT / "templates" / "showcase.html"
    built_showcase_path = ROOT / "examples" / "54-showcase" / "oversikt.html"
    strings_path = ROOT / "templates" / "i18n" / "showcase.strings"
    manifest_path = ROOT / "plugin" / "manifest.json"

    for p in (llms_path, start_path, install_path, copilot_path, pages_path, showcase_path, manifest_path):
        chk(p.is_file(), f"{p.relative_to(ROOT)} exists")

    llms = llms_path.read_text(encoding="utf-8")
    start = start_path.read_text(encoding="utf-8")
    copilot = copilot_path.read_text(encoding="utf-8")
    pages = pages_path.read_text(encoding="utf-8")
    showcase = showcase_path.read_text(encoding="utf-8")
    built_showcase = built_showcase_path.read_text(encoding="utf-8")
    strings = strings_path.read_text(encoding="utf-8")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    live_cards = len(re.findall(r'<li class="card"', built_showcase))
    chk(live_cards >= 50, "built Explorer carries live example cards", f"got {live_cards}")

    print("\n1. llms.txt and START-HERE.md cover every tool target, verb, link and live count")
    for label, body in (("llms.txt", llms), ("START-HERE.md", start)):
        gone = missing_verbs(body, verbs)
        chk(not gone, f"{label} names all {len(verbs)} user-facing verbs", ", ".join(gone))
        chk(f"{live_cards} runnable examples" in body,
            f"{label} matches live Explorer count ({live_cards} runnable examples)")
        for token in ("setup.py --tool auto", "setup.py --tool claude",
                      "setup.py --tool agents", "setup.py --tool cursor",
                      "setup.py --tool windsurf", "--install --tool",
                      "INSTALL.md", "docs/ai-recipes/README.md", "py -3",
                      "https://github.com/jkorsvik/tun", "https://jkorsvik.github.io/tun/"):
            chk(token in body, f"{label} includes {token!r}")

    chk("AGENTS.md" in copilot and "START-HERE.md" in copilot and "INSTALL.md" in copilot and "llms.txt" in copilot,
        ".github/copilot-instructions.md routes Copilot to START-HERE.md, INSTALL.md, llms.txt and AGENTS.md")

    for alias in ("codex", "vscode", "opencode", "goose", "amp", "antigravity", "cline", "roo", "junie"):
        chk(alias in tun_setup.TOOL_CHOICES, f"setup.py accepts --tool {alias}")

    print("\n2. the Explorer webpage surfaces AI bootstrap before the embedded cards")
    chk(showcase_bootstrap_ok(showcase),
        "showcase.html places .agent-guide, INSTALL.md, ai-recipes and llms.txt before {{CARDS}} (< 25 KB)")
    chk("setup.py --tool auto" in strings and "--install --tool" in strings and "py -3" in strings,
        "showcase.strings carries both setup commands and Windows spelling")
    nb_part, _, en_part = strings.partition("\n[en]\n")
    for lang, part in (("nb", nb_part), ("en", en_part)):
        gone = missing_verbs(part, verbs)
        chk(not gone, f"showcase.strings [{lang}] names all {len(verbs)} user-facing verbs", ", ".join(gone))
    chk("llms.txt" in pages and "START-HERE.md" in pages and "INSTALL.md" in pages
        and "README INSTALL START-HERE" in pages,
        "pages.yml copies llms.txt, START-HERE.md and INSTALL.md (plus .txt mirrors) to _site/")

    print("\n3. plugin/manifest.json (user) and plugin/dev/manifest.json (contributor) stay in lockstep with skills/ and skills/dev/")
    dev_manifest_path = ROOT / "plugin" / "dev" / "manifest.json"
    chk(dev_manifest_path.is_file(), "plugin/dev/manifest.json exists")
    dev_manifest = json.loads(dev_manifest_path.read_text(encoding="utf-8"))
    absent_u, extra_u = manifest_missing(manifest, set(verbs))
    chk(not absent_u and not extra_u,
        "plugin/manifest.json lists every user-facing tun-* skill and no dev skills",
        f"missing={absent_u}, extra={extra_u}")
    absent_d, extra_d = manifest_missing(dev_manifest, set(devs))
    chk(not absent_d and not extra_d,
        "plugin/dev/manifest.json lists every dev skill and no user skills",
        f"missing={absent_d}, extra={extra_d}")
    for mpath, mdoc in ((manifest_path, manifest), (dev_manifest_path, dev_manifest)):
        for entry in mdoc["contents"]["skills"]:
            skill_md = ROOT / entry["path"] / "SKILL.md"
            chk(skill_md.is_file(), f"manifest skill path resolves: {entry['path']}")
        icon = mdoc.get("icon", "")
        chk(bool(icon) and (manifest_path.parent / icon).is_file(),
            f"{mpath.relative_to(ROOT)} icon resolves on disk (the shared plugin/ cover, shipped at the ZIP root): {icon}")

    print("\n3b. templates/CATALOG.md links resolve, skills fit Copilot 20 KB limit, and Claude/OpenAI plugin manifests are valid")
    catalog_path = ROOT / "templates" / "CATALOG.md"
    chk(catalog_path.is_file(), "templates/CATALOG.md exists")
    catalog = catalog_path.read_text(encoding="utf-8")

    def catalog_missing_paths(text: str) -> list[str]:
        refs = sorted(set(re.findall(
            r"`((?:templates|skills|tools|examples)/[A-Za-z0-9_./-]+)`", text
        )))
        return [r for r in refs if not (ROOT / r).exists()]

    bad_catalog = catalog_missing_paths(catalog)
    chk(not bad_catalog, "every repo path in templates/CATALOG.md exists on disk", ", ".join(bad_catalog))

    oversized_skills = [
        f"{p.relative_to(ROOT)} ({p.stat().st_size} B)"
        for p in sorted((ROOT / "skills").rglob("*.md"))
        if p.stat().st_size >= 20_000
    ]
    chk(not oversized_skills,
        "every Markdown file under skills/ fits Copilot's 20,000-byte limit",
        ", ".join(oversized_skills))

    for rel_mp in (
        ".claude-plugin/plugin.json",
        ".claude-plugin/marketplace.json",
        "skills/dev/.claude-plugin/plugin.json",
        ".codex-plugin/plugin.json",
        "skills/dev/.codex-plugin/plugin.json",
        ".agents/plugins/marketplace.json",
    ):
        mp = ROOT / rel_mp
        chk(mp.is_file(), f"{rel_mp} exists")
        if mp.is_file():
            doc = json.loads(mp.read_text(encoding="utf-8"))
            if "version" in doc:
                chk(doc["version"] == manifest["version"],
                    f"{rel_mp} version matches plugin/manifest.json ({manifest['version']})",
                    f"got {doc['version']}")
            for sp in (doc.get("skills") if isinstance(doc.get("skills"), list) else ([doc["skills"]] if isinstance(doc.get("skills"), str) else [])):
                base = mp.parent.parent
                chk((base / sp).is_dir(), f"{rel_mp} skill path exists: {sp}")
    chk(len(verbs) >= 11 and all((ROOT / "skills" / v / "SKILL.md").is_file() for v in verbs),
        "default ./skills/ root holds every user-facing tun-* skill for Claude Code / Codex auto-discovery")

    for rel in ("templates/nocode/dashboard-nb.html", "templates/nocode/dashboard-en.html",
                "templates/nocode/register-nb.html", "templates/nocode/register-en.html"):
        sp = ROOT / rel
        chk(sp.is_file(), f"no-code shell exists: {rel}")
        if sp.is_file():
            txt = sp.read_text(encoding="utf-8")
            missing_slots = [n for n in (1, 2, 3, 4) if f"NOCODE:SLOT {n}:" not in txt]
            chk(not missing_slots and "tun.community" in txt and "Made with" in txt,
                f"{rel} carries all 4 NOCODE:SLOT markers and Origin Notice", str(missing_slots))

    print("\n4. mutation controls prove each check can fail")
    chk(missing_verbs(llms.replace("tun-review", "removed"), verbs) == ["tun-review"],
        "mutation a: dropping a verb from llms.txt is caught")
    chk(not showcase_bootstrap_ok(showcase.replace('class="agent-guide"', 'class="other"')),
        "mutation b: removing .agent-guide from showcase.html is caught")
    mutated_manifest = {
        "contents": {"skills": [s for s in manifest["contents"]["skills"] if s["name"] != "tun-host"]}
    }
    chk(manifest_missing(mutated_manifest, set(verbs)) == (["tun-host"], []),
        "mutation c: omitting a skill from plugin/manifest.json is caught")
    chk(catalog_missing_paths(catalog + "\n`templates/does-not-exist.html`\n") == ["templates/does-not-exist.html"],
        "mutation d: a deleted template link in CATALOG.md is caught")

    print()
    if FAILURES:
        print(f"FAIL: {len(FAILURES)} of {CHECKS} checks failed")
        return 1
    print(f"PASS: {CHECKS} of {CHECKS} checks")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
