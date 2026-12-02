#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""feedback_link.py — optional 'Gi tilbakemelding' / 'Give feedback' link for built artefacts."""
from __future__ import annotations

import html, json, pathlib, re, urllib.parse

import i18n, tun_core

PARTIAL = pathlib.Path(__file__).resolve().parents[1] / "templates" / "_feedback-link.html"
FLAG_HELP = ("optional: add a 'Gi tilbakemelding' link that opens a prefilled e-mail "
             "(an address or mailto:) or a new issue (an https:// URL)")
EMAIL = re.compile(r"[^@\s<>\"'?&]+@[^@\s<>\"'?&]+\.[^@\s<>\"'?&]+")


def parse_target(target: str) -> tuple[str, list[str], bool]:
    t = target.strip()
    address = t[len("mailto:"):] if t.lower().startswith("mailto:") else t
    if EMAIL.fullmatch(address):
        return "mailto:" + address, ["subject", "body"], True
    if t.lower().startswith("https://"):
        url = urllib.parse.urlsplit(t)
        if not url.netloc or re.search(r"\s", t):
            raise ValueError(f"{target!r} is not a usable URL")
        if url.fragment:
            raise ValueError(f"{target!r} has a #fragment; give the new-issue URL without it")
        return (t, ["issue[title]", "issue[description]"], False) if "/-/issues" in url.path else (t, ["title", "body"], False)
    raise ValueError(f"{target!r} is neither an e-mail address (or mailto: link) nor an https:// issue URL")


def compose(base: str, keys: list[str], crlf: bool, subject: str, body: str) -> str:
    if crlf:
        body = body.replace("\n", "\r\n")
    sep = "&" if "?" in base else "?"
    subject, body = (urllib.parse.quote(s, safe="") for s in (subject, body))
    return f"{base}{sep}{keys[0]}={subject}&{keys[1]}={body}"


def block(target: str, *, title: str, built: str, source: str, lang: str = i18n.DEFAULT_LANG) -> str:
    base, keys, crlf = parse_target(target)
    t = i18n.load("_feedback-link", lang)
    subject = f"{t['subject']} {title}"
    intro = f"{t['intro_what']}\n\n\n{t['intro_expect']}\n\n\n{t['intro_snapshot']}\n"
    head = intro + "".join(f"{k}: {v}\n" for k, v in ((t["k_artefact"], title), (t["k_built"], built), (t["k_source"], source)))
    config = {"base": base, "keys": keys, "crlf": crlf, "subject": subject, "head": head}
    config_js = json.dumps(config, ensure_ascii=False).replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    static_href = compose(base, keys, crlf, subject, head + f"JavaScript: {t['no']}")
    return (i18n.apply(tun_core.strip_licence_header(PARTIAL.read_text(encoding="utf-8")), t).strip()
            .replace("{{FEEDBACK_HREF}}", html.escape(static_href, quote=True))
            .replace("{{FEEDBACK_CONFIG}}", config_js))
