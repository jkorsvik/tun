#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build a standalone timeline: one bar per row, positioned by its own start and end."""
from __future__ import annotations

import datetime as dt
import html
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import build_stamp  # noqa: E402
import i18n  # noqa: E402
import static_page  # noqa: E402
from tun_core import NOT_STATED, die  # noqa: E402

TEMPLATE = ROOT / "templates" / "static-page.html"
STRINGS = "timeline"
MAX_ROWS = 60
MAX_SPAN_DAYS = 365 * 40
W, LABEL_W, MAX_LABEL, PAD_R, AXIS_H, GROUP_H, ROW_H, BAR_H = 1000, 300, 34, 16, 30, 26, 30, 16
TICK_WORDS = {"days": "ticks_days", "weeks": "ticks_weeks",
              "months": "ticks_months", "quarters": "ticks_quarters"}
MONTH_NB = ("jan", "feb", "mar", "apr", "mai", "jun", "jul", "aug", "sep", "okt", "nov", "des")
MONTH_EN = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

SHAPE_CSS = """:root{--bar:var(--brand);--grid:var(--rule);--today:var(--bad-ink)}
.tl-grid{stroke:var(--grid);stroke-width:1}
.tl-tick,.tl-days{fill:var(--muted);font-size:14px}
.tl-task{fill:var(--ink);font-size:14px}
.tl-group{fill:var(--brand-dark);font-size:14px;font-weight:600}
.tl-bar{fill:var(--bar);rx:3}
.tl-band{fill:var(--brand-soft)}
.tl-today{stroke:var(--today);stroke-width:2;stroke-dasharray:4 3}
.tl-today-label{fill:var(--today);font-size:14px;font-weight:600}"""
DARK_CSS = """  :root:not([data-theme]){--bar:var(--palette-accent-light)}
  :root:not([data-theme]) .tl-group{fill:var(--brand)}"""


def parse_date(value: str, where: str) -> dt.date:
    try:
        return dt.date.fromisoformat(value.strip())
    except ValueError:
        die(f"{where}: {value!r} is not a date. Write it as YYYY-MM-DD (2026-10-24).")


def iso_date(day: dt.date, nb: bool) -> str:
    return f"{day.day:02d}.{day.month:02d}.{day.year}" if nb else f"{day.day} {MONTH_EN[day.month - 1]} {day.year}"


def load(path: pathlib.Path, cols: dict[str, str]) -> list[dict]:
    req = [(v, f"--{k}-col") for k, v in cols.items() if v]
    rows, _ = static_page.load_rows(path, req, coerce=False)
    parsed = []
    for i, row in enumerate(rows, 2):
        task = str(row.get(cols["task"]) or "").strip()
        if not task:
            continue
        start = parse_date(str(row.get(cols["start"]) or ""), f"{path.name}:{i} start")
        end = parse_date(str(row.get(cols["end"]) or ""), f"{path.name}:{i} end")
        if len(task) > MAX_LABEL:
            die(f"{path.name}:{i}: {task!r} is {len(task)} characters; past {MAX_LABEL} overlaps the bars.")
        if end < start:
            die(f"{path.name}:{i} ({task}): ends {end} before it starts {start}.")
        parsed.append({
            "task": task, "start": start, "end": end,
            "group": str(row.get(cols["group"]) or "").strip() if cols["group"] else "",
            "owner": str(row.get(cols["owner"]) or "").strip() if cols["owner"] else "",
            "status": str(row.get(cols["status"]) or "").strip() if cols["status"] else "",
        })
    if not parsed:
        die(f"{path.name} has no row with a name in {cols['task']!r}")
    if len(parsed) > MAX_ROWS:
        die(f"{len(parsed)} rows is more than the {MAX_ROWS} this drawing can hold without becoming unreadable.")
    return parsed


