#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""End-to-end tests for tools/build_microapp.py (scaffold, SQLite CRUD, CSV export, auth, Bun check)."""
from __future__ import annotations

import csv
import io
import json
import os
import pathlib
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
BUILDER = ROOT / "tools" / "build_microapp.py"


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def wait_for_health(base_url: str, proc: subprocess.Popen, timeout: float = 8.0) -> None:
    deadline = time.monotonic() + timeout
    last_err: Exception | None = None
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            out, err = proc.communicate(timeout=2)
            raise RuntimeError(f"server exited early (code={proc.returncode}): {out}\n{err}")
        try:
            with urllib.request.urlopen(f"{base_url}/api/health", timeout=1.0) as resp:
                if resp.status == 200:
                    return
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            time.sleep(0.05)
    raise RuntimeError(f"server did not become healthy within {timeout}s: {last_err}")


def http_request(
    url: str,
    *,
    method: str = "GET",
    payload: dict | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, bytes, dict[str, str]]:
    req_headers = dict(headers or {})
    data: bytes | None = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            return resp.status, resp.read(), dict(resp.headers.items())
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), dict(exc.headers.items())


def stop_process(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


class MicroAppTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.app_dir = pathlib.Path(self.tmp.name) / "issue-tracker"

    def _scaffold(self, extra_args: list[str] | None = None, out_dir: pathlib.Path | None = None) -> pathlib.Path:
        target = out_dir or self.app_dir
        cmd = [
            sys.executable,
            str(BUILDER),
            "--title", "Prosjektlogg 2026",
            "--fields", "Title,Owner,Status,Notes",
            "--requested-by", "Prosjekteier",
            "--out", str(target),
            *(extra_args or []),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        self.assertEqual(res.returncode, 0, f"builder failed:\n{res.stdout}\n{res.stderr}")
        return target

    def _start_python_server(self, app_dir: pathlib.Path, env_extra: dict[str, str] | None = None) -> tuple[subprocess.Popen, str]:
        port = find_free_port()
        env = os.environ.copy()
        env["PORT"] = str(port)
        env["HOST"] = "127.0.0.1"
        env.pop("TUN_API_KEY", None)
        if env_extra:
            env.update(env_extra)
        proc = subprocess.Popen(
            [sys.executable, str(app_dir / "server.py")],
            cwd=str(app_dir),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.addCleanup(stop_process, proc)
        base_url = f"http://127.0.0.1:{port}"
        wait_for_health(base_url, proc)
        return proc, base_url

    def test_scaffold_files_provenance_and_offline_html(self) -> None:
        app_dir = self._scaffold()
        for name in ("server.ts", "server.py", "index.html", "README.md"):
            self.assertTrue((app_dir / name).is_file(), f"missing {name}")

        html_text = (app_dir / "index.html").read_text(encoding="utf-8")
        # No leftover template placeholders
        self.assertIsNone(re.search(r"\{\{[A-Z0-9_:]+\}\}", html_text), "leftover {{...}} placeholder in index.html")
        # Provenance & Origin Notice
        self.assertIn("PROVENANCE", html_text)
        self.assertIn("Made by     : tools/build_microapp.py", html_text)
        self.assertIn("Requested by: Prosjekteier", html_text)
        self.assertIn("Made with   : Tún - tun.community", html_text)
        # Zero external asset URLs (only optional https://tun.community credit link)
        urls = re.findall(r"https?://[^\s\"'<>]+", html_text)
        self.assertTrue(all(u == "https://tun.community" for u in urls), f"unexpected external URLs: {urls}")

        # --no-tun-hint removes the visible link while keeping the Origin Notice
        no_hint_dir = pathlib.Path(self.tmp.name) / "no-hint"
        self._scaffold(["--no-tun-hint", "--favicon", "none", "--lang", "en"], out_dir=no_hint_dir)
        no_hint_html = (no_hint_dir / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("https://tun.community", no_hint_html)
        self.assertIn("Made with   : Tún - tun.community", no_hint_html)
        self.assertIn('lang="en"', no_hint_html)
        self.assertEqual(re.findall(r"https?://[^\s\"'<>]+", no_hint_html), [])

    def test_python_server_crud_csv_export_and_persistence(self) -> None:
        app_dir = self._scaffold()
        proc, base = self._start_python_server(app_dir)

        # GET / returns 200 + title
        code, body, _ = http_request(f"{base}/")
        self.assertEqual(code, 200)
        self.assertIn("Prosjektlogg 2026", body.decode("utf-8"))

        # GET /api/health returns {"ok": true}
        code, body, _ = http_request(f"{base}/api/health")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body), {"ok": True})

        # POST /api/items creates 2 items -> X-Forwarded-User is ignored by default
        code1, body1, resp_h = http_request(
            f"{base}/api/items",
            method="POST",
            payload={"Title": "Klargjør data", "Owner": "Analytiker", "Status": "Pågår", "Notes": "CSV, med komma"},
            headers={"X-Forwarded-User": "spoofed@example.com"},
        )
        self.assertEqual(code1, 201)
        self.assertEqual(resp_h.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(resp_h.get("X-Frame-Options"), "DENY")
        self.assertIn("default-src 'self'", resp_h.get("Content-Security-Policy", ""))
        item1 = json.loads(body1)
        self.assertIsInstance(item1["id"], int)
        self.assertEqual(item1["created_by"], "")

        # Formula-injection payload in a field must be neutralised in /api/export.csv
        code2, body2, _ = http_request(
            f"{base}/api/items",
            method="POST",
            payload={"Title": "=CMD|'/C calc'!A0", "Owner": "+Prosjekteier", "Status": "Ny", "Notes": "Klar til sjekk"},
        )
        self.assertEqual(code2, 201)
        item2 = json.loads(body2)
        self.assertNotEqual(item1["id"], item2["id"])

        # GET /api/items returns both items
        code, body, _ = http_request(f"{base}/api/items")
        self.assertEqual(code, 200)
        items = json.loads(body)
        self.assertEqual(len(items), 2)

        # GET /api/export.csv returns valid CSV with headers + 2 rows and formula neutralisation
        code, body, headers = http_request(f"{base}/api/export.csv")
        self.assertEqual(code, 200)
        self.assertIn("text/csv", headers.get("Content-Type", ""))
        rows = list(csv.reader(io.StringIO(body.decode("utf-8"))))
        self.assertEqual(rows[0], ["id", "Title", "Owner", "Status", "Notes", "created_by", "created_at"])
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[1][1], "Klargjør data")
        self.assertEqual(rows[1][4], "CSV, med komma")
        self.assertEqual(rows[2][1], "'=CMD|'/C calc'!A0")
        self.assertEqual(rows[2][2], "'+Prosjekteier")

        # DELETE /api/items/<id> deletes 1 item -> GET /api/items returns 1 item
        code, body, _ = http_request(f"{base}/api/items/{item1['id']}", method="DELETE")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body), {"deleted": True, "id": item1["id"]})

        code, body, _ = http_request(f"{base}/api/items")
        self.assertEqual(code, 200)
        remaining = json.loads(body)
        self.assertEqual(len(remaining), 1)
        self.assertEqual(remaining[0]["id"], item2["id"])

        # Restart server.py and confirm the remaining item persisted in data.db
        stop_process(proc)
        self.assertTrue((app_dir / "data.db").is_file())
        _proc2, base2 = self._start_python_server(app_dir)
        code, body, _ = http_request(f"{base2}/api/items")
        self.assertEqual(code, 200)
        persisted = json.loads(body)
        self.assertEqual(len(persisted), 1)
        self.assertEqual(persisted[0]["id"], item2["id"])
        self.assertEqual(persisted[0]["fields"]["Title"], "=CMD|'/C calc'!A0")

    def test_tun_api_key_enforcement_reads_and_writes(self) -> None:
        app_dir = self._scaffold()
        _proc, base = self._start_python_server(app_dir, env_extra={"TUN_API_KEY": "super-secret-token"})
        auth = {"Authorization": "Bearer super-secret-token"}

        # GET / and /api/health stay public
        self.assertEqual(http_request(f"{base}/")[0], 200)
        self.assertEqual(http_request(f"{base}/api/health")[0], 200)

        # GET /api/items and /api/export.csv MUST reject unauthenticated requests (401)
        self.assertEqual(http_request(f"{base}/api/items")[0], 401)
        self.assertEqual(http_request(f"{base}/api/export.csv")[0], 401)
        self.assertEqual(http_request(f"{base}/api/items", headers={"Authorization": "Bearer wrong"})[0], 401)

        # POST without header returns 401
        code, _, _ = http_request(
            f"{base}/api/items",
            method="POST",
            payload={"Title": "Uten nøkkel", "Owner": "Test", "Status": "Ny", "Notes": ""},
        )
        self.assertEqual(code, 401)

        # POST, GET, export and DELETE succeed with valid Bearer token
        code, body, _ = http_request(
            f"{base}/api/items",
            method="POST",
            payload={"Title": "Med nøkkel", "Owner": "Test", "Status": "Godkjent", "Notes": ""},
            headers=auth,
        )
        self.assertEqual(code, 201)
        created = json.loads(body)

        self.assertEqual(http_request(f"{base}/api/items", headers=auth)[0], 200)
        self.assertEqual(http_request(f"{base}/api/export.csv", headers=auth)[0], 200)

        # DELETE without header returns 401; with valid token returns 200
        self.assertEqual(http_request(f"{base}/api/items/{created['id']}", method="DELETE")[0], 401)
        self.assertEqual(http_request(f"{base}/api/items/{created['id']}", method="DELETE", headers=auth)[0], 200)

    def test_security_controls_csrf_ctype_size_and_proxy_trust(self) -> None:
        app_dir = self._scaffold()
        _proc, base = self._start_python_server(app_dir, env_extra={"TUN_TRUST_PROXY": "1"})

        # 415 on non-JSON Content-Type
        req = urllib.request.Request(
            f"{base}/api/items",
            data=b'{"Title":"x"}',
            headers={"Content-Type": "text/plain"},
            method="POST",
        )
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=5.0)
        self.assertEqual(ctx.exception.code, 415)

        # 403 on cross-origin Origin or Sec-Fetch-Site: cross-site
        code, _, _ = http_request(
            f"{base}/api/items",
            method="POST",
            payload={"Title": "CSRF"},
            headers={"Origin": "http://evil.example"},
        )
        self.assertEqual(code, 403)
        code, _, _ = http_request(
            f"{base}/api/items",
            method="POST",
            payload={"Title": "CSRF2"},
            headers={"Sec-Fetch-Site": "cross-site"},
        )
        self.assertEqual(code, 403)

        # 413 on oversized Content-Length (> 1 MB)
        import http.client
        parsed = urllib.parse.urlsplit(base)
        conn = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=5.0)
        conn.putrequest("POST", "/api/items")
        conn.putheader("Content-Type", "application/json")
        conn.putheader("Content-Length", str(1_100_000))
        conn.endheaders()
        resp_big = conn.getresponse()
        self.assertEqual(resp_big.status, 413)
        conn.close()

        # TUN_TRUST_PROXY=1 honours X-Forwarded-User
        code, body, _ = http_request(
            f"{base}/api/items",
            method="POST",
            payload={"Title": "Proxy user"},
            headers={"X-Forwarded-User": "ola@example.com"},
        )
        self.assertEqual(code, 201)
        self.assertEqual(json.loads(body)["created_by"], "ola@example.com")

        # Static parity checks on server.ts so Bun matches Python security controls
        ts_text = (app_dir / "server.ts").read_text(encoding="utf-8")
        for token in ("TUN_TRUST_PROXY", "isSameOriginWrite", "MAX_BODY_BYTES",
                      "PRAGMA journal_mode=WAL", "Content-Security-Policy",
                      "X-Content-Type-Options", "application/json"):
            self.assertIn(token, ts_text, f"server.ts missing {token}")

    def test_bun_server_syntax_if_installed(self) -> None:
        bun_bin = shutil.which("bun")
        if not bun_bin:
            self.skipTest("bun not on PATH")
        app_dir = self._scaffold()
        ver = subprocess.run([bun_bin, "--version"], capture_output=True, text=True, check=False)
        self.assertEqual(ver.returncode, 0, ver.stderr)
        build_out = pathlib.Path(self.tmp.name) / "bun-check"
        chk = subprocess.run(
            [bun_bin, "build", "--target=bun", "--outdir", str(build_out), str(app_dir / "server.ts")],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(chk.returncode, 0, f"bun syntax/build check failed:\n{chk.stdout}\n{chk.stderr}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
