#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""verify_process_diagram.py — prove a built process diagram renders, reads, and behaves in browsers."""
from __future__ import annotations

import argparse, pathlib, re, sys, tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import build_process_diagram as bpd, i18n, verify_standalone_core as core  # noqa: E402
from verify_standalone_core import DEFAULT_ENGINES, add_engines_arg, label_failures, shot_path  # noqa: E402, F401

VIEWPORT, TOL, MIN_FONT_PX, SETTLE_MS, FILL, PHONE_MAX, WIDE_SLACK = {"width": 1280, "height": 900}, 0.75, 12, 450, 0.9, 640, 100
TAB_KEYS, PANELS = ("tab_flow", "tab_steps", "tab_roles", "tab_flags", "tab_text"), ("panel-flyt", "panel-steg", "panel-roller", "panel-forbedring", "panel-tekst")
TABS = tuple(i18n.load("process-diagram", "nb")[k] for k in TAB_KEYS)
VIEWPORTS = ((375, 812), (768, 1024), (1084, 900), (1440, 900), (1920, 1080), (2560, 1080), (3440, 1440), (3840, 1080))

COLLECT_JS = r"""() => { const svg = document.querySelector('svg.pd.on'); if (!svg) return null; const inv = svg.getScreenCTM().inverse(), A = (r, s) => Array.from(r.querySelectorAll(s));
  const box = el => { const b = el.getBBox(), m = inv.multiply(el.getScreenCTM()), p1 = new DOMPoint(b.x, b.y).matrixTransform(m), p2 = new DOMPoint(b.x + b.width, b.y + b.height).matrixTransform(m); return [Math.min(p1.x, p2.x), Math.min(p1.y, p2.y), Math.max(p1.x, p2.x), Math.max(p1.y, p2.y)]; };
  const ptsOf = el => { const m = inv.multiply(el.getScreenCTM()); return Array.from(el.points).map(p => { const q = new DOMPoint(p.x, p.y).matrixTransform(m); return [q.x, q.y]; }); };
  const nodes = A(svg, 'g.node').map(g => { const sh = g.querySelector('.node-shape'), tx = g.querySelector('.node-label'), nm = g.querySelector('.step-no text'); return { id: g.getAttribute('data-node'), kind: (g.getAttribute('class').match(/node-(start|step|decision|end)/) || [])[1] || null, flagged: g.classList.contains('flagged'), number: nm ? nm.textContent.trim() : null, lines: A(g, '.node-label tspan').map(t => t.textContent.trim()), shape: sh ? box(sh) : null, polygon: sh && sh.tagName === 'polygon' ? ptsOf(sh) : null, rx: sh && sh.tagName === 'rect' ? parseFloat(sh.getAttribute('rx') || '0') : 0, text: tx && tx.textContent.trim() ? box(tx) : null }; });
  const edges = A(svg, 'g.edge').map(g => { const p = g.querySelector('.edge-line'), a = g.querySelector('.edge-arrow'), l = g.querySelector('.edge-label'); return { from: g.getAttribute('data-from'), to: g.getAttribute('data-to'), loop: g.hasAttribute('data-loop'), d: p ? p.getAttribute('d') : '', arrow: a ? a.getAttribute('d') : '', label: l ? box(l) : null, labelText: l ? l.textContent : null }; });
  const ta = document.querySelector('#panel-tekst'); return { nodes, edges, lanes: A(svg, 'g.lane').map(g => ({ head: box(g.querySelector('.lane-head')), name: box(g.querySelector('.lane-name')) })), steps: ta ? A(ta, 'li[data-node]').map(li => ({ id: li.getAttribute('data-node'), text: li.textContent.replace(/\s+/g, ' ').trim() })) : [], refs: ta ? A(ta, '[data-from][data-to]').map(el => [el.getAttribute('data-from'), el.getAttribute('data-to')]) : [], cards: A(document, '#panel-steg .step-card').map(c => ({ id: c.getAttribute('data-node'), number: (c.querySelector('.num') || {}).textContent || null, text: c.textContent.replace(/\s+/g, ' ').trim() })), roleCards: document.querySelectorAll('#panel-roller .role-card').length, flagCards: A(document, '#panel-forbedring .flag-card').map(c => c.getAttribute('data-node')), js: document.documentElement.classList.contains('js') }; }"""
FONTS_JS = r"""() => { const out = []; document.querySelectorAll('body *').forEach(el => { if (!el.getClientRects().length || !Array.from(el.childNodes).some(n => n.nodeType === 3 && n.textContent.trim())) return; let px = parseFloat(getComputedStyle(el).fontSize); if (el instanceof SVGElement && el.getScreenCTM) { const m = el.getScreenCTM(); if (m) px *= Math.hypot(m.a, m.b); } out.push([Math.round(px * 100) / 100, el.tagName.toLowerCase(), el.textContent.trim().slice(0, 30)]); }); return out; }"""
STATE_JS = r"""() => { const tabs = Array.from(document.querySelectorAll('[role=tablist] [role=tab]')); return { names: tabs.map(t => t.textContent.trim()), selected: tabs.map(t => t.getAttribute('aria-selected') === 'true'), tabindex: tabs.map(t => t.tabIndex), controls: tabs.map(t => t.getAttribute('aria-controls')), panels: tabs.map(t => { const p = document.getElementById(t.getAttribute('aria-controls')); return p ? {role: p.getAttribute('role'), labelledby: p.getAttribute('aria-labelledby'), shown: p.getClientRects().length > 0, text: p.innerText.trim().length} : null; }), ids: tabs.map(t => t.id), active: document.activeElement ? document.activeElement.id : null }; }"""
CONTROLS_JS = r"""() => ['.tabs', '.toolbar', '#detail', '.show-in-flow'].map(s => Array.from(document.querySelectorAll(s)).some(el => el.getClientRects().length > 0))"""
VISIBLE_JS = r"""(ids) => ids.map(id => { const el = document.getElementById(id); return (el && el.getClientRects().length) ? el.getBoundingClientRect().top : null; })"""
PRINT_FRAME_JS = r"""() => { const f = document.querySelector('.figure'), s = document.querySelector('svg.pd-tb'), st = document.getElementById('lane-strip'), r = document.querySelector('svg.pd-lr'); return [f.getBoundingClientRect().height >= s.getBoundingClientRect().height - 1, st.getClientRects().length > 0, s.getClientRects().length > 0 && !(r && r.getClientRects().length > 0)]; }"""
LAYOUT_JS = r"""() => { const svg = document.querySelector('svg.pd.on'), fig = svg.closest('.figure'), f = fig.getBoundingClientRect(), s = svg.getBoundingClientRect(); let svgMin = Infinity; svg.querySelectorAll('text').forEach(t => { if (!t.getClientRects().length) return; const m = t.getScreenCTM(); svgMin = Math.min(svgMin, parseFloat(getComputedStyle(t).fontSize) * Math.hypot(m.a, m.b)); });
  return { nodes: Array.from(svg.querySelectorAll('g.node')).map(g => { const b = g.getBoundingClientRect(); return [b.left, b.right]; }), drawings: Array.from(document.querySelectorAll('svg.pd')).map(d => { const cs = getComputedStyle(d); return {orient: d.getAttribute('data-orient'), w: parseFloat(d.getAttribute('width')), h: parseFloat(d.getAttribute('height')), min: parseFloat(cs.minWidth) || 0, max: parseFloat(cs.maxWidth) || 1e9, shown: d.getClientRects().length > 0}; }), bands: Array.from(svg.querySelectorAll('g.lane .lane-band')).map(b => { const r = b.getBoundingClientRect(); return [r.top, r.bottom]; }), heads: Array.from(svg.querySelectorAll('g.lane .lane-head')).map(h => { const b = h.getBoundingClientRect(); return [b.left, b.right]; }), innerH: innerHeight, figTop: f.top + scrollY, orient: svg.getAttribute('data-orient'), page: document.documentElement.scrollWidth, nat: parseFloat(svg.getAttribute('width')), svgW: s.width, frame: fig.clientWidth, frameH: fig.getBoundingClientRect().height, scrollW: fig.scrollWidth, pan: fig.parentNode.classList.contains('pan'), svgMin, frameL: f.left + fig.clientLeft, frameR: f.left + fig.clientLeft + fig.clientWidth, flowSelected: document.getElementById('tab-flyt').getAttribute('aria-selected') === 'true' }; }"""
