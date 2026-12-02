#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""artifact_upload.py — PUT an artefact's bytes to a presigned URL and verify the stored copy."""
from __future__ import annotations

import argparse, base64, hashlib, json, pathlib, re, sys, urllib.error, urllib.parse, urllib.request

CONTENT_TYPES = {".html": "text/html", ".htm": "text/html", ".md": "text/markdown", ".csv": "text/csv", ".css": "text/css",
                 ".js": "text/javascript", ".json": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".pdf": "application/pdf"}
TIMEOUT_S = 120
URLISH = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://\S+")

redact = lambda msg: URLISH.sub("<url redacted>", msg)  # noqa: E731
b64_sha256 = lambda data: base64.b64encode(hashlib.sha256(data).digest()).decode("ascii")  # noqa: E731
host = lambda url: urllib.parse.urlparse(url).hostname or "?"  # noqa: E731


def fail(msg: str, code: int) -> None:
    print(f"✗ {redact(msg)}", file=sys.stderr)
    raise SystemExit(code)


def read_bytes(path: str) -> bytes:
    if "://" in path: fail("FILE looks like a URL; pass the local file, and the URL on standard input", 2)  # noqa: E701
    p = pathlib.Path(path)
    if not p.is_file(): fail(f"not a file: {path}", 2)  # noqa: E701
    if not (data := p.read_bytes()): fail(f"empty file: {path} (a host rejects a zero-length upload)", 2)  # noqa: E701
    return data


def content_type_for(path: str, override: str | None) -> str:
    if override: return override  # noqa: E701
    if not (ct := CONTENT_TYPES.get(pathlib.Path(path).suffix.lower())):
        fail(f"unknown content type for {pathlib.Path(path).name}; pass --content-type", 2)
    return ct


def url_from_stdin(what: str) -> str:
    if sys.stdin.isatty(): fail(f"pipe the {what} URL on standard input (it is never taken as an argument)", 2)  # noqa: E701
    url = sys.stdin.read().strip()
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" and parsed.hostname not in ("127.0.0.1", "localhost"):
        fail(f"the {what} URL must be https (got scheme {parsed.scheme or 'none'!r})", 2)
    if not parsed.hostname: fail(f"the {what} URL has no host", 2)  # noqa: E701
    return url


def cmd_prepare(a: argparse.Namespace) -> int:
    data = read_bytes(a.file)
    print(json.dumps({"length": len(data), "checksum": b64_sha256(data), "contentType": content_type_for(a.file, a.content_type)}))
    return 0


def cmd_put(a: argparse.Namespace) -> int:
    data = read_bytes(a.file)
    if (actual := b64_sha256(data)) != a.checksum:
        fail(f"{pathlib.Path(a.file).name} changed since the upload slot was reserved (checksum now {actual}); reserve a new slot with `prepare`", 1)
    url = url_from_stdin("upload")
    req = urllib.request.Request(url, data=data, method="PUT", headers={"Content-Type": content_type_for(a.file, a.content_type), "Content-Length": str(len(data))})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r: status = r.status  # noqa: E701
    except urllib.error.HTTPError as e: fail(f"upload to {host(url)} refused: HTTP {e.code}", 1)  # noqa: E701
    except (urllib.error.URLError, TimeoutError, OSError) as e: fail(f"upload to {host(url)} failed: {getattr(e, 'reason', e)}", 1)  # noqa: E701
    if not 200 <= status < 300: fail(f"upload to {host(url)} answered HTTP {status}", 1)  # noqa: E701
    print(f"✓ uploaded {len(data)} bytes to {host(url)} (HTTP {status})")
    return 0


def cmd_check(a: argparse.Namespace) -> int:
    data, url = read_bytes(a.file), url_from_stdin("download")
    try:
        with urllib.request.urlopen(urllib.request.Request(url), timeout=TIMEOUT_S) as r: got, headers, status = r.read(), r.headers, r.status  # noqa: E701
    except urllib.error.HTTPError as e: fail(f"download from {host(url)} refused: HTTP {e.code}", 1)  # noqa: E701
    except (urllib.error.URLError, TimeoutError, OSError) as e: fail(f"download from {host(url)} failed: {getattr(e, 'reason', e)}", 1)  # noqa: E701
    print(f"  status               HTTP {status}\n  content-type         {headers.get('Content-Type', '(none)')}\n  content-disposition  {headers.get('Content-Disposition', '(none)')}\n  bytes                local {len(data)}, stored {len(got)}")
    if got != data: fail("the stored copy differs from the local file", 1)  # noqa: E701
    print(f"✓ stored copy is byte-identical (sha256 {hashlib.sha256(got).hexdigest()[:16]}…)")
    return 0


class QuietParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        if "unrecognized arguments" in message:
            message = "unexpected extra argument (URLs go on standard input, never on the command line)"
        self.print_usage(sys.stderr)
        fail(message, 2)


def main(argv: list[str] | None = None) -> int:
    ap = QuietParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn, extra in (("prepare", cmd_prepare, ("--content-type",)), ("put", cmd_put, ("--checksum", "--content-type")), ("check", cmd_check, ())):
        p = sub.add_parser(name); p.add_argument("file"); p.set_defaults(fn=fn)  # noqa: E702
        for flag in extra: p.add_argument(flag, required=(flag == "--checksum"))  # noqa: E701
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
