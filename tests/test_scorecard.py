#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The scorecard: cards vs source table, MoM/YoY/gap math, direction/band rules, breaks, mutations."""
from __future__ import annotations

import csv
import pathlib
import re
import tempfile

from _harness import ROOT, Suite, call_builder, call_mutated, check_en_clean
import i18n

DATA, PAGE = ROOT / "examples" / "39-scorecard" / "manedstall.csv", ROOT / "examples" / "39-scorecard" / "manedsrapport.html"
EN_FIXTURE = ROOT / "tests" / "fixtures" / "i18n-scorecard-en.csv"
T = i18n.load("scorecard", "nb")
NB_MONTHS = ("jan", "feb", "mar", "apr", "mai", "jun", "jul", "aug", "sep", "okt", "nov", "des")
DOT = re.compile(r'<circle class="spark-dot" cx="([^"]*)" cy="([^"]*)"[^>]*><title>([^<]+)</title>')
period_of = lambda lbl: f"{lbl.partition(' ')[2]}-{NB_MONTHS.index(lbl.partition(' ')[0].lower()) + 1:02d}"
month_before = lambda p: f"{int(p[:4]) - 1:04d}-12" if int(p[5:7]) == 1 else f"{int(p[:4]):04d}-{int(p[5:7]) - 1:02d}"


def number(text: str) -> float:
    clean = re.sub(r"[^0-9,.\-]", "", text.replace("\u00a0", "").replace("\u2009", "").replace("\u2212", "-")).replace(",", ".")
    return float(clean) if clean not in ("", "-", ".") else 0.0


def build_args(data: pathlib.Path, out: pathlib.Path, *extra: str, cols: dict | None = None,
               title: str = "Månedsrapport oktober 2026", source: str = "Syntetisk eksempeldata (manedstall.csv)",
               requested_by: str = "Kvalitetsavdelingen") -> list[str]:
    nm = cols or {"kpi": "KPI", "period": "Periode", "value": "Verdi", "target": "Mal", "direction": "Retning", "unit": "Enhet"}
    return ["--data", str(data), "--kpi-col", nm["kpi"], "--period-col", nm["period"], "--value-col", nm["value"],
            "--target-col", nm["target"], "--direction-col", nm["direction"], "--unit-col", nm["unit"],
            "--title", title, "--source", source, "--requested-by", requested_by, "--out", str(out), *extra]


def cards(page: str) -> list[dict]:
    return [{
        "name": re.search(r"<h2>([^<]+)<span", blk).group(1),
        "big": number(re.search(r'<p class="big">([^<]+)</p>', blk).group(1)),
        "pairs": {m.group(1): m.group(2) for m in re.finditer(r'<dt>([^<]+)</dt><dd(?: class="[^"]*")?>([^<]*)</dd>', blk)},
        "segments": len(re.findall(r'<polyline class="spark-line"', blk)),
        "dots": [(float(m.group(1)), float(m.group(2)), m.group(3)) for m in DOT.finditer(blk)],
        "target_line": '<line class="spark-target"' in blk,
        "status_class": sc.group(1) if (sc := re.search(r'<dd class="s-(green|amber|red)">', blk)) else "",
    } for blk in re.findall(r'<article class="card">(.*?)</article>', page, re.S)]


def parse_table(page: str) -> tuple[list[str], dict[str, dict]]:
    periods = re.findall(r'<th scope="col" class="num">([^<]+)</th>', re.search(r"<thead>.*?</thead>", page, re.S).group(0))[1:]
    rows = {m.group(1): {"target": m.group(2), "cells": re.findall(r'<td class="num[^"]*">([^<]+)</td>', m.group(3))}
            for m in re.finditer(r'<tr><th scope="row">([^<]+)<span[^>]*>[^<]*</span></th><td class="num target">([^<]+)</td>(.*?)</tr>', page, re.S)}
    return periods, rows


gaps_ok = lambda page, series: all(abs(number(c["pairs"][T["card_gap"]]) - (series[c["name"]][(p := sorted(series[c["name"]])[-1])]["value"] - series[c["name"]][p]["target"])) <= 0.005 for c in cards(page))
no_verdict = lambda page: all(c["pairs"][T["card_status"]] == T["no_direction"] for c in cards(page)) and not re.search(r'<dd class="s-(green|amber|red)"', page)


def statuses_ok(page: str, series: dict, direction: dict[str, str], green: float, amber: float) -> bool:
    for c in cards(page):
        lat, d = series[c["name"]][sorted(series[c["name"]])[-1]], direction[c["name"]]
        ratio = (None if lat["target"] == 0 else lat["value"] / lat["target"]) if d == "up" else (None if lat["value"] == 0 else lat["target"] / lat["value"])
        want = "" if ratio is None else ("green" if ratio >= green else "amber" if ratio >= amber else "red")
        word = c["pairs"][T["card_status"]]
        if (want and word != T[f"status_{want}"]) or (not want and word in (T["status_green"], T["status_amber"], T["status_red"])):
            return False
    return True


