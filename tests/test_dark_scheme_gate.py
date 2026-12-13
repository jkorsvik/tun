#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Is the dark theme measured on the pages that actually have one?"""
from __future__ import annotations

import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _harness  # noqa: E402
import pw_pool  # noqa: E402
import verify_a11y  # noqa: E402

ROOT = _harness.ROOT
EXAMPLES = ROOT / "examples"

DISARMED_OK = {
    "examples/06-chart-palette-demo/chart-palette-demo.html":
        "a palette proof-of-concept whose dark declarations exist to be measured by "
        "tools/check_token_contrast.py, not to theme the page; its toggle is the point",
    "examples/10-consolidated-standalone-demo/consolidated-standalone-demo.html":
        "the consolidated demo keeps an explicit default so its three sections render "
        "identically; the system route is demonstrated in 05",
}
LIGHT_BY_DESIGN = {
    "examples/37-printable-onepager/ett-ark.html":
        "one A4 sheet. It is read on paper or as a PDF, and its @media print rule forces white.",
    "examples/18-portable-slide-deck/maalebandet.html":
        "a projected deck whose palette is the design, with .slide.dark chosen per slide.",
    "examples/21-slide-deck-detail-overlay/detail-overlay-pattern.html":
        "the same deck pattern with a detail overlay, same reason for staying author-coloured.",
}
SEAM_PENDING = {
    "templates/onepager.html":
        "an A4 sheet whose @media print rule forces white; a dark screen preview would lie.",
    "templates/showcase.html":
        "an index of other artefacts with its own forest-dark Explorer chrome and no chart marks.",
    "templates/portable-slide-deck.html":
        "a projected deck whose .slide.dark inversion is chosen per slide by the author.",
}
REQUIRED_FOLLOWERS = (
    "examples/23-process-diagram/tun-workflow.html", "examples/23-process-diagram/fem-roller.html",
    "examples/34-folder-index/index.html", "examples/27-survey-board/survey.html",
    "examples/31-survey-crosstab/survey-crosstab.html", "examples/35-timeline/tidslinje.html",
    "examples/33-comparison/sammenligning.html", "examples/01-hello-dashboard/salg-dashboard.html",
    "examples/28-one-dataset-three-artefacts/kube.html", "examples/39-scorecard/manedsrapport.html",
    "examples/40-waterfall/bro.html", "examples/53-sankey/kanaler.html",
    "examples/55-task-space/arbeidsflyt.html", "examples/52-pareto/arsaker.html",
    "examples/51-bullet/dekning.html", "examples/50-calendar/kalender.html",
    "examples/49-gantt/fremdrift.html", "examples/48-boxplot/boksplott.html",
    "examples/47-scatter/spredning.html", "examples/45-smallmultiples/smaaflater.html",
    "examples/46-rank-change/rang.html", "examples/43-heatmap/varmekart.html",
    "examples/42-funnel/tratt.html", "examples/38-distribution/behandlingstid.html",
    "examples/41-composition/sammensetning.html", "examples/44-cohort/kohort.html",
    "examples/32-rows-register/register.html",
    "examples/58-scenario-calculator/kalkulator.html", "examples/59-project-room/prosjektrom.html",
    "examples/60-folder-workspace/mappe-arbeidsrom.html",
    "examples/61-print-pack/ledelsespack.html",
    "examples/62-sparkline-register/gnistregister.html",
    "examples/63-interval-chart/intervall.html",
    "examples/64-dumbbell/manual.html",
    "examples/65-county-map/fylkeskart.html",
)


def dark_pages() -> list[pathlib.Path]:
    found = []
    for path in sorted(EXAMPLES.rglob("*.html")):
        try:
            if "prefers-color-scheme" in path.read_text(encoding="utf-8"):
                found.append(path)
        except UnicodeDecodeError:
            continue
    return found


