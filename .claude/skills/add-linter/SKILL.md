---
name: add-linter
description: Guided workflow for adding a new linter to MegaLinter. Use when a contributor needs to add support for a new linting tool.
allowed-tools: Read Grep Glob Bash Edit Write WebSearch WebFetch
argument-hint: "[linter-name]"
model: sonnet
metadata:
  internal: true
---

Guide me through adding the linter `$ARGUMENTS` to MegaLinter. If no linter name was provided, ask me for:
1. The linter tool name (CLI executable)
2. The language/format it lints
3. Whether it belongs to an existing descriptor or needs a new one

## Step 1 — Research the Linter

**Search the internet** to gather all available information about the linter:
- Official website URL and GitHub repository URL
- Rules/checks listing URL
- Configuration file format and default filename
- CLI flags: lint command, fix flag, version flag, help flag, config arg
- SARIF output support (can it output SARIF?)
- Available IDE extensions (VS Code, JetBrains, Sublime, Emacs, Eclipse, Atom, Visual Studio)
- SPDX license identifier (MIT, Apache-2.0, GPL-2.0, etc.)
- Whether it's a formatter (`is_formatter: true`) or a linter
- Current latest stable version for pinning
- What package manager installs it (pip, npm, apk, gem, cargo, or raw Dockerfile)
- Supported platforms (linux/amd64, linux/arm64)
- Ignore file support (e.g., `.eslintignore`)

## Step 2 — Create/Update the Descriptor

Check if a descriptor exists in `megalinter/descriptors/` for this language. If not, create a new `<lang>.megalinter-descriptor.yml`.

If the linter covers **several descriptors** (like eslint, prettier or biome), define it once in `megalinter/descriptors/shared/<linter_name>.megalinter-linter.yml` (a complete standalone linter definition) and add a thin `extends: <linter_name>` entry in each descriptor with only the per-descriptor overrides (`test_folder`, `examples`, `file_extensions`…) — see `.claude/rules/descriptors.md` → "Shared Linter Definitions".

Add the linter entry with **as many properties as possible**. Even though the JSON schema only requires `linter_name`, `linter_url`, and `examples`, aim for maximum completeness. Fill in ALL of these when applicable:

**Identity (required):**
- `linter_name` — CLI executable name, lowercase
- `linter_url` — tool website
- `examples` — CLI usage (with and without config file)

**Documentation (strongly recommended):**
- `linter_text` — rich markdown description: features, what it checks, when to use it
- `linter_repo` — GitHub repository URL
- `linter_rules_url` — URL listing all rules
- `linter_rules_configuration_url` — how to configure
- `linter_rules_inline_disable_url` — how to suppress rules inline
- `linter_rules_ignore_config_url` — how to ignore files
- `linter_spdx_license` — SPDX license ID
- `linter_speed` — 1 (very slow) to 5 (very fast)
- `linter_image_url`, `linter_icon_png_url`, `linter_banner_image_url` — logos/banners

**CLI configuration (always fill):**
- `cli_lint_mode` — default mode: `file`, `list_of_files`, or `project`
- `supported_cli_lint_modes` — every mode the linter can run in (subset of `file` / `list_of_files` / `project`; defaults to `["file"]`, must include `cli_lint_mode`). Success/failure tests run once per declared mode, so only list modes the tool actually supports
- `cli_executable` — if different from `linter_name`
- `config_file_name` — default config file (e.g., `.pylintrc`)
- `cli_config_arg_name` — config argument (e.g., `--config`)
- `cli_lint_extra_args` — default extra arguments
- `cli_lint_fix_arg_name` — fix argument (e.g., `--fix`)
- `cli_lint_fix_remove_args` — args to remove in fix mode
- `cli_version_arg_name` — if not `--version`
- `cli_help_arg_name` — if not `--help`
- `ignore_file_name`, `cli_lint_ignore_arg_name` — ignore file support
- **Excluded directories forwarding** — when `project` is a supported lint mode, MegaLinter must forward `EXCLUDED_DIRECTORIES` to the tool or it will scan `node_modules`/build caches raw. Pick exactly ONE mechanism (see `.claude/rules/descriptors.md` → "Project Lint Mode: Forwarding Excluded Directories" for full semantics and known traps):
  - native CLI flag → `cli_lint_mode_project_exclude_arg_name` (+ `_arg_value` `{{DIR}}`/`{{WORKSPACE}}` template, `_separator` if a repeated flag overrides, `_seed_values` if the flag replaces the tool's built-in defaults, `_config_key` if it replaces a list in the tool's config file)
  - flag taking an ignore file → `cli_lint_mode_project_exclude_ignore_file_arg_name` (+ `_seed_files`, `_pass_existing`)
  - generated/merged config needed → `manage_excluded_directories_config()` override in the linter class
  - tool that can only read an ignore file it discovers itself inside the repository → **no forwarding**: MegaLinter never writes in the analyzed sources, document the limitation in `linter_text`

  **Research the official docs first**: exact flag, value syntax (path/glob/regex, anchoring), repeatability, and whether it replaces config/built-in defaults — a wrong choice silently drops exclusions or clobbers user configuration.
- **Poison fixture** — after declaring forwarding, add a deliberately failing file in `.automation/test/<test_folder>/good/.wireit/` so `test_success_project_lint_mode` guards the forwarding against regressions (only if all project-capable linters sharing the folder have forwarding)

