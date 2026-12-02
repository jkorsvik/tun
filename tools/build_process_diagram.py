#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""build_process_diagram.py — turn a plain-text spec into one self-contained HTML process diagram."""
from __future__ import annotations

import argparse, html, math, pathlib, re, sys
from dataclasses import dataclass, field
from typing import Callable

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import build_size, build_stamp, i18n, tun_brand, tun_core, tun_tokens  # noqa: E402
from tun_tokens import strip_css_comments  # noqa: E402

REPO, TEMPLATE = pathlib.Path(__file__).resolve().parents[1], pathlib.Path(__file__).resolve().parents[1] / "templates" / "process-diagram.html"
STRINGS, BUILT_BY, KINDS = "process-diagram", "tools/build_process_diagram.py", ("start", "step", "decision", "end")
T: dict[str, str] = {}
def use_lang(lang: str) -> None: T.clear(); T.update(i18n.load(STRINGS, lang))  # noqa: E702
use_lang(i18n.DEFAULT_LANG)

LANE_COLOURS, MAX_FIELD, MAX_LABEL, MAX_EDGE_LABEL, MAX_LANE = 6, 300, 90, 24, 40
HEADERS, REQUIRED_HEADERS = ("title", "source", "requested-by", "description", "palette"), ("title", "source", "requested-by")
STEP_FIELDS = {"beskrivelse": "description", "input": "input", "output": "output", "verktøy": "tool", "verktoy": "tool", "varighet": "duration"}
FLAG_FIELDS = {"problem": "problem", "forslag": "proposal"}
ID_RE, NODE_RE, LABEL_RE = re.compile(r"^[A-Za-z0-9_-]+$"), re.compile(r"^(start|step|decision|end)\s+([^\s:]+)\s*:\s*(.*)$"), re.compile(r"^(.*?)\s*\[([^\[\]]*)\]\s*$")
BOX_W, FONT, LABEL_FONT, LINE_H, CHAR_W, CHAR_W_BOLD, LABEL_CHAR_W = 212, 14, 14, 18, 7.9, 8.4, 8.2
HEX, NUM_R, BADGE_R, LANE_PAD, HEAD_PAD, PORT_MARGIN, PORT_MIN, SIDE_GAP = 18, 11, 11, 20, 12, 28, 22, 26
PILL_H, PILL_PAD, BASELINE, TRACK, MIN_ZONE, MARGIN, MIN_SEP, PORT_CLEAR, CORNER = 20, 7, 0.35, 12, 16, 16, 3, 8, 6
ARROW_L, ARROW_W, MIN_TEXT_PX, BOX_W_LR, PORT_MARGIN_LR, HEAD_W_LR = 10, 8, 12, 160, 26, 150
FIT_FLOOR, FIT_CEILING, CROSS_COST, BEND_COST, RIPUP_PASSES, EXTRA_TRACK_TRIES = MIN_TEXT_PX / min(FONT, LABEL_FONT), 1.5, 1000, 15, 3, 6
ROWS_FIT_W, ROWS_FIT_H, ROWS_BOX_MAX, ROWS_BOX_STEP, ROWS_BOX_READ = 3374, 1220, 280, 10, 240

class SpecError(ValueError): pass
class LayoutError(RuntimeError): pass
@dataclass
class Improvement: text: str; problem: str | None = None; proposal: str | None = None
@dataclass
class Node: id: str; kind: str; label: str; lane: int; line: int; order: int; improve: Improvement | None = None; fields: dict = field(default_factory=dict)
@dataclass
class Edge: src: str; dst: str; label: str | None; line: int; order: int
@dataclass
class Spec:
    headers: dict; lanes: list; nodes: list; edges: list; name: str = "spec"
    title = property(lambda self: self.headers["title"])
    node = lambda self, nid: next(n for n in self.nodes if n.id == nid)  # noqa: E731
@dataclass(frozen=True)
class Orient:
    name: str; box_w: float; port_margin: float; head_w: float = 0
    pill_along = lambda self, lb: PILL_H if self.name == "tb" else pill_width(lb)  # noqa: E731
    pill_across = lambda self, lb: pill_width(lb) if self.name == "tb" else PILL_H  # noqa: E731
    screen = lambda self, u, v: (v, u) if self.name == "tb" else (u, v)  # noqa: E731
    text_kind = lambda self, k: "step" if self.name == "lr" and k == "decision" else k  # noqa: E731
TB, LR = Orient("tb", BOX_W, PORT_MARGIN), Orient("lr", BOX_W_LR, PORT_MARGIN_LR, HEAD_W_LR)
@dataclass
class Box:
    id: str; kind: str; lane: int; layer: int; u: float; v: float; du: float; dv: float; lines: list; number: int; flag: int | None = None
    in_ports: dict = field(default_factory=dict); out_ports: dict = field(default_factory=dict); side_ports: dict = field(default_factory=dict)
    rect = lambda self: (self.u, self.v, self.u + self.du, self.v + self.dv)  # noqa: E731
    right_at = lambda self, u: self.v + self.dv if self.kind != "decision" else self.v + self.dv - HEX * abs(u - (self.u + self.du / 2)) / (self.du / 2)  # noqa: E731
    left_at = lambda self, u: self.v + (self.v + self.dv - self.right_at(u))  # noqa: E731
@dataclass
class Route: edge: Edge; points: list; loop: bool = False; label_rect: tuple | None = None
@dataclass
class Layout:
    width: float; height: float; boxes: dict; routes: list; lane_bands: list; lane_lines: list; head_h: float; box_h: float; order: list = field(default_factory=list); orient: Orient = TB
    layers = property(lambda self: 1 + max(b.layer for b in self.boxes.values()))
    screen_w = property(lambda self: self.orient.screen(self.height, self.width)[0])
    screen_h = property(lambda self: self.orient.screen(self.height, self.width)[1])
@dataclass
class Plan:
    spec: Spec; layer: dict; back: set; lane: dict; nlayers: int; nlanes: int; fwd_out: dict; fwd_in: dict; side: dict; lines: dict; box_h: float; lane_lines: list; head_h: float
    right_pad: dict; out_zone: dict; number: dict; flags: dict; reading: list; route_order: list; o: Orient = TB; box_dv: float = BOX_W; side_gap: float = SIDE_GAP; lane_dv: dict = field(default_factory=dict)

