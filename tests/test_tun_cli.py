#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for the unified stdlib front-door CLI (tools/tun.py)."""
from __future__ import annotations

import json
import pathlib
import shlex
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
TUN = ROOT / "tools" / "tun.py"
PY = sys.executable

CHECKS = 0
FAILED: list[str] = []


def chk(ok: bool, what: str, detail: str = "") -> bool:
    global CHECKS
    CHECKS += 1
    print(f"  {'✓' if ok else '✗'} {what}" + ("" if ok else f" — {detail}"))
    if not ok:
        FAILED.append(what)
    return ok


def section(title: str) -> None:
    print(f"\n{title}")


def run_tun(*args: str, cwd: pathlib.Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [PY, str(TUN), *args],
        capture_output=True,
        text=True,
        cwd=cwd or ROOT,
    )


def run_suggested(cmd: str, out_file: pathlib.Path) -> subprocess.CompletedProcess[str]:
    parts = shlex.split(cmd)
    if parts and parts[0] in ("python3", "python"):
        parts[0] = PY
    elif len(parts) >= 2 and parts[0] == "py" and parts[1] == "-3":
        parts = [PY, *parts[2:]]
    if "--out" in parts:
        idx = parts.index("--out")
        parts[idx + 1] = str(out_file)
    return subprocess.run(parts, capture_output=True, text=True, cwd=ROOT)


