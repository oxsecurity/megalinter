---
title: Install mega-linter with automated setup
description: Setup MegaLinter in 5 minutes thanks to its assisted installation tool
---
<!-- markdownlint-disable MD013 -->

# Assisted installation

Two assisted ways to setup MegaLinter on your repository:

- **With a coding agent**: install the MegaLinter plugin (`claude plugin marketplace add oxsecurity/megalinter` then `claude plugin install megalinter@megalinter` with Claude Code, [other coding agents](agent-plugins.md)), then ask your agent to _"setup megalinter"_.
- **With the interactive wizard**: run `npx mega-linter-runner --install` at the root of your repository and answer questions, it will generate ready to use configuration files for MegaLinter :)

![Runner Install](https://github.com/oxsecurity/megalinter/blob/main/docs/assets/images/mega-linter-runner-generator.gif?raw=true)


