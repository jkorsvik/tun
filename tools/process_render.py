#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""SVG and standalone HTML renderer for process diagrams."""
from __future__ import annotations

import datetime as dt
import html
import math
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import build_stamp  # noqa: E402
import i18n  # noqa: E402
import tun_brand  # noqa: E402
import tun_tokens  # noqa: E402
from tun_tokens import strip_css_comments  # noqa: E402
from process_parse import (  # noqa: E402, F401
    ARROW_L, ARROW_W, BADGE_R, BASELINE, BUILT_BY, CORNER, FIT_CEILING,
    FIT_FLOOR, FONT, HEAD_PAD, HEX, LABEL_FONT, LANE_COLOURS, LINE_H, MARGIN,
    MIN_TEXT_PX, NUM_R, PILL_H, REPO, STRINGS, TEMPLATE,
    Edge, Improvement, LayoutError, Node, Spec, SpecError, T, use_lang,
)
from process_route import (  # noqa: E402, F401
    Box, Layout, Orient, Route, LR, TB, fmt, inset, text_span, wrap,
)

# --------------------------------------------------------------------------- render
def esc(text: str) -> str:
    """HTML-escape, and neutralise '{' so user text can never look like a {{TOKEN}}."""
    return html.escape(text, quote=True).replace("{", "&#123;").replace("}", "&#125;")


def corners(pts: list) -> list:
    """The points where a polyline really turns, plus both ends: repeated points and
    points it runs straight through are dropped. check_layout() rejects a route that has
    either, so this changes nothing in a sound drawing; it keeps the two drawing functions
    below from dividing by a zero length if one ever gets through."""
    out = [pts[0]]
    for p in pts[1:]:
        if abs(p[0] - out[-1][0]) <= 1e-6 and abs(p[1] - out[-1][1]) <= 1e-6:
            continue
        if len(out) >= 2:
            (ax, ay), (bx, by) = out[-2], out[-1]
            if (abs(ax - bx) <= 1e-6 and abs(bx - p[0]) <= 1e-6) or \
                    (abs(ay - by) <= 1e-6 and abs(by - p[1]) <= 1e-6):
                out[-1] = p
                continue
        out.append(p)
    return out


def rounded_path(pts: list) -> str:
    """An SVG path through screen points with every bend rounded by a quadratic curve.
    The curve's control point is the original corner, so the path still names every
    corner of the route: tools/verify_process_diagram.py rebuilds the polyline from it."""
    pts = corners(pts)
    d = [f"M{fmt(pts[0][0])} {fmt(pts[0][1])}"]
    for (ax, ay), (cx, cy), (bx, by) in zip(pts, pts[1:], pts[2:]):
        la, lb = abs(cx - ax) + abs(cy - ay), abs(bx - cx) + abs(by - cy)
        r = min(CORNER, la / 2, lb / 2)

        def toward(px: float, py: float, length: float) -> tuple:
            return (cx + (px - cx) * r / length, cy + (py - cy) * r / length)

        (x1, y1), (x2, y2) = toward(ax, ay, la), toward(bx, by, lb)
        d.append(f"L{fmt(x1)} {fmt(y1)} Q{fmt(cx)} {fmt(cy)} {fmt(x2)} {fmt(y2)}")
    d.append(f"L{fmt(pts[-1][0])} {fmt(pts[-1][1])}")
    return " ".join(d)


def arrowhead(pts: list) -> str:
    """A filled triangle whose tip is the route's last point, pointing along the last
    stretch. Drawn as its own shape rather than an SVG marker so it takes the line's
    highlight colour in every engine and prints the same."""
    (ax, ay), (bx, by) = corners(pts)[-2:]
    length = abs(bx - ax) + abs(by - ay)
    dx, dy = (bx - ax) / length, (by - ay) / length
    cx, cy = bx - dx * ARROW_L, by - dy * ARROW_L
    px, py = -dy * ARROW_W / 2, dx * ARROW_W / 2
    return (f"M{fmt(bx)} {fmt(by)} L{fmt(cx + px)} {fmt(cy + py)} "
            f"L{fmt(cx - px)} {fmt(cy - py)} Z")


