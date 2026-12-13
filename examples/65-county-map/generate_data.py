#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Write the synthetic county extract for examples/65-county-map.

Six Norwegian counties matching examples/15-chart-library-comparison-poc/data/fylker-6.geojson,
each with a synthetic case count (Saker) and synthetic population (Innbyggere). The figures
are deterministic and entirely synthetic: Østfold is the smallest polygon on the map yet has
the highest rate per 10 000 inhabitants, while Vestland has the highest raw count — illustrating
why a choropleth must normalise per head and pair the map with ranked bars.
"""
from __future__ import annotations

import csv
import pathlib
import random

HERE = pathlib.Path(__file__).resolve().parent

# (fylkesnavn matching fylker-6.geojson, synthetic population, target synthetic rate per 10 000)
COUNTIES = [
    ("Agder", 320_000, 17.4),
    ("Østfold", 310_000, 22.0),
    ("Vestland", 650_000, 12.0),
    ("Trøndelag - Trööndelage", 480_000, 14.5),
    ("Nordland - Nordlánnda", 242_000, 8.1),
    ("Innlandet", 375_000, 9.6),
]


def main() -> int:
    rng = random.Random(2026065)
    out = HERE / "fylkestall.csv"
    rows = []
    for county, base_pop, base_rate in COUNTIES:
        pop = base_pop + rng.randint(-1500, 1500)
        rate = base_rate + rng.uniform(-0.15, 0.15)
        cases = max(1, round(pop * rate / 10_000))
        rows.append((county, cases, pop))
    with out.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, delimiter=";", lineterminator="\n")
        writer.writerow(["Fylke", "Saker", "Innbyggere"])
        writer.writerows(rows)
    print(f"wrote {out} ({len(rows)} counties)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
