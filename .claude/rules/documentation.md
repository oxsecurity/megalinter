---
description: Documentation conventions for Zensical
globs: ["docs/**/*.md", "*.md", "mkdocs.yml", "docs/llms.txt", ".automation/generate_llms_txt.py"]
---

# Documentation Rules

## Zensical Compliance
All markdown files must be Zensical-compliant:
- Always leave a blank line after a heading (`##`, `###`, etc.)
- Always leave a blank line before a bulleted list or numbered list
- Always leave a blank line after a bulleted list or numbered list

## llms.txt, always up to date

`docs/llms.txt` is the map of the documentation for LLMs. `.automation/generate_llms_txt.py` generates it from the menu of `mkdocs.yml` and the `description` of each page: never edit it by hand.

- **Page added, renamed, moved or removed, or `title`/`description` changed**: update the menu of `mkdocs.yml`, run `python .automation/generate_llms_txt.py`, and commit `docs/llms.txt` in the same pull request. `make megalinter-build` runs it too, and the `Check documentation generation` job fails when the file is not up to date
- **Its links are always the beta Markdown pages of the site**, the most up to date, never `latest` nor GitHub: `.automation/publish_docs_markdown.py` adds the `.md` pages next to the HTML ones after each `mike deploy`, and the beta deployment also publishes `llms.txt` at the root of the site. Write the links between pages as relative `.md` paths, so that agents can follow them
- **New page**: always give it a `description` in its front matter, as it is the text that LLMs read to choose a page
- **Change of what MegaLinter is or how it is recommended** (license, native mode, Docker, installation command): update `INTRODUCTION` in the script

## Auto-Generated Documentation
Documentation pages under `docs/descriptors/` are generated from YAML descriptors. To update them, modify the descriptor's metadata fields (`linter_text`, `linter_url`, `linter_rules_url`, `ide` section, `examples`). Documentation regeneration is handled automatically by auto-update workflows — **never run `make megalinter-build-with-doc` in PRs** as it causes merge conflicts.

## CHANGELOG
Update `CHANGELOG.md` in the repository root (not `docs/`) when making user-facing changes.
