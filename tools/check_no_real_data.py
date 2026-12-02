#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""check_no_real_data.py — refuse to commit real data or personal data."""
from __future__ import annotations

import argparse, pathlib, re, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import tree_scan  # noqa: E402

G, R, Y, D, B, Z = ("\033[32m", "\033[31m", "\033[33m", "\033[2m", "\033[1m", "\033[0m") if sys.stdout.isatty() else ("",) * 6
SKIP_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf", ".zip", ".gz", ".woff", ".woff2", ".ttf", ".otf", ".mp4", ".mov", ".xlsx", ".xls"}
DATA_SUFFIXES = {".csv", ".tsv", ".json", ".geojson", ".ndjson", ".parquet", ".xlsx", ".xls"}
ALLOWED_DATA: dict[str, str] = {
    "examples/01-hello-dashboard/salgsdata.csv": "synthetic sales figures, written by hand",
    "examples/15-chart-library-comparison-poc/data/fylker-6.geojson": "public county geometry, no personal content",
    "examples/26-kpi-board/sykefravaer.csv": "seeded synthetic sick-leave days from generate_data.py",
    "examples/27-survey-board/survey.csv": "invented survey answers from generate_data.py",
    "examples/28-one-dataset-three-artefacts/saksbehandling.csv": "seeded synthetic case-handling hours",
    "examples/37-printable-onepager/salgsdata.csv": "seeded synthetic monthly sales from generate_data.py",
    "examples/29-audience-split/salg-alle.csv": "invented sales rows for three made-up teams",
    "examples/29-audience-split/salg-team-nord.csv": "same synthetic rows filtered to one team on disk",
    "examples/30-json-to-dashboard/ordrer.json": "invented API response from generate_data.py",
    "examples/30-json-to-dashboard/salg.csv": "same 27 synthetic records flattened by flatten.py",
    "examples/31-survey-crosstab/survey-wide.csv": "invented survey matrix from generate_data.py",
    "examples/32-rows-register/avvik.csv": "invented deviation cases from generate_data.py",
    "examples/35-timeline/milepaeler.csv": "invented programme milestones from generate_data.py",
    "tests/fixtures/i18n-distribution-en.csv": "invented case days for the English i18n check",
    "examples/39-scorecard/manedstall.csv": "invented monthly figures from generate_data.py (seed 39)",
    "tests/fixtures/i18n-scorecard-en.csv": "invented monthly figures for the English i18n check",
    "examples/38-distribution/saksbehandlingstid.csv": "invented case-handling days from generate_data.py (seed 38)",
    "examples/43-heatmap/henvendelser.csv": "invented enquiries per made-up unit per week (seed 43)",
    "examples/44-cohort/kunder.csv": "invented accounts and activity dates from lag_data.py (seed 44)",
    "examples/46-rank-change/produkter.csv": "invented revenue for thirteen made-up products",
    "examples/53-sankey/kanaler.csv": "invented channel-to-outcome flows from generate_data.py",
    "examples/55-task-space/trinn.csv": "invented workflow steps with display-only X/Y/Z coordinates",
    "examples/52-pareto/henvendelser.csv": "invented enquiry reasons from generate_data.py",
    "examples/51-bullet/dekning.csv": "invented coverage figures and targets from generate_data.py",
    "examples/50-calendar/hendelser.csv": "invented days from an arithmetic sequence in generate_data.py",
    "examples/49-gantt/fremdrift.csv": "invented programme tasks from generate_data.py",
    "examples/48-boxplot/saksbehandlingstid.csv": "invented case durations from generate_data.py",
    "examples/47-scatter/enheter.csv": "invented districts and scores from generate_data.py",
    "examples/45-smallmultiples/ko.csv": "invented queue lengths from lag_data.py (seed 45)",
    "examples/42-funnel/soknader.csv": "invented application records from generate_data.py",
    "examples/41-composition/bemanning.csv": "invented hours per task per quarter from generate_data.py",
    "examples/40-waterfall/omsetning.csv": "invented monthly revenue from generate_data.py",
    "examples/36-review-roundtrip/saksbehandling.csv": "invented case-handling cost rows from build_example.py",
    "plugin/manifest.json": "configuration, not data",
    ".claude-plugin/plugin.json": "configuration, not data: Claude Code manifest",
    ".claude-plugin/marketplace.json": "configuration, not data: Claude Code marketplace manifest",
    "tools/core_generic_baseline.json": "gate state: file paths and match counts, no content",
}
EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
PHONE_NO = re.compile(r"\+47[\s-]?(?:\d[\s-]?){8}\b")
DIGITS_9, DIGITS_11 = re.compile(r"(?<!\d)\d{9}(?!\d)"), re.compile(r"(?<!\d)\d{11}(?!\d)")
B64_SKIP = re.compile(r"(?:;base64,|data-live=[\"']gzip:)[A-Za-z0-9+/=]{64,}")
NON_PERSON_DOMAINS = {"example.com", "example.org", "example.net", "example.edu", "localhost", "invalid", "test", "domain.com", "eksempel.no.invalid", "tun.community"}
_HEX = set("0123456789abcdefABCDEF")

