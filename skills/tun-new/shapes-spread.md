# Specialised artefact shapes: spread, concentration, targets (`tun-new` recipes)

The third of three recipe files; [`shapes.md`](shapes.md) explains the split.

- **Toolkit path:** Commands below run from the Tún checkout (`tools/...`). If your current
  working directory is another folder, read `repo:` from `.installed-by-tun` next to
  `SKILL.md` (or `TUN_HOME`), run `<repo>/tools/...`, and write `--out` in the user's
  folder — never inside the Tún repository.
- **Windows:** Replace `python3` with `py -3`.
- **Full shape comparison:** [`../../docs/33-artefact-shapes.md`](../../docs/33-artefact-shapes.md).

### When the question is "where is the mass": build a heatmap

"Which unit is busiest which week", "where do the errors concentrate", "where is it thin" —
one cell per row-and-column pair, shaded by its value, with the value printed inside the cell.
`tools/build_heatmap.py` builds it from an extract with one row per pair, or several rows per
pair that it adds up.

```bash
python3 tools/build_heatmap.py \
    --data <extract>.csv --row <row column> --col <column column> --measure <number column> \
    --title "<title>" --source "<where the rows came from>" \
    --requested-by "<the role or team that asked>" \
    --out dashboards/<slug>.html
```

- **the scale is on the page, with numbers.** Every shade prints the range it stands for, so a
  reader can convert a colour back into a figure. Never hand over a heatmap whose legend is
  only colours.
- **an empty cell is not a zero.** No cases and no cases recorded are different findings. The
  builder hatches the empty cells and says how many there are; tell the user, because an absent
  cell is usually the thing worth asking about.
- **`--clamp <top>` when one cell dwarfs the rest.** Without it a single outlier flattens every
  other cell into the palest shade. Above the top the darkest shade means "at least", and the
  page counts how many cells sit above it.
- **more than twelve columns or sixty rows is a table, not a picture.** The builder refuses.
  Group the columns or split the page; do not shrink the drawing.
- **say which order the rows are in.** Sorted by total unless you pass `--row-order`. A time
  column always wants `--col-order`, or the weeks arrive alphabetical instead of in sequence.

### When one measure hides its shape: build a distribution

"How long do these cases take", "how big are the invoices", "who is the typical case" — a
total and a mean answer none of it: three cases at 1, 1 and 40 have the same sum as eleven at
4, and a mean of 14 describes neither. `tools/build_distribution.py` writes the bucket counts
per group, with the median, the 90th percentile and the largest value beside the picture.

```bash
python3 tools/build_distribution.py \
    --data <extract>.csv --measure-col Dager --group-col Enhet \
    --title "<title>" --source "<where the rows came from>" \
    --requested-by "<the role or team that asked>" \
    --out dashboards/<slug>.html
```

- the intervals are a presentation choice and the page prints them, so two builds can be
  compared only when they share edges.
- the mean is never shown alone: a mean far above the median is the sentence they need.
- `--min-group 5` names a group too small to have a shape instead of drawing it.

### When the question is "which of these behaves differently": build a small multiple

"Which unit is the odd one out", "do all four follow the same path", "who is moving and who is
flat" — one small panel per group, all of them on **one** scale. `tools/build_smallmultiples.py`
builds it from an extract of one row per group per period.

```bash
python3 tools/build_smallmultiples.py \
    --data <extract>.csv --group <group column> --period <period column> --measure <number column> \
    [--periods A,B,C] [--order name|latest|change] [--truncate] \
    --title "<title>" --source "<where the rows came from>" \
    --requested-by "<the role or team that asked>" \
    --out dashboards/<slug>.html
```

- **the scale is shared and printed.** This is the whole artefact. A panel with its own axis
  makes a group moving between 4 and 8 look exactly like one moving between 400 and 800, with
  every number still true and nothing on the page looking wrong. Never "improve" it by letting
  each panel fit itself.
- **zero is the floor** unless you pass `--truncate`, and then the page carries a warning that
  names the floor. A truncated axis is a legitimate choice and an illegitimate surprise.
- **a missing period is a break, never a bridge and never a zero.** Tell the user how many
  gaps the page counted.
- **`--periods` when the labels do not sort as text.** Without it the labels are sorted
  alphabetically, which is right for `2026-W03` and wrong for `uke 1 … uke 10`.
