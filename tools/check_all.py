#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Run every gate in parallel and print one verdict."""
from __future__ import annotations

import argparse, concurrent.futures, contextlib, io, os, pathlib, re, runpy, subprocess, sys, tempfile, time, traceback

ROOT = pathlib.Path(__file__).resolve().parents[1]
TESTS, TOOLS, _REAL_ROOT = ROOT / "tests", ROOT / "tools", ROOT
EXTRA = ("tools/check_tree.py", "tools/check_showcase_fresh.py")
FAST = (
    "tools/check_tree.py", "tests/test_row_24_26_checks.py", "tests/test_no_real_data_gate.py",
    "tests/test_core_boundary_gate.py", "tests/test_hooks_are_live.py", "tests/test_token_contract.py",
    "tests/test_findings_index.py", "tests/test_builder_provenance.py", "tests/test_cube_reproducible.py",
    "tests/test_no_old_names.py", "tests/test_skill_frontmatter.py", "tests/test_gate_inputs.py",
    "tests/test_skill_tier_line.py", "tests/test_glossary.py", "tests/test_shared_core.py",
    "tests/test_onboarding.py", "tests/test_docs_readers.py", "tests/test_adrs.py",
    "tests/test_agent_bootstrap.py", "tests/test_licence_headers.py", "tests/test_skill_routes.py",
    "tests/test_token_contrast.py",
)
_FAIL_MARK = re.compile(r"(\u2717|\bFAIL\b|Traceback|Error|error:)")


class Absent(Exception):
    """A gate that the list names is not on disk."""


_OPTIONAL_BROWSER_RE = re.compile(r"\bTUN_NO_BROWSER\b")
_BROWSER_RE = re.compile(
    r"(?:^\s*(?:from|import)\s+playwright\b|\bpw_pool\b|\bcheck_svg_layout\("
    r"|\bverify_a11y\.check\(|\bverify_viewports\.check\("
    r"|\bverify_dashboard\.main\(|\bverify_standalone_core\.main\()",
    re.MULTILINE,
)


def optional_browser(path: pathlib.Path) -> bool:
    """True when a suite uses a browser if available and degrades cleanly under TUN_NO_BROWSER=1."""
    try: src = path.read_text(encoding="utf-8", errors="replace")  # noqa: E701
    except OSError: return False  # noqa: E701
    return bool(_OPTIONAL_BROWSER_RE.search(src))


def browser_need(path: pathlib.Path) -> bool:
    """True when a suite requires Playwright and must be held back under --no-browser."""
    try: src = path.read_text(encoding="utf-8", errors="replace")  # noqa: E701
    except OSError: return False  # noqa: E701
    if _OPTIONAL_BROWSER_RE.search(src):
        return False
    return bool(_BROWSER_RE.search(src))


def uses_browser(path: pathlib.Path) -> bool:
    """True when a suite launches a browser on a browser-enabled run (mandatory or optional)."""
    return browser_need(path) or optional_browser(path)


def resolve(no_browser: bool, fast: bool = False) -> tuple[list[pathlib.Path], list[pathlib.Path]]:
    if fast:
        picked = [ROOT / rel for rel in FAST]
        if absent := [rel for rel, p in zip(FAST, picked) if not p.is_file()]:
            raise Absent(f"always-on gate missing: {', '.join(absent)}")
        return picked, []
    named = [ROOT / rel for rel in EXTRA]
    if absent := [rel for rel, p in zip(EXTRA, named) if not p.is_file()]:
        raise Absent(f"named gate missing: {', '.join(absent)}")
    run, held = [], []
    for p in sorted(TESTS.glob("test_*.py")) + named:
        if p.is_file():
            (held if no_browser and browser_need(p) else run).append(p)
    return run, held


def _init_worker(enable_pw: bool, no_browser: bool = False) -> None:
    for d in (str(_REAL_ROOT / "tools"), str(_REAL_ROOT / "tests")):
        if d not in sys.path: sys.path.insert(0, d)  # noqa: E701
    if no_browser:
        os.environ["TUN_NO_BROWSER"] = "1"
    if enable_pw:
        import pw_pool
        pw_pool.activate()


