#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A pinned build is byte-identical, and a normal build is not pinned."""
from __future__ import annotations

import datetime as dt
import os
import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _harness  # noqa: E402
import build_stamp  # noqa: E402

ROOT = _harness.ROOT
EPOCH_A = 1700000000  # 2023-11-14 22:13 UTC
EPOCH_B = 1600000000  # 2020-09-13 12:26 UTC

RECIPES = {
    "dashboard": ("build_dashboard", [
        "--data", str(ROOT / "examples/01-hello-dashboard/salgsdata.csv"),
        "--title", "T", "--dimension", "Produkt", "--measure", "Belop",
        "--time", "Maaned", "--filters", "Region", "--source", "S", "--requested-by", "R"]),
    "cube": ("build_cube_dashboard", [
        "--data", str(ROOT / "examples/01-hello-dashboard/salgsdata.csv"),
        "--dims", "Produkt,Region", "--measures", "Belop:sum", "--title", "T", "--source", "S", "--requested-by", "R"]),
    "survey": ("build_survey_dashboard", [
        "--data", str(ROOT / "examples/27-survey-board/survey.csv"), "--title", "S"]),
}


MINIMAL_PROCESS_SPEC = """\
title: Minimal prosess
source: Syntetisk test
requested-by: Test
lane A
  start s1: Start
  step s2: Arbeid
lane B
  end s3: Slutt
flow
  s1 -> s2 -> s3
"""


def stamp(epoch: int, fmt: str = "%Y-%m-%d %H:%M") -> str:
    return dt.datetime.fromtimestamp(epoch, tz=dt.timezone.utc).strftime(fmt)


def build(name: str, out: pathlib.Path, epoch: int | None = None, tz: str | None = None,
          *, recipes: dict[str, tuple[str, list[str]]] = RECIPES) -> bytes:
    tool, argv = recipes[name]
    extra = {"TZ": tz} if tz else None
    saved = os.environ.pop(build_stamp.VAR, None)
    try:
        r = _harness.call_builder(tool, [*argv, "--out", str(out)], epoch=(str(epoch) if epoch is not None else None), extra_env=extra)
    finally:
        if saved is not None:
            os.environ[build_stamp.VAR] = saved
    if r.returncode != 0:
        raise RuntimeError(f"{name}: builder failed: {(r.stderr or r.stdout).strip()[:300]}")
    return out.read_bytes()


def main() -> int:
    s = _harness.Suite()
    with tempfile.TemporaryDirectory(prefix="tun-sde-") as td:
        tmp = pathlib.Path(td)
        mini_spec = tmp / "mini.process.txt"
        mini_spec.write_text(MINIMAL_PROCESS_SPEC, encoding="utf-8")
        recipes = dict(RECIPES, process=("build_process_diagram", [str(mini_spec)]))

        os.environ.pop(build_stamp.VAR, None)
        s.chk(build_stamp.epoch() is None, "no epoch: epoch() is None")
        os.environ[build_stamp.VAR] = str(EPOCH_A)
        s.eq("epoch is read as an int", build_stamp.epoch(), EPOCH_A)
        os.environ[build_stamp.VAR] = f"  {EPOCH_A}  "
        s.eq("surrounding whitespace is tolerated", build_stamp.epoch(), EPOCH_A)
        s.eq("pinned local() is the UTC instant", build_stamp.local("%Y-%m-%d %H:%M"), stamp(EPOCH_A))
        s.eq("pinned naive() is the UTC instant", build_stamp.naive(), stamp(EPOCH_A))

        mtime_file = tmp / "m.csv"
        mtime_file.write_text("a,b\n1,2\n", "utf-8")
        os.utime(mtime_file, (EPOCH_B + 3600, EPOCH_B + 3600))
        s.eq("pinned from_mtime() ignores the file's mtime", build_stamp.from_mtime(mtime_file, "%Y-%m-%d %H:%M"), stamp(EPOCH_A))
        os.environ.pop(build_stamp.VAR, None)
        local_mtime = dt.datetime.fromtimestamp(EPOCH_B + 3600).strftime("%Y-%m-%d %H:%M")
        s.eq("unpinned from_mtime() reads the file's mtime, as before", build_stamp.from_mtime(mtime_file, "%Y-%m-%d %H:%M"), local_mtime)

        for bad in ("abc", "12.5", "2026-10-24", "-1"):
            os.environ[build_stamp.VAR] = bad
            try:
                build_stamp.epoch()
            except SystemExit as e:
                s.chk(e.code != 0 and build_stamp.VAR in str(e.code), f"rejects {bad!r} with a message naming the variable")
            else:
                s.chk(False, f"rejects {bad!r}", "accepted it")
        os.environ.pop(build_stamp.VAR, None)

        today = dt.datetime.now(tz=dt.timezone.utc).strftime("%Y-%m-%d")
        for name in recipes:
            a1 = build(name, tmp / f"{name}-a1.html", epoch=EPOCH_A, recipes=recipes)
            a2 = build(name, tmp / f"{name}-a2.html", epoch=EPOCH_A, recipes=recipes)
            b1 = build(name, tmp / f"{name}-b1.html", epoch=EPOCH_B, recipes=recipes)
            free = build(name, tmp / f"{name}-free.html", recipes=recipes)
            s.chk(a1 == a2, f"{name}: the same epoch twice is byte-identical", f"{len(a1)} vs {len(a2)} bytes")
            s.chk(stamp(EPOCH_A).encode() in a1, f"{name}: the pinned stamp is in the file")
            s.chk(a1 != b1, f"{name}: a different epoch gives different bytes")
            s.chk(stamp(EPOCH_B).encode() in b1 and stamp(EPOCH_B).encode() not in a1,
                  f"{name}: the second stamp is in the second file and not the first")
            s.chk(today.encode() in free and stamp(EPOCH_A).encode() not in free,
                  f"{name}: with no epoch it still stamps today, not a frozen date")

        oslo = build("dashboard", tmp / "tz-oslo.html", epoch=EPOCH_A, tz="Europe/Oslo")
        akl = build("dashboard", tmp / "tz-akl.html", epoch=EPOCH_A, tz="Pacific/Auckland")
        s.chk(oslo == akl, "dashboard: two timezones, one pinned epoch, identical bytes")

        old = "    now = build_stamp.local()"
        src = (ROOT / "tools" / "build_dashboard.py").read_text("utf-8")
        if not s.eq("mutation applies exactly once", src.count(old), 1):
            return s.finish()
        mut_out = tmp / "mut1.html"
        _harness.call_mutated(
            "build_dashboard",
            [(old, '    now = dt.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %Z")')],
            [*RECIPES["dashboard"][1], "--out", str(mut_out)],
            epoch=str(EPOCH_A),
        )
        survive = mut_out.read_bytes()
        healthy = (tmp / "dashboard-a1.html").read_bytes().count(stamp(EPOCH_A).encode())
        mutant = survive.count(stamp(EPOCH_A).encode())
        s.chk(len(survive) > 1000, "mutant: the builder still runs with the clock restored")
        s.chk(mutant < healthy, "mutant: one of the two pinned stamps is gone", f"{mutant} of {healthy} stamps")
        s.chk(today.encode() in survive and stamp(EPOCH_A).encode() in survive, "mutant: the clock is stamped instead")
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
