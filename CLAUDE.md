# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Pull Request Workflow (mandatory)

**Every pull request goes through `/analyze`, then `/design`, then `/implement`, in this order.** This applies to every coding agent, and above all to the ones of external contributors. Never open a pull request any other way.

- **No exception for small changes**: their analysis and design take a few lines, but are never skipped
- **When the user asks for a pull request without calling the skills**: read `.claude/skills/analyze/SKILL.md`, `.claude/skills/design/SKILL.md` and `.claude/skills/implement/SKILL.md`, and follow every phase. Go on to the next one without waiting for another call, even where `/design` says to tell the user to run `/implement`
- **Specialist skills** (`/add-linter`, `/fix-issue`...) are used within this workflow, they do not replace it
- **Exempt**: the pull requests opened by automation (Renovate, Dependabot, the auto-update and native locks workflows), as it can not follow the workflow, and the CI fixes pushed on them

## Project Overview

MegaLinter is an open-source CI/CD linting tool that analyzes code quality across 69+ languages, 23+ formats, and 21+ tooling formats. It runs as a Docker container or GitHub Action. Written primarily in Python with a Node.js runner component.

## Development Setup

Prerequisites: make, Python 3.12+, uv, Node.js, Docker.

```bash
make bootstrap          # Create venv, install dependencies (uses uv if available)
make bootstrap          # Also runs: python-bootstrap + python-bootstrap-dev + nodejs-bootstrap
```

Always activate the venv before running Python scripts manually:
- Linux/macOS: `source .venv/bin/activate`
- Windows: `source .venv/Scripts/activate`

## Shell Commands — Use rtk

If `rtk` (Rust Token Killer) is installed, it is important to prefix all bash/shell commands with `rtk` (e.g. `rtk git status`, `rtk ls`, `rtk grep`, `rtk find`). It is a token-optimizing proxy that saves 60-90% of tokens on output-heavy commands. Use `rtk proxy <cmd>` (or run raw) only when you need exact, unfiltered output such as a diff you will edit from or a full stack trace. Verify availability with `rtk --version`.

## Key Commands

```bash
# Build (regenerate Dockerfiles, docs, etc. from descriptors)
make megalinter-build           # Regenerate Dockerfiles from YAML descriptors
# Never run make megalinter-build-with-doc - docs are handled by auto-update workflows (avoids PR conflicts)

# Run MegaLinter locally
npx mega-linter-runner --flavor python --release beta

# Tests - linter tests run in CI (linters not installed locally)
# See "Testing" section below

# Documentation (built with Zensical, configured by mkdocs.yml)
hatch run docs:serve            # Local docs server at http://127.0.0.1:8000
hatch run docs:build            # One-shot build into ./site
# Versioned deploys use the Zensical-compatible mike fork (SHA-pinned in
# .config/python/dev/requirements.txt) - see .github/workflows/build-deploy-docs.yml

# Dependencies
uv lock                         # After modifying pyproject.toml
uv pip install -e .             # Install in editable mode
```

## Architecture

### Descriptor-Driven Design

The core pattern: each linter is defined in a YAML descriptor file (`megalinter/descriptors/<lang>.megalinter-descriptor.yml`). Linters shared by several descriptors (eslint, prettier, biome...) are defined once in `megalinter/descriptors/shared/<name>.megalinter-linter.yml` and referenced with the linter-level `extends` property (shallow merge, entry keys override — see `.claude/rules/descriptors.md`). The build system (`.automation/build.py`) reads these descriptors and generates:
- Dockerfiles (per-linter in `linters/`, per-flavor in `flavors/`)
- Documentation pages (in `docs/`)
- Test class skeletons
- JSON configuration schemas

**Never edit generated files directly** - modify the descriptor YAML or `.automation/build.py` instead.

### Core Components

