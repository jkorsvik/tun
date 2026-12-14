# 37 — Publishing plugins and marketplaces

**Reader:** contributor — you are cutting a Tún release or publishing the Tún plugins to RAIWork, Claude, OpenAI ChatGPT/Codex, or Agent Skills marketplaces.

This guide covers how Tún splits end-user and contributor skills, enforces the tier boundary against private brand plugins, builds deterministic release ZIPs with [`tools/package_plugins.py`](../tools/package_plugins.py), and ships each release across every supported marketplace.

## Two plugins, one tier boundary

Tún publishes **two separate plugins** from the same repository so end-users never see toolkit-maintenance workflows in their assistant:

| Plugin | Audience | Skills included | Marketplace manifests |
|---|---|---|---|
| **`tun`** (RAIWork name: `tun-standalone-artefacts`) | End-users building and sharing self-contained HTML artefacts | **11 user skills** (`skills/tun-*`) + stdlib runtime (`tools/`, `templates/`, `VERSION`, licence & docs) | `plugin/manifest.json`, `.claude-plugin/plugin.json`, `.codex-plugin/plugin.json` |
| **`tun-dev`** | Toolkit contributors and reviewers | **6 contributor skills** (`skills/dev/*`: `adding-an-artefact-kind`, `hotshot`, `magnus-review`, `refresh-artefacts`, `template-on-the-seam`, `writing-for-agents`) | `plugin/dev/manifest.json`, `skills/dev/.claude-plugin/plugin.json`, `skills/dev/.codex-plugin/plugin.json` |

### Hard exclusions (tier boundary)

As defined in [21 — Tiers: core, community, third party](21-plugin-architecture.md) and [22 — The plugin contract](22-plugin-contract.md), organisation-specific material lives under `plugins/<id>/` and must never be packaged with core. Core names no plugin by id (invariant 1 of the contract).

`tools/package_plugins.py` scans every `plugins/*/manifest.json` at run time to discover any plugin declaring `"private": true` and enforces two independent gates:

