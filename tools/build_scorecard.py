#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build a standalone scorecard: many measures, one period, with their targets and history."""
from __future__ import annotations

import html
import pathlib
import re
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
STRINGS = "scorecard"
MAX_KPIS, MAX_PERIODS, SPARK_PERIODS = 24, 36, 12
W, H, PAD = 240, 60, 6
DIRECTIONS = {"opp": "up", "up": "up", "ned": "down", "down": "down", "": ""}
STATUS_WORDS = {"green": "status_green", "amber": "status_amber", "red": "status_red"}
PERIOD = re.compile(r"^(\d{4})-(\d{2})$")
MONTH_NB = ("jan", "feb", "mar", "apr", "mai", "jun", "jul", "aug", "sep", "okt", "nov", "des")
MONTH_EN = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

SHAPE_CSS = """.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(19rem,100%),1fr));gap:1rem;margin:0}
.card{background:var(--panel);border:1px solid var(--line);border-radius:.5rem;padding:1rem 1.25rem;break-inside:avoid}
.card h2{margin:0;font-size:1rem;line-height:1.5rem;font-weight:600}
.card .unit{font-weight:400;color:var(--muted)}
.card .big{margin:.25rem 0 0;font-size:2rem;line-height:2.25rem;font-weight:600;font-variant-numeric:tabular-nums}
.card .when{margin:0;font-size:.875rem;line-height:1.5;color:var(--muted)}
.card .stale{margin:.25rem 0 0;font-size:.875rem;line-height:1.5;color:var(--bad-ink)}
.card .spark{display:block;width:100%;height:3.75rem;margin:.75rem 0 .25rem}
.spark-line{fill:none;stroke:var(--brand);stroke-width:2;stroke-linejoin:round;stroke-linecap:round}
.spark-dot{fill:var(--panel);stroke:var(--brand);stroke-width:1.8}
.spark-target{stroke:var(--muted);stroke-width:1.5;stroke-dasharray:4 3}
.card .spark-note{margin:0 0 .5rem;font-size:.875rem;line-height:1.5;color:var(--muted)}
.card dl{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:.25rem .75rem;margin:0;font-size:.875rem;line-height:1.5}
.card dt{color:var(--muted)}
.card dd{margin:0;text-align:right;font-variant-numeric:tabular-nums}
.card dd.s-green{color:var(--ok);font-weight:600}
.card dd.s-amber{color:var(--muted);font-weight:600}
.card dd.s-red{color:var(--bad-ink);font-weight:600}
.ln{width:1.25rem;height:0;border-top:2px solid var(--brand);display:inline-block}
.ln.dash{border-top:2px dashed var(--muted)}
.notes{color:var(--muted);font-size:.875rem}
td.latest{font-weight:600}
td.hole{color:var(--muted)}"""
DARK_CSS = """  :root:not([data-theme]) .spark-target{stroke:var(--palette-accent-light)}
  :root:not([data-theme]) .ln.dash{border-top-color:var(--palette-accent-light)}"""
PRINT_CSS = """  .cards{grid-template-columns:1fr 1fr}
  table{font-size:.75rem}"""


def period_label(period: str, lang: str) -> str:
    year, month = period.split("-")
    return f"{(MONTH_NB if lang == 'nb' else MONTH_EN)[int(month) - 1]} {year}"


def _month_before(period: str) -> str:
    y, m = int(period[:4]), int(period[5:7]) - 1
    return f"{y - 1:04d}-12" if m == 0 else f"{y:04d}-{m:02d}"


def signed_dec(value: float, lang: str, dec: int) -> str:
    if abs(value) < 10 ** (-dec) / 2:
        return fmt(0.0, lang, dec)
    return ("\u2212" if value < 0 else "+") + fmt(abs(value), lang, dec)


def ratio_to_target(latest: float, target: float, direction: str) -> float | None:
    if direction == "up":
        return None if target == 0 else latest / target
    if direction == "down":
        return None if latest == 0 else target / latest
    return None


