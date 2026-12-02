#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""test_token_contract.py — prove tools/tun_tokens.py enforces what docs/22 promises."""
from __future__ import annotations

import contextlib, json, os, pathlib, re, shutil, subprocess, sys, tempfile, xml.etree.ElementTree as ET

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "tools"))
sys.path.insert(0, str(REPO / "tests"))

import tun_tokens as tok  # noqa: E402
from _harness import Suite  # noqa: E402

SVG_NS = "{http://www.w3.org/2000/svg}"
GOOD_SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1" role="img" aria-label="x"><rect width="1" height="1"/></svg>'


@contextlib.contextmanager
def without_env(key: str = "TUN_PALETTE"):
    old = os.environ.pop(key, None)
    try: yield
    finally:
        if old is not None: os.environ[key] = old
        else: os.environ.pop(key, None)


def svg_problems(text: str) -> list[str]:
    try: root = ET.fromstring(text)
    except ET.ParseError as exc: return [f"not well-formed XML ({exc})"]
    out = []
    if root.tag != SVG_NS + "svg": out.append("root is not <svg> in the SVG namespace")
    if not root.get("viewBox"): out.append("no viewBox")
    if root.get("role") != "img" or not root.get("aria-label"): out.append("no role=img with an aria-label")
    if re.search(r"""url\((?!\s*['"]?#)|@import""", text): out.append("fetches through url() or @import")
    for el in root.iter():
        local = el.tag.split("}")[-1]
        if local in ("script", "foreignObject"): out.append(f"has <{local}>")
        if local in ("set", "animate") and el.get("attributeName", "").endswith("href"): out.append(f"<{local}> rewrites href")
        for k, v in el.attrib.items():
            attr = k.split("}")[-1]
            if attr.lower().startswith("on"): out.append(f"has event handler {attr}")
            if attr == "href" and not v.startswith("#"): out.append(f"references {v}")
    return out


def raises_exit(fn) -> str | None:
    try: fn(); return None
    except SystemExit as exc: return str(exc)


