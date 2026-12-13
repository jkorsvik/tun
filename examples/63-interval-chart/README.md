# 63. How long is somebody busy, and where do the windows pile up

A timeline (35) sketches milestones on a calendar; a Gantt (49) checks a plan against actuals.
This answers the quieter operational question: **how long is each unit busy from its start to its
end, where sits the middle, and how many run at the same time?**

The trap is that an interval chart sorted arbitrarily is just a pile of stripes — overlap is the
question, so the vertical order has to be sorted by a rule the page states explicitly. The second
trap is a silent midpoint: when a middle mark comes from a column, the page must say which column;
when no column is given, the page must say that it computed `(start + end) / 2`.

```bash
python3 examples/63-interval-chart/generate_data.py

python3 tools/build_interval_chart.py \
  --data examples/63-interval-chart/belegg.csv \
  --label Enhet --start Start --end Slutt --mid Topp --group Gruppe \
  --title "Drifts- og prosjektvinduer i 2. kvartal 2026" \
  --source "Syntetisk eksempeldata (belegg.csv)" \
  --requested-by "Driftskontoret" \
  --out examples/63-interval-chart/intervall.html
```

Then verify it the way a recipient opens it:

```bash
uv run --extra verify python3 tests/test_interval_chart.py
uv run --extra verify python3 tools/verify_viewports.py examples/63-interval-chart/intervall.html
uv run --extra verify python3 tools/verify_a11y.py examples/63-interval-chart/intervall.html --cvd
```

## The rules it carries

* **one shared horizontal axis** for every bar, supporting both ISO dates (`YYYY-MM-DD`) and
  continuous numeric values (hours, days, minutes, with optional `--unit`). Auto-detection refuses
  mixed date/numeric inputs rather than guessing.
* **the vertical order is stated on the page** (`--order start|span|mid|name`, default `start`) in
  both the header subtitle and the notes, because order decides whether overlap is legible or a pile.
* **the middle mark declares its origin**: either the `--mid` column named on the page, or the
  arithmetic midpoint `(start + end) / 2` computed automatically when `--mid` is omitted.
* **exact sweep-line peak concurrency** over closed intervals `[start, end]`, printed in the
  executive summary sentence and marked on the chart when overlap exceeds 1, paired with each row's
  count of other overlapping intervals in the backing table. A single-day or point interval counts
  toward overlap and has span 0.
* **theme-token colours only** — no red-vs-green status clash, passing `verify_a11y --cvd` in
  light, `--dark`, and `--theme dark`.

## Refusals

Missing required columns, mixed date and numeric values, non-numeric / non-ISO-date / `NaN` /
`Inf` / past-`1e15` values, inverted intervals (`end < start`), `--mid` outside `[start, end]`,
empty or duplicate labels, empty datasets, more than 35 rows, labels past 34 characters, NUL bytes,
and non-UTF-8 or corrupt CSV/JSON files — all refused with exit code 2.

## What the suite measures

`tests/test_interval_chart.py` independently re-derives every bar's start, middle mark, end, span,
SVG coordinates, sweep-line peak concurrency, and per-row overlap count directly from `belegg.csv`.
It covers ISO-date mode and numeric mode (with `--unit`), explicit `--mid` vs automatic midpoint,
all four `--order` modes, hostile `<script>&` escaping, Norwegian and English builds, pinned
byte-for-byte identity against `intervall.html`, every refusal case, layout overlap and font-size
checks, `verify_a11y --cvd` in light / `--dark` / `--theme dark`, `verify_viewports`, and four
mutation controls.
