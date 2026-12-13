#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build a standalone region map: real GeoJSON shapes, printed values, and ranked bars beside it."""
from __future__ import annotations

import csv, html, json, math, pathlib, sys
from decimal import Decimal, ROUND_HALF_UP

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import i18n, static_page, tun_svg  # noqa: E402
from static_page import decimals_of, mix_hex  # noqa: E402
from tun_core import die  # noqa: E402
from tun_svg import RAMP  # noqa: E402

TEMPLATE, STRINGS = ROOT / "templates" / "static-page.html", "map"
BINS, MAX_REGIONS, MAX_LABEL = 5, 40, 36
MAP_W, MAX_MAP_H, CALLOUT_GAP = 288, 528, 48
RAMP_DARK = tuple(mix_hex("#0e1c2e", "#9cc0e8", f) for f in (0.18, 0.38, 0.58, 0.79, 1.00))

_LIGHT_VARS = "".join(f"--mp-b{i}:{RAMP[i]};" for i in range(BINS)) + "--mp-edge:#6f86a3;--hatch-1:#f2f2f2;--hatch-2:#c8c8c8"
_DARK_VARS = "".join(f"--mp-b{i}:{RAMP_DARK[i]};" for i in range(BINS)) + "--mp-edge:#0e1c2e;--hatch-1:#1d3448;--hatch-2:#5f8ab0"
_BAND_CSS = "".join(f".mp-b{i}{{fill:var(--mp-b{i})}}.sw.mp-b{i},.mp-sw.mp-b{i}{{background:var(--mp-b{i})}}" for i in range(BINS))

SHAPE_CSS = f""":root{{{_LIGHT_VARS}}}{_BAND_CSS}
.mp-layout{{display:grid;grid-template-columns:minmax(0,1fr);gap:1.25rem;align-items:start}}
.mp-map-col,.mp-rank{{min-width:0}}.mp-map-col h2{{margin:1.25rem 0 .25rem}}
@media (min-width:68rem){{.mp-layout{{grid-template-columns:minmax(0,1.25fr) minmax(0,1fr)}}}}
.mp-poly{{stroke:var(--mp-edge);stroke-width:.9;stroke-linejoin:round}}
#mp-none .hatch-bg{{fill:var(--hatch-1)}}#mp-none .hatch-line{{stroke:var(--hatch-2)}}
.mp-leader{{fill:none;stroke:var(--muted);stroke-width:1;stroke-opacity:.75}}
.mp-dot{{fill:var(--ink);stroke:var(--panel);stroke-width:1.4}}
.mp-name{{fill:var(--ink);font-size:14px;font-weight:600}}
.mp-val{{fill:var(--muted);font-size:14px;font-variant-numeric:tabular-nums}}
.legend{{list-style:none;padding:0;margin:.5rem 0 0}}.legend li{{display:flex;align-items:center;gap:.5rem;font-size:.875rem;line-height:1.5}}
.legend .sw,.mp-sw{{display:inline-block;width:1.25rem;height:.875rem;border:1px solid var(--mp-edge);border-radius:.1875rem;flex:none}}
.mp-sw{{width:.875rem;height:.875rem}}.legend .rg{{font-variant-numeric:tabular-nums;color:var(--ink)}}
.sw-none{{background:repeating-linear-gradient(45deg,var(--hatch-1) 0 .1875rem,var(--hatch-2) .1875rem .375rem)}}
.mp-rank{{background:var(--panel);border:1px solid var(--line);border-radius:.5rem;padding:1rem 1.25rem}}
.mp-rank h2{{margin:0 0 .25rem}}.mp-rank-sub{{margin:0 0 1rem;font-size:.875rem;line-height:1.5;color:var(--muted)}}
.mp-bars{{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:.875rem}}
.mp-row-head{{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:baseline;gap:.25rem .75rem;font-size:.875rem;line-height:1.5}}
.mp-rlabel{{display:inline-flex;align-items:center;gap:.5rem;font-weight:600;color:var(--ink)}}
.mp-rval{{font-variant-numeric:tabular-nums;color:var(--ink);white-space:nowrap}}.mp-rmeta{{color:var(--muted);font-weight:400}}
.mp-track{{height:.625rem;margin-top:.25rem;background:var(--brand-soft);border-radius:.25rem;overflow:hidden}}
.mp-fill{{height:100%;background:var(--brand);border-radius:.25rem}}
.meta{{margin:0;padding-left:1.25rem;font-size:.875rem;line-height:1.5;color:var(--muted)}}.meta li{{margin:.25rem 0}}
tfoot th,tfoot td{{font-weight:600;background:var(--brand-soft);color:var(--on-brand-soft);border-bottom:0}}
@media screen{{:root[data-theme="dark"]{{{_DARK_VARS}}}}}"""
DARK_CSS = f"  :root:not([data-theme]){{{_DARK_VARS}}}"
PRINT_CSS = "  .meta{color:#000}.mp-layout{grid-template-columns:1fr}"


