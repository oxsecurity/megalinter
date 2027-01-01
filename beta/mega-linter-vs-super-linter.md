---
title: Compare MegaLinter and Super-Linter
description: A fair comparison of MegaLinter and Super-Linter (linters, fixes, reports, image sizes, security, license) and how to switch from one to the other
---
<!-- markdownlint-disable MD013 -->

# MegaLinter vs Super-Linter

[Super-Linter](https://github.com/super-linter/super-linter) and MegaLinter are both open-source collections of linters and formatters that run in a container.

MegaLinter started as a hard fork of Super-Linter, rewritten in Python. Both projects have evolved a lot since then, and Super-Linter is actively maintained.

This page compares **Super-Linter v9.0.0** with **MegaLinter v11** (in beta at the time of writing), as of December 2026. If something is wrong or outdated, please [open an issue](https://github.com/oxsecurity/megalinter/issues).

## What both do

- Lint and format many languages with one container image, on the whole repository or on **changed files only**
- Run linters **in parallel**, and give a linter several files at once when it allows it
- **Fix** issues automatically when a linter can do it
- Include or exclude files with regular expressions, and skip generated or git-ignored files
- Use your own linter configuration files, or provide default ones
- Report on GitHub with **pull request comments**, **status checks** and a **job summary**
- Run in CI jobs with a container image, and on your machine

## When to choose Super-Linter

- You want a **smaller all-in-one image** than the main MegaLinter image
- You prefer a **curated list of linters** that limits overlapping checks
- You prefer a **much smaller codebase** to audit: a few thousand lines of Bash
- You want **Prettier** to format CSS, HTML, Markdown, GraphQL and Vue, or fixes from **ansible-lint**, **Clippy** and **editorconfig-checker**
- You want formatting errors to **fail the build** without any setting
- You need a tool that MegaLinter does not embed: **commitlint**, **pre-commit** hooks, **google-java-format**, **Rustfmt**, **scalafmt**, **textlint**, **GoReleaser** check, **renovate-config-validator** or **ASL Validator**
- You want **ESLint plugins for React and accessibility** ready to use in the image
- You need the permissive **MIT license** (MegaLinter is under [AGPL-3.0](https://github.com/oxsecurity/megalinter/blob/main/LICENSE))
- You prefer an **independent project**, not backed by a company (MegaLinter is backed by [OX Security](https://www.ox.security/))

## When to choose MegaLinter

- You want **more linters**: more languages, more infrastructure as code tools, spell checkers and [security scanners](supported-linters.md)
- You want images **tailored to your project** ([flavors](flavors.md), [custom flavors](custom-flavors.md)) or **arm64** support
- You want to lint on your machine **without Docker**: [native mode](install-native.md) (beta) installs the linters you need on demand. Super-Linter needs a container engine
- You use **GitLab, Azure Pipelines or Bitbucket**, and want comments and fixes there
- You need **SARIF** output
- You want to **adopt linting progressively** on an existing project, with error thresholds

## Linters

Both embed the most common tools: ESLint, Prettier, Biome, Ruff, Pylint, Black, golangci-lint, ShellCheck, shfmt, RuboCop, Clippy, Checkstyle, Hadolint, mypy, actionlint, zizmor, TFLint, Trivy, Checkov, jscpd and many others.

| Only in Super-Linter                                                                                                                                                     | Only in MegaLinter (examples)                                                                                                                                                                                                                                                                                                                                    |
|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| commitlint, CoffeeScript (coffeelint), pre-commit, google-java-format, Rustfmt, scalafmt, textlint, GoReleaser check, renovate-config-validator, ASL Validator, Gitleaks | **Languages**: Bicep, Robot Framework, Salesforce, Raku, reStructuredText, Swift, VB.NET<br/>**Tools**: PMD, detekt, Pyright, ty, Bandit, cppcheck, Roslynator, CSharpier<br/>**Security**: Semgrep, Grype, Syft, OSV-Scanner, TruffleHog, Kingfisher, Secretlint, DevSkim, Kubescape<br/>**Documentation**: CSpell, Typos, Vale, proselint, Lychee link checker |

The full list is in [supported linters](supported-linters.md). More linters can be added with [plugins](plugins.md) in MegaLinter, and with pre-commit hooks in Super-Linter.

## Tools MegaLinter no longer ships

MegaLinter [removes tools](removed-linters.md) that are no longer maintained or that carry security risks. Super-Linter v9.0.0 still ships these ones:

| Tool       | Why MegaLinter removed it                                                                                                          | In MegaLinter                                        |
|------------|------------------------------------------------------------------------------------------------------------------------------------|------------------------------------------------------|
| Gitleaks   | Its author now only releases security patches, and moved to [Betterleaks](https://github.com/betterleaks/betterleaks) (v10)        | [Betterleaks](descriptors/repository_betterleaks.md) |
| coffeelint | CoffeeScript tooling is discontinued, and coffeelint can not skip excluded directories (v11). coffeelint itself still has releases | None                                                 |

## Image sizes

More linters means bigger images. Compressed download size of the `linux/amd64` images:

| Image                                               | Size   | Platforms    |
|-----------------------------------------------------|--------|--------------|
| Super-Linter `slim` (no Rust, .NET nor PowerShell)  | 1.4 GB | amd64        |
| Super-Linter `standard`                             | 1.9 GB | amd64        |
| MegaLinter main image (all linters)                 | 3.3 GB | amd64        |
| MegaLinter `cupcake` flavor (most common languages) | 2.3 GB | amd64, arm64 |
| MegaLinter `python` flavor (example)                | 1.4 GB | amd64, arm64 |
| MegaLinter `ci_light` flavor                        | 0.7 GB | amd64, arm64 |

A [flavor](flavors.md) matching your repository is usually the best choice with MegaLinter. You can also build a [custom flavor](custom-flavors.md) with only the linters you use.

We do not publish a run duration benchmark between the two tools, as it depends on your files and on the linters you enable.

## Fixes

Colors: <span class="ml-cmp-yes">yes</span> <span class="ml-cmp-partial">partly, or with limits</span> <span class="ml-cmp-no">no</span> <span class="ml-cmp-na">not found, or not applicable</span>

| Feature                    | Super-Linter                                                                               | MegaLinter                                                                                          |
|----------------------------|--------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------|
| Activation                 | One `FIX_<LANGUAGE>` variable per linter                                                   | One [`APPLY_FIXES`](config-apply-fixes.md) variable, for all or a list of linters                   |
| Commit and push            | <span class="ml-cmp-partial">With your own workflow step (documented in its README)</span> | <span class="ml-cmp-yes">Included in the generated workflows, can also open a pull request</span>   |
| Formatting errors          | Fail the run                                                                               | Warnings by default: set `FORMATTERS_DISABLE_ERRORS: false` to fail the run                         |
| Azure Pipelines, Bitbucket | <span class="ml-cmp-partial">With your own step</span>                                     | <span class="ml-cmp-partial">[Updated sources reporter](reporters/UpdatedSourcesReporter.md)</span> |

## Reports and CI platforms

| Feature               | Super-Linter                                                                                    | MegaLinter                                                                                                                                                                                                                   |
|-----------------------|-------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| CI platforms          | <span class="ml-cmp-partial">GitHub Actions, GitLab documented, any runner of containers</span> | <span class="ml-cmp-yes">[GitHub](install-github.md), [GitLab](install-gitlab.md), [Azure](install-azure.md), [Bitbucket](install-bitbucket.md), [Jenkins](install-jenkins.md) and [others](install-assisted.md)</span>      |
| Pull request comments | <span class="ml-cmp-partial">GitHub</span>                                                      | <span class="ml-cmp-yes">[GitHub](reporters/GitHubCommentReporter.md), [GitLab](reporters/GitlabCommentReporter.md), [Azure](reporters/AzureCommentReporter.md), [Bitbucket](reporters/BitbucketCommentReporter.md)</span>   |
| Report files          | <span class="ml-cmp-partial">Markdown summary, linter outputs and JSON</span>                   | <span class="ml-cmp-yes">[Text](reporters/TextReporter.md), [JSON](reporters/JsonReporter.md), [SARIF](reporters/SarifReporter.md), [TAP](reporters/TapReporter.md), [Markdown](reporters/MarkdownSummaryReporter.md)</span> |
| Other destinations    | <span class="ml-cmp-no">None</span>                                                             | <span class="ml-cmp-yes">[Email](reporters/EmailReporter.md), [API and webhooks](reporters/ApiReporter.md) (with observability dashboards), [Jira](reporters/JiraReporter.md)</span>                                         |
| Error counting        | <span class="ml-cmp-partial">Status per linter</span>                                           | <span class="ml-cmp-yes">Number of errors and warnings per linter</span>                                                                                                                                                     |

## Configuration

- **Super-Linter** is configured with environment variables, that you can share in an `.env` file
- **MegaLinter** reads a [`.mega-linter.yml`](config-file.md) file with a JSON schema, which can [extend a shared remote configuration](config-file.md), and also accepts environment variables
  - Arguments, file filters and [blocking or non-blocking errors](config-linters.md) can be set per language or linter
  - `DISABLE_ERRORS_IF_LESS_THAN` accepts existing errors without accepting new ones
  - The [assisted installation](install-assisted.md) generates the configuration and the workflow

## Security

- Both pin the versions of the tools they embed
- **MegaLinter** [hides secret environment variables](config-variables-security.md) from the linters it calls, so you do not need to trust all of them with your CI secrets
- **Super-Linter** does not document such a filtering. It only has an `EXPORT_GITHUB_TOKEN` option about the GitHub token
- **Super-Linter** publishes immutable releases, and attaches the list of the linter versions to each of them

## Working with coding agents

MegaLinter provides [agent skills](coding-agents.md) to set it up, run it and fix its errors, an [LLM advisor](llm-advisor.md) that suggests fixes, and fix guidance on linter pages. Super-Linter has no equivalent.

## Switch from Super-Linter

Run the [assisted installation](install-assisted.md): it generates the workflow and the configuration file.

```bash
npx mega-linter-runner --install
```

<!-- MAJOR-RELEASE-IMPACTED -->
You can also replace `super-linter/super-linter@v9` by `oxsecurity/megalinter@v10` in your workflow, then check your variables:

| Super-Linter                                                                     | MegaLinter                                                                                                                        |
|----------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------|
| `VALIDATE_ALL_CODEBASE`, `DEFAULT_BRANCH`, `FILTER_REGEX_*`, `LINTER_RULES_PATH` | Same names                                                                                                                        |
| `VALIDATE_<LANGUAGE>`                                                            | Still read when the name is the same (ex: `VALIDATE_PYTHON_RUFF`). [`ENABLE` and `DISABLE`](config-activation.md) are recommended |
| `VALIDATE_GITHUB_ACTIONS`, `VALIDATE_SHELL_SHFMT` and other keys that differ     | Use the [MegaLinter linter keys](supported-linters.md) (ex: `ACTION_ACTIONLINT`, `BASH_SHFMT`)                                    |
| `FIX_<LANGUAGE>`                                                                 | Not read: use [`APPLY_FIXES`](config-apply-fixes.md)                                                                              |

Expect different results on the first run: linters, default rules and configuration file names are not all the same.

See also the [comparisons with other tools](comparisons.md).
