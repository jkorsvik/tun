#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spec parser, data model, constants, and validation for process diagrams."""
from __future__ import annotations

import pathlib
import re
import sys
from dataclasses import dataclass, field

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import i18n  # noqa: E402

REPO = pathlib.Path(__file__).resolve().parents[1]
TEMPLATE = REPO / "templates" / "process-diagram.html"
STRINGS = "process-diagram"   # named, not derived from TEMPLATE, which a test may point at a copy
BUILT_BY = "tools/build_process_diagram.py"

KINDS = ("start", "step", "decision", "end")
# The words the builder writes per step. templates/i18n/process-diagram.strings holds them
# in both languages; the template holds the page chrome. T is the table for the language
# being built: use_lang() fills it, and nb is loaded at import so a plain build() is as before.
T: dict[str, str] = {}


def use_lang(lang: str) -> None:
    T.clear()
    T.update(i18n.load(STRINGS, lang))


use_lang(i18n.DEFAULT_LANG)

LANE_COLOURS = 6      # role colour classes c0..c5; templates/process-diagram.html maps them
HEADERS = ("title", "source", "requested-by", "description", "palette")
# Optional fields under a step, in the order a step card shows them. The key is what the
# spec author writes; "verktoy" is accepted for keyboards without ø.
STEP_FIELDS = {"beskrivelse": "description", "input": "input", "output": "output",
               "verktøy": "tool", "verktoy": "tool", "varighet": "duration"}
FLAG_FIELDS = {"problem": "problem", "forslag": "proposal"}   # keys of an Improvement
MAX_FIELD = 300
REQUIRED_HEADERS = ("title", "source", "requested-by")
ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")
NODE_RE = re.compile(r"^(start|step|decision|end)\s+([^\s:]+)\s*:\s*(.*)$")
LABEL_RE = re.compile(r"^(.*?)\s*\[([^\[\]]*)\]\s*$")

MAX_LABEL = 90       # a step label; detail belongs in improve: or the text around the file
MAX_EDGE_LABEL = 24  # a branch answer: "ja", "nei", "trenger endring"
MAX_LANE = 40

# Geometry, in SVG user units. At natural size one unit is one CSS px.
# No text is smaller than 14 units, so the page may shrink the drawing to FIT_FLOOR (12/14)
# to fit the window and still show no text under MIN_TEXT_PX. Below that it scrolls.
BOX_W = 212           # box width, across the lane
FONT = 14             # step labels and lane names
LABEL_FONT = 14       # branch labels, step numbers, badges: as big as FONT, see FIT_FLOOR
LINE_H = 18
CHAR_W = 7.9          # a deliberately wide average for a 14-unit system sans-serif
CHAR_W_BOLD = 8.4
LABEL_CHAR_W = 8.2
HEX = 18              # how far a decision's side points stick out
NUM_R = 11            # radius of the step number disc inside each box
BADGE_R = 11          # radius of the improvement badge on a box corner
LANE_PAD = 20         # space beside a box inside its lane; the last branch pill may use it
HEAD_PAD = 12         # lane name padding inside its header
PORT_MARGIN = 28      # ports stay this far from a box's ends, on the flat part of the outline
PORT_MIN = 22         # minimum gap between two lines leaving one box
SIDE_GAP = 26         # gap between two loop ports on a box's right side: one pill plus air
PILL_H = 20           # a branch label's pill
PILL_PAD = 7
BASELINE = 0.35       # a centred line's baseline sits this many ems below the centre
TRACK = 12            # spacing between parallel lines
MIN_ZONE = 16         # minimum last stretch into a box, room for the arrowhead
MARGIN = 16
MIN_SEP = 3           # closer than this, two parallel lines read as one
PORT_CLEAR = 8        # least gap between a box's in-ports and the out-ports of the box above
CORNER = 6            # radius of a line's rounded bend
ARROW_L, ARROW_W = 10, 8
MIN_TEXT_PX = 12      # the smallest text a reader is shown, in CSS px, at any window width
FIT_FLOOR = MIN_TEXT_PX / min(FONT, LABEL_FONT)   # how far the page may shrink the drawing
FIT_CEILING = 1.5     # how far it may grow to fill a wide screen: 14 units become 21 px
# Rows (the flow left to right). A box is narrower, so labels wrap sooner and the boxes
# grow downwards, which a wide screen has room for.
BOX_W_LR = 160
PORT_MARGIN_LR = 26   # ports keep clear of a decision's slant and a start's round corner
HEAD_W_LR = 150       # the lane-name column on the left, with its gap
# Routing costs. A crossing outweighs any detour the drawing can offer, so the router only
# accepts one when every crossing-free route is blocked.
CROSS_COST = 1000
BEND_COST = 15
RIPUP_PASSES = 3
EXTRA_TRACK_TRIES = 6


class SpecError(ValueError):
    """A spec the builder cannot honour. The message names the file and line."""