STRIP_JS = r"""() => { const fig = document.querySelector('.figure'), strip = document.getElementById('lane-strip'); fig.scrollTop = fig.scrollHeight / 2; fig.scrollLeft = (fig.scrollWidth - fig.clientWidth) / 2; fig.dispatchEvent(new Event('scroll')); const rows = document.querySelector('svg.pd.on').getAttribute('data-orient') === 'lr', span = b => rows ? [b.top, b.bottom] : [b.left, b.right]; return { shown: !strip.hidden && strip.getClientRects().length > 0, rows, heads: Array.from(document.querySelectorAll('svg.pd.on g.lane .lane-head')).map(h => span(h.getBoundingClientRect())), names: Array.from(strip.children).map(sp => { const b = span(sp.getBoundingClientRect()); return [sp.textContent.trim(), b[0], b[1], parseFloat(getComputedStyle(sp).fontSize)]; }) }; }"""

class Report:
    def __init__(self, quiet: bool = False) -> None: self.failures: list[tuple[str, str]] = []; self.passed, self.quiet, self.crossings = 0, quiet, {}  # noqa: E702
    def say(self, text: str) -> None:
        if not self.quiet: print(text)  # noqa: E701
    def check(self, key: str, label: str, ok: bool, detail: str = "") -> None:
        if ok: self.passed += 1; self.say(f"    ✓ {label}")  # noqa: E702
        else: self.failures.append((key, f"{label}: {detail}" if detail else label)); self.say(f"    ✗ {label}" + (f": {detail}" if detail else ""))  # noqa: E702

norm = lambda text: " ".join(text.split())  # noqa: E731
overlap = lambda a, b, tol=TOL: a[0] < b[2] - tol and b[0] < a[2] - tol and a[1] < b[3] - tol and b[1] < a[3] - tol  # noqa: E731
seg_through = lambda seg, rect: seg[0] < rect[2] - TOL and seg[2] > rect[0] + TOL and seg[1] < rect[3] - TOL and seg[3] > rect[1] + TOL  # noqa: E731
to_segs = lambda pts: [(min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)) for (x1, y1), (x2, y2) in zip(pts, pts[1:])]  # noqa: E731
expected_width = lambda nat, frame: max(min(frame, nat * bpd.FIT_CEILING), nat * bpd.FIT_FLOOR)  # noqa: E731
inside_shape = lambda n, x, y: point_in_polygon(x, y, n["polygon"]) if n["polygon"] else (n["shape"][0] < x < n["shape"][2] and n["shape"][1] < y < n["shape"][3])  # noqa: E731
collinear_overlap = lambda a, b: (a[0] < b[2] - TOL and b[0] < a[2] - TOL) if (abs(a[1] - a[3]) < TOL and abs(b[1] - b[3]) < TOL and abs(a[1] - b[1]) < 2) else (abs(a[0] - a[2]) < TOL and abs(b[0] - b[2]) < TOL and abs(a[0] - b[0]) < 2 and a[1] < b[3] - TOL and b[1] < a[3] - TOL)  # noqa: E731
node_loc = lambda page, nid: page.locator(f'svg.pd.on g.node[data-node="{nid}"]')  # noqa: E731
detail_of = lambda page: page.evaluate("""() => { const d = document.getElementById('detail'); return [d && !d.hidden && d.getClientRects().length > 0, d ? d.getAttribute('data-node') : null, d ? d.innerText.replace(/\\s+/g, ' ') : '']; }""")  # noqa: E731
start_scale = lambda d, frame, room: (k if k * d["w"] >= d["min"] - 1 else 0) if (k := min(min(frame, d["max"]) / d["w"], room / d["h"]) if d["orient"] == "lr" else min(frame, d["max"]) / d["w"]) or True else 0  # noqa: E731

def parse_path(d: str) -> list[tuple[float, float]] | None:
    if not re.fullmatch(r"\s*M[\d.\s-]+((L|Q)[\d.\s-]+)*", d or ""): return None  # noqa: E701
    nums = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", d)]
    if len(nums) % 2 or len(nums) < 4: return None  # noqa: E701
    pts = list(zip(nums[0::2], nums[1::2])); out = [pts[0]]  # noqa: E702
    for p in pts[1:]:
        if abs(p[0] - out[-1][0]) < 1e-6 and abs(p[1] - out[-1][1]) < 1e-6: continue  # noqa: E701
        if len(out) >= 2 and ((abs(out[-2][0] - out[-1][0]) < TOL and abs(out[-1][0] - p[0]) < TOL) or (abs(out[-2][1] - out[-1][1]) < TOL and abs(out[-1][1] - p[1]) < TOL)): out[-1] = p; continue  # noqa: E702
        out.append(p)
    return out

def point_in_polygon(x: float, y: float, poly: list) -> bool:
    inside = False
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1): inside = not inside  # noqa: E701
    return inside

