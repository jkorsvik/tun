#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The interval chart: date & numeric scales, middle marks, sweep-line overlap, sorting, refusals, layout, and mutations."""
from __future__ import annotations

import contextlib
import csv
import datetime as dt
import io
import json
import os
import pathlib
import re
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import (  # noqa: E402
    ROOT,
    Suite,
    call_builder,
    call_mutated,
    check_en_clean,
    check_svg_layout,
    has_playwright,
    num,
    table_rows,
)
from verify_standalone_core import check_self_contained  # noqa: E402

EXAMPLE = ROOT / "examples" / "63-interval-chart"
DATA = EXAMPLE / "belegg.csv"
PAGE = EXAMPLE / "intervall.html"

BAR_RE = re.compile(
    r'<rect class="iv-bar" data-label="([^"]*)" data-start="([^"]*)" '
    r'data-end="([^"]*)" data-mid="([^"]*)" x="([-\d.]+)" y="[-\d.]+" width="([-\d.]+)"'
)
MID_RE = re.compile(
    r'<circle class="iv-mid" data-label="([^"]*)" data-start="([^"]*)" '
    r'data-end="([^"]*)" data-mid="([^"]*)" cx="([-\d.]+)" cy="[-\d.]+" r="[-\d.]+"'
)
NAME_RE = re.compile(r'<text class="iv-name" x="[-\d.]+" y="[-\d.]+" text-anchor="end">([^<]*)</text>')
SPAN_RE = re.compile(r'<text class="iv-span" x="[-\d.]+" y="[-\d.]+" text-anchor="end">([^<]*)</text>')
TICK_RE = re.compile(r'<text class="iv-tick" x="([-\d.]+)" y="[-\d.]+" text-anchor="middle">([^<]*)</text>')
PEAK_RE = re.compile(r'<line class="iv-peak-guide" data-peak="(\d+)" x1="([-\d.]+)"')


def build_args(data: pathlib.Path, out: pathlib.Path, *extra: str,
               lang: str = "nb", with_mid: bool = True, with_group: bool = True) -> list[str]:
    argv = [
        "--data", str(data), "--label", "Enhet", "--start", "Start", "--end", "Slutt",
        "--title", "Drifts- og prosjektvinduer i 2. kvartal 2026",
        "--source", "Syntetisk eksempeldata (belegg.csv)",
        "--requested-by", "Driftskontoret", "--lang", lang, "--out", str(out),
    ]
    if with_mid:
        argv += ["--mid", "Topp"]
    if with_group:
        argv += ["--group", "Gruppe"]
    return argv + list(extra)


def own_sweep_peak(intervals: list[tuple[float, float]]) -> tuple[int, float]:
    events = sorted([(s, 0) for s, _ in intervals] + [(e, 1) for _, e in intervals])
    active = peak = 0
    peak_at = intervals[0][0]
    for pos, kind in events:
        active += 1 if kind == 0 else -1
        if active > peak:
            peak, peak_at = active, pos
    return peak, peak_at


def own_overlap_counts(intervals: list[tuple[float, float]]) -> list[int]:
    return [
        sum(1 for j, (sj, ej) in enumerate(intervals) if j != i and si <= ej and sj <= ei)
        for i, (si, ei) in enumerate(intervals)
    ]


