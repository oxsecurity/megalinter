---
name: add-reporter
description: Add a new output reporter to MegaLinter. Use when adding support for a new CI system or output format.
allowed-tools: Read Grep Glob Edit Write
argument-hint: "[reporter-name]"
model: sonnet
metadata:
  internal: true
---

Guide through adding a new reporter named `$ARGUMENTS` to MegaLinter.

Steps:

1. **Create the class** in `megalinter/reporters/<Name>Reporter.py` extending `megalinter.Reporter`
2. **Implement required methods**:
   - `manage_activation()` — check env var like `<NAME>_REPORTER=true` to enable/disable
   - `produce_report()` — generate the report output
   - Optionally: `initialize()`, `add_report_item()`
   - `is_local = True` only when the report stays on the machine: the native git hooks do not use the other reporters
3. **Register the reporter** — check how existing reporters are discovered and loaded in `megalinter/MegaLinter.py`
4. **Reference patterns** from existing reporters:
   - Simple output: `ConsoleReporter.py`, `TapReporter.py`
   - CI integration: `GithubCommentReporter.py`, `GitlabCommentReporter.py`
   - File output: `JsonReporter.py`, `SarifReporter.py`
   - External service: `ApiReporter.py`, `EmailReporter.py`
5. **Update documentation** — add a docs page describing configuration (with a `description` in its front matter), add it to the menu of `mkdocs.yml`, then run `python .automation/generate_llms_txt.py`
6. **Update `CHANGELOG.md`** in the repository root (not docs/) — add one line under **Reporters** in the beta section:
   ```text
   - Add <ReporterName>: <what CI system or output format it supports, one sentence>
   ```
7. **Update the `e2e` skill**: test the reporter with a fake endpoint in `.claude/skills/e2e/ci/e2e/reporters.py`, or its report file in `features.py` (table "Keep the scenarios up to date" of `.claude/skills/e2e/scenarios.md`)
8. **Branch naming**: use `user/add-<reporter-name>-reporter`
