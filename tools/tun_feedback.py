#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""tun_feedback.py — a local feedback log for the Tún skills. Used by `tun-feedback`."""
from __future__ import annotations

import argparse, datetime as dt, html, json, os, pathlib, platform, re, shutil, subprocess, sys, tempfile, urllib.parse

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from tree_scan import REPO, clean_env  # noqa: E402

SEVERITIES, KINDS = ("low", "medium", "high"), ("bug", "idea")
REPO_FORM = re.compile(r"[A-Za-z0-9.-]+\.[A-Za-z]{2,}/[\w.-]+/[\w.-]+")
DEFAULT_LOG = pathlib.Path.home() / ".raiwork" / "tun-feedback" / "feedback.jsonl"


def log_path(arg: str | None) -> pathlib.Path:
    return pathlib.Path(arg or os.environ.get("TUN_FEEDBACK_LOG") or DEFAULT_LOG).expanduser()


def _git(*args: str) -> str | None:
    try:
        return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True, check=True, env=clean_env()).stdout.strip() or None
    except (OSError, subprocess.CalledProcessError):
        return None


def own_checkout() -> bool:
    return bool(top := _git("rev-parse", "--show-toplevel")) and pathlib.Path(top).resolve() == REPO.resolve()


def tun_version() -> str:
    if own_checkout() and (d := _git("describe", "--tags", "--always", "--dirty")): return d
    return ((REPO / "VERSION").read_text("utf-8").strip() or "unknown") if (REPO / "VERSION").is_file() else "unknown"


def _origin() -> str | None:
    if not own_checkout(): return None
    m = re.fullmatch(r"(?:https://(?:[^@/]+@)?|ssh://git@|git@)([^/:]+)[/:]([^/]+)/([^/]+?)(?:\.git)?/?", _git("remote", "get-url", "origin") or "")
    return "/".join(m.groups()) if m else None


def target_repo(arg: str | None) -> tuple[str, str]:
    f = REPO / "FEEDBACK_REPO"
    for raw, src in ((arg, "--repo"), (os.environ.get("TUN_FEEDBACK_REPO"), "TUN_FEEDBACK_REPO"),
                     (f.read_text("utf-8") if f.is_file() else None, "FEEDBACK_REPO"), (_origin(), "origin remote")):
        if not raw or not raw.strip(): continue
        repo = re.sub(r"^https://|\.git$", "", raw.strip()).strip("/")
        if not REPO_FORM.fullmatch(repo):
            sys.exit(f"error: {repo!r} from {src} is not HOST/OWNER/NAME")
        return repo, src
    sys.exit("error: this copy of Tún names no repository for feedback.")


def make_record(a: argparse.Namespace) -> dict:
    art = None
    if a.artefact:
        p = pathlib.Path(a.artefact).expanduser().resolve()
        try: tp = "~/" + p.relative_to(pathlib.Path.home().resolve()).as_posix()
        except ValueError: tp = p.as_posix()
        fp = pathlib.Path(a.artefact).expanduser()
        m = re.search(r"<title>(.*?)</title>", fp.read_text("utf-8", errors="replace")[:65536], re.I | re.S) if fp.is_file() else None
        art = {"path": tp, "title": a.title or (html.unescape(m.group(1)).strip() if m else None)}
    elif a.title:
        art = {"path": None, "title": a.title}
    return {
        "time": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "skill": a.skill, "kind": a.kind, "artefact": art,
        "happened": a.happened.strip(), "expected": (a.expected or "").strip(),
        "severity": a.severity or ("medium" if a.kind == "bug" else None),
        "environment": {"os": f"{platform.system()} {platform.release()}".strip(), "browser": a.browser or None, "tun_version": tun_version()},
    }


def read_log(path: pathlib.Path) -> list[dict]:
    if not path.is_file(): return []
    out = []
    for no, ln in enumerate(path.read_text("utf-8").splitlines(), 1):
        if ln.strip():
            try: out.append(json.loads(ln))
            except json.JSONDecodeError as exc: sys.exit(f"error: line {no} of {path} is not valid JSON ({exc.msg}).")
    return out