def main() -> int:
    s = Suite()
    with DATA.open(newline="", encoding="utf-8-sig") as fh:
        raw = list(csv.DictReader(fh, delimiter=";"))
    rows = [
        {
            "label": r["Enhet"],
            "group": r["Gruppe"],
            "start": dt.date.fromisoformat(r["Start"]),
            "mid": dt.date.fromisoformat(r["Topp"]),
            "end": dt.date.fromisoformat(r["Slutt"]),
        }
        for r in raw
    ]
    for r in rows:
        r["span"] = (r["end"] - r["start"]).days
    intervals = [(float(r["start"].toordinal()), float(r["end"].toordinal())) for r in rows]
    for r, ov in zip(rows, own_overlap_counts(intervals)):
        r["overlaps"] = ov
    peak_want, peak_ord = own_sweep_peak(intervals)
    peak_day = dt.date.fromordinal(int(peak_ord))
    rows_by_start = sorted(rows, key=lambda r: (r["start"], r["end"], r["label"]))
    first_d = min(r["start"] for r in rows)
    last_d = max(r["end"] for r in rows)
    total_days = (last_d - first_d).days

    with tempfile.TemporaryDirectory() as raw_dir:
        work = pathlib.Path(raw_dir)
        out = work / "intervall.html"
        done = call_builder("build_interval_chart", build_args(DATA, out))
        s.chk(done.returncode == 0, "the builder exits 0 on belegg.csv", done.stderr[-250:])
        page = out.read_text(encoding="utf-8")

        # 1. Structure, script-free, self-contained, and byte-identical pinned example
        s.chk(out.read_bytes() == PAGE.read_bytes(), "pinned rebuild matches committed intervall.html byte for byte")
        s.chk("<script" not in page.lower() and check_self_contained(page)[0], "page is script-free and self-contained")

        bars = BAR_RE.findall(page)
        mids = MID_RE.findall(page)
        names = NAME_RE.findall(page)
        spans = SPAN_RE.findall(page)
        s.eq("one bar, middle mark, name and span per row",
             (len(bars), len(mids), len(names), len(spans)), (len(rows),) * 4)
        s.eq("bars ordered by default --order start", [b[0] for b in bars], [r["label"] for r in rows_by_start])
        s.eq("middle marks carry matching labels and ISO data-* attributes",
             [(m[0], m[1], m[2], m[3]) for m in mids],
             [(r["label"], r["start"].isoformat(), r["end"].isoformat(), r["mid"].isoformat()) for r in rows_by_start])

        # 2. Independent SVG coordinate calibration from domain endpoints
        bar_map = {b[0]: (float(b[4]), float(b[5])) for b in bars}
        mid_map = {m[0]: float(m[4]) for m in mids}
        x0 = min(x for x, _ in bar_map.values())
        x1_max = max(x + w for x, w in bar_map.values())
        k = (x1_max - x0) / total_days
        s.chk(all(abs(bar_map[r["label"]][0] - (x0 + (r["start"] - first_d).days * k)) <= 0.15 for r in rows),
              "every bar starts at exact px(start)")
        s.chk(all(abs(bar_map[r["label"]][1] - max(2.0, r["span"] * k)) <= 0.15 for r in rows),
              "every bar width equals max(2.0, span * k)")
        s.chk(all(abs(mid_map[r["label"]] - (x0 + (r["mid"] - first_d).days * k)) <= 0.15 for r in rows),
              "every middle circle sits at exact px(mid)")

        # Point interval check (span == 0)
        point_row = next(r for r in rows if r["span"] == 0)
        s.chk(abs(bar_map[point_row["label"]][1] - 2.0) <= 0.05
              and abs(mid_map[point_row["label"]] - bar_map[point_row["label"]][0]) <= 0.15,
              "single-day point interval renders cleanly at px(start) with 2 px bar and centered mark")

        # 3. Sweep-line peak guide, executive summary, sort-order & mid-column declarations
        pm = PEAK_RE.search(page)
        s.chk(pm is not None and int(pm.group(1)) == peak_want
              and abs(float(pm.group(2)) - (x0 + (peak_day - first_d).days * k)) <= 0.15,
              f"peak overlap guide marks {peak_want} at {peak_day}")
        s.chk(f"Høyest samtidig belegg er {peak_want} enheter ved {peak_day.strftime('%d.%m.%Y')}" in page,
              "executive summary states exact peak concurrency and peak date")
        s.chk("hentet fra kolonnen Topp" in page and "sortert etter start, tidligst øverst" in page,
              "page states both the explicit --mid column and the vertical sort order")

        # Right-aligned printed spans
        want_spans = [
            f"{r['start'].strftime('%d.%m')} \u2013 {r['end'].strftime('%d.%m')} \u00b7 {r['span']} d"
            for r in rows_by_start
        ]
        s.eq("every right-aligned span prints start – end · days", spans, want_spans)

        # 4. Complete backing HTML table verification
        tbl = table_rows(page)
        want_tbl = [
            [
                r["label"],
                r["group"],
                r["start"].strftime("%d.%m.%Y"),
                r["mid"].strftime("%d.%m.%Y"),
                r["end"].strftime("%d.%m.%Y"),
                f"{r['span']} dag" if r["span"] == 1 else f"{r['span']} dager",
                str(r["overlaps"]),
            ]
            for r in rows_by_start
        ]
        s.eq("backing table matches every cell (unit, group, start, mid, end, span, overlaps)", tbl, want_tbl)

        # 5. Omitted --mid (automatic midpoint) & omitted --group
        out_auto = work / "auto_mid.html"
        r_auto = call_builder("build_interval_chart", build_args(DATA, out_auto, with_mid=False, with_group=False))
        s.chk(r_auto.returncode == 0, "omitted --mid and --group exits 0", r_auto.stderr[-200:])
        auto_page = out_auto.read_text(encoding="utf-8")
        auto_bars = {b[0]: (float(b[4]), float(b[5])) for b in BAR_RE.findall(auto_page)}
        auto_mid_matches = MID_RE.findall(auto_page)
        auto_mids = {m[0]: float(m[4]) for m in auto_mid_matches}
        auto_mid_iso = {m[0]: m[3] for m in auto_mid_matches}
        auto_tbl = {c[0]: c for c in table_rows(auto_page)}
        ax0 = min(x for x, _ in auto_bars.values())
        ak = (max(x + w for x, w in auto_bars.values()) - ax0) / total_days
        s.chk(all(
            abs(auto_mids[r["label"]] - (ax0 + ((r["start"] - first_d).days + r["span"] // 2) * ak)) <= 0.15
            and auto_mid_iso[r["label"]] == (r["start"] + dt.timedelta(days=r["span"] // 2)).isoformat()
            and auto_tbl[r["label"]][2] == (r["start"] + dt.timedelta(days=r["span"] // 2)).strftime("%d.%m.%Y")
            for r in rows),
            "omitted --mid aligns SVG cx, data-mid and table date on exact integer midpoint day (including odd spans)")
        s.chk(any(abs(auto_mids[r["label"]] - mid_map[r["label"]]) > 2.0 for r in rows),
              "automatic midpoint visibly differs from explicit asymmetric Topp marks")
        s.chk("(start + slutt) / 2" in auto_page and "hentet fra kolonnen" not in auto_page,
              "omitted --mid explicitly states midpoint was computed")
        s.chk(all(len(c) == 6 for c in table_rows(auto_page)), "omitted --group produces 6-column table")

        # Dedicated odd-day auto-midpoint agreement across cx, data-mid, --order mid, and backing table
        odd_csv = work / "odd_mid.csv"
        odd_csv.write_text(
            "Enhet;Start;Slutt\n"
            "TreDager;2026-05-01;2026-05-04\n"
            "EnDagTidlig;2026-05-01;2026-05-02\n"
            "EnDagSen;2026-05-02;2026-05-03\n",
            encoding="utf-8",
        )
        odd_out = work / "odd_mid.html"
        r_odd = call_builder("build_interval_chart", [
            "--data", str(odd_csv), "--label", "Enhet", "--start", "Start", "--end", "Slutt",
            "--order", "mid", "--title", "Oddetall midtpunkt", "--out", str(odd_out),
        ])
        odd_page = odd_out.read_text(encoding="utf-8")
        odd_bars = {b[0]: (float(b[4]), float(b[5])) for b in BAR_RE.findall(odd_page)}
        odd_mids = MID_RE.findall(odd_page)
        odd_tbl = table_rows(odd_page)
        ox0 = min(x for x, _ in odd_bars.values())
        ok = (max(x + w for x, w in odd_bars.values()) - ox0) / 3.0
        # TreDager: 2026-05-01 + 3//2 = 2026-05-02; EnDagTidlig: 2026-05-01; EnDagSen: 2026-05-02
        # Sorted by (mid, start, label): EnDagTidlig (05-01), TreDager (05-02, start 05-01), EnDagSen (05-02, start 05-02)
        s.chk(r_odd.returncode == 0
              and [m[0] for m in odd_mids] == ["EnDagTidlig", "TreDager", "EnDagSen"]
              and [m[3] for m in odd_mids] == ["2026-05-01", "2026-05-02", "2026-05-02"]
              and [r[2] for r in odd_tbl] == ["01.05.2026", "02.05.2026", "02.05.2026"]
              and abs(float(odd_mids[1][4]) - (ox0 + 1.0 * ok)) <= 0.15
              and abs(float(odd_mids[1][4]) - float(odd_mids[2][4])) <= 0.05,
              "odd-day auto-midpoint agrees 100% between SVG cx, data-mid, --order mid, and table")

        # 6. All four --order modes produce exact distinct permutations and state their rule
        order_rules = {
            "start": ("sortert etter start", [r["label"] for r in rows_by_start]),
            "span": ("sortert etter lengde", [r["label"] for r in sorted(rows, key=lambda r: (-r["span"], r["start"], r["label"]))]),
            "mid": ("sortert etter midtpunkt", [r["label"] for r in sorted(rows, key=lambda r: (r["mid"], r["start"], r["label"]))]),
            "name": ("sortert etter navn", [r["label"] for r in sorted(rows, key=lambda r: r["label"])]),
        }
        seen_orders: set[tuple[str, ...]] = set()
        for mode_name, (phrase, want_labels) in order_rules.items():
            o_path = work / f"order_{mode_name}.html"
            res = call_builder("build_interval_chart", build_args(DATA, o_path, "--order", mode_name))
            txt = o_path.read_text(encoding="utf-8")
            got_svg = [b[0] for b in BAR_RE.findall(txt)]
            got_tbl = [c[0] for c in table_rows(txt)]
            seen_orders.add(tuple(got_svg))
            s.chk(res.returncode == 0 and got_svg == want_labels and got_tbl == want_labels and phrase in txt,
                  f"--order {mode_name} sorts bars & table and states rule")
        s.eq("all four --order modes yield four distinct row orders", len(seen_orders), 4)

        # 7. Continuous numeric mode (with --unit, explicit --mid, omitted --mid, and disjoint intervals)
        num_csv = work / "vakter.csv"
        num_csv.write_text(
            "Enhet;Start;Midt;Slutt\n"
            "Morgenvakt;7.5;10.0;14.5\n"
            "Dagvakt;9.0;13.5;17.0\n"
            "Overlappstest;12.0;12.0;12.0\n"
            "Kveldsvakt;13.0;18.0;21.5\n",
            encoding="utf-8",
        )
        num_out = work / "num.html"
        r_num = call_builder("build_interval_chart", [
            "--data", str(num_csv), "--label", "Enhet", "--start", "Start", "--end", "Slutt",
            "--mid", "Midt", "--unit", "t", "--title", "Vaktvinduer per skift",
            "--source", "Syntetisk vaktplan", "--requested-by", "Drift", "--out", str(num_out),
        ])
        s.chk(r_num.returncode == 0, "numeric mode with --unit exits 0", r_num.stderr[-200:])
        num_page = num_out.read_text(encoding="utf-8")
        ticks = [(float(x), num(lbl)) for x, lbl in TICK_RE.findall(num_page)]
        slope = (ticks[-1][1] - ticks[0][1]) / (ticks[-1][0] - ticks[0][0])
        intercept = ticks[0][1] - slope * ticks[0][0]
        num_bars = {b[0]: (float(b[4]), float(b[5])) for b in BAR_RE.findall(num_page)}
        num_mids = {m[0]: float(m[4]) for m in MID_RE.findall(num_page)}
        num_spec = [("Morgenvakt", 7.5, 10.0, 14.5), ("Dagvakt", 9.0, 13.5, 17.0),
                    ("Overlappstest", 12.0, 12.0, 12.0), ("Kveldsvakt", 13.0, 18.0, 21.5)]
        s.chk(all(abs(intercept + slope * num_bars[n][0] - st) <= 0.1
                  and abs(intercept + slope * num_mids[n] - md) <= 0.1
                  for n, st, md, _en in num_spec),
              "numeric mode tick scale matches every bar start and middle circle")
        num_pk = PEAK_RE.search(num_page)
        s.chk(num_pk is not None and int(num_pk.group(1)) == 3
              and abs(intercept + slope * float(num_pk.group(2)) - 12.0) <= 0.1
              and "3 enheter ved 12,0" in num_page and "7,0 t" in num_page and "felles tallakse" in num_page,
              "numeric mode computes exact peak concurrency (3 at 12,0) and formats --unit t")

        num_auto = work / "num_auto.html"
        call_builder("build_interval_chart", [
            "--data", str(num_csv), "--label", "Enhet", "--start", "Start", "--end", "Slutt",
            "--unit", "t", "--title", "Vaktvinduer", "--out", str(num_auto),
        ])
        na_page = num_auto.read_text(encoding="utf-8")
        na_mids = {m[0]: float(m[4]) for m in MID_RE.findall(na_page)}
        na_ticks = [(float(x), num(lbl)) for x, lbl in TICK_RE.findall(na_page)]
        nslope = (na_ticks[-1][1] - na_ticks[0][1]) / (na_ticks[-1][0] - na_ticks[0][0])
        nint = na_ticks[0][1] - nslope * na_ticks[0][0]
        s.chk(all(abs(nint + nslope * na_mids[n] - (st + en) / 2.0) <= 0.1 for n, st, _md, en in num_spec),
              "numeric mode without --mid computes exact (start + end) / 2")

        disj_csv = work / "disj.csv"
        disj_csv.write_text("Enhet;Start;Slutt\nA;1;3\nB;5;8\nC;10;12\n", encoding="utf-8")
        disj_out = work / "disj.html"
        call_builder("build_interval_chart", [
            "--data", str(disj_csv), "--label", "Enhet", "--start", "Start", "--end", "Slutt",
            "--title", "Uten overlapp", "--out", str(disj_out),
        ])
        disj_page = disj_out.read_text(encoding="utf-8")
        s.chk(PEAK_RE.search(disj_page) is None and "Ingen enheter overlapper" in disj_page
              and all(c[-1] == "0" for c in table_rows(disj_page)),
              "non-overlapping intervals omit peak guide and report 0 overlaps")

        # 7b. Numeric tick precision ([0, 2], [0, 10], [5, 5]), date boundaries, year < 1000, JSON 0, tie-breaking
        for tag, csv_txt, want_vals in (
            ("0_2", "Enhet;Start;Slutt\nA;0;2\n", [0.0, 0.5, 1.0, 1.5, 2.0]),
            ("0_10", "Enhet;Start;Slutt\nA;0;10\n", [0.0, 2.5, 5.0, 7.5, 10.0]),
            ("5_5", "Enhet;Start;Slutt\nA;5;5\n", [4.0, 4.5, 5.0, 5.5, 6.0]),
        ):
            t_csv = work / f"ticks_{tag}.csv"
            t_csv.write_text(csv_txt, encoding="utf-8")
            t_out = work / f"ticks_{tag}.html"
            r_t = call_builder("build_interval_chart", [
                "--data", str(t_csv), "--label", "Enhet", "--start", "Start", "--end", "Slutt",
                "--title", f"T {tag}", "--out", str(t_out),
            ])
            t_page = t_out.read_text(encoding="utf-8")
            raw_ticks = TICK_RE.findall(t_page)
            lbls = [lbl for _, lbl in raw_ticks]
            vals = [num(lbl) for _, lbl in raw_ticks]
            xs = [float(x) for x, _ in raw_ticks]
            eq_spaced = len(xs) == 5 and all(abs((xs[i + 1] - xs[i]) - (xs[1] - xs[0])) <= 0.05 for i in range(4))
            s.chk(r_t.returncode == 0 and len(lbls) == 5 and len(set(lbls)) == 5
                  and vals == want_vals and eq_spaced,
                  f"numeric ticks for [{tag.replace('_', ', ')}] are 5 distinct exact labels matching coordinates",
                  f"lbls={lbls!r}")

        for tag, csv_txt in (
            ("0001-01-01 single-day", "Enhet;Start;Slutt\nStartTid;0001-01-01;0001-01-01\n"),
            ("9999-12-01..9999-12-31", "Enhet;Start;Slutt\nSluttMnd;9999-12-01;9999-12-31\n"),
            ("9999-12-31 single-day", "Enhet;Start;Slutt\nSluttDag;9999-12-31;9999-12-31\n"),
        ):
            d_csv = work / f"edge_{tag.replace(' ', '_').replace('.', '_')}.csv"
            d_csv.write_text(csv_txt, encoding="utf-8")
            d_out = work / f"edge_{tag.replace(' ', '_').replace('.', '_')}.html"
            r_d = call_builder("build_interval_chart", [
                "--data", str(d_csv), "--label", "Enhet", "--start", "Start", "--end", "Slutt",
                "--title", tag, "--out", str(d_out),
            ])
            s.chk(r_d.returncode == 0 and len(BAR_RE.findall(d_out.read_text(encoding="utf-8"))) == 1,
                  f"date boundary {tag} builds cleanly (exit 0, no ValueError)", r_d.stderr[-150:])

        for tag, csv_txt, want_span_yr in (
            ("0500-01-01 long cross-year", "Enhet;Start;Slutt\nTidlig;0500-01-01;0501-02-15\nOverlapp;0500-06-10;0501-01-20\n", "01.01.0500"),
            ("0500-11-01 short cross-year", "Enhet;Start;Slutt\nTidlig;0500-11-01;0501-02-15\nOverlapp;0500-12-10;0501-01-20\n", "01.11.0500"),
        ):
            y500_csv = work / f"year500_{tag.split()[0]}.csv"
            y500_csv.write_text(csv_txt, encoding="utf-8")
            y500_out = work / f"year500_{tag.split()[0]}.html"
            r_y500 = call_builder("build_interval_chart", [
                "--data", str(y500_csv), "--label", "Enhet", "--start", "Start", "--end", "Slutt",
                "--title", f"År 500 {tag}", "--out", str(y500_out),
            ])
            y500_page = y500_out.read_text(encoding="utf-8")
            y500_spans = SPAN_RE.findall(y500_page)
            y500_ticks = [lbl for _, lbl in TICK_RE.findall(y500_page)]
            s.chk(r_y500.returncode == 0
                  and all(".0 " not in sp and not sp.endswith(".0") for sp in y500_spans)
                  and any(want_span_yr in sp and "0501" in sp for sp in y500_spans)
                  and all(not tk.endswith(" 0") for tk in y500_ticks)
                  and any("0500" in tk for tk in y500_ticks) and any("0501" in tk for tk in y500_ticks),
                  f"{tag} formatting uses 4-digit years with no .0 truncation",
                  f"spans={y500_spans!r} ticks={y500_ticks!r}")

        zero_json = work / "zero_vals.json"
        zero_json.write_text(json.dumps([
            {"Enhet": "Nullstart", "Start": 0, "Midt": 0, "Slutt": 4},
            {"Enhet": 0, "Start": 0.0, "Midt": 1.0, "Slutt": 2.0},
        ]), encoding="utf-8")
        zero_out = work / "zero_vals.html"
        r_zero = call_builder("build_interval_chart", [
            "--data", str(zero_json), "--label", "Enhet", "--start", "Start", "--end", "Slutt",
            "--mid", "Midt", "--title", "JSON nullverdier", "--out", str(zero_out),
        ])
        zero_page = zero_out.read_text(encoding="utf-8") if r_zero.returncode == 0 else ""
        s.chk(r_zero.returncode == 0 and {b[0] for b in BAR_RE.findall(zero_page)} == {"Nullstart", "0"},
              "JSON input with 0 and 0.0 values (including label 0) is accepted cleanly", r_zero.stderr[-150:])

        tie_csv = work / "tie.csv"
        tie_csv.write_text("Enhet;Start;Slutt\nBeta;1;5\nAlfa;1;5\n", encoding="utf-8")
        tie_summaries = []
        for ord_mode in ("start", "span", "mid", "name"):
            tie_out = work / f"tie_{ord_mode}.html"
            call_builder("build_interval_chart", [
                "--data", str(tie_csv), "--label", "Enhet", "--start", "Start", "--end", "Slutt",
                "--order", ord_mode, "--title", "Lik lengde", "--out", str(tie_out),
            ])
            tie_summaries.append("Lengst er Alfa" in tie_out.read_text(encoding="utf-8")
                                 and "kortest er Alfa" in tie_out.read_text(encoding="utf-8"))
        s.chk(all(tie_summaries), "longest/shortest tie-breaking by label is deterministic across all --order modes")

        # 8. Hostile <script>&" escaping
        hostile_csv = work / "hostile.csv"
        hostile_csv.write_text(
            'Enhet;Gruppe;Start;Slutt\n'
            '"<script>alert(1)</script>&A";"<b>G&1</b>";1;5\n'
            '"Safe ""Unit""";Normal;3;8\n',
            encoding="utf-8",
        )
        hostile_out = work / "hostile.html"
        r_host = call_builder("build_interval_chart", [
            "--data", str(hostile_csv), "--label", "Enhet", "--start", "Start", "--end", "Slutt",
            "--group", "Gruppe", "--title", "<script>x</script> & Tittel", "--out", str(hostile_out),
        ])
        hpage = hostile_out.read_text(encoding="utf-8")
        s.chk(r_host.returncode == 0 and "<script" not in hpage.lower()
              and "&lt;script&gt;alert(1)&lt;/script&gt;&amp;A" in hpage
              and "&lt;b&gt;G&amp;1&lt;/b&gt;" in hpage,
              "hostile <script>& quotes are HTML-escaped in SVG, title and table")

        # 9. English build & check_en_clean
        en_out = work / "en.html"
        r_en = call_builder("build_interval_chart", [
            "--data", str(DATA), "--label", "Enhet", "--start", "Start", "--end", "Slutt",
            "--mid", "Topp", "--group", "Gruppe",
            "--title", "Service windows in Q2 2026",
            "--source", "Synthetic example data (belegg.csv)",
            "--requested-by", "Operations office", "--lang", "en", "--out", str(en_out),
        ])
        s.chk(r_en.returncode == 0, "English build exits 0", r_en.stderr[-200:])
        en_page = en_out.read_text(encoding="utf-8")
        check_en_clean(s, en_page, ("Enhet", "Slutt", "Lengde", "Overlapp", "dager", "Midtmerke",
                                    "sortert etter", "Høyest samtidig", "hentet fra kolonnen"))
        s.chk("Peak simultaneous overlap is 10 units at 14 May 2026" in en_page and "0 days" in en_page,
              "English summary and day pluralization render cleanly")

        # 10. All refusal cases (all must exit 2 via die())
        many_rows = "\n".join(f"U{i:02d};2026-04-01;2026-04-10" for i in range(36))
        refusals = [
            ("missing_col", "Enhet;Start;Feil\nA;1;2\n", (), "not a column"),
            ("missing_mid_col", "Enhet;Start;Slutt\nA;1;2\n", ("--mid", "Topp"), "not a column"),
            ("mixed_se", "Enhet;Start;Slutt\nA;2026-04-01;10\n", (), "mixed date"),
            ("mixed_date_mid_num", "Enhet;Start;Midt;Slutt\nA;2026-04-01;5;2026-04-10\n", ("--mid", "Midt"), "mixed date/numeric"),
            ("mixed_num_mid_date", "Enhet;Start;Midt;Slutt\nA;1;2026-04-05;10\n", ("--mid", "Midt"), "mixed date/numeric"),
            ("non_iso_date", "Enhet;Start;Slutt\nA;03.04.2026;10.04.2026\n", (), "not a finite number"),
            ("words", "Enhet;Start;Slutt\nA;tidlig;sent\n", (), "not a finite number"),
            ("nan", "Enhet;Start;Slutt\nA;NaN;10\n", (), "not a finite number"),
            ("inf", "Enhet;Start;Slutt\nA;1;Inf\n", (), "not a finite number"),
            ("magnitude_1e308", "Enhet;Start;Slutt\nA;0;1e308\n", (), "magnitude ceiling"),
            ("span_overflow", "Enhet;Start;Slutt\nA;-9e14;9e14\n", (), "magnitude ceiling"),
            ("inverted_date", "Enhet;Start;Slutt\nA;2026-05-10;2026-05-01\n", (), "inverted interval"),
            ("inverted_num", "Enhet;Start;Slutt\nA;20;10\n", (), "inverted interval"),
            ("mid_low_date", "Enhet;Start;Midt;Slutt\nA;2026-04-10;2026-04-05;2026-04-20\n", ("--mid", "Midt"), "outside"),
            ("mid_high_num", "Enhet;Start;Midt;Slutt\nA;1;15;10\n", ("--mid", "Midt"), "outside"),
            ("duplicate_label", "Enhet;Start;Slutt\nAlfa;1;5\nAlfa;2;6\n", (), "duplicate label"),
            ("empty_header_only", "Enhet;Start;Slutt\n", (), "no rows"),
            ("empty_blank_labels", "Enhet;Start;Slutt\n;1;5\n", (), "empty label"),
            ("empty_label_mixed", "Enhet;Start;Slutt\nA;1;5\n;2;6\n", (), "empty label"),
            ("too_many_rows", f"Enhet;Start;Slutt\n{many_rows}\n", (), "ceiling"),
            ("long_label", "Enhet;Start;Slutt\n" + "x" * 35 + ";1;5\n", (), "characters"),
            ("corrupt_extra_cols", "Enhet,Start,Slutt\nA,1,5\nB,2,6,EXTRA\n", (), "extra columns"),
            ("corrupt_missing_cols", "Enhet,Start,Slutt\nA,1,5\nB,2\n", (), "missing columns"),
        ]
        for tag, txt, extra, needle in refusals:
            src = work / f"ref_{tag}.csv"
            src.write_text(txt, encoding="utf-8")
            argv = ["--data", str(src), "--label", "Enhet", "--start", "Start", "--end", "Slutt",
                    "--title", "T", "--out", str(work / f"ref_{tag}.html"), *extra]
            r = call_builder("build_interval_chart", argv)
            s.chk(r.returncode == 2 and needle in r.stderr, f"refuses {tag} (exit 2)", r.stderr.strip()[:120])

        for tag, ext, blob, needle in (
            ("non-UTF-8 CSV", ".csv", b"Enhet;Start;Slutt\n\xff\xfeA;1;5\n", "could not read"),
            ("corrupt JSON", ".json", b"{not valid json", "could not read"),
            ("NUL-byte CSV", ".csv", b"Enhet,Start,Slutt\nA,\x001,5\n", "NUL byte"),
            ("NUL-byte label CSV", ".csv", b"Enhet,Start,Slutt\nA\x00B,1,5\n", "NUL byte"),
        ):
            bad_f = work / f"bad_{tag.replace(' ', '_')}{ext}"
            bad_f.write_bytes(blob)
            r_bad = call_builder("build_interval_chart", [
                "--data", str(bad_f), "--label", "Enhet", "--start", "Start", "--end", "Slutt",
                "--title", "T", "--out", str(work / f"bad_{tag.replace(' ', '_')}.html"),
            ])
            s.chk(r_bad.returncode == 2 and needle in r_bad.stderr,
                  f"refuses {tag} (exit 2)", r_bad.stderr[:120])

        # 11. Four mutation controls via call_mutated
        # M1: process interval ends BEFORE starts at ties -> misses closed-interval peak concurrency on 2026-05-14
        m1 = work / "m1.html"
        call_mutated("build_interval_chart", [
            ('events = sorted([(r["start"], 0) for r in rows] + [(r["end"], 1) for r in rows])',
             'events = sorted([(r["start"], 1) for r in rows] + [(r["end"], 0) for r in rows])'),
            ('active += 1 if kind == 0 else -1', 'active += 1 if kind == 1 else -1'),
        ], build_args(DATA, m1))
        m1_pk = PEAK_RE.search(m1.read_text(encoding="utf-8"))
        s.chk(m1_pk is not None and int(m1_pk.group(1)) < peak_want,
              "mutation 1: wrong sweep-line tie order drops peak concurrency and is caught")

        # M2: ignore --order flag (always sort by name)
        m2 = work / "m2.html"
        call_mutated("build_interval_chart", [
            ('}[args.order])', '}["name"])'),
        ], build_args(DATA, m2, "--order", "span"))
        s.chk([b[0] for b in BAR_RE.findall(m2.read_text(encoding="utf-8"))] != order_rules["span"][1],
              "mutation 2: ignored --order span caught")

        # M3: misplace middle circle at bar start instead of mid
        m3 = work / "m3.html"
        call_mutated("build_interval_chart", [
            ('cx="{xm:.2f}"', 'cx="{x1:.2f}"'),
        ], build_args(DATA, m3))
        m3_mids = {m[0]: float(m[4]) for m in MID_RE.findall(m3.read_text(encoding="utf-8"))}
        s.chk(any(abs(m3_mids[r["label"]] - mid_map[r["label"]]) > 2.0 for r in rows),
              "mutation 3: misplaced middle circle at start caught")

        # M4: disable inverted-interval guard -> accepts end < start
        inv_csv = work / "m4_inv.csv"
        inv_csv.write_text("Enhet;Start;Slutt\nA;10;2\n", encoding="utf-8")
        r_m4 = call_mutated("build_interval_chart", [
            ("if e_val < s_val:", "if False:"),
        ], ["--data", str(inv_csv), "--label", "Enhet", "--start", "Start", "--end", "Slutt",
            "--title", "T", "--out", str(work / "m4.html")])
        s.chk(r_m4.returncode == 0, "mutation 4: disabled inverted-interval refusal caught")

        # 12. Browser checks (skipped cleanly under TUN_NO_BROWSER=1)
        if os.environ.get("TUN_NO_BROWSER") != "1" and has_playwright():
            import pw_pool
            import verify_a11y
            import verify_viewports

            pw_pool.activate()
            from playwright.sync_api import sync_playwright
            check_svg_layout(s, PAGE, ".iv-bar", ".iv-name, .iv-span, .iv-tick, .iv-head, .iv-peak-label",
                             clip_sel=".iv-name, .iv-span", widths=(1000, 1400))

            # Stress fixtures: cross-year dates AND numeric with long --unit minutter
            cross_csv = work / "stress_crossyear.csv"
            cross_csv.write_text(
                "Enhet;Start;Slutt\n"
                "Årsovergang kjerneplattform drift;2025-11-15;2026-03-10\n"
                "Vintermigrering fagsystem modul B;2025-12-01;2026-02-28\n"
                "Sluttkontroll årsskifte punkt;2026-03-10;2026-03-10\n",
                encoding="utf-8",
            )
            cross_out = work / "stress_crossyear.html"
            r_cr = call_builder("build_interval_chart", [
                "--data", str(cross_csv), "--label", "Enhet", "--start", "Start", "--end", "Slutt",
                "--title", "Stress kryssår", "--out", str(cross_out),
            ])
            s.chk(r_cr.returncode == 0, "cross-year stress fixture builds cleanly", r_cr.stderr[-150:])

            unit_csv = work / "stress_unit.csv"
            unit_csv.write_text(
                "Enhet;Start;Slutt\n"
                "Saksbehandling førstelinje kø A;120.5;345.5\n"
                "Kvalitetssikring vedtak modul B;180.0;345.5\n"
                "Ekspedering utsending sluttpunkt;345.5;345.5\n",
                encoding="utf-8",
            )
            unit_out = work / "stress_unit.html"
            r_un = call_builder("build_interval_chart", [
                "--data", str(unit_csv), "--label", "Enhet", "--start", "Start", "--end", "Slutt",
                "--unit", "minutter", "--title", "Stress lang enhet", "--out", str(unit_out),
            ])
            s.chk(r_un.returncode == 0, "long --unit minutter stress fixture builds cleanly", r_un.stderr[-150:])

            for stress_tag, stress_path in (("cross-year", cross_out), ("long --unit minutter", unit_out)):
                check_svg_layout(s, stress_path, ".iv-bar", ".iv-name, .iv-span, .iv-tick, .iv-head, .iv-peak-label",
                                 clip_sel=".iv-name, .iv-span", widths=(1000, 1400))
                with sync_playwright() as pw:
                    browser = pw.chromium.launch()
                    ctx = browser.new_context(viewport={"width": 1400, "height": 1000})
                    view = ctx.new_page()
                    view.goto(stress_path.resolve().as_uri())
                    view.wait_for_selector(".iv-bar")
                    geom = view.evaluate("""() => {
                        const svg = document.querySelector('svg').getBoundingClientRect();
                        const bars = [...document.querySelectorAll('.iv-bar')].map(e => e.getBoundingClientRect());
                        const spans = [...document.querySelectorAll('.iv-span')].map(e => ({t: e.textContent.trim(), r: e.getBoundingClientRect()}));
                        const heads = [...document.querySelectorAll('.iv-head')].map(e => ({t: e.textContent.trim(), r: e.getBoundingClientRect()}));
                        const names = [...document.querySelectorAll('.iv-name')].map(e => ({t: e.textContent.trim(), r: e.getBoundingClientRect()}));
                        const barCollide = spans.filter((sp, i) => bars[i] && sp.r.left < bars[i].right + 4).map(sp => sp.t);
                        const rightClip = [...spans, ...heads].filter(x => x.r.right > svg.right + 0.5).map(x => x.t);
                        const leftClip = names.filter(x => x.r.left < svg.left - 0.5).map(x => x.t);
                        return {barCollide, rightClip, leftClip};
                    }""")
                    ctx.close()
                    browser.close()
                s.chk(not geom["barCollide"] and not geom["rightClip"] and not geom["leftClip"],
                      f"{stress_tag} stress fixture: zero bar-vs-span collision and zero SVG edge clipping",
                      str(geom))

            for mode_lbl, dark, theme in (("light", False, ""), ("dark scheme", True, ""), ("data-theme=dark", False, "dark")):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc = verify_a11y.check(out, ("chromium",), quiet=False, dark=dark, theme=theme, cvd=True)
                s.chk(rc == 0 and "0 finding(s)" in buf.getvalue(),
                      f"verify_a11y --cvd passes in {mode_lbl}", buf.getvalue().strip()[-200:])

            vp_buf = io.StringIO()
            with contextlib.redirect_stdout(vp_buf):
                vp_rc = verify_viewports.check(out, work / "vp-shots", quiet=True, engines=("chromium",), no_screenshots=True)
            s.chk(vp_rc == 0, "verify_viewports passes across all 6 viewports on temp copy", vp_buf.getvalue().strip()[-200:])
        else:
            print("  ~ browser checks skipped (TUN_NO_BROWSER=1 or playwright unavailable)")

    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