def render_svg(spec: Spec, lay: Layout) -> str:
    """The only function that maps (u, v) to the screen: lay.orient.screen() (x = v, y = u
    for columns, x = u, y = v for rows).

    Output contract: every lane, connection and node is ONE line, starting with
    '<g class="lane', '<g class="edge"' or '<g class="node node-'. The text alternative
    does the same with '<li data-node='. tools/verify_process_diagram.py --mutation-check
    edits copies by those lines, and tests/test_process_diagram.py pins the counts. The
    columns drawing comes first in the page, so a mutation of the first such line breaks
    the drawing that shows by default."""
    o = lay.orient
    tb = o.name == "tb"
    pid = "pd" if tb else "pd-lr"            # ids, unique when the page carries both drawings
    sw, sh = lay.screen_w, lay.screen_h
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" class="pd pd-{o.name}{" on" if tb else ""}" '
        f'data-orient="{o.name}" width="{fmt(sw)}" '
        f'height="{fmt(sh)}" viewBox="0 0 {fmt(sw)} {fmt(sh)}" '
        f'role="img" aria-labelledby="{pid}-title {pid}-desc" font-size="{FONT}">',
        f'<title id="{pid}-title">{esc(spec.title)}</title>',
        f'<desc id="{pid}-desc">' + i18n.fill(
            T["svg_desc"], steps=i18n.plural(T, "n_steps", len(spec.nodes)),
            lanes=i18n.plural(T, "n_lanes", len(spec.lanes))) + '</desc>',
        f'<defs><filter id="{pid}-shadow" x="-10%" y="-20%" width="120%" height="150%">'
        '<feDropShadow dx="0" dy="2" stdDeviation="2.2" flood-opacity="0.22"/>'
        '</filter></defs>',
        '<g class="lanes">',
    ]
    body_top, body_h = MARGIN + lay.head_h, lay.height - 2 * MARGIN - lay.head_h
    for i, (name, (x1, x2)) in enumerate(zip(spec.lanes, lay.lane_bands)):
        ll = lay.lane_lines[i]
        head_h = lay.head_h - 8
        if tb:
            cx = (x1 + x2) / 2
            ty = MARGIN + 4 + (head_h - 4 - len(ll) * LINE_H) / 2 + 13.5
            band = (x1, body_top, x2 - x1, body_h)
            head = (x1 + 2, MARGIN, x2 - x1 - 4, head_h)
            stripe = (x1 + 2, MARGIN, x2 - x1 - 4, 4)
        else:
            # The lane's name sits in a column on the left, its colour stripe on the left edge.
            cx = MARGIN + 4 + (head_h - 4) / 2
            ty = (x1 + x2) / 2 - len(ll) * LINE_H / 2 + 13.5
            band = (body_top, x1, body_h, x2 - x1)
            head = (MARGIN, x1 + 2, head_h, x2 - x1 - 4)
            stripe = (MARGIN, x1 + 2, 4, x2 - x1 - 4)
        tspans = "".join(f'<tspan x="{fmt(cx)}" dy="{0 if j == 0 else LINE_H}">{esc(t)}</tspan>'
                         for j, t in enumerate(ll))
        rect = lambda r: (f'x="{fmt(r[0])}" y="{fmt(r[1])}" '  # noqa: E731
                          f'width="{fmt(r[2])}" height="{fmt(r[3])}"')
        out.append(
            f'<g class="lane {lane_class(i)}" data-lane="{i}">'
            f'<rect class="lane-band" {rect(band)}/>'
            f'<rect class="lane-head" {rect(head)} rx="8"/>'
            f'<rect class="lane-stripe" {rect(stripe)} rx="2"/>'
            f'<text class="lane-name" x="{fmt(cx)}" y="{fmt(ty)}" text-anchor="middle" '
            f'font-weight="700">{tspans}</text></g>')
    out.append('</g>')
    out.append('<g class="edges">')
    for r in lay.routes:
        pts = [o.screen(u, v) for u, v in r.points]
        label = ""
        if r.edge.label:
            u1, v1, u2, v2 = r.label_rect
            (x1, y1), (x2, y2) = o.screen(u1, v1), o.screen(u2, v2)
            label = (f'<g class="edge-label"><rect class="pill" x="{fmt(x1)}" y="{fmt(y1)}" '
                     f'width="{fmt(x2 - x1)}" height="{fmt(y2 - y1)}" rx="{fmt(PILL_H / 2)}"/>'
                     f'<text x="{fmt((x1 + x2) / 2)}" y="{fmt(y1 + PILL_H / 2 + BASELINE * LABEL_FONT)}" text-anchor="middle" '
                     f'font-size="{LABEL_FONT}">{esc(r.edge.label)}</text></g>')
        loop = ' data-loop="1"' if r.loop else ""
        out.append(
            f'<g class="edge" data-from="{esc(r.edge.src)}" data-to="{esc(r.edge.dst)}"{loop}>'
            f'<path class="edge-line" d="{rounded_path(pts)}"/>'
            f'<path class="edge-arrow" d="{arrowhead(pts)}"/>{label}</g>')
    out.append('</g>')
    out.append('<g class="nodes">')
    for node_id in lay.order:
        n = spec.node(node_id)
        b = lay.boxes[node_id]
        bx0, by0 = o.screen(b.u, b.v)
        w, h = o.screen(b.du, b.dv)
        if b.kind == "decision" and tb:
            pts = (f"{HEX},0 {fmt(w - HEX)},0 {fmt(w)},{fmt(h / 2)} {fmt(w - HEX)},{fmt(h)} "
                   f"{HEX},{fmt(h)} 0,{fmt(h / 2)}")
        elif b.kind == "decision":
            # The points stick out across the flow, as in columns: here that is up and down.
            pts = (f"0,{HEX} {fmt(w / 2)},0 {fmt(w)},{HEX} {fmt(w)},{fmt(h - HEX)} "
                   f"{fmt(w / 2)},{fmt(h)} 0,{fmt(h - HEX)}")
        if b.kind == "decision":
            shape = f'<polygon class="node-shape" points="{pts}" filter="url(#{pid}-shadow)"/>'
        else:
            rx = min(h / 2, 24) if b.kind in ("start", "end") else 6
            shape = (f'<rect class="node-shape" width="{fmt(w)}" height="{fmt(h)}" '
                     f'rx="{fmt(rx)}" filter="url(#{pid}-shadow)"/>')
        left, right = text_span(o.text_kind(b.kind), w)
        tx = (left + right) / 2
        first = (h - len(b.lines) * LINE_H) / 2 + 13.5
        # A space ends every line but the last, and the step number. SVG does not draw
        # it, but a screen reader and a speech-input user read the words apart:
        # "spørsmålet og", not "spørsmåletog" (axe label-content-name-mismatch).
        last = len(b.lines) - 1
        tspans = "".join(f'<tspan x="{fmt(tx)}" dy="{0 if j == 0 else LINE_H}">{esc(t)}'
                         f'{" " if j < last else ""}</tspan>' for j, t in enumerate(b.lines))
        nx = inset(o.text_kind(b.kind)) + NUM_R + 2
        number = (f'<g class="step-no"><circle cx="{fmt(nx)}" cy="{fmt(h / 2)}" r="{NUM_R}"/>'
                  f'<text x="{fmt(nx)}" y="{fmt(h / 2 + BASELINE * LABEL_FONT)}" text-anchor="middle" '
                  f'font-size="{LABEL_FONT}" font-weight="700">{b.number} </text></g>')
        tip = f"{b.number}. {n.label}" + (f" ({T['flag']} {b.flag}: {n.improve.text})"
                                          if n.improve else "")
        badge = ""
        if b.flag:
            # On the top right corner of the outline.
            bx = w - HEX if b.kind == "decision" and tb else w
            by = HEX if b.kind == "decision" and not tb else 0
            # A sibling of the node, not a child: the node is a button, and its name already
            # says "Forbedringspunkt {flag}". A bare digit inside it would not match the name.
            badge = (f'<g class="flag-badge" data-node="{esc(node_id)}" data-lane="{b.lane}" '
                     f'aria-hidden="true" transform="translate({fmt(bx0)} {fmt(by0)})">'
                     f'<circle cx="{fmt(bx)}" cy="{fmt(by)}" r="{BADGE_R}"/>'
                     f'<text x="{fmt(bx)}" y="{fmt(by + BASELINE * LABEL_FONT)}" text-anchor="middle" font-size="{LABEL_FONT}" '
                     f'font-weight="700">{b.flag}</text></g>')
        classes = f"node node-{b.kind} {lane_class(b.lane)}" + (" flagged" if b.flag else "")
        out.append(
            f'<g class="{classes}" data-node="{esc(node_id)}" data-lane="{b.lane}" '
            f'transform="translate({fmt(bx0)} {fmt(by0)})"><title>{esc(tip)}</title>{shape}'
            f'{number}<text class="node-label" x="{fmt(tx)}" y="{fmt(first)}" '
            f'text-anchor="middle">{tspans}</text></g>{badge}')
    out.append('</g>')
    out.append('</svg>')
    return "\n".join(out)


