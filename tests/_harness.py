# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shared fast test harness for Tún verification suites."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import pathlib
import re
import sys
import types
from typing import Any, Sequence

ROOT = pathlib.Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
PIN = "1792836000"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

_MODULES: dict[str, types.ModuleType] = {}
_HTML_TAGS = re.compile(r"<[^>]+>")


class Suite:
    def __init__(self) -> None:
        self.checks = 0
        self.failures: list[str] = []

    def chk(self, ok: bool, what: str, detail: str = "") -> bool:
        self.checks += 1
        print(f"  {'✓' if ok else '✗'} {what}" + (f"  [{detail}]" if detail and not ok else ""))
        if not ok:
            self.failures.append(what)
        return bool(ok)

    def eq(self, what: str, got: Any, want: Any) -> bool:
        return self.chk(got == want, what, f"got {got!r}, want {want!r}")

    def finish(self) -> int:
        print()
        if self.failures:
            print(f"{self.checks - len(self.failures)} passed, {len(self.failures)} failed")
            for name in self.failures:
                print(f"  - {name}")
            return 1
        print(f"{self.checks} checks passed")
        return 0


class RunResult:
    def __init__(self, returncode: int, stdout: str, stderr: str) -> None:
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr


def _load_tool(tool_name: str) -> types.ModuleType:
    name = tool_name[:-3] if tool_name.endswith(".py") else tool_name
    mod = _MODULES.get(name)
    if mod is None:
        spec = importlib.util.spec_from_file_location(f"_tun_tool_{name}", TOOLS / f"{name}.py")
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        sys.modules[mod.__name__] = mod
        spec.loader.exec_module(mod)
        _MODULES[name] = mod
    return mod


def _invoke(mod: types.ModuleType, path: pathlib.Path, argv: Sequence[str],
            epoch: str | None, extra_env: dict[str, str] | None = None) -> RunResult:
    out_buf, err_buf = io.StringIO(), io.StringIO()
    saved_env, saved_argv = os.environ.copy(), sys.argv[:]
    try:
        os.environ["TZ"] = "UTC"
        if epoch is not None:
            os.environ["SOURCE_DATE_EPOCH"] = epoch
        if extra_env:
            os.environ.update(extra_env)
        sys.argv = [str(path), *argv]
        with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
            try:
                import inspect
                rc = mod.main(list(argv)) if inspect.signature(mod.main).parameters else mod.main()
                code = int(rc) if isinstance(rc, int) else 0
            except SystemExit as exc:
                if isinstance(exc.code, str):
                    err_buf.write(exc.code + "\n")
                code = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 2)
    finally:
        os.environ.clear()
        os.environ.update(saved_env)
        sys.argv = saved_argv
    return RunResult(code, out_buf.getvalue(), err_buf.getvalue())


def call_builder(tool_name: str, argv: Sequence[str], *, epoch: str | None = PIN,
                 extra_env: dict[str, str] | None = None) -> RunResult:
    """Run a `tools/build_*.py` entrypoint in-process with captured stdout/stderr."""
    fname = tool_name if tool_name.endswith(".py") else f"{tool_name}.py"
    return _invoke(_load_tool(tool_name), TOOLS / fname, argv, epoch, extra_env)


def call_mutated(tool_name: str, pairs: Sequence[tuple[str, str]], argv: Sequence[str],
                 *, epoch: str | None = PIN) -> RunResult:
    """Compile a mutated copy of `tools/<tool_name>` in memory and invoke `main()`."""
    fname = tool_name if tool_name.endswith(".py") else f"{tool_name}.py"
    path = TOOLS / fname
    text = path.read_text(encoding="utf-8")
    for old, new in pairs:
        if old not in text:
            raise SystemExit(f"mutation anchor missing in {fname}: {old[:80]!r}")
        text = text.replace(old, new, 1)
    mod = types.ModuleType(f"_mutant_{path.stem}")
    mod.__file__ = str(path)
    exec(compile(text, str(path), "exec"), mod.__dict__)
    return _invoke(mod, path, argv, epoch)


def num(text: str) -> float:
    s = re.sub(r"[\s\u00a0\u2009+]", "", text).replace("\u2212", "-").rstrip("%")
    if "," in s and "." in s:
        dec = "," if s.rindex(",") > s.rindex(".") else "."
        s = s.replace("." if dec == "," else ",", "").replace(dec, ".")
    elif "," in s:
        s = s.replace(",", ".")
    return float(s)


def table_rows(page: str, tbody_index: int = 0) -> list[list[str]]:
    bodies = re.findall(r"<tbody[^>]*>(.*?)</tbody>", page, re.S)
    if tbody_index >= len(bodies):
        return []
    return [[_HTML_TAGS.sub("", c).strip() for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", r, re.S)]
            for r in re.findall(r"<tr[^>]*>(.*?)</tr>", bodies[tbody_index], re.S)]


def check_en_clean(s: Suite, page_en: str, forbidden: Sequence[str] = ()) -> None:
    s.chk('<html lang="en">' in page_en, "the English page sets lang=en")
    leaked = [w for w in ("Kilde:", "Bygget", *forbidden) if w in page_en]
    s.chk(not leaked, "the English page keeps no Norwegian chrome", str(leaked))


def check_svg_layout(s: Suite, page_path: pathlib.Path, wait_sel: str, measure_sel: str,
                     *, clip_sel: str | None = None, widths: Sequence[int] = (1000, 1400),
                     min_px: float = 14.0) -> None:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        s.chk(False, "playwright is installed")
        return
    uri = page_path.resolve().as_uri()
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for w in widths:
            ctx = browser.new_context(viewport={"width": w, "height": 1000})
            view = ctx.new_page()
            view.goto(uri); view.wait_for_selector(wait_sel)
            m = view.evaluate(
                "(sel) => [...document.querySelectorAll(sel)].map(e => { const r = e.getBoundingClientRect();"
                " return {t: e.textContent.trim(), x: r.x, y: r.y, w: r.width, h: r.height,"
                " size: parseFloat(getComputedStyle(e).fontSize)}; })", measure_sel)
            ov = [f"{a['t']}/{b['t']}" for i, a in enumerate(m) for b in m[i + 1:]
                  if a["w"] > 0 and b["w"] > 0 and a["x"] < b["x"] + b["w"] - 0.5 and b["x"] < a["x"] + a["w"] - 0.5
                  and a["y"] < b["y"] + b["h"] - 0.5 and b["y"] < a["y"] + a["h"] - 0.5]
            s.chk(not ov, f"no labels overlap at {w} px", str(ov[:3]))
            if clip_sel:
                cl = view.evaluate("(sel) => [...document.querySelectorAll(sel)]"
                                   ".filter(e => e.getBoundingClientRect().x < -0.5).map(e => e.textContent.trim())", clip_sel)
                s.chk(not cl, f"no label runs off canvas at {w} px", str(cl[:3]))
            small = [x["t"] for x in m if x["w"] > 0 and x["size"] + 0.05 < min_px]
            s.chk(not small, f"every label >= {min_px:g} px at {w} px", str(small[:3]))
            ctx.close()
        browser.close()
