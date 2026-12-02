#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""test_process_diagram.py — fast in-process verification of the process-diagram builder."""
from __future__ import annotations

import copy, math, pathlib, re, sys, tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import PIN, ROOT as REPO, Suite, call_builder  # noqa: E402
import build_process_diagram as bpd, check_token_contrast as cc, tun_tokens, verify_standalone_core as core  # noqa: E402

EXAMPLE_DIR = REPO / "examples" / "23-process-diagram"
EXAMPLE_SPEC, EXAMPLE_HTML = EXAMPLE_DIR / "tun-workflow.process.txt", EXAMPLE_DIR / "tun-workflow.html"
WIDE_SPEC, WIDE_HTML = EXAMPLE_DIR / "fem-roller.process.txt", EXAMPLE_DIR / "fem-roller.html"
TEMPLATE = REPO / "templates" / "process-diagram.html"
EXAMPLE_MAX_CROSSINGS, HARD_MAX_CROSSINGS = 1, 2

HEAD = "title: T\nsource: S\nrequested-by: R\n"
GOOD = HEAD + "lane A\n  start s: Start\n  decision d: Ok?\nlane B\n  step x: Do it\n    improve: slow\n  end e: Done\nflow\n  s -> d\n  d -> x [ja]\n  d -> e [nei]\n  x -> e\n"
DEGENERATE = HEAD + "lane Venstre\n  start a: A\nlane Midt\n  start s: S\n  end t: T\nlane Høyre\n  end c: C\nflow\n  a -> c\n  s -> t\n"

_mk_spec = lambda lanes, flows=(): HEAD + "".join(
    f"lane {ln}\n" + "".join(f"  {s}\n" for s in steps) for ln, steps in lanes
) + ("flow\n" + "".join(f"  {f}\n" for f in flows) if flows else "")  # noqa: E731

FANIN_HEAD = _mk_spec((
    ("Planlegging", ("start f0: Starter arbeidet", "step f1: Lager plan for del to", "end f2: Avslutter arbeidet")),
    ("Gjennomføring", ("step g1: Henter grunnlag", "step g2: Vasker grunnlaget", "step g3: Kobler kildene",
                       "step g4: Kontrollerer koblingen", "step g5: Lager første utkast", "step g6: Retter utkastet",
                       "step g7: Lager andre utkast", "step g8: Ferdigstiller del en", "step g9: Samler alle deler", "step g10: Lager sluttrapport")),
    ("Analyse", ("step h1: Leser plan for del to", "step h2: Lager modell", "step h3: Tester modellen", "step h4: Justerer modellen",
                 "step h5: Kjører modellen", "step h6: Lager figurer", "step h7: Skriver funn", "step h8: Ferdigstiller del to", "step h9: Godkjenner sluttrapport")),
    ("Kvalitet", ("step k1: Lager testplan", "step k2: Tester del to", "step k3: Skriver avvik", "step k4: Lukker avvik")),
    ("Fag", ("step m1: Gir faglige innspill", "step m2: Leser sluttrapport")),
))
FANIN_FLOW = [
    "f0 -> g1", "f0 -> f1", "f0 -> m1", "g1 -> g2 -> g3 -> g4 -> g5 -> g6 -> g7",
    "f1 -> k1", "f1 -> h1", "m1 -> g7", "m1 -> h5", "m1 -> m2", "g7 -> g9",
    "k1 -> k2", "k1 -> h3", "k2 -> h7", "h1 -> h2 -> g8 -> h8 -> h9",
    "h3 -> k3 -> k4 -> h4 -> h5 -> h6 -> h7 -> g9", "m2 -> h9", "g9 -> g10 -> h9", "h9 -> f2",
]
HARD = _mk_spec((
    ("Kunde", ("start k1: Sender søknad", "step k2: Sender inn manglende dokumenter", "end k3: Får svar")),
    ("Saksbehandler", ("step s1: Registrerer saken", "decision s2: Komplett?", "step s3: Vurderer saken",
                       "decision s4: Trenger kreditt?", "step s5: Skriver vedtak\n    improve: Vedtaksmalen har fem varianter som sier det samme")),
    ("Kreditt", ("step c1: Kredittvurdering", "decision c2: Innvilget?")),
    ("Kontroll", ("step q1: Stikkprøve av vedtak",)),
    ("Arkiv", ("step a1: Arkiverer",)),
), ("k1 -> s1 -> s2", "s2 -> s3 [ja]", "s2 -> k2 [nei]", "k2 -> s1", "s3 -> s4", "s4 -> c1 [ja]",
    "s4 -> s5 [nei]", "c1 -> c2", "c2 -> s5 [ja]", "c2 -> s3 [nei, ny runde]", "s5 -> q1", "s5 -> a1", "q1 -> a1", "a1 -> k3"))


