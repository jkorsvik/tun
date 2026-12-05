#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""check_core_is_generic.py — hold the core / plugin boundary (invariant 4 of docs/22)."""
from __future__ import annotations

import argparse, json, pathlib, re, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import tree_scan  # noqa: E402

G, R, Y, D, B, Z = ("\033[32m", "\033[31m", "\033[33m", "\033[2m", "\033[1m", "\033[0m") if sys.stdout.isatty() else ("",) * 6
BASELINE_PATH = tree_scan.REPO / "tools" / "core_generic_baseline.json"
SKIP_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf", ".zip", ".gz", ".woff", ".woff2", ".ttf", ".otf", ".mp4", ".mov", ".xlsx", ".xls"}
ATTRIBUTION_START, ATTRIBUTION_END = "<!-- attribution:start -->", "<!-- attribution:end -->"
ATTRIBUTION_EXEMPT, JSON_ATTRIBUTION_EXEMPT = ("person-name", "org-name"), ("person-name",)
JSON_ATTRIBUTION = {".claude-plugin/marketplace.json": ("owner", "name"), ".claude-plugin/plugin.json": ("author", "name")}
B64_SKIP = re.compile(r"(?:;base64,|data-live=[\"']gzip:)[A-Za-z0-9+/=]{64,}")
CATEGORIES: dict[str, tuple[str, str, str]] = {
    "logo-artwork": (r"M111\.797|M28\.0464|M74\.6848", "forbidden", "trademark wordmark path data; cannot be partially present"),
    "brand-token": (r"--dnb-[a-z0-9-]+", "ratcheted", "brand palette variable names leaking into core CSS"),
    "brand-hex": (r"(?i)#(?:006C6C|003842|0F1E26|00CC88|33FF77|99FF99|DDFFCC|F7FFE8|FFFFE8|7733FF|884DFF)\b", "ratcheted", "brand colour values from an access-controlled brandbook"),
    "internal-host": (r"\b[a-z0-9-]+\.(?:tech\.)?dnb\.no\b", "ratcheted", "internal endpoints, useless and revealing outside the network"),
    "internal-forge": (r"\bdnb\.ghe\.com\b", "ratcheted", "internal forge links, unreachable publicly"),
    "atlassian-site": (r"\b(?!example\.)[a-z0-9][a-z0-9-]*\.atlassian\.net\b|\bari:cloud:[a-z-]+:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", "forbidden", "one organisation's Atlassian Cloud site or ARI carrying its site id"),
    "internal-system": (r"\b(?:INFA|Konsernjuridisk|dnbasa-[a-z0-9_]+)\b", "ratcheted", "internal programme, team and account names"),
    "org-name": (r"\bDNB\b", "ratcheted", "the organisation named in core prose"),
    "design-system": (r"\bEufemia\b", "ratcheted", "the organisation's design system named in core"),
    "person-name": (r"\b(?:" + r"Per" + " " + r"Harald|" + r"Pel" + r"le|Jon-Mikkel|Korsvik" + r")\b", "ratcheted", "colleagues named in core; roles carry the same meaning"),
}
_COMPILED = {n: re.compile(pat) for n, (pat, _, _) in CATEGORIES.items()}
_NEEDLES = {"internal-host": ("dnb.no",), "internal-forge": ("dnb.ghe.com",), "atlassian-site": (".atlassian.net", "ari:cloud:"),
            "internal-system": ("INFA", "Konsernjuridisk", "dnbasa-"), "org-name": ("DNB",), "design-system": ("Eufemia",),
            "person-name": ("Per" + " Harald", "Pel" + "le", "Jon-Mikkel", "Korsvik")}
_COUNTS: dict[str, dict[str, int]] = {}

class DuplicateKey(ValueError): pass
class NotPlainJson(ValueError): pass

in_core = lambda rel: not rel.startswith(("plugins/", "internal/")) and rel not in ("tools/core_generic_baseline.json", "tools/check_core_is_generic.py") and pathlib.Path(rel).suffix.lower() not in SKIP_SUFFIXES  # noqa: E731
total = lambda hits: sum(hits.values())  # noqa: E731
scan = lambda: scan_texts(read_core())  # noqa: E731
shape_problems = lambda cur: [f"manifest-shape: {rel} is not plain JSON" for rel in sorted(cur["_shape"])]  # noqa: E731
problems_for = lambda cur, base: [p for n, (_, k, w) in CATEGORIES.items() if (p := judge(n, k, w, cur[n], base.get(n, {}))[0])] + shape_problems(cur)  # noqa: E731