def size_css(*lays: Layout) -> str:
    """Per drawing, how far the page may shrink and grow it (see FIT_FLOOR, FIT_CEILING)."""
    return "\n".join(f".pd-{lay.orient.name}{{max-width:{fmt(math.floor(lay.screen_w * FIT_CEILING))}px;"
                     f"min-width:{fmt(math.ceil(lay.screen_w * FIT_FLOOR))}px}}" for lay in lays)


def lane_class(i: int) -> str:
    """Role colours cycle through LANE_COLOURS classes; the template maps each to a token."""
    return f"c{i % LANE_COLOURS}"


def step_ref(spec: Spec, lay: Layout, node_id: str, lane: bool = True) -> str:
    n, b = spec.node(node_id), lay.boxes[node_id]
    return (f"{b.number}. {T['q_open']}{esc(n.label)}{T['q_close']}"
            + (f" ({esc(spec.lanes[n.lane])})" if lane else ""))


def render_text_alternative(spec: Spec, lay: Layout) -> str:
    """Every step, per lane, in flow order, with where each one leads. This is what a
    screen reader reads, what the SharePoint preview can show, and what prints last."""
    nodes = {n.id: n for n in spec.nodes}
    lane_name = spec.lanes

    def target(e: Edge) -> str:
        t = nodes[e.dst]
        return f"{T['q_open']}{esc(t.label)}{T['q_close']} ({esc(lane_name[t.lane])})"

    parts = []
    for li, lane in enumerate(spec.lanes):
        items = [i for i in lay.order if nodes[i].lane == li]
        parts.append(f'<h3>{esc(lane)}</h3>\n<ol class="lane-steps">')
        for node_id in items:
            n = nodes[node_id]
            outs = [e for e in spec.edges if e.src == node_id]
            b = lay.boxes[node_id]
            stop = "" if n.label.rstrip()[-1:] in ".?!:" else "."
            body = f'<strong>{T[n.kind]} {b.number}:</strong> {esc(n.label)}{stop}'
            if n.kind == "decision":
                branches = "".join(
                    f'<li data-from="{esc(e.src)}" data-to="{esc(e.dst)}">{T["if"]} {T["q_open"]}{esc(e.label)}{T["q_close"]}: '
                    f'{T["next"].lower()} {target(e)}.</li>' for e in outs)
                body += f'\n  <ul class="branches">{branches}</ul>'
            elif outs:
                nexts = f' {T["and"]} '.join(
                    f'<span data-from="{esc(e.src)}" data-to="{esc(e.dst)}">{target(e)}'
                    + (f' [{esc(e.label)}]' if e.label else "") + '</span>' for e in outs)
                body += f' {T["next"]} {nexts}.'
            if n.improve:
                body += (f'\n  <p class="flag-note">{T["flag"]} {b.flag}: '
                         f'{esc(n.improve.text)}</p>')
            parts.append(f'<li data-node="{esc(node_id)}">{body}</li>')
        parts.append('</ol>')
    return "\n".join(parts)