def load(path: pathlib.Path, flags: dict[str, str], lower: set[str],
         units: dict[str, str]) -> tuple[list[dict], list[str], int]:
    req = [(flags[r], f"--{r}-col") for r in ("kpi", "period", "value") if flags[r]]
    rows, header = static_page.load_rows(path, req, coerce=False)
    series: dict[str, dict] = {}
    order: list[str] = []
    periods: set[str] = set()
    for i, row in enumerate(rows, 2):
        name = str(row.get(flags["kpi"]) or "").strip()
        if not name:
            continue
        pval = str(row.get(flags["period"]) or "").strip()
        m = PERIOD.match(pval)
        if not m or not 1 <= int(m.group(2)) <= 12:
            die(f"{path.name}:{i}: {pval!r} is not a period. Write it as YYYY-MM (2026-09).")
        value = tun_core.to_number(row.get(flags["value"]))
        if value is None:
            die(f"{path.name}:{i}: {flags['value']} is not a number.")
        target = tun_core.to_number(row.get(flags["target"])) if flags["target"] in header else None
        raw_dir = ""
        if flags["direction"] in header:
            word = str(row.get(flags["direction"]) or "").strip().lower()
            if word not in DIRECTIONS:
                die(f"{path.name}:{i}: {flags['direction']} is {word!r}. Write opp/ned or up/down.")
            raw_dir = DIRECTIONS[word]
        unit = str(row.get(flags["unit"]) or "").strip() if flags["unit"] in header else ""
        if name not in series:
            series[name] = {"name": name, "unit": "", "direction": "", "targets": {}, "values": {}, "order": []}
            order.append(name)
        entry = series[name]
        if pval in entry["values"]:
            die(f"{path.name}:{i}: {name} has two figures for {pval}.")
        entry["values"][pval] = float(value)
        entry["targets"][pval] = float(target) if target is not None else None
        entry["order"].append(pval)
        entry["unit"] = entry["unit"] or unit or units.get(name, "")
        entry["direction"] = entry["direction"] or raw_dir
        periods.add(pval)

    if not series:
        die(f"{path.name} has no row with a name in {flags['kpi']!r}")
    if len(order) > MAX_KPIS:
        die(f"{len(order)} measures is more than the {MAX_KPIS} this page can hold.")
    if len(periods) > MAX_PERIODS:
        die(f"{len(periods)} periods is more than the {MAX_PERIODS} this page can show.")
    for name in order:
        series[name]["unit"] = series[name]["unit"] or units.get(name, "")
    missing_unit = [n for n in order if not series[n]["unit"]]
    if missing_unit:
        die(f"{len(missing_unit)} measure(s) have no unit: {', '.join(missing_unit)}; pass --unit \"{missing_unit[0]}=prosent\".")
    for name in order:
        if name in lower:
            series[name]["direction"] = "down"
        series[name]["order"].sort()
    return [series[n] for n in order], sorted(periods), len(rows)


def sparkline(entry: dict, periods: list[str], lang: str, dec: int, t: dict) -> tuple[str, str]:
    shown = periods[-SPARK_PERIODS:]
    present = [(p, entry["values"][p]) for p in shown if p in entry["values"]]
    if not present:
        return "", ""
    vals = [v for _, v in present]
    targets = [entry["targets"].get(p) for p, _ in present if entry["targets"].get(p) is not None]
    target = targets[-1] if targets else None
    lo, hi = min(vals), max(vals)
    if target is not None:
        lo, hi = min(lo, target), max(hi, target)
    if lo == hi:
        lo, hi = lo - 1.0, hi + 1.0
    step = (W - 2 * PAD) / max(1, len(shown) - 1)
    x_of = lambda idx: PAD + idx * step
    y_of = lambda val: H - PAD - (val - lo) / (hi - lo) * (H - 2 * PAD)
    slug = re.sub(r"[^a-z0-9]+", "-", entry["name"].lower()).strip("-") or "kpi"

    parts = [
        f'<svg class="spark" viewBox="0 0 {W} {H}" role="img" aria-labelledby="s-{slug}-t" preserveAspectRatio="none">',
        f'<title id="s-{slug}-t">{html.escape(i18n.fill(t["svg_title"], kpi=entry["name"]))}</title>',
        f'<desc>{html.escape(i18n.fill(t["svg_desc"], kpi=entry["name"], values=", ".join(fmt(v, lang, dec) for v in vals)))}</desc>',
    ]
    if target is not None:
        parts.append(f'<line class="spark-target" x1="{PAD}" y1="{y_of(target):.1f}" x2="{W - PAD}" y2="{y_of(target):.1f}"/>')
    run: list[tuple[int, float]] = []
    runs: list[list[tuple[int, float]]] = []
    for idx, period in enumerate(shown):
        if period in entry["values"]:
            run.append((idx, entry["values"][period]))
        elif run:
            runs.append(run)
            run = []
    if run:
        runs.append(run)
    for seg in runs:
        for idx, val in seg:
            parts.append(f'<circle class="spark-dot" cx="{x_of(idx):.1f}" cy="{y_of(val):.1f}" r="2.2">'
                         f'<title>{html.escape(period_label(shown[idx], lang))}: {html.escape(fmt(val, lang, dec))}</title></circle>')
        if len(seg) > 1:
            parts.append(f'<polyline class="spark-line" points="{" ".join(f"{x_of(i):.1f},{y_of(v):.1f}" for i, v in seg)}"/>')
    parts.append("</svg>")
    sentence = i18n.fill(t["sparkline"], n=len(present), **{
        "from": period_label(present[0][0], lang), "to": period_label(present[-1][0], lang),
        "min": fmt(min(vals), lang, dec), "max": fmt(max(vals), lang, dec),
    })
    if target is not None:
        sentence += " " + i18n.fill(t["sparkline_target"], target=fmt(target, lang, dec))
    return "".join(parts), sentence


