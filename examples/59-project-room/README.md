# 59. Project Room: where the project stands, what was decided, and why

Follow a milestone to the decision behind it. Open the alternatives and compare the
consequences. The four supporting links in this example stay inside the same file, so
you can explore them offline.

A **Project Room** gathers four linked parts into one self-contained HTML snapshot that travels
as a single file in OneDrive or SharePoint:

1. **Executive status and KPIs** — overall status, phase, lead role, reporting period, and
   build-time counts for completed milestones, recorded decisions, open risks, and supporting
   artefacts.
2. **Chronological milestones** — each dated milestone links directly to every decision attached
   to it (`#dec-...`).
3. **Decision log (date → reasoning)** — every decision keeps its reasoning visible by default,
   links back to its milestone (`#ms-...`) and any linked risks, and places alternatives considered
   and impact inside a native `<details>` disclosure.
4. **Risks, actions and supporting artefacts** — sorted open risks with mitigation plans and
   optional decision cross-links, followed by validated links to companion deliverables.

Everything is pre-rendered in semantic HTML at build time, so Quick Look, mail previews and
readers with JavaScript disabled still see the entire room and can jump between milestones,
decisions and risks via native fragment links. Live search, status pills and owner filtering
enhance the room when JavaScript runs.

## Build it

```bash
python3 tools/build_project_room.py \
  --data examples/59-project-room/prosjekt.json \
  --title "Plattformskifte 2026 — Prosjektrom" \
  --source "Syntetisk programdata (prosjekt.json)" \
  --requested-by "Programleder" \
  --lang nb \
  --out examples/59-project-room/prosjektrom.html
```

To reproduce the committed example byte for byte, prefix the command with the pinned clock
`TZ=UTC SOURCE_DATE_EPOCH=1792836000`. For English chrome, pass `--lang en` with an English
`--title` and `--source` to an output path outside this pinned example.

## Verify

```bash
uv run --extra verify python3 tests/test_project_room.py
uv run --extra verify python3 tools/verify_standalone_core.py examples/59-project-room/prosjektrom.html
uv run --extra verify python3 tools/verify_viewports.py examples/59-project-room/prosjektrom.html
uv run --extra verify python3 tools/verify_a11y.py examples/59-project-room/prosjektrom.html
uv run --extra verify python3 tools/verify_a11y.py examples/59-project-room/prosjektrom.html --dark
```

## The rules it carries

* **Every decision traces to a real milestone.** A decision cannot float with a broken
  `milestone_id`; the builder checks every cross-link before writing HTML.
* **Reasoning stays visible.** The answer to "why did we decide that?" is rendered directly on
  each decision card rather than hidden behind a modal or secondary tab.
* **Every audience boundary is the folder.** All records in the JSON input are written into the
  built HTML file; live filters help a reader navigate, never hide confidential rows.
* **Full static parity without JavaScript.** Every milestone, decision, reasoning block, risk,
  artefact and `#dec-...` / `#ms-...` anchor link works with scripting turned off.
* **Safe links and escaped text.** Artefact links accept only `https://`, `http://`, or relative
  paths inside the folder without `..` traversal. All input text is HTML-escaped and JSON config
  is script-escaped.

## Refusals

The builder stops with an actionable error message on:

* missing or empty `milestones` or `decisions`;
* non-ISO or invalid calendar dates (`YYYY-MM-DD` required);
* duplicate IDs within milestones, decisions, or risks;
* broken cross-links (`decisions[].milestone_id` not in `milestones`, or `risks[].decision_id`
  not in `decisions`);
* unknown status or severity enum values;
* unsafe URL schemes (`javascript:`, `vbscript:`, `data:`, `file:`) or parent-directory
  traversal (`..`) in `artefacts[].href`.
