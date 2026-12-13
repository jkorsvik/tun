# 34. Artefact ideas: what to build next, and what would make it worth building

**Reader:** contributor — you can change the toolkit, and you want to know which shapes are missing before you add the next builder.

Over twenty shipped shapes answer distinct questions, and the gaps are no longer obvious from
reading the code: `docs/33` lists what exists, which is a different question from what is missing.
This page is the other half. Every candidate below is a question somebody has actually asked in a
meeting, with the trap that makes the shape harder than it looks, and an honest note on whether
the data to build it is in reach.

Seventeen shapes have graduated from this list into `examples/` and `tools/`: the box plot as
[48](../examples/48-boxplot/), the Gantt as [49](../examples/49-gantt/), the calendar as
[50](../examples/50-calendar/), the bullet as [51](../examples/51-bullet/), the Pareto as
[52](../examples/52-pareto/), the Sankey as [53](../examples/53-sankey/), the task space as
[55](../examples/55-task-space/), the functional app as [56](../examples/56-functional-app/), the
editable service book as [57](../examples/57-service-book/), the scenario calculator as
[58](../examples/58-scenario-calculator/), the project room as [59](../examples/59-project-room/),
the connected folder workspace as [60](../examples/60-folder-workspace/), the printable briefing
pack as [61](../examples/61-print-pack/), the sparkline register as
[62](../examples/62-sparkline-register/), the interval chart as
[63](../examples/63-interval-chart/), the dumbbell as [64](../examples/64-dumbbell/) and the
county / region map as [65](../examples/65-county-map/).

## Shipped shapes from the original candidate list

Every shape originally tracked on this page has now shipped:

| The question | Shipped shape | Builder & example | Key design rule preserved |
|---|---|---|---|
| "Where is this" | **Map** | `tools/build_map.py`, [65](../examples/65-county-map/) | Never invents geometry (`--geojson` required; ships on `examples/15`'s public county GeoJSON); supports per-head normalisation (`--pop`/`--per`), prints every value, and pairs the map with ranked bars + full table |
| "The trend per row, beside the list" | **Sparkline register** | `tools/build_sparkline_register.py`, [62](../examples/62-sparkline-register/) | Explicitly prints the scale rule (`--scale shared` global domain or `--scale row` per-row normalised) and breaks lines across missing periods |
| "How long is somebody busy, with a start and an end" | **Interval chart** | `tools/build_interval_chart.py`, [63](../examples/63-interval-chart/) | States the vertical sort order (`--order start\|span\|mid\|name`), marks the middle/peak, and prints exact sweep-line peak concurrency and overlap counts |
| "Before and after, per unit, sorted by the change" | **Dumbbell** | `tools/build_dumbbell.py`, [64](../examples/64-dumbbell/) | Shows both positions (hollow before ring + CVD-safe filled after dot) on one axis with signed gaps and stated sort order |

*(Note on national map geometry: `tools/build_map.py` accepts any traced GeoJSON `FeatureCollection`; adding a full national municipality or county geometry bundle remains an upstream public-data sourcing task rather than a builder task.)*

## Ideas that are not a new shape

The toolkit is a format, not a chart library, and some of the largest gaps are not drawings.

### Shipped platform tools

Four of the original non-shape ideas have now shipped:

- **A manifest beside the build (`tun.json`).** `tools/tun_manifest.py` writes a `tun.json`
  manifest alongside built artefacts naming kind, source, row count and build time, and
  `tools/build_index.py` consumes it alongside HTML provenance blocks when indexing a folder.
- **"What changed since the last build" (`tun diff`).** `tools/tun_diff.py` (exposed as
  `tun diff` via `tools/tun.py`) compares two builds of an artefact and reports moved figures,
  row-count changes and structural shifts in the same words a reader checks by hand.
- **Colour-vision simulation inside `verify_a11y`.** `tools/verify_a11y.py --cvd` simulates
  colour-vision deficiency on rendered artefacts so categorical series that collapse into one
  colour under deuteranopia or protanopia are caught by the gate.
- **A 1200×630 link preview card (`tun preview-card`).** `tools/build_preview_card.py`
  reads any built Tún artefact's title, headline figure and provenance and writes a
  self-contained 1200×630 SVG (stdlib only) or exact 1200×630 PNG (Playwright) for link sharing.

### Still unbuilt

- **A second language proven by a reader, not by a hash.** The i18n suite pins the English
  build; nothing checks that an English page's *sentences* read as English rather than as
  translated Norwegian. That prose-quality check is a judgement, and a lens worth writing down.

## What it takes to move one from here into `tools/`

Each shipped shape cost the same five things, and a candidate that cannot pay for all five is not
ready:

1. **A refusal list.** What the builder will not draw, in sentences that name the fix. Every
   shape here has one, and the ones that matter are the cases where the picture would be *true
   and misleading*.
2. **A suite that re-derives the drawing** from the source rows, not from the builder. A check
   that reads the builder's own arithmetic proves the arithmetic is self-consistent, which is not
   the question.
3. **At least three mutation controls**, each breaking one named check, so the suite is shown to
   be capable of failing.
4. **A measurement in a browser** for whatever only a browser can see: label collisions, text
   under the floor, a colour that fails in dark. Three of the first twenty found their worst defect
   this way, and all three had passed every assertion.
5. **Registration**: two languages, the colour seam, a route from `tun-new`, the dark gate, the
   example-data allowlist, a README with the verify commands, and a row in `docs/33`.

A shape that answers a question nobody has asked yet is not ready, whatever its size. The map is
the largest gap on this page and the one that needs the most care: geometry is data, and inventing
it would be the first time this repository put a number on a page that nobody could trace.
