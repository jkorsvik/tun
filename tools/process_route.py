#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Grid layout, orthogonal connector router, and geometry checker for process diagrams."""
from __future__ import annotations

import math
import pathlib
import re
import sys
from dataclasses import dataclass, field
from typing import Callable

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from process_parse import (  # noqa: E402, F401
    ARROW_L, ARROW_W, BADGE_R, BASELINE, BEND_COST, BOX_W, BOX_W_LR, CHAR_W,
    CHAR_W_BOLD, CORNER, CROSS_COST, EXTRA_TRACK_TRIES, FIT_CEILING, FIT_FLOOR,
    FONT, HEAD_PAD, HEAD_W_LR, HEX, LABEL_CHAR_W, LABEL_FONT, LANE_PAD, LINE_H,
    MARGIN, MIN_SEP, MIN_TEXT_PX, MIN_ZONE, NUM_R, PILL_H, PILL_PAD, PORT_CLEAR,
    PORT_MARGIN, PORT_MARGIN_LR, PORT_MIN, RIPUP_PASSES, SIDE_GAP, TRACK,
    Edge, Improvement, LayoutError, Node, Spec, SpecError, T,
)

def fmt(n: float) -> str:
    return f"{n:.1f}".rstrip("0").rstrip(".")


# --------------------------------------------------------------------------- geometry
# The engine works in two abstract axes: u runs along the flow (down the page), v runs
# across the lanes (left to right). Everything is computed in (u, v); render_svg() is the
# only place that turns a point into screen x = v, y = u. Keeping the axes abstract is what
# lets the router read as "channels between layers, gutters between lanes" without a
# screen direction baked into every comparison.
def pieces(word: str) -> list[str]:
    """A word in the pieces a line may end after: "før/etter" is "før/" and "etter"."""
    return re.findall(r"[^/-]+[/-]*|[/-]+", word)


def longest_piece(text: str) -> int:
    """The longest run of characters a line can never break: the box must hold it."""
    return max((len(p) for w in text.split() for p in pieces(w)), default=0)


