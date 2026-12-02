#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""No builder writes the builder's OS user name or home path into an artefact."""
from __future__ import annotations

import importlib.util, os, pathlib, re, sys, tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import ROOT, Suite, call_builder  # noqa: E402

CSV = ROOT / "examples" / "01-hello-dashboard" / "salgsdata.csv"
SPEC = ROOT / "examples" / "23-process-diagram" / "tun-workflow.process.txt"
EDITABLE = ROOT / "examples" / "24-editable-document" / "build_editable_document.py"
CANARY = "canary-os-user-7f3a"
CANARY_ENV = {"LOGNAME": CANARY, "USER": CANARY, "LNAME": CANARY, "USERNAME": CANARY}


def build_rows(out: pathlib.Path, *extra: str, env: dict | None = None):
    return call_builder("build_dashboard", ["--data", str(CSV), "--title", "t", "--dimension", "Produkt",
                                            "--measure", "Belop", "--time", "Maaned", "--out", str(out), *extra], extra_env=env or CANARY_ENV)


def build_cube(out: pathlib.Path, *extra: str, env: dict | None = None):
    return call_builder("build_cube_dashboard", ["--data", str(CSV), "--title", "t", "--dims", "Region,Produkt",
                                                 "--time", "Maaned", "--measures", "Belop:sum", "--out", str(out), *extra], extra_env=env or CANARY_ENV)


def build_process(out: pathlib.Path, spec: pathlib.Path = SPEC, env: dict | None = None):
    return call_builder("build_process_diagram", [str(spec), "--out", str(out)], extra_env=env or CANARY_ENV)


def field(pattern: str, html: str, missing: str) -> str:
    m = re.search(pattern, html)
    return m.group(1).strip() if m else missing


def palette_under_fake_home(s: Suite, tmp: pathlib.Path) -> None:
    home = tmp / "Users" / CANARY
    neutral = (ROOT / "tools" / "tokens" / "palette-neutral.css").read_text(encoding="utf-8")
    nested, flat = home / "brand-plugin" / "palette.css", home / "palette.css"
    for p in (nested, flat):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(neutral, encoding="utf-8")
    base = {**CANARY_ENV, "HOME": str(home), "USERPROFILE": str(home)}
    leaks = lambda html: [x for x in (str(home), home.as_posix(), CANARY, str(tmp)) if x in html]  # noqa: E731

    for palette in (nested, flat):
        env = {**base, "TUN_PALETTE": str(palette)}
        where = palette.parent.name if palette is nested else "home"
        for name, build in (("rows", build_rows), ("cube", build_cube)):
            out = tmp / f"{name}-{where}.html"
            r = build(out, env=env)
            s.chk(r.returncode == 0, f"{name}, TUN_PALETTE in {where}: builds", r.stderr[-200:])
            html = out.read_text(encoding="utf-8") if out.exists() else ""
            s.chk(not leaks(html), f"{name}, TUN_PALETTE in {where}: no home path in the file", str(leaks(html)))
        out = tmp / f"process-{where}.html"
        r = build_process(out, env=env)
        s.chk(r.returncode == 0, f"process, TUN_PALETTE in {where}: builds", r.stderr[-200:])
        html = out.read_text(encoding="utf-8") if out.exists() else ""
        pline = field(r"Palette *: *(.*)", html, "<no Palette line>")
        s.chk(not leaks(html), f"process, TUN_PALETTE in {where}: no home path in the file", str(leaks(html)))
        s.chk(pline.startswith("TUN_PALETTE=") and pline.endswith("palette.css"),
              f"process, TUN_PALETTE in {where}: provenance still names the override", pline)
        if palette is nested:
            s.chk("brand-plugin/palette.css" in pline, "process: the plugin directory name stays", pline)

    spec = tmp / "abs-palette.process.txt"
    spec.write_text(re.sub(r"(?m)^palette: .*$", f"palette: {nested}", SPEC.read_text("utf-8")), encoding="utf-8")
    out = tmp / "process-spec.html"
    r = build_process(out, spec=spec, env=base)
    s.chk(r.returncode == 0, "process, absolute palette: in the spec: builds", r.stderr[-200:])
    html = out.read_text(encoding="utf-8") if out.exists() else ""
    s.chk(not leaks(html), "process, absolute palette: in the spec: no home path in the file", str(leaks(html)))
    s.chk(field(r"Palette *: *(.*)", html, "").startswith("spec:"), "process, absolute palette: provenance says spec:")

    out = tmp / "editable.html"
    saved = os.environ.copy()
    try:
        os.environ.update({**base, "TUN_PALETTE": str(nested)})
        sp = importlib.util.spec_from_file_location("b_edit", EDITABLE)
        b = importlib.util.module_from_spec(sp); sp.loader.exec_module(b)  # noqa: E702
        b.OUT = out; b.build()  # noqa: E702
        ok_ed, err_ed = True, ""
    except Exception as exc:
        ok_ed, err_ed = False, str(exc)
    finally:
        os.environ.clear(); os.environ.update(saved)  # noqa: E702
    s.chk(ok_ed, "example 24, TUN_PALETTE in brand-plugin: builds", err_ed)
    html = out.read_text(encoding="utf-8") if out.exists() else ""
    s.chk(bool(html) and not leaks(html), "example 24, TUN_PALETTE in brand-plugin: no home path in the file", str(leaks(html)))


def documented_commands(rel: str) -> list[str]:
    lines = (ROOT / rel).read_text(encoding="utf-8").splitlines()
    out = []
    for i, line in enumerate(lines):
        if re.search(r"python3? +tools/build_(cube_)?dashboard\.py", line):
            block = [line]
            while block[-1].rstrip().endswith("\\") and i + len(block) < len(lines):
                block.append(lines[i + len(block)])
            out.append(" ".join(block))
    return out


def main() -> int:
    s = Suite()
    req = lambda h: field(r"Requested by: *(.*)", h, "<no Requested by line>")  # noqa: E731
    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        for name, build in (("rows", build_rows), ("cube", build_cube)):
            out = tmp / f"{name}.html"
            r = build(out)
            s.chk(r.returncode == 0, f"{name}: builds without --requested-by", r.stderr[-200:])
            html = out.read_text("utf-8") if out.exists() else ""
            s.chk(CANARY not in html, f"{name}: the OS user name is nowhere in the file")
            s.chk(req(html) == "not stated", f"{name}: provenance says 'not stated'", req(html))
            out = tmp / f"{name}-role.html"
            build(out, "--requested-by", "Analyseteamet")
            html = out.read_text("utf-8") if out.exists() else ""
            s.chk(req(html) == "Analyseteamet", f"{name}: --requested-by lands in provenance", req(html))
            s.chk(CANARY not in html, f"{name}: and the OS user name is still absent")
        palette_under_fake_home(s, tmp)

    ex03 = (ROOT / "examples" / "03-cube-dashboard" / "transaksjoner.html").read_text("utf-8")
    s.chk('"built_by"' not in ex03, "example 03: no built_by field left in META")
    s.chk(req(ex03) == "Prosjekteier", "example 03: provenance names a role", req(ex03))

    for rel in ("AGENTS.md", "START-HERE.md", "examples/03-cube-dashboard/README.md",
                "docs/07-portable-cube.md", "skills/tun-new/SKILL.md", "skills/tun-new/shapes.md", "README.md"):
        cmds = documented_commands(rel)
        if rel != "README.md":
            s.chk(bool(cmds), f"{rel}: has at least one builder command")
        missing = [c[:70] for c in cmds if "--requested-by" not in c]
        s.chk(not missing, f"{rel}: every builder command passes --requested-by", str(missing))
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
