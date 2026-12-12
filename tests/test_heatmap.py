#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The heatmap: cell sums, printed legend ranges, hatched missing cells, 4.5:1 contrast, mutations."""
from __future__ import annotations

import csv
import pathlib
import re
import tempfile

from _harness import ROOT, Suite, call_builder, call_mutated, check_en_clean
from verify_standalone_core import check_self_contained
import build_heatmap as B

DATA, PAGE = ROOT / "examples" / "43-heatmap" / "henvendelser.csv", ROOT / "examples" / "43-heatmap" / "varmekart.html"
num_hm = lambda text: float(re.sub(r"[\s\u00a0\u2009\u2265]", "", text).replace("\u2212", "-").replace(",", "."))


def build_args(data: pathlib.Path, out: pathlib.Path, *extra: str, lang: str = "nb", measure: bool = True) -> list[str]:
    return ["--data", str(data), "--row", "Enhet", "--col", "Uke", *(["--measure", "Antall"] if measure else []),
            "--title", "Henvendelser per enhet og uke", "--source", "Syntetisk eksempeldata (henvendelser.csv)",
            "--requested-by", "Kundeservice", "--lang", lang, "--out", str(out), *extra]


def own_cells(path: pathlib.Path, agg: str = "sum") -> tuple[dict, set, set]:
    tot, cnt = {}, {}
    with path.open(encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            if (w := r["Enhet"].strip()) and (wk := r["Uke"].strip()):
                tot[(w, wk)] = tot.get((w, wk), 0.0) + float(r["Antall"])
                cnt[(w, wk)] = cnt.get((w, wk), 0) + 1
    out = {k: float(cnt[k]) if agg == "count" else (v / cnt[k] if agg == "mean" else v) for k, v in tot.items()}
    return out, {w for w, _ in tot}, {c for _, c in tot}


def ramp_of(html_txt: str) -> dict[int, dict]:
    bands: dict[int, dict] = {}
    for n, fill, ink in re.findall(r"\.hm-b(\d+)\{fill:(#[0-9a-f]{6})\}\s*\.hm-b\1 \.hm-val\{fill:(#[0-9a-f]{6})\}", html_txt):
        bands.setdefault(int(n), {"fill": fill, "ink": ink})
    return bands


def grid_of(html_txt: str) -> tuple[list[str], list[str], dict]:
    strip = lambda s: re.sub(r"<[^>]+>", "", s)
    rows = [strip(m) for m in re.findall(r'<text class="hm-rname"[^>]*>(.*?)</text>', html_txt, re.S)]
    cols = [strip(m) for m in re.findall(r'<text class="hm-chead"[^>]*>(.*?)</text>', html_txt, re.S)]
    ramp, cells = ramp_of(html_txt), []
    for classes, body in re.findall(r'<g class="hm-cell([^"]*)">(?:<title>.*?</title>)?(.*?)</g>', html_txt, re.S):
        rect = re.search(r'<rect class="hm-box" x="([\d.]+)" y="([\d.]+)" width="([\d.]+)"', body)
        txt = re.search(r'<text class="hm-val"[^>]*>(.*?)</text>', body, re.S)
        band, hatch = re.search(r"hm-b(\d+)", classes), "hm-none" in classes
        res = ramp.get(int(band.group(1))) if band else None
        cells.append({"x": float(rect.group(1)), "y": float(rect.group(2)), "w": float(rect.group(3)),
                      "fill": res["fill"] if res else ("url(#hm-none)" if hatch else None),
                      "ink": res["ink"] if res else None, "text": strip(txt.group(1)).strip(), "hatch": hatch})
    if not cells:
        return rows, cols, {}
    x0, y0, pitch = cells[0]["x"], cells[0]["y"], (cells[1]["x"] - cells[0]["x"] if len(cells) > 1 else cells[0]["w"] + 2)
    grid = {(rows[round((c["y"] - y0) / B.ROW_H)], cols[round((c["x"] - x0) / pitch)]): c
            for c in cells if 0 <= round((c["y"] - y0) / B.ROW_H) < len(rows) and 0 <= round((c["x"] - x0) / pitch) < len(cols)}
    return rows, cols, grid


def legend_of(html_txt: str) -> list[dict]:
    blk = html_txt[html_txt.index('class="legend"'):]; blk = blk[:blk.index("</ul>")]; ramp = ramp_of(html_txt)
    return [{"fill": ramp[int(sw.group(1))]["fill"] if (sw := re.search(r'class="sw hm-b(\d+)"', it)) and int(sw.group(1)) in ramp else None,
             "text": re.sub(r"<[^>]+>", "", it).strip()} for it in re.findall(r"<li>(.*?)</li>", blk, re.S)]


def band_for(val: float, bands: list[dict]) -> dict | None:
    shaded = [b for b in bands if b["fill"]]
    for b in shaded:
        if b["text"].startswith("\u2265") and val >= num_hm(b["text"]):
            return b
        if "\u2013" in b["text"]:
            lo, hi = b["text"].split("\u2013")
            if num_hm(lo) <= val < num_hm(hi):
                return b
    return shaded[-1] if shaded else None


def lum(hx: str) -> float:
    lin = [c / 12.92 if (c := int(hx.lstrip("#")[i:i + 2], 16) / 255) <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for i in (0, 2, 4)]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


contrast = lambda a, b: (max(lum(a), lum(b)) + 0.05) / (min(lum(a), lum(b)) + 0.05)


def table_of(html_txt: str) -> tuple[list[list[str]], list[list[str]]]:
    st = html_txt.index('aria-labelledby="tbl-h"'); blk = html_txt[st:html_txt.index("</table>", st)]
    rows_in = lambda pc: [[re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", c)).strip() for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", r, re.S)]
                          for r in re.findall(r"<tr[^>]*>(.*?)</tr>", pc, re.S)]
    return rows_in(blk[blk.index("<tbody>"):blk.index("</tbody>")]), rows_in(blk[blk.index("<tfoot>"):blk.index("</tfoot>")])