def probe_and_audit(pages: list[pathlib.Path]) -> tuple[dict, list[pathlib.Path], list[tuple[pathlib.Path, str]], dict[pathlib.Path, list]]:
    """Measure light/dark colours and run verify_a11y PROBE_JS reusing one page across viewports."""
    from playwright.sync_api import sync_playwright
    probed: dict[tuple[pathlib.Path, str], dict] = {}
    findings: dict[pathlib.Path, list] = {}
    following: list[pathlib.Path] = []
    disarmed: list[tuple[pathlib.Path, str]] = []
    probe_colors_js = (
        "() => { const b = getComputedStyle(document.body); "
        "return {attr: document.documentElement.getAttribute('data-theme'), bg: b.backgroundColor, ink: b.color}; }"
    )
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            desk_w, desk_h = verify_a11y.VIEWPORTS[0][1], verify_a11y.VIEWPORTS[0][2]
            extra_vps = verify_a11y.VIEWPORTS[1:]
            ctx_d = browser.new_context(viewport={"width": desk_w, "height": desk_h}, color_scheme="light")
            pg_d = ctx_d.new_page()

            for path in pages:
                url = path.resolve().as_uri()
                if extra_vps:
                    pg_d.set_viewport_size({"width": desk_w, "height": desk_h})
                pg_d.emulate_media(color_scheme="light")
                pg_d.goto(url, wait_until="load")
                pg_d.add_style_tag(content=verify_a11y.FREEZE_CSS)
                pg_d.evaluate("() => new Promise(r => requestAnimationFrame(r))")
                light = pg_d.evaluate(probe_colors_js)
                probed[(path, "light")] = light
                is_disarmed = light["attr"] is not None
                if is_disarmed:
                    disarmed.append((path, light["attr"]))
                    pg_d.evaluate("() => document.documentElement.setAttribute('data-theme', 'dark')")
                else:
                    following.append(path)
                    pg_d.emulate_media(color_scheme="dark")
                pg_d.evaluate(verify_a11y.SETTLE_JS)
                if not is_disarmed:
                    probed[(path, "dark")] = pg_d.evaluate(probe_colors_js)
                page_findings = list(pg_d.evaluate(verify_a11y.PROBE_JS)["findings"])

                for _lbl, w, h in extra_vps:
                    pg_d.set_viewport_size({"width": w, "height": h})
                    pg_d.emulate_media(color_scheme="light" if is_disarmed else "dark")
                    pg_d.goto(url, wait_until="load")
                    pg_d.add_style_tag(content=verify_a11y.FREEZE_CSS)
                    if is_disarmed:
                        pg_d.evaluate("() => document.documentElement.setAttribute('data-theme', 'dark')")
                    pg_d.evaluate(verify_a11y.SETTLE_JS)
                    page_findings.extend(pg_d.evaluate(verify_a11y.PROBE_JS)["findings"])
                findings[path] = page_findings

            ctx_d.close()
        finally:
            browser.close()
    return probed, following, disarmed, findings


def main() -> int:
    pw_pool.activate()
    s = _harness.Suite()
    pages = dark_pages()

    s.chk(len(LIGHT_BY_DESIGN) >= 2, "the light-by-design list is populated", str(len(LIGHT_BY_DESIGN)))
    for rel, why in LIGHT_BY_DESIGN.items():
        path = ROOT / rel
        s.chk(path.is_file(), f"{rel} exists")
        s.chk(len(why) >= 40, f"{rel} carries a reason someone can weigh, not a word", why)
        if path.is_file():
            s.chk("prefers-color-scheme" not in path.read_text(encoding="utf-8"), f"{rel} really carries no media query")
    s.chk(not (set(LIGHT_BY_DESIGN) & set(REQUIRED_FOLLOWERS)), "no artefact is on both lists")

    templates = sorted(p for p in (ROOT / "templates").glob("*.html") if not p.name.startswith("_"))
    s.chk(len(templates) >= 10, "the template scan found the templates", str(len(templates)))
    for path in templates:
        rel = str(path.relative_to(ROOT))
        carries = "{{TOKEN_CSS}}" in path.read_text(encoding="utf-8")
        s.chk((rel not in SEAM_PENDING) if carries else (rel in SEAM_PENDING), f"{path.name}: seam status matches SEAM_PENDING")
    for rel, why in SEAM_PENDING.items():
        path = ROOT / rel
        s.chk(path.is_file() and len(why) >= 40 and "{{TOKEN_CSS}}" not in path.read_text(encoding="utf-8"),
              f"{rel} exists, has a reason, and carries no seam")

    s.chk(len(pages) >= 3, "at least a few pages answer prefers-color-scheme", str(len(pages)))
    probed, following, disarmed, findings = probe_and_audit(pages)
    s.chk(bool(following), "at least one page follows the system with no script")
    following_rel = {str(p.relative_to(ROOT)) for p in following}
    for rel in REQUIRED_FOLLOWERS:
        s.chk(rel in following_rel, f"{rel}: follows the system setting (required)")
    for page, attr in disarmed:
        s.chk(str(page.relative_to(ROOT)) in DISARMED_OK, f"{page.name}: disarmed on purpose ({attr})")
    for rel in DISARMED_OK:
        s.chk((ROOT / rel).exists() and "prefers-color-scheme" in (ROOT / rel).read_text(encoding="utf-8"),
              f"{rel} still exists and carries the media query")
    for page in following:
        l, d = probed[(page, "light")], probed[(page, "dark")]
        s.chk(l["bg"] != d["bg"] or l["ink"] != d["ink"], f"{page.name}: colours change in dark")
    for page in following:
        s.chk(not findings[page], f"{page.name}: verify_a11y --dark passes", str(findings[page][:2]))
    for page, _attr in disarmed:
        s.chk(not findings[page], f"{page.name}: verify_a11y --theme dark passes", str(findings[page][:2]))

    with tempfile.TemporaryDirectory() as td:
        sample = min(following, key=lambda p: p.stat().st_size)
        broken = pathlib.Path(td) / sample.name
        broken.write_text(
            sample.read_text(encoding="utf-8").replace(
                "</body>",
                "<style>@media (prefers-color-scheme: dark){*{background-color:#111 !important;color:#121212 !important}}</style></body>"),
            encoding="utf-8")
        s.chk(verify_a11y.check(broken, ("chromium",), quiet=True, dark=True) == 1, "the dark run finds the broken contrast")
        s.chk(verify_a11y.check(broken, ("chromium",), quiet=True, dark=False) == 0, "and the light run does not")
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
