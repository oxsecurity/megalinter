---
title: Install MegaLinter agent plugins
description: Install the MegaLinter skills and sub-agents as a native plugin on Claude Code, Cursor, GitHub Copilot, Codex, Gemini CLI and Antigravity
---
<!-- markdownlint-disable MD013 -->

# Coding Agents (Plugins)

The MegaLinter [agent skills](https://megalinter.io/latest/install-agent-skills/) are also published as an **agent plugin**, so a single command installs all four skills at once, and keeps them updated.

## Claude Code

```bash
/plugin marketplace add oxsecurity/megalinter
/plugin install megalinter@megalinter
```

The three MegaLinter sub-agents are installed with the plugin, so there is nothing else to set up.

## Cursor

Add `https://github.com/oxsecurity/megalinter` as a plugin source from **Customize → Plugins**, then install **MegaLinter**. The sub-agents ship with the plugin.

## GitHub Copilot

```bash
copilot plugin marketplace add oxsecurity/megalinter
copilot plugin install megalinter@megalinter
```

The sub-agents ship with the plugin.

## Codex

```bash
codex plugin marketplace add oxsecurity/megalinter
```

Then install **MegaLinter** from the `/plugins` browser.

## Gemini CLI and Antigravity

```bash
gemini extensions install https://github.com/oxsecurity/megalinter
```

## Other coding agents

Every other agent (Windsurf, Cline, Roo Code, Amp, OpenCode, Goose, OpenHands...) is covered by the [skills installation](https://megalinter.io/latest/install-agent-skills/) with `npx skills add oxsecurity/megalinter/skills`.

Once installed, just ask your agent to _"setup megalinter"_ or _"run megalinter and fix the errors"_.


