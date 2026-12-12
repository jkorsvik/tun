#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""verify_documented.py — run every verify command the examples document, in every engine."""
from __future__ import annotations

import argparse, concurrent.futures, contextlib, io, os, pathlib, re, runpy, shlex, sys, tempfile, traceback

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from verify_standalone_core import ENGINES, add_engines_arg  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
TOOL = re.compile(r"(?:^|/)(?:tools|examples/[^/]+)/(verify_[a-z_]+)\.py$")
SOURCES = ("AGENTS.md", "examples/*/README.md")
VIEWPORTS_TOOL, A11Y_TOOL = "verify_viewports.py", "verify_a11y.py"
# These mutation modes hard-code Chromium even though normal verification takes --engines.
CHROMIUM_ONLY_MUTATIONS = {"verify_editable_document.py", "verify_process_diagram.py", "verify_xlsx_from_file.py"}


def fenced_lines(text: str) -> list[str]:
    out, inside, pending = [], False, ""
    for line in text.splitlines():
        if line.lstrip().startswith("```"): inside = not inside; continue  # noqa: E702
        if not inside: continue  # noqa: E701
        line = pending + line.strip()
        if line.endswith("\\"): pending = line[:-1].rstrip() + " "; continue  # noqa: E702
        pending = ""; out.append(line)  # noqa: E702
    return out


def commands(root: pathlib.Path = ROOT) -> list[tuple[pathlib.Path, pathlib.Path, list[str]]]:
    found = []
    for pattern in SOURCES:
        for doc in sorted(root.glob(pattern)):
            for line in fenced_lines(doc.read_text(encoding="utf-8")):
                try: words = shlex.split(line, comments=True)  # noqa: E701
                except ValueError: continue  # noqa: E701
                if (at := next((i for i, w in enumerate(words) if TOOL.search(w)), None)) is not None:
                    found.append((doc, doc.parent if words[at].startswith("../") else root, words[at:]))
    return found


def set_flag(args: list[str], flag: str, value: str) -> None:
    if flag not in args: args += [flag, value]  # noqa: E701
    elif (i := args.index(flag)) + 1 < len(args): args[i + 1] = value  # noqa: E701
    else: args.append(value)  # noqa: E701


def failure_detail(output: str, root: pathlib.Path = ROOT) -> str:
    lines = output.strip().splitlines()
    engine = [ln.strip() for ln in lines if ln.lstrip().startswith("· ")][-1:]
    frames = [ln.strip() for ln in lines if ln.lstrip().startswith('File "') and str(root) in ln and "site-packages" not in ln]
    return "\n      ".join(engine + frames[-4:] + lines[-12:])


def _init_doc_worker() -> None:
    if (d := str(ROOT / "tools")) not in sys.path: sys.path.insert(0, d)  # noqa: E701
    import pw_pool
    pw_pool.activate()


def _exec_tool(tool_str: str, args: list[str], cwd_str: str) -> tuple[int, str]:
    buf, saved = io.StringIO(), (os.getcwd(), sys.argv[:], sys.path[:])
    try:
        os.chdir(cwd_str)
        if (td := str(pathlib.Path(tool_str).parent)) not in sys.path: sys.path.insert(0, td)  # noqa: E701
        sys.argv = [tool_str, *args]
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            try: runpy.run_path(tool_str, run_name="__main__"); code = 0  # noqa: E702
            except SystemExit as exc: code = 0 if exc.code in (None, 0) else (exc.code if isinstance(exc.code, int) else 1)  # noqa: E701
            except BaseException: traceback.print_exc(); code = 1  # noqa: E702
    finally:
        os.chdir(saved[0]); sys.argv = saved[1]; sys.path[:] = saved[2]  # noqa: E702
        if "pw_pool" in sys.modules and sys.modules["pw_pool"]._PW_INSTANCE is not None:
            sys.modules["pw_pool"]._PW_INSTANCE.stop()
    return code, buf.getvalue()