def text_inside(n: dict) -> bool:
    t, s = n["text"], n["shape"]
    if n["polygon"]: return all(point_in_polygon(x, y, n["polygon"]) for x in (t[0] + 0.5, t[2] - 0.5) for y in (t[1] + 0.5, t[3] - 0.5))  # noqa: E701
    ins = n["rx"] * (1 - 2 ** -0.5)
    return t[0] >= s[0] + ins - TOL and t[2] <= s[2] - ins + TOL and t[1] >= s[1] + ins - TOL and t[3] <= s[3] - ins + TOL

def seg_cross(a, b) -> bool:
    ah, bh = abs(a[1] - a[3]) < TOL, abs(b[1] - b[3]) < TOL
    if ah == bh: return False  # noqa: E701
    h, v = (a, b) if ah else (b, a)
    return h[0] + TOL < v[0] < h[2] - TOL and v[1] + TOL < h[1] < v[3] - TOL

def breaks_only_between_words(label: str, lines: list) -> bool:
    rebuilt = lines[0] if lines else ""
    for ln in lines[1:]: rebuilt += ln if (rebuilt.endswith(("/", "-")) and label.startswith(rebuilt + ln)) else (" " + ln)  # noqa: E701
    return rebuilt == " ".join(label.split())

def geometry_checks(r: Report, data: dict, spec: bpd.Spec, tag: str, max_crossings: int | None) -> None:
    nodes, edges, spec_ids, spec_edges = data["nodes"], data["edges"], {n.id for n in spec.nodes}, {(e.src, e.dst) for e in spec.edges}
    _, back = bpd.assign_layers(spec); loops, want_flags = {(e.src, e.dst) for e in spec.edges if e.order in back}, {n.id for n in spec.nodes if n.improve}  # noqa: E702
    numbers, card_num = sorted(n["number"] or "" for n in nodes), {c["id"]: (c["number"] or "").strip() for c in data["cards"]}
    shapes, by_id = {n["id"]: n["shape"] for n in nodes if n["shape"]}, {n["id"]: n for n in nodes}
    for k, lbl, ok, det in (
        ("count-nodes", f"{len(spec.nodes)} nodes drawn", len(nodes) == len(spec.nodes), f"found {len(nodes)}"),
        ("count-nodes", "node ids match spec", {n["id"] for n in nodes} == spec_ids, ""),
        ("count-nodes", "node kinds match spec", all(n["kind"] == spec.node(n["id"]).kind for n in nodes if n["id"] in spec_ids), ""),
        ("count-edges", f"{len(spec.edges)} connections drawn", len(edges) == len(spec.edges), ""),
        ("count-edges", "connections match spec", {(e["from"], e["to"]) for e in edges} == spec_edges, ""),
        ("loops", f"{len(loops)} loops drawn as loops", {(e["from"], e["to"]) for e in edges if e["loop"]} == loops, ""),
        ("flags", f"{len(want_flags)} flagged steps drawn and listed", {n["id"] for n in nodes if n["flagged"]} == want_flags and set(data["flagCards"]) == want_flags and len(data["flagCards"]) == len(want_flags), ""),
        ("numbers", f"steps numbered 1..{len(spec.nodes)}", numbers == sorted(str(i) for i in range(1, len(spec.nodes) + 1)) and all(card_num.get(n["id"]) == n["number"] for n in nodes), ""),
        ("overlap", "no two node boxes overlap", not (cl := [(a, b) for i, a in enumerate(shapes) for b in list(shapes)[i + 1:] if overlap(shapes[a], shapes[b])]), f"{cl[:3]}"),
        ("words", "labels break only between words", not (cu := [n["id"] for n in nodes if n["id"] in spec_ids and not breaks_only_between_words(spec.node(n["id"]).label, n.get("lines") or [])]), f"{cu[:4]}"),
        ("text", "every node label sits inside its outline", not (cp := [n["id"] for n in nodes if not n["text"] or not n["shape"] or not text_inside(n)]), f"{cp}"),
    ): r.check(k, f"[{tag}] {lbl}", ok, det)  # noqa: E701
    bad_paths, through, ends, collinear, arrows, segs_by_edge = [], [], [], [], [], []
    for e in edges:
        pts, name = parse_path(e["d"]), f"{e['from']}->{e['to']}"
        if not pts or len(pts) < 2 or any(abs(x1 - x2) > TOL and abs(y1 - y2) > TOL for (x1, y1), (x2, y2) in zip(pts, pts[1:])): bad_paths.append(name); continue  # noqa: E702
        src, dst = by_id.get(e["from"]), by_id.get(e["to"])
        if not src or not dst or not src["shape"] or not dst["shape"]: ends.append(name); continue  # noqa: E702
        (x0, y0), (x1, y1), (x8, y8), (x9, y9) = pts[0], pts[1], pts[-2], pts[-1]
        if (e["from"], e["to"]) in loops:
            leaves = inside_shape(src, x0 - 2, y0) and not inside_shape(src, x0 + 2, y0) and x1 > x0
            enters = (inside_shape(dst, x9 - 2, y9) and not inside_shape(dst, x9 + 2, y9) and x8 > x9) or (inside_shape(dst, x9 + 2, y9) and not inside_shape(dst, x9 - 2, y9) and x8 < x9)
        else:
            leaves, enters = inside_shape(src, x0, y0 - 2) and not inside_shape(src, x0, y0 + 2) and y1 > y0, inside_shape(dst, x9, y9 + 2) and not inside_shape(dst, x9, y9 - 2) and y8 < y9
        if not leaves or not enters: ends.append(name)  # noqa: E701
        tip = parse_path(e["arrow"].replace("Z", "").replace("z", "")) if e["arrow"] else None
        if not tip or abs(tip[0][0] - x9) > 1 or abs(tip[0][1] - y9) > 1: arrows.append(name)  # noqa: E701
        segs = to_segs(pts)
        through.extend(f"{name} through {nid}" for i, seg in enumerate(segs) for nid, s in shapes.items() if not ((i == 0 and nid == e["from"]) or (i == len(segs) - 1 and nid == e["to"])) and seg_through(seg, s))
        segs_by_edge.append((name, segs, e))
    crossings = 0
    for i, (na, sa, _) in enumerate(segs_by_edge):
        for nb, sb, _ in segs_by_edge[i + 1:]:
            if any(collinear_overlap(a, b) for a in sa for b in sb): collinear.append(f"{na} / {nb}")  # noqa: E701
            crossings += sum(1 for a in sa for b in sb if seg_cross(a, b))
    r.crossings[tag] = crossings
    for k, lbl, bad in (("paths", "orthogonal paths", bad_paths), ("ends", "valid ports", ends), ("arrows", "arrowheads", arrows), ("through", "no box crossings", through), ("collinear", "no collinear overlap", collinear)): r.check(k, f"[{tag}] {lbl}", not bad, f"{bad[:3]}")  # noqa: E701
    if max_crossings is not None: r.check("crossings", f"[{tag}] {crossings} crossings <= {max_crossings}", crossings <= max_crossings)  # noqa: E701
    labels = [(e["labelText"], e["label"], f"{e['from']}->{e['to']}") for e in edges if e["label"]]
    r.check("labels", f"[{tag}] branch labels drawn", len(labels) == sum(1 for e in spec.edges if e.label))
    r.check("labels", f"[{tag}] branch pills clear", not any(overlap(b, s) for _, b, _ in labels for s in shapes.values()) and not any(overlap(a[1], b[1]) for i, a in enumerate(labels) for b in labels[i + 1:]) and not any(seg_through(seg, b) for _, b, own in labels for nm, segs, _ in segs_by_edge if nm != own for seg in segs))
    r.check("lanes", f"[{tag}] lane names inside headers", len(data["lanes"]) == len(spec.lanes) and all(ln["name"][0] >= ln["head"][0] - TOL and ln["name"][2] <= ln["head"][2] + TOL and ln["name"][1] >= ln["head"][1] - TOL and ln["name"][3] <= ln["head"][3] + TOL for ln in data["lanes"]))

