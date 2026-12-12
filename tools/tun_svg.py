# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shared SVG, label-budget, and sequential-ramp helpers for Tún builders."""
from __future__ import annotations

import html
import pathlib
import sys
from typing import Sequence

HERE = pathlib.Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from static_page import mix_hex  # noqa: E402
from tun_core import die  # noqa: E402

CHAR_W = 7.4
RAMP = tuple(mix_hex("#ffffff", "#2f5d9e", f) for f in (0.12, 0.32, 0.55, 0.78, 1.00))


def svg_open(
    w: int | float,
    h: int | float,
    prefix: str,
    title: str,
    desc: str,
    *,
    preserve: str = "",
    cls: str = "",
    desc_id: bool = True,
) -> list[str]:
    """Return opening lines of an accessible standalone <svg> element."""
    cls_attr = f' class="{cls}"' if cls else ""
    tid, did = f"{prefix}-t", f"{prefix}-d"
    labelled = f"{tid} {did}" if desc_id else tid
    par_attr = f' preserveAspectRatio="{preserve}"' if preserve else ""
    return [
        f'<svg{cls_attr} viewBox="0 0 {w} {h}" role="img" aria-labelledby="{labelled}"{par_attr}>',
        f'<title id="{tid}">{html.escape(title)}</title>',
        f'<desc id="{did}">{html.escape(desc)}</desc>' if desc_id else f'<desc>{html.escape(desc)}</desc>',
    ]


def check_max_label(
    text: str,
    limit: int,
    where: str,
    *,
    subject: str = "the label",
    sep: str = ",",
    reason: str = "",
) -> None:
    """Refuse a label longer than `limit` characters before it overflows its SVG gutter."""
    if len(text) > limit:
        tail = reason or f"past the {limit} ceiling."
        die(f"{where}: {subject} is {len(text)} characters{sep} {tail}")


def ramp_css(
    bands: Sequence[dict],
    prefix: str,
    *,
    val_cls: str = "",
    indent: str = "",
    dark: bool = False,
) -> str:
    """Emit CSS fill/swatch rules (and optional value-ink rules) for sequential-ramp bands."""
    fk, ik = ("dark", "dark_ink") if dark else ("fill", "ink")
    lines: list[str] = []
    for band in bands:
        n, fill = band["band"], band[fk]
        lines.append(f"{indent}.{prefix}-b{n}{{fill:{fill}}}")
        if val_cls:
            lines.append(f"{indent}.{prefix}-b{n} .{val_cls}{{fill:{band[ik]}}}")
        lines.append(f"{indent}.sw.{prefix}-b{n}{{background:{fill}}}")
    return "\n".join(lines)
