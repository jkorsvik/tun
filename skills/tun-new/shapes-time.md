# Specialised artefact shapes: change, flow and dates (`tun-new` recipes)

The second of three recipe files; [`shapes.md`](shapes.md) explains the split.

- **Toolkit path:** Commands below run from the Tún checkout (`tools/...`). If your current
  working directory is another folder, read `repo:` from `.installed-by-tun` next to
  `SKILL.md` (or `TUN_HOME`), run `<repo>/tools/...`, and write `--out` in the user's
  folder — never inside the Tún repository.
- **Windows:** Replace `python3` with `py -3`.
- **Full shape comparison:** [`../../docs/33-artefact-shapes.md`](../../docs/33-artefact-shapes.md).

### When the question is "why did it change": build a waterfall

"What explains the drop from last month", "break it down by unit", "does it add up" — a
comparison says which keys moved; this says what the moves amount to. `tools/build_waterfall.py`
reads one extract with both periods in it and writes a bridge: the opening figure, one bar per
contributor floating between the levels it moves the total across, and the closing figure.

```bash
python3 tools/build_waterfall.py \
    --data <extract>.csv \
    --measure Omsetning --dim Produkt --period-col Måned \
    --from September --to Oktober \
    --title "<title>" --source "<where the rows came from>" \
    --requested-by "<the role or team that asked>" \
    --out dashboards/<slug>.html
```

Four things to say to the user before you build one:

- **the page adds up, and that is the point.** Opening plus every step equals closing, printed
  in one line. If their spreadsheet's bridge does not close, the difference is a real finding.
- **the drawing shows the largest steps and sums the rest into one bar**, named with how many
  it holds. Every contributor is still in the table, so nothing is hidden.
- **the axis does not start at zero**, because steps that are small against the level would
  disappear. The page says where the axis starts; if they need the full scale, say so and we
  will not pretend the picture has it.
- **a contributor that only exists in one period is a step**, named *ny* or *borte*. A product
  launched in October explains part of the change, and burying it in an "other" column hides
  the thing the reader is looking for.

### When the question is "how many get through": build a funnel

"How many applications reach a decision", "where do the cases stop", "what is our conversion" —
one bar per stage, its width the number of records that reached it, with both conversion rates
and the number lost between two stages. `tools/build_funnel.py` builds it from an extract with
one row per record per stage it reached.

```bash
python3 tools/build_funnel.py \
    --data <extract>.csv --id <record number> --stage <status column> \
    --stages "Mottatt,Vurdert,Innstilt,Utbetalt" \
    --title "<title>" --source "<where the rows came from>" \
    --requested-by "<the role or team that asked>" \
    --out dashboards/<slug>.html
```

- **the stages are declared by you, in order.** Ask the user for them; never infer the order
  from the data.
- **the nesting is checked.** If a case appears at a later stage without the earlier one, the
  build refuses and names the pair. That is usually a real defect in the extract, and it is
  worth saying out loud to the user rather than drawing around.
- **two percentages, not one**: of the first stage and of the stage before. Say which is which
  when you hand it over, because the difference is the whole question.
- the width carries the count and nothing else does. Do not "make it a funnel" by scaling both
  dimensions: a fall of half the records then looks like a loss of three quarters.

### When the question is "what is this made of": build a composition

"What are the hours going to", "how is the case mix changing", "which unit takes the biggest
share" — one column per period, split into the categories that make it up.
`tools/build_composition.py` builds it from one extract, and it prints the period's total above
each column, because a share hides the level it is a share of.

```bash
python3 tools/build_composition.py \
    --data <extract>.csv \
    --measure Timer --cat Oppgave --period-col Kvartal \
    --title "<title>" --source "<where the rows came from>" \
    --requested-by "<the role or team that asked>" \
    --out dashboards/<slug>.html
```

- **the shares add up to exactly 100,0**, rounded by largest remainder, and every level is
  printed beside its share in the table. Say this: the picture is the mix, the table is the
  account.
- **a share can rise while the figure falls.** The page names every category where that
  happens, in words, from the numbers. Lead with it if there is one: it is usually the finding.
- four categories are drawn and the rest become one band named with its count; `--top` can
  lower that, never raise it, because the approved palette has four slots and a column of ten
  bands cannot be read.
- a negative figure is refused. If the data has negatives in it, the question is a change, not
  a mix: build a waterfall instead.

### When the question is "who comes back": build a cohort grid

"Do people stay", "when do they drop off", "is the January group better than the March one" —
one row per cohort, one column per period since that cohort started, shaded by the share still
active. `tools/build_cohort.py` builds it from an extract of one row per person per activity,
and the cohort is each person's earliest date, never the file's row order.

```bash
python3 tools/build_cohort.py \
    --data <extract>.csv --id <person column> --date <date column> [--period month|week] \
    --title "<title>" --source "<where the rows came from>" \
    --requested-by "<the role or team that asked>" \
    --out dashboards/<slug>.html
```