def content_checks(r: Report, data: dict, spec: bpd.Spec, tag: str) -> None:
    listed, cards = {s["id"]: s["text"] for s in data["steps"]}, {c["id"]: c["text"] for c in data["cards"]}
    r.check("textalt", f"[{tag}] text version lists all steps", len(data["steps"]) == len(spec.nodes) and all(n.id in listed and norm(n.label) in listed[n.id] for n in spec.nodes))
    r.check("textalt", f"[{tag}] text version names all connections", {tuple(x) for x in data["refs"]} == {(e.src, e.dst) for e in spec.edges} and len(data["refs"]) == len(spec.edges))
    r.check("panels", f"[{tag}] step cards complete", len(data["cards"]) == len(spec.nodes) and not [n.id for n in spec.nodes if n.id not in cards or any(norm(v) not in cards[n.id] for v in (n.label, *n.fields.values(), *((n.improve.text, n.improve.problem, n.improve.proposal) if n.improve else ())) if v)])
    r.check("panels", f"[{tag}] role cards complete", data["roleCards"] == len(spec.lanes))

def tab_checks(r: Report, page, tag: str) -> None:
    st = page.evaluate(STATE_JS); r.check("tabs", f"[{tag}] tablist of {len(TABS)} tabs", tuple(st["names"]) == TABS)  # noqa: E702
    if tuple(st["names"]) != TABS: return  # noqa: E701
    r.check("tabs", f"[{tag}] tabpanel ARIA wiring", all(p and p["role"] == "tabpanel" and p["labelledby"] == st["ids"][i] for i, p in enumerate(st["panels"])) and tuple(st["controls"]) == PANELS)
    one_sel = lambda i: (s := page.evaluate(STATE_JS)) and s["selected"] == [k == i for k in range(len(TABS))] and [p["shown"] for p in s["panels"]] == [k == i for k in range(len(TABS))] and s["tabindex"] == [0 if k == i else -1 for k in range(len(TABS))] and s["active"] in (s["ids"][i], None, "")  # noqa: E731
    r.check("tabs", f"[{tag}] initial tab selected", one_sel(0)); page.focus("#tab-flyt")  # noqa: E702
    r.check("tabs", f"[{tag}] keyboard navigation", not [k for k, w in (("ArrowRight", 1), ("ArrowRight", 2), ("End", 4), ("ArrowRight", 0), ("ArrowLeft", 4), ("Home", 0)) if (page.keyboard.press(k), s := page.evaluate(STATE_JS)) and not (one_sel(w) and s["active"] == s["ids"][w])])
    r.check("panels", f"[{tag}] clicking each tab shows non-empty panel", not [TABS[i] for i, tid in enumerate(st["ids"]) if (page.click(f"#{tid}"), s := page.evaluate(STATE_JS)) and (not one_sel(i) or s["panels"][i]["text"] < 20)])
    page.click("#tab-flyt")

def font_checks(r: Report, page, tag: str) -> None:
    small = [f for tid in ("tab-flyt", "tab-steg", "tab-roller", "tab-forbedring", "tab-tekst") if (page.click(f"#{tid}") or True) for f in page.evaluate(FONTS_JS) if f[0] < MIN_FONT_PX - 0.01]
    page.click("#tab-flyt"); r.check("type", f"[{tag}] no text under {MIN_FONT_PX} px", not small)  # noqa: E702

