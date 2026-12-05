#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""build_showcase.py: one document that shows every example this repository has."""
from __future__ import annotations

import argparse, asyncio, base64, gzip, hashlib, html, json, pathlib, re, struct, sys, tempfile, zlib

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import build_stamp, i18n, tun_brand  # noqa: E402
from tun_core import BUILDER_HELPERS, as_script_json, fill_template  # noqa: E402

TEMPLATE, STRINGS = ROOT / "templates" / "showcase.html", "showcase"
HEADING = re.compile(r"^#\s+(.+?)\s*$", re.M)
BASH = re.compile(r"```(?:bash|sh|console)\n(.*?)```", re.S)
NUMBERED = re.compile(r"^(\d+)-(.+)$")
MD_LINK = re.compile(r"\[([^\]]+)\]\([^)]+\)")
SIBLING_JS = re.compile(r'<script\b[^>]*\bsrc="((?:\./)?[^"/:]+)"[^>]*>\s*</script>', re.I)
SIBLING_CSS = re.compile(r'<link\b[^>]*\bhref="((?:\./)?[^"/:]+)"[^>]*>', re.I)
EXISTING_CARD = re.compile(r'<li class="card"[^>]*\bdata-live="(gzip:[^"]+)"[^>]*>.*?<img src="data:image/jpeg;base64,([^"]+)"', re.S)
CHIP_KEYS = ("chip_examples", "chip_builders", "chip_with_command", "chip_suites")
LIVE_PREFIX, GZIP_HEADER = "gzip:", bytes((0x1F, 0x8B, 8, 0, 0, 0, 0, 0, 2, 0xFF))
CARD_COPY = {
    "03-cube-dashboard": "Millions of rows compressed into one responsive cube. Change filters and compare exact totals without loading the original rows.",
    "04-generic-standalone-demo": "A standalone document with a table of contents and no chart assumptions. Shows how the same file format carries more than dashboards.",
    "06-chart-palette-demo": "Compare eight chart types across categorical, sequential and diverging palettes, with a table for readers who need the values.",
    "07-topbar-pattern-demo": "A responsive top bar with a menu, information panel and full-screen control in one self-contained file.",
    "10-consolidated-standalone-demo": "One file combining navigation, theme and branding patterns, tested against the documented sharing routes.",
    "13-js-free-standalone-poc": "A working page with no JavaScript. Compare its readable content and interactions with the scripted versions.",
    "14-chart-emulation-nojs-poc": "Twelve chart types rendered without script tags, so the data remains visible when JavaScript cannot run.",
    "15-chart-library-comparison-poc": "Three approaches to drawing charts side by side. Requires JavaScript and makes the trade-offs visible in the rendered page.",
    "16-embedding-mode-comparison-poc": "A diagnostic comparison of embedding modes. Shows why a file can contain data but appear empty in a preview.",
    "18-portable-slide-deck": "A responsive slide deck in one file, with portrait and landscape controls and guarded full-screen viewing.",
    "21-slide-deck-detail-overlay": "A slide deck with detail overlays. Open supporting material without leaving the presentation.",
    "26-kpi-board": "One KPI board in Norwegian and English, showing measure, label and feedback options on the same data.",
}


def read_example(folder: pathlib.Path) -> dict | None:
    readme = folder / "README.md"
    if not readme.is_file(): return None  # noqa: E701
    text = readme.read_text(encoding="utf-8", errors="replace")
    head = HEADING.search(text)
    title = re.sub(r"^\s*\d{1,2}\s*(?:[.):]|\u2014|\u2013|-)\s*", "", head.group(1).strip() if head else folder.name) or folder.name
    paras = [re.sub(r"[`*_]", "", ln) for para in re.split(r"\n\s*\n", text[head.end():] if head else text)
             if (ln := " ".join(p.strip() for p in para.strip().splitlines())) and not ln.startswith(("#", "|", "```", "-", "*", ">", "!"))]
    purpose, j = (paras[0] if paras else ""), 0
    while purpose.rstrip().endswith(":") and j + 1 < len(paras):
        j += 1; purpose = purpose.rstrip() + " " + paras[j].split(". ")[0].strip()  # noqa: E702
    if purpose.rstrip().endswith(":"): purpose = purpose.rstrip().rstrip(":") + "."  # noqa: E701
    purpose = CARD_COPY.get(folder.name, MD_LINK.sub(r"\1", purpose))
    cmds = BASH.findall(text)
    command = "\n".join(ln for ln in (l.strip() for l in cmds[0].strip().splitlines()) if ln and not ln.startswith("#")) if cmds else ""
    built = sorted(folder.glob("*.html"), key=lambda f: f.stat().st_size, reverse=True)
    return {"dir": folder, "slug": folder.name, "title": title, "purpose": purpose, "command": command,
            "page": next((p for p in built if p.name == "snapshot.html"), built[0] if built else None),
            "extra": len(built) - 1 if built else 0}


