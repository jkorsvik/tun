#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build a standalone Gantt: the plan, what actually happened, and the slip as a number."""
from __future__ import annotations

import datetime as dt
import html
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import i18n  # noqa: E402
import static_page  # noqa: E402
from tun_core import NOT_STATED, die  # noqa: E402

TEMPLATE = ROOT / "templates" / "static-page.html"
STRINGS = "gantt"
MAX_TASKS, MAX_LABEL = 28, 46
W, GUTTER, SLIPW, PAD_R, PAD_T, ROW_H, BAR_H = 820, 210, 74, 16, 60, 46, 9
PLOT_W = W - GUTTER - SLIPW - PAD_R
MONTH_NB = ("jan", "feb", "mar", "apr", "mai", "jun", "jul", "aug", "sep", "okt", "nov", "des")
MONTH_EN = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
STATE_KEY = {"late": "state_late", "early": "state_early", "ontime": "state_ontime",
             "running": "state_running", "notstarted": "state_notstarted"}

SHAPE_CSS = """.gt-grid{stroke:var(--rule);stroke-width:1}
.gt-tick,.gt-slip-head,.gt-today-label{fill:var(--muted);font-size:14px}
.gt-name{fill:var(--ink);font-size:14px}
.gt-slip{fill:var(--ink);font-size:14px;font-weight:600;font-variant-numeric:tabular-nums}
.gt-state{fill:var(--muted);font-size:14px;font-style:italic}
.gt-plan{fill:none;stroke:var(--brand);stroke-width:1.5;stroke-dasharray:4 3}
.gt-actual{fill:var(--brand)}
.gt-running{fill:var(--brand-soft);stroke:var(--brand);stroke-width:1.5;stroke-dasharray:3 2}
.gt-today{stroke:var(--muted);stroke-width:1.5;stroke-dasharray:2 3}"""


def parse_date(value: str, where: str) -> dt.date:
    try:
        return dt.date.fromisoformat(value.strip())
    except ValueError:
        die(f"{where}: {value!r} is not a date. Write it as YYYY-MM-DD.")


def fmt_date(day: dt.date, nb: bool) -> str:
    return f"{day.day:02d}.{day.month:02d}.{day.year}" if nb else f"{day.day} {MONTH_EN[day.month - 1]} {day.year}"


def state_of(row: dict) -> str:
    if not row["act_start"]:
        return "notstarted"
    if not row["act_end"]:
        return "running"
    slip = (row["act_end"] - row["plan_end"]).days
    return "late" if slip > 0 else ("early" if slip < 0 else "ontime")


def load(path: pathlib.Path, cols: dict[str, str]) -> tuple[list[dict], int]:
    req = [(name, f"--{role}") for role, name in cols.items() if name]
    rows, _ = static_page.load_rows(path, req, coerce=False)
    if bool(cols.get("actual-start")) != bool(cols.get("actual-end")):
        die("--actual-start and --actual-end go together.")

    parsed: list[dict] = []
    skipped = 0
    for i, row in enumerate(rows, 2):
        task = str(row.get(cols["task"]) or "").strip()
        if not task:
            skipped += 1
            continue
        if len(task) > MAX_LABEL:
            die(f"{path.name}:{i}: the task name is {len(task)} characters, past the {MAX_LABEL} ceiling.")
        ps = parse_date(str(row.get(cols["start"]) or ""), f"{path.name}:{i} start")
        pe = parse_date(str(row.get(cols["end"]) or ""), f"{path.name}:{i} end")
        if pe < ps:
            die(f"{path.name}:{i}: the planned end {pe} is before the planned start {ps}.")
        entry: dict = {"task": task, "plan_start": ps, "plan_end": pe, "act_start": None, "act_end": None}
        if cols.get("actual-start"):
            rs = str(row.get(cols["actual-start"]) or "").strip()
            re_ = str(row.get(cols["actual-end"]) or "").strip()
            if rs:
                entry["act_start"] = parse_date(rs, f"{path.name}:{i} actual start")
            if re_:
                entry["act_end"] = parse_date(re_, f"{path.name}:{i} actual end")
            if entry["act_end"] and not entry["act_start"]:
                die(f"{path.name}:{i}: the actual end is given but not the actual start.")
            if entry["act_start"] and entry["act_end"] and entry["act_end"] < entry["act_start"]:
                die(f"{path.name}:{i}: the actual end {entry['act_end']} is before the actual start {entry['act_start']}.")
        parsed.append(entry)
    if not parsed:
        die(f"no row in {path.name} has a task name and both planned dates.")
    if len(parsed) > MAX_TASKS:
        die(f"{len(parsed)} tasks is past the {MAX_TASKS}-row ceiling; use build_timeline.py.")
    return parsed, skipped