def stat_block(entry: dict, lang: str, dec: int, green: float | None, amber: float | None, t: dict) -> str:
    order = entry["order"]
    latest_p = order[-1]
    latest = entry["values"][latest_p]
    prev = order[-2] if len(order) > 1 else ""
    yoy_p = f"{int(latest_p[:4]) - 1:04d}-{latest_p[5:7]}"
    target = entry["targets"].get(latest_p)
    if target is None and entry["targets"]:
        target = next((v for v in reversed(list(entry["targets"].values())) if v is not None), None)

    change = "" if not prev else signed_dec(latest - entry["values"][prev], lang, dec)
    if prev and prev != _month_before(latest_p):
        change += f" ({period_label(prev, lang)})"
    yoy = entry["values"].get(yoy_p)
    gap = signed_dec(latest - target, lang, dec) if target is not None else ""
    ratio = ratio_to_target(latest, target, entry["direction"]) if target is not None else None
    status = ("" if ratio is None or green is None or amber is None
              else "green" if ratio >= green else "amber" if ratio >= amber else "red")
    if not entry["direction"]:
        verdict, status = t["no_direction"], ""
    elif target is None:
        verdict = t["no_target"]
    elif ratio is None:
        verdict = t["no_ratio"]
    elif not status:
        verdict = t["no_status"]
    else:
        verdict = t[STATUS_WORDS[status]]

    rows = [
        (t["card_change"], change or t["no_prev"]),
        (t["card_yoy"], signed_dec(latest - yoy, lang, dec) if yoy is not None else t["no_yoy"]),
        (t["card_target"], fmt(target, lang, dec) if target is not None else t["no_target"]),
        (t["card_gap"], gap or t["no_target"]),
        (t["card_status"], verdict),
    ]
    return "".join(
        f'<div><dt>{html.escape(k)}</dt><dd{" class=\"s-" + status + "\"" if k == t["card_status"] and status else ""}>{html.escape(v)}</dd></div>'
        for k, v in rows
    )


