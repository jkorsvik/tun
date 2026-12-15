# AI recipes: make one Tún file with your assistant

**What can your tool do?** Choose the simplest route for your task. A chat can work
with a recipe as text. Running the toolkit requires a way to execute its code.

- **Just a browser.** Try [a working example](https://jkorsvik.github.io/tun/?example=55#en) or [make a register in Studio](https://jkorsvik.github.io/tun/studio-en.html).
- **Chat only.** [Copy a prompt for an editable checklist](../../START-HERE.md#any-ai-chat). Ask for a file or the full HTML and check the saved copy in a browser.
- **Chat with attachments.** Add the plain-text recipe in [English](tun-chat-en.txt) or [Norwegian](tun-chat-nb.txt) and describe your task. You can also paste the recipe into the conversation.
- **Files and Python.** [Get the toolkit](../../INSTALL.md). Run the reference build below yourself or ask your coding assistant to run it.
- **An assistant that reads skills.** [Install Tún for your tool](../../INSTALL.md#copy-tun-skills-to-your-assistant), then pick your product in the table.
- **Shared changes.** Use the [local decision log](../../examples/56-functional-app/README.md) as a starting point. Agree on storage and access before connecting a shared backend.

The reference recipes use [the same synthetic CSV](fixtures/excuses.csv) and [the same acceptance checks](common-contract.md). The result is `tun-recipe.html`: four rows, total 10, Traffic total 5. A file preview, an app link, or a code block is not the result. If your assistant cannot run Tún, use **Tún Studio** in your browser or run the local toolkit command and ask the assistant to help with the data or the brief.

[Open or download the reference HTML](fixtures/tun-recipe.html) to try it without installing anything. On GitHub, use the file download control, then open the downloaded file in your browser.

> **No terminal / browser-only fast path:** If your assistant cannot execute Python (or you have no terminal at all), open [**Tún Studio**](https://jkorsvik.github.io/tun/studio-en.html) — a 100% offline in-browser builder (also buildable locally with `python3 tools/tun.py build studio --out work/tun-studio.html`, `py -3` on Windows). Drop in a `.csv`, `.tsv`, `.json`, or multi-sheet `.xlsx` file to build a self-contained dashboard, a row register, a paired ZIP (`HTML` + `data.js`), or a browser-side **Rule-1 Split-to-ZIP** archive with one isolated folder per audience and a SHA-256 `SPLIT-MANIFEST.txt`.
>
> **Have a terminal for day-to-day data?** Once the canonical `tools/ai_recipe.py` check passes, use the unified CLI (`tools/tun.py`): `tun inspect`, `tun auto`, `tun split`, `tun refresh`, and `tun verify` (`python3 tools/tun.py <command>`, `py -3` on Windows) — or zero-clone with `uv`: `uvx --from git+https://github.com/jkorsvik/tun tun auto <file.xlsx>`.

## Choose your tool (capability matrix)

These entries describe the documented route to try, not what every account can do. Edition, permissions and tool settings matter. **Native product runs are not recorded** unless a recipe gives a tool version, OS, date and result. The local toolkit and browser checks below are independent of the assistant.

| Tool | Route / setup | Can read repo / skills | Can run terminal / Python | Can open browser | Best fallback when blocked | Recipe |
|---|---|---|---|---|---|---|
| **RAIWork** | Marketplace (`raicode manage marketplace install plugin/tun@0.1.9 --accept=skills`) + checkout | Yes (repo + Marketplace skills) | Yes (Bash tool, with approval) | Headless via `ai_recipe.py browser`; manual look required | Local terminal `tools/ai_recipe.py` / `tools/tun.py` | [raiwork.md](raiwork.md) |
| **Microsoft 365 Copilot Chat** | Web chat; attach CSV or upload skill Markdown (< 20 KB) | No repo; skills uploadable | No | No | [Tún Studio](https://jkorsvik.github.io/tun/studio-en.html) or local `tools/tun.py` | [microsoft-365-copilot.md](microsoft-365-copilot.md) |
| **Copilot in Edge** | Edge sidebar reading open tabs and PDFs | Open tabs only; no repo skills | No | Manual only (Edge is your browser) | [Tún Studio](https://jkorsvik.github.io/tun/studio-en.html) or local `tools/tun.py` | [edge-copilot.md](edge-copilot.md) |
| **GitHub Copilot in VS Code** | `setup.py --install --tool copilot` (or `.github/skills/`) + Agent mode | Yes (`~/.copilot/skills/`, `.github/skills/`, `AGENTS.md`) | Yes (integrated terminal, with approval) | Headless Playwright if provisioned; manual look required | VS Code terminal `tools/ai_recipe.py` / `tools/tun.py` | [github-copilot-vscode.md](github-copilot-vscode.md) |
| **GitHub Copilot coding agent** | GitHub issue assigned to Copilot; repo `.github/skills/` | Yes (repo files, `AGENTS.md`, `.github/skills/`) | Yes (GitHub Actions runner, 59-min cap) | No (headless runner only; inspect PR file locally) | Run locally with `tools/ai_recipe.py` / `tools/tun.py` | [github-copilot-coding-agent.md](github-copilot-coding-agent.md) |
| **Claude Code** | `setup.py --install --tool claude` (or `.claude/skills/`) | Yes (`~/.claude/skills/`, `CLAUDE.md`, `AGENTS.md`) | Yes (with approval) | Headless Playwright if provisioned; manual look required | Local shell `tools/ai_recipe.py` / `tools/tun.py` | [claude-code.md](claude-code.md) |
| **Claude.ai export** | Web chat with **Create and edit files** enabled | No repo | Cloud sandbox only (no repo) | Hosted preview only (not local verification) | [Tún Studio](https://jkorsvik.github.io/tun/studio-en.html) or local `tools/tun.py` | [claude-artifacts.md](claude-artifacts.md) |
| **ChatGPT** | Web chat with **Code Interpreter & Data Analysis** | No repo | Isolated Python sandbox (no network/repo) | No | [Tún Studio](https://jkorsvik.github.io/tun/studio-en.html) or local `tools/tun.py` | [chatgpt.md](chatgpt.md) |
| **Codex** | `setup.py --install --tool codex` (alias for `agents`) | Yes (`~/.agents/skills/`, `.agents/skills/`, `AGENTS.md`) | Yes (offline sandbox by default) | No inside sandbox; run `browser` outside sandbox | Local shell `tools/ai_recipe.py` / `tools/tun.py` | [codex.md](codex.md) |
| **Gemini CLI** | `setup.py --install --tool agents` (or `--tool gemini`) | Yes (`~/.agents/skills/`, `~/.gemini/skills/`, `GEMINI.md`) | Yes (with `activate_skill` + shell approval) | Headless Playwright if provisioned; manual look required | Local shell `tools/ai_recipe.py` / `tools/tun.py` | [gemini-cli.md](gemini-cli.md) |
| **Gemini web / Google AI Studio** | Web chat; attach CSV (or read-only code folder) | Read-only folder upload; no execution | No | No | [Tún Studio](https://jkorsvik.github.io/tun/studio-en.html) or local `tools/tun.py` | [gemini-web.md](gemini-web.md) |
| **Cursor** | `setup.py --install --tool cursor` + `.cursor/rules/*.mdc` or `AGENTS.md` | Yes (`~/.cursor/skills/`, `AGENTS.md`, `.cursor/rules/*.mdc`) | Yes (terminal tool) | Built-in browser tool; still run `ai_recipe.py browser` + manual look | Cursor terminal `tools/ai_recipe.py` / `tools/tun.py` | [cursor.md](cursor.md) |
| **Windsurf / Devin Desktop** | `setup.py --install --tool windsurf` (or `--tool agents`) + **Devin Local** | Yes (`AGENTS.md`, `.devin/rules/*.md`, legacy `.windsurf/`) | Yes (per permission rules) | Previews need a dev server; use `ai_recipe.py browser` + manual look | IDE terminal `tools/ai_recipe.py` / `tools/tun.py` | [windsurf.md](windsurf.md) |
| **Cline / Roo Code** | `setup.py --install --tool cline` (or `--tool roo`) + `AGENTS.md` | Yes (`~/.agents/skills/`, `AGENTS.md`, `.clinerules/`, `.roo/rules/`) | Yes (with approval) | Cline documented / Roo unconfirmed; use `ai_recipe.py browser` + manual look | VS Code terminal `tools/ai_recipe.py` / `tools/tun.py` | [cline-roo.md](cline-roo.md) |
| **JetBrains AI Assistant / Junie** | `setup.py --install --tool junie` + `AGENTS.md` / `.aiassistant/rules/` | Yes (`AGENTS.md` for agents, `.aiassistant/rules/` for chat) | Unconfirmed in docs; use IDE terminal | No browser tool; open from Project view or run `browser` | IDE terminal `tools/ai_recipe.py` / `tools/tun.py` | [jetbrains.md](jetbrains.md) |
| **Visual Studio** | VS 2022 17.14+ / VS 2026 + Copilot Agent mode + `.github/copilot-instructions.md` | Yes (`.github/copilot-instructions.md` when enabled; no `AGENTS.md`) | Yes (with confirmation; IntelliCode alone cannot) | No browser tool; open in default browser + run `browser` | **View → Terminal** `tools/ai_recipe.py` / `tools/tun.py` | [visual-studio.md](visual-studio.md) |

## No AI or no access?

- **Browser only (zero Python):** open [**Tún Studio**](https://jkorsvik.github.io/tun/studio-en.html) and drag in `fixtures/excuses.csv` or your own `.csv`/`.tsv`/`.json`/`.xlsx` file.
- **Local Python (canonical recipe):** from the toolkit root, run `python3 tools/ai_recipe.py build` (Windows: `py -3 tools/ai_recipe.py build`). Open `work/ai-recipes/tun-recipe.html`. This is the same file the recipes aim to produce. Run `check` and then `browser`, followed by the manual visual checks in [the common contract](common-contract.md).

Tún maintainers own these recipes. When a tool changes, update its source links and record what actually ran. Do not update a test date based on documentation alone.
