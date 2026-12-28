---
description: Version compatibility of the agent skills shipped to the users
globs:
  - "skills/**"
  - "mega-linter-runner/lib/options.js"
  - "megalinter/removed_linters.py"
---

# Agent Skills Rules

## Supported versions

Users install `skills/` from the `main` branch, whatever the MegaLinter version of their repository. The skills must work with **MegaLinter `10.2.0` and every later version**, betas included.

- **Runner option newer than `10.2.0`**: call it with `<runner>` (defined in the skill from what `--help` lists), `npx mega-linter-runner@beta` or an exact version, never with a plain `npx mega-linter-runner`. An option that exists in `10.2.0` with another behavior needs a note, as nothing fails there
- **Report field, variable or console output newer than `10.2.0`**: say what to read when it is absent
- **Prefer detection to version numbers** (`--help`, presence of a field). When a version is needed, write "v11 or later", never "v11 or beta" nor "until v11": the sentence must stay true after the release
- **Links to the documentation site** start with `https://megalinter.io/beta/`, or with an exact version (`https://megalinter.io/10.2.0/`) when the text is about that version: a page or a section added after the last release is a 404 under `/latest/`, and a link without version (`https://megalinter.io/flavors/`) opens only with JavaScript, so never for an agent
- **Fix guides** describe the latest version of each linter. When a new major version of a linter changes its commands or its configuration, keep the previous instructions in a section `## With MegaLinter vN`
- **Removed linters**: keep their guide without the generated markers, with a first line saying since when they are removed. `.automation/build.py` keeps the guides of the linters removed after `AGENT_SKILLS_MIN_VERSION`
- **Exception**: creating plugins needs MegaLinter v11 or the beta

`megalinter/tests/test_megalinter/agent_skills_test.py` checks the runner options, the links to the documentation site and the guides of the removed linters. To raise the oldest supported version, change `AGENT_SKILLS_MIN_VERSION`, the options listed in this test, and this page.
