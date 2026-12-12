# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shared page-assembly plumbing for interactive Tún HTML builders.

Consolidates the repeated template preparation (tokens + brand + i18n),
feedback-link construction with uniform error handling, and output writing
with Tier 1 size-budget enforcement across interactive builders.
"""
from __future__ import annotations

import argparse
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import build_size  # noqa: E402
import feedback_link  # noqa: E402
import i18n  # noqa: E402
import tun_brand  # noqa: E402
import tun_tokens  # noqa: E402
from tun_core import die  # noqa: E402
from tun_tokens import strip_css_comments  # noqa: E402


def load_token_css(*, auto_dark: bool = True) -> str:
    """Return stripped CSS custom-property tokens ready to inline into a template."""
    css, _ = tun_tokens.load_token_css(auto_dark=auto_dark)
    return strip_css_comments(css)


def prepare_template(template_path: pathlib.Path, args: argparse.Namespace,
                     t: dict[str, str], *, auto_dark: bool = True) -> tuple[str, str]:
    """Load a template, apply brand hooks and i18n, and return (template_text, token_css)."""
    token_css = load_token_css(auto_dark=auto_dark)
    raw = tun_brand.prepare(template_path.read_text(encoding="utf-8"), args)
    return i18n.apply(raw, t), token_css


def make_feedback(args: argparse.Namespace, *, title: str, built: str, source: str) -> str:
    """Build the optional feedback-link block, dying cleanly on invalid --feedback-to."""
    target = getattr(args, "feedback_to", "")
    if not target:
        return ""
    try:
        return feedback_link.block(target, title=title, built=built, source=source, lang=args.lang)
    except ValueError as exc:
        die(f"--feedback-to: {exc}")


def write_page(out: pathlib.Path, page: str | bytes, *, max_bytes: int = 0,
               max_bytes_msg: str = "", extra_mb: float = 0.0) -> float:
    """Write UTF-8 HTML to `out`, enforce optional hard ceiling + Tier 1 size budget."""
    data = page if isinstance(page, bytes) else page.encode("utf-8")
    if max_bytes and len(data) > max_bytes:
        die(max_bytes_msg or f"{out} is {len(data) / 1048576:.1f} MB, over the {max_bytes // 1048576} MB limit.")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    return build_size.enforce(out, extra_mb=extra_mb)
