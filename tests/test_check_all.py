#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Verify tools/check_all.py resolves all suites, runs in parallel, and reports truthfully."""
from __future__ import annotations

import contextlib, io, pathlib, sys, tempfile, time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import ROOT, Suite  # noqa: E402
import check_all  # noqa: E402

PY = sys.executable
PASS = "print('all good'); raise SystemExit(0)\n"
FAIL = "print('boom: the thing was wrong'); raise SystemExit(1)\n"
SLEEP = "import time; time.sleep(1.0); print('slept')\n"


def run(argv: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = check_all.main(argv)
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else 2
    return code, buf.getvalue()


def use(files: dict[str, str], extra: tuple[str, ...] = ("tools/check_tree.py",)) -> tuple:
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="checkall-"))
    (tmp / "tools").mkdir(); (tmp / "tests").mkdir()  # noqa: E702
    for name, body in files.items():
        (tmp / "tests" / name).write_text(body, encoding="utf-8")
    (tmp / "tools" / "check_tree.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
    prev = (check_all.ROOT, check_all.TESTS, check_all.EXTRA)
    check_all.ROOT, check_all.TESTS, check_all.EXTRA = tmp, tmp / "tests", extra
    return prev


def restore(prev: tuple) -> None:
    check_all.ROOT, check_all.TESTS, check_all.EXTRA = prev


def main() -> int:
    s = Suite()
    real, _ = check_all.resolve(no_browser=False)
    on_disk = sorted((ROOT / "tests").glob("test_*.py"))
    names = {p.resolve() for p in real}
    missing = [p.name for p in on_disk if p.resolve() not in names]
    s.chk(not missing, f"all {len(on_disk)} suite(s) in tests/ resolve", str(missing))
    s.chk((ROOT / "tools" / "check_tree.py").resolve() in names, "tree gates included in run")
    s.chk(len(real) >= 25, "resolved list is not a skeleton", f"{len(real)} suites")

    prev = use({}, extra=())
    code, out = run(["--python", PY])
    s.chk(code == 2, "nothing resolved exits 2, not 0", out.strip()[-120:])
    restore(prev)

    use({"test_good.py": PASS, "test_bad.py": FAIL})
    code, out = run(["--python", PY])
    s.chk(code == 1, "one failing suite exits 1", out.strip().splitlines()[-1] if out else "")
    s.chk("PASS" not in out.splitlines()[-1], "verdict is not PASS when a suite failed")
    s.chk("boom: the thing was wrong" in out, "failing suite output is printed")
    s.chk("test_bad.py" in out, "failing suite is named")

    use({"test_one.py": PASS, "test_two.py": PASS})
    code, out = run(["--python", PY, "--expect", "9"])
    s.chk(code == 2, "--expect refuses a different count", out.strip()[-120:])
    code, out = run(["--python", PY, "--expect", "3"])
    s.chk(code == 0, "--expect accepts the count it was given", out.strip()[-120:])
    s.chk("check_all: PASS" in out, "a green run says PASS")

    use({f"test_slow{i}.py": SLEEP for i in range(4)})
    t0 = time.monotonic()
    code, out = run(["--python", PY, "-j", "4"])
    took = time.monotonic() - t0
    s.chk(code == 0, "four sleeping suites pass", out.strip()[-120:])
    s.chk(took < 3.0, "four sleeping suites ran in parallel", f"{took:.1f} s")

    restore(prev)
    use({"test_good.py": PASS, "test_browser.py": "import playwright\n" + PASS})
    code, out = run(["--list", "--no-browser"])
    s.chk(code == 0, "--list exits 0")
    s.chk("tests/test_good.py" in out, "--list names browser-free suite")
    s.chk("test_browser.py" in out and "held back" in out, "--list names held-back browser suite")
    s.chk("tools/check_tree.py" in out, "--list includes tree gates")

    restore(prev)
    real_all, _ = check_all.resolve(no_browser=False)
    real_nb, held_nb = check_all.resolve(no_browser=True)
    pw = [p for p in real_all if check_all.browser_need(p)]
    s.chk(len(held_nb) == len(pw) and bool(held_nb), "every Playwright suite is held back", f"held {len(held_nb)}, pw {len(pw)}")
    s.eq("held + run == all", len(real_nb) + len(held_nb), len(real_all))

    fast, _ = check_all.resolve(no_browser=True, fast=True)
    fast_names = {p.relative_to(ROOT).as_posix() for p in fast}
    s.eq("hook runs exact always-on set", fast_names, set(check_all.FAST))
    s.chk(fast_names <= {p.relative_to(ROOT).as_posix() for p in real_all}, "always-on set is subset of full list")
    code, out = run(["--fast", "--list"])
    s.chk(code == 0 and len([ln for ln in out.strip().splitlines() if ln.strip()]) == len(check_all.FAST), f"--fast lists all {len(check_all.FAST)} gates")
    prev = use({}, extra=())
    saved_fast = check_all.FAST
    check_all.FAST = ("tests/test_not_here.py",)
    code, out = run(["--fast", "--list"])
    s.chk(code == 2 and "missing" in out, "a hole in the always-on set stops the run", out.strip()[-140:])
    check_all.FAST = saved_fast
    restore(prev)

    noisy = ("import sys\nfor i in range(40): print('  ok   check', i)\n"
             "print('  FAIL the real cause is here')\nprint('Traceback (most recent call last):')\n"
             "for i in range(40): print('  note', i)\nsys.exit(1)\n")
    use({"test_noisy.py": noisy})
    code, out = run(["--python", PY])
    s.chk(code == 1, "noisy fixture fails")
    s.chk("full output:" in out, "red suite prints full output path")
    kept = [ln.split("full output:", 1)[1].strip() for ln in out.splitlines() if "full output:" in ln]
    s.chk(len(kept) == 1 and pathlib.Path(kept[0]).exists(), "full output path exists", str(kept))
    if kept and pathlib.Path(kept[0]).exists():
        body = pathlib.Path(kept[0]).read_text("utf-8")
        s.chk("the real cause is here" in body, "log holds full output")
        s.chk("the real cause is here" in out, "excerpt surfaces marked line")
        s.chk(all(f"note {i}" in body for i in range(40)), "nothing truncated on disk")
    middle = "\n".join(["  ok   check"] * 30 + ["  FAIL the middle one"] + ["  note"] * 30)
    s.chk("the middle one" in check_all.failing_excerpt(middle), "excerpt keeps failure 30 lines from end")
    s.chk("the middle one" not in check_all.last_lines(middle), "tail-only excerpt would have lost it")
    restore(prev)
    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
