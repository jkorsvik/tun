# 58. What if? A transparent scenario calculator

A dashboard shows what happened. A spreadsheet models what could happen, but hides every formula
behind a cell click and breaks when emailed or opened on a phone. This shape answers *"What if?"*
in one self-contained HTML file: every assumption is a slider and numeric box, and **every output
prints both its exact symbolic formula and its live substituted calculation right next to the
computed number**.

No spreadsheet macros, no `eval()`, no `new Function()`, no server, and no external dependency.
Formulas are parsed and validated once at build time in Python (strict ASCII lexer, token cap,
recursive-descent parser, and cycle detection) into a compact pre-validated AST and token list
embedded in the HTML; the browser runs only a tiny AST evaluator for live recalculation.

## Build it

```bash
export TZ=UTC SOURCE_DATE_EPOCH=1792836000
python3 tools/build_calculator.py \
  --data examples/58-scenario-calculator/modell.json \
  --title "Hva hvis? Pris- og volumkalkulator" \
  --source "Syntetisk eksempelmodell (modell.json)" \
  --requested-by "Prosjekteier" \
  --out examples/58-scenario-calculator/kalkulator.html
```

## Verify

```bash
uv run --extra verify python3 tests/test_calculator.py
uv run --extra verify python3 tools/verify_standalone_core.py examples/58-scenario-calculator/kalkulator.html
uv run --extra verify python3 tools/verify_viewports.py examples/58-scenario-calculator/kalkulator.html
uv run --extra verify python3 tools/verify_a11y.py examples/58-scenario-calculator/kalkulator.html
uv run --extra verify python3 tools/verify_a11y.py examples/58-scenario-calculator/kalkulator.html --dark
```

## The rules it carries

* **assumptions are visible, never hidden in a cell.** Every input states its variable name,
  current value, unit, bounds, and baseline default.
* **every output prints its exact formula beside the number**, plus the live substituted
  calculation (`120 * 250 = 30 000 kr`) and delta against baseline.
* **zero `eval()` and zero `new Function()`.** Formulas accept only numbers, declared variable
  identifiers, `+`, `-`, `*`, `/`, parentheses, commas, and five allowlisted pure functions
  (`min`, `max`, `round`, `abs`, `clamp`).
* **topological evaluation with cycle detection.** Outputs may reference earlier or later outputs
  in any order; cycles are refused at build time with the cycle path named.
* **usable without JavaScript.** Baseline inputs, baseline outputs, formulas, substituted
  calculations, and the full baseline sensitivity table are pre-rendered into static HTML.
* **follows light and dark system themes** via the shared colour seam (`{{TOKEN_CSS}}`), and
  prints dark ink on white paper even under a dark OS.

## Refusals

Missing or empty `inputs` or `outputs`; duplicate or reserved IDs; `min >= max`, `default` outside
`[min, max]`, or `step <= 0`; unknown variables in any formula, preset, or sensitivity section;
disallowed syntax or functions (`eval`, `__import__`, `window`, `;`); cyclic dependencies between
outputs; and non-finite baseline, preset, or sensitivity results (such as division by zero).