**Error parsing (mandatory for an active linter, `make megalinter-build` fails otherwise):**
- `cli_lint_errors_count` — `regex_count`, `regex_number`, `regex_sum`, `total_lines`, `sarif`, `sarif_conversion` or `single_error`: choose it from a real output with several findings (see `.claude/rules/descriptors.md` → "Counting Errors")
- `cli_lint_errors_regex` — regex matching error lines in output (`regex_*` methods)
- `cli_lint_errors_levels` — `error`, `warning` and `note` when the linter also fails because of its warnings or notes, so that the number is the same with SARIF
- Add an extract of the output to `FAILED_OUTPUTS` in `megalinter/tests/test_megalinter/errors_count_test.py`

**SARIF support (if available):**
- `can_output_sarif: true`
- `cli_sarif_args` — with `{{SARIF_OUTPUT_FILE}}` placeholder
- SARIF is **mandatory** for an active linter (`make megalinter-build` fails otherwise; only `disabled: true` is exempt)
- No SARIF output: `sarif_text_regex` (+ `sarif_text_levels`, `sarif_text_rule_id`, `sarif_text_default_message`) converts the text output with no Python code, `sarif_unified_diff: true` converts the unified diff printed by a formatter, and `sarif_whole_output: true` keeps a result when a failed run gives none

**Behavior flags:**
- `is_formatter: true` — if it's a formatter
- `activation_rules` — if it depends on env vars (e.g., style preference)
- `active_only_if_file_found` — only activate if certain config files exist

**Install (required):**
- Use renovate-compatible version pinning:
  ```yaml
  install:
    dockerfile:
      - |-
        # renovate: datasource=pypi depName=tool-name
        ARG PIP_TOOL_VERSION=1.2.3
    pip:
      - tool-name==${PIP_TOOL_VERSION}
  ```
- Set `supported_platforms` with `install_override` for ARM if needed
- Add `native_install` (required, the build fails without it): how the linter is installed without Docker on linux/amd64, linux/arm64, darwin/amd64, darwin/arm64 and windows/amd64. Follow `.claude/rules/native-install.md`: reuse the Docker version pin (`version: "${PIP_TOOL_VERSION}"`), prefer the official release asset with the strongest provenance upstream offers (GitHub attestation, cosign, GPG, checksums file), mark a platform `unsupported` with the real reason rather than guessing, and verify with `python -m megalinter.native.spec <LINTER_KEY>`. The locks are generated by the `Native locks` workflow.
- Declare every configuration file name the tool discovers (`config_file_name`, `config_file_names`): the native git hooks watch them, and ask to approve the repository again when one changes. Add `can_run_repository_code: false` only when none of them can make the tool run code, see `.claude/rules/descriptors.md`

**IDE section (always fill):**
- `ide.vscode`, `ide.idea`, `ide.eclipse`, `ide.sublime`, `ide.emacs`, `ide.atom`, `ide.visual_studio`
- Each: `[{name: "Extension Name", url: "marketplace-url"}]`

**Testing:**
- `test_folder` — if different from lowercase descriptor_id
- `test_variables` — env vars for tests

Look at existing well-populated descriptors like `megalinter/descriptors/python.megalinter-descriptor.yml` for reference.

## Step 3 — Test Fixtures

Create two test files in `.automation/test/<test_folder>/`:
- A "good" file that passes linting cleanly
- A "bad" file that triggers at least one lint error matching `cli_lint_errors_regex`

## Step 4 — Custom Class (only if needed)

Create a minimal class in `megalinter/linters/` extending `megalinter.Linter`. Only override what the YAML descriptor can't express. Declare module-level helper `def` functions after the class, never before it. If the linter can not output SARIF, convert its output in Python (`convert_output_to_sarif()` with `megalinter/sarif_builder.py`), so SARIF also works in native mode.

Never name the linter in the core code, the `.automation/` scripts, the workflows or the runner: when they must behave differently for it, add a descriptor property (see "No Hardcoded Linter Information" in `.claude/rules/descriptors.md`).

## Step 5 — Build

Run `make megalinter-build` to auto-generate Dockerfiles, test classes, schemas.

**Do NOT run `make megalinter-build-with-doc`** — documentation is handled by auto-update workflows and generating it in PRs causes merge conflicts.

## Step 6 — Validate in CI

CI runs the linter tests: push with `TEST_KEYWORDS=<linter>_test` in the commit message body. **Docker and native mode only on explicit user request**: see `CLAUDE.md` → **Testing**. The user can call `/test native <linter>` for a quick local check before the push. When the user asked for Docker:

```bash
LINTER="<descriptor_id_lowercase>_<linter_name>"
docker buildx build --platform linux/amd64 --file linters/$LINTER/Dockerfile --tag $LINTER .
docker run --rm --env TEST_CASE_RUN=true --env OUTPUT_DETAIL=detailed \
  --env TEST_KEYWORDS="${LINTER}_test" --env MEGALINTER_VOLUME_ROOT="." \
  --volume "$(pwd):/tmp/lint" $LINTER
```

## Step 7 — Finalize

- Add one line under **New linters** in `CHANGELOG.md` (repo root, beta section):
  ```text
  - Add [linter-name](linter_url) linter for <language> — <what it detects, one sentence>
  ```
- `e2e` skill: the new linter is found in the descriptors, there is nothing to declare. Update it only when the `standard` level must test the image of this linter (table "Keep the scenarios up to date" of `.claude/skills/e2e/scenarios.md`)
- Branch naming: `user/add-<linter-name>`
- Use `quick build` + `TEST_KEYWORDS=<linter>_test` in commit message body during dev
- Last commit before PR merge must be a full build (~45 min)