def main() -> int:
    s = Suite()
    contract = (REPO / "docs" / "22-plugin-contract.md").read_text("utf-8")
    theme_css = "".join((REPO / "tools" / "tokens" / n).read_text("utf-8") for n in ("theme-light.css", "theme-dark.css"))
    s.chk(len(tok.REQUIRED_SLOTS) == 9 and len(set(tok.REQUIRED_SLOTS)) == 9
          and all(sl in contract for sl in tok.REQUIRED_SLOTS)
          and not (set(re.findall(r"var\((--palette-[a-z-]+)\)", theme_css)) - set(tok.REQUIRED_SLOTS)),
          "9 unique required slots documented in docs/22 and covering themes")

    found = tok.discover_plugins(); have_plugins = bool(found)
    for rel_p in ["tools/tokens/palette-neutral.css", *(["plugins/tun/tokens/palette.css"] if have_plugins else [])]:
        p = REPO / rel_p
        s.chk(p.is_file() and tok.missing_slots(p.read_text("utf-8")) == [], f"{rel_p} complete")

    with without_env():
        s.eq("default neutral", tok.palette_path(), (tok.NEUTRAL_PALETTE, "core:neutral"))
        if have_plugins:
            providers = [p for p in found if "tokens" in (p.get("provides") or [])]
            if len(providers) > 1:
                pids = sorted(str(p.get("id")) for p in providers)
                err = raises_exit(lambda: tok.palette_path(prefer_plugin=True))
                s.chk(err is not None and all(pid in err for pid in pids), "multiple providers refused")
                for p in providers:
                    pal = (p["_dir"] / p["tokens"]["palette"]).resolve()
                    os.environ["TUN_PALETTE"] = str(pal.relative_to(REPO))
                    try:
                        sp, ss = tok.palette_path()
                        s.chk(sp.resolve() == pal and ss.startswith("TUN_PALETTE="), f"TUN_PALETTE selects {p['id']}")
                    finally: os.environ.pop("TUN_PALETTE", None)
            elif len(providers) == 1:
                sp, ss = tok.palette_path(prefer_plugin=True)
                s.chk(sp.is_file() and ss.startswith("plugin:"), "single provider resolved")
            else: s.eq("fallback neutral", tok.palette_path(prefer_plugin=True)[1], "core:neutral")
        else: s.eq("fallback neutral without plugins", tok.palette_path(prefer_plugin=True)[1], "core:neutral")

    err = raises_exit(lambda: tok.validate_palette(":root{--palette-ink:#000}", "test"))
    s.chk(tok.missing_slots(":root{--palette-ink:#000}") == list(tok.REQUIRED_SLOTS[1:])
          and "--palette-surface" in tok.missing_slots("/* --palette-surface */")
          and err is not None and "--palette-surface" in err and "var()" in err
          and raises_exit(lambda: tok.validate_palette(tok.NEUTRAL_PALETTE.read_text("utf-8"), "test")) is None,
          "missing_slots & validate_palette")

    os.environ["TUN_PALETTE"] = "does/not/exist.css"
    try:
        err = raises_exit(tok.palette_path)
        s.chk(err is not None and "does/not/exist.css" in err, "nonexistent TUN_PALETTE fails loudly")
    finally: os.environ.pop("TUN_PALETTE", None)

    with tempfile.TemporaryDirectory() as td:
        bad = pathlib.Path(td) / "bad.css"; bad.write_text(":root{--palette-ink:#000}", "utf-8")
        os.environ["TUN_PALETTE"] = str(bad)
        try: s.chk(raises_exit(tok.load_token_css) is not None, "incomplete TUN_PALETTE fails")
        finally: os.environ.pop("TUN_PALETTE", None)
        s.eq("outside path rel()", tok.rel(bad), str(bad))

    s.eq("discovery sorted", [p.get("id") for p in found], sorted(str(p.get("id")) for p in found))
    if have_plugins:
        s.chk({"eksempel", "tun"}.issubset({p.get("id") for p in found})
              and found[0].get("provides") == ["tokens", "assets", "tenant_facts"] and found[0].get("private") is True,
              "plugin manifest fields parsed")

    s.eq("clean SVG", svg_problems(GOOD_SVG), [])
    for lbl, mut, want in (
        ("no ns", GOOD_SVG.replace(' xmlns="http://www.w3.org/2000/svg"', ""), "root is not <svg> in the SVG namespace"),
        ("no viewBox", GOOD_SVG.replace(' viewBox="0 0 1 1"', ""), "no viewBox"),
        ("no aria-label", GOOD_SVG.replace(' aria-label="x"', ""), "no role=img with an aria-label"),
        ("remote url()", GOOD_SVG.replace("<rect", '<rect fill="url(https://e.x/a)"'), "fetches through url() or @import"),
        ("script", GOOD_SVG.replace("<rect", "<script>1</script><rect"), "has <script>"),
        ("foreignObject", GOOD_SVG.replace("<rect", "<foreignObject/><rect"), "has <foreignObject>"),
        ("onload", GOOD_SVG.replace("<rect", '<rect onload="x()"'), "has event handler onload"),
        ("external href", GOOD_SVG.replace("<rect", '<image href="https://e.x/a.png"/><rect'), "references https://e.x/a.png"),
        ("SMIL href", GOOD_SVG.replace("<rect", '<set attributeName="href" to="https://e.x/a"/><rect'), "<set> rewrites href"),
    ):
        s.eq(f"SVG rejects {lbl}", svg_problems(mut), [want])
    s.chk(svg_problems(GOOD_SVG.replace("<rect", '<use href="#a"/><rect')) == []
          and svg_problems(GOOD_SVG.replace("<rect", "<rect fill=\"url('#a')\"")) == [], "internal #ref allowed")

    assets_n = facts_n = 0
    for p in found:
        pid = p.get("id")
        if (amap := p.get("assets")) is not None:
            s.chk("assets" in (p.get("provides") or []) and isinstance(amap, dict), f"{pid}: assets map")
            for nm, rp in amap.items():
                fp = (p["_dir"] / rp).resolve()
                ok = p["_dir"].resolve() in fp.parents and fp.is_file()
                s.chk(ok and svg_problems(fp.read_text("utf-8")) == [], f"{pid}:{nm} SVG valid")
                assets_n += int(ok)
        decl, rf = "tenant_facts" in (p.get("provides") or []), p.get("tenant_facts")
        s.eq(f"{pid}: tenant_facts match", decl, rf is not None)
        if decl and isinstance(rf, str):
            fp = (p["_dir"] / rf).resolve(); facts = json.loads(fp.read_text("utf-8"))
            art = (facts.get("atlassian") or {}).get("artifacts")
            s.chk(p["_dir"].resolve() in fp.parents and facts.get("schema") == "tun.tenant-facts/v1"
                  and (art is None or len(str(art.get("classification_ceiling", ""))) > 20), f"{pid}: tenant_facts valid")
            facts_n += 1

    if have_plugins:
        tun = next((p for p in found if p.get("id") == "tun"), {})
        derive = REPO / "plugins" / "tun" / "assets" / "derive_marks.py"
        s.chk(sorted((tun.get("assets") or {}).keys()) == ["favicon", "logo", "logo-mono", "mark"]
              and assets_n >= 3 and facts_n >= 1
              and subprocess.run([sys.executable, str(derive), "--check"], capture_output=True).returncode == 0,
              "tun assets & derive_marks --check")
        with tempfile.TemporaryDirectory() as td:
            cp = pathlib.Path(td)
            for f in [*derive.parent.glob("*.svg"), derive]: shutil.copy(f, cp / f.name)
            (cp / "mark.svg").write_text((cp / "mark.svg").read_text("utf-8").replace('x="80"', 'x="81"'), "utf-8")
            r = subprocess.run([sys.executable, str(cp / derive.name), "--check"], capture_output=True, text=True)
            s.eq("derive_marks catches edit", (r.returncode, "stale: mark.svg" in r.stdout), (1, True))

    real_p = tok.PLUGINS_DIR
    with tempfile.TemporaryDirectory() as td:
        fake = pathlib.Path(td) / "plugins"
        for n in ("aaa", "zzz"):
            d = fake / n / "tokens"; d.mkdir(parents=True)
            (d / "palette.css").write_text(":root{" + "".join(f"{sl}:#000;" for sl in tok.REQUIRED_SLOTS) + "}", "utf-8")
            (fake / n / "manifest.json").write_text(json.dumps({"id": n, "provides": ["tokens"], "tokens": {"palette": "tokens/palette.css"}}), "utf-8")
        try:
            tok.PLUGINS_DIR = fake
            with without_env():
                err = raises_exit(lambda: tok.palette_path(prefer_plugin=True))
                s.chk(err is not None and "aaa" in err and "zzz" in err, "two providers refused")
                (fake / "aaa" / "manifest.json").write_text("{bad", "utf-8")
                s.chk(raises_exit(tok.discover_plugins) is not None, "malformed manifest refused")
        finally: tok.PLUGINS_DIR = real_p

    with without_env():
        css, _ = tok.load_token_css()
        s.chk(css.index("--palette-ink:") < css.index("--ink:") and css.index("--status-positive") < css.index("--ok:")
              and tok.missing_slots(css) == [] and "--eksempel-" not in css, "load order & unbranded default")
    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
