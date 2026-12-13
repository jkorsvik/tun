# Tún Template & Skill Catalog (for no-code harnesses)

If your AI assistant **cannot run Python or a terminal** (for example **Microsoft 365 Copilot**,
**ChatGPT web**, **Claude.ai**, or **Gemini web**), every Tún template and skill is published
as plain text over HTTPS so the assistant can read the structure directly and emit a clean,
self-contained HTML artefact.

- **Base URL (GitHub Pages):** `https://jkorsvik.github.io/tun/`
- **Raw GitHub URL:** `https://raw.githubusercontent.com/jkorsvik/tun/main/`
- **AI bootstrap:** `https://jkorsvik.github.io/tun/llms.txt`

## Core rules for no-code generation

1. **Single self-contained HTML file:** inline all CSS, JavaScript, SVG, and data. Never emit `<script src="https://...">`, `<link href="https://...">`, or remote fonts/CDNs.
2. **Mandatory provenance block:** include an HTML comment + visible footer naming source file, extract timestamp, build timestamp, requester role, and row count.
3. **Folder = access boundary:** never put rows in a file whose whole folder audience should not see them. Split the data first.
4. **No-JS fallback:** include a readable static summary/table in the HTML so Mac/iOS Quick Look previews are never blank.
5. **Origin Notice:** keep `Made with : Tún - tun.community` in the provenance comment (AGPL v3 Artefact Exception).
6. **Honest scope (draft vs. published):** A chat assistant without a terminal can produce a small draft (under ~100 rows) by copying a built example artefact and swapping only its title, provenance and data, labelled as unverified until `tun-verify` runs in a real browser. For larger tables or anything going to a real audience, drop the CSV, TSV, JSON, or multi-sheet `.xlsx` into [**Tún Studio**](https://jkorsvik.github.io/tun/studio.html) (`templates/studio.html`, built locally with `tools/build_studio.py` — 100% in-browser, zero Python, including paired ZIP and browser-side Rule-1 Split-to-ZIP) or run `tools/tun.py` locally.

## Ready-to-fill no-code shells (4 slots only — recommended for chat assistants)

Instead of assembling a raw template + tokens + i18n from 6 files, fetch one of these pre-baked, verified shells and edit **only the 4 marked `NOCODE:SLOT` blocks** (title, provenance, no-JS summary rows, inline JSON data):

- `templates/nocode/dashboard-nb.html` — Norwegian dashboard (KPIs, filters, bar + time chart, table, dark mode, Quick Look fallback)
- `templates/nocode/dashboard-en.html` — English dashboard
- `templates/nocode/register-nb.html` — Norwegian searchable, sortable, paginated row register

## Raw templates (for builders & advanced customisation)

| Artefact shape | When to use it | Template / built reference |
|---|---|---|
| **Dashboard** | KPIs, filters, bar + time-series charts, sortable table | `templates/single-file-dashboard.html` |
| **Cube dashboard** | Millions of rows pre-aggregated into a gzipped OLAP cube | `templates/cube-dashboard.html` |
| **Row register** | Searchable, sortable, paginated list of cases/issues | `templates/register.html` |
| **Comparison** | Before vs. after delta, new/gone rows | `templates/compare-dashboard.html` |
| **Scorecard** | Monthly KPIs vs. targets with green/neutral/red status | `templates/static-page.html` (built example: `examples/39-scorecard/manedsrapport.html`) |
| **Survey board** | Likert/rating distributions with segment filters | `templates/survey-dashboard.html` |
| **Timeline** | Milestones and phases placed on their actual dates | `templates/static-page.html` (built example: `examples/35-timeline/tidslinje.html`) |
| **Process diagram** | Swimlane workflow with roles, steps, and improvement flags | `templates/process-diagram.html` |
| **Task space (3D)** | Interactive 3D raw-WebGL sequence/workflow space with static projection and full table | `templates/task-space.html` |
| **Slide deck** | Offline keyboard-navigable HTML presentation | `templates/portable-slide-deck.html` |
| **One-pager** | Single printable A4 executive summary sheet | `templates/onepager.html` |
| **Printable briefing pack** | Multi-sheet A4 board pack: numbered cover with table of contents and shared provenance plus 2–8 exact-fit A4 sheets | `templates/pack.html` |
| **Folder index** | Front page listing every Tún artefact in a shared folder | `templates/index.html` |
| **Multi-view workbook** | Combine 2+ built Tún HTML artefacts into one tabbed file | `templates/workbook.html` |
| **Explorer showcase** | Filterable gallery shell embedding built Tún example artefacts | `templates/showcase.html` |
| **Offline browser Studio** | Single-file drag-and-drop browser builder (zero Python/terminal; live at `https://jkorsvik.github.io/tun/studio.html`) | `templates/studio.html` |
| **Scenario calculator** | Interactive "What if?" model with sliders, presets, sensitivity table, and live substituted formulas (zero `eval`) | `templates/calculator.html` |
| **Project room** | Executive status, chronological milestones, decision log with visible reasoning, risks and validated artefact links | `templates/project-room.html` |
| **Connected folder workspace** | Offline seed snapshot + Chromium/Edge File System Access API folder connection with conflict guard and Firefox/Safari fallback | `templates/folder-workspace.html` |
| **Diff report** | Zero-JS before-vs-after change summary emitted by `tun diff --out diff.html` | `templates/diff-report.html` |
| **Static analytical charts** | Waterfall, funnel, heatmap, cohort, distribution, composition, scatter, boxplot, Gantt, calendar, bullet, Pareto, Sankey, small multiples, rank change, sparkline register, interval chart, dumbbell, county / region map | `templates/static-page.html` |

## Skills (uploadable to Microsoft 365 Copilot under Agents → Add → Upload skill)

Every file under `skills/` is plain Markdown under Copilot's 20,000-character limit:

- `skills/tun-help/SKILL.md` — orient, choose a shape, state governance cost
- `skills/tun-new/SKILL.md` — build any of the 35 shapes (recipes split into `skills/tun-new/shapes.md`, `skills/tun-new/shapes-time.md`, `skills/tun-new/shapes-spread.md`)
- `skills/tun-data/SKILL.md` — refresh numbers or split data by audience
- `skills/tun-verify/SKILL.md` — verify rendered output, accessibility, and self-containment
- `skills/tun-publish/SKILL.md` — publish to SharePoint, OneDrive, or Atlassian Artifacts
- `skills/tun-process/SKILL.md` — draw a swimlane process diagram
- `skills/tun-review/SKILL.md` — collect row-level reader comments with no server
- `skills/tun-host/SKILL.md` — choose between portable file, static host, or backend
- `skills/tun-powerbi-escape/SKILL.md` — move a report off Power BI
- `skills/tun-for-communicators/SKILL.md` — translate technical jargon into plain language
- `skills/tun-feedback/SKILL.md` — log feedback locally or prepare a GitHub issue

## When you DO have a terminal (`uv`, `bun` or stdlib Python 3.9+)

- **Zero-clone one-liner (with `uv`):** `uvx --from git+https://github.com/jkorsvik/tun tun auto <file.xlsx>` (or `tun inspect`, `tun split`, `tun refresh`, `tun diff`, `tun manifest`, `tun preview-card`, `tun export-pptx`, `tun verify`)
- **Inspect any CSV, TSV, JSON or Excel (`.xlsx`) file:** `python3 tools/tun.py inspect <file>` (`py -3` on Windows)
- **Inspect and build best-fit artefact in one step:** `python3 tools/tun.py auto <file> --out work/out.html` (also supports `--against <earlier>` for comparisons and folders for indexes)
- **Split by audience before writing files (Rule 1 + SHA-256 manifest):** `python3 tools/tun.py split --data <file> --by <col> --out work/split`
- **Refresh an existing artefact or split folder atomically (one-off, live `--watch`, or OS `--emit-schedule <cron|systemd|launchd|schtasks>`):** `python3 tools/tun.py refresh <target> --data <fresh_file>`
- **Compare two builds before publishing ("What changed?"):** `python3 tools/tun.py diff <old.html> <new.html> [--threshold 10] [--out diff.html] [--fail-on-major]`
- **Write or verify a SHA-256 sidecar manifest (`tun.json`, consumed by `build_index.py`):** `python3 tools/tun.py manifest <file-or-dir> [--check]`
- **Generate a 1200×630 link preview card (`.svg` stdlib or `.png` via Playwright):** `python3 tools/tun.py preview-card <artefact.html> --out work/preview.svg`
- **Export a Tún HTML slide deck to editable 16:9 PowerPoint (`.pptx`, stdlib only):** `python3 tools/tun.py export-pptx <deck.html> --out work/deck.pptx` (or `--pptx` on `tools/build_slide_deck.py`)
- **Build any shape (zero packages):** `python3 tools/tun.py build <shape> ...`
- **Compose a multi-tab workbook:** `python3 tools/tun.py compose --title "..." --tab "A=a.html" --tab "B=b.html" --out pack.html`
- **Build offline browser Studio (or open live at `https://jkorsvik.github.io/tun/studio.html`):** `python3 tools/tun.py build studio --out work/tun-studio.html`
- **Scaffold a minimal Bun/Python micro-backend app (live state / forms):** `python3 tools/tun.py build microapp --title "..." --out work/my-app`
- **Verify any built HTML or Rule-1 split directory in a real browser + a11y (add `--cvd` on `verify_a11y.py` for colour-vision simulation):** `uv run --extra verify python tools/tun.py verify <file.html-or-split-dir>` (or `tools/verify_dashboard.py <file.html>`)
