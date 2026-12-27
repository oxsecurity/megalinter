---
title: Compare MegaLinter and Codacy
description: A fair comparison of MegaLinter and Codacy (tools, pull requests, coverage, dashboards, prices) and when to choose each of them
---
<!-- markdownlint-disable MD013 -->

# MegaLinter vs Codacy

[Codacy](https://www.codacy.com/) is a **code quality and security platform**: it runs open-source linters on its own servers, and shows the results in pull requests and dashboards. MegaLinter runs linters in your CI or on your machine, without a platform.

This page compares the **Codacy documentation** with **MegaLinter v11** (in beta at the time of writing), as of December 2026. If something is wrong or outdated, please [open an issue](https://github.com/oxsecurity/megalinter/issues).

## When to choose Codacy

- You want a **dashboard with history**: issues, complexity, duplication, and test coverage
- You want **new issues only**, as annotations in pull requests, with quality gates
- You want to configure many repositories **from a web interface**, without a CI job
- You want dynamic security tests (DAST), in its Business plan

## When to choose MegaLinter

- You want a **free and open source** tool, also for private repositories. Codacy is free for open source projects and for local analysis
- You want your code **analyzed in your CI or on your machine**, not on an external server, which makes [compliance easier](comparisons.md#no-external-server-easier-compliance)
- You use **Azure Pipelines**, or a self-hosted Git server without buying a platform
- You want **more linters and formats**: see [supported linters](supported-linters.md)
- You want **formatting and fixes** [committed to your branch](config-apply-fixes.md)

## Side by side

| Feature                   | Codacy                                                                                                             | MegaLinter                                                                                              |
|---------------------------|--------------------------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------|
| Tools                     | [About 50 analyzers](https://docs.codacy.com/getting-started/supported-languages-and-tools/), some to run yourself | More than 100 linters                                                                                   |
| Where it runs             | Codacy servers, self-hosted on Kubernetes, or a local command line tool                                            | Your CI or your machine, [without external server](comparisons.md#no-external-server-easier-compliance) |
| Installation on a machine | Tools installed by its command line tool                                                                           | Linters installed on demand by [native mode](install-native.md) (beta)                                  |
| New issues only           | Yes                                                                                                                | Changed files, or [error thresholds](config-linters.md); not filtered by line                           |
| Pull request reports      | Annotations on GitHub, GitLab and Bitbucket, summary on GitHub in paid plans                                       | One summary comment on GitHub, GitLab, Azure and Bitbucket                                              |
| Coverage, history         | Included                                                                                                           | Not included. Results can be sent to [Grafana, Datadog, New Relic or Elastic](observability.md)         |
| SARIF                     | Yes, with its command line tool                                                                                    | Yes                                                                                                     |
| Price                     | [Free and paid plans](https://www.codacy.com/pricing)                                                              | Free                                                                                                    |

## Tools MegaLinter no longer ships

MegaLinter [removes tools](removed-linters.md) that are no longer maintained or that carry security risks. Codacy still offers these ones:

| Tool       | Why MegaLinter removed it                                                                                                          | In MegaLinter                           |
|------------|------------------------------------------------------------------------------------------------------------------------------------|-----------------------------------------|
| TSQLLint   | No release since September 2024, with unpatched security vulnerabilities in the last one (v10). Its development resumed in 2026    | [SQLFluff](descriptors/sql_sqlfluff.md) |
| CoffeeLint | CoffeeScript tooling is discontinued, and coffeelint can not skip excluded directories (v11). coffeelint itself still has releases | None                                    |
