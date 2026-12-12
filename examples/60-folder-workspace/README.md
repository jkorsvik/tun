# 60. Connected Folder Workspace: a small local workspace in one file

A static snapshot travels cleanly as one file, but sometimes a team works out of a
shared OneDrive or local folder with notes, CSV extracts, and checklists side by side.
This shape answers the question: **"Give me a small workspace connected to a folder I
choose, with notes, extracts, and attachments in one place — with explicit read/write
permission and conflict protection."**

A **Connected Folder Workspace** carries three transparent operating modes in one
self-contained HTML file:

1. **Embedded snapshot mode (default on load & without JavaScript)** — ships the seed
   notes, CSV extract table, JSON checklist, and workspace rules directly inside the file
   so the page is immediately readable offline and in Quick Look / Mail previews.
2. **Connected folder mode (`window.showDirectoryPicker()` in Chromium / Edge)** — lets
   the reader connect a local folder explicitly, displays a live `Read-only` or
   `Read/Write` permission badge, lists allowed files (`.md`, `.txt`, `.csv`, `.json`,
   `.html` while ignoring hidden dotfiles/dirs like `.git` and skipping files over 5 MB),
   formats CSV extracts as tables, edits notes, creates validated new `.md`/`.txt` notes,
   and **blocks silent overwrites** whenever a file changed on disk after opening.
3. **Fallback folder mode (`<input type="file" webkitdirectory>` in Firefox / Safari)** —
   when `window.showDirectoryPicker` is unavailable, hides the unsupported button, shows
   a clear compatibility notice, and enables the fallback folder chooser so readers can
   still browse, edit, and download updated copies cleanly.

## Build it

```bash
python3 tools/build_folder_workspace.py \
  --data examples/60-folder-workspace/arbeidsrom.json \
  --title "Kvartalsavslutning Q4 — Mappearbeidsrom" \
  --source "Syntetisk arbeidsromdata (arbeidsrom.json)" \
  --requested-by "Økonomi- og rapporteringsgruppe" \
  --lang nb \
  --out examples/60-folder-workspace/mappe-arbeidsrom.html
```

To reproduce the committed example byte for byte, prefix the command with the pinned clock
`TZ=UTC SOURCE_DATE_EPOCH=1792836000`. For English chrome, pass `--lang en` with an English
`--title` and `--source` to an output path outside this pinned example.

## Verify

```bash
uv run --extra verify python3 tests/test_folder_workspace.py
uv run --extra verify python3 tools/verify_standalone_core.py examples/60-folder-workspace/mappe-arbeidsrom.html --no-screenshots
uv run --extra verify python3 tools/verify_viewports.py examples/60-folder-workspace/mappe-arbeidsrom.html --no-screenshots
uv run --extra verify python3 tools/verify_a11y.py examples/60-folder-workspace/mappe-arbeidsrom.html
uv run --extra verify python3 tools/verify_a11y.py examples/60-folder-workspace/mappe-arbeidsrom.html --dark
uv run --extra verify python3 tools/verify_a11y.py examples/60-folder-workspace/mappe-arbeidsrom.html --theme dark
```

## The rules it carries

* **The folder permissions are the access boundary.** Nothing is sent to a server or
  synced behind the scenes. If different audiences need different data, give each
  audience its own folder and seed build.
* **No silent overwrites.** Before saving back to a connected folder, the workspace
  re-reads the file handle and compares `lastModified`, byte size, and content digest
  against what was loaded. On mismatch it blocks the write and asks the user to either
  reload from disk or overwrite explicitly.
* **Untrusted `.html` files are never executed.** Any `.html` file inside a connected
  folder is shown only as read-only metadata and an escaped plain-text source snippet —
  never injected via `innerHTML` or an un-sandboxed frame.
* **Full static parity without JavaScript.** Every seed note, CSV table, JSON checklist,
  and workspace rule is pre-rendered in semantic HTML so Quick Look and no-JS readers
  see the complete snapshot.
* **Zero `eval`, zero `new Function`, zero `innerHTML`.** All dynamic DOM updates use
  `createElement`, `textContent`, and `DocumentFragment`.

## Refusals

The builder stops with an actionable error message on:

* missing or empty `files` list, or invalid JSON structure;
* `null` or non-string values in required or optional text fields;
* unsafe seed filenames: path separators (`/` or `\`), parent-directory traversal (`..`
  or percent-encoded `%2e%2e`), hidden dotfiles (`.git/config`, `.env`), leading or
  trailing whitespace, control characters, Windows reserved device names (`CON`, `PRN`,
  `AUX`, `NUL`, `COM1`–`COM9`, `LPT1`–`LPT9`), unsupported extensions, or duplicate names
  (case-insensitive);
* unsupported seed file `kind` (only `markdown`, `text`, `csv`, `json`);
* seed file content exceeding the per-file (512 KB) or total (2 MB) embedded seed ceiling;
* non-ISO or invalid calendar dates (`YYYY-MM-DD` required).