def issue_text(r: dict) -> tuple[str, str]:
    kind = r.get("kind", "bug")
    first = r["happened"].splitlines()[0] if r["happened"] else "(no description)"
    title = f"{kind}({r['skill']}): {first[:70]}{'…' if len(first) > 70 else ''}"
    env = r["environment"]
    rows = [("Kind", kind), ("Skill", r["skill"]),
            ("About", "a built file (title and path kept in the local log)" if r.get("artefact") else None),
            ("Severity", r["severity"]), ("Time", r["time"]), ("OS", env.get("os")),
            ("Browser", env.get("browser")), ("Tún version", env.get("tun_version"))]
    cell = lambda v: str(v if v not in (None, "") else "not stated").replace("|", "\\|").replace("\n", " ")
    h0, h1 = ("What happened", "What was expected") if kind == "bug" else ("The idea", "What it would make possible")
    body = (f"**{h0}**\n\n{r['happened']}\n\n**{h1}**\n\n{r['expected'] or '_not stated_'}\n\n| | |\n|---|---|\n"
            + "".join(f"| {k} | {cell(v)} |\n" for k, v in rows)
            + "\n_Recorded with the tun-feedback skill. The reporter saw this text before it was filed._\n")
    return title, body


def cmd_append(a: argparse.Namespace) -> int:
    if not a.happened.strip(): sys.exit("error: --happened is empty")
    rec = make_record(a)
    print(json.dumps(rec, ensure_ascii=False, indent=2))
    if a.dry_run: print("\n(dry run: not written)"); return 0
    p = log_path(a.log); p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8", newline="\n") as fh: fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(f"\nappended to {p} (record {len(read_log(p))})")
    return 0


def cmd_list(a: argparse.Namespace) -> int:
    recs = read_log(log_path(a.log))
    st = max(0, len(recs) - a.last) if a.last else 0
    for i, r in enumerate(recs[st:], st + 1):
        print(f"{i:>4}  {r['time'][:16]}  {r.get('kind', 'bug'):<4}  {r['severity'] or '-':<6}  {r['skill']:<14}  {r['happened'][:60]}")
    print(f"{len(recs)} record(s) in {log_path(a.log)}")
    return 0


def cmd_issue(a: argparse.Namespace) -> int:
    recs = read_log(log_path(a.log))
    if not recs: sys.exit("error: the feedback log is empty")
    n = a.n or len(recs)
    if not 1 <= n <= len(recs): sys.exit(f"error: no record {n}; the log holds 1..{len(recs)}")
    repo, src = target_repo(a.repo)
    title, body = issue_text(recs[n - 1])
    url = f"https://{repo}/issues/new?" + urllib.parse.urlencode({"title": title, "body": body}, quote_via=urllib.parse.quote)
    print(f"record {n}\n\nTARGET\nhttps://{repo}  (from {src}. Anyone who can read this repository can read the issue.)\n\n"
          f"TITLE\n{title}\n\nBODY\n{body}\nWithout gh, open this link and press Submit:\n{url}")
    if not a.send: return 0
    if not (gh := shutil.which("gh")): sys.exit("error: gh is not installed. Open the link above.")
    with tempfile.TemporaryDirectory() as td:
        bf = pathlib.Path(td) / "body.md"; bf.write_text(body, "utf-8")
        proc = subprocess.run([gh, "issue", "create", "--repo", repo, "--title", title, "--body-file", str(bf)],
                              cwd=td, env={k: v for k, v in clean_env().items() if k not in ("GH_REPO", "GH_HOST")})
    if proc.returncode: print("gh could not file it. Open the link above.", file=sys.stderr)
    return proc.returncode


def main(argv: list[str] | None = None) -> int:
    ap, common = argparse.ArgumentParser(description=__doc__), argparse.ArgumentParser(add_help=False)
    common.add_argument("--log")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("append", parents=[common]); p.set_defaults(func=cmd_append)
    for f, kw in (("--skill", {"required": True}), ("--happened", {"required": True}), ("--expected", {"default": ""}),
                  ("--kind", {"choices": KINDS, "default": "bug"}), ("--severity", {"choices": SEVERITIES}),
                  ("--artefact", {}), ("--title", {}), ("--browser", {}), ("--dry-run", {"action": "store_true"})):
        p.add_argument(f, **kw)
    p = sub.add_parser("list", parents=[common]); p.add_argument("--last", type=int, default=0); p.set_defaults(func=cmd_list)
    p = sub.add_parser("issue", parents=[common]); p.add_argument("n", nargs="?", type=int)
    p.add_argument("--send", action="store_true"); p.add_argument("--repo"); p.set_defaults(func=cmd_issue)
    a = ap.parse_args(argv)
    return a.func(a)


if __name__ == "__main__":
    raise SystemExit(main())
