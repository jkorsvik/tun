#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""test_core_boundary_gate.py — prove the core/plugin boundary gate gates in every direction."""
from __future__ import annotations

import contextlib, copy, io, json, pathlib, re, sys, tempfile, time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import ROOT as REPO, Suite  # noqa: E402
import check_core_is_generic as gate  # noqa: E402

s = Suite()
chk = lambda label, got, want: s.eq(label, got, want)  # noqa: E731
_j = lambda *parts: "".join(parts)  # noqa: E731 — runtime-assembled so this core file carries no leaks

current, baseline = gate.scan(), gate.load_baseline()
chk("scope is non-empty and logo artwork absent", (current["_scope"]["files"] > 0, gate.total(current["logo-artwork"])), (True, 0))
for rel, want in (("plugins/dnb/tokens/palette.css", False), ("internal/ops.md", False), ("docs/internal-notes.md", True),
                  ("tools/tokens/theme-light.css", True), ("docs/assets/probe-local-render.png", False),
                  ("tools/core_generic_baseline.json", False), ("tools/check_core_is_generic.py", False)):
    chk(f"in_core({rel!r})", gate.in_core(rel), want)
for name, (_, kind, why) in gate.CATEGORIES.items():
    chk(f"{name}: valid kind/reason", kind in ("forbidden", "ratcheted") and len(why) > 20, True)
    if kind == "ratcheted":
        chk(f"{name}: baseline matches scan", current[name], baseline.get(name, {}))
chk("total() derived and baseline clean",
    (gate.total({"a": 2, "b": 3}), gate.total({}), [n for n, v in baseline.items() if "total" in v or "files" in v]), (5, 0, []))

for name, text, want in (
    ("logo-artwork", _j('d="M', "111.797", ' 39.9"'), True), ("logo-artwork", _j('d="M', "111.8", ' 39.9"'), False),
    ("brand-token", _j("var(--", "dnb", "-sea)"), True), ("brand-token", "var(--palette-primary)", False),
    ("brand-hex", _j("#00", "6C6C"), True), ("brand-hex", "#2B4C7E", False),
    ("internal-host", _j("nexus.tech.", "dnb", ".no"), True), ("internal-host", "example.com", False),
    ("internal-forge", _j("dnb", ".ghe.", "com"), True),
    ("atlassian-site", _j("acme-corp", ".atlassian", ".net/wiki"), True),
    ("atlassian-site", _j("https://", "example", ".atlassian", ".net"), False),
    ("atlassian-site", _j("ari:cloud:confluence:", "1234abcd-0000-4000-8000-", "00000000abcd", ":space/1"), True),
    ("atlassian-site", "ari:cloud:identity::user/<accountId>", False),
    ("org-name", _j("a ", "DN", "B laptop"), True), ("org-name", _j("dnb", "nor"), False),
    ("design-system", _j("Eufem", "ia tokens"), True), ("internal-system", _j("INF", "A platform"), True),
    ("person-name", _j("Per ", "Harald"), True), ("person-name", "Per Hansen", False),
):
    chk(f"{name}: {text!r} fires={want}", bool(re.search(gate.CATEGORIES[name][0], text)), want)


def verdict(scanned: dict, base: dict = baseline) -> str:
    for name, (_, kind, _) in gate.CATEGORIES.items():
        gt, gf = gate.total(scanned[name]), set(scanned[name])
        if kind == "forbidden":
            if gt: return "forbidden-present"  # noqa: E701
            continue
        want = base.get(name, {})
        if gf - set(want): return "new-file"  # noqa: E701
        if gt != gate.total(want): return "regression" if gt > gate.total(want) else "unbanked-progress"  # noqa: E701
    return "pass"


m = {**copy.deepcopy(current), "org-name": {"AGENTS.md": 1}}
m2 = copy.deepcopy(current)
m2["design-system"]["docs/zz-new.md"] = 1
chk("all four failure directions + pass",
    (verdict(current), verdict({**copy.deepcopy(current), "logo-artwork": {"a.md": 1}}),
     verdict(m, {**baseline, "org-name": {"AGENTS.md": 0}}), verdict(m, {**baseline, "org-name": {"AGENTS.md": 2}}), verdict(m2)),
    ("pass", "forbidden-present", "regression", "unbanked-progress", "new-file"))

buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    real_rc = gate.main([])
chk("main() agrees with model", (real_rc == 0, len(buf.getvalue()) > 0), (verdict(current) == "pass", True))


