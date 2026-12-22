#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""test_i18n.py: every builder speaks `--lang en|nb`, and `nb` is pinned."""
from __future__ import annotations

import hashlib
import os
import pathlib
import re
import shutil
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import ROOT, RunResult, Suite, call_builder  # noqa: E402
import i18n  # noqa: E402

TEMPLATES, EX, FX = ROOT / "templates", ROOT / "examples", ROOT / "tests" / "fixtures"
CSV, SPEC = EX / "01-hello-dashboard" / "salgsdata.csv", EX / "23-process-diagram" / "tun-workflow.process.txt"
SURVEY_CSV, REGISTER_CSV = EX / "27-survey-board" / "survey.csv", EX / "32-rows-register" / "avvik.csv"
TIMELINE_INPUT, DIST_INPUT = EX / "35-timeline" / "milepaeler.csv", EX / "38-distribution" / "saksbehandlingstid.csv"
SCORE_INPUT, INDEX_INPUT = EX / "39-scorecard" / "manedstall.csv", EX / "32-rows-register" / "register.html"
FX_CSV, FX_SURVEY_CSV, FX_SPEC = FX / "i18n-sales-en.txt", FX / "i18n-survey-en.txt", FX / "i18n-process-en.process.txt"

EPOCH = "1767323045"
DASH, CUBE, PROC, DECK = "build_dashboard.py", "build_cube_dashboard.py", "build_process_diagram.py", "build_slide_deck.py"
SURVEY, REGISTER, COMPARE, INDEX = "build_survey_dashboard.py", "build_register.py", "build_comparison.py", "build_index.py"
DIST, SCORE, TIMELINE = "build_distribution.py", "build_scorecard.py", "build_timeline.py"
SALES = ["--title", "Salg per region og produkt 2026", "--dimension", "Produkt", "--measure", "Belop", "--time", "Maaned", "--requested-by", "Prosjekteier"]
FX_SALES = ["--title", "Sales by region and product 2026", "--dimension", "Product", "--measure", "Amount", "--time", "Month", "--requested-by", "The sales team", "--source", "Made-up example data"]
DASH_T, CUBE_T, SURVEY_T, REGISTER_T, FB = ["single-file-dashboard"], ["cube-dashboard"], ["survey-dashboard"], ["register"], ["_feedback-link"]