def write_csv(path: pathlib.Path, rows: list[list]) -> pathlib.Path:
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh); w.writerow(["Enhet", "Uke", "Antall"]); w.writerows(rows)
    return path


def main() -> int:
    s = Suite()
    values, rows_in_data, cols_in_data = own_cells(DATA)
    with tempfile.TemporaryDirectory() as raw:
        work, out = pathlib.Path(raw), pathlib.Path(raw) / "hm.html"
        done = call_builder("build_heatmap", build_args(DATA, out))
        s.chk(done.returncode == 0, "builder exits 0", done.stderr[-200:])
        page = out.read_text("utf-8"); rows, cols, grid = grid_of(page)

        s.eq("every row drawn", sorted(rows), sorted(rows_in_data))
        s.eq("every col drawn", sorted(cols), sorted(cols_in_data))
        s.chk(all(k in grid and not grid[k]["hatch"] and abs(num_hm(grid[k]["text"]) - round(v)) <= 0.01 for k, v in values.items()), "cell figures match extract sums")
        s.chk(f"cells         : {len(values)} of {len(rows) * len(cols)}" in done.stdout, "stdout prints cell count")

        bands = legend_of(page); shaded = [b for b in bands if b["fill"]]; ranges = [b["text"] for b in shaded]
        s.eq("legend prints one swatch per band", len(shaded), B.BINS)
        s.chk(any("Ingen data" in b["text"] for b in bands), "legend includes missing-data swatch")
        s.chk(all(grid[k]["fill"].lower() == band_for(round(v), bands)["fill"].lower() for k, v in values.items()), "cell shades match legend bands")
        s.eq("printed ranges join without gap or overlap", [num_hm(r.split("\u2013")[1]) for r in ranges[:-1]], [num_hm(r.split("\u2013")[0]) for r in ranges[1:]])
        s.chk(ranges[-1].startswith("\u2265"), "top band prints >= open end")

        absent = {(r, c) for r in rows_in_data for c in cols_in_data} - set(values)
        s.eq("only missing cells are hatched", {k for k, c in grid.items() if c["hatch"]}, absent)
        s.chk(all(grid[k]["text"] == "\u2013" for k in absent), "hatched cells print dash")
        zero_out = work / "zero.html"
        call_builder("build_heatmap", build_args(write_csv(work / "z.csv", [["Oslo", "2026-W01", 5], ["Oslo", "2026-W02", 0], ["Agder", "2026-W01", 0], ["Agder", "2026-W02", 7]]), zero_out))
        s.eq("real zeros shaded not hatched", sum(1 for c in grid_of(zero_out.read_text("utf-8"))[2].values() if not c["hatch"] and c["text"] == "0"), 2)

        lums = [lum(b["fill"]) for b in shaded]
        s.chk(all(a > b for a, b in zip(lums, lums[1:])), "ramp lightness strictly decreases")
        hue = lambda hx: (lambda r, g, b: 0.0 if (mx := max(r, g, b)) == (mn := min(r, g, b)) else (((g - b) / (mx - mn)) % 6 if mx == r else (b - r) / (mx - mn) + 2 if mx == g else (r - g) / (mx - mn) + 4) * 60)(*(int(hx.lstrip("#")[i:i + 2], 16) / 255 for i in (0, 2, 4)))
        hues = [hue(b["fill"]) for b in shaded]
        s.chk(max(hues) - min(hues) <= 6, "ramp keeps single hue within 6 deg")
        s.chk(all(contrast(c["ink"], c["fill"]) >= 4.5 for c in grid.values() if not c["hatch"]), "every cell reaches 4.5:1 contrast")

        body, foot = table_of(page)
        s.eq("one table row per drawn row", len(body), len(rows))
        s.chk(all(abs(num_hm(r[-1]) - round(sum(v for (rn, _), v in values.items() if rn == r[0]))) <= 0.01
                  and abs(sum(num_hm(c) for c in r[1:-1] if c not in ("\u2013", "")) - num_hm(r[-1])) <= 0.01 for r in body), "row totals match cell sums")
        s.chk(all(abs(num_hm(foot[0][j + 1]) - round(sum(v for (_, cn), v in values.items() if cn == name))) <= 0.01 for j, name in enumerate(cols))
              and abs(num_hm(foot[0][-1]) - round(sum(values.values()))) <= 0.5, "col totals and grand total match sums")

        cap = work / "cap.html"; call_builder("build_heatmap", build_args(DATA, cap, "--clamp", "60.0"))
        cap_txt = cap.read_text("utf-8"); _, _, cgrid = grid_of(cap_txt)
        dark = [b for b in legend_of(cap_txt) if b["fill"]][-1]; over = [v for v in values.values() if v > 60.0]
        s.eq("clamped top band shades cells >= floor", {k for k, c in cgrid.items() if not c["hatch"] and c["fill"].lower() == dark["fill"].lower()}, {k for k, v in values.items() if v >= num_hm(dark["text"])})
        s.chk(bool(over) and f"{len(over)}" in cap_txt and "over toppen" in cap_txt, "clamp counts cells above top")

        for agg, expect in (("mean", "Gjennomsnitt"), ("count", "Antall rader")):
            ao = work / f"{agg}.html"; call_builder("build_heatmap", build_args(DATA, ao, "--agg", agg))
            atxt = ao.read_text("utf-8"); _, _, agrid = grid_of(atxt); wanted, _, _ = own_cells(DATA, agg)
            s.chk(all(abs(num_hm(agrid[k]["text"]) - wanted[k]) <= 0.01 for k in wanted) and expect in atxt, f"--agg {agg} computes and labels total col")
        mean_txt = (work / "mean.html").read_text("utf-8")
        s.chk("ikke det samme som gjennomsnittet" in mean_txt, "--agg mean warns row average differs from overall")
        m_rows, m_cols, _ = grid_of(mean_txt)
        m_body, m_foot = table_of(mean_txt)
        m_wanted, _, _ = own_cells(DATA, "mean")
        s.chk(all(abs(num_hm(r[-1]) - round(sum(v for (rn, _), v in m_wanted.items() if rn == r[0]) / sum(1 for (rn, _) in m_wanted if rn == r[0]))) <= 0.01 for r in m_body),
              "--agg mean row summaries equal arithmetic mean of present cells")
        s.chk(all(abs(num_hm(m_foot[0][j + 1]) - round(sum(v for (_, cn), v in m_wanted.items() if cn == name) / sum(1 for (_, cn) in m_wanted if cn == name))) <= 0.01 for j, name in enumerate(m_cols))
              and abs(num_hm(m_foot[0][-1]) - round(sum(m_wanted.values()) / len(m_wanted))) <= 0.01,
              "--agg mean col and grand summaries equal arithmetic mean of present cells")
        asym_csv = write_csv(work / "asym.csv", [["A", "W1", 8], ["A", "W1", 12], ["B", "W1", 20], ["B", "W2", 30], ["B", "W3", 40]])
        asym_out = work / "asym.html"
        call_builder("build_heatmap", build_args(asym_csv, asym_out, "--agg", "mean", "--decimals", "1"))
        asym_txt = asym_out.read_text("utf-8")
        ab, af = table_of(asym_txt)
        s.eq("--agg mean asymmetric row summaries", {r[0]: num_hm(r[-1]) for r in ab}, {"B": 30.0, "A": 10.0})
        s.eq("--agg mean asymmetric col and grand summaries", [num_hm(c) for c in af[0][1:]], [15.0, 30.0, 40.0, 25.0])
        asym_lead = re.search(r'<p class="summary">(.*?)</p>', asym_txt, re.S).group(1)
        s.chk("av summen" not in asym_txt and "B / W3" in asym_lead and "40,0" in asym_lead and "25,0" in asym_lead,
              "--agg mean nb lead reports highest cell against cell average without sum")
        asym_en_out = work / "asym-en.html"
        call_builder("build_heatmap", build_args(asym_csv, asym_en_out, "--agg", "mean", "--decimals", "1", lang="en"))
        asym_en_txt = asym_en_out.read_text("utf-8")
        asym_en_lead = re.search(r'<p class="summary">(.*?)</p>', asym_en_txt, re.S).group(1)
        s.chk("of the sum" not in asym_en_txt and "of the total" not in asym_en_txt
              and "B / W3" in asym_en_lead and "40.0" in asym_en_lead and "25.0" in asym_en_lead,
              "--agg mean en lead reports highest cell against cell average without sum")
        check_en_clean(s, asym_en_txt, ("Rader", "Skalaen", "Selvstendig", "Ingen data", "høyeste", "gjennomsnitt"))
        s.eq("summary_of empty list avoids zero division", B.summary_of([], "mean"), 0.0)

        for label, src, extra, measure, needle in (
            ("negative cell", write_csv(work / "neg.csv", [["Oslo", "2026-W01", 5], ["Oslo", "2026-W02", -3]]), (), True, "holds a negative value"),
            ("clamp below min", DATA, ("--clamp", "5"), True, "is not above the lowest value"),
            ("missing --measure", DATA, (), False, "Pass the numeric column"),
            ("non-numeric measure", write_csv(work / "let.csv", [["Oslo", "2026-W01", "mange"]]), (), True, "must hold numbers"),
            ("too many cols", write_csv(work / "wide.csv", [["Oslo", f"2026-W{i:02d}", i] for i in range(1, B.MAX_COLS + 2)]), (), True, "at most"),
            ("too many rows", write_csv(work / "tall.csv", [[f"Enhet {i}", "2026-W01", i] for i in range(1, B.MAX_ROWS + 2)]), (), True, "at most"),
            ("long col name", write_csv(work / "lc.csv", [["Oslo", "veke " + "x" * 40, 5], *[["Oslo", f"2026-W{i:02d}", 5 + 10 * i] for i in range(2, 9)]]), (), True, "Shorten the column names"),
            ("incomplete order", DATA, ("--row-order", "Oslo"), True, "does not name 5 value"),
            ("unknown order value", DATA, ("--row-order", "Oslo,Agder,Bergen"), True, "is not a value in"),
        ):
            r = call_builder("build_heatmap", build_args(src, work / "r.html", *extra, measure=measure))
            s.chk(r.returncode != 0 and needle in r.stderr, f"refuses {label}")

        s.chk("<script" not in page.lower() and check_self_contained(page)[0], "self-contained with no script")
        en_out = work / "en.html"; call_builder("build_heatmap", build_args(DATA, en_out, lang="en"))
        check_en_clean(s, en_out.read_text("utf-8"), ("Rader", "Skalaen", "Selvstendig", "Ingen data", "høyeste"))
        s.chk(out.read_bytes() == PAGE.read_bytes(), "pinned rebuild matches committed example byte for byte")

        # Five mutations
        m1, m2, m3, m4, m5 = (work / f"m{i}.html" for i in range(1, 6))
        call_mutated("build_heatmap", [('return ink_on(fill_hex, "#0a0a0a", "#ffffff")', 'return "#0a0a0a"')], build_args(DATA, m1))
        s.chk(any(contrast(c["ink"], c["fill"]) < 4.5 for c in grid_of(m1.read_text("utf-8"))[2].values() if not c["hatch"]), "mutation 1: dark ink on dark fill caught")
        call_mutated("build_heatmap", [('css, fill, txt, ttl = " hm-none", \' fill="url(#hm-none)"\', t["dash"]', 'css, fill, txt, ttl = " hm-b0", "", t["dash"]')], build_args(DATA, m2))
        s.chk(not any(c["hatch"] for c in grid_of(m2.read_text("utf-8"))[2].values()), "mutation 2: unhatched missing cell caught")
        edge_csv = write_csv(work / "edge.csv", [["Oslo", "2026-W01", 13], ["Oslo", "2026-W02", 28], ["Agder", "2026-W01", 90], ["Agder", "2026-W02", 51]])
        call_mutated("build_heatmap", [("edges = [_round(low + i * width, decimals) for i in range(BINS + 1)]", "edges = [low + i * width for i in range(BINS + 1)]")], build_args(edge_csv, m3))
        m3t = m3.read_text("utf-8")
        s.chk(grid_of(m3t)[2][("Oslo", "2026-W02")]["fill"].lower() != band_for(28, legend_of(m3t))["fill"].lower(), "mutation 3: unrounded legend edge mismatch caught")
        call_mutated("build_heatmap", [('rows.append({"name": name, "values": values, "total": summary_of(list(values.values()), args.agg)})', 'rows.append({"name": name, "values": values, "total": (list(values.values()) or [0])[0]})')], build_args(DATA, m4))
        b4, _ = table_of(m4.read_text("utf-8"))
        s.chk(abs(num_hm(b4[0][-1]) - round(sum(v for (rn, _), v in values.items() if rn == b4[0][0]))) > 0.01, "mutation 4: wrong row total caught")
        call_mutated("build_heatmap", [('"fill": RAMP[i], "dark": RAMP_DARK[i],', '"fill": RAMP[BINS - 1 - i], "dark": RAMP_DARK[BINS - 1 - i],'), ('"ink": ink_for(RAMP[i]),', '"ink": ink_for(RAMP[BINS - 1 - i]),')], build_args(DATA, m5))
        l5 = [lum(b["fill"]) for b in legend_of(m5.read_text("utf-8")) if b["fill"]]
        s.chk(not all(a > b for a, b in zip(l5, l5[1:])), "mutation 5: reversed ramp caught")
    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