def _check_magnitude(value: float, what: str) -> float:
    if not math.isfinite(value) or abs(value) > static_page.MAX_MAGNITUDE:
        die(f"{what} ({value:g}) exceeds the safe magnitude ceiling ({static_page.MAX_MAGNITUDE:g}).")
    return value


def _round(value: float, dec: int) -> float:
    return float(Decimal(str(value)).quantize(Decimal(1).scaleb(-dec), rounding=ROUND_HALF_UP))


def fmt(value: float, lang: str, dec: int = 0) -> str:
    text = f"{Decimal(str(value)).quantize(Decimal(1).scaleb(-dec), rounding=ROUND_HALF_UP):,.{dec}f}"
    return text.replace(",", "\u00a0").replace(".", ",") if lang == "nb" else text.replace(",", "\u2009")


def fmt_val(value: float, lang: str, dec: int, unit: str) -> str:
    txt = fmt(value, lang, dec)
    return f"{txt}\u00a0{unit}" if unit else txt


def _parse_ring(ring: object, where: str) -> list[tuple[float, float]]:
    if not isinstance(ring, list) or len(ring) < 3:
        die(f"{where} has an unsupported or empty geometry.")
    pts = []
    for pt in ring:
        if not isinstance(pt, list) or len(pt) < 2 or not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v)) for v in pt[:2]):
            die(f"{where} has an invalid coordinate.")
        lon, lat = float(pt[0]), float(pt[1])
        if not (-180.0 <= lon <= 180.0 and -90.0 <= lat <= 90.0):
            die(f"{where} has out-of-range coordinate ({lon:g}, {lat:g}): coordinates must be WGS84 longitude/latitude degrees (EPSG:4326); reproject projected/UTM GeoJSON (e.g. EPSG:25833) first.")
        pts.append((lon, lat))
    return pts


