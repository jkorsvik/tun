# 65. Where is this — region map without area bias

A choropleth is the easiest map to misread, because area lies: one large, sparsely populated county dominates the page while a small, dense county disappears. And a map that invents its own boundaries puts shapes on a page that nobody can trace back to a source.

This page draws real public county polygons from an explicit GeoJSON file, prints every region name and value beside its shape, normalises counts per head when `--pop` is given, and pairs the map with ranked horizontal bars and a full backing table so the map is never the only reading.

```bash
python3 examples/65-county-map/generate_data.py

python3 tools/build_map.py \
  --data examples/65-county-map/fylkestall.csv \
  --geojson examples/15-chart-library-comparison-poc/data/fylker-6.geojson \
  --geo-key fylkesnavn --region Fylke --value Saker --pop Innbyggere --per 10000 \
  --title "Henvendelser per fylke 2026" \
  --source "Syntetisk eksempeldata (fylkestall.csv)" \
  --requested-by "Analyseavdelingen" \
  --out examples/65-county-map/fylkeskart.html
```

Then verify it the way a recipient opens it:

```bash
uv run --extra verify python3 tests/test_map.py
uv run --extra verify python3 tools/verify_viewports.py examples/65-county-map/fylkeskart.html
uv run --extra verify python3 tools/verify_a11y.py examples/65-county-map/fylkeskart.html --cvd
```

## The rules it carries

* **Geometry is data.** `--geojson` and `--geo-key` are required, and both the extract and the GeoJSON file are recorded in provenance and footer. No borders are ever invented.
* **Normalise per head when counting people.** With `--pop Innbyggere --per 10000`, `Østfold` — the smallest polygon on this map — ranks first (`22,1` per 10 000), while `Vestland` holds the largest raw total (`787`). Both the normalised rate, raw count, population, and share of total appear in the backing table, and the total row shows the weighted overall rate rather than an unweighted mean.
* **The map is never the only reading.** Every polygon has a non-overlapping callout with its name and printed figure, paired with a zero-anchored ranked horizontal bar panel beside it and a full HTML table below.
* **Missing regions are hatched, never zero.** A region present in the GeoJSON with no row in the extract is drawn with diagonal hatching and listed with a dash; an unknown region in the CSV that does not match any GeoJSON feature is refused so nothing silently vanishes.
* **One-hue CVD-safe sequential ramp.** Five monotonic blue bands in both light mode and dark mode (system `prefers-color-scheme: dark` and explicit `data-theme="dark"`), with legend boundaries rounded before band assignment so legend and map never disagree.

## Refusals

Missing or invalid GeoJSON, non-`FeatureCollection`, empty or unsupported geometry, non-WGS84 coordinates outside longitude `[-180, 180]` / latitude `[-90, 90]`, missing or duplicate `--geo-key`, unmatched CSV region not in GeoJSON, duplicate CSV region, malformed CSV rows, negative, non-finite (`NaN`/`Inf`), or over-ceiling (`> 1e15`) values, non-positive `--pop` or `--per`, NUL bytes, more than 40 regions, and non-UTF-8 files are all refused with exit code 2.