def main(argv: list[str] | None = None) -> int:
    ap = static_page.parser(__doc__)
    ap.add_argument("--kpi-col", default="KPI")
    ap.add_argument("--period-col", default="Periode")
    ap.add_argument("--value-col", default="Verdi")
    ap.add_argument("--target-col", default="Mal")
    ap.add_argument("--direction-col", default="Retning")
    ap.add_argument("--unit-col", default="Enhet")
    ap.add_argument("--unit", action="append", default=[], metavar="NAME=UNIT")
    ap.add_argument("--lower-is-better", default="", metavar="NAME,NAME")
    ap.add_argument("--green-at", type=float, default=None, metavar="RATIO")
    ap.add_argument("--amber-at", type=float, default=None, metavar="RATIO")
    args = ap.parse_args(argv)
    t = i18n.load(STRINGS, args.lang)
    lang = args.lang

    if (args.green_at is None) != (args.amber_at is None):
        die("status needs both --green-at and --amber-at, or neither.")
    if args.green_at is not None and args.amber_at is not None and args.amber_at > args.green_at:
        die(f"--amber-at ({args.amber_at}) is above --green-at ({args.green_at}).")

    units: dict[str, str] = {}
    for pair in args.unit:
        n, sep, u = pair.partition("=")
        if not sep or not n.strip() or not u.strip():
            die(f"--unit {pair!r} is not Name=unit.")
        units[n.strip()] = u.strip()
    lower = {n.strip() for n in args.lower_is_better.split(",") if n.strip()}
    entries, periods, row_count = load(args.data, {
        "kpi": args.kpi_col, "period": args.period_col, "value": args.value_col,
        "target": args.target_col, "direction": args.direction_col, "unit": args.unit_col,
    }, lower, units)

    cards = []
    for e in entries:
        dec = decimals_of([*e["values"].values(), *(v for v in e["targets"].values() if v is not None)])
        svg, sentence = sparkline(e, periods, lang, dec, t)
        cells = stat_block(e, lang, dec, args.green_at, args.amber_at, t)
        lp = e["order"][-1]
        stale = (f'  <p class="stale">{html.escape(i18n.fill(t["latest_elsewhere"], period=period_label(lp, lang)))}</p>\n'
                 if lp != periods[-1] else "")
        cards.append(
            f'<article class="card">\n  <h2>{html.escape(e["name"])}<span class="unit">, {html.escape(e["unit"])}</span></h2>\n'
            f'  <p class="big">{html.escape(fmt(e["values"][lp], lang, dec))}</p>\n'
            f'  <p class="when">{html.escape(t["card_latest"])} {html.escape(period_label(lp, lang))}</p>\n'
            f'{stale}  {svg}\n  <p class="spark-note">{html.escape(sentence)}</p>\n  <dl>{cells}</dl>\n</article>'
        )

    trows = []
    for e in entries:
        dec = decimals_of([*e["values"].values(), *(v for v in e["targets"].values() if v is not None)])
        pcells = "".join(
            f'<td class="num{" latest" if p == e["order"][-1] else ""}">{html.escape(fmt(e["values"][p], lang, dec))}</td>'
            if p in e["values"] else f'<td class="num hole">{html.escape(t["period_missing"])}</td>'
            for p in periods
        )
        tgt = next((v for v in reversed(list(e["targets"].values())) if v is not None), None)
        trows.append(
            f'<tr><th scope="row">{html.escape(e["name"])}<span class="unit">, {html.escape(e["unit"])}</span></th>'
            f'<td class="num target">{html.escape(fmt(tgt, lang, dec) if tgt is not None else t["no_target"])}</td>{pcells}</tr>'
        )

    notes = [t["note_direction"], *([t["note_bands"]] if args.green_at is None else []), t["note_scale"], t["note_hole"]]
    main_html = "\n".join([
        f'  <div class="cards">\n' + "\n".join(cards) + "\n  </div>",
        f'  <div class="legend"><span><i class="ln"></i>{html.escape(t["legend_series"])}</span>'
        f'<span><i class="ln dash"></i>{html.escape(t["legend_target"])}</span></div>',
        f'  <ul class="notes">{"".join(f"<li>{html.escape(n)}</li>" for n in notes)}</ul>',
        static_page.table_section(
            t["head_table"],
            [(t["col_kpi"], False), (t["col_target"], True), *((period_label(p, lang), True) for p in periods)],
            trows, caption=t["table_caption"],
        ),
    ])
    source_line = i18n.fill(t["source_line"], name=args.source or args.data.name, rows=row_count, kpis=len(entries))
    data = static_page.finish_page(
        args, t,
        subtitle=i18n.fill(t["sub_line"], n=len(entries), periods=len(periods),
                           **{"from": period_label(periods[0], lang), "to": period_label(periods[-1], lang)}),
        records_line=f"{row_count} rows, {len(periods)} periods",
        source_line=source_line,
        main_html=main_html,
        shape_css=SHAPE_CSS,
        dark_css=DARK_CSS,
        print_css=PRINT_CSS,
        max_width="86rem",
        template_path=TEMPLATE,
    )
    print(f"wrote {args.out} ({len(data) / 1024:.1f} KB, {len(entries)} measures)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
