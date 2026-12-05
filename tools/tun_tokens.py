#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""tun_tokens.py — resolve, validate and load the token CSS a build inlines."""
from __future__ import annotations

import json, os, pathlib, re, sys

REPO = pathlib.Path(__file__).resolve().parents[1]
PLUGINS_DIR, CORE_TOKENS = REPO / "plugins", REPO / "tools" / "tokens"
NEUTRAL_PALETTE = CORE_TOKENS / "palette-neutral.css"
REQUIRED_SLOTS = (
    "--palette-ink", "--palette-surface", "--palette-primary", "--palette-primary-dark",
    "--palette-primary-darkest", "--palette-primary-on-dark", "--palette-accent",
    "--palette-accent-light", "--palette-on-dark",
)
CORE_TOKEN_ORDER = ("status-semantic.css", "theme-light.css", "theme-dark.css")
_DARK_SELECTOR, _AUTO_SELECTOR = ':root[data-theme="dark"]', ":root:not([data-theme])"
_COMMENT = re.compile(r"/\*.*?\*/", re.S)
_BLOCK = re.compile(r"([^{}]+)\{([^{}]*)\}", re.S)
_DECL = re.compile(r"(--[a-zA-Z0-9-]+)\s*:\s*([^;]+)")
_TOKEN_CACHE: dict[tuple, tuple[str, str]] = {}
_STRIP_CACHE: dict[str, str] = {}


class TokenError(SystemExit):
    def __init__(self, message: str) -> None:
        super().__init__(f"token error: {message}")


def rel(path: pathlib.Path) -> str:
    try: return str(path.relative_to(REPO))  # noqa: E701
    except ValueError: return str(path)  # noqa: E701


def discover_plugins() -> list[dict]:
    if not PLUGINS_DIR.is_dir(): return []  # noqa: E701
    found: list[dict] = []
    for manifest in sorted(PLUGINS_DIR.glob("*/manifest.json")):
        try: data = json.loads(manifest.read_text(encoding="utf-8"))  # noqa: E701
        except (OSError, json.JSONDecodeError) as exc: raise TokenError(f"{rel(manifest)} is not readable JSON: {exc}")  # noqa: E701
        data["_dir"], data["_manifest"] = manifest.parent, manifest
        found.append(data)
    return sorted(found, key=lambda d: str(d.get("id", d["_dir"].name)))


def palette_path(prefer_plugin: bool = False, palette: str | None = None) -> tuple[pathlib.Path, str]:
    env = os.environ.get("TUN_PALETTE")
    if override := env or palette:
        label = f"TUN_PALETTE={override}" if env else f"spec:{override}"
        path = pathlib.Path(override)
        if not path.is_absolute(): path = REPO / override  # noqa: E701
        if not path.is_file():
            raise TokenError(f"{label!r} does not exist (looked at {rel(path)}).\n  Unset it to use core's neutral palette, or give a path relative to the repository root.")
        return path, label
    providers = [p for p in discover_plugins() if "tokens" in (p.get("provides") or [])] if prefer_plugin else []
    if len(providers) > 1:
        names = ", ".join(str(p.get("id", p["_dir"].name)) for p in providers)
        raise TokenError(f"{len(providers)} plugins provide tokens ({names}); exactly one may.")
    if providers:
        plugin = providers[0]
        if not (palette_rel := (plugin.get("tokens") or {}).get("palette")):
            raise TokenError(f"plugin {plugin.get('id')!r} declares provides:[tokens] but its manifest has no tokens.palette path ({rel(plugin['_manifest'])})")
        if not (path := plugin["_dir"] / palette_rel).is_file():
            raise TokenError(f"plugin {plugin.get('id')!r} points tokens.palette at {palette_rel}, which does not exist under {rel(plugin['_dir'])}")
        return path, f"plugin:{plugin.get('id')}"
    if not NEUTRAL_PALETTE.is_file():
        raise TokenError(f"core's neutral palette is missing ({rel(NEUTRAL_PALETTE)}).")
    return NEUTRAL_PALETTE, "core:neutral"


def provenance_label(source: str) -> str:
    for prefix in ("TUN_PALETTE=", "spec:"):
        if not source.startswith(prefix): continue  # noqa: E701
        given = pathlib.Path(source[len(prefix):])
        full = pathlib.Path(os.path.normpath(given if given.is_absolute() else REPO / given))
        try: return prefix + full.relative_to(REPO).as_posix()  # noqa: E701
        except ValueError: pass  # noqa: E701
        try: home_parts = set(pathlib.Path.home().parts)  # noqa: E701
        except RuntimeError: home_parts = set()  # noqa: E701
        parent = full.parent.name
        return f"{prefix}…/{f'{parent}/{full.name}' if parent and parent not in home_parts else full.name}"
    return source


