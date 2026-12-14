# Changelog

All notable changes to this project are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

## [0.2.2] - 2026-12-14

### Fixed

- Fixed RAIWork marketplace manifest compatibility: removed unsupported fields, shortened the user description, and declared script entry points and runtimes in the gateway's schema. Packaging now rejects incompatible RAIWork manifests.
  - No standalone script entries remain (`contents.scripts` is `[]` in both manifests). The RAIWork client keeps only `scripts/` paths as standalone scripts, so the `tools/*.py` entries from `0.2.1` were outside its contract. The tools stay bundled and the skills still run them with Python.
  - The contributor manifest now names its icon `cover.png`; pre-flight resolves it against `plugin/`.
  - The `0.2.1` upload was refused with `invalid_manifest ... unknown field "repository"`, so no version was accepted. The published `0.2.0` and `0.2.1` assets are unchanged.

## [0.2.1] - 2026-12-14

### Fixed

- Preserved the existing RAIWork `plugin/tun` identity. RAIWork derives the marketplace slug from the root `manifest.json` `name`, and the live listing `plugin/tun@0.1.9` is named `tun`. The `0.2.0` candidate named the plugin `tun-standalone-artefacts`, which would have created a duplicate listing. `plugin/manifest.json` now has `"name": "tun"`. `tools/package_plugins.py` pre-flight validation and `verify_zip` refuse any other RAIWork user plugin name, and `tests/test_package_plugins.py` proves both refusals. The `0.2.0` release assets are unchanged and are not uploaded to RAIWork.

## [0.2.0] - 2026-12-14

### Added

- **35 zero-server artefact shapes across 40 non-helper builders and 60 live examples**
  (all verified in Chromium, Firefox, and WebKit and embedded byte for byte in
  `examples/54-showcase/oversikt.html`):
  - **Scenario Calculator** (`58`, `tools/build_calculator.py`): sliders, presets, sensitivity tables, and visible symbolic + substituted arithmetic.
  - **Project Room** (`59`, `tools/build_project_room.py`): executive status, milestones, date-to-reasoning decision logs, and open risks.
  - **Connected Folder Workspace** (`60`, `tools/build_folder_workspace.py`): `showDirectoryPicker()`, explicit Read-only / Read-Write badges, pre-write conflict protection, and Firefox/Safari fallback.
  - **Printable Briefing Pack** (`61`, `tools/build_pack.py`, `tools/verify_print.py`): multi-sheet A4 executive pack with cover, table of contents, and print-verified page count.
  - **Sparkline Register** (`62`, `tools/build_sparkline_register.py`): inline SVG sparklines, explicit `--scale shared|row`, and disjoint polyline gap breaks.
  - **Interval Chart** (`63`, `tools/build_interval_chart.py`): closed-interval spans on shared ISO-date or numeric axes with aligned midpoints and exact sweep-line peak concurrency.
  - **Dumbbell Chart** (`64`, `tools/build_dumbbell.py`): before/after comparison on a shared axis with hollow ring + CVD-safe dot encoding and bullseye on unchanged rows.
  - **County / Region Map** (`65`, `tools/build_map.py`): GeoJSON choropleth with strict WGS84 bounds, cosine-latitude projection, hole-aware enclave centroids, crossing-free elbow callouts, per-head normalisation, and ranked companion bars.
  - Analytical static shapes `35`–`55`: timeline, printable one-pager, distribution, scorecard, waterfall, composition, funnel, heatmap, cohort, small multiples, rank change, scatter, box plot, Gantt, calendar heatmap, bullet, Pareto, Sankey, and task space.
- **Tún Studio** (`tools/build_studio.py`, published at `https://jkorsvik.github.io/tun/studio.html`): 100% in-browser zero-install builder accepting `.csv`, `.tsv`, `.json`, and multi-sheet `.xlsx` with bundled HTML, paired ZIP (`dash.html` + `data.js`), row register, and Rule-1 **Split-to-ZIP** export with SHA-256 `SPLIT-MANIFEST.txt`.
- **Unified stdlib CLI (`tools/tun.py` / `uvx --from git+https://github.com/jkorsvik/tun tun`)**:
  - `tun inspect`, `tun auto`, `tun build`, `tun compose` (multi-tab workbook), `tun split` (Rule-1 audience isolation), `tun refresh` (`--watch` & `--emit-schedule` for `cron`/`systemd`/`launchd`/Windows Task Scheduler XML), `tun diff`, `tun manifest` (`tun.json` SHA-256 verification), `tun preview-card` (1200×630 SVG/PNG social/Teams preview), `tun export-pptx` (editable 16:9 OOXML `.pptx` with speaker notes, stdlib-only), and `tun verify`.
- **Opt-in micro-backend scaffold** (`tools/build_microapp.py`, `examples/56-functional-app/`): single-file Bun or Python + SQLite WAL app with Bearer auth, CSRF protection, and standalone HTML snapshot export.
- **Colour-vision-deficiency accessibility gate** (`tools/verify_a11y.py --cvd`): Viénot 1999 deuteranopia/protanopia CIE76 ΔE check with alpha compositing across light and dark schemes.
- **Multi-marketplace plugin packaging & release split (`0.2.0`)**:
  - Clean separation of **user plugin `tun`** (11 `tun-*` skills) and **contributor plugin `tun-dev`** (6 dev skills) across **RAIWork Marketplace** (`plugin/manifest.json`, `plugin/dev/manifest.json`, `plugin/cover.png`), **Claude Code / Claude.ai / Cowork** (`.claude-plugin/plugin.json`, `skills/dev/.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`), and **OpenAI ChatGPT / Codex** (`.codex-plugin/plugin.json`, `skills/dev/.codex-plugin/plugin.json`, `.agents/plugins/marketplace.json`).
  - Deterministic stdlib release packager (`tools/package_plugins.py`, `tests/test_package_plugins.py`, `docs/37-publishing-plugins.md`) enforcing version sync, strict Agent Skills frontmatter, and strict exclusion of `private: true` brand plugins.
- **16 AI tool recipes** (`docs/ai-recipes/`) plus `llms.txt`, `START-HERE.md`, `templates/CATALOG.md`, and 4-slot no-code shells (`templates/nocode/`) for web-only chat assistants.

### Fixed

- Moved `{{SHAPE_CSS}}` before `@media screen` dark-mode and `@media print` rules in `templates/static-page.html` and centralised dark-theme header contrast so `PRINT_CSS` and `DARK_CSS` apply reliably across all static-page shapes.
- Hardened shared tabular ingest in `tools/static_page.py` (`check_row_shape`, `cell_text`, `parse_finite`, `MAX_MAGNITUDE`) for `0`-safe JSON/XLSX values, NUL-byte rejection, and finite bounds.
- Fixed empirical `--cvd` palette separation on `41-composition` in light and dark modes.
- Enforced AGPL-3.0-or-later SPDX and Tún Artefact Exception v1.1 headers across all builders, runtime templates, and committed examples (`TUN_REQUIRE_HEADERS=1 tests/test_licence_headers.py`).

## [0.1.0] - 2026-10-10

### Added

- Initial public release: bundled dashboards (`tools/build_dashboard.py`), paired mode (`--mode paired`), dense OLAP cube (`tools/build_cube_dashboard.py`), process diagrams (`tools/build_process_diagram.py`), portable slide decks (`tools/build_slide_deck.py`), `--lang en|nb`, Claude Code plugin skeleton, Agent Skills installer (`setup.py`), browser verification (`tools/verify_dashboard.py`), and pre-commit tenant-constraint gates.
