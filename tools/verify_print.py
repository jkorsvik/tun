#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Measure an artefact meant to be printed on one or more A4 sheets."""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify_standalone_core import add_engines_arg  # noqa: E402

A4_W, A4_H = 794, 1123
_PDF_STREAM_RE = re.compile(rb"\bstream(?:\r\n|\n).*?\bendstream\b", re.S)
_PDF_OBJ_RE = re.compile(rb"\bobj\b(.*?)\bendobj\b", re.S)
_PDF_PAGES_TYPE_RE = re.compile(rb"/Type\s*/Pages(?![A-Za-z])")
_PDF_COUNT_RE = re.compile(rb"/Count\s+(\d+)")

PROBE_JS = r"""({floor, expectedPages}) => {
  const de = document.documentElement;
  const allSheets = Array.from(document.querySelectorAll(".sheet"));
  const detected = allSheets.length || 1;
  const wantPages = expectedPages > 0 ? expectedPages : detected;

  // Single-sheet path: identical rules and messages to the original one-pager gate.
  if (allSheets.length <= 1 && wantPages === 1) {
    const sheet = allSheets[0] || document.body;
    const box = sheet.getBoundingClientRect();
    let lowest = 0, rightmost = 0, lowestWho = "", rightWho = "", smallest = Infinity, smallWho = "";
    document.querySelectorAll(".sheet *").forEach(el => {
      if (!el.textContent.trim() && el.tagName !== "IMG") return;
      const r = el.getBoundingClientRect();
      if (!r.width && !r.height) return;
      if (r.bottom > lowest) { lowest = r.bottom; lowestWho = String(el.className || el.tagName); }
      if (r.right > rightmost) { rightmost = r.right; rightWho = String(el.className || el.tagName); }
    });
    const w = document.createTreeWalker(sheet, NodeFilter.SHOW_TEXT);
    while (w.nextNode()) {
      if (!w.currentNode.nodeValue.trim() || !w.currentNode.parentElement) continue;
      const el = w.currentNode.parentElement, sz = parseFloat(getComputedStyle(el).fontSize);
      if (sz < smallest) { smallest = sz; smallWho = String(el.className || el.tagName); }
    }
    const notes = {
      multi: false, sheetCount: detected, expectedPages: 1,
      height: Math.round(de.scrollHeight), width: Math.round(de.scrollWidth),
      sheetH: Math.round(box.height), sheetW: Math.round(box.width),
      lowest: Math.round(lowest), lowestWho, rightmost: Math.round(rightmost), rightWho,
      smallest: smallest === Infinity ? 0 : Math.round(smallest * 100) / 100, smallWho,
    };
    const findings = [];
    if (notes.height > A4_H + 1) findings.push({rule: "one page", detail: `the document is ${notes.height} px tall, past the A4_H px page box`});
    if (notes.width > A4_W + 1) findings.push({rule: "one page", detail: `the document is ${notes.width} px wide, past the A4_W px page box`});
    if (lowest > A4_H + 1) findings.push({rule: "nothing spills", detail: `"${lowestWho}" reaches ${notes.lowest} px, below the page box`});
    if (rightmost > A4_W + 1) findings.push({rule: "nothing spills", detail: `"${rightWho}" reaches ${notes.rightmost} px, past the right edge`});
    if (box.height < A4_H - 2) findings.push({rule: "the sheet fills", detail: `the sheet is ${notes.sheetH} px of a A4_H px page`});
    if (notes.smallest && notes.smallest < floor) findings.push({rule: "type floor", detail: `${notes.smallest} px text in "${smallWho}": the floor is ${floor} px`});
    return {findings, notes};
  }

  // Multi-sheet path: measure every .sheet individually against the A4 page box.
  const findings = [];
  if (expectedPages > 0 && allSheets.length !== expectedPages) {
    findings.push({rule: "page count", detail: `expected ${expectedPages} .sheet element(s), found ${allSheets.length}`});
  }
  const sheets = allSheets.length ? allSheets : [document.body];
  let maxSheetW = 0, maxSheetH = 0, smallest = Infinity, smallWho = "", smallSheet = 0;
  const perSheet = [];

  sheets.forEach((sheet, idx) => {
    const n = idx + 1;
    const box = sheet.getBoundingClientRect();
    const sW = Math.round(box.width), sH = Math.round(box.height);
    if (sW > maxSheetW) maxSheetW = sW;
    if (sH > maxSheetH) maxSheetH = sH;
    perSheet.push({sheet: n, id: sheet.id || "", width: sW, height: sH});

    if (box.height > A4_H + 1) {
      findings.push({rule: "sheet overflow", detail: `sheet ${n} is ${sH} px tall, past the A4_H px A4 page box`});
    }
    if (box.width > A4_W + 1) {
      findings.push({rule: "sheet overflow", detail: `sheet ${n} is ${sW} px wide, past the A4_W px A4 page box`});
    }
    if (box.height < A4_H - 2) {
      findings.push({rule: "the sheet fills", detail: `sheet ${n} is ${sH} px of a A4_H px page`});
    }

    let worstBottom = box.bottom, bottomWho = "";
    let worstRight = box.right, rightWho = "";
    sheet.querySelectorAll("*").forEach(el => {
      if (!el.textContent.trim() && el.tagName !== "IMG") return;
      const r = el.getBoundingClientRect();
      if (!r.width && !r.height) return;
      if (r.bottom > worstBottom) { worstBottom = r.bottom; bottomWho = String(el.className || el.tagName); }
      if (r.right > worstRight) { worstRight = r.right; rightWho = String(el.className || el.tagName); }
    });
    if (worstBottom > box.bottom + 1) {
      findings.push({
        rule: "nothing spills",
        detail: `sheet ${n}: "${bottomWho}" reaches ${Math.round(worstBottom - box.top)} px, below the ${sH} px sheet box`,
      });
    }
    if (worstRight > box.right + 1) {
      findings.push({
        rule: "nothing spills",
        detail: `sheet ${n}: "${rightWho}" reaches ${Math.round(worstRight - box.left)} px, past the ${sW} px right edge`,
      });
    }

    const w = document.createTreeWalker(sheet, NodeFilter.SHOW_TEXT);
    while (w.nextNode()) {
      if (!w.currentNode.nodeValue.trim() || !w.currentNode.parentElement) continue;
      const el = w.currentNode.parentElement, sz = parseFloat(getComputedStyle(el).fontSize);
      if (sz < smallest) { smallest = sz; smallWho = String(el.className || el.tagName); smallSheet = n; }
    }
  });

  if (Math.round(de.scrollWidth) > A4_W + 1) {
    findings.push({rule: "page width", detail: `the document is ${Math.round(de.scrollWidth)} px wide, past the A4_W px page box`});
  }
  const smallRounded = smallest === Infinity ? 0 : Math.round(smallest * 100) / 100;
  if (smallRounded && smallRounded < floor) {
    findings.push({rule: "type floor", detail: `sheet ${smallSheet}: ${smallRounded} px text in "${smallWho}": the floor is ${floor} px`});
  }

  const notes = {
    multi: true, sheetCount: allSheets.length, expectedPages: wantPages,
    height: Math.round(de.scrollHeight), width: Math.round(de.scrollWidth),
    maxSheetW, maxSheetH, smallest: smallRounded, smallWho, smallSheet, sheets: perSheet,
  };
  return {findings, notes};
}""".replace("A4_H", str(A4_H)).replace("A4_W", str(A4_W))


