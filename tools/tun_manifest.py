#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sidecar build manifest (`tun.json`) generator and verifier for Tún artefacts.

Scans a single built `.html` artefact or a folder of artefacts and writes an atomic
`tun.json` sidecar manifest (`schema: "tun.manifest.v1"`) containing each file's shape,
title, provenance metadata, language, byte size, and SHA-256 digest.

Tools such as `tools/build_index.py` can read verified entries directly from `tun.json`
when the on-disk SHA-256 matches, falling back seamlessly to HTML provenance parsing
whenever `tun.json` is absent, stale, or tampered with.

Stdlib only. Cross-platform (Linux, macOS, Windows). Python 3.9+.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import re
import sys
import tempfile
from typing import Any

TOOLS_DIR = pathlib.Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import build_stamp  # noqa: E402
import tun_artefact  # noqa: E402
import tun_core  # noqa: E402

SCHEMA = "tun.manifest.v1"
MANIFEST_NAME = "tun.json"

_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_SKIP_SUFFIXES = (".fragment.html", ".template.html")
_RECORD_KEYS = ("records", "rows_inlined", "rows", "answers", "lists", "model")
_STR_META_FIELDS = ("kind", "title", "source", "extracted", "built", "requested_by", "records", "lang")
_HASH_CHUNK_BYTES = 65536


def _sha256_and_size(path: pathlib.Path) -> tuple[str, int]:
    """Stream a file to compute its lowercase hex SHA-256 digest and exact byte length."""
    h = hashlib.sha256()
    size = 0
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(_HASH_CHUNK_BYTES)
            if not chunk:
                break
            h.update(chunk)
            size += len(chunk)
    return h.hexdigest(), size


def _is_hex_sha256(value: Any) -> bool:
    return isinstance(value, str) and bool(_HEX64_RE.match(value.lower()))


def _is_safe_relpath(rel: Any, *, allow_subdirs: bool = False) -> bool:
    """Return True iff `rel` is a safe relative path (refusing traversal, drives, and separators)."""
    if not isinstance(rel, str) or not rel:
        return False
    if "\x00" in rel or "\\" in rel or ":" in rel:
        return False
    if rel.startswith("/") or rel.endswith("/"):
        return False
    if not allow_subdirs and "/" in rel:
        return False
    parts = rel.split("/")
    for part in parts:
        if part in ("", ".", ".."):
            return False
    return True


def _is_skippable_html(path: pathlib.Path, *, skip_folder_index: bool = True) -> bool:
    """True for fragments, templates, and generated folder index pages during directory scans."""
    low = path.name.lower()
    if any(low.endswith(suf) for suf in _SKIP_SUFFIXES):
        return True
    if skip_folder_index and low == "index.html":
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return False
        if tun_artefact.detect_html_kind(text) == "index":
            return True
    return False


