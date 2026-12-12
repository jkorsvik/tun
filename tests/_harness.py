# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shared fast test harness for Tún verification suites."""
from __future__ import annotations

import contextlib
import importlib
import importlib.util
import inspect
import io
import itertools
import os
import pathlib
import re
import subprocess
import sys
import types
from collections.abc import Mapping
from typing import Any, Sequence

ROOT = pathlib.Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
PIN = "1792836000"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

_MODULES: dict[pathlib.Path, types.ModuleType] = {}
_CODE_CACHE: dict[tuple[pathlib.Path, int, int], types.CodeType] = {}
_FRESH_SEQ = itertools.count(1)
_REAL_SUBPROCESS_RUN = subprocess.run
_MISSING = object()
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


def has_playwright() -> bool:
    """True when Playwright can actually be imported (handles PYTHONPATH shims)."""
    try:
        importlib.import_module("playwright.sync_api")
        return True
    except ImportError:
        return False


def _load_script(script: pathlib.Path) -> types.ModuleType:
    resolved = script.resolve()
    mod = _MODULES.get(resolved)
    if mod is not None:
        return mod
    existing = sys.modules.get(resolved.stem)
    existing_file = getattr(existing, "__file__", None)
    if existing is not None and existing_file and pathlib.Path(existing_file).resolve() == resolved:
        _MODULES[resolved] = existing
        return existing
    spec = importlib.util.spec_from_file_location(f"_tun_tool_{resolved.stem}", resolved)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod.__name__] = mod
    spec.loader.exec_module(mod)
    _MODULES[resolved] = mod
    return mod


def _load_tool(tool_name: str) -> types.ModuleType:
    fname = tool_name if tool_name.endswith(".py") else f"{tool_name}.py"
    return _load_script(TOOLS / fname)


def _compile_cached(script: pathlib.Path) -> types.CodeType:
    resolved = script.resolve()
    st = resolved.stat()
    key = (resolved, st.st_mtime_ns, st.st_size)
    code_obj = _CODE_CACHE.get(key)
    if code_obj is None:
        code_obj = compile(resolved.read_text(encoding="utf-8"), str(script), "exec")
        _CODE_CACHE[key] = code_obj
    return code_obj


def _exit_code(exc: SystemExit) -> int:
    if exc.code is None:
        return 0
    if isinstance(exc.code, int):
        return int(exc.code)
    sys.stderr.write(f"{exc.code}\n")
    return 1


def run_script_inproc(
    script: pathlib.Path | str,
    argv: Sequence[str] = (),
    *,
    cwd: pathlib.Path | str | None = None,
    env: Mapping[str, str] | None = None,
    extra_env: Mapping[str, str] | None = None,
    fresh: bool = False,
    source: str | None = None,
    capture_stdout: bool = True,
    capture_stderr: bool = True,
    stderr_to_stdout: bool = False,
    devnull_stdout: bool = False,
    devnull_stderr: bool = False,
    patch_tools: bool = False,
    module_overrides: Mapping[str, Any] | None = None,
    entry: str = "main",
    check: bool = False,
    text: bool = True,
) -> subprocess.CompletedProcess[Any]:
    """Invoke a Python script's entrypoint in-process with full state restoration."""
    script_path = pathlib.Path(script)
    arg_list = [str(a) for a in argv]
    saved_cwd = os.getcwd()
    saved_env = os.environ.copy()
    saved_argv = sys.argv[:]
    saved_path = sys.path[:]
    out_buf = io.StringIO() if (capture_stdout or devnull_stdout) else None
    err_buf = io.StringIO() if (capture_stderr or devnull_stderr) and not stderr_to_stdout else None
    temp_mod_name: str | None = None
    mod: types.ModuleType | None = None
    saved_attrs: dict[str, Any] = {}
    try:
        if env is not None:
            os.environ.clear()
            os.environ.update(env)
        if extra_env:
            os.environ.update(extra_env)
        if cwd is not None:
            os.chdir(cwd)
        sys.argv = [str(script_path), *arg_list]
        ctx_out = contextlib.redirect_stdout(out_buf) if out_buf is not None else contextlib.nullcontext()
        if stderr_to_stdout:
            ctx_err = contextlib.redirect_stderr(out_buf if out_buf is not None else sys.stdout)
        else:
            ctx_err = contextlib.redirect_stderr(err_buf) if err_buf is not None else contextlib.nullcontext()
        ctx_patch = patch_subprocess_for_tools() if patch_tools else contextlib.nullcontext()
        with ctx_patch, ctx_out, ctx_err:
            try:
                if fresh or source is not None:
                    temp_mod_name = f"_tun_fresh_{script_path.stem}_{next(_FRESH_SEQ)}"
                    mod = types.ModuleType(temp_mod_name)
                    mod.__file__ = str(script_path)
                    sys.modules[temp_mod_name] = mod
                    code_obj = (
                        compile(source, str(script_path), "exec")
                        if source is not None
                        else _compile_cached(script_path)
                    )
                    exec(code_obj, mod.__dict__)
                else:
                    mod = _load_script(script_path)
                if module_overrides:
                    for attr, val in module_overrides.items():
                        saved_attrs[attr] = getattr(mod, attr, _MISSING)
                        setattr(mod, attr, val)
                fn = getattr(mod, entry)
                params = [
                    p for p in inspect.signature(fn).parameters.values()
                    if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)
                ]
                rc = fn(list(arg_list)) if params else fn()
                code = int(rc) if isinstance(rc, int) else 0
            except SystemExit as exc:
                code = _exit_code(exc)
    finally:
        if mod is not None and saved_attrs:
            for attr, old in saved_attrs.items():
                if old is _MISSING:
                    delattr(mod, attr)
                else:
                    setattr(mod, attr, old)
        if temp_mod_name is not None:
            sys.modules.pop(temp_mod_name, None)
        os.chdir(saved_cwd)
        os.environ.clear()
        os.environ.update(saved_env)
        sys.argv[:] = saved_argv
        sys.path[:] = saved_path

    out_val: Any = out_buf.getvalue() if capture_stdout and out_buf is not None else None
    err_val: Any = err_buf.getvalue() if capture_stderr and err_buf is not None else None
    if not text:
        out_val = out_val.encode("utf-8") if out_val is not None else None
        err_val = err_val.encode("utf-8") if err_val is not None else None
    cmd_list = [sys.executable, str(script_path), *arg_list]
    if check and code != 0:
        raise subprocess.CalledProcessError(code, cmd_list, output=out_val, stderr=err_val)
    return subprocess.CompletedProcess(cmd_list, code, out_val, err_val)


