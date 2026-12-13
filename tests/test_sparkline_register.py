#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sparkline register: scale honesty, gap breaks, orders, refusals, a11y/CVD, and mutations."""
from __future__ import annotations

import contextlib
import csv
import html
import io
import json
import os
import pathlib
import re
import shutil
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import ROOT, Suite, call_builder, call_mutated, check_en_clean, has_playwright, num, table_rows  # noqa: E402

EXAMPLE = ROOT / "examples" / "62-sparkline-register"
DATA = EXAMPLE / "trend.csv"
PAGE = EXAMPLE / "gnistregister.html"
SPARK_W, SPARK_H, PAD_X, PAD_Y = 160, 32, 6.0, 5.0
PLOT_W, PLOT_H = SPARK_W - 2 * PAD_X, SPARK_H - 2 * PAD_Y

SVG_BLOCK = re.compile(r'<svg class="sp-svg"[^>]*data-row="([^"]+)"[^>]*>(.*?)</svg>', re.S)
POLY_PTS = re.compile(r'<polyline class="sp-line" points="([^"]+)"')
DOT_RE = re.compile(r'<circle class="([^"]+)" cx="([-\d.]+)" cy="([-\d.]+)"')
ROW_NAME_RE = re.compile(r'<tr data-row="([^"]+)">')


def build_args(data: pathlib.Path, out: pathlib.Path, *extra: str,
               lang: str = "nb", with_group: bool = True) -> list[str]:
    args = ["--data", str(data), "--row", "Enhet", "--period", "Maaned", "--value", "Verdi",
            "--title", "Tjenestebruk per enhet (jan–aug 2026)",
            "--source", "Syntetisk eksempeldata (trend.csv)", "--requested-by", "Tjenesteutvikling",
            "--lang", lang, "--out", str(out)]
    if with_group:
        args += ["--group", "Gruppe"]
    return args + list(extra)


def parse_svgs(page: str) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for raw_name, body in SVG_BLOCK.findall(page):
        name = html.unescape(raw_name)
        polys = [[tuple(float(v) for v in pt.split(",")) for pt in m.split()]
                 for m in POLY_PTS.findall(body)]
        dots = [(cls, float(cx), float(cy)) for cls, cx, cy in DOT_RE.findall(body)]
        out[name] = {"polys": polys, "dots": dots, "body": body}
    return out


def row_order(page: str) -> list[str]:
    return [html.unescape(n) for n in ROW_NAME_RE.findall(page)]


