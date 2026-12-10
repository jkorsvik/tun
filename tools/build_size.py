#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""build_size.py — one Tier 1 size budget (warn >20 MB, fail >50 MB) for every builder."""
from __future__ import annotations

import pathlib, sys

SIZE_WARN_MB = 20
SIZE_FAIL_MB = 50


def megabytes(path: pathlib.Path) -> float:
    try:
        return path.stat().st_size / 1_048_576
    except OSError:
        return 0.0


def enforce(path: pathlib.Path, *, extra_mb: float = 0.0) -> float:
    total = megabytes(path) + extra_mb
    if total > SIZE_FAIL_MB:
        print(f"  ✗ FAIL {total:.1f} MB exceeds the {SIZE_FAIL_MB} MB Tier 1 ceiling.\n"
              "    Pre-aggregate the data, or move to Tier 3 (docs/02-architecture.md).", file=sys.stderr)
        sys.exit(2)
    if total > SIZE_WARN_MB:
        print(f"  ⚠ {total:.1f} MB is above the {SIZE_WARN_MB} MB comfort budget — consider pre-aggregating.",
              file=sys.stderr)
    return total
