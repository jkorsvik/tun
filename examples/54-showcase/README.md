# 54. Tún Explorer: every possibility, one consolidated view

A self-contained Explorer for the whole toolkit. Six guided paths connect a reader's goal to a
large live stage, the example's own build recipe, a full-screen view, a byte-exact HTML download
and a shareable example link. The full visual card collection remains below for browsing.

The page contains the examples and their screenshots. It opens on the first example by
default. Link directly to an example and a language with [a 3D workflow in the English
gallery](https://jkorsvik.github.io/tun/?example=55#en) or [a project room in the Norwegian
gallery](https://jkorsvik.github.io/tun/?example=59#nb). The gallery controls change language.
Each example retains the language in which it was built.

Open **How do I use Tún with the tools I have?** for browser, chat, Python, coding assistant
and backend options. [Suggest an idea or contribute a file](../../CONTRIBUTING.md).

The preview uses `about:srcdoc` as its base so links to sections stay in the example.
Downloads retain the original bytes, including any files folded into the example during assembly.

## Build it

```bash
python3 tools/build_showcase.py \
  --examples examples \
  --title "Tún Explorer" \
  --source "the built examples in this repository" \
  --requested-by "Prosjekteier" \
  --out examples/54-showcase/oversikt.html
```

Requires Playwright, and fails without it rather than shipping a page of empty frames:

```bash
uv sync --extra verify && uv run playwright install chromium
```

`--base-url` defaults to `https://jkorsvik.github.io/tun/`, the published Pages root. Pass
the site's own root when the gallery is published somewhere else; every card's static link
is built from it.

## What is on the page

- Six guided paths: all possibilities, data, stories, processes, scale and browser capability.
- A persistent live stage with previous/next navigation, full-screen view and build recipe.
- Byte-exact HTML downloads from the embedded artefact bytes, plus deep links by path and example.
- Every example as a searchable visual card, with builders, skills, test suites and docs read from
  the tree at build time.
- Every card also links to its example's published static URL, so it can be shared and opened
  with JavaScript off. The button and gzip payload remain the progressive enhancement.

It is a document, not a dashboard, so it is verified as one: `verify_standalone_core.py`,
`verify_viewports.py` at the 14 px floor, `verify_a11y.py`, and `tests/test_explorer.py` for the
stage, paths, deep links and downloads. `verify_dashboard.py` refuses it on purpose, because it
looks for KPI cards and chart marks that this Explorer has no reason to have.

## Verify

```bash
python3 tools/verify_standalone_core.py examples/54-showcase/oversikt.html
python3 tools/verify_viewports.py examples/54-showcase/oversikt.html
python3 tools/verify_a11y.py examples/54-showcase/oversikt.html
python3 tools/verify_a11y.py examples/54-showcase/oversikt.html --dark
```
