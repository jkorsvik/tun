#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Exercise the install and recipe commands from a source ZIP and an empty home."""
from pathlib import Path
import ast
import datetime as dt
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
RECIPE = ROOT / "docs/ai-recipes"
DOCS = set("microsoft-365-copilot edge-copilot github-copilot-vscode github-copilot-coding-agent claude-code claude-artifacts chatgpt codex gemini-cli gemini-web cursor windsurf cline-roo jetbrains visual-studio raiwork".split())
BROWSER_ONLY_DOCS = frozenset({
    "microsoft-365-copilot",
    "edge-copilot",
    "claude-artifacts",
    "chatgpt",
    "gemini-web",
})
SHELL_SEPARATORS = frozenset({"&&", "||", ";", "|"})
SETUP_BOOL_FLAGS = frozenset({"--check", "--hooks", "--link", "--install", "-h", "--help"})


def _tun_subcommands() -> set[str]:
    """Read the real subcommand dispatch table from tools/tun.py."""
    tree = ast.parse((ROOT / "tools" / "tun.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "main":
            for stmt in ast.walk(node):
                if isinstance(stmt, ast.Assign):
                    for target in stmt.targets:
                        if (isinstance(target, ast.Name) and target.id == "dispatch"
                                and isinstance(stmt.value, ast.Dict)):
                            keys = {ast.literal_eval(k) for k in stmt.value.keys}
                            if keys:
                                return keys
    raise AssertionError("Could not locate dispatch table in tools/tun.py:main")


def _extract_cli_snippets(text: str) -> list[str]:
    """Extract every fenced code line, inline backtick span, and bare prose CLI invocation."""
    snippets: list[str] = []
    prose_lines: list[str] = []
    in_fence = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            if line.strip():
                snippets.append(line.strip())
            continue
        for span in re.findall(r"`([^`\n]+)`", line):
            if span.strip():
                snippets.append(span.strip())
        # Mask inline backticks so bare prose never bleeds across a closing backtick.
        prose_lines.append(re.sub(r"`[^`\n]+`", " ", line))

    for line in prose_lines:
        for pat in (
            r"\bsetup\.py(?:\s+(?:--tool(?:=|\s+)[^\s;,\n()]+|--?[A-Za-z0-9_=-]+))+",
            r"\btools/tun\.py\s+[^\n;,()]+",
        ):
            for match in re.finditer(pat, line):
                snippets.append(match.group(0).strip().rstrip("."))
    return snippets


def _split_shell_segments(tokens: list[str]) -> list[list[str]]:
    segments: list[list[str]] = []
    current: list[str] = []
    for tok in tokens:
        if tok in SHELL_SEPARATORS:
            if current:
                segments.append(current)
                current = []
        else:
            current.append(tok)
    if current:
        segments.append(current)
    return segments


def _validate_setup_args(args: list[str], tun_setup, *, context: str) -> list[str]:
    """Enforce setup.py's exact CLI and --install contract regardless of flag order."""
    errors: list[str] = []
    has_install = False
    has_hooks = False
    has_link = False
    tools: list[str] = []

    i = 0
    while i < len(args):
        tok = args[i]
        if tok == "--tool":
            if i + 1 >= len(args) or args[i + 1].startswith("-"):
                errors.append(f"{context}: --tool missing value")
                i += 1
                continue
            tools.append(args[i + 1])
            i += 2
            continue
        if tok.startswith("--tool="):
            val = tok.split("=", 1)[1]
            if not val:
                errors.append(f"{context}: --tool= missing value")
            else:
                tools.append(val)
            i += 1
            continue
        if tok == "--install":
            has_install = True
        elif tok == "--hooks":
            has_hooks = True
        elif tok == "--link":
            has_link = True
        elif tok in SETUP_BOOL_FLAGS:
            pass
        else:
            errors.append(f"{context}: unexpected setup.py argument {tok!r}")
        i += 1

    for tool_name in tools:
        if tool_name.startswith("<") and tool_name.endswith(">"):
            continue
        if tool_name not in tun_setup.TOOL_CHOICES:
            errors.append(f"{context}: unknown setup.py --tool {tool_name!r}")

    if has_install:
        if has_hooks or has_link:
            errors.append(f"{context}: setup.py --install cannot be combined with --hooks or --link")
        if len(tools) != 1:
            errors.append(f"{context}: setup.py --install requires exactly one --tool, got {tools!r}")
        else:
            raw_tool = tools[0]
            chosen = tun_setup.TOOL_ALIASES.get(raw_tool, raw_tool)
            if raw_tool in ("auto", "raiwork") or chosen not in tun_setup.TOOLS or chosen == "raiwork":
                errors.append(f"{context}: setup.py --install refuses --tool {raw_tool!r}")

    return errors


def validate_recipe_commands(
    text: str,
    *,
    doc_name: str,
    tun_setup,
    tun_subcommands: set[str],
) -> tuple[list[str], dict[str, int]]:
    """Validate setup.py invocations, standalone --tool mentions, tools/tun.py subcommands, and tools/*.py scripts."""
    errors: list[str] = []
    counts = {"setup_cmds": 0, "tool_mentions": 0, "tun_subcmds": 0, "scripts": 0}

    for snippet in _extract_cli_snippets(text):
        needs_parse = bool(re.search(r"\bsetup\.py\b|\btools/tun\.py\b|--install\b", snippet))
        if not needs_parse:
            continue
        try:
            tokens = shlex.split(snippet, comments=True)
        except ValueError as exc:
            errors.append(f"{doc_name}: could not tokenize {snippet!r}: {exc}")
            continue
        for seg in _split_shell_segments(tokens):
            handled = False
            for idx, tok in enumerate(seg):
                if tok == "setup.py" or tok.endswith("/setup.py"):
                    args = seg[idx + 1:]
                    if args:
                        counts["setup_cmds"] += 1
                        errors.extend(_validate_setup_args(args, tun_setup, context=f"{doc_name} ({snippet})"))
                    handled = True
                    break
                if tok == "tools/tun.py" or tok.endswith("/tools/tun.py"):
                    rest = seg[idx + 1:]
                    if rest:
                        subcmd = rest[0]
                        if not (subcmd.startswith("<") and subcmd.endswith(">")) and subcmd not in ("-h", "--help"):
                            counts["tun_subcmds"] += 1
                            if subcmd not in tun_subcommands:
                                errors.append(f"{doc_name}: unknown tools/tun.py subcommand {subcmd!r} in {snippet!r}")
                    handled = True
                    break
            if not handled and "--install" in seg and len(seg) > 1 and all(
                t.startswith("-") or (i > 0 and seg[i - 1] == "--tool") for i, t in enumerate(seg)
            ):
                counts["setup_cmds"] += 1
                errors.extend(_validate_setup_args(seg, tun_setup, context=f"{doc_name} ({snippet})"))

    for match in re.finditer(r"--tool(?:\s+|=)(<[^>]+>|[^\s`\"',;)]+)", text):
        tool_name = match.group(1).rstrip(".")
        if tool_name.startswith("<") and tool_name.endswith(">"):
            continue
        counts["tool_mentions"] += 1
        if tool_name not in tun_setup.TOOL_CHOICES:
            errors.append(f"{doc_name}: unknown standalone --tool {tool_name!r}")

    for match in re.finditer(r"\btools/([A-Za-z0-9_-]+\.py)\b", text):
        script = match.group(1)
        counts["scripts"] += 1
        if not (ROOT / "tools" / script).is_file():
            errors.append(f"{doc_name}: referenced script tools/{script} does not exist")

    return errors, counts


class Recipes(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="tun recipe ")
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.home = root / "Temporary home"
        self.home.mkdir()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "TUN_"))}
        self.env.update(HOME=str(self.home), USERPROFILE=str(self.home), PYTHONUTF8="1",
                        PYTHONDONTWRITEBYTECODE="1", GIT_CONFIG_NOSYSTEM="1", PATH="")
        self.src = root / "Tún toolkit with spaces"
        bundle = root / "source.zip"
        files = [ROOT / "setup.py", *RECIPE.joinpath("fixtures").glob("*")]
        for folder in ("skills", "tools", "templates", "plugins"):
            files.extend(p for p in (ROOT / folder).rglob("*") if p.is_file()
                         and "__pycache__" not in p.parts)
        with zipfile.ZipFile(bundle, "w") as z:
            for f in files:
                z.write(f, f.relative_to(ROOT).as_posix())
        with zipfile.ZipFile(bundle) as z:
            z.extractall(self.src)

    def run_cli(self, *args, code=0):
        p = subprocess.run([sys.executable, *args], cwd=self.src, env=self.env,
                           capture_output=True, text=True, encoding="utf-8", timeout=45)
        self.assertEqual(p.returncode, code, p.stdout + p.stderr)
        return p.stdout + p.stderr

    def test_install_in_zip_does_not_touch_raiwork_or_replace_user_skills(self):
        (self.home / ".raiwork").mkdir()
        target = self.home / ".claude/skills"
        self.run_cli("setup.py", "--install", "--tool", "claude", "--check", code=1)
        self.assertFalse(target.exists())
        self.run_cli("setup.py", "--install", "--tool", "claude")
        names = {p.parent.name for p in (self.src / "skills").glob("tun-*/SKILL.md")}
        self.assertGreaterEqual(len(names), 9)
        self.assertEqual({p.name for p in target.iterdir()}, names)
        self.assertFalse((self.home / ".raiwork/skills").exists())
        self.assertFalse((self.src / ".git").exists())
        skill = target / "tun-new/SKILL.md"
        before = skill.stat().st_mtime_ns
        self.run_cli("setup.py", "--install", "--tool", "claude")
        self.run_cli("setup.py", "--install", "--tool", "claude", "--check")
        self.assertEqual(skill.stat().st_mtime_ns, before)
        skill.write_text("My own notes", encoding="utf-8")
        self.assertIn("existing skill differs", self.run_cli("setup.py", "--install", "--tool", "claude", code=1))
        self.assertEqual(skill.read_text(encoding="utf-8"), "My own notes")
        self.run_cli("setup.py", "--install", "--tool", "agents")
        self.assertTrue((self.home / ".agents/skills/tun-new/SKILL.md").is_file())
        self.run_cli("setup.py", "--install", "--tool", "codex")
        self.assertTrue((self.home / ".agents/skills/tun-new/SKILL.md").is_file())
        # #34 made `auto` a --tool choice, but it expands to a list; --install needs one
        # explicit folder. Passing it through must be an argparse refusal, not a KeyError.
        self.run_cli("setup.py", "--install", "--tool", "auto", code=2)
        self.run_cli("setup.py", "--install", "--tool", "raiwork", code=2)
        self.run_cli("setup.py", "--install", "--tool", "claude", "--tool", "agents", code=2)

    def test_build_check_and_mutations_in_zip(self):
        self.assertIn("Built", self.run_cli("tools/ai_recipe.py", "build"))
        out = self.src / "work/ai-recipes/tun-recipe.html"
        original = out.read_bytes()
        self.assertFalse(out.with_name("data.js").exists())
        self.assertIn("Static PASS: 4 rows, total 10", self.run_cli("tools/ai_recipe.py", "check"))
        self.assertIn("Static PASS", self.run_cli("tools/ai_recipe.py", "check",
                                                "docs/ai-recipes/fixtures/tun-recipe.html"))
        self.run_cli("tools/ai_recipe.py", "build")
        self.assertEqual(out.read_bytes(), original)
        for needle, replacement in [
            (b'"Count":3', b'"Count":8'),
            (b"Excuses by category", b"Wrong title"),
            ("Made with   : Tún".encode(), b"Made with   : other"),
            (b"T\xc3\xban AI recipe contract: 1;", b"T\xc3\xban AI recipe contract: 0;"),
            (b"</head>", b'<script src="https://example.invalid/test.js"></script></head>'),
        ]:
            with self.subTest(needle=needle):
                self.assertIn(needle, original)
                altered = self.src / "changed.html"
                altered.write_bytes(original.replace(needle, replacement, 1))
                self.assertIn("Not the canonical file", self.run_cli("tools/ai_recipe.py", "check", str(altered), code=1))
        self.assertEqual(out.read_bytes(), original)