def main(argv: list[str] | None = None) -> int:
    ap = static_page.parser(__doc__)
    ap.add_argument("--task", required=True)
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    ap.add_argument("--actual-start", default="", metavar="COLUMN")
    ap.add_argument("--actual-end", default="", metavar="COLUMN")
    ap.add_argument("--today", default="", metavar="YYYY-MM-DD")
    args = ap.parse_args(argv)
    t = i18n.load(STRINGS, args.lang)
    nb = args.lang == "nb"
    months = MONTH_NB if nb else MONTH_EN

    today = parse_date(args.today, "--today") if args.today else None
    rows, skipped = load(args.data, {"task": args.task, "start": args.start, "end": args.end,
                                     "actual-start": args.actual_start, "actual-end": args.actual_end})
    rows.sort(key=lambda r: (r["plan_start"], r["plan_end"]))

    first = min([r["plan_start"] for r in rows] + [r["act_start"] for r in rows if r["act_start"]])
    last = max([r["plan_end"] for r in rows] + [r["act_end"] for r in rows if r["act_end"]] + ([today] if today else []))
    span = (last - first).days or 1
    px = lambda day: GUTTER + (day - first).days / span * PLOT_W

    height = PAD_T + ROW_H * len(rows) + 44
    svg = [f'<svg viewBox="0 0 {W} {height}" role="img" aria-labelledby="gt-t gt-d">',
           f'<title id="gt-t">{html.escape(t["svg_title"])}</title>',
           f'<desc id="gt-d">{html.escape(i18n.fill(t["svg_desc"], n=len(rows), first=fmt_date(first, nb), last=fmt_date(last, nb), plan=args.start))}</desc>']

    ticks: list[tuple[dt.date, str]] = []
    if span <= 84:
        d = first
        while d <= last:
            if d.weekday() == 0:
                ticks.append((d, f"{d.day}. {months[d.month - 1]}" if nb else f"{d.day} {months[d.month - 1]}"))
            d += dt.timedelta(days=1)
    if not ticks or len(ticks) > 14:
        ticks, m = [], first.replace(day=1)
        while m <= last:
            ticks.append((m, f"{months[m.month - 1]} {str(m.year)[2:]}"))
            m = (m.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    for day, label in ticks:
        x = px(day)
        svg.append(f'<line class="gt-grid" x1="{x:.2f}" y1="{PAD_T - 12}" x2="{x:.2f}" y2="{PAD_T + ROW_H * len(rows)}"/>')
        svg.append(f'<text class="gt-tick" x="{x:.2f}" y="{PAD_T - 18}" text-anchor="middle">{html.escape(label)}</text>')
    if today:
        x = px(today)
        svg.append(f'<line class="gt-today" x1="{x:.2f}" y1="{PAD_T - 12}" x2="{x:.2f}" y2="{PAD_T + ROW_H * len(rows)}"/>')
        svg.append(f'<text class="gt-today-label" x="{min(x + 5, W - PAD_R - 44):.2f}" y="{PAD_T - 46}">{html.escape(t["legend_today"])}</text>')

    late = running = notstarted = 0
    worst: tuple[int, str] | None = None
    for idx, row in enumerate(rows):
        cy = PAD_T + ROW_H * idx + ROW_H / 2
        plan_top, act_top = cy - BAR_H - 3, cy + 3
        svg.append(f'<text class="gt-name" x="{GUTTER - 12}" y="{cy + 4:.2f}" text-anchor="end">{html.escape(row["task"])}</text>')
        x1, x2 = px(row["plan_start"]), px(row["plan_end"])
        svg.append(f'<rect class="gt-plan" data-task="{html.escape(row["task"])}" x="{x1:.2f}" y="{plan_top:.2f}" width="{max(2.0, x2 - x1):.2f}" height="{BAR_H}"/>')
        state = state_of(row)
        if state == "notstarted":
            svg.append(f'<text class="gt-state" x="{x1 + 4:.2f}" y="{act_top + BAR_H - 1:.2f}">{html.escape(t["state_notstarted"])}</text>')
            notstarted += 1
        else:
            ax1, ax2 = px(row["act_start"]), px(row["act_end"] or today or last)
            cls = "gt-actual gt-running" if state == "running" else "gt-actual"
            svg.append(f'<rect class="{cls}" data-task="{html.escape(row["task"])}" x="{ax1:.2f}" y="{act_top:.2f}" width="{max(2.0, ax2 - ax1):.2f}" height="{BAR_H}"/>')
            running += int(state == "running")
        slip = (row["act_end"] - row["plan_end"]).days if row["act_start"] and row["act_end"] else None
        mark = ""
        if slip is not None:
            sign = "\u2212" if slip < 0 else ("+" if slip > 0 else "")
            mark = f"{sign}{abs(slip)}"
            if slip > 0:
                late += 1
                if worst is None or slip > worst[0]:
                    worst = (slip, row["task"])
        elif state == "running":
            mark = t["running_mark"]
        svg.append(f'<text class="gt-slip" x="{W - PAD_R}" y="{cy + 4:.2f}" text-anchor="end">{html.escape(mark)}</text>')
    svg.append(f'<text class="gt-slip-head" x="{W - PAD_R}" y="{PAD_T - 18}" text-anchor="end">{html.escape(t["col_slip"])}</text>')
    svg.append("</svg>")

    summary = i18n.fill(t["summary_line"], n=len(rows), late=late)
    summary += " " + (i18n.fill(t["summary_worst"], task=worst[1], days=worst[0]) if worst else t["summary_none_late"])
    if running or notstarted:
        summary += " " + i18n.fill(t["summary_open"], running=running, notstarted=notstarted)

    notes = [t["note_bars"], t["note_slip"], t["note_unfinished"], t["note_order"], t["note_dates"]]
    if skipped:
        notes.append(i18n.fill(t["skipped"], n=skipped))
    notes_html = "".join(f"<li>{html.escape(n)}</li>" for n in notes)

    trows = []
    for row in rows:
        slip = (row["act_end"] - row["plan_end"]).days if row["act_start"] and row["act_end"] else None
        sign = "" if not slip else ("\u2212" if slip < 0 else "+")
        trows.append(
            f"<tr><td>{html.escape(row['task'])}</td>"
            f'<td class="num">{html.escape(fmt_date(row["plan_start"], nb))}</td>'
            f'<td class="num">{html.escape(fmt_date(row["plan_end"], nb))}</td>'
            f'<td class="num">{html.escape(fmt_date(row["act_start"], nb)) if row["act_start"] else "–"}</td>'
            f'<td class="num">{html.escape(fmt_date(row["act_end"], nb)) if row["act_end"] else "–"}</td>'
            f'<td class="num">{html.escape(sign + str(abs(slip))) if slip is not None else "–"}</td>'
            f'<td>{html.escape(t[STATE_KEY[state_of(row)]])}</td></tr>'
        )
    main_html = "\n".join([
        static_page.figure_block("\n".join(svg), t["caption"]),
        f'  <p class="summary">{html.escape(summary)}</p>',
        f'  <ul class="notes">{notes_html}</ul>',
        static_page.table_section(
            t["head_table"],
            [(t["col_task"], False), (t["col_plan_start"], True), (t["col_plan_end"], True),
             (t["col_act_start"], True), (t["col_act_end"], True), (t["col_slip"], True), (t["col_state"], False)],
            trows,
            caption=t["table_caption"],
        ),
    ])
    source = args.source or NOT_STATED
    data = static_page.finish_page(
        args, t,
        subtitle=i18n.fill(t["sub_line"], n=len(rows), first=fmt_date(first, nb), last=fmt_date(last, nb)),
        records_line=f"{len(rows)} tasks, a planned and an actual bar per task",
        source_line=i18n.fill(t["source_line"], name=source, rows=len(rows) + skipped),
        main_html=main_html,
        shape_css=SHAPE_CSS,
        svg_min_width="51.25rem",
        max_width="62rem",
        template_path=TEMPLATE,
    )
    print(f"wrote {args.out} ({len(data) / 1024:.1f} KB, {len(rows)} tasks, {late} late)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
