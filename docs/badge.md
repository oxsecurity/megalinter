---
title: MegaLinter Badges
description: Show that your repositories are cleaned and secured with MegaLinter with a badge
---
<!-- markdownlint-disable MD013 -->

# Badge

You can show the MegaLinter status with a badge in your repository README.

[![MegaLinter](https://github.com/oxsecurity/megalinter/actions/workflows/mega-linter.yml/badge.svg?branch=main)](https://github.com/oxsecurity/megalinter/actions/workflows/mega-linter.yml?query=branch%3Amain)

If your main branch is named `master`, replace `main` with `master` in the URLs.

If your workflow file is not `.github/workflows/mega-linter.yml`, replace `mega-linter.yml` with its name.

If your badge shows **no status** or a broken image, its URL probably contains `/workflows/MegaLinter/badge.svg`, the format previously given on this page: replace it with the one below. A badge also has no status until MegaLinter has run on the branch.

With a coding agent, the `megalinter-setup` [skill](coding-agents.md) offers to add the badge for you when it installs or upgrades MegaLinter.

## Markdown

- Format

```markdown
[![MegaLinter](https://github.com/<OWNER>/<REPOSITORY>/actions/workflows/mega-linter.yml/badge.svg?branch=main)](https://github.com/<OWNER>/<REPOSITORY>/actions/workflows/mega-linter.yml?query=branch%3Amain)
```

- Example

```markdown
[![MegaLinter](https://github.com/nvuillam/npm-groovy-lint/actions/workflows/mega-linter.yml/badge.svg?branch=main)](https://github.com/nvuillam/npm-groovy-lint/actions/workflows/mega-linter.yml?query=branch%3Amain)
```

## reStructuredText

- Format

```markdown
.. |MegaLinter yes| image:: https://github.com/<OWNER>/<REPOSITORY>/actions/workflows/mega-linter.yml/badge.svg?branch=main
   :target: https://github.com/<OWNER>/<REPOSITORY>/actions/workflows/mega-linter.yml?query=branch%3Amain
```

- Example

```markdown
.. |MegaLinter yes| image:: https://github.com/nvuillam/npm-groovy-lint/actions/workflows/mega-linter.yml/badge.svg?branch=main
   :target: https://github.com/nvuillam/npm-groovy-lint/actions/workflows/mega-linter.yml?query=branch%3Amain
```

Write `|MegaLinter yes|` where you want to show the badge.

See also the [GitHub Actions Badges documentation](https://docs.github.com/en/actions/monitoring-and-troubleshooting-workflows/monitoring-workflows/adding-a-workflow-status-badge){target=_blank}

