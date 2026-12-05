#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""check_export_clean.py — refuse an export that still carries identifying text."""
from __future__ import annotations

import argparse, base64, binascii, gzip, io, json, os, pathlib, re, subprocess, sys, zlib

DEFAULT_DENYLIST = pathlib.Path.home() / ".config" / "tun" / "denylist.txt"
BUILTIN = [("email", r"\b[A-Za-z0-9._%+-]+@(?!(?:example\.(?:com|org|net)|tun\.community)\b)[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b"), ("ci run id", r"\brun \d{6,}\b")]
SELF = "tools/check_export_clean.py"
SELF_TOOLS = (SELF, "tools/check_core_is_generic.py", "tests/test_core_boundary_gate.py", "tests/test_i18n.py")
COPYRIGHT_LINE = re.compile(r"(?mi)^[^\n]*\b(?:Copyright \(C\)|SPDX-FileCopyrightText:)[ \t]*\d{4}\b[^\n]*$")
PUBLIC_ORIGIN = re.compile(r'https://(?:github\.com/jkorsvik/tun(?:\.git)?|jkorsvik\.github\.io/tun)(?=[/#?"\'\s]|$)')
NOTICE_EXEMPT = ATTRIBUTION_EXEMPT = JSON_ATTRIBUTION_EXEMPT = ("person",)
ATTRIBUTION_START, ATTRIBUTION_END = "<!-- attribution:start -->", "<!-- attribution:end -->"
JSON_ATTRIBUTION = {".claude-plugin/marketplace.json": ("owner", "name"), ".claude-plugin/plugin.json": ("author", "name")}
MANIFEST_SHAPE, MAX_PAYLOAD_BYTES = "manifest-shape", 50 * 1024 * 1024
PAYLOAD = re.compile(r'<[^>]+\bdata-live=["\'](?P<live>[^"\']*)["\']|data:(?P<mime>image/[A-Za-z0-9+.-]+|text/[A-Za-z0-9+.-]+);base64,(?P<data>[A-Za-z0-9+/=]+)|<script\b[^>]*\btype="application/gzip;base64"[^>]*>(?P<gzip>[^<]*)<', re.I)

class DuplicateKey(ValueError): pass
class NotPlainJson(ValueError): pass
class PayloadError(ValueError): pass

strip_public_origin = lambda text: PUBLIC_ORIGIN.sub(lambda m: " " * len(m.group(0)), text)  # noqa: E731
strip_copyright_lines = lambda text: COPYRIGHT_LINE.sub("", text)  # noqa: E731
strip_binary_payloads = lambda text: re.sub(r";base64,[A-Za-z0-9+/=]{64,}", lambda m: " " * len(m.group(0)), text)  # noqa: E731
redact = lambda s: (t[:1] + "…" * min(len(t) - 1, 3) + f"({len(t)})") if (t := s.strip()) else "(empty)"  # noqa: E731


def load_denylist(path: pathlib.Path) -> list[tuple[str, re.Pattern]]:
    if not path.is_file(): raise SystemExit(f"✗ denylist not found: {path}. Refusing to report clean without one.")  # noqa: E701
    rules = []
    for n, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"): continue  # noqa: E701
        label, sep, rx = line.partition("\t")
        try: rules.append(((label if sep else "term").strip(), re.compile((rx if sep else line).strip(), re.I)))  # noqa: E701
        except re.error as exc: raise SystemExit(f"✗ denylist line {n} is not a valid regex: {exc}")  # noqa: E701
    if not rules: raise SystemExit(f"✗ denylist is empty: {path}. Refusing to report clean.")  # noqa: E701
    return rules


def list_files(root: pathlib.Path) -> list[str]:
    if (root / ".git").exists():
        out = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True, env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")})
        if out.returncode != 0: raise SystemExit(f"✗ git ls-files failed in {root}: {out.stderr.decode().strip()}")  # noqa: E701
        return [p for p in out.stdout.decode().split("\0") if p]
    return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file() and ".git" not in p.relative_to(root).parts)


def strip_attribution(text: str) -> str:
    out, pos = [], 0
    while (s := text.find(ATTRIBUTION_START, pos)) != -1 and (e := text.find(ATTRIBUTION_END, s)) != -1:
        e += len(ATTRIBUTION_END); out.extend((text[pos:s], "\n" * text.count("\n", s, e))); pos = e  # noqa: E702
    return "".join((*out, text[pos:]))


def _strings(node) -> list[str]:
    if isinstance(node, str): return [node]  # noqa: E701
    if isinstance(node, dict): return [t for k, v in node.items() for t in (k, *_strings(v))]  # noqa: E701
    return [t for v in node for t in _strings(v)] if isinstance(node, list) else []


def _no_duplicates(pairs: list[tuple[str, object]]) -> dict:
    keys = [k for k, _ in pairs]
    if any(keys.count(k) > 1 for k in set(keys)): raise DuplicateKey("duplicate key")  # noqa: E701
    return dict(pairs)


def manifest_subjects(rel: str, text: str) -> tuple[str, str] | None:
    if (path := JSON_ATTRIBUTION.get(rel)) is None: return None  # noqa: E701
    try:
        doc = json.loads(text, object_pairs_hook=_no_duplicates, parse_constant=lambda n: (_ for _ in ()).throw(ValueError(f"not JSON: {n}")))
        parent, value = doc, ""
        for key in path[:-1]: parent = parent.get(key) if isinstance(parent, dict) else None  # noqa: E701
        if isinstance(parent, dict) and isinstance(parent.get(path[-1]), str): value, parent[path[-1]] = parent[path[-1]], ""  # noqa: E701
        decoded = "\n".join(_strings(doc))
    except (ValueError, RecursionError) as exc:
        raise NotPlainJson(rel) from exc
    raw = text
    for form in ({json.dumps(value), json.dumps(value, ensure_ascii=False)} if value else ()): raw = raw.replace(form, '""')  # noqa: E701
    return raw, decoded