def encode_live(raw: bytes) -> str:
    deflate = zlib.compressobj(9, zlib.DEFLATED, -zlib.MAX_WBITS)
    member = GZIP_HEADER + deflate.compress(raw) + deflate.flush() + struct.pack("<II", zlib.crc32(raw), len(raw) & 0xFFFFFFFF)
    return LIVE_PREFIX + base64.b64encode(member).decode("ascii")


def decode_live(payload: str) -> bytes:
    if not payload.startswith(LIVE_PREFIX): raise ValueError("live payload is not marked as gzip")  # noqa: E701
    return gzip.decompress(base64.b64decode(payload[len(LIVE_PREFIX):], validate=True))


def inline_siblings(page: pathlib.Path) -> bytes:
    text, folder, folded = page.read_text(encoding="utf-8", errors="replace"), page.parent, 0

    def sub(match: re.Match, tag: str, css_only: bool = False) -> str:
        nonlocal folded
        cand = folder / match.group(1)
        if not cand.is_file() or (css_only and cand.suffix != ".css"): return match.group(0)  # noqa: E701
        folded += 1
        return f"<{tag}>\n{re.sub(rf'(?i)</({tag})', r'<\\/\1', cand.read_text(encoding='utf-8', errors='replace'))}\n</{tag}>"

    text = SIBLING_CSS.sub(lambda m: sub(m, "style", True), SIBLING_JS.sub(lambda m: sub(m, "script"), text))
    if folded: print(f"  folded {folded} sibling file(s) into {folder.name}/{page.name}", flush=True)  # noqa: E701
    return text.encode("utf-8")


def kind_of(slug: str) -> str:
    m = NUMBERED.match(slug)
    return (m.group(2) if m else slug).replace("-", " ")


DEFAULT_BASE_URL = "https://jkorsvik.github.io/tun/"


def static_url(base_url: str, slug: str, page: pathlib.Path | str) -> str:
    import urllib.parse
    return (f"{base_url.strip().rstrip('/')}/examples/"
            f"{urllib.parse.quote(slug, safe='')}/"
            f"{urllib.parse.quote(pathlib.Path(page).name, safe='')}")


def _cache_file(width: int, height: int, quality: int) -> pathlib.Path:
    import os
    uid = os.getuid() if hasattr(os, "getuid") else "u"
    return pathlib.Path(tempfile.gettempdir()) / f"tun-showcase-v2-{uid}-{width}x{height}-q{quality}.json"


def _save_cache(cache: dict[str, tuple[str, str]], width: int, height: int, quality: int) -> None:
    import os
    cf = _cache_file(width, height, quality)
    tmp = cf.with_suffix(f".{os.getpid()}.tmp")
    try:
        tmp.write_text(json.dumps(cache), encoding="utf-8")
        tmp.replace(cf)
    except Exception:
        tmp.unlink(missing_ok=True)


def _load_cache(target: pathlib.Path, needed: set[str], width: int, height: int, quality: int) -> dict[str, tuple[str, str]]:
    cache: dict[str, tuple[str, str]] = {}
    if (cf := _cache_file(width, height, quality)).is_file():
        try: cache = {k: (v[0], v[1]) for k, v in json.loads(cf.read_text(encoding="utf-8")).items()}  # noqa: E701
        except Exception: pass  # noqa: E701
    if needed <= set(cache) or (width, height, quality) != (900, 600, 72): return cache  # noqa: E701
    seeded = False
    for cand in (target, ROOT / "examples" / "54-showcase" / "oversikt.html"):
        if cand.is_file():
            try:
                for payload, shot_b64 in EXISTING_CARD.findall(cand.read_text(encoding="utf-8")):
                    if (digest := hashlib.sha256(decode_live(payload)).hexdigest()) not in cache:
                        cache[digest] = (shot_b64, payload); seeded = True  # noqa: E702
            except Exception: pass  # noqa: E701
        if needed <= set(cache): break  # noqa: E701
    if seeded: _save_cache(cache, width, height, quality)  # noqa: E701
    return cache


