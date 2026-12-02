#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""test_cube_reproducible.py — the same data gives the same cube bytes on any Python build."""
from __future__ import annotations

import base64
import gzip
import pathlib
import re
import sys
import tempfile
import time
import zlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import ROOT, Suite, call_builder  # noqa: E402

CSV = ROOT / "examples" / "01-hello-dashboard" / "salgsdata.csv"
WANT_HEADER = bytes.fromhex("1f8b08000000000002ff")


def _older_compress(real_compress):
    def older_build(data, compresslevel=9, *, mtime=None):
        out = bytearray(real_compress(data, compresslevel, mtime=int(time.time()) if mtime is None else mtime))
        out[4:8] = (1234567890).to_bytes(4, "little")
        out[9] = 0x13
        return bytes(out)
    return older_build


def build_cube(out: pathlib.Path, shim: bool) -> bytes:
    args = ["--data", str(CSV), "--title", "t", "--dims", "Region,Produkt", "--time", "Maaned",
            "--measures", "Belop:sum,Antall:sum", "--requested-by", "Analyseteamet", "--out", str(out)]
    real = gzip.compress
    try:
        if shim:
            gzip.compress = _older_compress(real)
        r = call_builder("build_cube_dashboard", args)
    finally:
        gzip.compress = real
    if r.returncode != 0:
        raise SystemExit(f"builder failed ({'shim' if shim else 'plain'}):\n{r.stderr}")
    m = re.search(r'<script id="cube" type="application/gzip;base64">([^<]*)</script>', out.read_text("utf-8"))
    if not m:
        raise SystemExit("no cube script element in the built file")
    return base64.b64decode(m.group(1))


def main() -> int:
    s = Suite()
    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        plain, again, other = build_cube(tmp / "plain.html", False), build_cube(tmp / "again.html", False), build_cube(tmp / "other.html", True)
    s.chk(plain[:10] == WANT_HEADER, "header is fixed (no name, mtime 0, XFL 2, OS 255)", plain[:10].hex())
    s.chk(plain == again, "two plain builds give identical cube bytes")
    s.chk(plain == other, "older Python build gives identical cube bytes", f"{plain[:10].hex()} vs {other[:10].hex()}")
    s.chk(gzip.compress(b"probe", 9, mtime=0) != _older_compress(gzip.compress)(b"probe", 9, mtime=0),
          "shim really alters gzip.compress output (control)")
    body = gzip.decompress(plain)
    s.chk(len(body) > 0, "valid gzip and inflates")
    s.chk(plain[-8:] == zlib.crc32(body).to_bytes(4, "little") + len(body).to_bytes(4, "little"), "trailer CRC32 and size match")
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
