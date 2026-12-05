#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""tree_scan.py — resolve git-tracked file scope and known debt for tree-wide gates."""
from __future__ import annotations

import importlib.util, multiprocessing as mp, os, pathlib, re, subprocess, threading

REPO, _CORE = pathlib.Path(__file__).resolve().parent.parent, None
_BLOB_RE = re.compile(r'data:image/[a-zA-Z0-9.+-]+;base64,[A-Za-z0-9+/=]{256,}|data-live="gzip:[A-Za-z0-9+/=]{256,}"')


class ScopeError(RuntimeError): pass  # noqa: E701
def clean_env() -> dict[str, str]: return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}  # noqa: E704
def tracked_html(repo: pathlib.Path = REPO) -> list[str]: return tracked_paths(repo, "*.html")  # noqa: E704
def placeholders_applies(rel: str) -> bool: return not rel.startswith("templates/") and not rel.endswith(".template.html")  # noqa: E704
def always(rel: str) -> bool: return True  # noqa: E704


CHECKS: dict[str, tuple[str, object, str]] = {
    "self-contained": ("check_self_contained", always, "no external refs"),
    "placeholders": ("check_no_leftover_placeholders", placeholders_applies, "no {{TOKEN}} left"),
    "stray-script": ("check_no_stray_script_text", always, "row 25"),
    "target-nav": ("check_no_target_driven_visibility", always, "row 24"),
    "pinned-header": ("check_no_scroll_persistent_positioning", always, "row 26"),
}
KNOWN_DEBT: dict[str, set[str]] = {name: set() for name in CHECKS}


def tracked_paths(repo: pathlib.Path = REPO, pattern: str | None = None) -> list[str]:
    cmd = ["git", "-C", str(repo), "ls-files", "-z", *(["--", pattern] if pattern else ())]
    try: proc = subprocess.run(cmd, capture_output=True, text=True, check=True, env=clean_env())  # noqa: E701
    except (OSError, subprocess.CalledProcessError) as exc: raise ScopeError(f"could not list tracked files via git: {exc}") from exc  # noqa: E701
    files = sorted(p for p in proc.stdout.split("\0") if p and (repo / p).exists())
    if not files: raise ScopeError(f"resolved zero tracked files{f' matching {pattern}' if pattern else ''} — the scope is broken, not clean")  # noqa: E701
    return files


def load_core():
    global _CORE
    if _CORE is None:
        path = REPO / "tools" / "verify_standalone_core.py"
        spec = importlib.util.spec_from_file_location("verify_standalone_core", path)
        if spec is None or spec.loader is None: raise ScopeError(f"could not load {path}")  # noqa: E701
        mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); _CORE = mod  # noqa: E702
    return _CORE


def _strip_blobs(html: str) -> str:
    if "base64," not in html and 'data-live="gzip:' not in html: return html  # noqa: E701
    return _BLOB_RE.sub(lambda m: 'data-live="gzip:"' if m.group(0).startswith("data-live") else "data:image/x;base64,", html)


def _scan_one(item: tuple[pathlib.Path, str]) -> tuple[str, list[str]]:
    repo, rel = item
    core, html = load_core(), _strip_blobs((repo / rel).read_text(encoding="utf-8", errors="replace"))
    return rel, [n for n, (attr, applies, _) in CHECKS.items() if applies(rel) and not getattr(core, attr)(html)[0]]


def scan(repo: pathlib.Path = REPO) -> tuple[list[str], dict[str, set[str]]]:
    load_core(); files = tracked_html(repo); items = [(repo, rel) for rel in files]  # noqa: E702
    if hasattr(os, "fork") and threading.active_count() == 1 and len(files) >= 16 and (os.cpu_count() or 1) > 1:
        with mp.get_context("fork").Pool(min(8, os.cpu_count() or 1)) as pool: results = pool.map(_scan_one, items)  # noqa: E701
    else:
        results = [_scan_one(it) for it in items]
    failing: dict[str, set[str]] = {name: set() for name in CHECKS}
    for rel, hits in results:
        for n in hits: failing[n].add(rel)  # noqa: E701
    return files, failing


def diff_against_debt(failing: dict[str, set[str]]) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    reg = {n: failing[n] - KNOWN_DEBT.get(n, set()) for n in failing}
    stale = {n: KNOWN_DEBT.get(n, set()) - failing[n] for n in failing}
    return {n: v for n, v in reg.items() if v}, {n: v for n, v in stale.items() if v}