def facts(rows: list) -> str:
    """A <dl> of (term, html) rows, skipping empty ones."""
    items = "".join(f'<div><dt>{t}</dt><dd>{d}</dd></div>' for t, d in rows if d)
    return f'<dl class="facts">{items}</dl>' if items else ""


def show_in_flow(node_id: str) -> str:
    return (f'<p class="card-actions"><button type="button" class="show-in-flow" '
            f'data-node="{esc(node_id)}">{T["show"]}</button></p>')


def render_steps(spec: Spec, lay: Layout) -> str:
    """One card per step, in reading order: what the spec says about it, where it leads
    and where it comes from. The detail panel in «Flyt» shows a copy of the same card."""
    cards = []
    for node_id in lay.order:
        n, b = spec.node(node_id), lay.boxes[node_id]
        outs = [e for e in spec.edges if e.src == node_id]
        ins = [e for e in spec.edges if e.dst == node_id]
        nexts = "<br>".join(step_ref(spec, lay, e.dst) + (f' [{esc(e.label)}]' if e.label else "")
                            for e in outs)
        prevs = "<br>".join(step_ref(spec, lay, e.src) + (f' [{esc(e.label)}]' if e.label else "")
                            for e in ins)
        rows = [(T["role"], esc(spec.lanes[n.lane]))]
        rows += [(T[k], esc(n.fields[k])) for k in ("description", "input", "output",
                                                     "tool", "duration") if k in n.fields]
        rows += [(T["from"], prevs), (T["to"], nexts)]
        flag = ""
        if n.improve:
            extra = "".join(f'<p><strong>{T[k]}:</strong> {esc(getattr(n.improve, k))}</p>'
                            for k in ("problem", "proposal") if getattr(n.improve, k))
            flag = (f'<div class="card-flag"><p><span class="badge">{b.flag}</span> '
                    f'<strong>{T["flag"]} {b.flag}:</strong> {esc(n.improve.text)}</p>{extra}</div>')
        cards.append(
            f'<article class="card step-card {lane_class(n.lane)}" id="step-{esc(node_id)}" '
            f'data-node="{esc(node_id)}">'
            f'<header class="card-head"><span class="num">{b.number}</span>'
            f'<h3>{esc(n.label)}</h3></header>'
            f'<p class="card-kind">{T[n.kind]}</p>{facts(rows)}{flag}{show_in_flow(node_id)}'
            '</article>')
    return '<div class="cards">\n' + "\n".join(cards) + '\n</div>'


