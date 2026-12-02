#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""test_export_clean_gate.py — prove the export gate gates without naming what it guards."""
from __future__ import annotations

import base64, contextlib, gzip, io, json, os, pathlib, subprocess, sys, tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import ROOT as REPO, Suite  # noqa: E402
import check_export_clean as gate  # noqa: E402

s = Suite()
chk = lambda label, got, want: s.eq(label, got, want)  # noqa: E731
TERM, ORG, ALIAS = "zyx" + "qorp", "wvu" + "trel", "jk" + "orsvik"
PLUGIN, MARKET, WHO = ".claude-plugin/plugin.json", ".claude-plugin/marketplace.json", f"Ola {'zyx' + 'qorp'}".title()
esc = lambda t: "".join("\\u%04x" % ord(c) for c in t)  # noqa: E731
findings = lambda out: [ln.split()[1] for ln in out.splitlines() if ln.strip().startswith("✗ ") and "FAIL" not in ln]  # noqa: E731
carrier = lambda raw, gz=False: f'<div data-live="{"gzip:" if gz else ""}{base64.b64encode(gzip.compress(raw) if gz else raw).decode("ascii")}"></div>'  # noqa: E731


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="tun-export-gate-") as _tmp:
        base = pathlib.Path(_tmp)
        seq = 0

        def tree(files: dict[str, bytes | str]) -> pathlib.Path:
            nonlocal seq
            seq += 1
            root = base / f"t{seq}"
            root.mkdir()
            for rel, body in files.items():
                p = root / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(body if isinstance(body, bytes) else body.encode())
            return root

        def run(root: pathlib.Path, denylist: pathlib.Path | None):
            args = ["--root", str(root), *(["--denylist", str(denylist)] if denylist else ())]
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = gate.main(args)
            return code, out.getvalue(), err.getvalue()

        deny, deny2 = base / "deny.txt", base / "deny2.txt"
        deny.write_text(f"# test\nperson\t{TERM}\n", encoding="utf-8")
        deny2.write_text(f"person\t{TERM}\norg\t{ORG}\n", encoding="utf-8")
        clean = {"README.md": "hello\n", "data/x.csv": "a,b\n1,2\n"}

        c, o, _ = run(tree(clean), deny)
        chk("clean tree passes and reports count", (c, "checked 2 file(s)" in o), (0, True))
        c, o, _ = run(tree({**clean, "docs/a.md": f"one\ntwo {TERM.upper()} three\n"}), deny)
        chk("planted term fires redacted on line", (c, findings(o), "docs/a.md:2" in o, TERM in o.lower()), (1, ["person"], True, False))
        c, o, _ = run(tree({**clean, f"plugins/{TERM}/x.txt": "ok\n"}), deny)
        chk("term in path fires", (c, "(path)" in o, findings(o)), (1, True, ["person"]))
        chk("term in binary fires", findings(run(tree({**clean, "img.png": b"\x89PNG\x00\x01" + TERM.encode() + b"\xff\x00"}), deny)[1]), ["person"])
        chk("builtin email/example/ci",
            (findings(run(tree({**clean, "a.md": "mail " + "someone" + "@" + "corp-internal.no\n"}), deny)[1]),
             run(tree({**clean, "a.md": "contact x@example.com\n"}), deny)[0],
             findings(run(tree({**clean, "a.md": "it was " + "run " + "12345678\n"}), deny)[1])),
            (["email"], 0, ["ci"]))

        c, o, e = run(tree(clean), base / "missing.txt")
        chk("missing denylist exits 2 cleanly", (c, "denylist not found" in e, "clean" in o.lower().replace("without", "")), (2, True, False))
        for name, body in (("empty.txt", ""), ("comments.txt", "# only comments\n\n")):
            (base / name).write_text(body, encoding="utf-8")
            c, o, e = run(tree(clean), base / name)
            chk(f"{name} exits 2 refusing clean", (c, "refusing to report clean" in (o + e).lower()), (2, True))
        c, _, e = run(tree({}), deny)
        chk("empty tree exits 2", (c, "no files in scope" in e), (2, True))

        groot = tree({**clean, "untracked.md": f"{TERM}\n"})
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        subprocess.run(["git", "init", "-q", str(groot)], check=True, env=env)
        subprocess.run(["git", "-C", str(groot), "add", "README.md", "data/x.csv"], check=True, env=env)
        os.environ["GIT_DIR"] = str(REPO / ".git")
        try:
            c, o, _ = run(groot, deny)
        finally:
            del os.environ["GIT_DIR"]
        chk("git tree scoped to tracked files despite GIT_DIR", (c, "checked 2 file(s)" in o), (0, True))

        S, E = "<!-- attribution:start -->", "<!-- attribution:end -->"
        for lbl, rel, src, want in (
            ("copyright holder passes", "a.py", f"# Copyright (C) 2026 {WHO}\nx = 1\n", (0, [])),
            ("SPDX holder passes", "a.py", f"# SPDX-FileCopyrightText: 2026 {WHO}\n", (0, [])),
            ("off-line name fires", "a.py", f"# Copyright (C) 2026 {WHO}\n# by {TERM}\n", (1, ["person"])),
            ("org holder fires", "a.py", f"# Copyright (C) 2026 {ORG.upper()} AS\n", (1, ["org"])),
            ("yearless notice fires", "a.py", f"# Copyright (C) {WHO}\n", (1, ["person"])),
            ("person in attribution passes", "A.md", f"{S}\n{WHO}\n{E}\n", (0, [])),
            ("person after attribution fires", "A.md", f"{S}\n{WHO}\n{E}\nthanks {TERM}\n", (1, ["person"])),
            ("org in attribution fires", "A.md", f"{S}\nat {ORG.upper()} AS\n{E}\n", (1, ["org"])),
            ("unterminated attribution fires", "A.md", f"{S}\n{WHO}\n", (1, ["person"])),
        ):
            c, o, _ = run(tree({**clean, rel: src}), deny2)
            chk(lbl, (c, findings(o)), want)

        plugin = lambda author=WHO, description="Plain.": json.dumps({"name": "x", "author": {"name": author}, "description": description})  # noqa: E731
        market = lambda owner=WHO, description="Plain.": json.dumps({"name": "x", "owner": {"name": owner}, "description": description})  # noqa: E731
        chk("manifest author/owner and full-escape pass",
            (run(tree({**clean, PLUGIN: plugin(), MARKET: market()}), deny2)[0],
             run(tree({**clean, PLUGIN: f'{{"name":"x","author":{{"name":"{esc(WHO)}"}}}}'}), deny2)[0]), (0, 0))
        for lbl, files, want in (
            ("description fires", {PLUGIN: plugin(description=f"by {TERM}")}, ["person"]),
            ("market description fires", {MARKET: market(description=f"by {TERM}")}, ["person"]),
            ("escaped description fires", {PLUGIN: f'{{"name":"x","description":"{esc(TERM)}"}}'}, ["person"]),
            ("org author fires", {PLUGIN: plugin(author=ORG.upper())}, ["org"]),
            ("wrong filename fires", {".claude-plugin/other.json": plugin()}, ["person"]),
            ("nested path fires", {"docs/" + PLUGIN: plugin()}, ["person"]),
            ("partial escape rejected", {PLUGIN: f'{{"name":"x","author":{{"name":"Ola\\u0020{TERM.title()}"}}}}'}, ["person"]),
            ("repeated key shape", {PLUGIN: f'{{"name":"x","description":"a","description":"{esc(TERM)}"}}'}, ["manifest-shape"]),
            ("BOM shape", {PLUGIN: "\ufeff" + f'{{"name":"x","description":"{esc(TERM)}"}}'}, ["manifest-shape"]),
            ("trailing data shape", {PLUGIN: f'{{"name":"x","description":"{esc(TERM)}"}} {{}}'}, ["manifest-shape"]),
            ("NaN shape", {PLUGIN: '{"name":"x","author":{"name":"T"},"k":[NaN]}'}, ["manifest-shape"]),
            ("Infinity market shape", {MARKET: '{"name":"x","owner":{"name":"T"},"v":Infinity}'}, ["manifest-shape"]),
        ):
            c, o, _ = run(tree({**clean, **files}), deny2)
            chk(lbl, (c, findings(o)), (1, want))
        chk("truncated JSON reports manifest-shape", "manifest-shape" in findings(run(tree({**clean, PLUGIN: '{"author": {"name": "' + WHO}), deny2)[1]), True)

        orig = gate.manifest_subjects
        try:
            gate.manifest_subjects = lambda rel, text: None
            c, o, _ = run(tree({**clean, PLUGIN: plugin(), MARKET: market()}), deny2)
            chk("manifest exemption load-bearing", (c, sorted(findings(o))), (1, ["person", "person"]))
        finally:
            gate.manifest_subjects = orig

        chk("invalid UTF-8 does not glue email, real binary email fires",
            (run(tree({**clean, "s.png": b"\x89PNG\r\n\x1a\n\x00y\x80@R\x80.K\x80ZK\x00"}), deny)[0],
             findings(run(tree({**clean, "s.png": b"\x89PNG\r\n\x1a\n\x00ola.nordmann" + b"@" + b"corp.no\x00\xff"}), deny)[1])), (0, ["email"]))

        encoded = "AAAA" + TERM + "A" * 80
        encoded += "=" * (-len(encoded) % 4)
        png_uri = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n" + base64.b64decode(encoded)).decode("ascii")
        broken_gz = "gzip:" + base64.b64encode(b"\x1f\x8b\x08\x00" + b"\x00" * 6 + b"\x07" + b"\x00" * 8).decode("ascii")
        for lbl, files, want in (
            ("gzip carrier decoded", {"p.html": carrier(f"<p>{TERM}</p>".encode(), True)}, (1, ["person"])),
            ("nested gzip carrier decoded", {"p.html": carrier(carrier(TERM.encode(), True).encode(), True)}, (1, ["person"])),
            ("PNG entropy ignored", {"p.html": png_uri}, (0, [])),
            ("corrupt gzip carrier fails", {"p.html": '<div data-live="gzip:' + base64.b64encode(b"bad").decode() + '"></div>'}, (1, ["payload"])),
            ("corrupt base64 fails", {"p.html": '<div data-live="!broken!"></div>'}, (1, ["payload"])),
            ("bad deflate + other file", {"bad.html": f'<p data-live="{broken_gz}"></p>', "o.txt": TERM}, (1, ["payload", "person"])),
            ("unprefixed live refused", {"p.html": '<p data-live="Kari Nord"></p>'}, (1, ["payload"])),
            ("non-UTF8 payload refused", {"p.html": carrier(b"\xff" + TERM.encode(), True)}, (1, ["payload"])),
            ("text data URI scanned", {"p.html": "data:text/html;base64," + base64.b64encode(f"<p>{TERM}</p>".encode()).decode()}, (1, ["person"])),
            ("templates not decoded", {"t.html": '<script type="application/gzip;base64">{{DATA}}</script>', "b.py": 'data-live="{p}"'}, (0, [])),
        ):
            c, o, _ = run(tree(files), deny)
            chk(lbl, (c, sorted(findings(o))), want)

        prev = gate.MAX_PAYLOAD_BYTES
        gate.MAX_PAYLOAD_BYTES = 1024
        try:
            chk("decompression budget enforced", findings(run(tree({"p.html": carrier(b"x" * 100000, True)}), deny)[1]), ["payload"])
        finally:
            gate.MAX_PAYLOAD_BYTES = prev

        pdeny = base / "pdeny.txt"
        pdeny.write_text(f"person\t{ALIAS}\n", encoding="utf-8")
        chk("public origins allowed, other handles caught",
            ([run(tree({"a.md": u}), pdeny)[0] for u in (f"https://github.com/{ALIAS}/tun", f"https://{ALIAS}.github.io/tun/")],
             [findings(run(tree({"a.md": u}), pdeny)[1]) for u in (ALIAS, f"https://github.com/{ALIAS}/other", f"https://github.com/{ALIAS}/tun-leak")]),
            ([0, 0], [["person"], ["person"], ["person"]]))
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