def holes_ok(page: str, series: dict) -> bool:
    for c in cards(page):
        order, runs, ln = sorted(series[c["name"]])[-12:], 0, 1
        for prv, cur in zip(order, order[1:]):
            if month_before(cur) == prv:
                ln += 1
            else:
                runs += ln > 1; ln = 1
        if c["segments"] != runs + (ln > 1):
            return False
    return True


def main() -> int:
    s = Suite()
    series, direction = {}, {}
    with DATA.open(newline="", encoding="utf-8") as fh:
        rows_raw = list(csv.DictReader(fh))
    for r in rows_raw:
        series.setdefault(r["KPI"], {})[r["Periode"]] = {"value": number(r["Verdi"]), "target": number(r["Mal"])}
        direction[r["KPI"]] = {"opp": "up", "ned": "down"}[r["Retning"]]

    with tempfile.TemporaryDirectory() as td:
        work, out = pathlib.Path(td), pathlib.Path(td) / "nb.html"
        green, amber = 1.00, 0.95
        done = call_builder("build_scorecard", build_args(DATA, out, "--green-at", "1.00", "--amber-at", "0.95"))
        s.chk(done.returncode == 0, "example builds", done.stderr[-200:])
        page = out.read_text("utf-8"); cs = cards(page); t_periods, t_rows = parse_table(page)

        s.eq("one card per measure", len(cs), len(series))
        s.chk(set(t_rows) == set(series) and all(
            len(t_rows[n]["cells"]) == len(t_periods)
            and all((T["period_missing"] in cell) if series[n].get(period_of(lbl)) is None else abs(number(cell) - series[n][period_of(lbl)]["value"]) <= 0.005 for cell, lbl in zip(t_rows[n]["cells"], t_periods))
            and abs(number(t_rows[n]["target"]) - list(series[n].values())[-1]["target"]) <= 0.005 for n in series), "table holds source figures and target")
        s.chk("<script" not in page, "page holds no script")

        s.chk(all(
            abs(c["big"] - series[c["name"]][(ord_p := sorted(series[c["name"]]))[-1]]["value"]) <= 0.005
            and (len(ord_p) < 2 or ord_p[-2] != month_before(ord_p[-1]) or abs(number(c["pairs"][T["card_change"]]) - (series[c["name"]][ord_p[-1]]["value"] - series[c["name"]][ord_p[-2]]["value"])) <= 0.005)
            and ((yoy := series[c["name"]].get(f"{int(ord_p[-1][:4]) - 1:04d}-{ord_p[-1][5:7]}")) is None or abs(number(c["pairs"][T["card_yoy"]]) - (series[c["name"]][ord_p[-1]]["value"] - yoy["value"])) <= 0.005)
            for c in cs), "MoM and YoY changes match subtractions")
        s.chk(gaps_ok(page, series), "gap is always latest minus target")
        s.chk(statuses_ok(page, series, direction, green, amber), "statuses recomputed from ratio and bands")
        words = {c["pairs"][T["card_status"]] for c in cs}
        s.chk(T["status_green"] in words and T["status_red"] in words, "example holds both green and red")
        s.chk(all((c["status_class"] == "") == (c["pairs"][T["card_status"]] not in words) for c in cs), "status class matches word")

        window, pts_ok = [period_of(lbl) for lbl in t_periods][-12:], True
        for c in cs:
            drawn = [period_of(ttl.split(":")[0]) for _, _, ttl in c["dots"]]
            vals, xs = [series[c["name"]][p]["value"] for p in drawn], [x for x, _, _ in c["dots"]]
            steps = [b - a for a, b in zip(xs, xs[1:])]; base = min(steps) if steps else 1.0
            if drawn != [p for p in window if p in series[c["name"]]] or any(abs(st - round(st / base) * base) > 0.25 for st in steps) or any((abs(ay - by) > 0.05 if av == bv else (av < bv) != (ay > by)) for (_, ay, _), (_, by, _), av, bv in zip(c["dots"], c["dots"][1:], vals, vals[1:])):
                pts_ok = False
        s.chk(pts_ok, "sparkline dots match value scale and even x spacing")
        s.chk(holes_ok(page, series) and any(c["segments"] > 1 for c in cs), "missing periods break the line")
        s.chk(all(c["target_line"] for c in cs if c["pairs"][T["card_target"]] != T["no_target"]), "targets drawn")

        nodir = work / "nodir.csv"
        with nodir.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=["KPI", "Periode", "Verdi", "Mal", "Enhet"]); w.writeheader()
            w.writerows({k: r[k] for k in ("KPI", "Periode", "Verdi", "Mal", "Enhet")} for r in rows_raw)
        out_nodir, out_nobands = work / "nodir.html", work / "nobands.html"
        call_builder("build_scorecard", build_args(nodir, out_nodir, "--green-at", "1.0", "--amber-at", "0.95"))
        s.chk(no_verdict(out_nodir.read_text("utf-8")), "no direction produces no verdict")
        call_builder("build_scorecard", build_args(DATA, out_nobands))
        nb_txt = out_nobands.read_text("utf-8")
        s.chk(all(c["pairs"][T["card_status"]] == T["no_status"] for c in cards(nb_txt)) and not re.search(r'<dd class="s-(green|amber|red)"', nb_txt), "no bands produces no status")

        raw_txt = DATA.read_text("utf-8"); dlines = raw_txt.splitlines()
        bad_dir, dup, nounit, badp = work / "baddir.csv", work / "dup.csv", work / "nounit.csv", work / "badp.csv"
        bad_dir.write_text(raw_txt.replace(",opp,", ",oppover,", 1), "utf-8")
        dup.write_text("\n".join([*dlines, dlines[1]]) + "\n", "utf-8")
        nounit.write_text("KPI,Periode,Verdi,Mal,Retning\nKundetilfredshet,2026-01,77,78,opp\n", "utf-8")
        badp.write_text(raw_txt.replace(",2026-01,", ",2026-13,", 1), "utf-8")
        for label, src, extra, needle in (("bad direction", bad_dir, (), "oppover"), ("duplicate period", dup, (), "two figures"), ("missing unit", nounit, (), "--unit"), ("bad period", badp, (), "2026-13"), ("inverted bands", DATA, ("--green-at", "0.9", "--amber-at", "1.0"), "amber")):
            r = call_builder("build_scorecard", build_args(src, work / "ref.html", *extra))
            s.chk(r.returncode == 2 and needle in r.stderr, f"refuses {label}")

        out_unit, zero, out_z = work / "unit.html", work / "zero.csv", work / "zero.html"
        s.chk(call_builder("build_scorecard", build_args(nounit, out_unit, "--unit", "Kundetilfredshet=poeng")).returncode == 0 and "poeng" in out_unit.read_text("utf-8"), "--unit rescues missing unit col")
        zero.write_text("KPI,Periode,Verdi,Mal,Retning,Enhet\nAvvik,2026-01,4,0,opp,antall\n", "utf-8")
        call_builder("build_scorecard", build_args(zero, out_z, "--green-at", "1.0", "--amber-at", "0.9"))
        ztxt = out_z.read_text("utf-8")
        s.chk(T["no_ratio"] in ztxt and not re.search(r'<dd class="s-(green|amber|red)"', ztxt), "zero target says no ratio")

        en_out = work / "en.html"
        call_builder("build_scorecard", build_args(EN_FIXTURE, en_out, "--green-at", "1.0", "--amber-at", "0.95", "--lang", "en", cols={"kpi": "Case", "period": "Period", "value": "Value", "target": "Target", "direction": "Direction", "unit": "Unit"}, title="Monthly report", source="Made-up example data", requested_by="The quality team"))
        en_txt = en_out.read_text("utf-8")
        check_en_clean(s, en_txt, (T["card_change"], T["status_green"], T["head_table"]))
        s.chk(not any(ch in en_txt for ch in "æøåÆØÅ"), "English fixture has no Norwegian letters")
        s.chk(out.read_bytes() == PAGE.read_bytes(), "pinned rebuild matches committed example byte for byte")

        # Four mutations
        m1, m2, m3, m4 = (work / f"m{i}.html" for i in range(1, 5))
        call_mutated("build_scorecard", [('gap = signed_dec(latest - target, lang, dec)', 'gap = signed_dec(target - latest, lang, dec)')], build_args(DATA, m1, "--green-at", "1.0", "--amber-at", "0.95"))
        s.chk(not gaps_ok(m1.read_text("utf-8"), series), "mutation 1: reversed gap caught")
        call_mutated("build_scorecard", [('    if direction == "down":\n        return None if latest == 0 else target / latest', '    if direction == "down":\n        return None if target == 0 else latest / target')], build_args(DATA, m2, "--green-at", "1.0", "--amber-at", "0.95"))
        s.chk(not statuses_ok(m2.read_text("utf-8"), series, direction, green, amber), "mutation 2: ignored direction caught")
        call_mutated("build_scorecard", [("        elif run:", "        if run:")], build_args(DATA, m3, "--green-at", "1.0", "--amber-at", "0.95"))
        s.chk(not holes_ok(m3.read_text("utf-8"), series), "mutation 3: bridged hole caught")
        call_mutated("build_scorecard", [('    if not entry["direction"]:\n        verdict, status = t["no_direction"], ""', '    if False:\n        verdict, status = t["no_direction"], ""')], build_args(nodir, m4, "--green-at", "1.0", "--amber-at", "0.95"))
        s.chk(not no_verdict(m4.read_text("utf-8")), "mutation 4: verdict without direction caught")
    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