- **`--order latest|change`** when the reader's question is "who is highest now" or "who has
  moved". The page says which rule it used, and the two give different first panels.
- **more than sixteen groups is not a small multiple**, it is a table. The builder refuses.

### When the question is "which of these is wide, which is late": build a box plot

"Compare the spread across twenty units", "who has the tail", "which group is slow on a bad day
and not just on average" — one box per group on one axis. `tools/build_boxplot.py` builds it from
one row per observation.

```bash
python3 tools/build_boxplot.py \
    --data <extract>.csv --value <number column> --group <group column> \
    [--order median|name] \
    --title "<title>" --source "<where the rows came from>" \
    --requested-by "<the role or team that asked>" \
    --out dashboards/<slug>.html
```

- **the quartiles are a convention, and the page states which one.** Say the same thing when you
  hand it over: a reader who recomputes in another tool may get a different number on a small
  sample, and neither tool is wrong.
- **n stands beside every group.** A box over four observations looks exactly like a box over
  four hundred, so quote the count with any claim about a group.
- **the whisker is Tukey's 1.5 IQR, and the dots beyond it are the tail.** If the reader's
  question is about the worst cases, those dots are the answer, and their count prints.
- **a box hides the shape.** Two groups with the same quartiles can be one peak or two. If the
  shape is the question, that is `build_distribution.py`, not this.
- **more than 24 groups is a wall.** The builder refuses; group the smallest together.

### When the question is "do these two move together": build a scatter

"Does longer waiting mean lower satisfaction", "are the big units also the slow ones", "who is
the odd one out on these two numbers" — one point per unit in a plane of two measures.
`tools/build_scatter.py` builds it from an extract of one row per unit.

```bash
python3 tools/build_scatter.py \
    --data <extract>.csv --label <unit column> --x-col <first measure> --y-col <second measure> \
    [--group <category column>] [--trend] [--labels auto|on|off] \
    --title "<title>" --source "<where the rows came from>" \
    --requested-by "<the role or team that asked>" \
    --out dashboards/<slug>.html
```

- **this page cannot say one causes the other, and it must not look as if it does.** The picture
  shows that two measures move together *in this sample*. If the reader needs a cause, that is a
  different piece of work.
- **names, not just dots.** A cloud with no names can be looked at and not acted on: the reason
  to draw it is usually the one unit that sits apart. Keep `--labels auto`, and if the page says
  the names are in the table, say the same thing when you hand it over.
- **`--trend` only when the reader asked whether they move together**, and read the coefficient
  out loud with its `n`. A line through a cloud with no coefficient is an assertion.
- **paste the summary sentence into the reply.** It states the span of both axes and who sits
  highest and lowest, and a reader who only reads the sentence still gets the answer.
- **more than 120 units is a blob, not a scatter.** Aggregate to one row per group first, or use
  the heatmap, which is built for density.

### When the question is "which few explain most of it": build a Pareto

"Where do eighty percent of the cases come from", "which of these forty reasons can we actually
fix" — categories sorted by size with the cumulative share, so the handful that carries the total
is a shape. `tools/build_pareto.py` builds it from one row per category.

```bash
python3 tools/build_pareto.py \
    --data <extract>.csv --label <category column> --value <additive number column> \
    [--top 12] [--threshold 80] \
    --title "<title>" --source "<where the rows came from>" \
    --requested-by "<the role or team that asked>" \
    --out dashboards/<slug>.html
```

- **quote the count, not the picture.** "Seven of twenty-two reach eighty percent" is the
  sentence; the bars are the evidence.
- **the sort is the claim**, so the page states it. Never sort by the source's order.
- **the values must be additive.** A rate or an average is not a Pareto: summing them is
  meaningless. Count first, then build.
- **the folded tail keeps its arithmetic.** Past `--top` categories the rest become one bar with
  its count in the name; the total does not move, and the cumulative line still ends at 100 %.
- **negatives are refused.** A credit makes the cumulative line run backwards; that is the
  waterfall's question, not this one.

### When the question is "which of these is behind its target": build a bullet

Forty units, each with a number and its own target, and the question is which of them is off
plan. `tools/build_bullet.py` draws one row per unit on one axis, with the target as a mark and
the gap as a signed number.

