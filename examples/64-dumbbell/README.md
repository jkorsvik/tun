# 64. Before and after, per unit, sorted by the change

A comparison (33) leads with the delta; a rank-change slopegraph (46) leads with order. This
answers the question in between: **fourteen units, two positions each on one shared axis, and the
gap printed beside them**. Build it when readers ask where each unit *started* and *ended*, not
only how much it moved — a ten-point gain from 54 is a different situation from a five-point gain
from 82.

```bash
python3 examples/64-dumbbell/generate_data.py

python3 tools/build_dumbbell.py \
  --data examples/64-dumbbell/endring.csv \
  --label Enhet --before Foer --after Etter \
  --before-label "Før" --after-label "Etter" \
  --unit "poeng" \
  --title "Tjenestescore før og etter omlegging" \
  --source "Syntetisk eksempeldata (endring.csv)" \
  --requested-by "Tjenesteutvikling" \
  --out examples/64-dumbbell/manual.html
```

Then verify it the way a recipient opens it:

```bash
uv run --extra verify python3 tests/test_dumbbell.py
uv run --extra verify python3 tools/verify_viewports.py examples/64-dumbbell/manual.html
uv run --extra verify python3 tools/verify_a11y.py examples/64-dumbbell/manual.html --cvd
uv run --extra verify python3 tools/verify_a11y.py examples/64-dumbbell/manual.html --dark --cvd
uv run --extra verify python3 tools/verify_a11y.py examples/64-dumbbell/manual.html --theme dark --cvd
```

## The rules it carries

* **Two encodings, not colour alone.** Before is a hollow ring; after is a filled dot (rising or
  unchanged in brand blue, falling in CVD-safe amber/ochre — never red against green in the same
  SVG). Unchanged units render as a ring around a centred dot so the coincidence is visible.
* **The row order is stated on the page.** `--order` accepts `change` (default, largest gain
  first), `abs-change`, `after`, `before`, or `name`, and the active sort rule is written out in
  the notes.
* **Exact figures beside every row and in a full table.** Each row prints `before → after · signed
  change`, and the backing table adds percentage change (with `—` when the starting value is zero).
* **The axis spans the data range and says so.** Dots encode position rather than bar length from
  zero, so the axis follows the range with gentle padding (clamped at zero for non-negative data)
  and prints its bounds in the notes.
* **Zero scripts.** Self-contained HTML + inline SVG, works offline and in Quick Look without
  JavaScript.

## Refusals

Missing required columns, non-numeric or `NaN`/`Inf` values, values beyond the safe magnitude
ceiling (`1e15`), missing before or after cells, empty or duplicate unit labels, NUL bytes, an
empty extract, more than 30 rows, labels over 34 characters, and non-UTF-8 or malformed CSV rows
are refused with exit code 2 rather than guessed around.

## What the suite measures

`tests/test_dumbbell.py` independently re-derives every unit's before value, after value, signed
change, percentage change, and SVG dot/stem coordinates from `endring.csv` off the printed axis
ticks. It exercises all five `--order` modes, custom `--before-label`/`--after-label`/`--unit`,
hostile HTML escaping, both languages (`nb` and `en`), pinned byte-identity against `manual.html`,
every refusal, browser layout + `verify_a11y --cvd` (light, `--dark`, `--theme dark`) +
`verify_viewports`, and five mutation controls.