CASES = {
    "dash-bundled": (DASH, CSV, SALES + ["--filters", "Region,Produkt,Kanal", "--out", "{out}/dash-bundled.html"], ["dash-bundled.html"], DASH_T),
    "dash-paired": (DASH, CSV, SALES + ["--filters", "Region,Produkt,Kanal", "--mode", "paired", "--out", "{out}/paired/dash.html"], ["paired/dash.html", "paired/data.js"], DASH_T),
    "dash-feedback": (DASH, CSV, SALES + ["--feedback-to", "hei@example.org", "--out", "{out}/dash-feedback.html"], ["dash-feedback.html"], DASH_T + FB),
    "cube": (CUBE, CSV, ["--dims", "Region,Produkt,Kanal", "--time", "Maaned", "--measures", "Belop:sum:kr,Antall:sum", "--title", "Transaksjonsoversikt", "--requested-by", "Analyseteamet", "--out", "{out}/cube.html"], ["cube.html"], CUBE_T),
    "cube-feedback": (CUBE, CSV, ["--dims", "Region,Produkt", "--time", "Maaned", "--measures", "Belop:sum,Antall:sum", "--title", "Transaksjonsoversikt", "--requested-by", "Analyseteamet", "--feedback-to", "https://example.org/org/repo/issues/new", "--out", "{out}/cube-feedback.html"], ["cube-feedback.html"], CUBE_T + FB),
    "process": (PROC, SPEC, ["{in}", "--out", "{out}/process.html"], ["process.html"], ["process-diagram"]),
    "fx-dash": (DASH, FX_CSV, FX_SALES + ["--filters", "Region,Product,Channel", "--feedback-to", "hei@example.org", "--out", "{out}/fx-dash.html"], ["fx-dash.html"], DASH_T + FB),
    "fx-dash-paired": (DASH, FX_CSV, FX_SALES + ["--mode", "paired", "--out", "{out}/fxp/dash.html"], ["fxp/dash.html", "fxp/data.js"], DASH_T),
    "fx-dash-notime": (DASH, FX_CSV, ["--title", "Sales", "--dimension", "Product", "--measure", "Amount", "--out", "{out}/fx-dash-notime.html"], ["fx-dash-notime.html"], DASH_T),
    "fx-cube": (CUBE, FX_CSV, ["--dims", "Region,Product,Channel", "--time", "Month", "--measures", "Amount:sum:kr,Count:sum", "--title", "Sales", "--requested-by", "The sales team", "--feedback-to", "https://example.org/org/repo/issues/new", "--out", "{out}/fx-cube.html"], ["fx-cube.html"], CUBE_T + FB),
    "fx-process": (PROC, FX_SPEC, ["{in}", "--out", "{out}/fx-process.html"], ["fx-process.html"], ["process-diagram"]),
    "fx-deck": (DECK, None, ["--out", "{out}/fx-deck.html"], ["fx-deck.html"], ["portable-slide-deck"]),
    "survey": (SURVEY, SURVEY_CSV, ["--data", "{in}", "--title", "Arbeidsmiljo 2026", "--segments", "Enhet,Rolle", "--requested-by", "HR", "--out", "{out}/survey.html"], ["survey.html"], SURVEY_T),
    "register": (REGISTER, REGISTER_CSV, ["--data", "{in}", "--title", "Avvik 2026", "--columns", "Saksnummer,Enhet,Status,Dager", "--numeric", "Dager", "--sort", "Dager", "--desc", "--requested-by", "Kvalitet", "--out", "{out}/register.html"], ["register.html"], REGISTER_T),
    "fx-survey": (SURVEY, FX_SURVEY_CSV, ["--data", "{in}", "--title", "Working environment 2026", "--segments", "Department,Job", "--question-col", "Question", "--answer-col", "Answer", "--requested-by", "HR", "--source", "Made-up example answers", "--feedback-to", "hei@example.org", "--out", "{out}/fx-survey.html"], ["fx-survey.html"], SURVEY_T + FB),
    "timeline": (TIMELINE, TIMELINE_INPUT, ["--data", "{in}", "--title", "Milepaeler", "--no-today", "--source", "Syntetisk eksempeldata", "--requested-by", "Programmet", "--out", "{out}/timeline.html"], ["timeline.html"], ["timeline"]),
    "index": (INDEX, INDEX_INPUT, ["--dir", "{out}/_in", "--title", "Oversikt", "--requested-by", "Innsikt", "--out", "{out}/index.html"], ["index.html"], ["index"]),
    "scorecard": (SCORE, SCORE_INPUT, ["--data", "{in}", "--title", "Manedsrapport", "--requested-by", "Kvalitet", "--green-at", "1.0", "--amber-at", "0.95", "--out", "{out}/scorecard.html"], ["scorecard.html"], ["scorecard"]),
    "distribution": (DIST, DIST_INPUT, ["--data", "{in}", "--measure-col", "Dager", "--group-col", "Enhet", "--title", "Saksbehandlingstid per enhet", "--requested-by", "Fagavdelingen", "--source", "Syntetisk eksempeldata", "--out", "{out}/distribution.html"], ["distribution.html"], ["distribution"]),
    "compare": (COMPARE, REGISTER_CSV, ["--before", "{in}", "--after", "{in}", "--key", "Enhet", "--value", "Belop", "--title", "Avvik per enhet", "--requested-by", "Kvalitet", "--out", "{out}/compare.html"], ["compare.html"], ["compare-dashboard"]),
}

