---
title: Free MegaLinter training
description: A free hands-on course to set MegaLinter up with your coding agent, in native mode and in CI, with a badge per level. 28 labs in English, French and Spanish
---
<!-- markdownlint-disable MD013 -->

# Free MegaLinter training

Learn to **set MegaLinter up on a real repository**, the way it is done today: your coding agent does the work, MegaLinter runs natively on your machine in seconds, and CI is the gate. The course is free and open source, like MegaLinter, and it is available in English, French and Spanish.

You play a new engineer at OX Security. A fictional hackathon prototype called Patchwork won, and it has to become maintainable: your first mission is to set MegaLinter up on it, then tune the setup, then roll it out across a platform. The story and the code are fictional.

[Start the course](https://oxsecurity.github.io/megalinter-training/){ .md-button .md-button--primary }

## What you will do

<!-- training-showcase:start -->

| Level                 | Labs | Time         | You learn to                                                                                                               | Badge                        |
|:----------------------|-----:|:-------------|:---------------------------------------------------------------------------------------------------------------------------|:-----------------------------|
| **1. Setup basics**   |    5 | about 1 h    | Install the MegaLinter plugin in your agent, let it set MegaLinter up in CI and natively, and reach a green baseline       | MegaLinter Setup Basics      |
| **2. Tune the setup** |   10 | about 4 h    | Choose native linters, exclude what is not yours, configure instead of disabling, handle secrets, auto-fix, reports, hooks | MegaLinter Setup Expert      |
| **3. Platform setup** |   13 | about 8 h 30 | Share one configuration, add GitLab, write a plugin, build a custom flavor, observability, roll out on a legacy codebase   | MegaLinter Platform Engineer |

<!-- training-showcase:end -->

## What you need

- A free GitHub account, and a free GitLab.com account for Level 3
- One coding agent: [Claude Code, Codex, GitHub Copilot, Gemini CLI or Cursor](coding-agents.md). Claude Code is the reference of the screenshots, and every lab works with the others. Some agents have a free tier
- Node.js, Git and `uv`, which Lab 1.1 installs and checks for you
- Level 3 also uses the free tiers of Grafana Cloud and Google AI Studio

## How it works

1. **Fork** the [training repository](https://github.com/oxsecurity/megalinter-training). Your agent prepares the fork for you in Lab 1.2, so MegaLinter is set up on a clean copy of the practice code
2. **Follow the labs.** Each step is a prompt for your coding agent, or a click in GitHub or GitLab. You never type commands: they appear only in collapsed "Under the hood" blocks, to show what your agent ran
3. **Check your work.** Each lab ends with a check, which your agent runs for you
4. **Claim your badge** by opening an issue in the training repository. A GitHub Actions workflow audits your public repositories, then publishes your badge, with an optional link to your LinkedIn profile

A badge shows that your repositories are in the state the level asks for. It is not a certification.

## Related

- [MegaLinter for coding agents](agentic-engineering.md)
- [Skills and sub-agents](coding-agents.md)
- [Native mode (without Docker)](install-native.md)
- [Quick start](quick-start.md)
