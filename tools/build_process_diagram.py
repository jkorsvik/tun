#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
build_process_diagram.py — turn a small text spec into one self-contained process diagram.

Stdlib only, like the rest of tools/.

    python3 tools/build_process_diagram.py SPEC.process.txt --out diagram.html
    python3 tools/build_process_diagram.py SPEC.process.txt --check   # parse + lay out only

The output is ONE .html file with an inline SVG. It renders fully with JavaScript off,
carries a text alternative (every step, per lane, with its branches), prints on one
landscape page, and takes its colours from the token contract (tools/tun_tokens.py).

The spec format
---------------
A plain text file, one statement per line. Indentation is for the reader; the parser
goes by the first word. `#` starts a comment line.

    title: Slik lager vi en rapport            <- required
    source: Intervju med teamet, mars          <- required, where the process came from
    requested-by: Teamleder                    <- required, a role is fine
    description: Én setning under tittelen     <- optional
    palette: plugins/tun/tokens/palette.css    <- optional; default is core's neutral palette

    lane Bestiller                             <- a lane is an actor: a role, team or system
      start request: Behov meldt               <- <kind> <id>: <label>
      step describe: Beskriver spørsmålet
        beskrivelse: Hva som skjer, i én eller to setninger      <- optional step fields,
        input: Det steget trenger                                   any subset, any order
        output: Det steget leverer
        verktøy: Teams, e-post
        varighet: 10 minutter
        improve: Kommer ofte uten eksempel     <- flags the step above as "improve here"
          problem: Hva som går galt, utdypet   <- optional, under improve:
          forslag: Hva som bør endres
    lane Analytiker
      decision ok: Godkjent?

    flow                                       <- everything after this is a connection
      request -> describe -> ok                <- a chain is several connections
      ok -> describe [nei]                     <- [label] on a single arrow
      ok -> done [ja]

Kinds: start, step, decision, end. Rules the builder enforces, with the line number:
a decision has at least two outgoing connections and every one is labelled; a start has
no incoming and an end no outgoing connection; every step is reachable from a start;
`improve:` belongs to a step or a decision; `problem:` and `forslag:` come after the
`improve:` they explain. The step fields fill the step cards in the «Steg» tab and the
detail panel; a spec without them still builds, and the cards then show what the
diagram knows (role, where the step leads, the improvement point).

Why text and not JSON: a `.json` file in this repo trips the data-file gate
(tools/check_no_real_data.py), and a person describing their own process writes lines,
not braces. A `.txt` suffix also opens in Notepad on a double click.

Layout
------
Top to bottom. Each lane is a column with its name at the top; steps flow downwards in
layers: a step's layer is one past its furthest predecessor, ignoring connections that
loop back. Each (lane, layer) cell holds at most one step, so boxes cannot overlap by
construction. Connections leave from the bottom of a box and arrive at the top. They are
routed at right angles through the gaps between layers ("channels") and between lanes
("gutters"), each on its own track; a candidate route is rejected if it crosses a box,
runs along another connection, or crosses a branch label. A route has no repeated point
and no bend that does not turn: a "bend" that sits on another line's track would hide
that crossing from the cost. If a gap runs out of tracks it gets one more and routing
starts again. Same spec in, same file out.

Why top to bottom: most processes are a long chain across a few roles. Drawn left to
right, an 11-step chain was 3058 px wide, which is about 4 px text on a printed page.
Top to bottom the same chain is a little over 1000 px tall and prints readably.

The same layout runs a second time with the flow to the right and lanes as rows
(Orient LR): the engine is the same, in the same abstract axes, and only the box sizes,
the pill direction and the lane header differ. The page carries both drawings and shows
the one that fits the window with the least scrolling; columns are the floor without the
script and in print. Both number the steps the same, so the cards and the text version
are one list for both.

Why the smallest text is 14 units: the page fits the drawing to the window, down to
FIT_FLOOR (12/14) of natural size, where that text is 12 px. With 12-unit text the floor
would be 1:1 and nothing could fit. Narrower than the floor, the page pans.

check_layout() re-checks every one of those properties on the finished geometry, and the
build refuses to write a file that fails it. tools/verify_process_diagram.py checks the
same properties again in three real browsers, on what was actually rendered.
"""
from __future__ import annotations
from __future__ import annotations

import argparse
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import build_size  # noqa: E402
import i18n  # noqa: E402
import tun_brand  # noqa: E402

from process_parse import *  # noqa: E402, F401, F403
from process_route import *  # noqa: E402, F401, F403
from process_render import *  # noqa: E402, F401, F403

def build(spec_path: pathlib.Path, lang: str = i18n.DEFAULT_LANG,
          notes: list | None = None, *, favicon=None, no_tun_hint=False) -> tuple[Spec, Layout, str]:
    """Parse, lay out both ways, check, render. The columns drawing must succeed. The rows
    drawing is an extra: if it cannot be drawn, the page carries columns only, and a note
    says why (notes, when given, collects it)."""
    spec = parse_spec(spec_path.read_text(encoding="utf-8-sig"), spec_path.name)
    lay = layout(spec)
    problems = check_layout(lay)
    if problems:
        raise LayoutError(f"{spec_path.name}: the layout breaks its own rules:\n  "
                          + "\n  ".join(problems))
    try:
        lr = layout(spec, rows_orient(spec))
        bad = check_layout(lr)
        if bad:
            raise LayoutError("; ".join(bad[:3]))
    except LayoutError as exc:
        lr = None
        if notes is not None:
            notes.append(f"rows drawing left out: {exc}")
    return spec, lay, render_html(spec, lay, spec_path.name, lang, lr=lr,
                                 favicon=favicon, no_tun_hint=no_tun_hint)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("spec", type=pathlib.Path, help="the .process.txt spec")
    ap.add_argument("--out", type=pathlib.Path, help="the .html file to write")
    ap.add_argument("--check", action="store_true",
                    help="parse and lay out only; write nothing")
    i18n.add_lang_argument(ap)
    tun_brand.add_arguments(ap)
    args = ap.parse_args(argv)
    if not args.check and not args.out:
        ap.error("give --out <file.html>, or --check to only validate the spec")
    try:
        notes: list[str] = []
        spec, lay, page = build(args.spec, args.lang, notes, favicon=args.favicon,
                                no_tun_hint=args.no_tun_hint)
    except (SpecError, LayoutError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    crossings = count_crossings(lay)
    summary = (f"{len(spec.nodes)} steps, {len(spec.edges)} connections, "
               f"{len(spec.lanes)} lanes, {lay.layers} layers, "
               f"{crossings} crossing{'' if crossings == 1 else 's'}, "
               f"{fmt(lay.width)}x{fmt(lay.height)} px")
    for note in notes:
        print(f"note: {note}")
    if args.check:
        print(f"ok {args.spec}: {summary}")
        return 0
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(page, encoding="utf-8")
    print(f"built {args.out}  ({args.out.stat().st_size / 1024:.1f} KB; {summary})")
    # No builder ships an artefact past the Tier 1 ceiling (tools/build_size.py).
    build_size.enforce(args.out)
    print(f"  next: uv run --extra verify python tools/verify_process_diagram.py "
          f"{args.out} --spec {args.spec}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
