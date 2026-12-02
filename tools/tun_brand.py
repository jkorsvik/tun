#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Offline identity defaults for all Tún builders. Standard library only."""
from __future__ import annotations

import argparse, base64, binascii, html, json, os, pathlib, re, urllib.parse, xml.etree.ElementTree as ET
import tun_tokens

DEFAULT_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" class="logo" viewBox="0 0 160 160" role="img" aria-label="Tún">\n'
    '    <rect x="6" y="6" width="148" height="148" rx="26" fill="none" stroke="#0d2b21" stroke-width="7"/>\n'
    '    <text x="80" y="112" text-anchor="middle" font-family="-apple-system,BlinkMacSystemFont,Segoe UI,Helvetica,Arial,sans-serif"\n'
    '          font-size="86" font-weight="500" fill="#0d2b21" letter-spacing="1">u</text>\n'
    '    <path d="M69 48 l11 12 22 -25" fill="none" stroke="#3f8f3f" stroke-width="9"\n'
    '          stroke-linecap="round" stroke-linejoin="round"/>\n  </svg>'
)
MAX_ICON_BYTES = 256 * 1024
HINT = '<span class="tun-credit"> <a href="https://tun.community" rel="noreferrer">Tún · tun.community</a></span>'
CSS = ('.tun-credit{font-size:inherit;font-weight:400;white-space:normal}'
       '.tun-credit a{color:inherit;text-decoration:underline;text-underline-offset:.15em}'
       '.tun-credit a:hover{color:inherit;text-decoration-thickness:.125em}'
       '.tun-credit a:focus-visible{outline:.125rem solid currentColor;outline-offset:.25rem}')
_SVG_NS = '{http://www.w3.org/2000/svg}'
_SVG_TAGS = {_SVG_NS + n for n in ('svg', 'g', 'defs', 'title', 'desc', 'path', 'rect', 'circle', 'ellipse', 'line',
                                   'polyline', 'polygon', 'text', 'tspan', 'use', 'linearGradient', 'radialGradient', 'stop', 'clipPath', 'mask')}
_MAGICS = ((b'\x89PNG\r\n\x1a\n', 'image/png'), (b'\x00\x00\x01\x00', 'image/x-icon'), (b'GIF87a', 'image/gif'), (b'GIF89a', 'image/gif'), (b'\xff\xd8\xff', 'image/jpeg'))


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument('--favicon', metavar='FILE_OR_DATA_URI', help='inline a local SVG, PNG, ICO, GIF, JPEG or WebP icon; none disables the icon (default: TUN_FAVICON, selected palette plugin assets.favicon, then the Tún square mark)')
    parser.add_argument('--no-tun-hint', action='store_true', help='omit the visible Tún link; keep the Origin Notice')


def plugin_favicon(palette: str | pathlib.Path | None) -> pathlib.Path | None:
    if not palette: return None  # noqa: E701
    p = pathlib.Path(palette).expanduser()
    p = (p if p.is_absolute() else tun_tokens.REPO / p).resolve()
    for folder in p.parents:
        if not (manifest := folder / 'manifest.json').is_file(): continue  # noqa: E701
        try: data = json.loads(manifest.read_text(encoding='utf-8'))  # noqa: E701
        except (OSError, json.JSONDecodeError): continue  # noqa: E701
        if not isinstance(data, dict) or not isinstance(data.get('tokens'), dict): continue  # noqa: E701
        mapped = data['tokens'].get('palette')
        if not isinstance(mapped, str) or (folder / mapped).resolve() != p: continue  # noqa: E701
        assets = data.get('assets', {})
        if not isinstance(assets, dict): raise ValueError('selected plugin assets must be a map')  # noqa: E701
        if (asset := assets.get('favicon')) is None: return None  # noqa: E701
        if not isinstance(asset, str) or not asset: raise ValueError('assets.favicon must name a local file')  # noqa: E701
        target = (folder / asset).resolve()
        if not target.is_relative_to(folder.resolve()): raise ValueError('assets.favicon must stay inside its plugin')  # noqa: E701
        return target
    return None


