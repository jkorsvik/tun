#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Functional-app tests: real loopback HTTP, SQLite persistence and static export."""
from __future__ import annotations

import contextlib, http.client, io, json, os, pathlib, re, subprocess, sys, tempfile, threading, unittest
from html.parser import HTMLParser
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "56-functional-app"
sys.path.insert(0, str(EXAMPLE))
import app as functional_app  # noqa: E402


class SnapshotParser(HTMLParser):
    FIELDS = {"field-action": "action", "field-owner": "owner", "field-due": "due_date",
              "field-created": "created_at", "field-completed": "completed_at"}
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows, self.cur, self.cap, self.controls = [], None, None, {"script": 0, "form": 0, "button": 0}
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in self.controls: self.controls[tag] += 1
        if tag == "article" and "snapshot-decision" in a.get("class", "").split():
            self.cur = {"id": int(a["data-decision-id"]), "status": a["data-status"]}
        elif self.cur is not None and tag == "h2": self.cap = "decision"
        elif self.cur is not None and tag == "dd":
            self.cap = next((self.FIELDS[c] for c in a.get("class", "").split() if c in self.FIELDS), None)
    def handle_data(self, data):
        if self.cur is not None and self.cap: self.cur[self.cap] = self.cur.get(self.cap, "") + data
    def handle_endtag(self, tag):
        if tag in ("h2", "dd"): self.cap = None
        elif tag == "article" and self.cur is not None: self.rows.append(self.cur); self.cur = None


class ResourceParser(HTMLParser):
    def __init__(self): super().__init__(); self.urls, self.links, self.csp = [], [], ""
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "a": self.links.append(a.get("href", "")); return
        for k in ("src", "href", "poster", "data"):
            if a.get(k): self.urls.append(a[k])
        if tag == "meta" and a.get("http-equiv", "").lower() == "content-security-policy":
            self.csp = a.get("content", "")


class LocalClient:
    def __init__(self, srv): self.host, self.port = srv.server_address[:2]
    def request(self, method: str, path: str, payload=None, *, raw: bytes | None = None,
                content_type: str = "application/json", host: str | None = None):
        body = raw if raw is not None else (json.dumps(payload).encode("utf-8") if payload is not None else None)
        hdrs = ({"Content-Type": content_type} if body is not None else {}) | ({"Host": host} if host else {})
        conn = http.client.HTTPConnection(self.host, self.port, timeout=5)
        conn.request(method, path, body=body, headers=hdrs)
        resp = conn.getresponse()
        data, rh, status = resp.read(), dict(resp.getheaders()), resp.status
        conn.close()
        return status, rh, (json.loads(data) if rh.get("Content-Type", "").startswith("application/json") else data)


@contextlib.contextmanager
def running_server(store):
    srv = functional_app.make_server(store, port=0, quiet=True)
    t = threading.Thread(target=lambda: srv.serve_forever(poll_interval=0.005), daemon=True); t.start()
    try: yield LocalClient(srv)
    finally: srv.shutdown(); srv.server_close(); t.join(timeout=5)


def valid_payload(**kw):
    return {"decision": "Use the shared decision log", "action": "Review the open actions on Friday",
            "owner": "Team coordination", "due_date": "2027-01-15", **kw}