def render_roles(spec: Spec, lay: Layout) -> str:
    """Per role: its steps in order, and every hand-off into and out of the lane."""
    nodes = {n.id: n for n in spec.nodes}
    cards = []
    for li, lane in enumerate(spec.lanes):
        mine = [i for i in lay.order if nodes[i].lane == li]
        steps = "".join(f'<li data-step="{esc(i)}">{step_ref(spec, lay, i, lane=False)}</li>'
                        for i in mine)
        handins = [e for e in spec.edges if nodes[e.dst].lane == li and nodes[e.src].lane != li]
        handouts = [e for e in spec.edges if nodes[e.src].lane == li and nodes[e.dst].lane != li]

        def handoffs(edges: list) -> str:
            if not edges:
                return f'<p class="none">{T["none"]}</p>'
            return "<ul>" + "".join(
                f'<li data-from="{esc(e.src)}" data-to="{esc(e.dst)}">{step_ref(spec, lay, e.src)} '
                f'→ {step_ref(spec, lay, e.dst)}' + (f' [{esc(e.label)}]' if e.label else "")
                + "</li>" for e in edges) + "</ul>"

        cards.append(
            f'<section class="card role-card {lane_class(li)}" data-lane="{li}">'
            f'<header class="card-head"><span class="dot" aria-hidden="true"></span>'
            f'<h3>{esc(lane)}</h3></header>'
            f'<p class="card-kind">{i18n.plural(T, "n_steps", len(mine))} · '
            f'{i18n.fill(T["role_in"], n=len(handins))} · '
            f'{i18n.fill(T["role_out"], n=len(handouts))}</p>'
            f'<h4>{T["steps"]}</h4><ul class="role-steps">{steps}</ul>'
            f'<h4>{T["handins"]}</h4>{handoffs(handins)}'
            f'<h4>{T["handouts"]}</h4>{handoffs(handouts)}</section>')
    return '<div class="cards">\n' + "\n".join(cards) + '\n</div>'


def render_flags(spec: Spec, lay: Layout) -> str:
    """Each improvement point with the step it belongs to, the problem and the proposal."""
    flagged = [i for i in lay.order if lay.boxes[i].flag]
    if not flagged:
        return f'<p class="none">{T["noflags"]}</p>'
    items = []
    for i in flagged:
        n, b = spec.node(i), lay.boxes[i]
        rows = [(T["step"], step_ref(spec, lay, i))]
        rows += [(T[k], esc(getattr(n.improve, k))) for k in ("problem", "proposal")
                 if getattr(n.improve, k)]
        items.append(
            f'<li class="card flag-card" data-flag="{b.flag}" data-node="{esc(i)}">'
            f'<header class="card-head"><span class="badge">{b.flag}</span>'
            f'<h3>{esc(n.improve.text)}</h3></header>{facts(rows)}{show_in_flow(i)}</li>')
    return '<ol class="cards flag-list">\n' + "\n".join(items) + '\n</ol>'


