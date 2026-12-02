#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every source file states its AGPL licence, and every Artefact Runtime file states the Exception."""
from __future__ import annotations

import os, pathlib, subprocess, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import ROOT as REPO, Suite  # noqa: E402


def is_runtime(rel: str) -> bool:
    name = rel.rsplit("/", 1)[-1]
    return ((rel.startswith("templates/") and name.endswith(".html")) or name.endswith((".css", ".template.html"))
            or name in ("tun_tokens.py", "tun_brand.py") or (name.endswith(".py") and name.startswith("build")))


def is_source(rel: str) -> bool:
    return rel.endswith(".py") or rel.startswith("tools/hooks/") or is_runtime(rel)


def head(rel: str) -> str:
    return "\n".join((REPO / rel).read_text("utf-8").splitlines()[:15])


def main() -> int:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    files = [f for f in subprocess.run(["git", "-C", str(REPO), "ls-files"], capture_output=True, text=True, check=True, env=env).stdout.split()
             if not f.startswith("internal/")]
    sources = [f for f in files if is_source(f)]
    runtime = [f for f in sources if is_runtime(f)]
    published = (REPO / "LICENSE").is_file() and (REPO / "COPYING.ARTEFACT-EXCEPTION").is_file() and not (REPO / "internal").is_dir()
    flag = os.environ.get("TUN_REQUIRE_HEADERS")
    if flag == "0" or (flag != "1" and not published):
        print(f"SKIP ({len(sources)} source, {len(runtime)} runtime; tree not published)")
        return 0
    s = Suite()
    s.chk(len(sources) > 40 and len(runtime) > 15, "scope is not empty")
    s.eq("every source carries AGPL SPDX", [f for f in sources if "SPDX-License-Identifier: AGPL-3.0-or-later" not in head(f)], [])
    s.eq("every source names copyright holder", [f for f in sources if "Copyright (C) 2026 " not in head(f)], [])
    s.eq("every runtime states Exception + condition",
         [f for f in runtime if "Artefact Exception v1.1" not in head(f) or "Origin Notice is preserved" not in head(f)], [])
    built = [f for f in files if f.endswith(".html") and not f.startswith("templates/") and "/vendor/" not in f and not f.endswith(".template.html")]
    s.chk(len(built) >= 10, "built examples found")
    s.eq("every built example carries runtime header",
         [f for f in built if "Artefact Exception v1.1" not in head(f) or "SPDX-License-Identifier: AGPL-3.0-or-later" not in head(f)], [])
    s.eq("toolkit files do not claim Exception",
         [f for f in sources if not is_runtime(f) and "part of its Artefact Runtime" in head(f)], [])
    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