def load_geojson(path: pathlib.Path, geo_key: str) -> list[dict]:
    if not path.is_file(): die(f"{path} does not exist.")  # noqa: E701
    if "\x00" in geo_key: die("--geo-key contains a NUL byte.")  # noqa: E701
    try: raw = json.loads(path.read_text(encoding="utf-8-sig"))  # noqa: E701
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc: die(f"{path.name}: cannot read GeoJSON ({exc}).")  # noqa: E701
    if not isinstance(raw, dict) or raw.get("type") != "FeatureCollection": die(f"{path.name}: expected a GeoJSON FeatureCollection.")  # noqa: E701
    feats = raw.get("features")
    if not isinstance(feats, list) or not feats: die(f"{path.name}: FeatureCollection has no features.")  # noqa: E701
    if len(feats) > MAX_REGIONS: die(f"{path.name}: {len(feats)} features exceeds the {MAX_REGIONS}-region ceiling.")  # noqa: E701
    seen, out = set(), []
    for idx, feat in enumerate(feats, 1):
        if not isinstance(feat, dict) or not isinstance(feat.get("properties"), dict): die(f"{path.name}: feature {idx} has no properties object.")  # noqa: E701
        props = feat["properties"]
        if any(isinstance(k, str) and "\x00" in k for k in props):
            die(f"{path.name}: feature {idx} properties contains a NUL byte.")
        raw_name = props.get(geo_key)
        raw_text = "" if raw_name is None else str(raw_name)
        if "\x00" in raw_text:
            die(f"{path.name}: feature {idx}: {geo_key!r} contains a NUL byte.")
        name = raw_text.strip()
        if not name: die(f"{path.name}: feature {idx} is missing {geo_key!r} in properties.")  # noqa: E701
        if name in seen: die(f"{path.name}: duplicate region key {name!r} in {geo_key!r}.")  # noqa: E701
        seen.add(name)
        geom = feat.get("geometry")
        if not isinstance(geom, dict) or geom.get("type") not in ("Polygon", "MultiPolygon"):
            die(f"{path.name}: {name!r} has an unsupported or empty geometry.")
        raw_polys = [geom.get("coordinates")] if geom["type"] == "Polygon" else geom.get("coordinates")
        if not isinstance(raw_polys, list) or not raw_polys or any(not isinstance(p, list) or not p for p in raw_polys):
            die(f"{path.name}: {name!r} has an unsupported or empty geometry.")
        out.append({"name": name, "polys": [[_parse_ring(r, f"{path.name}: {name!r}") for r in poly] for poly in raw_polys]})
    return out


def load_data(path: pathlib.Path, region_col: str, val_col: str, pop_col: str | None,
              geo_names: set[str], geo_name: str, geo_key: str) -> dict[str, dict]:
    req = [(region_col, "--region"), (val_col, "--value"), *(([(pop_col, "--pop")]) if pop_col else [])]
    try: rows, _ = static_page.load_rows(path, req, coerce=False)  # noqa: E701
    except csv.Error as exc: die(f"could not read {path.name}: {exc}")  # noqa: E701
    out: dict[str, dict] = {}
    for idx, row in enumerate(rows, 2):
        static_page.check_row_shape(row, path, idx)
        where = f"{path.name}:{idx}"
        name = static_page.cell_text(row, region_col, where=where)
        if not name: die(f"{where}: {region_col!r} is empty.")  # noqa: E701
        if name in out: die(f"{where}: duplicate region {name!r}.")  # noqa: E701
        if name not in geo_names: die(f"{where}: region {name!r} is not in {geo_name} (key {geo_key!r}).")  # noqa: E701
        val = static_page.parse_finite(row.get(val_col), where, val_col, "--value", context=name)
        if val < 0: die(f"{where}: {name!r} holds a negative value ({val}).")  # noqa: E701
        if val == 0: val = 0.0  # noqa: E701
        pop = None
        if pop_col:
            pop = static_page.parse_finite(row.get(pop_col), where, pop_col, "--pop", context=name)
            if pop <= 0:
                die(f"{where}: {pop_col!r} for {name!r} must be a positive number, got {row.get(pop_col)!r}.")
        out[name] = {"raw": val, "pop": pop}
    if not out: die(f"{path.name}: no data rows found.")  # noqa: E701
    if len(out) > MAX_REGIONS: die(f"{len(out)} regions exceeds the {MAX_REGIONS}-region ceiling.")  # noqa: E701
    return out


def _in_ring(x: float, y: float, ring: list[tuple[float, float]], cos_lat: float) -> bool:
    inside = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        x1, x2 = x1 * cos_lat, x2 * cos_lat
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def _in_poly(x: float, y: float, poly: list[list[tuple[float, float]]], cos_lat: float) -> bool:
    return _in_ring(x, y, poly[0], cos_lat) and not any(_in_ring(x, y, h, cos_lat) for h in poly[1:])


