#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Check a built artefact for six WCAG accessibility rules at desktop and phone viewports."""
from __future__ import annotations

import argparse, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify_standalone_core import add_engines_arg  # noqa: E402

VIEWPORTS = [("desktop", 1366, 768), ("phone", 390, 844)]
FREEZE_CSS = "*,*::before,*::after{transition:none!important;animation:none!important}"
SETTLE_JS = ("() => new Promise((res) => { const k = document.getElementById('kpis'), "
             "done = () => requestAnimationFrame(() => requestAnimationFrame(res)); "
             "if (!k || k.children.length > 0) return done(); const t0 = performance.now(), "
             "poll = () => (k.children.length > 0 || performance.now() - t0 > 600) ? done() : setTimeout(poll, 16); poll(); })")
PROBE_JS = r"""() => {
  const out = {findings: [], skipped: []}, seen = new Set();
  const add = (rule, detail) => { const k = rule + '|' + detail; if (!seen.has(k)) { seen.add(k); out.findings.push({rule, detail}); } };
  const visible = (el) => { const r = el.getBoundingClientRect(); if (!r.width || !r.height) return false; const cs = getComputedStyle(el); return cs.visibility !== 'hidden' && cs.display !== 'none' && parseFloat(cs.opacity || '1') > 0; };
  const name = (el) => {
    const label = el.getAttribute('aria-label'); if (label && label.trim()) return label.trim();
    const by = el.getAttribute('aria-labelledby');
    if (by) { const t = by.split(/\s+/).map(id => (document.getElementById(id)?.textContent || '').trim()).join(' ').trim(); if (t) return t; }
    if (el.tagName === 'INPUT' || el.tagName === 'SELECT' || el.tagName === 'TEXTAREA') {
      if (el.id) { const l = document.querySelector('label[for="' + CSS.escape(el.id) + '"]'); if (l && l.textContent.trim()) return l.textContent.trim(); }
      const wrap = el.closest('label'); if (wrap && wrap.textContent.trim()) return wrap.textContent.trim();
      if (el.getAttribute('title')) return el.getAttribute('title').trim();
      if (el.tagName === 'INPUT' && /^(submit|button|reset)$/i.test(el.type || '') && el.value) return el.value.trim();
      return '';
    }
    return (el.textContent || '').trim() || (el.getAttribute('title') || '').trim();
  };
  const describe = (el) => {
    let s = el.tagName.toLowerCase();
    if (el.id) s += '#' + el.id; else if (el.className && typeof el.className === 'string') s += '.' + el.className.trim().split(/\s+/)[0];
    const t = (el.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 28); return t ? s + ' "' + t + '"' : s;
  };
  if (!(document.documentElement.getAttribute('lang') || '').trim()) add('lang', '<html> has no lang attribute');
  if (!(document.title || '').trim()) add('title', 'the document has no non-empty <title>');
  const heads = Array.from(document.querySelectorAll('h1,h2,h3,h4,h5,h6')).filter(visible), h1s = heads.filter(h => h.tagName === 'H1');
  if (!h1s.length) add('heading', 'no visible <h1>');
  if (h1s.length > 1) add('heading', h1s.length + ' visible <h1> elements: ' + h1s.map(describe).join(', ').slice(0, 120));
  let last = 0;
  for (const h of heads) { const lvl = parseInt(h.tagName[1], 10); if (last && lvl > last + 1) add('heading', 'heading level jumps from h' + last + ' to h' + lvl + ' at ' + describe(h)); last = lvl; }
  const IMG = 'img[alt=""], img[role="presentation"], img[aria-hidden="true"]', hiddenFromAT = (el) => !!el.closest('[aria-hidden="true"]');
  for (const img of document.querySelectorAll('img')) if (visible(img) && !hiddenFromAT(img) && !img.matches(IMG) && !(img.getAttribute('alt') || '').trim() && !name(img)) add('img-name', describe(img) + ' has no alt text');
  for (const el of document.querySelectorAll('button, a[href], [role="button"], [role="tab"], [role="checkbox"], [role="switch"], input, select, textarea, summary')) if (visible(el) && !hiddenFromAT(el) && !(el.tagName === 'INPUT' && (el.type || '').toLowerCase() === 'hidden') && !name(el)) add('control-name', describe(el) + ' has no accessible name');
  for (const svg of document.querySelectorAll('svg')) { if (!visible(svg) || hiddenFromAT(svg) || svg.getAttribute('aria-hidden') === 'true' || svg.getAttribute('role') === 'presentation') continue; const t = svg.querySelector('title'); if (!name(svg) && !(t && t.textContent.trim())) add('svg-name', describe(svg) + ' carries meaning but has no name or role=presentation'); }
  const parse = (c) => { const m = c.match(/rgba?\(([^)]+)\)/); if (!m) return null; const p = m[1].split(/[,\s/]+/).filter(Boolean).map(Number); return {r: p[0], g: p[1], b: p[2], a: p.length > 3 ? p[3] : 1}; };
  const over = (fg, bg) => ({r: fg.r * fg.a + bg.r * (1 - fg.a), g: fg.g * fg.a + bg.g * (1 - fg.a), b: fg.b * fg.a + bg.b * (1 - fg.a), a: 1});
  const lum = (c) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); }; return 0.2126 * f(c.r) + 0.7152 * f(c.g) + 0.0722 * f(c.b); };
  const ratio = (a, b) => { const l1 = lum(a), l2 = lum(b); return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05); };
  const bgOf = (el) => {
    const stack = [];
    for (let node = el; node && node.nodeType === 1; node = node.parentElement) {
      const cs = getComputedStyle(node), bgImg = cs.backgroundImage || 'none';
      if (bgImg !== 'none' && !(node.tagName === 'SELECT' && cs.backgroundRepeat === 'no-repeat' && !/gradient\(/i.test(bgImg))) return {gradient: true};
      const c = parse(cs.backgroundColor); if (c && c.a > 0) stack.push(c);
    }
    let bg = {r: 255, g: 255, b: 255, a: 1};
    for (let i = stack.length - 1; i >= 0; i--) bg = stack[i].a >= 0.999 ? stack[i] : over(stack[i], bg);
    return bg;
  };
  const SVGNS = 'http://www.w3.org/2000/svg'; let checked = 0;
  const svgBgOf = (el, baseBg) => {
    const svg = el.ownerSVGElement;
    if (!svg) return baseBg;
    const er = el.getBoundingClientRect();
    const cx = er.left + er.width / 2, cy = er.top + er.height / 2;
    let bg = baseBg;
    for (const sh of svg.querySelectorAll('rect, circle, ellipse, polygon, path')) {
      if (!(sh.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING)) break;
      const sr = sh.getBoundingClientRect();
      if (cx < sr.left || cx > sr.right || cy < sr.top || cy > sr.bottom) continue;
      const scs = getComputedStyle(sh);
      if (scs.visibility === 'hidden' || scs.display === 'none') continue;
      const rawFill = (scs.fill || '').trim();
      if (!rawFill || rawFill === 'none') continue;
      if (rawFill.startsWith('url(')) return {gradient: true};
      const c = parse(rawFill); if (!c) continue;
      let eff = c.a * parseFloat(scs.fillOpacity || '1');
      for (let p = sh; p && p !== svg; p = p.parentElement) eff *= parseFloat(getComputedStyle(p).opacity || '1');
      if (eff <= 0) continue;
      if ((sh.tagName === 'path' || sh.tagName === 'polygon') && typeof sh.isPointInFill === 'function') {
        const ctm = sh.getScreenCTM();
        if (ctm) {
          try {
            const pt = svg.createSVGPoint(); pt.x = cx; pt.y = cy;
            const local = pt.matrixTransform(ctm.inverse());
            if (!sh.isPointInFill(local)) continue;
          } catch (e) {}
        }
      }
      const layer = {r: c.r, g: c.g, b: c.b, a: eff};
      bg = eff >= 0.999 ? {r: c.r, g: c.g, b: c.b, a: 1} : over(layer, bg);
    }
    return bg;
  };
  for (const el of document.querySelectorAll('body *')) {
    const owns = el.tagName === 'SELECT' ? Boolean(el.selectedOptions && el.selectedOptions.length && el.selectedOptions[0].textContent.trim()) : Array.from(el.childNodes).some(n => n.nodeType === 3 && n.textContent.trim());
    if (!owns || !visible(el)) continue;
    const cs = getComputedStyle(el);
    const isSvg = el.namespaceURI === SVGNS;
    const fgRaw = parse(isSvg ? (cs.fill || cs.color) : cs.color); if (!fgRaw) continue;
    let bg = bgOf(el); if (bg.gradient) continue;
    if (isSvg) { bg = svgBgOf(el, bg); if (bg.gradient) continue; }
    const fg = fgRaw.a < 1 ? over(fgRaw, bg) : fgRaw, m = isSvg ? el.getScreenCTM() : null;
    const px = parseFloat(cs.fontSize) * (m ? Math.hypot(m.a, m.b) : 1), weight = parseInt(cs.fontWeight, 10) || 400;
    const need = (px >= 24 || (px >= 18.66 && weight >= 700)) ? 3.0 : 4.5, got = ratio(fg, bg); checked++;
    if (got + 0.01 < need) add('contrast', describe(el) + ' ' + got.toFixed(2) + ':1, needs ' + need.toFixed(1) + ':1 at ' + px.toFixed(1) + ' px ' + weight + ' on rgb(' + Math.round(bg.r) + ',' + Math.round(bg.g) + ',' + Math.round(bg.b) + ')');
  }
  out.contrastChecked = checked;
  for (const el of document.querySelectorAll('[aria-hidden="true"]')) if ((/^(A|BUTTON|INPUT|SELECT|TEXTAREA|SUMMARY)$/.test(el.tagName) || el.hasAttribute('tabindex')) && visible(el) && el.tabIndex >= 0) add('aria-hidden-focusable', describe(el) + ' is aria-hidden but focusable');
  const ids = new Map(); for (const el of document.querySelectorAll('[id]')) ids.set(el.id, (ids.get(el.id) || 0) + 1);
  for (const [id, n] of ids) if (n > 1) add('duplicate-id', 'id="' + id + '" appears ' + n + ' times');
  for (const el of document.querySelectorAll('[tabindex]')) { const t = parseInt(el.getAttribute('tabindex'), 10); if (t > 0 && visible(el)) add('tabindex', describe(el) + ' has tabindex=' + t); }
  return out;
}"""
CVD_PROBE_JS = r"""() => {
  const out = {findings: [], colors: [], colorsChecked: 0, pairsChecked: 0, minDeutanDE: null, minProtanDE: null};
  const visible = (el) => {
    const r = el.getBoundingClientRect();
    if (!r.width && !r.height) return false;
    const cs = getComputedStyle(el);
    return cs.visibility !== 'hidden' && cs.display !== 'none' && parseFloat(cs.opacity || '1') > 0;
  };
  const parse = (c) => {
    const m = (c || '').match(/rgba?\(([^)]+)\)/);
    if (!m) return null;
    const p = m[1].split(/[,\s/]+/).filter(Boolean).map(Number);
    if (p.length < 3 || p.slice(0, 3).some(Number.isNaN)) return null;
    return {r: Math.round(p[0]), g: Math.round(p[1]), b: Math.round(p[2]), a: p.length > 3 && !Number.isNaN(p[3]) ? p[3] : 1};
  };
  const hex = (c) => '#' + [c.r, c.g, c.b].map(v => v.toString(16).padStart(2, '0')).join('');
  const rootCs = getComputedStyle(document.documentElement);
  const bodyCs = getComputedStyle(document.body || document.documentElement);
  const surfaceCols = [];
  for (const raw of [bodyCs.backgroundColor, rootCs.backgroundColor]) {
    const c = parse(raw);
    if (c && c.a >= 0.5) surfaceCols.push(c);
  }
  if (document.body) {
    for (const v of ['--bg', '--panel', '--line', '--rule']) {
      const val = rootCs.getPropertyValue(v).trim();
      if (!val) continue;
      const probe = document.createElement('span');
      probe.style.color = val;
      document.body.appendChild(probe);
      const c = parse(getComputedStyle(probe).color);
      probe.remove();
      if (c && c.a >= 0.5) surfaceCols.push(c);
    }
  }
  const over = (fg, bg) => ({
    r: fg.r * fg.a + bg.r * (1 - fg.a),
    g: fg.g * fg.a + bg.g * (1 - fg.a),
    b: fg.b * fg.a + bg.b * (1 - fg.a),
    a: 1,
  });
  const bgOf = (startEl) => {
    const stack = [];
    for (let node = startEl; node && node.nodeType === 1; node = node.parentElement) {
      const c = parse(getComputedStyle(node).backgroundColor);
      if (c && c.a > 0) stack.push(c);
    }
    let bg = {r: 255, g: 255, b: 255, a: 1};
    for (let i = stack.length - 1; i >= 0; i--) bg = stack[i].a >= 0.999 ? stack[i] : over(stack[i], bg);
    return bg;
  };
  const effOpacity = (el) => {
    let op = 1;
    for (let node = el; node && node.nodeType === 1; node = node.parentElement) {
      op *= parseFloat(getComputedStyle(node).opacity || '1');
    }
    return op;
  };
  const nearSurface = (c) => surfaceCols.some(s => Math.abs(c.r - s.r) + Math.abs(c.g - s.g) + Math.abs(c.b - s.b) <= 6);
  const isNeutralExtreme = (c) => {
    const mx = Math.max(c.r, c.g, c.b), mn = Math.min(c.r, c.g, c.b);
    return (mx - mn) <= 12 && (mx >= 230 || mx <= 30);
  };
  const CHROME_RE = /\b(gl|grid|axis|base|rule|tick|guide|frame|track|bg|background|edge-line|edge-arrow|connector|border|outline)\b/i;
  const isChrome = (el) => CHROME_RE.test((el.getAttribute('class') || '') + ' ' + (el.id || ''));
  const colors = new Map();
  const record = (c, alphaScale, bgNode) => {
    if (!c) return;
    const effAlpha = c.a * alphaScale;
    if (effAlpha < 0.35) return;
    let resolved = c;
    if (effAlpha < 0.999) {
      const bg = bgOf(bgNode);
      const comp = over({r: c.r, g: c.g, b: c.b, a: effAlpha}, bg);
      resolved = {r: Math.round(comp.r), g: Math.round(comp.g), b: Math.round(comp.b), a: 1};
    }
    if (isNeutralExtreme(resolved) || nearSurface(resolved)) return;
    const h = hex(resolved);
    if (!colors.has(h)) colors.set(h, resolved);
  };
  for (const el of document.querySelectorAll('svg rect, svg circle, svg path, svg polygon, svg ellipse, svg polyline, svg line')) {
    if (!visible(el) || isChrome(el)) continue;
    if (el.closest('defs, clipPath, mask, pattern, marker')) continue;
    const svg = el.closest('svg');
    if (svg && (svg.getAttribute('aria-hidden') === 'true' || svg.getAttribute('role') === 'presentation')) continue;
    if (el.closest('[aria-hidden="true"]')) continue;
    const cs = getComputedStyle(el);
    const baseOp = effOpacity(el);
    const fillOp = parseFloat(cs.fillOpacity || '1');
    const strokeOp = parseFloat(cs.strokeOpacity || '1');
    const tag = el.tagName.toLowerCase();
    const fill = cs.fill, stroke = cs.stroke, sw = parseFloat(cs.strokeWidth || '0');
    if (tag !== 'line' && fill && fill !== 'none' && !fill.startsWith('url(')) {
      const fc = parse(fill);
      let skipFullBg = false;
      if (tag === 'rect' && svg && fc) {
        const er = el.getBoundingClientRect(), sr = svg.getBoundingClientRect();
        if (sr.width > 0 && sr.height > 0 && er.width >= sr.width * 0.9 && er.height >= sr.height * 0.9 && Math.max(fc.r, fc.g, fc.b) - Math.min(fc.r, fc.g, fc.b) <= 15) skipFullBg = true;
      }
      if (!skipFullBg) record(fc, baseOp * fillOp, el);
    }
    if (stroke && stroke !== 'none' && !stroke.startsWith('url(') && sw >= 1.5) {
      record(parse(stroke), baseOp * strokeOp, el);
    }
  }
  for (const el of document.querySelectorAll('[data-cvd-series], .legend .swatch, .sw, .sw-box')) {
    if (!visible(el)) continue;
    const cs = getComputedStyle(el);
    const baseOp = effOpacity(el);
    record(parse(cs.backgroundColor), baseOp, el.parentElement);
    if (el.hasAttribute('data-cvd-series') && cs.fill && cs.fill !== 'none' && !cs.fill.startsWith('url(')) {
      record(parse(cs.fill), baseOp * parseFloat(cs.fillOpacity || '1'), el);
    }
  }
  // Vienot, Brettel & Mollon (1999) linear sRGB simulation matrices (Smith-Pokorny LMS, D65 sRGB).
  const MATS = {
    deuteranopia: [[0.290306, 0.709694, 0], [0.290306, 0.709694, 0], [-0.021973, 0.021973, 1]],
    protanopia:   [[0.108890, 0.891110, 0], [0.108890, 0.891110, 0], [0.004472, -0.004472, 1]],
  };
  const toLin = (c) => { const v = c / 255; return v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
  const simLin = (lin, m) => [
    Math.min(1, Math.max(0, m[0][0] * lin[0] + m[0][1] * lin[1] + m[0][2] * lin[2])),
    Math.min(1, Math.max(0, m[1][0] * lin[0] + m[1][1] * lin[1] + m[1][2] * lin[2])),
    Math.min(1, Math.max(0, m[2][0] * lin[0] + m[2][1] * lin[1] + m[2][2] * lin[2])),
  ];
  const linToLab = ([r, g, b]) => {
    const x = (0.4124564 * r + 0.3575761 * g + 0.1804375 * b) / 0.95047;
    const y = (0.2126729 * r + 0.7151522 * g + 0.0721750 * b) / 1.00000;
    const z = (0.0193339 * r + 0.1191920 * g + 0.9503041 * b) / 1.08883;
    const f = (t) => t > 0.008856 ? Math.cbrt(t) : 7.787 * t + 16 / 116;
    const fx = f(x), fy = f(y), fz = f(z);
    return [116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)];
  };
  const deltaE = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);
  const entries = Array.from(colors.entries()).sort((a, b) => a[0].localeCompare(b[0]));
  out.colors = entries.map(([h]) => h);
  out.colorsChecked = entries.length;
  const labs = entries.map(([, c]) => {
    const lin = [toLin(c.r), toLin(c.g), toLin(c.b)];
    return {
      normal: linToLab(lin),
      deuteranopia: linToLab(simLin(lin, MATS.deuteranopia)),
      protanopia: linToLab(simLin(lin, MATS.protanopia)),
    };
  });
  for (let i = 0; i < entries.length; i++) {
    for (let j = i + 1; j < entries.length; j++) {
      const normDE = deltaE(labs[i].normal, labs[j].normal);
      if (normDE < 20.0) continue;
      out.pairsChecked++;
      for (const mode of ['deuteranopia', 'protanopia']) {
        const simDE = deltaE(labs[i][mode], labs[j][mode]);
        const key = mode === 'deuteranopia' ? 'minDeutanDE' : 'minProtanDE';
        if (out[key] === null || simDE < out[key]) out[key] = Number(simDE.toFixed(1));
        if (simDE < 10.0) {
          out.findings.push({
            rule: 'cvd-' + mode,
            detail: entries[i][0] + ' vs ' + entries[j][0] + ' collapses under ' + mode + ' (normal dE ' + normDE.toFixed(1) + ' -> ' + simDE.toFixed(1) + ', min 10.0)',
          });
        }
      }
    }
  }
  return out;
}"""
NOT_CHECKED = "aria roles and pattern conformance, live regions, focus order and focus visibility (needs interaction), reduced motion, screen-reader output"
NOT_CHECKED_CVD = NOT_CHECKED + ", tritanopia and canvas-drawn pixels"


