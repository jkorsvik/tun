#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Audience boundary of examples/29-audience-split: narrow file holds only its own rows."""
from __future__ import annotations

import csv
import json
import pathlib
import re
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import ROOT, Suite, call_builder  # noqa: E402

EX = ROOT / "examples" / "29-audience-split"
AUDIENCE = "Nord"


def read_csv(path: pathlib.Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def build(csv_path: pathlib.Path, out: pathlib.Path, title: str):
    return call_builder("build_dashboard", [
        "--data", str(csv_path), "--title", title, "--dimension", "Produkt", "--measure", "Belop",
        "--time", "Maaned", "--filters", "Produkt",
        "--source", f"Syntetiske salgstall (generate_data.py) - {csv_path.name}",
        "--requested-by", "Test", "--out", str(out),
    ])


def rows_of(page: pathlib.Path) -> list[dict]:
    m = re.search(r"DASHBOARD_DATA=(\[.*?\]);", page.read_text(encoding="utf-8"), re.S)
    if not m:
        raise SystemExit(f"no DASHBOARD_DATA in {page.name}")
    return json.loads(m.group(1))


def main() -> int:
    s = Suite()
    wide_csv, narrow_csv = EX / "salg-alle.csv", EX / "salg-team-nord.csv"
    if not narrow_csv.exists():
        print("run generate_data.py in examples/29-audience-split first")
        return 2
    wide_rows, narrow_rows = read_csv(wide_csv), read_csv(narrow_csv)
    total = lambda rows: sum(int(r["Belop"]) for r in rows)

    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        wide_out, narrow_out = tmp / "alle.html", tmp / "team-nord.html"
        rw, rn = build(wide_csv, wide_out, "Salg, alle team"), build(narrow_csv, narrow_out, "Salg, team Nord")
        s.chk(rw.returncode == 0, "wide extract builds", rw.stderr[-300:])
        s.chk(rn.returncode == 0, "narrow extract builds", rn.stderr[-300:])
        if not (wide_out.exists() and narrow_out.exists()):
            return s.finish()

        wide_page, narrow_page = wide_out.read_text("utf-8"), narrow_out.read_text("utf-8")
        wide_data, narrow_data = rows_of(wide_out), rows_of(narrow_out)
        s.chk(len(narrow_data) == len(narrow_rows) == 8, "narrow page carries narrow extract rows")
        s.chk(len(wide_data) == len(wide_rows) == 24, "wide page carries wide extract rows")
        foreign_teams = sorted({r["Team"] for r in wide_rows if r["Team"] != AUDIENCE})
        s.chk(bool(narrow_data) and all(r["Team"] == AUDIENCE for r in narrow_data), "every narrow row belongs to audience")
        s.chk(bool(foreign_teams) and {r["Team"] for r in wide_data} == {AUDIENCE, *foreign_teams}, "wide page holds other teams")

        foreign_names = sorted({r["Selger"] for r in wide_rows if r["Team"] != AUDIENCE})
        leaked = [n for n in foreign_names if n in narrow_page]
        s.chk(bool(foreign_names) and not leaked, "no foreign name appears anywhere in narrow file", ", ".join(leaked))
        present = [n for n in foreign_names if n in wide_page]
        s.chk(len(present) == len(foreign_names) > 0, "same foreign names found in wide file")

        s.eq("narrow page rows sum to narrow extract total", total(narrow_data), total(narrow_rows))
        s.eq("wide page rows sum to wide extract total", total(wide_data), total(wide_rows))
        s.chk(total(narrow_rows) != total(wide_rows), "the two files disagree about total")

        # Mutation control: appending a foreign row to narrow extract must be caught
        bad_csv, bad_out = tmp / "salg-feil.csv", tmp / "feil.html"
        extra = next(r for r in wide_rows if r["Team"] != AUDIENCE)
        bad_csv.write_text(narrow_csv.read_text("utf-8") + ",".join(extra[k] for k in ("Selger", "Team", "Produkt", "Maaned", "Belop")) + "\n", "utf-8")
        rb = build(bad_csv, bad_out, "Salg, feil uttrekk")
        s.chk(rb.returncode == 0, "mutation builds", rb.stderr[-300:])
        s.chk(any(r["Team"] != AUDIENCE for r in rows_of(bad_out)), "mutation caught: foreign row reaches page")
        s.chk(extra["Selger"] in bad_out.read_text("utf-8"), "mutation caught: foreign name visible in file")
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
