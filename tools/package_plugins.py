#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""package_plugins.py — deterministic, stdlib-only multi-marketplace plugin packager.

Validates all Tún plugin manifests, marketplace definitions, skill frontmatters, PNG icons,
and core/private tier boundaries, then builds reproducible release ZIPs + SHA256SUMS.txt:

  1. tun-raiwork-<version>.zip       (user skills + runtime toolkit + VERSION + cover.png)
  2. tun-dev-raiwork-<version>.zip   (contributor skills + cover.png)
  3. tun-claude-<version>.zip        (user skills + runtime toolkit + VERSION + .claude-plugin/)
  4. tun-openai-<version>.zip        (user skills + runtime toolkit + VERSION + plugin.json + .codex-plugin/)
  5. SHA256SUMS.txt                  (sorted SHA-256 checksums for all 4 ZIPs)

All 4 archives are staged to temporary files and audited via verify_zip() BEFORE any file is
promoted into --out-dir. Honours SOURCE_DATE_EPOCH (UTC, DOS ZIP range <= 2107) for
byte-for-byte reproducible ZIP archives across Windows, macOS, and Linux. Stdlib-only Python 3.9+.

Usage:
    python3 tools/package_plugins.py --check-only
    TZ=UTC SOURCE_DATE_EPOCH=1792836000 python3 tools/package_plugins.py --out-dir dist
    python3 tools/package_plugins.py --version 0.2.2 --json --out-dir dist

Exit codes:
    0  validation and (unless --check-only) packaging + ZIP audit passed
    2  validation, version check, SOURCE_DATE_EPOCH, --out-dir, or post-build ZIP audit failed
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import pathlib
import re
import sys
import zipfile
from typing import Any

TOOLS_DIR = pathlib.Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from skill_frontmatter import (  # noqa: E402
    discover_skill_dirs,
    is_skill_dir,
    parse_frontmatter,
)
from tun_core import die  # noqa: E402

REPO_ROOT = TOOLS_DIR.parent
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
MAX_SKILL_MD_BYTES = 20_000
AGENT_PLUGIN_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
RAIWORK_SCHEMA = "raicode.marketplace/v1"
# RAIWork derives the marketplace slug (plugin/<name>) from the root manifest.json "name".
# The live listing is plugin/tun, so any other user name would create a duplicate listing.
RAIWORK_USER_PLUGIN_NAME = "tun"
RAIWORK_DEV_PLUGIN_NAME = "tun-dev"

# DOS ZIP timestamps represent years 1980..2107 (2107-12-31 23:59:59 UTC == 4354819199).
_DOS_EPOCH = (1980, 1, 1, 0, 0, 0)
MAX_ZIP_EPOCH = 4_354_819_199

USER_ROOT_FILES = (
    "LICENSE",
    "COPYING.ARTEFACT-EXCEPTION",
    "README.md",
    "START-HERE.md",
    "INSTALL.md",
    "llms.txt",
)
DEV_ROOT_FILES = (
    "LICENSE",
    "README.md",
)

# Maintainer-only repo gates and baseline files that depend on a full git checkout
# (tests/, examples/, docs/) and do not belong inside end-user plugin bundles.
# Keeps tree_scan.py, artifact_upload.py, skill_frontmatter.py, and all runtime builders/verifiers.
EXCLUDED_TOOL_FILES = frozenset({
    "package_plugins.py",
    "core_generic_baseline.json",
    "check_core_is_generic.py",
    "check_export_clean.py",
    "check_no_real_data.py",
    "check_all.py",
    "check_tree.py",
    "check_showcase_fresh.py",
    "release_check.py",
    "scan_history.py",
    "gen_nocode_shells.py",
    "verify_documented.py",
    "ai_recipe.py",
})
EXCLUDED_TOOL_DIRS = frozenset({
    "hooks",
    "__pycache__",
})
PROTECTED_SOURCE_DIRS = ("skills", "tools", "templates", "plugin", "plugins")

FORBIDDEN_SEGMENTS = frozenset({
    "plugins",
    "work",
    ".git",
    "__pycache__",
    "dist",
})
FORBIDDEN_BASENAMES = frozenset({
    ".DS_Store",
    "Thumbs.db",
})
STRAY_FORBIDDEN_SUFFIXES = (
    ".verify.png",
    ".verify-core.png",
    ".firefox.png",
    ".webkit.png",
    ".shell-bottom.png",
    ".interaction-check.png",
    ".xlsx",
    ".xlsm",
    ".zip",
    ".tmp",
)
FORBIDDEN_SUFFIXES = (".pyc", ".pyo") + STRAY_FORBIDDEN_SUFFIXES

SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:[-+][A-Za-z0-9.-]+)?$")
WIN_DRIVE_RE = re.compile(r"^[A-Za-z]:")