def detail_checks(r: Report, page, spec: bpd.Spec, tag: str) -> None:
    a, b = spec.nodes[len(spec.nodes) // 2], spec.nodes[-2]
    node_loc(page, a.id).click(); shown, which, text = detail_of(page); r.check("detail", f"[{tag}] click opens detail", shown and which == a.id and norm(a.label) in text)  # noqa: E702
    node_loc(page, b.id).focus(); page.keyboard.press("Enter"); shown, which, text = detail_of(page); r.check("detail", f"[{tag}] Enter opens detail", shown and which == b.id and norm(b.label) in text)  # noqa: E702
    page.keyboard.press("Escape"); shown, _, _ = detail_of(page); r.check("detail", f"[{tag}] Escape closes detail and keeps focus", not shown and page.evaluate("() => document.activeElement && document.activeElement.getAttribute('data-node')") == b.id)  # noqa: E702

def opacity_of(page, *, expect_dim: bool = False) -> dict:
    page.wait_for_timeout(SETTLE_MS)
    pred = (
        "() => { const gs = Array.from(document.querySelectorAll('svg.pd.on g.node, svg.pd.on g.edge')); "
        "const ops = gs.map(g => parseFloat(getComputedStyle(g).opacity)); "
        + ("return ops.some(o => o < 0.35) && ops.every(o => o > 0.99 || o < 0.35); }"
           if expect_dim else "return ops.every(o => o > 0.99); }")
    )
    try:
        page.wait_for_function(pred, timeout=3000)
    except Exception:
        pass
    return page.evaluate("""() => Object.fromEntries(Array.from(document.querySelectorAll('svg.pd.on g.node, svg.pd.on g.edge')).map(g => [g.classList.contains('node') ? 'n:' + g.getAttribute('data-node') : 'e:' + g.getAttribute('data-from') + '->' + g.getAttribute('data-to'), [parseFloat(getComputedStyle(g).opacity), g.classList.contains('hl')]]))""")

def highlight_checks(r: Report, page, spec: bpd.Spec, tag: str) -> None:
    target = next((n for n in spec.nodes if sum(1 for e in spec.edges if n.id in (e.src, e.dst)) >= 2), spec.nodes[0])
    mine = {f"e:{e.src}->{e.dst}" for e in spec.edges if target.id in (e.src, e.dst)}
    node_loc(page, target.id).hover(); op = opacity_of(page, expect_dim=True)  # noqa: E702
    r.check("highlight", f"[{tag}] hover highlights connections", {k for k, (_, hl) in op.items() if hl and k.startswith("e:")} == mine and op[f"n:{target.id}"][0] > 0.99 and all(o < 0.5 for k, (o, _) in op.items() if k.startswith("n:") and k != f"n:{target.id}"))
    page.mouse.move(2, 2); r.check("highlight", f"[{tag}] moving away restores opacity", all(o > 0.99 for o, _ in opacity_of(page, expect_dim=False).values()))  # noqa: E702

def filter_checks(r: Report, page, spec: bpd.Spec, tag: str) -> None:
    if len(spec.lanes) < 2: return  # noqa: E701
    page.click('.chip[data-lane="1"]'); op = opacity_of(page, expect_dim=True); r.check("filter", f"[{tag}] role chip dims other lanes", not [n.id for n in spec.nodes if (op[f"n:{n.id}"][0] > 0.99) != (n.lane == 1)])  # noqa: E702
    page.click('.chip[data-lane=""]'); r.check("filter", f"[{tag}] all-roles chip restores lanes", all(o > 0.99 for o, _ in opacity_of(page, expect_dim=False).values()))  # noqa: E702

def zoom_checks(r: Report, page, tag: str) -> None:
    nat, fig = page.evaluate("() => parseFloat(document.querySelector('svg.pd.on').getAttribute('width'))"), page.evaluate("() => document.querySelector('.figure').clientWidth")
    width = lambda: page.evaluate("() => document.querySelector('svg.pd.on').getBoundingClientRect().width")  # noqa: E731
    w0 = width(); ws = [width() for sel in ("#zoom-reset", "#zoom-in", "#fit", "#zoom-reset") if page.click(sel) is None]  # noqa: E702
    r.check("zoom", f"[{tag}] fit, 100%, and zoom work", abs(w0 - expected_width(nat, fig)) < 2 and abs(ws[0] - nat) < 1 and abs(ws[1] - nat * 1.25) < 1 and abs(ws[2] - fig) < 2 and abs(ws[3] - nat) < 1)

def expected_orient(drawings: list, frame: float, room: float) -> str:
    best, best_h = None, float("inf")
    for d in drawings:
        if (k := start_scale(d, frame, room)) and d["h"] * k < best_h - 1: best, best_h = d, d["h"] * k  # noqa: E701
    return (best or drawings[0])["orient"]

def transpose(data: dict) -> dict:
    box = lambda b: [b[1], b[0], b[3], b[2]] if b else b  # noqa: E731
    def path(d):
        toks = re.findall(r"[A-Za-z]|-?\d+(?:\.\d+)?", d or ""); nums = [t for t in toks if not t.isalpha()]  # noqa: E702
        if len(nums) % 2: return d  # noqa: E701
        sw = iter(nums[i ^ 1] for i in range(len(nums))); return " ".join(t if t.isalpha() else next(sw) for t in toks)  # noqa: E702
    return {**data, "nodes": [{**n, "shape": box(n["shape"]), "text": box(n["text"]), "polygon": [[y, x] for x, y in n["polygon"]] if n["polygon"] else None} for n in data["nodes"]], "edges": [{**e, "d": path(e["d"]), "arrow": path(e["arrow"]), "label": box(e["label"])} for e in data["edges"]], "lanes": [{**ln, "head": box(ln["head"]), "name": box(ln["name"])} for ln in data["lanes"]]}

def rows_checks(r: Report, page, spec: bpd.Spec, tag: str, max_crossings: int | None) -> None:
    btn = page.locator('#orient button[data-orient="lr"]')
    if not btn.is_visible(): r.check("rows", f"[{tag}] offers rows drawing", False); return  # noqa: E702
    btn.click(); page.wait_for_timeout(100); data = page.evaluate(COLLECT_JS)  # noqa: E702
    r.check("rows", f"[{tag}] shows rows drawing", page.evaluate("() => Array.from(document.querySelectorAll('svg.pd')).filter(d => d.getClientRects().length).map(d => d.getAttribute('data-orient'))") == ["lr"])
    if data: geometry_checks(r, transpose(data), spec, tag, max_crossings)  # noqa: E701
    if page.evaluate("() => document.querySelector('.figure-wrap').classList.contains('pan')"):
        st = page.evaluate(STRIP_JS)
        r.check("rows", f"[{tag}] lane names stay beside lanes", st["shown"] and st["rows"] and all(abs(a - h[0]) < 2 and abs(b - h[1]) < 2 for (_, a, b, _), h in zip(st["names"], st["heads"])) and [n for n, *_ in st["names"]] == [norm(x) for x in spec.lanes])
        page.evaluate("() => { const f = document.querySelector('.figure'); f.scrollTop = 0; f.scrollLeft = 0; }")
    page.click('#orient button[data-orient="auto"]'); page.wait_for_timeout(50)  # noqa: E702

def crosslink_checks(r: Report, page, spec: bpd.Spec, tag: str) -> None:
    sources = [("#tab-steg", f'#panel-steg .show-in-flow[data-node="{spec.nodes[-1].id}"]', spec.nodes[-1].id)]
    if flagged := [n for n in spec.nodes if n.improve]: sources.append(("#tab-forbedring", f'#panel-forbedring .show-in-flow[data-node="{flagged[-1].id}"]', flagged[-1].id))  # noqa: E701
    for tab, btn, want in sources:
        page.click(tab); page.click(btn); page.wait_for_timeout(100)  # noqa: E702
        st, focused, (shown, which, _) = page.evaluate(STATE_JS), page.evaluate("() => document.activeElement && document.activeElement.getAttribute('data-node')"), detail_of(page)
        r.check("crosslink", f"[{tag}] show-in-flow lands on {want}", st["selected"][0] and focused == want and shown and which == want)
    page.click("#detail-close"); page.click("#tab-flyt")  # noqa: E702

def print_checks(r: Report, page, tag: str) -> None:
    rows = page.locator('#orient button[data-orient="lr"]')
    if rows.is_visible(): rows.click()  # noqa: E701
    page.evaluate(STRIP_JS); page.click("#tab-roller"); page.emulate_media(media="print")  # noqa: E702
    tops, controls, (whole, strip, columns) = page.evaluate(VISIBLE_JS, list(PANELS)), page.evaluate(CONTROLS_JS), page.evaluate(PRINT_FRAME_JS)
    page.emulate_media(media="screen"); page.click("#tab-flyt")  # noqa: E702
    if rows.is_visible(): page.click('#orient button[data-orient="auto"]')  # noqa: E701
    page.evaluate("() => { const f = document.querySelector('.figure'); f.scrollTop = 0; f.scrollLeft = 0; }")
    r.check("print", f"[{tag}] print shows all panels and hides controls", all(t is not None for t in tops) and tops == sorted(tops) and not any(controls))
    r.check("print", f"[{tag}] print shows whole drawing without panning strip", whole and not strip); r.check("print", f"[{tag}] print shows columns drawing", columns)  # noqa: E702

def viewport_checks(r: Report, browser, engine: str, path: pathlib.Path, spec: bpd.Spec, shots: bool) -> None:
    for w, h in VIEWPORTS:
        tag, ctx = f"{engine} {w}x{h}", browser.new_context(viewport={"width": w, "height": h})
        try:
            page = ctx.new_page(); page.goto(path.resolve().as_uri()); page.wait_for_timeout(100)  # noqa: E702
            r.check("viewports", f"[{tag}] initial tab", page.evaluate(LAYOUT_JS)["flowSelected"] == (w > PHONE_MAX))
            page.click("#tab-flyt"); page.wait_for_timeout(50); m = page.evaluate(LAYOUT_JS)  # noqa: E702
            room, mine = m["innerH"] - m["figTop"] - 8, next(d for d in m["drawings"] if d["orient"] == m["orient"])
            k, rows = start_scale(mine, m["frame"], room), m["orient"] == "lr"
            want, want_o = (m["nat"] * k if rows and k else expected_width(m["nat"], m["frame"])), expected_orient(m["drawings"], m["frame"], room)
            r.check("viewports", f"[{tag}] no page sideways scroll", m["page"] <= w + 1)
            r.check("viewports", f"[{tag}] drawing uses width", abs(m["svgW"] - want) < 2 and m["frame"] >= w - WIDE_SLACK)
            r.check("viewports", f"[{tag}] no text under {MIN_FONT_PX} px", m["svgMin"] >= MIN_FONT_PX - 0.01)
            r.check("viewports", f"[{tag}] auto orientation", m["orient"] == want_o and sum(d["shown"] for d in m["drawings"]) == 1)
            if bool(k) if rows else m["nat"] * bpd.FIT_FLOOR <= m["frame"] + 1:
                r.check("viewports", f"[{tag}] drawing fills frame", m["svgW"] >= FILL * m["frame"] or m["svgW"] >= m["nat"] * bpd.FIT_CEILING - 2 or (rows and abs(k - room / mine["h"]) < 1e-6))
                if rows: r.check("viewports", f"[{tag}] rows lanes inside window", all(t >= -1 and b <= m["innerH"] + 1 for t, b in m["bands"]))  # noqa: E701
                r.check("viewports", f"[{tag}] no step cut off", all(m["frameL"] - 1 <= a and b <= m["frameR"] + 1 for a, b in m["nodes"]))
                r.check("viewports", f"[{tag}] no panning", not m["pan"] and m["scrollW"] <= m["frame"] + 1 and all(m["frameL"] - 1 <= a and b <= m["frameR"] + 1 for a, b in m["heads"]))
            else:
                r.check("viewports", f"[{tag}] pans in bounded frame", m["pan"] and m["frameH"] <= h + 1)
                page.evaluate(STRIP_JS); page.wait_for_timeout(50); st = page.evaluate(STRIP_JS)  # noqa: E702
                r.check("viewports", f"[{tag}] lane strip over lanes", st["shown"] and [n for n, *_ in st["names"]] == [norm(x) for x in spec.lanes] and all(abs(a - hd[0]) < 2 and abs(b - hd[1]) < 2 for (_, a, b, _), hd in zip(st["names"], st["heads"])) and all(px >= MIN_FONT_PX for *_, px in st["names"]))
            if shots:
                page.evaluate("() => { const f = document.querySelector('.figure'); f.scrollTop = 0; f.scrollLeft = 0; f.scrollIntoView(); }")
                page.wait_for_timeout(50); page.screenshot(path=str(path.with_name(f"{path.stem}.{engine}.{w}x{h}.verify.png")))  # noqa: E702
        except Exception as exc: r.check("viewports", f"[{tag}] viewport checks crashed", False, f"{type(exc).__name__}: {str(exc).splitlines()[0][:120]}")  # noqa: BLE001, E701
        finally: ctx.close()

def static_checks(r: Report, html: str, path: pathlib.Path) -> None:
    for key, fn in (("self-contained", core.check_self_contained), ("placeholders", core.check_no_leftover_placeholders), ("provenance", core.check_provenance), ("row-25", core.check_no_stray_script_text), ("row-24", core.check_no_target_driven_visibility), ("row-26", core.check_no_scroll_persistent_positioning)):
        ok, msg = fn(html); r.check(key, f"[static] {key}: {msg}", ok)  # noqa: E702
    r.check("provenance", "[static] Origin Notice", "Made with" in html and "Tún" in html and "tun.community" in html)
    r.check("file-url", "[static] file:// safe", not (banned := [t for t in ("location.hash", "hashchange", "fetch(", "new Worker", "import(", "XMLHttpRequest", 'href="#') if t in html]), f"{banned}")
    level, msg, _ = core.check_size(path); r.check("size", f"[static] size: {msg}", level != "fail")  # noqa: E702

def run_engine(browser, engine: str, path: pathlib.Path, spec: bpd.Spec, r: Report, shot: pathlib.Path | None, max_crossings: int | None) -> None:
    r.say(f"\n  -- {engine} --"); ctx = browser.new_context(viewport=VIEWPORT)  # noqa: E702
    try:
        page, errors, requests, url = ctx.new_page(), [], [], path.resolve().as_uri()
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None); page.on("pageerror", lambda e: errors.append(str(e))); page.on("request", lambda q: requests.append(q.url) if q.url.split("#")[0] != url else None)  # noqa: E702
        page.goto(url); page.wait_for_timeout(150); data = page.evaluate(COLLECT_JS)  # noqa: E702
        if data is None: r.check("count-nodes", f"[{engine}] svg.pd exists", False); return  # noqa: E702
        r.check("js", f"[{engine}] page script ran", data["js"]); geometry_checks(r, data, spec, engine, max_crossings); content_checks(r, data, spec, engine)  # noqa: E702
        if shot: page.screenshot(path=str(shot), full_page=True)  # noqa: E701
        page.set_default_timeout(3000)
        for key, fn, args in (("tabs", tab_checks, ()), ("type", font_checks, ()), ("zoom", zoom_checks, ()), ("highlight", highlight_checks, (spec,)), ("filter", filter_checks, (spec,)), ("detail", detail_checks, (spec,)), ("crosslink", crosslink_checks, (spec,)), ("print", print_checks, ())):
            try: fn(r, page, *args, engine)  # noqa: E701
            except Exception as exc: r.check(key, f"[{engine}] {key} failed", False, f"{type(exc).__name__}"); page.emulate_media(media="screen")  # noqa: BLE001, E702
        try: rows_checks(r, page, spec, f"{engine} rows", max_crossings)  # noqa: E701
        except Exception as exc: r.check("rows", f"[{engine} rows] failed", False, f"{type(exc).__name__}")  # noqa: BLE001, E701
        r.check("console", f"[{engine}] zero console errors", not errors, f"{errors[:2]}"); r.check("network", f"[{engine}] zero network requests", not requests, f"{requests[:2]}")  # noqa: E702
    finally: ctx.close()

