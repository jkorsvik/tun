#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build a standalone scatter: one point per unit, two measures at once."""
from __future__ import annotations

import html
import math
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import i18n  # noqa: E402
import static_page  # noqa: E402
import tun_core  # noqa: E402
from static_page import decimals_of, fmt  # noqa: E402
from tun_core import NOT_STATED, die  # noqa: E402

TEMPLATE = ROOT / "templates" / "static-page.html"
STRINGS = "scatter"
MAX_POINTS, NAME_LIMIT, MAX_GROUPS = 120, 24, 5
W, H = 760, 470
PAD_L, PAD_R, PAD_T, PAD_B = 78, 28, 18, 62
PLOT_W, PLOT_H = W - PAD_L - PAD_R, H - PAD_T - PAD_B
DOT_R, TICKS, CHAR_W, LABEL_GAP = 5, 4, 7.4, 9
SHAPES = ("circle", "square", "triangle", "diamond", "cross")

SHAPE_CSS = """.sc-box{fill:none;stroke:var(--line);stroke-width:1}
.sc-grid{stroke:var(--rule);stroke-width:1}
.sc-tick{fill:var(--muted);font-size:14px;font-variant-numeric:tabular-nums}
.sc-axis-title{fill:var(--ink);font-size:14px;font-weight:600}
.sc-name{fill:var(--ink);font-size:14px}
.sc-fit{stroke:var(--muted);stroke-width:2;stroke-dasharray:6 4}
.sc-dot,.sc-c1{fill:var(--cat-1)}
.sc-c2{fill:var(--cat-2)}
.sc-c3{fill:var(--cat-3)}
.sc-c4{fill:var(--cat-4)}
.sc-c5{fill:var(--cat-5)}
.sc-c0{fill:var(--muted)}
.legend svg{width:18px;height:18px;min-width:0;flex:none;overflow:visible}"""


def coefficient(value: float, lang: str, t: dict) -> str:
    txt = f"{abs(value):.2f}".replace(".", "," if lang == "nb" else ".")
    return i18n.fill(t["minus"], value=txt) if value < 0 else (t["plus"][1:] if value == 0 else txt)


def span(values: list[float]) -> tuple[float, float]:
    low, high = min(values), max(values)
    air = (abs(low) * 0.1 or 1.0) if low == high else (high - low) * 0.06
    return low - air, high + air


def project(value: float, low: float, high: float, start: float, length: float) -> float:
    return start + (value - low) / (high - low) * length


def ticks(low: float, high: float) -> list[float]:
    raw = (high - low) / TICKS
    if raw <= 0:
        return [low]
    power = 10 ** math.floor(math.log10(raw))
    step = min((1, 2, 2.5, 5, 10), key=lambda m: abs(m * power - raw)) * power
    val = math.ceil(low / step) * step
    out = []
    while val <= high + step / 1000:
        out.append(round(val, 10))
        val += step
    return out


def least_squares(points: list[dict]) -> tuple[float, float, float] | None:
    n = len(points)
    if n < 3:
        return None
    mx, my = sum(p["x"] for p in points) / n, sum(p["y"] for p in points) / n
    sxx = sum((p["x"] - mx) ** 2 for p in points)
    if sxx == 0:
        return None
    sxy = sum((p["x"] - mx) * (p["y"] - my) for p in points)
    syy = sum((p["y"] - my) ** 2 for p in points)
    slope = sxy / sxx
    return (slope, my - slope * mx, 0.0) if syy == 0 else (slope, my - slope * mx, sxy / math.sqrt(sxx * syy))


def load(path: pathlib.Path, xcol: str, ycol: str, label_col: str, group_col: str) -> tuple[list[dict], int]:
    req = [(xcol, "--x-col"), (ycol, "--y-col"), (label_col, "--label"), (group_col, "--group")]
    rows, _ = static_page.load_rows(path, req)
    for col, flag in ((xcol, "--x-col"), (ycol, "--y-col")):
        if not tun_core.is_numeric_column(rows, col):
            die(f"{flag} names {col!r}, and that column is not numeric in every row.")
    points, skipped, seen = [], 0, set()
    for row in rows:
        name = str(row.get(label_col, "")).strip() if label_col else ""
        x, y = tun_core.to_number(row.get(xcol)), tun_core.to_number(row.get(ycol))
        if x is None or y is None or (label_col and not name):
            skipped += 1
            continue
        name = name or str(len(points) + 1)
        if name in seen:
            die(f"the name {name!r} appears twice in {label_col!r}.")
        seen.add(name)
        points.append({"label": name, "x": float(x), "y": float(y),
                       "group": str(row.get(group_col, "")).strip() if group_col else ""})
    return points, skipped


