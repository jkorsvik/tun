#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Generate pre-baked 4-slot fill-in-the-blanks HTML shells for no-code AI harnesses.

Copilot, ChatGPT web, and Claude.ai cannot run Python or assemble 6 template/token/i18n
files reliably within output-token limits. This script builds compact, complete, verified
reference shells under templates/nocode/ using the real builders, marking the exact four
slots a no-code assistant edits (title, provenance, no-JS fallback, inline data).
"""
from __future__ import annotations

import os
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "templates" / "nocode"
PIN = "1792836000"

SAMPLE_DASH_NB = (
    "Region,Kategori,Maaned,Belop\n"
    "Nord,A,2026-01,1200\n"
    "Nord,B,2026-02,1450\n"
    "Sor,A,2026-01,980\n"
    "Sor,B,2026-02,1610\n"
)

SAMPLE_DASH_EN = (
    "Region,Category,Month,Amount\n"
    "North,A,2026-01,1200\n"
    "North,B,2026-02,1450\n"
    "South,A,2026-01,980\n"
    "South,B,2026-02,1610\n"
)

SAMPLE_REG_NB = (
    "ID,Enhet,Status,Dager\n"
    "SAK-001,Drift,Apen,14\n"
    "SAK-002,Salg,Under behandling,7\n"
    "SAK-003,Drift,Lukket,3\n"
    "SAK-004,IT,Apen,21\n"
)


SAMPLE_REG_EN = (
    "ID,Unit,Status,Days\n"
    "CASE-001,Ops,Open,14\n"
    "CASE-002,Sales,In progress,7\n"
    "CASE-003,Ops,Closed,3\n"
    "CASE-004,IT,Open,21\n"
)


def annotate_shell(html_text: str, data_marker: str) -> str:
    """Insert 4 explicit NOCODE:SLOT markers without breaking HTML/CSS/JS syntax."""
    out = html_text
    out = out.replace("<title>", "<!-- NOCODE:SLOT 1: TITLE (update <title> and <h1>) -->\n<title>", 1)
    out = out.replace(
        "  PROVENANCE",
        "  NOCODE:SLOT 2: PROVENANCE (update Source, Extracted, Built, Requested by, Records; keep Origin Notice)\n  PROVENANCE",
        1,
    )
    for anchor in ('<div class="nojs"', '<section class="nojs"', '<div class="note" id="nojs"'):
        if anchor in out:
            out = out.replace(
                anchor,
                "<!-- NOCODE:SLOT 3: NOJS_FALLBACK (update static summary and preview rows for Quick Look) -->\n  " + anchor,
                1,
            )
            break
    assert data_marker in out, f"expected {data_marker!r} in generated shell"
    out = out.replace(
        data_marker,
        "/* NOCODE:SLOT 4: DATA (replace rows below; keep column names matching config) */\n" + data_marker,
        1,
    )
    for n in (1, 2, 3, 4):
        assert f"NOCODE:SLOT {n}:" in out, f"missing NOCODE:SLOT {n}"
    return out


def build_all(out_dir: pathlib.Path = OUT_DIR) -> list[pathlib.Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, TZ="UTC", SOURCE_DATE_EPOCH=PIN)
    written: list[pathlib.Path] = []
    with tempfile.TemporaryDirectory(prefix="tun-nocode-") as td:
        tmp = pathlib.Path(td)

        # 1. Dashboard (nb)
        csv_nb = tmp / "eksempel.csv"
        csv_nb.write_text(SAMPLE_DASH_NB, encoding="utf-8")
        dash_nb = out_dir / "dashboard-nb.html"
        subprocess.run([
            sys.executable, str(ROOT / "tools" / "build_dashboard.py"),
            "--data", str(csv_nb),
            "--title", "Eksempel-dashboard (bytt ut tittel og data)",
            "--dimension", "Kategori", "--measure", "Belop", "--time", "Maaned",
            "--filters", "Region,Kategori",
            "--source", "Eksempeldata (bytt ut med din kilde)",
            "--requested-by", "Rolle (bytt ut)",
            "--lang", "nb", "--out", str(dash_nb),
        ], env=env, check=True, capture_output=True, text=True)
        dash_nb.write_text(annotate_shell(dash_nb.read_text("utf-8"), "window.DASHBOARD_DATA="), encoding="utf-8")
        written.append(dash_nb)

        # 2. Dashboard (en)
        csv_en = tmp / "sample.csv"
        csv_en.write_text(SAMPLE_DASH_EN, encoding="utf-8")
        dash_en = out_dir / "dashboard-en.html"
        subprocess.run([
            sys.executable, str(ROOT / "tools" / "build_dashboard.py"),
            "--data", str(csv_en),
            "--title", "Example dashboard (replace title and data)",
            "--dimension", "Category", "--measure", "Amount", "--time", "Month",
            "--filters", "Region,Category",
            "--source", "Example data (replace with your source)",
            "--requested-by", "Role (replace)",
            "--lang", "en", "--out", str(dash_en),
        ], env=env, check=True, capture_output=True, text=True)
        dash_en.write_text(annotate_shell(dash_en.read_text("utf-8"), "window.DASHBOARD_DATA="), encoding="utf-8")
        written.append(dash_en)

        # 3. Register (nb)
        csv_reg = tmp / "saker.csv"
        csv_reg.write_text(SAMPLE_REG_NB, encoding="utf-8")
        reg_nb = out_dir / "register-nb.html"
        subprocess.run([
            sys.executable, str(ROOT / "tools" / "build_register.py"),
            "--data", str(csv_reg),
            "--title", "Eksempel-register (bytt ut tittel og data)",
            "--columns", "ID,Enhet,Status,Dager",
            "--numeric", "Dager", "--sort", "Dager", "--desc",
            "--source", "Eksempeldata (bytt ut med din kilde)",
            "--requested-by", "Rolle (bytt ut)",
            "--lang", "nb", "--out", str(reg_nb),
        ], env=env, check=True, capture_output=True, text=True)
        reg_nb.write_text(annotate_shell(reg_nb.read_text("utf-8"), "const META = "), encoding="utf-8")
        written.append(reg_nb)

        # 4. Register (en)
        csv_reg_en = tmp / "cases.csv"
        csv_reg_en.write_text(SAMPLE_REG_EN, encoding="utf-8")
        reg_en = out_dir / "register-en.html"
        subprocess.run([
            sys.executable, str(ROOT / "tools" / "build_register.py"),
            "--data", str(csv_reg_en),
            "--title", "Example register (replace title and data)",
            "--columns", "ID,Unit,Status,Days",
            "--numeric", "Days", "--sort", "Days", "--desc",
            "--source", "Example data (replace with your source)",
            "--requested-by", "Role (replace)",
            "--lang", "en", "--out", str(reg_en),
        ], env=env, check=True, capture_output=True, text=True)
        reg_en.write_text(annotate_shell(reg_en.read_text("utf-8"), "const META = "), encoding="utf-8")
        written.append(reg_en)

    return written


def main() -> int:
    for p in build_all():
        print(f"wrote {p.relative_to(ROOT)} ({p.stat().st_size:,} B)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
