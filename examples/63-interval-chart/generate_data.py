#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Generate the deterministic synthetic service-window dataset for the interval chart example.

Fourteen synthetic operational windows across Q2 2026 (April-June), each with a start date,
an explicit peak/middle date (Topp) inside the window, and an end date. Seeded with a fixed
PRNG seed so rerunning produces byte-identical output, with real mid-quarter overlaps, varied
durations from 0 to ~55 days, and one single-day point interval.
"""
from __future__ import annotations

import csv
import datetime as dt
import pathlib
import random

HERE = pathlib.Path(__file__).resolve().parent
SEED = 20260401
Q2_START = dt.date(2026, 4, 1)

# (label, group, base_start_day, base_span_days, peak_fraction, jitter_days)
SPECS = [
    ("Kvartalsoppgjør regnskap", "Fag", 0, 21, 0.72, 0),
    ("Plattformoppgradering", "Plattform", 3, 52, 0.42, 2),
    ("Skjemamigrering portal", "Plattform", 11, 34, 0.65, 2),
    ("Datavask kunderegister", "Analyse", 17, 29, 0.30, 2),
    ("Opplæring nye saksbehandlere", "Fag", 24, 18, 0.55, 2),
    ("Lasttest betalingstjeneste", "Drift", 31, 14, 0.78, 2),
    ("Årsrapport tallgrunnlag", "Analyse", 33, 27, 0.40, 2),
    ("Sikkerhetsrevisjon stikkprøve", "Drift", 43, 0, 0.50, 0),
    ("Integrasjon arkivmotor", "Plattform", 38, 30, 0.25, 2),
    ("Brukerundersøkelse felt", "Fag", 40, 22, 0.68, 2),
    ("Kapasitetstest meldingskø", "Drift", 42, 11, 0.80, 1),
    ("Avviksgjennomgang Q2", "Fag", 54, 19, 0.35, 2),
    ("Skymigrering rapportlager", "Plattform", 60, 26, 0.62, 2),
    ("Sommerberedskap overlevering", "Drift", 74, 14, 0.75, 1),
]


def main() -> int:
    rng = random.Random(SEED)
    rows: list[tuple[str, str, str, str, str]] = []
    for label, group, base_s, base_span, frac, jit in SPECS:
        ds = rng.randint(-jit, jit) if jit else 0
        sp = max(0, base_span + (rng.randint(-jit, jit) if jit and base_span > 0 else 0))
        start = Q2_START + dt.timedelta(days=max(0, base_s + ds))
        end = start + dt.timedelta(days=sp)
        mid_offset = round(sp * frac) if sp > 0 else 0
        mid = start + dt.timedelta(days=mid_offset)
        rows.append((label, group, start.isoformat(), mid.isoformat(), end.isoformat()))

    out = HERE / "belegg.csv"
    with out.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter=";", lineterminator="\n")
        w.writerow(["Enhet", "Gruppe", "Start", "Topp", "Slutt"])
        w.writerows(rows)

    events = sorted([(r[2], 0) for r in rows] + [(r[4], 1) for r in rows])
    active = peak = 0
    peak_day = ""
    for day, kind in events:
        active += 1 if kind == 0 else -1
        if active > peak:
            peak, peak_day = active, day
    points = sum(1 for r in rows if r[2] == r[4])
    print(f"wrote {out} ({len(rows)} rows, {points} point interval, peak overlap {peak} at {peak_day})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
