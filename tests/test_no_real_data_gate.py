#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""test_no_real_data_gate.py — prove the real-data gate gates, redacts, and survives mutations."""
from __future__ import annotations

import os
import pathlib
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import ROOT as REPO, Suite  # noqa: E402

import check_no_real_data as gate  # noqa: E402
import tree_scan  # noqa: E402

s = Suite()
chk = lambda label, got, want: s.eq(label, got, want)  # noqa: E731
_join = lambda *parts: "".join(parts)  # noqa: E731 — runtime-assembled so this file carries no PII


def _valid_orgnr() -> str:
    for c in range(98485100, 98486000):
        b = str(c)
        k = (11 - sum(int(d) * w for d, w in zip(b, (3, 2, 7, 6, 5, 4, 3, 2))) % 11) % 11
        if k < 10 and gate._orgnr_valid(b + str(k)):
            return b + str(k)
    raise SystemExit("could not construct test orgnr")


def _make_valid_fnr() -> str:
    for serial in range(1000):
        b = f"010298{serial:03d}"
        k1 = (11 - sum(int(d) * w for d, w in zip(b, (3, 7, 6, 1, 8, 9, 4, 5, 2))) % 11) % 11
        if k1 > 9:
            continue
        ten = b + str(k1)
        k2 = (11 - sum(int(d) * w for d, w in zip(ten, (5, 4, 3, 2, 7, 6, 5, 4, 3, 2))) % 11) % 11
        if k2 < 10 and gate._fnr_valid(ten + str(k2)):
            return ten + str(k2)
    raise SystemExit("could not construct test fnr")


ORGNR, FNR = _valid_orgnr(), _make_valid_fnr()
ADDRESS = _join("ola.nordmann", "@", "kraftlag", ".no")
COMPANY_ADDRESS = _join("gudrun.dahl", "@", "skodre-kraftlag", ".no")
PHONE = _join("+47", " 22", " 31", " 20", " 00")

FIXTURES: list[tuple[str, str | None, str]] = [
    (f"Kontakt: {ADDRESS}", "e-mail address", "plain address"),
    (f"mailto:{ADDRESS}", "e-mail address", "mailto address"),
    (f"Orgnr {ORGNR}", "organisation number", "valid orgnr"),
    (f"Fodselsnummer {FNR}", "national identity number", "valid fnr"),
    (f"Ring {PHONE}", "Norwegian phone number", "Norwegian phone"),
    (_join("git clone eksempel", "@", "example.com", ":org/dotfiles.git"), None, "scp git remote"),
    (_join("ssh://git", "@", "example.com", "/x.git"), None, "ssh URL userinfo"),
    (_join("https://user", "@", "example.org", "/path"), None, "https URL userinfo"),
    (_join("Write to hello", "@", "example", ".com"), None, "RFC 2606 domain"),
    ('"coordinates": [884287641, 12]', None, "invalid 9-digit orgnr"),
    ('"dash-feedback.html": "2512c75b65e2bc88c1eb7db710e2487161e05ed1f82a77d21aa991a533707181"', None, "9 digits inside sha256"),
    ("Timestamp 17589312000 millis", None, "invalid 11-digit fnr"),
]

for text, want, label in FIXTURES:
    kinds = [k for _, k, _ in gate.scan_text("fixture", text)]
    chk(f"{label} -> {want}", kinds, [] if want is None else [want])

shown = [sh for _, _, sh in gate.scan_text("f", f"Kontakt {COMPANY_ADDRESS}")]
chk("email redaction hides address, local, and domain while keeping TLD",
    (COMPANY_ADDRESS in str(shown), "gudrun.dahl" in str(shown), "skodre-kraftlag" in str(shown), bool(shown) and shown[0].endswith(".no")),
    (False, False, False, True))
chk("digit redaction hides the middle", gate.redact(ORGNR), "98***6 (9 digits)")

chk("checksum validators",
    (gate._orgnr_valid(ORGNR), gate._orgnr_valid("884287641"), gate._orgnr_valid("123456789"),
     gate._fnr_valid(FNR), gate._fnr_valid(_join("0199981234", "5"))),
    (True, False, False, True, False))

_tracked_data = [f for f in tree_scan.tracked_paths() if pathlib.Path(f).suffix.lower() in gate.DATA_SUFFIXES]
chk("allowlist entries all allowed and carry reasons",
    all(gate.data_file_is_allowed(r) and isinstance(v, str) and len(v) > 10 for r, v in gate.ALLOWED_DATA.items()), True)