data_file_is_allowed = lambda rel: (rel in ALLOWED_DATA or ((p := rel.split("/"))[0] == "plugins" and ((len(p) == 3 and p[2] in ("manifest.json", "tenant-facts.json")) or (len(p) == 5 and p[2:] == ["raiwork", "bundle", "manifest.json"]))))  # noqa: E731
_mod11 = lambda digits, w: 0 if (r := sum(int(d) * x for d, x in zip(digits, w)) % 11) == 0 else 11 - r  # noqa: E731
_orgnr_valid = lambda n: len(n) == 9 and n.isdigit() and (c := _mod11(n[:8], (3, 2, 7, 6, 5, 4, 3, 2))) < 10 and c == int(n[8])  # noqa: E731
_fnr_valid = lambda n: len(n) == 11 and n.isdigit() and 1 <= int(n[:2]) <= 71 and 1 <= int(n[2:4]) <= 52 and (k1 := _mod11(n[:9], (3, 7, 6, 1, 8, 9, 4, 5, 2))) < 10 and (k2 := _mod11(n[:10], (5, 4, 3, 2, 7, 6, 5, 4, 3, 2))) < 10 and k1 == int(n[9]) and k2 == int(n[10])  # noqa: E731
redact = lambda v: (f"{v.partition('@')[0][:1]}***@{v.partition('@')[2].rpartition('.')[0][:1]}***{v.partition('@')[2].rpartition('.')[1]}{v.partition('@')[2].rpartition('.')[2]}" if "@" in v else f"{v[:2]}***{v[-1:]} ({len(v)} digits)")  # noqa: E731


def _inside_hash(line: str, s: int, e: int) -> bool:
    while s > 0 and line[s - 1] in _HEX: s -= 1  # noqa: E701
    while e < len(line) and line[e] in _HEX: e += 1  # noqa: E701
    return e - s >= 16


def scan_text(rel: str, text: str) -> list[tuple[int, str, str]]:
    if ";base64," in text or 'data-live="gzip:' in text or "data-live='gzip:" in text:
        text = B64_SKIP.sub(" ", text)
    out: list[tuple[int, str, str]] = []
    if "@" in text:
        for m in EMAIL.finditer(text):
            v, s, e = m.group(0), m.start(), m.end()
            if not (text[max(0, s - 2):s] == "//" or text[e:e + 1] == ":" or v.rpartition("@")[2].lower() in NON_PERSON_DOMAINS):
                out.append((text.count("\n", 0, s) + 1, "e-mail address", redact(v)))
    if "+47" in text:
        out.extend((text.count("\n", 0, m.start()) + 1, "Norwegian phone number", redact(m.group(0))) for m in PHONE_NO.finditer(text))
    for m in re.finditer(r"\d{9,}", text):
        v = m.group(0)
        if len(v) == 9 and not _inside_hash(text, m.start(), m.end()) and _orgnr_valid(v):
            out.append((text.count("\n", 0, m.start()) + 1, "organisation number", redact(v)))
        elif len(v) == 11 and not _inside_hash(text, m.start(), m.end()) and _fnr_valid(v):
            out.append((text.count("\n", 0, m.start()) + 1, "national identity number", redact(v)))
    return out


def assert_synthetic(rows: list[dict], columns: tuple[str, ...], vocabulary: dict[str, str], *, context: str = "data") -> None:
    cols, problems = sorted(columns), []
    for i, row in enumerate(rows, 1):
        if sorted(row) != cols:
            problems.append(f"row {i} has columns {sorted(row)}, expected {cols}"); continue  # noqa: E702
        problems.extend(f"row {i}: {c} is outside the synthetic vocabulary /{pat}/" for c, pat in vocabulary.items() if not re.fullmatch(pat, str(row[c])))
    if problems:
        raise SystemExit(f"FAIL: {context} is not synthetic:\n  - " + "\n  - ".join(problems[:20]))


def tracked_text(repo: pathlib.Path = tree_scan.REPO) -> list[str]:
    keep = [f for f in tree_scan.tracked_paths(repo) if pathlib.Path(f).suffix.lower() not in SKIP_SUFFIXES]
    if not keep:
        raise tree_scan.ScopeError("resolved zero tracked text files — the scope is broken, not clean")
    return keep


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--list", action="store_true"); ap.add_argument("--quiet", action="store_true")  # noqa: E702
    args = ap.parse_args(argv)
    try:
        files, all_tracked = tracked_text(), tree_scan.tracked_paths()
    except tree_scan.ScopeError as exc:
        print(f"{R}✗ scope error{Z} {exc}", file=sys.stderr); return 2  # noqa: E702
    if args.list:
        print("\n".join(files)); return 0  # noqa: E702
    shapes = [(r, ln, k, s) for r in files for ln, k, s in scan_text(r, (tree_scan.REPO / r).read_text(encoding="utf-8", errors="replace"))]
    locs = [r for r in all_tracked if pathlib.Path(r).suffix.lower() in DATA_SUFFIXES and not data_file_is_allowed(r)]
    if not args.quiet:
        print(f"{B}real-data gate{Z}\n  scope: {len(files)} tracked text file(s), {len(all_tracked)} total\n" + "─" * 72
              + f"\n  {R + '✗' if shapes else G + '✓'}{Z} personal-data shapes   {len(shapes)} finding(s)"
              + f"\n  {R + '✗' if locs else G + '✓'}{Z} data-file locations    {len(locs)} unexpected  {D}({len(ALLOWED_DATA)} allowed){Z}\n" + "─" * 72)
    if shapes: print(f"\n{R}✗ FAIL{Z} — personal-data shapes found (values redacted):" + "".join(f"\n    {r}:{ln}  {k}: {s}" for r, ln, k, s in shapes))  # noqa: E701
    if locs: print(f"\n{R}✗ FAIL{Z} — data file(s) tracked outside an expected location:" + "".join(f"\n    {r}" for r in locs))  # noqa: E701
    if shapes or locs: return 1  # noqa: E701
    if not args.quiet: print(f"\n{G}✓ PASS{Z} — no personal-data shapes, no unexpected data files.")  # noqa: E701
    return 0


if __name__ == "__main__":
    sys.exit(main())