pieces = lambda word: re.findall(r"[^/-]+[/-]*|[/-]+", word)  # noqa: E731
longest_piece = lambda text: max((len(p) for w in text.split() for p in pieces(w)), default=0)  # noqa: E731
inset = lambda kind: HEX if kind == "decision" else (14 if kind in ("start", "end") else 10)  # noqa: E731
text_span = lambda kind, box_w=BOX_W: (inset(kind) + 2 * NUM_R + 10, box_w - inset(kind) - 8)  # noqa: E731
text_width = lambda kind, box_w=BOX_W: text_span(kind, box_w)[1] - text_span(kind, box_w)[0]  # noqa: E731
pill_width = lambda label: len(label) * LABEL_CHAR_W + 2 * PILL_PAD  # noqa: E731
box_width_for = lambda spec, o: max([o.box_w] + [longest_piece(n.label) * CHAR_W + (o.box_w - text_width(o.text_kind(n.kind), o.box_w)) + 1 for n in spec.nodes])  # noqa: E731
even_ports = lambda edges, v0, dv, margin=PORT_MARGIN: {e.order: round(v0 + margin + (dv - 2 * margin) * (i + 1) / (len(edges) + 1), 1) for i, e in enumerate(edges)}  # noqa: E731
side_ports = lambda edges, u0, du, gap=SIDE_GAP: {e.order: round(u0 + du / 2 + (i - (len(edges) - 1) / 2) * gap, 1) for i, e in enumerate(edges)}  # noqa: E731
crosses = lambda a, b: a[0] != b[0] and a[2] + 1e-6 < b[1] < a[3] - 1e-6 and b[2] + 1e-6 < a[1] < b[3] - 1e-6  # noqa: E731
path_length = lambda pts: sum(abs(u1 - u2) + abs(v1 - v2) for (u1, v1), (u2, v2) in zip(pts, pts[1:]))  # noqa: E731
rects_overlap = lambda a, b: a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]  # noqa: E731
segments = lambda pts: [("u", v1, min(u1, u2), max(u1, u2)) if abs(v1 - v2) < 1e-6 else ("v", u1, min(v1, v2), max(v1, v2)) for (u1, v1), (u2, v2) in zip(pts, pts[1:]) if (abs(v1 - v2) < 1e-6 and abs(u1 - u2) > 1e-6) or (abs(u1 - u2) < 1e-6 and abs(v1 - v2) > 1e-6)]  # noqa: E731
seg_hits_rect = lambda seg, r, pad: (r[1] - pad < seg[1] < r[3] + pad and seg[2] < r[2] + pad and seg[3] > r[0] - pad) if seg[0] == "u" else (r[0] - pad < seg[1] < r[2] + pad and seg[2] < r[3] + pad and seg[3] > r[1] - pad)  # noqa: E731
esc = lambda text: html.escape(text, quote=True).replace("{", "&#123;").replace("}", "&#125;")  # noqa: E731
fmt = lambda n: f"{n:.1f}".rstrip("0").rstrip(".")  # noqa: E731
lane_class = lambda i: f"c{i % LANE_COLOURS}"  # noqa: E731
build_timestamp = lambda: build_stamp.local()  # noqa: E731
gutter_preference = lambda ls, lt, nl: (f := [ls, ls + 1] if ls == lt else (list(range(ls + 1, lt + 1)) if lt > ls else list(range(ls, lt, -1)))) + sorted((b for b in range(nl + 1) if b not in f), key=lambda b: (min(abs(b - ls), abs(b - lt)), b))  # noqa: E731
size_css = lambda *lays: "\n".join(f".pd-{l.orient.name}{{max-width:{fmt(math.floor(l.screen_w * FIT_CEILING))}px;min-width:{fmt(math.ceil(l.screen_w * FIT_FLOOR))}px}}" for l in lays)  # noqa: E731
step_ref = lambda spec, lay, nid, lane=True: f"{lay.boxes[nid].number}. {T['q_open']}{esc(spec.node(nid).label)}{T['q_close']}" + (f" ({esc(spec.lanes[spec.node(nid).lane])})" if lane else "")  # noqa: E731
facts = lambda rows: (f'<dl class="facts">{items}</dl>' if (items := "".join(f'<div><dt>{t}</dt><dd>{d}</dd></div>' for t, d in rows if d)) else "")  # noqa: E731
show_in_flow = lambda nid: f'<p class="card-actions"><button type="button" class="show-in-flow" data-node="{esc(nid)}">{T["show"]}</button></p>'  # noqa: E731
render_chips = lambda spec: f'<button type="button" class="chip" data-lane="" aria-pressed="true">{T["all"]}</button>' + "".join(f'<button type="button" class="chip {lane_class(i)}" data-lane="{i}" aria-pressed="false"><span class="dot" aria-hidden="true"></span>{esc(lane)}</button>' for i, lane in enumerate(spec.lanes))  # noqa: E731

