# Testing the training course end to end

Do the course. Not read it: do it, as a learner, in a real fork, with a real coding agent, one lab at a
time, and fix what breaks. The goal is that when a learner arrives, every prompt works, every
screenshot shows what the text describes, every audit rule passes on the state the labs produce, and
nothing assumes something an earlier lab did not deliver.

The training skills already cover the course and none of them does this: `training-impact` decides
whether a change breaks a lab, `training-update` performs the edits, `training-publish` handles the
badges, `training-feedback` reads what learners report. This one is the only one that finds the defects
nobody predicted.

## What this scenario contains

| File                          | Use                                                                                                                                  |
|:------------------------------|:-------------------------------------------------------------------------------------------------------------------------------------|
| `reference/runbook.md`        | The full procedure: fidelity levels, the three passes per lab, notes per level, the traps. **Read it first**                         |
| `scripts/preflight.sh`        | Every prerequisite in one screen, and what to ask the user for                                                                       |
| `scripts/env.sh`              | The paths and names, derived from this skill's own location, all overridable                                                         |
| `scripts/reset-fork.sh`       | Puts the throwaway fork and its clone back to what a brand new fork gives a learner                                                  |
| `scripts/extract-prompts.mjs` | Lists, per lab, every "Ask your agent" prompt in order, and the "You should now see" text that follows it                            |
| `scripts/agent-run.sh`        | Sends one prompt, verbatim, to a headless agent (`claude`, `codex`, `gemini`, `copilot`) in the learner's clone, and logs the result |
| `scripts/learner-env.sh`      | Run by Claude Code before each Bash command: hides a maintainer's global `mega-linter-runner` from the agent                         |
| `scripts/transcript.mjs`      | Turns a Claude Code `stream-json` session into a readable log: tool calls, permission denials, questions, final answer               |
| `scripts/prflow.sh`           | Waits for a GitHub Pull Request's checks, merges it when green, and shows the failing jobs when red                                  |
| `scripts/review-lab.mjs`      | Per lab, every image with its pills, the text around it, and the file to open                                                        |
| `scripts/showcase.py`         | Builds the HTML page of a batch of runs from `run.json`, to publish as an artifact                                                   |
| `reports/`                    | One Markdown report per run                                                                                                          |

The scripts were first run for real on 2026-12-05 (Level 1, Claude Code), and fixed by that run. Fix
them again when a run finds something, and write what you fixed in the "Traps" section below.

## Before starting

```bash
bash .claude/skills/e2e/scenarios/training/scripts/preflight.sh
```

It prints OK, WARN or MISSING per item. A MISSING is something to **ask the user for**, because the run
can not do it itself:

- a **throwaway GitHub account** (or the user's own, with a clearly named throwaway fork), `gh` signed
  in with the `repo`, `workflow` and `delete_repo` scopes
- the **coding agents** to walk with, installed and signed in. Claude Code walks every level; the
  others (`codex`, `gemini`, `copilot`) walk Level 1. Preflight reports which are present
- a **Chrome signed in to GitHub**, started with `--remote-debugging-port=9222`, for the captures and
  the clicks with no API (the Actions banner of a new fork)
- for Level 3: a free **Grafana Cloud** stack and a **Google AI Studio** key in the environment
  (`E2E_GRAFANA_*`, `E2E_GOOGLE_API_KEY`), or those two labs are reported as not covered

Decide with the user, if they have not said: which **levels** to walk (Level 1 alone is the quick pass,
about an hour of wall clock; Level 3 is the long one), which **agents**, and whether to **reset the
fork** first, which the answer should almost always be yes to.

## Process

1. **Read `reference/runbook.md` in full.** It holds the fidelity levels, the traps, and the rules that
   are easy to break by being helpful.
2. **Run the cheap checks first**, in the course clone (`../megalinter-training`). There is no point
   walking 28 labs to find a dead link:

   ```bash
   npm run check
   npm test
   node scripts/build/doc-links.mjs --check
   node scripts/build/site.mjs   # the Zensical site, served from site/ for the walk
   ```
   The seeded issues are checked by `seeds-check.yml` in CI (no local Docker): read its last run.
3. **Reset the fork**: `bash scripts/reset-fork.sh --yes`. It deletes and re-forks the throwaway fork, so a
   learner's very first state is tested, and clones the MegaLinter plugin as a learner installs it. Lab 1.2
   has the agent clone the fork from the projects folder (`E2E_AGENT_CWD="$RUN"`): add `--clone` only when
   the walk starts after Lab 1.2. It only deletes a fork it created itself (marked by its
   description): GitHub allows one fork per account, so an account holding a real working fork of the
   course needs that fork deleted by hand, or another account.
4. **Walk each lab with the three passes** (runbook section 3), one lab at a time, in order:
   **read** the published page as a learner, **do** every step at the highest fidelity that can do it,
   **look** at every image with `review-lab.mjs` and the Read tool. Then the lab's own check
   (`npx -y github:oxsecurity/megalinter-training check --lab N.M`), run by the agent as the lab tells it.
5. **Fix what you find, inside the run**, in the repository that owns the defect (runbook section 6),
   then redo the step. `labs/en/` first, the other locales after.
6. **Write the report** into `reports/training-e2e-report-<yyyy-mm-dd>.md` (runbook section 8), with the
   "what this run did not cover" section.
7. **Publish the artifact** from `showcase.py` when the run captured screens, and give the user the link.
8. **Open one Pull Request per repository**, cross-linked, MegaLinter first, then the course, each with
   its own `CHANGELOG.md` entry (`## [Unreleased]` here, `## YYYY-MM-DD` in the course). Later fixes of
   the same run go on the same branch and Pull Request, never a new one.
9. **Clean up**: delete the throwaway fork, the Level 3 repositories and ghcr packages, unless the user wants to
   look at them.

## Rules for the run

- **Do the lab, do not improve on it.** The moment you do something the lab did not tell the learner to
  do, stop: that is the finding. Fixing the environment quietly is how a course stays broken
- **Send the prompt verbatim.** The agent receives exactly the text of the "Ask your agent" block, with
  nothing added, in the learner's clone, with only the permissions a learner would grant. A prompt the
  agent can not carry out, or carries out differently on two runs, is a finding about the lab
- **A question the agent asks is a finding.** If it stops to ask something the lab did not prepare the
  learner to answer, the lab is missing a decision. Decide which is wrong, the product or the lab
- **Look at the screenshots.** A pill-number check passes on a screenshot of a page that no longer
  exists
- **Be autonomous.** Do not stop to ask whether to continue
- **Report honestly.** A lab not walked is "not covered", never "OK". Say which agent and fidelity each
  lab was walked at
- **Update the runbook** whenever a trap costs you time, so the next run does not pay it again

## Traps

Add each one as it is found, with the date.

- **2026-12-05, the maintainer's machine leaks into the agent.** A global `mega-linter-runner` (often
  `npm link`ed to a MegaLinter checkout) is picked by the setup skill instead of `@beta`, and
  `MEGALINTER_HOME` points native mode at the maintainer's checkout. `agent-run.sh` hides both. The
  maintainer's global `CLAUDE.md` still reaches the agent: its "no Co-Authored-By" rule changed the
  learner's commits. Say so in the report
