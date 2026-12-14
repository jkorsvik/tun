---
name: tun-data
description: Refresh the data in an existing standalone dashboard, or add a new data source to it. Converts Excel to a usable format, re-extracts from the source, and rebuilds the file in place so existing share links keep working. Use when dashboard numbers are stale, someone asks to update or refresh a dashboard, or wants to point it at different data.
license: AGPL-3.0-or-later
metadata:
  version: "0.2.2"
  author: The Tún authors
  homepage: "https://tun.community"
---

# Refresh or repoint a dashboard's data

**Tier and cost, for the first reply:** Tier 1, no approvals and no licence. A refresh
writes new numbers into a folder that already has its audience; the cost is that the old
numbers are replaced, so rebuild rather than hand-edit.

**Check first whether the user even needs you.** A paired dashboard can be updated with no
tooling at all, and if that fits, say so instead of doing it for them — it makes them
self-sufficient, which is worth more than one refresh.

**Toolkit path:** Commands in `tools/` live in the Tún checkout (`repo:` in
`.installed-by-tun` next to this `SKILL.md`, or `TUN_HOME`). Write refreshed files in the
user's folder, never inside the Tún repository.

## The no-tooling routes (offer these first)

**A — drag in, click, drag out.** No text editing, no terminal.

1. Open the dashboard and **drag a CSV onto it** — it re-renders immediately with the new
   numbers, and the header says *"ikke lagret ennå"* so nobody mistakes it for published.
2. Click **"Lagre datafil (data.js)"** — the dashboard writes the data file for you.
3. Drop that `data.js` into the SharePoint folder next to the dashboard.

Everyone with the folder synced sees the new numbers next time they open it. Norwegian
number formats (`1 500 000,50`) are parsed correctly, and a column only becomes numeric if
every value in it parses — so an ID column survives as text.

**B — edit `data.js` in Notepad.** For a small hand-maintained table. The file can carry
raw CSV between backticks:

```js
window.DASHBOARD_CSV = `Maaned,Region,Belop
2026-01,Oslo,1500000
2026-02,Bergen,2500000`;
window.DASHBOARD_META = {generated:"2026-09-04", source:"manuelt vedlikeholdt", rows:2};
```

Paste the new CSV between the backticks, save. That's the whole update.

## When you should do it (route C)

Take over when the refresh involves real work: re-running a query, joining sources,
aggregating to a coarser grain, or converting from Excel. Then continue below.

## Step 1 — Find out what it was built from

Read the provenance block at the top of the dashboard HTML:

```bash
head -30 <dashboard.html>
```

It records the source description, extract timestamp, build timestamp, requester, and
the row count. That tells you what to re-extract and what the numbers should roughly
look like afterwards.

If the provenance block is missing, the dashboard predates the convention or was
hand-edited. Reconstruct what you can, ask the user, and **make sure the rebuild has a
proper one.**

## Step 2 — Get fresh data in the same shape

The rebuild only works if the new extract has the **same column names**. If columns
were renamed or dropped upstream, the build will fail its own checks — that is the
intended behaviour, not a bug to work around. Tell the user what changed.

**Excel (`.xlsx`)** — convert to CSV. Prefer stdlib-free options in this order:

```bash
# 1. if the file is simple, ask the user to "Save As CSV" — zero tooling, zero risk
# 2. otherwise, a converter (only if already available):
python3 -c "
import openpyxl, csv, sys
wb = openpyxl.load_workbook(sys.argv[1], data_only=True)   # data_only: values, not formulas
ws = wb[sys.argv[3]] if len(sys.argv) > 3 else wb.active
with open(sys.argv[2], 'w', newline='', encoding='utf-8') as f:
    csv.writer(f).writerows(ws.values)
" input.xlsx output.csv [SheetName]
```

⚠️ `data_only=True` matters — without it you get formula strings instead of values and
every numeric column silently becomes text. If openpyxl is not installed, do not
install a toolchain on the user's behalf for a one-off; ask them to Save As CSV.

**A query (Snowflake etc.)** — re-run it and write the result to CSV. Record the query
text in `--source` so the next refresh is reproducible.

**Sanity-check the extract before rebuilding.** Row count in the same ballpark as last
time? If it dropped by 90%, something upstream broke — say so instead of shipping a
dashboard that quietly shows a tenth of the business.