def _worker_one(path_str: str) -> tuple[str, int, float, str]:
    started, buf, saved = time.monotonic(), io.StringIO(), (os.getcwd(), os.environ.copy(), sys.argv[:], sys.path[:])
    try:
        os.chdir(_REAL_ROOT); sys.argv = [path_str]  # noqa: E702
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            try:
                runpy.run_path(path_str, run_name="__main__"); code = 0  # noqa: E702
            except SystemExit as exc:
                if exc.code in (None, 0): code = 0  # noqa: E701
                elif isinstance(exc.code, int): code = exc.code  # noqa: E701
                else: print(exc.code, file=sys.stderr); code = 1  # noqa: E702
            except BaseException:
                traceback.print_exc(); code = 1  # noqa: E702
    finally:
        os.chdir(saved[0]); os.environ.clear(); os.environ.update(saved[1]); sys.argv = saved[2]; sys.path[:] = saved[3]  # noqa: E702
        if "pw_pool" in sys.modules and sys.modules["pw_pool"]._PW_INSTANCE is not None:
            sys.modules["pw_pool"]._PW_INSTANCE.stop()
    return path_str, code, time.monotonic() - started, buf.getvalue()


def one(python: str, path: pathlib.Path, *, no_browser: bool = False) -> tuple[pathlib.Path, int, float, str]:
    started = time.monotonic()
    env = dict(os.environ, TUN_NO_BROWSER="1") if no_browser else None
    try:
        done = subprocess.run([python, str(path)], cwd=ROOT, capture_output=True, text=True, timeout=1800, env=env)
        code, out = done.returncode, (done.stdout or "") + (done.stderr or "")
    except subprocess.TimeoutExpired: code, out = 124, "timed out after 1800 s"  # noqa: E701
    except OSError as exc: code, out = 127, str(exc)  # noqa: E701
    return path, code, time.monotonic() - started, out


last_lines = lambda text, count=12: "\n".join([ln for ln in text.strip().splitlines() if ln.strip()][-count:])  # noqa: E731