def _reject(payload) -> bool:
    orig = gate.BASELINE_PATH
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
        json.dump(payload, fh)
        tmp = pathlib.Path(fh.name)
    try:
        gate.BASELINE_PATH = tmp
        gate.load_baseline()
        return False
    except SystemExit:
        return True
    finally:
        gate.BASELINE_PATH = orig
        tmp.unlink(missing_ok=True)


chk("load_baseline validates shape",
    (_reject({"org-name": {"files": {"a.md": 1}, "total": 1}}), _reject({"org-name": []}),
     _reject({"org-name": {"a.md": "x"}}), _reject({"org-name": {"a.md": 1}})),
    (True, True, True, False))

_WHO = (_j("Tunk", "allen"), _j("Jon-", "Mikkel"))
_PERSON, _OUT1, _OUT2 = _WHO[1], _j("Kors", "vik"), _j("Pel", "le")
chk("AUTHORS.md and README credit both authors",
    all(w in (REPO / "AUTHORS.md").read_text("utf-8") and w in (REPO / "README.md").read_text("utf-8") for w in _WHO), True)

_name_rx = re.compile(gate.CATEGORIES["person-name"][0])
_S, _E = gate.ATTRIBUTION_START, gate.ATTRIBUTION_END
_sample = f"{_OUT1} here\n{_S}\nBy {_WHO[0]} and {_WHO[1]}\n{_E}\n{_OUT2} there\n"
_stripped = gate.strip_attribution(_sample)
chk("attribution stripping and unterminated guard",
    (len(_name_rx.findall(_stripped)), all(w in _stripped for w in (_OUT1, _OUT2)), _stripped.count("\n"),
     len(_name_rx.findall(gate.strip_attribution(f"x\n{_S}\n{_PERSON}\n"))), sorted(gate.ATTRIBUTION_EXEMPT)),
    (2, True, _sample.count("\n"), 1, ["org-name", "person-name"]))
_leak = f"{_S}\nby {_OUT2}, colour {_j('#00', '6C6C')}, host {_j('nexus.tech.', 'dnb', '.no')}\n{_E}\n"
chk("non-identity leaks caught inside attribution",
    all(_c not in gate.ATTRIBUTION_EXEMPT and re.search(gate.CATEGORIES[_c][0], _leak) for _c in ("brand-hex", "internal-host"))
    and _OUT2 not in gate.strip_attribution(_leak), True)

_orig_strip = gate.strip_attribution
try:
    gate.strip_attribution = lambda text: text
    chk("disabling attribution exemption exceeds baseline", gate.total(gate.scan()["person-name"]) > gate.total(baseline["person-name"]), True)
finally:
    gate.strip_attribution = _orig_strip

_FULL = _j("Jon-", "Mikkel Ryen Kors", "vik")
_PLUGIN, _MARKET = ".claude-plugin/plugin.json", ".claude-plugin/marketplace.json"
_core = gate.read_core()
_plugin = lambda description="Plain.", author=_FULL, keywords=("reporting",): json.dumps(  # noqa: E731
    {"name": "x", "description": description, "author": {"name": author}, "keywords": list(keywords)})
_market = lambda owner=_FULL, description="Plain.": json.dumps(  # noqa: E731
    {"name": "x", "description": description, "owner": {"name": owner}, "plugins": [{"name": "x", "source": "./"}]})
_problems = lambda **ov: gate.problems_for(gate.scan_texts({**_core, **ov}), baseline)  # noqa: E731
_esc = lambda st: '"' + "".join("\\u%04x" % ord(c) for c in st) + '"'  # noqa: E731
_doc = lambda description='"Plain"', author="Example Team", tail="": f'{{"name":"x","author":{{"name":"{author}"}},"description":{description}{tail}}}'  # noqa: E731
_SHAPE, _exact = [f"manifest-shape: {_PLUGIN} is not plain JSON"], f"person-name: 1 new file(s): {_PLUGIN}"

chk("real and synthetic manifests pass",
    (_PLUGIN in _core and _MARKET in _core, _problems(), _problems(**{_PLUGIN: _plugin(), _MARKET: _market()}),
     _problems(**{_PLUGIN: _doc(author=_FULL).replace(_FULL, _esc(_FULL)[1:-1])})), (True, [], [], []))