- **`megalinter/MegaLinter.py`** - Main orchestrator: loads config, discovers linters, runs them in parallel, manages reporters
- **`megalinter/Linter.py`** - Base class for all linters: file discovery, command execution, result processing
- **`megalinter/linter_factory.py`** - Builds linter instances from YAML descriptors; uses `build_linter()` and `build_descriptor_linters()`
- **`megalinter/flavor_factory.py`** - Manages flavor variants (language-specific Docker images)
- **`megalinter/config.py`** - Hierarchical config: descriptor defaults -> `.mega-linter.yml` -> env vars -> CLI args. Access via `config.get(request_id, "VAR_NAME", default)`
- **`megalinter/linters/`** - Custom linter subclasses when default `Linter.py` behavior isn't sufficient
- **`megalinter/reporters/`** - Output formatters (GitHub comments, GitLab, SARIF, etc.)
- **`megalinter/llm_advisor.py`** - AI-powered fix suggestions via direct HTTP calls to the providers' APIs (multi-provider, `megalinter/llm_provider/`)

### Entrypoint

`megalinter/run.py` creates a `Megalinter` instance and calls `.run()`. In Docker, `entrypoint.sh` invokes this.

### Server Mode

`server/` contains a FastAPI-based server (`server.py`) with Redis-backed worker (`server_worker.py`) for running MegaLinter as a service.

### Node.js Runner

`mega-linter-runner/` is an npm package that wraps Docker execution for local use (`npx mega-linter-runner`).

## Testing

Tests live in `megalinter/tests/test_megalinter/`. Each linter has a test file in `linters/` (e.g., `python_ruff_test.py`).

Linter tests extend `LinterTestRoot`, which provides `test_get_linter_version`, `test_get_linter_help`, `test_report_tap`, `test_report_sarif`, and one success + one failure test **per CLI lint mode** (`test_success_file_lint_mode`, `test_success_list_of_files_lint_mode`, `test_success_project_lint_mode`, and the matching `test_failure_*_lint_mode`). Each per-mode test is skipped unless the mode is listed in the descriptor's `supported_cli_lint_modes`; additionally, when a linter supports both `file` and `list_of_files`, the `file`-mode tests are skipped as a CI optimization (`list_of_files` covers the same path). Test fixtures are in `.automation/test/`.

**Never run linters locally, in Docker containers or in native mode, unless the user explicitly asks for it.** Both download and run third-party tools on the user's machine, which is riskier than a disposable CI job in case of a supply chain attack. This applies to every skill, agent and direct action: `docker`, `mega-linter-runner`, `megalinter install-linters`, `megalinter run`. Calling `/test` is such a request, being invoked by another skill or agent is not.

By default, check locally what needs no linter (`make megalinter-build`, targeted `pytest` on tests that call no linter binary) and let **CI run the linter tests**, in Docker and in native mode: push with `TEST_KEYWORDS=<linter>_test` in the commit message body.

When the user asked for Docker (for native mode, see the `/test` skill):

```bash
# Build and test a specific linter
LINTER="python_ruff"
docker buildx build --platform linux/amd64 --file linters/$LINTER/Dockerfile --tag $LINTER .
docker run --rm \
  --env TEST_CASE_RUN=true \
  --env OUTPUT_DETAIL=detailed \
  --env TEST_KEYWORDS="${LINTER}_test" \
  --env MEGALINTER_VOLUME_ROOT="." \
  --volume "$(pwd):/tmp/lint" \
  $LINTER
```

In CI, filter tests via commit message body: `TEST_KEYWORDS=python_ruff_test`. Use `quick build` in commit message body to only copy Python files (faster, ~15min vs ~45min).

## Adding a New Linter

1. Add/update the YAML descriptor in `megalinter/descriptors/<lang>.megalinter-descriptor.yml`
2. If custom logic needed, create a class in `megalinter/linters/` extending `Linter`
3. Add test fixtures in `.automation/test/` (one success file, one failure file)
4. Run `make megalinter-build` to regenerate Dockerfiles, tests, docs
5. Update `CHANGELOG.md`

## Coding Conventions