class LayoutError(RuntimeError):
    """The spec is valid but could not be drawn without breaking a layout rule."""


@dataclass
class Improvement:
    """A flagged step's improvement point: what goes wrong in one sentence (the spec's
    `improve:` line), and optionally the problem in more detail and a proposal."""
    text: str
    problem: str | None = None
    proposal: str | None = None


@dataclass
class Node:
    id: str
    kind: str
    label: str
    lane: int
    line: int
    order: int
    improve: Improvement | None = None
    fields: dict = field(default_factory=dict)   # STEP_FIELDS values, by internal name


@dataclass
class Edge:
    src: str
    dst: str
    label: str | None
    line: int
    order: int


@dataclass
class Spec:
    headers: dict
    lanes: list
    nodes: list
    edges: list
    name: str = "spec"

    @property
    def title(self) -> str:
        return self.headers["title"]

    def node(self, node_id: str) -> Node:
        return next(n for n in self.nodes if n.id == node_id)


# --------------------------------------------------------------------------- parsing
def parse_spec(text: str, name: str = "spec") -> Spec:
    # Notepad and Excel can save UTF-8 with a byte-order mark. Left in, it glues itself
    # to the first header and "title:" becomes an unknown header.
    text = text.lstrip("\ufeff")
    headers: dict[str, str] = {}
    lanes: list[str] = []
    lane_lines: list[int] = []
    nodes: list[Node] = []
    edges: list[Edge] = []
    section = "header"

    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue

        def fail(msg: str) -> None:
            raise SpecError(f"{name}:{lineno}: {msg}\n    {raw.rstrip()}")

        if line == "flow":
            if section == "flow":
                fail("'flow' appears twice")
            section = "flow"
            continue

        if section == "flow":
            label = None
            m = LABEL_RE.match(line)
            body = line
            if m:
                body, label = m.group(1), m.group(2).strip()
                if not label:
                    fail("empty [label]; drop the brackets or write the answer")
                if len(label) > MAX_EDGE_LABEL:
                    fail(f"a connection label is at most {MAX_EDGE_LABEL} characters")
            parts = [p.strip() for p in body.split("->")]
            if len(parts) < 2 or any(not p for p in parts):
                fail("expected 'from -> to', optionally followed by [label]")
            if label and len(parts) > 2:
                fail("a [label] belongs to a single arrow; split the chain into lines")
            for a, b in zip(parts, parts[1:]):
                edges.append(Edge(a, b, label, lineno, len(edges)))
            continue

        word = line.split(None, 1)[0]
        if word == "lane":
            lane = line[4:].strip()
            if not lane:
                fail("a lane needs a name: 'lane <who does this>'")
            if len(lane) > MAX_LANE:
                fail(f"a lane name is at most {MAX_LANE} characters")
            if lane in lanes:
                fail(f"lane {lane!r} is declared twice; put all its steps under one 'lane' line")
            lanes.append(lane)
            lane_lines.append(lineno)
            section = "lanes"
            continue

        m = NODE_RE.match(line)
        if m:
            kind, node_id, label = m.group(1), m.group(2), m.group(3).strip()
            if not lanes:
                fail("a step must come after a 'lane' line, so it is clear who does it")
            if not ID_RE.match(node_id):
                fail(f"id {node_id!r} may only use letters, digits, '-' and '_'")
            if any(n.id == node_id for n in nodes):
                fail(f"id {node_id!r} is used twice")
            if not label:
                fail(f"{kind} {node_id!r} has no label after the ':'")
            if len(label) > MAX_LABEL:
                fail(f"a label is at most {MAX_LABEL} characters; move the detail to improve:"
                     " or to the text around the diagram")
            nodes.append(Node(node_id, kind, label, len(lanes) - 1, lineno, len(nodes)))
            continue

        if word.lower() in ("improve:", "improve"):
            why = line.split(":", 1)[1].strip() if ":" in line else ""
            if not nodes or section != "lanes":
                fail("'improve:' must sit under the step it is about")
            if not why:
                fail("'improve:' needs a reason: what goes wrong here")
            target = nodes[-1]
            if target.kind not in ("step", "decision"):
                fail(f"'improve:' marks a step or decision, not a {target.kind}")
            if target.improve:
                fail(f"{target.id!r} already has an improve: line; merge them")
            target.improve = Improvement(why)
            continue

        # Field keys are matched in lower case: "Input:" and "input:" are the same field.
        key = line.split(":", 1)[0].strip().lower() if ":" in line else ""
        if key in STEP_FIELDS or key in FLAG_FIELDS:
            value = line.split(":", 1)[1].strip()
            if not nodes or section != "lanes":
                fail(f"'{key}:' must sit under the step it describes")
            target = nodes[-1]
            if not value:
                fail(f"'{key}:' is empty; drop the line or fill it in")
            if len(value) > MAX_FIELD:
                fail(f"'{key}:' is at most {MAX_FIELD} characters")
            if key in FLAG_FIELDS:
                if not target.improve:
                    fail(f"'{key}:' explains an improvement point; put it under an 'improve:' line")
                if getattr(target.improve, FLAG_FIELDS[key]) is not None:
                    fail(f"{target.id!r} already has '{key}:'; merge the lines")
                setattr(target.improve, FLAG_FIELDS[key], value)
            else:
                if STEP_FIELDS[key] in target.fields:
                    fail(f"{target.id!r} already has '{key}:'; merge the lines")
                target.fields[STEP_FIELDS[key]] = value
            continue
        if key and key not in HEADERS and section == "lanes" and NODE_RE.match(line) is None \
                and line.split(None, 1)[0].rstrip(":").lower() not in KINDS:
            fail(f"unknown field '{key}:' under a step; the fields are "
                 f"{', '.join(dict.fromkeys(STEP_FIELDS))}, and under improve: "
                 f"{', '.join(FLAG_FIELDS)}")

        if ":" in line and NODE_RE.match(line) is None and word.rstrip(":") in KINDS:
            fail(f"expected '{word.rstrip(':')} <id>: <label>'")
        if ":" in line:
            key, value = (s.strip() for s in line.split(":", 1))
            if section != "header":
                fail("headers (title:, source:, ...) go before the first 'lane' line")
            if key not in HEADERS:
                fail(f"unknown header {key!r}; expected one of {', '.join(HEADERS)}")
            if key in headers:
                fail(f"header {key!r} is given twice")
            if not value:
                fail(f"header {key!r} is empty")
            headers[key] = value
            continue
        fail("cannot read this line; expected a header, 'lane <name>', "
             "'<kind> <id>: <label>', 'improve: <why>', 'flow', or 'a -> b'")

    spec = Spec(headers, lanes, nodes, edges, name)
    _validate(spec, lane_lines)
    return spec