def _ring_area_centroid(ring: list[tuple[float, float]], cos_lat: float) -> tuple[float, float, float]:
    area = cx = cy = 0.0
    for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]):
        x0, x1 = x0 * cos_lat, x1 * cos_lat
        c = x0 * y1 - x1 * y0
        area += c; cx += (x0 + x1) * c; cy += (y0 + y1) * c  # noqa: E702
    xs, ys = [p[0] * cos_lat for p in ring], [p[1] for p in ring]
    if abs(area) < 1e-12: return 0.0, sum(xs) / len(xs), sum(ys) / len(ys)  # noqa: E701
    return abs(area) / 2.0, cx / (3.0 * area), cy / (3.0 * area)


def _pt_seg_dist_sq(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
    dx, dy = x2 - x1, y2 - y1
    if dx == 0.0 and dy == 0.0:
        return (px - x1) ** 2 + (py - y1) ** 2
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / (dx * dx + dy * dy)))
    ex, ey = x1 + t * dx - px, y1 + t * dy - py
    return ex * ex + ey * ey


def _poly_centroid(poly: list[list[tuple[float, float]]], cos_lat: float) -> tuple[float, float, float]:
    outer = poly[0]
    outer_a, cx, cy = _ring_area_centroid(outer, cos_lat)
    net_area = max(0.0, outer_a - sum(_ring_area_centroid(h, cos_lat)[0] for h in poly[1:]))
    if not _in_poly(cx, cy, poly, cos_lat):
        xs, ys = [p[0] * cos_lat for p in outer], [p[1] for p in outer]
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
        cand = [(px, py) for i in range(1, 17) for j in range(1, 17)
                if _in_poly(px := x0 + (x1 - x0) * i / 17.0, py := y0 + (y1 - y0) * j / 17.0, poly, cos_lat)]
        if cand:
            segs = [(a[0] * cos_lat, a[1], b[0] * cos_lat, b[1])
                    for ring in poly for a, b in zip(ring, ring[1:] + ring[:1])]
            cx, cy = max(cand, key=lambda p: min(_pt_seg_dist_sq(p[0], p[1], sx1, sy1, sx2, sy2) for sx1, sy1, sx2, sy2 in segs))
    return net_area, cx, cy


def project_features(features: list[dict], max_val_chars: int) -> tuple[list[dict], int, int, float, float, float]:
    pts = [p for f in features for poly in f["polys"] for ring in poly for p in ring]
    lons, lats = [p[0] for p in pts], [p[1] for p in pts]
    lon_min, lon_max, lat_min, lat_max = min(lons), max(lons), min(lats), max(lats)
    mean_lat = (lat_min + lat_max) / 2.0
    cos_lat = math.cos(math.radians(mean_lat))
    if lon_max <= lon_min or lat_max <= lat_min or cos_lat <= 1e-6:
        die("GeoJSON geometry has zero projected width or height.")
    geo_w, geo_h = (lon_max - lon_min) * cos_lat, lat_max - lat_min
    sc = min(MAP_W / geo_w, MAX_MAP_H / geo_h)
    drawn_w, drawn_h = geo_w * sc, geo_h * sc
    height = max(int(math.ceil(drawn_h)) + 32, len(features) * CALLOUT_GAP + 48, 280)
    ox, oy = 12.0 + (MAP_W - drawn_w) / 2.0, (height - drawn_h) / 2.0
    map_right = ox + drawn_w
    lx = float(int(math.ceil(max(map_right + 28.0, 12.0 + MAP_W + 24.0))))
    max_name = max(len(f["name"]) for f in features)
    callout_w = max(188, int(max(max_name * 8.8, max_val_chars * 7.8)) + 30)
    projected = []
    for f in features:
        parts = ["M" + "L".join(f"{ox + (lon - lon_min) * cos_lat * sc:.1f} {oy + (lat_max - lat) * sc:.1f}" for lon, lat in ring) + "Z"
                 for poly in f["polys"] for ring in poly]
        _, gx, gy = max((_poly_centroid(poly, cos_lat) for poly in f["polys"]), key=lambda t: t[0])
        projected.append({"name": f["name"], "d": "".join(parts), "cx": ox + (gx - lon_min * cos_lat) * sc, "cy": oy + (lat_max - gy) * sc})
    return projected, int(lx) + callout_w + 12, height, map_right, lx, mean_lat


