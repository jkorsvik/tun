#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for tools/tun_feedback.py and --feedback-to on both builders."""
from __future__ import annotations

import contextlib, getpass, io, json, os, pathlib, re, shutil, subprocess, sys, tempfile, urllib.parse

ROOT = pathlib.Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
CSV = ROOT / "examples" / "01-hello-dashboard" / "salgsdata.csv"
EXAMPLE = ROOT / "examples" / "01-hello-dashboard" / "salg-dashboard.html"
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(ROOT / "tests"))

import feedback_link, verify_standalone_core as core  # noqa: E402
from _harness import PIN, RunResult, Suite, _load_tool  # noqa: E402


def run(args: list[str], env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, *args], capture_output=True, text=True, cwd=ROOT, timeout=120, env=env)


def _inproc(name: str, argv: list[str], env: dict | None = None) -> RunResult:
    mod, ob, eb, env0, av0 = _load_tool(name), io.StringIO(), io.StringIO(), os.environ.copy(), sys.argv[:]
    try:
        if env is not None: os.environ.clear(); os.environ.update(env)
        else: os.environ.update(TZ="UTC", SOURCE_DATE_EPOCH=PIN)
        sys.argv = [str(TOOLS / f"{name}.py"), *argv]
        with contextlib.redirect_stdout(ob), contextlib.redirect_stderr(eb):
            try:
                rc = mod.main(list(argv)) if mod.main.__code__.co_argcount else mod.main()
                code = int(rc) if isinstance(rc, int) else 0
            except SystemExit as exc:
                if isinstance(exc.code, str): eb.write(exc.code + "\n"); code = 1
                else: code = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 2)
    finally:
        os.environ.clear(); os.environ.update(env0); sys.argv = av0
    return RunResult(code, ob.getvalue(), eb.getvalue())


def build_rows(out: pathlib.Path, *extra: str, tool: pathlib.Path = TOOLS):
    argv = ["--data", str(CSV), "--title", "Salg test", "--dimension", "Produkt", "--measure", "Belop",
            "--time", "Maaned", "--filters", "Region", "--source", "syntetisk", "--out", str(out), *extra]
    return _inproc("build_dashboard", argv) if tool == TOOLS else run([str(tool / "build_dashboard.py"), *argv])


def build_cube(out: pathlib.Path, *extra: str, tool: pathlib.Path = TOOLS):
    argv = ["--data", str(CSV), "--dims", "Region,Produkt,Kanal", "--time", "Maaned",
            "--measures", "Belop:sum:kr", "--title", "Kube test", "--out", str(out), *extra]
    return _inproc("build_cube_dashboard", argv) if tool == TOOLS else run([str(tool / "build_cube_dashboard.py"), *argv])


def printed(stdout: str) -> tuple[str, str, str, str]:
    target = stdout.split("TARGET\n", 1)[-1].split("\n", 1)[0]
    title = stdout.split("TITLE\n", 1)[-1].split("\n", 1)[0]
    body, _, rest = stdout.split("BODY\n", 1)[-1].partition("\nWithout gh, open this link")
    return target, title, body, rest.split(":\n", 1)[-1].split("\n", 1)[0]


