---
title: Compare MegaLinter and reviewdog
description: A fair comparison of MegaLinter and reviewdog, when to choose each of them, and how to use them together
---
<!-- markdownlint-disable MD013 -->

# MegaLinter vs reviewdog

[reviewdog](https://github.com/reviewdog/reviewdog) reads the output of linters that you run, and posts it as **review comments on the lines you changed**. It does not embed linters. MegaLinter chooses, installs and runs the linters, then reports their results. They can be used together.

This page compares **reviewdog v0.21.3** with **MegaLinter v11** (in beta at the time of writing), as of December 2026. If something is wrong or outdated, please [open an issue](https://github.com/oxsecurity/megalinter/issues).

## When to choose reviewdog

- You want findings as **comments or annotations on the changed lines**, on GitHub, GitLab, Gerrit or Gitea
- You want **code suggestions** that reviewers can apply, on GitHub and GitLab
- You already run your linters, and only miss the comments
- You need the permissive MIT license

## When to choose MegaLinter

- You do not want to **choose, install and update each linter** yourself
- You want to check the **whole repository**, not only the changed lines
- You want **fixes** [committed to your branch](config-apply-fixes.md), or proposed in a pull request
- You use **Azure Pipelines** and want pull request comments

## Side by side

| Feature              | reviewdog                                                                                                  | MegaLinter                                                    |
|----------------------|------------------------------------------------------------------------------------------------------------|---------------------------------------------------------------|
| Linters              | Yours: any tool with a readable output, or [GitHub actions](https://github.com/reviewdog) for some of them | More than 100, activated according to your files              |
| Findings shown       | On changed lines by default, or on the whole files                                                         | On the whole repository or changed files                      |
| Pull request reports | Comments or annotations by line on GitHub, GitLab, Gerrit and Gitea, report on Bitbucket                   | One summary comment on GitHub, GitLab, Azure and Bitbucket    |
| Fixes                | Suggestions in the review                                                                                  | Applied to the files, committed or proposed in a pull request |
| SARIF                | Read                                                                                                       | Written                                                       |

## Use them together

MegaLinter can write its findings in a [SARIF report](reporters/SarifReporter.md), and reviewdog can read SARIF. Set `SARIF_REPORTER: true` in `.mega-linter.yml`, then add these steps after the MegaLinter one in your GitHub workflow:

```yaml
- uses: reviewdog/action-setup@v1
  if: success() || failure()
- name: Comment the changed lines
  if: success() || failure()
  env:
    REVIEWDOG_GITHUB_API_TOKEN: ${{ secrets.GITHUB_TOKEN }}
  run: reviewdog -f=sarif -name=MegaLinter -reporter=github-pr-review < megalinter-reports/megalinter-report.sarif
```

The job needs the `pull-requests: write` permission. This example follows the documentation of both tools, and is not covered by the tests of MegaLinter.
