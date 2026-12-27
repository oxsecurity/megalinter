---
title: Compare MegaLinter and Codacy
description: A fair comparison of MegaLinter and Codacy (tools, pull requests, coverage, dashboards, prices) and when to choose each of them
---
<!-- markdownlint-disable MD013 -->

# MegaLinter vs Codacy

[Codacy](https://www.codacy.com/) is a **code quality and security platform**: it runs open-source linters on its own servers, and shows the results in pull requests and dashboards. MegaLinter runs linters in your CI or on your machine, without a platform.

This page compares the **Codacy documentation** with **MegaLinter v11** (in beta at the time of writing), as of December 2026. If something is wrong or outdated, please [open an issue](https://github.com/oxsecurity/megalinter/issues).

## When to choose Codacy

- You want **complexity, duplication and test coverage** measured, with their history
- You want **new issues only**, as annotations in pull requests, with quality gates
- You want to configure many repositories **from a web interface**, without a CI job
- You want dynamic security tests (DAST), in its Business plan

## When to choose MegaLinter

- You want a **free and open source** tool, also for private repositories. Codacy is free for open source projects and for local analysis
- You want your code **analyzed in your CI or on your machine**, not on an external server, which makes [compliance easier](comparisons.md#no-external-server-easier-compliance)
- You use **Azure Pipelines**, or a self-hosted Git server without buying a platform
- You want **more linters and formats**: see [supported linters](supported-linters.md)
- You want the results in **the observability platform you already have**: [ready-to-use dashboards](observability.md) for Grafana, Datadog, New Relic and Elastic (Kibana)
- You want **formatting and fixes** [committed to your branch](config-apply-fixes.md)

## Side by side

Colors: <span class="ml-cmp-yes">yes</span> <span class="ml-cmp-partial">partly, or with limits</span> <span class="ml-cmp-no">no</span> <span class="ml-cmp-na">not found, or not applicable</span>

| Feature                   | Codacy                                                                                                             | MegaLinter                                                                                                                                                              |
|---------------------------|--------------------------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Tools                     | [About 50 analyzers](https://docs.codacy.com/getting-started/supported-languages-and-tools/), some to run yourself | <span class="ml-cmp-yes">More than 100 linters</span>                                                                                                                   |
| Where it runs             | <span class="ml-cmp-partial">Codacy servers, self-hosted on Kubernetes, or a local command line tool</span>        | <span class="ml-cmp-yes">Your CI or your machine, [without external server](comparisons.md#no-external-server-easier-compliance)</span>                                 |
| Installation on a machine | <span class="ml-cmp-yes">Tools installed by its command line tool</span>                                           | <span class="ml-cmp-yes">Linters installed on demand by [native mode](install-native.md) (beta)</span>                                                                  |
| New issues only           | <span class="ml-cmp-yes">Yes</span>                                                                                | <span class="ml-cmp-partial">Changed files, or [error thresholds](config-linters.md); not filtered by line</span>                                                       |
| Pull request reports      | <span class="ml-cmp-partial">Annotations on GitHub, GitLab and Bitbucket, summary on GitHub in paid plans</span>   | <span class="ml-cmp-partial">One summary comment on GitHub, GitLab, Azure and Bitbucket</span>                                                                          |
| Dashboards, history       | <span class="ml-cmp-yes">Included</span>                                                                           | <span class="ml-cmp-yes">[Ready-to-use dashboards](observability.md) with history and A to E rating, in your own Grafana, Datadog, New Relic or Elastic (Kibana)</span> |
| Test coverage             | <span class="ml-cmp-yes">Included</span>                                                                           | <span class="ml-cmp-no">Not included</span>                                                                                                                             |
| SARIF                     | <span class="ml-cmp-partial">Yes, with its command line tool</span>                                                | <span class="ml-cmp-yes">Yes</span>                                                                                                                                     |
| Price                     | <span class="ml-cmp-partial">[Free and paid plans](https://www.codacy.com/pricing)</span>                          | <span class="ml-cmp-yes">Free</span>                                                                                                                                    |

## Tools MegaLinter no longer ships

MegaLinter [removes tools](removed-linters.md) that are no longer maintained or that carry security risks. Codacy still offers these ones:

| Tool       | Why MegaLinter removed it                                                                                                          | In MegaLinter                           |
|------------|------------------------------------------------------------------------------------------------------------------------------------|-----------------------------------------|
| TSQLLint   | No release since September 2024, with unpatched security vulnerabilities in the last one (v10). Its development resumed in 2026    | [SQLFluff](descriptors/sql_sqlfluff.md) |
| CoffeeLint | CoffeeScript tooling is discontinued, and coffeelint can not skip excluded directories (v11). coffeelint itself still has releases | None                                    |