def main() -> int:
    section("1. tun.py shapes")
    res = run_tun("shapes")
    chk(res.returncode == 0, "tun.py shapes exits 0", res.stderr.strip())
    lines = [ln for ln in res.stdout.splitlines() if ln.strip()]
    # Skip header and divider lines
    data_lines = [ln for ln in lines[2:] if not ln.startswith("-")]
    shape_names = {ln.split()[0] for ln in data_lines if ln.split()}
    chk(len(shape_names) >= 25, f"lists >= 25 shapes (got {len(shape_names)})")
    for required in ("dashboard", "register", "timeline", "scorecard"):
        chk(required in shape_names, f"shapes table includes {required!r}")
    for excluded in ("size", "stamp"):
        chk(excluded not in shape_names, f"shapes table excludes helper {excluded!r}")

    section("2. tun.py inspect on salgsdata.csv (text & --json)")
    salgs = "examples/01-hello-dashboard/salgsdata.csv"
    txt = run_tun("inspect", salgs)
    chk(txt.returncode == 0, "inspect salgsdata.csv (text) exits 0", txt.stderr.strip())
    chk("776" in txt.stdout, "text output shows row count 776")
    chk("Belop" in txt.stdout, "text output lists column Belop")
    chk("dashboard" in txt.stdout, "text output recommends dashboard")

    js = run_tun("inspect", salgs, "--json")
    chk(js.returncode == 0, "inspect salgsdata.csv --json exits 0", js.stderr.strip())
    data = json.loads(js.stdout)
    for key in ("file", "rows", "columns", "recommendations", "suggested_command"):
        chk(key in data, f"JSON output contains {key!r}")
    chk(data["rows"] == 776, f"rows == 776 (got {data['rows']})")
    cols_by_name = {c["name"]: c for c in data["columns"]}
    chk("Belop" in cols_by_name, "Belop column present in JSON")
    chk(cols_by_name.get("Belop", {}).get("kind") == "numeric", "Belop detected as numeric")
    chk("min" in cols_by_name.get("Belop", {}) and "max" in cols_by_name.get("Belop", {}),
        "Belop includes min/max")
    chk(cols_by_name.get("Maaned", {}).get("kind") == "date", "Maaned detected as date")
    chk(cols_by_name.get("Region", {}).get("kind") == "categorical", "Region detected as categorical")
    rec_shapes = [r["shape"] for r in data["recommendations"]]
    chk("dashboard" in rec_shapes, f"recommends dashboard (got {rec_shapes})")
    chk(rec_shapes[0] == "dashboard", f"dashboard is top recommendation (got {rec_shapes})")
    chk(bool(data["suggested_command"]), "suggested_command is non-empty")

    with tempfile.TemporaryDirectory() as tmp:
        out_html = pathlib.Path(tmp) / "salg-suggested.html"
        exec_res = run_suggested(data["suggested_command"], out_html)
        chk(exec_res.returncode == 0, "suggested command for salgsdata.csv executes cleanly", exec_res.stderr.strip())
        chk(out_html.is_file() and out_html.stat().st_size > 1000, "suggested command writes standalone HTML")

    section("3. tun.py inspect on milepaeler.csv (--json -> timeline)")
    tl_js = run_tun("inspect", "examples/35-timeline/milepaeler.csv", "--json")
    chk(tl_js.returncode == 0, "inspect milepaeler.csv --json exits 0", tl_js.stderr.strip())
    tl_data = json.loads(tl_js.stdout)
    tl_recs = [r["shape"] for r in tl_data["recommendations"]]
    chk("timeline" in tl_recs, f"recommends timeline (got {tl_recs})")
    chk(tl_recs[0] == "timeline", f"timeline is top recommendation (got {tl_recs})")
    with tempfile.TemporaryDirectory() as tmp:
        tl_out = pathlib.Path(tmp) / "timeline-suggested.html"
        tl_exec = run_suggested(tl_data["suggested_command"], tl_out)
        chk(tl_exec.returncode == 0, "suggested command for milepaeler.csv executes cleanly", tl_exec.stderr.strip())
        chk(tl_out.is_file() and tl_out.stat().st_size > 1000, "suggested timeline HTML written")

    section("4. tun.py inspect on manedstall.csv (--json -> scorecard)")
    sc_js = run_tun("inspect", "examples/39-scorecard/manedstall.csv", "--json")
    chk(sc_js.returncode == 0, "inspect manedstall.csv --json exits 0", sc_js.stderr.strip())
    sc_data = json.loads(sc_js.stdout)
    sc_recs = [r["shape"] for r in sc_data["recommendations"]]
    chk("scorecard" in sc_recs, f"recommends scorecard (got {sc_recs})")
    chk(sc_recs[0] == "scorecard", f"scorecard is top recommendation (got {sc_recs})")
    with tempfile.TemporaryDirectory() as tmp:
        sc_out = pathlib.Path(tmp) / "scorecard-suggested.html"
        sc_exec = run_suggested(sc_data["suggested_command"], sc_out)
        chk(sc_exec.returncode == 0, "suggested command for manedstall.csv executes cleanly", sc_exec.stderr.strip())
        chk(sc_out.is_file() and sc_out.stat().st_size > 1000, "suggested scorecard HTML written")

    section("5. tun.py build dashboard (+ alias & --theme)")
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = pathlib.Path(tmp)
        out_html = tmp_dir / "built.html"
        b = run_tun(
            "build", "dashboard",
            "--data", salgs,
            "--title", "CLI Test Salg",
            "--dimension", "Produkt",
            "--measure", "Belop",
            "--time", "Maaned",
            "--filters", "Region,Produkt",
            "--out", str(out_html),
        )
        chk(b.returncode == 0, "tun.py build dashboard exits 0", b.stderr.strip())
        chk(out_html.is_file(), "output HTML file exists")
        html_text = out_html.read_text(encoding="utf-8") if out_html.is_file() else ""
        chk("<!DOCTYPE html>" in html_text or "<!doctype html>" in html_text.lower(),
            "output is valid HTML document")
        chk("CLI Test Salg" in html_text, "output contains requested title")

        # Alias resolution check
        alias_res = run_tun("build", "compare", "--help")
        chk(alias_res.returncode == 0, "alias 'compare' resolves to build_comparison.py")

        # --theme integration check (if tools/theme.py is present)
        if (ROOT / "tools" / "theme.py").is_file():
            brand = tmp_dir / "brand.json"
            brand.write_text(json.dumps({
                "name": "Nordlys",
                "accent": "#114488",
                "footer_note": "Test brand footer",
            }), encoding="utf-8")
            themed_html = tmp_dir / "themed.html"
            bt = run_tun(
                "build", "dashboard",
                "--theme", str(brand),
                "--data", salgs,
                "--title", "Themed Salg",
                "--dimension", "Produkt",
                "--measure", "Belop",
                "--out", str(themed_html),
            )
            chk(bt.returncode == 0, "tun.py build dashboard --theme exits 0", bt.stderr.strip())
            themed_text = themed_html.read_text(encoding="utf-8") if themed_html.is_file() else ""
            chk('data-tun-theme="Nordlys"' in themed_text, "theme style block injected into HTML")
            chk("#114488" in themed_text, "theme accent color applied")

    section("6. refusals on unknown shape & missing input")
    bad_shape = run_tun("build", "not_a_real_shape_xyz")
    chk(bad_shape.returncode == 2, f"unknown shape exits 2 (got {bad_shape.returncode})")
    chk("available shapes" in bad_shape.stderr.lower(), "unknown shape prints available shapes")

    helper_shape = run_tun("build", "size")
    chk(helper_shape.returncode == 2, f"helper module 'size' refused with exit 2 (got {helper_shape.returncode})")

    missing = run_tun("inspect", "examples/does-not-exist-999.csv")
    chk(missing.returncode != 0, f"missing input file exits non-zero (got {missing.returncode})")

    bad_cmd = run_tun("not_a_command")
    chk(bad_cmd.returncode == 2, f"unknown subcommand exits 2 (got {bad_cmd.returncode})")

    section("7. pyproject.toml console script entry point for uvx")
    pyproj = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    chk('tun = "tools.tun:main"' in pyproj and 'build-backend = "hatchling.build"' in pyproj,
        "pyproject.toml exposes tun = tools.tun:main via hatchling for uvx")

    print(f"\n{CHECKS - len(FAILED)}/{CHECKS} checks passed.")
    if FAILED:
        print("FAILED:", ", ".join(FAILED), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