def _validate(spec: Spec, lane_lines: list[int]) -> None:
    name = spec.name
    for key in REQUIRED_HEADERS:
        if key not in spec.headers:
            raise SpecError(f"{name}: missing header '{key}:' (required: "
                            f"{', '.join(REQUIRED_HEADERS)}); it goes into the provenance block")
    if not spec.lanes:
        raise SpecError(f"{name}: no 'lane' lines; a process needs at least one actor")
    for i, lane in enumerate(spec.lanes):
        if not any(n.lane == i for n in spec.nodes):
            raise SpecError(f"{name}:{lane_lines[i]}: lane {lane!r} has no steps")
    ids = {n.id: n for n in spec.nodes}
    seen = set()
    for e in spec.edges:
        where = f"{name}:{e.line}"
        for end in (e.src, e.dst):
            if end not in ids:
                raise SpecError(f"{where}: unknown id {end!r} in the flow")
        if e.src == e.dst:
            raise SpecError(f"{where}: {e.src!r} connects to itself")
        if (e.src, e.dst) in seen:
            raise SpecError(f"{where}: {e.src} -> {e.dst} is listed twice")
        seen.add((e.src, e.dst))
    outs = {n.id: [e for e in spec.edges if e.src == n.id] for n in spec.nodes}
    ins = {n.id: [e for e in spec.edges if e.dst == n.id] for n in spec.nodes}
    if not any(n.kind == "start" for n in spec.nodes):
        raise SpecError(f"{name}: no 'start'; say where the process begins")
    if not any(n.kind == "end" for n in spec.nodes):
        raise SpecError(f"{name}: no 'end'; say where the process is finished")
    for n in spec.nodes:
        where = f"{name}:{n.line}"
        if n.kind == "start" and ins[n.id]:
            raise SpecError(f"{where}: start {n.id!r} has an incoming connection")
        if n.kind == "end" and outs[n.id]:
            raise SpecError(f"{where}: end {n.id!r} has an outgoing connection")
        if n.kind != "end" and not outs[n.id]:
            raise SpecError(f"{where}: {n.id!r} leads nowhere; connect it, or make it an end")
        if n.kind != "start" and not ins[n.id]:
            raise SpecError(f"{where}: nothing leads to {n.id!r}")
        if n.kind == "decision":
            labels = [e.label for e in outs[n.id]]
            if len(labels) < 2:
                raise SpecError(f"{where}: decision {n.id!r} needs at least two outcomes")
            if any(not lb for lb in labels):
                raise SpecError(f"{where}: every outcome of decision {n.id!r} needs a "
                                "[label], e.g. [ja] and [nei]")
            if len(set(labels)) != len(labels):
                raise SpecError(f"{where}: decision {n.id!r} has two outcomes with the same label")
    reached = set()
    stack = [n.id for n in spec.nodes if n.kind == "start"]
    while stack:
        cur = stack.pop()
        if cur in reached:
            continue
        reached.add(cur)
        stack.extend(e.dst for e in outs[cur])
    for n in spec.nodes:
        if n.id not in reached:
            raise SpecError(f"{name}:{n.line}: {n.id!r} cannot be reached from any start")