def strip_attribution(text: str) -> str:
    out, pos = [], 0
    while (s := text.find(ATTRIBUTION_START, pos)) != -1 and (e := text.find(ATTRIBUTION_END, s)) != -1:
        e += len(ATTRIBUTION_END); out.extend((text[pos:s], "\n" * text.count("\n", s, e))); pos = e  # noqa: E702
    return "".join((*out, text[pos:]))

def _strings(node) -> list[str]:
    if isinstance(node, str): return [node]  # noqa: E701
    if isinstance(node, dict): return [t for k, v in node.items() for t in (k, *_strings(v))]  # noqa: E701
    return [t for v in node for t in _strings(v)] if isinstance(node, list) else []

def _no_duplicates(pairs: list[tuple[str, object]]) -> dict:
    keys = [k for k, _ in pairs]
    if dup := sorted({k for k in keys if keys.count(k) > 1}): raise DuplicateKey(f"duplicate key(s): {', '.join(dup)}")  # noqa: E701
    return dict(pairs)

def _no_constants(name: str) -> float: raise ValueError(f"not a JSON value: {name}")

def manifest_subjects(rel: str, text: str) -> tuple[str, str] | None:
    if (path := JSON_ATTRIBUTION.get(rel)) is None: return None  # noqa: E701
    try:
        doc, value = json.loads(text, object_pairs_hook=_no_duplicates, parse_constant=_no_constants), ""
        parent = doc
        for key in path[:-1]: parent = parent.get(key) if isinstance(parent, dict) else None  # noqa: E701
        if isinstance(parent, dict) and isinstance(parent.get(path[-1]), str): value, parent[path[-1]] = parent[path[-1]], ""  # noqa: E701
        decoded = "\n".join(_strings(doc))
    except (ValueError, RecursionError) as exc: raise NotPlainJson(rel) from exc  # noqa: E701
    raw = text
    for form in ({json.dumps(value), json.dumps(value, ensure_ascii=False)} if value else ()): raw = raw.replace(form, '""')  # noqa: E701
    return raw, decoded

def counts(name: str, subject: str) -> int:
    per = _COUNTS.setdefault(name, {})
    if len(per) > 20_000: per.clear()  # noqa: E701
    if (hit := per.get(subject)) is not None: return hit  # noqa: E701
    if (needles := _NEEDLES.get(name)) and not any(s in subject for s in needles): per[subject] = 0; return 0  # noqa: E702
    hit = per[subject] = len(_COMPILED[name].findall(subject))
    return hit

def scan_texts(texts: dict[str, str]) -> dict[str, dict]:
    out: dict[str, dict] = {n: {} for n in CATEGORIES}
    shape, stripped = {}, _COUNTS.setdefault("_b64", {})
    for rel, raw_text in texts.items():
        if ";base64," in raw_text or 'data-live="gzip:' in raw_text:
            if (text := stripped.get(raw_text)) is None: text = stripped[raw_text] = B64_SKIP.sub(" ", raw_text)  # noqa: E701
        else: text = raw_text  # noqa: E701
        attributed = strip_attribution(text) if ATTRIBUTION_START in text else text
        try: subjects = manifest_subjects(rel, text)  # noqa: E701
        except NotPlainJson: subjects, shape[rel] = None, "not plain JSON"  # noqa: E701
        for name in CATEGORIES:
            hits = counts(name, attributed if name in ATTRIBUTION_EXEMPT else text)
            if subjects is not None and name in JSON_ATTRIBUTION_EXEMPT: hits = max(counts(name, t) for t in subjects)  # noqa: E701
            if hits: out[name][rel] = hits  # noqa: E701
    return {**out, "_scope": {"files": len(texts)}, "_shape": shape}