def render_chips(spec: Spec) -> str:
    chips = [f'<button type="button" class="chip" data-lane="" aria-pressed="true">'
             f'{T["all"]}</button>']
    chips += [f'<button type="button" class="chip {lane_class(i)}" data-lane="{i}" '
              f'aria-pressed="false"><span class="dot" aria-hidden="true"></span>{esc(lane)}</button>'
              for i, lane in enumerate(spec.lanes)]
    return "".join(chips)


def build_timestamp() -> str:
    """Local time, or SOURCE_DATE_EPOCH (the reproducible-builds convention) in UTC."""
    return build_stamp.local()


def render_html(spec: Spec, lay: Layout, spec_name: str, lang: str = i18n.DEFAULT_LANG,
                lr: Layout | None = None, *, favicon=None, no_tun_hint=False) -> str:
    """The page. lay is the columns drawing, which shows without the script and in print;
    lr, when given, is the rows drawing the script may switch to. Cards, roles and the text
    version come from lay; both layouts number the steps the same way."""
    use_lang(lang)
    # auto_dark: this artefact follows the operating system's theme with no script, no
    # storage and no toggle, so a reader whose OS is dark gets a dark diagram instead of
    # a white page at midnight. The diagram's own role ramp has a dark counterpart in the
    # template; the palette it sits on comes from theme-dark.css.
    token_css, token_source = tun_tokens.load_token_css(palette=spec.headers.get("palette"),
                                                        auto_dark=True)
    n_flags = sum(1 for b in lay.boxes.values() if b.flag)
    counts = (f"{len(spec.nodes)} steps, {len(spec.edges)} connections, "
              f"{len(spec.lanes)} lanes, {n_flags} flagged")
    meta = (f"{i18n.plural(T, 'n_steps', len(spec.nodes))} · "
            f"{i18n.plural(T, 'n_lanes', len(spec.lanes))}"
            + (f" · {i18n.plural(T, 'n_flags', n_flags)}" if n_flags else ""))
    description = spec.headers.get("description", "")
    subs = {
        "ARTIFACT_TITLE": esc(spec.title),
        "TITLE": esc(spec.title),
        "DESCRIPTION": f'<p class="lede">{esc(description)}</p>' if description else "",
        "META": esc(meta),
        "SOURCE_DESCRIPTION": esc(spec.headers["source"]),
        "BUILD_TIMESTAMP": esc(build_timestamp()),
        "REQUESTED_BY": esc(spec.headers["requested-by"]),
        "BUILT_BY": BUILT_BY,
        "SPEC_NAME": esc(spec_name),
        "COUNTS": counts,
        "PALETTE": esc(tun_tokens.provenance_label(token_source)),
        "TOKEN_CSS": strip_css_comments(token_css),
        "SVG": render_svg(spec, lay) + ("\n" + render_svg(spec, lr) if lr else ""),
        "PD_SIZES": size_css(*([lay, lr] if lr else [lay])),
        "CHIPS": render_chips(spec),
        "STEPS": render_steps(spec, lay),
        "ROLES": render_roles(spec, lay),
        "FLAGS": render_flags(spec, lay),
        "TEXT_ALTERNATIVE": render_text_alternative(spec, lay),
    }
    template = i18n.apply(tun_brand.apply(TEMPLATE.read_text(encoding="utf-8"),
                         favicon=favicon, no_hint=no_tun_hint,
                         palette=spec.headers.get("palette")), T)
    wanted = set(re.findall(r"\{\{([A-Z0-9_]+)\}\}", template))
    if wanted != set(subs):
        raise SystemExit(f"error: template and builder disagree on placeholders: "
                         f"template only {sorted(wanted - set(subs))}, "
                         f"builder only {sorted(set(subs) - wanted)}")
    # One pass, so a value can never be re-scanned for placeholders.
    return re.sub(r"\{\{([A-Z0-9_]+)\}\}", lambda m: subs[m.group(1)], template)