def validate_svg(raw: bytes) -> None:
    try: text = raw.decode('utf-8-sig')  # noqa: E701
    except UnicodeDecodeError as exc: raise ValueError('favicon SVG must use UTF-8') from exc  # noqa: E701
    if '<?' in re.sub(r'^\s*<\?xml\s[^?]*\?>', '', text) or '<![CDATA[' in text: raise ValueError('favicon SVG must not contain processing instructions or CDATA')  # noqa: E701
    if b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper(): raise ValueError('favicon SVG must not declare entities or a doctype')  # noqa: E701
    try: root = ET.fromstring(raw)  # noqa: E701
    except ET.ParseError as exc: raise ValueError(f'favicon is not valid SVG: {exc}') from exc  # noqa: E701
    if root.tag != _SVG_NS + 'svg' or not root.get('viewBox'): raise ValueError('favicon SVG needs the SVG namespace and a viewBox')  # noqa: E701
    for node in root.iter():
        if node.tag not in _SVG_TAGS: raise ValueError('favicon SVG contains an unsupported active or embedded element')  # noqa: E701
        for k, val in node.attrib.items():
            k = k.rsplit('}', 1)[-1].lower()
            if k.startswith('on') or k in ('base', 'src', 'style'): raise ValueError('favicon SVG contains an active attribute')  # noqa: E701
            if k == 'href' and not val.startswith('#'): raise ValueError('favicon SVG must not fetch resources')  # noqa: E701
            if any(not u.strip().strip('\'"').startswith('#') for u in re.findall(r'url\s*\(([^)]*)\)', val, re.I)) or '@' in val or '\\' in val:
                raise ValueError('favicon SVG must not fetch resources or import CSS')


def image_type(raw: bytes) -> str:
    if len(raw) > MAX_ICON_BYTES or not raw: raise ValueError('favicon must contain 1 to 262144 bytes')  # noqa: E701
    for magic, mime in _MAGICS:
        if raw.startswith(magic): return mime  # noqa: E701
    if raw.startswith(b'RIFF') and raw[8:12] == b'WEBP': return 'image/webp'  # noqa: E701
    validate_svg(raw); return 'image/svg+xml'  # noqa: E702


def favicon_link(value: str | pathlib.Path | None = None, palette: str | pathlib.Path | None = None) -> str:
    chosen = value if value is not None else os.environ.get('TUN_FAVICON')
    if chosen is None: chosen = plugin_favicon(os.environ.get('TUN_PALETTE') or palette)  # noqa: E701
    if chosen is None: raw = DEFAULT_SVG.encode('utf-8')  # noqa: E701
    elif str(chosen) == 'none': return '<link rel="icon" href="data:,">'  # noqa: E701
    elif str(chosen).startswith('data:'):
        header, sep, payload = str(chosen).partition(',')
        if not sep or len(payload) > MAX_ICON_BYTES * 4: raise ValueError('favicon data URI is missing its payload or is too large')  # noqa: E701
        try: raw = base64.b64decode(payload, validate=True) if header.endswith(';base64') else urllib.parse.unquote_to_bytes(payload)  # noqa: E701
        except (ValueError, binascii.Error) as exc: raise ValueError('favicon data URI has invalid encoding') from exc  # noqa: E701
        mime, declared = image_type(raw), header[5:].split(';', 1)[0].lower()
        if declared != mime and not (mime == 'image/x-icon' and declared == 'image/vnd.microsoft.icon'):
            raise ValueError('favicon data URI media type does not match its image')
    else:
        try:
            with pathlib.Path(chosen).expanduser().open('rb') as handle: raw = handle.read(MAX_ICON_BYTES + 1)  # noqa: E701
        except OSError as exc: raise ValueError(f'cannot read favicon: {exc.strerror}') from exc  # noqa: E701
    mime = image_type(raw)
    if mime == 'image/svg+xml': raw = re.sub(rb'<!--.*?-->', b'', raw, flags=re.S).strip(); validate_svg(raw)  # noqa: E702
    uri = ('data:image/svg+xml,' + urllib.parse.quote(raw.decode('utf-8'), safe='') if mime == 'image/svg+xml'
           else f'data:{mime};base64,' + base64.b64encode(raw).decode('ascii'))
    return f'<link rel="icon" type="{mime}" href="{html.escape(uri, quote=True)}">'


def apply(template: str, args: argparse.Namespace | None = None, *, favicon: str | pathlib.Path | None = None,
          no_hint: bool = False, palette: str | pathlib.Path | None = None) -> str:
    if args is not None: favicon, no_hint = args.favicon, args.no_tun_hint  # noqa: E701
    values = {'TUN_FAVICON': favicon_link(favicon, palette), 'TUN_CREDIT': '' if no_hint else HINT, 'TUN_CREDIT_CSS': '' if no_hint else CSS}
    return re.sub(r'\{\{(TUN_FAVICON|TUN_CREDIT|TUN_CREDIT_CSS)\}\}', lambda m: values[m.group(1)], template)


def prepare(template: str, args: argparse.Namespace) -> str:
    try: return apply(template, args)  # noqa: E701
    except ValueError as exc: raise SystemExit(f'error: favicon: {exc}') from exc  # noqa: E701