def run_nojs(browser, path: pathlib.Path, spec: bpd.Spec, r: Report) -> None:
    ctx = browser.new_context(java_script_enabled=False, viewport=VIEWPORT)
    try:
        page = ctx.new_page(); page.goto(path.resolve().as_uri()); data, tops, controls = page.evaluate(COLLECT_JS), page.evaluate(VISIBLE_JS, list(PANELS)), page.evaluate(CONTROLS_JS)  # noqa: E702
        r.check("nojs", "[no-js] all panels shown in order", all(t is not None for t in tops) and tops == sorted(tops))
        r.check("nojs", "[no-js] JS controls hidden", not any(controls)); r.check("nojs", "[no-js] drawing counts match", bool(data) and len(data["nodes"]) == len(spec.nodes) and len(data["edges"]) == len(spec.edges))  # noqa: E702
        if data: content_checks(r, data, spec, "no-js")  # noqa: E701
        shown, box = page.evaluate("() => Array.from(document.querySelectorAll('svg.pd')).filter(d => d.getClientRects().length).map(d => d.getAttribute('data-orient'))"), page.locator("svg.pd.on").bounding_box()
        r.check("nojs", "[no-js] columns drawing shown at real size", shown == ["tb"] and bool(box) and box["width"] > 100 and box["height"] > 100)
    finally: ctx.close()

