---
name: review-descriptor
description: Audit a linter descriptor YAML for completeness, correctness, and best practices. Checks all properties against the full schema.
allowed-tools: Read Grep Glob Bash WebSearch WebFetch
argument-hint: "[descriptor-file-or-linter-name]"
model: sonnet
metadata:
  internal: true
---

Review the descriptor for `$ARGUMENTS`. If a linter name is given, find its descriptor in `megalinter/descriptors/`.

If a linter entry declares `extends: <name>`, audit the **resolved** definition: read `megalinter/descriptors/shared/<name>.megalinter-linter.yml` and apply the entry's overrides on top (shallow merge). Report gaps against the shared file when the property is common to all descriptors, against the entry when it is descriptor-specific.

For each linter entry, audit against the **full property list** below. Report a checklist with status for each category.

## 1. Identity (required)
- [ ] `linter_name` — present, lowercase, matches CLI executable
- [ ] `linter_url` — valid URL to tool docs/website
- [ ] `examples` — at least 2: one plain, one with config file

## 2. Documentation Quality
- [ ] `linter_text` — rich description with features, what it checks, use cases
- [ ] `linter_repo` — GitHub/source repository URL
- [ ] `linter_rules_url` — URL listing all rules/checks
- [ ] `linter_rules_configuration_url` — how to configure
- [ ] `linter_rules_inline_disable_url` — how to suppress inline
- [ ] `linter_rules_ignore_config_url` — how to use ignore files
- [ ] `linter_spdx_license` — valid SPDX ID (e.g., MIT, Apache-2.0)
- [ ] `linter_speed` — rated 1-5 (check if realistic)
- [ ] `linter_image_url` or `linter_icon_png_url` or `linter_banner_image_url` — at least one image

## 3. CLI Configuration
- [ ] `cli_lint_mode` — default mode: `file`, `list_of_files`, or `project`
- [ ] `supported_cli_lint_modes` — all modes the linter supports (must include `cli_lint_mode`); each listed mode gets its own success/failure test, so don't declare a mode the tool can't actually run in
- [ ] `config_file_name` — set if linter uses a config file
- [ ] `cli_config_arg_name` — set if config file is used
- [ ] `cli_arguments_file_prefix` — set if the tool can read its arguments from a file, one per line (check its documentation or source)
- [ ] `cli_lint_fix_arg_name` — set if linter supports auto-fix
- [ ] `cli_lint_fix_remove_args` — set if fix mode requires removing args (e.g., `--check`)
- [ ] `ignore_file_name` + `cli_lint_ignore_arg_name` — set if linter has ignore files
- [ ] Excluded directories forwarding — if `project` is a supported lint mode, exactly ONE mechanism must be declared: `cli_lint_mode_project_exclude_arg_name` (+ `_arg_value` template, `_separator` when a repeated flag overrides, `_seed_values` when the flag replaces built-in defaults, `_config_key` when it replaces a config-file list), OR the `_ignore_file_*` properties, OR `_workspace_file_name`, OR a `manage_excluded_directories_config()` class override. **Search the internet** to confirm flag semantics (path/glob/regex, anchoring, repeatability, config/defaults replacement) — see `.claude/rules/descriptors.md` for the trap list
- [ ] If the linter class overrides `build_lint_command` without calling `super()`, verify it applies `build_project_exclude_arguments()` itself in project mode
- [ ] Poison fixture present in `.automation/test/<test_folder>/good/.wireit/` when forwarding is declared (and the folder is not shared with a non-forwarding project linter)
- [ ] `cli_version_arg_name` — set if not `--version`
- [ ] `cli_help_arg_name` — set if not `--help`

## 4. Error Parsing
- [ ] `cli_lint_errors_count` — mandatory unless `disabled: true` (`regex_count`, `regex_number`, `regex_sum`, `total_lines`, `sarif`, `sarif_conversion` or `single_error`), see `.claude/rules/descriptors.md` → "Counting Errors"
- [ ] `cli_lint_errors_regex` — set for the `regex_*` methods and matches actual linter output format
- [ ] `cli_lint_errors_levels` — set when the linter also fails because of its warnings or notes, so that the number is the same with SARIF

## 5. SARIF Support
- [ ] `can_output_sarif: true` (mandatory unless `disabled: true`): `cli_sarif_args` with `{{SARIF_OUTPUT_FILE}}` when the linter outputs SARIF, otherwise `sarif_text_regex` / `sarif_unified_diff` / `sarif_whole_output`
- [ ] If not: confirmed that tool doesn't support SARIF output (**search the internet** to verify)

## 6. Install & Platforms
- [ ] `install` section with proper renovate-compatible `# renovate: datasource=...` comments
- [ ] Version explicitly pinned (no `@latest` in production)
- [ ] `supported_platforms` lists linux/amd64 (and linux/arm64 if applicable)
- [ ] `install_override` for ARM if install differs by platform

## 6b. Native Install (`native_install`, see `.claude/rules/native-install.md`)
- [ ] `native_install` present (the build fails without it), in the shared file for `extends` linters
- [ ] Each of the 5 platforms (linux/amd64, linux/arm64, darwin/amd64, darwin/arm64, windows/amd64) is in `platforms` or in `unsupported` with a user-facing reason ending with "Use Docker."
- [ ] `version` reuses the Docker pin (`"${ARG_NAME}"` / `"${FROM_TAG:image}"`); a literal only when Docker has no pin, with a `# renovate:` comment
- [ ] Binary assets: official release URLs (checked with `curl -sIL`), the strongest available `provenance` (attestation > cosign > GPG > checksums file > `unverified` with a justification)
- [ ] No `curl | sh`, install scripts, `sudo`; `allow_install_scripts` / `allow_source_build` only with a reason
- [ ] `runtime_provided` tools have a `suggest` command per OS, and `version` when Docker pins the tool itself (host version warning)
- [ ] Container-only paths in the descriptor (`/node-deps`, `/opt/...`) are replaced in native mode through `linter_overrides`
- [ ] The lock `megalinter/descriptors/native-locks/<LINTER_KEY>.json` exists (generated by the `Native locks` workflow, never by hand)

## 7. IDE Integration
- [ ] `ide.vscode` — VS Code extension listed (if one exists; **search** if unsure)
- [ ] `ide.idea` — JetBrains/IntelliJ extension listed (if available)
- [ ] Other IDEs checked: `eclipse`, `sublime`, `emacs`, `atom`, `visual_studio`

## 8. Test Fixtures
- [ ] `.automation/test/<test_folder>/` exists
- [ ] Contains at least one good (clean) file
- [ ] Contains at least one bad (has errors) file
- [ ] Bad file errors match `cli_lint_errors_regex` pattern

## 9. Behavior Flags
- [ ] `is_formatter` — set to `true` if it's a formatter
- [ ] `activation_rules` — set if depends on env vars (e.g., style choice)
- [ ] `active_only_if_file_found` — set if should only run when config exists
- [ ] `deprecated`/`disabled` — correct if applicable

## 10. Flavor Assignment
- [ ] `descriptor_flavors` is appropriate for the language
- [ ] Cross-check against existing flavors in `flavors/`
- [ ] `descriptor_flavors_exclude` set if needed

## Summary

After the checklist, provide:
- **Missing properties** that should be added (with suggested values when possible)
- **Incorrect values** that should be fixed
- **Internet search** results for any missing documentation URLs, IDE extensions, or SARIF support
