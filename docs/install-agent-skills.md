---
title: Install and use MegaLinter with coding agents
description: Setup and drive MegaLinter from Claude Code, Cursor, GitHub Copilot CLI, Codex, OpenCode and other coding agents thanks to MegaLinter agent skills
---
<!-- markdownlint-disable MD013 -->

# Coding agents (skills)

MegaLinter ships [**agent skills**](https://github.com/oxsecurity/megalinter/tree/main/skills) making it easy to drive from coding agents like **Claude Code, Cursor CLI, GitHub Copilot CLI, Codex, Antigravity or OpenCode**.

The [agent plugin](agent-plugins.md) is the recommended way to install them: one command installs the skills and the sub-agents, and keeps them updated. Use the commands below when your agent has no plugin system, or to copy the skills in your repository.

With **Claude Code** (the skills are copied directly into `.claude/skills/`):

```bash
npx skills add oxsecurity/megalinter/skills -s '*' -a claude-code -y
```

With **another coding agent**, replace `claude-code` with your agent's identifier (`cursor`, `github-copilot`, `codex`, `antigravity`, `opencode`... full list in the [skills CLI documentation](https://github.com/vercel-labs/skills#supported-agents)) — or let the CLI **detect your installed agents** and install the skills for all of them at once:

```bash
npx skills add oxsecurity/megalinter/skills -s '*' -y --copy
```

Then just ask your agent to _"setup megalinter"_ or _"run megalinter and fix the errors"_. The skills handle:

- **megalinter-setup**: install or upgrade MegaLinter on the repository (non-interactive `npx mega-linter-runner --install`), or create a [custom flavor](custom-flavors.md) or a [plugin](plugins.md#create-your-own-plugin) on request
- **megalinter-check**: watch MegaLinter CI jobs (GitHub Actions, GitLab CI, Azure Pipelines, Bitbucket Pipelines) or run locally with Docker
- **megalinter-fix**: apply fixes guided by per-linter fix guides, with user confirmation before any exception or push, or, during the setup only, accept today's remaining errors as debt with per-linter thresholds ([details](coding-agents.md#accept-todays-errors-pay-them-back-later))
- **megalinter**: orchestrate the whole check → fix → re-check loop

The skills only call `mega-linter-runner`, never the `megalinter` engine directly, so the machine needs Node.js and Docker (or uv for [native mode](https://megalinter.io/latest/install-native/)), but no Python install.

**megalinter-setup** asks where MegaLinter should run: in CI, natively on your machine, or both (recommended). CI keeps running every active linter, and `NATIVE_LINTERS` only scopes the fast local runs, so keep the slow and whole-repository linters out of it.

```mermaid
flowchart TD
    A["1. Analyze the repository<br/>flavor, CI system, branch"] --> Q{"2. Where should<br/>MegaLinter run?"}
    Q -->|"CI only"| CI["--install<br/>.mega-linter.yml + CI workflow"]
    Q -->|"CI + native<br/>(recommended)"| B1["--install<br/>.mega-linter.yml + CI workflow"]
    B1 --> B2["--native --prerun, confirm the list<br/>then --native-setup KEYS"]
    Q -->|"Native only"| C1["--native --prerun, confirm the list<br/>then --native-setup KEYS<br/>creates .mega-linter.yml if absent"]
    CI --> R1(["CI: every active linter"])
    B2 --> R2(["CI: every active linter<br/>local: the NATIVE_LINTERS subset"])
    C1 --> R3(["local: the NATIVE_LINTERS subset"])
```

On coding agents supporting sub-agents (Claude Code, OpenCode, GitHub Copilot custom agents...), dedicated MegaLinter sub-agents (running on low-cost models) watch CI jobs and digest linter outputs to keep large logs out of your agent's context, and fix several linters in parallel.


