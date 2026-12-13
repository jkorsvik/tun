#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The county/region map: GeoJSON projection, per-head normalisation, ranked bars, refusals, a11y/CVD, mutations."""
from __future__ import annotations

import contextlib
import csv
import html
import io
import json
import math
import os
import pathlib
import re
import shutil
import tempfile

from _harness import (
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
from verify_standalone_core import check_self_contained
import build_map as B

EX = ROOT / "examples" / "65-county-map"
DATA = EX / "fylkestall.csv"
PAGE = EX / "fylkeskart.html"
GEO = ROOT / "examples" / "15-chart-library-comparison-poc" / "data" / "fylker-6.geojson"

REGION_RE = re.compile(
    r'<g class="mp-region" data-region="([^"]*)"><title>(.*?)</title>'
    r'<path class="([^"]*)" fill-rule="evenodd" d="([^"]*)"([^/]*)/></g>',
    re.S,
)
CALLOUT_NAME_RE = re.compile(r'<text class="mp-name" x="[-\d.]+" y="([-\d.]+)">([^<]*)</text>')
CALLOUT_VAL_RE = re.compile(r'<text class="mp-val" x="[-\d.]+" y="([-\d.]+)">([^<]*)</text>')
BAR_LI_RE = re.compile(
    r'<li data-region="([^"]*)">.*?<span class="mp-sw ([^"]*)"[^>]*></span>.*?<strong>([^<]*)</strong>.*?'
    r'style="width:([\d.]+)%"',
    re.S,
)
LEGEND_LI_RE = re.compile(r'<li><span class="sw ([^"]*)"[^>]*></span><span class="rg">([^<]*)</span></li>')


def build_args(data: pathlib.Path, out: pathlib.Path, *extra: str,
               geo: pathlib.Path = GEO, geo_key: str = "fylkesnavn",
               pop: str | None = "Innbyggere", per: str = "10000", lang: str = "nb") -> list[str]:
    argv = [
        "--data", str(data), "--geojson", str(geo), "--geo-key", geo_key,
        "--region", "Fylke", "--value", "Saker",
        "--title", "Henvendelser per fylke 2026",
        "--source", "Syntetisk eksempeldata (fylkestall.csv)",
        "--requested-by", "Analyseavdelingen",
        "--lang", lang, "--out", str(out),
    ]
    if pop is not None:
        argv += ["--pop", pop, "--per", per]
    return argv + list(extra)


def own_csv(path: pathlib.Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return [{"name": r["Fylke"].strip(), "cases": float(r["Saker"]), "pop": float(r["Innbyggere"])}
                for r in csv.DictReader(fh, delimiter=";")]


def own_geo_rings(path: pathlib.Path, key: str = "fylkesnavn") -> dict[str, int]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    out = {}
    for feat in raw["features"]:
        g = feat["geometry"]
        polys = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
        out[feat["properties"][key]] = sum(len(poly) for poly in polys)
    return out


def parse_regions(page: str) -> dict[str, dict]:
    out = {}
    for name, title, cls, d, extra in REGION_RE.findall(page):
        bm = re.search(r"mp-b(\d+)", cls)
        out[html.unescape(name)] = {
            "title": html.unescape(title),
            "band": int(bm.group(1)) if bm else None,
            "hatch": "mp-none" in cls and 'url(#mp-none)' in extra,
            "rings": d.count("M"),
            "d": d,
        }
    return out


def parse_legend(page: str) -> list[dict]:
    blk = page[page.index('aria-labelledby="lg-h"'):]
    blk = blk[:blk.index("</ul>")]
    out = []
    for cls, text in LEGEND_LI_RE.findall(blk):
        bm = re.search(r"mp-b(\d+)", cls)
        out.append({"band": int(bm.group(1)) if bm else None, "missing": "sw-none" in cls, "text": html.unescape(text).strip()})
    return out


def legend_band_for(val: float, legend: list[dict]) -> int:
    shaded = [b for b in legend if b["band"] is not None]
    for b in shaded:
        t = b["text"].lstrip("\u2265\u00a0 ")
        if b["text"].startswith("\u2265") and val >= num(t):
            return b["band"]
        if "\u2013" in b["text"]:
            lo, hi = b["text"].split("\u2013")
            if num(lo) <= val < num(hi):
                return b["band"]
    return shaded[-1]["band"]


def table_foot_rows(page: str) -> list[list[str]]:
    m = re.search(r"<tfoot[^>]*>(.*?)</tfoot>", page, re.S)
    if not m:
        return []
    return [[re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", r, re.S)]
            for r in re.findall(r"<tr[^>]*>(.*?)</tr>", m.group(1), re.S)]


def write_csv(path: pathlib.Path, headers: list[str], rows: list[list]) -> pathlib.Path:
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(headers)
        w.writerows(rows)
    return path


def make_square_geo(path: pathlib.Path, names: list[str], key: str = "navn", lat0: float = 60.0) -> pathlib.Path:
    feats = []
    for i, name in enumerate(names):
        x0, x1 = 5.0 + i * 2.0, 6.5 + i * 2.0
        y0, y1 = lat0, lat0 + 1.5
        feats.append({
            "type": "Feature",
            "properties": {key: name},
            "geometry": {"type": "Polygon", "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]},
        })
    path.write_text(json.dumps({"type": "FeatureCollection", "features": feats}, ensure_ascii=False), encoding="utf-8")
    return path


def lum(hx: str) -> float:
    lin = [c / 12.92 if (c := int(hx.lstrip("#")[i:i + 2], 16) / 255) <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for i in (0, 2, 4)]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def svg_path_aspect(regions: dict[str, dict]) -> float:
    coords = [(float(x), float(y)) for r in regions.values()
              for x, y in re.findall(r"[ML](-?\d+(?:\.\d+)?) (-?\d+(?:\.\d+)?)", r["d"])]
    xs, ys = [p[0] for p in coords], [p[1] for p in coords]
    return (max(xs) - min(xs)) / (max(ys) - min(ys))


def geo_expected_aspect(path: pathlib.Path) -> float:
    raw = json.loads(path.read_text(encoding="utf-8"))
    pts = []
    for feat in raw["features"]:
        g = feat["geometry"]
        polys = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
        for poly in polys:
            for ring in poly:
                pts.extend(ring)
    lons, lats = [p[0] for p in pts], [p[1] for p in pts]
    mean_lat = (min(lats) + max(lats)) / 2.0
    return ((max(lons) - min(lons)) * math.cos(math.radians(mean_lat))) / (max(lats) - min(lats))


def parse_svg_rings(d: str) -> list[list[tuple[float, float]]]:
    rings = []
    for seg in re.findall(r"M([^Z]+)Z", d):
        rings.append([(float(x), float(y)) for x, y in re.findall(r"(-?\d+(?:\.\d+)?) (-?\d+(?:\.\d+)?)", seg)])
    return rings


def parse_callout_dots(page: str) -> dict[str, tuple[float, float]]:
    pat = re.compile(
        r'<circle class="mp-dot guide" cx="([-\d.]+)" cy="([-\d.]+)"[^>]*/>'
        r'\s*<text class="mp-name"[^>]*>([^<]*)</text>',
        re.S,
    )
    return {html.unescape(name): (float(cx), float(cy)) for cx, cy, name in pat.findall(page)}


def main() -> int:
    s = Suite()
    rows = own_csv(DATA)
    geo_rings = own_geo_rings(GEO)
    want_aspect = geo_expected_aspect(GEO)
    rates = {r["name"]: r["cases"] / r["pop"] * 10000.0 for r in rows}
    total_cases = sum(r["cases"] for r in rows)
    total_pop = sum(r["pop"] for r in rows)
    weighted_rate = total_cases / total_pop * 10000.0
    want_rank = [r["name"] for r in sorted(rows, key=lambda r: (-rates[r["name"]], r["name"]))]

    with tempfile.TemporaryDirectory() as raw:
        work = pathlib.Path(raw)
        out = work / "map.html"
        done = call_builder("build_map", build_args(DATA, out))
        s.chk(done.returncode == 0, "builder exits 0 on normalised county map", done.stderr[-300:])
        page = out.read_text("utf-8")

        # 1. Geometry fidelity, ring counts & projected aspect ratio
        regions = parse_regions(page)
        s.eq("one SVG polygon group per GeoJSON feature", sorted(regions), sorted(geo_rings))
        s.eq("every feature emits exact ring count from GeoJSON", {k: v["rings"] for k, v in regions.items()}, geo_rings)
        got_aspect = svg_path_aspect(regions)
        s.chk(abs(got_aspect - want_aspect) < 0.02,
              "projected SVG aspect ratio matches (lon_span * cos(mean_lat)) / lat_span",
              f"got={got_aspect:.4f} want={want_aspect:.4f}")
        s.chk(f"Geometry    : {GEO.name}" in page and f"Geometri: {GEO.name}" in page, "provenance and footer trace GeoJSON file")
        s.chk("cos(63,6°)" in page, "methodology note states cosine-latitude projection")

        # 2. Normalised rates, legend agreement, ramp monotonicity
        legend = parse_legend(page)
        shaded_leg = [b for b in legend if b["band"] is not None]
        s.eq("legend emits 5 sequential bands", len(shaded_leg), B.BINS)
        s.chk(all(not regions[n]["hatch"] and regions[n]["band"] == legend_band_for(B._round(rates[n], 1), legend) for n in rates),
              "every county shade agrees with printed legend ranges")
        s.eq("all 5 bands populated across the 6 counties", len({regions[n]["band"] for n in rates}), B.BINS)
        light_lums = [lum(hx) for hx in B.RAMP]
        dark_lums = [lum(hx) for hx in B.RAMP_DARK]
        s.chk(all(a > b for a, b in zip(light_lums, light_lums[1:])), "light ramp lightness strictly decreases")
        s.chk(all(a < b for a, b in zip(dark_lums, dark_lums[1:])), "dark ramp lightness strictly increases")

        # 3. Callouts & vertical de-overlap spacing
        c_names = [(float(y), html.unescape(n)) for y, n in CALLOUT_NAME_RE.findall(page)]
        c_vals = [(float(y), html.unescape(v)) for y, v in CALLOUT_VAL_RE.findall(page)]
        s.eq("callout count matches feature count", (len(c_names), len(c_vals)), (len(geo_rings), len(geo_rings)))
        ys = [y for y, _ in c_names]
        s.chk(all(b - a >= B.CALLOUT_GAP - 0.2 for a, b in zip(ys, ys[1:])), "SVG callouts stay separated by >= CALLOUT_GAP")
        callout_map = {n: num(v) for (_, n), (_, v) in zip(c_names, c_vals)}
        s.chk(all(abs(callout_map[n] - B._round(rates[n], 1)) <= 0.051 for n in rates), "SVG callout values match independent per-head rates")

        # 4. Ranked bar panel beside map
        bars = [(html.unescape(n), sw, html.unescape(v), float(w)) for n, sw, v, w in BAR_LI_RE.findall(page)]
        s.eq("ranked bar panel sorted descending by per-head rate", [b[0] for b in bars], want_rank)
        max_r = max(rates.values())
        s.chk(all(abs(w - (rates[n] / max_r * 100.0)) <= 0.15 for n, _, _, w in bars), "ranked bar widths are zero-anchored proportional to rate")
        s.chk(all(f"mp-b{regions[n]['band']}" in sw for n, sw, _, _ in bars), "ranked bar swatches match map band classes")

        # 5. Summary sentence + area-bias note + backing table
        summary = re.search(r'<p class="summary">(.*?)</p>', page, re.S).group(1)
        s.chk("{" not in summary and "}" not in summary, "summary leaves no unfilled i18n slot", summary)
        s.chk("Østfold" in summary and "Nordland - Nordlánnda" in summary and "normalisert per 10\u00a0000 (Innbyggere)." in summary,
              "summary names highest, lowest, and per-head normalisation", summary)
        s.chk("per 10\u00a0000 i Innbyggere" not in page, "Norwegian copy avoids ungrammatical 'per 10 000 i Innbyggere'")
        want_ratio = B._round(rates["Østfold"] / rates["Nordland - Nordlánnda"], 1)
        s.chk(f"{want_ratio:.1f}".replace(".", ",") in summary, "summary prints exact high/low ratio", summary)
        s.chk("flatekart lyver med areal" in page, "methodology note warns about choropleth area bias")

        tbody = table_rows(page)
        tfoot = table_foot_rows(page)
        s.eq("table sorted identically to ranked bars", [r[0] for r in tbody], want_rank)
        s.chk(all(len(r) == 5 for r in tbody), "normalised table has 5 columns (region, rate, raw, pop, share)")
        by_name = {r["name"]: r for r in rows}
        s.chk(all(abs(num(r[1]) - B._round(rates[r[0]], 1)) <= 0.051
                  and abs(num(r[2]) - by_name[r[0]]["cases"]) <= 0.01
                  and abs(num(r[3]) - by_name[r[0]]["pop"]) <= 0.01
                  and abs(num(r[4]) - B._round(by_name[r[0]]["cases"] / total_cases * 100.0, 1)) <= 0.11
                  for r in tbody), "every backing table cell matches independent re-derivation")
        s.chk(len(tfoot) == 1
              and abs(num(tfoot[0][1]) - B._round(weighted_rate, 1)) <= 0.051
              and abs(num(tfoot[0][2]) - total_cases) <= 0.01
              and abs(num(tfoot[0][3]) - total_pop) <= 0.01
              and abs(num(tfoot[0][4]) - 100.0) <= 0.01,
              "table footer shows weighted aggregate rate, raw total, pop total, and 100%", str(tfoot))

        # 6. Self-contained, script-free, pinned byte-identity, LF data file
        s.chk("<script" not in page.lower() and check_self_contained(page)[0], "page is self-contained with zero script tags")
        s.chk(out.read_bytes() == PAGE.read_bytes(), "pinned rebuild matches committed fylkeskart.html byte for byte")
        s.chk(b"\r" not in DATA.read_bytes(), "fylkestall.csv uses pure LF line endings")

        # 7. Raw-value mode (without --pop) + --unit
        raw_out = work / "raw.html"
        r_raw = call_builder("build_map", build_args(DATA, raw_out, "--unit", "saker", pop=None))
        s.chk(r_raw.returncode == 0, "builder exits 0 in raw mode without --pop", r_raw.stderr[-200:])
        raw_page = raw_out.read_text("utf-8")
        raw_rank = [r["name"] for r in sorted(rows, key=lambda r: (-r["cases"], r["name"]))]
        s.eq("raw mode ranks Vestland first instead of Østfold", [r[0] for r in table_rows(raw_page)], raw_rank)
        s.chk(all(len(r) == 3 for r in table_rows(raw_page)), "raw mode table has 3 columns")
        s.chk("ujusterte totaler" in raw_page and "uten befolkningsjustering" in raw_page and "\u00a0saker" in raw_page,
              "raw mode states unadjusted totals and renders --unit suffix")

        # 8. Missing-data county hatching, real zero vs missing, flat scale, single-region & narrow-range scales
        sub_csv = write_csv(work / "five.csv", ["Fylke", "Saker", "Innbyggere"],
                            [[r["name"], int(r["cases"]), int(r["pop"])] for r in rows if r["name"] != "Innlandet"])
        miss_out = work / "miss.html"
        r_miss = call_builder("build_map", build_args(sub_csv, miss_out))
        s.chk(r_miss.returncode == 0, "builder exits 0 with 5 of 6 counties in CSV", r_miss.stderr[-200:])
        miss_page = miss_out.read_text("utf-8")
        m_regs = parse_regions(miss_page)
        s.chk(m_regs["Innlandet"]["hatch"] and m_regs["Innlandet"]["band"] is None
              and all(not m_regs[k]["hatch"] for k in m_regs if k != "Innlandet"),
              "only the missing county (Innlandet) is hatched")
        s.chk(any(b["missing"] and "Ingen data" in b["text"] for b in parse_legend(miss_page)),
              "legend adds missing-data hatched swatch when a region lacks data")
        s.chk("1 av 6 regioner i geometrien mangler rad" in miss_page, "methodology note counts missing regions")
        s.chk(table_rows(miss_page)[-1] == ["Innlandet", "\u2013", "\u2013", "\u2013", "\u2013"],
              "missing county appears at bottom of table with dashes")

        one_csv = write_csv(work / "one.csv", ["Fylke", "Saker", "Innbyggere"], [[rows[0]["name"], int(rows[0]["cases"]), int(rows[0]["pop"])]])
        one_out = work / "one.html"
        r_one = call_builder("build_map", build_args(one_csv, one_out))
        one_page = one_out.read_text("utf-8")
        s.chk(r_one.returncode == 0 and "Bare én region har data:" in one_page,
              "single-region extract emits dedicated single-region summary")

        zero_csv = write_csv(work / "zero.csv", ["Fylke", "Saker", "Innbyggere"],
                             [[r["name"], 0 if r["name"] == "Agder" else int(r["cases"]), int(r["pop"])] for r in rows])
        zero_out = work / "zero.html"
        r_zero = call_builder("build_map", build_args(zero_csv, zero_out))
        zero_page = zero_out.read_text("utf-8")
        s.chk(r_zero.returncode == 0 and not parse_regions(zero_page)["Agder"]["hatch"]
              and "kan ikke deles på null" in zero_page,
              "real zero is shaded (not hatched) and summary guards zero ratio")

        flat_csv = write_csv(work / "flat.csv", ["Fylke", "Saker", "Innbyggere"], [[r["name"], 100, 10000] for r in rows])
        flat_out = work / "flat.html"
        r_flat = call_builder("build_map", build_args(flat_csv, flat_out))
        flat_page = flat_out.read_text("utf-8")
        s.chk(r_flat.returncode == 0 and len(parse_legend(flat_page)) == 1 and "ingen spredning" in flat_page,
              "flat scale collapses cleanly to 1 band and notes no spread")

        # Narrow-range scales never collapse to 1 flat band or carry dead fill/dark keys
        for tag, vals in (("0.01..0.05", [0.01, 0.02, 0.03, 0.04, 0.05]), ("0.001..0.009", [0.001, 0.005, 0.009])):
            nbins, ndec = B.scale_of(vals, 2)
            s.chk(len(nbins) == B.BINS and all("fill" not in b and "dark" not in b for b in nbins),
                  f"scale_of({tag}) returns 5 clean bins without dead fill/dark keys",
                  f"len={len(nbins)} dec={ndec}")
            names = [f"R{i + 1}" for i in range(len(vals))]
            n_geo = make_square_geo(work / f"narrow_{tag}.geojson", names)
            n_csv = write_csv(work / f"narrow_{tag}.csv", ["Fylke", "Saker"], list(zip(names, vals)))
            n_out = work / f"narrow_{tag}.html"
            r_n = call_builder("build_map", build_args(n_csv, n_out, geo=n_geo, geo_key="navn", pop=None))
            n_page = n_out.read_text("utf-8")
            n_leg = [b for b in parse_legend(n_page) if b["band"] is not None]
            n_regs = parse_regions(n_page)
            s.chk(r_n.returncode == 0 and len(n_leg) == B.BINS and len({b["text"] for b in n_leg}) == B.BINS
                  and "fargen skiller ingenting" not in n_page and len({n_regs[k]["band"] for k in names}) == len(vals),
                  f"narrow range {tag} renders 5 distinct legend bands with zero summary contradiction")

        # Donut / enclave polygon (Akershus wrapping centered Oslo hole)
        outer_ring = [[10.0, 59.5], [12.0, 59.5], [12.0, 60.5], [10.0, 60.5], [10.0, 59.5]]
        hole_ring = [[10.5, 59.75], [11.5, 59.75], [11.5, 60.25], [10.5, 60.25], [10.5, 59.75]]
        donut_geo = work / "enclave.geojson"
        donut_geo.write_text(json.dumps({
            "type": "FeatureCollection",
            "features": [
                {"type": "Feature", "properties": {"navn": "Akershus"}, "geometry": {"type": "Polygon", "coordinates": [outer_ring, hole_ring]}},
                {"type": "Feature", "properties": {"navn": "Oslo"}, "geometry": {"type": "Polygon", "coordinates": [hole_ring]}},
            ],
        }), encoding="utf-8")
        donut_csv = write_csv(work / "enclave.csv", ["Fylke", "Saker"], [["Akershus", 120], ["Oslo", 240]])
        donut_out = work / "enclave.html"
        r_d = call_builder("build_map", build_args(donut_csv, donut_out, geo=donut_geo, geo_key="navn", pop=None))
        donut_page = donut_out.read_text("utf-8")
        d_regs = parse_regions(donut_page)
        d_dots = parse_callout_dots(donut_page)
        ak_rings = parse_svg_rings(d_regs["Akershus"]["d"])
        ak_dot = d_dots["Akershus"]
        s.chk(r_d.returncode == 0 and len(ak_rings) == 2
              and B._in_ring(ak_dot[0], ak_dot[1], ak_rings[0], 1.0)
              and not B._in_ring(ak_dot[0], ak_dot[1], ak_rings[1], 1.0),
              "donut/enclave anchor dot lands strictly inside outer ring and strictly outside centered hole",
              f"dot={ak_dot}")
        # Also verify net-area selection in MultiPolygon subtracts hole area
        cos_d = math.cos(math.radians(60.0))
        net_a, gcx, gcy = B._poly_centroid([[(p[0], p[1]) for p in outer_ring], [(p[0], p[1]) for p in hole_ring]], cos_d)
        want_net_a = (2.0 * 1.0 - 1.0 * 0.5) * cos_d
        s.chk(abs(net_a - want_net_a) < 1e-9
              and B._in_poly(gcx, gcy, [[(p[0], p[1]) for p in outer_ring], [(p[0], p[1]) for p in hole_ring]], cos_d),
              "_poly_centroid subtracts hole area and keeps centroid strictly inside polygon")

        # JSON input with numeric 0 values (and region key 0) accepted cleanly
        zero_json_geo = work / "zero_key.geojson"
        zero_json_geo.write_text(json.dumps({
            "type": "FeatureCollection",
            "features": [
                {"type": "Feature", "properties": {"id": 0}, "geometry": {"type": "Polygon", "coordinates": [[[5.0, 60.0], [6.5, 60.0], [6.5, 61.5], [5.0, 61.5], [5.0, 60.0]]]}},
                {"type": "Feature", "properties": {"id": 1}, "geometry": {"type": "Polygon", "coordinates": [[[7.0, 60.0], [8.5, 60.0], [8.5, 61.5], [7.0, 61.5], [7.0, 60.0]]]}},
            ],
        }), encoding="utf-8")
        zero_json = work / "zero_data.json"
        zero_json.write_text(json.dumps([{"Fylke": 0, "Saker": 0}, {"Fylke": 1, "Saker": 25}]), encoding="utf-8")
        zero_json_out = work / "zero_json.html"
        r_zj = call_builder("build_map", build_args(zero_json, zero_json_out, geo=zero_json_geo, geo_key="id", pop=None))
        zj_regs = parse_regions(zero_json_out.read_text("utf-8")) if r_zj.returncode == 0 else {}
        s.chk(r_zj.returncode == 0 and "0" in zj_regs and not zj_regs["0"]["hatch"] and zj_regs["0"]["band"] == 0,
              "JSON input with numeric 0 key and 0 value is accepted and shaded (never hatched)", r_zj.stderr[-200:])

        # 9. Hostile <script>& escaping
        hostile_name = '<script>alert(1)</script>&"x"'
        h_geo = make_square_geo(work / "hostile.geojson", [hostile_name, "Safe"])
        h_csv = write_csv(work / "hostile.csv", ["Fylke", "Saker"], [[hostile_name, 42], ["Safe", 10]])
        h_out = work / "hostile.html"
        r_h = call_builder("build_map", build_args(h_csv, h_out, geo=h_geo, geo_key="navn", pop=None))
        h_page = h_out.read_text("utf-8")
        s.chk(r_h.returncode == 0 and "<script" not in h_page.lower() and "&lt;script&gt;alert(1)&lt;/script&gt;&amp;&quot;x&quot;" in h_page,
              "hostile <script>& region name is HTML-escaped with zero raw script tags")

        # 10. English (--lang en) clean of Norwegian chrome
        en_out = work / "en.html"
        r_en = call_builder("build_map", build_args(DATA, en_out, lang="en"))
        en_page = en_out.read_text("utf-8")
        s.chk(r_en.returncode == 0, "builder exits 0 with --lang en", r_en.stderr[-200:])
        check_en_clean(s, en_page, ("Skalaen", "Rangering", "Slik er bildet laget", "Ingen data", "Totalt", "Andel", "Geometri:"))
        s.chk("Figures are normalised per 10\u2009000 (Innbyggere)." in en_page and "times higher" in en_page,
              "English summary renders filled slots cleanly")
        s.chk("per 10\u2009000 in Innbyggere" not in en_page, "English copy avoids ungrammatical 'per 10 000 in Innbyggere'")

        # 11. Refusals (all exit 2 via die())
        bad_json = work / "bad.geojson"; bad_json.write_text("{not json", encoding="utf-8")
        bad_utf8_geo = work / "bin.geojson"; bad_utf8_geo.write_bytes(b"\xff\xfe\x00")
        not_fc = work / "notfc.geojson"; not_fc.write_text('{"type":"Feature","properties":{},"geometry":null}', encoding="utf-8")
        empty_fc = work / "empty.geojson"; empty_fc.write_text('{"type":"FeatureCollection","features":[]}', encoding="utf-8")
        point_geo = work / "pt.geojson"; point_geo.write_text(json.dumps({
            "type": "FeatureCollection",
            "features": [{"type": "Feature", "properties": {"navn": "A"}, "geometry": {"type": "Point", "coordinates": [10, 60]}}],
        }), encoding="utf-8")
        empty_geom = work / "eg.geojson"; empty_geom.write_text(json.dumps({
            "type": "FeatureCollection",
            "features": [{"type": "Feature", "properties": {"navn": "A"}, "geometry": {"type": "Polygon", "coordinates": []}}],
        }), encoding="utf-8")
        no_key_geo = work / "nokey.geojson"; no_key_geo.write_text(json.dumps({
            "type": "FeatureCollection",
            "features": [{"type": "Feature", "properties": {"other": "A"}, "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]}}],
        }), encoding="utf-8")
        utm_geo = work / "utm.geojson"; utm_geo.write_text(json.dumps({
            "type": "FeatureCollection",
            "features": [{"type": "Feature", "properties": {"navn": "Agder"}, "geometry": {"type": "Polygon", "coordinates": [[[262000, 6650000], [265000, 6650000], [265000, 6653000], [262000, 6650000]]]}}],
        }), encoding="utf-8")
        nul_geo = work / "nul.geojson"; nul_geo.write_text(json.dumps({
            "type": "FeatureCollection",
            "features": [{"type": "Feature", "properties": {"navn": "Agder\x00"}, "geometry": {"type": "Polygon", "coordinates": [[[5, 60], [6, 60], [6, 61], [5, 60]]]}}],
        }), encoding="utf-8")
        dup_geo = make_square_geo(work / "dup.geojson", ["A", "A"])
        many_geo = make_square_geo(work / "many.geojson", [f"R{i}" for i in range(B.MAX_REGIONS + 1)])

        unmatched_csv = write_csv(work / "unm.csv", ["Fylke", "Saker", "Innbyggere"], [["Oslo", 50, 700000]])
        dup_csv = write_csv(work / "dupr.csv", ["Fylke", "Saker", "Innbyggere"], [["Agder", 10, 1000], ["Agder", 20, 1000]])
        neg_csv = write_csv(work / "neg.csv", ["Fylke", "Saker", "Innbyggere"], [["Agder", -5, 1000]])
        nan_csv = write_csv(work / "nan.csv", ["Fylke", "Saker", "Innbyggere"], [["Agder", "NaN", 1000]])
        inf_csv = write_csv(work / "inf.csv", ["Fylke", "Saker", "Innbyggere"], [["Agder", "Inf", 1000]])
        word_csv = write_csv(work / "word.csv", ["Fylke", "Saker", "Innbyggere"], [["Agder", "mange", 1000]])
        huge_csv = write_csv(work / "huge.csv", ["Fylke", "Saker", "Innbyggere"], [["Agder", "1e27", 1000]])
        norm_huge_csv = write_csv(work / "norm_huge.csv", ["Fylke", "Saker", "Innbyggere"], [["Agder", "1e12", "1e-6"]])
        corrupt_csv = work / "corrupt.csv"; corrupt_csv.write_text("Fylke,Saker,Innbyggere\nAgder,10,1000,EXTRA\n", encoding="utf-8")
        nul_csv = work / "nul.csv"; nul_csv.write_bytes(b"Fylke;Saker;Innbyggere\nAgder\x00;10;1000\n")
        nul_json = work / "nul.json"; nul_json.write_text(json.dumps([{"Fylke": "Agder\x00", "Saker": 10, "Innbyggere": 1000}]), encoding="utf-8")
        pop0_csv = write_csv(work / "pop0.csv", ["Fylke", "Saker", "Innbyggere"], [["Agder", 10, 0]])
        popneg_csv = write_csv(work / "popn.csv", ["Fylke", "Saker", "Innbyggere"], [["Agder", 10, -50]])
        bad_utf8_csv = work / "bin.csv"; bad_utf8_csv.write_bytes(b"\xff\xfe\x80\x81")
        nocol_csv = write_csv(work / "nocol.csv", ["Fylke", "Andre"], [["Agder", 10]])

        refusals = [
            ("missing geojson", build_args(DATA, work / "r.html", geo=work / "missing.geojson"), "does not exist"),
            ("invalid json geojson", build_args(DATA, work / "r.html", geo=bad_json), "cannot read GeoJSON"),
            ("non-UTF-8 geojson", build_args(DATA, work / "r.html", geo=bad_utf8_geo), "cannot read GeoJSON"),
            ("non-FeatureCollection", build_args(DATA, work / "r.html", geo=not_fc), "FeatureCollection"),
            ("empty features", build_args(DATA, work / "r.html", geo=empty_fc), "no features"),
            ("unsupported Point geometry", build_args(DATA, work / "r.html", geo=point_geo, geo_key="navn"), "unsupported or empty"),
            ("empty Polygon coordinates", build_args(DATA, work / "r.html", geo=empty_geom, geo_key="navn"), "unsupported or empty"),
            ("UTM EPSG:25833 coordinates", build_args(DATA, work / "r.html", geo=utm_geo, geo_key="navn"), "WGS84"),
            ("NUL byte in GeoJSON property", build_args(DATA, work / "r.html", geo=nul_geo, geo_key="navn"), "NUL byte"),
            ("missing --geo-key", build_args(DATA, work / "r.html", geo=no_key_geo, geo_key="navn"), "missing 'navn'"),
            ("duplicate GeoJSON key", build_args(DATA, work / "r.html", geo=dup_geo, geo_key="navn"), "duplicate region key"),
            (">40 regions in GeoJSON", build_args(DATA, work / "r.html", geo=many_geo, geo_key="navn"), "ceiling"),
            ("missing CSV column", build_args(nocol_csv, work / "r.html", pop=None), "not a column"),
            ("corrupt CSV with extra column", build_args(corrupt_csv, work / "r.html"), "malformed CSV row"),
            ("NUL byte in CSV label", build_args(nul_csv, work / "r.html"), "NUL"),
            ("NUL byte in JSON label", build_args(nul_json, work / "r.html"), "NUL byte"),
            ("unmatched CSV region", build_args(unmatched_csv, work / "r.html"), "is not in"),
            ("duplicate CSV region", build_args(dup_csv, work / "r.html"), "duplicate region"),
            ("negative value", build_args(neg_csv, work / "r.html"), "negative value"),
            ("NaN value", build_args(nan_csv, work / "r.html"), "finite number"),
            ("Inf value", build_args(inf_csv, work / "r.html"), "finite number"),
            ("non-numeric value", build_args(word_csv, work / "r.html"), "finite number"),
            ("1e27 magnitude overflow", build_args(huge_csv, work / "r.html"), "ceiling"),
            ("normalised magnitude overflow", build_args(norm_huge_csv, work / "r.html"), "ceiling"),
            ("pop == 0", build_args(pop0_csv, work / "r.html"), "positive number"),
            ("pop < 0", build_args(popneg_csv, work / "r.html"), "positive number"),
            ("--per <= 0", build_args(DATA, work / "r.html", per="0"), "positive integer"),
            ("non-UTF-8 CSV", build_args(bad_utf8_csv, work / "r.html"), "could not read"),
        ]
        for label, argv, needle in refusals:
            res = call_builder("build_map", argv)
            s.chk(res.returncode == 2 and needle in res.stderr, f"refuses {label}", f"rc={res.returncode} err={res.stderr[-120:]}")

        # 12. Five load-bearing mutation controls
        m1 = work / "m1.html"
        call_mutated("build_map", [("cos_lat = math.cos(math.radians(mean_lat))", "cos_lat = 1.0")], build_args(DATA, m1))
        m1_aspect = svg_path_aspect(parse_regions(m1.read_text("utf-8")))
        s.chk(abs(m1_aspect - want_aspect) > 0.2,
              "mutation 1: dropped cosine-latitude projection caught geometrically by aspect ratio",
              f"m1={m1_aspect:.4f} want={want_aspect:.4f}")

        m2 = work / "m2.html"
        call_mutated("build_map", [
            ('metrics = {n: (d["raw"] / d["pop"] * args.per if args.pop else d["raw"]) for n, d in records.items()}',
             'metrics = {n: d["raw"] for n, d in records.items()}'),
        ], build_args(DATA, m2))
        s.chk([r[0] for r in table_rows(m2.read_text("utf-8"))] != want_rank,
              "mutation 2: bypassed per-head normalisation caught by ranking check")

        r_m3 = call_mutated("build_map", [
            ('if name not in geo_names: die(f"{where}: region {name!r} is not in {geo_name} (key {geo_key!r}).")',
             'if name not in geo_names: continue'),
        ], build_args(unmatched_csv, work / "m3.html"))
        s.chk(r_m3.returncode == 0 or "is not in" not in r_m3.stderr,
              "mutation 3: silently dropped unmatched CSV region caught by refusal check")

        m4 = work / "m4.html"
        call_mutated("build_map", [
            ('("mp-poly mp-none", \' fill="url(#mp-none)"\'', '("mp-poly mp-b0", ""'),
        ], build_args(sub_csv, m4))
        s.chk(not parse_regions(m4.read_text("utf-8"))["Innlandet"]["hatch"],
              "mutation 4: unhatched missing county caught")

        m5 = work / "m5.html"
        call_mutated("build_map", [
            ("for i in range(1, len(ys)): ys[i] = max(ys[i], ys[i - 1] + CALLOUT_GAP)",
             "for i in range(1, len(ys)): ys[i] = ys[i]"),
        ], build_args(DATA, m5))
        m5_ys = [float(y) for y, _ in CALLOUT_NAME_RE.findall(m5.read_text("utf-8"))]
        s.chk(any(b - a < B.CALLOUT_GAP - 0.2 for a, b in zip(m5_ys, m5_ys[1:])),
              "mutation 5: disabled callout de-overlap caught")

        # 13. Browser checks (skipped cleanly under TUN_NO_BROWSER=1)
        if os.environ.get("TUN_NO_BROWSER") != "1" and has_playwright():
            import pw_pool
            import verify_a11y
            import verify_viewports

            pw_pool.activate()
            from playwright.sync_api import sync_playwright

            check_svg_layout(s, PAGE, ".mp-poly", ".mp-name, .mp-val", clip_sel=".mp-name, .mp-val")

            # 36-char bold label + --unit fixture must have zero SVG clipping on left or right
            long_names = [
                "Møre og Romsdal og Vestfold Telemark",  # 36 chars
                "Trøndelag – Nordland og Troms fylker",  # 36 chars
            ]
            assert all(len(n) == B.MAX_LABEL for n in long_names)
            long_geo = make_square_geo(work / "long36.geojson", long_names)
            long_csv = write_csv(work / "long36.csv", ["Fylke", "Saker"], [[long_names[0], 123456], [long_names[1], 98765]])
            long_out = work / "long36.html"
            r_long = call_builder("build_map", build_args(long_csv, long_out, "--unit", "saker/10k", geo=long_geo, geo_key="navn", pop=None))
            s.chk(r_long.returncode == 0, "36-char bold label + --unit fixture builds cleanly", r_long.stderr[-200:])
            check_svg_layout(s, long_out, ".mp-poly", ".mp-name, .mp-val", clip_sel=".mp-name, .mp-val")

            with sync_playwright() as pw:
                browser = pw.chromium.launch()
                ctx = browser.new_context(viewport={"width": 1400, "height": 1000})
                view = ctx.new_page()
                view.goto(long_out.resolve().as_uri())
                view.wait_for_selector(".mp-poly")
                clipped = view.evaluate("""() => {
                    const svg = document.querySelector('svg');
                    const sr = svg.getBoundingClientRect();
                    const vbW = svg.viewBox.baseVal.width;
                    const bad = [];
                    for (const el of svg.querySelectorAll('.mp-name, .mp-val')) {
                        const r = el.getBoundingClientRect();
                        const bb = el.getBBox();
                        if (r.left < sr.left - 0.5 || r.right > sr.right + 0.5 || bb.x + bb.width > vbW + 0.5) {
                            bad.push({t: el.textContent.trim(), rRight: r.right, sRight: sr.right, bbRight: bb.x + bb.width, vbW});
                        }
                    }
                    return bad;
                }""")
                s.chk(not clipped, "36-char bold labels and --unit values never clip SVG viewBox", str(clipped))

                # Print-media check: .mp-layout switches from 2 columns on desktop screen to 1 column in print
                view.goto(PAGE.resolve().as_uri())
                view.wait_for_selector(".mp-layout")
                screen_cols = view.evaluate("getComputedStyle(document.querySelector('.mp-layout')).gridTemplateColumns")
                view.emulate_media(media="print")
                print_cols = view.evaluate("getComputedStyle(document.querySelector('.mp-layout')).gridTemplateColumns")
                s.chk(len(screen_cols.split()) == 2 and len(print_cols.split()) == 1,
                      "print media switches .mp-layout from 2 columns to single-column grid",
                      f"screen={screen_cols!r} print={print_cols!r}")
                ctx.close()
                browser.close()

            for mode_lbl, dark, theme in (("light", False, ""), ("dark scheme", True, ""), ("data-theme=dark", False, "dark")):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc = verify_a11y.check(out, ("chromium",), quiet=False, dark=dark, theme=theme, cvd=True)
                cvd_out = buf.getvalue()
                s.chk(rc == 0 and "5 series colour(s) checked" in cvd_out and "0 finding(s)" in cvd_out,
                      f"verify_a11y --cvd passes in {mode_lbl}", cvd_out.strip())
            tmp_copy = work / "vp-copy.html"
            shutil.copyfile(PAGE, tmp_copy)
            vbuf = io.StringIO()
            with contextlib.redirect_stdout(vbuf):
                vrc = verify_viewports.check(tmp_copy, work / "vp-shots", quiet=False, engines=("chromium",), no_screenshots=True)
            s.chk(vrc == 0, "verify_viewports passes all 6 viewports on temp copy", vbuf.getvalue().strip())
        else:
            print("  ~ browser checks skipped (TUN_NO_BROWSER=1 or playwright unavailable)")

    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
