# Tún

**Turn spreadsheets, notes and data into one offline HTML file.**
Tún is a collection of plain-text AI recipes, stdlib-only Python builders and browser checks.
Give your AI assistant a table or a brief, and it produces a standalone report, dashboard or
presentation that opens in any browser with no server, no login and no external network calls.
Think of it as an interactive PDF shared like any ordinary file.

### What Tún is (and what it is not)

- **What it is:** Plain-text recipes (Agent Skills) and zero-dependency Python scripts that build self-contained, offline HTML files.
- **What it is not:** No cloud service, no SaaS platform, no server, no login, no connection to internal systems and no data sent anywhere. Access control stays on the folder: split data into separate files per audience instead of hiding rows behind browser filters. See [`SECURITY.md`](SECURITY.md).

### Three things you can replace today

- **Heavy spreadsheet -> filterable dashboard:** Try the [4M-row payments dashboard](https://jkorsvik.github.io/tun/examples/03-cube-dashboard/transaksjoner.html) or the [simple sales dashboard](https://jkorsvik.github.io/tun/examples/01-hello-dashboard/salg-dashboard.html). Once the payments dashboard loads, switch off Wi-Fi and select **Oslo** and **Vipps**. Look for **79 859** under *Rader i utvalg* (rows selected). The 0.83 MB HTML file holds grouped totals from 4 million synthetic transactions, while individual payments stay out of the file.
- **Slide deck -> presentation that works on phones:** Try the [portable slide deck](https://jkorsvik.github.io/tun/examples/18-portable-slide-deck/maalebandet.html). One offline file with keyboard and touch navigation, plus editable 16:9 `.pptx` export.
- **Word report -> clean, printable page:** Try the [printable one-pager](https://jkorsvik.github.io/tun/examples/37-printable-onepager/ett-ark.html). Reads cleanly in any browser and prints directly to A4 or PDF.

Not sure which format fits? See **[What are you trying to show? Pick the right file](docs/33-artefact-shapes.md)**.

### Don't use Tún for this

- Multiple people editing the same live numbers at once (use a database or shared web app instead).
- Hiding sensitive rows behind browser filters (split the data into separate folders per audience; anyone who opens a file can read every row inside it).
- Features inside SharePoint's preview that try to save or print out of the sandbox (download the file and open it locally when you need export or print).

[Explore 60 examples](https://jkorsvik.github.io/tun/?example=55#en) · [Norsk galleri](https://jkorsvik.github.io/tun/?example=59#nb) · [Start here](START-HERE.md) · [Security FAQ](SECURITY.md) · [Contribute an idea or example](CONTRIBUTING.md)

## Start with what you have

| What you have | What to try |
|---|---|
| Just a browser | Open the [gallery](https://jkorsvik.github.io/tun/?example=55#en), choose **Download HTML**, switch off Wi-Fi and open the file from your folder to test it offline. |
| Any AI chat | [Copy a starter prompt](START-HERE.md#any-ai-chat) or attach a Tún recipe in [English](docs/ai-recipes/tun-chat-en.txt) or [Norwegian](docs/ai-recipes/tun-chat-nb.txt), then describe your task. |
| A coding assistant | [Install the skills](INSTALL.md) or [choose your AI recipe](docs/ai-recipes/README.md). A tool with file and terminal access runs the tested builders and browser checks locally. |
| Python | [Download the toolkit](INSTALL.md#get-the-toolkit) and run `python3 tools/ai_recipe.py build` (`py -3 tools/ai_recipe.py build` on Windows). |
| A folder or local data | Explore a [connected folder](https://jkorsvik.github.io/tun/?example=60#en) or the [local decision log](examples/56-functional-app/README.md) and export a snapshot. |

## The idea in one paragraph

Keep the reusable method in the recipe. Put only the HTML, CSS, data and JavaScript that
the reader needs in the file. A standalone file works offline without external libraries.
Open it from a folder, share it through OneDrive, SharePoint or Google Drive, send a link
by email, or serve it over HTTP. Some previews restrict scripts, so test the downloaded
copy in a browser. When several people must update the same records, choose a backend
and enforce access there. [Compare ways to share](docs/26-hosting.md).

## Status

The sharing observations below describe [the environment where they were measured](docs/01-tenant-constraints.md).
Policies and preview support vary by organization.

| | |
|---|---|
| **Bundled mode** (one self-contained file) | ✅ **working, verified end to end** |
| **Paired mode** (dashboard + syncing `data.js`) | ✅ **working**. Swap the data and everyone sees new numbers, no rebuild |
| **Update with no tooling** | ✅ drag a CSV onto the dashboard, click *Lagre datafil*, drop the result in the folder |
| Internal sharing (SharePoint link) | ✅ works (`scope: organization`) |
| **External sharing** | ✅ **as a file** (email/attach), but ❌ *not* via SharePoint links (anonymous sharing blocked tenant-wide) |
| **Cube mode** (millions of rows, one file) | ✅ **working, verified**. The 0.83 MB demo groups 4 million rows into 115,200 cells. |
| **[Portable slide deck](examples/18-portable-slide-deck/README.md)** (one file, offline) | ✅ **working**. Responsive portrait/landscape controls, Chromium/WebKit matrix, guarded fullscreen, plus editable 16:9 `.pptx` export (`tun export-pptx` / `--pptx`) |
| In-page embedding (SPFx) | 🔶 designed, **blocked** on proving SPFx is approvable at Eksempel AS |
| Tier 3 (Parquet + DuckDB-WASM) | 🔶 designed. HTTP Range **measured and confirmed**, but it **cannot run from a portable file** and needs Tier 2 to host it |
| Skills | ✅ 11 written (`tun-help`, `-new`, `-data`, `-verify`, `-publish`, `-host`, `-process`, `-review`, `-feedback`, `tun-powerbi-escape`, `tun-for-communicators`) |
| Onboarding | ✅ [zero to published, Windows or macOS](docs/04-onboarding.md) |
| Shapes | ✅ 40 non-helper builders (35 shapes + workbook, Studio, Explorer, microapp and 1200×630 preview card), and a chooser: [which shape answers which question](docs/33-artefact-shapes.md) |

## Try it

You need Python 3. From a clone of this repo:

```bash
python3 tools/build_dashboard.py \
  --data examples/01-hello-dashboard/salgsdata.csv \
  --title "Salg per region og produkt 2026" \
  --dimension Produkt --measure Belop --time Maaned \
  --filters Region,Produkt,Kanal \
  --source "Eksempeldata (syntetisk) - salgsdata.csv" \
  --requested-by "Prosjekteier" \
  --out work/demo.html
```

Open `work/demo.html` in a browser and try a filter with the network off.

Before you share a file, prove it in a real browser. This needs
[uv](https://docs.astral.sh/uv/):

```bash
uv sync --extra verify && uv run playwright install chromium   # once
uv run python tools/verify_dashboard.py work/demo.html
```

**Use a coding assistant.** If it can read files and run commands, give it this request.

> *"Set up Tún from https://github.com/jkorsvik/tun for this tool, check that it works, and introduce me to the Tún verbs."*

Both the webpage and the repository carry [`llms.txt`](llms.txt) and [`START-HERE.md`](START-HERE.md)
so any agent knows how to clone, install the open [Agent Skills](https://agentskills.io/specification)
for its harness, and greet you with the verbs (`tun-help`, `tun-new`, `tun-data`,
`tun-verify`, `tun-publish`, `tun-process`, `tun-review` and more). Or install directly
(on Windows, use `py -3` instead of `python3`):

| Tool | Install |
|---|---|
| Auto-detect installed tools + machine check | `python3 setup.py --tool auto` |
| Claude Code | `python3 setup.py --tool claude` (or `--install --tool claude`, or `/plugin marketplace add jkorsvik/tun`) |
| Codex, Gemini CLI, GitHub Copilot, VS Code, OpenCode, Goose, Amp, Antigravity, Cline, Roo, Junie | `python3 setup.py --tool agents` (or `--install --tool agents` for skills only) |
| Cursor (personal + Cloud Agents sync) | `python3 setup.py --tool cursor` (or `--install --tool cursor`) |
| Windsurf | `python3 setup.py --tool windsurf` (or `--install --tool windsurf`) |
| RAIWork | Install from [Marketplace](INSTALL.md#raiwork-marketplace), or `python3 setup.py` in a clone |

For the platform-specific route — including a Download ZIP with no git, skills-only `--install`,
and 16 assistant recipes — see [Install Tún](INSTALL.md) and [the AI recipes](docs/ai-recipes/README.md).

Tested on 2026-10-08: Gemini CLI and Claude Code load every skill. Codex is checked in its
source code, the rest in each tool's own docs ([docs/28](docs/28-prior-art.md)).

**ChatGPT, Grok or another chat bot:** use the [starter prompt](START-HERE.md#3-chatgpt-grok-or-another-chat-bot).
The bot writes its own code, not the tested Tún builders. Use the Python or coding-assistant
route for the full toolkit and verification.

![Example dashboard](examples/01-hello-dashboard/preview.png)

That file is **0.14 MB**, has zero external dependencies, works offline, and needs no
licence to open.

---

<!-- attribution:start -->
> **Tún is a passion project, credited to the product owner and the maintainer.** <3
>
> The idea is Tunkallen's, the name is Tunkallen's, and the direction is his; deliberately
> open-ended. Jon-Mikkel builds the plumbing: the awkward platform constraints measured
> so nobody has to rediscover them, a working template, the gates that keep it honest,
> and a set of Agent Skills so building and sharing an artefact is a sentence rather
> than a project. Scaffolding, not a specification.
>
> Nobody asked for this and nothing depends on it. That is the point: it exists because
> sharing a number with a colleague should not cost a licence, a workspace and three
> weeks, and because finding out exactly *why* it does was interesting enough to keep
> going.
<!-- attribution:end -->

---

## How SharePoint actually handles HTML

In the measured tenant ([`docs/01-tenant-constraints.md`](docs/01-tenant-constraints.md)), two behaviours matter (policies and preview support vary by organization):

- **Inline preview works (row 28):** Opening an `.html` file in SharePoint's file preview ("hurtigvisning") **renders the page and runs JavaScript** inside a sandboxed `blob:` iframe (`sandbox="allow-scripts"`). What it blocks is leaving that frame: export/download buttons, `window.print()`, `allow-same-origin`, and `#hash`/`:target` navigation (rows 24 to 26 also note that literal `<script` text in comments breaks preview execution and `position: sticky`/`fixed` overlap on scroll).
- **Direct file URLs download instead of rendering (row 1):** Requesting the raw file URL returns `Content-Disposition: attachment` (and `.aspx` is downgraded to `application/octet-stream`). That is a deliberate XSS control, and Tún never tries to bypass it.

The reframe that makes it work:

> **The download is not a failure. It is the delivery mechanism.**
> SharePoint's preview is great for reading and filtering. When a reader wants to print,
> export, or keep an offline copy, they download the file and open it in their browser.

For larger datasets, Tún groups the rows into a **dense OLAP cube** and embeds it
in the HTML file. The browser unpacks it with `DecompressionStream`. In the
[original benchmark](docs/07-portable-cube.md), filter clicks took a median of
0.10 ms and the totals matched DuckDB queries on the raw data.

SharePoint also honours HTTP `Range` requests (`206 Partial Content`, confirmed), which
makes Parquet + DuckDB-WASM real, but **only from a hosted origin.** DuckDB-WASM cannot
boot from a `file://` page at all, so that path needs an SPFx web part. Measured and
corrected; the details are in the constraints doc.

## Read in this order

1. **[`docs/00-vision.md`](docs/00-vision.md)** (why, and the honest scope boundary vs Power BI)
2. **[`docs/01-tenant-constraints.md`](docs/01-tenant-constraints.md)** (what actually happens, measured)
3. **[`docs/02-architecture.md`](docs/02-architecture.md)** (the three delivery tiers and their governance cost)
4. **[`docs/03-skill-tree.md`](docs/03-skill-tree.md)** (the skills and how they compose)
5. **[`docs/04-onboarding.md`](docs/04-onboarding.md)** (zero to published, no dev experience assumed)
6. **[`docs/05-toolchain.md`](docs/05-toolchain.md)** (the skills, MCP servers and CLI tools needed, and why each)
7. **[`docs/06-way-of-working.md`](docs/06-way-of-working.md)** (the habits, `hotshot`, and which general skills help)
8. **[`docs/07-portable-cube.md`](docs/07-portable-cube.md)** (how millions of rows fit in a portable file, and what that costs you)

## Check your machine

```bash
python3 setup.py
```

Reports what's present, what's missing, and the exact command to fix each gap. Then it runs
a real build smoke test, and verifies it in a browser when Playwright is installed. It
changes two things: it points this clone's `core.hooksPath` at `tools/hooks` (the pre-commit
gate), and it installs the skills for your tool. Safe to re-run. `python3 setup.py --check`
changes nothing.


## The one rule

> **Never write a row into a file whose audience should not see it.**

The security boundary is the **folder**, not a filter. So when different people need
different data: **split the data before writing it** and give each audience its own folder.
Same dashboard shell, one `data.js` each. SharePoint enforces access, visibly and
auditably, which beats reasoning about a filter expression.

A filter in the browser hides nothing. The data is still in the file.

## Questions people ask

**Why not just use Power BI?**
Use Power BI when the answer depends on who is looking. A Tún file is a snapshot: you
rebuild it to refresh the numbers. It is for the many small reports where a licence per
viewer, a workspace and a publish step cost more than the report.
[docs/07](docs/07-portable-cube.md) has the table.

**Can I hide some rows from some readers?**
No. Everything in the file is readable by whoever opens it, so split the data and give each
audience its own folder ([the one rule](#the-one-rule)).

**Does it work on a phone?**
It depends on how the file arrives. Opened from a Teams preview card, it worked on a PC and
a phone. A OneDrive link pasted into an e-mail worked on the PC and did nothing on the phone
([docs/01](docs/01-tenant-constraints.md), row 22).

**Why are the charts empty in the Mac or iPhone preview?**
Quick Look turns JavaScript off on purpose. Open the file in a browser instead
([docs/11](docs/11-responsiveness-and-browser-support.md)).

**Can I send it outside my organisation?**
Yes, as an e-mail attachment. Anonymous SharePoint links were blocked in the tenant we
measured, and a file you have sent cannot be recalled, so check what is in it first
([docs/01](docs/01-tenant-constraints.md), row 11).

**How much data fits?**
A bundled dashboard carries its rows. In [cube mode](docs/07-portable-cube.md),
file size depends on how many combinations of filters you need. The payments demo
stores one set of totals per region, category, payment method, age group and month.
You can compare regions offline, but you cannot look up an individual payment.

**Does the file load anything from the internet?**
No. `tools/verify_dashboard.py` fails any file that references an outside http(s) resource,
and it renders the file from `file://` in a real browser.

**Can I use the files I make for paid work?**
Yes. You may share the files you generate under terms of your choice, on two conditions:
keep the Origin Notice (the provenance block in the file), and the file must not itself be
a tool that produces documents from data and templates the way Tún does
([Licence](#licence), [COPYING.ARTEFACT-EXCEPTION](COPYING.ARTEFACT-EXCEPTION)).

## Layout

```
docs/          vision, measured constraints, architecture, skill tree, onboarding
skills/        open Agent Skills in plain prose (11 user verbs + 6 dev skills; edit freely)
templates/     dashboard, cube and portable slide-deck templates; no framework
tools/         builders and generic/browser verification tools
probe/         tenant-probe.py, re-verify the constraints in any tenant
examples/      working dashboards, reports and slide decks with sample data
```

## Contributing

The skills are prose, not code. If your AI assistant does something the wrong way, fix the
instruction in `skills/*/SKILL.md` and re-run `setup.py`. Business knowledge about how
reports are really consumed is more valuable here than engineering.

Two standing rules:

1. **`tun-verify` must pass before anything is published.** A clean build is not
   evidence; inspect the artefact.
2. **If a tenant constraint changes, update `docs/01-tenant-constraints.md` in the same
   commit** as whatever you change in response. Re-check with
   `python3 probe/tenant-probe.py`.
3. **Never commit real customer/client data into this repo, not even in scratch form.**
   `work/<task>/` is where a real deliverable gets built; it's gitignored on purpose. See
   `AGENTS.md` rule 6 for what happens when that boundary slips.

See [`ROADMAP.md`](ROADMAP.md) for what's next.

## Project files

- [`CONTRIBUTING.md`](CONTRIBUTING.md): how to run the gates and the tests
- [`SECURITY.md`](SECURITY.md): scope, private reporting, and the enterprise security & OSS FAQ
- [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md): Contributor Covenant 2.1
- [`CHANGELOG.md`](CHANGELOG.md): what changed

## Licence

Tún is free software under the **GNU Affero General Public License v3 or later**
([`LICENSE`](LICENSE)).

**Documents you generate are yours.** Tún copies its own markup, CSS and templates into
every dashboard, deck or report it builds, so without an explicit permission each of those
documents could count as a covered work and its recipient could demand corresponding
source. The [Tún Artefact Exception](COPYING.ARTEFACT-EXCEPTION), an additional permission
under AGPLv3 section 7, removes that: you may convey a generated artefact, and the data it
carries, under any terms you like.

Two conditions, both narrow. The artefact must not itself be a competing generator, and it
must keep its **Origin Notice**: the provenance line naming Tún and where to find the
project. That notice does **not** have to be visible to a reader. Keeping it in the
provenance block is enough, and any visible "made with Tún" text is a removable default. So
an unbranded client report is fine; the file still says where it came from to anyone who
opens its source. `tests/test_origin_notice.py` gates it.

Modifying Tún itself, and passing that modified version to someone else, stays under the
AGPL: share the corresponding source. Section 13 extends that to making a **modified**
version available to users over a network. That is deliberate, and it is what keeps a hosted
fork's improvements reachable. Running an unmodified copy triggers nothing. See
[`docs/17-licensing.md`](docs/17-licensing.md) for why AGPL was chosen over GPL, and why
that choice does not by itself achieve attribution.

Documentation and examples are CC BY-SA 4.0. The name and logo are not covered by the code
licence; see [`docs/18-naming.md`](docs/18-naming.md).
The trademark policy is [`TRADEMARK.md`](TRADEMARK.md).
