#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""test_package_plugins.py — prove the multi-marketplace plugin packager builds clean,
deterministic, self-sufficient bundles and refuses drifted manifests, symlinks, crashers,
or leaked private files.

Stdlib only. Writes exclusively inside tempfile.TemporaryDirectory().

    python3 tests/test_package_plugins.py
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import warnings
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
PACKAGER = TOOLS / "package_plugins.py"

if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import package_plugins as pkg  # noqa: E402

PINNED_EPOCH = "1792836000"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
AGENT_PLUGIN_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"

CHECKS = 0
FAILURES: list[str] = []


def chk(ok: bool, what: str, detail: str = "") -> bool:
    global CHECKS
    CHECKS += 1
    mark = "✓" if ok else "✗"
    suffix = f"  [{detail}]" if (not ok and detail) else ""
    print(f"  {mark} {what}{suffix}")
    if not ok:
        FAILURES.append(what if not detail else f"{what} ({detail})")
    return ok


def section(title: str) -> None:
    print(f"\n{title}")


def read_pyproject_version() -> str:
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8-sig")
    in_project = False
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("["):
            in_project = line == "[project]"
            continue
        if in_project:
            m = re.match(r'^version\s*=\s*(["\'])([^"\']+)\1', line)
            if m:
                return m.group(2).strip()
    raise RuntimeError("Could not read [project].version from pyproject.toml")


def sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def run_packager(
    args: list[str],
    *,
    env_extra: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.pop("SOURCE_DATE_EPOCH", None)
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [sys.executable, str(PACKAGER), *args],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
    )


def call_main_inproc(
    args: list[str],
    *,
    env_override: dict[str, str | None] | None = None,
) -> tuple[int, str, str]:
    """Run package_plugins.main(args) in-process, capturing exit code, stdout, and stderr."""
    out_buf, err_buf = io.StringIO(), io.StringIO()
    saved_env: dict[str, str | None] = {}
    if env_override:
        for k, v in env_override.items():
            saved_env[k] = os.environ.get(k)
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    code = 0
    try:
        with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
            try:
                code = pkg.main(args)
            except SystemExit as exc:
                code = exc.code if isinstance(exc.code, int) else 1
    finally:
        for k, prev in saved_env.items():
            if prev is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = prev
    return code, out_buf.getvalue(), err_buf.getvalue()


def clone_validation_tree(dst: pathlib.Path) -> pathlib.Path:
    """Copy only the manifest/skill/root files needed by validate_repo into dst."""
    for rel_dir in ("plugin", ".claude-plugin", ".codex-plugin", ".agents", "skills", "plugins"):
        src_dir = ROOT / rel_dir
        if src_dir.is_dir():
            shutil.copytree(src_dir, dst / rel_dir)
    for rel_file in ("pyproject.toml", *pkg.USER_ROOT_FILES):
        shutil.copy2(ROOT / rel_file, dst / rel_file)
    for rel_stub in (
        "tools/tun.py",
        "tools/build_dashboard.py",
        "tools/verify_dashboard.py",
        "templates/single-file-dashboard.html",
    ):
        target = dst / rel_stub
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("#!/usr/bin/env python3\n", encoding="utf-8")
    return dst


