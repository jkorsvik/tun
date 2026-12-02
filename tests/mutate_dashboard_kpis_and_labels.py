#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Delete each fix covered by tests/test_dashboard_kpis_and_labels.py and require it to notice."""
from __future__ import annotations

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from mutate_builder_null_measures import run_mutations  # noqa: E402

TEST = "tests/test_dashboard_kpis_and_labels.py"
BUILDER = "tools/build_dashboard.py"
TEMPLATE = "templates/single-file-dashboard.html"
STRINGS = "templates/i18n/single-file-dashboard.strings"
WITH_BROWSER = "uv run --extra verify python tests/mutate_dashboard_kpis_and_labels.py"

MUTATIONS = [
    ("K1 legacy cards get a new label", "K1", BUILDER,
     """'    { label: "' + t["kpi_rows"] + '", value: fmt(rows.length) },\\n'""",
     """'    { label: "' + t["kpi_label_rows"] + '", value: fmt(rows.length) },\\n'"""),
    ("K1 a rate keeps the mean per row", "K1", BUILDER,
     '    "rate": ("total", "per_period", "distinct"),',
     '    "rate": ("total", "per_period", "distinct", "mean"),'),
    ("K1 a rate accepts --kpis mean", "K1", BUILDER,
     '        if "mean" in kinds and args.measure_kind == "rate":', "        if False:"),
    ("K1 per_period accepted without --time", "K1", BUILDER,
     '        if "per_period" in kinds and not args.time:', "        if False:"),
    ("K1 an empty --kpis gives no cards", "K1", BUILDER,
     "        if not kinds:\n            sys.exit(", "        if False:\n            sys.exit("),
    ("K1 an amount drops the mean per row", "K1", BUILDER,
     '    "amount": ("total", "per_period", "distinct", "mean"),',
     '    "amount": ("total", "per_period", "distinct"),'),
    ("K1 an unknown card is not named", "K1", BUILDER,
     "            if k not in KPI_CARDS:", "            if False:"),
    ("K1 per_period divides by rows", "K1", BUILDER,
     '"(uniq(valued(rows, META.measure), META.timeColumn).length))"',
     '"(valued(rows, META.measure).length))"'),
    ("K1 the nb count label is the old one", "K1", STRINGS,
     "kpi_label_distinct = {dimension} (antall)\n", "kpi_label_distinct = Unike {dimension}\n"),
    ("K1 a label is not escaped", "K1", BUILDER,
     "json.dumps(html.escape(label, quote=False), ensure_ascii=False)",
     "json.dumps(label, ensure_ascii=False)"),
    ("L1 no sideways bars", "L1", TEMPLATE,
     "  if (data.some(d => String(d.key).length > 16)) return sideBars(",
     "  if (false) return sideBars("),
    ("L1 always sideways bars", "L1", TEMPLATE,
     "  if (data.some(d => String(d.key).length > 16)) return sideBars(",
     "  if (data.some(d => String(d.key).length > 0)) return sideBars("),
    ("L1 a cut name loses its tooltip", "L1", TEMPLATE,
     "title.textContent = full; t.appendChild(title);", "title.textContent = full;"),
    ("L1 no cap on the name column", "L1", TEMPLATE,
     "  const lw = Math.min(Math.round(W * 0.45), Math.max(...labels.map(width)));",
     "  const lw = Math.max(...labels.map(width));"),
    ("L1 always four value steps", "L1", TEMPLATE,
     "  const steps = Math.max(1, Math.min(4, Math.floor(iw / (width(probe) + 16))));",
     "  const steps = 4;"),
]

if __name__ == "__main__":
    sys.exit(run_mutations(TEST, MUTATIONS, r"^  (?:FAIL|✗) ([KL]\d)\b", WITH_BROWSER))