def failing_excerpt(text: str, limit: int = 40) -> str:
    lines = text.strip().splitlines()
    if len(lines) <= limit: return "\n".join(lines)  # noqa: E701
    marked = [ln for ln in lines if _FAIL_MARK.search(ln)][:limit // 2]
    return "\n".join(marked + (["  ..."] if marked else []) + lines[-(limit - len(marked)):])


def keep_log(name: str, text: str) -> pathlib.Path:
    folder = pathlib.Path(tempfile.gettempdir()) / "tun-check-all"
    folder.mkdir(parents=True, exist_ok=True)
    path = (folder / name.replace("/", "__")).with_suffix(".log")
    path.write_text(text, encoding="utf-8")
    return path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no-browser", action="store_true"); ap.add_argument("--fast", action="store_true")  # noqa: E702
    ap.add_argument("--python", default=sys.executable); ap.add_argument("-j", "--jobs", type=int, default=0)  # noqa: E702
    ap.add_argument("-v", "--verbose", action="store_true"); ap.add_argument("--list", action="store_true")  # noqa: E702
    ap.add_argument("--expect", type=int, default=0)
    args = ap.parse_args(argv)
    try: run, held = resolve(args.no_browser, fast=args.fast)  # noqa: E701
    except Absent as exc: print(f"error: {exc}", file=sys.stderr); return 2  # noqa: E702
    if not run:
        print("error: no suites resolved, so this run could not prove anything", file=sys.stderr); return 2  # noqa: E702
    if args.expect and len(run) != args.expect:
        print(f"error: {len(run)} suites resolved, --expect {args.expect}. A suite appeared or vanished; look at what changed.", file=sys.stderr); return 2  # noqa: E702
    if args.list:
        print("\n".join(p.relative_to(ROOT).as_posix() for p in run))
        if held: print(f"# held back ({len(held)} need Playwright): " + ", ".join(p.relative_to(ROOT).as_posix() for p in held))  # noqa: E701
        return 0

    cpus = os.cpu_count() or 2
    explicit_jobs = max(1, args.jobs) if args.jobs > 0 else 0
    static_jobs = explicit_jobs or min(8, max(2, cpus))
    browser_jobs = explicit_jobs or (min(3, cpus - 1) if cpus >= 3 else 2)
    jobs = static_jobs
    _HEAVY = (
        "test_studio.py", "test_explorer.py", "test_showcase.py",
        "test_dark_scheme_gate.py", "test_process_diagram.py",
        "test_tun_cli.py", "test_tun_refresh.py", "test_tun_feedback.py",
        "test_escaping_and_dialogs.py", "test_dashboard_kpis_and_labels.py",
        "test_register.py", "test_build_and_row25_gates.py",
        "test_setup_first_run.py", "test_source_date_epoch.py",
    )
    lpt_key = lambda p: (_HEAVY.index(p.name) if p.name in _HEAVY else len(_HEAVY), -p.stat().st_size)  # noqa: E731
    started, results = time.monotonic(), []
    if ROOT == _REAL_ROOT and os.path.abspath(args.python) == os.path.abspath(sys.executable):
        if args.no_browser:
            static_run, browser_run = sorted(run, key=lpt_key), []
        else:
            static_run = sorted([p for p in run if not uses_browser(p)], key=lpt_key)
            browser_run = sorted([p for p in run if uses_browser(p)], key=lpt_key)
        concurrent_pools = bool(browser_run and static_run and cpus >= 3 and (not explicit_jobs or explicit_jobs >= 2))
        if concurrent_pools:
            budget = explicit_jobs or cpus
            b_workers = min(3, max(1, budget - 1)) if explicit_jobs else browser_jobs
            s_workers = max(1, min(static_jobs, budget - b_workers))
            jobs = b_workers + s_workers
            with contextlib.ExitStack() as stack:
                futs = []
                bpool = stack.enter_context(concurrent.futures.ProcessPoolExecutor(
                    max_workers=b_workers, initializer=_init_worker, initargs=(True, False)))
                futs.extend(bpool.submit(_worker_one, str(p)) for p in browser_run)
                spool = stack.enter_context(concurrent.futures.ProcessPoolExecutor(
                    max_workers=s_workers, initializer=_init_worker, initargs=(False, False)))
                futs.extend(spool.submit(_worker_one, str(p)) for p in static_run)
                for fut in concurrent.futures.as_completed(futs):
                    p_str, code, took, out = fut.result(timeout=1800)
                    results.append((pathlib.Path(p_str), code, took, out))
        else:
            jobs = 0
            for pool_run, use_pw, n_w in ((static_run, False, static_jobs), (browser_run, True, browser_jobs)):
                if not pool_run:
                    continue
                n_w = max(1, n_w)
                jobs = max(jobs, n_w)
                with concurrent.futures.ProcessPoolExecutor(
                        max_workers=n_w, initializer=_init_worker, initargs=(use_pw, args.no_browser)) as pool:
                    for fut in concurrent.futures.as_completed([pool.submit(_worker_one, str(p)) for p in pool_run]):
                        p_str, code, took, out = fut.result(timeout=1800)
                        results.append((pathlib.Path(p_str), code, took, out))
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, static_jobs)) as pool:
            for fut in concurrent.futures.as_completed([pool.submit(one, args.python, p, no_browser=args.no_browser) for p in run]):
                results.append(fut.result())
    elapsed, order_ix, failures = time.monotonic() - started, {p: i for i, p in enumerate(run)}, 0
    results.sort(key=lambda r: order_ix[r[0]])
    for path, code, took, out in results:
        name = path.relative_to(ROOT).as_posix()
        failures += code != 0
        print(f"  {'ok  ' if code == 0 else 'FAIL'} {name:<46} {took:5.1f} s")
        if code != 0:
            print("\n".join("       " + ln for ln in failing_excerpt(out).splitlines()) + f"\n       full output: {keep_log(name, out)}")
        elif args.verbose:
            print("\n".join("       " + ln for ln in last_lines(out, 3).splitlines()))
    print(f"\ncheck_all: {len(results) - failures} passed, {failures} failed, {len(results)} suites in {elapsed:.1f} s ({jobs} at a time, {args.python.rsplit('/', 1)[-1]})")
    if held: print(f"check_all: {len(held)} suite(s) held back by --no-browser: " + ", ".join(p.relative_to(ROOT).as_posix() for p in held))  # noqa: E701
    print("check_all: PASS" if not failures else "check_all: FAIL")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