## Step 3 — Rebuild in place

For any dashboard (bundled or paired), register, or `tun split` directory, **`tun refresh`**
reads the existing artefact's embedded columns, filters, language, provenance, and theme,
rebuilds atomically in a staging folder, runs `--verify`, swaps in place only on success,
and prints the exact before/after row and headline deltas (warning loudly if rows drop >50%):

```bash
python3 tools/tun.py refresh <dashboard.html | split-dir/> --data <fresh.xlsx> --verify
```

On Windows, `python3` is `py -3`. Without cloning (`uv` installed):
`uvx --from git+https://github.com/jkorsvik/tun tun refresh <target> --data <fresh.xlsx>`.

Or run `build_dashboard.py` directly when you need to change columns, `--kpis`,
`--measure-kind`, or `--favicon` (keep the original favicon and `--no-tun-hint` choices):

```bash
python3 tools/build_dashboard.py \
  --data <fresh.csv> \
  --title "<same title>" \
  --dimension <same> --measure <same> --time <same> \
  --filters <same> \
  --source "<source description>" \
  --requested-by "<original requester>" \
  --out <same/path/dashboard.html>
```

Overwriting the same path is deliberate: the share link keeps working and SharePoint
keeps the old version in its version history.

## Step 4 — Verify, then compare

```bash
python3 tools/verify_dashboard.py <dashboard.html>
python3 tools/tun.py diff <old.html> <new.html> --threshold 10 --out work/endringer.html
```

Then do the thing that catches real errors: **compare the new headline number to the
old one** and say it out loud (`tun diff` computes the exact moved dimensions, row delta,
and major-change warnings across dashboards, registers, calculators, project rooms, and
tables, and `--fail-on-major` gates automated runs):

> "Total Belop went from 648 924 441 to 701 233 908 — up 8%, and there are 40 more rows.
> That looks like a normal month."

If a number moved implausibly, investigate before publishing. This comparison is the
main defence against a broken extract sailing through every automated check.
If the folder holds several artefacts, write or verify a sidecar SHA-256 manifest with
`python3 tools/tun.py manifest <folder>` (`--check` verifies every file before sharing;
`tools/build_index.py` reads verified `tun.json` entries automatically).

## Step 5 — Republish

Copy over the published copy (`tun-publish`), same path. Then tell the user what
the new "as of" date is, because that is the only thing that visibly changed.

**Published in Atlassian Artifacts?** Then a refresh is a new version on the same
published copy: follow `tun-publish`, *Destination C*, steps 2 to 7, and pass the published file's
`id` (the path segment after `/artifacts/` in its link) to `publishArtifact`. The link,
the shares and any Confluence embed stay as they are. The no-tooling routes above do not
apply there: the published copy is one file, so a swapped `data.js` never reaches it.

## Adding a new data source

To combine sources, join them into one flat table **before** building — the template
takes a single array of rows. Do the join in Python or SQL, keep the joined extract, and
describe both sources in `--source`.

If the two sources have different grains, aggregate to the coarser one first. Silently
fanning out rows through a join is the fastest way to produce a dashboard that
double-counts.

## Automating a recurring refresh

Once the manual refresh has run cleanly a few times, you can either **watch a synced file
live** or **generate a native OS schedule snippet** — zero server, zero daemon framework:

```bash
# Watch a source file (SHA-256 content dedup ignores OneDrive metadata touches;
# corrupt or in-progress saves leave the live artefact intact):
python3 tools/tun.py refresh <dashboard.html | split-dir/> --data <source.csv> \
  --watch --interval 5 --verify

# Emit a ready-to-install OS schedule (cron | systemd | launchd | schtasks):
python3 tools/tun.py refresh <dashboard.html | split-dir/> --data <source.csv> \
  --emit-schedule schtasks --cadence weekdays --at 07:30 --job-name <slug> --verify
```

- `--cadence` accepts `every-15m`, `hourly`, `daily`, `weekdays`, or `weekly`; `--at HH:MM`
  sets local start time. Use `cron` or `systemd` on Linux, `launchd` on macOS, and
  `schtasks` on Windows (`py -3`).
- `--watch` accepts `--interval <seconds>`, `--max-cycles <N>`, `--no-initial`, and `--json`.
- Make sure failures stay **loud** — a silently stale dashboard is worse than an obviously
  broken one, because people keep trusting it.