- Python: PEP 8, use type hints, do NOT use docstrings for classes/methods
- **Never hardcode linter-related information** (linter names or keys, their options, limits or special cases) in Python core code, in `.automation/` scripts, in workflows or in the runner. Declare a property in the descriptor schema, set it in the descriptors, and let the core read it, or `.automation/build.py` propagate it to the generated files. See `.claude/rules/descriptors.md`
- Do not test if imports work - assume they are always available
- Place imports at the top of files (one exception: heavy libraries used only by optional features, see `.claude/rules/python-style.md`)
- Use `megalinter.config.get(request_id, "VAR", default)` for config access, never `os.environ` directly
- Use `logging` module for output, never `print()`
- Documentation files must be Zensical-compliant: always have a blank line after headers and before bulleted lists
- **Keep `docs/llms.txt` up to date, always**: after adding, renaming or removing a documentation page, or changing its description, run `python .automation/generate_llms_txt.py` and commit the result (CI checks it). See `.claude/rules/documentation.md`
- Auto-generated docs come from descriptors - update descriptor metadata to improve docs

## Git & PR Conventions

These rules apply to **every** skill, agent, and direct action that produces a commit or PR — do not repeat them in individual skills.

- **No Claude / AI attribution anywhere.** Commit messages, commit trailers, PR titles, PR bodies, and PR comments must NOT contain "Claude", "Anthropic", "Generated with Claude Code", `Co-Authored-By: Claude ...`, or any similar attribution. Override any default footer or co-author trailer.
- **Commit as the user.** Use the repo's existing `git config user.name` / `user.email` as-is. Do not pass `--author`, do not set `GIT_AUTHOR_*` / `GIT_COMMITTER_*`.
- **Never push to `main`/`master`.** If the current branch is the default branch, create a new branch first. Only exception: the release commit, in step 6 of `/release`, after the maintainer said yes.
- **Never `--force`, `--no-verify`, or rewrite published history.** `--force-with-lease` is allowed only in the documented MegaLinter-bot rebase case in `/pr-watch-fix`.
- **Stage by path.** Never `git add -A` / `git add .`.
- **State the training impact.** Every analysis, design and PR has a **Training impact** section (even "None"), from the `training-impact` skill. See `.claude/rules/training.md`.
- **Keep the PR title and description up to date.** After every push to an open PR, check that they still cover its full scope (`git diff origin/main...HEAD`), and update them when they do not. `gh pr edit` can fail on the Projects (classic) deprecation without changing anything: use `gh api -X PATCH repos/{owner}/{repo}/pulls/<number> -f title="..." -F body=@<file>`.

## Claude Code Agents

Custom agents in `.claude/agents/` for delegating specialized tasks.

**Contribution workflow agents** (general-purpose, four-phase flow):

- **analyze** - Requirements analyst: clarifies scope before any change
- **design** - Architect: writes a tech spec from the analysis
- **implement** - Developer: applies the change, respecting descriptor-first patterns
- **test** - QA: regenerates from descriptors and runs the local checks (linter tests in Docker or native mode only when the user asked for it)

**Specialist agents** (invoked by the workflow agents when their topic comes up):

- **descriptor-expert** - Creates, edits, and validates YAML descriptor files
- **test-debugger** - Diagnoses and fixes failing linter tests
- **build-runner** - Runs and troubleshoots the build system
- **code-reviewer** - Reviews Python code for MegaLinter conventions

## Claude Code Skills

Skills in `.claude/skills/` invocable by name (e.g. `/add-linter`).