class Index(unittest.TestCase):
    def test_marketplace_command_installs_skills(self):
        commands = []
        for doc in (ROOT / "INSTALL.md", RECIPE / "raiwork.md"):
            lines = [line.split() for line in doc.read_text(encoding="utf-8").splitlines()
                     if line.startswith("raicode manage marketplace install plugin/tun@")]
            self.assertEqual(len(lines), 1, doc.name)
            commands.append(lines[0])
        self.assertEqual(*commands)
        self.assertIn("--accept=skills", commands[0])

    def test_every_platform_is_listed_and_has_recipe_evidence(self):
        index = (RECIPE / "README.md").read_text(encoding="utf-8")
        self.assertEqual({p.stem for p in RECIPE.glob("*.md")} - {"README", "common-contract"}, DOCS)
        for name in sorted(DOCS):
            with self.subTest(platform=name):
                self.assertIn(f"({name}.md)", index)
                text = (RECIPE / f"{name}.md").read_text(encoding="utf-8")
                for item in ("fixtures/excuses.csv", "common-contract.md", "tun-recipe.html",
                             "ai_recipe.py", "Origin Notice", "maintainers"):
                    self.assertIn(item, text)

    def test_readme_capability_matrix(self):
        readme = (RECIPE / "README.md").read_text(encoding="utf-8")
        heading = re.search(r"^##\s+Choose your tool\b.*$", readme, re.M)
        self.assertIsNotNone(heading, "README.md missing '## Choose your tool' section")
        rest = readme[heading.end():]
        next_heading = re.search(r"^##\s+", rest, re.M)
        section = rest[:next_heading.start()] if next_heading else rest

        table_lines = [line.strip() for line in section.splitlines() if line.strip().startswith("|")]
        self.assertGreaterEqual(len(table_lines), len(DOCS) + 2,
                                "README.md 'Choose your tool' section must include a capability matrix covering all 16 platforms")
        header_cells = [c.strip() for c in table_lines[0].strip("|").split("|")]
        sep_cells = [c.strip() for c in table_lines[1].strip("|").split("|")]
        self.assertGreaterEqual(len(header_cells), 5, f"Expected >=5 matrix columns, got {header_cells}")
        self.assertEqual(len(sep_cells), len(header_cells))
        self.assertTrue(all(set(c) <= {"-", ":"} and "-" in c for c in sep_cells), sep_cells)

        data_rows = table_lines[2:]
        found_platforms: set[str] = set()
        for row in data_rows:
            cells = [c.strip() for c in row.strip("|").split("|")]
            self.assertEqual(len(cells), len(header_cells), f"Malformed matrix row: {row}")
            self.assertTrue(all(cells), f"Empty cell in matrix row: {row}")
            for match in re.finditer(r"\(([a-z0-9-]+)\.md\)", row):
                if match.group(1) in DOCS:
                    found_platforms.add(match.group(1))
        self.assertEqual(found_platforms, DOCS,
                         f"Matrix missing platforms: {sorted(DOCS - found_platforms)}")

    def test_recipe_metadata_and_freshness(self):
        for name in sorted(DOCS):
            with self.subTest(platform=name):
                text = (RECIPE / f"{name}.md").read_text(encoding="utf-8")
                m = re.search(r"\*\*Last reviewed:\*\*\s*(\d{4}-\d{2}-\d{2})\b", text)
                self.assertIsNotNone(m, f"{name}.md missing **Last reviewed:** YYYY-MM-DD metadata")
                dt.date.fromisoformat(m.group(1))
                self.assertRegex(text, r"\*\*Owner:\*\*\s*\S+.*maintainers",
                                 f"{name}.md missing explicit **Owner:** Tún maintainers metadata")
                self.assertRegex(text, r"\*\*Last product (?:run|test):(?:\*\*)?\s*\S+",
                                 f"{name}.md missing honest Last product run/test status")

    def test_setup_tools_and_script_references(self):
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        import setup as tun_setup

        tun_subcommands = _tun_subcommands()
        self.assertGreaterEqual(len(tun_subcommands), 6)
        all_docs = sorted(RECIPE.glob("*.md"))
        self.assertEqual(len(all_docs), len(DOCS) + 2)

        totals = {"setup_cmds": 0, "tool_mentions": 0, "tun_subcmds": 0, "scripts": 0}
        all_errors: list[str] = []
        distinct_scripts: set[str] = set()

        for doc in all_docs:
            text = doc.read_text(encoding="utf-8")
            errors, counts = validate_recipe_commands(
                text,
                doc_name=doc.name,
                tun_setup=tun_setup,
                tun_subcommands=tun_subcommands,
            )
            all_errors.extend(errors)
            for key, value in counts.items():
                totals[key] += value
            distinct_scripts.update(re.findall(r"\btools/([A-Za-z0-9_-]+\.py)\b", text))

        self.assertEqual(all_errors, [], "\n".join(all_errors))
        self.assertGreaterEqual(totals["setup_cmds"], 20, f"Expected setup.py invocations, got {totals}")
        self.assertGreaterEqual(totals["tool_mentions"], 30, f"Expected --tool mentions, got {totals}")
        self.assertGreaterEqual(totals["tun_subcmds"], 40, f"Expected tools/tun.py subcommands, got {totals}")
        self.assertGreaterEqual(len(distinct_scripts), 3,
                                f"Expected multiple verified tools/*.py references, got {sorted(distinct_scripts)}")

    def test_command_validator_rejects_bad_invocations(self):
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        import setup as tun_setup

        tun_subcommands = _tun_subcommands()
        valid_samples = [
            "Run `python3 setup.py --tool claude --install --check` first.",
            "```bash\npython3 setup.py --tool auto\npython3 tools/tun.py auto data.csv\n```",
            "Try (or `--tool gemini`) or `python3 tools/tun.py <command>`.",
            "Re-run `--install --tool agents --check` if missing.",
        ]
        for sample in valid_samples:
            with self.subTest(valid=sample):
                errors, _ = validate_recipe_commands(
                    sample, doc_name="sample.md", tun_setup=tun_setup, tun_subcommands=tun_subcommands,
                )
                self.assertEqual(errors, [], f"Unexpected error on valid sample: {errors}")

        invalid_samples = [
            ("reversed --tool auto --install", "Run `python3 setup.py --tool auto --install`."),
            ("reversed bare --tool auto --install", "Run setup.py --tool auto --install"),
            ("multi-tool --install", "```bash\npython3 setup.py --install --tool claude --tool agents\n```"),
            ("--install with --link", "Use `python3 setup.py --install --link --tool claude`."),
            ("--install with --hooks", "Use `python3 setup.py --install --hooks --tool claude`."),
            ("--install with raiwork", "Use `py -3 setup.py --install --tool raiwork`."),
            ("--install missing --tool", "Use `python3 setup.py --install`."),
            ("standalone --install --tool auto", "Re-run `--install --tool auto --check`."),
            ("standalone unknown --tool", "You can also pass (or `--tool nonexistent`)."),
            ("bogus tun.py subcommand", "```bash\npython3 tools/tun.py bogus data.csv\n```"),
            ("missing tools script", "Run `python3 tools/no_such_tool.py`."),
        ]
        for label, sample in invalid_samples:
            with self.subTest(invalid=label):
                errors, _ = validate_recipe_commands(
                    sample, doc_name="mutant.md", tun_setup=tun_setup, tun_subcommands=tun_subcommands,
                )
                self.assertTrue(errors, f"Validator failed to reject {label}: {sample!r}")

    def test_manual_visual_checks_and_verification_boundary(self):
        for name in sorted(DOCS):
            with self.subTest(platform=name):
                text = (RECIPE / f"{name}.md").read_text(encoding="utf-8")
                heading = re.search(r"^#{2,3}\s+Manual visual checks\b.*$", text, re.M)
                self.assertIsNotNone(heading, f"{name}.md missing Manual visual checks section")
                rest = text[heading.end():]
                next_heading = re.search(r"^#{1,3}\s+", rest, re.M)
                section = rest[:next_heading.start()] if next_heading else rest
                self.assertIn("file://", section,
                              f"{name}.md Manual visual checks must open the file via file://")
                self.assertIn("browser", section.lower(),
                              f"{name}.md Manual visual checks must name a real browser")
                self.assertIn("Traffic", section,
                              f"{name}.md Manual visual checks must verify the Traffic filter check")
                self.assertRegex(text, r"not browser-verified|not local browser verification|not a browser",
                                 f"{name}.md must distinguish generated/static output from browser-verified output")

    def test_studio_and_unified_cli_coverage(self):
        for stem in ("README", "common-contract", *sorted(BROWSER_ONLY_DOCS)):
            with self.subTest(doc=f"{stem}.md"):
                text = (RECIPE / f"{stem}.md").read_text(encoding="utf-8")
                self.assertIn("studio.html", text)
                self.assertIn("Tún Studio", text)
        for stem in ("README", "common-contract"):
            with self.subTest(cli_doc=f"{stem}.md"):
                text = (RECIPE / f"{stem}.md").read_text(encoding="utf-8")
                self.assertIn("tools/tun.py", text)
                self.assertRegex(text, r"\btun(?:\.py)?\s+auto\b")
                self.assertRegex(text, r"\btun(?:\.py)?\s+split\b")
                self.assertRegex(text, r"\btun(?:\.py)?\s+refresh\b")
                self.assertRegex(text, r"\btun(?:\.py)?\s+verify\b")

    def test_readme_and_windsurf_do_not_contradict(self):
        readme = (RECIPE / "README.md").read_text(encoding="utf-8")
        windsurf = (RECIPE / "windsurf.md").read_text(encoding="utf-8")
        self.assertNotIn("Cascade", readme,
                         "README.md must not recommend legacy Cascade when windsurf.md uses Devin Local")
        windsurf_rows = [line for line in readme.splitlines() if "(windsurf.md)" in line]
        self.assertEqual(len(windsurf_rows), 1)
        self.assertIn("Devin Local", windsurf_rows[0])
        self.assertIn("Devin Local", windsurf)


if __name__ == "__main__":
    unittest.main(verbosity=2)