- **the denominator is that row's own cohort.** Divided by the whole file every cell is small
  and the picture says nothing. The size is printed under the cohort name, and column +0 is
  that size by definition, not a finding.
- **a cell that cannot exist yet is hatched, never zero.** "Not yet" and "nobody came back" are
  opposite findings. If the reader asks about the empty triangle, that is the answer: the
  period has not happened.
- **a cell counts people, not rows.** Three visits in a month is one person.
- **`--min-cohort <n>`** names a cohort too small to speak about, with its size, instead of
  drawing a square that wears the same colour as a finding.
- **the bands are fixed percentages**, so two pages can be read against each other. Print the
  legend, because a share is a second reading of a number already in the cell.

### When the question is "who moved up or down": build a rank change

"Who is top now" is a sorted list. "Who moved" is a different question, and a table answers it
badly. `tools/build_rank_change.py` draws two ranked columns with a line per entity, so the
movement is one glance instead of two columns compared by eye.

```bash
python3 tools/build_rank_change.py \
    --data <extract>.csv --entity <what is ranked> --period <period column> \
    --measure <number column> --from <earlier period> --to <later period> \
    --title "<title>" --source "<where the rows came from>" \
    --requested-by "<the role or team that asked>" \
    --out dashboards/<slug>.html
```

- **rank is not value.** A product can climb four places on a rounding difference and fall one
  place while growing. The value is printed at both ends; never hand over a rank chart that
  prints only the ranks.
- **a line means "this entity is in both periods".** A newcomer or a leaver gets a stub and a
  word. If the reader asks where somebody came from, that is the answer: they were not there.
- **a shared rank is shared:** 1, 1, 3, with a line on the page saying so. Do not let anyone
  "fix" the gap in the numbers.
- **say which way "up" is.** A solid line climbs and a dashed one falls, and the page does not
  know which direction anybody wanted. If the reader needs good or bad, that is
  `build_scorecard.py`, which requires a declared direction and two bands.
- **more than eighteen entities is a list again.** The builder refuses; filter the extract to
  the part being asked about.

### When the question is "when does this happen, and what overlaps": build a timeline

"Who is busy when", "do these two phases collide", "how long from start to end" — one time axis,
one bar per row, with the dates still written out in the table underneath so a reader can check
the picture instead of trusting it. `tools/build_timeline.py` builds it from an extract with a
start and an end column.

```bash
python3 tools/build_timeline.py \
    --data <extract>.csv --task-col <task column> --start-col <start date> --end-col <end date> \
    --title "<title>" --source "<where the rows came from>" \
    --requested-by "<the role or team that asked>" \
    --out dashboards/<slug>.html
```

- **`--today` draws the now-line**, and `--no-today` removes it. Without a now-line a reader
  cannot tell a plan from a record.
- **`--group-col` when the rows belong to lanes**, `--owner-col` and `--status-col` when who and
  where-it-stands are part of the question.
- **an end date that is not in the data is not a zero-length bar.** Say what the empty end means
  before you build; the builder will not invent a duration.

### When the question is "was the plan kept": build a Gantt

"Are we on schedule", "which tasks slipped and by how much", "what is still open" — one bar for
what was planned and one for what happened, per task, on the same date axis.
`tools/build_gantt.py` builds it from an extract with four date columns.

```bash
python3 tools/build_gantt.py \
    --data <extract>.csv --task <name column> --start <planned start> --end <planned finish> \
    [--actual-start <column> --actual-end <column>] [--today YYYY-MM-DD] \
    --title "<title>" --source "<where the rows came from>" \
    --requested-by "<the role or team that asked>" \
    --out dashboards/<slug>.html
```

- **the slip is a signed number and never a colour.** Quote it as a number when you hand the page
  over ("five tasks finished after the plan, worst 14 days"). A red bar is a mood.
- **a task with no finish is not a bar.** It is "not started" or "running", and those are two
  different words on purpose; a zero-day bar would read as finished on time.
- **`--actual-start` and `--actual-end` go together.** With neither, this is the timeline (35).
- **dates are read only as YYYY-MM-DD.** If the extract has dd.mm, convert it before building
  rather than letting anyone guess which half is the month.
- **more than 28 tasks is a wall.** Keep the milestones and use the timeline for the rest.

### When the question is "when in the week, or when in the year": build a calendar

"Are Mondays always bad", "is August quiet", "which days were unusual" — one cell per day,
aligned to weekday rows, so a rhythm is a shape and not a table. `tools/build_calendar.py` builds
it from one row per day.

```bash
python3 tools/build_calendar.py \
    --data <extract>.csv --date <YYYY-MM-DD column> --value <number column> \
    [--from YYYY-MM-DD --to YYYY-MM-DD] [--clamp N] \
    --title "<title>" --source "<where the rows came from>" \
    --requested-by "<the role or team that asked>" \
    --out dashboards/<slug>.html
```