def run_cli(argv: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try: rc = functional_app.main(argv) or 0
        except SystemExit as exc: rc = exc.code if isinstance(exc.code, int) else 2
    return rc, out.getvalue(), err.getvalue()


class FunctionalAppTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.folder = pathlib.Path(self.tmp.name)
        self.store = functional_app.Store(self.folder / "decisions.db"); self.store.initialize()
    def tearDown(self): self.tmp.cleanup()

    def test_bind_seed_validation_and_http_lifecycle(self):
        args = functional_app.parser().parse_args(["serve", "--db", str(self.store.path)])
        self.assertEqual((args.host, args.port), ("127.0.0.1", 8000))
        self.assertTrue({"127.0.0.1", "localhost"}.issubset(functional_app.local_hostnames("127.0.0.1", 80)))
        self.assertIn("[::1]", functional_app.local_hostnames("::1", 80))
        self.assertEqual((self.store.seed(), self.store.seed()), (3, 0))
        srows = self.store.list()
        self.assertTrue(len(srows) == 3 and [r["status"] for r in srows].count("completed") == 1 and "synthetic" in srows[-1]["decision"].lower())

        store2 = functional_app.Store(self.folder / "live.db"); store2.initialize()
        with running_server(store2) as c:
            st, _, b = c.request("POST", "/api/decisions", {})
            self.assertEqual((st, b["error"]["code"]), (400, "validation_error"))
            self.assertEqual(b["error"]["fields"], {"decision": "Decision is required.", "action": "Next action is required.", "owner": "Owner is required."})
            self.assertIn("real date", c.request("POST", "/api/decisions", valid_payload(due_date="2027-02-30"))[2]["error"]["fields"]["due_date"])
            b = c.request("POST", "/api/decisions", valid_payload(decision="x" * 181, owner=12))[2]
            self.assertTrue("180 characters" in b["error"]["fields"]["decision"] and b["error"]["fields"]["owner"] == "Owner must be text.")
            self.assertIn("extra", c.request("POST", "/api/decisions", valid_payload(extra="x"))[2]["error"]["fields"]["body"])
            self.assertEqual(c.request("POST", "/api/decisions", raw=b"{bad")[2]["error"]["code"], "invalid_json")
            self.assertEqual(c.request("POST", "/api/decisions", valid_payload(), content_type="text/plain")[0], 415)
            self.assertEqual(c.request("POST", "/api/decisions", raw=b" " * (functional_app.MAX_BODY + 1))[2]["error"]["code"], "invalid_length")
            self.assertEqual(c.request("GET", "/api/decisions")[2]["count"], 0)

            st, _, b = c.request("POST", "/api/decisions", valid_payload())
            created = b["decision"]
            self.assertEqual((st, created["status"], created["completed_at"], created["created_at"].endswith("Z")), (201, "open", None, True))
            self.assertEqual(c.request("GET", "/api/decisions?status=open")[2]["decisions"], [created])
            self.assertEqual(c.request("GET", "/api/decisions?status=completed")[2]["count"], 0)
            for bad in ("unknown", ""):
                self.assertEqual(c.request("GET", f"/api/decisions?status={bad}")[2]["error"]["code"], "invalid_status")
            p = f"/api/decisions/{created['id']}/complete"
            self.assertEqual((c.request("POST", p)[0], c.request("POST", p, raw=b"x=1", content_type="application/x-www-form-urlencoded")[0]), (415, 415))
            self.assertEqual((c.request("GET", "/api/decisions", host="evil.example")[0], c.request("POST", "/api/decisions", valid_payload(), host="evil.example")[0]), (403, 403))
            st, _, b = c.request("POST", p, {})
            self.assertTrue(st == 200 and b["decision"]["status"] == "completed" and b["decision"]["completed_at"] is not None)
            self.assertEqual((c.request("POST", p, {})[0], c.request("POST", "/api/decisions/999/complete", {})[0]), (409, 404))

    def test_concurrency_restart_and_export_contracts(self):
        row = self.store.create(valid_payload())
        path = f"/api/decisions/{row['id']}/complete"
        with running_server(self.store) as c:
            bar, outcomes = threading.Barrier(3), []
            ts = [threading.Thread(target=lambda: (bar.wait(), outcomes.append(c.request("POST", path, {})[0]))) for _ in range(2)]
            for t in ts: t.start()
            bar.wait()
            for t in ts: t.join(timeout=5)
            self.assertEqual(sorted(outcomes), [200, 409])
        with running_server(functional_app.Store(self.store.path)) as c:
            b = c.request("GET", "/api/decisions?status=completed")[2]
            self.assertEqual((b["count"], b["decisions"][0]["id"]), (1, row["id"]))

        miss, out, corrupt = self.folder / "missing.db", self.folder / "missing.html", self.folder / "corrupt.db"
        rc, _, err = run_cli(["export", "--db", str(miss), "--out", str(out)])
        self.assertTrue(rc == 2 and "does not exist" in err and not miss.exists() and not out.exists())
        corrupt.write_bytes(b"not sqlite")
        rc, _, err = run_cli(["export", "--db", str(corrupt), "--out", str(out)])
        self.assertTrue(rc == 2 and "Traceback" not in err and "error:" in err)
        orig = self.store.path.read_bytes()
        with self.assertRaises(ValueError): functional_app.export_snapshot(self.store, self.store.path, "Test")
        alias = self.folder / "alias.html"
        with contextlib.suppress(OSError):
            alias.symlink_to(self.store.path)
            with self.assertRaises(ValueError): functional_app.export_snapshot(self.store, alias, "Test")
        self.assertEqual(self.store.path.read_bytes(), orig)

        gal = self.folder / "gallery.html"
        done = subprocess.run([sys.executable, str(EXAMPLE / "build_snapshot.py"), "--out", str(gal)],
                              cwd=ROOT, capture_output=True, text=True, env={k: v for k, v in os.environ.items() if k != "SOURCE_DATE_EPOCH"})
        self.assertEqual(done.returncode, 0, done.stderr)
        committed = (EXAMPLE / "snapshot.html").read_bytes()
        hdr = re.match(br"(<!DOCTYPE html>\n)<!--\n  Copyright.*?-->\n", committed, re.S)
        if os.environ.get("TUN_REQUIRE_HEADERS") == "1": self.assertIsNotNone(hdr)
        if hdr is not None: committed = hdr.group(1) + committed[hdr.end():]
        self.assertEqual(gal.read_bytes(), committed)

    def test_export_fields_provenance_and_csp(self):
        with mock.patch.dict(os.environ, {"SOURCE_DATE_EPOCH": "1792836000"}):
            self.store.seed()
            self.store.create(valid_payload(decision='<img src="x" onerror="alert(1)"> & decide', action="A&B <b>bold</b>", owner="Synthetic <team>", due_date=None))
            self.store.complete(1)
            with running_server(self.store) as c:
                api_rows = c.request("GET", "/api/decisions")[2]["decisions"]
                res = {}
                for p in ("/", "/app.css", "/app.js"):
                    st, h, body = c.request("GET", p)
                    self.assertTrue(st == 200 and "default-src 'self'" in h["Content-Security-Policy"] and h["X-Content-Type-Options"] == "nosniff")
                    res[p] = body.decode("utf-8")
            snap = self.folder / "snapshot.html"
            rc, out_s, _ = run_cli(["export", "--db", str(self.store.path), "--out", str(snap), "--requested-by", "Test suite"])
            self.assertTrue(rc == 0 and "4 decisions" in out_s)
            text = snap.read_text("utf-8"); parsed = SnapshotParser(); parsed.feed(text)
            self.assertEqual(parsed.rows, [{**r, "due_date": r["due_date"] or "No due date", "completed_at": r["completed_at"] or "Not completed"} for r in api_rows])
            self.assertEqual(parsed.controls, {"script": 0, "form": 0, "button": 0})
            self.assertTrue('<img src="x"' not in text and "&lt;img src=" in text and "A&amp;B &lt;b&gt;bold&lt;/b&gt;" in text and str(self.folder) not in text)
            for needle in ("Source data : Local SQLite decision log (decisions.db)", "Requested by: Test suite",
                           "Rows        : 4 decisions (2 open, 2 completed)", f"Built       : {functional_app.now_iso()}"):
                self.assertIn(needle, text)
        idx = ResourceParser(); idx.feed(res["/"])
        self.assertTrue(idx.urls and all(u.startswith(("/", "data:")) for u in idx.urls))
        self.assertTrue("@import" not in res["/app.css"] and "url(" not in res["/app.css"])
        self.assertNotRegex(res["/app.js"], r"https?://|[\"']//[^\"']+[\"']")
        off = functional_app.export_snapshot(self.store, self.folder / "offline.html", "Test <script>alert(2)</script>").read_text("utf-8")
        sp = ResourceParser(); sp.feed(off)
        self.assertTrue("default-src 'none'" in sp.csp and all(u.startswith("data:") for u in sp.urls) and "<script" not in off.lower() and sp.links == ["https://tun.community"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