def shape_svg(shape: str, cx: float, cy: float, cls: str, *, with_coords: bool = True) -> str:
    xy = f' data-x="{cx:.2f}" data-y="{cy:.2f}"' if with_coords else ""
    attrs = f'class="{cls}"{xy}'
    if shape == "square":
        s = DOT_R * 1.7
        return f'<rect {attrs} x="{cx - s / 2:.2f}" y="{cy - s / 2:.2f}" width="{s:.2f}" height="{s:.2f}"/>'
    if shape == "triangle":
        return f'<polygon {attrs} points="{cx:.2f},{cy - DOT_R - 1:.2f} {cx - DOT_R - 1:.2f},{cy + DOT_R:.2f} {cx + DOT_R + 1:.2f},{cy + DOT_R:.2f}"/>'
    if shape == "diamond":
        r = DOT_R + 1
        return f'<polygon {attrs} points="{cx:.2f},{cy - r:.2f} {cx + r:.2f},{cy:.2f} {cx:.2f},{cy + r:.2f} {cx - r:.2f},{cy:.2f}"/>'
    if shape == "cross":
        a, b = DOT_R, DOT_R * 0.45
        return (f'<path {attrs} d="M{cx - a:.2f},{cy - b:.2f} L{cx + a:.2f},{cy - b:.2f} L{cx + a:.2f},{cy + b:.2f} L{cx - a:.2f},{cy + b:.2f} Z '
                f'M{cx - b:.2f},{cy - a:.2f} L{cx + b:.2f},{cy - a:.2f} L{cx + b:.2f},{cy + a:.2f} L{cx - b:.2f},{cy + a:.2f} Z"/>')
    return f'<circle {attrs} cx="{cx:.2f}" cy="{cy:.2f}" r="{DOT_R}"/>'