def spec_error(text: str) -> str:
    try:
        bpd.parse_spec(text, "t.process.txt")
        return ""
    except bpd.SpecError as exc:
        return str(exc)


def breaks_only_between_words(label: str, lines: list) -> bool:
    rebuilt = lines[0] if lines else ""
    for ln in lines[1:]:
        rebuilt += ln if (rebuilt.endswith(("/", "-")) and label.startswith(rebuilt + ln)) else (" " + ln)
    return rebuilt == " ".join(label.split())


def main() -> int:
    s = Suite()
    chk = s.eq

    spec = bpd.parse_spec(GOOD, "good")
    chk("good spec parses with improve and chains",
        (len(spec.nodes), len(spec.edges), len(spec.lanes), spec.node("x").improve,
         len(bpd.parse_spec(HEAD + "lane A\nstart a: a\nstep b: b\nend c: c\nflow\na -> b -> c", "c").edges),
         spec_error("\ufeff" + GOOD)),
        (4, 4, 2, bpd.Improvement("slow"), 2, ""))

    for name, text, want in (
        ("missing title", GOOD.replace("title: T\n", ""), "missing header 'title:'"),
        ("missing source", GOOD.replace("source: S\n", ""), "missing header 'source:'"),
        ("unknown header", "colour: red\n" + GOOD, "t.process.txt:1: unknown header 'colour'"),
        ("step before lane", HEAD + "step x: y\n", "t.process.txt:4: a step must come after"),
        ("bad id", GOOD.replace("step x:", "step x!y:"), "may only use letters"),
        ("duplicate id", GOOD.replace("end e:", "end x:"), "id 'x' is used twice"),
        ("unknown id in flow", GOOD.replace("x -> e", "x -> nope"), "unknown id 'nope'"),
        ("self loop", GOOD.replace("x -> e", "x -> x"), "connects to itself"),
        ("duplicate connection", GOOD + "  x -> e\n", "listed twice"),
        ("label on chain", GOOD.replace("x -> e", "s -> x -> e [hm]"), "single arrow"),
        ("decision 1 outcome", GOOD.replace("  d -> e [nei]\n", "  s -> e\n"), "at least two outcomes"),
        ("unlabelled outcome", GOOD.replace("d -> e [nei]", "d -> e"), "needs a [label]"),
        ("same label twice", GOOD.replace("[nei]", "[ja]"), "same label"),
        ("start incoming", GOOD + "  x -> s\n", "start 's' has an incoming"),
        ("end outgoing", GOOD.replace("x -> e", "x -> e\n  e -> x"), "end 'e' has an outgoing"),
        ("dead end", GOOD.replace("  x -> e\n", ""), "'x' leads nowhere"),
        ("unreachable", GOOD.replace("lane B\n", "lane B\n  step z: Z\n  step w: W\n") + "  z -> w\n  w -> z\n  w -> e\n", "'z' cannot be reached"),
        ("empty lane", GOOD.replace("lane B\n", "lane Tom\nlane B\n"), "lane 'Tom' has no steps"),
        ("improve on start", GOOD.replace("  start s: Start\n", "  start s: Start\n    improve: no\n"), "marks a step or decision"),
        ("improve empty", GOOD.replace("improve: slow", "improve:"), "needs a reason"),
        ("label too long", GOOD.replace("Do it", "x" * 91), "at most 90 characters"),
        ("garbage line", GOOD.replace("flow", "hello world\nflow"), "cannot read this line"),
        ("no start", GOOD.replace("start s: Start", "step s: Start"), "no 'start'"),
        ("problem without improve", GOOD.replace("    improve: slow\n", "    problem: p\n"), "put it under an 'improve:' line"),
        ("field before step", HEAD + "input: x\n" + GOOD[len(HEAD):], "must sit under the step"),
        ("empty field", GOOD.replace("    improve: slow\n", "    input:\n    improve: slow\n"), "is empty"),
        ("field twice", GOOD.replace("    improve: slow\n", "    input: a\n    input: b\n"), "already has 'input:'"),
        ("field too long", GOOD.replace("    improve: slow\n", f"    input: {'x' * 301}\n"), "at most 300 characters"),
        ("problem twice", GOOD.replace("    improve: slow\n", "    improve: slow\n      problem: a\n      problem: b\n"), "already has 'problem:'"),
        ("unknown field", GOOD.replace("    improve: slow\n", "    eier: Ola\n    improve: slow\n"), "unknown field 'eier:'"),
        ("header after lanes", GOOD.replace("flow", "description: sent\nflow"), "headers (title:, source:, ...) go before the first 'lane' line"),
    ):
        chk(f"rejects {name}", want in spec_error(text), True)
    chk("error quotes offending line", "  step x!y: Do it" in spec_error(GOOD.replace("step x:", "step x!y:")), True)

    rich = GOOD.replace("  step x: Do it\n    improve: slow\n",
                        "  step x: Do it\n    beskrivelse: What happens\n    input: In\n    output: Out\n    verktoy: Tool\n    varighet: 5 min\n    improve: slow\n      problem: Too slow\n      forslag: Faster\n")
    rx = bpd.parse_spec(rich, "rich").node("x")
    chk("step and flag fields attach, case-insensitive and with ø",
        (rx.fields, rx.improve,
         bpd.parse_spec(GOOD.replace("    improve: slow\n", "    Input: I\n    verktøy: T\n    improve: slow\n"), "c").node("x").fields),
        ({"description": "What happens", "input": "In", "output": "Out", "tool": "Tool", "duration": "5 min"},
         bpd.Improvement("slow", "Too slow", "Faster"), {"input": "I", "tool": "T"}))
    plain_page = bpd.render_html(spec, bpd.layout(spec), "plain")
    chk("spec without fields renders clean step cards", (plain_page.count('<article class="card step-card'), "Hva skjer" in plain_page), (4, False))

    ex = bpd.parse_spec(EXAMPLE_SPEC.read_text("utf-8"), EXAMPLE_SPEC.name)
    ex_tb, ex_lr = bpd.layout(ex), bpd.layout(ex, bpd.LR)
    chk("example layout & crossing ceiling",
        (len(ex.nodes), len(ex.edges), len(ex.lanes), sum(1 for n in ex.nodes if n.improve),
         bpd.check_layout(ex_tb), bpd.count_crossings(ex_tb) <= EXAMPLE_MAX_CROSSINGS,
         [n.id for n in ex.nodes if n.kind in ("step", "decision") and "description" not in n.fields]),
        (11, 13, 3, 2, [], True, []))

    wide = bpd.parse_spec(WIDE_SPEC.read_text("utf-8"), WIDE_SPEC.name)
    wide_tb, wide_lr, wide_ro = bpd.layout(wide), bpd.layout(wide, bpd.LR), bpd.rows_orient(wide)
    wide_ro_lay = bpd.layout(wide, wide_ro)

    with tempfile.TemporaryDirectory() as tmp:
        d0, d1, over, wout, deg = (pathlib.Path(tmp) / n for n in ("d0.html", "d1.html", "over.html", "wide.html", "deg.process.txt"))
        r0 = call_builder("build_process_diagram", [str(EXAMPLE_SPEC), "--out", str(d0)], epoch=PIN)
        r1 = call_builder("build_process_diagram", [str(EXAMPLE_SPEC), "--out", str(d1)], epoch=PIN)
        call_builder("build_process_diagram", [str(EXAMPLE_SPEC), "--out", str(over)], extra_env={"TUN_PALETTE": "tools/tokens/palette-neutral.css"})
        call_builder("build_process_diagram", [str(WIDE_SPEC), "--out", str(wout)], epoch=PIN)
        deg.write_text(DEGENERATE, encoding="utf-8")
        r_deg = call_builder("build_process_diagram", [str(deg), "--check"])
        chk("deterministic and byte-identical to committed examples",
            (r0.returncode, r1.returncode, d0.read_text("utf-8") == d1.read_text("utf-8"),
             d0.read_text("utf-8") == EXAMPLE_HTML.read_text("utf-8"),
             wout.read_text("utf-8") == WIDE_HTML.read_text("utf-8"),
             "Palette     : TUN_PALETTE=tools/tokens/palette-neutral.css" in over.read_text("utf-8"),
             (r_deg.returncode, "Traceback" in r_deg.stderr)),
            (0, 0, True, True, True, True, (0, False)))

    html_text, tpl = EXAMPLE_HTML.read_text("utf-8"), TEMPLATE.read_text("utf-8")
    chk("generic core checks pass",
        all(fn(html_text)[0] for fn in (core.check_self_contained, core.check_no_leftover_placeholders, core.check_provenance,
                                        core.check_no_stray_script_text, core.check_no_target_driven_visibility, core.check_no_scroll_persistent_positioning)), True)
    hlines = html_text.splitlines()
    chk("output line contract & palette provenance",
        (tuple(sum(ln.startswith(p) for ln in hlines) for p in (
            '<g class="lane ', '<g class="node node-', '<g class="edge"', "<li data-node=",
            '<article class="card step-card', '<section class="card role-card', '<li class="card flag-card')),
         "Palette     : spec:plugins/tun/tokens/palette.css" in html_text),
        ((6, 22, 26, 11, 11, 3, 2), True))

    token_css, _ = tun_tokens.load_token_css(palette=ex.headers.get("palette"), auto_dark=True)
    dark_ramp_of = lambda t: dict(re.findall(r":root:not\(\[data-theme\]\) \.c(\d+)\{--role:var\((--[a-z0-9-]+)\)\}", t))  # noqa: E731
    dark_ramp = dark_ramp_of(tpl)
    light_ramp = dict(re.findall(r"^\.c(\d+)\{--role:var\((--[a-z0-9-]+)\)\}", tpl, re.M))
    measured = {lbl.split()[1][1:]: fg for th, kd, lbl, fg, bg, _ in cc.PAIRS if (th, kd, bg) == ("dark", "non-text", "--bg") and lbl.startswith("role c")}
    swapped = tpl.replace(":root:not([data-theme]) .c1{--role:var(--palette-accent)}", ":root:not([data-theme]) .c1{--role:var(--palette-on-dark)}", 1)
    tok_vars, own_vars = set(re.findall(r"(--[a-z0-9-]+)\s*:", token_css)), set(re.findall(r"(--[a-z0-9-]+)\s*:", tpl))
    chk("colour, dark-ramp, and file:// template contracts",
        (re.findall(r"#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(", tpl),
         {m.lower() for m in re.findall(r"#[0-9a-fA-F]{3,8}\b", html_text)} - {m.lower() for m in re.findall(r"#[0-9a-fA-F]{3,8}\b", token_css)},
         any(st in html_text for st in ("Status / semantic colour tokens", "Palette: neutral")),
         sorted(dark_ramp), dark_ramp != light_ramp, dark_ramp == measured,
         swapped != tpl and dark_ramp_of(swapped) != measured,
         [t for t in ("location.hash", "hashchange", "fetch(", "Worker", "import(", "XMLHttpRequest", 'href="#', "localStorage") if t in tpl],
         sorted(set(re.findall(r"var\((--[a-z0-9-]+)\)", tpl)) - tok_vars - own_vars),
         sorted(v for m in re.finditer(r"--[a-z0-9-]+\s*:\s*([^;}]+)", tpl) for v in re.findall(r"var\((--[a-z0-9-]+)", m.group(1)) if v not in tok_vars)),
        ([], set(), False, [str(i) for i in range(bpd.LANE_COLOURS)], True, True, True, [], [], []))

    nasty = bpd.parse_spec(HEAD + "lane A\n  start s: Hei {{TOKEN_CSS}} <script>alert(1)</script>\n  end e: --> slutt\nflow\n  s -> e\n", "n")
    npage = bpd.render_html(nasty, bpd.layout(nasty), "n")
    chk("hostile user text neutralised",
        (core.check_no_leftover_placeholders(npage)[0], core.check_no_stray_script_text(npage)[0], npage.count("-->") == tpl.count("-->")),
        (True, True, True))

    def broken(mutate) -> list[str]:
        m = copy.deepcopy(ex_tb); mutate(m); return bpd.check_layout(m)  # noqa: E702
    def f_overlap(m): a, b = list(m.boxes.values())[:2]; b.u, b.v = a.u + 5, a.v + 5  # noqa: E702
    def f_through(m):
        r = m.routes[0]; other = next(b for b in m.boxes.values() if b.id not in (r.edge.src, r.edge.dst)); mv = other.v + other.dv / 2  # noqa: E702
        r.points = [r.points[0], (r.points[0][0], mv), (other.u + other.du + 40, mv), (other.u + other.du + 40, r.points[-1][1]), r.points[-1]]
    def f_label(m):
        r = next(r for r in m.routes if r.label_rect); o = next(o for o in m.routes if o is not r); u1, v1, u2, v2 = r.label_rect  # noqa: E702
        o.points = [o.points[0], (o.points[0][0], (v1 + v2) / 2), ((u1 + u2) / 2, (v1 + v2) / 2), ((u1 + u2) / 2, o.points[-1][1]), o.points[-1]]
    def f_loop(m):
        r = next(r for r in m.routes if r.loop); sb = m.boxes[r.edge.src]  # noqa: E702
        r.points = [(sb.u + sb.du, sb.v + sb.dv / 2), (sb.u + sb.du + 20, sb.v + sb.dv / 2), (sb.u + sb.du + 20, r.points[1][1]), *r.points[1:]]
    for name, fn, want in (
        ("overlap", f_overlap, "boxes overlap"), ("through", f_through, "runs through the box"),
        ("collinear", lambda m: setattr(m.routes[1], "points", list(m.routes[0].points)), "run along each other"),
        ("label crossed", f_label, "is crossed by"),
        ("diagonal", lambda m: setattr(m.routes[0], "points", [m.routes[0].points[0], (m.routes[0].points[-1][0], m.routes[0].points[0][1] + 5)]), "diagonal"),
        ("off port", lambda m: m.routes[0].points.__setitem__(0, (m.routes[0].points[0][0] - 20, m.routes[0].points[0][1])), "does not leave"),
        ("outside", lambda m: setattr(m.routes[0], "points", [m.routes[0].points[0], (m.routes[0].points[0][0] + 20, -30), m.routes[0].points[-1]]), "leaves the drawing"),
        ("loop bottom", f_loop, "does not leave from the right side"),
        ("tall text", lambda m: setattr(next(iter(m.boxes.values())), "lines", ["x"] * 9), "taller than its box"),
    ):
        chk(f"check_layout catches {name}", any(want in p for p in broken(fn)), True)

    hs = bpd.parse_spec(HARD, "hard")
    hard_tb, hard_lr = bpd.layout(hs), bpd.layout(hs, bpd.LR)
    chk("hard spec layout & crossings", (len(hs.lanes), len(hs.nodes), len(hs.edges), bpd.check_layout(hard_tb), bpd.count_crossings(hard_tb) <= HARD_MAX_CROSSINGS), (5, 12, 15, [], True))

    lw_spec = bpd.parse_spec(HEAD + "lane A\n  start s: Trygdeavgiftsberegningsforskriften gjelder\n  end e: Ferdig\nflow\n  s -> e\n", "lw")
    lw = bpd.layout(lw_spec)
    chk("long compound word widens box", (bpd.check_layout(lw), lw.boxes["s"].lines[0], lw.boxes["s"].dv > bpd.BOX_W), ([], "Trygdeavgiftsberegningsforskriften", True))
    try:
        bpd.layout(bpd.parse_spec(HEAD + "lane A\n  start s: S\n  decision d: Hva nå?\n  end e: E\n  end f: F\n  end g: G\nflow\n  s -> d\n  d -> e [svar nummer en]\n  d -> f [svar nummer to]\n  d -> g [svar nummer tre]\n", "c"))
        cmsg = ""
    except bpd.LayoutError as exc:
        cmsg = str(exc)
    chk("crowded outcome labels fail with advice", "too long to sit side by side" in cmsg and "shorten" in cmsg, True)

    deg_lay = bpd.layout(bpd.parse_spec(DEGENERATE, "deg"))
    s_pts = next(r.points for r in deg_lay.routes if r.edge.src == "s")
    (u1, v), (u2, _), mid = s_pts[0], s_pts[-1], (s_pts[0][0] + s_pts[-1][0]) / 2
    with_pts = lambda pts: (m := copy.deepcopy(deg_lay), setattr(next(r for r in m.routes if r.edge.src == "s"), "points", pts), bpd.check_layout(m))[2]  # noqa: E731
    chk("degenerate straight drop, zero-length/non-turning guards, path helpers",
        (len(s_pts), bpd.count_crossings(deg_lay), bpd.check_layout(deg_lay),
         any("zero-length" in p for p in with_pts([(u1, v), (mid, v), (mid, v), (u2, v)])),
         any("does not turn" in p for p in with_pts([(u1, v), (mid, v), (u2, v)])),
         bpd.rounded_path([(v, u1), (v, mid), (v, mid), (v, u2)]) == bpd.rounded_path([(v, u1), (v, u2)]),
         bpd.arrowhead([(v, u1), (v, u2), (v, u2)]) == bpd.arrowhead([(v, u1), (v, u2)])),
        (2, 1, [], True, True, True, True))

    fanin_bad, fanin_lays = [], []
    for k in range(len(FANIN_FLOW)):
        fspec = bpd.parse_spec(FANIN_HEAD + "flow\n" + "".join(f"  {ln}\n" for ln in FANIN_FLOW[k:] + FANIN_FLOW[:k]), f"fanin-{k}")
        flay = bpd.layout(fspec)
        fanin_lays.append((fspec, flay))
        if probs := bpd.check_layout(flay):
            fanin_bad.append((k, probs[:1]))
        bpd.render_svg(fspec, flay)
    chk(f"fan-in builds cleanly in all {len(FANIN_FLOW)} flow rotations", fanin_bad, [])

    wpage = bpd.render_html(wide, wide_tb, WIDE_SPEC.name, lr=wide_lr)
    floor_px, ceil_px = int(re.search(r"min-width:([\d.]+)px\}", wpage).group(1)), int(re.search(r"max-width:([\d.]+)px;min-width:", wpage).group(1))
    sizes = {float(x) for x in re.findall(r'font-size="([\d.]+)"', html_text)}
    chk("responsive floor, ceiling, print reset, and dual-SVG page contracts",
        (min(sizes) * bpd.FIT_FLOOR >= bpd.MIN_TEXT_PX - 1e-9, floor_px, ceil_px,
         "main{max-width:none;" in wpage and "html .pd{width:auto;height:auto;min-width:0;max-width:100%" in wpage,
         1018 < floor_px <= 1357, re.findall(r'<svg [^>]*class="(pd [^"]*)"', wpage),
         len(set(re.findall(r'\bid="([^"]+)"', wpage))) == len(re.findall(r'\bid="([^"]+)"', wpage)),
         wpage.count('<article class="card step-card')),
        (True, math.ceil(wide_tb.width * bpd.FIT_FLOOR), math.floor(wide_tb.width * bpd.FIT_CEILING),
         True, True, ["pd pd-tb on", "pd pd-lr"], True, len(wide.nodes)))

    fan0_spec, fan0_tb = fanin_lays[0]
    fan0_lr, fan0_ro = bpd.layout(fan0_spec, bpd.LR), bpd.rows_orient(fan0_spec)
    fan0_ro_lay = bpd.layout(fan0_spec, fan0_ro)
    for nm, sp, tb, lr in (("example", ex, ex_tb, ex_lr), ("five-lane", wide, wide_tb, wide_lr), ("fan-in", fan0_spec, fan0_tb, fan0_lr), ("hard", hs, hard_tb, hard_lr)):
        chk(f"{nm}: TB/LR numbering, check_layout, and aspect",
            (bpd.check_layout(lr), {i: b.number for i, b in lr.boxes.items()} == {i: b.number for i, b in tb.boxes.items()} and lr.order == tb.order,
             lr.screen_w > lr.screen_h and (tb.screen_h > tb.screen_w or len(sp.lanes) > 3)),
            ([], True, True))

    chk("wrap breaks only between words/slashes/hyphens",
        (bpd.wrap("før/etter now-next-later.md inventoried", 60, 7.7), bpd.wrap("Superkalifragilistiskeksepsjonelt", 60, 7.7)),
        (["før/", "etter", "now-", "next-", "later.md", "inventoried"], ["Superkalifragilistiskeksepsjonelt"]))
    for nm, sp, lays in (
        ("example", ex, (ex_tb, ex_lr, bpd.layout(ex, bpd.rows_orient(ex)))),
        ("five-lane", wide, (wide_tb, wide_lr, wide_ro_lay)),
        ("fan-in", fan0_spec, (fan0_tb, fan0_lr, fan0_ro_lay)),
        ("hard", hs, (hard_tb, hard_lr, bpd.layout(hs, bpd.rows_orient(hs)))),
        ("long-word", lw_spec, (lw, bpd.layout(lw_spec, bpd.LR))),
    ):
        chk(f"{nm}: no word cut in any orientation",
            all(not [n.id for n in sp.nodes if not breaks_only_between_words(n.label, l.boxes[n.id].lines)] and not bpd.check_layout(l) for l in lays), True)

    fits = lambda l: l.screen_w * bpd.FIT_FLOOR <= bpd.ROWS_FIT_W and l.screen_h * bpd.FIT_FLOOR <= bpd.ROWS_FIT_H  # noqa: E731
    for nm, sp, o, ro_lay in (("five-lane", wide, wide_ro, wide_ro_lay), ("fan-in", fan0_spec, fan0_ro, fan0_ro_lay)):
        wider = bpd.Orient("lr", o.box_w + bpd.ROWS_BOX_STEP, bpd.PORT_MARGIN_LR, bpd.HEAD_W_LR)
        chk(f"{nm}: rows_orient maximises box width within 3440x1440",
            (fits(ro_lay), o.box_w >= bpd.ROWS_BOX_MAX or not fits(bpd.layout(sp, wider))), (True, True))
    return s.finish()


if __name__ == "__main__":
    sys.exit(main())
