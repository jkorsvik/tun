# Specialised artefact shapes: apps, calculators, workspaces and index (`tun-new` recipes)

The fourth of four recipe files; [`shapes.md`](shapes.md) explains the split.

- **Toolkit path:** Commands below run from the Tún checkout (`tools/...`). If your current
  working directory is another folder, read `repo:` from `.installed-by-tun` next to
  `SKILL.md` (or `TUN_HOME`), run `<repo>/tools/...`, and write `--out` in the user's
  folder — never inside the Tún repository.
- **Windows:** Replace `python3` with `py -3`.
- **Full shape comparison:** [`../../docs/33-artefact-shapes.md`](../../docs/33-artefact-shapes.md).

### When a colleague wants to build files in their browser with no Python: build Tún Studio

`tools/build_studio.py` writes a single offline HTML file (`tun-studio.html`) where anyone can
drop a CSV, TSV, JSON or Excel `.xlsx` file in their browser, configure title, shape
(`dashboard` or `register`), columns and filters, preview live, and download a standalone
provenance-stamped Tún HTML artefact (or paired ZIP / Rule-1 split-by-audience ZIP) — zero
Python, zero terminal, zero network:

```bash
python3 tools/build_studio.py \
    --title "Tún Studio" \
    --requested-by "<the role or team that asked>" \
    --lang nb \
    --out dashboards/tun-studio.html
```

### When the job genuinely needs live shared state or write-back: build a minimal micro-app

Only when a snapshot or file pair cannot solve the job (for example intake forms, shared
live state, or server-side access control — see `tun-host`). `tools/build_microapp.py`
scaffolds the smallest possible zero-framework app: a single-file Bun server (`server.ts`,
`Bun.serve` + `bun:sqlite`), a stdlib Python fallback (`server.py` + `sqlite3`), an accessible
vanilla HTML/JS UI (`index.html`), and `/api/export.csv` to snapshot back into Tier 1 Tún:

```bash
python3 tools/build_microapp.py \
    --title "<title>" \
    --fields "Title,Owner,Status,Notes" \
    --requested-by "<the role or team that asked>" \
    --lang nb \
    --out work/<slug>-app
```

- **never put secrets in `index.html`:** set `TUN_API_KEY` as a server environment variable.

### When the question is "what if?": build a scenario calculator

A dashboard shows what happened; a spreadsheet hides formulas behind cell clicks.
`tools/build_calculator.py` turns a declared JSON model (inputs with bounds, outputs with
arithmetic formulas, optional presets and sensitivity sweep) into one self-contained HTML
calculator where **every output prints both its exact symbolic formula and its live
substituted calculation beside the computed number**:

```bash
python3 tools/build_calculator.py \
    --data <model>.json \
    --title "<title>" \
    --source "<where the model assumptions came from>" \
    --requested-by "<the role or team that asked>" \
    --lang nb \
    --out dashboards/<slug>-kalkulator.html
```

- **zero `eval()` or `new Function()`:** only arithmetic (`+`, `-`, `*`, `/`, parentheses)
  and five pure functions (`min`, `max`, `round`, `abs`, `clamp`). Cycles, unknown
  variables, out-of-range defaults and division by zero are refused at build time.
- **readable without JavaScript:** baseline inputs, outputs, formulas and the sensitivity
  table are pre-rendered in static HTML.

### When stakeholders ask "where does the project stand, what was decided, and why?": build a project room

A timeline shows dates and a scorecard shows numbers; neither links milestones to the
decisions and reasoning behind them. `tools/build_project_room.py` turns structured project
JSON (`summary`, `milestones`, `decisions`, optional `risks` and `artefacts`) into one
self-contained HTML project room with executive status, chronological milestones, a decision
log with visible reasoning, open risks and validated artefact links:

```bash
python3 tools/build_project_room.py \
    --data <project>.json \
    --title "<title>" \
    --source "<where the programme data came from>" \
    --requested-by "<the role or team that asked>" \
    --lang nb \
    --out dashboards/<slug>-prosjektrom.html
```

- **cross-links are verified before writing:** every decision's `milestone_id` must match a
  declared milestone, dates must be valid ISO (`YYYY-MM-DD`), and unsafe URL schemes or
  `..` path traversal are refused.
- **full static parity without JavaScript:** every milestone, decision, reasoning block,
  risk and `#dec-...` / `#ms-...` fragment link is rendered at build time. The folder
  remains the access boundary — split data before building if audiences differ.

### When a team wants a small local workspace on a folder: build a connected folder workspace

A snapshot is read-only; sometimes a team wants notes, CSV extracts, and checklists in one
portable HTML file that can connect directly to a synced OneDrive or local folder.
`tools/build_folder_workspace.py` builds one self-contained file (`examples/60-folder-workspace/`)
that opens in full offline snapshot mode (and works without JavaScript), connects a local
folder in Chromium/Edge via the File System Access API with explicit `Read-only`/`Read/Write`
status and pre-write conflict blocking, and falls back cleanly in Firefox/Safari to a folder
chooser with download-copy export:

```bash
python3 tools/build_folder_workspace.py \
    --data <workspace>.json \
    --title "<title>" \
    --source "<where the seed workspace came from>" \
    --requested-by "<the role or team that asked>" \
    --lang nb \
    --out dashboards/<slug>-arbeidsrom.html
```

- **explicit permissions and conflict protection:** re-reads modified timestamp, byte size and
  content hash before saving so background sync edits are never silently overwritten.
- **untrusted `.html` files stay read-only text**, hidden dotfiles/dirs (`.git`, `.env`) are
  ignored, and folder permissions stay the access boundary.

### When the question is "what have we actually got": build the index

Somebody new to the team, or a reader deciding whether this is worth their time, does not
want one dashboard. They want to see what exists. `tools/build_showcase.py` reads every
example's own README, photographs each built artefact in a real browser, and carries each
one whole inside a single document, so a card opens the running thing rather than a picture
of it.

```bash
python3 tools/build_showcase.py \
    --examples examples \
    --title "<title>" \
    --source "the built examples in this repository" \
    --requested-by "<the role or team that asked>" \
    --out dashboards/<slug>.html
```

Three things to say to the user:

- **it is a document, not a dashboard.** It has no KPI cards and no chart marks of its own,
  so it is verified as a document: the standalone core, the viewport floor, accessibility.
- **the pages inside it are real.** A paired example keeps its rows in a file beside it, and
  the builder folds that file in; without it the frame shows an empty dashboard.
- **both languages travel in it**, and the reader switches in the page, so one file serves a
  Norwegian and an English reader.
