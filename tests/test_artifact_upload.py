#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for tools/artifact_upload.py against a local 127.0.0.1 HTTP server."""
from __future__ import annotations

import base64
import hashlib
import http.server
import json
import pathlib
import subprocess
import sys
import tempfile
import threading
import types

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import ROOT, Suite  # noqa: E402

TOOL = ROOT / "tools" / "artifact_upload.py"
SECRET = "authToken=SECRET-DO-NOT-PRINT-7f3a"


def make_server(st: types.SimpleNamespace) -> http.server.ThreadingHTTPServer:
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_PUT(self):
            st.puts += 1
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            if st.refuse:
                self.send_response(403); self.end_headers(); return
            st.body, st.ctype = body, self.headers.get("Content-Type", "")
            self.send_response(201); self.end_headers()

        def do_GET(self):
            body = (bytes([st.body[0] ^ 1]) + st.body[1:]) if st.corrupt and st.body else st.body
            self.send_response(200)
            self.send_header("Content-Type", st.ctype or "application/octet-stream")
            if st.disposition:
                self.send_header("Content-Disposition", st.disposition)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers(); self.wfile.write(body)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def main() -> int:
    s = Suite()
    with tempfile.TemporaryDirectory(prefix="tun-upload-test-") as td:
        tmp = pathlib.Path(td)
        art = tmp / "artefact.html"
        art.write_bytes("<!doctype html><p>Tún æøå 1 500,50</p>\n".encode("utf-8"))
        data = art.read_bytes()
        want = base64.b64encode(hashlib.sha256(data).digest()).decode()
        st = types.SimpleNamespace(body=b"", ctype="", puts=0, refuse=False, corrupt=False, disposition="")
        srv = make_server(st)
        url = f"http://127.0.0.1:{srv.server_address[1]}/upload/x?{SECRET}"
        outputs: list[str] = []

        def run(tool: pathlib.Path, *args: str, stdin: str | None = None, record: bool = True):
            r = subprocess.run([sys.executable, str(tool), *args], input=stdin, capture_output=True, text=True, timeout=60)
            if record:
                outputs.extend((r.stdout, r.stderr))
            return r

        # A. prepare
        r = run(TOOL, "prepare", str(art))
        got = json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip().startswith("{") else {}
        s.chk(r.returncode == 0 and bool(got), "prepare prints JSON and exits 0", r.stderr)
        s.chk(got.get("length") == len(data) and len(data) != len(data.decode()), "length is byte count, not char count", str(got))
        s.chk(got.get("checksum") == want, "checksum is base64 SHA-256 of bytes", str(got))
        s.chk(got.get("contentType") == "text/html", "content type from .html", str(got))
        for label, fname, content in (("unknown suffix refused", "x.unknownext", b"x"), ("empty file refused", "e.html", b"")):
            p = tmp / fname; p.write_bytes(content)
            s.chk(run(TOOL, "prepare", str(p)).returncode == 2, label)

        # B. put
        r = run(TOOL, "put", str(art), "--checksum", want, stdin=url)
        s.chk(r.returncode == 0, "upload exits 0", r.stderr)
        s.chk(st.body == data, "server received exact bytes")
        s.chk(st.ctype == "text/html", "server received content type", st.ctype)
        before = st.puts
        art2 = tmp / "changed.html"; art2.write_bytes(data + b"<!-- edited -->")
        r = run(TOOL, "put", str(art2), "--checksum", want, stdin=url)
        s.chk(r.returncode == 1, "changed file after prepare exits 1", r.stderr)
        s.chk(st.puts == before, "changed file is never sent", f"puts {before} -> {st.puts}")
        st.refuse = True
        s.chk(run(TOOL, "put", str(art), "--checksum", want, stdin=url).returncode == 1, "refused upload (403) exits 1")
        st.refuse = False
        for label, args, sin in (
            ("URL not accepted as argument", ("put", str(art), "--checksum", want, url), None),
            ("URL in place of subcommand refused", (url,), None),
            ("URL in place of FILE refused", ("put", url, "--checksum", want), url),
            ("non-https remote URL refused", ("put", str(art), "--checksum", want), "http://example.com/u?x=1"),
        ):
            s.chk(run(TOOL, *args, stdin=sin).returncode == 2, label)

        # C. check
        st.body, st.ctype, st.disposition = data, "text/html", ""
        r = run(TOOL, "check", str(art), stdin=url)
        s.chk(r.returncode == 0, "identical stored copy exits 0", r.stderr)
        s.chk("text/html" in r.stdout, "reports content type", r.stdout)
        s.chk("(none)" in r.stdout, "reports missing Content-Disposition as (none)", r.stdout)
        st.disposition = "attachment"
        s.chk("attachment" in run(TOOL, "check", str(art), stdin=url).stdout, "reports Content-Disposition: attachment")
        st.corrupt = True
        s.chk(run(TOOL, "check", str(art), stdin=url).returncode == 1, "one flipped byte exits 1")
        st.corrupt = False

        # D. secrecy
        leaked = [o for o in outputs if "SECRET-DO-NOT-PRINT" in o or "/upload/x" in o]
        s.chk(not leaked and len(outputs) >= 20, f"no output carries URL path or token ({len(outputs)} streams)",
              leaked[0][:120] if leaked else "")

        # E. mutation control
        src = TOOL.read_text(encoding="utf-8")
        guard = "    if (actual := b64_sha256(data)) != a.checksum:\n"
        s.chk(src.count(guard) == 1, "checksum guard is where control expects it")
        mutant = tmp / "artifact_upload_mutant.py"
        mutant.write_text(src.replace(guard, "    if False:\n"), encoding="utf-8")
        before = st.puts
        r = run(mutant, "put", str(art2), "--checksum", want, stdin=url, record=False)
        s.chk(st.puts == before + 1 and r.returncode == 0, "without guard, changed file IS sent", f"rc {r.returncode}")
        srv.shutdown()
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
