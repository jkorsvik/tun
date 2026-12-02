#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Process-local Playwright browser pool for batch verification and test workers."""
from __future__ import annotations

import atexit
from typing import Any

_ACTIVE, _REAL_SYNC_PW, _PW_INSTANCE = False, None, None
_BROWSERS: dict[tuple[str, str], Any] = {}


def _close_contexts(browser: Any) -> None:
    for ctx in list(browser.contexts):
        try: ctx.close()  # noqa: E701
        except Exception: pass  # noqa: E701


class _PooledBrowser:
    def __init__(self, browser: Any) -> None: self._browser = browser  # noqa: E704
    def close(self) -> None: _close_contexts(self._browser)  # noqa: E704
    def __enter__(self) -> "_PooledBrowser": return self  # noqa: E704
    def __exit__(self, *_: object) -> None: self.close()  # noqa: E704
    def __getattr__(self, name: str) -> Any: return getattr(self._browser, name)  # noqa: E704


class _PooledBrowserType:
    def __init__(self, name: str, btype: Any) -> None: self._name, self._btype = name, btype  # noqa: E704
    def __getattr__(self, name: str) -> Any: return getattr(self._btype, name)  # noqa: E704
    def launch(self, **kwargs: Any) -> _PooledBrowser:
        key = (self._name, repr(sorted(kwargs.items())))
        browser = _BROWSERS.get(key)
        if browser is None or not browser.is_connected(): browser = _BROWSERS[key] = self._btype.launch(**kwargs)  # noqa: E701
        else: _close_contexts(browser)  # noqa: E701
        return _PooledBrowser(browser)


class _PooledPlaywright:
    def __init__(self, pw: Any) -> None:
        self._pw = pw
        self.chromium, self.firefox, self.webkit = (_PooledBrowserType(n, getattr(pw, n)) for n in ("chromium", "firefox", "webkit"))
    def stop(self) -> None:
        for b in list(_BROWSERS.values()): _close_contexts(b)  # noqa: E701
    def __getattr__(self, name: str) -> Any: return getattr(self._pw, name)  # noqa: E704


class _PooledContextManager:
    def start(self) -> _PooledPlaywright: return self.__enter__()  # noqa: E704
    def __enter__(self) -> _PooledPlaywright:
        global _PW_INSTANCE
        if _PW_INSTANCE is None: _PW_INSTANCE = _PooledPlaywright(_REAL_SYNC_PW().start())  # noqa: E701
        return _PW_INSTANCE
    def __exit__(self, *_: object) -> None:
        if _PW_INSTANCE is not None: _PW_INSTANCE.stop()  # noqa: E701


def shutdown() -> None:
    global _PW_INSTANCE
    for b in list(_BROWSERS.values()):
        try: b.close()  # noqa: E701
        except Exception: pass  # noqa: E701
    _BROWSERS.clear()
    if _PW_INSTANCE is not None:
        try: _PW_INSTANCE._pw.stop()  # noqa: E701
        except Exception: pass  # noqa: E701
        _PW_INSTANCE = None


def activate() -> bool:
    global _ACTIVE, _REAL_SYNC_PW
    if _ACTIVE: return True  # noqa: E701
    try: import playwright.sync_api as sync_api  # noqa: E701
    except ImportError: return False  # noqa: E701
    _REAL_SYNC_PW, sync_api.sync_playwright = sync_api.sync_playwright, lambda: _PooledContextManager()
    atexit.register(shutdown); _ACTIVE = True; return True  # noqa: E702