def use_page_lang(html: str) -> str:
    lang = m.group(1) if (m := re.search(r'<html lang="([a-z]+)"', html)) else i18n.DEFAULT_LANG
    global TABS; TABS = tuple(i18n.load("process-diagram", lang)[k] for k in TAB_KEYS); return lang  # noqa: E702

def verify(path: pathlib.Path, spec: bpd.Spec, engines, shots: bool, quiet: bool = False, max_crossings: int | None = None) -> Report:
    from playwright.sync_api import sync_playwright
    r, html = Report(quiet), path.read_text(encoding="utf-8"); use_page_lang(html); static_checks(r, html, path)  # noqa: E702
    with sync_playwright() as pw:
        for engine in dict.fromkeys(engines + ("chromium",)):
            browser = getattr(pw, engine).launch()
            try:
                if engine in engines: run_engine(browser, engine, path, spec, r, shot_path(path, ".verify.png", engine) if shots else None, max_crossings); viewport_checks(r, browser, engine, path, spec, shots)  # noqa: E702
                if engine == "chromium": run_nojs(browser, path, spec, r)  # noqa: E701
            finally: browser.close()
    return r

def _lines(html: str, prefix: str, at_least: int = 1) -> list[str]:
    if len(found := [ln for ln in html.splitlines() if ln.startswith(prefix)]) < at_least: raise SystemExit(f"mutation anchor missing: fewer than {at_least} lines start with {prefix!r}")  # noqa: E701
    return found
def _swap(html: str, old: str, new: str) -> str:
    if old not in html: raise SystemExit(f"mutation anchor missing: {old[:60]!r}")  # noqa: E701
    return html.replace(old, new, 1)
def _sub(html: str, pattern: str, new: str) -> str:
    out, n = re.subn(pattern, new, html, count=1)
    if not n: raise SystemExit(f"mutation anchor missing: {pattern[:60]!r}")  # noqa: E701
    return out
def mutate_overlap(html: str) -> str: a, b = _lines(html, '<g class="node node-', 2)[:2]; return html.replace(b, re.sub(r'transform="[^"]+"', re.search(r'transform="[^"]+"', a).group(0), b, count=1), 1)  # noqa: E702
def mutate_through(html: str) -> str:
    edge = _lines(html, '<g class="edge"')[0]; src, dst = re.search(r'data-from="([^"]+)"', edge).group(1), re.search(r'data-to="([^"]+)"', edge).group(1)  # noqa: E702
    tx, ty = map(float, re.search(r'translate\(([\d.]+) ([\d.]+)\)', next(ln for ln in _lines(html, '<g class="node node-', 2) if f'data-node="{src}"' not in ln and f'data-node="{dst}"' not in ln)).groups())
    return html.replace(edge, re.sub(r'class="edge-line" d="[^"]+"', f'class="edge-line" d="M{tx + 90} {ty - 40} L{tx + 90} {ty + 120}"', edge, count=1), 1)
def mutate_add_crossing(html: str) -> str:
    w, h = map(float, re.search(r'class="pd[^"]*" data-orient="tb" width="([\d.]+)" height="([\d.]+)"', html).groups()); edge = _lines(html, '<g class="edge"')[0]  # noqa: E702
    return html.replace(edge, re.sub(r'class="edge-line" d="[^"]+"', f'class="edge-line" d="M4 {h / 2} L{w - 4} {h / 2}"', edge, count=1), 1)
def mutate_cut_word(html: str) -> str:
    if not (m := re.search(r'(<text class="node-label" x="([\d.]+)"[^>]*><tspan x="[\d.]+" dy="0">)([^<]*?)\b([A-Za-zæøåÆØÅ]{3})([A-Za-zæøåÆØÅ]{3,})', html)): raise SystemExit("mutation anchor missing: no label word of six letters to cut")  # noqa: E701
    head, x, before, a, b = m.groups(); return html[:m.start()] + f'{head}{before}{a}-</tspan><tspan x="{x}" dy="{bpd.LINE_H}">{b}' + html[m.end():]  # noqa: E702
def mutate_drop_rows_node(html: str) -> str: rows = html.index('data-orient="lr"'); return html.replace(next(ln for ln in _lines(html, '<g class="node node-', 2) if html.index(ln) > rows) + "\n", "", 1)  # noqa: E702

