---
title: Compare MegaLinter and Trunk Code Quality
description: A fair comparison of MegaLinter and Trunk Code Quality (linters, new issues, reports, licenses) and when to choose each of them
---
<!-- markdownlint-disable MD013 -->

# MegaLinter vs Trunk Code Quality

[Trunk Code Quality](https://docs.trunk.io/code-quality) (`trunk check`) is a command line tool that downloads and runs linters and formatters.

Its command line tool is still released, but in December 2026 the [Trunk home page](https://trunk.io/) puts forward other products, and its web issue browser [was shut down in 2025](https://docs.trunk.io/changelog/2025-05-09-sunsetting-ci-analytics-and-code-quality-web-issue-browser).

This page compares **Trunk CLI 1.31.0** with **MegaLinter v11** (in beta at the time of writing), as of December 2026. If something is wrong or outdated, please [open an issue](https://github.com/oxsecurity/megalinter/issues).

## When to choose Trunk Code Quality

- You want to see **only the new issues**, filtered by changed line ("hold the line")
- You want **inline annotations** on GitHub pull requests
- You want an official **VS Code extension** running the checks while you type

## When to choose MegaLinter

- You want an **open source** tool: MegaLinter is under [AGPL-3.0](license.md). The Trunk command line tool is [closed source](https://docs.trunk.io/code-quality/licensing), while its plugins are open
- You want it **free for any team size**: Trunk is free for public repositories and for private ones up to 5 active committers
- You use **GitLab, Azure Pipelines or Bitbucket** and want pull request comments
- You want to export results in **SARIF**, or to Grafana, Datadog and [other destinations](reporters.md)
- Your CI runs on **Alpine** Linux images, which Trunk does not support

## Side by side

Colors: <span class="ml-cmp-yes">yes</span> <span class="ml-cmp-partial">partly, or with limits</span> <span class="ml-cmp-no">no</span> <span class="ml-cmp-na">not found, or not applicable</span>

| Feature              | Trunk Code Quality                                                | MegaLinter                                                                                                                                     |
|----------------------|-------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------|
| Tools                | <span class="ml-cmp-yes">More than 100</span>                     | <span class="ml-cmp-yes">More than 100</span>                                                                                                  |
| Installation         | <span class="ml-cmp-yes">Tools downloaded on demand</span>        | <span class="ml-cmp-yes">On your machine: linters installed on demand by [native mode](install-native.md) (beta). In CI: a Docker image</span> |
| New issues only      | <span class="ml-cmp-yes">By default, on changed lines</span>      | <span class="ml-cmp-partial">Changed files, or [error thresholds](config-linters.md); not filtered by line</span>                              |
| Fixes and formatting | <span class="ml-cmp-yes">`trunk check --fix`, `trunk fmt`</span>  | <span class="ml-cmp-yes">[`APPLY_FIXES`](config-apply-fixes.md)</span>                                                                         |
| Git hooks            | <span class="ml-cmp-yes">Yes</span>                               | <span class="ml-cmp-yes">Yes, in [native mode](install-native.md#git-hooks)</span>                                                             |
| Pull request reports | <span class="ml-cmp-partial">Inline annotations, on GitHub</span> | <span class="ml-cmp-yes">Comments on GitHub, GitLab, Azure and Bitbucket</span>                                                                |

## Tools MegaLinter no longer ships

MegaLinter [removes tools](removed-linters.md) that are no longer maintained or that carry security risks. Trunk still offers these ones:

| Tool                  | Why MegaLinter removed it                                                                                                   | In MegaLinter                                                                                  |
|-----------------------|-----------------------------------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------|
| Gitleaks              | Its author now only releases security patches, and moved to [Betterleaks](https://github.com/betterleaks/betterleaks) (v10) | [Betterleaks](descriptors/repository_betterleaks.md)                                           |
| Terrascan             | Repository archived, with unpatched security vulnerabilities (v10)                                                          | [Checkov](descriptors/repository_checkov.md)                                                   |
| graphql-schema-linter | No release since 2022 (v11)                                                                                                 | [Biome](descriptors/graphql_biome.md)                                                          |
| Dustilock             | Unmaintained (v11)                                                                                                          | [OSV-Scanner](descriptors/repository_osv_scanner.md), [Trivy](descriptors/repository_trivy.md) |
