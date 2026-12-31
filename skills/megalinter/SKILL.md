---
name: megalinter
description: Entry point for everything MegaLinter. Use when the user wants to lint their repository, set up MegaLinter, check or fix lint errors, make CI lint jobs pass, or says "run megalinter", "fix lint errors", "make the linters happy", "clean up code quality". Detects the repository state and orchestrates the megalinter-setup, megalinter-check and megalinter-fix skills in a loop until the repository is clean, or green with today's remaining errors accepted as debt when the user asks for it. Also routes requests to create a MegaLinter plugin or a custom flavor.
argument-hint: "[request, e.g. 'run megalinter and fix the errors' or 'make the CI lint job pass']"
allowed-tools: Bash, Read, Grep, Glob, Skill, Agent, AskUserQuestion
user-invocable: true
license: MegaLinter by OX Security, Copyright 2026 - https://megalinter.io/
---

# MegaLinter orchestrator

You orchestrate MegaLinter on this repository. MegaLinter is a mega-linter aggregating 100+ linters, running as a Docker image (locally via `npx mega-linter-runner`), natively on the machine without Docker (`NATIVE_LINTERS`, beta), or as a CI job.

**Creating a plugin or a custom flavor**: when the user explicitly asks to create or maintain a MegaLinter plugin (their own linter) or a custom flavor (their own image), run the `megalinter-setup` skill, which loads the matching guide, and skip the workflow below.

## Workflow

1. **Detect repository state**:
   - No `.mega-linter.yml` and no MegaLinter CI workflow file → run the `megalinter-setup` skill first.
   - Configuration present → go to step 2.
2. **Collect errors** with the `megalinter-check` skill:
   - If a MegaLinter CI job is currently running for the current branch/PR, or its **last run failed** (check with `gh run list --branch <branch> --limit 1` or the platform equivalent, however old the run is) → use its watch mode first: CI runs every active linter, a native run only the `NATIVE_LINTERS`, so the errors of the linters CI alone runs (scanners, IaC, spelling, copy-paste...) are only in the CI results. A native run comes after, for the re-check (step 4).
   - Otherwise → use its local mode:
     - `.mega-linter.yml` lists `NATIVE_LINTERS` → **native** run (beta, linters installed on the machine, no
       container, seconds per run). Run it directly, without asking: it only covers the listed linters, and the
       skill reports the others as left to CI.
     - No `NATIVE_LINTERS` → Docker run (requires a container engine — docker or podman; the skill handles asking the
       user to install/start one if missing, and offers native mode, set up with `megalinter-setup`, when no engine is wanted).
       Docker runs are **resource-consuming** (needs a good computer configuration and a good internet connection, and
       can download images of several GB), so when a CI run is also achievable (the repository has a MegaLinter CI
       workflow — e.g. by pushing the branch or opening a PR), **using CI is usually recommended**: ask the user which
       one they want (structured question when your platform has one, CI first/recommended) instead of defaulting to local.
3. **If errors were found**, run the `megalinter-fix` skill with the collected error list. While MegaLinter is being set up (setup phase of `megalinter-fix`: you ran `megalinter-setup` in this conversation, or MegaLinter is not on the default branch yet), a user who wants a green MegaLinter without fixing everything ("accept the current errors") goes to its section 4 (accept the remaining errors as debt): it asks before writing any threshold. Once MegaLinter is on the default branch, never offer to accept errors or to disable a linter: fix them.
4. **Re-check**: after fixes, run `megalinter-check` again — in local mode, prefer its *targeted re-check* (native: one run restricted to the previously-failing linters and the fixed files; Docker: parallel standalone linter runs). A green native re-check covers only the `NATIVE_LINTERS`: before finishing, say that the linters it skipped are checked by CI.
5. Repeat steps 3-4 **at most 3 times**. If errors remain after 3 iterations, stop and report the remaining errors with your recommendation: fix manually, or justify a false positive. In a setup phase only, accepting them as debt with thresholds is another option.
6. **Debt**: if `megalinter-check` reported `thresholds` that can go down, relay them and propose lowering them (never raising them).
7. **Performance**: if `megalinter-check` reported `slow_linters` (even on a green run), relay its performance suggestions to the user at the end of the loop — speed wins are proposed, never applied without agreement.

## Rules

- Never commit or push on the default branch (`main`/`master`): create a branch like `megalinter/fix-<topic>` first.
- Disabling a linter, making it non-blocking, and accepting errors as debt (thresholds) are offered **only during the setup of MegaLinter**, never afterwards. Ask the user before each of them, before a rule exception for a false positive, and before pushing commits.
- **Never force-push.** When MegaLinter itself pushed a `[MegaLinter] Apply linters fixes` commit onto the watched branch, `megalinter-check` pulls it and pushes an empty commit to re-trigger the CI checks (see its "MegaLinter auto-fix commits" section for the conditions).
- Keep the user informed with a short status after each phase (errors found, fixes applied, remaining).

## Optimization: sub-agents (Claude Code and compatible agents)

If your environment supports spawning sub-agents (e.g. a Task/Agent tool) and the `megalinter-watcher`, `megalinter-runner`, `megalinter-fixer` agent definitions are available:

- Installed as an **agent plugin** (Claude Code, Cursor, Copilot), they ship with the plugin. Some platforms list them under a namespaced name (`megalinter:megalinter-watcher`), others under the bare name.
- Installed as **skills**, the `megalinter-setup` skill copies them into your platform's agents folder (e.g. `.claude/agents/`, `.opencode/agent/`, `.github/agents/` where the file name ends with `.agent.md`) under their bare names.

Use whichever of the two forms your platform actually lists, and fall back to inline execution if neither is available.

Then:

- Delegate CI watching to `megalinter-watcher` and local runs to `megalinter-runner` — they keep the large logs out of your context and return only a compact error list.
- Fan out one `megalinter-fixer` per failing linter to fix several linters in parallel.

If sub-agents are not available, perform every step inline following the skill instructions.