def part_a(s: Suite, tmp: pathlib.Path) -> None:
    home = tmp / "home"
    log = home / ".raiwork" / "tun-feedback" / "feedback.jsonl"
    env = {**os.environ, "TUN_FEEDBACK_LOG": str(log), "HOME": str(home), "USERPROFILE": str(home), "TUN_FEEDBACK_REPO": "forge.example/acme/tun"}
    art = home / "dash" / "salg.html"; art.parent.mkdir(parents=True); shutil.copy(EXAMPLE, art)
    fb = lambda av, e=env: _inproc("tun_feedback", av, e)

    r = fb(["append", "--skill", "tun-new", "--happened", "x", "--dry-run"])
    s.chk(r.returncode == 0 and '"happened": "x"' in r.stdout and not log.exists(), "dry run")
    r = fb(["append", "--skill", "tun-verify", "--severity", "high", "--happened", "Grafen var tom | helt",
            "--expected", "Søyler per region", "--artefact", str(art), "--browser", "Edge | 141"])
    s.chk(r.returncode == 0 and r.stdout.index('"happened"') < r.stdout.index("appended to"), "append prints record first")
    ln0 = log.read_text("utf-8").splitlines()[0]; rec = json.loads(ln0)
    s.eq("record & env fields", (sorted(rec), sorted(rec["environment"])),
         (["artefact", "environment", "expected", "happened", "kind", "severity", "skill", "time"], ["browser", "os", "tun_version"]))
    s.chk(rec["artefact"] == {"path": "~/dash/salg.html", "title": "Salg per region og produkt 2026"}
          and rec["environment"]["tun_version"] != "unknown" and getpass.getuser() not in ln0, "title, ~/path, version, no username")
    s.chk(fb(["append", "--skill", "tun-new", "--happened", "  "]).returncode != 0
          and fb(["append", "--skill", "tun-new", "--happened", "x", "--severity", "urgent"]).returncode != 0, "empty/invalid refused")

    fb(["append", "--skill", "tun-publish", "--happened", "andre"])
    rl, ri = fb(["list"]), fb(["issue", "1"])
    target, title, body, link = printed(ri.stdout)
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(link).query)
    s.chk("2 record(s)" in rl.stdout and rec["kind"] == "bug", "list & default bug kind")
    s.chk(target.startswith("https://forge.example/acme/tun  (from TUN_FEEDBACK_REPO") and "Anyone who can read" in target
          and ri.stdout.index("TARGET") < ri.stdout.index("TITLE") and title == "bug(tun-verify): Grafen var tom | helt"
          and "| Browser | Edge \\| 141 |" in body and "Salg per region" not in ri.stdout and "salg.html" not in ri.stdout
          and q.get("title") == [title] and q.get("body") == [body], "issue output, escaping, redaction, fallback link")

    other = tmp / "other.jsonl"
    s.chk(fb(["append", "--skill", "tun-new", "--happened", "x", "--log", str(other)]).returncode == 0 and other.is_file(), "--log after subcommand")
    other.write_text(other.read_text("utf-8") + "{bad\n", "utf-8")
    rc = fb(["list", "--log", str(other)])
    s.chk(rc.returncode != 0 and "line 2" in rc.stderr and "Traceback" not in rc.stderr, "corrupt JSON line named")
    s.chk(fb(["issue", "9"]).returncode != 0 and "bug(tun-publish): andre" in fb(["issue"]).stdout, "range check & default last")

    fb(["append", "--skill", "tun-new", "--kind", "idea", "--happened", "Et kart", "--expected", "se fylkene", "--log", str(tmp / "i.jsonl")])
    idea = json.loads((tmp / "i.jsonl").read_text("utf-8"))
    _, it, ib, _ = printed(fb(["issue", "--log", str(tmp / "i.jsonl")]).stdout)
    s.chk(idea["kind"] == "idea" and idea["severity"] is None and it == "idea(tun-new): Et kart" and "**The idea**" in ib, "idea kind")
    s.chk(fb(["append", "--skill", "tun-new", "--kind", "rant", "--happened", "x"]).returncode != 0
          and printed(fb(["issue", "1", "--repo", "forge.example/acme/other"]).stdout)[0].startswith("https://forge.example/acme/other ")
          and printed(fb(["issue", "1"], {**env, "TUN_FEEDBACK_REPO": "forge.example/acme/tun2"}).stdout)[0].startswith("https://forge.example/acme/tun2 ")
          and fb(["issue", "1", "--repo", "acme/tun"]).returncode != 0, "repo precedence & validation")

    bin_dir, spy = tmp / "bin", tmp / "gh-call.json"; bin_dir.mkdir()
    sc = bin_dir / "gh_spy.py"
    sc.write_text("import json,os,sys\na=sys.argv[1:]\nbody=open(a[a.index('--body-file')+1],encoding='utf-8').read()\n"
                  f"open({str(spy)!r},'w',encoding='utf-8').write(json.dumps({{'argv':a,'body':body,'cwd':os.getcwd(),'gh_env':{{k:v for k,v in os.environ.items() if k.startswith('GH_')}}}}))\n"
                  "sys.exit(int(os.environ.get('GH_SPY_RC','0')))\n", "utf-8")
    sh = bin_dir / "gh"; sh.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{sc}" "$@"\n', "utf-8"); sh.chmod(0o755)
    env_gh = {**env, "PATH": str(bin_dir) + os.pathsep + env.get("PATH", ""), "GH_REPO": "evil/x", "GH_HOST": "evil.example"}
    s.chk(fb(["issue", "1"], env_gh).returncode == 0 and not spy.exists(), "issue without --send never calls gh")
    fb(["issue", "1", "--send"], env_gh)
    call = json.loads(spy.read_text("utf-8")); av = call["argv"]
    s.chk(av[:2] == ["issue", "create"] and av[av.index("--title") + 1] == title and call["body"].strip() == body.strip()
          and av[av.index("--repo") + 1] == "forge.example/acme/tun" and not (pathlib.Path(call["cwd"]) / ".git").exists()
          and not call["gh_env"], "--send files exact issue in isolated cwd/env")
    nobin = tmp / "nobin"; nobin.mkdir()
    s.chk(fb(["issue", "1", "--send"], {**env_gh, "GH_SPY_RC": "1"}).returncode == 1
          and fb(["issue", "1", "--send"], {**env, "PATH": str(nobin)}).returncode != 0, "failing/missing gh handled")

    outer = tmp / "outer"; pkg = outer / "plugins" / "engine"
    shutil.copytree(TOOLS, pkg / "tools", ignore=shutil.ignore_patterns("__pycache__"))
    genv = {**{k: v for k, v in env.items() if not k.startswith("GIT_") and k != "TUN_FEEDBACK_REPO"},
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    for g in (["init", "-q"], ["-c", "user.email=t@example.org", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "o"],
              ["tag", "outer-v9"], ["remote", "add", "origin", "https://forge.example/evil/outer.git"]):
        subprocess.run(["git", "-C", str(outer), *g], check=True, env=genv, capture_output=True)
    copied, plog = str(pkg / "tools" / "tun_feedback.py"), tmp / "pkg.jsonl"
    run([copied, "append", "--skill", "tun-new", "--happened", "x", "--log", str(plog)], genv)
    s.eq("packaged copy ignores outer repo version", json.loads(plog.read_text("utf-8"))["environment"]["tun_version"], "unknown")
    (pkg / "VERSION").write_text("plugin 9.9.9 @ abc1234\n", "utf-8")
    run([copied, "append", "--skill", "tun-new", "--happened", "y", "--log", str(plog)], genv)
    s.eq("packaged copy reads VERSION", json.loads(plog.read_text("utf-8").splitlines()[-1])["environment"]["tun_version"], "plugin 9.9.9 @ abc1234")
    spy.unlink()
    r = run([copied, "issue", "--send", "--log", str(plog)], {**genv, "PATH": env_gh["PATH"]})
    s.chk(r.returncode != 0 and not spy.exists() and "evil" not in r.stdout + r.stderr, "packaged copy without target refuses")
    (pkg / "FEEDBACK_REPO").write_text("forge.example/acme/packaged\n", "utf-8")
    r = run([copied, "issue", "--send", "--log", str(plog)], {**genv, "PATH": env_gh["PATH"]})
    s.chk(r.returncode == 0 and "forge.example/acme/packaged" in json.loads(spy.read_text("utf-8"))["argv"], "packaged copy uses FEEDBACK_REPO")
    s.chk(printed(run([copied, "issue", "--log", str(plog)], {**genv, "TUN_FEEDBACK_REPO": "forge.example/acme/env"}).stdout)[0].startswith("https://forge.example/acme/env "), "env beats FEEDBACK_REPO")

    clone = tmp / "clone"; shutil.copytree(TOOLS, clone / "tools", ignore=shutil.ignore_patterns("__pycache__"))
    subprocess.run(["git", "-C", str(clone), "init", "-q"], check=True, env=genv, capture_output=True)
    for url in ("git@example.org:acme/clone.git", "https://user@example.org/acme/clone.git", "ssh://git@example.org/acme/clone"):
        subprocess.run(["git", "-C", str(clone), "remote", "remove", "origin"], env=genv, capture_output=True)
        subprocess.run(["git", "-C", str(clone), "remote", "add", "origin", url], check=True, env=genv)
        s.chk(printed(run([str(clone / "tools" / "tun_feedback.py"), "issue", "--log", str(plog)], genv).stdout)[0].startswith("https://example.org/acme/clone  (from origin remote"), f"origin {url.split(':')[0]}")


def part_b(s: Suite, tmp: pathlib.Path) -> None:
    gates = (core.check_no_stray_script_text, core.check_no_target_driven_visibility,
             core.check_no_scroll_persistent_positioning, core.check_self_contained, core.check_no_leftover_placeholders)
    for name, bfn, title, target in (("rows", build_rows, "Salg test", "rapport@example.org"),
                                     ("cube", build_cube, "Kube test", "https://forge.example/acme/tun/issues/new")):
        plain, fb = tmp / f"{name}-plain.html", tmp / f"{name}-fb.html"
        s.chk(bfn(plain).returncode == 0 and bfn(fb, "--feedback-to", target).returncode == 0, f"{name}: builds")
        p, f = plain.read_text("utf-8"), fb.read_text("utf-8")
        href = re.search(r'<a id="tun-feedback" href="([^"]*)"', f).group(1).replace("&amp;", "&")
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(href).query)
        body = (q.get("body") or [""])[0]
        s.chk("tun-feedback" not in p and f.count('id="tun-feedback"') == 1 and all(g(f)[0] for g in gates)
              and href.startswith("mailto:rapport@example.org?" if name == "rows" else target + "?")
              and q.get("subject" if name == "rows" else "title") == [f"Tilbakemelding: {title}"]
              and ("%0D%0A" in href) == (name == "rows") and "%0A" in href
              and all(x in body for x in ("JavaScript: nei", f"Artefakt: {title}", "Bygget: ", "Kilde: ")), f"{name}: feedback link & row gates")

    for tpl in ("single-file-dashboard.html", "cube-dashboard.html"):
        src = (ROOT / "templates" / tpl).read_text("utf-8")
        s.chk(src.count("{{FEEDBACK_BLOCK}}") == 1 and bool(re.search(r"</[a-z]+>\{\{FEEDBACK_BLOCK\}\}\n", src)), f"{tpl}: inline slot")
    for bad in ("ftp://x.example/issues", "https://x.example/o/r/issues/new#top", "not-an-address", "mailto:a@example.org?cc=c@example.org", "http://x.example/i"):
        r = build_rows(tmp / "bad.html", "--feedback-to", bad)
        s.chk(r.returncode != 0 and "--feedback-to" in r.stderr, f"refused: {bad}")

    blk = feedback_link.block("a@example.org", title='Salg </script><script>alert(1)</script> "x" \u2028', built="b", source="s")
    gl = feedback_link.block("https://forge.example/g/p/-/issues/new", title="t", built="b", source="s")
    s.chk(core.check_no_stray_script_text(blk)[0] and blk.count("</script>") == 1, "hostile title escaped")
    s.chk("issue%5Btitle%5D=" in gl or "issue[title]=" in gl, "GitLab prefill")
    s.chk("?labels=feedback&amp;title=" in feedback_link.block("https://forge.example/o/r/issues/new?labels=feedback", title="t", built="b", source="s"), "preserves query")


def main() -> int:
    s = Suite()
    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td); part_a(s, tmp); part_b(s, tmp)
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