BASELINE = {
    # 2026-12-10: re-pinned 13 hashes for P0 template fixes (parseNum/parseCSV, currentColor select chevrons,
    # register dark hover, sticky table-wrap override, chart ARIA).
    "dash-bundled/dash-bundled.html": "bc72bc650b49312384cc99e6f04dfcb11e19352a4ca50f8d2687c82495f06ba6",
    "dash-paired/paired/dash.html": "bb1212cf4bc9ba07de7170b5444012d6b094b3b4afaa9b84a120df5c80cdd23a",
    "dash-paired/paired/data.js": "35713a604fb90dd269c35b033e73054f6e4353f43ab7f381ef051e7d20dab78a",
    "dash-feedback/dash-feedback.html": "e887213cfd1d3c0503d0fbb42fc157eee5cdf8ca80eaa55655e478f0980e3f59",
    # 2026-12-22: Wave 1B (#63, #65, #66) — cube CSV 6-col header + button chips + semantic gridline,
    # slide-deck #rail spacing + button rail + :focus-visible, survey stacked-bar gap + cross_filtered wording.
    "cube/cube.html": "d996524b2140b5f72f7c6cd1b79a2edda7146b088523ab514dee05bd8aad807b",
    "cube-feedback/cube-feedback.html": "3929cf8d605f50c9154f00abafb3e6d231af79d69a224d5df11a3752775a3ba0",
    "process/process.html": "3112b3d1ccda91d7e0fb253700f6577af964ccc7b29f225f11b9b77405d3e422",
    "fx-dash/fx-dash.html": "4681c70d24d207458f3ec6d0f2012c0e83a17431e94d47e2cf4ae3fd892e48cb",
    "fx-dash-paired/fxp/dash.html": "d76e0c0dbbf73b48537a3448792d988371b480c5e0d09cf1ae313fc3db274452",
    "fx-dash-paired/fxp/data.js": "b780577d6b85764ed4e15a5de4d81bdcdafca25565bbfe7521276ab5efdf4ecd",
    "fx-dash-notime/fx-dash-notime.html": "ad814dfb3d3c0a66cd9547de38e644056edbd7a74102bd102dd5b44a626710e9",
    "fx-cube/fx-cube.html": "e601f1486f59582a126a2c423c05bf2281e3489a8dfec9e7f9dc513b50c3e4e1",
    "fx-process/fx-process.html": "e3fe3d7851c2ef22a57a9a5dc1fa152b1c040c0196c695869a4b980961c4bf94",
    "fx-deck/fx-deck.html": "9027d87131a275b9a17be05da48ba019342fce77120a9cac18210c08c4b82bda",
    "survey/survey.html": "f2a73d8ef4a83829d2ad9f9b960626e4abca2f08dc10e7cadce53d15fea987d1",
    "register/register.html": "14465023e9f448015b0c87ad562b68a522495aa8cc95dd038727fc075d4f7a3f",
    "fx-survey/fx-survey.html": "932d1e2c5659973fed09af7ffa88f703c63d4424091242368c5369b91dbc5c61",
    # 2026-12-12: re-pinned 3 static-page.html hashes (timeline, scorecard, distribution) after moving
    # {{SHAPE_CSS}} before @media screen dark-mode and @media print in templates/static-page.html.
    "timeline/timeline.html": "63f534e65b65175c7c28a8ffbc3ac53437af610022ca792611e633f4be3dc704",
    "index/index.html": "1d35c55136a1b5afc598c24128c809566cafe79b6fabcc33a94b516364dd7263",
    "scorecard/scorecard.html": "eca0ae826bf85fe34bbb15947f0f509b0a230db79a8f880ee721d26537c96b26",
    "distribution/distribution.html": "9d95f6c0f06c9ec413597345fde94015552c78838f7b03db2b2198215999f602",
    "compare/compare.html": "c74f37cffc68745c67ef46c3b5d5fe53a2f21365d9ca37db317af50a9906927a",
}

FORBIDDEN_IN_EN = ("'", '"', "\\", "`", "${")
NORWEGIAN_LETTERS = re.compile("[æøåÆØÅ]")
ALSO_ENGLISH = {"over"}
IDENTIFIERS = re.compile(r'\b(?:id|for|aria-controls|aria-labelledby)="[^"]*"')
sha = lambda blob: hashlib.sha256(blob).hexdigest()


def build_case(name: str, out: pathlib.Path, lang: str | None, *, extra_env: dict | None = None, check: bool = True):
    builder, source, args, files, _tables = CASES[name]
    out.mkdir(parents=True, exist_ok=True)
    data = out / "_in" / (source.name if source else "none")
    if source:
        data.parent.mkdir(exist_ok=True); shutil.copyfile(source, data); os.utime(data, (int(EPOCH), int(EPOCH)))
    argv = [a.replace("{out}", str(out)).replace("{in}", str(data)) for a in args]
    if builder in (DASH, CUBE):
        argv = ["--data", str(data), *argv]
    if lang:
        argv += ["--lang", lang]
    try:
        r = call_builder(builder, argv, epoch=EPOCH, extra_env=extra_env)
    except Exception as exc:
        if check:
            raise
        return {}, RunResult(1, "", str(exc))
    if r.returncode != 0:
        if check:
            raise SystemExit(f"{name} ({lang}): builder failed\n{r.stderr[-1500:]}")
        return {}, r
    return {f: (out / f).read_bytes() for f in files}, r