chk("manifest non-author leaks caught",
    (_problems(**{_PLUGIN: _plugin(description=f"By {_WHO[1]}.")}), _problems(**{_PLUGIN: _plugin(keywords=(_PERSON,))}),
     _problems(**{_MARKET: _market(description=_OUT1)}), gate.scan_texts({_PLUGIN: _plugin(description=_FULL)})["person-name"],
     _problems(**{_PLUGIN: _plugin(author=_j("DN", "B"))}),
     gate.scan_texts({".claude-plugin/other.json": _plugin()})["person-name"],
     gate.scan_texts({_PLUGIN: json.dumps({"author": {"name": [_FULL]}})})["person-name"],
     _problems(**{_PLUGIN: _doc(description=_esc(_FULL))}),
     _problems(**{_MARKET: _doc(description=_esc(_FULL)).replace('"author"', '"owner"')})),
    ([_exact], [_exact], [f"person-name: 1 new file(s): {_MARKET}"], {_PLUGIN: 2},
     [f"org-name: 1 new file(s): {_PLUGIN}"], {".claude-plugin/other.json": 2}, {_PLUGIN: 2},
     [_exact], [f"person-name: 1 new file(s): {_MARKET}"]))

_hidden = _esc(_FULL)
_dup = _doc(description='"Plain"', tail=',"description":' + _hidden)
for _lbl, _txt in (
    ("dup", _dup), ("dup depth", _doc(author=_FULL).replace(f'"name":"{_FULL}"}}', f'"name":"x","name":{_hidden}}}')),
    ("dup list", _doc(tail=f',"l":[{{"a":{_hidden},"a":"b"}}]')), ("BOM", "\ufeff" + _doc(description=_hidden)),
    ("trailing", _doc(description=_hidden) + " {}"), ("deep", "[" * 1200 + _hidden + "]" * 1200),
    ("NaN", _doc(tail=',"k":[NaN]')), ("Inf", _doc(tail=',"k":Infinity')), ("-Inf", _doc(tail=',"k":-Infinity')),
):
    chk(f"manifest shape {_lbl}", _problems(**{_PLUGIN: _txt}), _SHAPE)
chk("truncated/market/non-manifest shape",
    (_SHAPE[0] in _problems(**{_PLUGIN: '{"author": {"name": "' + _FULL}),
     _problems(**{_MARKET: _dup.replace('"author"', '"owner"')}), gate.scan_texts({"docs/x.json": "{bad"})["_shape"]),
    (True, [f"manifest-shape: {_MARKET} is not plain JSON"], {}))

_orig_rc, _orig_sub, _orig_nodup = gate.read_core, gate.manifest_subjects, gate._no_duplicates
try:
    gate.read_core = lambda: {**_core, _PLUGIN: _dup}
    _b = io.StringIO()
    with contextlib.redirect_stdout(_b):
        chk("main() exits 1 on manifest-shape", (gate.main([]), _SHAPE[0] in _b.getvalue()), (1, True))
    gate.read_core = _orig_rc
    gate.manifest_subjects = lambda rel, text: None
    chk("exemption removed fails", _problems(**{_PLUGIN: _plugin(), _MARKET: _market()}), [f"person-name: 2 new file(s): {_MARKET}, {_PLUGIN}"])
    gate.manifest_subjects = lambda rel, text: ("", "") if rel in gate.JSON_ATTRIBUTION else None
    chk("widened exemption caught", _problems(**{_PLUGIN: _plugin(description=f"By {_WHO[1]}.")}) == [_exact], False)
    gate.manifest_subjects = _orig_sub
    gate._no_duplicates = lambda pairs: dict(pairs)
    chk("dup check removed caught", _problems(**{_PLUGIN: _dup}) == _SHAPE, False)
finally:
    gate.read_core, gate.manifest_subjects, gate._no_duplicates = _orig_rc, _orig_sub, _orig_nodup

_first = gate.scan_texts(_core)
t0 = time.monotonic()
_second = gate.scan_texts(_core)
_warm = time.monotonic() - t0
_swapped = gate.scan_texts({**_core, _PLUGIN: _plugin(author="Different Author")})
t0 = time.monotonic()
gate._COUNTS.clear()
_cold = gate.scan_texts(_core)
_cold_s = time.monotonic() - t0
chk("memoisation agrees, re-counts mutations, and speeds warm scans",
    (_second == _first, _swapped["person-name"] == _first["person-name"], _cold == _first, _warm < _cold_s / 2),
    (True, True, True, True))

sys.exit(s.finish())
