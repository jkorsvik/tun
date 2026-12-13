#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Write the synthetic before-and-after extract for the dumbbell chart example.

Fourteen synthetic municipal service units, each with a service score (0-100 points) before
and after a shared case-handling process change. Nine units rose, four fell, and one stayed
unchanged, with contrasting starting positions so readers can see why the two endpoints matter
more than the delta alone.

Deterministic via a fixed seed so the committed CSV and HTML can be verified byte for byte.
"""
from __future__ import annotations

import csv
import pathlib
import random

HERE = pathlib.Path(__file__).resolve().parent
SEED = 2026064

# (unit name, baseline band center, target delta band center)
SPEC = [
    ("Byggesak", 55.0, 16.5),
    ("Kundesenter", 64.0, 13.0),
    ("Plan og kart", 58.0, 10.5),
    ("Skolekontor", 76.0, 7.5),
    ("Barnehage", 83.0, 5.5),
    ("IT-støtte", 69.0, 6.0),
    ("Miljø og klima", 72.0, 4.0),
    ("Kultur og fritid", 79.0, 2.5),
    ("Personal", 66.0, 3.5),
    ("Arkiv og post", 74.0, 0.0),
    ("Økonomi", 82.0, -2.5),
    ("Teknisk drift", 70.0, -4.5),
    ("Samferdsel", 63.0, -6.5),
    ("Helsetjeneste", 84.0, -9.5),
]


def generate_rows() -> list[tuple[str, float, float]]:
    rng = random.Random(SEED)
    rows: list[tuple[str, float, float]] = []
    for unit, base_mid, delta_mid in SPEC:
        before = round(base_mid + rng.uniform(-1.8, 1.8), 1)
        if delta_mid == 0.0:
            after = before
        else:
            delta = round(delta_mid + rng.uniform(-1.2, 1.2), 1)
            after = round(before + delta, 1)
        rows.append((unit, before, after))
    return rows


def main() -> int:
    rows = generate_rows()
    out = HERE / "endring.csv"
    with out.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, delimiter=";", lineterminator="\n")
        writer.writerow(["Enhet", "Foer", "Etter"])
        writer.writerows(rows)
    up = sum(1 for _u, b, a in rows if a > b)
    down = sum(1 for _u, b, a in rows if a < b)
    flat = len(rows) - up - down
    print(f"wrote {out} ({len(rows)} units: {up} up, {down} down, {flat} unchanged)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
