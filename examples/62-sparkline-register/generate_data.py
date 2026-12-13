#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Generate the deterministic synthetic monthly KPI series for the Sparkline Register example.

Twelve synthetic digital services across four groups (Privat, Bedrift, Drift, Vekst) over eight
months (2026-01 to 2026-08): seven rising, four falling, and one flat net change (with mild
mid-period movement). One service (Feltterminal) deliberately omits 2026-04 so the sparkline
gap-break behaviour is exercised in the committed artefact.
"""
from __future__ import annotations

import csv
import pathlib
import random

HERE = pathlib.Path(__file__).resolve().parent
PERIODS = [f"2026-{m:02d}" for m in range(1, 9)]

# (service, group, start, end, mid_curve_offsets, missing_periods)
SERIES = [
    ("Skyportal", "Vekst", 84.0, 138.4, (0.0, 4.2, 1.8, -1.0, 2.5, 1.4, 0.8, 0.0), ()),
    ("Kundeapp", "Privat", 112.0, 146.2, (0.0, 1.5, 3.0, 2.2, 4.1, 1.8, 1.0, 0.0), ()),
    ("Faktura API", "Bedrift", 76.0, 104.6, (0.0, -3.5, -5.0, -1.2, 2.8, 4.0, 2.2, 0.0), ()),
    ("Selvbetjening", "Privat", 96.0, 114.5, (0.0, 1.0, -0.8, 2.4, 1.5, 0.9, 1.2, 0.0), ()),
    ("Feltterminal", "Drift", 58.0, 72.4, (0.0, 2.1, 1.4, 0.0, -1.2, 0.8, 1.6, 0.0), ("2026-04",)),
    ("Lagerstyring", "Drift", 48.0, 56.2, (0.0, -1.2, 0.5, 1.1, -0.6, 0.9, 0.4, 0.0), ()),
    ("Varsling", "Privat", 128.0, 133.0, (0.0, 0.8, -1.4, 0.6, 1.9, -0.5, 0.7, 0.0), ()),
    ("Arkivmotor", "Drift", 64.0, 64.0, (0.0, 1.6, -1.2, 0.8, 2.0, -0.9, 0.5, 0.0), ()),
    ("Skjemaportal", "Privat", 92.0, 84.8, (0.0, 1.2, -0.5, -2.0, 0.6, -1.4, -0.8, 0.0), ()),
    ("Rapportmotor", "Bedrift", 118.0, 100.6, (0.0, -2.0, 1.2, -3.4, -1.8, 0.5, -1.6, 0.0), ()),
    ("Bestilling", "Bedrift", 88.0, 66.2, (0.0, -4.0, -7.2, -9.0, -5.5, -3.2, -1.8, 0.0), ()),
    ("Brevutsending", "Drift", 105.0, 62.8, (0.0, -1.8, -3.0, -1.2, -4.5, -2.4, -1.5, 0.0), ()),
]


def main() -> int:
    rng = random.Random(2026062)
    rows: list[tuple[str, str, str, str]] = []
    for name, group, start, end, offsets, missing in SERIES:
        n = len(PERIODS) - 1
        for idx, period in enumerate(PERIODS):
            if period in missing:
                continue
            base = start + (end - start) * (idx / n) + offsets[idx]
            jitter = 0.0 if idx in (0, n) else rng.uniform(-0.8, 0.8)
            val = round(base + jitter, 1)
            rows.append((name, group, period, f"{val:.1f}"))

    out = HERE / "trend.csv"
    with out.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, delimiter=";", lineterminator="\n")
        writer.writerow(["Enhet", "Gruppe", "Maaned", "Verdi"])
        writer.writerows(rows)
    print(f"wrote {out} ({len(SERIES)} units, {len(PERIODS)} periods, {len(rows)} observations)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
