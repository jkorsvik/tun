#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Example 30: the JSON in, the CSV out, and the page built from them agree."""
from __future__ import annotations

import json
import pathlib
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import ROOT, Suite  # noqa: E402

EX = ROOT / "examples" / "30-json-to-dashboard"


def main() -> int:
    s = Suite()
    payload = json.loads((EX / "ordrer.json").read_text(encoding="utf-8"))
    records = payload["records"]
    total = sum(r["amountNok"] for r in records)
    s.eq("payload says how many it holds", payload["total"], len(records))
    s.eq("27 records, 3 363 390 NOK", (len(records), total), (27, 3_363_390))

    csv_rows = (EX / "salg.csv").read_text(encoding="utf-8").strip().splitlines()
    s.eq("CSV has header plus every record", len(csv_rows), len(records) + 1)
    s.eq("CSV columns are the builder's", csv_rows[0], "Maaned,Region,Produkt,Kanal,Belop")
    s.eq("CSV sums to JSON", sum(int(r.split(",")[-1]) for r in csv_rows[1:]), total)
    s.eq("months are cut to a month", sorted({r.split(",")[0] for r in csv_rows[1:]}), ["2026-01", "2026-02", "2026-03"])

    html = (EX / "ordrer.html").read_text(encoding="utf-8")
    flat = re.sub(r"[ \u00a0]", "", html)
    s.chk(str(total) in flat, "page carries the total")
    s.chk('"rows":27' in flat or "27 rader" in html, "page carries the row count")
    s.chk("ordrer.json" in html, "page names its source")
    s.chk("Prosjekteier" in html, "page carries its provenance")

    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        broken = json.loads(json.dumps(payload))
        broken["records"][0]["lines"].append({"product": "Rapportør", "canal": "Web"})
        (tmp / "ordrer.json").write_text(json.dumps(broken), encoding="utf-8")
        (tmp / "flatten.py").write_text((EX / "flatten.py").read_text(encoding="utf-8"), encoding="utf-8")
        r = subprocess.run([sys.executable, str(tmp / "flatten.py")], capture_output=True, text=True)
        s.chk(r.returncode != 0, "two-line order stops the flattener")
        s.chk(records[0]["id"] in (r.stdout + r.stderr), "and it names the order")
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