- **the week start is the claim.** Monday, stated on the page. A calendar whose week starts on
  the wrong day invents a pattern out of its own layout.
- **a day with no data is hatched, never pale.** Pale reads as "a little", which is a
  measurement nobody took. Tell the user how many days are missing; the page counts them.
- **`--clamp` when one peak flattens the year.** Without it a single busy day collapses every
  other day into one shade and the weekday rhythm disappears. The top band then prints a
  minimum, and the exact values stay in the two tables.
- **one row per day.** Several rows on one date is refused: sum or average them first, and say
  which you did.
- **more than 400 days is a year, not a page.** Pass `--from`/`--to`, or build one page per year.

### When the question is "where did the volume go": build a Sankey

"Which channels end up escalated", "what happens to the cases we pass on" — volume traced through
stages, where every middle node passes on what arrived. `tools/build_sankey.py` builds it from one
row per flow.

```bash
python3 tools/build_sankey.py \
    --data <extract>.csv --from <where it leaves> --to <where it arrives> --value <quantity> \
    --title "<title>" --source "<where the rows came from>" \
    --requested-by "<the role or team that asked>" \
    --out dashboards/<slug>.html
```

- **it must balance, and the builder refuses when it does not.** A middle node with more in than
  out is a picture where volume vanishes; quote the balance check when you hand the page over,
  because it is the reason to believe the drawing.
- **one scale for the whole picture.** A stage carrying less volume is visibly shorter; say that
  when you explain it.
- **a cycle is refused**, not drawn. If volume can return to an earlier stage there are no
  stages, and the honest page is a heatmap of the pairs.
- **the flows must be counted, not averaged.** A rate per channel has nothing to add up.
- **give it three stages or more.** Two nodes and one arrow is a number with a picture round it.

### When the question is "how does this sequence fit together in space": build a task space

A task space is a declared sequence shown as a rotatable 3D projection. Use it when spatial
arrangement helps the reader explore the relationship. Use the process diagram for branches,
ownership or decisions.

```bash
python3 tools/build_task_space.py \
    --data <extract>.csv --step <step id> --label <title column> \
    --description <description column> --x <X> --y <Y> --z <Z> \
    --title "<title>" --source "<where the rows came from>" \
    --requested-by "<the role or team that asked>" \
    --out dashboards/<slug>.html
```

- **row order is the sequence.** Coordinates place the view; they never measure value or progress.
- **the table is always present.** Raw WebGL, the static SVG and the table come from the same rows.
- **no automatic movement.** Drag to rotate, and select a step with mouse, touch or keyboard.
- **two to twelve steps.** Duplicate ids, duplicate points and coordinates outside `[-3, 3]` are
  refused with a reason.

### When the question is "the trend per row, beside the list": build a sparkline register

One inline SVG sparkline per row beside the latest figure, period change, min–max range and
observed period count. `tools/build_sparkline_register.py` builds it from one row per
unit-and-period.

```bash
python3 tools/build_sparkline_register.py \
    --data <extract>.csv --row <unit column> --period <period column> --value <number column> \
    [--group <group column>] [--scale shared|row] [--order change|latest|name] \
    [--periods P1,P2,P3] \
    --title "<title>" --source "<where the rows came from>" \
    --requested-by "<the role or team that asked>" \
    --out dashboards/<slug>.html
```

- **a sparkline without a stated scale is a scribble.** `--scale shared` (default) prints one
  global `[min – max]` domain once; `--scale row` states that every row is normalised to its own
  min–max range.
- **missing periods break the line**, never bridge across gaps and never plot zero.
- **up to 40 rows and 24 periods.** Duplicate `(row, period)` pairs and non-finite values are
  refused.

### When the question is "how long is somebody busy, and what overlaps": build an interval chart

One horizontal bar per unit from its earliest to its latest point, with the middle/peak marked,
exact sweep-line peak concurrency printed in the summary, and per-row overlap counts in the
table. `tools/build_interval_chart.py` accepts either ISO dates (`YYYY-MM-DD`) or continuous
numbers.

```bash
python3 tools/build_interval_chart.py \
    --data <extract>.csv --label <unit column> --start <start column> --end <end column> \
    [--mid <middle column>] [--group <group column>] [--unit "<unit>"] \
    [--order start|span|mid|name] \
    --title "<title>" --source "<where the rows came from>" \
    --requested-by "<the role or team that asked>" \
    --out dashboards/<slug>.html
```

- **state the vertical order.** `--order start|span|mid|name` is printed on the page so overlap
  patterns are readable instead of an arbitrary pile.
- **the middle mark is declared.** Pass `--mid` for a measured peak/median, or omit it and the
  page states that the mark is the arithmetic midpoint `(start + end) / 2`.
- **inverted intervals (`end < start`) and out-of-range `--mid` values are refused.**