def payload_subjects(text: str, depth: int = 0, budget: list[int] | None = None) -> list[str]:
    budget, matches = [MAX_PAYLOAD_BYTES] if budget is None else budget, list(PAYLOAD.finditer(text))
    if matches and depth >= 5: raise PayloadError("payload nesting exceeds five levels")  # noqa: E701
    children, masked = [], text
    for idx, m in reversed(list(enumerate(matches, 1))):
        kind = next(k for k in ("live", "data", "gzip") if m.group(k) is not None)
        chunk = m.group(kind)
        if chunk.startswith("{{") and chunk.endswith("}}"): continue  # noqa: E701
        if kind == "live" and not chunk.startswith("gzip:"): raise PayloadError(f"live payload {idx} is not marked as gzip")  # noqa: E701
        enc = re.sub(r"\s+", "", chunk[5:] if kind == "live" else chunk)
        if len(enc) > (budget[0] + 2) * 4 // 3 + 4: raise PayloadError(f"payload {idx} exceeds the size budget")  # noqa: E701
        try: raw = base64.b64decode(enc, validate=True)  # noqa: E701
        except (ValueError, binascii.Error) as exc: raise PayloadError(f"payload {idx} is not valid base64") from exc  # noqa: E701
        if kind in ("gzip", "live"):
            try:
                with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream: raw = stream.read(budget[0] + 1)  # noqa: E701
            except (OSError, EOFError, zlib.error) as exc: raise PayloadError(f"gzip payload {idx} does not inflate") from exc  # noqa: E701
        budget[0] -= len(raw)
        if budget[0] < 0: raise PayloadError(f"payload {idx} exceeds the inflated file budget")  # noqa: E701
        st, en = m.span(kind)
        masked = masked[:st] + re.sub(r"[^\n]", " ", chunk) + masked[en:]
        if kind == "data" and (raw.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF87a", b"GIF89a", b"\0\0\1\0")) or (raw.startswith(b"RIFF") and raw[8:12] == b"WEBP")): continue  # noqa: E701
        try: inner = raw.decode("utf-8") if kind != "gzip" else raw.decode("utf-8", errors="replace")  # noqa: E701
        except UnicodeDecodeError as exc: raise PayloadError(f"text payload {idx} is not UTF-8") from exc  # noqa: E701
        children.extend(payload_subjects(inner, depth + 1, budget))
    return [masked, *children]


def scan(root: pathlib.Path, rules) -> tuple[int, list[tuple[str, str, int, str]]]:
    files = list_files(root)
    if not files: raise SystemExit(f"✗ no files in scope under {root}. Refusing to report clean.")  # noqa: E701
    hits: list[tuple[str, str, int, str]] = []
    for rel in files:
        hits.extend((lbl, rel, 0, redact(m.group(0))) for lbl, rx in rules for m in rx.finditer(rel))
        if rel in SELF_TOOLS or not (p := root / rel).is_file(): continue  # noqa: E701
        text = p.read_bytes().decode("utf-8", errors="replace")
        try: subjects = payload_subjects(text) if rel.endswith(".html") else [strip_binary_payloads(text)]  # noqa: E701
        except PayloadError as exc: hits.append(("payload", rel, 1, str(exc))); continue  # noqa: E702
        for s_idx, sub in enumerate(subjects):
            noticed, credited = strip_copyright_lines(sub), strip_attribution(strip_copyright_lines(sub))
            try: manifest = manifest_subjects(rel, sub) if s_idx == 0 else None  # noqa: E701
            except NotPlainJson: manifest = None; hits.append((MANIFEST_SHAPE, rel, 1, "not plain JSON"))  # noqa: E702
            for lbl, rx in rules:
                subj = manifest[0] if (manifest is not None and lbl in JSON_ATTRIBUTION_EXEMPT) else (strip_public_origin(credited) if lbl in ATTRIBUTION_EXEMPT else (strip_public_origin(noticed) if lbl in NOTICE_EXEMPT else sub))
                found = list(rx.finditer(subj))
                hits.extend((lbl, rel, subj.count("\n", 0, m.start()) + 1, redact(m.group(0)) + (" decoded payload" if s_idx else "")) for m in found)
                if manifest is not None and lbl in JSON_ATTRIBUTION_EXEMPT:
                    hits.extend((lbl, rel, 1, redact(m.group(0)) + " decoded") for m in list(rx.finditer(manifest[1]))[len(found):])
    return len(files), hits


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", default=None); ap.add_argument("--denylist", default=os.environ.get("TUN_DENYLIST") or str(DEFAULT_DENYLIST))  # noqa: E702
    args = ap.parse_args(argv)
    root = pathlib.Path(args.root).resolve() if args.root else pathlib.Path(__file__).resolve().parents[1]
    try:
        rules = load_denylist(pathlib.Path(args.denylist).expanduser()) + [(k, re.compile(rx, re.I)) for k, rx in BUILTIN]
        n, hits = scan(root, rules)
    except SystemExit as exc:
        print(exc, file=sys.stderr); return 2  # noqa: E702
    for lbl, rel, ln, shown in hits:
        print(f"  ✗ {lbl:<10} {f'{rel} (path)' if ln == 0 else f'{rel}:{ln}'}  {shown}")
    print("─" * 72 + f"\n{'✓ PASS' if not hits else f'✗ FAIL — {len(hits)} finding(s)'}: checked {n} file(s) against {len(rules)} pattern(s)")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