MUTATIONS = (
    ("drop a node", lambda h: h.replace(_lines(h, '<g class="node node-', 2)[0] + "\n", "", 1), "count-nodes"),
    ("drop a connection", lambda h: h.replace(_lines(h, '<g class="edge"')[0] + "\n", "", 1), "count-edges"),
    ("move a box onto another", mutate_overlap, "overlap"),
    ("route a line through a box", mutate_through, "through"),
    ("push a label out of its box", lambda h: h.replace((ln := _lines(h, '<g class="node node-', 2)[0]), re.sub(r'(<tspan x=")[\d.]+', r'\g<1>400', ln), 1), "text"),
    ("drop a step from the text version", lambda h: h.replace(_lines(h, "<li data-node=")[0], "<li>(fjernet)</li>", 1), "textalt"),
    ("throw a script error", lambda h: h.replace("</body>", f'<{"scr" + "ipt"}>throw new Error("mutation")</{"scr" + "ipt"}>\n</body>', 1), "console"),
    ("add a crossing", mutate_add_crossing, "crossings"),
    ("unmark a loop back", lambda h: _swap(h, ' data-loop="1"', ""), "loops"),
    ("break ArrowRight in the tablist", lambda h: _swap(h, 'if (ev.key === "ArrowRight") j = (i + 1) % n;', 'if (ev.key === "ArrowRight") j = i;'), "tabs"),
    ("drop a step card", lambda h: h.replace(_lines(h, '<article class="card step-card')[0] + "\n", "", 1), "panels"),
    ("hide a panel without JavaScript", lambda h: _swap(h, '<section class="panel" id="panel-roller"', '<section hidden class="panel" id="panel-roller"'), "nojs"),
    ("let print hide the other panels", lambda h: _swap(h, "  .panel[hidden]{display:block}\n", ""), "print"),
    ("open the wrong step's details", lambda h: _swap(h, 'var card = doc.getElementById("step-" + id);', 'var card = doc.querySelector(".step-card");'), "detail"),
    ("send «Vis i flyten» to the wrong node", lambda h: _swap(h, 'var id = b.getAttribute("data-node"), n = nodeById(id);', 'var id = b.getAttribute("data-node"), n = nodes[0];'), "crosslink"),
    ("stop the hover highlight", lambda h: _swap(h, 's.classList.toggle("focusing", !!id);', 's.classList.toggle("focusing", false);'), "highlight"),
    ("stop the role filter", lambda h: _swap(h, 's.classList.toggle("lane-filter", lane !== "");', 's.classList.toggle("lane-filter", false);'), "filter"),
    ("stop zoom in", lambda h: _swap(h, 'zoomBy(0.25); });', 'zoomBy(0); });'), "zoom"),
    ("shrink card text to 10 px", lambda h: _swap(h, "</style>", ".facts dd{font-size:10px}\n</style>"), "type"),
    ("cap the page width again", lambda h: _swap(h, "main{max-width:none;", "main{max-width:96rem;"), "viewports"),
    ("stop fitting the drawing to its frame", lambda h: _sub(h, r"\.pd\{display:block;width:100%;height:auto;", ".pd{display:block;"), "viewports"),
    ("stop the drawing growing on a wide screen", lambda h: _sub(h, r"max-width:[\d.]+px;min-width:", f"max-width:{re.search(r'class=\"pd[^\"]*\" data-orient=\"tb\" width=\"([\\d.]+)\"', h).group(1)}px;min-width:"), "viewports"),
    ("let the drawing shrink below 12 px text", lambda h: _sub(h, r"min-width:[\d.]+px\}", "min-width:0}"), "viewports"),
    ("hide the lane names while panning", lambda h: _swap(h, "strip.hidden = !first || (rows ? first.right > f.left + 1 : first.bottom > f.top + 1);", "strip.hidden = true;"), "viewports"),
    ("let print show the lane names of a panning frame", lambda h: _swap(h, "  html.js .pan .lane-strip:not([hidden]){display:none}\n", ""), "print"),
    ("let auto never choose the rows drawing", lambda h: _swap(h, "    if (forced) return forced;\n", "    return svgs[0];\n"), "viewports"),
    ("let rows ignore the window's height", lambda h: _swap(h, "      k = Math.min(k, (window.innerHeight - top - 8) / r.h);\n", ""), "viewports"),
    ("cut a label inside a word", mutate_cut_word, "words"),
    ("drop a node from the rows drawing only", mutate_drop_rows_node, "count-nodes"),
    ("print the rows drawing", lambda h: _swap(h, "  html .pd.pd-tb{display:block}\n  html .pd.pd-lr{display:none}\n", ""), "print"),
)

def mutation_check(path: pathlib.Path, spec: bpd.Spec) -> int:
    original, baseline = path.read_text(encoding="utf-8"), verify(path, spec, ("chromium",), shots=False, quiet=True)
    if baseline.failures: print(f"✗ unmutated file fails: {baseline.failures[:3]}"); return 1  # noqa: E702
    ceiling, missed = baseline.crossings["chromium"], 0
    with tempfile.TemporaryDirectory() as tmp:
        copy = pathlib.Path(tmp) / path.name
        for name, fn, key in MUTATIONS:
            copy.write_text(mutated := fn(original), encoding="utf-8")
            keys = sorted({k for k, _ in verify(copy, spec, ("chromium",), shots=False, quiet=True, max_crossings=ceiling).failures}) if mutated != original else []
            print(f"  {'✓' if key in keys else '✗'} {name}: {'caught' if key in keys else f'MISSED ({keys})'}"); missed += key not in keys  # noqa: E702
    print(f"{'✗ FAIL' if missed else '✓ PASS'} mutation check ({len(MUTATIONS) - missed}/{len(MUTATIONS)})")
    return 1 if missed else 0

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("html", type=pathlib.Path); ap.add_argument("--spec", type=pathlib.Path, required=True); add_engines_arg(ap, default=core.ENGINES); ap.add_argument("--max-crossings", type=int, default=None); ap.add_argument("--mutation-check", action="store_true")  # noqa: E702
    args = ap.parse_args(argv)
    try: import playwright  # noqa: F401, E701
    except ImportError: print("✗ FAIL: Playwright is not installed, so nothing was opened in a browser.", file=sys.stderr); return 1  # noqa: E702
    if not args.html.is_file(): print(f"✗ FAIL: {args.html} does not exist", file=sys.stderr); return 1  # noqa: E702
    try: spec = bpd.parse_spec(args.spec.read_text(encoding="utf-8-sig"), args.spec.name)  # noqa: E701
    except (OSError, bpd.SpecError) as exc: print(f"✗ FAIL: cannot read the spec: {exc}", file=sys.stderr); return 1  # noqa: E702
    if args.mutation_check: return mutation_check(args.html, spec)  # noqa: E701
    r = verify(args.html, spec, args.engines, shots=True, max_crossings=args.max_crossings)
    if r.failures: print("".join(f"  ✗ [{k}] {m}\n" for k, m in r.failures) + f"✗ FAIL: {len(r.failures)} check(s) failed, {r.passed} passed"); return 1  # noqa: E702
    print(f"✓ PASS: {r.passed} checks, {len(spec.nodes)} nodes, {len(spec.edges)} connections, {len(args.engines)} engine(s) + no-JS.")
    return 0

if __name__ == "__main__": sys.exit(main())