def main() -> int:
    s = Suite()
    series: dict[str, dict[str, float]] = {}
    groups: dict[str, str] = {}
    with DATA.open(newline="", encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh, delimiter=";"):
            series.setdefault(r["Enhet"], {})[r["Maaned"]] = float(r["Verdi"])
            groups[r["Enhet"]] = r["Gruppe"]
    periods = sorted({p for cells in series.values() for p in cells})
    all_vals = [v for cells in series.values() for v in cells.values()]
    g_low, g_high = min(all_vals), max(all_vals)

    stats = {}
    for name, cells in series.items():
        ov = [cells[p] for p in periods if p in cells]
        stats[name] = {
            "first": ov[0], "latest": ov[-1], "delta": ov[-1] - ov[0],
            "low": min(ov), "high": max(ov), "obs": len(ov), "gaps": len(periods) - len(ov),
        }

    with tempfile.TemporaryDirectory() as raw:
        work = pathlib.Path(raw)
        out = work / "shared.html"
        done = call_builder("build_sparkline_register", build_args(DATA, out))
        s.chk(done.returncode == 0, "default shared-scale build exits 0", done.stderr[-200:])
        page = out.read_text(encoding="utf-8")

        # 1. Pinned byte-identity & script-free guarantee
        s.chk(out.read_bytes() == PAGE.read_bytes(), "pinned rebuild matches committed gnistregister.html byte for byte")
        s.chk("<script" not in page, "page carries zero <script> tags")

        # 2. Independent re-derivation of every row's latest, first-to-last delta, pct, min/max, gaps, and SVG coords
        svgs = parse_svgs(page)
        tbl = table_rows(page)
        names_rendered = row_order(page)
        s.eq("one SVG per row", sorted(svgs), sorted(series))
        s.eq("one table row per unit", len(tbl), len(series))
        s.chk('class="sp-scroll sp-mode-shared"' in page and "Felles skala" in page
              and "47,8" in page and "146,2" in page, "shared scale mode and exact global bounds are stated on page")

        want_change_order = sorted(series, key=lambda n: (-stats[n]["delta"], n))
        s.eq("default --order change sorts largest rise first", names_rendered, want_change_order)
        s.chk("sortert etter endring fra første til siste periode" in page, "sort rule stated on page")

        by_row = dict(zip(names_rendered, tbl))
        x_of = lambda idx: PAD_X + idx * PLOT_W / (len(periods) - 1)
        y_shared = lambda v: PAD_Y + PLOT_H - (v - g_low) / (g_high - g_low) * PLOT_H

        latest_ok = delta_ok = pct_ok = range_ok = obs_ok = coords_ok = grp_ok = True
        for name, st in stats.items():
            cells_html = by_row[name]
            if groups[name] not in cells_html[0]:
                grp_ok = False
            if abs(num(cells_html[2]) - st["latest"]) > 0.051:
                latest_ok = False
            chg_main, *chg_rest = cells_html[3].split("(")
            chg_num = num(re.sub(r"[▲▼→]", "", chg_main))
            if abs(chg_num - st["delta"]) > 0.051:
                delta_ok = False
            want_pct = st["delta"] / abs(st["first"]) * 100.0
            got_pct = num(chg_rest[0].rstrip(")")) if chg_rest else 0.0
            if abs(got_pct - want_pct) > 0.11:
                pct_ok = False
            r_parts = cells_html[4].split("\u2013")
            if abs(num(r_parts[0]) - st["low"]) > 0.051 or abs(num(r_parts[1]) - st["high"]) > 0.051:
                range_ok = False
            if cells_html[5] != f"{st['obs']}/{len(periods)}":
                obs_ok = False
            want_runs: list[list[tuple[float, float]]] = []
            cur: list[tuple[float, float]] = []
            for idx, p in enumerate(periods):
                if p in series[name]:
                    cur.append((round(x_of(idx), 1), round(y_shared(series[name][p]), 1)))
                elif cur:
                    want_runs.append(cur); cur = []
            if cur:
                want_runs.append(cur)
            got_polys = svgs[name]["polys"]
            if len(got_polys) != len(want_runs):
                coords_ok = False
            else:
                for g_seg, w_seg in zip(got_polys, want_runs):
                    if len(g_seg) != len(w_seg) or any(abs(gx - wx) > 0.15 or abs(gy - wy) > 0.15
                                                       for (gx, gy), (wx, wy) in zip(g_seg, w_seg)):
                        coords_ok = False

        s.chk(grp_ok, "every row prints its group beside the row name")
        s.chk(latest_ok, "every row's latest value matches trend.csv")
        s.chk(delta_ok, "every row's signed first-to-last delta matches trend.csv")
        s.chk(pct_ok, "every row's percentage change matches trend.csv")
        s.chk(range_ok, "every row's min-max range matches trend.csv")
        s.chk(obs_ok, "every row's observed period count n/P matches trend.csv")
        s.chk(coords_ok, "every SVG polyline coordinate matches independent shared-scale derivation")
        s.chk(all("\u2212" in by_row[n][3] for n, st in stats.items() if st["delta"] < -0.01)
              and all("+" in by_row[n][3] for n, st in stats.items() if st["delta"] > 0.01),
              "rising rows carry + and falling rows carry Unicode minus \\u2212")

        # 3. Missing-period gap splits into 2 polylines (Feltterminal missing 2026-04)
        s.eq("Feltterminal missing 2026-04 splits into 2 polyline segments (3 + 4 points)",
             [len(seg) for seg in svgs["Feltterminal"]["polys"]], [3, 4])
        s.eq("complete row Skyportal has 1 unbroken 8-point polyline",
             [len(seg) for seg in svgs["Skyportal"]["polys"]], [8])
        s.chk("1 manglende observasjon(er) i 1 rad(er)" in page, "gap count stated in notes")

        # 4. --scale row normalises each row to full sparkline plot height and states so
        out_row = work / "row.html"
        r_row = call_builder("build_sparkline_register", build_args(DATA, out_row, "--scale", "row"))
        s.eq("--scale row exits 0", r_row.returncode, 0)
        page_row = out_row.read_text(encoding="utf-8")
        svgs_row = parse_svgs(page_row)
        s.chk('class="sp-scroll sp-mode-row"' in page_row and "Normalisert per rad" in page_row
              and "normalisert til sin egen skala" in page_row, "--scale row announces per-row normalisation")
        row_spans_ok = True
        for name, st in stats.items():
            ys = [y for seg in svgs_row[name]["polys"] for _x, y in seg]
            if st["high"] > st["low"]:
                if abs(min(ys) - PAD_Y) > 0.15 or abs(max(ys) - (PAD_Y + PLOT_H)) > 0.15:
                    row_spans_ok = False
        s.chk(row_spans_ok, "under --scale row every non-flat sparkline spans full height [5.0 .. 27.0]")
        # Verify shared vs row actually differ for narrow-range rows (e.g. Arkivmotor 62.1..66.0)
        ys_shared_ark = [y for seg in svgs["Arkivmotor"]["polys"] for _x, y in seg]
        ys_row_ark = [y for seg in svgs_row["Arkivmotor"]["polys"] for _x, y in seg]
        s.chk((max(ys_shared_ark) - min(ys_shared_ark)) < 3.0 and (max(ys_row_ark) - min(ys_row_ark)) > 21.0,
              "narrow-range row stays shallow on shared scale and fills height on row scale")

        # 5. --order latest, --order name, optional --group omitted, explicit --periods, isolated single point, flat row
        out_lat = work / "latest.html"
        call_builder("build_sparkline_register", build_args(DATA, out_lat, "--order", "latest"))
        s.eq("--order latest sorts highest latest value first",
             row_order(out_lat.read_text(encoding="utf-8")), sorted(series, key=lambda n: (-stats[n]["latest"], n)))

        out_nam = work / "name.html"
        call_builder("build_sparkline_register", build_args(DATA, out_nam, "--order", "name"))
        s.eq("--order name sorts alphabetically", row_order(out_nam.read_text(encoding="utf-8")), sorted(series))

        out_nogrp = work / "nogrp.html"
        call_builder("build_sparkline_register", build_args(DATA, out_nogrp, with_group=False))
        p_nogrp = out_nogrp.read_text(encoding="utf-8")
        s.chk('class="sp-group"' not in p_nogrp and "Enhet · Gruppe" not in p_nogrp, "without --group no group chrome appears")

        edge_csv = work / "edge.csv"
        edge_csv.write_text(
            "Enhet;Maaned;Verdi\n"
            "Flat;Feb;10\nFlat;Jan;10\nFlat;Mar;10\nFlat;Apr;10\nFlat;May;10\n"
            "Gapped;Jan;5\nGapped;Mar;20\n"
            "Interior;Jan;5\nInterior;Mar;12\nInterior;May;20\n",
            encoding="utf-8",
        )
        out_edge = work / "edge.html"
        r_edge = call_builder("build_sparkline_register",
                              build_args(edge_csv, out_edge, "--scale", "row", "--periods", "Jan,Feb,Mar,Apr,May", with_group=False))
        s.eq("explicit --periods + flat row + isolated gap points build cleanly", r_edge.returncode, 0)
        svgs_edge = parse_svgs(out_edge.read_text(encoding="utf-8"))
        flat_ys = [y for seg in svgs_edge["Flat"]["polys"] for _x, y in seg]
        s.chk(all(abs(y - (PAD_Y + PLOT_H / 2.0)) < 0.15 for y in flat_ys), "constant-value row draws at vertical midpoint under --scale row")
        s.eq("isolated endpoint observations emit zero polylines and 2 non-stacked circles (not 4)",
             (len(svgs_edge["Gapped"]["polys"]), [c for c, _, _ in svgs_edge["Gapped"]["dots"]]),
             (0, ["sp-start", "sp-end"]))
        int_dots = svgs_edge["Interior"]["dots"]
        s.eq("interior isolated observation draws sp-dot alongside sp-start and sp-end without stacking",
             (len(svgs_edge["Interior"]["polys"]), [c for c, _, _ in int_dots], len({round(cx, 1) for _, cx, _ in int_dots})),
             (0, ["sp-dot", "sp-start", "sp-end"], 3))

        # 5b. JSON input with 0, 0.0, integer 0 keys, null in unused column, and huge-pct omission
        good_json = work / "good.json"
        good_json.write_text(json.dumps([
            {"Enhet": 0, "Maaned": 0, "Verdi": 0, "Notat": None},
            {"Enhet": 0, "Maaned": 1, "Verdi": 0.0, "Notat": None},
            {"Enhet": "ZeroStart", "Maaned": 0, "Verdi": 0.0, "Notat": None},
            {"Enhet": "ZeroStart", "Maaned": 1, "Verdi": 12.5, "Notat": "ok"},
            {"Enhet": "HugePct", "Maaned": 0, "Verdi": 1e-10, "Notat": None},
            {"Enhet": "HugePct", "Maaned": 1, "Verdi": 1e6, "Notat": None},
        ]), encoding="utf-8")
        out_json = work / "good_json.html"
        r_good_json = call_builder("build_sparkline_register", build_args(good_json, out_json, with_group=False))
        s.eq("JSON with 0/0.0 values, integer 0 key, and null in unused column builds cleanly", r_good_json.returncode, 0)
        p_json = out_json.read_text(encoding="utf-8")
        json_rows = dict(zip(row_order(p_json), table_rows(p_json)))
        s.chk("0" in json_rows and json_rows["0"][2] == "0,0" and json_rows["0"][3] == "→ 0,0",
              "integer 0 key and 0/0.0 values survive JSON ingest without percentage when first is 0",
              repr(json_rows.get("0")))
        s.chk("(" not in json_rows["ZeroStart"][3] and "(" not in json_rows["HugePct"][3]
              and not re.search(r"\b(?:nan|inf)\b", p_json, re.I),
              "percentage omitted for zero start and >1e12 pct, with zero nan/inf in HTML",
              repr((json_rows.get("ZeroStart"), json_rows.get("HugePct"))))

        # Direct finite guards on format_change() and sparkline_svg()
        import build_sparkline_register as bsr
        import i18n
        s.eq("format_change guards non-finite delta without emitting inf/nan",
             bsr.format_change(-1e308, 1e308, "nb", 2), ("chg-na", "\u2014", "single"))
        guard_svg = bsr.sparkline_svg("Huge", {"P1": -1e308, "P2": 1e308}, ["P1", "P2"],
                                      -1e308, 1e308, "nb", 1, i18n.load("sparkline-register", "nb"))
        s.chk("nan" not in guard_svg.lower() and "inf" not in guard_svg.lower(),
              "sparkline_svg guards non-finite y_high - y_low without emitting nan/inf")

        # 5c. Rounding-vs-direction consistency: 10.00 -> 10.004 at dec=2 is flat (→ 0,00), never ▲ +0,00
        round_csv = work / "round.csv"
        round_csv.write_text(
            "Enhet;Maaned;Verdi\n"
            "Anchor;2026-01;10.25\nAnchor;2026-02;12.75\n"
            "TinyUp;2026-01;10.00\nTinyUp;2026-02;10.004\n"
            "TinyDown;2026-01;10.00\nTinyDown;2026-02;9.996\n",
            encoding="utf-8",
        )
        out_round = work / "round.html"
        r_round = call_builder("build_sparkline_register", build_args(round_csv, out_round, with_group=False))
        s.eq("sub-half-ulp rounding case builds cleanly", r_round.returncode, 0)
        p_round = out_round.read_text(encoding="utf-8")
        round_rows = dict(zip(row_order(p_round), table_rows(p_round)))
        s.chk(round_rows["TinyUp"][3].startswith("→ 0,00") and round_rows["TinyDown"][3].startswith("→ 0,00")
              and "▲ +0,00" not in p_round and "▼ \u22120,00" not in p_round
              and "1 opp · 0 ned · 2 uendret" in p_round,
              "10.00 -> 10.004 / 9.996 at dec=2 classified as flat (→ 0,00), never ▲ +0,00 or ▼ −0,00",
              repr((round_rows.get("TinyUp"), round_rows.get("TinyDown"))))

        # 5d. Single-observation rows: render —, excluded from flat count and largest mover
        single_mix = work / "single_mix.csv"
        single_mix.write_text(
            "Enhet;Maaned;Verdi\n"
            "AAA;2026-01;50\n"
            "BBB;2026-01;10\nBBB;2026-02;10\n",
            encoding="utf-8",
        )
        out_smix = work / "single_mix.html"
        r_smix = call_builder("build_sparkline_register", build_args(single_mix, out_smix, with_group=False))
        s.eq("mixed single-observation dataset builds cleanly", r_smix.returncode, 0)
        p_smix = out_smix.read_text(encoding="utf-8")
        smix_rows = dict(zip(row_order(p_smix), table_rows(p_smix)))
        svgs_smix = parse_svgs(p_smix)
        s.chk(smix_rows["AAA"][3] == "\u2014" and 'class="num chg-na">\u2014<' in p_smix
              and "0 opp · 0 ned · 1 uendret" in p_smix
              and "Størst endring</span><span class=\"sp-stat-v\">BBB (0)</span>" in p_smix
              and (len(svgs_smix["AAA"]["polys"]), [c for c, _, _ in svgs_smix["AAA"]["dots"]]) == (0, ["sp-end"]),
              "single-observation row renders — (chg-na), 1 circle, excluded from flat count and mover",
              repr(smix_rows.get("AAA")))

        single_all = work / "single_all.csv"
        single_all.write_text(
            "Enhet;Maaned;Verdi\n"
            "Solo1;2026-01;10\n"
            "Solo2;2026-02;20\n",
            encoding="utf-8",
        )
        out_sall = work / "single_all.html"
        r_sall = call_builder("build_sparkline_register", build_args(single_all, out_sall, with_group=False))
        s.eq("all-single-observation dataset builds cleanly", r_sall.returncode, 0)
        p_sall = out_sall.read_text(encoding="utf-8")
        s.chk("0 opp · 0 ned · 0 uendret" in p_sall
              and 'Størst endring</span><span class="sp-stat-v">\u2014</span>' in p_sall
              and "Ingen enhet har minst to observerte perioder" in p_sall,
              "all-single-observation page prints — for mover and falls back cleanly in summary")
        out_sall_en = work / "single_all_en.html"
        r_sall_en = call_builder("build_sparkline_register", build_args(single_all, out_sall_en, lang="en", with_group=False))
        s.eq("all-single-observation English build exits 0", r_sall_en.returncode, 0)
        p_sall_en = out_sall_en.read_text(encoding="utf-8")
        check_en_clean(s, p_sall_en, ("Ingen enhet", "Størst endring", "uendret"))
        s.chk("No unit has at least two observed periods" in p_sall_en, "all-single-observation English summary renders cleanly")

        # 6. Hostile HTML/SVG escaping
        evil = '<script>alert(1)</script>&"x"'
        hostile_csv = work / "hostile.csv"
        hostile_csv.write_text(
            f'Enhet;Gruppe;Maaned;Verdi\n{evil};<b>G&1</b>;2026-01;10\n{evil};<b>G&1</b>;2026-02;20\n',
            encoding="utf-8",
        )
        out_hostile = work / "hostile.html"
        r_hos = call_builder("build_sparkline_register", [
            "--data", str(hostile_csv), "--row", "Enhet", "--period", "Maaned", "--value", "Verdi",
            "--group", "Gruppe", "--title", evil, "--source", evil, "--out", str(out_hostile),
        ])
        s.eq("hostile input builds cleanly", r_hos.returncode, 0)
        p_hos = out_hostile.read_text(encoding="utf-8")
        s.chk("<script" not in p_hos and "&lt;script&gt;alert(1)&lt;/script&gt;" in p_hos,
              "hostile <script>& characters are HTML-escaped everywhere")

        # 7. English (--lang en)
        out_en = work / "en.html"
        call_builder("build_sparkline_register", build_args(DATA, out_en, lang="en"))
        p_en = out_en.read_text(encoding="utf-8")
        check_en_clean(s, p_en, ("Felles skala", "Gnistregister", "Endring", "Siste", "Perioder", "Størst endring", "Tidsrom"))
        s.chk("Shared scale" in p_en and "Sparkline register" in p_en, "English chrome renders cleanly")

        # 8. Refusals (all exit code 2)
        refusal_cases = [
            ("missing_col", "Enhet;Maaned;Feil\nA;2026-01;1\nA;2026-02;2\n", [], "not a column"),
            ("missing_group", "Enhet;Maaned;Verdi\nA;2026-01;1\nA;2026-02;2\n", ["--group", "Gruppe"], "not a column"),
            ("dup_pair", "Enhet;Maaned;Verdi\nA;2026-01;1\nA;2026-01;2\nA;2026-02;3\n", [], "duplicate"),
            ("too_many_rows", "Enhet;Maaned;Verdi\n" + "\n".join(f"R{i};2026-01;1\nR{i};2026-02;2" for i in range(41)) + "\n", [], "40-row ceiling"),
            ("one_period", "Enhet;Maaned;Verdi\nA;2026-01;1\nB;2026-01;2\n", [], "at least 2"),
            ("too_many_periods", "Enhet;Maaned;Verdi\n" + "\n".join(f"A;P{i:02d};{i}" for i in range(25)) + "\n", [], "24-period ceiling"),
            ("non_numeric", "Enhet;Maaned;Verdi\nA;2026-01;abc\nA;2026-02;2\n", [], "not a finite number"),
            ("empty_val", "Enhet;Maaned;Verdi\nA;2026-01;\nA;2026-02;2\n", [], "not a finite number"),
            ("nan_val", "Enhet;Maaned;Verdi\nA;2026-01;NaN\nA;2026-02;2\n", [], "not a finite number"),
            ("inf_val", "Enhet;Maaned;Verdi\nA;2026-01;Inf\nA;2026-02;2\n", [], "not a finite number"),
            ("huge_val", "Enhet;Maaned;Verdi\nA;2026-01;1e308\nA;2026-02;2\n", [], "magnitude ceiling"),
            ("long_label", f"Enhet;Maaned;Verdi\n{'X' * 37};2026-01;1\n{'X' * 37};2026-02;2\n", [], "36 ceiling"),
            ("empty_row", "Enhet;Maaned;Verdi\n;2026-01;1\nA;2026-02;2\n", [], "empty"),
            ("empty_period", "Enhet;Maaned;Verdi\nA;;1\nA;2026-02;2\n", [], "empty"),
            ("unknown_period", "Enhet;Maaned;Verdi\nA;2026-01;1\nA;2026-02;2\n", ["--periods", "2026-01,2026-99"], "unknown period"),
            ("malformed_csv", "Enhet,Maaned,Verdi\nA,2026-01,1,EXTRA\nA,2026-02,2\n", [], "malformed CSV"),
        ]
        for tag, txt, extra, needle in refusal_cases:
            src = work / f"bad_{tag}.csv"
            src.write_text(txt, encoding="utf-8")
            r = call_builder("build_sparkline_register", build_args(src, work / f"bad_{tag}.html", *extra, with_group=False))
            s.chk(r.returncode == 2 and needle in r.stderr, f"refuses {tag} (exit 2)", f"rc={r.returncode} err={r.stderr.strip()!r}")

        for tag, rows_j, with_g in (
            ("nul_row", [{"Enhet": "A\x00B", "Maaned": "2026-01", "Verdi": 1}, {"Enhet": "A\x00B", "Maaned": "2026-02", "Verdi": 2}], False),
            ("nul_period", [{"Enhet": "A", "Maaned": "2026\x00-01", "Verdi": 1}, {"Enhet": "A", "Maaned": "2026-02", "Verdi": 2}], False),
            ("nul_value", [{"Enhet": "A", "Maaned": "2026-01", "Verdi": "1\x00"}, {"Enhet": "A", "Maaned": "2026-02", "Verdi": 2}], False),
            ("nul_group", [{"Enhet": "A", "Gruppe": "G\x001", "Maaned": "2026-01", "Verdi": 1}, {"Enhet": "A", "Gruppe": "G\x001", "Maaned": "2026-02", "Verdi": 2}], True),
        ):
            src = work / f"bad_{tag}.json"
            src.write_text(json.dumps(rows_j), encoding="utf-8")
            r = call_builder("build_sparkline_register", build_args(src, work / f"bad_{tag}.html", with_group=with_g))
            s.chk(r.returncode == 2 and "NUL" in r.stderr, f"refuses {tag} in JSON (exit 2)", f"rc={r.returncode} err={r.stderr.strip()!r}")

        bad_utf8 = work / "bad_utf8.csv"
        bad_utf8.write_bytes(b"Enhet;Maaned;Verdi\n\xff\xfe;2026-01;1\n")
        r_u = call_builder("build_sparkline_register", build_args(bad_utf8, work / "bad_utf8.html", with_group=False))
        s.chk(r_u.returncode == 2 and "could not read" in r_u.stderr, "refuses non-UTF-8 CSV (exit 2)", r_u.stderr.strip())

        bad_trunc = work / "bad_trunc.csv"
        bad_trunc.write_text("Enhet,Maaned,Verdi\nA,2026-01\nA,2026-02,2\n", encoding="utf-8")
        r_t = call_builder("build_sparkline_register", build_args(bad_trunc, work / "bad_trunc.html", with_group=False))
        s.chk(r_t.returncode == 2 and "malformed CSV" in r_t.stderr, "refuses truncated CSV row (exit 2)", r_t.stderr.strip())

        bad_json = work / "bad_corrupt.json"
        bad_json.write_text("{not valid json", encoding="utf-8")
        r_j = call_builder("build_sparkline_register", build_args(bad_json, work / "bad_corrupt.html", with_group=False))
        s.chk(r_j.returncode == 2 and "could not read" in r_j.stderr, "refuses corrupt JSON input (exit 2)", r_j.stderr.strip())

        # 9. Four load-bearing mutation controls
        m1 = work / "m1.html"
        call_mutated("build_sparkline_register", [('is_shared = args.scale == "shared"', "is_shared = True")],
                     build_args(DATA, m1, "--scale", "row"))
        m1_ys = [y for seg in parse_svgs(m1.read_text(encoding="utf-8"))["Arkivmotor"]["polys"] for _x, y in seg]
        s.chk((max(m1_ys) - min(m1_ys)) < 3.0, "mutation 1: ignored --scale row caught")

        m2 = work / "m2.html"
        call_mutated("build_sparkline_register", [("elif cur:", "elif False:")], build_args(DATA, m2))
        s.eq("mutation 2: bridged missing-period gap caught",
             [len(seg) for seg in parse_svgs(m2.read_text(encoding="utf-8"))["Feltterminal"]["polys"]], [7])

        m3 = work / "m3.html"
        call_mutated("build_sparkline_register", [
            ('return "chg-down", f"▼ \\u2212{fmt(abs(delta), lang, dec)}{ps}", "down"',
             'return "chg-down", f"▼ {fmt(abs(delta), lang, dec)}{ps}", "down"'),
        ], build_args(DATA, m3))
        m3_rows = dict(zip(row_order(m3.read_text(encoding="utf-8")), table_rows(m3.read_text(encoding="utf-8"))))
        s.chk(not any("\u2212" in m3_rows[n][3].split("(")[0] for n, st in stats.items() if st["delta"] < -0.01),
              "mutation 3: dropped minus sign on negative deltas caught")

        m4 = work / "m4.html"
        call_mutated("build_sparkline_register", [
            ("items.sort(key=sort_keys[args.order])", 'items.sort(key=sort_keys["change"])'),
        ], build_args(DATA, m4, "--order", "name"))
        s.chk(row_order(m4.read_text(encoding="utf-8")) != sorted(series),
              "mutation 4: ignored --order flag caught")

        # 10. Browser checks (skipped cleanly under TUN_NO_BROWSER=1)
        if os.environ.get("TUN_NO_BROWSER") != "1" and has_playwright():
            import pw_pool
            import verify_a11y
            import verify_viewports

            pw_pool.activate()
            for mode_lbl, dark, theme in (
                ("light", False, ""),
                ("--dark", True, ""),
                ("--theme dark", False, "dark"),
            ):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc = verify_a11y.check(PAGE, ("chromium",), quiet=False, dark=dark, theme=theme, cvd=True)
                s.chk(rc == 0 and "0 finding(s)" in buf.getvalue(),
                      f"verify_a11y --cvd passes ({mode_lbl})", buf.getvalue().strip()[-240:])

            tmp_copy = work / "vp_copy.html"
            shutil.copyfile(PAGE, tmp_copy)
            vp_buf = io.StringIO()
            with contextlib.redirect_stdout(vp_buf):
                vp_rc = verify_viewports.check(tmp_copy, work / "shots", quiet=True, engines=("chromium",), no_screenshots=True)
            s.eq("verify_viewports passes all 6 viewports on temp copy", vp_rc, 0)

            from playwright.sync_api import sync_playwright
            with sync_playwright() as pw:
                browser = pw.chromium.launch()
                ctx = browser.new_context(viewport={"width": 1200, "height": 800})
                p = ctx.new_page()
                dialogs, errs = [], []
                p.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
                p.on("pageerror", lambda e: errs.append(str(e)))
                p.goto(out_hostile.resolve().as_uri(), wait_until="load")
                s.chk(not dialogs and not errs and p.locator("script").count() == 0,
                      "hostile page opens with zero dialogs, errors, or injected scripts")

                p.goto(PAGE.resolve().as_uri(), wait_until="load")
                p.evaluate('() => document.documentElement.setAttribute("data-theme", "dark")')
                p.emulate_media(media="print")
                pr = p.evaluate("""() => {
                    const hdr = getComputedStyle(document.querySelector('header'));
                    const scr = getComputedStyle(document.querySelector('.sp-scroll'));
                    return {hdrBg: hdr.backgroundColor, hdrColor: hdr.color,
                            scrOverflow: scr.overflow, scrOverflowX: scr.overflowX};
                }""")
                s.chk(pr["hdrBg"] == "rgb(255, 255, 255)" and pr["hdrColor"] == "rgb(0, 0, 0)"
                      and pr["scrOverflow"] == "visible" and pr["scrOverflowX"] == "visible",
                      "print media with data-theme=dark gives black header ink on #fff and visible .sp-scroll overflow",
                      repr(pr))
                ctx.close()
                browser.close()
        else:
            print("  ~ browser checks skipped (TUN_NO_BROWSER=1 or playwright unavailable)")

    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
