#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
setup.py — install the Tún skills and check this machine. Cross-platform. Stdlib only.

    python3 setup.py                 # check tools, run a smoke test; skills for RAIWork if installed
    python3 setup.py --tool auto     # detect installed AI tools and install skills
    python3 setup.py --tool claude   # Claude Code (~/.claude/skills)
    python3 setup.py --tool agents   # Codex, Gemini CLI, Copilot, VS Code, Cursor, Windsurf, OpenCode
    python3 setup.py --tool cursor   # Cursor personal + Cloud Agents sync (~/.cursor/skills)
    python3 setup.py --check         # check only, change nothing (reports stale copies)
    python3 setup.py --link          # symlink instead of copy, for editing the skills
    python3 setup.py --hooks         # install the pre-commit gate, then exit

On Windows every one of these is `py -3 setup.py ...`. Skills are copied rather than symlinked
by default so editing a skill or switching branches cannot silently rewrite another workspace;
`--check` detects copies that have gone stale.
"""
from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent
HOME = Path.home()
RAIWORK = HOME / ".raiwork"
SKILLS_DIR = RAIWORK / "skills"

TOOL_RELPATHS = {
    "raiwork": Path(".raiwork/skills"),
    "agents": Path(".agents/skills"),
    "claude": Path(".claude/skills"),
    "cursor": Path(".cursor/skills"),
    "copilot": Path(".copilot/skills"),
    "gemini": Path(".gemini/skills"),
    "windsurf": Path(".codeium/windsurf/skills"),
}
TOOL_ALIASES = {k: "agents" for k in ("codex", "vscode", "opencode", "goose", "amp", "antigravity")}
TOOL_CHOICES = (*TOOL_RELPATHS, *TOOL_ALIASES, "auto")

IS_WIN = platform.system() == "Windows"
IS_MAC = platform.system() == "Darwin"
PY_CMD = "py -3" if IS_WIN else "python3"

fixes: list[str] = []
blocking = 0

if IS_WIN:
    os.system("")
G, Y, R, B, D, Z = "\033[32m", "\033[33m", "\033[31m", "\033[1m", "\033[2m", "\033[0m"


def _refresh_home() -> None:
    global HOME, RAIWORK, SKILLS_DIR
    raw = os.environ.get("USERPROFILE" if IS_WIN else "HOME")
    HOME = Path(raw) if raw else Path.home()
    RAIWORK = HOME / ".raiwork"
    SKILLS_DIR = RAIWORK / "skills"


def tool_dir(tool: str, home: Path | None = None) -> Path:
    return (home or HOME) / TOOL_RELPATHS[tool]


def section(t: str) -> None: print(f"\n{B}{t}{Z}")
def ok(a: str, b: str = "") -> None: print(f"  {G}OK{Z}   {a:<30} {b}")
def warn(a: str, b: str = "") -> None: print(f"  {Y}WARN{Z} {a:<30} {b}")
def bad(a: str, b: str = "") -> None: print(f"  {R}FAIL{Z} {a:<30} {b}")
def fix(c: str) -> None: fixes.append(c)


MARKER = ".installed-by-tun"
LEGACY_MARKERS = (".installed-by-" + "onedrive" + "-native-dashboards",)
ALL_MARKERS = (MARKER, *LEGACY_MARKERS)
SKIP_NAMES = {*ALL_MARKERS, "__pycache__", ".DS_Store"}


def _is_ours(dst: Path) -> bool:
    return dst.is_dir() and not dst.is_symlink() and any((dst / m).is_file() for m in ALL_MARKERS)


def _files(root: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(root)).replace(os.sep, "/"): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if not p.is_dir() and not any(part in SKIP_NAMES for part in p.relative_to(root).parts)
    }


def _drift(src: Path, dst: Path) -> int:
    a, b = _files(src), _files(dst)
    return len(set(a) ^ set(b)) + sum(1 for k in set(a) & set(b) if a[k] != b[k])


def _marker_content(src: Path) -> str:
    return (
        f"Installed by {PY_CMD} setup.py. Safe to delete.\n"
        f"repo: {REPO}\n"
        f"source: {src}\n"
        "Edit the skill in that repo and re-run setup.py; edits made here are overwritten.\n"
    )


def _remove(path: Path) -> None:
    if path.is_symlink() or (path.exists() and not path.is_dir()):
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)


def _install_copy(src: Path, dst: Path) -> None:
    _remove(dst)
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns(*SKIP_NAMES))
    if dst.is_symlink() or dst.resolve() == src.resolve():
        raise OSError(f"refusing to write the install marker through a link: {dst}")
    (dst / MARKER).write_text(_marker_content(src), encoding="utf-8")


def _rerun(skills_dir: Path, home: Path | None = None) -> str:
    h = home or HOME
    tool = next((k for k in TOOL_RELPATHS if tool_dir(k, h) == skills_dir and k != "raiwork"), None)
    return PY_CMD + " setup.py" + (f" --tool {tool}" if tool else "")


def _show(path: Path) -> str:
    try:
        return "~/" + path.relative_to(HOME).as_posix()
    except ValueError:
        return str(path)


def _cleanup_renamed(sources: list[tuple[str, Path]], check_only: bool, skills_dir: Path | None = None) -> None:
    """Remove stale copies left behind after a skill rename (e.g. dashboard-new -> tun-new)."""
    sd = skills_dir or SKILLS_DIR
    if not sd.is_dir():
        return
    current_names = {src.name for _, src in sources}
    for dst in sorted(sd.iterdir()):
        if dst.name in current_names or not _is_ours(dst):
            continue
        label = f"{dst.name}  (stale)"
        if check_only:
            warn(label, "installed by a skill no longer in this repo — renamed or removed")
            fix(f"{_rerun(sd)}   # removes the stale {_show(sd)}/{dst.name}")
        else:
            shutil.rmtree(dst)
            ok(label, "removed — no longer a skill in this repo")


def install_skills(check_only: bool, use_symlinks: bool = False, skills_dir: Path | None = None) -> None:
    sd = skills_dir or SKILLS_DIR
    section(f"Skills  {D}({_show(sd)}){Z}")
    global blocking
    if sd == SKILLS_DIR and not RAIWORK.exists():
        bad("~/.raiwork", "RAIWork not installed?")
        fix("Install RAIWork - see docs/04-onboarding.md")
        blocking += 1
        return
    if not check_only:
        sd.mkdir(parents=True, exist_ok=True)

    sources = [("project", p) for p in sorted((REPO / "skills").iterdir()) if p.is_dir() and p.name != "dev"]
    dev_dir = REPO / "skills" / "dev"
    if dev_dir.is_dir():
        sources.extend(("dev", p) for p in sorted(dev_dir.iterdir()) if p.is_dir())

    _cleanup_renamed(sources, check_only, sd)

    for group, src in sources:
        label = src.name if group == "project" else f"{src.name}  (dev)"
        dst = sd / src.name
        try:
            ours_link = dst.is_symlink() and dst.resolve() == src.resolve()
        except OSError:
            ours_link = False
        foreign_link = dst.is_symlink() and not ours_link
        ours_copy = _is_ours(dst)
        user_own = dst.is_dir() and not dst.is_symlink() and not ours_copy
        old_marker = ours_copy and not (dst / MARKER).is_file()
        stale_marker = (ours_copy and not old_marker
                        and (dst / MARKER).read_text(encoding="utf-8", errors="replace") != _marker_content(src))

        if check_only:
            if foreign_link:
                ok(label, f"provided by {os.readlink(dst)}")
            elif ours_link:
                ok(label, "symlinked into this repo — edits here change the repo")
            elif ours_copy:
                if n := _drift(src, dst):
                    warn(label, f"stale — {n} file(s) differ from this repo")
                    fix(_rerun(sd))
                elif old_marker:
                    warn(label, "up to date, but carries the old install marker")
                    fix(f"{_rerun(sd)}   # replaces the old marker")
                elif stale_marker:
                    warn(label, "up to date, but install marker points elsewhere or lacks repo:")
                    fix(f"{_rerun(sd)}   # refreshes the install marker")
                else:
                    ok(label, "installed, up to date")
            elif user_own:
                warn(label, "your own skill with this name — not managed here")
            else:
                bad(label, "not installed")
                fix(_rerun(sd))
            continue

        if foreign_link:
            ok(label, f"provided by {os.readlink(dst)}")
            continue
        if user_own:
            warn(label, "you already have a skill with this name — left alone")
            fix(f"rename or remove {_show(sd)}/{src.name} if you want this repo's version instead")
            continue
        if use_symlinks:
            try:
                if ours_link:
                    ok(label, "already linked")
                    continue
                _remove(dst)
                os.symlink(src, dst, target_is_directory=True)
                ok(label, "linked (edits here change the repo)")
            except OSError as e:
                bad(label, f"could not link: {e}")
                blocking += 1
            continue
        try:
            if ours_copy and not old_marker and not stale_marker and _drift(src, dst) == 0:
                ok(label, "already installed")
                continue
            was_link = ours_link
            _install_copy(src, dst)
            ok(label, "migrated from symlink to copy" if was_link else
                      "upgraded from the old install marker" if old_marker else
                      "refreshed install marker" if stale_marker else "installed")
        except OSError as e:
            bad(label, f"could not install: {e}")
            blocking += 1

    if not check_only and not use_symlinks:
        print(f"  {D}note: these are copies. Edit the skill in this repo, then re-run"
              f"\n        this script. `--check` reports copies that have gone stale.{Z}")


VERIFY_FIX = "uv sync --extra verify && uv run playwright install chromium"
_BROWSER_PROBE = ("from playwright.sync_api import sync_playwright\n"
                  "with sync_playwright() as p:\n    p.chromium.launch().close()\n")
VERIFY_PY: list[str] | None = None
SMOKE_TIMEOUT = 300
HOOKS_REL = "tools/hooks"


def which(name: str) -> str | None:
    return shutil.which(name)


def run_bounded(cmd: list[str], seconds: int = SMOKE_TIMEOUT) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=seconds)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(cmd, 124, "", f"timed out after {seconds} s")


def _probe(cmd: list[str]) -> bool:
    try:
        return subprocess.run(cmd + ["-c", _BROWSER_PROBE], capture_output=True, timeout=120).returncode == 0
    except Exception:
        return False


def browser_python() -> tuple[list[str] | None, str]:
    if _probe([sys.executable]):
        return [sys.executable], "this Python"
    uv = which("uv")
    if uv and ((REPO / ".venv").is_dir() or os.environ.get("UV_PROJECT_ENVIRONMENT")):
        cmd = [uv, "run", "--no-sync", "--project", str(REPO), "--extra", "verify", "python"]
        if _probe(cmd):
            return cmd, "the uv environment"
    return None, ""


def check_tools() -> None:
    section("Required tools")
    global blocking, VERIFY_PY
    py = sys.version_info
    ok(PY_CMD, f"{py.major}.{py.minor}.{py.micro}")
    if which("git"):
        ok("git")
    else:
        bad("git", "NOT FOUND"); fix("Install git"); blocking += 1
    if which("uv"):
        ok("uv")
    else:
        warn("uv", "NOT FOUND - needed to install anything (never use pip)")
        fix("winget install astral-sh.uv" if IS_WIN else
            ("brew install uv" if IS_MAC else "curl -LsSf https://astral.sh/uv/install.sh | sh"))
    VERIFY_PY, where = browser_python()
    if VERIFY_PY:
        ok("playwright + chromium", f"render verification available ({where})")
    else:
        warn("playwright + chromium", "not here or in the uv env - no render verification")
        fix(VERIFY_FIX)


def check_repo() -> None:
    section("Repo tooling")
    global blocking
    for rel in ("tools/build_dashboard.py", "tools/build_cube_dashboard.py",
                "tools/verify_dashboard.py", "tools/check_tree.py", "tools/tree_scan.py",
                "tools/check_no_real_data.py", "tools/scan_history.py",
                "tools/check_core_is_generic.py", "tools/core_generic_baseline.json",
                "templates/single-file-dashboard.html", "templates/cube-dashboard.html",
                "probe/tenant-probe.py"):
        if (REPO / rel).exists():
            ok(rel)
        else:
            bad(rel, "MISSING"); blocking += 1


def _hooks_path() -> str | None:
    try:
        out = subprocess.run(["git", "-C", str(REPO), "config", "--get", "core.hooksPath"],
                             capture_output=True, text=True, timeout=10)
    except Exception:
        return None
    return out.stdout.strip() or None


def install_hooks(check_only: bool) -> None:
    section("Git hooks")
    global blocking
    hook = REPO / HOOKS_REL / "pre-commit"
    if not hook.exists():
        bad("tools/hooks/pre-commit", "MISSING"); blocking += 1
        return
    if not os.access(hook, os.X_OK):
        if check_only:
            warn("pre-commit", "not executable"); fix("chmod +x tools/hooks/pre-commit")
        else:
            hook.chmod(hook.stat().st_mode | 0o111)
            ok("pre-commit", "made executable")
    current = _hooks_path()
    if current == HOOKS_REL:
        ok("core.hooksPath", HOOKS_REL); return
    if check_only:
        warn("core.hooksPath", f"{current or 'unset'} — gates do not run on commit")
        fix(f"{PY_CMD} setup.py --hooks"); return
    if current:
        warn("core.hooksPath", f"already set to {current} — leaving it alone")
        fix(f"point it at {HOOKS_REL} by hand, or merge the two hook sets"); return
    try:
        subprocess.run(["git", "-C", str(REPO), "config", "core.hooksPath", HOOKS_REL],
                       check=True, capture_output=True, timeout=10)
    except Exception as exc:
        bad("core.hooksPath", f"could not set: {exc}"); blocking += 1; return
    ok("core.hooksPath", f"set to {HOOKS_REL}")


def raiwork_cli() -> str | None:
    if c := which("raiwork"):
        return c
    candidates = [
        Path("/Applications/raiwork.app/Contents/MacOS/raiwork"),
        HOME / "AppData/Local/Programs/raiwork/raiwork.exe",
        HOME / "AppData/Local/raiwork/raiwork.exe",
        Path("C:/Program Files/raiwork/raiwork.exe"),
    ]
    return next((str(p) for p in candidates if p.exists()), None)


def check_mcp() -> None:
    section("MCP servers")
    global blocking
    if not RAIWORK.exists():
        warn("RAIWork", "not installed - skipping its MCP checks"); return
    cli = raiwork_cli()
    if not cli:
        warn("raiwork CLI", "not found - skipping MCP checks"); return
    try:
        out = subprocess.run([cli, "mcp", "list"], capture_output=True, text=True, timeout=2).stdout
    except Exception as e:
        warn("raiwork mcp list", f"could not run: {e}"); return
    line = next((l for l in out.splitlines() if l.startswith("ms365")), "")
    if not line:
        bad("ms365", "not configured - REQUIRED to publish")
        fix("Add ms365 in RAIWork settings, then: raiwork mcp auth ms365"); blocking += 1
    elif "authenticated" in line or "refresh ready" in line:
        ok("ms365", "authenticated - SharePoint/OneDrive reachable")
    else:
        warn("ms365", "configured but not authenticated"); fix("raiwork mcp auth ms365")


def check_onedrive() -> None:
    section("OneDrive sync folder (for publishing)")
    roots: list[Path] = []
    if IS_MAC:
        cs = HOME / "Library/CloudStorage"
        if cs.exists():
            roots = [p for p in cs.iterdir() if "OneDrive" in p.name or "SharePoint" in p.name]
    else:
        env = [os.environ.get("OneDriveCommercial"), os.environ.get("OneDrive")]
        roots = [Path(e) for e in env if e and Path(e).exists()]
        if HOME.exists():
            roots += [p for p in HOME.iterdir() if p.is_dir() and ("OneDrive" in p.name or "Eksempel AS" in p.name)]
    roots = sorted(set(roots))
    if roots:
        for r in roots[:4]:
            ok("synced library", str(r))
    else:
        warn("OneDrive sync", "no synced library found - publish via Graph upload instead")


def smoke() -> None:
    section("End-to-end smoke test")
    if blocking:
        warn("skipped", "fix the failures above first"); return
    data = REPO / "examples/01-hello-dashboard/salgsdata.csv"
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "smoke.html"
        build = run_bounded([
            sys.executable, str(REPO / "tools/build_dashboard.py"),
            "--data", str(data), "--title", "Setup smoke test",
            "--dimension", "Produkt", "--measure", "Belop", "--time", "Maaned",
            "--filters", "Region", "--out", str(out),
        ])
        if build.returncode != 0:
            bad("build", (build.stderr or build.stdout).strip().splitlines()[-1:] or "failed"); return
        ok("build", "produced a dashboard")
        if not VERIFY_PY:
            warn("verify", "skipped - no Playwright to render with"); fix(VERIFY_FIX); return
        ver = run_bounded([*VERIFY_PY, str(REPO / "tools/verify_dashboard.py"), str(out)])
        if ver.returncode == 0:
            ok("verify", "it renders and is interactive")
        else:
            bad("verify", "built but failed verification")
            fix(f"{PY_CMD} tools/verify_dashboard.py <a built dashboard>   # see detail")


def _has_our_install(skills_dir: Path) -> bool:
    if not skills_dir.is_dir():
        return False
    skills_root = (REPO / "skills").resolve()
    for d in skills_dir.iterdir():
        if _is_ours(d):
            return True
        if d.is_symlink():
            try:
                if d.resolve().is_relative_to(skills_root):
                    return True
            except OSError:
                pass
    return False


def installed_tools(home: Path | None = None) -> list[str]:
    h = home or HOME
    return [k for k in TOOL_RELPATHS if _has_our_install(tool_dir(k, h))]


def detect_tools(home: Path | None = None) -> list[str]:
    h = home or HOME
    already = set(installed_tools(h))
    found: list[str] = []
    if (h / ".raiwork").exists() or "raiwork" in already:
        found.append("raiwork")
    if (h / ".claude").exists() or "claude" in already:
        found.append("claude")
    found.extend(d for d in ("cursor", "windsurf", "copilot", "gemini") if d in already)
    has_claude = "claude" in found
    need_agents = (
        "agents" in already
        or (h / ".codex").exists()
        or (any((h / rel).exists() for rel in (".vscode", ".config/opencode")) and not has_claude)
        or ((h / ".cursor").exists() and "cursor" not in already and not has_claude)
        or any((h / rel).exists() and tool not in already
               for rel, tool in ((".codeium", "windsurf"), (".copilot", "copilot"), (".gemini", "gemini")))
        or not found
    )
    if need_agents:
        found.append("agents")
    return list(dict.fromkeys(found))


def resolve_tools(requested: list[str], home: Path | None = None) -> list[str]:
    h = home or HOME
    out: list[str] = ["raiwork"] if (h / ".raiwork").exists() else []
    if not requested:
        out.extend(installed_tools(h))
    for name in requested:
        out.extend(detect_tools(h) if name == "auto" else [TOOL_ALIASES.get(name, name)])
    return list(dict.fromkeys(out))


WELCOME_VERBS = (
    ("tun-help", "orient, choose a shape, and see what it costs"),
    ("tun-new", "build a self-contained HTML artefact from CSV, Excel or JSON"),
    ("tun-data", "refresh the numbers in an existing artefact"),
    ("tun-verify", "open the file in a real browser and check the screenshot"),
    ("tun-publish", "share via SharePoint, OneDrive or Atlassian Artifacts"),
    ("tun-process", "draw a swimlane process diagram as one HTML file"),
    ("tun-review", "let readers flag a row and read their comments back"),
    ("tun-host", "decide between a portable file, a static host or a backend"),
    ("tun-powerbi-escape", "move a report off Power BI into a portable file"),
    ("tun-for-communicators", "turn figures or milestones into a brief, timeline or deck"),
    ("tun-feedback", "log feedback locally or prepare a GitHub issue"),
)


def print_welcome() -> None:
    print(f"{G}Tún skills are ready.{Z} Use these verbs from any folder:\n")
    for verb, desc in WELCOME_VERBS:
        print(f"  {verb:<23} {desc}")
    print('\n  Try asking your AI assistant:\n\n'
          '    "Use tun-new to build a dashboard from examples/01-hello-dashboard/salgsdata.csv\n'
          '     showing amounts by product and the trend over months, filterable by region."\n')


def main(argv: list[str] | None = None) -> int:
    global blocking, VERIFY_PY
    fixes.clear()
    blocking = 0
    VERIFY_PY = None
    _refresh_home()

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="check only, change nothing")
    ap.add_argument("--hooks", action="store_true", help="install the git pre-commit hook and exit")
    ap.add_argument("--link", action="store_true", help="symlink the skills instead of copying them")
    ap.add_argument("--tool", action="append", choices=TOOL_CHOICES, default=[],
                    help="install into the folder this tool reads (repeatable: auto, agents, claude, cursor, copilot, gemini, windsurf)")
    args = ap.parse_args(argv)

    print(f"{B}Tún setup + check{Z}  {D}({platform.system()}, {REPO}){Z}")
    if args.hooks:
        install_hooks(check_only=False)
        print()
        for f in dict.fromkeys(fixes):
            print(f"  - {f}")
        return 1 if blocking else 0

    fast_test = os.environ.get("TUN_FAST_SKILL_TEST") == "1"
    if not fast_test:
        check_tools()
        check_repo()
        install_hooks(args.check)

    tools = resolve_tools(args.tool, HOME)
    if not tools:
        section("Skills")
        warn("no AI tool chosen", "skills not installed")
        fix(f"Install the skills for your AI tool: {PY_CMD} setup.py --tool auto "
            "(or --tool claude, --tool agents, --tool cursor)")
    for tool in tools:
        install_skills(args.check, use_symlinks=args.link, skills_dir=tool_dir(tool, HOME))
    overlap = sorted(set(tools) & {"claude", "cursor", "windsurf", "copilot", "gemini"})
    if not args.check and (("agents" in tools and overlap) or {"claude", "cursor"} <= set(tools)):
        shown = ", ".join(_show(tool_dir(t, HOME)) for t in tools if t != "raiwork")
        print(f"  {D}note: tools that scan multiple skill folders (VS Code, Cursor, Windsurf, OpenCode)"
              f"\n        may list skills twice when both are populated ({shown}).{Z}")

    if not fast_test:
        check_mcp()
        check_onedrive()
        smoke()

    print("\n" + "-" * 60)
    if tools and not args.check and not blocking:
        print_welcome()
    elif not fixes:
        print(f"{G}Everything the Tún skills need is in place.{Z}\n")
    if fixes:
        print(f"{B}To fix:{Z}")
        for f in dict.fromkeys(fixes):
            print(f"  - {f}")
        print(f"\n{D}Detail: docs/05-toolchain.md{Z}\n")
    return 1 if blocking else 0


if __name__ == "__main__":
    sys.exit(main())
