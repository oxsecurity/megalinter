---
title: Configure auto-fixing of issues by MegaLinter
description: Use MegaLinter to auto apply corrections on your repository files
---
<!-- markdownlint-disable MD013 -->

# Apply fixes

MegaLinter can apply fixes provided by linters. To use this capability, you need three environment variables defined at the top level.

- **APPLY_FIXES**: `all` to apply fixes of all linters, or a list of linter keys (ex: `JAVASCRIPT_ES`,`MARKDOWN_MARKDOWNLINT`)

Only for the GitHub Actions workflow file, if you use it:

- **APPLY_FIXES_EVENT**: `all`, `push`, `pull_request`, `none` _(use none in case of use of [Updated sources reporter](reporters/UpdatedSourcesReporter.md))_
- **APPLY_FIXES_MODE**: `commit` to create a new commit and push it on the same branch, or `pull_request` to create a new PR targeting the branch.

Fixes are never pushed directly to the default branch of your repository, nor to `main` or `master`: open a pull request to get them in its branch.

## Azure Pipelines and Bitbucket

MegaLinter commits and pushes the fixes itself to the source branch, so the pipeline needs git credentials allowed to push.

- Only the files updated by the linters and by `POST_COMMANDS` are committed. The files changed before, for example by `PRE_COMMANDS`, are left out
- In a pull request, the pipeline checks out a merge of the source and target branches. The fixes are applied to the source branch only, and the fixes of changes coming from the target branch are left out. In native mode, it requires git 2.40 or later
- After this push, a next step of the same pipeline must fetch the source branch before pushing to it
- Nothing is pushed when an Azure Pipelines pull request comes from a fork
- When the push fails, the fixes stay as uncommitted changes in the workspace

## Fail if sources are updated

If you do not want MegaLinter to commit the fixes, for example because you use the [Updated sources reporter](reporters/UpdatedSourcesReporter.md), set **FAIL_IF_UPDATED_SOURCES** to `true`: the run fails when sources have been updated by a linter, a formatter or a `POST_COMMANDS` command, so a developer commits the fixes.

- Only `true` and `false` are accepted. Any other value, including an empty CI variable (which overrides the value of `.mega-linter.yml`), disables the option and MegaLinter logs a warning
- The console log tells whether the option is active, and names it as the failure reason, even when other linters failed too
- The option takes precedence over `DISABLE_ERRORS`: the run exits with code 1, as the summary says
- Fixes applied by linters running in `project` lint mode are taken into account, as they are part of the Updated sources reporter ZIP

## Apply fixes issues

You may see GitHub permission errors, or workflows not running on the new commit.

> **Security warning — Personal Access Tokens (PAT) are NOT recommended.**
> Open-source projects have been heavily targeted by supply-chain attacks in recent months, and a leaked or compromised PAT can give attackers broad write access to your repository — better safe than sorry!
> Before adding a `PAT` secret, ask yourself if you really need workflows to re-trigger automatically after MegaLinter pushes a fix commit. In most cases the simpler and safer workaround is enough:
>
> - **Manually re-run the failed workflow** from the GitHub Actions tab, or
> - **Push another commit** on the branch (even an empty one: `git commit --allow-empty -m "trigger CI"`) so GitHub re-runs the workflows.
>
> Only set up a PAT if you fully understand the trade-off. If you do, use a **fine-grained token scoped to a single repository** with the **minimum required permissions**, and rotate it regularly.

To solve these issues, apply one of the following solutions.

- Method 1: The most secured (still discouraged — read the warning above)
  - [Create a Fine-Grained Personal Access Token](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/creating-a-personal-access-token#creating-a-fine-grained-personal-access-token), scoped only to your repository and with **Contents: Read/Write**, then copy the PAT value
  - [Define environment secret variable](https://docs.github.com/en/actions/security-guides/encrypted-secrets#creating-encrypted-secrets-for-an-environment) named **PAT** on your repository, and paste the PAT value
  - Update your GitHub Actions workflow to add the environment name

-- Method 2: Easier, but **strongly discouraged** — any contributor with write access can see your Personal Access Token, so use it only on private repositories.
- [Create a Classic Personal Access Token](https://docs.github.com/en/free-pro-team@latest/github/authenticating-to-github/creating-a-personal-access-token#creating-a-token), then copy the PAT value
- [Define secret variable](https://docs.github.com/en/free-pro-team@latest/actions/reference/encrypted-secrets#creating-encrypted-secrets-for-a-repository) named **PAT** on your repository, and paste the PAT value

## Notes

- You can use the [Updated sources reporter](reporters/UpdatedSourcesReporter.md) if you don't want fixes to be automatically applied on the Git branch. Instead, download them in a ZIP file and manually extract them into your project.
- If used, `APPLY_FIXES_EVENT` and `APPLY_FIXES_MODE` cannot be defined in the `.mega-linter.yml` config file; they must be set as environment variables.
- When only the updated files are linted (`VALIDATE_ALL_CODEBASE: false`), MegaLinter fetches the base branch with git. In a private repository, use `persist-credentials: true` in `actions/checkout` or define `GIT_AUTHORIZATION_BEARER`: otherwise MegaLinter logs a warning and lints the whole codebase
- If you use `APPLY_FIXES`, add the following line to your `.gitignore` file:

```shell
megalinter-reports/
```


