---
title: Compare MegaLinter and Qlty
description: A fair comparison of MegaLinter and Qlty (linters, new issues, reports, licenses) and when to choose each of them
---
<!-- markdownlint-disable MD013 -->

# MegaLinter vs Qlty

[Qlty](https://qlty.sh/) is a command line tool that installs and runs linters, with a hosted service, Qlty Cloud, for code quality and coverage.

This page compares **Qlty CLI v0.682.1** with **MegaLinter v11** (in beta at the time of writing), as of December 2026. If something is wrong or outdated, please [open an issue](https://github.com/oxsecurity/megalinter/issues).

## When to choose Qlty

- You want to see **only the issues of the lines you changed**, which `qlty check` does by default
- You want **code metrics** (duplication, complexity, code smells), **coverage** tracking and quality gates
- You want a **hosted dashboard** with ratings and trends, and AI fixes from it

## When to choose MegaLinter

- You want an **open source** tool: MegaLinter is under [AGPL-3.0](license.md). Qlty CLI is under the [Business Source License 1.1](https://github.com/qltysh/qlty/blob/main/LICENSE.md), which is not an open source license, forbids some commercial services, and changes to GPLv3 in December 2028
- You use **GitLab, Azure Pipelines or Bitbucket** and want pull request comments: Qlty Cloud supports GitHub only, though its CLI runs in any CI
- You want **more linters**: see [supported linters](supported-linters.md)
- You want everything to stay in your CI or on your machine, **without an account or an external server**, which makes [compliance easier](comparisons.md#no-external-server-easier-compliance). Qlty CLI also runs without Qlty Cloud, but pull request comments need it

## Side by side

Colors: <span class="ml-cmp-yes">yes</span> <span class="ml-cmp-partial">partly, or with limits</span> <span class="ml-cmp-no">no</span> <span class="ml-cmp-na">not found, or not applicable</span>

| Feature               | Qlty                                                                             | MegaLinter                                                                                                                                                              |
|-----------------------|----------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Tools                 | About 70 plugins                                                                 | <span class="ml-cmp-yes">More than 100 linters</span>                                                                                                                   |
| Installation          | <span class="ml-cmp-yes">Tools installed on demand</span>                        | <span class="ml-cmp-yes">On your machine: linters installed on demand by [native mode](install-native.md) (beta). In CI: a Docker image</span>                          |
| New issues only       | <span class="ml-cmp-yes">By default, on changed lines</span>                     | <span class="ml-cmp-partial">Changed files, or [error thresholds](config-linters.md); not filtered by line</span>                                                       |
| Fixes and formatting  | <span class="ml-cmp-yes">`qlty check --fix`, `qlty fmt`</span>                   | <span class="ml-cmp-yes">[`APPLY_FIXES`](config-apply-fixes.md)</span>                                                                                                  |
| Git hooks             | <span class="ml-cmp-yes">Yes</span>                                              | <span class="ml-cmp-yes">Yes, in [native mode](install-native.md#git-hooks)</span>                                                                                      |
| SARIF                 | <span class="ml-cmp-yes">Yes</span>                                              | <span class="ml-cmp-yes">Yes</span>                                                                                                                                     |
| Pull request comments | <span class="ml-cmp-partial">GitHub, with Qlty Cloud</span>                      | <span class="ml-cmp-yes">GitHub, GitLab, Azure and Bitbucket</span>                                                                                                     |
| Dashboards, history   | <span class="ml-cmp-yes">With Qlty Cloud</span>                                  | <span class="ml-cmp-yes">[Ready-to-use dashboards](observability.md) with history and A to E rating, in your own Grafana, Datadog, New Relic or Elastic (Kibana)</span> |
| Test coverage         | <span class="ml-cmp-yes">With Qlty Cloud</span>                                  | <span class="ml-cmp-no">Not included</span>                                                                                                                             |
| Price                 | <span class="ml-cmp-partial">Free CLI; Qlty Cloud has free and paid plans</span> | <span class="ml-cmp-yes">Free</span>                                                                                                                                    |

## Tools MegaLinter no longer ships

MegaLinter [removes tools](removed-linters.md) that are no longer maintained or that carry security risks. Qlty still offers these ones:

| Tool       | Why MegaLinter removed it                                                                                                          | In MegaLinter                                        |
|------------|------------------------------------------------------------------------------------------------------------------------------------|------------------------------------------------------|
| Gitleaks   | Its author now only releases security patches, and moved to [Betterleaks](https://github.com/betterleaks/betterleaks) (v10)        | [Betterleaks](descriptors/repository_betterleaks.md) |
| coffeelint | CoffeeScript tooling is discontinued, and coffeelint can not skip excluded directories (v11). coffeelint itself still has releases | None                                                 |
