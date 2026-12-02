#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""verify_dashboard.py — prove a built dashboard actually works before anyone ships it."""
from __future__ import annotations

import argparse, pathlib, sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from verify_standalone_core import (  # noqa: E402
    add_engines_arg, check_no_leftover_placeholders, check_no_stray_script_text,
    check_provenance, check_self_contained, check_size, label_failures, shot_path,
)


def _report(failures: list[str], warnings: list[str], shot=None) -> int:
    print("─" * 60)
    for w in warnings: print(f"  warn: {w}")
    if failures:
        print(f"\n✗ FAIL — {len(failures)} blocking issue(s). Do NOT publish.")
        for f in failures: print(f"    • {f}")
        return 1
    print("\n✓ PASS — safe to publish.")
    if shot: print(f"  Review the screenshot before sharing: {shot}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("path"); add_engines_arg(ap)
    args = ap.parse_args(argv)
    path = pathlib.Path(args.path).resolve()
    if not path.exists(): print(f"✗ not found: {path}"); return 2

    html, failures, warnings = path.read_text("utf-8", errors="replace"), [], []
    print(f"verifying {path.name}\n" + "─" * 60)

    def gate(lbl: str, res: tuple[bool, str], warn_only: bool = False) -> None:
        ok, msg = res
        print(f"  {'✓' if ok else ('⚠' if warn_only else '✗')} {lbl:<18} {msg}")
        if not ok: (warnings if warn_only else failures).append(msg)

    gate("self-contained", check_self_contained(html))
    lvl, msg, _ = check_size(path)
    print(f"  {({'ok': '✓', 'warn': '⚠', 'fail': '✗'})[lvl]} {'size':<18} {msg}")
    if lvl != "ok": (failures if lvl == "fail" else warnings).append(msg)

    if 'src="./data.js"' in html:
        sib = path.with_name("data.js")
        if sib.exists():
            body = sib.read_text("utf-8", errors="replace")
            gate("paired data", ("DASHBOARD_DATA" in body or "DASHBOARD_CSV" in body,
                                 f"data.js present ({sib.stat().st_size / 1024:.0f} KB)" if ("DASHBOARD_DATA" in body or "DASHBOARD_CSV" in body)
                                 else "data.js sets neither window.DASHBOARD_DATA nor window.DASHBOARD_CSV"))
        else:
            gate("paired data", (False, "paired mode but data.js is missing next to the dashboard"))
    else:
        print("  ✓ mode               bundled (data inlined)")

    gate("provenance", check_provenance(html), warn_only=True)
    gate("placeholders", check_no_leftover_placeholders(html))
    gate("no-stray-script", check_no_stray_script_text(html))

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        failures.append("playwright not installed — browser checks could not run. Install: uv sync --extra verify && uv run playwright install chromium")
        print("  ✗ render             BLOCKED — playwright not installed, browser checks could not run")
        return _report(failures, warnings)

    with sync_playwright() as pw:
        for engine in args.engines:
            print(f"  · {engine}")
            mark, shot = len(failures), shot_path(path, ".verify.png", engine)
            browser = getattr(pw, engine).launch()
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            errors: list[str] = []
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(path.as_uri())
            try: page.wait_for_function("() => document.querySelectorAll('.kpi').length > 0", timeout=1200)
            except Exception: pass
            page.wait_for_timeout(40)

            gate("console", (not errors, "clean" if not errors else f"{len(errors)} console error(s): {errors[0][:160]}"))
            kpis, bars, dots, rows = page.locator(".kpi").count(), page.locator(".bar").count(), page.locator(".dot").count(), page.locator("#tbl tbody tr").count()
            gate("JS executed", (kpis > 0, f"{kpis} KPI cards" if kpis else "no KPI cards rendered — JS did not execute"))
            gate("charts", (bars > 0 or dots > 0, f"{bars} bars, {dots} line points" if (bars or dots) else "no chart marks rendered"))
            gate("table", (rows > 0, f"{rows} rows" if rows else "detail table rendered zero rows"))

            selects, chips = page.locator("#controls select"), page.locator(".chips .chip")
            if selects.count() and selects.first.locator("option").count() > 1:
                before = page.locator("#tbl tbody tr").count()
                selects.first.select_option(index=1); page.wait_for_timeout(40)
                after = page.locator("#tbl tbody tr").count()
                gate("interactivity", (after != before or before == 0, f"filter re-rendered ({before} → {after} rows)" if after != before else "filter change did not alter row count"), warn_only=True)
                if page.locator("#reset").count():
                    page.locator("#reset").click(); page.wait_for_timeout(40)
                    restored = page.locator("#tbl tbody tr").count()
                    gate("reset", (restored == before, "restores unfiltered view" if restored == before else f"reset failed ({before} → {restored})"))
            elif chips.count():
                kpi = page.locator(".kpi .v").first
                before = kpi.inner_text()
                chips.first.click(); page.wait_for_timeout(40)
                after = kpi.inner_text()
                gate("interactivity", (after != before, f"chip filter re-rendered ({before} → {after})" if after != before else "chip filter changed nothing"))
                if after != before and page.locator("#reset").count():
                    page.locator("#reset").click(); page.wait_for_timeout(40)
                    gate("reset", (kpi.inner_text() == before, "restores unfiltered total"))
            else:
                warnings.append("no multi-option filter controls")

            page.screenshot(path=str(shot), full_page=True); print(f"  ✓ screenshot         {shot.name}")
            browser.close(); label_failures(failures, mark, engine, args.engines)
    return _report(failures, warnings, shot_path(path, ".verify.png", args.engines[0]))


if __name__ == "__main__":
    sys.exit(main())