- **2026-12-05, Claude Code on Windows prefers its PowerShell tool.** The allowlist names each command for
  `PowerShell(...)` as well as `Bash(...)`, or every PowerShell call is a denial no learner would see
- **2026-12-05, answer an agent's question in its own session.** A learner keeps the conversation open:
  send the lab's answer with `E2E_RESUME=<session id>` (printed by `transcript.mjs`), never in a new session
- **2026-12-05, `gh repo fork` copies every branch.** The fork page copies `main` only: use
  `--default-branch-only`, or `init` finds branches no learner has
- **2026-12-05, a new fork lists no workflow until Actions is on**, and its scheduled workflows stay
  `disabled_fork` after: one `active` workflow is the signal
- **2026-12-05, `GET /branches/main` follows a rename.** After `main` is renamed to `course`, the API
  answers for `course`: ask `git ls-remote --heads origin main`
- **2026-12-05, the learner's local `main` is stale after a merge click.** Never `git pull` the learner
  clone yourself between steps: if the lab does not tell the learner to update it, that is the finding
- **2026-12-05, TLS-inspecting networks.** uv fails with `invalid peer certificate: UnknownIssuer`:
  `UV_NATIVE_TLS=true` (`NODE_EXTRA_CA_CERTS` for npm). Report it as environment-specific
- **2026-12-05, `npx -y github:oxsecurity/megalinter-training` runs the published `main`.** A fix of the
  course command is re-walked from the fix worktree (`node <worktree>/scripts/training.mjs ...`), at F2
- **2026-12-05, the browser.** Chrome runs on a hidden Windows desktop (`CreateDesktop`, then
  `CreateProcess` with `lpDesktop`) with `--remote-debugging-port`, driven by `playwright-core`
  `connectOverCDP`: nothing appears on the user's screen

- **2026-12-06, a course worktree has a `.git` file, not a folder.** Preflight now tests `-e`, so a fix
  worktree (`COURSE=../megalinter-training-<fix>`) passes
- **2026-12-06, `teammate` never reopens a pull request.** It looks for any pull request of the branch,
  closed ones included, and then does nothing: closing a teammate's pull request to restart a lab makes
  `teammate` a no-op. Keep it open and reset its branch instead, or delete the branch and the pull request
  can not be found either (the course CLI needs a fix to ignore closed ones)
- **2026-12-06, a Level 2 walk continues the Level 1 clone.** Set `RUN` to the Level 1 run folder: the
  learner clone, its stale local `main` and the plugin clone are the learner's real Level 2 start state

## Known gaps to state in every report, unless you close them

- **An agent is not a beginner.** It reads past ambiguities a first-timer stops at, because it knows the
  product. Treat every sentence you had to re-read as a finding, and say that prose clarity was not
  really tested
- **The browser is driven by script**, so the GitHub pages are checked for what they show, not
  for how obvious the next click is
- **Agent output varies.** A single green walk does not prove a prompt works every time: Level 1 should
  be walked at least twice with Claude Code before a release
- **French and Spanish** are checked for structure and completeness, not walked. `labs/en/` is the
  reference and gets the walk
- Lab 1.1 installs tools that are already installed: it is read and its screenshots are checked, never
  performed
- Labs that depend on a free service quota (the Grafana and Google AI Studio free tiers)
  may be skipped when the account has none left: say so

$ARGUMENTS
