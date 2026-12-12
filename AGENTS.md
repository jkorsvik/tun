# AGENTS.md

Repo instructions for coding agents (Claude Code, Codex, Gemini CLI, GitHub Copilot,
Cursor, Windsurf, OpenCode, RAIWork and others) working in this repository.

> **Helping a user install or use Tún rather than editing the toolkit?** Read
> [`START-HERE.md`](START-HERE.md) and [`llms.txt`](llms.txt): install the open Agent Skills
> for your harness (`python3 setup.py --tool <auto|claude|agents|cursor|windsurf>`, `py -3`
> on Windows), greet the user in their language with the `tun-*` verbs, and write their
> artefacts in their own folder (or gitignored `work/`), never into tracked paths here.

## What this repo is

A capability for building **standalone interactive dashboards as single self-contained
HTML files**, distributed through SharePoint/OneDrive as documents rather than served as
a web app. Positioned as a lighter-weight alternative to Power BI for reporting that only
ever needed to be a shareable, explorable snapshot.

**This is Tunkallen's (en kollega's) project.** He sets the direction; it is open-ended
by design. This repo is plumbing that gets out of his way — measured constraints, a working
template, and skills that turn a sentence into a shareable dashboard.

So: when he wants to go somewhere the current design doesn't support, **the design is what
gives way.** Don't defend the architecture — check whether the constraint is real (measure
it) and then find the route. The only things that don't bend are the two safety rules below.

He is not set up for local development and does not work in a modern engineering toolchain
day to day — see rule 5.

## Non-negotiable rules

### 1. Never write a row into a file whose audience should not see it

The security boundary is the **folder**, not a filter expression. So when different people
need different data, the answer is **split the data and give each audience its own folder**
— same dashboard shell, one `data.js` each. Do not refuse the request, and do not put a
filter in a shared file: a browser filter hides nothing, the rows are still in the file.

The split must happen *before* the data is written. `tun-new`, `tun-help` and
`tun-powerbi-escape` all handle this. Keep that behaviour.

### 2. Never defeat `Content-Disposition: attachment`

SharePoint forces it on every file. It is an XSS control in a tenant's document store. The
architecture routes around it (the download *is* the delivery mechanism). Any "clever"
workaround is defeating a security control — don't, and push back if asked.

### 3. `tun-verify` must pass before anything is published

A clean build is not evidence. The artefact must be opened in a real browser from a
`file://` URL — the same way a recipient will — and the screenshot must be looked at by a
human. Assertions cannot see overlapping labels or a number that's wrong by 1000×.

### 4. If a tenant constraint changes, update the doc in the same commit

`docs/01-tenant-constraints.md` is empirical. Every row was measured against the live Eksempel AS
tenant. If `probe/tenant-probe.py` reports a divergence, update that doc **and** re-check
every architecture decision that depended on the old behaviour, in the same change.

### 5. Cross-platform, and no toolchain prerequisites

**Everything must run on Windows as well as macOS.** The primary user is on Windows. That
means: no shell scripts, no `~/Library/...` paths, no `brew`, no assumption that symlinks
work. `setup.py` and `tools/` are cross-platform stdlib Python — keep them that way, and if
you add tooling, it goes in Python too.

Windows specifics that have bitten us: skills get **copied** rather than symlinked without
Developer Mode (so `setup.py` must be re-run after editing a `SKILL.md`), and the OneDrive
sync root is `%OneDriveCommercial%`, not the macOS CloudStorage path.

Nothing to install. No framework. No build step. No Node. No virtualenv to activate.
`tools/` is **stdlib-only Python** deliberately — keep it that way.

If a skill would require the user to install or configure something, either the skill
does it silently or the design is wrong.

Corollary for prose: explain the things that are specific to this stack — why SharePoint
forces a download, what "self-contained" buys us, why there is no compile step. Do not
explain general computing. Skills own the vocabulary of *this* domain; the user owns the
business question. Be concise and concrete rather than tutorial.

### 6. Never commit real customer/client data into this repository

Rule 1 governs what a *dashboard artefact* may put in front of an audience. This rule is
the same boundary applied to the repo itself: real data from any engagement — survey
responses, a named client's report or deck, anything that isn't synthetic example data —
must never enter a commit here, not even in a scratch subdirectory, not even briefly.

