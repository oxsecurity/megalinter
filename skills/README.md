# MegaLinter skills for coding agents

Skills that make [MegaLinter](https://megalinter.io/) easy to drive from any coding agent (Claude Code, Cursor CLI, GitHub Copilot CLI, Codex, Antigravity, OpenCode...).

## Installation

### As an agent plugin (recommended)

A single command installs the four skills and the three sub-agents together, and keeps them updated.

| Platform                 | Install                                                                                                    |
|:-------------------------|:-----------------------------------------------------------------------------------------------------------|
| Claude Code              | `/plugin marketplace add oxsecurity/megalinter` then `/plugin install megalinter@megalinter`               |
| Cursor                   | Add `https://github.com/oxsecurity/megalinter` from **Customize → Plugins**, then install **MegaLinter**   |
| GitHub Copilot           | `copilot plugin marketplace add oxsecurity/megalinter` then `copilot plugin install megalinter@megalinter` |
| Codex                    | `codex plugin marketplace add oxsecurity/megalinter`, then install from the `/plugins` browser             |
| Gemini CLI / Antigravity | `gemini extensions install https://github.com/oxsecurity/megalinter`                                       |

The sub-agents ship with the plugin on Claude Code, Cursor and GitHub Copilot. Some platforms list them under a
namespaced name (`megalinter:megalinter-fixer`), others under the bare one (`megalinter-fixer`). The other platforms
install the skills only, which degrade gracefully to inline execution.

### As skills

With **Claude Code** (the skills are copied directly into `.claude/skills/`):

```bash
npx skills add oxsecurity/megalinter/skills -s '*' -a claude-code -y
```

With **another coding agent**, replace `claude-code` with your agent's identifier (`cursor`, `github-copilot`, `codex`, `antigravity`, `opencode`... full list in the [skills CLI documentation](https://github.com/vercel-labs/skills#supported-agents)) — or let the CLI **detect your installed agents** and install the skills for all of them at once:

```bash
npx skills add oxsecurity/megalinter/skills -s '*' -y --copy
```

To update already installed skills to the latest version:

```bash
npx skills update megalinter megalinter-setup megalinter-check megalinter-fix -y
```

`megalinter-setup` runs this for you in upgrade mode, and also refreshes the sub-agent definitions it installed —
those live in your agents folder and are not touched by `skills update`.

Plugin installations are updated by the platform instead (`/plugin update megalinter@megalinter` on Claude
Code), which refreshes the skills and the sub-agents together.

## Skills

| Skill                                         | Purpose                                                                                                                                                                                                                                                                                                                                                                                     |
|:----------------------------------------------|:--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [megalinter](megalinter/SKILL.md)             | Entry point: detects the repository state and orchestrates setup, check and fix in a loop until the repository is clean                                                                                                                                                                                                                                                                     |
| [megalinter-setup](megalinter-setup/SKILL.md) | Install or upgrade MegaLinter on a repository with `npx mega-linter-runner --install` / `--upgrade`, choose where MegaLinter runs (CI, native without Docker, or both) and the linters to run natively (`--native-setup`, beta), and scaffold a [custom flavor](https://megalinter.io/beta/custom-flavors/) repository or create a [plugin](https://megalinter.io/beta/plugins/) on request |
| [megalinter-check](megalinter-check/SKILL.md) | Collect lint errors: watch a running CI job (GitHub, GitLab, Azure, Bitbucket) or run MegaLinter locally: natively when `NATIVE_LINTERS` is set (seconds per run), otherwise with docker or podman                                                                                                                                                                                          |
| [megalinter-fix](megalinter-fix/SKILL.md)     | Fix the collected errors using per-linter fix guides, make exceptions for false positives, and, during the setup only, accept today's remaining errors as debt with per-linter thresholds (never for security linters)                                                                                                                                                                      |

## Sub-agents optimization

The skills are agent-agnostic but optimized for platforms supporting sub-agents (Claude Code, OpenCode, GitHub Copilot custom agents, Codex...):

- The plugin ships three sub-agent definitions (Claude Code, Cursor, GitHub Copilot); with a skills installation, `megalinter-setup` copies them into your platform's agents folder (e.g. `.claude/agents/`, `.opencode/agent/`, `.github/agents/`)
- `megalinter-watcher` (low-cost model) watches CI jobs and returns only the relevant error excerpts
- `megalinter-runner` (low-cost model) runs MegaLinter locally and digests the reports
- `megalinter-fixer` fixes the errors of one linter, so several linters can be fixed in parallel

On agents without sub-agent support, every skill degrades gracefully to inline execution.

## Performance suggestions

`megalinter-check` always collects per-linter elapsed times: when a linter is unusually slow (over 30 seconds or 25% of the run), it reports speed improvement suggestions from its `performance.md` playbook (DB caching for security scanners, targeted exclusions, flavor selection, diff-only CI linting...) — even when nothing is failing. Suggestions are never applied without user agreement.

## Custom flavors

`megalinter-setup` can also scaffold and maintain a [custom flavor](https://megalinter.io/beta/custom-flavors/)
repository — your own MegaLinter image containing only the linters you need, so runs start faster.
Ask for it explicitly ("create a custom flavor") and the skill loads its `custom-flavor.md` guide, which first looks
for a flavor you already own or administer (reusing or extending one beats maintaining two), then creates the
repository and runs the generator. It also covers publishing (including the optional, and deliberately not required,
`PAT_TOKEN`), AGPL-3.0 obligations, consuming the published image, and keeping the flavor in sync with new
MegaLinter releases.

## Plugins

`megalinter-setup` can also create a [MegaLinter plugin](https://megalinter.io/beta/plugins/#create-your-own-plugin):
a linter that MegaLinter does not embed, or a script checking the rules of your own project.
Ask for it explicitly ("create a MegaLinter plugin for ...") and the skill loads its `plugin.md` guide: it writes the
descriptor, tests it with MegaLinter on good and bad files, enables it in your repository and, if you want, publishes it
and proposes it for the plugins catalog.

## Safety rules

- Fixes are applied automatically only when safe; ambiguous cases are asked to the user
- A rule exception for a false positive always requires user confirmation
- Disabling a linter, making it non-blocking and accepting errors as debt (`<LINTER_KEY>_DISABLE_ERRORS_IF_LESS_THAN` set to the current count plus one) are offered **only while MegaLinter is being set up** (install or upgrade, or MegaLinter not on the default branch yet), always with user confirmation; accepting errors is never proposed for security linters. Afterwards errors are fixed, not bypassed; `megalinter-check` proposes lowering the thresholds as errors get fixed
- Commits are never pushed to the default branch (`main`/`master`)
- Force-push is never used. When the MegaLinter CI job pushed its own `[MegaLinter] Apply linters fixes` commit, `megalinter-check` pulls it and pushes an empty commit, which re-triggers the CI checks that a token-authored push does not trigger (on the default branch, the user is asked first)

## Maintenance

The per-linter fix guides in `megalinter-fix/linters/` contain a block generated from the
[YAML linter descriptors](https://github.com/oxsecurity/megalinter/tree/main/megalinter/descriptors)
by `.automation/build.py` (between `generated-descriptor-info` markers, refreshed by automated workflows)
and hand-maintained fix instructions below the markers.

The agent plugin manifests live at the repository root (`plugin.json`, `.claude-plugin/`, `.codex-plugin/`,
`.cursor-plugin/`, `.agents/`, `gemini-extension.json`). `plugin.json` is the single source of truth for the plugin
identity and version; `.automation/agent_plugin_manifests.py` mirrors it into the others and
`.automation/validate_agent_plugins.py` checks them in CI.