def shoot(pages: list[pathlib.Path], width: int, height: int, quality: int) -> dict[pathlib.Path, bytes]:
    try: from playwright.async_api import async_playwright  # noqa: E701
    except ImportError:
        sys.exit("build_showcase: Playwright is required to photograph the examples.\n  uv sync --extra verify && uv run playwright install chromium")
    if not pages: return {}  # noqa: E701

    async def capture_all() -> dict[pathlib.Path, bytes]:
        shots: dict[pathlib.Path, bytes] = {}
        async with async_playwright() as pw:
            browser, limit = await pw.chromium.launch(), asyncio.Semaphore(min(12, max(1, len(pages))))

            async def capture(path: pathlib.Path) -> None:
                async with limit:
                    page = await browser.new_page(viewport={"width": width, "height": height})
                    try:
                        await page.goto(path.resolve().as_uri(), wait_until="load")
                        await page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
                        shots[path.resolve()] = await page.screenshot(type="jpeg", quality=quality)
                    finally: await page.close()  # noqa: E701
                print(f"  photographed {path.parent.name}/{path.name}", flush=True)

            try: await asyncio.gather(*(capture(p) for p in pages))  # noqa: E701
            finally: await browser.close()  # noqa: E701
        return shots

    return asyncio.run(capture_all())


