# Specialised artefact shapes: lists, reports, packaging (`tun-new` recipes)

Read this file when the user's question is better answered by one of the specialised Tún
builders than by the default filterable dashboard (`tools/build_dashboard.py`).

- **The recipes are in three files**, each under the 20 000-character cap Microsoft 365
  Copilot puts on a skill file: this one (lists, reports, packaging, scale),
  [`shapes-time.md`](shapes-time.md) (change, flow and dates) and
  [`shapes-spread.md`](shapes-spread.md) (spread, concentration, targets). The routing table
  in [`SKILL.md`](SKILL.md) says which file holds each builder.
- **Toolkit path:** Commands below run from the Tún checkout (`tools/...`). If your current
  working directory is another folder, read `repo:` from `.installed-by-tun` next to
  `SKILL.md` (or `TUN_HOME`), run `<repo>/tools/...`, and write `--out` in the user's
  folder — never inside the Tún repository.
- **Windows:** Replace `python3` with `py -3`.
- **Full shape comparison:** [`../../docs/33-artefact-shapes.md`](../../docs/33-artefact-shapes.md).

### When the user wants the list, not a chart: build a register

"Give me the rows", "a list I can search", "the open cases with a filter" — that is not a
dashboard with fewer charts, it is a different artefact. `tools/build_register.py` writes a
self-contained file whose whole job is the list: a search field, sortable columns, pages,
and the first page written into the markup so it survives a browser that will not run the
script.

```bash
python3 tools/build_register.py \
    --data <source>.csv \
    --title "<title>" \
    --columns Sak,Tittel,Enhet,Mottatt,Status,Dager \
    --numeric Dager --sort Dager --desc \
    --source "<where the rows came from>" \
    --requested-by "<the role or team that asked>" \
    --out dashboards/<slug>.html
```

Two things to say to the user before you build one:

- **every row you pass is in the file**, and anyone with the file can search all of it. If
  two audiences must see different rows, build two files from two extracts — do not filter
  one. `--columns` drops the rest before anything is written, which is how a column such as
  a name or an internal note stays out.
- a register can group, and a group can carry its own numbers: `--group-by Enhet` puts a
  band above each group stating how many rows it holds and what its numeric columns
  sum to. The count and the sums follow what is on screen, so a search narrows them
  and a group split across two pages keeps one total. What it still will not do is a
  chart: if they want the shape of the numbers, that is `build_dashboard.py`.

Measured: 1 200 rows → a 120 KB file, search on a keystroke, `verify_viewports` clean, and
under 40 rem each row becomes a labelled card so a phone never scrolls a table sideways.

### When the question is "what moved": build a comparison

"Show me what changed since last month", "these two extracts", "where did it go up and
where did it go down" — that is neither a dashboard nor a register. It is one subtraction
per key, and it should be a column, not a chart with two dates stapled on.
`tools/build_comparison.py` matches two extracts on a key and writes one file per key:
before, after, the change, the percentage, and what is new or gone.

```bash
python3 tools/build_comparison.py \
    --before <earlier>.csv --after <later>.csv \
    --key Region --value Omsetning \
    --title "<title>" --before-label September --after-label Oktober \
    --source "<where the two extracts came from>" \
    --requested-by "<the role or team that asked>" \
    --out dashboards/<slug>.html
```

Three things to say to the user before you build one:

- **a key that appears more than once is summed**, because an extract is usually one row
  per transaction. If their numbers are already one row per key, that is the same answer.
- **a key in only one extract is shown as "ny" or "borte"**, never dropped. A unit that
  stopped reporting and a unit with zero are the same number and not the same fact. If they
  expected the key to be there, that is a question for whoever produced the extract.
- **colour stays neutral unless they say which direction is good news.** More revenue and
  more overtime are the same arithmetic. `--meaning up` or `--meaning down` turns on the
  approved status colours; without it the sign and the words carry the movement.

That last point is worth saying out loud: a page that paints every increase green has made
a judgement on the reader's behalf, and sometimes it is the wrong one.

### When it is the monthly report: build a scorecard

A short list of measures, each with this period's figure, the last, the same month last year,
a target and a status. `tools/build_scorecard.py` builds it, and it needs two things declared
before any colour or status word appears: which direction is good, and the bands.

```bash
python3 tools/build_scorecard.py \
    --data <monthly>.csv \
    --title "<title>" --source "<where the rows came from>" \
    --requested-by "<the role or team that asked>" \
    --green-at 1.00 --amber-at 0.95 \
    --out dashboards/<slug>.html
```

- **no direction, no verdict**: an increase is good for revenue and bad for complaints. Give
  `--lower-is-better`, or a `Retning` column in the file.
- **no bands, no status word.** "Near target" is a policy; ask which bands they use.
- there is no amber in the approved palette, so the middle band uses the neutral token and the
  word carries the meaning. Do not invent a third colour.

### When the audience answers a survey: build a survey board

One question per block, the answer distribution drawn, the counts printed, and a cross-tab when
the reader's real question is "does the answer differ by unit".
`tools/build_survey_dashboard.py` reads answers in long format, one row per answer given.

```bash
python3 tools/build_survey_dashboard.py \
    --data <answers>.csv --question-col <question column> --answer-col <answer column> \
    --title "<title>" --source "<where the rows came from>" \
    --requested-by "<the role or team that asked>" \
    --out dashboards/<slug>.html
```

- **`--segments <col>` for the cross-tab**, `--min-cell <n>` so a cell with four respondents is
  named rather than drawn as a percentage. A percentage of four people is noise wearing a
  number.
- **free text is not a distribution.** Keep the open answers out of the chart, or paste them
  beside it; do not let the builder bucket them into a bar.
