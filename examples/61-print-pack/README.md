# 61. The printable briefing pack

The single printable one-pager ([`37-printable-onepager`](../37-printable-onepager/)) answers one
question on one A4 sheet. A leadership meeting rarely has one question — it has four to six
briefing sheets that belong together, with a contents page and one shared provenance block,
printed or exported as a single PDF.

`tools/build_pack.py` builds that document from one JSON specification (`pakke.json`) and any
CSV files beside it. Each briefing sheet is either CSV-backed (computed totals, period-over-period
delta, top bars, and auto-generated movers) or structured inline (KPI cards, optional bars, and
highlights). The output is pure HTML and CSS with zero client code, works offline and in Quick
Look, follows OS dark mode on screen, and resets cleanly to white paper and dark ink in print.

```bash
python3 tools/build_pack.py \
  --spec examples/61-print-pack/pakke.json \
  --out examples/61-print-pack/ledelsespack.html
```

## Measure every page, not just the first

```bash
uv run --extra verify python tools/verify_print.py examples/61-print-pack/ledelsespack.html
uv run --extra verify python tools/verify_a11y.py examples/61-print-pack/ledelsespack.html
uv run --extra verify python tools/verify_a11y.py examples/61-print-pack/ledelsespack.html --dark
uv run --extra verify python tools/verify_a11y.py examples/61-print-pack/ledelsespack.html --theme dark
```

`verify_print.py` auto-detects the `.sheet` count (5 here: 1 cover/contents sheet + 4 briefing
sheets), measures every sheet against the A4 page box (794 × 1123 px at 96 dpi), checks that no
element spills past any sheet edge and no text falls under the 9 pt (12 px) print floor, and
verifies that Chromium's generated PDF contains **exact 5 pages**. Pass `--pages 5` to pin the
expected page count explicitly.

## Refusal rules

A briefing pack that silently overflows onto an extra page has lost its format on the way to the
printer. `build_pack.py` therefore refuses at build time:

- fewer than 2 or more than 8 briefing sheets (`MAX_SHEETS = 8`);
- more than 4 KPIs, 6 bars, or 4 highlights on any sheet;
- missing CSV files, path traversal escaping the spec folder, missing columns, empty/zero-total
  periods, or non-finite numeric values.

All figures in `salg.csv`, `drift.csv`, and `pakke.json` are synthetic example data.