def drawing(points: list[dict], xcol: str, ycol: str, lang: str, t: dict,
            names: bool, trend: bool, groups: list[str]) -> tuple[str, tuple, int]:
    xs, ys = [p["x"] for p in points], [p["y"] for p in points]
    xlow, xhigh = span(xs)
    ylow, yhigh = span(ys)
    xdec, ydec = decimals_of(xs), decimals_of(ys)
    px = lambda val: project(val, xlow, xhigh, PAD_L, PLOT_W)

    def py(value: float) -> float:
        return PAD_T + PLOT_H - project(value, ylow, yhigh, 0, PLOT_H)

    out = [
        f'<svg viewBox="0 0 {W} {H}" role="img" aria-labelledby="sc-t sc-d">',
        f'<title id="sc-t">{html.escape(t["svg_title"])}</title>',
        f'<desc id="sc-d">{html.escape(i18n.fill(t["svg_desc"], n=len(points), x=xcol, y=ycol))}</desc>',
    ]
    for val in ticks(xlow, xhigh):
        x = px(val)
        out.append(f'<line class="sc-grid" x1="{x:.2f}" y1="{PAD_T}" x2="{x:.2f}" y2="{PAD_T + PLOT_H}"/>')
        out.append(f'<text class="sc-tick" x="{x:.2f}" y="{PAD_T + PLOT_H + 20}" text-anchor="middle">{html.escape(fmt(val, lang, xdec))}</text>')
    for val in ticks(ylow, yhigh):
        y = py(val)
        out.append(f'<line class="sc-grid" x1="{PAD_L}" y1="{y:.2f}" x2="{PAD_L + PLOT_W}" y2="{y:.2f}"/>')
        out.append(f'<text class="sc-tick" x="{PAD_L - 10}" y="{y + 5:.2f}" text-anchor="end">{html.escape(fmt(val, lang, ydec))}</text>')
    out.append(f'<rect class="sc-box" x="{PAD_L}" y="{PAD_T}" width="{PLOT_W}" height="{PLOT_H}"/>')
    out.append(f'<text class="sc-axis-title" x="{PAD_L + PLOT_W / 2:.2f}" y="{H - 16}" text-anchor="middle">{html.escape(xcol)}</text>')
    out.append(f'<text class="sc-axis-title" x="18" y="{PAD_T + PLOT_H / 2:.2f}" transform="rotate(-90 18 {PAD_T + PLOT_H / 2:.2f})" text-anchor="middle">{html.escape(ycol)}</text>')

    if trend and (fit := least_squares(points)):
        slope, intercept, _ = fit
        clamp_y = lambda v: max(PAD_T, min(PAD_T + PLOT_H, py(v)))
        out.append(f'<line class="sc-fit" x1="{px(xlow):.2f}" y1="{clamp_y(slope * xlow + intercept):.2f}" x2="{px(xhigh):.2f}" y2="{clamp_y(slope * xhigh + intercept):.2f}"/>')

    placed = [(px(p["x"]) - DOT_R - 2, py(p["y"]) - DOT_R - 2, DOT_R * 2 + 4, DOT_R * 2 + 4) for p in points]
    free = lambda bx: (PAD_L - 2 <= bx[0] and bx[0] + bx[2] <= PAD_L + PLOT_W + 2
                       and PAD_T - 2 <= bx[1] and bx[1] + bx[3] <= PAD_T + PLOT_H + 2
                       and not any(bx[0] < x + w and x < bx[0] + bx[2] and bx[1] < y + h and y < bx[1] + bx[3] for x, y, w, h in placed))

    degraded = 0
    for idx, p in enumerate(points, 1):
        cx, cy = px(p["x"]), py(p["y"])
        if groups:
            gi = groups.index(p["group"]) if p["group"] in groups else None
            cls, shp = (f"sc-dot sc-c{gi + 1}", SHAPES[gi % len(SHAPES)]) if gi is not None else ("sc-dot sc-c0", "circle")
        else:
            cls, shp = "sc-dot sc-c1", "circle"
        out.append(shape_svg(shp, cx, cy, cls))

        want = p["label"] if names else str(idx)
        for cand in ("right", "left", "above", "below", "number"):
            body = want if cand != "number" else str(idx)
            w = len(body) * CHAR_W + 2
            if cand == "right":
                box, anchor, tx, ty = (cx + DOT_R + LABEL_GAP, cy - 11, w, 16), "start", cx + DOT_R + LABEL_GAP, cy + 5
            elif cand == "left":
                box, anchor, tx, ty = (cx - DOT_R - LABEL_GAP - w, cy - 11, w, 16), "end", cx - DOT_R - LABEL_GAP, cy + 5
            elif cand == "above":
                box, anchor, tx, ty = (cx - w / 2, cy - DOT_R - 20, w, 16), "middle", cx, cy - DOT_R - 8
            elif cand == "below":
                box, anchor, tx, ty = (cx - w / 2, cy + DOT_R + 5, w, 16), "middle", cx, cy + DOT_R + 18
            else:
                box, anchor, tx, ty = (cx + DOT_R + 4, cy - 11, w, 16), "start", cx + DOT_R + 4, cy + 5
                degraded += 1
            if free(box) or cand == "number":
                placed.append(box)
                out.append(f'<text class="sc-name" x="{tx:.2f}" y="{ty:.2f}" text-anchor="{anchor}">{html.escape(body)}</text>')
                break
    out.append("</svg>")
    return "\n".join(out), (xlow, xhigh, ylow, yhigh, xdec, ydec), degraded