def table_problems(directory: pathlib.Path) -> list[str]:
    problems = []
    for p in sorted(directory.glob("*.strings")):
        tables = i18n.parse(p.read_text("utf-8"), p.name)
        problems += [f"{p.name}: no [{l}] section" for l in i18n.LANGS if l not in tables]
        if all(l in tables for l in i18n.LANGS):
            problems += [f"{p.name}: {k} only in {'nb' if k in tables['nb'] else 'en'}" for k in sorted(set(tables["nb"]) ^ set(tables["en"]))]
    return problems


def en_problems(html_text: str, tables: list[str]) -> tuple[list[str], int]:
    problems, looked, cleaned = [], 0, IDENTIFIERS.sub("", html_text)
    if m := NORWEGIAN_LETTERS.search(cleaned):
        problems.append(f"letter {m.group()!r} on line {cleaned.count(chr(10), 0, m.start()) + 1}")
    for name in tables:
        t = i18n.load_all(name)
        for key, nb_v in t["nb"].items():
            for frag in (f.strip() for f in re.split(r"\{[a-z]+\}", nb_v)):
                if len(frag) >= 3 and frag not in t["en"][key] and frag not in ALSO_ENGLISH:
                    looked += 1
                    if re.search(r"(?<![\w])" + re.escape(frag) + r"(?![\w])", cleaned):
                        problems.append(f"nb text from {name}.{key}: {frag!r}")
    return problems, looked


