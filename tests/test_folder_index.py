#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Folder index tests: provenance cards, bare files, fragment skip, escaping, no-script, i18n, determinism."""
from __future__ import annotations

import pathlib
import re
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "34-folder-index"
sys.path.insert(0, str(ROOT / "tests"))
from _harness import RunResult, Suite, call_builder  # noqa: E402


def build(folder: pathlib.Path, *extra: str) -> RunResult:
    return call_builder("build_index", [
        "--dir", str(folder), "--title", "Oversikt", "--requested-by", "Innsikt", *extra], epoch="1767323045")


def prov(path: pathlib.Path, field: str) -> str:
    m = re.search(rf"^\s*{field}\s*:\s*(.+?)\s*$", path.read_text("utf-8")[:8192], re.M)
    return m.group(1) if m else ""


def main() -> int:
    s = Suite()
    with tempfile.TemporaryDirectory() as td:
        folder = pathlib.Path(td) / "dashboards"
        folder.mkdir()
        names = ["saker-dashboard.html", "saker-register.html", "saker-sammenligning.html"]
        for name in names:
            (folder / name).write_bytes((EXAMPLE / name).read_bytes())

        s.chk(build(folder).returncode == 0, "builder runs")
        page = (folder / "index.html").read_text("utf-8")
        links = re.findall(r'<h3><a href="([^"]+)">', page)
        s.eq("three cards sorted by file name", links, names)
        s.chk(all((folder / l).is_file() and "/" not in l and ":" not in l for l in links)
              and "index.html" not in links and page.count('<li class="card"') == 3,
              "relative links resolve, self omitted, 3 cards")

        for name in links:
            for field in ("Source data", "Built", "Requested by"):
                if want := prov(folder / name, field):
                    s.chk(want in page, f"{name}: {field} matches provenance")

        (folder / "gammel-rapport.html").write_text("<!DOCTYPE html><html lang=nb><head><title>Gammel</title></head><body></body></html>", "utf-8")
        (folder / "bilde.fragment.html").write_text("<div>fragment</div>", "utf-8")
        s.chk(build(folder).returncode == 0, "folder with bare file builds")
        page = (folder / "index.html").read_text("utf-8")
        s.chk("gammel-rapport.html" in page and 'id="bare"' in page and page.index('id="bare"') > page.index('id="built"')
              and "bilde.fragment.html" not in page and page.count('<li class="card"') == 3,
              "bare file in separate section, fragment skipped")

        (folder / "slem.html").write_text(
            "<!DOCTYPE html><html lang=nb><head><title>&lt;b&gt;Slem&lt;/b&gt;</title></head>"
            "<body><!-- PROVENANCE\n  Source data : noe\n  Built : i dag\n  Requested by: ingen --></body></html>", "utf-8")
        s.chk(build(folder).returncode == 0, "hostile title builds")
        spage = (folder / "index.html").read_text("utf-8")
        s.chk("<b>Slem</b>" not in spage and "&lt;b&gt;Slem&lt;/b&gt;" in spage, "markup title escaped")
        (folder / "slem.html").unlink()

        s.chk(str(folder) not in spage and str(pathlib.Path.home()) not in spage and folder.name in spage,
              "folder name kept, absolute path excluded")
        s.chk("<script" not in spage.lower() and "onclick" not in spage.lower() and "javascript:" not in spage.lower(),
              "zero scripts or inline handlers")

        (folder / "uten-opphav.html").write_text(
            "<!DOCTYPE html><html lang=nb><head><title>Uten</title></head><body><!-- PROVENANCE\n  Source data : noe\n  Built : i dag --></body></html>", "utf-8")
        build(folder)
        s.chk("ikke oppgitt" in (folder / "index.html").read_text("utf-8"), "missing field reads ikke oppgitt")
        (folder / "uten-opphav.html").unlink()

        s.chk(build(folder, "--lang", "en").returncode == 0, "English build runs")
        en = (folder / "index.html").read_text("utf-8")
        s.chk(all(w in en for w in ("The files in this folder", "Source", "Built", "Size", "Folder"))
              and not any(w in en for w in ("Filene i denne mappen", "Størrelse", "ikke oppgitt")),
              "English chrome clean")

        build(folder)
        first = (folder / "index.html").read_bytes()
        build(folder)
        s.eq("deterministic pinned rebuild", (folder / "index.html").read_bytes(), first)

        ex_links = re.findall(r'<h3><a href="([^"]+)">', (EXAMPLE / "index.html").read_text("utf-8"))
        s.chk(len(ex_links) == 3 and all((EXAMPLE / l).is_file() for l in ex_links), "committed example lists 3 committed files")
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
