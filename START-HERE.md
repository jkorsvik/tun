# Start here

Tún turns tables, notes and briefs into standalone offline HTML files: dashboards, slide
decks and printable reports that anyone can open in a browser with no server or login.
A recipe describes what to build and how to check it.

[Explore the gallery (60 runnable examples)](https://jkorsvik.github.io/tun/?example=57#en) · [Norsk](https://jkorsvik.github.io/tun/?example=59#nb) · [tun.community](https://tun.community) · [Install guide](INSTALL.md) · [AI bootstrap (`llms.txt`)](llms.txt)

## Just a browser

Start with one of the three core examples: the
[payments dashboard](https://jkorsvik.github.io/tun/examples/03-cube-dashboard/transaksjoner.html),
the [portable slide deck](https://jkorsvik.github.io/tun/examples/18-portable-slide-deck/maalebandet.html),
or the [printable one-pager](https://jkorsvik.github.io/tun/examples/37-printable-onepager/ett-ark.html).
On any gallery example, choose **Download HTML**, open the file directly in your browser,
turn off the network and try it again. A document preview may disable editing.

## Any AI chat

Copy this into the tool you already use, and paste your own data underneath:

> Turn the table or CSV below into one self-contained HTML overview I can filter by team
> and month. Show clear totals that add up, a chart, and the rows behind the numbers.
> Use plain HTML, CSS, and minimal JavaScript with zero external dependencies so it works
> offline. Give me the complete file, or the complete code if you cannot attach a file.

Two other prompts that work well:
- **Meeting notes -> decision log:** *"Turn these meeting notes into one clean offline HTML page with decisions made, owners, dates, and what is still open."*
- **Status update -> slide deck:** *"Turn this status update into a 6-slide offline HTML presentation I can step through with arrow keys and read cleanly on a phone."*

For code only, copy everything from `<!DOCTYPE html>` to `</html>` into a plain-text editor
and save it as `overview.html`. Open it in a browser, switch off the network, and test a filter.
A chat can also draft the brief if it cannot generate files.
To use the maintained builders and checks, pick a coding assistant or Python route below.

## Give your chat a recipe

Attach the short Tún recipe in [English](docs/ai-recipes/tun-chat-en.txt) or
[Norwegian](docs/ai-recipes/tun-chat-nb.txt), or paste it above your request.
Try asking for a handover note. Type a line, save a new copy, then reopen it
offline. Only put content in the chat that you may share with that service.

## More ways to build

- **Python only.** In the extracted toolkit folder run `python3 tools/ai_recipe.py build`
  or `py -3 tools/ai_recipe.py build` on Windows. Open `work/ai-recipes/tun-recipe.html`.
  The total should be 10, then 5 when you filter to Traffic.
- **An assistant with file access and a terminal.** Follow the setup request below.
- **An app with saved changes.** Try the [local decision log](examples/56-functional-app/README.md).
  Share the exported HTML with readers. For shared writes, connect a backend of your choice
  and check permissions on the server. See [hosting and preview support](docs/26-hosting.md).

If an example is missing, [suggest a task or contribute a recipe](CONTRIBUTING.md).
A clear description of what you need helps even if you never write code.

## Set up a coding assistant

Paste this single sentence into Claude Code, GitHub Copilot, VS Code, Cursor, Codex,
Gemini CLI, Windsurf, OpenCode or RAIWork:

```text
Set up Tún from https://github.com/jkorsvik/tun for this tool, check that it works, and introduce me to the Tún verbs.
```

*(Referencing `https://jkorsvik.github.io/tun/` works too — the Explorer carries the same
setup instructions and links to `llms.txt`.)*

## Choose your route

### 1. Coding assistant (Claude Code, Copilot, VS Code, Cursor, Codex, Gemini CLI, Windsurf, OpenCode, RAIWork)

Get the toolkit by ZIP or Git — [Install Tún for your tool](INSTALL.md) — then install the
open [Agent Skills](https://agentskills.io/specification) for it (on Windows, use `py -3`
instead of `python3`). See [the AI recipes](docs/ai-recipes/README.md) for platform-specific
steps and the same synthetic build to check against:

**No git?** You do not need it. Open <https://github.com/jkorsvik/tun>, choose
**Code → Download ZIP**, and extract it. Everything in the toolkit is ordinary files.
Then open a terminal **inside the extracted folder** — the one holding `setup.py` — and
run the command for your tool. Opening it one level up gives
`can't open file 'setup.py'`, which is the step people get wrong.

| Tool | Run in the extracted folder |
|---|---|
| Detect installed tools automatically | `python3 setup.py --tool auto` |
| Claude Code | `python3 setup.py --tool claude` (or `--install --tool claude` for skills only) |
| Codex, Gemini CLI, GitHub Copilot, VS Code, OpenCode, Goose, Amp, Antigravity, Cline, Roo, Junie | `python3 setup.py --tool agents` (or `--install --tool agents` for skills only) |
| Cursor (personal + Cloud Agents sync) | `python3 setup.py --tool cursor` (or `--install --tool cursor`) |
| Windsurf | `python3 setup.py --tool windsurf` (or `--install --tool windsurf`) |
| RAIWork | Install from [Marketplace](INSTALL.md#raiwork-marketplace), or `python3 setup.py` in a clone |

Once installed, the skills work from **any folder** on your machine. Open your assistant
where your data lives and ask in plain words — or use a verb directly:

> Make a dashboard from `examples/01-hello-dashboard/salgsdata.csv`. Show amounts by
> product and the trend over months, with region as a filter.

### The verbs you get

Invoke them as `/tun-...` or just describe what you want in Norwegian or English:

| Verb | When to reach for it |
|---|---|
| **`tun-help`** | *"What can Tún do?"* — introduces Tún, picks the right shape, and states any approval cost up front |
| **`tun-new`** | *"Make a dashboard / scorecard / register / map / timeline / briefing pack / slide deck / folder workspace from this file"* (35 shapes, plus editable `.pptx` export) |
| **`tun-data`** | *"Update the numbers"* — refreshes an artefact in place (`--watch` / `--emit-schedule`), compares builds (`tun diff`), maintains `tun.json` manifests, or shows zero-tooling CSV drag-and-drop |
| **`tun-verify`** | *"Is this ready to send?"* — opens the file in a real browser (incl. `--cvd` colour-vision check) and shows a screenshot |
| **`tun-publish`** | *"Share this with the team"* — puts it in SharePoint, OneDrive or Atlassian Artifacts, generates a 1200×630 `tun preview-card`, and drafts the message |
| **`tun-process`** | *"Map how this process works"* — draws a swimlane diagram in one HTML file |
| **`tun-review`** | *"Let readers flag wrong rows"* — adds `--annotate` and reads pasted comment blocks back |
| **`tun-host`** | *"Does this need a web host or backend?"* — keeps portable files, static hosts and apps separate |
| **`tun-powerbi-escape`** | *"Move this report out of Power BI"* — turns it into a licence-free file |
| **`tun-for-communicators`** | *"Explain this without technical jargon"* — translates technical terms and messages |
| **`tun-feedback`** | *"Log an idea or something that broke"* — saves locally or prepares a GitHub issue |

### 2. No AI: build an example with Python

[Get the toolkit by ZIP or Git](INSTALL.md#get-the-toolkit). Requires Python 3.9 or later (tested on 3.12). The build commands below run from the extracted or cloned folder. On Windows, use PowerShell and `py -3`.

macOS or Linux:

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

Open `work/demo.html` in your browser. On Windows, paste the following single line into PowerShell instead of the macOS/Linux command above:

```powershell
py -3 tools/build_dashboard.py --data examples/01-hello-dashboard/salgsdata.csv --title "Salg per region og produkt 2026" --dimension Produkt --measure Belop --time Maaned --filters Region,Produkt,Kanal --source "Eksempeldata (syntetisk) - salgsdata.csv" --requested-by "Prosjekteier" --out work/demo.html
```

Then run `Invoke-Item work/demo.html` to open the file.

The builders use only the Python standard library. There is no package installation or
server to start.

### 3. ChatGPT, Grok or another chat bot

Upload a CSV containing data you may share, and paste this prompt:

```text
Turn the attached CSV into one self-contained HTML dashboard.
Include a short explanation, filters, a chart and the rows behind the numbers.
Put all CSS, JavaScript and data in the file. Use no remote resources.
Include the source, data extraction time and build time.
Use semantic HTML and clear labels.
Give me the complete HTML file and tell me to open it in a browser.
```

This is an unverified draft for small datasets (under ~100 rows): the bot writes its own code
(or adapts a reference from [the template catalog](templates/CATALOG.md)), not the tested Tún builders.
For larger tables or anything you intend to publish, use route 1 or 2 above for the full
toolkit and browser verification.

## Check before you share

Open the file and compare one number with the source. For a browser check with a
screenshot, install [uv](https://docs.astral.sh/uv/), then run:

```bash
uv sync --extra verify && uv run playwright install chromium
uv run python tools/verify_dashboard.py work/demo.html
```

Look at the screenshot. A successful build alone does not prove that the page is readable
or that its numbers are right.

Share only data your whole audience may see. A browser filter is not access control.
Split the data and give each audience its own file and folder when permissions differ.

## For AI agents sent here by a user

1. Get the toolkit: clone `https://github.com/jkorsvik/tun.git` (for example `~/tun` or `%USERPROFILE%\tun`) or download and extract the ZIP. Both are supported; [Install Tún](INSTALL.md#get-the-toolkit) names the folder to stand in.
2. Run `python3 setup.py --tool <your-harness>` (`py -3` on Windows; use `claude`, `cursor`, `windsurf`, `agents` for Codex/Gemini CLI/Copilot/VS Code/OpenCode/Goose/Amp, or `auto`).
3. Confirm the smoke test succeeded; when the user asks you to build an artefact from their own folder, resolve `<repo>/tools/...` from `.installed-by-tun` and write outputs into the user's folder (never commit or write real data inside the Tún repo).
4. Reply in the user's language with a short welcome: what Tún produces, the main `tun-*` verbs above, the folder-permission rule, and an offer to build their first file now.

## Keep going

- [Onboarding in detail](docs/04-onboarding.md), including Windows differences and publishing
- [Examples](examples/README.md), one working file per artefact kind
- [Which shape answers which question](docs/33-artefact-shapes.md)
- [Contribute](CONTRIBUTING.md): report a real task, improve a skill or add an example
- [Source and licence](README.md): AGPL for the toolkit, with an exception for generated documents
