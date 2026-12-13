# 62. The trend per row, beside the list

A register (32) lists rows and their latest numbers; small multiples (42) give every group a full
chart panel. Between them sits a **sparkline register**: one compact inline trend line per row
beside its latest value, signed change, min–max span, and observed period count.

The trap is silent rescaling: **a sparkline without a stated scale is a scribble**. If every row
uses the same vertical domain, a quiet series looks flat and a high series sits near the top; if
each row is normalised to its own min–max, every line fills the box and a small ripple looks as
dramatic as a major swing. Both views are useful, provided the page declares which rule is active
and prints the numbers beside every line.

```bash
python3 examples/62-sparkline-register/generate_data.py

python3 tools/build_sparkline_register.py \
  --data examples/62-sparkline-register/trend.csv \
  --row Enhet --period Maaned --value Verdi --group Gruppe \
  --title "Tjenestebruk per enhet (jan–aug 2026)" \
  --source "Syntetisk eksempeldata (trend.csv)" \
  --requested-by "Tjenesteutvikling" \
  --out examples/62-sparkline-register/gnistregister.html
```

Then verify it the way a recipient opens it:

```bash
uv run --extra verify python3 tests/test_sparkline_register.py
uv run --extra verify python3 tools/verify_viewports.py examples/62-sparkline-register/gnistregister.html
uv run --extra verify python3 tools/verify_a11y.py examples/62-sparkline-register/gnistregister.html --cvd
```

## The rules it carries

* **The scale rule is printed first.** `--scale shared` (default) draws every sparkline on one
  global `[min – max]` domain and prints those exact bounds in the scale banner and caption.
  `--scale row` normalises each sparkline to its own range, announces that explicitly in the
  banner, and highlights the `Min – maks` column beside every row.
* **Missing periods are breaks, never zero.** In the synthetic series, `Feltterminal` has no
  observation for `2026-04`. Its sparkline splits into two separate polyline segments and prints
  `7/8` in bold rather than bridging across the gap or dipping to zero.
* **Every figure sits beside the line.** Latest value, signed first-to-last change with direction
  arrow and percentage (`▲ +…` / `▼ −…` / `→ 0,0`), min–max range, and observed periods (`n/P`)
  are printed as tabular numbers so the picture is verified rather than trusted.
* **Row order is stated.** `--order change` (default), `--order latest`, or `--order name`, with
  the active rule written in the methodology notes.
* **Zero script, full dark & CVD support.** Built on `templates/static-page.html` using only
  semantic theme tokens; sparklines use a single primary brand stroke so colour-vision deficiency
  never collapses series meaning.

## Refusals

Missing required columns, non-numeric / empty / `NaN` / `Inf` values, duplicate `(row, period)`
pairs, empty row or period names, labels past 36 characters, fewer than 2 or more than 24 periods,
more than 40 rows, `--periods` naming an unknown period, and non-UTF-8 or malformed CSV files are
all refused with exit code 2.