def parse_spec(text: str, name: str = "spec") -> Spec:
    headers, lanes, lane_lines, nodes, edges, section = {}, [], [], [], [], "header"
    for lineno, raw in enumerate(text.lstrip("\ufeff").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"): continue  # noqa: E701
        def req(ok: bool, msg: str) -> None:
            if not ok: raise SpecError(f"{name}:{lineno}: {msg}\n    {raw.rstrip()}")  # noqa: E701
        if line == "flow": req(section != "flow", "'flow' appears twice"); section = "flow"; continue  # noqa: E702
        if section == "flow":
            label, body = (m.group(2).strip(), m.group(1)) if (m := LABEL_RE.match(line)) else (None, line)
            if m: req(bool(label), "empty [label]; drop the brackets or write the answer"); req(len(label) <= MAX_EDGE_LABEL, f"a connection label is at most {MAX_EDGE_LABEL} characters")  # noqa: E702
            parts = [p.strip() for p in body.split("->")]
            req(len(parts) >= 2 and all(parts), "expected 'from -> to', optionally followed by [label]")
            req(not (label and len(parts) > 2), "a [label] belongs to a single arrow; split the chain into lines")
            base = len(edges); edges.extend(Edge(a, b, label, lineno, base + k) for k, (a, b) in enumerate(zip(parts, parts[1:])))  # noqa: E702
            continue
        word = line.split(None, 1)[0]
        if word == "lane":
            lane = line[4:].strip()
            req(bool(lane), "a lane needs a name: 'lane <who does this>'"); req(len(lane) <= MAX_LANE, f"a lane name is at most {MAX_LANE} characters")  # noqa: E702
            req(lane not in lanes, f"lane {lane!r} is declared twice; put all its steps under one 'lane' line")
            lanes.append(lane); lane_lines.append(lineno); section = "lanes"; continue  # noqa: E702
        if m := NODE_RE.match(line):
            kind, nid, label = m.group(1), m.group(2), m.group(3).strip()
            req(bool(lanes), "a step must come after a 'lane' line, so it is clear who does it"); req(bool(ID_RE.match(nid)), f"id {nid!r} may only use letters, digits, '-' and '_'")  # noqa: E702
            req(all(n.id != nid for n in nodes), f"id {nid!r} is used twice"); req(bool(label), f"{kind} {nid!r} has no label after the ':'"); req(len(label) <= MAX_LABEL, f"a label is at most {MAX_LABEL} characters; move the detail to improve:")  # noqa: E702
            nodes.append(Node(nid, kind, label, len(lanes) - 1, lineno, len(nodes))); continue  # noqa: E702
        if word.lower() in ("improve:", "improve"):
            why = line.split(":", 1)[1].strip() if ":" in line else ""
            req(bool(nodes) and section == "lanes", "'improve:' must sit under the step it is about"); req(bool(why), "'improve:' needs a reason: what goes wrong here")  # noqa: E702
            t = nodes[-1]; req(t.kind in ("step", "decision"), f"'improve:' marks a step or decision, not a {t.kind}"); req(t.improve is None, f"{t.id!r} already has an improve: line; merge them")  # noqa: E702
            t.improve = Improvement(why); continue  # noqa: E702
        key = line.split(":", 1)[0].strip().lower() if ":" in line else ""
        if key in STEP_FIELDS or key in FLAG_FIELDS:
            val = line.split(":", 1)[1].strip()
            req(bool(nodes) and section == "lanes", f"'{key}:' must sit under the step it describes"); req(bool(val), f"'{key}:' is empty; drop the line or fill it in"); req(len(val) <= MAX_FIELD, f"'{key}:' is at most {MAX_FIELD} characters")  # noqa: E702
            t = nodes[-1]
            if key in FLAG_FIELDS:
                req(t.improve is not None, f"'{key}:' explains an improvement point; put it under an 'improve:' line"); req(getattr(t.improve, FLAG_FIELDS[key]) is None, f"{t.id!r} already has '{key}:'; merge the lines")  # noqa: E702
                setattr(t.improve, FLAG_FIELDS[key], val)
            else:
                req(STEP_FIELDS[key] not in t.fields, f"{t.id!r} already has '{key}:'; merge the lines"); t.fields[STEP_FIELDS[key]] = val  # noqa: E702
            continue
        req(not (key and key not in HEADERS and section == "lanes" and word.rstrip(":").lower() not in KINDS), f"unknown field '{key}:' under a step; expected {', '.join(dict.fromkeys(STEP_FIELDS))}")
        req(not (":" in line and word.rstrip(":") in KINDS), f"expected '{word.rstrip(':')} <id>: <label>'")
        req(":" in line, "cannot read this line; expected a header, 'lane <name>', '<kind> <id>: <label>', 'improve: <why>', 'flow', or 'a -> b'")
        hk, hv = (s.strip() for s in line.split(":", 1))
        req(section == "header", "headers (title:, source:, ...) go before the first 'lane' line"); req(hk in HEADERS, f"unknown header {hk!r}; expected one of {', '.join(HEADERS)}")  # noqa: E702
        req(hk not in headers, f"header {hk!r} is given twice"); req(bool(hv), f"header {hk!r} is empty"); headers[hk] = hv  # noqa: E702
    spec = Spec(headers, lanes, nodes, edges, name); _validate(spec, lane_lines); return spec  # noqa: E702

def _validate(spec: Spec, lane_lines: list[int]) -> None:
    def req(ok: bool, where: str, msg: str) -> None:
        if not ok: raise SpecError(f"{where}: {msg}")  # noqa: E701
    nm = spec.name
    for key in REQUIRED_HEADERS: req(key in spec.headers, nm, f"missing header '{key}:' (required: {', '.join(REQUIRED_HEADERS)})")  # noqa: E701
    req(bool(spec.lanes), nm, "no 'lane' lines; a process needs at least one actor")
    for i, lane in enumerate(spec.lanes): req(any(n.lane == i for n in spec.nodes), f"{nm}:{lane_lines[i]}", f"lane {lane!r} has no steps")  # noqa: E701
    ids, seen = {n.id: n for n in spec.nodes}, set()
    for e in spec.edges:
        w = f"{nm}:{e.line}"
        req(e.src in ids, w, f"unknown id {e.src!r} in the flow"); req(e.dst in ids, w, f"unknown id {e.dst!r} in the flow")  # noqa: E702
        req(e.src != e.dst, w, f"{e.src!r} connects to itself"); req((e.src, e.dst) not in seen, w, f"{e.src} -> {e.dst} is listed twice"); seen.add((e.src, e.dst))  # noqa: E702
    outs, ins = {n.id: [e for e in spec.edges if e.src == n.id] for n in spec.nodes}, {n.id: [e for e in spec.edges if e.dst == n.id] for n in spec.nodes}
    req(any(n.kind == "start" for n in spec.nodes), nm, "no 'start'; say where the process begins"); req(any(n.kind == "end" for n in spec.nodes), nm, "no 'end'; say where the process is finished")  # noqa: E702
    for n in spec.nodes:
        w = f"{nm}:{n.line}"
        req(not (n.kind == "start" and ins[n.id]), w, f"start {n.id!r} has an incoming connection"); req(not (n.kind == "end" and outs[n.id]), w, f"end {n.id!r} has an outgoing connection")  # noqa: E702
        req(n.kind == "end" or bool(outs[n.id]), w, f"{n.id!r} leads nowhere; connect it, or make it an end"); req(n.kind == "start" or bool(ins[n.id]), w, f"nothing leads to {n.id!r}")  # noqa: E702
        if n.kind == "decision":
            lbs = [e.label for e in outs[n.id]]
            req(len(lbs) >= 2, w, f"decision {n.id!r} needs at least two outcomes"); req(all(lbs), w, f"every outcome of decision {n.id!r} needs a [label], e.g. [ja] and [nei]"); req(len(set(lbs)) == len(lbs), w, f"decision {n.id!r} has two outcomes with the same label")  # noqa: E702
    reached, stack = set(), [n.id for n in spec.nodes if n.kind == "start"]
    while stack:
        if (cur := stack.pop()) not in reached: reached.add(cur); stack.extend(e.dst for e in outs[cur])  # noqa: E702
    for n in spec.nodes: req(n.id in reached, f"{nm}:{n.line}", f"{n.id!r} cannot be reached from any start")  # noqa: E701

def wrap(text: str, width: float, char_w: float) -> list[str]:
    per_line, lines, cur = max(4, int(width // char_w)), [], ""
    for word in text.split():
        for i, piece in enumerate(pieces(word)):
            sep = "" if i else " "
            if not cur or len(cur) + len(sep) + len(piece) <= per_line: cur = (cur + sep + piece) if cur else piece  # noqa: E701
            else: lines.append(cur); cur = piece  # noqa: E702
    return [*lines, cur] if cur else lines

def rows_orient(spec: Spec) -> Orient:
    def fits(w: int):
        try: lay = layout(spec, Orient("lr", w, PORT_MARGIN_LR, HEAD_W_LR)); return lay.screen_w * FIT_FLOOR <= ROWS_FIT_W and lay.screen_h * FIT_FLOOR <= ROWS_FIT_H, lay  # noqa: E702
        except LayoutError: return None  # noqa: E701
    base = fits(int(BOX_W_LR))
    if not base or base[1].screen_w * FIT_FLOOR > ROWS_FIT_W: return Orient("lr", ROWS_BOX_READ, PORT_MARGIN_LR, HEAD_W_LR)  # noqa: E701
    w = int(min(ROWS_BOX_MAX, BOX_W_LR + ((ROWS_FIT_W / FIT_FLOOR - base[1].screen_w) / base[1].layers) // ROWS_BOX_STEP * ROWS_BOX_STEP))
    while w > BOX_W_LR:
        if (got := fits(w)) and got[0]: return Orient("lr", w, PORT_MARGIN_LR, HEAD_W_LR)  # noqa: E701
        w -= ROWS_BOX_STEP
    return Orient("lr", int(BOX_W_LR) if base[0] else ROWS_BOX_READ, PORT_MARGIN_LR, HEAD_W_LR)

def assign_layers(spec: Spec) -> tuple[dict, set]:
    order, outs = {n.id: n.order for n in spec.nodes}, {n.id: [] for n in spec.nodes}
    for e in spec.edges: outs[e.src].append(e)  # noqa: E701
    back, state = set(), {}
    for n in spec.nodes:
        if n.kind == "start" and n.id not in state:
            stack, state[n.id] = [(n.id, iter(outs[n.id]))], 1
            while stack:
                cur, it = stack[-1]
                if (nxt := next(it, None)) is None: state[cur] = 2; stack.pop()  # noqa: E702
                elif state.get(nxt.dst, 0) == 1: back.add(nxt.order)  # noqa: E701
                elif state.get(nxt.dst, 0) == 0: state[nxt.dst] = 1; stack.append((nxt.dst, iter(outs[nxt.dst])))  # noqa: E702
    fwd_in, indeg = {n.id: [] for n in spec.nodes}, {n.id: 0 for n in spec.nodes}
    for e in spec.edges:
        if e.order not in back: fwd_in[e.dst].append(e.src); indeg[e.dst] += 1  # noqa: E702
    ready, layer, taken, lane = sorted((order[k], k) for k, v in indeg.items() if v == 0), {}, set(), {n.id: n.lane for n in spec.nodes}
    while ready:
        _, cur = ready.pop(0); c = max((layer[p] + 1 for p in fwd_in[cur]), default=0)  # noqa: E702
        while (lane[cur], c) in taken: c += 1  # noqa: E701
        layer[cur] = c; taken.add((lane[cur], c))  # noqa: E702
        for e in outs[cur]:
            if e.order not in back:
                indeg[e.dst] -= 1
                if indeg[e.dst] == 0: ready.append((order[e.dst], e.dst)); ready.sort()  # noqa: E702
    return layer, back

def out_ports(node: Node, edges: list, v0: float, dv: float, o: Orient = TB) -> dict:
    m = o.port_margin
    if not any(e.label for e in edges): return even_ports(edges, v0, dv, m)  # noqa: E701
    gaps = [max(PORT_MIN, o.pill_across(e.label) + 8 if e.label else 0) for e in edges[:-1]]
    span, last_w = sum(gaps), (o.pill_across(edges[-1].label) + 4 if edges[-1].label else 0)
    start = max(min(v0 + dv / 2 - span / 2, v0 + dv + LANE_PAD - 6 - last_w - span), v0 + m)
    if start + span > v0 + dv - m + 1e-6 or start + span + last_w > v0 + dv + LANE_PAD - 6 + 1e-6:
        raise LayoutError(f"the outcome labels of {node.id!r} are too long to sit side by side under the box; shorten them (together about {int((dv - 2 * m) // LABEL_CHAR_W)} characters fit)")
    ports, v = {}, start
    for i, e in enumerate(edges):
        ports[e.order] = round(v, 1)
        if i < len(gaps): v += gaps[i]  # noqa: E701
    return ports

def aligned_ports(order: list, anchor_edge: int, anchor: float, lo: float, hi: float, clear: Callable[[float, int | None], bool]) -> dict | None:
    if not lo - 1e-6 <= anchor <= hi + 1e-6: return None  # noqa: E701
    i, ports = order.index(anchor_edge), {anchor_edge: anchor}
    for side, step in ((order[i + 1:], 1), (list(reversed(order[:i])), -1)):
        v = anchor
        for k in side:
            v += step * PORT_MIN
            while not clear(v, k): v += step * 2  # noqa: E701
            if not lo - 1e-6 <= v <= hi + 1e-6: return None  # noqa: E701
            ports[k] = round(v, 1)
    return {k: ports[k] for k in order}

def clear_in_ports(boxes: dict, edges: list, margin: float = PORT_MARGIN) -> None:
    for t in sorted(boxes.values(), key=lambda b: (b.lane, b.layer)):
        above = [b for b in boxes.values() if b.lane == t.lane and b.layer < t.layer]
        if not above or not t.in_ports: continue  # noqa: E701
        s, lo, hi = max(above, key=lambda b: b.layer), t.v + margin, t.v + t.dv - margin
        clear = lambda v, own: all(abs(v - sv) >= PORT_CLEAR or sk == own for sk, sv in s.out_ports.items())  # noqa: E731
        straight = next((e.order for e in edges if e.src == s.id and e.dst == t.id and e.order in s.out_ports and e.order in t.in_ports), None)
        if straight is not None and (placed := aligned_ports(list(t.in_ports), straight, s.out_ports[straight], lo, hi, clear)): t.in_ports = placed; continue  # noqa: E702
        for off in (step * sign for step in range(0, int(t.dv), 4) for sign in (1, -1)):
            moved = {k: round(v + off, 1) for k, v in t.in_ports.items()}
            if all(lo - 1e-6 <= v <= hi + 1e-6 and clear(v, k) for k, v in moved.items()): t.in_ports = moved; break  # noqa: E702

def count_crossings(lay: Layout) -> int:
    s = [(r.edge.order, g) for r in lay.routes for g in segments(r.points)]
    return sum(1 for i, (ea, a) in enumerate(s) for eb, b in s[i + 1:] if ea != eb and crosses(a, b))

def plan_layout(spec: Spec, o: Orient = TB) -> Plan:
    layer, back = assign_layers(spec)
    nodes, nlayers, nlanes, lane = {n.id: n for n in spec.nodes}, max(layer.values()) + 1, len(spec.lanes), {n.id: n.lane for n in spec.nodes}
    fwd_out, fwd_in, side = ({n.id: [] for n in spec.nodes} for _ in range(3))
    for e in spec.edges: (side[e.src].append(e), side[e.dst].append(e)) if e.order in back else (fwd_out[e.src].append(e), fwd_in[e.dst].append(e))
    for k in fwd_out:
        fwd_out[k].sort(key=lambda e: (lane[e.dst] - lane[e.src], layer[e.dst], e.order))
        fwd_in[k].sort(key=lambda e: (lane[e.src] - lane[e.dst], -layer[e.src], e.order))
        side[k] = sorted((e for e in side[k] if e.src == k), key=lambda e: (layer[e.dst], e.order)) + sorted((e for e in side[k] if e.dst == k), key=lambda e: (layer[e.src], e.order))
    box_w = box_width_for(spec, o); lines = {n.id: wrap(n.label, text_width(o.text_kind(n.kind), box_w), CHAR_W) for n in spec.nodes}  # noqa: E702
    most_side, text_h, lane_dv = max((len(v) for v in side.values()), default=0), max(len(v) for v in lines.values()) * LINE_H + 22, {}
    if o.name == "tb":
        side_gap, box_h, box_dv = SIDE_GAP, max(52, text_h, (most_side + 1) * SIDE_GAP), box_w
        lane_lines = [wrap(nm, box_w + 2 * LANE_PAD - 2 * HEAD_PAD, CHAR_W_BOLD) for nm in spec.lanes]; head_h = max(len(ll) for ll in lane_lines) * LINE_H + 22  # noqa: E702
    else:
        side_gap = max([SIDE_GAP] + [pill_width(e.label) + 10 for e in spec.edges if e.order in back and e.label])
        box_h = max(box_w, (most_side + 1) * side_gap); lines = {n.id: wrap(n.label, text_width(o.text_kind(n.kind), box_h), CHAR_W) for n in spec.nodes}  # noqa: E702
        need = lambda es: sum(max(PORT_MIN, o.pill_across(e.label) + 8 if e.label else 0) for e in es[:-1]) + PORT_MIN if any(e.label for e in es) else (len(es) + 1) * PORT_MIN  # noqa: E731
        lane_lines, head_h = [wrap(nm, o.head_w - 8 - 2 * HEAD_PAD, CHAR_W_BOLD) for nm in spec.lanes], o.head_w
        for ln in range(nlanes):
            mine = [n for n in spec.nodes if lane[n.id] == ln]
            lane_dv[ln] = max([52, len(lane_lines[ln]) * LINE_H + 8] + [len(lines[n.id]) * LINE_H + 22 + HEX for n in mine] + [2 * o.port_margin + need(d[n.id]) for n in mine for d in (fwd_in, fwd_out) if d[n.id]])
        box_dv = max(lane_dv.values())
    right_pad, out_zone = {ln: LANE_PAD for ln in range(nlanes)}, {k: MIN_ZONE for k in range(-1, nlayers)}
    for e in spec.edges:
        if e.label and e.order in back: right_pad[lane[e.src]] = max(right_pad[lane[e.src]], o.pill_across(e.label) + 12)  # noqa: E701
        elif e.label: out_zone[layer[e.src]] = max(out_zone[layer[e.src]], o.pill_along(e.label) + 8)  # noqa: E701
    reading = sorted(nodes, key=lambda i: (layer[i], lane[i], nodes[i].order))
    return Plan(spec, layer, back, lane, nlayers, nlanes, fwd_out, fwd_in, side, lines, box_h, lane_lines, head_h, right_pad, out_zone, {i: k + 1 for k, i in enumerate(reading)}, {i: k + 1 for k, i in enumerate(i for i in reading if nodes[i].improve)}, reading, sorted(spec.edges, key=lambda e: (e.order in back, abs(layer[e.dst] - layer[e.src]), e.order)), o, box_dv, side_gap, lane_dv)

def initial_caps(plan: Plan) -> dict:
    cap_loop = {ln: 0 for ln in range(plan.nlanes)}
    for e in plan.spec.edges:
        if e.order in plan.back: cap_loop[plan.lane[e.src]] = cap_loop[plan.lane[e.dst]] = 1  # noqa: E701
    return {"ch": {k: 1 for k in range(-1, plan.nlayers)}, "gut": {b: 0 for b in range(plan.nlanes + 1)}, "loop": cap_loop}

def needs(plan: Plan, e: Edge) -> list:
    ls, lt, ks, kt = plan.lane[e.src], plan.lane[e.dst], plan.layer[e.src], plan.layer[e.dst]
    return ([("loop", ls)] if ls == lt else [("loop", ls), ("ch", kt - 1), ("loop", lt)]) if e.order in plan.back else [("ch", ks), *([("gut", gutter_preference(ls, lt, plan.nlanes)[0]), ("ch", kt - 1)] if kt - 1 != ks else [])]

def route(plan: Plan, caps: dict) -> tuple:
    spec, layer, back, nlayers, nlanes, o, cap_ch, cap_gut, cap_loop = plan.spec, plan.layer, plan.back, plan.nlayers, plan.nlanes, plan.o, caps["ch"], caps["gut"], caps["loop"]
    dv_of = lambda ln: plan.lane_dv.get(ln, plan.box_dv)  # noqa: E731
    gut_left, box_left, loop_left, v = {}, {}, {}, MARGIN
    for b in range(nlanes + 1):
        gut_left[b] = v; v += (cap_gut[b] + 1) * TRACK  # noqa: E702
        if b < nlanes: box_left[b] = v + LANE_PAD; loop_left[b] = box_left[b] + dv_of(b) + plan.right_pad[b]; v = loop_left[b] + ((cap_loop[b] + 1) * TRACK if cap_loop[b] else 0)  # noqa: E702
    width, ch_top, row_top, u = v + MARGIN, {}, {}, MARGIN + plan.head_h
    for k in range(-1, nlayers):
        if k >= 0: row_top[k] = u; u += plan.box_h  # noqa: E702
        ch_top[k] = u; u += plan.out_zone[k] + (cap_ch[k] + 1) * TRACK + MIN_ZONE  # noqa: E702
    height = u + MARGIN
    track_u, gut_v, loop_v = lambda k, i: ch_top[k] + plan.out_zone[k] + (i + 1) * TRACK, lambda b, j: gut_left[b] + (j + 1) * TRACK, lambda ln, j: loop_left[ln] + (j + 1) * TRACK  # noqa: E731
    boxes: dict[str, Box] = {}
    for n in spec.nodes:
        bv, bu, bdv = box_left[n.lane], row_top[layer[n.id]], dv_of(plan.lane[n.id])
        b = Box(n.id, n.kind, n.lane, layer[n.id], bu, bv, plan.box_h, bdv, plan.lines[n.id], plan.number[n.id], plan.flags.get(n.id))
        b.in_ports, b.out_ports, b.side_ports = even_ports(plan.fwd_in[n.id], bv, bdv, o.port_margin), out_ports(n, plan.fwd_out[n.id], bv, bdv, o), side_ports(plan.side[n.id], bu, plan.box_h, plan.side_gap)
        boxes[n.id] = b
    clear_in_ports(boxes, spec.edges, o.port_margin)
    occupied, labels = {(b.lane, b.layer) for b in boxes.values()}, {}
    for e in spec.edges:
        if e.label:
            s = boxes[e.src]; pu, pv = (s.side_ports[e.order], s.right_at(s.side_ports[e.order])) if e.order in back else (s.u + s.du, s.out_ports[e.order])  # noqa: E702
            labels[e.order] = (pu + 3, pv + 4, pu + 3 + o.pill_along(e.label), pv + 4 + o.pill_across(e.label))
    box_pad3 = [(b.id, b.u - 3, b.v - 3, b.u + b.du + 3, b.v + b.dv + 3) for b in boxes.values()]
    lbl_pad1 = [(order, r[0] - 1, r[1] - 1, r[2] + 1, r[3] + 1) for order, r in labels.items()]
    placed_u, placed_v = {}, {}
    def put_placed(eid: int, pts: list) -> None:
        sgs = segments(pts); placed_u[eid] = [(fx, lo, hi) for ori, fx, lo, hi in sgs if ori == "u"]; placed_v[eid] = [(fx, lo, hi) for ori, fx, lo, hi in sgs if ori == "v"]  # noqa: E702
    def seg_ok(ori: str, fx: float, lo: float, hi: float, s1: str, s2: str, ou: list, ov: list, lbls: list) -> bool:
        if ori == "u": return all(not (bid != s1 and bid != s2 and bv1 < fx < bv2 and lo < bu2 and hi > bu1) for bid, bu1, bv1, bu2, bv2 in box_pad3) and all(not (abs(ofx - fx) < MIN_SEP and olo < hi + MIN_SEP and ohi > lo - MIN_SEP) for ofx, olo, ohi in ou) and all(not (lv1 < fx < lv2 and lo < lu2 and hi > lu1) for lu1, lv1, lu2, lv2 in lbls)  # noqa: E701
        return all(not (bid != s1 and bid != s2 and bu1 < fx < bu2 and lo < bv2 and hi > bv1) for bid, bu1, bv1, bu2, bv2 in box_pad3) and all(not (abs(ofx - fx) < MIN_SEP and olo < hi + MIN_SEP and ohi > lo - MIN_SEP) for ofx, olo, ohi in ov) and all(not (lu1 < fx < lu2 and lo < lv2 and hi > lv1) for lu1, lv1, lu2, lv2 in lbls)
    def valid_candidates(e: Edge, ou: list, ov: list, lbls: list):
        s, t = boxes[e.src], boxes[e.dst]; ks, kt, src_id, dst_id = s.layer, t.layer, e.src, e.dst  # noqa: E702
        def path_ok(p):
            sgs = segments(p)
            return sgs if all(seg_ok(ori, fx, lo, hi, src_id if idx == 0 else "", dst_id if idx == len(sgs) - 1 else "", ou, ov, lbls) for idx, (ori, fx, lo, hi) in enumerate(sgs)) else None
        if e.order in back:
            us, ut = s.side_ports[e.order], t.side_ports[e.order]; vs, vt = s.right_at(us), t.right_at(ut)  # noqa: E702
            raw = ([[(us, vs), (us, loop_v(s.lane, j)), (ut, loop_v(s.lane, j)), (ut, vt)] for j in range(cap_loop[s.lane])] if s.lane == t.lane else
                   ([[(us, vs), (us, loop_v(s.lane, j)), (ut, loop_v(s.lane, j)), (ut, t.left_at(ut))] for j in range(cap_loop[s.lane])] if t.lane == s.lane + 1 else [])
                   + [[(us, vs), (us, loop_v(s.lane, j)), (track_u(kt - 1, i), loop_v(s.lane, j)), (track_u(kt - 1, i), loop_v(t.lane, j2)), (ut, loop_v(t.lane, j2)), (ut, vt)] for j in range(cap_loop[s.lane]) for i in range(cap_ch[kt - 1]) for j2 in range(cap_loop[t.lane])])
            for p in raw:
                if (sgs := path_ok(p)) is not None: yield p, sgs  # noqa: E701
            return
        us, vs, ut, vt = s.u + s.du, s.out_ports[e.order], t.u, t.in_ports[e.order]
        direct = kt > ks and all((t.lane, k) not in occupied for k in range(ks + 1, kt))
        if direct and abs(vs - vt) < 1e-6:
            if seg_ok("u", vs, min(us, ut), max(us, ut), src_id, dst_id, ou, ov, lbls): yield [(us, vs), (ut, vt)], segments([(us, vs), (ut, vt)])  # noqa: E701
        elif direct:
            for i in range(cap_ch[ks]):
                if (sgs := path_ok(p := [(us, vs), (track_u(ks, i), vs), (track_u(ks, i), vt), (ut, vt)])) is not None: yield p, sgs  # noqa: E701
        if kt - 1 != ks:
            vi = [u0 for i in range(cap_ch[ks]) if seg_ok("u", vs, min(us, u0 := track_u(ks, i)), max(us, u0), src_id, "", ou, ov, lbls)]
            vk = [u1 for k in range(cap_ch[kt - 1]) if seg_ok("u", vt, min(u1 := track_u(kt - 1, k), ut), max(u1, ut), dst_id, "", ou, ov, lbls)]
            if not vi or not vk: return  # noqa: E701
            for b in gutter_preference(s.lane, t.lane, nlanes):
                for j in range(cap_gut[b]):
                    gv = gut_v(b, j)
                    ibj = [u0 for u0 in vi if seg_ok("v", u0, min(vs, gv), max(vs, gv), "", "", ou, ov, lbls)]
                    for u0 in ibj:
                        for u1 in ([u1 for u1 in vk if seg_ok("v", u1, min(gv, vt), max(gv, vt), "", "", ou, ov, lbls)] if ibj else ()):
                            if seg_ok("u", gv, min(u0, u1), max(u0, u1), "", "", ou, ov, lbls):
                                yield [(us, vs), (u0, vs), (u0, gv), (u1, gv), (u1, vt), (ut, vt)], [("u", vs, min(us, u0), max(us, u0)), ("v", u0, min(vs, gv), max(vs, gv)), ("u", gv, min(u0, u1), max(u0, u1)), ("v", u1, min(gv, vt), max(gv, vt)), ("u", vt, min(u1, ut), max(u1, ut))]
    def best(e: Edge) -> tuple | None:
        best_c, best_p, eid = float("inf"), None, e.order
        ou, ov, lbls = [s for k, v in placed_u.items() if k != eid for s in v], [s for k, v in placed_v.items() if k != eid for s in v], [(u1, v1, u2, v2) for k, u1, v1, u2, v2 in lbl_pad1 if k != eid]
        for p, sgs in valid_candidates(e, ou, ov, lbls):
            base_c = path_length(p) + (len(sgs) - 1) * BEND_COST
            if base_c >= best_c: continue  # noqa: E701
            nc = 0
            for ori, fx, lo, hi in sgs:
                for ofx, olo, ohi in (ov if ori == "u" else ou):
                    if lo + 1e-6 < ofx < hi - 1e-6 and olo + 1e-6 < fx < ohi - 1e-6: nc += 1  # noqa: E701
                if nc * CROSS_COST + base_c >= best_c: break  # noqa: E701
            if (c := nc * CROSS_COST + base_c) < best_c: best_c, best_p = c, p  # noqa: E701
        return (best_c, best_p) if best_p is not None else None
    chosen: dict[int, list] = {}
    for e in plan.route_order:
        if (found := best(e)) is None: return None, needs(plan, e)  # noqa: E701
        chosen[e.order] = found[1]; put_placed(e.order, found[1])  # noqa: E702
    for _ in range(RIPUP_PASSES):
        improved = False
        for e in plan.route_order:
            pts, sgs = chosen[e.order], segments(chosen[e.order])
            ou, ov = [s for k, v in placed_u.items() if k != e.order for s in v], [s for k, v in placed_v.items() if k != e.order for s in v]
            cur = sum(1 for ori, fx, lo, hi in sgs for ofx, olo, ohi in (ov if ori == "u" else ou) if lo + 1e-6 < ofx < hi - 1e-6 and olo + 1e-6 < fx < ohi - 1e-6) * CROSS_COST + path_length(pts) + (len(sgs) - 1) * BEND_COST
            del placed_u[e.order], placed_v[e.order]
            if (found := best(e)) is not None and found[0] < cur - 1e-6: chosen[e.order], improved = found[1], True  # noqa: E701
            put_placed(e.order, chosen[e.order])
        if not improved: break  # noqa: E701
    return Layout(width, height, boxes, [Route(e, chosen[e.order], e.order in back, labels.get(e.order)) for e in spec.edges], [(gut_left[ln], gut_left[ln + 1] if ln + 1 < nlanes else width - MARGIN) for ln in range(nlanes)], plan.lane_lines, plan.head_h, plan.box_h, plan.reading, o), None

def layout(spec: Spec, o: Orient = TB) -> Layout:
    plan = plan_layout(spec, o); caps, lay = initial_caps(plan), None  # noqa: E702
    for _ in range(400):
        lay, failed = route(plan, caps)
        if lay is not None: break  # noqa: E701
        kind, key = min(failed, key=lambda r: caps[r[0]][r[1]]); caps[kind][key] += 1  # noqa: E702
        if caps[kind][key] > len(spec.edges) + 2: break  # noqa: E701
    if lay is None: raise LayoutError(f"{spec.name}: could not route every connection without lines running into each other.")  # noqa: E701
    for _ in range(EXTRA_TRACK_TRIES):
        if (cur := count_crossings(lay)) == 0: break  # noqa: E701
        crossing = {r.edge.order for r in lay.routes for o2 in lay.routes if o2 is not r and any(crosses(a, b) for a in segments(r.points) for b in segments(o2.points))}
        for kind, key in sorted({p for e in spec.edges if e.order in crossing for p in needs(plan, e)}):
            caps[kind][key] += 1; trial, _ = route(plan, caps)  # noqa: E702
            if trial is not None and count_crossings(trial) < cur: lay = trial; break  # noqa: E702
            caps[kind][key] -= 1
        else: break  # noqa: E701
    return lay

def check_layout(lay: Layout) -> list[str]:
    problems, boxes, o, m, by_route = [], list(lay.boxes.values()), lay.orient, lay.orient.port_margin, []
    add = lambda bad, msg: problems.append(msg) if bad else None  # noqa: E731
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]: add(rects_overlap(a.rect(), b.rect()), f"boxes overlap: {a.id} and {b.id}")  # noqa: E701
        add(len(a.lines) * LINE_H + 2 > o.screen(a.du, a.dv)[1], f"label of {a.id} is taller than its box")
        for ln in a.lines: add(len(ln) * CHAR_W > text_width(o.text_kind(a.kind), o.screen(a.du, a.dv)[0]) + 1e-6, f"a label line of {a.id} is wider than its box: {ln!r}")  # noqa: E701
    for r in lay.routes:
        e, pts, name = r.edge, r.points, f"{r.edge.src}->{r.edge.dst}"
        if len(pts) < 2: problems.append(f"{name}: fewer than two points"); continue  # noqa: E702
        for (u1, v1), (u2, v2) in zip(pts, pts[1:]):
            add(abs(u1 - u2) > 1e-6 and abs(v1 - v2) > 1e-6, f"{name}: a diagonal segment"); add(abs(u1 - u2) <= 1e-6 and abs(v1 - v2) <= 1e-6, f"{name}: a zero-length segment (a point repeated)")  # noqa: E702
        for (u1, v1), (u2, v2), (u3, v3) in zip(pts, pts[1:], pts[2:]):
            add((abs(u1 - u2) <= 1e-6 and abs(u2 - u3) <= 1e-6) or (abs(v1 - v2) <= 1e-6 and abs(v2 - v3) <= 1e-6), f"{name}: a bend that does not turn at ({fmt(u2)}, {fmt(v2)})")
        add(any(not (0 <= u <= lay.height and 0 <= v <= lay.width) for u, v in pts), f"{name}: leaves the drawing")
        s, t, (su, sv), (tu, tv) = lay.boxes[e.src], lay.boxes[e.dst], pts[0], pts[-1]
        if r.loop:
            add(not (s.u < su < s.u + s.du and abs(sv - s.right_at(su)) <= 1 and pts[1][1] > sv), f"{name}: does not leave from the right side of {e.src}")
            add(not (t.u < tu < t.u + t.du and ((abs(tv - t.right_at(tu)) <= 1 and pts[-2][1] > tv) or (abs(tv - t.left_at(tu)) <= 1 and pts[-2][1] < tv))), f"{name}: does not arrive at a side of {e.dst}")
        else:
            add(abs(su - (s.u + s.du)) > 1 or not s.v + m - 1 <= sv <= s.v + s.dv - m + 1, f"{name}: does not leave from the bottom of {e.src}")
            add(abs(tu - t.u) > 1 or not t.v + m - 1 <= tv <= t.v + t.dv - m + 1, f"{name}: does not arrive at the top of {e.dst}")
        segs = segments(pts)
        for idx, seg in enumerate(segs):
            for b in boxes: add(not ((idx == 0 and b.id == e.src) or (idx == len(segs) - 1 and b.id == e.dst)) and seg_hits_rect(seg, b.rect(), 0), f"{name}: runs through the box of {b.id}")  # noqa: E701
        add(bool(segs) and segs[-1][3] - segs[-1][2] < MIN_ZONE - 1e-6, f"{name}: the last stretch is too short for its arrowhead"); by_route.append((r, segs))  # noqa: E702
    for i, (ra, sa) in enumerate(by_route):
        for rb, sb in by_route[i + 1:]: add(any(a[0] == b[0] and abs(a[1] - b[1]) < MIN_SEP and a[2] < b[3] and b[2] < a[3] for a in sa for b in sb), f"{ra.edge.src}->{ra.edge.dst} and {rb.edge.src}->{rb.edge.dst} run along each other")  # noqa: E701
    labelled = [r for r in lay.routes if r.label_rect]
    for i, r in enumerate(labelled):
        for b in boxes: add(rects_overlap(r.label_rect, b.rect()), f"label [{r.edge.label}] covers the box of {b.id}")  # noqa: E701
        for o2 in labelled[i + 1:]: add(rects_overlap(r.label_rect, o2.label_rect), f"labels [{r.edge.label}] and [{o2.edge.label}] overlap")  # noqa: E701
        for o2, segs in by_route: add(o2 is not r and any(seg_hits_rect(seg, r.label_rect, 0) for seg in segs), f"label [{r.edge.label}] is crossed by {o2.edge.src}->{o2.edge.dst}")  # noqa: E701
    return problems

def corners(pts: list) -> list:
    out = [pts[0]]
    for p in pts[1:]:
        if abs(p[0] - out[-1][0]) <= 1e-6 and abs(p[1] - out[-1][1]) <= 1e-6: continue  # noqa: E701
        if len(out) >= 2 and ((abs(out[-2][0] - out[-1][0]) <= 1e-6 and abs(out[-1][0] - p[0]) <= 1e-6) or (abs(out[-2][1] - out[-1][1]) <= 1e-6 and abs(out[-1][1] - p[1]) <= 1e-6)): out[-1] = p; continue  # noqa: E702
        out.append(p)
    return out

def rounded_path(pts: list) -> str:
    pts = corners(pts); d = [f"M{fmt(pts[0][0])} {fmt(pts[0][1])}"]  # noqa: E702
    for (ax, ay), (cx, cy), (bx, by) in zip(pts, pts[1:], pts[2:]):
        la, lb = abs(cx - ax) + abs(cy - ay), abs(bx - cx) + abs(by - cy); r = min(CORNER, la / 2, lb / 2)  # noqa: E702
        d.append(f"L{fmt(cx + (ax - cx) * r / la)} {fmt(cy + (ay - cy) * r / la)} Q{fmt(cx)} {fmt(cy)} {fmt(cx + (bx - cx) * r / lb)} {fmt(cy + (by - cy) * r / lb)}")
    return " ".join((*d, f"L{fmt(pts[-1][0])} {fmt(pts[-1][1])}"))

def arrowhead(pts: list) -> str:
    (ax, ay), (bx, by) = corners(pts)[-2:]; ln = abs(bx - ax) + abs(by - ay); dx, dy = (bx - ax) / ln, (by - ay) / ln  # noqa: E702
    cx, cy, px, py = bx - dx * ARROW_L, by - dy * ARROW_L, -dy * ARROW_W / 2, dx * ARROW_W / 2
    return f"M{fmt(bx)} {fmt(by)} L{fmt(cx + px)} {fmt(cy + py)} L{fmt(cx - px)} {fmt(cy - py)} Z"

def render_svg(spec: Spec, lay: Layout) -> str:
    o, tb, pid, sw, sh = lay.orient, lay.orient.name == "tb", ("pd" if lay.orient.name == "tb" else "pd-lr"), lay.screen_w, lay.screen_h
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" class="pd pd-{o.name}{" on" if tb else ""}" data-orient="{o.name}" width="{fmt(sw)}" height="{fmt(sh)}" viewBox="0 0 {fmt(sw)} {fmt(sh)}" role="img" aria-labelledby="{pid}-title {pid}-desc" font-size="{FONT}">',
           f'<title id="{pid}-title">{esc(spec.title)}</title>', f'<desc id="{pid}-desc">{i18n.fill(T["svg_desc"], steps=i18n.plural(T, "n_steps", len(spec.nodes)), lanes=i18n.plural(T, "n_lanes", len(spec.lanes)))}</desc>',
           f'<defs><filter id="{pid}-shadow" x="-10%" y="-20%" width="120%" height="150%"><feDropShadow dx="0" dy="2" stdDeviation="2.2" flood-opacity="0.22"/></filter></defs>', '<g class="lanes">']
    body_top, body_h, ra = MARGIN + lay.head_h, lay.height - 2 * MARGIN - lay.head_h, lambda r: f'x="{fmt(r[0])}" y="{fmt(r[1])}" width="{fmt(r[2])}" height="{fmt(r[3])}"'
    for i, (_, (x1, x2)) in enumerate(zip(spec.lanes, lay.lane_bands)):
        ll, hh = lay.lane_lines[i], lay.head_h - 8
        cx, ty = ((x1 + x2) / 2, MARGIN + 4 + (hh - 4 - len(ll) * LINE_H) / 2 + 13.5) if tb else (MARGIN + 4 + (hh - 4) / 2, (x1 + x2) / 2 - len(ll) * LINE_H / 2 + 13.5)
        band, head, stripe = ((x1, body_top, x2 - x1, body_h), (x1 + 2, MARGIN, x2 - x1 - 4, hh), (x1 + 2, MARGIN, x2 - x1 - 4, 4)) if tb else ((body_top, x1, body_h, x2 - x1), (MARGIN, x1 + 2, hh, x2 - x1 - 4), (MARGIN, x1 + 2, 4, x2 - x1 - 4))
        out.append(f'<g class="lane {lane_class(i)}" data-lane="{i}"><rect class="lane-band" {ra(band)}/><rect class="lane-head" {ra(head)} rx="8"/><rect class="lane-stripe" {ra(stripe)} rx="2"/><text class="lane-name" x="{fmt(cx)}" y="{fmt(ty)}" text-anchor="middle" font-weight="700">{"".join(f"<tspan x=\"{fmt(cx)}\" dy=\"{0 if j == 0 else LINE_H}\">{esc(t)}</tspan>" for j, t in enumerate(ll))}</text></g>')
    out.extend(('</g>', '<g class="edges">'))
    for r in lay.routes:
        pts, label = [o.screen(u, v) for u, v in r.points], ""
        if r.edge.label:
            (x1, y1), (x2, y2) = o.screen(*r.label_rect[:2]), o.screen(*r.label_rect[2:])
            label = f'<g class="edge-label"><rect class="pill" x="{fmt(x1)}" y="{fmt(y1)}" width="{fmt(x2 - x1)}" height="{fmt(y2 - y1)}" rx="{fmt(PILL_H / 2)}"/><text x="{fmt((x1 + x2) / 2)}" y="{fmt(y1 + PILL_H / 2 + BASELINE * LABEL_FONT)}" text-anchor="middle" font-size="{LABEL_FONT}">{esc(r.edge.label)}</text></g>'
        out.append(f'<g class="edge" data-from="{esc(r.edge.src)}" data-to="{esc(r.edge.dst)}"{" data-loop=\"1\"" if r.loop else ""}><path class="edge-line" d="{rounded_path(pts)}"/><path class="edge-arrow" d="{arrowhead(pts)}"/>{label}</g>')
    out.extend(('</g>', '<g class="nodes">'))
    for nid in lay.order:
        n, b = spec.node(nid), lay.boxes[nid]; bx0, by0, (w, h) = *o.screen(b.u, b.v), o.screen(b.du, b.dv)  # noqa: E702
        shape = (f'<polygon class="node-shape" points="{f"{HEX},0 {fmt(w - HEX)},0 {fmt(w)},{fmt(h / 2)} {fmt(w - HEX)},{fmt(h)} {HEX},{fmt(h)} 0,{fmt(h / 2)}" if tb else f"0,{HEX} {fmt(w / 2)},0 {fmt(w)},{HEX} {fmt(w)},{fmt(h - HEX)} {fmt(w / 2)},{fmt(h)} 0,{fmt(h - HEX)}"}" filter="url(#{pid}-shadow)"/>'
                 if b.kind == "decision" else f'<rect class="node-shape" width="{fmt(w)}" height="{fmt(h)}" rx="{fmt(min(h / 2, 24) if b.kind in ("start", "end") else 6)}" filter="url(#{pid}-shadow)"/>')
        left, right = text_span(o.text_kind(b.kind), w); tx, first, last, nx = (left + right) / 2, (h - len(b.lines) * LINE_H) / 2 + 13.5, len(b.lines) - 1, inset(o.text_kind(b.kind)) + NUM_R + 2  # noqa: E702
        tspans = "".join(f'<tspan x="{fmt(tx)}" dy="{0 if j == 0 else LINE_H}">{esc(t)}{" " if j < last else ""}</tspan>' for j, t in enumerate(b.lines))
        number = f'<g class="step-no"><circle cx="{fmt(nx)}" cy="{fmt(h / 2)}" r="{NUM_R}"/><text x="{fmt(nx)}" y="{fmt(h / 2 + BASELINE * LABEL_FONT)}" text-anchor="middle" font-size="{LABEL_FONT}" font-weight="700">{b.number} </text></g>'
        tip = f"{b.number}. {n.label}" + (f" ({T['flag']} {b.flag}: {n.improve.text})" if n.improve else "")
        bx, by = (w - HEX if b.kind == "decision" and tb else w), (HEX if b.kind == "decision" and not tb else 0)
        badge = f'<g class="flag-badge" data-node="{esc(nid)}" data-lane="{b.lane}" aria-hidden="true" transform="translate({fmt(bx0)} {fmt(by0)})"><circle cx="{fmt(bx)}" cy="{fmt(by)}" r="{BADGE_R}"/><text x="{fmt(bx)}" y="{fmt(by + BASELINE * LABEL_FONT)}" text-anchor="middle" font-size="{LABEL_FONT}" font-weight="700">{b.flag}</text></g>' if b.flag else ""
        out.append(f'<g class="node node-{b.kind} {lane_class(b.lane)}{" flagged" if b.flag else ""}" data-node="{esc(nid)}" data-lane="{b.lane}" transform="translate({fmt(bx0)} {fmt(by0)})"><title>{esc(tip)}</title>{shape}{number}<text class="node-label" x="{fmt(tx)}" y="{fmt(first)}" text-anchor="middle">{tspans}</text></g>{badge}')
    return "\n".join((*out, "</g>", "</svg>"))

def render_text_alternative(spec: Spec, lay: Layout) -> str:
    nodes, target, parts = {n.id: n for n in spec.nodes}, lambda e: f"{T['q_open']}{esc(spec.node(e.dst).label)}{T['q_close']} ({esc(spec.lanes[spec.node(e.dst).lane])})", []
    for li, lane in enumerate(spec.lanes):
        parts.append(f'<h3>{esc(lane)}</h3>\n<ol class="lane-steps">')
        for nid in (i for i in lay.order if nodes[i].lane == li):
            n, outs, b = nodes[nid], [e for e in spec.edges if e.src == nid], lay.boxes[nid]
            body = f'<strong>{T[n.kind]} {b.number}:</strong> {esc(n.label)}{"" if n.label.rstrip()[-1:] in ".?!:" else "."}'
            if n.kind == "decision": body += '\n  <ul class="branches">' + "".join(f'<li data-from="{esc(e.src)}" data-to="{esc(e.dst)}">{T["if"]} {T["q_open"]}{esc(e.label)}{T["q_close"]}: {T["next"].lower()} {target(e)}.</li>' for e in outs) + '</ul>'  # noqa: E701
            elif outs: body += f' {T["next"]} ' + f' {T["and"]} '.join(f'<span data-from="{esc(e.src)}" data-to="{esc(e.dst)}">{target(e)}{f" [{esc(e.label)}]" if e.label else ""}</span>' for e in outs) + '.'  # noqa: E701
            if n.improve: body += f'\n  <p class="flag-note">{T["flag"]} {b.flag}: {esc(n.improve.text)}</p>'  # noqa: E701
            parts.append(f'<li data-node="{esc(nid)}">{body}</li>')
        parts.append('</ol>')
    return "\n".join(parts)

def render_steps(spec: Spec, lay: Layout) -> str:
    cards = []
    for nid in lay.order:
        n, b = spec.node(nid), lay.boxes[nid]
        nexts = "<br>".join(step_ref(spec, lay, e.dst) + (f' [{esc(e.label)}]' if e.label else "") for e in spec.edges if e.src == nid)
        prevs = "<br>".join(step_ref(spec, lay, e.src) + (f' [{esc(e.label)}]' if e.label else "") for e in spec.edges if e.dst == nid)
        rows = [(T["role"], esc(spec.lanes[n.lane])), *((T[k], esc(n.fields[k])) for k in ("description", "input", "output", "tool", "duration") if k in n.fields), (T["from"], prevs), (T["to"], nexts)]
        flag = f'<div class="card-flag"><p><span class="badge">{b.flag}</span> <strong>{T["flag"]} {b.flag}:</strong> {esc(n.improve.text)}</p>{"".join(f"<p><strong>{T[k]}:</strong> {esc(getattr(n.improve, k))}</p>" for k in ("problem", "proposal") if getattr(n.improve, k))}</div>' if n.improve else ""
        cards.append(f'<article class="card step-card {lane_class(n.lane)}" id="step-{esc(nid)}" data-node="{esc(nid)}"><header class="card-head"><span class="num">{b.number}</span><h3>{esc(n.label)}</h3></header><p class="card-kind">{T[n.kind]}</p>{facts(rows)}{flag}{show_in_flow(nid)}</article>')
    return '<div class="cards">\n' + "\n".join(cards) + '\n</div>'

def render_roles(spec: Spec, lay: Layout) -> str:
    nodes, handoffs = {n.id: n for n in spec.nodes}, lambda es: f'<p class="none">{T["none"]}</p>' if not es else "<ul>" + "".join(f'<li data-from="{esc(e.src)}" data-to="{esc(e.dst)}">{step_ref(spec, lay, e.src)} → {step_ref(spec, lay, e.dst)}{f" [{esc(e.label)}]" if e.label else ""}</li>' for e in es) + "</ul>"
    cards = []
    for li, lane in enumerate(spec.lanes):
        mine = [i for i in lay.order if nodes[i].lane == li]
        hi, ho = [e for e in spec.edges if nodes[e.dst].lane == li and nodes[e.src].lane != li], [e for e in spec.edges if nodes[e.src].lane == li and nodes[e.dst].lane != li]
        cards.append(f'<section class="card role-card {lane_class(li)}" data-lane="{li}"><header class="card-head"><span class="dot" aria-hidden="true"></span><h3>{esc(lane)}</h3></header><p class="card-kind">{i18n.plural(T, "n_steps", len(mine))} · {i18n.fill(T["role_in"], n=len(hi))} · {i18n.fill(T["role_out"], n=len(ho))}</p><h4>{T["steps"]}</h4><ul class="role-steps">{"".join(f"<li data-step=\"{esc(i)}\">{step_ref(spec, lay, i, lane=False)}</li>" for i in mine)}</ul><h4>{T["handins"]}</h4>{handoffs(hi)}<h4>{T["handouts"]}</h4>{handoffs(ho)}</section>')
    return '<div class="cards">\n' + "\n".join(cards) + '\n</div>'

def render_flags(spec: Spec, lay: Layout) -> str:
    if not (flagged := [i for i in lay.order if lay.boxes[i].flag]): return f'<p class="none">{T["noflags"]}</p>'  # noqa: E701
    return '<ol class="cards flag-list">\n' + "\n".join(f'<li class="card flag-card" data-flag="{lay.boxes[i].flag}" data-node="{esc(i)}"><header class="card-head"><span class="badge">{lay.boxes[i].flag}</span><h3>{esc(spec.node(i).improve.text)}</h3></header>{facts([(T["step"], step_ref(spec, lay, i)), *((T[k], esc(getattr(spec.node(i).improve, k))) for k in ("problem", "proposal") if getattr(spec.node(i).improve, k))])}{show_in_flow(i)}</li>' for i in flagged) + '\n</ol>'

def render_html(spec: Spec, lay: Layout, spec_name: str, lang: str = i18n.DEFAULT_LANG, lr: Layout | None = None, *, favicon=None, no_tun_hint=False) -> str:
    use_lang(lang); token_css, token_source = tun_tokens.load_token_css(palette=spec.headers.get("palette"), auto_dark=True)  # noqa: E702
    n_flags, desc = sum(1 for b in lay.boxes.values() if b.flag), spec.headers.get("description", "")
    meta = f"{i18n.plural(T, 'n_steps', len(spec.nodes))} · {i18n.plural(T, 'n_lanes', len(spec.lanes))}" + (f" · {i18n.plural(T, 'n_flags', n_flags)}" if n_flags else "")
    subs = {"ARTIFACT_TITLE": esc(spec.title), "TITLE": esc(spec.title), "DESCRIPTION": f'<p class="lede">{esc(desc)}</p>' if desc else "", "META": esc(meta), "SOURCE_DESCRIPTION": esc(spec.headers["source"]), "BUILD_TIMESTAMP": esc(build_timestamp()), "REQUESTED_BY": esc(spec.headers["requested-by"]), "BUILT_BY": BUILT_BY, "SPEC_NAME": esc(spec_name), "COUNTS": f"{len(spec.nodes)} steps, {len(spec.edges)} connections, {len(spec.lanes)} lanes, {n_flags} flagged", "PALETTE": esc(tun_tokens.provenance_label(token_source)), "TOKEN_CSS": strip_css_comments(token_css), "SVG": render_svg(spec, lay) + ("\n" + render_svg(spec, lr) if lr else ""), "PD_SIZES": size_css(*([lay, lr] if lr else [lay])), "CHIPS": render_chips(spec), "STEPS": render_steps(spec, lay), "ROLES": render_roles(spec, lay), "FLAGS": render_flags(spec, lay), "TEXT_ALTERNATIVE": render_text_alternative(spec, lay)}
    return tun_core.fill_template(i18n.apply(tun_brand.apply(TEMPLATE.read_text(encoding="utf-8"), favicon=favicon, no_hint=no_tun_hint, palette=spec.headers.get("palette")), T), subs, check_unused=True)

def build(spec_path: pathlib.Path, lang: str = i18n.DEFAULT_LANG, notes: list | None = None, *, favicon=None, no_tun_hint=False) -> tuple[Spec, Layout, str]:
    spec = parse_spec(spec_path.read_text(encoding="utf-8-sig"), spec_path.name); lay = layout(spec)  # noqa: E702
    if problems := check_layout(lay): raise LayoutError(f"{spec_path.name}: the layout breaks its own rules:\n  " + "\n  ".join(problems))  # noqa: E701
    try:
        lr = layout(spec, rows_orient(spec))
        if bad := check_layout(lr): raise LayoutError("; ".join(bad[:3]))  # noqa: E701
    except LayoutError as exc:
        lr = None
        if notes is not None: notes.append(f"rows drawing left out: {exc}")  # noqa: E701
    return spec, lay, render_html(spec, lay, spec_path.name, lang, lr=lr, favicon=favicon, no_tun_hint=no_tun_hint)

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("spec", type=pathlib.Path); ap.add_argument("--out", type=pathlib.Path); ap.add_argument("--check", action="store_true"); i18n.add_lang_argument(ap); tun_brand.add_arguments(ap)  # noqa: E702
    args = ap.parse_args(argv)
    if not args.check and not args.out: ap.error("give --out <file.html>, or --check to only validate the spec")  # noqa: E701
    try: notes: list[str] = []; spec, lay, page = build(args.spec, args.lang, notes, favicon=args.favicon, no_tun_hint=args.no_tun_hint)  # noqa: E702
    except (SpecError, LayoutError, ValueError) as exc: print(f"error: {exc}", file=sys.stderr); return 2  # noqa: E702
    crossings = count_crossings(lay)
    summary = f"{len(spec.nodes)} steps, {len(spec.edges)} connections, {len(spec.lanes)} lanes, {lay.layers} layers, {crossings} crossing{'' if crossings == 1 else 's'}, {fmt(lay.width)}x{fmt(lay.height)} px"
    for note in notes: print(f"note: {note}")  # noqa: E701
    if args.check: print(f"ok {args.spec}: {summary}"); return 0  # noqa: E702
    args.out.parent.mkdir(parents=True, exist_ok=True); args.out.write_text(page, encoding="utf-8")  # noqa: E702
    print(f"built {args.out}  ({args.out.stat().st_size / 1024:.1f} KB; {summary})"); build_size.enforce(args.out)  # noqa: E702
    print(f"  next: uv run --extra verify python tools/verify_process_diagram.py {args.out} --spec {args.spec}")
    return 0

if __name__ == "__main__": sys.exit(main())
