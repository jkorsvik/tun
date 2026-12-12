#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for tools/tun_manifest.py and manifest-first reading in tools/build_index.py.

Proves:
  1. Single-file and folder manifest generation (`tun.manifest.v1`), deterministic ordering,
     SOURCE_DATE_EPOCH reproducibility, and atomic writes (no leftover temp files).
  2. Integrity verification: catches byte-level SHA-256 tampering (even same-size edits),
     size changes, missing files, unlisted .html artefacts, duplicate entries, corrupt
     JSON, wrong schema, path-traversal payloads (`/`, `\\`, `..`), and symlink escapes.
  3. `build_index.py` manifest-first reading: produces 100% byte-identical output to HTML
     parsing when `tun.json` is verified, genuinely skips HTML parsing for verified entries,
     and falls back cleanly to live HTML truth when a file is tampered or `tun.json` is corrupt.
  4. Four mutation controls proving each security and integrity check actually gates.

Run: python3 tests/test_tun_manifest.py
"""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import shutil
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _harness  # noqa: E402
import tun_manifest  # noqa: E402

ROOT = _harness.ROOT
PIN = _harness.PIN
HELLO = ROOT / "examples" / "01-hello-dashboard" / "salg-dashboard.html"
INDEX_EX = ROOT / "examples" / "34-folder-index"
INDEX_FILES = ("saker-dashboard.html", "saker-register.html", "saker-sammenligning.html")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def copy_index_examples(folder: pathlib.Path) -> None:
    for name in INDEX_FILES:
        shutil.copy2(INDEX_EX / name, folder / name)


def main() -> int:
    s = _harness.Suite()

    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)

        # ------------------------------------------------------------------
        # 1. Single-file inspection & deterministic manifest build
        # ------------------------------------------------------------------
        print("single-file inspection and deterministic build")
        info = tun_manifest.inspect_file(HELLO)
        raw_hello = HELLO.read_bytes()
        s.eq("inspect_file detects dashboard kind", info["kind"], "dashboard")
        s.eq("inspect_file records has_provenance=True", info["has_provenance"], True)
        s.eq("inspect_file records filename", info["file"], HELLO.name)
        s.eq("inspect_file extracts title", info["title"], "Salg per region og produkt 2026")
        s.chk("salgsdata.csv" in info["source"], "inspect_file extracts source", info["source"])
        s.chk(bool(info["extracted"]), "inspect_file extracts extracted timestamp", info["extracted"])
        s.chk(bool(info["built"]), "inspect_file extracts built timestamp", info["built"])
        s.eq("inspect_file extracts requested_by", info["requested_by"], "Prosjekteier")
        s.chk(bool(info["records"]), "inspect_file extracts records count", info["records"])
        s.eq("inspect_file extracts lang", info["lang"], "nb")
        s.eq("inspect_file records exact byte size", info["bytes"], len(raw_hello))
        s.eq("inspect_file computes exact sha256", info["sha256"], sha256_bytes(raw_hello))

        single_dir = tmp / "single"
        single_dir.mkdir()
        single_html = single_dir / HELLO.name
        shutil.copy2(HELLO, single_html)

        r1 = _harness.call_builder("tun_manifest", [str(single_html)], epoch=PIN)
        s.eq("CLI single-file build exits 0", r1.returncode, 0)
        mpath = single_dir / "tun.json"
        s.eq("writes tun.json beside single file", mpath.is_file(), True)
        if os.name == "posix":
            s.eq("tun.json has Unix mode 0o644 (not 0o600)", mpath.stat().st_mode & 0o777, 0o644)
        leftover_tmps = list(single_dir.glob(".tun-manifest-*.tmp"))
        s.eq("atomic write leaves no temp files", leftover_tmps, [])
        first_bytes = mpath.read_bytes()
        parsed = json.loads(first_bytes.decode("utf-8"))
        s.eq("schema is tun.manifest.v1", parsed["schema"], "tun.manifest.v1")
        s.eq("single-file manifest records scope=single", parsed["scope"], "single")
        s.eq("generated honours SOURCE_DATE_EPOCH", parsed["generated"], "2026-10-24 10:00")
        s.eq("single-file manifest lists 1 artefact", len(parsed["artefacts"]), 1)

        r2 = _harness.call_builder("tun_manifest", [str(single_html)], epoch=PIN)
        s.eq("second single-file build exits 0", r2.returncode, 0)
        s.eq("pinned manifest build is byte-identical", mpath.read_bytes(), first_bytes)

        ok, issues = tun_manifest.verify_manifest(mpath)
        s.eq("single-file manifest verifies cleanly", (ok, issues), (True, []))

        # Single-file build inside a multi-file folder verifies cleanly because scope == "single".
        multi_single_dir = tmp / "multi-single"
        multi_single_dir.mkdir()
        shutil.copy2(INDEX_EX / "saker-dashboard.html", multi_single_dir / "a.html")
        shutil.copy2(INDEX_EX / "saker-register.html", multi_single_dir / "b.html")
        ms_manifest = tun_manifest.build_manifest(multi_single_dir / "a.html")
        s.eq("single-file manifest in multi-file folder sets scope=single", ms_manifest["scope"], "single")
        s.eq(
            "single-file manifest in multi-file folder verifies cleanly without unlisted-file error",
            tun_manifest.verify_manifest(multi_single_dir / "tun.json"),
            (True, []),
        )

        # ------------------------------------------------------------------
        # 2. Folder scan, skip rules, and CLI modes
        # ------------------------------------------------------------------
        print("\nfolder scan, skip rules, and CLI flags")
        folder = tmp / "folder"
        folder.mkdir()
        copy_index_examples(folder)
        (folder / "snippet.fragment.html").write_text("<div>fragment</div>", encoding="utf-8")
        (folder / "shell.template.html").write_text("<!doctype html><html><body>{{X}}</body></html>", encoding="utf-8")
        (folder / "gammel-rapport.html").write_text(
            "<!DOCTYPE html><html lang='en'><head><title>Old Report</title></head>"
            "<body><h1>Old Report</h1></body></html>",
            encoding="utf-8",
        )
        # Generate a folder index first to prove tun_manifest skips generated index.html.
        r_idx0 = _harness.call_builder(
            "build_index",
            ["--dir", str(folder), "--title", "Oversikt", "--requested-by", "Innsikt"],
            epoch=PIN,
        )
        s.eq("initial build_index exits 0", r_idx0.returncode, 0)

        r_dir = _harness.call_builder("tun_manifest", [str(folder), "--json"], epoch=PIN)
        s.eq("CLI folder build with --json exits 0", r_dir.returncode, 0)
        cli_json = json.loads(r_dir.stdout)
        s.eq("folder manifest records scope=folder", cli_json["scope"], "folder")
        listed_names = [a["file"] for a in cli_json["artefacts"]]
        s.eq(
            "sorted deterministic listing skips fragments, templates, and generated index.html",
            listed_names,
            ["gammel-rapport.html", "saker-dashboard.html", "saker-register.html", "saker-sammenligning.html"],
        )
        kinds_by_file = {a["file"]: a["kind"] for a in cli_json["artefacts"]}
        s.eq(
            "detects expected artefact kinds",
            kinds_by_file,
            {
                "gammel-rapport.html": "unknown",
                "saker-dashboard.html": "dashboard",
                "saker-register.html": "register",
                "saker-sammenligning.html": "comparison",
            },
        )
        prov_by_file = {a["file"]: a["has_provenance"] for a in cli_json["artefacts"]}
        s.eq(
            "records has_provenance accurately per file",
            prov_by_file,
            {
                "gammel-rapport.html": False,
                "saker-dashboard.html": True,
                "saker-register.html": True,
                "saker-sammenligning.html": True,
            },
        )
        lang_by_file = {a["file"]: a["lang"] for a in cli_json["artefacts"]}
        s.eq("extracts single-quoted lang on bare file", lang_by_file["gammel-rapport.html"], "en")

        r_chk_dir = _harness.call_builder("tun_manifest", [str(folder), "--check"], epoch=PIN)
        s.eq("CLI --check on directory exits 0", r_chk_dir.returncode, 0)
        s.chk("PASS" in r_chk_dir.stdout, "CLI --check prints PASS", r_chk_dir.stdout)

        r_chk_json = _harness.call_builder(
            "tun_manifest", [str(folder / "tun.json"), "--check", "--json"], epoch=PIN
        )
        s.eq("CLI --check --json on manifest path exits 0", r_chk_json.returncode, 0)
        chk_payload = json.loads(r_chk_json.stdout)
        s.eq("CLI --check --json payload ok=True and empty issues", (chk_payload["ok"], chk_payload["issues"]), (True, []))

        same_dir_out = folder / "sidecar.json"
        r_out = _harness.call_builder("tun_manifest", [str(folder), "--out", str(same_dir_out)], epoch=PIN)
        s.eq("CLI --out to same-folder custom filename exits 0", r_out.returncode, 0)
        s.eq("same-folder custom --out file created", same_dir_out.is_file(), True)
        s.eq("same-folder custom --out verifies cleanly", tun_manifest.verify_manifest(same_dir_out), (True, []))

        cross_out = tmp / "custom" / "sidecar.json"
        r_cross = _harness.call_builder("tun_manifest", [str(folder), "--out", str(cross_out)], epoch=PIN)
        s.eq("CLI cross-directory --out is refused with exit 2", r_cross.returncode, 2)
        s.eq("cross-directory --out file is NOT created", cross_out.exists(), False)
        cross_err = ""
        try:
            tun_manifest.build_manifest(folder, out=cross_out)
        except ValueError as exc:
            cross_err = str(exc)
        s.chk("--out must be inside the scanned folder" in cross_err, "build_manifest raises ValueError on cross-dir --out", cross_err)

        cross_single_err = ""
        try:
            tun_manifest.build_manifest(single_html, out=cross_out)
        except ValueError as exc:
            cross_single_err = str(exc)
        s.chk("--out must be inside the scanned folder" in cross_single_err, "single-file build_manifest refuses cross-dir --out", cross_single_err)

        r_missing = _harness.call_builder("tun_manifest", [str(tmp / "does-not-exist")], epoch=PIN)
        s.eq("CLI missing target exits 2", r_missing.returncode, 2)

        # ------------------------------------------------------------------
        # 3. Integrity & security checks (tamper, missing, unlisted, traversal, symlink)
        # ------------------------------------------------------------------
        print("\nintegrity and security enforcement")
        sec_dir = tmp / "security"
        sec_dir.mkdir()
        copy_index_examples(sec_dir)
        tun_manifest.build_manifest(sec_dir)
        sec_manifest = sec_dir / "tun.json"

        # 3a. Same-length 1-byte tampering (catches sha256 even when byte count is unchanged!)
        dash_path = sec_dir / "saker-dashboard.html"
        orig_dash = dash_path.read_bytes()
        idx_pos = orig_dash.index(b"Innsikt")
        tampered_same_len = orig_dash[:idx_pos] + b"Xnsikt!" + orig_dash[idx_pos + 7:]
        s.eq("same-length tamper preserves byte count", len(tampered_same_len), len(orig_dash))
        dash_path.write_bytes(tampered_same_len)

        ok, issues = tun_manifest.verify_manifest(sec_manifest)
        s.eq("same-length tampering fails verify_manifest", ok, False)
        s.chk(any("sha256 mismatch" in m for m in issues), "flags sha256 mismatch", str(issues))

        verified_after_tamper = tun_manifest.load_verified_entries(sec_dir)
        s.eq("load_verified_entries drops tampered file", "saker-dashboard.html" in verified_after_tamper, False)
        s.eq("load_verified_entries keeps untouched files", sorted(verified_after_tamper), ["saker-register.html", "saker-sammenligning.html"])
        dash_path.write_bytes(orig_dash)

        # 3b. Missing file
        reg_path = sec_dir / "saker-register.html"
        orig_reg = reg_path.read_bytes()
        reg_path.unlink()
        ok, issues = tun_manifest.verify_manifest(sec_manifest)
        s.eq("missing listed file fails verify_manifest", ok, False)
        s.chk(any("missing file" in m for m in issues), "flags missing file", str(issues))
        reg_path.write_bytes(orig_reg)

        # 3c. Unlisted .html artefact dropped into folder
        unlisted = sec_dir / "surprise.html"
        unlisted.write_text("<!doctype html><html><body>surprise</body></html>", encoding="utf-8")
        ok, issues = tun_manifest.verify_manifest(sec_manifest)
        s.eq("unlisted .html fails verify_manifest", ok, False)
        s.chk(any("unlisted artefact" in m and "surprise.html" in m for m in issues), "names unlisted artefact", str(issues))
        unlisted.unlink()

        # 3d. Path traversal refusal (/, \, .., nested subpath, drive letter)
        outside = tmp / "outside.html"
        outside.write_text("<!doctype html><html><body>secret</body></html>", encoding="utf-8")
        out_raw = outside.read_bytes()
        for bad_name in ("../outside.html", "/etc/passwd", "..\\outside.html", "sub/nested.html", "..", "C:evil.html"):
            bad_manifest = {
                "schema": tun_manifest.SCHEMA,
                "generated": "2026-10-24 10:00",
                "artefacts": [
                    {
                        "file": bad_name,
                        "kind": "generic",
                        "title": "Bad",
                        "source": "x",
                        "extracted": "",
                        "built": "",
                        "requested_by": "",
                        "records": "",
                        "lang": "nb",
                        "bytes": len(out_raw),
                        "sha256": sha256_bytes(out_raw),
                    }
                ],
            }
            sec_manifest.write_text(json.dumps(bad_manifest), encoding="utf-8")
            ok, issues = tun_manifest.verify_manifest(sec_manifest)
            s.eq(f"verify_manifest refuses traversal {bad_name!r}", ok, False)
            s.chk(any("unsafe file path" in m for m in issues), f"names unsafe path for {bad_name!r}", str(issues))
            s.eq(f"load_verified_entries refuses traversal {bad_name!r}", tun_manifest.load_verified_entries(sec_dir), {})

        # 3e. Symlink escape refusal (when OS permits symlinks)
        sym_link = sec_dir / "escape.html"
        symlink_created = False
        try:
            os.symlink(outside, sym_link)
            symlink_created = True
        except (OSError, NotImplementedError):
            symlink_created = False
        if symlink_created:
            sym_manifest = {
                "schema": tun_manifest.SCHEMA,
                "generated": "2026-10-24 10:00",
                "artefacts": [
                    {
                        "file": "escape.html",
                        "kind": "generic",
                        "title": "Escape",
                        "source": "x",
                        "extracted": "",
                        "built": "",
                        "requested_by": "",
                        "records": "",
                        "lang": "nb",
                        "bytes": len(out_raw),
                        "sha256": sha256_bytes(out_raw),
                    }
                ],
            }
            sec_manifest.write_text(json.dumps(sym_manifest), encoding="utf-8")
            ok, issues = tun_manifest.verify_manifest(sec_manifest)
            s.eq("verify_manifest refuses symlink escaping folder", ok, False)
            s.chk(any("escapes" in m for m in issues), "names symlink escape", str(issues))
            s.eq("load_verified_entries ignores symlink escaping folder", tun_manifest.load_verified_entries(sec_dir), {})
            sym_link.unlink()

        # 3f. Wrong schema, corrupt JSON, duplicate entries
        sec_manifest.write_text("{not-json", encoding="utf-8")
        ok, issues = tun_manifest.verify_manifest(sec_manifest)
        s.eq("corrupt JSON fails verify_manifest", ok, False)
        s.eq("corrupt JSON yields empty verified entries", tun_manifest.load_verified_entries(sec_dir), {})

        sec_manifest.write_text(json.dumps({"schema": "tun.manifest.v99", "artefacts": []}), encoding="utf-8")
        ok, issues = tun_manifest.verify_manifest(sec_manifest)
        s.eq("wrong schema fails verify_manifest", ok, False)
        s.chk(any("unsupported schema" in m for m in issues), "names unsupported schema", str(issues))
        s.eq("wrong schema yields empty verified entries", tun_manifest.load_verified_entries(sec_dir), {})

        # Duplicate entry check
        tun_manifest.build_manifest(sec_dir)
        dup_data = json.loads(sec_manifest.read_text(encoding="utf-8"))
        dup_data["artefacts"].append(dict(dup_data["artefacts"][0]))
        sec_manifest.write_text(json.dumps(dup_data), encoding="utf-8")
        ok, issues = tun_manifest.verify_manifest(sec_manifest)
        s.eq("duplicate entry fails verify_manifest", ok, False)
        s.chk(any("duplicate" in m for m in issues), "names duplicate entry", str(issues))

        # 3g. Recursive manifest build & verify
        rec_dir = tmp / "recursive"
        (rec_dir / "team-a").mkdir(parents=True)
        shutil.copy2(INDEX_EX / "saker-dashboard.html", rec_dir / "team-a" / "dash.html")
        rec_manifest = tun_manifest.build_manifest(rec_dir, recursive=True)
        s.eq("recursive manifest records POSIX relative path", [a["file"] for a in rec_manifest["artefacts"]], ["team-a/dash.html"])
        s.eq("verify_manifest(recursive=True) passes", tun_manifest.verify_manifest(rec_dir / "tun.json", recursive=True), (True, []))
        ok_flat, issues_flat = tun_manifest.verify_manifest(rec_dir / "tun.json", recursive=False)
        s.eq("verify_manifest(recursive=False) refuses slash path", ok_flat, False)

        # 3h. Internal-subdir symlink in non-recursive scan is skipped cleanly
        sub_sym_dir = tmp / "internal-subdir-symlink"
        (sub_sym_dir / "nested").mkdir(parents=True)
        shutil.copy2(INDEX_EX / "saker-dashboard.html", sub_sym_dir / "top.html")
        shutil.copy2(INDEX_EX / "saker-register.html", sub_sym_dir / "nested" / "inner.html")
        sub_link = sub_sym_dir / "link-inner.html"
        sub_sym_created = False
        try:
            os.symlink(sub_sym_dir / "nested" / "inner.html", sub_link)
            sub_sym_created = True
        except (OSError, NotImplementedError):
            sub_sym_created = False
        if sub_sym_created:
            sub_m = tun_manifest.build_manifest(sub_sym_dir, recursive=False)
            s.eq(
                "non-recursive build_manifest skips internal-subdir symlink",
                [a["file"] for a in sub_m["artefacts"]],
                ["top.html"],
            )
            s.eq(
                "non-recursive verify_manifest passes when internal-subdir symlink sits in folder",
                tun_manifest.verify_manifest(sub_sym_dir / "tun.json", recursive=False),
                (True, []),
            )

        # 3i. Negative bytes produces a single error (not double-reported as mismatch too)
        tun_manifest.build_manifest(sec_dir)
        neg_data = json.loads(sec_manifest.read_text(encoding="utf-8"))
        neg_target = neg_data["artefacts"][0]["file"]
        neg_data["artefacts"][0]["bytes"] = -5
        sec_manifest.write_text(json.dumps(neg_data), encoding="utf-8")
        ok_neg, issues_neg = tun_manifest.verify_manifest(sec_manifest)
        s.eq("negative bytes fails verify_manifest", ok_neg, False)
        neg_file_issues = [m for m in issues_neg if m.startswith(f"{neg_target}:")]
        s.eq("negative bytes produces exactly one issue (no double-report)", len(neg_file_issues), 1)
        s.chk("invalid 'bytes' field" in neg_file_issues[0], "names invalid bytes field", neg_file_issues[0])

        # 3j. Unreadable artefact handled cleanly (OSError -> issue, no unhandled crash)
        if os.name == "posix" and os.geteuid() != 0:
            tun_manifest.build_manifest(sec_dir)
            unreadable = sec_dir / "saker-dashboard.html"
            orig_mode = unreadable.stat().st_mode & 0o777
            try:
                os.chmod(unreadable, 0o000)
                ok_unr, issues_unr = tun_manifest.verify_manifest(sec_manifest)
                s.eq("unreadable artefact fails verify_manifest cleanly", ok_unr, False)
                s.chk(any("unreadable file" in m for m in issues_unr), "records unreadable file issue", str(issues_unr))
            finally:
                os.chmod(unreadable, orig_mode)

        # ------------------------------------------------------------------
        # 4. build_index.py manifest-first integration + stale fallback
        # ------------------------------------------------------------------
        print("\nbuild_index.py manifest-first reading and stale fallback")
        idx_dir = tmp / "idx-test"
        idx_dir.mkdir()
        copy_index_examples(idx_dir)
        (idx_dir / "gammel-rapport.html").write_text(
            "<!DOCTYPE html><html lang='nb'><head><title>Gammel rapport</title></head>"
            "<body><h1>Gammel rapport</h1></body></html>",
            encoding="utf-8",
        )
        (idx_dir / "slem.html").write_text(
            "<!DOCTYPE html><html lang='nb'><head><title>&lt;b&gt;Slem&lt;/b&gt;</title></head>"
            "<body><!-- PROVENANCE\n  Source data : noe\n  Built       : i dag\n"
            "  Requested by: ingen\n--></body></html>",
            encoding="utf-8",
        )
        (idx_dir / "tegn.html").write_text(
            "<!DOCTYPE html><html lang='nb'><head><title>Salg &amp; Margin &lt;Q4&gt; &quot;Nord&quot;</title></head>"
            "<body><!-- PROVENANCE\n"
            "  Source data : A &amp; B &lt;2026&gt; &quot;raw&quot;\n"
            "  Built       : 2026-10-24 10:00\n"
            "  Requested by: Team &amp; Ledelse &lt;NO&gt; &quot;Ekstern&quot;\n"
            "--></body></html>",
            encoding="utf-8",
        )

        # 4a. Build without tun.json (baseline HTML parsing)
        r_no_m = _harness.call_builder(
            "build_index",
            ["--dir", str(idx_dir), "--title", "Oversikt", "--requested-by", "Innsikt"],
            epoch=PIN,
        )
        s.eq("build_index without tun.json exits 0", r_no_m.returncode, 0)
        html_only_bytes = (idx_dir / "index.html").read_bytes()
        html_only_text = html_only_bytes.decode("utf-8")
        s.chk("&amp;amp;" not in html_only_text, "provenance with & is not double-escaped", "")
        s.chk(
            "A &amp; B &lt;2026&gt; &quot;raw&quot;" in html_only_text,
            "provenance entities (&, <, \") render cleanly once",
        )

        # 4b. Generate tun.json and rebuild -> must be 100% byte-identical AND skip read_card!
        tun_manifest.build_manifest(idx_dir)
        calls_to_read_card: list[str] = []

        def spy_read_card(path: pathlib.Path, t: dict):
            calls_to_read_card.append(path.name)
            raise AssertionError(f"read_card should not have been called for verified manifest entry: {path.name}")

        r_with_m = _harness.run_script_inproc(
            _harness.TOOLS / "build_index.py",
            ["--dir", str(idx_dir), "--title", "Oversikt", "--requested-by", "Innsikt"],
            extra_env={"TZ": "UTC", "SOURCE_DATE_EPOCH": PIN},
            module_overrides={"read_card": spy_read_card},
        )
        s.eq("build_index with verified tun.json succeeds without calling read_card", r_with_m.returncode, 0)
        s.eq("read_card was never invoked for verified manifest entries", calls_to_read_card, [])
        manifest_bytes = (idx_dir / "index.html").read_bytes()
        s.eq("index built from verified tun.json is byte-identical to HTML-parsed index (incl. &/\"/<)", manifest_bytes, html_only_bytes)

        # 4c. Tamper one .html so its SHA-256 disagrees with stale tun.json -> must fall back to live HTML!
        live_dash = idx_dir / "saker-dashboard.html"
        mod_text = live_dash.read_text(encoding="utf-8").replace(
            "<title>Saker per team og maned</title>",
            "<title>Oppdatert tittel direkte i HTML</title>",
            1,
        ).replace(
            "Source data : Syntetisk eksempeldata (saker.csv)",
            "Source data : Fersk HTML-kilde (oktober.csv)",
            1,
        )
        live_dash.write_text(mod_text, encoding="utf-8")

        r_stale = _harness.call_builder(
            "build_index",
            ["--dir", str(idx_dir), "--title", "Oversikt", "--requested-by", "Innsikt"],
            epoch=PIN,
        )
        s.eq("build_index with stale tun.json exits 0", r_stale.returncode, 0)
        rebuilt_html = (idx_dir / "index.html").read_text(encoding="utf-8")
        s.chk("Oppdatert tittel direkte i HTML" in rebuilt_html, "stale tun.json falls back to live HTML title")
        s.chk("Fersk HTML-kilde (oktober.csv)" in rebuilt_html, "stale tun.json falls back to live HTML source")
        s.chk("Saker per team og maned" not in rebuilt_html, "stale tun.json title is NOT trusted")

        # 4d. Corrupt tun.json falls back cleanly without failing build_index
        shutil.copy2(INDEX_EX / "saker-dashboard.html", live_dash)
        (idx_dir / "tun.json").write_text("{corrupt json", encoding="utf-8")
        r_corrupt = _harness.call_builder(
            "build_index",
            ["--dir", str(idx_dir), "--title", "Oversikt", "--requested-by", "Innsikt"],
            epoch=PIN,
        )
        s.eq("build_index survives corrupt tun.json", r_corrupt.returncode, 0)
        s.eq("corrupt tun.json fallback matches baseline bytes", (idx_dir / "index.html").read_bytes(), html_only_bytes)

        # 4e. Crafted tun.json with valid SHA-256 and non-string metadata fields is rejected
        #     by load_verified_entries, flagged by verify_manifest, and falls back in build_index.py
        tun_manifest.build_manifest(idx_dir)
        crafted_path = idx_dir / "tun.json"
        crafted = json.loads(crafted_path.read_text(encoding="utf-8"))
        for entry in crafted["artefacts"]:
            if entry["file"] == "saker-dashboard.html":
                entry["title"] = ["oops"]
                entry["source"] = {"evil": 1}
        crafted_path.write_text(json.dumps(crafted), encoding="utf-8")

        ok_craft, issues_craft = tun_manifest.verify_manifest(crafted_path)
        s.eq("verify_manifest rejects non-string metadata fields", ok_craft, False)
        s.chk(any("invalid 'title' field" in m for m in issues_craft), "flags invalid title type", str(issues_craft))
        s.chk(any("invalid 'source' field" in m for m in issues_craft), "flags invalid source type", str(issues_craft))

        verified_craft = tun_manifest.load_verified_entries(idx_dir)
        s.eq("load_verified_entries rejects entry with non-string fields despite valid sha256",
             "saker-dashboard.html" in verified_craft, False)
        r_craft = _harness.call_builder(
            "build_index",
            ["--dir", str(idx_dir), "--title", "Oversikt", "--requested-by", "Innsikt"],
            epoch=PIN,
        )
        s.eq("build_index falls back cleanly on crafted non-string metadata", r_craft.returncode, 0)
        s.eq("crafted non-string metadata fallback is byte-identical to baseline",
             (idx_dir / "index.html").read_bytes(), html_only_bytes)

        # 4f. Bare file with valid SHA-256 and has_provenance=False (even with forged metadata)
        #     or missing has_provenance is NEVER promoted to a built card
        tun_manifest.build_manifest(idx_dir)
        forged_bare = json.loads(crafted_path.read_text(encoding="utf-8"))
        for entry in forged_bare["artefacts"]:
            if entry["file"] == "gammel-rapport.html":
                entry["has_provenance"] = False
                entry["source"] = "forged.csv"
                entry["built"] = "2026-10-24 10:00"
                entry["requested_by"] = "Forged"
        crafted_path.write_text(json.dumps(forged_bare), encoding="utf-8")
        r_forged_false = _harness.call_builder(
            "build_index",
            ["--dir", str(idx_dir), "--title", "Oversikt", "--requested-by", "Innsikt"],
            epoch=PIN,
        )
        s.eq("build_index with bare has_provenance=False + forged metadata exits 0", r_forged_false.returncode, 0)
        forged_false_html = (idx_dir / "index.html").read_text(encoding="utf-8")
        s.chk("forged.csv" not in forged_false_html, "bare file with has_provenance=False is NOT promoted to built card")
        s.eq("bare file stays in bare section (byte-identical to baseline)",
             (idx_dir / "index.html").read_bytes(), html_only_bytes)

        # Also test omitted has_provenance on a bare file (incomplete/legacy entry -> falls back to read_card)
        for entry in forged_bare["artefacts"]:
            if entry["file"] == "gammel-rapport.html":
                entry.pop("has_provenance", None)
        crafted_path.write_text(json.dumps(forged_bare), encoding="utf-8")
        r_forged_missing = _harness.call_builder(
            "build_index",
            ["--dir", str(idx_dir), "--title", "Oversikt", "--requested-by", "Innsikt"],
            epoch=PIN,
        )
        s.eq("build_index with bare omitted has_provenance exits 0", r_forged_missing.returncode, 0)
        s.eq("omitted has_provenance falls back to read_card and never promotes bare file",
             (idx_dir / "index.html").read_bytes(), html_only_bytes)

        # 4g. Direct defensive unit check on build_index.card_from_manifest
        import build_index as build_index_mod  # noqa: E402
        import i18n as i18n_mod  # noqa: E402
        t_nb = i18n_mod.load("index", "nb")
        bad_direct = {
            "file": "saker-dashboard.html",
            "kind": "dashboard",
            "has_provenance": True,
            "title": ["oops"],
            "source": {"evil": 1},
            "built": "2026-10-24",
            "requested_by": "X",
            "bytes": True,
        }
        fb_card = build_index_mod.card_from_manifest(bad_direct, idx_dir / "saker-dashboard.html", t_nb)
        s.eq("card_from_manifest defends against non-string/bool fields by falling back to read_card",
             fb_card["title"] if fb_card else None, "Saker per team og maned")

        # ------------------------------------------------------------------
        # 5. Mutation controls (prove our tests fail if any gate is deleted)
        # ------------------------------------------------------------------
        print("\nmutation controls")
        mut_dir = tmp / "mutations"
        mut_dir.mkdir()
        copy_index_examples(mut_dir)
        tun_manifest.build_manifest(mut_dir)

        # Mutation 1: disable SHA-256 mismatch check in verify_manifest
        m_dash = mut_dir / "saker-dashboard.html"
        m_orig = m_dash.read_bytes()
        p0 = m_orig.index(b"Innsikt")
        m_dash.write_bytes(m_orig[:p0] + b"Ynsikt!" + m_orig[p0 + 7:])
        real_tamper = _harness.call_builder("tun_manifest", [str(mut_dir), "--check"], epoch=PIN)
        mut1 = _harness.call_mutated(
            "tun_manifest",
            [("if actual_sha != expected_sha.lower():", "if False:")],
            [str(mut_dir), "--check"],
            epoch=PIN,
        )
        s.eq("mutation 1 control: unmutated verifier rejects same-size tamper", real_tamper.returncode, 1)
        s.eq("mutation 1: deleting sha256 check lets same-size tamper pass", mut1.returncode, 0)
        m_dash.write_bytes(m_orig)

        # Mutation 2: disable unlisted-artefact scan in verify_manifest
        extra_file = mut_dir / "stray.html"
        extra_file.write_text("<!doctype html><html><body>stray</body></html>", encoding="utf-8")
        real_unlisted = _harness.call_builder("tun_manifest", [str(mut_dir), "--check"], epoch=PIN)
        mut2 = _harness.call_mutated(
            "tun_manifest",
            [("if rel not in listed_files:", "if False:")],
            [str(mut_dir), "--check"],
            epoch=PIN,
        )
        s.eq("mutation 2 control: unmutated verifier rejects unlisted file", real_unlisted.returncode, 1)
        s.eq("mutation 2: deleting unlisted scan lets stray file pass", mut2.returncode, 0)
        extra_file.unlink()

        # Mutation 3: disable path-traversal refusal in _is_safe_relpath
        trav_dir = tmp / "mut-trav"
        trav_dir.mkdir()
        trav_manifest = trav_dir / "tun.json"
        trav_manifest.write_text(
            json.dumps({
                "schema": tun_manifest.SCHEMA,
                "generated": "2026-10-24 10:00",
                "artefacts": [{
                    "file": "../outside.html",
                    "kind": "generic",
                    "title": "X",
                    "source": "",
                    "extracted": "",
                    "built": "",
                    "requested_by": "",
                    "records": "",
                    "lang": "nb",
                    "bytes": len(out_raw),
                    "sha256": sha256_bytes(out_raw),
                }],
            }),
            encoding="utf-8",
        )
        real_trav = _harness.call_builder("tun_manifest", [str(trav_manifest), "--check"], epoch=PIN)
        mut3 = _harness.call_mutated(
            "tun_manifest",
            [("if not _is_safe_relpath(fname, allow_subdirs=recursive):", "if False:")],
            [str(trav_manifest), "--check"],
            epoch=PIN,
        )
        s.eq("mutation 3 control: unmutated verifier refuses ../outside.html as unsafe path",
             real_trav.returncode == 1 and "unsafe file path" in real_trav.stdout, True)
        s.eq("mutation 3: deleting _is_safe_relpath check removes unsafe-path rejection",
             "unsafe file path" in mut3.stdout, False)

        # Mutation 4: disable SHA-256 verification in load_verified_entries
        # With same-size tampered file, unmutated load_verified_entries rejects it; mutated accepts it.
        m_dash.write_bytes(m_orig[:p0] + b"Znsikt!" + m_orig[p0 + 7:])
        src_text = (_harness.TOOLS / "tun_manifest.py").read_text(encoding="utf-8")
        anchor = "if actual_bytes == expected_bytes and actual_sha == expected_sha.lower():"
        s.chk(anchor in src_text, "mutation 4 anchor present in tun_manifest.py")
        mut_src = src_text.replace(anchor, "if actual_bytes == expected_bytes:", 1)
        ns: dict = {"__file__": str(_harness.TOOLS / "tun_manifest.py")}
        exec(compile(mut_src, str(_harness.TOOLS / "tun_manifest.py"), "exec"), ns)
        s.eq("mutation 4 control: unmutated load_verified_entries rejects same-size tamper",
             "saker-dashboard.html" in tun_manifest.load_verified_entries(mut_dir), False)
        s.eq("mutation 4: deleting sha256 check in load_verified_entries trusts tampered file",
             "saker-dashboard.html" in ns["load_verified_entries"](mut_dir), True)

    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