def wrap(text: str, width: float, char_w: float) -> list[str]:
    """Greedy wrap by an estimated character width. A line breaks at a space, or just after
    a "/" or "-" the text already has, never inside a word: "inventorie-d" reads as a
    typo, and a hyphen added to a file name changes it. A piece longer than a line keeps
    its own line; plan_layout() makes the boxes wide enough for it."""
    per_line = max(4, int(width // char_w))
    lines: list[str] = []
    cur = ""
    for word in text.split():
        for i, piece in enumerate(pieces(word)):
            sep = "" if i else " "
            if not cur:
                cur = piece
            elif len(cur) + len(sep) + len(piece) <= per_line:
                cur += sep + piece
            else:
                lines.append(cur)
                cur = piece
    if cur:
        lines.append(cur)
    return lines


def inset(kind: str) -> float:
    """How far a box's outline sits in from its bounding box at mid-height, on the left:
    the step number sits just inside it and the label starts after the number."""
    return HEX if kind == "decision" else (14 if kind in ("start", "end") else 10)


def text_span(kind: str, box_w: float = BOX_W) -> tuple[float, float]:
    """(left, right) of the label area inside a box box_w wide, in box-local units."""
    left = inset(kind) + 2 * NUM_R + 10
    right = box_w - inset(kind) - 8
    return left, right


def text_width(kind: str, box_w: float = BOX_W) -> float:
    left, right = text_span(kind, box_w)
    return right - left


def pill_width(label: str) -> float:
    return len(label) * LABEL_CHAR_W + 2 * PILL_PAD


@dataclass(frozen=True)
class Orient:
    """Which way the flow runs on screen. The engine works in (u, v) either way, u along
    the flow and v across the lanes; this holds the few things that depend on the screen.
    "tb": the flow runs down and lanes are columns (x = v, y = u). "lr": the flow runs to
    the right and lanes are rows (x = u, y = v). A box's labels wrap to its width on
    screen. A branch label's pill is always horizontal on screen, so along the flow it is
    PILL_H long in "tb" and as long as its text in "lr"."""
    name: str
    box_w: float          # a box's width on screen
    port_margin: float    # ports stay this far from the ends of a box's flow edge
    head_w: float = 0     # "lr": width of the lane-name column

    def pill_along(self, label: str) -> float:
        return PILL_H if self.name == "tb" else pill_width(label)

    def pill_across(self, label: str) -> float:
        return pill_width(label) if self.name == "tb" else PILL_H

    def screen(self, u: float, v: float) -> tuple:
        return (v, u) if self.name == "tb" else (u, v)

    def text_kind(self, kind: str) -> str:
        """The kind whose insets a label follows. A decision's points stick out across the
        flow: sideways in columns, so its text keeps clear of them; up and down in rows,
        where its sides are straight, so its text is as wide as a step's."""
        return "step" if self.name == "lr" and kind == "decision" else kind


TB = Orient("tb", BOX_W, PORT_MARGIN)
LR = Orient("lr", BOX_W_LR, PORT_MARGIN_LR, HEAD_W_LR)

# The rows drawing is for wide, short screens. Its boxes are as wide as a 3440 x 1440
# window lets them be with every text at 12 px: wider boxes mean shorter labels and a
# shorter drawing, but every px of box width costs one px per layer of drawing width.
ROWS_FIT_W = 3374     # the frame in a 3440 px window (page padding and border)
ROWS_FIT_H = 1220     # what a 1440 px high window leaves below the page header
ROWS_BOX_MAX = 280
ROWS_BOX_STEP = 10
ROWS_BOX_READ = 240   # when no width fits that window: rows are opened by hand, so read well


def box_width_for(spec: Spec, o: "Orient") -> float:
    """o.box_w, or wider if a label holds a piece no line can break (see wrap())."""
    return max([o.box_w] + [longest_piece(n.label) * CHAR_W
                            + (o.box_w - text_width(o.text_kind(n.kind), o.box_w)) + 1
                            for n in spec.nodes])


def rows_orient(spec: Spec) -> Orient:
    """The rows orientation for this spec: the widest box, from ROWS_BOX_MAX down to
    BOX_W_LR in ROWS_BOX_STEP, whose drawing fits ROWS_FIT_W x ROWS_FIT_H at the 12 px
    floor. A layout costs seconds on a long plan, so it starts from an estimate: the
    drawing grows by about one px per layer for each px of box width."""
    def fits(w: int):
        try:
            lay = layout(spec, Orient("lr", w, PORT_MARGIN_LR, HEAD_W_LR))
        except LayoutError:
            return None
        return lay.screen_w * FIT_FLOOR <= ROWS_FIT_W and lay.screen_h * FIT_FLOOR <= ROWS_FIT_H, lay
    base = fits(int(BOX_W_LR))
    if not base or base[1].screen_w * FIT_FLOOR > ROWS_FIT_W:
        return Orient("lr", ROWS_BOX_READ, PORT_MARGIN_LR, HEAD_W_LR)
    room = (ROWS_FIT_W / FIT_FLOOR - base[1].screen_w) / base[1].layers
    w = int(min(ROWS_BOX_MAX, BOX_W_LR + room // ROWS_BOX_STEP * ROWS_BOX_STEP))
    while w > BOX_W_LR:
        got = fits(w)
        if got and got[0]:
            return Orient("lr", w, PORT_MARGIN_LR, HEAD_W_LR)
        w -= ROWS_BOX_STEP
    return Orient("lr", int(BOX_W_LR), PORT_MARGIN_LR, HEAD_W_LR) if base[0] else \
        Orient("lr", ROWS_BOX_READ, PORT_MARGIN_LR, HEAD_W_LR)


@dataclass
class Box:
    """A step's box. u/du: position and extent along the flow; v/dv: across the lanes."""
    id: str
    kind: str
    lane: int
    layer: int
    u: float
    v: float
    du: float
    dv: float
    lines: list
    number: int
    flag: int | None = None
    in_ports: dict = field(default_factory=dict)     # edge order -> v, on the top
    out_ports: dict = field(default_factory=dict)    # edge order -> v, on the bottom
    side_ports: dict = field(default_factory=dict)   # edge order -> u, on the right side

    def rect(self) -> tuple:
        return (self.u, self.v, self.u + self.du, self.v + self.dv)

    def right_at(self, u: float) -> float:
        """The v of the right-hand outline at height u. A decision's side is two slants
        meeting in a point at mid-height; everything else is straight."""
        if self.kind != "decision":
            return self.v + self.dv
        mid = self.u + self.du / 2
        return self.v + self.dv - HEX * abs(u - mid) / (self.du / 2)

    def left_at(self, u: float) -> float:
        """The mirror of right_at: the v of the left-hand outline at height u."""
        return self.v + (self.v + self.dv - self.right_at(u))


@dataclass
class Route:
    edge: Edge
    points: list                      # (u, v) pairs
    loop: bool = False                # drawn as a loop back: side out, side in
    label_rect: tuple | None = None   # u1, v1, u2, v2 of the label's pill


@dataclass
class Layout:
    width: float
    height: float
    boxes: dict
    routes: list
    lane_bands: list          # (v1, v2) per lane
    lane_lines: list          # wrapped lane names
    head_h: float
    box_h: float
    order: list = field(default_factory=list)   # node ids in reading order
    orient: Orient = TB

    @property
    def layers(self) -> int:
        return 1 + max(b.layer for b in self.boxes.values())

    @property
    def screen_w(self) -> float:
        return self.orient.screen(self.height, self.width)[0]

    @property
    def screen_h(self) -> float:
        return self.orient.screen(self.height, self.width)[1]


def assign_layers(spec: Spec) -> tuple[dict, set]:
    """Return ({node id: layer}, {orders of connections that loop back}).

    A step's layer is one past its furthest predecessor, ignoring loops back; a lane holds
    at most one step per layer, so a step that would collide moves one layer further.
    Ties break on spec order, so the same spec always gives the same picture."""
    order = {n.id: n.order for n in spec.nodes}
    outs: dict[str, list[Edge]] = {n.id: [] for n in spec.nodes}
    for e in spec.edges:
        outs[e.src].append(e)
    back: set[int] = set()
    state: dict[str, int] = {}

    def dfs(start: str) -> None:
        # Iterative DFS; a connection to a node still on the stack loops back.
        stack = [(start, iter(outs[start]))]
        state[start] = 1
        while stack:
            cur, it = stack[-1]
            nxt = next(it, None)
            if nxt is None:
                state[cur] = 2
                stack.pop()
                continue
            s = state.get(nxt.dst, 0)
            if s == 1:
                back.add(nxt.order)
            elif s == 0:
                state[nxt.dst] = 1
                stack.append((nxt.dst, iter(outs[nxt.dst])))

    for n in spec.nodes:
        if n.kind == "start" and n.id not in state:
            dfs(n.id)

    fwd_in: dict[str, list[str]] = {n.id: [] for n in spec.nodes}
    indeg = {n.id: 0 for n in spec.nodes}
    for e in spec.edges:
        if e.order not in back:
            fwd_in[e.dst].append(e.src)
            indeg[e.dst] += 1
    ready = sorted((order[k], k) for k, v in indeg.items() if v == 0)
    layer: dict[str, int] = {}
    taken: set[tuple[int, int]] = set()
    lane = {n.id: n.lane for n in spec.nodes}
    while ready:
        _, cur = ready.pop(0)
        c = max((layer[p] + 1 for p in fwd_in[cur]), default=0)
        while (lane[cur], c) in taken:
            c += 1
        layer[cur] = c
        taken.add((lane[cur], c))
        for e in outs[cur]:
            if e.order in back:
                continue
            indeg[e.dst] -= 1
            if indeg[e.dst] == 0:
                ready.append((order[e.dst], e.dst))
                ready.sort()
    return layer, back


def even_ports(edges: list, v0: float, dv: float, margin: float = PORT_MARGIN) -> dict:
    span = dv - 2 * margin
    return {e.order: round(v0 + margin + span * (i + 1) / (len(edges) + 1), 1)
            for i, e in enumerate(edges)}


def out_ports(node: Node, edges: list, v0: float, dv: float, o: Orient = TB) -> dict:
    """Outgoing ports along the bottom of a box. A branch label's pill sits just under the
    box, to the right of its own line, so the next line must start past the pill. The
    last pill may run past the box into the lane padding, never into the gutter."""
    m = o.port_margin
    if not any(e.label for e in edges):
        return even_ports(edges, v0, dv, m)
    gaps = [max(PORT_MIN, o.pill_across(e.label) + 8 if e.label else 0) for e in edges[:-1]]
    span = sum(gaps)
    last_w = o.pill_across(edges[-1].label) + 4 if edges[-1].label else 0
    start = v0 + dv / 2 - span / 2
    start = min(start, v0 + dv + LANE_PAD - 6 - last_w - span)
    start = max(start, v0 + m)
    if start + span > v0 + dv - m + 1e-6 or \
            start + span + last_w > v0 + dv + LANE_PAD - 6 + 1e-6:
        raise LayoutError(
            f"the outcome labels of {node.id!r} are too long to sit side by side under the "
            f"box; shorten them (together about {int((dv - 2 * m) // LABEL_CHAR_W)}"
            " characters fit)")
    ports, v = {}, start
    for i, e in enumerate(edges):
        ports[e.order] = round(v, 1)
        if i < len(gaps):
            v += gaps[i]
    return ports


def side_ports(edges: list, u0: float, du: float, gap: float = SIDE_GAP) -> dict:
    """Ports on the right side of a box for loops back, centred on mid-height and one
    pill apart, so a branch label under one line never sits on the next. Loops leaving
    sit above loops arriving: a leaving loop goes up, an arriving one mostly comes up from
    below, and in that order the two never cross at the box."""
    mid = u0 + du / 2
    n = len(edges)
    return {e.order: round(mid + (i - (n - 1) / 2) * gap, 1) for i, e in enumerate(edges)}


def clear_in_ports(boxes: dict, edges: list, margin: float = PORT_MARGIN) -> None:
    """Move a box's in-ports until none sits within PORT_CLEAR of an out-port of the
    nearest box above it in the same lane. Both sets of stubs share the channel between
    the two boxes, and two stubs a couple of pixels apart can never be routed apart:
    every track gives two lines that read as one.

    First choice: a connection straight down from that box keeps its port exactly under
    the out-port (a straight line), and the other in-ports are placed around it. Second
    choice: shift all in-ports sideways as a group."""
    for t in sorted(boxes.values(), key=lambda b: (b.lane, b.layer)):
        above = [b for b in boxes.values() if b.lane == t.lane and b.layer < t.layer]
        if not above or not t.in_ports:
            continue
        s = max(above, key=lambda b: b.layer)
        lo, hi = t.v + margin, t.v + t.dv - margin

        def clear(v: float, own: int | None) -> bool:
            return all(abs(v - sv) >= PORT_CLEAR or sk == own for sk, sv in s.out_ports.items())

        straight = next((e.order for e in edges if e.src == s.id and e.dst == t.id
                         and e.order in s.out_ports and e.order in t.in_ports), None)
        if straight is not None:
            placed = aligned_ports(list(t.in_ports), straight, s.out_ports[straight], lo, hi, clear)
            if placed:
                t.in_ports = placed
                continue
        for off in (step * sign for step in range(0, int(t.dv), 4) for sign in (1, -1)):
            moved = {k: round(v + off, 1) for k, v in t.in_ports.items()}
            if all(lo - 1e-6 <= v <= hi + 1e-6 and clear(v, k) for k, v in moved.items()):
                t.in_ports = moved
                break


def aligned_ports(order: list, anchor_edge: int, anchor: float, lo: float, hi: float,
                  clear: Callable[[float, int | None], bool]) -> dict | None:
    """In-ports with anchor_edge pinned at anchor, the rest walked outwards from it in
    their existing order, each at least PORT_MIN from its neighbour and clear of the box
    above. None if they do not fit on the box."""
    if not lo - 1e-6 <= anchor <= hi + 1e-6:
        return None
    i = order.index(anchor_edge)
    ports = {anchor_edge: anchor}
    for side, step in ((order[i + 1:], 1), (list(reversed(order[:i])), -1)):
        v = anchor
        for k in side:
            v += step * PORT_MIN
            while not clear(v, k):
                v += step * 2
            if not lo - 1e-6 <= v <= hi + 1e-6:
                return None
            ports[k] = round(v, 1)
    return {k: ports[k] for k in order}


def crosses(a: tuple, b: tuple) -> bool:
    """Two segments cross at a right angle, strictly inside both. Touching at an end, or
    running in the same direction, is not a crossing."""
    if a[0] == b[0]:
        return False
    eps = 1e-6
    return a[2] + eps < b[1] < a[3] - eps and b[2] + eps < a[1] < b[3] - eps


def count_crossings(lay: Layout) -> int:
    """How many times one connection crosses another. tests/test_process_diagram.py pins
    a ceiling for examples/23, so a router change that makes the picture busier fails."""
    segs = [(r.edge.order, s) for r in lay.routes for s in segments(r.points)]
    return sum(1 for i, (ea, a) in enumerate(segs) for eb, b in segs[i + 1:]
               if ea != eb and crosses(a, b))


def path_length(pts: list) -> float:
    return sum(abs(u1 - u2) + abs(v1 - v2) for (u1, v1), (u2, v2) in zip(pts, pts[1:]))


@dataclass
class Plan:
    """Everything about a layout that does not depend on how many tracks each gap has:
    layers, which connections loop back, port order, box and header sizes, numbers.
    plan_layout() makes it once; route() places and routes for a given set of capacities."""
    spec: Spec
    layer: dict          # node id -> layer
    back: set            # orders of connections that loop back
    lane: dict           # node id -> lane
    nlayers: int
    nlanes: int
    fwd_out: dict        # node id -> forward connections leaving its bottom, in port order
    fwd_in: dict         # node id -> forward connections entering its top, in port order
    side: dict           # node id -> loops on its right side, leaving above arriving
    lines: dict          # node id -> wrapped label
    box_h: float         # a box's extent along the flow (du)
    lane_lines: list
    head_h: float
    right_pad: dict      # lane -> padding right of its boxes, room for loop pills
    out_zone: dict       # channel -> room under the boxes above it, for branch pills
    number: dict         # node id -> step number
    flags: dict          # node id -> improvement point number
    reading: list        # node ids in reading order
    route_order: list    # connections in the order they are first routed
    o: Orient = TB
    box_dv: float = BOX_W    # a box's extent across the lanes
    side_gap: float = SIDE_GAP
    lane_dv: dict = field(default_factory=dict)   # per lane, when lanes differ (rows)


def plan_layout(spec: Spec, o: Orient = TB) -> Plan:
    layer, back = assign_layers(spec)
    nodes = {n.id: n for n in spec.nodes}
    nlayers = max(layer.values()) + 1
    nlanes = len(spec.lanes)

    lane = {n.id: n.lane for n in spec.nodes}

    def lane_of(i: str) -> int:
        return lane[i]

    fwd_out: dict[str, list] = {n.id: [] for n in spec.nodes}
    fwd_in: dict[str, list] = {n.id: [] for n in spec.nodes}
    side: dict[str, list] = {n.id: [] for n in spec.nodes}
    for e in spec.edges:
        if e.order in back:
            side[e.src].append(e)
            side[e.dst].append(e)
        else:
            fwd_out[e.src].append(e)
            fwd_in[e.dst].append(e)

    # Barycentre ordering. In a swimlane each lane is a column and a layer holds at most
    # one box per lane, so boxes have no freedom inside a layer; what can move is the
    # order of the lines along a box. Each port goes where the other end of its line
    # sits (its lane, then how far away), which is the barycentre of a one-neighbour set.
    for k in fwd_out:
        fwd_out[k].sort(key=lambda e: (lane_of(e.dst) - lane_of(e.src), layer[e.dst], e.order))
        fwd_in[k].sort(key=lambda e: (lane_of(e.src) - lane_of(e.dst), -layer[e.src], e.order))
        leaving = sorted((e for e in side[k] if e.src == k), key=lambda e: (layer[e.dst], e.order))
        arriving = sorted((e for e in side[k] if e.dst == k), key=lambda e: (layer[e.src], e.order))
        side[k] = leaving + arriving

    box_w = box_width_for(spec, o)
    lines = {n.id: wrap(n.label, text_width(o.text_kind(n.kind), box_w), CHAR_W) for n in spec.nodes}
    most_side = max((len(v) for v in side.values()), default=0)
    text_h = max(len(v) for v in lines.values()) * LINE_H + 22
    if o.name == "tb":
        side_gap = SIDE_GAP
        box_h = max(52, text_h, (most_side + 1) * side_gap)
        box_dv = box_w
        lane_lines = [wrap(name, box_w + 2 * LANE_PAD - 2 * HEAD_PAD, CHAR_W_BOLD)
                      for name in spec.lanes]
        head_h = max(len(ll) for ll in lane_lines) * LINE_H + 22
    else:
        # Loops leave along the bottom of a box here, each pill to the right of its line,
        # so two loop ports sit a pill apart. In and out ports share a box's short side,
        # so the box is as tall as they need: PORT_MIN apart, outcome pills stacked.
        side_gap = max([SIDE_GAP] + [pill_width(e.label) + 10 for e in spec.edges
                                     if e.order in back and e.label])
        box_h = max(box_w, (most_side + 1) * side_gap)
        # Wrap to the box as it is drawn, which loop ports may have made wider than box_w.
        lines = {n.id: wrap(n.label, text_width(o.text_kind(n.kind), box_h), CHAR_W) for n in spec.nodes}
        text_h = max(len(v) for v in lines.values()) * LINE_H + 22

        def need(edges: list) -> float:
            if any(e.label for e in edges):
                return sum(max(PORT_MIN, o.pill_across(e.label) + 8 if e.label else 0)
                           for e in edges[:-1]) + PORT_MIN
            return (len(edges) + 1) * PORT_MIN
        lane_lines = [wrap(name, o.head_w - 8 - 2 * HEAD_PAD, CHAR_W_BOLD) for name in spec.lanes]
        head_h = o.head_w
        # Lanes are the short axis here, so each is only as tall as its own boxes need:
        # their labels, their ports, and the lane's name in its header.
        lane_dv = {}
        for ln in range(nlanes):
            mine = [n for n in spec.nodes if lane_of(n.id) == ln]
            lane_dv[ln] = max([52, len(lane_lines[ln]) * LINE_H + 8]
                              + [len(lines[n.id]) * LINE_H + 22 + HEX for n in mine]
                              + [2 * o.port_margin + need(d[n.id]) for n in mine
                                 for d in (fwd_in, fwd_out) if d[n.id]])
        box_dv = max(lane_dv.values())

    # A lane's right padding holds the pills of loops leaving from its boxes.
    right_pad = {ln: LANE_PAD for ln in range(nlanes)}
    for e in spec.edges:
        if e.order in back and e.label:
            ln = lane_of(e.src)
            right_pad[ln] = max(right_pad[ln], o.pill_across(e.label) + 12)

    out_zone = {k: MIN_ZONE for k in range(-1, nlayers)}
    for e in spec.edges:
        if e.label and e.order not in back:
            out_zone[layer[e.src]] = max(out_zone[layer[e.src]], o.pill_along(e.label) + 8)

    # Steps are numbered, and flags too, in reading order: layer, then lane.
    reading = sorted(nodes, key=lambda i: (layer[i], lane_of(i), nodes[i].order))
    number = {i: k + 1 for k, i in enumerate(reading)}
    flags = {}
    for i in reading:
        if nodes[i].improve:
            flags[i] = len(flags) + 1
    route_order = sorted(spec.edges, key=lambda e: (e.order in back,
                                                    abs(layer[e.dst] - layer[e.src]), e.order))
    return Plan(spec, layer, back, lane, nlayers, nlanes, fwd_out, fwd_in, side, lines, box_h,
                lane_lines, head_h, right_pad, out_zone, number, flags, reading, route_order,
                o, box_dv, side_gap, lane_dv if o.name == "lr" else {})


def initial_caps(plan: Plan) -> dict:
    """One track per channel, none in the gutters between lanes, one in the loop gutter of
    every lane that a loop back leaves or enters."""
    cap_loop = {ln: 0 for ln in range(plan.nlanes)}
    for e in plan.spec.edges:
        if e.order in plan.back:
            cap_loop[plan.lane[e.src]] = cap_loop[plan.lane[e.dst]] = 1
    return {"ch": {k: 1 for k in range(-1, plan.nlayers)},
            "gut": {b: 0 for b in range(plan.nlanes + 1)}, "loop": cap_loop}


def needs(plan: Plan, e: Edge) -> list:
    """The track pools a connection draws on, so a failure can grow one of them.

    A forward connection that needs a gutter names only its preferred one, so a failure
    widens the drawing in the one place that serves it best. route() still offers routes
    through any other gutter, but those have tracks only if another connection grew them."""
    ls, lt, ks, kt = plan.lane[e.src], plan.lane[e.dst], plan.layer[e.src], plan.layer[e.dst]
    if e.order in plan.back:
        return [("loop", ls)] if ls == lt else [("loop", ls), ("ch", kt - 1), ("loop", lt)]
    pools = [("ch", ks)]
    if kt - 1 != ks:
        pools += [("gut", gutter_preference(ls, lt, plan.nlanes)[0]), ("ch", kt - 1)]
    return pools


def route(plan: Plan, caps: dict) -> tuple:
    """Place and route everything once, for the given capacities. Returns (Layout, None),
    or (None, pools) naming what the first connection that could not be routed needed."""
    spec, layer, back, nlayers, nlanes = plan.spec, plan.layer, plan.back, plan.nlayers, plan.nlanes
    fwd_out, fwd_in, side, lines, box_h = plan.fwd_out, plan.fwd_in, plan.side, plan.lines, plan.box_h
    lane_lines, head_h, right_pad, out_zone = plan.lane_lines, plan.head_h, plan.right_pad, plan.out_zone
    number, flags, reading, route_order = plan.number, plan.flags, plan.reading, plan.route_order
    cap_ch, cap_gut, cap_loop = caps["ch"], caps["gut"], caps["loop"]
    o = plan.o
    dv_of = lambda ln: plan.lane_dv.get(ln, plan.box_dv)  # noqa: E731

    # ---- place lanes and layers for the current track capacities
    gut_left: dict[int, float] = {}
    box_left: dict[int, float] = {}
    loop_left: dict[int, float] = {}
    v = MARGIN
    for b in range(nlanes + 1):
        gut_left[b] = v
        v += (cap_gut[b] + 1) * TRACK
        if b < nlanes:
            box_left[b] = v + LANE_PAD
            loop_left[b] = box_left[b] + dv_of(b) + right_pad[b]
            v = loop_left[b] + ((cap_loop[b] + 1) * TRACK if cap_loop[b] else 0)
    width = v + MARGIN

    ch_top: dict[int, float] = {}
    row_top: dict[int, float] = {}
    u = MARGIN + head_h
    for k in range(-1, nlayers):
        if k >= 0:
            row_top[k] = u
            u += box_h
        ch_top[k] = u
        u += out_zone[k] + (cap_ch[k] + 1) * TRACK + MIN_ZONE
    height = u + MARGIN

    def track_u(k: int, i: int) -> float:
        return ch_top[k] + out_zone[k] + (i + 1) * TRACK

    def gut_v(b: int, j: int) -> float:
        return gut_left[b] + (j + 1) * TRACK

    def loop_v(ln: int, j: int) -> float:
        return loop_left[ln] + (j + 1) * TRACK

    boxes: dict[str, Box] = {}
    for n in spec.nodes:
        bv, bu = box_left[n.lane], row_top[layer[n.id]]
        box_dv = dv_of(plan.lane[n.id])
        b = Box(n.id, n.kind, n.lane, layer[n.id], bu, bv, box_h, box_dv, lines[n.id],
                number[n.id], flags.get(n.id))
        b.in_ports = even_ports(fwd_in[n.id], bv, box_dv, o.port_margin)
        b.out_ports = out_ports(n, fwd_out[n.id], bv, box_dv, o)
        b.side_ports = side_ports(side[n.id], bu, box_h, plan.side_gap)
        boxes[n.id] = b
    clear_in_ports(boxes, spec.edges, o.port_margin)
    occupied = {(b.lane, b.layer) for b in boxes.values()}

    labels: dict[int, tuple] = {}
    for e in spec.edges:
        if not e.label:
            continue
        s = boxes[e.src]
        if e.order in back:
            pu, pv = s.side_ports[e.order], s.right_at(s.side_ports[e.order])
        else:
            pu, pv = s.u + s.du, s.out_ports[e.order]
        labels[e.order] = (pu + 3, pv + 4, pu + 3 + o.pill_along(e.label),
                           pv + 4 + o.pill_across(e.label))

    box_rects = [(b.id, b.u - 3.0, b.v - 3.0, b.u + b.du + 3.0, b.v + b.dv + 3.0)
                 for b in boxes.values()]
    label_rects = [(order, r[0] - 1.0, r[1] - 1.0, r[2] + 1.0, r[3] + 1.0)
                   for order, r in labels.items()]
    placed_u: dict[int, list] = {}   # edge order -> [(v, u_lo, u_hi)]
    placed_v: dict[int, list] = {}   # edge order -> [(u, v_lo, v_hi)]

    def set_placed(order: int, segs: list) -> None:
        placed_u[order] = [(f, lo, hi) for ori, f, lo, hi in segs if ori == "u"]
        placed_v[order] = [(f, lo, hi) for ori, f, lo, hi in segs if ori == "v"]

    def cost_segs(segs: list, pts: list, e: Edge) -> float:
        e_order, n_cross = e.order, 0
        for ori, fixed, lo, hi in segs:
            lo_e, hi_e = lo + 1e-6, hi - 1e-6
            opp = placed_v if ori == "u" else placed_u
            for other, osegs in opp.items():
                if other == e_order:
                    continue
                for of, olo, ohi in osegs:
                    if lo_e < of < hi_e and olo + 1e-6 < fixed < ohi - 1e-6:
                        n_cross += 1
        return n_cross * CROSS_COST + path_length(pts) + (len(segs) - 1) * BEND_COST

    def candidates(e: Edge):
        s, t = boxes[e.src], boxes[e.dst]
        ks, kt = s.layer, t.layer
        if e.order in back:
            us, ut = s.side_ports[e.order], t.side_ports[e.order]
            vs, vt = s.right_at(us), t.right_at(ut)
            if s.lane == t.lane:
                for j in range(cap_loop[s.lane]):
                    x = loop_v(s.lane, j)
                    yield [(us, vs), (us, x), (ut, x), (ut, vt)]
                return
            if t.lane == s.lane + 1:
                # The source lane's loop gutter runs right beside the target's left
                # side, so the loop can climb it and enter there: shorter, and it
                # never crosses the channel above the target.
                for j in range(cap_loop[s.lane]):
                    x = loop_v(s.lane, j)
                    yield [(us, vs), (us, x), (ut, x), (ut, t.left_at(ut))]
            for j in range(cap_loop[s.lane]):
                for i in range(cap_ch[kt - 1]):
                    for j2 in range(cap_loop[t.lane]):
                        x1, x2, uc = loop_v(s.lane, j), loop_v(t.lane, j2), track_u(kt - 1, i)
                        yield [(us, vs), (us, x1), (uc, x1), (uc, x2), (ut, x2), (ut, vt)]
            return
        us, vs = s.u + s.du, s.out_ports[e.order]
        ut, vt = t.u, t.in_ports[e.order]
        direct = kt > ks and all((t.lane, k) not in occupied for k in range(ks + 1, kt))
        if direct and abs(vs - vt) < 1e-6:
            yield [(us, vs), (ut, vt)]
        elif direct:
            # A jog through the channel, only when the ports are apart. With them in line
            # it would be the straight drop with a bend that does not turn, sitting on a
            # track; crosses() cannot see a line cross where the other one "bends", so
            # that fake bend hid a crossing and won (and rounded_path divided by zero).
            for i in range(cap_ch[ks]):
                ui = track_u(ks, i)
                yield [(us, vs), (ui, vs), (ui, vt), (ut, vt)]
        if kt - 1 != ks:
            for b in gutter_preference(s.lane, t.lane, nlanes):
                for j in range(cap_gut[b]):
                    for i in range(cap_ch[ks]):
                        for k in range(cap_ch[kt - 1]):
                            yield [(us, vs), (track_u(ks, i), vs), (track_u(ks, i), gut_v(b, j)),
                                   (track_u(kt - 1, k), gut_v(b, j)), (track_u(kt - 1, k), vt),
                                   (ut, vt)]

    def best(e: Edge) -> tuple | None:
        src_id, dst_id, e_order = e.src, e.dst, e.order
        other_u = [seg for o_id, segs in placed_u.items() if o_id != e_order for seg in segs]
        other_v = [seg for o_id, segs in placed_v.items() if o_id != e_order for seg in segs]
        other_lbl = [(u1, v1, u2, v2) for order, u1, v1, u2, v2 in label_rects if order != e_order]
        best_c, best_p, best_s = float("inf"), None, None
        for p in candidates(e):
            # Branch-and-bound: n_cross >= 0, so length + bends alone is a strict lower bound.
            plen = 0.0
            n_pts = len(p)
            for k in range(n_pts - 1):
                u1, v1 = p[k]
                u2, v2 = p[k + 1]
                du = u1 - u2
                dv = v1 - v2
                plen += (-du if du < 0 else du) + (-dv if dv < 0 else dv)
            segs = segments(p)
            base_c = plen + (len(segs) - 1) * BEND_COST
            if best_p is not None and base_c >= best_c:
                continue
            n_last = len(segs) - 1
            valid = True
            for idx, (ori, fixed, lo, hi) in enumerate(segs):
                f_lo, f_hi = fixed - MIN_SEP, fixed + MIN_SEP
                lo_sep, hi_sep = lo - MIN_SEP, hi + MIN_SEP
                if ori == "u":
                    for of, olo, ohi in other_u:
                        if f_lo < of < f_hi and olo < hi_sep and ohi > lo_sep:
                            valid = False
                            break
                    if not valid:
                        break
                    for bid, u1, v1, u2, v2 in box_rects:
                        if v1 < fixed < v2 and lo < u2 and hi > u1:
                            if not ((idx == 0 and bid == src_id) or (idx == n_last and bid == dst_id)):
                                valid = False
                                break
                    if not valid:
                        break
                    for u1, v1, u2, v2 in other_lbl:
                        if v1 < fixed < v2 and lo < u2 and hi > u1:
                            valid = False
                            break
                    if not valid:
                        break
                else:
                    for of, olo, ohi in other_v:
                        if f_lo < of < f_hi and olo < hi_sep and ohi > lo_sep:
                            valid = False
                            break
                    if not valid:
                        break
                    for bid, u1, v1, u2, v2 in box_rects:
                        if u1 < fixed < u2 and lo < v2 and hi > v1:
                            if not ((idx == 0 and bid == src_id) or (idx == n_last and bid == dst_id)):
                                valid = False
                                break
                    if not valid:
                        break
                    for u1, v1, u2, v2 in other_lbl:
                        if u1 < fixed < u2 and lo < v2 and hi > v1:
                            valid = False
                            break
                    if not valid:
                        break
            if not valid:
                continue
            n_cross = 0
            for ori, fixed, lo, hi in segs:
                lo_e, hi_e = lo + 1e-6, hi - 1e-6
                f_lo_e, f_hi_e = fixed - 1e-6, fixed + 1e-6
                for of, olo, ohi in (other_v if ori == "u" else other_u):
                    if lo_e < of < hi_e and olo < f_lo_e and ohi > f_hi_e:
                        n_cross += 1
            c = n_cross * CROSS_COST + base_c
            if best_p is None or c < best_c:
                best_c, best_p, best_s = c, p, segs
        return None if best_p is None else (best_c, best_p, best_s)

    chosen: dict[int, list] = {}
    chosen_segs: dict[int, list] = {}
    for e in route_order:
        found = best(e)
        if found is None:
            return None, needs(plan, e)
        chosen[e.order], chosen_segs[e.order] = found[1], found[2]
        set_placed(e.order, found[2])

    for _pass in range(RIPUP_PASSES):
        improved = False
        for e in route_order:
            current = cost_segs(chosen_segs[e.order], chosen[e.order], e)
            del placed_u[e.order]
            del placed_v[e.order]
            found = best(e)
            if found is not None and found[0] < current - 1e-6:
                chosen[e.order], chosen_segs[e.order] = found[1], found[2]
                improved = True
            set_placed(e.order, chosen_segs[e.order])
        if not improved:
            break
    routes = [Route(e, chosen[e.order], e.order in back, labels.get(e.order))
              for e in spec.edges]
    bands = [(gut_left[ln], gut_left[ln + 1] if ln + 1 < nlanes else width - MARGIN)
             for ln in range(nlanes)]
    return Layout(width, height, boxes, routes, bands, lane_lines, head_h, box_h,
                  reading, o), None


def layout(spec: Spec, o: Orient = TB) -> Layout:
    """Place every box and route every connection.

    Forward connections leave a box's bottom and enter the top of a box further down,
    through the channels between layers and, when a straight drop is blocked, a gutter
    between lanes. Loops back leave the right side, climb in their lane's own loop gutter,
    and enter the target's right side (or its left side, when the target's lane is the
    next one to the right), so they stay out of the middle of the drawing.

    Each connection takes the cheapest route that breaks no rule, where a crossing costs
    far more than length: CROSS_COST per crossing, plus length, plus BEND_COST per bend.
    After everything is routed, each connection is torn up and re-routed against all the
    others, up to RIPUP_PASSES times, because the first ones routed could not see the
    rest. If a gap runs out of tracks it gets one more and everything starts again."""
    plan = plan_layout(spec, o)
    caps = initial_caps(plan)
    # Grow the scarcest pool the failed connection needed until everything routes.
    for _attempt in range(400):
        lay, failed = route(plan, caps)
        if lay is not None:
            break
        kind, key = min(failed, key=lambda r: caps[r[0]][r[1]])
        caps[kind][key] += 1
        if caps[kind][key] > len(spec.edges) + 2:
            break
    if lay is None:
        raise LayoutError(
            f"{spec.name}: could not route every connection without lines running into each "
            "other. Reorder the 'flow' lines, or split a step that has many connections.")

    # Then buy crossings away with space. Two lines can block each other from swapping
    # tracks, and no single re-route fixes that; one more track in a pool they use often
    # does. Each extra track is kept only if the drawing gets fewer crossings.
    for _try in range(EXTRA_TRACK_TRIES):
        current = count_crossings(lay)
        if current == 0:
            break
        crossing = {r.edge.order for r in lay.routes for o in lay.routes if o is not r
                    and any(crosses(a, b) for a in segments(r.points) for b in segments(o.points))}
        pools = sorted({p for e in spec.edges if e.order in crossing for p in needs(plan, e)})
        for kind, key in pools:
            caps[kind][key] += 1
            trial, _ = route(plan, caps)
            if trial is not None and count_crossings(trial) < current:
                lay = trial
                break
            caps[kind][key] -= 1
        else:
            break
    return lay


def gutter_preference(ls: int, lt: int, nlanes: int) -> list[int]:
    """Which gutter a forward connection should travel in, best first. Gutter b runs left
    of lane b; gutter nlanes is right of the last lane. Loops back never use these: they
    have their lane's own loop gutter."""
    if ls == lt:
        first = [ls, ls + 1]
    elif lt > ls:
        first = list(range(ls + 1, lt + 1))
    else:
        first = list(range(ls, lt, -1))
    rest = sorted((b for b in range(nlanes + 1) if b not in first),
                  key=lambda b: (min(abs(b - ls), abs(b - lt)), b))
    return first + rest


def segments(pts: list) -> list:
    """Axis-aligned segments of a polyline: ("u", v, lo, hi) runs along the flow at a
    fixed v; ("v", u, lo, hi) runs across the lanes at a fixed u. Zero-length dropped."""
    segs = []
    for (u1, v1), (u2, v2) in zip(pts, pts[1:]):
        if abs(v1 - v2) < 1e-6 and abs(u1 - u2) > 1e-6:
            segs.append(("u", v1, min(u1, u2), max(u1, u2)))
        elif abs(u1 - u2) < 1e-6 and abs(v1 - v2) > 1e-6:
            segs.append(("v", u1, min(v1, v2), max(v1, v2)))
    return segs


def seg_hits_rect(seg: tuple, rect: tuple, pad: float) -> bool:
    """Does a segment pass through the interior of a (u1, v1, u2, v2) rectangle grown by
    pad? Touching the outline from outside does not count."""
    u1, v1, u2, v2 = rect[0] - pad, rect[1] - pad, rect[2] + pad, rect[3] + pad
    o, fixed, lo, hi = seg
    if o == "u":
        return v1 < fixed < v2 and lo < u2 and hi > u1
    return u1 < fixed < u2 and lo < v2 and hi > v1


def rects_overlap(a: tuple, b: tuple) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def check_layout(lay: Layout) -> list[str]:
    """Re-check the finished geometry. Returns a list of problems; empty means sound.

    Independent of how the router got there, so a router change that breaks a property is
    caught here rather than shipped. tests/test_process_diagram.py breaks each property on
    purpose to prove this function notices."""
    problems: list[str] = []
    boxes = list(lay.boxes.values())
    o = lay.orient
    m = o.port_margin
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            if rects_overlap(a.rect(), b.rect()):
                problems.append(f"boxes overlap: {a.id} and {b.id}")
        if len(a.lines) * LINE_H + 2 > o.screen(a.du, a.dv)[1]:
            problems.append(f"label of {a.id} is taller than its box")
        for ln in a.lines:
            if len(ln) * CHAR_W > text_width(o.text_kind(a.kind), o.screen(a.du, a.dv)[0]) + 1e-6:
                problems.append(f"a label line of {a.id} is wider than its box: {ln!r}")
    by_route = []
    for r in lay.routes:
        e, pts = r.edge, r.points
        name = f"{e.src}->{e.dst}"
        if len(pts) < 2:
            problems.append(f"{name}: fewer than two points")
            continue
        for (u1, v1), (u2, v2) in zip(pts, pts[1:]):
            if abs(u1 - u2) > 1e-6 and abs(v1 - v2) > 1e-6:
                problems.append(f"{name}: a diagonal segment")
            elif abs(u1 - u2) <= 1e-6 and abs(v1 - v2) <= 1e-6:
                problems.append(f"{name}: a zero-length segment (a point repeated)")
        # A middle point where the line goes straight on is a bend that does not turn.
        # Nothing draws it, and it splits a segment where another line may cross, so
        # crossing counts that go by segments would miss that crossing.
        for (u1, v1), (u2, v2), (u3, v3) in zip(pts, pts[1:], pts[2:]):
            if (abs(u1 - u2) <= 1e-6 and abs(u2 - u3) <= 1e-6) or \
                    (abs(v1 - v2) <= 1e-6 and abs(v2 - v3) <= 1e-6):
                problems.append(f"{name}: a bend that does not turn at ({fmt(u2)}, {fmt(v2)})")
        if any(not (0 <= u <= lay.height and 0 <= v <= lay.width) for u, v in pts):
            problems.append(f"{name}: leaves the drawing")
        s, t = lay.boxes[e.src], lay.boxes[e.dst]
        (su, sv), (tu, tv) = pts[0], pts[-1]
        if r.loop:
            # A loop leaves the right side going right, and enters a side from outside:
            # the right side going left, or the left side going right.
            if not (s.u < su < s.u + s.du and abs(sv - s.right_at(su)) <= 1 and pts[1][1] > sv):
                problems.append(f"{name}: does not leave from the right side of {e.src}")
            from_right = abs(tv - t.right_at(tu)) <= 1 and pts[-2][1] > tv
            from_left = abs(tv - t.left_at(tu)) <= 1 and pts[-2][1] < tv
            if not (t.u < tu < t.u + t.du and (from_right or from_left)):
                problems.append(f"{name}: does not arrive at a side of {e.dst}")
        else:
            # Ports stay on the flat part of the outline, clear of rounded or pointed ends.
            if abs(su - (s.u + s.du)) > 1 or not s.v + m - 1 <= sv <= s.v + s.dv - m + 1:
                problems.append(f"{name}: does not leave from the bottom of {e.src}")
            if abs(tu - t.u) > 1 or not t.v + m - 1 <= tv <= t.v + t.dv - m + 1:
                problems.append(f"{name}: does not arrive at the top of {e.dst}")
        segs = segments(pts)
        for idx, seg in enumerate(segs):
            for b in boxes:
                if (idx == 0 and b.id == e.src) or (idx == len(segs) - 1 and b.id == e.dst):
                    continue
                if seg_hits_rect(seg, b.rect(), 0):
                    problems.append(f"{name}: runs through the box of {b.id}")
        if segs and segs[-1][3] - segs[-1][2] < MIN_ZONE - 1e-6:
            problems.append(f"{name}: the last stretch is too short for its arrowhead")
        by_route.append((r, segs))
    for i, (ra, sa) in enumerate(by_route):
        for rb, sb in by_route[i + 1:]:
            if any(a[0] == b[0] and abs(a[1] - b[1]) < MIN_SEP and a[2] < b[3] and b[2] < a[3]
                   for a in sa for b in sb):
                problems.append(f"{ra.edge.src}->{ra.edge.dst} and "
                                f"{rb.edge.src}->{rb.edge.dst} run along each other")
    labelled = [r for r in lay.routes if r.label_rect]
    for i, r in enumerate(labelled):
        for b in boxes:
            if rects_overlap(r.label_rect, b.rect()):
                problems.append(f"label [{r.edge.label}] covers the box of {b.id}")
        for o in labelled[i + 1:]:
            if rects_overlap(r.label_rect, o.label_rect):
                problems.append(f"labels [{r.edge.label}] and [{o.edge.label}] overlap")
        for o, segs in by_route:
            if o is not r and any(seg_hits_rect(seg, r.label_rect, 0) for seg in segs):
                problems.append(f"label [{r.edge.label}] is crossed by "
                                f"{o.edge.src}->{o.edge.dst}")
    return problems

