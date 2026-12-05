# Training e2e report, 2026-12-05, Level 1 with Claude Code

Course commit: `f56e218` (oxsecurity/megalinter-training `main`, deployed site). Fixes on branch
`e2e/level-1-fixes`, in [megalinter-training#3](https://github.com/oxsecurity/megalinter-training/pull/3).
MegaLinter commit: plugin cloned from oxsecurity/megalinter `main` at `1fd0df7` (plugin 1.0.51);
runner `mega-linter-runner@beta` = `10.2.1-beta202612051018.0`; CI image `oxsecurity/megalinter@beta`.
MegaLinter version taught: `beta` (v11). Agent: Claude Code 2.1.336, headless (`claude -p`), Windows 11 +
Git Bash, Node 24.11.1. Fork: `nvuillam/megalinter-training` (throwaway, public, **still exists**: the
token has no `delete_repo` scope). Wall clock: 13:34 to 15:10, about 1 h 36 min, for 23 agent sessions
(about $8.40 of agent cost).

## Result

| Lab                                            | Agent                      | Fidelity                                                         | Status | Findings                                                                                                                                                                                                                                               |
|------------------------------------------------|----------------------------|------------------------------------------------------------------|--------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| 1.1 Install your agent and the plugin          | Claude Code                | F1 installs, F3 prompts and check                                | FIXED  | Course check printed "All checks pass for **undefined**" on one lab (fixed); the `/latest/` links to v11 pages 404 (fixed); install command and Node version wording are minor                                                                         |
| 1.2 Fork the training and meet Patchwork       | Claude Code                | F2 fork, Actions and init re-run; F3 init prompt, tour and check | FIXED  | `init` waited forever on a fork with scheduled workflows (fixed); `init` pushed before the rename of `main` finished, and a re-run hit a 404 (fixed); the agent ran `init` in the background and told the learner to click a banner already clicked    |
| 1.3 Let your agent set MegaLinter up           | Claude Code (walked twice) | F3                                                               | FIXED  | Unprepared pre-commit question (fixed); uv TLS error (fixed in the lab, environment-specific); first native run silently auto-fixes files (explained); the skill used the maintainer's linked runner on attempt 1 (MegaLinter-side)                    |
| 1.4 Read the report and reach a green baseline | Claude Code                | F3, merge at F2                                                  | FIXED  | Check rejected a correct fix of the duplicated YAML key (fixed); two zizmor failures in CI not prepared (fixed); the agent pinned `oxsecurity/megalinter@beta` to a SHA; native JAVASCRIPT_ES crash (MegaLinter-side); unseeded pyright/ty/trivy noise |
| 1.5 Capstone: protect main and ship green      | Claude Code                | F2 ruleset and merge; F3 feature, check and claim                | FIXED  | `claim` crashed on exit on Windows (fixed); the published check fails 1.4 until `688cda0` ships; red-check "grey button" not exercised                                                                                                                 |

Level 1 end state: PR #1 (setup) and PR #2 (feature) merged green in the fork, ruleset `main` requires
`MegaLinter`, and `check --level 1` passes for all five labs **with the fixed CLI**. With the published CLI,
Lab 1.4 fails (see finding 1.4-a).

## Findings

### Lab 1.1

- **1.1-a (FIXED, `b802cc8`)**: `check --lab 1.1` ended with "All checks pass for **undefined**": the
  summary line expects a level. It now says "Lab 1.1 passes."
- **1.1-b (FIXED, `2b0b3bd`)**: the links to `megalinter.io/latest/agentic-engineering/` and
  `/latest/install-native/` 404, as these pages exist only in the v11 beta docs. Links in Labs 1.1, 1.3, 2.2,
  2.8 and 3.11 (en, fr, es) now point to `/beta/`, and `check-links.mjs` checks the `beta` channel too.
  To revert to `/latest/` when v11 is released.
- **1.1-c (not fixed, minor)**: the lab installs Claude Code with `npm install -g @anthropic-ai/claude-code`,
  and asks for Node "22 or later" while the course package says `engines >=20`.
- **1.1-d (FIXED, `1f226c4`)**: on Node 24, the tool checks printed a `DEP0190` deprecation warning
  (arguments next to `shell: true`).

### Lab 1.2

- **1.2-a (FIXED, `9d85287`)**: `init` waits for Actions to be on, and decided "off" as long as any
  workflow was not `active`. In a fork, scheduled workflows stay `disabled_fork` after Actions is on, so
  `init` waited forever. It now waits for one `active` workflow.
- **1.2-b (FIXED, `a4de7cc`)**: `init` renames `main` to `course` through the API (asynchronous) and pushed
  Patchwork to `main` immediately: the push raced the rename. A re-run after an interruption then hit a
  404 on the rename. `init` now waits (up to 2 min, polling `git ls-remote`, since `GET /branches/main`
  follows the rename redirect) and skips the rename when `course` exists.
- **1.2-c (not fixed, agent behavior)**: the agent started `init` as a background task, then told the
  learner to click the Actions banner they had already clicked in step 2.
- **1.2-d (harness)**: `gh repo fork` copies every branch, the web form copies `main` only. Fixed in
  `reset-fork.sh` (`--default-branch-only`).

### Lab 1.3

- **1.3-a (FIXED, `ac25b80`)**: the setup skill asks about pre-commit hooks; the lab did not say what to
  answer. New bullet: "no hooks for now, Lab 2.8".
- **1.3-b (FIXED, `ac25b80`)**: behind TLS inspection, uv fails with `invalid peer certificate:
  UnknownIssuer`; the doctor did not suggest anything. New "If it goes wrong" bullet: `UV_NATIVE_TLS=true`.
  Environment-specific, but common in companies.
- **1.3-c (FIXED, `ac25b80`, `b38d8fc`)**: the first native run applies `APPLY_FIXES: all` (installer
  `--fix`): ruff removes `import os`, black/shfmt/prettier reformat, jsonlint trailing comma is fixed,
  eslint rewrites `eslint.config.js`. The learner sees modified files nobody announced. Step 2 now explains
  them and says Lab 1.4 commits them. The "Under the hood" command now shows `--release beta --fix`.
- **1.3-d (MegaLinter-side, see below)**: on attempt 1, the skill used the `mega-linter-runner` found on
  PATH, the maintainer's `npm link` to a MegaLinter checkout (10.2.0), not `@beta`. Attempt 2 hid it.
- **1.3-e (agent variance)**: attempt 1 asked before writing `NATIVE_LINTERS`; attempt 2 wrote it without
  asking. The step 4 commit contained only the setup files, the auto-fixed files stayed uncommitted until
  Lab 1.4 (now what the lab says).
- **1.3-f (observed)**: PR #1 red with the MegaLinter comment, as the lab says. `check --lab 1.3` fails
  before the merge, as the lab says. `mega-linter-report.json` was written natively (bug #9757 not hit; CI
  does not enable the JSON reporter).

### Lab 1.4

- **1.4-a (FIXED, `688cda0`)**: the seed `p1-yamllint-duplicate-key` used the marker `timeout: 60` (indented), the
  second occurrence. The agent removed `timeout: 30` and kept 60 (the value YAML actually used): yamllint
  passed, CI was green, and `check --lab 1.4` answered "The baseline is green, but not by fixing what was
  real". The marker is now the duplicated block (`timeout: 30` / `max_suggestions: 3` / `timeout: 60`),
  gone whichever line is removed. Re-walked: `check --lab 1.4` and `check --level 1` pass.
- **1.4-b (FIXED, `b944b26`)**: CI failed on ACTION_ZIZMOR with `401 Unauthorized` (online audits need
  `ACTION_ZIZMOR_UNSECURED_ENV_VARIABLES: [GITHUB_TOKEN]`), then on `unpinned-uses` in the generated
  workflow. The agent pinned every action, `oxsecurity/megalinter@beta` included, to a SHA: that freezes
  the beta the course follows. Two "If it goes wrong" bullets now prepare both, and keep `@beta` with a
  `zizmor.yml` `ref-pin` policy for `oxsecurity/*`. Not re-walked.
- **1.4-c (not fixed)**: CI also failed on findings no seed plans: pyright and ty (unresolved `patchwork`
  imports from `api/tests`, the agent added `pyproject.toml` path settings), trivy (no `HEALTHCHECK`,
  agent added `HEALTHCHECK NONE`), JAVASCRIPT_ES (`require`/`module` undefined in `eslint.config.js`),
  dependency CVEs (osv-scanner and trivy on `requests`/`certifi`/`idna`, time-dependent), cspell words of
  the generated workflow. It took 4 commits (`ca16a71`, `e7ee9f0`, `d587d86`, `e4de2d1`) to get 41 linters
  green. Proposal: a `pyproject.toml` with the pyright/ty paths in the start state, or seeds and lab text
  for them.
- **1.4-d (not fixed)**: hadolint `DL3008`, one of the "two cases to think about" of step 3, disappeared
  because the agent removed the `curl` apt layer when fixing `CKV_DOCKER_3`. The lab case can vanish.
- **1.4-e (observed)**: the agent committed in step 2 without being asked; asserts in tests kept, B101
  skipped for tests in `.bandit.yml` with a comment; the agent asked about checkov `CKV_DOCKER_3` (expected
  by step 3; answered "Fix it": non-root user). It also fixed an XSS (`innerHTML` with PR titles) no
  linter reported. No linter or rule disabled, no inline suppression.
- **1.4-f (seeds never verified on beta)**: SQL_SQLFLUFF never fires (active only with a `.sqlfluff`; the
  start state has none); TYPESCRIPT_PRETTIER never fires (needs `TYPESCRIPT_DEFAULT_STYLE=prettier`); jsonlint
  trailing comma, ruff/flake8/pylint `import os`, black and shfmt seeds are fixed by `APPLY_FIXES` before
  their linters report. `seeds-check` runs with `APPLY_FIXES=none` and no installer config (not the
  learner's state), and its latest upstream run failed on every start state with no
  `mega-linter-report.json` (bug #9757).

### Lab 1.5

- **1.5-a (FIXED, `1f226c4`)**: `claim --level 1` printed the right link, then Node aborted with
  `Assertion failed: !(handle->flags & UV_HANDLE_CLOSING)` and exit code 9 (127 in Git Bash): the CLI
  called `process.exit()` while fetch closed its sockets. The agent told the learner "it looks like a
  Windows crash". Now `process.exitCode`; re-walked: exit 0 three times out of three, failing checks
  still exit 1. The hint also prints the full `npx -y github:... check --level 1` command.
- **1.5-b (observed)**: with the published CLI, `check --level 1` fails Lab 1.4 (finding 1.4-a) and the
  agent proposed to change `timeout` back to 30 in a new pull request: a correct learner would be pushed
  into a pointless change until `688cda0` ships.
- **1.5-c (not fixed, not hit)**: after the merge click of Lab 1.4, the learner's local `main` is behind.
  The feature agent branched from `setup-megalinter` (up to date) so it worked; an agent branching from
  the stale local `main` would lose the whole setup. Proposal: "Before you start: ask your agent to update
  main".
- **1.5-d (observed)**: the native check auto-fixed 9 untouched files (CRLF to LF only); the agent saw it
  and restored them. PR #2 (3 files, test added, `pytest` 3 passed, verified by me) green on both runs,
  merged at `633c65a`. The ruleset (created at F2) is reported by `GET /rules/branches/main`.

### Permission denials (harness)

Every denial came from commands a learner would approve: compound commands (`cd ... && env X=1 cmd`,
heredocs), `python -m pytest`, `hadolint` called directly, PowerShell pipelines. None blocked a lab;
the agents found another way.

## Fixed in this run

Branch `e2e/level-1-fixes`, rebased on the course `main` and opened as
[megalinter-training#3](https://github.com/oxsecurity/megalinter-training/pull/3); `npm run check` and
`npm test` (17/17) pass:

| Commit    | Change                                                                           |
|-----------|----------------------------------------------------------------------------------|
| `0ecba2f` | Make the lab template test pass on a Windows checkout (CRLF)                     |
| `b802cc8` | Say which lab passed when the course check runs on one lab (1.1-a)               |
| `2b0b3bd` | Link the v11 documentation pages on the beta site until v11 is released (1.1-b)  |
| `9d85287` | Let init see that Actions is on in a fork that has scheduled workflows (1.2-a)   |
| `a4de7cc` | Make init wait for the rename of main, and resume after an interruption (1.2-b)  |
| `ac25b80` | Lab 1.3: pre-commit question, uv certificate error, first auto-fixes (1.3-a/b/c) |
| `b38d8fc` | Lab 1.3: the first auto-fixes are committed in Lab 1.4 (1.3-c)                   |
| `688cda0` | Accept either value when the duplicated timeout key of Lab 1.4 is fixed (1.4-a)  |
| `b944b26` | Lab 1.4: prepare the two zizmor failures of the generated workflow (1.4-b)       |
| `1f226c4` | Let the course CLI exit cleanly on Windows (1.5-a, 1.1-d)                        |

Re-walked after the fix: `b802cc8`, `688cda0`, `1f226c4` (course CLI run in the learner clone);
`9d85287`, `a4de7cc` at F2 only (the learner command `npx -y github:...` fetches the unfixed `main`, so
init was re-run from the worktree). The lab-text fixes (`ac25b80`, `b38d8fc`, `b944b26`, `2b0b3bd`)
change guidance around the prompts, not the prompts, and were not re-walked by a fresh agent. fr and es
are mirrored and restamped, not walked.

## Not fixed, and why

- **MegaLinter-side** (not ours to fix here, described precisely), filed as
  [#9759](https://github.com/oxsecurity/megalinter/issues/9759) (native JAVASCRIPT_ES),
  [#9760](https://github.com/oxsecurity/megalinter/issues/9760) (generated workflow) and
  [#9761](https://github.com/oxsecurity/megalinter/issues/9761) (setup skill, doctor, line endings, watcher):
  - **Runner choice**, `skills/megalinter-setup/SKILL.md` line 165: "use `mega-linter-runner` from PATH
    when its `--help` lists `--native-setup`". A maintainer's `npm link`ed runner (or any old global
    one patched later) wins over `@beta`. Proposal: while native mode is beta, always
    `npx mega-linter-runner@beta`, or require `--version` to be a beta at least the plugin's minimum.
  - **zizmor 401 in the generated workflow**: `ACTION_ZIZMOR` fails on its `ref-confusion` online audit
    with `401 Unauthorized`; the `ACTION_ZIZMOR_ERROR_GITHUB_API_UNREACHABLE` guidance appears, but every
    new GitHub Actions install is red on it. Proposal: `mega-linter-runner --install --setup-ci
    gitHubActions` writes `ACTION_ZIZMOR_UNSECURED_ENV_VARIABLES: [GITHUB_TOKEN]` in `.mega-linter.yml`,
    or the zizmor descriptor runs `--offline` when no token is whitelisted.
  - **Generated workflow fails MegaLinter itself**,
    `mega-linter-runner/generators/mega-linter/templates/mega-linter.yml`: zizmor `unpinned-uses` (5
    `uses:`), yamllint `truthy` on `on:` (line 8), cspell words. Proposal: SHA-pinned actions with version
    comments (renovate-friendly), a `zizmor.yml` `ref-pin` policy for `oxsecurity/*`, a
    `# yamllint disable-line rule:truthy` on `on:`.
  - **Native JAVASCRIPT_ES crash**: Patchwork's `eslint.config.js` (CommonJS) requires
    `@typescript-eslint/parser`. In Docker it resolves from the shared `/node-deps`; natively each linter
    has its own `node_modules`, and JAVASCRIPT_ES
    (`megalinter/descriptors/javascript.megalinter-descriptor.yml`, npm list lines 246-256) has no
    `typescript-eslint`, so every native run from Lab 1.3 on reports "Cannot find module
    '@typescript-eslint/parser'". TYPESCRIPT_ES has it and works. Proposal: add `typescript-eslint` to
    JAVASCRIPT_ES `native_install.packages` (Docker untouched).
  - **Silent first auto-fix**: `--native-setup` ends with a native lint that applies `APPLY_FIXES`; the
    setup skill does not tell the user files were modified. Proposal: the skill shows `git status` after
    the first run and says which fixes were applied.
  - **CRLF churn on Windows**: native fixers (prettier, shfmt, yamllint fixers...) rewrite CRLF working
    copies to LF, so `git status` lists files with no content change (9 files in Lab 1.5). Proposal:
    do not report or keep a fix whose only change is line endings, or honor `core.autocrlf`.
  - **Doctor and TLS**: the doctor did not recognize uv's `invalid peer certificate: UnknownIssuer`.
    Proposal: suggest `UV_NATIVE_TLS=true` (and `NODE_EXTRA_CA_CERTS` for npm) on that error.
  - **Watcher sub-agent**: `megalinter-watcher` uses shell `for`/`sleep` loops that need extra approvals
    (denied headless). Proposal: one `gh run watch <id> --exit-status` per run.
  - Bug #9757 (`ignore_for_flavor_suggestions`): not hit in this run (native JSON report written, CI
    without JSON reporter); it is what made the upstream `seeds-check` fail (1.4-f).
- **Course, not fixed**: 1.1-c (wording), 1.2-c (agent behavior), 1.4-c and 1.4-f (seed design: needs a
  decision on the start state and on `seeds-check` running with the learner's installer config and
  `APPLY_FIXES`), 1.4-d, 1.5-c. Each is a content decision more than a typo, left to the course owner.
- **Agent / client**: Claude Code refused to write `pyrightconfig.json` ("sensitive file"); the agent
  fell back to `pyproject.toml`. The maintainer's global CLAUDE.md partially leaked into the headless
  agent (`--setting-sources project,local` still loads it): the "no Co-Authored-By" rule changed the
  learner's commits.

## Script fixes (ported to this scenario's `scripts/` and its Traps)

- `agent-run.sh`:
  - `E2E_AGENT_CWD` overrides the start folder (Lab 1.2 starts in the projects folder).
  - Learner allowlist (what a learner approves): `Bash(git|gh|npx|node|uv|uvx|mega-linter-runner|cd|ls|cat|mkdir:*)`,
    `Skill`, `Read`, `Glob`, `Grep`, and the same commands as `PowerShell(...:*)` plus `Set-Location`,
    `Get-ChildItem`, `Get-Content` (Claude Code on Windows prefers its PowerShell tool).
  - Hides every PATH folder holding a `mega-linter-runner` (a maintainer's linked runner), logged in
    `<log>.pathnote`, and exports `CLAUDE_ENV_FILE=learner-env.sh` since Claude's Bash tool rebuilds PATH
    from the login shell.
  - `env -u MEGALINTER_HOME`: native mode's home must never be the maintainer's checkout.
  - `E2E_RESUME=<session>` answers an agent question with `--resume`.
  - Claude runs with `--setting-sources project,local --plugin-dir $E2E_PLUGIN_DIR --output-format
    stream-json --verbose`, and the jsonl is summarized by `transcript.mjs`.
- `transcript.mjs` (new): tool calls (sub-agents marked), what the agent says, session id, turns, cost,
  permission denials, final answer.
- `learner-env.sh` (new): the PATH filter run before each Bash tool command.
- `env.sh`: `E2E_PLUGIN_DIR` (default `$RUN/plugin-megalinter`), exported.
- `extract-prompts.mjs`: "Check your work" prompts are extracted too (pseudo-step 99).
- `reset-fork.sh`: `gh repo fork --default-branch-only` (as the web form); clones the learner copy only
  with `--clone` (Lab 1.2 has the agent clone it); clones the plugin into `E2E_PLUGIN_DIR`; no `upstream`
  remote.
- Runbook trap suggestions: fork branches copied by `gh repo fork`; `GET /branches/main` follows a rename
  redirect (use `ls-remote`); a new fork lists 0 workflows until Actions is on; scheduled workflows stay
  `disabled_fork`; the local `main` of the learner clone is stale after a merge click; `UV_NATIVE_TLS` on
  TLS-intercepting networks; never `git pull` the learner clone yourself between steps.

## What this run did not cover

- **Other agents**: Codex, Gemini CLI, Copilot CLI were not walked. NOT COVERED.
- **Lab 1.1 installs**: Node, Git, gh, uv and Claude Code were already installed on this machine; the
  install steps were read and the commands checked (F1), not executed.
- **Signed-in GitHub clicks**: the Actions banner, the ruleset form and both merge buttons were done with
  `gh` / `gh api` (F2). The GitHub captures are signed-out, so the Settings pages were not captured.
- **"On a red check, the Merge pull request button stays grey"** (Lab 1.5): not exercised (no red pull
  request after the ruleset).
- **Badge claim**: the link was produced and checked, the form was not submitted (it creates an issue in
  oxsecurity/megalinter-training).
- **fr and es** labs: mirrored and restamped, not walked.
- **A second Claude walk** of Labs 1.4 and 1.5, and a fresh walk of the fixed lab texts: not done.
- **CI JSON report**: the CI workflow does not enable `JSON_REPORTER`, so #9757 was not exercised in CI.

## What this run can never tell you

An agent is not a beginner: Claude Code read past ambiguities a first-timer would stop at, and prose
clarity was not really tested. A script is not a person clicking: the GitHub pages were captured
signed-out, and the clicks that need a signed-in GitHub (the Actions banner, the ruleset form, the merge
button) were replaced by their `gh api` equivalents. A single walk is not a distribution of agent
behaviors: Lab 1.3 was walked twice and the agent behaved differently each time (asked before applying
`NATIVE_LINTERS` once, applied it without asking the second time). The free tiers and third-party
services move: the dependency CVEs reported by osv-scanner and trivy on `requests`/`certifi`/`idna`
are time-dependent and will differ next week.
