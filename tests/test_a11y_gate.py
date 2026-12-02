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
            "contrast-brand": "contrast", "contrast-select": "contrast"}


def run_check(html: str, tmp: pathlib.Path, name: str) -> tuple[int, str]:
    path = tmp / name
    path.write_text(html, encoding="utf-8")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        code = verify_a11y.check(path, ("chromium",), quiet=True)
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

    s.eq("the hello dashboard exists", EXAMPLE.is_file(), True)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = verify_a11y.main([str(EXAMPLE)])
    out = buf.getvalue()
    s.eq("verify_a11y on the hello dashboard exits 0", rc, 0)
    s.eq("and measured text rather than nothing", "text runs measured" in out, True)
    s.eq("and says what it did not check", "not checked here" in out, True)
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