```bash
python3 tools/build_bullet.py \
    --data <extract>.csv --label <unit column> --value <number column> \
    --target <target column> --direction up|down [--target-note "<where the target comes from>"] \
    [--order gap|name] \
    --title "<title>" --source "<where the rows came from>" \
    --requested-by "<the role or team that asked>" \
    --out dashboards/<slug>.html
```

- **`--direction` is required.** A rise is good for coverage and bad for waiting time, and a
  page that does not know which way is better cannot say who is behind.
- **quote the count and the worst, not the picture.** "Seven of fourteen behind, worst 13,2"
  is the answer; the rows are the evidence.
- **pass `--target-note`.** A target is a decision, and naming where it came from lets a reader
  argue with the target instead of with the chart.
- **the gap is signed and in the measure's own unit.** Say the number with its sign when you
  hand the page over.
- **more than 30 rows is a wall.** Show the ones that are off target, or split the list.

### When one A4 sheet is not enough: build a printable briefing pack

A quarterly board update or management pack — a numbered cover with a table of contents and
shared provenance block, followed by 2–8 exact-fit A4 briefing sheets (CSV-backed or inline
KPI/bar/highlight sheets), printed as one PDF or paper document. `tools/build_pack.py` builds
it with zero scripts and `tools/verify_print.py` measures every sheet and proves the exact PDF
page count (`1 + N`).

```bash
python3 tools/build_pack.py \
    --spec examples/61-print-pack/pakke.json \
    --title "<pack title>" --source "<shared source>" \
    --requested-by "<the role or team that asked>" \
    --lang nb \
    --out dashboards/<slug>.html
```

- **verify the exact PDF page count before sharing.** Run `tools/verify_print.py <out.html>`:
  a 5-sheet pack that quietly spills onto 6 PDF pages fails the gate.
- **hard caps prevent silent overflow.** The builder refuses fewer than 2 or more than 8
  briefing sheets, more than 4 KPIs, more than 6 bars, or more than 4 highlights per sheet.
- **bars are HTML, never scaled SVG text.** Printed type stays at 9 pt (12 px) or larger on
  paper, and every delta carries an explicit arrow and sign so greyscale copies still read.

### When the question is "before and after, showing both positions": build a dumbbell

When a reader asks not only *how much* each unit moved, but *where it started and ended* on
one shared scale. `tools/build_dumbbell.py` draws hollow before dots and solid after dots
connected on one axis, sorted by a declared rule (`--order change|abs-change|after|before|name`).

```bash
python3 tools/build_dumbbell.py \
    --data <extract>.csv --label <unit column> --before <before column> --after <after column> \
    [--before-label "<label>" --after-label "<label>"] [--order change|abs-change|after|before|name] \
    [--unit "<unit>"] \
    --title "<title>" --source "<where the rows came from>" \
    --requested-by "<the role or team that asked>" \
    --out dashboards/<slug>.html
```

- **two positions plus the signed gap.** Hollow before rings and filled after dots separate
  direction without relying on red vs green; every row prints `before → after · signed change`.
- **more than 30 rows is a wall.** The builder refuses past 30 rows or duplicate unit labels.

### When the question is "where is this": build a county / region map

One polygon per region from a **real, traced GeoJSON** (`--geojson`) — never invented
coordinates — paired with a ranked bar panel and backing table so large sparse areas never hide
small dense ones. `tools/build_map.py` supports per-head normalisation (`--pop`, `--per`).

```bash
python3 tools/build_map.py \
    --data <extract>.csv --geojson <regions.geojson> --geo-key <property> \
    --region <region column> --value <number column> \
    [--pop <population column> --per 10000] [--unit "<unit>"] \
    --title "<title>" --source "<where the rows came from>" \
    --requested-by "<the role or team that asked>" \
    --out dashboards/<slug>.html
```

- **geometry is data.** Pass a traced GeoJSON file (for example `examples/15-chart-library-comparison-poc/data/fylker-6.geojson` for the six public Norwegian counties); the provenance records both the data extract and the geometry file.
- **normalise per head when the question is about people.** Raw counts on a map mostly rediscover population; pass `--pop` and `--per` so the page prints both the rate and the raw numbers.
- **unmatched CSV regions are refused**, never silently dropped; polygons with no CSV row are hatched as missing rather than painted zero.


