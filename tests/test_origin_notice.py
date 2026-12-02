#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Origin Notice is a licence condition, so every template with provenance must carry it."""
from __future__ import annotations

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import ROOT, Suite  # noqa: E402

TEMPLATES = ROOT / "templates"
EXCEPTION = ROOT / "COPYING.ARTEFACT-EXCEPTION"
NAME, HOME, LABEL = "Tún", "tun.community", "Made with"


def main() -> int:
    s = Suite()
    templates = sorted(TEMPLATES.glob("*.html"))
    if not templates:
        print("FAIL: no templates found — this test cannot pass vacuously", file=sys.stderr)
        return 1
    with_prov = [p for p in templates if "PROVENANCE" in p.read_text(encoding="utf-8")]
    if not with_prov:
        print("FAIL: no template carries a provenance block", file=sys.stderr)
        return 1

    for p in with_prov:
        text, rel = p.read_text(encoding="utf-8"), p.relative_to(ROOT)
        s.chk(LABEL in text, f"{rel} has the label", f'missing "{LABEL}"')
        s.chk(NAME in text, f"{rel} names the project", f'missing "{NAME}"')
        s.chk(HOME in text, f"{rel} says where to find it", f'missing "{HOME}"')

    exc = EXCEPTION.read_text(encoding="utf-8") if EXCEPTION.exists() else ""
    s.chk("Origin Notice" in exc, "Exception defines the Origin Notice")
    s.chk("the Origin Notice is preserved" in exc, "Exception conditions the grant on it")
    s.chk("does not have to be visible" in exc, "Exception keeps it non-visible-by-default")
    print(f"  templates gated: {len(with_prov)} of {len(templates)}")
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