1. **Pre-flight validation** refuses the build (exit `2`) if any version disagrees across `pyproject.toml`, the 6 plugin manifests, the 4 marketplace entries, or the 17 `SKILL.md` `metadata.version` fields; if any JSON manifest has duplicate keys or non-standard constants; if any `SKILL.md` fails strict Agent Skills YAML frontmatter rules (via [`tools/skill_frontmatter.py`](../tools/skill_frontmatter.py)) or is unreadable UTF-8; if any `.md` under `skills/` is `>= 20,000` bytes; if `plugin/cover.png` is missing or not a valid PNG; if any skill list drifts from disk; if any symlink or stray file (`*.verify.png`, `*.xlsx`, `*.zip`, `*.tmp`, `.installed-by-*`) appears inside the packaged source trees; if `--out-dir` targets a regular file or source subtree; or if a marketplace or Claude `skills` path uses `..` or omits `./`.
2. **Staged audit-before-promote (`verify_zip`)** writes all four archives to temporary files in `--out-dir`, re-opens and audits every staged ZIP, and promotes them (plus `SHA256SUMS.txt`) **only** when every audit passes. On any failure, all staged temporary files are deleted so zero tainted ZIPs ever land in `dist/`. The audit rejects `plugins/`, any discovered `private: true` plugin id, `work/`, `.git/`, `__pycache__/`, `dist/`, `tools/hooks/`, maintainer-only repo gates (`check_core_is_generic.py`, `check_no_real_data.py`, `check_all.py`, `release_check.py`, `ai_recipe.py`, `package_plugins.py`, etc.), `*.pyc`, `.DS_Store`, stray verify/spreadsheet files, `.installed-by-*`, path traversal (`..`, leading `/`, `\`, `./`, or Windows drive prefixes), duplicate entries, and cross-tier skill leakage (`skills/dev/` or rogue skills inside a user ZIP; `skills/tun-*`, `tools/`, `templates/`, or hidden plugin dirs inside the dev ZIP).

## Reproducible build (`tools/package_plugins.py`)

`tools/package_plugins.py` is stdlib-only Python 3.9+ and honours `SOURCE_DATE_EPOCH` in UTC (validated against the DOS ZIP year-2107 ceiling), sorted member paths, `ZIP_DEFLATED`, and deterministic Unix permissions (`0755` for runnable `tools/*.py` scripts, `0644` for data/docs/templates). Two builds on Linux, macOS, or Windows with the same `SOURCE_DATE_EPOCH` produce identical SHA-256 checksums.

### 1. Pre-flight check (no files written)

```bash
python3 tools/package_plugins.py --check-only --version 0.2.0
```

Add `--json` for machine-readable CI output.

### 2. Build all four bundles + `SHA256SUMS.txt`

On macOS or Linux:

```bash
TZ=UTC SOURCE_DATE_EPOCH=1792836000 python3 tools/package_plugins.py --out-dir dist
```

On Windows PowerShell:

```powershell
$env:SOURCE_DATE_EPOCH = "1792836000"
py -3 tools/package_plugins.py --out-dir dist
```

`dist/` is gitignored and holds five outputs:

| Output | Target channel | Contents |
|---|---|---|
| `tun-raiwork-<ver>.zip` | RAIWork Marketplace (user) | `manifest.json`, `cover.png`, `VERSION`, 11 `skills/tun-*`, runtime `tools/` + `templates/`, `LICENSE`, `COPYING.ARTEFACT-EXCEPTION`, `README.md`, `START-HERE.md`, `INSTALL.md`, `llms.txt` |
| `tun-dev-raiwork-<ver>.zip` | RAIWork Marketplace (contributor) | `manifest.json` (`"icon": "cover.png"` normalised for ZIP root), `cover.png`, 6 `skills/dev/*` (excluding hidden `.claude-plugin/` and `.codex-plugin/`), `LICENSE`, `README.md` |
| `tun-claude-<ver>.zip` | Claude.ai / Cowork Directory & offline archive | `.claude-plugin/plugin.json`, `VERSION`, 11 `skills/tun-*`, runtime `tools/` + `templates/`, licence & root docs |
| `tun-openai-<ver>.zip` | OpenAI ChatGPT Web Plugin Submission Portal | Generated portable `plugin.json` (`$schema: https://agent-plugins.org/schemas/1.0.0/plugin.schema.json`), `.codex-plugin/plugin.json`, `VERSION`, 11 `skills/tun-*`, runtime `tools/` + `templates/`, licence & root docs |
| `SHA256SUMS.txt` | GitHub Release integrity check | Sorted `sha256  filename` lines for all four ZIPs |

Each user ZIP carries a root `VERSION` file so `tools/tun_feedback.py` reports the packaged version (e.g. `0.2.0`) rather than `"unknown"` when run outside a git checkout.

## Pre-release checklist

Before tagging a release commit on `main`:

1. Bump the version across all 28 tracked sources (`pyproject.toml`, `plugin/manifest.json`, `plugin/dev/manifest.json`, `.claude-plugin/plugin.json`, `skills/dev/.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, `.codex-plugin/plugin.json`, `skills/dev/.codex-plugin/plugin.json`, `.agents/plugins/marketplace.json`, and `metadata.version` in all 17 `SKILL.md` files).
2. Update [CHANGELOG.md](../CHANGELOG.md) with the release date and user-visible changes.
3. Run the packager suite and repository gates:

   ```bash
   python3 tools/package_plugins.py --check-only --version 0.2.0
   python3 tests/test_package_plugins.py
   python3 tests/test_skill_frontmatter.py --mutation-check
   python3 tools/check_all.py
   TUN_REQUIRE_HEADERS=1 python3 tests/test_licence_headers.py
   ```

4. If Claude Code CLI is installed locally, run its strict manifest validator against the repository root before tagging:

   ```bash
   claude plugin validate --strict .
   ```

5. Build the reproducible ZIPs into `dist/` using the pinned `SOURCE_DATE_EPOCH` and verify checksums:

   ```bash
   TZ=UTC SOURCE_DATE_EPOCH=1792836000 python3 tools/package_plugins.py --out-dir dist
   (cd dist && sha256sum -c SHA256SUMS.txt)
   ```

## Publishing by channel

### 1. GitHub Release (canonical source and tags)

Create the repository release tag alongside both plugin-scoped tags (`tun--v0.2.0` and `tun-dev--v0.2.0`) so Claude Code marketplace version resolution can pin either plugin release cleanly:

```bash
git tag -a v0.2.0 -m "Tún v0.2.0"
git tag -a tun--v0.2.0 -m "Tún user plugin v0.2.0"
git tag -a tun-dev--v0.2.0 -m "Tún contributor plugin v0.2.0"
git push origin v0.2.0 tun--v0.2.0 tun-dev--v0.2.0
```

Attach all four ZIPs and `SHA256SUMS.txt` to the GitHub Release:

```bash
gh release create v0.2.0 \
  dist/tun-raiwork-0.2.0.zip \
  dist/tun-dev-raiwork-0.2.0.zip \
  dist/tun-claude-0.2.0.zip \
  dist/tun-openai-0.2.0.zip \
  dist/SHA256SUMS.txt \
  --title "Tún v0.2.0" \
  --notes "See CHANGELOG.md for the full v0.2.0 release notes. Licensed AGPL-3.0-or-later with the Tún Artefact Exception v1.1."
```

### 2. RAIWork Marketplace

1. Upload `dist/tun-raiwork-0.2.0.zip` to update the public **Tún: standalone artefacts** (`tun-standalone-artefacts`) listing.
2. Upload `dist/tun-dev-raiwork-0.2.0.zip` as the companion **Tún Dev: contributor & review skills** (`tun-dev`) listing.
3. Verify the live listing once published (`raicode manage marketplace info plugin/tun` and a clean install check confirming `cover.png`, all 11 user skills, and `version: 0.2.0`).
4. **Only after live confirmation**, update the pinned RAIWork version string in [INSTALL.md](../INSTALL.md) and [docs/ai-recipes/raiwork.md](ai-recipes/raiwork.md) in a follow-up commit so install commands never point at an unpublished version.

### 3. Claude Code and Claude.ai / Cowork Directory

- **Claude Code** reads `.claude-plugin/marketplace.json` directly from GitHub once `main` and tags (`v0.2.0`, `tun--v0.2.0`, `tun-dev--v0.2.0`) are pushed. Validate with `claude plugin validate --strict .` first, then confirm install:

  ```bash
  claude plugin marketplace add jkorsvik/tun
  claude plugin install tun@tun
  # optional, for toolkit contributors:
  claude plugin install tun-dev@tun
  ```

- **Claude.ai / Cowork Directory**: open `https://claude.ai/directory/manage` and submit or update the **Tún** user plugin listing using the public GitHub repository (or upload `dist/tun-claude-0.2.0.zip`). Confirm the description, `homepage` (`https://tun.community`), `repository` (`https://github.com/jkorsvik/tun`), and AGPL-3.0-or-later + [Tún Artefact Exception v1.1](../COPYING.ARTEFACT-EXCEPTION) licence note match `.claude-plugin/plugin.json`.

### 4. OpenAI ChatGPT and Codex

- **Codex / ChatGPT Desktop** reads `.agents/plugins/marketplace.json` directly from the repository (see OpenAI's official [Build Plugins documentation](https://developers.openai.com/plugins/build/plugins)):

  ```bash
  codex plugin marketplace add jkorsvik/tun
  ```

- **OpenAI ChatGPT Web (Plugin Submission Portal)**: upload `dist/tun-openai-0.2.0.zip` as a **skills-only plugin** (no remote endpoints, no MCP servers). The archive carries both the portable Agent Plugins `plugin.json` (`$schema: https://agent-plugins.org/schemas/1.0.0/plugin.schema.json`) and `.codex-plugin/plugin.json`. Before finalising submission, verify `dist/tun-openai-0.2.0.zip` against the live portal validator (confirming whether the portal accepts the dual `plugin.json` + `.codex-plugin/plugin.json` layout cleanly or prefers a single root manifest). OpenAI retired Custom GPTs on **11 December 2026** in favour of Plugins, so `tun-openai-<ver>.zip` is the primary ChatGPT Web distribution channel.

### 5. Agent Skills open directories and zero-clone routes

Once the release commit is on `main`, open Agent Skills directories and direct CLI routes work without a separate upload:

- **Vercel `skills.sh` directory** (Claude Code, Codex, Cursor, GitHub Copilot, OpenCode):

  ```bash
  npx skills add jkorsvik/tun
  ```

- **Zero-clone CLI via `uv`**:

  ```bash
  uvx --from git+https://github.com/jkorsvik/tun tun shapes
  ```

- **Zero-Node offline local install** from a cloned or downloaded toolkit folder (auto-detects installed assistants; see [skills/README.md](../skills/README.md) and [INSTALL.md](../INSTALL.md)):

  ```bash
  python3 setup.py --tool auto
  ```

## Verification suite

[`tests/test_package_plugins.py`](../tests/test_package_plugins.py) covers `--check-only`, full packaging + `SHA256SUMS.txt`, cross-timezone `SOURCE_DATE_EPOCH` determinism, archive content/isolation checks (including `VERSION` and maintainer-gate exclusions), an isolated runtime smoke test extracted from `tun-claude-<ver>.zip` with no repository checkout, and mutation/regression controls proving version drift, missing `cover.png`, audit-before-promote rollback, symlink escapes and dangling symlinks, stray verify/spreadsheet files, hazardous `--out-dir` targets, invalid `SOURCE_DATE_EPOCH` bounds, non-UTF-8 skill files, duplicate JSON keys, strict Claude `skills` paths, synthetic `private: true` plugin leaks, duplicate/traversal ZIP members, and cross-tier skill leakage are all refused.
