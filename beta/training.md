---
title: Free MegaLinter training
description: A free hands-on course to embed MegaLinter in the delivery of an existing repository with your coding agent, in CI and in native mode, with a badge per level. 28 labs in English, French and Spanish
---
<!-- markdownlint-disable MD013 -->

# Free MegaLinter training

Learn to **embed MegaLinter in the way an existing repository is delivered**: your coding agent writes the change, MegaLinter answers it natively on your machine in seconds, and CI is the gate of every pull request. The course is free and open source, like MegaLinter, and it is available in English, French and Spanish.

You play a new engineer at OX Security. A fictional hackathon prototype called Patchwork won, and it has to become maintainable: your first mission is to set MegaLinter up on it, in CI and on your machine, then tune the setup, then learn the advanced features: a shared configuration, plugins, a custom flavor, a legacy codebase. The story and the code are fictional.

[Start the course](https://oxsecurity.github.io/megalinter-training/){ .md-button .md-button--primary }

## What you will do

Each level earns a badge:

<p align="center">
  <a href="https://oxsecurity.github.io/megalinter-training/badges/"><img src="https://oxsecurity.github.io/megalinter-training/assets/badges/level-1.svg" alt="MegaLinter Setup Basics badge, level 1" width="200" class="off-glb"></a>
  <a href="https://oxsecurity.github.io/megalinter-training/badges/"><img src="https://oxsecurity.github.io/megalinter-training/assets/badges/level-2.svg" alt="MegaLinter Setup Expert badge, level 2" width="200" class="off-glb"></a>
  <a href="https://oxsecurity.github.io/megalinter-training/badges/"><img src="https://oxsecurity.github.io/megalinter-training/assets/badges/level-3.svg" alt="MegaLinter Platform Engineer badge, level 3" width="200" class="off-glb"></a>
</p>

<!-- training-showcase:start -->

| Level                                    | Labs | Time         | You learn to                                                                                                                                                           | Badge                        |
|:-----------------------------------------|-----:|:-------------|:-----------------------------------------------------------------------------------------------------------------------------------------------------------------------|:-----------------------------|
| **1. Embed MegaLinter in your delivery** |    6 | about 1 h 35 | Set MegaLinter up in CI and natively on an existing repository, reach a green baseline, and make every agent check its own work                                        | MegaLinter Setup Basics      |
| **2. Tune the setup**                    |   13 | about 4 h 55 | Tune the native runs and the CI job, exclude what is not yours, configure instead of disabling, handle secrets, auto-fix, git hooks, reports, AI suggestions, upgrades | MegaLinter Setup Expert      |
| **3. Advanced usages**                   |    9 | about 5 h 20 | Share one configuration across repositories, write a plugin, build a custom flavor, send results to Grafana, roll out on a legacy codebase                             | MegaLinter Platform Engineer |

<!-- training-showcase:end -->

## What you need

- A free GitHub account
- One coding agent: [Claude Code, Codex, GitHub Copilot, Gemini CLI or Cursor](coding-agents.md). Claude Code is the reference of the screenshots, and every lab works with the others. Some agents have a free tier
- Node.js, Git and `uv`, which Lab 1.1 installs and checks for you
- The free tiers of Google AI Studio (Level 2) and Grafana Cloud (Level 3)

## How it works

1. **Fork** the [training repository](https://github.com/oxsecurity/megalinter-training). Your agent prepares the fork for you in Lab 1.2, so MegaLinter is set up on a clean copy of the practice code
2. **Follow the labs.** Each step is a prompt for your coding agent, or a click in GitHub. You never type commands: they appear only in collapsed "Under the hood" blocks, to show what your agent ran
3. **Check your work.** Each lab ends with a check, which your agent runs for you
4. **Claim your badge** by opening an issue in the training repository. A GitHub Actions workflow audits your public repositories, then publishes your badge, with an optional link to your LinkedIn profile

A badge shows that your repositories are in the state the level asks for. It is not a certification.

## Related

- [MegaLinter for coding agents](agentic-engineering.md)
- [Skills and sub-agents](coding-agents.md)
- [Native mode (without Docker)](install-native.md)
- [Quick start](quick-start.md)