def main(argv: list[str] | None = None) -> int:
    ap = static_page.parser(__doc__)
    ap.add_argument("--x-col", default="")
    ap.add_argument("--y-col", default="")
    ap.add_argument("--label", default="")
    ap.add_argument("--group", default="")
    ap.add_argument("--labels", choices=("auto", "on", "off"), default="auto")
    ap.add_argument("--trend", action="store_true")
    args = ap.parse_args(argv)
    t = i18n.load(STRINGS, args.lang)
    lang = args.lang

    if not args.x_col or not args.y_col:
        die("--x-col and --y-col are both required.")
    if args.x_col == args.y_col:
        die(f"--x-col and --y-col are both {args.x_col!r}. A measure against itself is a straight line.")

    points, skipped = load(args.data, args.x_col, args.y_col, args.label, args.group)
    if len(points) < 3:
        die(f"{len(points)} unit(s) can be drawn; a scatter needs at least three.")
    if len(points) > MAX_POINTS:
        die(f"{len(points)} units is past the {MAX_POINTS}-point ceiling.")

    groups = sorted({p["group"] for p in points if p["group"]}) if args.group else []
    if len(groups) > MAX_GROUPS:
        die(f"--group {args.group!r} holds {len(groups)} groups and the seam carries {MAX_GROUPS} categorical colours.")

    names = {"auto": len(points) <= NAME_LIMIT, "on": True, "off": False}[args.labels]
    if args.labels == "on" and len(points) > NAME_LIMIT:
        die(f"--labels on with {len(points)} points exceeds the {NAME_LIMIT}-name budget.")

    drawn, (_xl, _xh, _yl, _yh, xdec, ydec), degraded = drawing(
        points, args.x_col, args.y_col, lang, t, names, args.trend, groups,
    )
    by_y = sorted(points, key=lambda p: p["y"])
    unique_places = len({(round(p["x"], 9), round(p["y"], 9)) for p in points})
    overlapping = len(points) - unique_places

    notes = [
        t["axes_note"],
        i18n.fill(t["labels_numbers"], n=len(points)) if degraded else {
            "on": t["labels_names"],
            "auto": t["labels_names"] if names else i18n.fill(t["labels_numbers"], n=len(points)),
            "off": t["labels_off"],
        }[args.labels],
    ]
    if args.trend and (fit := least_squares(points)):
        _, _, r = fit
        r_str = coefficient(r, lang, t)
        notes.append(i18n.fill(t["trend_on"], r=r_str, n=len(points)))
        notes.append(i18n.fill(t["trend_strong"] if abs(r) >= 0.7 else t["trend_weak"], r=r_str))
    if skipped:
        notes.append(i18n.fill(t["skipped"], n=skipped))

    summary = i18n.fill(
        t["summary_line"], n=len(points), x=args.x_col, y=args.y_col,
        xlow=fmt(min(p["x"] for p in points), lang, xdec), xhigh=fmt(max(p["x"] for p in points), lang, xdec),
        ylow=fmt(by_y[0]["y"], lang, ydec), yhigh=fmt(by_y[-1]["y"], lang, ydec),
        ytop=by_y[-1]["label"], ytopv=fmt(by_y[-1]["y"], lang, ydec),
        ybot=by_y[0]["label"], ybotv=fmt(by_y[0]["y"], lang, ydec),
    )
    if unique_places == 1:
        summary += " " + i18n.fill(t["summary_flat"], niff=unique_places)
    elif overlapping:
        summary += " " + i18n.fill(t["summary_overlap"], n=overlapping)

    legend_html = ""
    if groups:
        sw = "".join(
            f'<span><svg aria-hidden="true" viewBox="0 0 18 18">{shape_svg(SHAPES[i % len(SHAPES)], 9, 9, f"sc-dot sc-c{i + 1}", with_coords=False)}</svg>{html.escape(g)}</span>'
            for i, g in enumerate(groups)
        )
        legend_html = f'<div class="legend" role="group" aria-label="{html.escape(t["legend_group"])}">{sw}</div>'

    headers = [(t["col_no"], True), (t["col_label"], False),
               (i18n.fill(t["col_x"], x=args.x_col), True), (i18n.fill(t["col_y"], y=args.y_col), True)]
    if groups:
        headers.append((t["col_group"], False))
    trows = [
        f'<tr><td class="num">{i}</td><td>{html.escape(p["label"])}</td>'
        f'<td class="num">{html.escape(fmt(p["x"], lang, xdec))}</td>'
        f'<td class="num">{html.escape(fmt(p["y"], lang, ydec))}</td>'
        + (f'<td>{html.escape(p["group"] or "—")}</td>' if groups else "") + "</tr>"
        for i, p in enumerate(points, 1)
    ]
    main_html = "\n".join([
        static_page.figure_block(drawn, t["caption"], legend_html),
        f'  <p class="summary">{html.escape(summary)}</p>',
        f'  <ul class="notes">{"".join(f"<li>{html.escape(n)}</li>" for n in notes)}</ul>',
        static_page.table_section(t["head_table"], headers, trows, caption=t["table_caption"]),
    ])
    source = args.source or NOT_STATED
    data = static_page.finish_page(
        args, t,
        subtitle=i18n.fill(t["sub_line"], n=len(points), x=args.x_col, y=args.y_col),
        records_line=f"{len(points)} units, one point each",
        source_line=i18n.fill(t["source_line"], name=source, rows=len(points) + skipped),
        main_html=main_html,
        shape_css=SHAPE_CSS,
        template_path=TEMPLATE,
    )
    print(f"wrote {args.out} ({len(data) / 1024:.1f} KB, {len(points)} units)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
