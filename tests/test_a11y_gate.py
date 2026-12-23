#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The accessibility verifier must fail on a defect and pass on the artefact we ship."""
from __future__ import annotations

import contextlib
import io
import pathlib
import subprocess
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _harness  # noqa: E402
import pw_pool  # noqa: E402
import verify_a11y  # noqa: E402

ROOT = _harness.ROOT
TOOL = ROOT / "tools" / "verify_a11y.py"
EXAMPLE = ROOT / "examples" / "01-hello-dashboard" / "salg-dashboard.html"

CLEAN = """<!doctype html>
<html lang="nb">
<head><meta charset="utf-8"><title>Ren side</title>
<style>
  body { background:#ffffff; color:#10161a; font:16px/1.5 system-ui, sans-serif; }
  h1 { font-size:24px; }
  .btn { background:#2F5D9E; color:#ffffff; border:0; padding:12px 20px; min-height:44px; }
</style></head>
<body>
<h1>Salg per region</h1>
<h2>Tabell</h2>
<p>Ett tall per region.</p>
<button class="btn">Oppdater</button>
<a href="#detaljer">Se detaljer</a>
<label for="region">Region</label>
<select id="region"><option>Alle</option></select>
<svg role="img" aria-label="Søylediagram" width="120" height="40"><rect width="120" height="40" fill="#2F5D9E"></rect></svg>
<h2 id="detaljer">Detaljer</h2>
</body></html>
"""

RULES = ("lang", "title", "heading", "control-name", "img-name", "svg-name",
         "contrast", "duplicate-id", "tabindex", "aria-hidden-focusable")
RULE_MAP = {"heading-levels": "heading", "label-gone": "control-name",
            "contrast-brand": "contrast", "contrast-select": "contrast",
            "svg-text-contrast": "contrast"}


CVD_EXAMPLES = (
    ROOT / "examples" / "01-hello-dashboard" / "salg-dashboard.html",
    ROOT / "examples" / "06-chart-palette-demo" / "chart-palette-demo.html",
    ROOT / "examples" / "27-survey-board" / "survey.html",
    ROOT / "examples" / "31-survey-crosstab" / "survey-crosstab.html",
    ROOT / "examples" / "43-heatmap" / "varmekart.html",
)


def run_check(html: str, tmp: pathlib.Path, name: str, *, cvd: bool = False) -> tuple[int, str]:
    path = tmp / name
    path.write_text(html, encoding="utf-8")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        code = verify_a11y.check(path, ("chromium",), quiet=True, cvd=cvd)
    return code, buf.getvalue()