def clone_zip_with_extra(
    src_zip: pathlib.Path,
    dst_zip: pathlib.Path,
    extra_name: str,
    extra_bytes: bytes,
    *,
    replace: bool = False,
) -> None:
    """Copy a valid ZIP archive and append (or replace) one member for mutation testing."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        if not replace:
            shutil.copy2(src_zip, dst_zip)
            with zipfile.ZipFile(dst_zip, "a", zipfile.ZIP_DEFLATED) as zout:
                zout.writestr(extra_name, extra_bytes)
            return
        with zipfile.ZipFile(src_zip, "r") as zin, zipfile.ZipFile(dst_zip, "w", zipfile.ZIP_STORED) as zout:
            for info in zin.infolist():
                if info.filename == extra_name:
                    continue
                zout.writestr(info.filename, zin.read(info.filename))
            zout.writestr(extra_name, extra_bytes)


def main() -> int:
    expected_version = read_pyproject_version()

    # ------------------------------------------------------------------
    # 1. --check-only on the live repository
    # ------------------------------------------------------------------
    section(f"1. --check-only passes cleanly on the live repository (version {expected_version})")
    r = run_packager(["--check-only"])
    chk(r.returncode == 0, "--check-only exits 0", r.stderr.strip())
    chk(expected_version in r.stdout, f"--check-only confirms version {expected_version}", r.stdout.strip())

    rc_json, out_json, err_json = call_main_inproc(["--check-only", "--version", expected_version, "--json"])
    chk(rc_json == 0, f"--check-only --version {expected_version} --json exits 0", err_json.strip())
    payload = json.loads(out_json) if rc_json == 0 else {}
    chk(payload.get("ok") is True and payload.get("version") == expected_version,
        f"--json summary reports ok=true and version {expected_version}", str(payload))
    chk(len(payload.get("user_skills", [])) == 11 and len(payload.get("dev_skills", [])) == 6,
        "--json summary confirms 11 user skills and 6 dev skills")
    chk("eksempel" in payload.get("private_plugins_excluded", []),
        "--json summary discovers private plugin 'eksempel' for exclusion",
        str(payload.get("private_plugins_excluded")))

    rc_bad, _, err_bad = call_main_inproc(["--check-only", "--version", "9.9.9"])
    chk(rc_bad == 2, "--version mismatch refused with exit 2", f"rc={rc_bad} {err_bad.strip()[:80]}")

    source_user_name = json.loads((ROOT / "plugin" / "manifest.json").read_text(encoding="utf-8")).get("name")
    source_dev_name = json.loads((ROOT / "plugin" / "dev" / "manifest.json").read_text(encoding="utf-8")).get("name")
    chk(source_user_name == "tun" == pkg.RAIWORK_USER_PLUGIN_NAME,
        "source plugin/manifest.json name is 'tun' (preserves the live RAIWork plugin/tun listing)",
        f"name={source_user_name!r}")
    chk(source_dev_name == "tun-dev" == pkg.RAIWORK_DEV_PLUGIN_NAME,
        "source plugin/dev/manifest.json name is 'tun-dev'", f"name={source_dev_name!r}")

    with tempfile.TemporaryDirectory(prefix="tun-pkg-test-") as tmp:
        tmp_path = pathlib.Path(tmp)
        dist_a = tmp_path / "dist_a"
        dist_b = tmp_path / "dist_b"

        # ------------------------------------------------------------------
        # 2. Full build + SHA256SUMS.txt verification
        # ------------------------------------------------------------------
        section("2. Full build produces all 4 ZIPs + matching SHA256SUMS.txt")
        rc_a, out_a, err_a = call_main_inproc(
            ["--out-dir", str(dist_a), "--json"],
            env_override={"SOURCE_DATE_EPOCH": PINNED_EPOCH, "TZ": "UTC"},
        )
        chk(rc_a == 0, "first deterministic build exits 0", err_a.strip())
        build_meta = json.loads(out_a) if rc_a == 0 else {}

        expected_zips = [
            f"tun-claude-{expected_version}.zip",
            f"tun-dev-raiwork-{expected_version}.zip",
            f"tun-openai-{expected_version}.zip",
            f"tun-raiwork-{expected_version}.zip",
        ]
        for zname in expected_zips:
            zp = dist_a / zname
            chk(zp.is_file() and zp.stat().st_size > 0, f"bundle exists and is non-empty: {zname}")

        sums_path = dist_a / "SHA256SUMS.txt"
        chk(sums_path.is_file(), "SHA256SUMS.txt exists")
        sums_lines = [ln for ln in sums_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
        chk(len(sums_lines) == 4, "SHA256SUMS.txt lists all 4 bundles", f"found {len(sums_lines)}")

        parsed_sums: dict[str, str] = {}
        for ln in sums_lines:
            parts = ln.split("  ", 1)
            if len(parts) == 2:
                parsed_sums[parts[1]] = parts[0]
        chk(list(parsed_sums.keys()) == sorted(expected_zips), "SHA256SUMS.txt entries are sorted")
        for zname in expected_zips:
            actual = sha256_file(dist_a / zname)
            chk(parsed_sums.get(zname) == actual, f"SHA-256 matches byte for byte: {zname}")
        chk(len(build_meta.get("bundles", [])) == 4, "--json build summary lists all 4 bundles")
        chk(not list(dist_a.glob("*.tmp")) and not list(dist_a.glob(".*.tmp")),
            "no leftover .tmp files in --out-dir after build")

        # ------------------------------------------------------------------
        # 3. Determinism across two independent builds & timezones
        # ------------------------------------------------------------------
        section("3. Determinism with SOURCE_DATE_EPOCH across runs and timezones")
        r_b = run_packager(
            ["--out-dir", str(dist_b)],
            env_extra={"SOURCE_DATE_EPOCH": PINNED_EPOCH, "TZ": "Pacific/Auckland"},
        )
        chk(r_b.returncode == 0, "second deterministic build exits 0", r_b.stderr.strip())
        for zname in expected_zips:
            ha = sha256_file(dist_a / zname)
            hb = sha256_file(dist_b / zname)
            chk(ha == hb, f"identical SHA-256 across builds: {zname}", f"{ha} != {hb}")
        chk(
            (dist_a / "SHA256SUMS.txt").read_bytes() == (dist_b / "SHA256SUMS.txt").read_bytes(),
            "SHA256SUMS.txt is byte-for-byte identical across builds",
        )

        # ------------------------------------------------------------------
        # 4. Content, PNG magic, VERSION, maintainer exclusions, and isolation
        # ------------------------------------------------------------------
        section("4. Content, VERSION, maintainer exclusions, PNG magic, and tier isolation")
        bundle_kinds = {
            f"tun-raiwork-{expected_version}.zip": "raiwork",
            f"tun-dev-raiwork-{expected_version}.zip": "dev-raiwork",
            f"tun-claude-{expected_version}.zip": "claude",
            f"tun-openai-{expected_version}.zip": "openai",
        }
        kept_tools = ("tools/skill_frontmatter.py", "tools/tree_scan.py", "tools/artifact_upload.py", "tools/tun.py")
        for zname, kind in bundle_kinds.items():
            zp = dist_a / zname
            audit_errs = pkg.verify_zip(zp, kind, expected_version, private_plugins=["eksempel"])
            chk(audit_errs == [], f"verify_zip passes on {zname}", "; ".join(audit_errs[:3]))

            with zipfile.ZipFile(zp, "r") as zf:
                names = zf.namelist()
                name_set = set(names)
                chk(names == sorted(names), f"{zname}: archive members are sorted")
                bad_paths = [
                    n for n in names
                    if "plugins/" in n or n.startswith("plugins")
                    or "work/" in n or "__pycache__" in n or n.endswith(".pyc")
                    or ".git/" in n or ".DS_Store" in n or ".installed-by-" in n
                ]
                chk(not bad_paths, f"{zname}: zero plugins/work/cache/git entries", str(bad_paths[:3]))

                if kind in ("raiwork", "claude", "openai"):
                    user_mds = [n for n in names if n.startswith("skills/tun-") and n.endswith("/SKILL.md")]
                    dev_entries = [n for n in names if n.startswith("skills/dev/")]
                    chk(len(user_mds) == 11, f"{zname}: contains all 11 user skills", f"found {len(user_mds)}")
                    chk(len(dev_entries) == 0, f"{zname}: contains 0 dev skills", str(dev_entries[:3]))
                    chk(
                        "VERSION" in name_set and zf.read("VERSION").decode("utf-8") == f"{expected_version}\n",
                        f"{zname}: includes root VERSION file ({expected_version})",
                    )
                    missing_kept = [t for t in kept_tools if t not in name_set]
                    leaked_maint = [f"tools/{t}" for t in sorted(pkg.EXCLUDED_TOOL_FILES) if f"tools/{t}" in name_set]
                    chk(
                        not missing_kept
                        and not leaked_maint
                        and "templates/single-file-dashboard.html" in name_set
                        and "COPYING.ARTEFACT-EXCEPTION" in name_set
                        and not any(n.startswith("tools/hooks/") for n in names),
                        f"{zname}: keeps runtime tools (incl. skill_frontmatter/tree_scan/artifact_upload) & excludes maintainer gates",
                        f"missing={missing_kept}, leaked={leaked_maint}",
                    )
                    tun_mode = (zf.getinfo("tools/tun.py").external_attr >> 16) & 0o777
                    lic_mode = (zf.getinfo("LICENSE").external_attr >> 16) & 0o777
                    chk(tun_mode == 0o755 and lic_mode == 0o644,
                        f"{zname}: deterministic file permissions (0755 script, 0644 data)",
                        f"tun={oct(tun_mode)}, lic={oct(lic_mode)}")

                if kind == "raiwork":
                    m = json.loads(zf.read("manifest.json").decode("utf-8"))
                    chk(m.get("version") == expected_version and m.get("icon") == "cover.png",
                        f"{zname}: manifest.json version={expected_version} and icon=cover.png")
                    chk(m.get("name") == "tun",
                        f"{zname}: manifest.json name is 'tun' (RAIWork slug plugin/tun)",
                        f"name={m.get('name')!r}")
                    chk(zf.read("cover.png").startswith(PNG_MAGIC), f"{zname}: cover.png has PNG magic bytes")

                if kind == "dev-raiwork":
                    dev_mds = [n for n in names if n.startswith("skills/dev/") and n.endswith("/SKILL.md")]
                    user_entries = [n for n in names if n.startswith("skills/tun-")]
                    hidden_dirs = [n for n in names if ".claude-plugin" in n or ".codex-plugin" in n]
                    chk(len(dev_mds) == 6, f"{zname}: contains all 6 dev skills", f"found {len(dev_mds)}")
                    chk(len(user_entries) == 0, f"{zname}: contains 0 user skills", str(user_entries[:3]))
                    chk(len(hidden_dirs) == 0, f"{zname}: excludes hidden .claude-plugin/.codex-plugin dirs")
                    m = json.loads(zf.read("manifest.json").decode("utf-8"))
                    chk(m.get("name") == "tun-dev" and m.get("version") == expected_version and m.get("icon") == "cover.png",
                        f"{zname}: manifest.json normalized icon='cover.png' and version={expected_version}")
                    chk(zf.read("cover.png").startswith(PNG_MAGIC), f"{zname}: cover.png has PNG magic bytes")

                if kind == "claude":
                    m = json.loads(zf.read(".claude-plugin/plugin.json").decode("utf-8"))
                    chk(m.get("name") == "tun" and m.get("version") == expected_version
                        and bool(m.get("homepage")) and bool(m.get("repository")),
                        f"{zname}: .claude-plugin/plugin.json valid with homepage & repository")

                if kind == "openai":
                    portable = json.loads(zf.read("plugin.json").decode("utf-8"))
                    codex = json.loads(zf.read(".codex-plugin/plugin.json").decode("utf-8"))
                    chk(portable.get("$schema") == AGENT_PLUGIN_SCHEMA and portable.get("name") == "tun"
                        and portable.get("version") == expected_version,
                        f"{zname}: portable plugin.json carries Agent Plugins $schema and version {expected_version}")
                    chk(codex.get("name") == "tun" and codex.get("version") == expected_version,
                        f"{zname}: .codex-plugin/plugin.json compatibility copy valid")

        # ------------------------------------------------------------------
        # 5. Isolated runtime smoke test from extracted tun-claude ZIP
        # ------------------------------------------------------------------
        section("5. Runtime smoke test in completely isolated extracted bundle")
        extract_dir = tmp_path / "isolated_claude"
        extract_dir.mkdir()
        with zipfile.ZipFile(dist_a / f"tun-claude-{expected_version}.zip", "r") as zf:
            zf.extractall(extract_dir)

        r_shapes = subprocess.run(
            [sys.executable, "tools/tun.py", "shapes"],
            cwd=str(extract_dir),
            capture_output=True,
            text=True,
            timeout=30,
        )
        chk(r_shapes.returncode == 0, "extracted bundle: `python3 tools/tun.py shapes` exits 0", r_shapes.stderr.strip())
        chk("dashboard" in r_shapes.stdout and "register" in r_shapes.stdout and "map" in r_shapes.stdout,
            "extracted bundle: `tun.py shapes` discovers builders without repo checkout")

        r_help = subprocess.run(
            [sys.executable, "tools/tun.py", "build", "dashboard", "--help"],
            cwd=str(extract_dir),
            capture_output=True,
            text=True,
            timeout=30,
        )
        chk(r_help.returncode == 0, "extracted bundle: `python3 tools/tun.py build dashboard --help` exits 0",
            r_help.stderr.strip())
        chk("--dimension" in r_help.stdout and "--measure" in r_help.stdout,
            "extracted bundle: dashboard builder help renders cleanly")

        r_fb_ver = subprocess.run(
            [sys.executable, "-c", "import sys; sys.path.insert(0, 'tools'); import tun_feedback; print(tun_feedback.tun_version())"],
            cwd=str(extract_dir),
            capture_output=True,
            text=True,
            timeout=30,
        )
        chk(r_fb_ver.returncode == 0 and r_fb_ver.stdout.strip() == expected_version,
            f"extracted bundle: tun_feedback.tun_version() reads VERSION -> {expected_version}",
            f"rc={r_fb_ver.returncode}, out={r_fb_ver.stdout.strip()!r}, err={r_fb_ver.stderr.strip()}")

        sample_csv = extract_dir / "sample.csv"
        sample_csv.write_text("Region,Belop,Maaned\nNord,120,2026-01\nSor,80,2026-02\n", encoding="utf-8")
        out_html = extract_dir / "out.html"
        r_build = subprocess.run(
            [
                sys.executable, "tools/build_dashboard.py",
                "--data", str(sample_csv),
                "--title", "Isolated Smoke Test",
                "--dimension", "Region",
                "--measure", "Belop",
                "--time", "Maaned",
                "--source", "Synthetic smoke fixture",
                "--requested-by", "Test suite",
                "--out", str(out_html),
            ],
            cwd=str(extract_dir),
            capture_output=True,
            text=True,
            timeout=30,
        )
        chk(r_build.returncode == 0 and out_html.is_file() and out_html.stat().st_size > 1000,
            "extracted bundle: builds a self-contained dashboard with zero repo checkout",
            r_build.stderr.strip())

        # ------------------------------------------------------------------
        # 6. Mutation & regression controls (temp copies only, repo untouched)
        # ------------------------------------------------------------------
        section("6. Mutation controls & security/crasher regressions")

        # Baseline control: unmutated clone_validation_tree MUST pass cleanly!
        clean_clone = clone_validation_tree(tmp_path / "clean_clone")
        clean_ver, clean_errs = pkg.validate_repo(clean_clone)
        chk(clean_ver == expected_version and clean_errs == [],
            "baseline: unmutated clone_validation_tree() passes validate_repo cleanly",
            f"ver={clean_ver}, errs={clean_errs[:3]}")

        # M1: Version mismatch in .claude-plugin/plugin.json -> exit 2
        m1_repo = clone_validation_tree(tmp_path / "m1_version")
        claude_p = m1_repo / ".claude-plugin" / "plugin.json"
        claude_data = json.loads(claude_p.read_text(encoding="utf-8"))
        claude_data["version"] = "0.1.9"
        claude_p.write_text(json.dumps(claude_data, indent=2) + "\n", encoding="utf-8")
        rc_m1, _, err_m1 = call_main_inproc(["--repo", str(m1_repo), "--check-only"])
        chk(rc_m1 == 2 and "version disagreement" in err_m1.lower(),
            "M1: version mismatch in .claude-plugin/plugin.json refused (exit 2)",
            f"rc={rc_m1}, stderr={err_m1.strip()[:120]}")

        # M2: Missing cover.png -> exit 2
        m2_repo = clone_validation_tree(tmp_path / "m2_cover")
        (m2_repo / "plugin" / "cover.png").unlink()
        rc_m2, _, err_m2 = call_main_inproc(["--repo", str(m2_repo), "--check-only"])
        chk(rc_m2 == 2 and "cover.png" in err_m2,
            "M2: missing plugin/cover.png refused (exit 2)",
            f"rc={rc_m2}, stderr={err_m2.strip()[:120]}")

        # M3: Leaked plugins/eksempel/manifest.json inside a ZIP -> caught by verify_zip()
        m3_zip = tmp_path / "m3_leaked_eksempel.zip"
        clone_zip_with_extra(
            dist_a / f"tun-raiwork-{expected_version}.zip",
            m3_zip,
            "plugins/eksempel/manifest.json",
            b'{"id": "eksempel", "private": true}\n',
        )
        m3_errs = pkg.verify_zip(m3_zip, "raiwork", expected_version, private_plugins=["eksempel"])
        chk(bool(m3_errs) and any("plugins" in e or "eksempel" in e for e in m3_errs),
            "M3: leaked plugins/eksempel/manifest.json caught by verify_zip()",
            str(m3_errs[:3]))

        # M4: skills/dev/hotshot/SKILL.md leaked into a user ZIP -> caught by verify_zip()
        m4_zip = tmp_path / "m4_leaked_dev.zip"
        clone_zip_with_extra(
            dist_a / f"tun-claude-{expected_version}.zip",
            m4_zip,
            "skills/dev/hotshot/SKILL.md",
            b"---\nname: hotshot\ndescription: leaked\n---\n",
        )
        m4_errs = pkg.verify_zip(m4_zip, "claude", expected_version, private_plugins=["eksempel"])
        chk(bool(m4_errs) and any("dev" in e.lower() for e in m4_errs),
            "M4: skills/dev/hotshot/SKILL.md leaked into user ZIP caught by verify_zip()",
            str(m4_errs[:3]))

        # M5: Skill missing from plugin/manifest.json -> exit 2
        m5_repo = clone_validation_tree(tmp_path / "m5_missing_skill")
        rw_p = m5_repo / "plugin" / "manifest.json"
        rw_data = json.loads(rw_p.read_text(encoding="utf-8"))
        dropped = rw_data["contents"]["skills"].pop()
        rw_p.write_text(json.dumps(rw_data, indent=2) + "\n", encoding="utf-8")
        rc_m5, _, err_m5 = call_main_inproc(["--repo", str(m5_repo), "--check-only"])
        chk(rc_m5 == 2 and dropped["name"] in err_m5,
            f"M5: skill '{dropped['name']}' missing from plugin/manifest.json refused (exit 2)",
            f"rc={rc_m5}, stderr={err_m5.strip()[:120]}")

        # M6: Oversized (>= 20,000 bytes) markdown file under skills/ -> exit 2
        m6_repo = clone_validation_tree(tmp_path / "m6_oversized")
        (m6_repo / "skills" / "tun-help" / "bloat.md").write_bytes(b"x" * 20_000)
        rc_m6, _, err_m6 = call_main_inproc(["--repo", str(m6_repo), "--check-only"])
        chk(rc_m6 == 2 and "20000" in err_m6,
            "M6: >= 20,000-byte markdown under skills/ refused (exit 2)",
            f"rc={rc_m6}, stderr={err_m6.strip()[:120]}")

        # M7: Unquoted ': ' in SKILL.md frontmatter -> exit 2
        m7_repo = clone_validation_tree(tmp_path / "m7_frontmatter")
        bad_skill = m7_repo / "skills" / "tun-help" / "SKILL.md"
        bad_skill.write_text(
            f'---\nname: tun-help\ndescription: Broken: unquoted colon\nmetadata:\n  version: "{expected_version}"\n---\n# body\n',
            encoding="utf-8",
        )
        rc_m7, _, err_m7 = call_main_inproc(["--repo", str(m7_repo), "--check-only"])
        chk(rc_m7 == 2 and "': '" in err_m7,
            "M7: strict YAML frontmatter violation in SKILL.md refused (exit 2)",
            f"rc={rc_m7}, stderr={err_m7.strip()[:120]}")

        # M8: Marketplace relative path with '..' -> exit 2
        m8_repo = clone_validation_tree(tmp_path / "m8_traversal")
        mkt_p = m8_repo / ".claude-plugin" / "marketplace.json"
        mkt_data = json.loads(mkt_p.read_text(encoding="utf-8"))
        mkt_data["plugins"][0]["source"] = "./../outside"
        mkt_p.write_text(json.dumps(mkt_data, indent=2) + "\n", encoding="utf-8")
        rc_m8, _, err_m8 = call_main_inproc(["--repo", str(m8_repo), "--check-only"])
        chk(rc_m8 == 2 and ".." in err_m8,
            "M8: '..' path in .claude-plugin/marketplace.json refused (exit 2)",
            f"rc={rc_m8}, stderr={err_m8.strip()[:120]}")

        # M9: Audit-before-promote — failing audit leaves ZERO ZIPs and ZERO .tmp files in out_dir
        m9_out = tmp_path / "m9_atomic_out"
        orig_verify = pkg.verify_zip
        try:
            def _fail_third(zip_path, kind, version, **kwargs):
                if kind == "claude":
                    return ["injected audit failure on claude bundle"]
                return orig_verify(zip_path, kind, version, **kwargs)
            pkg.verify_zip = _fail_third  # type: ignore[assignment]
            rc_m9, _, err_m9 = call_main_inproc(["--repo", str(clean_clone), "--out-dir", str(m9_out)])
        finally:
            pkg.verify_zip = orig_verify  # type: ignore[assignment]
        leftovers = sorted(p.name for p in m9_out.iterdir()) if m9_out.exists() else []
        chk(rc_m9 == 2 and leftovers == [] and "audit failed" in err_m9.lower(),
            "M9: audit failure promotes ZERO ZIPs and cleans up all staged .tmp files",
            f"rc={rc_m9}, leftovers={leftovers}")

        # M10: Symlink inside skills/tun-help/ pointing to plugins/eksempel/manifest.json -> exit 2
        m10_repo = clone_validation_tree(tmp_path / "m10_symlink")
        os.symlink(
            m10_repo / "plugins" / "eksempel" / "manifest.json",
            m10_repo / "skills" / "tun-help" / "escape.json",
        )
        rc_m10, _, err_m10 = call_main_inproc(["--repo", str(m10_repo), "--check-only"])
        chk(rc_m10 == 2 and "symlink" in err_m10.lower(),
            "M10: symlink inside skills/ pointing to private plugin refused (exit 2)",
            f"rc={rc_m10}, stderr={err_m10.strip()[:120]}")

        # M11: Dangling symlink inside skills/tun-help/ -> clean exit 2 (no FileNotFoundError)
        m11_repo = clone_validation_tree(tmp_path / "m11_dangling")
        os.symlink(
            tmp_path / "does-not-exist-target.md",
            m11_repo / "skills" / "tun-help" / "dangling.md",
        )
        rc_m11, _, err_m11 = call_main_inproc(["--repo", str(m11_repo), "--check-only"])
        chk(rc_m11 == 2 and "symlink" in err_m11.lower(),
            "M11: dangling symlink inside skills/ refused cleanly without FileNotFoundError",
            f"rc={rc_m11}, stderr={err_m11.strip()[:120]}")

        # M12: Stray *.verify.png and *.xlsx inside skills/ -> refused (exit 2) & blocked in verify_zip
        m12_repo = clone_validation_tree(tmp_path / "m12_stray")
        (m12_repo / "skills" / "tun-help" / "shot.verify.png").write_bytes(PNG_MAGIC)
        (m12_repo / "skills" / "tun-help" / "leak.xlsx").write_bytes(b"PK\x03\x04")
        rc_m12, _, err_m12 = call_main_inproc(["--repo", str(m12_repo), "--check-only"])
        chk(rc_m12 == 2 and "shot.verify.png" in err_m12 and "leak.xlsx" in err_m12,
            "M12: stray *.verify.png and *.xlsx under skills/ refused (exit 2)",
            f"rc={rc_m12}, stderr={err_m12.strip()[:140]}")
        m12_zip = tmp_path / "m12_stray.zip"
        clone_zip_with_extra(dist_a / f"tun-claude-{expected_version}.zip", m12_zip, "skills/tun-help/x.verify.png", PNG_MAGIC)
        chk(bool(pkg.verify_zip(m12_zip, "claude", expected_version)),
            "M12b: verify_zip blocks stray *.verify.png inside archive")

        # M13: Hazardous --out-dir (regular file OR inside templates/) -> exit 2
        reg_file = tmp_path / "not_a_dir.txt"
        reg_file.write_text("hi\n", encoding="utf-8")
        rc_m13a, _, err_m13a = call_main_inproc(["--out-dir", str(reg_file)])
        chk(rc_m13a == 2 and "not a directory" in err_m13a.lower(),
            "M13a: --out-dir pointing to a regular file refused (exit 2)",
            f"rc={rc_m13a}, stderr={err_m13a.strip()[:120]}")

        rc_m13b, _, err_m13b = call_main_inproc(["--repo", str(clean_clone), "--out-dir", str(clean_clone / "templates" / "out")])
        chk(rc_m13b == 2 and "templates" in err_m13b.lower(),
            "M13b: --out-dir inside templates/ refused (exit 2)",
            f"rc={rc_m13b}, stderr={err_m13b.strip()[:120]}")

        # M14: SOURCE_DATE_EPOCH crashers -> clean exit 2 (no traceback)
        for bad_epoch, label in (
            ("abc", "non-integer 'abc'"),
            ("4354819200", "year 2108 overflow (4354819200)"),
            ("999999999999999999", "huge integer overflow"),
        ):
            rc_ep, _, err_ep = call_main_inproc(
                ["--check-only"],
                env_override={"SOURCE_DATE_EPOCH": bad_epoch},
            )
            chk(rc_ep == 2 and "Traceback" not in err_ep and "SOURCE_DATE_EPOCH" in err_ep,
                f"M14: SOURCE_DATE_EPOCH={label} exits 2 cleanly",
                f"rc={rc_ep}, stderr={err_ep.strip()[:120]}")

        # M15: Non-UTF-8 SKILL.md -> clean exit 2 (no UnicodeDecodeError traceback)
        m15_repo = clone_validation_tree(tmp_path / "m15_bad_utf8")
        (m15_repo / "skills" / "tun-help" / "SKILL.md").write_bytes(b"\xff\xfe\x80\x81")
        rc_m15, _, err_m15 = call_main_inproc(["--repo", str(m15_repo), "--check-only"])
        chk(rc_m15 == 2 and "utf-8" in err_m15.lower(),
            "M15: non-UTF-8 SKILL.md refused cleanly (exit 2)",
            f"rc={rc_m15}, stderr={err_m15.strip()[:120]}")

        # M16: Duplicate JSON key in manifest -> refused (exit 2)
        m16_repo = clone_validation_tree(tmp_path / "m16_dup_json")
        m16_p = m16_repo / ".claude-plugin" / "plugin.json"
        m16_text = m16_p.read_text(encoding="utf-8")
        m16_p.write_text(m16_text.replace('"name": "tun",', '"name": "tun",\n  "name": "tun",', 1), encoding="utf-8")
        rc_m16, _, err_m16 = call_main_inproc(["--repo", str(m16_repo), "--check-only"])
        chk(rc_m16 == 2 and "duplicate" in err_m16.lower(),
            "M16: duplicate JSON key in manifest refused cleanly (exit 2)",
            f"rc={rc_m16}, stderr={err_m16.strip()[:120]}")

        # M17: Claude plugin.json with skills=["."] (missing ./) or ["../outside"] -> exit 2
        for bad_skills, tag in ((["."], '["."]'), (["../outside"], '["../outside"]')):
            m17_repo = clone_validation_tree(tmp_path / f"m17_claude_skills_{len(bad_skills[0])}")
            dev_cp = m17_repo / "skills" / "dev" / ".claude-plugin" / "plugin.json"
            dev_cd = json.loads(dev_cp.read_text(encoding="utf-8"))
            dev_cd["skills"] = bad_skills
            dev_cp.write_text(json.dumps(dev_cd, indent=2) + "\n", encoding="utf-8")
            rc_m17, _, err_m17 = call_main_inproc(["--repo", str(m17_repo), "--check-only"])
            chk(rc_m17 == 2 and "skills" in err_m17.lower(),
                f"M17: Claude plugin.json skills={tag} refused (exit 2)",
                f"rc={rc_m17}, stderr={err_m17.strip()[:120]}")

        # M18: Invariant 1 — synthetic private plugin discovered & blocked; Norwegian 'eksempel' filename NOT falsely rejected
        m18_repo = clone_validation_tree(tmp_path / "m18_synthetic_private")
        acme_dir = m18_repo / "plugins" / "acme-secret"
        acme_dir.mkdir(parents=True)
        (acme_dir / "manifest.json").write_text(
            json.dumps({"id": "acme-secret", "private": True}, indent=2) + "\n",
            encoding="utf-8",
        )
        m18_report = pkg.inspect_repo(m18_repo)
        chk("acme-secret" in m18_report["private_plugins"] and not m18_report["errors"],
            "M18a: inspect_repo discovers synthetic private plugin 'acme-secret'",
            str(m18_report["private_plugins"]))

        m18_leak_zip = tmp_path / "m18_acme_leak.zip"
        clone_zip_with_extra(
            dist_a / f"tun-claude-{expected_version}.zip",
            m18_leak_zip,
            "acme-secret/palette.css",
            b":root { --brand: #123456; }\n",
        )
        m18_leak_errs = pkg.verify_zip(
            m18_leak_zip, "claude", expected_version, private_plugins=m18_report["private_plugins"]
        )
        chk(bool(m18_leak_errs) and any("acme-secret" in e for e in m18_leak_errs),
            "M18b: verify_zip refuses leaked synthetic private plugin 'acme-secret'",
            str(m18_leak_errs[:3]))

        m18_nor_zip = tmp_path / "m18_norwegian_eksempel.zip"
        clone_zip_with_extra(
            dist_a / f"tun-claude-{expected_version}.zip",
            m18_nor_zip,
            "skills/tun-help/eksempel-guide.md",
            b"# Eksempel guide\n",
        )
        m18_nor_errs = pkg.verify_zip(
            m18_nor_zip, "claude", expected_version, private_plugins=["eksempel"]
        )
        chk(m18_nor_errs == [],
            "M18c: normal Norwegian filename containing 'eksempel' outside plugins/ is NOT falsely rejected",
            str(m18_nor_errs[:3]))

        # M19: verify_zip structural & isolation mutations
        dev_zip = dist_a / f"tun-dev-raiwork-{expected_version}.zip"

        # 19a: duplicate ZIP entry
        m19_dup = tmp_path / "m19_dup.zip"
        clone_zip_with_extra(dev_zip, m19_dup, "LICENSE", b"dup\n")
        m19_dup_errs = pkg.verify_zip(m19_dup, "dev-raiwork", expected_version)
        chk(any("duplicate" in e.lower() for e in m19_dup_errs),
            "M19a: verify_zip catches duplicate ZIP member", str(m19_dup_errs[:2]))

        # 19b: traversal & non-portable paths (.., /, \, C:/, ./)
        for bad_arc, tag in (
            ("../escape.txt", "'..' traversal"),
            ("/etc/abs.txt", "leading '/'"),
            ("skills\\win.txt", "backslash"),
            ("C:/drive.txt", "Windows drive prefix"),
            ("./dot.txt", "leading './'"),
        ):
            m19_p = tmp_path / f"m19_path_{abs(hash(bad_arc))}.zip"
            clone_zip_with_extra(dev_zip, m19_p, bad_arc, b"x")
            errs_p = pkg.verify_zip(m19_p, "dev-raiwork", expected_version)
            chk(bool(errs_p), f"M19b: verify_zip refuses unsafe path ({tag})", str(errs_p[:2]))

        # 19c: bad PNG magic bytes in cover.png
        m19_png = tmp_path / "m19_bad_png.zip"
        clone_zip_with_extra(dev_zip, m19_png, "cover.png", b"NOT_A_PNG_FILE", replace=True)
        m19_png_errs = pkg.verify_zip(m19_png, "dev-raiwork", expected_version)
        chk(any("png" in e.lower() for e in m19_png_errs),
            "M19c: verify_zip catches bad PNG magic bytes in cover.png", str(m19_png_errs[:2]))

        # 19d: user skill leaked into dev-raiwork ZIP
        m19_uind = tmp_path / "m19_user_in_dev.zip"
        clone_zip_with_extra(
            dist_a / f"tun-dev-raiwork-{expected_version}.zip",
            m19_uind,
            "skills/tun-help/SKILL.md",
            b"---\nname: tun-help\ndescription: leaked\n---\n",
        )
        m19_uind_errs = pkg.verify_zip(m19_uind, "dev-raiwork", expected_version)
        chk(any("user skill" in e.lower() or "non-dev" in e.lower() for e in m19_uind_errs),
            "M19d: verify_zip catches user skill leaked into dev-raiwork ZIP", str(m19_uind_errs[:2]))

        # 19e: hidden .claude-plugin/ leaked into dev-raiwork ZIP
        m19_hid = tmp_path / "m19_hidden_in_dev.zip"
        clone_zip_with_extra(
            dist_a / f"tun-dev-raiwork-{expected_version}.zip",
            m19_hid,
            "skills/dev/.claude-plugin/plugin.json",
            b"{}\n",
        )
        m19_hid_errs = pkg.verify_zip(m19_hid, "dev-raiwork", expected_version)
        chk(any("hidden plugin" in e.lower() for e in m19_hid_errs),
            "M19e: verify_zip catches hidden .claude-plugin/ leaked into dev-raiwork ZIP", str(m19_hid_errs[:2]))

        # 19f: extra non-tun-* skill (skills/rogue/SKILL.md) leaked into user ZIP
        m19_rogue = tmp_path / "m19_rogue_skill.zip"
        clone_zip_with_extra(
            dist_a / f"tun-claude-{expected_version}.zip",
            m19_rogue,
            "skills/rogue/SKILL.md",
            b"---\nname: rogue\ndescription: leaked\n---\n",
        )
        m19_rogue_errs = pkg.verify_zip(m19_rogue, "claude", expected_version)
        chk(any("non-user" in e.lower() for e in m19_rogue_errs),
            "M19f: verify_zip catches extra skills/rogue/SKILL.md leaked into user ZIP", str(m19_rogue_errs[:2]))

        # 19g: stray tools/ leaked into dev-raiwork ZIP
        m19_tools = tmp_path / "m19_tools_in_dev.zip"
        clone_zip_with_extra(
            dist_a / f"tun-dev-raiwork-{expected_version}.zip",
            m19_tools,
            "tools/tun.py",
            b"#!/usr/bin/env python3\n",
        )
        m19_tools_errs = pkg.verify_zip(m19_tools, "dev-raiwork", expected_version)
        chk(any("tools/templates" in e.lower() for e in m19_tools_errs),
            "M19g: verify_zip catches stray tools/ leaked into dev-raiwork ZIP", str(m19_tools_errs[:2]))

        # M20: RAIWork derives the marketplace slug from manifest.json "name"; any other user name
        # (e.g. the v0.2.0 'tun-standalone-artefacts') would create a duplicate of live plugin/tun.
        wrong_user_name = "tun-standalone-artefacts"

        m20_repo = clone_validation_tree(tmp_path / "m20_wrong_name")
        m20_p = m20_repo / "plugin" / "manifest.json"
        m20_data = json.loads(m20_p.read_text(encoding="utf-8"))
        m20_data["name"] = wrong_user_name
        m20_p.write_text(json.dumps(m20_data, indent=2) + "\n", encoding="utf-8")
        rc_m20, _, err_m20 = call_main_inproc(["--repo", str(m20_repo), "--check-only"])
        chk(rc_m20 == 2 and err_m20.strip().splitlines() == [
                "error: plugin/manifest.json: 'name' must be 'tun' (RAIWork derives the marketplace slug "
                f"plugin/tun from it), got {wrong_user_name!r}",
                "error: pre-flight validation failed with 1 error(s)",
            ],
            f"M20a: source plugin/manifest.json name {wrong_user_name!r} is the ONLY preflight refusal (exit 2)",
            f"rc={rc_m20}, stderr={err_m20.strip()[:300]}")

        m20_dev_repo = clone_validation_tree(tmp_path / "m20_wrong_dev_name")
        m20_dev_p = m20_dev_repo / "plugin" / "dev" / "manifest.json"
        m20_dev_data = json.loads(m20_dev_p.read_text(encoding="utf-8"))
        m20_dev_data["name"] = "tun-dev-renamed"
        m20_dev_p.write_text(json.dumps(m20_dev_data, indent=2) + "\n", encoding="utf-8")
        rc_m20d, _, err_m20d = call_main_inproc(["--repo", str(m20_dev_repo), "--check-only"])
        chk(rc_m20d == 2 and err_m20d.strip().splitlines() == [
                "error: plugin/dev/manifest.json: 'name' must be 'tun-dev' (RAIWork derives the marketplace slug "
                "plugin/tun-dev from it), got 'tun-dev-renamed'",
                "error: pre-flight validation failed with 1 error(s)",
            ],
            "M20b: source plugin/dev/manifest.json name 'tun-dev-renamed' is the ONLY preflight refusal (exit 2)",
            f"rc={rc_m20d}, stderr={err_m20d.strip()[:300]}")

        m20_zip = tmp_path / "m20_wrong_name_raiwork.zip"
        raiwork_zip = dist_a / f"tun-raiwork-{expected_version}.zip"
        with zipfile.ZipFile(raiwork_zip, "r") as zin:
            wrong_manifest = json.loads(zin.read("manifest.json").decode("utf-8"))
        wrong_manifest["name"] = wrong_user_name
        clone_zip_with_extra(
            raiwork_zip,
            m20_zip,
            "manifest.json",
            (json.dumps(wrong_manifest, indent=2) + "\n").encode("utf-8"),
            replace=True,
        )
        m20_zip_errs = pkg.verify_zip(m20_zip, "raiwork", expected_version, private_plugins=["eksempel"])
        chk(m20_zip_errs == [f"{m20_zip.name}: manifest.json name must be 'tun', got {wrong_user_name!r}"],
            f"M20c: built RAIWork ZIP with manifest name {wrong_user_name!r} refused by verify_zip for the name alone",
            str(m20_zip_errs[:3]))

    print()
    if FAILURES:
        print(f"✗ FAIL: {len(FAILURES)} of {CHECKS} checks failed")
        for f in FAILURES:
            print(f"  - {f}")
        return 1
    print(f"✓ PASS: {CHECKS} of {CHECKS} checks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