`work/<task>/` is where a session builds a real deliverable, and it is gitignored for
exactly this reason (see the comment in `.gitignore`). It happened anyway once: a
`git add -A` run in a checkout that also held a task's `work/øvelse/**` swept ~142
real files (a client's survey report, its builders, source JSON with survey submissions)
onto `main`, reachable from every branch. Fixing it after the fact meant rewriting all 16
branches' history and force-pushing, and even then GitHub Enterprise kept one
server-side, undeletable snapshot (`refs/pull/53/head` — see
`docs/17-licensing.md`, blocking item 4). That is a multi-hour cleanup for
a mistake that costs nothing to avoid up front.

Concretely: before staging anything with `git add -A` or `git add .` in a checkout, check
`git status` for paths you don't recognize as this project's own — a shared checkout can
hold another task's scratch directory. When in doubt, stage explicit paths instead.

## Way of working

See [`docs/06-way-of-working.md`](docs/06-way-of-working.md). The load-bearing ones:

- **Verify, don't assume.** Measure the live system; don't cite a doc for a checkable fact.
- **Look at the artefact.** A clean build is not evidence. Open it, check a number.
- **Show before sending.** Anything going to a human is approved in full first.
- **Python → `uv`, JS → `bun`. Never `pip` or `npm`.** Eksempel AS Nexus is an extra source in
  `pyproject.toml` / `bunfig.toml`. The Tier 1 path needs neither tool, by design.
- **`hotshot`** for real tooling changes (implement → verify → review → PR). Not for prose
  edits to a `SKILL.md`.
- **`writing-for-agents`** whenever editing a `SKILL.md` or this file.

## Conventions

- **Skills are prose, not code.** `skills/*/SKILL.md` — frontmatter (`name`,
  `description`) plus plain-English instructions. Written to be edited by anyone on the
  team without a build step. Optimise for clarity over completeness.
- **Every skill states its tier and governance cost in its first reply.** Nobody should
  discover an admin approval chain at the end.
- **Provenance is mandatory.** Every generated dashboard carries a comment block naming
  source data, extract time, build time, requester, and row count. A number nobody can
  trace back is a liability.
- **Norwegian for user-facing output** (dashboard chrome, announcements) — match the
  user's language. English for docs and code.
  The builders take `--lang nb|en` (default `nb`); the strings live in `templates/i18n/`
  (docs/12 section 5).
- **the design system palette** in templates, using the authoritative brand hex values from
  [design.example.com](https://design.example.com/uilib/usage/customisation/colors/) — blue
  `#2F5D9E`, purple `#1B2A4A`, purple `#6B3FA0`, dark blue `#1B2A4A`,
  Fire Red `#dc2a2a`, Success Green `#007b5e`, and the Black 3/8/20/55/80 greys.
  Do not invent a colour or recall one from memory — look it up.

  Two deliberate deviations from the design system, both to protect portability:
  - **The design system CSS package is not imported.** Only the token *values* we use are
    inlined. Importing `the design system package` would add a remote dependency and break the
    offline/self-contained guarantee. The newer `--tun-color-*` design tokens are
    still beta and resolve through that CSS, so they are not usable here yet.
  - **The Eksempel AS typeface is not embedded.** `font-family: "Eksempel AS", <system fallback>` uses it
    when present locally (it is on managed devices) but never loads it from
    the design system's font CDN. Embedding ~150 KB of base64 woff2 in every dashboard is the
    wrong trade, and redistributing the font inside arbitrary shared files is a
    licensing question nobody has answered.

  Otherwise follow the design system conventions: `rem` in 0.5 increments, line-heights on the
  8-pixel grid, no raw `px`.
- **Tier 1 size budget:** warn >20 MB, fail >50 MB. Enforced in `build_dashboard.py`. The
  fix for an over-budget dashboard is pre-aggregation, not raising the limit.

## Layout

```
docs/       00-vision, 01-tenant-constraints (empirical), 02-architecture,
            03-skill-tree, 04-onboarding, 05-toolchain, 06-way-of-working,
            07-portable-cube, 08-generic-artifact-model, 09-36 (usability,
            palettes, browser support, maintainability, paired-data contract,
            plugins, shapes, hosting). Full reader-indexed map: docs/index.md
docs/adr/   Architecture Decision Records (docs/adr/README.md) — durable boundaries
skills/     11 user-facing verb skills (`tun-help`, `-new`, `-data`, `-verify`,
            `-publish`, `-host`, `-process`, `-review`, `-feedback`,
            `tun-powerbi-escape`, `tun-for-communicators`)
skills/dev/ 6 contributor skills (`hotshot`, `magnus-review`, `writing-for-agents`,
            `template-on-the-seam`, `adding-an-artefact-kind`, `refresh-artefacts`).
            See skills/README.md. Installed by setup.py (--tool auto|claude|agents|cursor)
templates/  22 HTML templates (19 page/shape templates + 3 partials) + 3 no-code shells
            (`templates/nocode/`). Hand-rolled, zero external dependencies
tools/      36 non-helper builders (`build_*.py`), the unified `tun.py` CLI (`inspect`,
            `auto`, `split`, `refresh`, `diff`, `manifest`, `preview-card`, `export-pptx`,
            `verify`, `build`, `compose`), `tun_diff.py`, `tun_manifest.py`, `export_pptx.py`,
            `tun_schedule.py`, and the verifiers (`verify_*.py`, incl. `verify_a11y.py --cvd`) —
            stdlib only. tun_core.py is the one place a table is read, a number is
            parsed, JSON is escaped for inline script blocks (`as_script_json`), and a
            build is refused
llms.txt    Cross-tool AI agent bootstrap and verb reference (published on Pages too)
probe/      tenant-probe.py — reproducible tenant constraint check
examples/   57 example directories + synthetic sample data (including 54-showcase Explorer,
            56 live examples)
```

## Verification gate

Before claiming any change works:

```bash
# rebuild the example and prove it still renders
python3 tools/build_dashboard.py \
  --data examples/01-hello-dashboard/salgsdata.csv \
  --title "Salg per region og produkt 2026" \
  --dimension Produkt --measure Belop --time Maaned \
  --filters Region,Produkt,Kanal \
  --source "Eksempeldata (syntetisk) — salgsdata.csv" \
  --requested-by "Prosjekteier" \
  --out examples/01-hello-dashboard/salg-dashboard.html

python3 tools/verify_dashboard.py examples/01-hello-dashboard/salg-dashboard.html
```

`--source` and `--requested-by` are part of the command, not optional garnish. Without
them the rebuild silently rewrites the committed example's provenance to `salgsdata.csv`
and `not stated`, and nothing warns you (#45). Pass a role, not a person's name. One line of the block still moves on
every rebuild: `Extracted` comes from the data file's mtime, and git does not preserve
mtimes, so in a fresh clone or worktree it reads as the moment you checked out. That is
the artefact telling the truth about what it was built from, not a defect to chase.

When a rebuild must not differ — a release, a byte-for-byte comparison, two machines
building the same example — pin the clock instead of chasing the diff: every builder
honours `SOURCE_DATE_EPOCH`, in UTC, for both stamps (`tools/build_stamp.py` is the one
place it is read). Prefix any builder command with it and the same bytes come out in
Oslo and in Auckland. Unset, nothing changes.

Must print `✓ PASS`. Then **look at the screenshot**.

`verify_dashboard.py` and `verify_standalone_core.py` both need Playwright, and both
**fail** without it rather than skipping the browser half — a gate that reports success
having never opened the file is worse than one that reports nothing. Install it with
`uv sync --extra verify && uv run playwright install chromium`.

Every verify tool takes `--engines` (`chromium`, `firefox`, `webkit` or `all`; the default
is `chromium`). A reader may open the file in Safari or Firefox, so before you change a
template, a builder or a verify tool, run every documented example check in all three:
`uv run --extra verify python tools/verify_documented.py` (it needs
`uv run playwright install chromium firefox webkit`). CI on the public repository runs the
same command on every pull request. It also sweeps every verified artefact through
`tools/verify_a11y.py`, six accessibility rules per artefact; an accessibility defect in
an example fails there, and the tool prints what it did not check.

Then run the suites. All are stdlib-only and none touch anything outside a temp
directory:

```bash
python3 tests/test_skill_links.py            # 44 assertions, throwaway HOME
python3 tests/test_row_24_26_checks.py       # 97 assertions + a mutation pass
python3 tests/test_verify_gate_browser.py    # 16 assertions + a mutation control
python3 tests/test_findings_index.py         # every findings-index row resolves, 3 mutation controls
python3 tests/test_process_diagram.py        # spec rules, layout faults injected, example up to date
python3 tests/test_tun_feedback.py           # feedback log helper + --feedback-to on both builders
python3 tests/test_builder_null_measures.py  # empty measure values, the verify hint; mutate_*.py deletes each fix
python3 tests/test_dashboard_kpis_and_labels.py  # --kpis/--measure-kind, long bar labels, 3 engines
python3 tests/test_register.py               # the row register: sort/search/paging, group bands, hostile cell, no-JS
python3 tests/test_shared_core.py            # one reader, one numeric parse, five builders proven on it
python3 tests/test_onboarding.py             # the onboarding doc: every command and flag it shows is real
python3 tests/test_docs_readers.py           # every doc declares its reader, and the index files it that way
python3 tests/test_a11y_gate.py              # the accessibility verifier fails on a planted defect, and passes the shipped examples
python3 tests/test_comparison_dashboard.py   # sums, deltas, new/gone, the no-JS view, a hostile key, both languages
python3 tests/test_folder_index.py           # the folder front page: facts read from each artefact, bare files listed, no script
python3 tests/test_timeline.py               # the timeline: bars placed by their own dates, picture and table agree, refusals
python3 tests/test_gate_inputs.py  # every documented verify path and every mutation anchor still resolves
python3 tests/test_skill_tier_line.py  # every skill states its tier and cost before its first section
python3 tests/test_examples_are_current.py  # every generated example equals its own pinned rebuild, byte for byte
python3 tests/test_adrs.py                  # every ADR indexed, complete, and reachable
python3 tests/test_agent_bootstrap.py       # webpage + repo AI bootstrap and verb manifest in sync
```

One command runs every suite at once and prints one verdict
(`python3 tools/check_all.py`; `--no-browser` holds back the suites that need Playwright
and says so; `--fast` runs the fast static set that the pre-commit hook runs on every
commit). If you changed a template, shared token or builder, run the `refresh-artefacts`
dev skill (`skills/dev/refresh-artefacts/SKILL.md`) so committed examples, `test_i18n.py`
baselines and `examples/54-showcase/oversikt.html` stay byte-current.

`test_skill_links.py` covers `setup.py`, which decides whether to replace or preserve a
path in `~/.raiwork/skills` (and `--tool` targets); getting that wrong deletes a skill the
user wrote, or silently moves authority for a global tool into this checkout. Both happened
during development.

`test_row_24_26_checks.py` covers the tenant-constraint gates for rows 24, 25 and 26 —
failures that cannot be reproduced locally, so a static check is the only mechanism that
can catch them. It scans the files git tracks, prints how many it resolved, and refuses
to report success on an empty list.

`test_verify_gate_browser.py` covers the one property above: no verdict of success
without a browser.

If you touched `templates/single-file-dashboard.html`, that is the only proof the change
is safe — the template is the whole product.

## Quirks worth carrying between sessions

- **Quick Look (iOS 13+/macOS) blocks JavaScript in HTML attachment previews** —
  Messages, Mail, and Files all use it when someone taps/opens an `.html` file sent as an
  attachment (not a link). Deliberate Apple security decision, not fixable from inside
  the file. `<noscript>` doesn't help (scripting is still "on" in the spec's eyes, Quick
  Look just won't run the specific script tags). Full writeup, root-caused against a real
  case, in `docs/11-responsiveness-and-browser-support.md` §3c — read it before touching
  the `#ingenkode`/canary pattern. **No client data or example content from that case
  belongs in this repo** — the pattern and the generic lesson do, the specific dashboard
  never should (see the "Never write a row into a file whose audience should not see it"
  rule above; the same boundary applies to *this* repo's own working tree, not just to
  what a dashboard emits).
  - Detection needs no JS-in-JS bootstrapping: a canary
    `<script>document.documentElement.className+=" js"</script>` as the first line in
    `<body>`, plus plain CSS keyed off its *absence* (`html:not(.js) …`). The `.js` class
    landing on `<html>` **is** the proof something ran.
  - Don't stop at a "this is broken" banner — pre-render the highest-value static facts
    directly into the markup a JS render would otherwise populate from empty. The JS
    overwrites it harmlessly when it does run.
  - Watch for *nested* hidden state: unblocking a container's `opacity:0` isn't enough if
    its children have their own independent `opacity:0` rule, gated on the same missing
    class one level down — the container becomes visible but stays empty.
  - Regression-test with a real no-JS render, not a visual guess: a Playwright context
    with `java_script_enabled=False`, load the file, assert body text stays above a
    floor. Cheap and permanent; keep it as a script, not a one-off check.
  - The actual fix for distribution is still a shared link (OneDrive/SharePoint), not a
    raw attachment — zero recipient guiding needed vs. a multi-step "save then open in
    a browser" instruction per recipient.
- **Mutation harnesses run in the background.** A harness that edits a file in place and
  restores it afterwards must never run under a foreground tool timeout. One was killed
  between the two steps and left a mutated tree that looked like a real build. See
  `docs/12-maintainability-conventions.md` §4.
- **Pillow on macOS**: `Image.open()` is lazy — the file isn't decoded yet. Calling
  `.convert(...)` or `.save(...)` on that handle without an explicit `.load()` first can
  silently write a truncated ~32-byte file with no exception. Always `img.load()`
  immediately after `Image.open()` before any transform, unless it's one unbroken
  `Image.open(...).convert(...)` expression.
- **A repo checkout can end up disconnected from its own `.git`** — e.g. `core.bare`
  flipped to `true` on a directory that still holds real working files. Every `git`
  command in it then fails with "this operation must be run in a work tree", edits made
  there never reach any commit, and any real data dropped into it (survey exports,
  client files) sits on disk outside version control's visibility entirely, invisible to
  `git status` and easy to forget about. Confirm `git rev-parse --show-toplevel` succeeds
  in whatever directory you're about to write real data into, before you write it.

## Things that are deliberately not here

Don't add them without a conversation (and see [`docs/adr/README.md`](docs/adr/README.md)
for the recorded decisions behind these boundaries):

- a semantic layer or lineage graph. Provenance is written into each dashboard (source,
  extract time, requester) and is traceable by reading the file
- a JS framework or bundler — kills the zero-prerequisite property
- row-level anything — see rule 1
- a server — the artefact is a file; if a change needs a server, it's the wrong change

## 8. The public page at tun.community is not in this repo

Do not add a copy of it here. I already did, and it was a mistake worth writing down.

Its source is a Go stdlib static-server stack, with the page `go:embed`'d into a
`FROM scratch` binary, living in the maintainer's **private testmiljø repository** (stack
`testserver/stacks/tun-site`, path recorded in project memory). It deploys by cron on a
self-hosted box: a pull every five minutes plus `docker compose up -d`, reached publicly
through a Cloudflare tunnel. There is no Cloudflare deploy step and no credential to hold.

That stack already has stronger gates than a copy here could have. `web/page_test.go` runs
inside the Docker build and fails it if the page grows past its size budget, gains any
external script or network dependency, loses its provenance block, or loses the fence around
the interest link. `tools/verify-live.sh` fetches the public URL and compares it **byte for
byte** with the source, because Cloudflare rewrites HTML at the edge and once silently
injected `email-decode.min.js`.

The lessons from running it live there too, in that stack's README and tests: a
content-derived ETag instead of a fixed date (an old `If-Modified-Since` once kept a
returning reader on the old page), a `308` to HTTPS keyed on `X-Forwarded-Proto`, the
security headers (`default-src 'none'`, `nosniff`), and which edge features rewrite HTML.
Read them there. Do not copy them here.

Two things follow:

1. **A copy here is worse than no copy.** Fetching the live page gives you the
   *post-edge* bytes: Cloudflare strips the `<!--email_off-->` fence, so a copy taken that
   way has quietly lost the one defence against having its only call to action rewritten.
   Deploying from such a copy would reintroduce the exact bug that stack documents.
2. **Edit the page in the testmiljø repo, never here.** Then run its own verifier and
   `verify-live.sh` afterwards.

What belongs in this repo is the licence the page describes: `LICENSE` and
`COPYING.ARTEFACT-EXCEPTION`. What the page claims about that licence is a publication
decision, and the page is a public surface: get the wording approved before pushing, since
a push deploys it within five minutes with no further confirmation.