def tick_dates(start: dt.date, end: dt.date, unit: str) -> list[dt.date]:
    out: list[dt.date] = []
    if unit == "days":
        day = start
        while day <= end:
            out.append(day)
            day += dt.timedelta(days=1)
        return out
    if unit == "weeks":
        day = start - dt.timedelta(days=start.weekday())
        while day <= end:
            out.append(day)
            day += dt.timedelta(days=7)
        return out
    step = 1 if unit == "months" else 3
    year, month = start.year, (start.month if step == 1 else ((start.month - 1) // 3) * 3 + 1)
    while True:
        day = dt.date(year, month, 1)
        if day > end:
            return out
        out.append(day)
        month += step
        if month > 12:
            year, month = year + 1, month - 12


def tick_label(day: dt.date, unit: str, nb: bool) -> str:
    months = MONTH_NB if nb else MONTH_EN
    if unit == "days":
        return f"{day.day}. {months[day.month - 1]}" if nb else f"{day.day} {months[day.month - 1]}"
    if unit == "weeks":
        iso_y, week, _ = day.isocalendar()
        text = f"uke {week}" if nb else f"w{week}"
        return f"{text} {iso_y}" if week == 1 else text
    if unit == "months":
        return f"{months[day.month - 1]} {day.year}" if day.month == 1 else months[day.month - 1]
    return f"Q{(day.month - 1) // 3 + 1} {day.year}"


def draw(rows: list[dict], ticks: list[dt.date], unit: str, today: dt.date | None, t: dict) -> str:
    nb = t["html_lang"] == "nb"
    dom_start = min(min(r["start"] for r in rows), ticks[0] if ticks else rows[0]["start"])
    dom_end = max(max(r["end"] for r in rows), ticks[-1] if ticks else rows[0]["end"])
    span = max(1, (dom_end - dom_start).days)
    plot = W - LABEL_W - PAD_R
    x_of = lambda day: LABEL_W + (day - dom_start).days / span * plot

    order: list[str] = []
    per_group: dict[str, list[dict]] = {}
    for r in rows:
        per_group.setdefault(r["group"], []).append(r)
        if r["group"] not in order:
            order.append(r["group"])

    height = AXIS_H + sum(GROUP_H + ROW_H * len(per_group[g]) for g in order) + 18
    parts = [
        f'<svg viewBox="0 0 {W} {height}" role="img" aria-labelledby="tl-t tl-d" preserveAspectRatio="xMinYMin meet">',
        f'<title id="tl-t">{html.escape(t["svg_title"])}</title>',
        f'<desc id="tl-d">{html.escape(i18n.fill(t["svg_desc"], n=len(rows), **{"from": iso_date(dom_start, nb), "to": iso_date(dom_end, nb)}))}</desc>',
    ]
    spacing = plot / max(1, len(ticks) - 1) if len(ticks) > 1 else plot
    step = max(1, int(64 / spacing + 0.999)) if spacing else 1
    labelled = set(range(0, len(ticks), step))
    if len(ticks) > 1:
        last = len(ticks) - 1
        before = max((i for i in labelled if i < last), default=None)
        if before is not None and (last - before) < step:
            labelled.discard(before)
        labelled.add(last)
    for i, day in enumerate(ticks):
        tx = x_of(day)
        parts.append(f'<line class="tl-grid" x1="{tx:.1f}" y1="{AXIS_H - 6}" x2="{tx:.1f}" y2="{height - 8}"/>')
        if i in labelled:
            anchor = "start" if i == 0 else ("end" if i == len(ticks) - 1 else "middle")
            parts.append(f'<text class="tl-tick" x="{tx:.1f}" y="{AXIS_H - 12}" text-anchor="{anchor}">{html.escape(tick_label(day, unit, nb))}</text>')

    y = AXIS_H
    for group in order:
        if group:
            parts.append(f'<rect class="tl-band" x="0" y="{y}" width="{W}" height="{GROUP_H}"/>')
            parts.append(f'<text class="tl-group" x="8" y="{y + 18}">{html.escape(group)}</text>')
        y += GROUP_H
        for r in per_group[group]:
            x1, x2 = x_of(r["start"]), x_of(r["end"]) + plot / span
            parts.append(f'<text class="tl-task" x="8" y="{y + 20}">{html.escape(r["task"])}</text>')
            parts.append(
                f'<rect class="tl-bar" x="{x1:.1f}" y="{y + (ROW_H - BAR_H) / 2:.1f}" '
                f'width="{max(3.0, x2 - x1):.1f}" height="{BAR_H}"><title>{html.escape(r["task"])}: '
                f'{iso_date(r["start"], nb)} – {iso_date(r["end"], nb)}</title></rect>'
            )
            if x2 + 70 < W - PAD_R:
                parts.append(f'<text class="tl-days" x="{x2 + 6:.1f}" y="{y + 20}">{(r["end"] - r["start"]).days + 1}</text>')
            y += ROW_H

    if today is not None and dom_start <= today <= dom_end:
        tx = x_of(today)
        parts.append(f'<line class="tl-today" x1="{tx:.1f}" y1="{AXIS_H - 6}" x2="{tx:.1f}" y2="{height - 8}"/>')
        parts.append(f'<text class="tl-today-label" x="{tx:.1f}" y="{height - 5}" text-anchor="middle">{html.escape(t["legend_today"])}</text>')
    parts.append("</svg>")
    return "\n".join(parts)


def main(argv: list[str] | None = None) -> int:
    ap = static_page.parser(__doc__)
    ap.add_argument("--task-col", default="Task")
    ap.add_argument("--start-col", default="Start")
    ap.add_argument("--end-col", default="End")
    ap.add_argument("--group-col", default="Group")
    ap.add_argument("--owner-col", default="Owner")
    ap.add_argument("--status-col", default="Status")
    ap.add_argument("--today", default="")
    ap.add_argument("--no-today", action="store_true")
    args = ap.parse_args(argv)
    t = i18n.load(STRINGS, args.lang)
    nb = args.lang == "nb"

    rows = load(args.data, {"task": args.task_col, "start": args.start_col, "end": args.end_col,
                            "group": args.group_col, "owner": args.owner_col, "status": args.status_col})
    dom_start, dom_end = min(r["start"] for r in rows), max(r["end"] for r in rows)
    span_days = max(1, (dom_end - dom_start).days)
    if span_days > MAX_SPAN_DAYS:
        die(f"the rows span {span_days} days; split the window.")

    unit = "days" if span_days <= 45 else "weeks" if span_days <= 400 else "months" if span_days <= 1500 else "quarters"
    ticks = tick_dates(dom_start, dom_end, unit)
    today: dt.date | None = None
    if not args.no_today:
        if args.today:
            today = parse_date(args.today, "--today")
        elif (pinned := build_stamp.epoch()) is not None:
            today = dt.datetime.fromtimestamp(pinned, dt.timezone.utc).date()
        else:
            today = dt.date.today()

    legend_items = []
    if today is not None and dom_start <= today <= dom_end:
        legend_items.append(f'<span><i class="swatch" style="background:var(--today)"></i>{html.escape(t["legend_today"])}</span>')
    legend_items.append(f'<span><i class="swatch" style="background:var(--bar)"></i>{html.escape(t["legend_row"])}</span>')

    trows = [
        f"<tr><td>{html.escape(r['task'])}</td><td>{iso_date(r['start'], nb)}</td>"
        f"<td>{iso_date(r['end'], nb)}</td><td class=\"num\">{(r['end'] - r['start']).days + 1}</td>"
        f"<td>{html.escape(r['group'] or t['unknown'])}</td>"
        f"<td>{html.escape(r['owner'] or t['unknown'])}</td>"
        f"<td>{html.escape(r['status'] or t['unknown'])}</td></tr>"
        for r in rows
    ]
    main_html = "\n".join([
        static_page.figure_block(draw(rows, ticks, unit, today, t), t["caption"],
                                 f'<div class="legend">{"".join(legend_items)}</div>'),
        static_page.table_section(
            t["head_table"],
            [(t["col_task"], False), (t["col_start"], False), (t["col_end"], False),
             (t["col_days"], True), (t["col_group"], False), (t["col_owner"], False), (t["col_status"], False)],
            trows, caption=t["table_caption"],
        ),
    ])
    span_kw = {"from": iso_date(dom_start, nb), "to": iso_date(dom_end, nb)}
    source_line = i18n.fill(t["source_line"], name=args.source or args.data.name, rows=len(rows), **span_kw)
    data = static_page.finish_page(
        args, t,
        subtitle=i18n.fill(t["sub_line"], rows=len(rows), **span_kw),
        records_line=f"{len(rows)} rows on the timeline, {t[TICK_WORDS[unit]]}",
        source_line=source_line,
        main_html=main_html,
        shape_css=SHAPE_CSS,
        dark_css=DARK_CSS,
        svg_min_width="62.5rem",
        max_width="86rem",
        template_path=TEMPLATE,
    )
    print(f"wrote {args.out} ({len(data) / 1024:.1f} KB, {len(rows)} rows)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
