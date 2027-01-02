---
title: Use MegaLinter with coding agents
description: Setup, run and fix MegaLinter errors from Claude Code, Cursor, GitHub Copilot CLI, Codex, Gemini CLI, Antigravity, OpenCode and other coding agents, with token-efficient sub-agents orchestration
---
<!-- markdownlint-disable MD013 -->

# Coding Agents

Coding agents write code faster than anyone can review it: linters give them deterministic feedback they can not argue with, and catch what they slip in (secrets, vulnerable dependencies, insecure defaults). MegaLinter checks your agent's changes in seconds, guides its fixes, and checks every pull request again in CI. Why it matters and the recommended setup: [MegaLinter for coding agents](agentic-engineering.md).

MegaLinter works hand in hand with your coding agent:

[<img src="https://github.com/oxsecurity/megalinter/blob/main/docs/assets/icons/agents/claude.png?raw=true" alt="Claude Code" height="40" style="height:40px">](https://claude.com/product/claude-code)
[<img src="https://github.com/oxsecurity/megalinter/blob/main/docs/assets/icons/agents/cursor.png?raw=true" alt="Cursor" height="40" style="height:40px">](https://cursor.com)
[<img src="https://github.com/oxsecurity/megalinter/blob/main/docs/assets/icons/agents/github-copilot.png?raw=true" alt="GitHub Copilot CLI" height="40" style="height:40px">](https://github.com/features/copilot)
[<img src="https://github.com/oxsecurity/megalinter/blob/main/docs/assets/icons/agents/codex.png?raw=true" alt="Codex" height="40" style="height:40px">](https://openai.com/codex/)
[<img src="https://github.com/oxsecurity/megalinter/blob/main/docs/assets/icons/agents/antigravity.png?raw=true" alt="Antigravity" height="40" style="height:40px">](https://antigravity.google/)
[<img src="https://github.com/oxsecurity/megalinter/blob/main/docs/assets/icons/agents/opencode.png?raw=true" alt="OpenCode" height="40" style="height:40px">](https://opencode.ai)
[<img src="https://github.com/oxsecurity/megalinter/blob/main/docs/assets/icons/agents/gemini-cli.png?raw=true" alt="Gemini CLI" height="40" style="height:40px">](https://github.com/google-gemini/gemini-cli)
[<img src="https://github.com/oxsecurity/megalinter/blob/main/docs/assets/icons/agents/windsurf.png?raw=true" alt="Windsurf" height="40" style="height:40px">](https://windsurf.com)
[<img src="https://github.com/oxsecurity/megalinter/blob/main/docs/assets/icons/agents/cline.png?raw=true" alt="Cline" height="40" style="height:40px">](https://cline.bot)
[<img src="https://github.com/oxsecurity/megalinter/blob/main/docs/assets/icons/agents/roo-code.png?raw=true" alt="Roo Code" height="40" style="height:40px">](https://roocode.com)
[<img src="https://github.com/oxsecurity/megalinter/blob/main/docs/assets/icons/agents/kilo-code.png?raw=true" alt="Kilo Code" height="40" style="height:40px">](https://kilocode.ai)
[<img src="https://github.com/oxsecurity/megalinter/blob/main/docs/assets/icons/agents/amp.png?raw=true" alt="Amp" height="40" style="height:40px">](https://ampcode.com)
[<img src="https://github.com/oxsecurity/megalinter/blob/main/docs/assets/icons/agents/goose.png?raw=true" alt="Goose" height="40" style="height:40px">](https://block.github.io/goose/)
[<img src="https://github.com/oxsecurity/megalinter/blob/main/docs/assets/icons/agents/openhands.png?raw=true" alt="OpenHands" height="40" style="height:40px">](https://www.all-hands.dev)
[<img src="https://github.com/oxsecurity/megalinter/blob/main/docs/assets/icons/agents/qwen-code.png?raw=true" alt="Qwen Code" height="40" style="height:40px">](https://github.com/QwenLM/qwen-code)

## Get started

### As a plugin (recommended)

One command installs the four [MegaLinter agent skills](https://github.com/oxsecurity/megalinter/tree/main/skills) and the three sub-agents together, and keeps them updated.

With **Claude Code**:

```bash
claude plugin marketplace add oxsecurity/megalinter
claude plugin install megalinter@megalinter
```

In a Claude Code session, the same commands are `/plugin marketplace add oxsecurity/megalinter` then `/plugin install megalinter@megalinter`.

With **another coding agent** (details in [Coding Agents (Plugins)](agent-plugins.md)):

| Coding agent             | Install                                                                                                    |
|:-------------------------|:-----------------------------------------------------------------------------------------------------------|
| Cursor                   | Add `https://github.com/oxsecurity/megalinter` from **Customize → Plugins**, then install **MegaLinter**   |
| GitHub Copilot           | `copilot plugin marketplace add oxsecurity/megalinter` then `copilot plugin install megalinter@megalinter` |
| Codex                    | `codex plugin marketplace add oxsecurity/megalinter`, then install from the `/plugins` browser             |
| Gemini CLI / Antigravity | `gemini extensions install https://github.com/oxsecurity/megalinter`                                       |

The sub-agents ship with the plugin on Claude Code, Cursor and GitHub Copilot. The other coding agents install the skills only, which run the same steps in the main conversation.

### As skills committed in your repository

When your agent has no plugin system, or when you want the skills versioned with your repository, copy them at the root of your repository with the skills CLI.

With **Claude Code** (the skills are copied into `.claude/skills/`):

```bash
npx skills add oxsecurity/megalinter/skills -s '*' -a claude-code -y
```

With **another coding agent**, replace `claude-code` with your agent's identifier (`cursor`, `github-copilot`, `codex`, `antigravity`, `opencode`... full list in the [skills CLI documentation](https://github.com/vercel-labs/skills#supported-agents)) — or let the CLI **detect your installed agents** and install the skills for all of them at once:

```bash
npx skills add oxsecurity/megalinter/skills -s '*' -y --copy
```

Then just talk to your agent:

- _"Setup MegaLinter on this repo"_
- _"Upgrade MegaLinter to the latest version"_
- _"Run MegaLinter and fix the errors"_
- _"Why is the MegaLinter CI job failing? Fix it"_
- _"Make MegaLinter pass without fixing everything today: accept the remaining errors"_

## What the skills do

| Skill                | Role                                                                                                                                                                                                                                                                |
|:---------------------|:--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| **megalinter**       | Entry point: detects the repository state and orchestrates the other skills in a check → fix → re-check loop (3 iterations max)                                                                                                                                     |
| **megalinter-setup** | Installs or upgrades MegaLinter using `npx mega-linter-runner --install` (non-interactive), then refines `.mega-linter.yml`. Offers native mode, also during an upgrade                                                                                             |
| **megalinter-check** | Collects errors: watches a MegaLinter CI job (GitHub Actions, GitLab CI, Azure Pipelines, Bitbucket Pipelines) or runs MegaLinter locally: natively without Docker when `NATIVE_LINTERS` is set (seconds per run), otherwise with docker/podman                     |
| **megalinter-fix**   | Fixes errors guided by a per-linter fix guide (one for each linter, loaded only when its linter has errors), asks you before making an exception for a false positive or pushing, and during the setup can accept today's errors as debt with per-linter thresholds |

## Sub-agents orchestration

On agents supporting sub-agents (Claude Code, OpenCode, GitHub Copilot custom agents...), `megalinter-setup` installs three sub-agents that keep large CI logs and linter outputs **out of your main agent's context**, and run on low-cost models when possible:

```mermaid
flowchart TD
    U(["👤 You: <i>run megalinter and fix the errors</i>"]) --> O["🎯 megalinter<br/>(orchestrator skill)"]
    O -->|"no config found"| S["🛠️ megalinter-setup"]
    S -->|"npx mega-linter-runner --install"| CFG[/".mega-linter.yml<br/>+ CI workflow"/]
    O --> C["🔍 megalinter-check"]
    C -->|"watch mode"| W[["👀 megalinter-watcher<br/>sub-agent, low-cost model"]]
    W --> CI[/"CI job logs<br/>GitHub / GitLab / Azure / Bitbucket"/]
    C -->|"local mode"| RUN[["🐳 megalinter-runner<br/>sub-agent, low-cost model"]]
    RUN --> IMG[/"Native linters (NATIVE_LINTERS, seconds)<br/>or the MegaLinter Docker image"/]
    W --> ERR[/"📋 Compact error list<br/>grouped by linter"/]
    RUN --> ERR
    ERR --> F["🔧 megalinter-fix"]
    F -->|"one sub-agent per failing linter,<br/>in parallel"| FX1[["🤖 megalinter-fixer<br/>+ python_ruff fix guide"]]
    F --> FX2[["🤖 megalinter-fixer<br/>+ markdown_markdownlint fix guide"]]
    FX1 --> RES[/"✏️ Fixed files<br/>+ proposed rule disables"/]
    FX2 --> RES
    RES -->|"you confirm disables"| RC["♻️ Targeted re-check<br/>native run, or parallel standalone linter images"]
    RC -->|"errors remain (max 3 loops)"| F
    RC -->|"clean"| DONE(["✅ Commit on a branch<br/>(never on main)"])

    classDef user fill:#e8f5e9,stroke:#2e7d32,stroke-width:2px,color:#1b5e20
    classDef skill fill:#ede7f6,stroke:#5e35b1,stroke-width:2px,color:#311b92
    classDef subagent fill:#e3f2fd,stroke:#1976d2,stroke-width:2px,color:#0d47a1
    classDef artifact fill:#fff8e1,stroke:#f9a825,stroke-width:1px,color:#5d4037
    classDef recheck fill:#e0f2f1,stroke:#00897b,stroke-width:2px,color:#004d40

    class U,DONE user
    class O,S,C,F skill
    class W,RUN,FX1,FX2 subagent
    class CFG,CI,IMG,ERR,RES artifact
    class RC recheck
```

The fix guides combine information generated from the [linter descriptors](https://github.com/oxsecurity/megalinter/tree/main/megalinter/descriptors) (auto-fix support, rules documentation URLs, MegaLinter tuning variables) with curated fix, inline-disable and ignore instructions grounded in each linter's official documentation.

## Accept today's errors, pay them back later

The first MegaLinter run on an existing codebase is rarely green, and you do not have to fix everything before merging the setup. **This is only offered while MegaLinter is being set up**: once the setup pull request is merged, the baseline is frozen, new errors are fixed and not bypassed, and the skills never offer to disable a linter or to add or raise a threshold. Ask _"Make MegaLinter pass without fixing everything today: accept the remaining errors"_, or answer the question `megalinter-setup` asks when the first run is red:

- **megalinter-fix** asks, per linter still in error: fix now, accept the errors as debt, or report without blocking
- Accepted debt is a threshold, `<LINTER_KEY>_DISABLE_ERRORS_IF_LESS_THAN`, set to the current error count plus one: the linter keeps reporting every finding, today's errors do not fail the run, one more does. Each key is written with a comment and explained to you in one line
- `DISABLE_ERRORS_LINTERS` (reports, never blocks) is only proposed for a linter whose count changes without any change of your code, such as `SPELL_LYCHEE`, which checks external websites
- **Security linters are never accepted as debt**: secrets (betterleaks, secretlint, trufflehog, kingfisher), vulnerable dependencies (trivy, grype, osv-scanner), insecure infrastructure (checkov, kubescape) and insecure code (bandit, semgrep, devskim, zizmor) are fixed, or justified one finding at a time
- **megalinter-check** tells you when errors were fixed and a threshold can go down, and proposes the new value, at any time. Thresholds only go down: new code never raises them

## Safety rules

- Safe fixes are applied automatically; ambiguous ones are asked to you
- Disabling a linter, making it non-blocking and accepting errors as debt are only offered while MegaLinter is being set up, always with your confirmation, and accepting errors is never proposed for security linters
- After the setup, a false positive gets the narrowest exception (an inline comment, or a rule in the linter's configuration) with its reason, always with your confirmation
- Commits are never pushed to the default branch

See also the [installation page for coding agents](https://megalinter.io/latest/install-agent-skills/), or install everything at once as an [agent plugin](https://megalinter.io/latest/agent-plugins/).