def static_findings(path: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8", errors="replace")
    out = []
    if not re.search(r"@page\s*{[^}]*size\s*:\s*A4", text, re.I):
        out.append({"rule": "A4 declared", "detail": "no `@page{size:A4}`"})
    if re.search(r"<script[^>]+src=", text, re.I):
        out.append({"rule": "self-contained", "detail": "a script is loaded from a file"})
    resources = re.sub(r"<a\b[^>]*>", "", text, flags=re.I)
    remote = (re.findall(r"""(?:src|href)\s*=\s*["']((?:https?:)?//[^"']+)""", resources, re.I)
              + re.findall(r"""url\(\s*["']?((?:https?:)?//[^)"']+)""", text, re.I))
    if remote:
        out.append({"rule": "self-contained", "detail": f"a remote resource is referenced: {remote[0]}"})
    return out


def _pdf_page_count(pdf: bytes) -> int:
    stripped = _PDF_STREAM_RE.sub(b"", pdf)
    counts: list[int] = []
    for m in _PDF_OBJ_RE.finditer(stripped):
        block = m.group(1)
        if _PDF_PAGES_TYPE_RE.search(block):
            for cm in _PDF_COUNT_RE.finditer(block):
                counts.append(int(cm.group(1)))
    return max(counts, default=0)


def check(path: Path, engines: tuple[str, ...], quiet: bool, floor: float, expected_pages: int = 0) -> int:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("ERROR: playwright is not installed, so nothing was measured.")
        return 2
    findings = static_findings(path)
    for f in findings:
        print(f"    {f['rule']:<16} {f['detail']}")
    total = len(findings)
    with sync_playwright() as p:
        for engine in engines:
            if engine != "chromium":
                print(f"  {engine}: skipped, PDF generation is a Chromium capability")
                continue
            browser = getattr(p, engine).launch()
            try:
                page = browser.new_page(viewport={"width": A4_W, "height": A4_H})
                page.goto(path.resolve().as_uri())
                page.emulate_media(media="print")
                page.wait_for_timeout(100)
                res = page.evaluate(PROBE_JS, {"floor": floor, "expectedPages": expected_pages})
                pdf = page.pdf(format="A4", print_background=True)
            finally:
                browser.close()
            pages = _pdf_page_count(pdf)
            n = res["notes"]
            want = int(n["expectedPages"])
            if not n.get("multi"):
                if pages != 1:
                    res["findings"].append({"rule": "one page",
                                            "detail": "the PDF states no page count" if not pages else f"the PDF is {pages} pages, not one"})
            else:
                if pages != want:
                    res["findings"].append({"rule": "page count",
                                            "detail": "the PDF states no page count" if not pages else f"the PDF is {pages} pages, expected {want}"})
            total += len(res["findings"])
            if not quiet:
                if not n.get("multi"):
                    print(f"  · {engine}: {n['width']}x{n['height']} px of {A4_W}x{A4_H}, {pages} PDF page(s), smallest text {n['smallest']} px")
                else:
                    print(f"  · {engine}: {n['sheetCount']} sheets ({n['maxSheetW']}x{n['maxSheetH']} px max of {A4_W}x{A4_H}), "
                          f"{pages}/{want} PDF page(s), smallest text {n['smallest']} px")
            for f in res["findings"]:
                print(f"    {f['rule']:<16} {f['detail']}")
    if not quiet:
        print("\n  not checked here: ink coverage, printer margins, embedded fonts, or number accuracy.")
    return 0 if total == 0 else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("artefact", type=Path)
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--text-floor-px", type=float, default=12.0, metavar="PX")
    ap.add_argument("--pages", type=int, default=0, metavar="N",
                    help="expected A4 page count (default 0: auto-detect from .sheet elements)")
    add_engines_arg(ap)
    args = ap.parse_args(argv)
    if args.pages < 0:
        print(f"ERROR: --pages must be >= 0, got {args.pages}")
        return 2
    if not args.artefact.is_file():
        print(f"ERROR: no such file: {args.artefact}")
        return 2
    print(f"verify_print: {args.artefact}")
    code = check(args.artefact, tuple(args.engines), args.quiet, args.text_floor_px, args.pages)
    print("verify_print: " + ("PASS" if code == 0 else "FINDINGS" if code == 1 else "ERROR"))
    return code


if __name__ == "__main__":
    sys.exit(main())