def place_callouts(items: list[dict], height: int) -> list[dict]:
    ordered = sorted(items, key=lambda r: (r["cy"], r["name"]))
    top_y, bot_y = 28.0, float(height - 24)
    ys = [min(max(r["cy"], top_y), bot_y) for r in ordered]
    for i in range(1, len(ys)): ys[i] = max(ys[i], ys[i - 1] + CALLOUT_GAP)  # noqa: E701
    if ys and ys[-1] > bot_y:
        ys[-1] = bot_y
        for i in range(len(ys) - 2, -1, -1): ys[i] = min(ys[i], ys[i + 1] - CALLOUT_GAP)  # noqa: E701
    return [{**r, "ly": y} for r, y in zip(ordered, ys)]


def scale_of(values: list[float], dec: int) -> tuple[list[dict], int]:
    lo_raw, hi_raw = min(values), max(values)
    if hi_raw == lo_raw:
        v = _round(lo_raw, dec)
        return [{"low": v, "high": v, "band": BINS - 1}], dec
    max_d = max(dec, min(6, max(dec + 2, math.ceil(-math.log10((hi_raw - lo_raw) / BINS)) + 1)))
    for d in range(dec, max_d + 1):
        lo, hi = _round(lo_raw, d), _round(hi_raw, d)
        edges = [_round(lo + i * (hi - lo) / BINS, d) for i in range(BINS + 1)]
        edges[-1] = hi
        if len(set(edges)) == BINS + 1:
            return [{"low": edges[i], "high": edges[i + 1], "band": i} for i in range(BINS)], d
    edges = [lo_raw + i * (hi_raw - lo_raw) / BINS for i in range(BINS + 1)]
    edges[-1] = hi_raw
    return [{"low": edges[i], "high": edges[i + 1], "band": i} for i in range(BINS)], max_d


def band_of(value: float, bins: list[dict], dec: int) -> int:
    rv = _round(value, dec)
    return next((b["band"] for b in bins[:-1] if rv < b["high"]), bins[-1]["band"])