def _job_key(tool_str: str, args: list[str], cwd_str: str) -> tuple[str, tuple[str, ...], str]:
    """Canonical key for deduplicating identical documented commands across READMEs."""
    norm: list[str] = []
    skip_next = False
    for a in args:
        if skip_next:
            skip_next = False
            continue
        if a in ("--out", "--output"):
            skip_next = True
            continue
        norm.append(a)
    return (tool_str, tuple(norm), cwd_str)


def _prepare(doc, cwd, argv, engines, tmp: pathlib.Path, n: int):
    tool, args = (cwd / argv[0]).resolve(), list(argv[1:])
    if not tool.is_file(): return "FAIL", f"{doc.relative_to(ROOT)} documents {argv[0]}, which does not exist", None, None  # noqa: E701
    if artefacts := [a for a in args if a.endswith(".html")]:
        target = (cwd / artefacts[0]).resolve()
        if ROOT / "examples" not in target.parents: return "SKIP", f"template path {artefacts[0]}", None, None  # noqa: E701
        if not target.is_file(): return "FAIL", f"{doc.relative_to(ROOT)} documents {artefacts[0]}, which does not exist", None, None  # noqa: E701
    elif ROOT / "examples" not in tool.parents:
        return "SKIP", "no .html argument", None, None
    else:
        target = None
    if "--mutation-check" in args and tool.name in CHROMIUM_ONLY_MUTATIONS and "chromium" not in engines:
        return "SKIP", "mutation-check runs on chromium engine", target, None
    for flag in ("--out", "--output"):
        if flag in args: set_flag(args, flag, str(tmp / f"out-{n}"))  # noqa: E701
    if tool.name in (VIEWPORTS_TOOL, "verify_dashboard.py", "verify_standalone_core.py") and "--no-screenshots" not in args:
        args.append("--no-screenshots")
    set_flag(args, "--engines", ",".join(engines))
    return "RUN", "", target, (str(tool), args, str(cwd))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_engines_arg(ap, default=ENGINES)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--skip-a11y", action="store_true", help="skip the Chromium accessibility sweep")
    args, found = ap.parse_args(argv), commands()
    print(f"documented verify commands: {len(found)} in {', '.join(SOURCES)}" + "".join(f"\n  {d.relative_to(ROOT)}: {' '.join(w)}" for d, _, w in found))
    if not found: print("✗ FAIL: found no documented verify command, so nothing was checked"); return 1  # noqa: E702
    if args.list: return 0  # noqa: E701

    before_shots = set((ROOT / "examples").rglob("*.verify*.png"))
    print(f"\nrunning each in {', '.join(args.engines)}\n" + "─" * 62, flush=True)
    cpus = os.cpu_count() or 2
    workers = max(2, min(4, cpus)) if len(args.engines) == 1 else max(4, min(6, cpus * 2))
    counts, swept = {"PASS": 0, "FAIL": 0, "SKIP": 0}, {}
    with tempfile.TemporaryDirectory() as td, concurrent.futures.ProcessPoolExecutor(max_workers=max(1, workers), initializer=_init_doc_worker) as pool:
        tmp = pathlib.Path(td)
        prepared = [_prepare(d, c, w, args.engines, tmp, n) for n, (d, c, w) in enumerate(found)]
        mut_ix = {i for i, (_, _, w) in enumerate(found) if "--mutation-check" in w}
        key_to_fut: dict[tuple[str, tuple[str, ...], str], concurrent.futures.Future] = {}
        futs: dict[int, concurrent.futures.Future] = {}
        for i, (st, _, _, job) in enumerate(prepared):
            if st != "RUN" or job is None or i in mut_ix:
                continue
            k = _job_key(*job)
            if k not in key_to_fut:
                key_to_fut[k] = pool.submit(_exec_tool, *job)
            futs[i] = key_to_fut[k]
        results_map = {i: fut.result(timeout=600) for i, fut in futs.items()}
        mut_results: dict[tuple[str, tuple[str, ...], str], tuple[int, str]] = {}
        for i in sorted(mut_ix):
            st, _, _, job = prepared[i]
            if st == "RUN" and job is not None:
                k = _job_key(*job)
                if k not in mut_results:
                    mut_results[k] = pool.submit(_exec_tool, *job).result(timeout=600)
                results_map[i] = mut_results[k]
        for i, ((doc, _, words), (st, detail, artefact, _)) in enumerate(zip(found, prepared)):
            if st == "RUN":
                rc, out = results_map[i]
                st, lines = ("PASS" if rc == 0 else "FAIL"), out.strip().splitlines()
                detail = (lines[-1] if lines else "(no output)") if rc == 0 else failure_detail(out)
            counts[st] += 1
            print(f"  {st}  {pathlib.Path(words[0]).name} {pathlib.Path(next((w for w in words if w.endswith('.html')), '?')).name}", flush=True)
            if st != "PASS": print(f"      {detail}", flush=True)  # noqa: E701
            if artefact and st != "FAIL": swept[artefact] = str(doc.relative_to(ROOT))  # noqa: E701

        declared = {(c / next(w for w in words if w.endswith(".html"))).resolve() for _, c, words in found if pathlib.Path(words[0]).name == VIEWPORTS_TOOL}
        outstanding = {a: d for a, d in swept.items() if a not in declared and a.is_file()}
        vp_tool, a11y_tool = ROOT / "tools" / VIEWPORTS_TOOL, ROOT / "tools" / A11Y_TOOL
        if not vp_tool.is_file() or not a11y_tool.is_file():
            print("\n✗ FAIL: viewport or a11y tool missing"); return 1  # noqa: E702
        vp_futs = [(a, d, pool.submit(_exec_tool, str(vp_tool), [str(a), "--engines", ",".join(args.engines), "--out", str(tmp / f"vp-{n}"), "--quiet", "--no-screenshots"], str(ROOT)))
                   for n, (a, d) in enumerate(sorted(outstanding.items()))]
        run_a11y = not args.skip_a11y and "chromium" in args.engines
        a11y_items = [(a, d) for a, d in sorted(swept.items()) if a.is_file()] if run_a11y else []
        a11y_futs = [(a, d, pool.submit(_exec_tool, str(a11y_tool), [str(a), "--engines", "chromium", "--quiet"], str(ROOT))) for a, d in a11y_items]

        def drain(header: str, tool_name: str, note: str, jobs):
            print(header); checked = failed = 0  # noqa: E702
            for art, doc, fut in jobs:
                rc, out = fut.result(); checked += 1; failed += rc != 0  # noqa: E702
                print(f"  {'PASS' if rc == 0 else 'FAIL'}  {tool_name} {art.name}   ({note}; documented by {doc})")
                if rc != 0: print(f"      {failure_detail(out)}")  # noqa: E701
            return checked, failed

        checked, vfailed = drain(f"\nviewports: {len(outstanding)} artefact(s) no README sweeps, at the default floor", VIEWPORTS_TOOL, "floor 14 px, default", vp_futs)
        if run_a11y:
            achecked, afailed = drain(f"\naccessibility: {len(a11y_items)} verified artefact(s), six rules each", A11Y_TOOL, "chromium, six rules", a11y_futs)
        else:
            achecked, afailed = 0, 0
            print("\naccessibility: skipped (runs on chromium engine)")

    for shot in set((ROOT / "examples").rglob("*.verify*.png")) - before_shots: shot.unlink(missing_ok=True)  # noqa: E701
    print("─" * 62 + f"\n{counts['PASS']} passed, {counts['FAIL']} failed, {counts['SKIP']} skipped; viewports swept {checked}, {vfailed} failed; accessibility swept {achecked}, {afailed} failed")
    if counts["PASS"] == 0: print("✗ FAIL: no documented command actually ran"); return 1  # noqa: E702
    return 1 if (counts["FAIL"] or vfailed or afailed) else 0


if __name__ == "__main__":
    sys.exit(main())