def run(work: pathlib.Path) -> int:
    s = Suite()
    names = sorted(p.stem for p in i18n.DIR.glob("*.strings"))
    s.chk(bool(names), "there are strings tables")
    nkeys = sum(len(i18n.load(n, "nb")) for n in names)
    probs = table_problems(i18n.DIR)
    s.chk(not probs and nkeys > 0, "every key exists in both nb and en", "; ".join(probs))

    used_bad, tokens = [], 0
    for p in sorted(TEMPLATES.glob("*.html")):
        if not (keys := i18n.keys_used(p.read_text("utf-8"))):
            continue
        if not i18n.path_for(p.stem).exists():
            used_bad.append(f"{p.name}: has tokens, no table"); continue
        tokens += len(keys)
        used_bad += [f"{p.name}: {{{{T:{k}}}}} not in table" for k in sorted(keys - set(i18n.load(p.stem, "nb")))]
    s.chk(not used_bad and tokens > 0, "every {{T:key}} in a template exists in its table", "; ".join(used_bad))

    code = "\n".join(p.read_text("utf-8") for p in (ROOT / "tools").glob("*.py"))
    unused = [f"{n}.{k}" for n in names for txt in ((TEMPLATES / f"{n}.html").read_text("utf-8") if (TEMPLATES / f"{n}.html").exists() else "" + code,)
              for k in i18n.load(n, "nb") if not any(tok in (txt + code) for tok in (f"{{{{T:{k}}}}}", f'"{k}"', f"'{k}'", f'"{re.sub(r"_(one|other)$", "", k)}"', f"'{re.sub(r'_(one|other)$', '', k)}'"))]
    s.chk(not unused, "every key is used by a template or builder", ", ".join(unused))
    bad_chars = [f"{n}.{k}" for n in names for k, v in i18n.load(n, "en").items() if any(c in v for c in FORBIDDEN_IN_EN)]
    s.chk(not bad_chars, "no en value holds forbidden JS/HTML chars", ", ".join(bad_chars))

    nb = {c: build_case(c, work / "nb" / c, "nb")[0] for c in CASES}
    en = {c: build_case(c, work / "en" / c, "en")[0] for c in CASES}
    s.chk(all(nb.values()) and all(en.values()), "every builder builds with --lang nb and --lang en")
    s.chk(build_case("dash-bundled", work / "default", None)[0] == nb["dash-bundled"], "no --lang means nb")
    drift = [f"{c}/{rel}" for c, files in nb.items() for rel, blob in files.items() if BASELINE.get(f"{c}/{rel}") != sha(blob)]
    s.chk(not drift, "nb build equals baseline sha256", ", ".join(drift))

    bad, looked_total = [], 0
    for c, files in ((c, f) for c, f in en.items() if c.startswith("fx-")):
        for rel, blob in files.items():
            txt = blob.decode("utf-8"); ps, lk = en_problems(txt, CASES[c][4]); looked_total += lk
            if rel.endswith(".html") and '<html lang="en">' not in txt:
                ps.append('no <html lang="en">')
            bad += [f"{c}/{rel}: {p}" for p in ps]
    s.chk(not bad and looked_total > 0, "en pages: lang=en, no æøåÆØÅ, no nb strings", "; ".join(bad[:6]))
    differ = sum(1 for c in en if c.startswith("fx-") for f in en[c] if en[c][f] != nb[c][f])
    want_diff = sum(1 for c in en if c.startswith("fx-") for f in en[c] if not f.endswith("data.js"))
    s.eq("en differs from nb in every fx page", differ, want_diff)

    # 5. mutations
    broken = work / "broken"; shutil.copytree(i18n.DIR, broken)
    victim = broken / "single-file-dashboard.strings"; orig = victim.read_text("utf-8")
    head, tail = orig.split("[en]", 1)
    victim.write_text(head + "[en]" + tail.replace("\nreset = Reset\n", "\n", 1), "utf-8")
    seen = table_problems(broken)
    s.chk(len(seen) == 1 and "reset only in nb" in seen[0], "deleted en key reported by table check", "; ".join(seen))
    _, r = build_case("fx-dash", work / "mut-build", "en", extra_env={"TUN_I18N_DIR": str(broken)}, check=False)
    s.chk(r.returncode != 0 and "reset" in r.stderr, "deleted en key stops en build", r.stderr[-200:])
    for tag, old_s, new_s, needle, label in (
        ("mut-nb", "reset = Reset\n", "reset = Nullstill\n", "reset", "nb string pasted into en flagged"),
        ("mut-letter", "reset = Reset\n", "reset = Reset på\n", "letter", "å pasted into en flagged"),
    ):
        victim.write_text(orig.replace(old_s, new_s, 1), "utf-8")
        built, _ = build_case("fx-dash", work / tag, "en", extra_env={"TUN_I18N_DIR": str(broken)})
        ps, _ = en_problems(built["fx-dash.html"].decode("utf-8"), DASH_T + FB)
        s.chk(len(ps) == 1 and needle in ps[0], label, "; ".join(ps))
    victim.write_text(orig.replace("reset = Nullstill\n", "reset = Nullstill!\n", 1), "utf-8")
    built, _ = build_case("fx-dash", work / "mut-frozen", "nb", extra_env={"TUN_I18N_DIR": str(broken)})
    s.chk(sha(built["fx-dash.html"]) != BASELINE["fx-dash/fx-dash.html"], "changed nb string breaks frozen hash")

    # 6. adversarial slots/tokens stay literal
    adv = work / "adv"; adv.mkdir(); evil = "{{T:reset}} {n} {measure} {dimension} {rows}"
    slot_csv, name_csv = adv / "slot.csv", adv / "source-{rows}.csv"
    slot_csv.write_text("Month,Product,{dimension}\n2026-01,Loans,10\n2026-02,Cards,20\n", "utf-8")
    name_csv.write_text("Month,Product,Amount\n2026-01,Loans,10\n2026-02,Cards,20\n", "utf-8")
    d_out, c_out = adv / "slot-dash.html", adv / "slot-cube.html"
    call_builder(DASH, ["--data", str(slot_csv), "--title", evil, "--dimension", "Product", "--measure", "{dimension}", "--time", "Month", "--lang", "en", "--out", str(d_out)], epoch=EPOCH)
    call_builder(CUBE, ["--data", str(name_csv), "--dims", "Product", "--time", "Month", "--measures", "Amount:sum", "--title", evil, "--lang", "en", "--out", str(c_out)], epoch=EPOCH)
    s.chk("{dimension} by Product" in d_out.read_text("utf-8") and evil in d_out.read_text("utf-8"), "adversarial {dimension} and {{T:reset}} stay literal in dashboard")
    s.chk("source-{rows}.csv" in c_out.read_text("utf-8") and "source-2.csv" not in c_out.read_text("utf-8"), "adversarial source-{rows}.csv stays literal in cube")
    return s.finish()


def main() -> int:
    if "--dump" in sys.argv:
        dest = pathlib.Path(sys.argv[sys.argv.index("--dump") + 1]); dest.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="tun-i18n-dump-") as td:
            for case in CASES:
                for rel, blob in build_case(case, pathlib.Path(td) / case, "nb")[0].items():
                    (dest / f"{case}--{rel.replace('/', '__')}").write_bytes(blob)
                    print(f'    "{case}/{rel}": "{sha(blob)}",')
        return 0
    with tempfile.TemporaryDirectory(prefix="tun-i18n-") as td:
        return run(pathlib.Path(td))


if __name__ == "__main__":
    sys.exit(main())