# Mirror of the RAIWork gateway's strict manifest schema (raicode.marketplace/v1): the gateway
# decodes manifest.json with unknown fields refused, so a field it does not list fails the upload.
RAIWORK_TOP_FIELDS = (
    "schema", "name", "version", "title", "description", "license", "tags",
    "min_raiwork", "min_raicode", "homepage", "platforms", "icon", "contents",
)
RAIWORK_CONTENTS_FIELDS = (
    "event_sources", "skills", "mcp_servers", "scripts", "hooks", "automations",
)
RAIWORK_UNSUPPORTED_COMPONENTS = ("event_sources", "mcp_servers", "hooks", "automations")
RAIWORK_SKILL_FIELDS = ("name", "path")
RAIWORK_SCRIPT_FIELDS = ("name", "runtime", "entry", "description")
RAIWORK_RUNTIMES = ("bun", "uv", "pwsh", "bash")
RAIWORK_PLATFORMS = ("darwin", "linux", "win32")
RAIWORK_SCRIPTS_PREFIX = "scripts/"
RAIWORK_MAX_NAME_BYTES = 64
RAIWORK_MAX_TITLE_BYTES = 120
RAIWORK_MAX_DESCRIPTION_BYTES = 500
RAIWORK_MAX_TAGS = 20
RAIWORK_MAX_TAG_BYTES = 40
RAIWORK_NAME_RE = re.compile(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?")
_GO_SEMVER_IDENT = r"[0-9A-Za-z-]+"
_GO_SEMVER_PRERELEASE = r"(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
_GO_SEMVER_RE = re.compile(
    r"v?(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)"
    rf"(?:\.(?:0|[1-9][0-9]*)(?:-{_GO_SEMVER_PRERELEASE}(?:\.{_GO_SEMVER_PRERELEASE})*)?"
    rf"(?:\+{_GO_SEMVER_IDENT}(?:\.{_GO_SEMVER_IDENT})*)?)?)?"
)


# ---------------------------------------------------------------------------
# Strict JSON, path, URL, and SOURCE_DATE_EPOCH helpers
# ---------------------------------------------------------------------------

class _DuplicateJsonKey(ValueError):
    """Raised when a JSON object repeats a key."""


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    keys = [k for k, _ in pairs]
    dups = sorted({k for k in keys if keys.count(k) > 1})
    if dups:
        raise _DuplicateJsonKey(f"duplicate JSON key(s): {', '.join(dups)}")
    return dict(pairs)


def _no_json_constants(name: str) -> Any:
    raise ValueError(f"disallowed JSON constant: {name}")


def _loads_strict_json(text: str) -> Any:
    return json.loads(
        text,
        object_pairs_hook=_no_duplicate_keys,
        parse_constant=_no_json_constants,
    )


def _is_within(child: pathlib.Path, parent: pathlib.Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _has_symlink_component(path: pathlib.Path, root: pathlib.Path) -> bool:
    """Return True if path or any ancestor below root is a symlink (works for dangling links)."""
    cur = path
    root_norm = pathlib.Path(os.path.normpath(str(root)))
    while True:
        if cur.is_symlink():
            return True
        if pathlib.Path(os.path.normpath(str(cur))) == root_norm:
            return False
        parent = cur.parent
        if parent == cur:
            return False
        cur = parent


def _parse_source_date_epoch() -> int | None:
    """Read and validate SOURCE_DATE_EPOCH (whole seconds <= DOS ZIP year 2107)."""
    raw = os.environ.get("SOURCE_DATE_EPOCH", "").strip()
    if not raw:
        return None
    if not (raw.isascii() and raw.isdigit()):
        die(
            f"SOURCE_DATE_EPOCH must be a non-negative integer of seconds since 1970, got {raw!r}",
            code=2,
        )
    try:
        val = int(raw)
    except ValueError as exc:
        die(f"invalid SOURCE_DATE_EPOCH {raw!r}: {exc}", code=2)
    if val > MAX_ZIP_EPOCH:
        die(
            f"SOURCE_DATE_EPOCH {val} exceeds DOS ZIP maximum year 2107 ({MAX_ZIP_EPOCH})",
            code=2,
        )
    try:
        dt.datetime.fromtimestamp(val, tz=dt.timezone.utc)
    except (OverflowError, OSError, ValueError) as exc:
        die(f"SOURCE_DATE_EPOCH {val} is out of representable UTC range: {exc}", code=2)
    return val


def _validate_out_dir(out_dir: pathlib.Path, root: pathlib.Path) -> pathlib.Path:
    """Refuse hazardous --out-dir targets (regular file, symlink, or inside source trees)."""
    if out_dir.is_symlink():
        die(f"--out-dir {out_dir} must not be a symlink", code=2)
    if out_dir.exists() and not out_dir.is_dir():
        die(f"--out-dir {out_dir} exists and is not a directory", code=2)

    out_resolved = out_dir.resolve()
    root_resolved = root.resolve()
    for protected_name in PROTECTED_SOURCE_DIRS:
        protected = (root_resolved / protected_name).resolve()
        if out_resolved == protected or _is_within(out_resolved, protected):
            die(
                f"--out-dir {out_dir} must not point inside repository source directory '{protected_name}/'",
                code=2,
            )
    return out_resolved


def _read_pyproject_version(path: pathlib.Path, root: pathlib.Path) -> tuple[str | None, str | None]:
    """Read [project].version from pyproject.toml using stdlib only (Python 3.9+)."""
    if _has_symlink_component(path, root):
        return None, "pyproject.toml: symlink is not allowed"
    if not path.is_file():
        return None, "pyproject.toml: file is missing"
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        return None, f"pyproject.toml: unreadable UTF-8 ({exc})"
    in_project = False
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("["):
            in_project = line == "[project]"
            continue
        if in_project:
            m = re.match(r'^version\s*=\s*(["\'])([^"\']+)\1(?:\s*(?:#.*))?$', line)
            if m:
                return m.group(2).strip(), None
    return None, "pyproject.toml: missing [project].version"


def _read_json_dict(
    path: pathlib.Path,
    label: str,
    root: pathlib.Path,
    errors: list[str],
) -> dict[str, Any] | None:
    if _has_symlink_component(path, root):
        errors.append(f"{label}: symlink is not allowed")
        return None
    if not path.is_file():
        errors.append(f"{label}: missing file ({path.name})")
        return None
    try:
        text = path.read_text(encoding="utf-8")
        data = _loads_strict_json(text)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        errors.append(f"{label}: invalid JSON ({exc})")
        return None
    if not isinstance(data, dict):
        errors.append(f"{label}: expected a JSON object at top level")
        return None
    return data


def _record_version(
    versions: dict[str, str],
    errors: list[str],
    label: str,
    raw: Any,
) -> None:
    if not isinstance(raw, str) or not raw.strip():
        errors.append(f"{label}: missing or empty version")
        return
    ver = raw.strip()
    if not SEMVER_RE.fullmatch(ver):
        errors.append(f"{label}: version {ver!r} is not valid semver (expected X.Y.Z)")
        return
    versions[label] = ver


def _check_https_url(raw: Any, label: str, errors: list[str]) -> None:
    if not isinstance(raw, str) or not raw.strip():
        errors.append(f"{label}: missing or empty URL")
        return
    val = raw.strip()
    if not val.startswith("https://") or len(val) <= len("https://") or any(ch.isspace() for ch in val):
        errors.append(f"{label}: URL {val!r} must be a valid https:// URL")


def _check_rel_dot_path(
    raw: Any,
    label: str,
    root: pathlib.Path,
    errors: list[str],
    *,
    base: pathlib.Path | None = None,
) -> pathlib.Path | None:
    """Require a relative './' POSIX path with no '..' that resolves inside root."""
    if not isinstance(raw, str) or not raw.strip():
        errors.append(f"{label}: missing relative path")
        return None
    if "\\" in raw:
        errors.append(f"{label}: path {raw!r} must use POSIX '/' separators")
        return None
    if not raw.startswith("./"):
        errors.append(f"{label}: path {raw!r} must be a relative './' path")
        return None
    parts = [p for p in raw.split("/") if p]
    if ".." in parts:
        errors.append(f"{label}: path {raw!r} must not contain '..'")
        return None
    anchor = base if base is not None else root
    joined = anchor / raw
    if _has_symlink_component(joined, root):
        errors.append(f"{label}: path {raw!r} traverses a symlink")
        return None
    target = joined.resolve()
    if not _is_within(target, root):
        errors.append(f"{label}: path {raw!r} escapes repository root")
        return None
    if not target.exists():
        errors.append(f"{label}: path {raw!r} does not exist")
        return None
    return target


def _check_png_icon(
    manifest_path: pathlib.Path,
    icon_value: Any,
    label: str,
    root: pathlib.Path,
    errors: list[str],
) -> pathlib.Path | None:
    if not isinstance(icon_value, str) or not icon_value.strip():
        errors.append(f"{label}: missing 'icon' field")
        return None
    if "\\" in icon_value or icon_value.startswith("/") or WIN_DRIVE_RE.match(icon_value):
        errors.append(f"{label}: icon {icon_value!r} must be a relative POSIX path")
        return None
    normalised = pathlib.Path(os.path.normpath(str(manifest_path.parent / icon_value)))
    if _has_symlink_component(normalised, root):
        errors.append(f"{label}: icon {icon_value!r} is a symlink (not allowed)")
        return None
    resolved = normalised.resolve()
    if not _is_within(resolved, root):
        errors.append(f"{label}: icon {icon_value!r} escapes repository root")
        return None
    if not resolved.is_file():
        errors.append(f"{label}: icon {icon_value!r} not found at {resolved.relative_to(root.resolve()).as_posix()}")
        return None
    try:
        header = resolved.read_bytes()[: len(PNG_MAGIC)]
    except OSError as exc:
        errors.append(f"{label}: unable to read icon {icon_value!r}: {exc}")
        return None
    if header != PNG_MAGIC:
        errors.append(f"{label}: icon {icon_value!r} is not a valid PNG (bad magic bytes)")
        return None
    return resolved


def _is_stray_file(name: str) -> bool:
    low = name.lower()
    return name.startswith(".installed-by-") or low.endswith(STRAY_FORBIDDEN_SUFFIXES)


def _scan_tree_safety(
    base: pathlib.Path,
    root: pathlib.Path,
    errors: list[str],
    *,
    skip_dirs: frozenset[str] = frozenset(),
    check_stray: bool = True,
) -> list[pathlib.Path]:
    """Walk base without following symlinks; report symlinks, root escapes, and stray files."""
    files: list[pathlib.Path] = []
    if base.is_symlink():
        errors.append(f"{base.relative_to(root).as_posix()}: symlink is not allowed")
        return files
    if not base.is_dir():
        return files

    def _walk(cur: pathlib.Path) -> None:
        try:
            children = sorted(cur.iterdir(), key=lambda p: p.name)
        except OSError as exc:
            errors.append(f"{cur.relative_to(root).as_posix()}: unreadable directory ({exc})")
            return
        for entry in children:
            rel = entry.relative_to(root).as_posix()
            if entry.is_symlink():
                errors.append(f"{rel}: symlink is not allowed in packaged source tree")
                continue
            if not _is_within(entry, root):
                errors.append(f"{rel}: path resolves outside repository root")
                continue
            if entry.is_dir():
                if entry.name in skip_dirs:
                    continue
                if check_stray and entry.name.startswith(".installed-by-"):
                    errors.append(f"{rel}: stray install marker directory is not allowed")
                    continue
                _walk(entry)
            elif entry.is_file():
                if check_stray and _is_stray_file(entry.name):
                    errors.append(f"{rel}: stray/forbidden file is not allowed in packaged source tree")
                    continue
                files.append(entry)

    _walk(base)
    return files


def _utf8_len(text: str) -> int:
    return len(text.encode("utf-8", errors="surrogatepass"))


def _is_blank(value: Any) -> bool:
    return not isinstance(value, str) or not value.strip()


def _check_exact_keys(
    obj: dict[str, Any],
    allowed: tuple[str, ...],
    where: str,
    errors: list[str],
) -> None:
    """Refuse unknown keys, wrong-case spellings, and keys that collide under case folding."""
    by_fold = {name.casefold(): name for name in allowed}
    seen_fold: dict[str, str] = {}
    for key in obj:
        folded = key.casefold()
        if folded in seen_fold:
            errors.append(f"{where}: key {key!r} repeats key {seen_fold[folded]!r} with a different letter case")
        seen_fold[folded] = key
        if key in allowed:
            continue
        if folded in by_fold:
            errors.append(f"{where}: key {key!r} must be written exactly as {by_fold[folded]!r}")
        else:
            errors.append(f"{where}: unknown field {key!r} (the RAIWork gateway rejects unknown fields)")


def _is_go_semver(value: str) -> bool:
    return _GO_SEMVER_RE.fullmatch(value) is not None


def _check_icon_shape(icon: Any, where: str, errors: list[str]) -> None:
    if not isinstance(icon, str):
        errors.append(f"{where}: must be a string")
        return
    norm = icon.replace("\\", "/")
    if norm.startswith("/") or WIN_DRIVE_RE.match(icon):
        errors.append(f"{where}: {icon!r} must be a relative path inside the bundle")
    elif ".." in norm.split("/"):
        errors.append(f"{where}: {icon!r} must not contain '..' path segments")


def _check_script_entry(entry: Any, where: str, errors: list[str]) -> None:
    if _is_blank(entry):
        errors.append(f"{where}.entry: required")
        return
    parts = entry.split("/")
    if (
        "\\" in entry
        or entry.startswith("/")
        or WIN_DRIVE_RE.match(entry)
        or any(part in ("", ".", "..") for part in parts)
    ):
        errors.append(f"{where}.entry: unsafe path {entry!r}")
    elif not entry.startswith(RAIWORK_SCRIPTS_PREFIX):
        errors.append(
            f"{where}.entry: {entry!r} must be under {RAIWORK_SCRIPTS_PREFIX!r} "
            f"(the client keeps only {RAIWORK_SCRIPTS_PREFIX} paths as standalone scripts)"
        )


def _check_script_entries(
    scripts: Any,
    platforms: Any,
    label: str,
    errors: list[str],
) -> None:
    where_list = f"{label}.contents.scripts"
    seen: set[str] = set()
    win32 = isinstance(platforms, list) and "win32" in platforms
    for idx, item in enumerate(scripts):
        where = f"{where_list}[{idx}]"
        if not isinstance(item, dict):
            errors.append(f"{where}: expected object")
            continue
        _check_exact_keys(item, RAIWORK_SCRIPT_FIELDS, where, errors)
        name = item.get("name")
        if _is_blank(name):
            errors.append(f"{where}.name: required")
        elif not RAIWORK_NAME_RE.fullmatch(name):
            errors.append(f"{where}.name: {name!r} must be lowercase alphanumeric with hyphens")
        elif name in seen:
            errors.append(f"{where}.name: duplicate script name {name!r}")
        else:
            seen.add(name)
        _check_script_entry(item.get("entry"), where, errors)
        runtime = item.get("runtime")
        if _is_blank(runtime):
            errors.append(f"{where}.runtime: required")
        elif runtime not in RAIWORK_RUNTIMES:
            errors.append(f"{where}.runtime: {runtime!r} must be one of {', '.join(RAIWORK_RUNTIMES)}")
        elif runtime == "bash" and win32:
            errors.append(f"{where}.runtime: runtime 'bash' is incompatible with platform 'win32'")
        if "description" in item and not isinstance(item["description"], str):
            errors.append(f"{where}.description: must be a string")


def validate_raiwork_manifest(manifest: Any, label: str) -> list[str]:
    """Check a RAIWork manifest.json against the gateway's strict schema, for a static plugin.

    Pure schema: no file system, no expected names. Source preflight and both RAIWork ZIP
    audits call this one function, so a manifest the gateway would refuse cannot pass either.
    """
    errors: list[str] = []
    if not isinstance(manifest, dict):
        return [f"{label}: expected a JSON object at top level"]
    _check_exact_keys(manifest, RAIWORK_TOP_FIELDS, label, errors)

    if manifest.get("schema") != RAIWORK_SCHEMA:
        errors.append(f"{label}: 'schema' must be {RAIWORK_SCHEMA!r}, got {manifest.get('schema')!r}")

    name = manifest.get("name")
    if _is_blank(name):
        errors.append(f"{label}: missing or empty 'name'")
    elif not 2 <= _utf8_len(name) <= RAIWORK_MAX_NAME_BYTES or not RAIWORK_NAME_RE.fullmatch(name):
        errors.append(
            f"{label}: 'name' {name!r} must be 2 to {RAIWORK_MAX_NAME_BYTES} characters, "
            "lowercase alphanumeric with hyphens"
        )

    for field, cap in (("title", RAIWORK_MAX_TITLE_BYTES), ("description", RAIWORK_MAX_DESCRIPTION_BYTES)):
        value = manifest.get(field)
        if _is_blank(value):
            errors.append(f"{label}: missing or empty '{field}'")
        elif _utf8_len(value) > cap:
            errors.append(f"{label}: '{field}' is {_utf8_len(value)} UTF-8 bytes, the gateway allows {cap}")

    if _is_blank(manifest.get("license")):
        errors.append(f"{label}: missing or empty 'license'")

    version = manifest.get("version")
    if _is_blank(version):
        errors.append(f"{label}: missing or empty 'version'")
    elif not _is_go_semver(version):
        errors.append(f"{label}: 'version' {version!r} must be semver (expected X.Y.Z)")

    for field in ("min_raiwork", "min_raicode"):
        if field not in manifest:
            continue
        value = manifest[field]
        if not isinstance(value, str):
            errors.append(f"{label}: '{field}' must be a string")
        elif value and not _is_go_semver(value):
            errors.append(f"{label}: '{field}' {value!r} must be semver when present")

    if "homepage" in manifest and not isinstance(manifest["homepage"], str):
        errors.append(f"{label}: 'homepage' must be a string")

    platforms = manifest.get("platforms")
    if "platforms" in manifest:
        if not isinstance(platforms, list):
            errors.append(f"{label}: 'platforms' must be a list")
        else:
            for idx, plat in enumerate(platforms):
                if plat not in RAIWORK_PLATFORMS:
                    errors.append(
                        f"{label}.platforms[{idx}]: {plat!r} must be one of {', '.join(RAIWORK_PLATFORMS)}"
                    )

    if "tags" in manifest:
        tags = manifest["tags"]
        if not isinstance(tags, list):
            errors.append(f"{label}: 'tags' must be a list")
        else:
            if len(tags) > RAIWORK_MAX_TAGS:
                errors.append(f"{label}: 'tags' has {len(tags)} entries, the gateway allows {RAIWORK_MAX_TAGS}")
            for idx, tag in enumerate(tags):
                where = f"{label}.tags[{idx}]"
                if not isinstance(tag, str) or not tag.strip():
                    errors.append(f"{where}: must be a non-empty string")
                elif tag != tag.strip():
                    errors.append(f"{where}: must not have leading or trailing whitespace")
                elif _utf8_len(tag) > RAIWORK_MAX_TAG_BYTES:
                    errors.append(f"{where}: is {_utf8_len(tag)} UTF-8 bytes, the gateway allows {RAIWORK_MAX_TAG_BYTES}")

    if "icon" in manifest:
        _check_icon_shape(manifest["icon"], f"{label}.icon", errors)

    contents = manifest.get("contents")
    if not isinstance(contents, dict):
        errors.append(f"{label}: missing 'contents' object")
        return errors
    _check_exact_keys(contents, RAIWORK_CONTENTS_FIELDS, f"{label}.contents", errors)
    for key in RAIWORK_CONTENTS_FIELDS:
        if key in contents and not isinstance(contents[key], list):
            errors.append(f"{label}.contents.{key}: must be a list")
    for key in RAIWORK_UNSUPPORTED_COMPONENTS:
        value = contents.get(key)
        if isinstance(value, list) and value:
            errors.append(f"{label}.contents.{key}: a static plugin must not declare {key}")

    skills = contents.get("skills")
    if "skills" not in contents:
        errors.append(f"{label}.contents.skills: a static plugin must declare its skills")
    if isinstance(skills, list):
        if not skills:
            errors.append(f"{label}.contents.skills: a static plugin must declare at least one skill")
        seen: set[str] = set()
        for idx, item in enumerate(skills):
            where = f"{label}.contents.skills[{idx}]"
            if not isinstance(item, dict):
                errors.append(f"{where}: expected object")
                continue
            _check_exact_keys(item, RAIWORK_SKILL_FIELDS, where, errors)
            sname, spath = item.get("name"), item.get("path")
            if _is_blank(sname):
                errors.append(f"{where}.name: required")
            elif not RAIWORK_NAME_RE.fullmatch(sname):
                errors.append(f"{where}.name: {sname!r} must be lowercase alphanumeric with hyphens")
            elif sname in seen:
                errors.append(f"{where}.name: duplicate skill name {sname!r}")
            else:
                seen.add(sname)
            if _is_blank(spath):
                errors.append(f"{where}.path: required")

    scripts = contents.get("scripts")
    if isinstance(scripts, list):
        _check_script_entries(scripts, platforms, label, errors)
    return errors


def declared_script_entries(manifest: dict[str, Any]) -> list[str]:
    contents = manifest.get("contents")
    scripts = contents.get("scripts") if isinstance(contents, dict) else None
    if not isinstance(scripts, list):
        return []
    return [
        item["entry"] for item in scripts
        if isinstance(item, dict) and isinstance(item.get("entry"), str)
    ]


def check_archive_scripts(
    manifest: dict[str, Any],
    members: set[str],
    label: str,
    errors: list[str],
) -> None:
    """Every declared script is in the archive, and no scripts/ file goes undeclared."""
    declared = set(declared_script_entries(manifest))
    for entry in sorted(declared - members):
        errors.append(f"{label}: manifest script missing from archive: {entry}")
    for member in sorted(members):
        if member.endswith("/"):
            continue
        in_scripts = member.casefold().startswith(RAIWORK_SCRIPTS_PREFIX) or member.casefold() == "scripts"
        if in_scripts and member not in declared:
            errors.append(f"{label}: undeclared script file in archive: {member!r}")


def _check_raiwork_manifest(
    manifest_path: pathlib.Path,
    manifest: dict[str, Any],
    *,
    label: str,
    expected_name: str,
    expected_skills: list[str],
    expected_prefix: str,
    forbidden_prefix: str,
    root: pathlib.Path,
    errors: list[str],
    icon_anchor: pathlib.Path | None = None,
) -> pathlib.Path | None:
    """Check one source RAIWork manifest.

    The manifest is uploaded as written, so it must pass the gateway schema as it stands.
    icon_anchor is the file whose directory the icon resolves against; it defaults to manifest_path.
    The dev manifest sits one level below the shared plugin/cover.png but ships it at the ZIP root,
    so it names the icon 'cover.png' and anchors to plugin/manifest.json.
    """
    errors.extend(validate_raiwork_manifest(manifest, label))
    if manifest.get("name") != expected_name:
        errors.append(
            f"{label}: 'name' must be {expected_name!r} (RAIWork derives the marketplace slug "
            f"plugin/{expected_name} from it), got {manifest.get('name')!r}"
        )
    _check_https_url(manifest.get("homepage"), f"{label}.homepage", errors)

    icon_path = _check_png_icon(
        manifest_path if icon_anchor is None else icon_anchor, manifest.get("icon"), f"{label}.icon", root, errors
    )

    contents = manifest.get("contents")
    if not isinstance(contents, dict):
        return icon_path

    skills_list = contents.get("skills")
    if isinstance(skills_list, list):
        seen_names: set[str] = set()
        for item in skills_list:
            if not isinstance(item, dict):
                continue
            sname = item.get("name")
            spath = item.get("path")
            if _is_blank(sname) or _is_blank(spath):
                continue
            seen_names.add(sname)

            if "\\" in spath or spath.startswith("/") or ".." in spath.split("/") or WIN_DRIVE_RE.match(spath):
                errors.append(f"{label}: skill {sname!r} has unsafe path {spath!r}")
                continue
            if spath.startswith(forbidden_prefix):
                errors.append(f"{label}: forbidden skill path {spath!r} (tier leakage)")
                continue
            want_path = f"{expected_prefix}{sname}"
            if spath != want_path:
                errors.append(f"{label}: skill {sname!r} path is {spath!r}, expected {want_path!r}")
            skill_md = root / spath / "SKILL.md"
            if _has_symlink_component(skill_md, root) or not _is_within(skill_md, root) or not skill_md.is_file():
                errors.append(f"{label}: declared skill {sname!r} missing {spath}/SKILL.md")

        missing_from_manifest = sorted(set(expected_skills) - seen_names)
        extra_in_manifest = sorted(seen_names - set(expected_skills))
        if missing_from_manifest:
            errors.append(f"{label}: missing skill(s) from manifest: {', '.join(missing_from_manifest)}")
        if extra_in_manifest:
            errors.append(f"{label}: unexpected skill(s) in manifest: {', '.join(extra_in_manifest)}")

    for entry in declared_script_entries(manifest):
        resolved = root / entry
        if _has_symlink_component(resolved, root) or not _is_within(resolved, root) or not resolved.is_file():
            errors.append(f"{label}: declared script not found: {entry}")

    return icon_path


def _check_claude_skills_field(
    manifest: dict[str, Any],
    label: str,
    base_dir: pathlib.Path,
    root: pathlib.Path,
    errors: list[str],
) -> None:
    if "skills" not in manifest:
        return
    raw_skills = manifest["skills"]
    if isinstance(raw_skills, str):
        items: list[Any] = [raw_skills]
    elif isinstance(raw_skills, list) and raw_skills:
        items = raw_skills
    else:
        errors.append(f"{label}: 'skills' must be a relative './' string or non-empty list of './' strings")
        return
    for idx, entry in enumerate(items):
        target = _check_rel_dot_path(entry, f"{label}.skills[{idx}]", root, errors, base=base_dir)
        if target is not None and not target.is_dir():
            errors.append(f"{label}.skills[{idx}]: path {entry!r} must resolve to a directory")


def _discover_private_plugins(root: pathlib.Path, errors: list[str]) -> list[str]:
    """Scan plugins/*/manifest.json and return sorted IDs of private: true plugins."""
    plugins_dir = root / "plugins"
    if plugins_dir.is_symlink() or not plugins_dir.is_dir():
        return []
    private_ids: list[str] = []
    for child in sorted(plugins_dir.iterdir(), key=lambda p: p.name):
        if child.is_symlink() or not child.is_dir():
            continue
        manifest_path = child / "manifest.json"
        if not manifest_path.exists() and not manifest_path.is_symlink():
            continue
        rel = manifest_path.relative_to(root).as_posix()
        data = _read_json_dict(manifest_path, rel, root, errors)
        if data is None:
            continue
        if data.get("private") is True:
            private_ids.append(child.name)
            pid = data.get("id")
            if isinstance(pid, str) and pid.strip():
                private_ids.append(pid.strip())
    return sorted(set(private_ids))


# ---------------------------------------------------------------------------
# Strict pre-flight repository validation
# ---------------------------------------------------------------------------

def inspect_repo(root: pathlib.Path, expected_version: str | None = None) -> dict[str, Any]:
    """Run all pre-flight checks on root and return a structured report."""
    root = root.resolve()
    errors: list[str] = []
    versions: dict[str, str] = {}

    # 1. Walk source subtrees safely (no symlinks, no stray verify/xlsx/zip/tmp files).
    skills_dir = root / "skills"
    user_skills: list[str] = []
    dev_skills: list[str] = []
    checked_mds = 0

    if skills_dir.is_symlink():
        errors.append("skills/: symlink is not allowed")
    elif not skills_dir.is_dir():
        errors.append("skills/: directory is missing")
    else:
        skill_files = _scan_tree_safety(skills_dir, root, errors, skip_dirs=frozenset({"__pycache__"}))
        for file_path in skill_files:
            if file_path.suffix.lower() == ".md":
                checked_mds += 1
                size = file_path.stat().st_size
                rel = file_path.relative_to(root).as_posix()
                if size >= MAX_SKILL_MD_BYTES:
                    errors.append(f"{rel}: size is {size} bytes, must be < {MAX_SKILL_MD_BYTES} bytes")
                elif size >= MAX_SKILL_MD_BYTES - 2_500:
                    print(f"warning: {rel} is {size:,} bytes ({MAX_SKILL_MD_BYTES - size:,} B headroom under {MAX_SKILL_MD_BYTES:,} B Copilot cap)", file=sys.stderr)

        user_dirs, dev_dirs = discover_skill_dirs(root)
        user_dir_set = {d for d in user_dirs if is_skill_dir(d) and not _has_symlink_component(d, root)}
        dev_dir_set = {d for d in dev_dirs if is_skill_dir(d) and not _has_symlink_component(d, root)}

        for d in sorted(user_dir_set):
            if not d.name.startswith("tun-"):
                errors.append(f"skills/{d.name}/SKILL.md: user skill folder must start with 'tun-'")
            else:
                user_skills.append(d.name)
        for d in sorted(dev_dir_set):
            dev_skills.append(d.name)

        valid_skill_mds = {d / "SKILL.md" for d in user_dir_set | dev_dir_set}
        for file_path in skill_files:
            if file_path.name == "SKILL.md" and file_path not in valid_skill_mds:
                rel = file_path.relative_to(root).as_posix()
                errors.append(f"{rel}: unexpected SKILL.md location outside skills/tun-*/ or skills/dev/*/")

        for skill_dir in sorted(user_dir_set | dev_dir_set):
            skill_md = skill_dir / "SKILL.md"
            if _has_symlink_component(skill_md, root):
                continue
            rel = skill_md.relative_to(root).as_posix()
            try:
                text = skill_md.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError) as exc:
                errors.append(f"{rel}: unreadable UTF-8 ({exc})")
                continue
            _, metadata, fm_errs = parse_frontmatter(text, skill_dir.name)
            for err in fm_errs:
                errors.append(f"{rel}: {err}")
            _record_version(versions, errors, f"{rel}:metadata.version", metadata.get("version"))

        user_skills.sort()
        dev_skills.sort()
        if not user_skills:
            errors.append("skills/: no user tun-* skills discovered")
        if not dev_skills:
            errors.append("skills/dev/: no contributor skills discovered")

    # Safety-walk tools/ and templates/ as well (reject symlinks & stray files).
    if (root / "tools").is_symlink() or not (root / "tools").is_dir():
        errors.append("tools/: missing directory or symlink")
    else:
        _scan_tree_safety(root / "tools", root, errors, skip_dirs=EXCLUDED_TOOL_DIRS)
    if (root / "templates").is_symlink() or not (root / "templates").is_dir():
        errors.append("templates/: missing directory or symlink")
    else:
        _scan_tree_safety(root / "templates", root, errors, skip_dirs=frozenset({"__pycache__"}))

    # 2. Read pyproject.toml and all plugin/marketplace manifests (strict JSON).
    py_ver, py_err = _read_pyproject_version(root / "pyproject.toml", root)
    if py_err:
        errors.append(py_err)
    else:
        _record_version(versions, errors, "pyproject.toml", py_ver)

    raiwork_path = root / "plugin" / "manifest.json"
    raiwork_dev_path = root / "plugin" / "dev" / "manifest.json"
    claude_path = root / ".claude-plugin" / "plugin.json"
    claude_dev_path = root / "skills" / "dev" / ".claude-plugin" / "plugin.json"
    claude_mkt_path = root / ".claude-plugin" / "marketplace.json"
    codex_path = root / ".codex-plugin" / "plugin.json"
    codex_dev_path = root / "skills" / "dev" / ".codex-plugin" / "plugin.json"
    openai_mkt_path = root / ".agents" / "plugins" / "marketplace.json"

    raiwork_m = _read_json_dict(raiwork_path, "plugin/manifest.json", root, errors)
    raiwork_dev_m = _read_json_dict(raiwork_dev_path, "plugin/dev/manifest.json", root, errors)
    claude_m = _read_json_dict(claude_path, ".claude-plugin/plugin.json", root, errors)
    claude_dev_m = _read_json_dict(claude_dev_path, "skills/dev/.claude-plugin/plugin.json", root, errors)
    claude_mkt = _read_json_dict(claude_mkt_path, ".claude-plugin/marketplace.json", root, errors)
    codex_m = _read_json_dict(codex_path, ".codex-plugin/plugin.json", root, errors)
    codex_dev_m = _read_json_dict(codex_dev_path, "skills/dev/.codex-plugin/plugin.json", root, errors)
    openai_mkt = _read_json_dict(openai_mkt_path, ".agents/plugins/marketplace.json", root, errors)

    for label, manifest in (
        ("plugin/manifest.json", raiwork_m),
        ("plugin/dev/manifest.json", raiwork_dev_m),
        (".claude-plugin/plugin.json", claude_m),
        ("skills/dev/.claude-plugin/plugin.json", claude_dev_m),
        (".codex-plugin/plugin.json", codex_m),
        ("skills/dev/.codex-plugin/plugin.json", codex_dev_m),
    ):
        if manifest is not None:
            _record_version(versions, errors, label, manifest.get("version"))

    # 3. Validate RAIWork user & dev manifests, exact skill lists, scripts, and PNG icons.
    if raiwork_m is not None:
        _check_raiwork_manifest(
            raiwork_path,
            raiwork_m,
            label="plugin/manifest.json",
            expected_name=RAIWORK_USER_PLUGIN_NAME,
            expected_skills=user_skills,
            expected_prefix="skills/",
            forbidden_prefix="skills/dev/",
            root=root,
            errors=errors,
        )
    if raiwork_dev_m is not None:
        _check_raiwork_manifest(
            raiwork_dev_path,
            raiwork_dev_m,
            label="plugin/dev/manifest.json",
            expected_name=RAIWORK_DEV_PLUGIN_NAME,
            expected_skills=dev_skills,
            expected_prefix="skills/dev/",
            forbidden_prefix="skills/tun-",
            root=root,
            errors=errors,
            icon_anchor=raiwork_path,
        )

    # 4. Validate Claude manifests and marketplace.
    for label, manifest, base_dir in (
        (".claude-plugin/plugin.json", claude_m, root),
        ("skills/dev/.claude-plugin/plugin.json", claude_dev_m, root / "skills" / "dev"),
    ):
        if manifest is None:
            continue
        for field in ("name", "description", "license"):
            val = manifest.get(field)
            if not isinstance(val, str) or not val.strip():
                errors.append(f"{label}: missing or empty '{field}'")
        _check_https_url(manifest.get("homepage"), f"{label}.homepage", errors)
        _check_https_url(manifest.get("repository"), f"{label}.repository", errors)
        author = manifest.get("author")
        if not isinstance(author, dict) or not isinstance(author.get("name"), str) or not author["name"].strip():
            errors.append(f"{label}: missing or invalid 'author.name'")
        _check_claude_skills_field(manifest, label, base_dir, root, errors)

    if claude_mkt is not None:
        if not isinstance(claude_mkt.get("name"), str) or not claude_mkt["name"].strip():
            errors.append(".claude-plugin/marketplace.json: missing or empty 'name'")
        owner = claude_mkt.get("owner")
        if not isinstance(owner, dict) or not isinstance(owner.get("name"), str) or not owner["name"].strip():
            errors.append(".claude-plugin/marketplace.json: missing or invalid 'owner.name'")
        entries = claude_mkt.get("plugins")
        if not isinstance(entries, list) or not entries:
            errors.append(".claude-plugin/marketplace.json: 'plugins' must be a non-empty list")
        else:
            seen_claude: set[str] = set()
            for idx, entry in enumerate(entries):
                if not isinstance(entry, dict):
                    errors.append(f".claude-plugin/marketplace.json:plugins[{idx}]: expected object")
                    continue
                ename = entry.get("name")
                elabel = f".claude-plugin/marketplace.json:plugins[{ename or idx}]"
                _record_version(versions, errors, elabel, entry.get("version"))
                if not isinstance(ename, str) or not ename.strip():
                    errors.append(f"{elabel}: missing 'name'")
                    continue
                if ename in seen_claude:
                    errors.append(f".claude-plugin/marketplace.json: duplicate plugin entry {ename!r}")
                seen_claude.add(ename)
                target_dir = _check_rel_dot_path(entry.get("source"), f"{elabel}.source", root, errors)
                if target_dir is not None:
                    target_manifest_path = target_dir / ".claude-plugin" / "plugin.json"
                    target_m = _read_json_dict(
                        target_manifest_path,
                        f"{elabel} target .claude-plugin/plugin.json",
                        root,
                        errors,
                    )
                    if target_m is not None:
                        if target_m.get("name") != ename:
                            errors.append(
                                f"{elabel}: name {ename!r} disagrees with target manifest name {target_m.get('name')!r}"
                            )
                        _check_https_url(target_m.get("homepage"), f"{elabel}.target.homepage", errors)
                        _check_https_url(target_m.get("repository"), f"{elabel}.target.repository", errors)
            for req_plugin in ("tun", "tun-dev"):
                if req_plugin not in seen_claude:
                    errors.append(f".claude-plugin/marketplace.json: missing required plugin entry {req_plugin!r}")

    # 5. Validate OpenAI / Codex manifests and marketplace.
    for label, manifest, base_dir in (
        (".codex-plugin/plugin.json", codex_m, root),
        ("skills/dev/.codex-plugin/plugin.json", codex_dev_m, root / "skills" / "dev"),
    ):
        if manifest is None:
            continue
        for field in ("name", "description", "license"):
            val = manifest.get(field)
            if not isinstance(val, str) or not val.strip():
                errors.append(f"{label}: missing or empty '{field}'")
        _check_https_url(manifest.get("homepage"), f"{label}.homepage", errors)
        _check_https_url(manifest.get("repository"), f"{label}.repository", errors)
        author = manifest.get("author")
        if not isinstance(author, dict) or not isinstance(author.get("name"), str) or not author["name"].strip():
            errors.append(f"{label}: missing or invalid 'author.name'")
        skills_dir_target = _check_rel_dot_path(manifest.get("skills"), f"{label}.skills", root, errors, base=base_dir)
        if skills_dir_target is not None and not skills_dir_target.is_dir():
            errors.append(f"{label}.skills: path {manifest.get('skills')!r} must resolve to a directory")

    if openai_mkt is not None:
        if not isinstance(openai_mkt.get("name"), str) or not openai_mkt["name"].strip():
            errors.append(".agents/plugins/marketplace.json: missing or empty 'name'")
        entries = openai_mkt.get("plugins")
        if not isinstance(entries, list) or not entries:
            errors.append(".agents/plugins/marketplace.json: 'plugins' must be a non-empty list")
        else:
            seen_openai: set[str] = set()
            for idx, entry in enumerate(entries):
                if not isinstance(entry, dict):
                    errors.append(f".agents/plugins/marketplace.json:plugins[{idx}]: expected object")
                    continue
                ename = entry.get("name")
                elabel = f".agents/plugins/marketplace.json:plugins[{ename or idx}]"
                _record_version(versions, errors, elabel, entry.get("version"))
                if not isinstance(ename, str) or not ename.strip():
                    errors.append(f"{elabel}: missing 'name'")
                    continue
                if ename in seen_openai:
                    errors.append(f".agents/plugins/marketplace.json: duplicate plugin entry {ename!r}")
                seen_openai.add(ename)
                src = entry.get("source")
                if not isinstance(src, dict) or src.get("source") != "local":
                    errors.append(f"{elabel}.source: expected object with source='local'")
                    src_path = None
                else:
                    src_path = src.get("path")
                target_dir = _check_rel_dot_path(src_path, f"{elabel}.source.path", root, errors)
                if target_dir is not None:
                    target_manifest_path = target_dir / ".codex-plugin" / "plugin.json"
                    target_m = _read_json_dict(
                        target_manifest_path,
                        f"{elabel} target .codex-plugin/plugin.json",
                        root,
                        errors,
                    )
                    if target_m is not None and target_m.get("name") != ename:
                        errors.append(
                            f"{elabel}: name {ename!r} disagrees with target manifest name {target_m.get('name')!r}"
                        )
            for req_plugin in ("tun", "tun-dev"):
                if req_plugin not in seen_openai:
                    errors.append(f".agents/plugins/marketplace.json: missing required plugin entry {req_plugin!r}")

    # 6. Check version unanimity (and optional --version override).
    canonical_version: str | None = None
    if expected_version is not None:
        if not SEMVER_RE.fullmatch(expected_version):
            errors.append(f"--version {expected_version!r} is not valid semver (expected X.Y.Z)")
        mismatches = sorted(f"{k}={v}" for k, v in versions.items() if v != expected_version)
        if mismatches:
            errors.append(
                f"version mismatch against --version {expected_version!r}: {', '.join(mismatches)}"
            )
        elif versions:
            canonical_version = expected_version
    else:
        distinct = sorted(set(versions.values()))
        if len(distinct) == 1:
            canonical_version = distinct[0]
        elif len(distinct) > 1:
            by_ver: dict[str, list[str]] = {}
            for src_label, ver in sorted(versions.items()):
                by_ver.setdefault(ver, []).append(src_label)
            summary = "; ".join(f"{ver}: {', '.join(srcs)}" for ver, srcs in sorted(by_ver.items()))
            errors.append(f"version disagreement across manifests/skills: {summary}")
        else:
            errors.append("no version numbers could be read from manifests or pyproject.toml")

    # 7. Discover private: true plugins and confirm required bundle assets exist (non-symlink).
    private_plugins = _discover_private_plugins(root, errors)

    for rel in USER_ROOT_FILES:
        p = root / rel
        if _has_symlink_component(p, root):
            errors.append(f"{rel}: symlink is not allowed")
        elif not p.is_file():
            errors.append(f"missing required root file: {rel}")
    for rel in ("tools/tun.py", "templates/single-file-dashboard.html"):
        p = root / rel
        if _has_symlink_component(p, root):
            errors.append(f"{rel}: symlink is not allowed")
        elif not p.is_file():
            errors.append(f"missing required runtime file: {rel}")

    return {
        "version": canonical_version,
        "errors": errors,
        "user_skills": user_skills,
        "dev_skills": dev_skills,
        "private_plugins": private_plugins,
        "checked_versions": len(versions),
        "checked_mds": checked_mds,
        "manifests": {
            "raiwork": raiwork_m,
            "raiwork_dev": raiwork_dev_m,
            "claude": claude_m,
            "codex": codex_m,
        },
    }


def validate_repo(root: pathlib.Path, expected_version: str | None = None) -> tuple[str | None, list[str]]:
    """Validate repository manifests, skills, icons, and tier boundaries.

    Returns (version, errors). Empty errors list means the repository is ready to package.
    """
    report = inspect_repo(root, expected_version=expected_version)
    return report["version"], report["errors"]


# ---------------------------------------------------------------------------
# Deterministic bundle assembly & ZIP writing
# ---------------------------------------------------------------------------

def _is_junk_parts(parts: tuple[str, ...]) -> bool:
    for part in parts:
        if part in FORBIDDEN_SEGMENTS or part.startswith(".installed-by-"):
            return True
    last = parts[-1]
    if last in FORBIDDEN_BASENAMES or last.lower().endswith(FORBIDDEN_SUFFIXES):
        return True
    return False


def _iter_safe_files(
    base: pathlib.Path,
    root: pathlib.Path,
    *,
    skip_dirs: frozenset[str] = frozenset(),
    skip_hidden: bool = True,
) -> list[pathlib.Path]:
    """Recursively yield regular files under base, refusing any symlink or root escape."""
    if base.is_symlink() or not _is_within(base, root):
        die(f"refusing symlink or root escape during packaging: {base}", code=2)
    out: list[pathlib.Path] = []

    def _walk(cur: pathlib.Path) -> None:
        for entry in sorted(cur.iterdir(), key=lambda p: p.name):
            if entry.is_symlink():
                die(f"refusing symlink during packaging: {entry.relative_to(root).as_posix()}", code=2)
            if not _is_within(entry, root):
                die(f"refusing path outside repository root: {entry}", code=2)
            if entry.is_dir():
                if entry.name in skip_dirs or (skip_hidden and entry.name.startswith(".")):
                    continue
                _walk(entry)
            elif entry.is_file():
                if skip_hidden and entry.name.startswith("."):
                    continue
                out.append(entry)

    _walk(base)
    return out


def _collect_user_skills(root: pathlib.Path) -> dict[str, bytes]:
    entries: dict[str, bytes] = {}
    user_dirs, _ = discover_skill_dirs(root)
    for skill_dir in user_dirs:
        if not skill_dir.name.startswith("tun-"):
            continue
        for path in _iter_safe_files(skill_dir, root, skip_dirs=frozenset({"__pycache__"})):
            rel = path.relative_to(root)
            if _is_junk_parts(rel.parts):
                continue
            entries[rel.as_posix()] = path.read_bytes()
    return entries


def _collect_dev_skills(root: pathlib.Path) -> dict[str, bytes]:
    entries: dict[str, bytes] = {}
    _, dev_dirs = discover_skill_dirs(root)
    for skill_dir in dev_dirs:
        for path in _iter_safe_files(skill_dir, root, skip_dirs=frozenset({"__pycache__"})):
            rel = path.relative_to(root)
            if _is_junk_parts(rel.parts):
                continue
            entries[rel.as_posix()] = path.read_bytes()
    return entries


def _collect_tools(root: pathlib.Path) -> dict[str, bytes]:
    entries: dict[str, bytes] = {}
    tools_dir = root / "tools"
    for path in _iter_safe_files(tools_dir, root, skip_dirs=EXCLUDED_TOOL_DIRS):
        rel_tools = path.relative_to(tools_dir)
        parts = rel_tools.parts
        if _is_junk_parts(parts):
            continue
        rel_tools_posix = rel_tools.as_posix()
        if rel_tools_posix in EXCLUDED_TOOL_FILES:
            continue
        if len(parts) == 1 and path.suffix == ".py":
            entries[f"tools/{rel_tools_posix}"] = path.read_bytes()
        elif parts[0] == "tokens":
            entries[f"tools/{rel_tools_posix}"] = path.read_bytes()
    return entries


def _collect_templates(root: pathlib.Path) -> dict[str, bytes]:
    entries: dict[str, bytes] = {}
    templates_dir = root / "templates"
    for path in _iter_safe_files(templates_dir, root, skip_dirs=frozenset({"__pycache__"})):
        rel = path.relative_to(root)
        if _is_junk_parts(rel.parts):
            continue
        entries[rel.as_posix()] = path.read_bytes()
    return entries


def _collect_root_files(root: pathlib.Path, filenames: tuple[str, ...]) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    for name in filenames:
        p = root / name
        if _has_symlink_component(p, root) or not _is_within(p, root) or not p.is_file():
            die(f"refusing missing or symlinked root file: {name}", code=2)
        out[name] = p.read_bytes()
    return out


def _json_bytes(obj: dict[str, Any]) -> bytes:
    return (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def build_portable_openai_manifest(codex_manifest: dict[str, Any]) -> dict[str, Any]:
    """Derive a portable Agent Plugins plugin.json manifest from .codex-plugin/plugin.json."""
    return {
        "$schema": AGENT_PLUGIN_SCHEMA,
        "name": codex_manifest["name"],
        "version": codex_manifest["version"],
        "description": codex_manifest["description"],
        "homepage": codex_manifest["homepage"],
        "repository": codex_manifest["repository"],
        "license": codex_manifest["license"],
        "author": codex_manifest["author"],
    }


def _zip_datetime(epoch: int | None) -> tuple[int, int, int, int, int, int]:
    when = (
        dt.datetime.fromtimestamp(epoch, tz=dt.timezone.utc)
        if epoch is not None
        else dt.datetime.now(tz=dt.timezone.utc)
    )
    tup = (when.year, when.month, when.day, when.hour, when.minute, when.second)
    return max(tup, _DOS_EPOCH)


def _write_deterministic_zip(
    dest: pathlib.Path,
    entries: dict[str, bytes],
    zip_dt: tuple[int, int, int, int, int, int],
) -> None:
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for arcname in sorted(entries):
            data = entries[arcname]
            info = zipfile.ZipInfo(filename=arcname, date_time=zip_dt)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3  # Unix permissions, portable across OSes
            is_script = arcname.startswith("tools/") and arcname.endswith(".py") and data.startswith(b"#!")
            mode = 0o755 if is_script else 0o644
            info.external_attr = (0o100000 | mode) << 16
            zf.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)


def _sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------------------
# Post-build ZIP audit
# ---------------------------------------------------------------------------

def verify_zip(
    zip_path: pathlib.Path,
    kind: str,
    version: str,
    *,
    private_plugins: tuple[str, ...] | list[str] = (),
    expected_skills: tuple[str, ...] | list[str] | None = None,
    display_name: str | None = None,
) -> list[str]:
    """Re-open a written bundle ZIP and verify structure, hygiene, isolation, and manifests.

    Returns a list of error strings (empty list means PASS).
    """
    label = display_name or zip_path.name
    errors: list[str] = []
    if not zip_path.is_file():
        return [f"{label}: archive does not exist"]

    try:
        zf = zipfile.ZipFile(zip_path, "r")
    except (OSError, zipfile.BadZipFile) as exc:
        return [f"{label}: unreadable ZIP archive ({exc})"]

    with zf:
        bad_member = zf.testzip()
        if bad_member is not None:
            errors.append(f"{label}: CRC failure on member {bad_member!r}")

        names = zf.namelist()
        if not names:
            errors.append(f"{label}: archive is empty")
            return errors

        seen: set[str] = set()
        dups: set[str] = set()
        private_set = {p.lower() for p in private_plugins if isinstance(p, str) and p.strip()}

        for name in names:
            if name in seen:
                dups.add(name)
            seen.add(name)

            if name.startswith(("/", "\\", "./")) or "\\" in name or WIN_DRIVE_RE.match(name):
                errors.append(f"{label}: unsafe or non-portable archive path {name!r}")
                continue
            parts = tuple(p for p in name.split("/") if p)
            if ".." in parts or "." in parts:
                errors.append(f"{label}: path traversal or dot segment in {name!r}")
            for seg in parts:
                if seg in FORBIDDEN_SEGMENTS:
                    errors.append(f"{label}: forbidden segment {seg!r} in {name!r}")
                if seg.startswith(".installed-by-"):
                    errors.append(f"{label}: install marker leaked in {name!r}")
                if seg.lower() in private_set:
                    errors.append(f"{label}: private plugin {seg!r} leaked in {name!r}")
            if parts and (parts[-1] in FORBIDDEN_BASENAMES or parts[-1].lower().endswith(FORBIDDEN_SUFFIXES)):
                errors.append(f"{label}: forbidden file {name!r}")

        if dups:
            errors.append(f"{label}: duplicate member(s): {', '.join(sorted(dups))}")

        name_set = seen

        def read_zip_json(member: str) -> dict[str, Any] | None:
            if member not in name_set:
                errors.append(f"{label}: missing required manifest {member!r}")
                return None
            try:
                obj = _loads_strict_json(zf.read(member).decode("utf-8"))
            except (UnicodeDecodeError, ValueError, KeyError) as exc:
                errors.append(f"{label}: invalid JSON in {member!r} ({exc})")
                return None
            if not isinstance(obj, dict):
                errors.append(f"{label}: {member!r} must be a JSON object")
                return None
            return obj

        if kind in ("raiwork", "claude", "openai"):
            all_skill_mds = sorted(n for n in name_set if n.startswith("skills/") and n.endswith("/SKILL.md"))
            user_skill_mds = [n for n in all_skill_mds if re.fullmatch(r"skills/tun-[^/]+/SKILL\.md", n)]
            unexpected_skill_mds = [n for n in all_skill_mds if n not in user_skill_mds]
            if not user_skill_mds:
                errors.append(f"{label}: no user skills/tun-*/SKILL.md found in bundle")
            if unexpected_skill_mds:
                errors.append(
                    f"{label}: non-user skill(s) leaked into user bundle: {', '.join(unexpected_skill_mds[:5])}"
                )
            if expected_skills is not None:
                want_mds = sorted(f"skills/{s}/SKILL.md" for s in expected_skills)
                if sorted(user_skill_mds) != want_mds:
                    errors.append(
                        f"{label}: user skill set {sorted(user_skill_mds)} != expected {want_mds}"
                    )

            leaked_dev = sorted(n for n in name_set if n == "skills/dev" or n.startswith("skills/dev/"))
            if leaked_dev:
                errors.append(f"{label}: dev skill(s) leaked into user bundle: {', '.join(leaked_dev[:5])}")

            for req in (
                "VERSION",
                "tools/tun.py",
                "templates/single-file-dashboard.html",
                "COPYING.ARTEFACT-EXCEPTION",
                "LICENSE",
            ):
                if req not in name_set:
                    errors.append(f"{label}: missing required file {req!r}")

            if "VERSION" in name_set:
                ver_bytes = zf.read("VERSION").decode("utf-8", errors="replace")
                if ver_bytes != f"{version}\n":
                    errors.append(f"{label}: VERSION contains {ver_bytes!r}, expected {f'{version}\\n'!r}")

            for excluded_tool in sorted(EXCLUDED_TOOL_FILES):
                tool_entry = f"tools/{excluded_tool}"
                if tool_entry in name_set:
                    errors.append(f"{label}: excluded maintainer tool leaked: {tool_entry!r}")
            if any(n.startswith("tools/hooks/") for n in name_set):
                errors.append(f"{label}: tools/hooks/ leaked into bundle")

            if kind == "raiwork":
                manifest = read_zip_json("manifest.json")
                if manifest is not None:
                    errors.extend(validate_raiwork_manifest(manifest, f"{label}: manifest.json"))
                    check_archive_scripts(manifest, name_set, label, errors)
                    if manifest.get("name") != RAIWORK_USER_PLUGIN_NAME:
                        errors.append(
                            f"{label}: manifest.json name must be {RAIWORK_USER_PLUGIN_NAME!r}, "
                            f"got {manifest.get('name')!r}"
                        )
                    if manifest.get("version") != version:
                        errors.append(
                            f"{label}: manifest.json version {manifest.get('version')!r} != {version!r}"
                        )
                    if manifest.get("icon") != "cover.png":
                        errors.append(f"{label}: manifest.json icon must be 'cover.png'")
                    contents = manifest.get("contents")
                    if isinstance(contents, dict):
                        declared_mds: list[str] = []
                        for item in contents.get("skills", []):
                            if isinstance(item, dict) and isinstance(item.get("path"), str):
                                skill_entry = f"{item['path'].rstrip('/')}/SKILL.md"
                                declared_mds.append(skill_entry)
                                if skill_entry not in name_set:
                                    errors.append(f"{label}: manifest skill missing from archive: {skill_entry}")
                        if sorted(declared_mds) != sorted(user_skill_mds):
                            errors.append(f"{label}: manifest skills disagree with archived skills")
                if "cover.png" not in name_set:
                    errors.append(f"{label}: missing cover.png")
                elif not zf.read("cover.png").startswith(PNG_MAGIC):
                    errors.append(f"{label}: cover.png does not have PNG magic bytes")

            elif kind == "claude":
                manifest = read_zip_json(".claude-plugin/plugin.json")
                if manifest is not None:
                    if manifest.get("name") != "tun":
                        errors.append(f"{label}: .claude-plugin/plugin.json name must be 'tun'")
                    if manifest.get("version") != version:
                        errors.append(
                            f"{label}: .claude-plugin/plugin.json version "
                            f"{manifest.get('version')!r} != {version!r}"
                        )
                    for req_field in ("homepage", "repository"):
                        val = manifest.get(req_field)
                        if not isinstance(val, str) or not val.startswith("https://"):
                            errors.append(f"{label}: .claude-plugin/plugin.json invalid '{req_field}'")

            elif kind == "openai":
                portable = read_zip_json("plugin.json")
                if portable is not None:
                    if portable.get("$schema") != AGENT_PLUGIN_SCHEMA:
                        errors.append(
                            f"{label}: plugin.json $schema {portable.get('$schema')!r} != "
                            f"{AGENT_PLUGIN_SCHEMA!r}"
                        )
                    if portable.get("name") != "tun":
                        errors.append(f"{label}: plugin.json name must be 'tun'")
                    if portable.get("version") != version:
                        errors.append(
                            f"{label}: plugin.json version {portable.get('version')!r} != {version!r}"
                        )
                    for req_field in ("description", "homepage", "repository", "license", "author"):
                        if not portable.get(req_field):
                            errors.append(f"{label}: plugin.json missing '{req_field}'")

                codex = read_zip_json(".codex-plugin/plugin.json")
                if codex is not None:
                    if codex.get("name") != "tun":
                        errors.append(f"{label}: .codex-plugin/plugin.json name must be 'tun'")
                    if codex.get("version") != version:
                        errors.append(
                            f"{label}: .codex-plugin/plugin.json version "
                            f"{codex.get('version')!r} != {version!r}"
                        )

        elif kind == "dev-raiwork":
            all_skill_mds = sorted(n for n in name_set if n.startswith("skills/") and n.endswith("/SKILL.md"))
            dev_skill_mds = [n for n in all_skill_mds if re.fullmatch(r"skills/dev/[^/]+/SKILL\.md", n)]
            unexpected_skill_mds = [n for n in all_skill_mds if n not in dev_skill_mds]
            if not dev_skill_mds:
                errors.append(f"{label}: no dev skills/dev/*/SKILL.md found in bundle")
            if unexpected_skill_mds:
                errors.append(
                    f"{label}: non-dev skill(s) leaked into dev bundle: {', '.join(unexpected_skill_mds[:5])}"
                )
            if expected_skills is not None:
                want_mds = sorted(f"skills/dev/{s}/SKILL.md" for s in expected_skills)
                if sorted(dev_skill_mds) != want_mds:
                    errors.append(
                        f"{label}: dev skill set {sorted(dev_skill_mds)} != expected {want_mds}"
                    )

            leaked_user = sorted(n for n in name_set if n.startswith("skills/tun-"))
            if leaked_user:
                errors.append(f"{label}: user skill(s) leaked into dev bundle: {', '.join(leaked_user[:5])}")
            leaked_hidden = sorted(
                n for n in name_set
                if ".claude-plugin" in n.split("/") or ".codex-plugin" in n.split("/")
            )
            if leaked_hidden:
                errors.append(
                    f"{label}: hidden plugin dir leaked into dev RAIWork bundle: {', '.join(leaked_hidden[:5])}"
                )
            leaked_runtime = sorted(
                n for n in name_set
                if n == "tools" or n.startswith("tools/") or n == "templates" or n.startswith("templates/")
            )
            if leaked_runtime:
                errors.append(
                    f"{label}: runtime tools/templates leaked into dev bundle: {', '.join(leaked_runtime[:5])}"
                )
            for req in ("LICENSE", "README.md"):
                if req not in name_set:
                    errors.append(f"{label}: missing required file {req!r}")
            if "cover.png" not in name_set:
                errors.append(f"{label}: missing cover.png")
            elif not zf.read("cover.png").startswith(PNG_MAGIC):
                errors.append(f"{label}: cover.png does not have PNG magic bytes")
            manifest = read_zip_json("manifest.json")
            if manifest is not None:
                errors.extend(validate_raiwork_manifest(manifest, f"{label}: manifest.json"))
                check_archive_scripts(manifest, name_set, label, errors)
                if manifest.get("name") != RAIWORK_DEV_PLUGIN_NAME:
                    errors.append(f"{label}: manifest.json name must be {RAIWORK_DEV_PLUGIN_NAME!r}")
                if manifest.get("version") != version:
                    errors.append(
                        f"{label}: manifest.json version {manifest.get('version')!r} != {version!r}"
                    )
                if manifest.get("icon") != "cover.png":
                    errors.append(
                        f"{label}: manifest.json icon must be normalized to 'cover.png', "
                        f"got {manifest.get('icon')!r}"
                    )
                contents = manifest.get("contents")
                if isinstance(contents, dict):
                    declared_mds = []
                    for item in contents.get("skills", []):
                        if isinstance(item, dict) and isinstance(item.get("path"), str):
                            skill_entry = f"{item['path'].rstrip('/')}/SKILL.md"
                            declared_mds.append(skill_entry)
                            if skill_entry not in name_set:
                                errors.append(f"{label}: manifest skill missing from archive: {skill_entry}")
                    if sorted(declared_mds) != sorted(dev_skill_mds):
                        errors.append(f"{label}: manifest skills disagree with archived dev skills")
        else:
            errors.append(f"{label}: unknown bundle kind {kind!r}")

    return errors


# ---------------------------------------------------------------------------
# End-to-end packaging orchestrator (stage -> audit -> atomic promote)
# ---------------------------------------------------------------------------

def package_all(
    root: pathlib.Path,
    out_dir: pathlib.Path,
    *,
    expected_version: str | None = None,
    check_only: bool = False,
) -> dict[str, Any]:
    """Validate repo and (unless check_only) stage, audit, and promote all 4 ZIPs + SHA256SUMS.txt."""
    epoch = _parse_source_date_epoch()

    report = inspect_repo(root, expected_version=expected_version)
    if report["errors"]:
        for err in report["errors"]:
            print(f"error: {err}", file=sys.stderr)
        die(f"pre-flight validation failed with {len(report['errors'])} error(s)", code=2)

    version: str = report["version"]
    private_plugins: list[str] = report["private_plugins"]
    user_skills: list[str] = report["user_skills"]
    dev_skills: list[str] = report["dev_skills"]

    if check_only:
        return {
            "ok": True,
            "mode": "check-only",
            "version": version,
            "user_skills": user_skills,
            "dev_skills": dev_skills,
            "private_plugins_excluded": private_plugins,
            "checked_versions": report["checked_versions"],
            "checked_mds": report["checked_mds"],
        }

    out_resolved = _validate_out_dir(out_dir, root)
    try:
        out_resolved.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        die(f"unable to create --out-dir {out_dir}: {exc}", code=2)

    zip_dt = _zip_datetime(epoch)

    user_runtime: dict[str, bytes] = {}
    user_runtime.update(_collect_user_skills(root))
    user_runtime.update(_collect_tools(root))
    user_runtime.update(_collect_templates(root))
    user_runtime.update(_collect_root_files(root, USER_ROOT_FILES))
    user_runtime["VERSION"] = f"{version}\n".encode("utf-8")

    cover_path = root / "plugin" / "cover.png"
    if _has_symlink_component(cover_path, root) or not cover_path.is_file():
        die("refusing missing or symlinked plugin/cover.png", code=2)
    cover_bytes = cover_path.read_bytes()

    raiwork_entries = {
        **user_runtime,
        "manifest.json": (root / "plugin" / "manifest.json").read_bytes(),
        "cover.png": cover_bytes,
    }

    dev_raiwork_entries = {
        **_collect_dev_skills(root),
        **_collect_root_files(root, DEV_ROOT_FILES),
        "manifest.json": (root / "plugin" / "dev" / "manifest.json").read_bytes(),
        "cover.png": cover_bytes,
    }

    claude_entries = {
        **user_runtime,
        ".claude-plugin/plugin.json": (root / ".claude-plugin" / "plugin.json").read_bytes(),
    }

    portable_openai = build_portable_openai_manifest(report["manifests"]["codex"])
    openai_entries = {
        **user_runtime,
        "plugin.json": _json_bytes(portable_openai),
        ".codex-plugin/plugin.json": (root / ".codex-plugin" / "plugin.json").read_bytes(),
    }

    specs = (
        ("raiwork", f"tun-raiwork-{version}.zip", raiwork_entries, user_skills),
        ("dev-raiwork", f"tun-dev-raiwork-{version}.zip", dev_raiwork_entries, dev_skills),
        ("claude", f"tun-claude-{version}.zip", claude_entries, user_skills),
        ("openai", f"tun-openai-{version}.zip", openai_entries, user_skills),
    )

    staged: list[tuple[pathlib.Path, pathlib.Path, dict[str, Any] | None]] = []
    tmp_files: list[pathlib.Path] = []
    audit_errors: list[str] = []
    pid = os.getpid()

    try:
        # Stage all 4 ZIPs into .tmp files and audit EVERY archive BEFORE promoting any.
        for kind, filename, entries, expected_set in specs:
            dest = out_resolved / filename
            tmp_path = out_resolved / f".{filename}.{pid}.tmp"
            tmp_files.append(tmp_path)
            _write_deterministic_zip(tmp_path, entries, zip_dt)
            meta = {
                "kind": kind,
                "name": filename,
                "path": str(dest),
                "sha256": _sha256_file(tmp_path),
                "size_bytes": tmp_path.stat().st_size,
                "files": len(entries),
            }
            staged.append((tmp_path, dest, meta))
            errs = verify_zip(
                tmp_path,
                kind,
                version,
                private_plugins=private_plugins,
                expected_skills=expected_set,
                display_name=filename,
            )
            if errs:
                audit_errors.extend(errs)

        if audit_errors:
            for err in audit_errors:
                print(f"error: {err}", file=sys.stderr)
            die(f"post-build ZIP audit failed with {len(audit_errors)} error(s)", code=2)

        bundles = sorted((m for _, _, m in staged if m is not None), key=lambda b: b["name"])
        sums_dest = out_resolved / "SHA256SUMS.txt"
        sums_tmp = out_resolved / f".SHA256SUMS.txt.{pid}.tmp"
        tmp_files.append(sums_tmp)
        sums_text = "".join(f"{b['sha256']}  {b['name']}\n" for b in bundles)
        sums_tmp.write_text(sums_text, encoding="utf-8", newline="\n")
        staged.append((sums_tmp, sums_dest, None))

        # Every audit passed: promote all staged archives and SHA256SUMS.txt.
        for tmp_path, dest, _ in staged:
            os.replace(tmp_path, dest)
    finally:
        for tmp_path in tmp_files:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass

    return {
        "ok": True,
        "mode": "package",
        "version": version,
        "out_dir": str(out_resolved),
        "source_date_epoch": epoch,
        "user_skills": user_skills,
        "dev_skills": dev_skills,
        "private_plugins_excluded": private_plugins,
        "bundles": bundles,
        "checksums_file": str(sums_dest),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="package_plugins.py",
        description="Validate and build deterministic multi-marketplace plugin ZIPs for Tún.",
    )
    parser.add_argument(
        "--out-dir",
        default="dist",
        help="Destination directory for ZIP bundles and SHA256SUMS.txt (default: dist).",
    )
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Validate manifests, versions, icons, frontmatters, and tier boundaries without writing ZIPs.",
    )
    parser.add_argument(
        "--version",
        default=None,
        help="Require every manifest, pyproject.toml, and SKILL.md metadata.version to equal this version.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Print a machine-readable JSON summary to stdout.",
    )
    parser.add_argument(
        "--repo",
        default=str(REPO_ROOT),
        help=argparse.SUPPRESS,
    )
    args = parser.parse_args(argv)

    result = package_all(
        pathlib.Path(args.repo),
        pathlib.Path(args.out_dir),
        expected_version=args.version,
        check_only=args.check_only,
    )

    if args.as_json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0

    if args.check_only:
        print(
            f"✓ PASS pre-flight validation — version {result['version']} "
            f"({len(result['user_skills'])} user skills, {len(result['dev_skills'])} dev skills, "
            f"{result['checked_versions']} version sources, {result['checked_mds']} skill docs, "
            f"excluded private plugins: {', '.join(result['private_plugins_excluded']) or 'none'})"
        )
        return 0

    print(f"✓ Packaged Tún {result['version']} into {result['out_dir']}")
    for b in result["bundles"]:
        print(f"  {b['sha256'][:12]}  {b['name']}  ({b['files']} files, {b['size_bytes']:,} bytes)")
    print(f"  checksums: {result['checksums_file']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
