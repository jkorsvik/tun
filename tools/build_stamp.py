#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""build_stamp.py — the one place a builder reads the clock (honours SOURCE_DATE_EPOCH in UTC)."""
from __future__ import annotations

import datetime as dt, os, pathlib, sys

VAR = "SOURCE_DATE_EPOCH"


def epoch() -> int | None:
    raw = os.environ.get(VAR, "").strip()
    if not raw:
        return None
    if not (raw.isascii() and raw.isdigit()):
        sys.exit(f"error: {VAR} must be a whole number of seconds since 1970, not {raw!r}.\n"
                 "       Unset it to build with the current time.")
    return int(raw)


def _pinned() -> dt.datetime | None:
    e = epoch()
    return None if e is None else dt.datetime.fromtimestamp(e, tz=dt.timezone.utc)


def local(fmt: str = "%Y-%m-%d %H:%M %Z") -> str:
    p = _pinned()
    return p.strftime(fmt) if p is not None else dt.datetime.now().astimezone().strftime(fmt)


def naive(fmt: str = "%Y-%m-%d %H:%M") -> str:
    p = _pinned()
    return p.strftime(fmt) if p is not None else dt.datetime.now().strftime(fmt)


def from_mtime(path, fmt: str = "%Y-%m-%d %H:%M %Z", aware: bool = True) -> str:
    p = _pinned()
    if p is not None:
        return p.strftime(fmt)
    when = dt.datetime.fromtimestamp(pathlib.Path(path).stat().st_mtime)
    return (when.astimezone() if aware else when).strftime(fmt)
