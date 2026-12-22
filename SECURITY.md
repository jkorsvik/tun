# Security policy

## What is in scope

- The toolkit: `setup.py` and the builders and verifiers in `tools/`.
- The gates: `tools/check_tree.py`, `tools/check_no_real_data.py`, `tools/scan_history.py` and the hooks in `tools/hooks`.
- The templates in `templates/` and the skills in `skills/`.

Generated artefacts are plain files with no server behind them. A flaw in how a template builds them is in scope, because every artefact copies that markup. A flaw in a file someone built with it and shared is the author's file, so report the template cause rather than the file.

Two things count as security problems here even if they look like design:

- A build that writes a row into a file whose audience should not see it (rule 1 in `AGENTS.md`).
- Anything that defeats `Content-Disposition: attachment` (rule 2 in `AGENTS.md`).

## How to report

Use GitHub private vulnerability reporting: open this repository's **Security** tab and choose
**Report a vulnerability**.

Please do not open a public issue for a vulnerability. Describe what you saw, the file or command involved, and how to reproduce it. Do not attach real customer or client data.

## What to expect

Reports are read on a best effort basis. This is a small project, so there is no promised response time. You will hear back through the same advisory thread.

## Enterprise security & open-source FAQ

Short answers to the questions security, risk, and open-source reviewers usually ask first.

- **Is Tún a hosted service, SaaS, or external backend?**
  No. This repository contains plain-text AI recipes (`skills/`), HTML templates (`templates/`), and local Python scripts (`tools/`). There is no server, no database, no telemetry, and no connection to internal systems. `tun.community` is a static information page.
- **Do generated HTML files call the internet or external CDNs?**
  No. Outputs are self-contained and run offline from `file://`. `tools/verify_dashboard.py` and `tools/verify_standalone_core.py` fail any artefact that references an external `http(s)` resource.
- **How are access control and browser security handled?**
  The folder is the security boundary ([`AGENTS.md`](AGENTS.md) rule 1, [`docs/adr/0001-folder-is-the-security-boundary.md`](docs/adr/0001-folder-is-the-security-boundary.md)): audiences with different permissions get separate pre-split files in separate folders. Tún never bypasses SharePoint's `Content-Disposition: attachment` XSS control (rule 2, [`docs/adr/0002-download-is-the-delivery-mechanism.md`](docs/adr/0002-download-is-the-delivery-mechanism.md)).
- **What third-party dependencies are required to build?**
  None for Tier 1 builds ([`docs/adr/0003-stdlib-only-python-builders.md`](docs/adr/0003-stdlib-only-python-builders.md)): Python 3.9+ standard library only. Playwright is isolated to the optional `verify` extra used to render-check outputs locally.
- **What does the licence (`AGPL-3.0-or-later` + `COPYING.ARTEFACT-EXCEPTION`) mean in practice?**
  Documents generated with Tún are unencumbered under the [Tún Artefact Exception](COPYING.ARTEFACT-EXCEPTION) (keep the hidden Origin Notice; visible branding is removable). Running Tún unmodified locally triggers nothing in AGPL §13; §13 applies only when conveying or serving a *modified* version of the toolkit over a network. Organisations with blanket AGPL policies should review [`docs/17-licensing.md`](docs/17-licensing.md) with their open-source governance team before internal adoption.

