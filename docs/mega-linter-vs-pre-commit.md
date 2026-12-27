---
title: Compare MegaLinter with pre-commit and prek
description: A fair comparison of MegaLinter with the pre-commit and prek hook managers, when to choose each of them, and how to use them together
---
<!-- markdownlint-disable MD013 -->

# MegaLinter vs pre-commit and prek

[pre-commit](https://pre-commit.com/) and [prek](https://github.com/j178/prek) are **hook managers**: you list the hooks you want, and they install and run them. MegaLinter is a **collection of linters** that are already chosen, configured and reported. They solve different problems, and can be used together.

This page compares **pre-commit 4.7.0** and **prek 0.6.2** with **MegaLinter v11** (in beta at the time of writing), as of December 2026. If something is wrong or outdated, please [open an issue](https://github.com/oxsecurity/megalinter/issues).

## When to choose pre-commit or prek

- You want to **pick every tool**, and pin each one to its own version
- You want any script of your repository to be a hook, on **every git hook stage** (commit message, push...)
- You want hosted fixes on GitHub pull requests with [pre-commit.ci](https://pre-commit.ci/), free for open source repositories
- With prek: you want a single fast binary, and monorepo workspaces

Both tools are under the MIT license. prek reads pre-commit configuration files.

## When to choose MegaLinter

- You want to **lint a whole repository** without searching and configuring a hook for each language
- You want **reports on pull requests** (GitHub, GitLab, Azure, Bitbucket), SARIF and other [reports](reporters.md): we found none in the pre-commit and prek documentation
- You want [security scanners](supported-linters.md) and spell checkers enabled with the other linters
- You do not want to follow the maintenance of each tool yourself: MegaLinter [removes the ones that are no longer maintained or safe](removed-linters.md)

## Side by side

Colors: <span class="ml-cmp-yes">yes</span> <span class="ml-cmp-partial">partly, or with limits</span> <span class="ml-cmp-no">no</span> <span class="ml-cmp-na">not found, or not applicable</span>

| Feature           | pre-commit and prek                                                                                       | MegaLinter                                                                                                                                     |
|-------------------|-----------------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------|
| Tools             | <span class="ml-cmp-na">The hooks you declare</span>                                                      | <span class="ml-cmp-yes">Embedded, activated according to your files</span>                                                                    |
| Installation      | <span class="ml-cmp-yes">Hooks installed on demand, an environment by hook</span>                         | <span class="ml-cmp-yes">On your machine: linters installed on demand by [native mode](install-native.md) (beta). In CI: a Docker image</span> |
| Files checked     | <span class="ml-cmp-yes">Staged files by default, all files or a range of refs</span>                     | <span class="ml-cmp-yes">Whole repository by default, or changed files; [git hooks](install-native.md#git-hooks) check staged files</span>     |
| Automatic fixes   | <span class="ml-cmp-yes">By the hooks that can fix</span>                                                 | <span class="ml-cmp-yes">By the linters that can fix, see [`APPLY_FIXES`](config-apply-fixes.md)</span>                                        |
| Hooks in parallel | <span class="ml-cmp-partial">pre-commit runs hooks one after another, prek can run several at once</span> | <span class="ml-cmp-yes">Linters run in parallel</span>                                                                                        |
| Hosted service    | pre-commit.ci (GitHub only)                                                                               | None                                                                                                                                           |

## Security

A hook is third-party code that runs on your machine or CI with your permissions, so review and pin what you add.

MegaLinter also runs third-party tools. In CI they run in a container, with [secret environment variables hidden](config-variables-security.md) from them.

## Use them together

MegaLinter provides hooks for pre-commit, so you can keep your own hooks and add MegaLinter to them:

```yaml
repos:
  - repo: https://github.com/oxsecurity/megalinter
    rev: vX.Y.Z # Git tag of a MegaLinter version that includes native mode
    hooks:
      - id: megalinter-native-incremental # Changed files only, without Docker
```

See [pre-commit hook](install-native.md#pre-commit-hook) for the setup and the other hooks. In your CI jobs, run MegaLinter with its [Docker image](install-assisted.md).