chk("no tracked data disallowed and no allowlist entry stale",
    ([f for f in _tracked_data if not gate.data_file_is_allowed(f)], [f for f in gate.ALLOWED_DATA if f not in _tracked_data]), ([], []))
for rel, want in (
    ("examples/07-topbar-pattern-demo/export.json", False),
    ("plugins/anything/manifest.json", True), ("plugins/anything/tenant-facts.json", True),
    ("plugins/anything/raiwork/bundle/manifest.json", True),
    ("plugins/tun/export.csv", False), ("plugins/tun/examples/manifest.json", False),
    ("plugins/anything/examples/tenant-facts.json", False), ("plugins/anything/customers.json", False),
    (".claude-plugin/plugin.json", True), (".claude-plugin/marketplace.json", True),
    (".claude-plugin/other.json", False), (".claude-plugin/export.csv", False),
    ("docs/.claude-plugin/plugin.json", False), ("plugin.json", False),
):
    chk(f"location {rel}", gate.data_file_is_allowed(rel), want)


def _syn(rows) -> bool:
    try:
        gate.assert_synthetic(rows, ("Kode", "Status"), {"Kode": r"ELEV-\d{2}", "Status": r"I rute|Venter|Avlyst"})
        return True
    except SystemExit:
        return False


chk("assert_synthetic accepts valid and rejects real/incomplete",
    (_syn([{"Kode": "ELEV-01", "Status": "I rute"}]), _syn([{"Kode": "Ola Nordmann", "Status": "I rute"}]), _syn([{"Kode": "ELEV-01"}])),
    (True, False, False))

txts = gate.tracked_text()
chk("scope non-empty and skips binaries", (bool(txts), [f for f in txts if f.endswith(".png")]), (True, []))
with tempfile.TemporaryDirectory() as tmp:
    subprocess.run(["git", "init", "-q", tmp], check=True, env=tree_scan.clean_env())
    for with_git_dir in (False, True):
        saved = os.environ.copy()
        if with_git_dir:
            os.environ.update(GIT_DIR=str(REPO / ".git"), GIT_INDEX_FILE=str(REPO / ".git" / "index"))
        try:
            tree_scan.tracked_paths(pathlib.Path(tmp))
            raised = False
        except tree_scan.ScopeError:
            raised = True
        finally:
            os.environ.clear()
            os.environ.update(saved)
        chk(f"empty scope raises ScopeError (GIT_DIR={with_git_dir})", raised, True)

NEVER = re.compile(r"(?!x)x")
for kind, (attr, repl) in {
    "e-mail address": ("EMAIL", NEVER), "Norwegian phone number": ("PHONE_NO", NEVER),
    "organisation number": ("_orgnr_valid", lambda _n: False), "national identity number": ("_fnr_valid", lambda _n: False),
}.items():
    orig = getattr(gate, attr)
    setattr(gate, attr, repl)
    try:
        firing = [lbl for t, w, lbl in FIXTURES if w == kind and kind in {k for _, k, _ in gate.scan_text("f", t)}]
        others = all(w in {k for _, k, _ in gate.scan_text("f", t)} for t, w, _ in FIXTURES if w and w != kind)
        chk(f"mutation {attr}: silences {kind} and keeps others", (firing, others), ([], True))
    finally:
        setattr(gate, attr, orig)

_orig_allowed = gate.data_file_is_allowed
try:
    gate.data_file_is_allowed = lambda _rel: True
    chk("location mutation opens stray export", gate.data_file_is_allowed("work/x/raw.json"), True)
finally:
    gate.data_file_is_allowed = _orig_allowed
chk("restored location rule refuses stray export", gate.data_file_is_allowed("work/x/raw.json"), False)

_saved = {k: gate.ALLOWED_DATA.pop(k) for k in (".claude-plugin/plugin.json", ".claude-plugin/marketplace.json")}
try:
    chk("without allowlist entries Claude manifests refused", [gate.data_file_is_allowed(k) for k in _saved], [False, False])
finally:
    gate.ALLOWED_DATA.update(_saved)
chk("restored Claude manifests admitted", [gate.data_file_is_allowed(k) for k in _saved], [True, True])

sys.exit(s.finish())