def main(argv: list[str] | None = None) -> int:
    import importlib.util
    ap = argparse.ArgumentParser(description="One document that shows every example.")
    ap.add_argument("--examples", default="examples", help="the examples folder")
    ap.add_argument("--out", required=True, help="the HTML file to write")
    ap.add_argument("--title", default="Tun: alle eksempel")
    ap.add_argument("--base-url", default=DEFAULT_BASE_URL, help="the published site root the cards link under")
    ap.add_argument("--source", required=True, help="what these artefacts came from, in words")
    ap.add_argument("--requested-by", required=True, help="a role, not a person")
    ap.add_argument("--width", type=int, default=900); ap.add_argument("--height", type=int, default=600)  # noqa: E702
    ap.add_argument("--quality", type=int, default=72, help="JPEG quality, 30-90")
    ap.add_argument("--start-lang", default="nb", choices=("nb", "en"))
    ap.add_argument("--rephotograph", action="store_true")
    tun_brand.add_arguments(ap)
    args = ap.parse_args(argv)
    if not args.base_url.strip():
        sys.exit("build_showcase: --base-url must not be empty")
    if importlib.util.find_spec("playwright") is None:
        sys.exit("build_showcase: Playwright is required to photograph the examples.\n  uv sync --extra verify && uv run playwright install chromium")
    folder, target = pathlib.Path(args.examples), pathlib.Path(args.out)
    if not folder.is_dir(): sys.exit(f"build_showcase: no such folder: {folder}")  # noqa: E701
    own_dir = target.resolve().parent
    examples = [e for e in (read_example(p) for p in sorted(folder.iterdir()) if p.is_dir())
                if e and e["dir"].resolve() != own_dir and e["slug"] != "54-showcase"]
    if not examples: sys.exit(f"build_showcase: no examples under {folder}")  # noqa: E701
    with_page = [e for e in examples if e["page"]]
    if not with_page: sys.exit("build_showcase: no built .html in any example, so there is nothing to show. Build the examples first.")  # noqa: E701
    print(f"build_showcase: {len(examples)} example(s), {len(with_page)} with a built page")
    raw_by_path = {ex["page"].resolve(): (raw := inline_siblings(ex["page"]), hashlib.sha256(raw).hexdigest()) for ex in with_page}
    needed = {digest for _, digest in raw_by_path.values()}
    cache = {} if args.rephotograph else _load_cache(target, needed, args.width, args.height, args.quality)
    fresh_shots = shoot([ex["page"] for ex in with_page if raw_by_path[ex["page"].resolve()][1] not in cache], args.width, args.height, args.quality)
    for p, shot in fresh_shots.items():
        raw, digest = raw_by_path[p]
        cache[digest] = (base64.b64encode(shot).decode("ascii"), encode_live(raw))
    if fresh_shots: _save_cache(cache, args.width, args.height, args.quality)  # noqa: E701
    tables = i18n.load_all(STRINGS)
    for tbl in tables.values(): tbl["count_all"] = i18n.fill(tbl["count_all"], n=len(examples))  # noqa: E701
    strings = tables[args.start_lang]
    cards, embedded, compressed = [], 0, 0
    for ex in examples:
        shot_b64, payload, link = "", "", ""
        if ex["page"]:
            raw, digest = raw_by_path[ex["page"].resolve()]
            shot_b64, payload = cache[digest]
            embedded += len(raw); compressed += len(payload)  # noqa: E702
            href = static_url(args.base_url, ex["slug"], ex["page"])
            link = (f'<a class="card-link" href="{html.escape(href, quote=True)}">'
                    f'<span data-i18n="card_open">{html.escape(strings["card_open"])}</span>'
                    f'<span class="sr-only">: {html.escape(ex["title"])}</span>'
                    f'<span aria-hidden="true"> ↗</span></a>')
        alt, num = f"{ex['title']} - {kind_of(ex['slug'])}", ex["slug"].split("-")[0]
        blob = f'<img src="data:image/jpeg;base64,{shot_b64}" alt="{html.escape(alt)}" loading="lazy">' if shot_b64 else ""
        more = f' <span>+{ex["extra"]}</span>' if ex["extra"] > 0 else ""
        search = " ".join([ex["title"], ex["purpose"], kind_of(ex["slug"]), ex["slug"]]).lower()
        command = (f'<details><summary data-i18n="card_command">{html.escape(strings["card_command"])}</summary>'
                   f'<code>{html.escape(ex["command"])}</code></details>') if ex["command"] else ""
        live = f' data-live="{payload}"' if payload else ""
        cards.append(f'<li class="card" id="example-{html.escape(num)}"{live} data-num="{html.escape(num)}"'
                     f' data-slug="{html.escape(ex["slug"])}" data-search="{html.escape(search, quote=True)}">'
                     f'<button class="shot" type="button" aria-label="{html.escape(alt)}">{blob}</button>'
                     f'<div class="body"><span class="kind">{html.escape(kind_of(ex["slug"]))} &middot; {html.escape(num)}{more}</span>'
                     f'<h2>{html.escape(ex["title"])}</h2><p>{html.escape(ex["purpose"])}</p>{link}{command}</div></li>')
    stems = lambda g, tr, ex=frozenset(): sorted(p.stem.replace(tr, "").replace("_", " ") for p in ROOT.glob(g) if p.is_file() and p.name not in ex)  # noqa: E731
    col = lambda k, ns: f'<div><h3 data-i18n="{k}">{html.escape(strings[k])}</h3><ul>{"".join(f"<li>{html.escape(n)}</li>" for n in ns)}</ul></div>'  # noqa: E731
    builder_names, suite_names = stems("tools/build_*.py", "build_", BUILDER_HELPERS), stems("tests/test_*.py", "test_")
    values = {"chip_examples": len(examples), "chip_builders": len(builder_names),
              "chip_with_command": sum(1 for e in examples if e["command"]), "chip_suites": len(suite_names)}
    chips = f'<li><span data-i18n="chip_examples">{html.escape(strings["chip_examples"])}</span> <b>{values["chip_examples"]}</b></li>'
    tech_stats = " · ".join(f'<span><span data-i18n="{k}">{html.escape(strings[k])}</span> <b>{values[k]}</b></span>' for k in CHIP_KEYS[1:])
    things = "".join([col("col_builders", builder_names), col("col_skills", sorted(p.parent.name for p in (ROOT / "skills").rglob("SKILL.md"))),
                      col("col_suites", suite_names), col("col_docs", stems("docs/*.md", ""))])
    newest = max(with_page, key=lambda e: e["page"].stat().st_mtime)["page"]
    skeleton = i18n.apply(tun_brand.prepare(TEMPLATE.read_text(encoding="utf-8"), args), strings)
    page = fill_template(skeleton, {
        "LANG_JSON": as_script_json(tables), "START_LANG": as_script_json(args.start_lang), "TITLE": html.escape(args.title),
        "CHIPS": chips, "TECH_STATS": tech_stats, "THINGS": things, "CARDS": "\n".join(cards),
        "COUNT_ONE_JS": as_script_json(strings["count_one"]), "COUNT_MANY_JS": as_script_json(strings["count_many"]),
        "SOURCE_DESCRIPTION": html.escape(args.source), "EXTRACT_TIMESTAMP": build_stamp.from_mtime(newest, "%Y-%m-%d %H:%M", aware=False),
        "BUILD_TIMESTAMP": build_stamp.naive(), "REQUESTED_BY": html.escape(args.requested_by),
        "ROWS_INLINED": f"{len(with_page)} runnable artefact(s) of {len(examples)}, {embedded / 1e6:.1f} MB of page carried gzip-compressed in this file",
    })
    target.parent.mkdir(parents=True, exist_ok=True); target.write_text(page, encoding="utf-8")  # noqa: E702
    size = target.stat().st_size / (1024 * 1024)
    print(f"wrote {target} ({size:.1f} MB; {embedded / 1e6:.1f} MB of source pages, {compressed / 1e6:.1f} MB as prefixed base64 gzip)")
    if size > 50: print("build_showcase: FAIL over 50 MB. Carry fewer pages or lower --quality."); return 1  # noqa: E702
    if size > 20: print("build_showcase: warning over 20 MB. Consider a lower --quality.")  # noqa: E701
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