def check(path: Path, engines: tuple[str, ...], quiet: bool, dark: bool = False, theme: str = "", cvd: bool = False) -> int:
    try: from playwright.sync_api import sync_playwright  # noqa: E701
    except ImportError:
        print("ERROR: playwright is not installed, so nothing was measured.\n       install: uv sync --extra verify && uv run playwright install chromium"); return 2  # noqa: E702
    if path.name.endswith(".fragment.html"): print(f"  ~ {path.name}: an HTML fragment, not a document."); return 0  # noqa: E702
    url, total = path.resolve().as_uri(), 0
    with sync_playwright() as p:
        for engine in engines:
            browser = getattr(p, engine).launch()
            context = browser.new_context(color_scheme="dark" if dark else "light")
            page = context.new_page()
            try:
                for label, w, h in VIEWPORTS:
                    page.set_viewport_size({"width": w, "height": h}); page.goto(url, wait_until="load"); page.add_style_tag(content=FREEZE_CSS)  # noqa: E702
                    if theme: page.evaluate("(name) => document.documentElement.setAttribute('data-theme', name)", theme)  # noqa: E701
                    page.evaluate(SETTLE_JS); result = page.evaluate(PROBE_JS)  # noqa: E702
                    findings = list(result["findings"])
                    cvd_res = page.evaluate(CVD_PROBE_JS) if cvd else None
                    if cvd_res is not None:
                        findings.extend(cvd_res["findings"])
                    total += len(findings)
                    head = f"{engine} {label} {w}x{h}" + (" dark" if dark else "") + (f" theme={theme}" if theme else "") + (" cvd" if cvd else "")
                    if not quiet:
                        if cvd_res is not None:
                            print(f"  · {head}: {result.get('contrastChecked', 0)} text runs measured, "
                                  f"{cvd_res.get('colorsChecked', 0)} series colour(s) checked ({cvd_res.get('pairsChecked', 0)} pair(s)), "
                                  f"{len(findings)} finding(s)")
                        else:
                            print(f"  · {head}: {result.get('contrastChecked', 0)} text runs measured, {len(findings)} finding(s)")
                    for f in findings: print(f"    {f['rule']:<20} {f['detail']}")  # noqa: E701
            finally: context.close(); browser.close()  # noqa: E702
    if not quiet:
        if cvd:
            print(f"\n  not checked here: {NOT_CHECKED_CVD}.\n  a green run means none of the rules above (including deuteranopia/protanopia palette separation), not 'accessible'.")
        else:
            print(f"\n  not checked here: {NOT_CHECKED}.\n  a green run means none of the six rules above, not 'accessible'.")
    return 0 if total == 0 else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("artefact", type=Path, help="the built .html file")
    ap.add_argument("--quiet", action="store_true", help="only print findings")
    ap.add_argument("--dark", action="store_true", help="measure with prefers-color-scheme: dark")
    ap.add_argument("--theme", default="", metavar="NAME", help="set data-theme=NAME on <html> after load")
    ap.add_argument("--cvd", action="store_true", help="simulate deuteranopia and protanopia (Vienot 1999) on chart/legend series colours")
    add_engines_arg(ap)
    args = ap.parse_args(argv)
    if not args.artefact.is_file(): print(f"ERROR: no such file: {args.artefact}"); return 2  # noqa: E702
    print(f"verify_a11y: {args.artefact}" + ("  (dark scheme)" if args.dark else "") + (f"  (theme={args.theme})" if args.theme else "") + ("  (cvd)" if args.cvd else ""))
    code = check(args.artefact, tuple(args.engines), args.quiet, args.dark, args.theme, cvd=args.cvd)
    print("verify_a11y: " + ("PASS" if code == 0 else "FINDINGS" if code == 1 else "ERROR"))
    return code


if __name__ == "__main__":
    sys.exit(main())