def _inproc_subprocess_run(cmd: Any, *pos: Any, **kw: Any) -> subprocess.CompletedProcess[Any]:
    if (
        not pos
        and isinstance(cmd, (list, tuple))
        and len(cmd) >= 2
        and str(cmd[0]) == sys.executable
        and not kw.get("shell")
        and kw.get("input") is None
        and kw.get("stdin") in (None, subprocess.DEVNULL)
        and kw.get("stdout") in (None, subprocess.PIPE, subprocess.DEVNULL)
        and kw.get("stderr") in (None, subprocess.PIPE, subprocess.STDOUT, subprocess.DEVNULL)
    ):
        env_kw = kw.get("env")
        if env_kw is None or env_kw.get("PYTHONPATH") == os.environ.get("PYTHONPATH"):
            cwd_kw = pathlib.Path(kw["cwd"]) if kw.get("cwd") is not None else None
            base = cwd_kw if cwd_kw is not None else pathlib.Path.cwd()
            script = (base / str(cmd[1])).resolve()
            if script.parent == TOOLS.resolve() and script.suffix == ".py" and script.is_file():
                cap_all = bool(kw.get("capture_output"))
                cap_out = cap_all or kw.get("stdout") == subprocess.PIPE
                cap_err = cap_all or kw.get("stderr") == subprocess.PIPE
                err_to_out = kw.get("stderr") == subprocess.STDOUT
                devnull_out = kw.get("stdout") == subprocess.DEVNULL
                devnull_err = kw.get("stderr") == subprocess.DEVNULL
                as_text = bool(kw.get("text") or kw.get("universal_newlines") or kw.get("encoding"))
                return run_script_inproc(
                    script,
                    [str(a) for a in cmd[2:]],
                    cwd=cwd_kw,
                    env=env_kw,
                    capture_stdout=cap_out,
                    capture_stderr=cap_err,
                    stderr_to_stdout=err_to_out,
                    devnull_stdout=devnull_out,
                    devnull_stderr=devnull_err,
                    check=bool(kw.get("check")),
                    text=as_text,
                )
    return _REAL_SUBPROCESS_RUN(cmd, *pos, **kw)


@contextlib.contextmanager
def patch_subprocess_for_tools():
    """Intercept subprocess.run calls targeting tools/*.py and execute them in-process."""
    prev = subprocess.run
    subprocess.run = _inproc_subprocess_run
    try:
        yield
    finally:
        subprocess.run = prev


def _builder_env(epoch: str | None, extra_env: Mapping[str, str] | None) -> dict[str, str]:
    merged: dict[str, str] = {"TZ": "UTC"}
    if epoch is not None:
        merged["SOURCE_DATE_EPOCH"] = epoch
    if extra_env:
        merged.update(extra_env)
    return merged


def call_builder(tool_name: str, argv: Sequence[str], *, epoch: str | None = PIN,
                 extra_env: dict[str, str] | None = None) -> RunResult:
    """Run a `tools/build_*.py` entrypoint in-process with captured stdout/stderr."""
    fname = tool_name if tool_name.endswith(".py") else f"{tool_name}.py"
    res = run_script_inproc(TOOLS / fname, argv, extra_env=_builder_env(epoch, extra_env))
    return RunResult(res.returncode, res.stdout or "", res.stderr or "")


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
    res = run_script_inproc(path, argv, source=text, extra_env=_builder_env(epoch, None))
    return RunResult(res.returncode, res.stdout or "", res.stderr or "")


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