- **`--wide`** when the extract is one row per respondent with a column per question.

### When it has to be handed over on paper: build a one-pager

The other artefacts are explored. This one is handed over: four figures, the chart behind them,
and the sentences that say what moved, on one A4 sheet, for paper or PDF.
`tools/build_onepager.py` builds it from the same extract a dashboard would use.

```bash
python3 tools/build_onepager.py \
    --data <extract>.csv --dimension <category column> --measure <number column> \
    --title "<title>" --source "<where the rows came from>" \
    --requested-by "<the role or team that asked>" \
    --out dashboards/<slug>.html
```

- **there is no filter, no hover and no scroll**, because the reader is holding it. Every number
  the reader needs must be on the sheet.
- **`--period` and `--top`** pick the slice. Print the slice on the sheet, or the numbers are
  unattributable a week later.
- **check it in print preview** (`tools/verify_print.py`) before handing it over: a page that
  spills onto a second sheet has failed at the one thing it was built for.

### When the folder needs a front page: build a folder index

A folder of built artefacts has no order and no introduction. Whoever is handed it picks a file
name and hopes. `tools/build_index.py` writes the missing front page: what each file answers,
where its numbers came from, when it was built and for whom, each fact lifted out of the built
file's own provenance block.

```bash
python3 tools/build_index.py --dir dashboards/ --title "<folder title>" \
    --requested-by "<the role or team that asked>" --out dashboards/index.html
```

- **rebuild it after every rebuild.** The index reads the artefacts' provenance, so a stale index
  describes a file that no longer exists in that form.
- **`--include <glob>`** when the folder holds files that are not for this audience. The index is
  a publication surface: anything it lists is discoverable from it.

### When it has to be presented, not explored: build a slide deck

A dashboard in a meeting is a bad slide: someone else drives the screen. `tools/build_slide_deck.py`
writes the starter deck from `templates/portable-slide-deck.html`: keyboard navigation, a section
rail, and the same offline guarantee. Pass `--pptx <path>.pptx` to also export an editable 16:9
PowerPoint copy, or convert any built HTML slide deck later with
`python3 tools/tun.py export-pptx <deck.html> --out <deck.pptx>` (`tools/export_pptx.py`, stdlib
only, preserves provenance in Slide 1 speaker notes).

```bash
python3 tools/build_slide_deck.py --lang nb --out dashboards/<slug>-slides.html --pptx dashboards/<slug>-slides.pptx
```

- **it is a starter, not a finished deck.** You write the slides into the file; the builder only
  settles the controls, the language and the preview warning.
- **hash-based navigation is blocked in the SharePoint preview** (issue #47). Send the deck as a
  link or a download, not as a preview.

### When there are too many rows to inline: build a cube instead

If the source has more rows than fit comfortably (roughly >100 000), and the user only
needs **aggregates** — no "show me the underlying records" drill — switch builders
rather than tiers. `tools/build_cube_dashboard.py` inlines one pre-aggregated cell per
filter combination instead of the rows:

```bash
python3 tools/build_cube_dashboard.py \
    --data <source>.csv \
    --dims region,kategori,kanal,aldersgruppe \
    --time dato --time-grain month \
    --measures "belop:sum:kr,antall:sum" \
    --title "<title>" \
    --requested-by "<the role or team that asked>" \
    --out dashboards/<slug>.html
```

Measured: 4 000 000 rows → a 0.81 MB file, filter clicks at 0.10 ms, exact to the øre.
Still Tier 1, still zero approvals. See [`../../docs/07-portable-cube.md`](../../docs/07-portable-cube.md).

**Ask before choosing it**, because it costs the user something real:

- ✅ pick the cube when the questions are known and the answers are sums/counts
- ❌ do **not** pick it if the viewer may want row-level detail — the rows are gone
- ❌ do **not** promise a filter that was not compiled in; a new dimension = a rebuild
- ❌ `avg` is fine (derived as sum/count) but **distinct counts and medians are refused**,
  because they do not compose over cells. Do not work around that.

The builder warns when the cube is not actually smaller than the source data. If it
warns, inline the rows instead — the cube is the wrong shape for that dataset.

### When the audience needs several views in one file: build a workbook

A leadership pack often needs a scorecard, a dashboard and an exception register from the
same extract. Instead of sending three separate attachments, `tools/build_workbook.py`
bundles two or more built Tún HTML artefacts into one tabbed self-contained HTML file
(each tab isolated in a sandboxed offline iframe, with keyboard tab navigation and shared
provenance):

```bash
python3 tools/build_workbook.py \
    --title "<title>" \
    --tab "Oversikt=dashboards/oversikt.html" \
    --tab "Register=dashboards/register.html" \
    --source "<where the artefacts came from>" \
    --requested-by "<the role or team that asked>" \
    --lang nb \
    --out dashboards/<slug>-workbook.html
```

- **same folder-permission rule applies:** every tab is carried inside the one file, so only
  combine views meant for the same audience.
- pass `--theme brand.json` to apply an organisation colour palette without forking a template.
- `python3 tools/tun.py inspect <file>` profiles `.csv`, `.tsv`, `.json` or `.xlsx` files and
  recommends shapes before you build; `python3 tools/tun.py compose ...` is a shorthand for
  `tools/build_workbook.py`.

### When a colleague wants to build files in their browser with no Python: build Tún Studio

`tools/build_studio.py` writes a single offline HTML file (`tun-studio.html`) where anyone can
drop a CSV, TSV or JSON file in their browser, configure title, shape (`dashboard` or
`register`), columns and filters, preview live, and download a standalone provenance-stamped
Tún HTML artefact — zero Python, zero terminal, zero network:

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
