---
title: Quick Start with MegaLinter
description: Setup MegaLinter in 5 minutes thanks to its assisted installation tool
---
<!-- markdownlint-disable MD013 -->

# Quick Start

- **With a coding agent**: install the MegaLinter plugin (`claude plugin marketplace add oxsecurity/megalinter` then `claude plugin install megalinter@megalinter` with Claude Code, [other coding agents](agent-plugins.md)), then ask your agent to _"setup megalinter"_. Your agent then checks its changes in seconds and fixes what MegaLinter finds: see [MegaLinter for coding agents](agentic-engineering.md).
- **Or with the interactive wizard**: run `npx mega-linter-runner --install` to generate configuration files (you need [Node.js](https://nodejs.org/en/) installed).
- Commit, push, and create a pull request.
- Watch!

![Runner Install](https://github.com/oxsecurity/megalinter/blob/main/docs/assets/images/mega-linter-runner-generator.gif?raw=true)

**Notes**:

- If you are a [Super-Linter](mega-linter-vs-super-linter.md) user, see [how to switch to MegaLinter](mega-linter-vs-super-linter.md#switch-from-super-linter): part of your configuration can be kept.
- If you want to use MegaLinter's extra features (recommended), please take 5 minutes to use the [assisted installation](install-assisted.md).
- For a beginner-friendly example of getting started with MegaLinter, check out [this blog post](https://ayyjohn.com/posts/linting-a-jekyll-blog-with-mega-linter) by Alec Johnson.

