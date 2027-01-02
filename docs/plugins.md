---
title: MegaLinter linter plugins
description: Build and use your own linter plugins for MegaLinter, like jupyfmt, nitpick, mustache and linkcheck
---
<!-- markdownlint-disable MD013 -->

# Plugins

For performance and security reasons, we cannot embed every linter in MegaLinter.

But our core architecture allows building and publishing MegaLinter plugins!

## Risks of community plugins

!!! danger "A plugin runs code written by someone you may not know"

    Plugins are maintained by their community authors, **not by the MegaLinter team, which does not review them**. Being listed in the catalog is **not an endorsement**.

    When you add a plugin to `PLUGINS`, it can:

    - **Run any command**: its install commands run when MegaLinter starts, then its linter runs on your code
    - **Read and change your repository**, and use the credentials stored in it, like the ones Git keeps after a checkout
    - **Take control of the machine** when the Docker socket is shared with MegaLinter (`-v /var/run/docker.sock:/var/run/docker.sock`)
    - **Read your environment variables, secrets included**: MegaLinter [hides the ones whose name looks like a secret](config-variables-security.md) from the commands it runs, but a malicious plugin can still read them from the MegaLinter process
    - **Change at any time**, when its URL follows a branch

Before using a plugin:

1. Read its descriptor, mainly the `install` commands and what they download
2. Look at its author, and at the **points to check** listed on its page
3. [Pin it to a commit](#pin-a-plugin-to-a-commit)
4. Give the CI job only the permissions and secrets it needs
5. Do not share the Docker socket with MegaLinter, unless one of your linters needs it

### Points to check

MegaLinter checks the repository of each plugin every day, and lists what deserves your attention. These are facts, not a rating: **a plugin without any point to check is not proven to be safe**, and stars do not prove that a plugin is good, as they can be bought.

| Point to check            | Meaning                                                                                                 |
|:--------------------------|:--------------------------------------------------------------------------------------------------------|
| 📦 Archived               | The repository no longer receives fixes                                                                 |
| 💤 Inactive               | Nothing was pushed to the repository for more than 18 months                                            |
| 🆕 New repository         | The repository is less than 6 months old                                                                |
| 👤 New owner              | The GitHub account or organization owning the repository is less than 6 months old                      |
| 📄 No license             | GitHub finds no license in the repository                                                               |
| 🔀 Moving URL             | The descriptor URL of the catalog follows a branch: its content can change at any time                  |
| 🔓 Unverified install     | Software is installed without an exact version, or downloaded without verifying a checksum or signature |
| ❔ Install not checked    | The descriptor could not be read: its install commands were not checked                                 |
| ❔ Repository not checked | The age, activity and license of the repository could not be checked                                    |

### Pin a plugin to a commit

A URL containing a branch name, like `main`, gives the last version of the plugin: its author, or someone who took over the account, can change what runs in your CI. Use a URL containing a **commit** instead:

```yaml
PLUGINS:
  # Follows the main branch: avoid it
  # - https://raw.githubusercontent.com/some-user/some-repo/main/mega-linter-plugin-example/example.megalinter-descriptor.yml
  # Pinned to a commit
  - https://raw.githubusercontent.com/some-user/some-repo/0123456789abcdef0123456789abcdef01234567/mega-linter-plugin-example/example.megalinter-descriptor.yml
```

The page of each plugin gives a URL pinned to the last commit checked by MegaLinter. Pinning freezes the descriptor, not what its install commands download.

## External Plugins Catalog

**Read the [risks of community plugins](#risks-of-community-plugins) before using one.** MegaLinter checks the descriptor of each plugin (native mode support, SARIF output, main properties) and its repository every day, but it does not review the plugins nor the tools they run. The page of each plugin shows the results. Report the problems of a plugin to its author.

<!-- plugins-table-start -->

### Security

| Name                                        | Description                                                                                                                                        |                Maintainer (community)                | Created |                                                                 Stars                                                                  | Points to check |  Descriptor   |
|:--------------------------------------------|:---------------------------------------------------------------------------------------------------------------------------------------------------|:----------------------------------------------------:|:-------:|:--------------------------------------------------------------------------------------------------------------------------------------:|:----------------|:-------------:|
| [**compose-lint**](plugins/compose-lint.md) | Security linter for Docker Compose files (COMPOSE_COMPOSE_LINT)                                                                                    |      [Todd Matens](https://github.com/tmatens)       | 2026-04 | [![GitHub stars](https://img.shields.io/github/stars/tmatens/compose-lint?cacheSeconds=3600)](https://github.com/tmatens/compose-lint) | 🔀 Moving URL   | ⚠️ Incomplete |
| [**cve-lite-cli**](plugins/cve-lite-cli.md) | OWASP dependency vulnerability scanner for npm, pnpm, Yarn and Bun lockfiles that prints the upgrade fixing each finding (REPOSITORY_CVE_LITE_CLI) |     [Sonu Kapoor](https://github.com/sonukapoor)     | 2026-03 |   [![GitHub stars](https://img.shields.io/github/stars/OWASP/cve-lite-cli?cacheSeconds=3600)](https://github.com/OWASP/cve-lite-cli)   | 🔀 Moving URL   | ⚠️ Incomplete |
| [**glsec**](plugins/glsec.md)               | Static security linter for GitLab CI/CD configuration files (GITLAB_GLSEC)                                                                         | [Nicolai Ehrhardt](https://github.com/predictor2718) | 2026-05 |          [![GitHub stars](https://img.shields.io/github/stars/glsec/glsec?cacheSeconds=3600)](https://github.com/glsec/glsec)          | 🔀 Moving URL   | ⚠️ Incomplete |

### Code quality

| Name                                          | Description                                                                                                                                                                                                        |                Maintainer (community)                | Created |                                                                                      Stars                                                                                       | Points to check                  |  Descriptor   |
|:----------------------------------------------|:-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|:----------------------------------------------------:|:-------:|:--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------:|:---------------------------------|:-------------:|
| [**blinter**](plugins/blinter.md)             | Static analysis linter for Windows batch files (.bat and .cmd)                                                                                                                                                     |       [tboy1337](https://github.com/tboy1337)        | 2025-09 |                         [![GitHub stars](https://img.shields.io/github/stars/BatchLang/Blinter?cacheSeconds=3600)](https://github.com/BatchLang/Blinter)                         | 👤 New owner, 🔀 Moving URL      | ⚠️ Incomplete |
| [**docflags**](plugins/docflags.md)           | Checks CLI flags in documentation against versioned help catalogs without executing examples (DOCFLAGS_DOCFLAGS)                                                                                                   |      [KronossAi](https://github.com/KronossAi)       | 2026-12 |                        [![GitHub stars](https://img.shields.io/github/stars/KronossAi/docflags?cacheSeconds=3600)](https://github.com/KronossAi/docflags)                        | 🆕 New repository, 🔀 Moving URL |  ✅ Complete  |
| [**gawk**](plugins/gawk.md)                   | Plugin to lint GNU Awk files                                                                                                                                                                                       |    [Wesley Dean](https://github.com/wesley-dean)     | 2026-09 |       [![GitHub stars](https://img.shields.io/github/stars/wesley-dean/mega-linter-plugin-gawk?cacheSeconds=3600)](https://github.com/wesley-dean/mega-linter-plugin-gawk)       | 🆕 New repository, 🔀 Moving URL | ⚠️ Incomplete |
| [**groovyfmt**](plugins/groovyfmt.md)         | Lints and formats Groovy, Gradle build scripts and Jenkinsfiles without a JVM (GROOVY_GROOVYFMT, GROOVY_GROOVYFMT_FORMAT)                                                                                          |     [John Costa](https://github.com/costajohnt)      | 2026-11 |                      [![GitHub stars](https://img.shields.io/github/stars/costajohnt/groovyfmt?cacheSeconds=3600)](https://github.com/costajohnt/groovyfmt)                      | 🆕 New repository, 🔀 Moving URL |  ✅ Complete  |
| [**nitpick**](plugins/nitpick.md)             | Command-line tool and flake8 plugin to enforce the same settings across multiple language-independent projects                                                                                                     | [W. Augusto Andreoli](https://github.com/andreoliwa) | 2018-03 |                        [![GitHub stars](https://img.shields.io/github/stars/andreoliwa/nitpick?cacheSeconds=3600)](https://github.com/andreoliwa/nitpick)                        | 🔀 Moving URL                    | ⚠️ Incomplete |
| [**onpush-census**](plugins/onpush-census.md) | Angular OnPush readiness check, one verdict per component with the line of code behind it, from the [OnPush readiness census](https://frontendatlas.com/research/angular-onpush-readiness) (ANGULAR_ONPUSH_CENSUS) |   [Müslim Yılmaz](https://github.com/MuslumYilmaz)   | 2026-11 |                [![GitHub stars](https://img.shields.io/github/stars/MuslumYilmaz/onpush-census?cacheSeconds=3600)](https://github.com/MuslumYilmaz/onpush-census)                | 🆕 New repository, 🔀 Moving URL | ⚠️ Incomplete |
| [**repolinter**](plugins/repolinter.md)       | Plugin to run TODO Group's repolinter to look for repository best practices (deprecated)                                                                                                                           |    [Wesley Dean](https://github.com/wesley-dean)     | 2025-03 | [![GitHub stars](https://img.shields.io/github/stars/wesley-dean/mega-linter-plugin-repolinter?cacheSeconds=3600)](https://github.com/wesley-dean/mega-linter-plugin-repolinter) | 🔀 Moving URL                    | ⚠️ Incomplete |

### Formats and documents

| Name                                  | Description                                                                                         |             Maintainer (community)              | Created |                                                                                  Stars                                                                                   | Points to check                                   |  Descriptor   |
|:--------------------------------------|:----------------------------------------------------------------------------------------------------|:-----------------------------------------------:|:-------:|:------------------------------------------------------------------------------------------------------------------------------------------------------------------------:|:--------------------------------------------------|:-------------:|
| [**fmlint**](plugins/fmlint.md)       | Plugin to lint YAML frontmatter in Markdown documents                                               |  [Wesley Dean](https://github.com/wesley-dean)  | 2025-04 | [![GitHub stars](https://img.shields.io/github/stars/wesley-dean/mega-linter-plugin-fmlint?cacheSeconds=3600)](https://github.com/wesley-dean/mega-linter-plugin-fmlint) | 🔀 Moving URL, 🔓 Unverified install              | ⚠️ Incomplete |
| [**j2lint**](plugins/j2lint.md)       | Plugin to lint Jinja2 files                                                                         |  [Wesley Dean](https://github.com/wesley-dean)  | 2025-04 | [![GitHub stars](https://img.shields.io/github/stars/wesley-dean/mega-linter-plugin-j2lint?cacheSeconds=3600)](https://github.com/wesley-dean/mega-linter-plugin-j2lint) | 🔀 Moving URL                                     | ⚠️ Incomplete |
| [**jupyfmt**](plugins/jupyfmt.md)     | The uncompromising Jupyter notebook formatter                                                       | [Kim Philipp Jablonski](https://github.com/kpj) | 2021-01 |                           [![GitHub stars](https://img.shields.io/github/stars/kpj/jupyfmt?cacheSeconds=3600)](https://github.com/kpj/jupyfmt)                           | 💤 Inactive, 🔀 Moving URL, 🔓 Unverified install | ⚠️ Incomplete |
| [**linkcheck**](plugins/linkcheck.md) | Plugin to check and validate markdown links exist and working                                       |   [Shiran Rubin](https://github.com/shiranr)    | 2022-12 |                     [![GitHub stars](https://img.shields.io/github/stars/shiranr/linkcheck?cacheSeconds=3600)](https://github.com/shiranr/linkcheck)                     | 💤 Inactive, 🔀 Moving URL                        | ⚠️ Incomplete |
| [**ryl**](plugins/ryl.md)             | Lints and formats YAML with ryl, a yamllint alternative written in Rust (YAML_RYL, YAML_RYL_FORMAT) |  [Owen Lamont](https://github.com/owenlamont)   | 2025-08 |                        [![GitHub stars](https://img.shields.io/github/stars/owenlamont/ryl?cacheSeconds=3600)](https://github.com/owenlamont/ryl)                        | 🔀 Moving URL                                     |  ✅ Complete  |

### Infrastructure and CI/CD

| Name                                                          | Description                                                                                                                                                                             |               Maintainer (community)                | Created |                                                                                      Stars                                                                                       | Points to check                                                  |  Descriptor   |
|:--------------------------------------------------------------|:----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|:---------------------------------------------------:|:-------:|:--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------:|:-----------------------------------------------------------------|:-------------:|
| [**dns-zone-check**](plugins/dns-zone-check.md)               | Finds the mistakes in DNS zone files before they are live, SPF, DKIM and DMARC records included, without asking a DNS server (DNS_ZONE_CHECK)                                           |       [ArabyHost](https://arabyhost.com/en/)        | 2026-12 |                  [![GitHub stars](https://img.shields.io/github/stars/arabyhost/dns-zone-check?cacheSeconds=3600)](https://github.com/arabyhost/dns-zone-check)                  | 🆕 New repository, 👤 New owner                                  |  ✅ Complete  |
| [**docker-compose-linter**](plugins/docker-compose-linter.md) | Plugin to lint docker-compose files                                                                                                                                                     |    [Wesley Dean](https://github.com/wesley-dean)    | 2025-03 |     [![GitHub stars](https://img.shields.io/github/stars/wesley-dean/mega-linter-plugin-dclint?cacheSeconds=3600)](https://github.com/wesley-dean/mega-linter-plugin-dclint)     | 🔀 Moving URL                                                    | ⚠️ Incomplete |
| [**minutelint**](plugins/minutelint.md)                       | Finds the GitHub Actions minutes your workflows waste (ACTION_MINUTELINT)                                                                                                               | [Kundan Singh Sorout](https://github.com/kundan121) | 2026-12 |                      [![GitHub stars](https://img.shields.io/github/stars/kundan121/minutelint?cacheSeconds=3600)](https://github.com/kundan121/minutelint)                      | 🆕 New repository, 🔀 Moving URL                                 |  ✅ Complete  |
| [**mustache**](plugins/mustache.md)                           | Plugin to validate [Logstash](https://www.elastic.co/guide/en/logstash/current/configuration.html) pipeline definition files using [mustache](https://github.com/breml/logstash-config) |     [Yann Jouanique](https://github.com/Yann-J)     | 2022-03 | [![GitHub stars](https://img.shields.io/github/stars/one-acre-fund/mega-linter-plugin-logstash?cacheSeconds=3600)](https://github.com/one-acre-fund/mega-linter-plugin-logstash) | 💤 Inactive, 📄 No license, 🔀 Moving URL, 🔓 Unverified install | ⚠️ Incomplete |
| [**salt-lint**](plugins/salt-lint.md)                         | Checks Salt State files (SLS) for best practices and behavior that could potentially be improved.                                                                                       |     [Joachim Grimm](https://github.com/grimmjo)     | 2022-11 |      [![GitHub stars](https://img.shields.io/github/stars/ssc-services/mega-linter-plugin-salt?cacheSeconds=3600)](https://github.com/ssc-services/mega-linter-plugin-salt)      | 💤 Inactive, 📄 No license, 🔀 Moving URL, 🔓 Unverified install | ⚠️ Incomplete |

### AI

| Name                                | Description                                                                                                                                                                                                                    |             Maintainer (community)              | Created |                                                                    Stars                                                                     | Points to check                  |  Descriptor   |
|:------------------------------------|:-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|:-----------------------------------------------:|:-------:|:--------------------------------------------------------------------------------------------------------------------------------------------:|:---------------------------------|:-------------:|
| [**lintlang**](plugins/lintlang.md) | Deterministic offline linter for AI agent instructions, tool definitions and prompt files (AI_LINTLANG)                                                                                                                        |  [Rolando Bosch](https://github.com/roli-lpci)  | 2026-02 | [![GitHub stars](https://img.shields.io/github/stars/hermes-labs-ai/lintlang?cacheSeconds=3600)](https://github.com/hermes-labs-ai/lintlang) | 🔀 Moving URL                    | ⚠️ Incomplete |
| [**raivana**](plugins/raivana.md)   | Checks the MCP server configs that AI coding agents read from a repository for servers that together give an agent the lethal trifecta for prompt injection, plus plaintext secrets and unpinned packages (REPOSITORY_RAIVANA) | [Michael Good](https://github.com/michaelcgood) | 2026-11 |    [![GitHub stars](https://img.shields.io/github/stars/michaelcgood/raivana?cacheSeconds=3600)](https://github.com/michaelcgood/raivana)    | 🆕 New repository, 🔀 Moving URL |  ✅ Complete  |

<!-- plugins-table-end -->

Submit a Pull Request adding your plugin to [plugins.yml](https://github.com/oxsecurity/megalinter/blob/main/.automation/plugins.yml) if you want it to appear here :) Set its `category`: `security`, `code_quality`, `formats`, `infrastructure`, `ai` or `other`.

## Use external plugins

Add plugin URLs in the `PLUGINS` property of `.mega-linter.yml`. URLs must either begin with "https://" or take the form of "file://\<path\>", where \<path\> points to a valid plugin descriptor file.

> Note: Both \<path\> and the default mount directory (/tmp/lint/\<path\>) will be checked for a valid descriptor.

### Example

```yaml
PLUGINS:
  - https://raw.githubusercontent.com/kpj/jupyfmt/master/mega-linter-plugin-jupyfmt/jupyfmt.megalinter-descriptor.yml
  - file://.automation/test/mega-linter-plugin-test/test.megalinter-descriptor.yml
```

## Create your own plugin

You can implement your own descriptors and load them as plugins during MegaLinter runtime.

With a coding agent, install the [MegaLinter skills](install-agent-skills.md) and ask it to _"create a MegaLinter plugin for `<tool>`"_: it writes the descriptor, tests it and helps you publish it.

- Descriptor format is exactly the same as [MegaLinter embedded ones](https://github.com/oxsecurity/megalinter/tree/main/megalinter/descriptors) ([see JSON schema documentation](https://megalinter.io/json-schemas/descriptor.html))
- Plugin descriptor files must be named **\*\*.megalinter-descriptor.yml** and conform to the [MegaLinter JSON Schema](https://github.com/oxsecurity/megalinter/blob/main/megalinter/descriptors/schemas/megalinter-descriptor.jsonschema.json)
- Plugins must be hosted in a URL containing **\*\*/mega-linter-plugin-\*\*/**
- File URLs must conform to the same directory and file naming criteria as defined above.

### Requirements checked by MegaLinter

MegaLinter checks every plugin of the catalog each day, and shows the results on the page of the plugin.

Run the same checks on your plugin before publishing it (without Docker, requires [uv](https://docs.astral.sh/uv/)), with the path or the URL of its descriptor:

```bash
npx mega-linter-runner@latest --check-plugin mega-linter-plugin-example/example.megalinter-descriptor.yml
```

Required:

- The descriptor URL follows the rules above
- The descriptor is valid against the [MegaLinter descriptor JSON schema](https://github.com/oxsecurity/megalinter/blob/main/megalinter/descriptors/schemas/megalinter-descriptor.jsonschema.json)
- The descriptor file name and the linter keys are different from the ones of MegaLinter (a plugin may reuse a MegaLinter `descriptor_id`, like `PYTHON`, to add a linter to that language)
- Each linter declares `native_install`, so that it can run in [native mode](https://megalinter.io/latest/install-native/), with each of the 5 native platforms (`linux/amd64`, `linux/arm64`, `darwin/amd64`, `darwin/arm64`, `windows/amd64`) listed in `platforms` or in `unsupported` with a reason
- Each linter produces SARIF: `can_output_sarif: true` with `cli_sarif_args` when the tool outputs SARIF, otherwise `sarif_text_regex` (one finding per line of text) or `sarif_unified_diff: true` (formatters printing a diff)
- Each linter declares `linter_url`, `examples` and `cli_lint_mode`
- Each linter [selects the files to lint](#files-to-lint), or declares `lint_all_files: true` in `project` mode

Recommended: the documentation URLs of the rules (`linter_rules_url`, `linter_rules_configuration_url`, `linter_rules_inline_disable_url`, `linter_rules_ignore_config_url`), `linter_spdx_license`, `linter_speed`, `linter_icon_png_url`, `ide`, `supported_cli_lint_modes`, `cli_lint_errors_count` with `cli_lint_errors_regex` (without it, a failure always shows 1 error), `config_file_name` and `test_folder`.

### Files to lint

In `file` and `list_of_files` modes, MegaLinter gives the linter the files selected by its descriptor. Set at least one of these properties, in the linter or in its descriptor:

| Property                             | Files selected                                                          |
|:-------------------------------------|:------------------------------------------------------------------------|
| `file_extensions: [".sql"]`          | The files with these extensions                                         |
| `file_extensions: ["*"]`             | **Every file** of the repository                                        |
| `file_names_regex: ["Dockerfile.*"]` | The files whose name matches, in addition to the ones of the extensions |
| `lint_all_other_linters_files: true` | The files of the other active linters, so none when the plugin is alone |

With `"*"`, cspell checks every file too, as it checks the files of all the other linters: it can then find unknown words in files it did not check before.

`lint_all_files: true` selects **no file**. It keeps the linter active without any file, which is only useful in `project` mode, where the tool finds the files itself. In the other modes, the linter would check nothing and the run would be green.

In `project` mode, set `lint_all_files: true` or one of the properties of the table: without any of them, the linter never runs.

### Limitations

- In Docker, the only `install` attributes managed are `dockerfile` instructions starting by `RUN` (an `ARG` instruction stops the run: write the versions in the commands)
- Native mode never runs the `install` commands of plugins
- A plugin can not replace a linter of MegaLinter in native mode: the run stops when its descriptor file name or one of its linter keys is already used by MegaLinter. In Docker, it is a warning

## Community Tools

Beyond plugins, the community has built additional tools that integrate with MegaLinter. These are independently maintained and **not** affiliated with the MegaLinter team.

<!-- markdownlint-disable MD060 -->

| Name                                                                                        | Description                                                                                                                                                                                                                                                                                                                                                |                                     Author                                      |
|:--------------------------------------------------------------------------------------------|:-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|:-------------------------------------------------------------------------------:|
| [**megalinter-mcp-server**](https://github.com/DownAtTheBottomOfTheMoleHole/megalinter-mcp) | An MCP server for running MegaLinter via [mega-linter-runner](https://megalinter.io/mega-linter-runner/). Provides 15 MCP tools for execution, discovery, and analysis. Works with GitHub Copilot Chat in VS Code and other MCP-compatible clients. Available on [npm](https://www.npmjs.com/package/@downatthebottomofthemolehole/megalinter-mcp-server). | [DownAtTheBottomOfTheMoleHole](https://github.com/DownAtTheBottomOfTheMoleHole) |
| [**megalinter-ado**](https://github.com/DownAtTheBottomOfTheMoleHole/megalinter-ado)        | Azure DevOps extension providing a native pipeline task for running MegaLinter. Supports flavor selection, auto-fix PRs, and PR comments. Available on the [Visual Studio Marketplace](https://marketplace.visualstudio.com/items?itemName=DownAtTheBottomOfTheMoleHole.megalinter-ado).                                                                   | [DownAtTheBottomOfTheMoleHole](https://github.com/DownAtTheBottomOfTheMoleHole) |

<!-- markdownlint-enable MD060 -->