def read_core() -> dict[str, str]:
    if not (files := [f for f in tree_scan.tracked_paths() if in_core(f)]): raise tree_scan.ScopeError("resolved zero core files — the scope is broken, not clean")  # noqa: E701
    return {rel: (tree_scan.REPO / rel).read_text(encoding="utf-8", errors="replace") for rel in files}

def load_baseline() -> dict[str, dict[str, int]]:
    if not BASELINE_PATH.is_file(): raise SystemExit(f"no baseline at {BASELINE_PATH}; run with --baseline")  # noqa: E701
    data = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    for name, hits in data.items():
        if not isinstance(hits, dict) or "files" in hits or "total" in hits or any(not isinstance(c, int) for c in hits.values()): raise SystemExit(f"invalid baseline category {name!r}; regenerate with --baseline")  # noqa: E701
    return data

def judge(name: str, kind: str, why: str, hits: dict[str, int], want: dict[str, int]) -> tuple[str | None, str, str, str]:
    gt, gf = total(hits), set(hits)
    if kind == "forbidden": return (f"{name}: forbidden, found {gt} occurrence(s) in {len(gf)} file(s) — {why}", "✗", R, f"{gt} FORBIDDEN") if gt else (None, "✓", G, "absent, as required")  # noqa: E701
    wt, new = total(want), gf - set(want)
    if new: return f"{name}: {len(new)} new file(s): " + ", ".join(sorted(new)[:5]), "✗", R, f"{len(new)} NEW file(s)"  # noqa: E701
    if gt > wt: return f"{name}: {gt} occurrences, baseline {wt} — core drifted back", "✗", R, f"{gt} > {wt}"  # noqa: E701
    if gt < wt: return f"{name}: {gt} occurrences, baseline {wt} — progress, bank it with --baseline", "✗", Y, f"{gt} < {wt}, bank it"  # noqa: E701
    return (None, "•", Y, f"{gt} in {len(gf)} file(s)") if gt else (None, "✓", G, "clean")

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--baseline", action="store_true"); ap.add_argument("--detail", metavar="CATEGORY"); ap.add_argument("--quiet", action="store_true")  # noqa: E702
    args = ap.parse_args(argv)
    try: current = scan()  # noqa: E701
    except tree_scan.ScopeError as exc: print(f"{R}✗ scope error{Z} {exc}", file=sys.stderr); return 2  # noqa: E702
    if args.baseline: print(json.dumps({n: current[n] for n in CATEGORIES}, indent=2, sort_keys=True)); return 0  # noqa: E702
    if args.detail:
        if args.detail not in CATEGORIES: print(f"unknown category {args.detail!r}. Known: {', '.join(CATEGORIES)}", file=sys.stderr); return 2  # noqa: E702
        print(f"{B}{args.detail}{Z} — {CATEGORIES[args.detail][2]}" + "".join(f"\n  {n:5d}  {rel}" for rel, n in sorted(current[args.detail].items(), key=lambda kv: -kv[1])) + f"\n  {total(current[args.detail])} occurrence(s) in {len(current[args.detail])} file(s)")
        return 0
    baseline, problems, w = load_baseline(), [], max(len(n) for n in CATEGORIES)
    if not args.quiet: print(f"{B}core / plugin boundary{Z}\n  scope: {current['_scope']['files']} core file(s) {D}(plugins/ excluded by design){Z}\n" + "─" * 78)  # noqa: E701
    for name, (_, kind, why) in CATEGORIES.items():
        prob, icon, col, note = judge(name, kind, why, current[name], baseline.get(name, {}))
        if prob: problems.append(prob)  # noqa: E701
        if not args.quiet: print(f"  {col}{icon}{Z} {name:<{w}}  {D}{kind:<10}{Z} {col}{note}{Z}")  # noqa: E701
    if problems := problems + shape_problems(current): print(f"\n{R}✗ FAIL{Z} — the core boundary moved:" + "".join(f"\n    • {p}" for p in problems)); return 1  # noqa: E702
    if not args.quiet:
        rem = sum(total(current[n]) for n, (_, k, _) in CATEGORIES.items() if k == "ratcheted")
        print("─" * 78 + f"\n\n{G}✓ PASS{Z} — no forbidden content, and every ratchet matches ({rem} ratcheted occurrence(s) remain).")
    return 0

if __name__ == "__main__": sys.exit(main())