def main(argv: list[str] | None = None) -> int:
    ap = static_page.parser(__doc__)
    ap.add_argument("--geojson", type=pathlib.Path, required=True, help="GeoJSON FeatureCollection with Polygon/MultiPolygon features")
    ap.add_argument("--geo-key", required=True, help="GeoJSON feature property matching --region")
    ap.add_argument("--region", required=True, help="CSV column naming each region")
    ap.add_argument("--value", required=True, help="Numeric CSV column")
    ap.add_argument("--pop", default=None, help="Optional denominator/population column for per-head normalisation")
    ap.add_argument("--per", type=int, default=10000, help="Normalisation multiplier when --pop is given (default 10000)")
    ap.add_argument("--unit", default="", help="Optional display unit suffix")
    args = ap.parse_args(argv)
    if args.per <= 0: die("--per must be a positive integer.")  # noqa: E701
    if args.per > int(static_page.MAX_MAGNITUDE): die(f"--per exceeds the safe magnitude ceiling ({static_page.MAX_MAGNITUDE:g}).")  # noqa: E701
    _check_magnitude(float(args.per), "--per")
    t, lang = i18n.load(STRINGS, args.lang), args.lang
    per_txt = fmt(args.per, lang, 0)

    features = load_geojson(args.geojson, args.geo_key)
    for f in features: tun_svg.check_max_label(f["name"], MAX_LABEL, args.geojson.name)  # noqa: E701
    records = load_data(args.data, args.region, args.value, args.pop, {f["name"] for f in features}, args.geojson.name, args.geo_key)

    metrics = {n: (d["raw"] / d["pop"] * args.per if args.pop else d["raw"]) for n, d in records.items()}
    for n, m in metrics.items():
        _check_magnitude(m, f"normalised value for {n!r}")
    init_dec = (2 if max(metrics.values()) < 1.0 else 1) if args.pop else decimals_of(metrics.values())
    bins, dec = scale_of(list(metrics.values()), init_dec)
    raw_dec, pop_dec = decimals_of([d["raw"] for d in records.values()]), (decimals_of([d["pop"] for d in records.values()]) if args.pop else 0)
    val_labels = {n: fmt_val(v, lang, dec, args.unit) for n, v in metrics.items()}
    projected, width, height, map_right, lx, mean_lat = project_features(features, max((len(s) for s in val_labels.values()), default=1))

    items = [{**p, "raw": None if (rec := records.get(p["name"])) is None else rec["raw"],
              "pop": None if rec is None else rec["pop"], "metric": (val := metrics.get(p["name"])),
              "band": None if val is None else band_of(val, bins, dec),
              "val_txt": t["dash"] if val is None else val_labels[p["name"]]} for p in projected]
    callouts = place_callouts(items, height)
    present = sorted([r for r in items if r["metric"] is not None], key=lambda r: (-r["metric"], r["name"]))
    missing = sorted([r for r in items if r["metric"] is None], key=lambda r: r["name"])
    total_raw = _check_magnitude(sum(r["raw"] for r in present), "total value")
    total_pop = _check_magnitude(sum(r["pop"] for r in present), "total population") if args.pop else 0.0
    total_metric = _check_magnitude(total_raw / total_pop * args.per, "total normalised rate") if args.pop else total_raw
    max_metric = max(r["metric"] for r in present)

    svg = tun_svg.svg_open(width, height, "mp", t["svg_title"], i18n.fill(t["svg_desc"], regions=len(items), geo=args.geojson.name), preserve="xMinYMin meet")
    svg.append('<defs><pattern id="mp-none" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
               '<rect class="hatch-bg" width="8" height="8"/><line class="hatch-line" x1="0" y1="0" x2="0" y2="8" stroke-width="3"/></pattern></defs>')
    for r in items:
        cls, fill, ttl = (("mp-poly mp-none", ' fill="url(#mp-none)"', i18n.fill(t["poly_missing"], region=r["name"])) if r["band"] is None
                          else (f'mp-poly mp-b{r["band"]}', "", i18n.fill(t["poly_title"], region=r["name"], value=r["val_txt"])))
        svg.append(f'<g class="mp-region" data-region="{html.escape(r["name"])}"><title>{html.escape(ttl)}</title><path class="{cls}" fill-rule="evenodd" d="{r["d"]}"{fill}/></g>')
    jog_a, jog_b = map_right + 4.0, map_right + 18.0
    for r in callouts:
        svg.append(f'<path class="mp-leader connector" d="M{r["cx"]:.1f} {r["cy"]:.1f}L{jog_a:.1f} {r["cy"]:.1f}L{jog_b:.1f} {r["ly"]:.1f}L{lx - 6:.1f} {r["ly"]:.1f}"/>')
        svg.append(f'<circle class="mp-dot guide" cx="{r["cx"]:.1f}" cy="{r["cy"]:.1f}" r="2.8"/>')
        svg.append(f'<text class="mp-name" x="{lx:.1f}" y="{r["ly"] - 5:.1f}">{html.escape(r["name"])}</text>')
        svg.append(f'<text class="mp-val" x="{lx:.1f}" y="{r["ly"] + 15:.1f}">{html.escape(r["val_txt"])}</text>')
    svg.append("</svg>")

    leg_items = []
    for i, b in enumerate(bins):
        lo_s, hi_s = fmt(b["low"], lang, dec), fmt_val(b["high"], lang, dec, args.unit)
        rng = fmt_val(b["low"], lang, dec, args.unit) if len(bins) == 1 else ("\u2265\u00a0" + fmt_val(b["low"], lang, dec, args.unit) if i == len(bins) - 1 else f"{lo_s}\u2013{hi_s}")
        leg_items.append(f'<li><span class="sw mp-b{b["band"]}" aria-hidden="true"></span><span class="rg">{html.escape(rng)}</span></li>')
    if missing: leg_items.append(f'<li><span class="sw sw-none" aria-hidden="true"></span><span class="rg">{html.escape(t["legend_missing"])}</span></li>')  # noqa: E701
    legend_block = f'  <h2 id="lg-h">{html.escape(t["legend_head"])}</h2>\n  <ul class="legend" aria-labelledby="lg-h">\n    ' + "\n    ".join(leg_items) + "\n  </ul>"

    bar_rows, trows = [], []
    for r in present + missing:
        sw_cls = "sw-none" if r["band"] is None else f'mp-b{r["band"]}'
        if r["metric"] is None:
            meta, pct, cells = "", 0.0, [t["dash"]] * (4 if args.pop else 2)
        else:
            share_s = fmt((r["raw"] / total_raw * 100.0) if total_raw > 0 else 0.0, lang, 1) + "\u00a0%"
            meta = f' <span class="mp-rmeta">({html.escape(fmt(r["raw"], lang, raw_dec))} · {html.escape(share_s)})</span>' if args.pop else f' <span class="mp-rmeta">({html.escape(share_s)})</span>'
            pct = (r["metric"] / max_metric * 100.0) if max_metric > 0 else 0.0
            cells = [r["val_txt"], fmt(r["raw"], lang, raw_dec), fmt(r["pop"], lang, pop_dec), share_s] if args.pop else [r["val_txt"], share_s]
        bar_rows.append(f'      <li data-region="{html.escape(r["name"])}"><div class="mp-row-head"><span class="mp-rlabel"><span class="mp-sw {sw_cls}" aria-hidden="true"></span>{html.escape(r["name"])}</span><span class="mp-rval"><strong>{html.escape(r["val_txt"])}</strong>{meta}</span></div><div class="mp-track" aria-hidden="true"><div class="mp-fill" style="width:{pct:.1f}%"></div></div></li>')
        trows.append(f'<tr><th scope="row">{html.escape(r["name"])}</th>' + "".join(f'<td class="num">{html.escape(c)}</td>' for c in cells) + "</tr>")

    hi, lo = present[0], present[-1]
    norm_lead = i18n.fill(t["summary_norm_pop"], per=per_txt, pop=args.pop) if args.pop else i18n.fill(t["summary_norm_raw"], value=args.value)
    spread = (i18n.fill(t["summary_spread_one"], hiname=hi["name"], hival=hi["val_txt"]) if len(present) == 1
              else i18n.fill(t["summary_spread_flat"], hival=hi["val_txt"]) if hi["metric"] == lo["metric"]
              else i18n.fill(t["summary_spread_zero"], hiname=hi["name"], hival=hi["val_txt"], loname=lo["name"], loval=lo["val_txt"]) if lo["metric"] == 0
              else i18n.fill(t["summary_spread_ratio"], hiname=hi["name"], hival=hi["val_txt"], loname=lo["name"], loval=lo["val_txt"],
                             ratio=fmt(_check_magnitude(hi["metric"] / lo["metric"], "high/low ratio"), lang, 1)))
    notes = [
        t["note_area"],
        i18n.fill(t["note_norm_pop"], value=args.value, pop=args.pop, per=per_txt) if args.pop else t["note_norm_raw"],
        i18n.fill(t["note_geometry"], geo=args.geojson.name, key=args.geo_key, lat=fmt(mean_lat, lang, 1)),
        t["note_flat"] if len(bins) == 1 else i18n.fill(t["note_scale"], low=fmt_val(bins[0]["low"], lang, dec, args.unit), high=fmt_val(bins[-1]["high"], lang, dec, args.unit)),
        *([i18n.fill(t["note_missing"], missing=len(missing), total=len(items))] if missing else []),
    ]
    rate_hdr = i18n.fill(t["col_rate"], value=args.value, per=per_txt) + (f" ({args.unit})" if args.unit else "")
    raw_hdr = args.value + (f" ({args.unit})" if args.unit and not args.pop else "")
    tot_share = fmt(100.0 if total_raw > 0 else 0.0, lang, 1) + "\u00a0%"
    if args.pop:
        foot_cells = [fmt_val(total_metric, lang, dec, args.unit), fmt(total_raw, lang, raw_dec), fmt(total_pop, lang, pop_dec), tot_share]
        headers, tbl_cap = [(t["col_region"], False), (rate_hdr, True), (raw_hdr, True), (args.pop, True), (t["col_share"], True)], i18n.fill(t["table_caption_pop"], pop=args.pop)
    else:
        foot_cells = [fmt_val(total_metric, lang, dec, args.unit), tot_share]
        headers, tbl_cap = [(t["col_region"], False), (raw_hdr, True), (t["col_share"], True)], t["table_caption_raw"]
    foot_row = f'<tr><th scope="row">{html.escape(t["col_total"])}</th>' + "".join(f'<td class="num">{html.escape(c)}</td>' for c in foot_cells) + "</tr>"

    rank_sub = i18n.fill(t["rank_sub_pop"], value=args.value, per=per_txt, pop=args.pop) if args.pop else i18n.fill(t["rank_sub_raw"], value=args.value)
    cap_txt = i18n.fill(t["caption_pop"], value=args.value, per=per_txt, pop=args.pop) if args.pop else i18n.fill(t["caption_raw"], value=args.value)
    sub_txt = (i18n.fill(t["sub_pop"], present=len(present), total=len(items), value=args.value, per=per_txt, pop=args.pop)
               if args.pop else i18n.fill(t["sub_raw"], present=len(present), total=len(items), value=args.value))
    main_html = "\n".join([
        '  <div class="mp-layout"><div class="mp-map-col">', static_page.figure_block("\n".join(svg), cap_txt), legend_block, "  </div>",
        f'  <section class="mp-rank" aria-labelledby="rk-h"><h2 id="rk-h">{html.escape(t["rank_head"])}</h2>'
        f'<p class="mp-rank-sub">{html.escape(rank_sub)}</p><ol class="mp-bars">\n' + "\n".join(bar_rows) + "\n    </ol></section></div>",
        f'  <p class="summary">{html.escape(f"{norm_lead} {spread}")}</p>',
        f'  <h2 id="how-h">{html.escape(t["head_notes"])}</h2>\n  <ul class="meta" aria-labelledby="how-h">' + "".join(f"<li>{html.escape(n)}</li>" for n in notes) + "</ul>",
        static_page.table_section(t["head_table"], headers, trows, caption=tbl_cap, foot_html=f"\n      {foot_row}\n    "),
    ])

    data = static_page.finish_page(
        args, t, subtitle=sub_txt, records_line=f"{len(present)} of {len(items)} regions with data",
        source_line=i18n.fill(t["source_line"], name=args.source or args.data.name, geo=args.geojson.name, present=len(present), total=len(items)),
        main_html=main_html, shape_css=SHAPE_CSS, dark_css=DARK_CSS, print_css=PRINT_CSS,
        svg_min_width=f"{width / 16:.4f}rem", max_width="76rem",
        provenance_extra=f"  Geometry    : {html.escape(args.geojson.name)} ({len(items)} features, key {html.escape(args.geo_key)})\n",
        template_path=TEMPLATE,
    )
    print(f"regions       : {len(present)} of {len(items)} ({len(missing)} with no data)")
    print(f"wrote {args.out} ({len(data) / 1024:.1f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