def _atomic_write_json(path: pathlib.Path, payload: dict[str, Any]) -> None:
    """Write JSON atomically via a same-directory temporary file and `os.replace`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".tun-manifest-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
        if os.name == "posix":
            os.chmod(tmp_name, 0o644)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def inspect_file(path: pathlib.Path, *, rel_name: str | None = None) -> dict[str, Any]:
    """Inspect one HTML artefact and return its `tun.manifest.v1` entry dictionary."""
    target = pathlib.Path(path)
    if not target.is_file():
        raise FileNotFoundError(f"no such file: {target}")
    raw = target.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    text = raw.decode("utf-8", errors="replace")

    kind = tun_artefact.detect_html_kind(text)
    has_prov = bool(tun_artefact.has_provenance(text))
    prov = tun_artefact.extract_provenance(text)
    records = next((prov[k] for k in _RECORD_KEYS if prov.get(k)), "")

    return {
        "file": rel_name if rel_name is not None else target.name,
        "kind": kind,
        "has_provenance": has_prov,
        "title": tun_artefact.extract_title(text, fallback=target.stem),
        "source": prov.get("source", ""),
        "extracted": prov.get("extracted", ""),
        "built": prov.get("built", ""),
        "requested_by": prov.get("requested_by", ""),
        "records": records,
        "lang": tun_artefact.extract_html_lang(text, default="").lower(),
        "bytes": len(raw),
        "sha256": digest,
    }


def _collect_html_files(
    folder: pathlib.Path,
    *,
    recursive: bool = False,
    exclude_resolved: pathlib.Path | None = None,
) -> list[tuple[str, pathlib.Path]]:
    """Collect regular `.html` artefact files in deterministic sorted order."""
    iterator = folder.rglob("*.html") if recursive else folder.glob("*.html")
    base_resolved = folder.resolve()
    items: list[tuple[str, pathlib.Path]] = []
    for p in iterator:
        try:
            if not p.is_file():
                continue
            p_res = p.resolve()
        except OSError:
            continue
        if exclude_resolved is not None and p_res == exclude_resolved:
            continue
        try:
            p_res.relative_to(base_resolved)
        except ValueError:
            continue
        if not recursive and p_res.parent != base_resolved:
            continue
        if _is_skippable_html(p, skip_folder_index=True):
            continue
        rel = p.relative_to(folder).as_posix() if recursive else p.name
        items.append((rel, p))
    items.sort(key=lambda pair: (pair[0].lower(), pair[0]))
    return items


def build_manifest(
    target: pathlib.Path,
    *,
    out: pathlib.Path | None = None,
    recursive: bool = False,
) -> dict[str, Any]:
    """Build and atomically write a `tun.json` manifest for a file or folder of artefacts."""
    src = pathlib.Path(target)
    if not src.exists():
        raise FileNotFoundError(f"no such file or directory: {src}")

    if src.is_file():
        base_dir = src.parent
        scope = "single"
        out_path = pathlib.Path(out) if out is not None else (base_dir / MANIFEST_NAME)
        if out is not None and out_path.resolve().parent != base_dir.resolve():
            raise ValueError("--out must be inside the scanned folder so relative file paths resolve cleanly")
        artefacts = [inspect_file(src, rel_name=src.name)]
    elif src.is_dir():
        base_dir = src
        scope = "folder"
        out_path = pathlib.Path(out) if out is not None else (base_dir / MANIFEST_NAME)
        if out is not None and out_path.resolve().parent != base_dir.resolve():
            raise ValueError("--out must be inside the scanned folder so relative file paths resolve cleanly")
        files = _collect_html_files(src, recursive=recursive, exclude_resolved=out_path.resolve())
        artefacts = [inspect_file(p, rel_name=rel) for rel, p in files]
    else:
        raise ValueError(f"unsupported target path: {src}")

    manifest: dict[str, Any] = {
        "schema": SCHEMA,
        "scope": scope,
        "generated": build_stamp.naive(),
        "artefacts": artefacts,
    }
    _atomic_write_json(out_path, manifest)
    return manifest


def verify_manifest(
    manifest_path: pathlib.Path,
    *,
    recursive: bool = False,
) -> tuple[bool, list[str]]:
    """Verify a `tun.json` manifest against the files on disk.

    Checks schema version, path safety (refusing `/`, `\\`, `..`, absolute paths, and
    symlink escapes), metadata types, missing files, exact byte sizes, exact SHA-256
    digests, and (for folder-scoped manifests) unlisted `.html` artefacts in the folder.
    """
    mpath = pathlib.Path(manifest_path)
    issues: list[str] = []
    if not mpath.is_file():
        return False, [f"manifest not found: {mpath}"]

    try:
        data = json.loads(mpath.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return False, [f"unreadable manifest JSON: {exc}"]

    if not isinstance(data, dict):
        return False, ["manifest root must be a JSON object"]
    if data.get("schema") != SCHEMA:
        return False, [f"unsupported schema: {data.get('schema')!r} (expected {SCHEMA!r})"]

    scope = data.get("scope", "folder")
    if scope not in ("single", "folder"):
        issues.append(f"invalid 'scope' field: {scope!r}")

    entries = data.get("artefacts")
    if not isinstance(entries, list):
        return False, ["manifest field 'artefacts' must be a JSON array"]

    base_dir = mpath.parent
    base_resolved = base_dir.resolve()
    listed_files: set[str] = set()

    for idx, entry in enumerate(entries):
        if not isinstance(entry, dict):
            issues.append(f"entry #{idx}: expected a JSON object")
            continue
        fname = entry.get("file")
        if not _is_safe_relpath(fname, allow_subdirs=recursive):
            issues.append(f"entry #{idx}: unsafe file path refused: {fname!r}")
            continue
        if fname in listed_files:
            issues.append(f"{fname}: duplicate manifest entry")
            continue
        listed_files.add(fname)

        for field in _STR_META_FIELDS:
            if field in entry and not isinstance(entry[field], str):
                issues.append(f"{fname}: invalid '{field}' field (expected string)")
        if "has_provenance" in entry and not isinstance(entry["has_provenance"], bool):
            issues.append(f"{fname}: invalid 'has_provenance' field (expected boolean)")

        candidate = base_dir / fname
        try:
            cand_resolved = candidate.resolve()
        except OSError as exc:
            issues.append(f"{fname}: unreadable path: {exc}")
            continue
        try:
            cand_resolved.relative_to(base_resolved)
        except ValueError:
            issues.append(f"{fname}: symlink/path escapes manifest directory")
            continue
        if not recursive and cand_resolved.parent != base_resolved:
            issues.append(f"{fname}: path resolves outside manifest directory")
            continue
        if not candidate.is_file():
            issues.append(f"{fname}: missing file")
            continue

        expected_bytes = entry.get("bytes")
        expected_sha = entry.get("sha256")
        valid_bytes = isinstance(expected_bytes, int) and not isinstance(expected_bytes, bool) and expected_bytes >= 0
        if not valid_bytes:
            issues.append(f"{fname}: invalid 'bytes' field: {expected_bytes!r}")
        if not _is_hex_sha256(expected_sha):
            issues.append(f"{fname}: invalid 'sha256' field: {expected_sha!r}")
            continue

        try:
            actual_sha, actual_bytes = _sha256_and_size(candidate)
        except OSError as exc:
            issues.append(f"{fname}: unreadable file: {exc}")
            continue
        if valid_bytes and actual_bytes != expected_bytes:
            issues.append(f"{fname}: byte size mismatch (manifest {expected_bytes}, disk {actual_bytes})")
        if actual_sha != expected_sha.lower():
            issues.append(
                f"{fname}: sha256 mismatch (manifest {expected_sha[:12]}..., disk {actual_sha[:12]}...)"
            )

    # Check for unlisted .html artefacts sitting in the folder (folder-scoped manifests only).
    if data.get("scope", "folder") != "single":
        for rel, _p in _collect_html_files(base_dir, recursive=recursive, exclude_resolved=mpath.resolve()):
            if rel not in listed_files:
                issues.append(f"{rel}: unlisted artefact in folder")

    return len(issues) == 0, issues


def _has_valid_metadata(entry: dict[str, Any]) -> bool:
    """Return True iff all required string metadata fields are present and well-typed."""
    for field in _STR_META_FIELDS:
        if field not in entry or not isinstance(entry[field], str):
            return False
    if "has_provenance" in entry and not isinstance(entry["has_provenance"], bool):
        return False
    return True


def load_verified_entries(folder: pathlib.Path) -> dict[str, dict[str, Any]]:
    """Load `folder / 'tun.json'` and return only entries whose on-disk SHA-256 & bytes match.

    Silently ignores missing, corrupt, wrong-schema, unsafe-path, malformed-metadata,
    stale, or tampered entries so callers (like `tools/build_index.py`) safely fall back
    to live HTML parsing.
    """
    base_dir = pathlib.Path(folder)
    mpath = base_dir / MANIFEST_NAME
    if not mpath.is_file():
        return {}
    try:
        data = json.loads(mpath.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        return {}
    entries = data.get("artefacts")
    if not isinstance(entries, list):
        return {}

    base_resolved = base_dir.resolve()
    verified: dict[str, dict[str, Any]] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        fname = entry.get("file")
        if not _is_safe_relpath(fname, allow_subdirs=False):
            continue
        if not _has_valid_metadata(entry):
            continue
        expected_sha = entry.get("sha256")
        expected_bytes = entry.get("bytes")
        if not _is_hex_sha256(expected_sha):
            continue
        if not isinstance(expected_bytes, int) or isinstance(expected_bytes, bool) or expected_bytes < 0:
            continue

        candidate = base_dir / fname
        try:
            if not candidate.is_file():
                continue
            cand_resolved = candidate.resolve()
            if cand_resolved.parent != base_resolved:
                continue
            if candidate.stat().st_size != expected_bytes:
                continue
            actual_sha, actual_bytes = _sha256_and_size(candidate)
        except OSError:
            continue
        if actual_bytes == expected_bytes and actual_sha == expected_sha.lower():
            verified[fname] = entry
    return verified


def main(argv: list[str] | None = None, *, prog: str | None = None) -> int:
    ap = argparse.ArgumentParser(prog=prog, description=__doc__.splitlines()[0])
    ap.add_argument("target", type=pathlib.Path, help="an .html artefact, a folder of artefacts, or a tun.json file")
    ap.add_argument("--out", type=pathlib.Path, default=None, help="manifest path (default: <dir>/tun.json)")
    ap.add_argument("--check", action="store_true", help="verify an existing manifest against files on disk")
    ap.add_argument("--json", dest="as_json", action="store_true", help="emit machine-readable JSON to stdout")
    ap.add_argument("--recursive", action="store_true", help="scan/verify subdirectories recursively")
    args = ap.parse_args(argv)

    if args.check:
        if args.out is not None:
            mpath = args.out
        elif args.target.is_dir():
            mpath = args.target / MANIFEST_NAME
        else:
            mpath = args.target
        if not args.target.exists() and args.out is None:
            tun_core.die(f"{args.target}: no such file or directory")
        ok, issues = verify_manifest(mpath, recursive=args.recursive)
        if args.as_json:
            print(json.dumps({"ok": ok, "manifest": str(mpath), "issues": issues}, ensure_ascii=False, indent=2))
        elif ok:
            print(f"PASS: {mpath} verified cleanly")
        else:
            print(f"FAIL: {mpath} ({len(issues)} issue(s))")
            for issue in issues:
                print(f"  - {issue}")
        return 0 if ok else 1

    if not args.target.exists():
        tun_core.die(f"{args.target}: no such file or directory")

    try:
        manifest = build_manifest(args.target, out=args.out, recursive=args.recursive)
    except (OSError, ValueError) as exc:
        tun_core.die(str(exc))

    out_path = args.out or (
        (args.target / MANIFEST_NAME) if args.target.is_dir() else (args.target.parent / MANIFEST_NAME)
    )
    if args.as_json:
        print(json.dumps(manifest, ensure_ascii=False, indent=2))
    else:
        print(f"wrote {out_path}  ({len(manifest['artefacts'])} artefact(s))")
    return 0


if __name__ == "__main__":
    sys.exit(main())