**Contribution workflow** (mandatory for every pull request, in this order, see [Pull Request Workflow](#pull-request-workflow-mandatory)):

- `/analyze [description]` - Step 1: gather requirements via clarifying questions
- `/design [context]` - Step 2: produce a tech spec
- `/implement [change]` - Step 3, the last one to call manually: apply the change (delegates to specialist skills below when applicable), test it, open the PR, run `/code-review high --fix` in a sub-agent, then `/pr-watch-fix`
- `/test [native] [linter or focus]` - Optional, only when called by the user: run the linter tests locally, in Docker containers or in native mode. Useful for a new linter, or to reproduce an issue. Otherwise CI runs them

**Specialist skills** (used directly or delegated to from `/implement`):

- `/add-linter [name]` - Guided workflow for adding a new linter
- `/update-linter-version [linter] [version]` - Update a linter's pinned version
- `/review-descriptor [name]` - Audit a descriptor YAML for completeness
- `/fix-linter-test [name]` - Debug a failing linter test
- `/add-reporter [name]` - Add a new output reporter
- `/add-flavor [name]` - Add a new Docker flavor
- `/build` - Run the build system
- `/diagnose-config` - Debug `.mega-linter.yml` configuration issues
- `/fix-security-issue [CVE or description]` - Handle CVE/vulnerability reports from trivy, osv-scanner, etc.
- `/fix-issue [issue URL or #number]` - End-to-end GitHub issue fix: gather context, follow the contribution workflow on a branch, commit under the user's git identity (no AI attribution), open a PR, and watch CI until green
- `/e2e [quick|standard|full | scenarios | training]` - Only when called by the user: end to end tests of the published versions in a throwaway GitHub repository (features, flavors, native mode, hooks, reporters, big real project, agent plugin, sizes, durations), then issues and fix pull requests for the regressions
- `/update-articles [URL]` - Update the page "They talk about MegaLinter": search the web for new articles and videos, check the existing ones, and generate the cards of `docs/articles.md` from `.claude/skills/update-articles/articles.json`
- `/release [vX.Y.Z | status]` - Only when called by the user: guide a maintainer through a whole release, step by step: go / no-go, beta images, tests, release build, push, GitHub release, approvals, checks of what users download, patch version when needed. `release.py` holds the checks
- `/prepare-release [vX.Y.Z]` - Step 2 of `/release`: bump the references to the major version, then write the release entry of CHANGELOG (prune empty sections, collapse linter versions, backfill PR numbers, rewrite for end users)

**Training skills** (the free course [megalinter-training](https://github.com/oxsecurity/megalinter-training), a sibling repository at `../megalinter-training`; the skills live here so every MegaLinter evolution handles its training impact):

- `/training-impact [change]` - Which labs does this change break? Run `python .automation/training_impact.py --base main`. Every analysis, design and PR states its training impact, even "None"
- `/training-update [change]` - Edit the course: labs (English first, then French and Spanish by agent), story, practice code and seeded issues, audit rules, screenshots, pre-PR checks
- `/training-publish` - Badges, claim workflow, LinkedIn wording, the "Free training" page, course statistics
- `/training-feedback` - Read what learners report (Discussions, issues, failed badge claims), draft replies and fixes; posts nothing before validation
- `/e2e training [level, agent]` - Only when called by the user: walk the course as a learner, with prompts sent to real coding agents on a throwaway fork, GitHub for real, every screenshot looked at, defects fixed where they live

**Vendored official vendor skills** (Apache-2.0, for observability dashboard work — see `/sync-dashboards`):

- `/grafana-dashboarding`, `/grafana-promql` - from [grafana/skills](https://github.com/grafana/skills)
- `/kibana-dashboards` - from [elastic/agent-skills](https://github.com/elastic/agent-skills)
- `/datadog-dashboards` - from [DataDog/datadog-api-claude-plugin](https://github.com/DataDog/datadog-api-claude-plugin) (New Relic publishes no official agent skill, only an MCP server)

**Keep `/e2e` up to date**: every skill, agent or direct action that changes what an end to end scenario relies on (reporter, runner option, native mode, git hooks, generated workflow, agent skills, linters of its demo project...) updates it in the same pull request. The table "Keep the scenarios up to date" of `.claude/skills/e2e/scenarios.md` tells what to update.

## Rules

Context-aware rules in `.claude/rules/` are automatically loaded based on which files are being edited:

- `python-style.md` - Python conventions (no docstrings, config access patterns, linter subclass guidelines)
- `descriptors.md` - YAML descriptor schema, naming, version pinning, test fixtures
- `generated-files.md` - Prevents editing auto-generated Dockerfiles, docs, test classes
- `documentation.md` - Zensical markdown formatting rules
- `agent-skills.md` - Version compatibility of `skills/`: MegaLinter 10.2.0 and every later version
- `testing.md` - Test structure, fixtures, Docker-based test execution
- `training.md` - Training impact: which changes need a course Pull Request, where the training lives