def main() -> int:
    if not pw_pool.activate():
        print("ERROR: playwright is not installed, so nothing was measured.\n"
              "       uv sync --extra verify && uv run playwright install chromium")
        return 2
    s = _harness.Suite()
    s.eq("the tool is a file", TOOL.is_file(), True)
    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        code, clean_out = run_check(CLEAN, tmp, "clean.html")
        s.eq("a clean page exits 0", code, 0)
        s.eq("and prints no rule name", [r for r in RULES if r + " " in clean_out], [])

        mutants = {
            "lang": CLEAN.replace('<html lang="nb">', "<html>"),
            "heading": CLEAN.replace("<h1>Salg per region</h1>", "<h1>Salg per region</h1><h1>Igjen</h1>"),
            "heading-levels": CLEAN.replace("<h2>Tabell</h2>", "<h4>Tabell</h4>"),
            "control-name": CLEAN.replace('<button class="btn">Oppdater</button>', '<button class="btn"></button>'),
            "label-gone": CLEAN.replace('<label for="region">Region</label>', ""),
            "svg-name": CLEAN.replace(' role="img" aria-label="Søylediagram"', ""),
            "svg-text-contrast": CLEAN.replace(
                '<rect width="120" height="40" fill="#2F5D9E"></rect>',
                '<text x="10" y="25" font-size="14" fill="#cccccc">Lav kontrast</text>',
            ),
            "contrast": CLEAN.replace("color:#10161a", "color:#bbbbbb"),
            "contrast-brand": CLEAN.replace('class="btn">Oppdater', 'class="btn" style="background:#ffffff;color:#ffffff">Oppdater'),
            "contrast-select": CLEAN.replace(
                '<select id="region">',
                '<select id="region" style="background-color:#1a1a1a;color:#1a1a1a;'
                'background-image:url(\'data:image/svg+xml,%3Csvg%20xmlns=%22http://www.w3.org/2000/svg%22/%3E\');'
                'background-repeat:no-repeat">'),
            "duplicate-id": CLEAN.replace("<p>Ett tall per region.</p>", '<p id="region">Ett tall per region.</p>'),
            "tabindex": CLEAN.replace('<button class="btn">', '<button class="btn" tabindex="3">'),
            "aria-hidden": CLEAN.replace('<button class="btn">', '<button class="btn" aria-hidden="true">'),
        }
        for name, html in mutants.items():
            code, out = run_check(html, tmp, f"{name}.html")
            rule = RULE_MAP.get(name, name)
            s.eq(f"mutant {name}: exits 1", code, 1)
            s.eq(f"mutant {name}: reported under '{rule}'", rule in out, True)
            s.eq(f"the clean page does not already have '{rule}'", rule + " " in clean_out, False)

        tinted = CLEAN.replace(
            "h1 { font-size:24px; }",
            "h1 { font-size:24px; }\n  .tint { background:rgba(0,52,62,.07); padding:8px; }",
        ).replace("<h2>Tabell</h2>", '<h2 class="tint">Tabell</h2>')
        s.eq("a 7% tint behind dark text is not a contrast finding", run_check(tinted, tmp, "tinted.html")[0], 0)

        svg_white_on_blue = CLEAN.replace(
            '<rect width="120" height="40" fill="#2F5D9E"></rect>',
            '<rect width="120" height="40" fill="#2F5D9E"></rect>'
            '<text x="60" y="25" text-anchor="middle" font-size="14" fill="#ffffff">Hvit</text>',
        )
        s.eq("white SVG text over dark #2F5D9E rect passes contrast",
             run_check(svg_white_on_blue, tmp, "svg-white-blue.html")[0], 0)

        svg_dark_on_navy = CLEAN.replace(
            '<rect width="120" height="40" fill="#2F5D9E"></rect>',
            '<rect width="120" height="40" fill="#1B2A4A"></rect>'
            '<text x="60" y="25" text-anchor="middle" font-size="14" fill="#10161a">Mørk</text>',
        )
        dn_code, dn_out = run_check(svg_dark_on_navy, tmp, "svg-dark-navy.html")
        s.eq("dark SVG text over dark #1B2A4A rect exits 1", dn_code, 1)
        s.eq("dark SVG text over dark #1B2A4A rect reported under 'contrast'", "contrast" in dn_out, True)

        icon = '<svg width="16" height="16" viewBox="0 0 16 16"><circle cx="8" cy="8" r="3"></circle></svg>'
        hidden = CLEAN.replace(
            '<svg role="img" aria-label="Søylediagram"',
            '<button class="btn" aria-label="Bytt tema">' + icon.replace("<svg ", '<svg aria-hidden="true" ')
            + '</button><span aria-hidden="true">' + icon + '</span><svg role="img" aria-label="Søylediagram"',
        )
        s.eq("an icon inside an aria-hidden container is not an unnamed image", run_check(hidden, tmp, "hidden.html")[0], 0)
        s.eq("and the same icon outside one is reported",
             run_check(hidden.replace('<span aria-hidden="true">', "<span>"), tmp, "unhidden.html")[0], 1)

        frag_code, frag_out = run_check(CLEAN.split("<body>")[1].split("</body>")[0], tmp, "piece.fragment.html")
        s.eq("an HTML fragment is skipped, not failed", frag_code, 0)
        s.eq("and says why", "fragment" in frag_out, True)

        done = subprocess.run([sys.executable, str(TOOL), str(tmp / "gone.html"), "--quiet"], capture_output=True, text=True)
        s.eq("a missing file exits 2", done.returncode, 2)

        # --cvd: colour-vision deficiency simulation (Vienot 1999 deuteranopia & protanopia)
        s.eq("clean page passes under --cvd", run_check(CLEAN, tmp, "clean-cvd.html", cvd=True)[0], 0)

        safe_pair = CLEAN.replace(
            '<rect width="120" height="40" fill="#2F5D9E"></rect>',
            '<rect x="0" width="55" height="40" fill="#2b4c7e"></rect>'
            '<rect x="65" width="55" height="40" fill="#b8860b"></rect>',
        )
        s.eq("blue vs amber SVG series passes --cvd", run_check(safe_pair, tmp, "cvd-safe.html", cvd=True)[0], 0)

        deutan_clash = CLEAN.replace(
            '<rect width="120" height="40" fill="#2F5D9E"></rect>',
            '<rect x="0" width="55" height="40" fill="#d62728"></rect>'
            '<rect x="65" width="55" height="40" fill="#2ca02c"></rect>',
        )
        s.eq("red vs green SVG clash is ignored when --cvd is off (strictly opt-in)",
             run_check(deutan_clash, tmp, "cvd-deut-off.html", cvd=False)[0], 0)
        d_code, d_out = run_check(deutan_clash, tmp, "cvd-deut.html", cvd=True)
        s.eq("red vs green SVG clash exits 1 under --cvd", d_code, 1)
        s.eq("reports cvd-deuteranopia rule", "cvd-deuteranopia" in d_out, True)
        s.eq("names both colliding hex colours", "#2ca02c" in d_out and "#d62728" in d_out, True)

        protan_clash = CLEAN.replace(
            '<rect width="120" height="40" fill="#2F5D9E"></rect>',
            '<rect x="0" width="55" height="40" fill="#d62728"></rect>'
            '<rect x="65" width="55" height="40" fill="#2d5a28"></rect>',
        )
        p_code, p_out = run_check(protan_clash, tmp, "cvd-prot.html", cvd=True)
        s.eq("red vs dark-green SVG clash exits 1 under --cvd", p_code, 1)
        s.eq("reports cvd-protanopia rule", "cvd-protanopia" in p_out, True)

        legend_clash = CLEAN.replace(
            '<h2 id="detaljer">Detaljer</h2>',
            '<ul class="legend"><li><span class="sw" style="display:inline-block;width:12px;height:12px;background:#d62728"></span>A</li>'
            '<li><span class="sw" style="display:inline-block;width:12px;height:12px;background:#2ca02c"></span>B</li></ul>'
            '<h2 id="detaljer">Detaljer</h2>',
        )
        lg_code, lg_out = run_check(legend_clash, tmp, "cvd-legend.html", cvd=True)
        s.eq("red vs green legend swatches exit 1 under --cvd", lg_code, 1)
        s.eq("legend clash reported under cvd-deuteranopia", "cvd-deuteranopia" in lg_out, True)

        # Translucent alpha compositing: #d62728 vs #1e782d passes opaque (uncomposited dE ~23.3),
        # but collapses under deuteranopia at fill-opacity=0.45 on BOTH white and dark #0f1a2e.
        opaque_rg = CLEAN.replace(
            '<rect width="120" height="40" fill="#2F5D9E"></rect>',
            '<rect x="0" width="55" height="40" fill="#d62728"></rect>'
            '<rect x="65" width="55" height="40" fill="#1e782d"></rect>',
        )
        s.eq("opaque #d62728 vs #1e782d passes --cvd (control: uncomposited passes)",
             run_check(opaque_rg, tmp, "cvd-opaque-rg.html", cvd=True)[0], 0)

        trans_white = CLEAN.replace(
            '<rect width="120" height="40" fill="#2F5D9E"></rect>',
            '<rect x="0" width="55" height="40" fill="#d62728" fill-opacity="0.45"></rect>'
            '<rect x="65" width="55" height="40" fill="#1e782d" fill-opacity="0.45"></rect>',
        )
        s.eq("translucent #d62728 vs #1e782d on white ignored when --cvd is off",
             run_check(trans_white, tmp, "cvd-trans-white-off.html", cvd=False)[0], 0)
        tw_code, tw_out = run_check(trans_white, tmp, "cvd-trans-white.html", cvd=True)
        s.eq("translucent #d62728 vs #1e782d (0.45) on white exits 1 under --cvd", tw_code, 1)
        s.eq("translucent on white reports cvd-deuteranopia", "cvd-deuteranopia" in tw_out, True)

        trans_dark = (
            CLEAN.replace("body { background:#ffffff; color:#10161a; font:16px/1.5 system-ui, sans-serif; }",
                          "body { background:#0f1a2e; color:#f7f5ef; font:16px/1.5 system-ui, sans-serif; }\n"
                          "  a { color:#9cc0e8; }\n"
                          "  select { background:#1b3559; color:#f7f5ef; }")
                 .replace('<rect width="120" height="40" fill="#2F5D9E"></rect>',
                          '<rect x="0" width="55" height="40" fill="#d62728" fill-opacity="0.45"></rect>'
                          '<rect x="65" width="55" height="40" fill="#1e782d" fill-opacity="0.45"></rect>')
        )
        s.eq("translucent #d62728 vs #1e782d on dark #0f1a2e passes when --cvd is off",
             run_check(trans_dark, tmp, "cvd-trans-dark-off.html", cvd=False)[0], 0)
        td_code, td_out = run_check(trans_dark, tmp, "cvd-trans-dark.html", cvd=True)
        s.eq("translucent #d62728 vs #1e782d (0.45) on dark #0f1a2e exits 1 under --cvd", td_code, 1)
        s.eq("translucent on dark #0f1a2e reports cvd-deuteranopia", "cvd-deuteranopia" in td_out, True)

        # SVG <polyline> and <line> series marks vs hairline grid <line>
        polyline_clash = CLEAN.replace(
            '<rect width="120" height="40" fill="#2F5D9E"></rect>',
            '<polyline fill="none" stroke="#d62728" stroke-width="2.5" points="0,32 60,8 120,24"></polyline>'
            '<polyline fill="none" stroke="#2ca02c" stroke-width="2.5" points="0,16 60,30 120,10"></polyline>',
        )
        s.eq("red vs green <polyline> ignored when --cvd is off",
             run_check(polyline_clash, tmp, "cvd-poly-off.html", cvd=False)[0], 0)
        pl_code, pl_out = run_check(polyline_clash, tmp, "cvd-poly.html", cvd=True)
        s.eq("red vs green <polyline> (stroke-width 2.5) exits 1 under --cvd", pl_code, 1)
        s.eq("<polyline> clash reported under cvd-deuteranopia", "cvd-deuteranopia" in pl_out, True)

        line_clash = CLEAN.replace(
            '<rect width="120" height="40" fill="#2F5D9E"></rect>',
            '<line x1="0" y1="12" x2="120" y2="12" stroke="#d62728" stroke-width="2.5"></line>'
            '<line x1="0" y1="28" x2="120" y2="28" stroke="#2ca02c" stroke-width="2.5"></line>',
        )
        ln_code, ln_out = run_check(line_clash, tmp, "cvd-line.html", cvd=True)
        s.eq("red vs green <line> (stroke-width 2.5) exits 1 under --cvd", ln_code, 1)
        s.eq("<line> clash reported under cvd-deuteranopia", "cvd-deuteranopia" in ln_out, True)

        grid_hairline = CLEAN.replace(
            '<rect width="120" height="40" fill="#2F5D9E"></rect>',
            '<line class="grid" x1="0" y1="10" x2="120" y2="10" stroke="#d62728" stroke-width="1"></line>'
            '<line class="grid" x1="0" y1="20" x2="120" y2="20" stroke="#2ca02c" stroke-width="1"></line>'
            '<line class="gl" x1="0" y1="30" x2="120" y2="30" stroke="#d62728" stroke-width="2"></line>'
            '<line class="gl" x1="0" y1="36" x2="120" y2="36" stroke="#2ca02c" stroke-width="2"></line>'
            '<rect x="0" width="55" height="40" fill="#2b4c7e"></rect>',
        )
        s.eq("hairline grid <line> and class=gl chrome do not trigger false CVD positives",
             run_check(grid_hairline, tmp, "cvd-grid-hairline.html", cvd=True)[0], 0)

    s.eq("the hello dashboard exists", EXAMPLE.is_file(), True)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = verify_a11y.main([str(EXAMPLE)])
    out = buf.getvalue()
    s.eq("verify_a11y on the hello dashboard exits 0", rc, 0)
    s.eq("and measured text rather than nothing", "text runs measured" in out, True)
    s.eq("and says what it did not check", "not checked here" in out, True)
    s.eq("default run emits no CVD output", "(cvd)" not in out and "series colour" not in out, True)

    for ex in CVD_EXAMPLES:
        s.eq(f"shipped example exists: {ex.parent.name}/{ex.name}", ex.is_file(), True)
        cbuf = io.StringIO()
        with contextlib.redirect_stdout(cbuf):
            crc = verify_a11y.main([str(ex), "--cvd"])
        cout = cbuf.getvalue()
        s.eq(f"verify_a11y --cvd passes on {ex.parent.name}/{ex.name}", crc, 0)
        s.eq(f"--cvd prints series colour count for {ex.name}", "series colour(s) checked" in cout, True)
        s.eq(f"--cvd updates not-checked footer for {ex.name}", "tritanopia" in cout, True)
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