missing_slots = lambda css: [s for s in REQUIRED_SLOTS if f"{s}:" not in css]  # noqa: E731


def validate_palette(css: str, source: str) -> None:
    if missing := missing_slots(css):
        raise TokenError(f"palette from {source} does not define {len(missing)} required slot(s):\n"
                         + "".join(f"    {s}\n" for s in missing)
                         + f"  An undefined slot leaves an unresolved var(). All {len(REQUIRED_SLOTS)} slots are in docs/22-plugin-contract.md and tools/tun_tokens.py.")


def dark_declarations(css: str) -> list[tuple[str, str]]:
    body_text = ""
    for sel, body in _BLOCK.findall(_COMMENT.sub("", css)):
        if _DARK_SELECTOR in {p.strip() for p in sel.split(",")}: body_text = body  # noqa: E701
    return [(n, v.strip()) for n, v in _DECL.findall(body_text)]


def auto_dark_css(css: str | None = None) -> str:
    if css is None: css = (CORE_TOKENS / "theme-dark.css").read_text(encoding="utf-8")  # noqa: E701
    if not (decls := dark_declarations(css)):
        raise TokenError(f"{_DARK_SELECTOR} declares nothing in theme-dark.css")
    body = "".join(f"    {n}: {v};\n" for n, v in decls)
    return ("/* Generated by tun_tokens.auto_dark_css() from theme-dark.css: the same\n"
            "   declarations, applied when the reader's system asks for dark and they have\n"
            "   chosen no theme of their own. Do not edit here; edit theme-dark.css. */\n"
            f"@media screen and (prefers-color-scheme: dark){{\n  {_AUTO_SELECTOR}{{\n{body}  }}\n}}\n")


def load_token_css(core_files: tuple[str, ...] = CORE_TOKEN_ORDER, prefer_plugin: bool = False,
                   palette: str | None = None, auto_dark: bool = False) -> tuple[str, str]:
    path, source = palette_path(prefer_plugin=prefer_plugin, palette=palette)
    files = [CORE_TOKENS / name for name in core_files]
    for f in files:
        if not f.is_file(): raise TokenError(f"core token file missing: {rel(f)}")  # noqa: E701
    if auto_dark and "theme-dark.css" not in core_files:
        raise TokenError("auto_dark needs theme-dark.css among core_files")
    key = (str(path), path.stat().st_mtime_ns, source, core_files, auto_dark, tuple((str(f), f.stat().st_mtime_ns) for f in files))
    if (hit := _TOKEN_CACHE.get(key)) is not None: return hit  # noqa: E701
    palette_css = path.read_text(encoding="utf-8")
    validate_palette(palette_css, source)
    parts = [palette_css, *(f.read_text(encoding="utf-8") for f in files)]
    if auto_dark: parts.append(auto_dark_css(parts[1 + core_files.index("theme-dark.css")]))  # noqa: E701
    res = ("\n".join(parts), source)
    _TOKEN_CACHE[key] = res
    return res


def strip_css_comments(css: str) -> str:
    if (hit := _STRIP_CACHE.get(css)) is not None: return hit  # noqa: E701
    out = "\n".join(ln.rstrip() for ln in _COMMENT.sub("", css).splitlines() if ln.strip())
    if len(_STRIP_CACHE) < 32: _STRIP_CACHE[css] = out  # noqa: E701
    return out


def main() -> int:
    if "--list" in sys.argv:
        plugins = discover_plugins()
        print("no plugins installed (plugins/ absent or empty)" if not plugins else
              "\n".join(f"{p.get('id'):<12} provides={p.get('provides')} private={p.get('private', False)} {p['_manifest'].relative_to(REPO)}" for p in plugins))
        return 0
    path, source = palette_path(prefer_plugin="--prefer-plugin" in sys.argv)
    missing = missing_slots(path.read_text(encoding="utf-8"))
    print(f"active palette : {rel(path)}\nresolved via   : {source}\nrequired slots : {len(REQUIRED_SLOTS)}")
    if missing: print(f"MISSING ({len(missing)})   : {', '.join(missing)}"); return 1  # noqa: E702
    print("all required slots defined")
    return 0


if __name__ == "__main__":
    sys.exit(main())
