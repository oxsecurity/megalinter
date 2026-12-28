# Runbook: walking the MegaLinter training

Read this before the first lab. The README says what to run; this says how, and what goes wrong.

## 1. Fidelity levels

Every lab is walked at the highest fidelity that can do it, and the report records which one.

| Level | Name     | What it means                                                                                                                                                               |
|:------|:---------|:----------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| F3    | Agent    | Each prompt sent verbatim to a real headless agent in the learner's clone; GitHub acted on for real; CI waited for; the lab's check run                                     |
| F2    | Scripted | The outcome produced by `gh` / `git` / the runner directly, because the prompt needs a person (a browser sign-in, a click with no API). The prompt is still read and judged |
| F1    | Read     | The page read as a learner, links followed, screenshots opened. Nothing performed                                                                                           |

F3 is the goal. A lab at F2 or F1 is listed with the reason. Lab 1.1 (tool install) is always F1.

## 2. Setting a run up

```bash
source .claude/skills/e2e/scenarios/training/scripts/env.sh
bash "$E2E_TRAINING/scripts/preflight.sh"
```

`env.sh` sets, from its own location (all overridable): `COURSE` (the course clone, `../megalinter-training`),
`RUN` (the learner's working folder, outside both repositories), `REPORT_DIR`
(`e2e-report/training/<run-id>/` in this repository, git-ignored), `E2E_FORK_NAME`, `E2E_AGENT`
(default `claude`) and `E2E_LEVELS` (default `1`).

The learner's clone lives in `$RUN/megalinter-training`. **Never run the agent inside the MegaLinter or
course clones**: it would read the course, which a learner's fork does not contain after `init`.

## 3. The three passes per lab

Do them in order, one lab at a time.

1. **Read.** Open the lab as the published site would show it (`node scripts/build/site.mjs` and serve
   `site/`, or the GitHub Pages URL). Read it as a learner: every sentence, every link, the time estimate,
   the "Before you start" list. Note any sentence you had to read twice. Do not skip because you know
   the product
2. **Do.** `node $E2E_TRAINING/scripts/extract-prompts.mjs --lab N.M` prints the prompts of the lab, in
   order, with their "You should now see" text. For each:
   - send it with `bash $E2E_TRAINING/scripts/agent-run.sh "<prompt file>"`
   - then verify what the lab says should now be seen (a file, a branch, a Pull Request, a green check),
     with `gh`, `git` or the report JSON, never by trusting the agent's own summary
   - for the steps that are clicks in GitHub, do them with the signed-in Chrome over CDP
     (a Playwright script of your own, kept in `$REPORT_DIR`, not committed, until a click repeats
     often enough to deserve a script here), or with `gh api` when the click has an API equivalent, and
     record the fidelity as F2 for that step
   - for CI: `scripts/prflow.sh <owner/repo> <pr>`, in the fork and in the Level 3 repositories alike
3. **Look.** `node $E2E_TRAINING/scripts/review-lab.mjs --lab N.M` lists every image of the lab with its
   pills, the text that cites them and the file to open. **Open every image with the Read tool.** Check
   that the page in the picture is the page the step describes, that every pill number is cited, and that
   nothing on it is stale (a renamed button, an old default)

Then run the lab's own check: `npx -y github:oxsecurity/megalinter-training check --lab N.M` in the learner's clone, as
the lab tells the learner to ask their agent. **A check that fails after a correct walk is a defect of
the audit rule**, not of the learner: fix the rule.

A lab ends only when the three passes and the check are done. Record the result in `run.json`
(`scripts/showcase.py` reads it): lab id, agent, fidelity, status, findings, capture files.

## 4. Notes per level

**Level 1 (Embed MegaLinter in your delivery).**

- Lab 1.2 starts from a brand-new fork. The Actions banner of a fork has no API: click it over CDP, and
  record that the learner has to do the same. `init` is expected to wait for it, up to ten minutes
- After `init`, the fork's `main` holds the Patchwork app alone. Check that `.mega-linter.yml` and the
  MegaLinter workflow do **not** exist, and that the course content is on the `course` branch
- Lab 1.3 is the heart of the course: the agent must use `megalinter-setup` (plugin installed in Lab
  1.1) and end with a working workflow, `NATIVE_LINTERS` and a first native run. Check the files, not the
  agent's words. The last prompt of its step 1 leaves five linters out (grype, tflint, kubeconform, v8r): the
  next labs assume it
- Lab 1.4: the first CI run can take several minutes. Wait for it, do not skip
- Level 1 is walked with **every installed agent**, not only Claude Code, and at least twice with Claude
  Code before a release

**Level 2 (Tune the setup).**

- Lab 2.1 opens the teammates' Pull Request through the course CLI: check the start state is the one the
  audit of Level 1 accepts
- Labs 2.3, 2.4, 2.5 depend on **seeded issues**: before each, assert with the report JSON that the seeds
  fire, and after, that the right ones are resolved and the `justify` ones are justified, not removed
- Lab 2.7 (`APPLY_FIXES`) needs a Pull Request from the same repository: a bot commit on a fork's Pull
  Request to the same fork works, but a Pull Request to the upstream course must never be opened
- Lab 2.8 installs the git hooks (`--install-hooks`), then the learner approves the repository in a terminal
  (`--approve-repo`), which no agent can do. The approval is stored in `~/.megalinter` of this computer: ask
  the user before giving it, and revoke it at the end of the walk (`--revoke-repo`). Each change of the
  configuration asks for it again
- Lab 2.9 needs code scanning, which is on for public repositories only
- Lab 2.10 needs a Google AI Studio key: report it as not covered without one

**Level 3 (Advanced features).** Every lab is walked: only the features are optional for a team.

- Needs a Grafana Cloud stack (3.7) and ghcr (3.6). Report each as not
  covered when its account or quota is missing. Everything else runs on the same GitHub account as the fork
- Level 3 creates repositories next to the fork: `megalinter-training-config` (3.1),
  `megalinter-training-cli` (3.2), `megalinter-custom-flavor-patchwork` (3.6) and
  `megalinter-training-legacy` (3.8). Right after the agent creates one, mark it as a throwaway with
  `gh repo edit <login>/<name> --description "megalinter-training e2e throwaway repository"`, so
  `reset-fork.sh` can rename and archive it before the next walk. A name already taken makes the lab's
  `gh repo create` fail
- Level 3 prompts are short on purpose: the Do step after a prompt lists the questions the MegaLinter
  skills ask and the answer to give. Send each answer in the same session (`E2E_RESUME`). A question the
  lab does not list, or a listed one the skill never asks, is a finding about the lab or the skill
- Lab 3.2: the setup Pull Request of `megalinter-training-cli` is red on purpose (the seeded findings);
  run `scripts/prflow.sh <login>/megalinter-training-cli <pr> --no-merge` to see the MegaLinter check
  fail, then run the lab's check while the Pull Request is still open
- Lab 3.3: verify the ruleset with `gh api repos/<login>/megalinter-training-cli/rules/branches/main`
  (a `required_status_checks` rule naming `MegaLinter`), and that the merge box shows the check
  **Required** while red. `rulesets/main.json` must be in `megalinter-training-config`
- Lab 3.6 (custom flavor) builds an image: start it first, read on while it runs, expect about
  5 minutes. A package left by an older repository of the same name gives `permission_denied: write_package`:
  rename the flavor repository, and audit with a copy of the course whose `training-universe.json` has that name
- Labs 3.8 and 3.9 build on the same legacy repository: keep its state between labs, and verify each
  step's outcome before the next

## 5. Driving the agent

`agent-run.sh` runs the headless mode of the chosen agent, in `$RUN/megalinter-training`, with the prompt
on standard input or as an argument, a timeout, and the log written to `$REPORT_DIR`:

| Agent       | Headless command used                                | Notes                                                      |
|:------------|:-----------------------------------------------------|:-----------------------------------------------------------|
| Claude Code | `claude -p "<prompt>" --permission-mode acceptEdits` | Plugin `megalinter@megalinter` must be installed (Lab 1.1) |
| Codex       | `codex exec "<prompt>"`                              | Skills via the committed `.agents` layout or the plugin    |
| Gemini CLI  | `gemini -p "<prompt>"`                               | Extension installed from the repository URL                |
| Copilot CLI | `copilot -p "<prompt>"`                              | Plugin marketplace add, then install                       |
| Cursor      | not headless: walked at F1/F2                        | Report as not covered with an agent run                    |

Rules:

- Grant the agent **only the permissions a learner would**: edits in the clone and the shell commands
  the labs expect (`git`, `gh`, `npx mega-linter-runner`). A step that needs a permission the lab never
  mentioned is a finding
- Run each prompt in a **fresh agent session**, as a learner who closes the terminal between labs, unless
  the lab says "in the same session"
- The agent's stdout is evidence for the report, never proof of the outcome. Verify the outcome

## 6. Where to fix a defect

Fix it **inside the run**, in the repository that owns it, without waiting to be asked.

| Symptom                                                        | Owner                  | Fix in                                               |
|:---------------------------------------------------------------|:-----------------------|:-----------------------------------------------------|
| The prompt is unclear, or the agent can not do it as written   | The lab                | `labs/en/` first, then the translations              |
| The lab promises a result MegaLinter does not give             | The lab, or MegaLinter | Decide which is wrong, then fix it as described next |
| A skill asks a question the lab did not prepare, or misbehaves | MegaLinter (`skills/`) | This repository, with a `training-impact` section    |
| `mega-linter-runner` or an option breaks                       | MegaLinter             | This repository                                      |
| The audit fails on a correct state, or passes on a wrong one   | The course             | `scripts/verify/rules.mjs`, assert outcomes          |
| A seed no longer fires, or fires on the wrong file             | The course             | Practice code and `training-universe.json`           |
| A start state does not pass the previous level's audit         | The course             | `scripts/start-states/`                              |
| A screenshot shows a stale page                                | The course             | Recapture and re-annotate                            |
| A free service changed its limits or screens                   | The lab                | The lab text and its "If it goes wrong" section      |

- **The course**: fix it yourself, one commit for each defect, all in the course Pull Request of the run, then
  redo the step
- **MegaLinter**: each defect gets its issue, then its own Pull Request written by a sub-agent, as described in
  [Issues and fixes](../../../SKILL.md#5-issues-and-fixes). Go on with the walk meanwhile. The lab stays `OPEN`
  in the report, with both links, until the step was redone with the fix: after its merge and the next beta, or
  with `E2E_PLUGIN_REF=<branch>` when only `skills/` changed

Never fix the environment quietly.

## 7. Traps

- A green CI is not proof: check that the workflow ran **MegaLinter**, with the expected linters and
  version (the report JSON and the summary), not an empty job
- A fork's workflows are disabled until the Actions banner is clicked; a run that "does nothing" is
  usually that
- Pushes made with `GITHUB_TOKEN` trigger no workflow: the claim and stats workflows dispatch explicitly
- A freshly created fork can refuse the first read: retry once after a few seconds
- The native mode first run installs linters and is slow; later runs are fast. Time the second run
- Windows: Git Bash only, and no agent may start a shell the labs do not mention

## 8. The report

`reports/training-e2e-report-<yyyy-mm-dd>[-<scope>].md`, Markdown, no images, no customer names:

```markdown
# Training e2e report, 2026-12-05, Level 1 with Claude Code

Course commit: <sha>. MegaLinter commit: <sha>. MegaLinter version taught: <pin>.
Agents: claude 2.x. Fork: <throwaway>. Wall clock: 1 h 12.

## Result

| Lab | Agent  | Fidelity | Status | Findings |
|:----|:-------|:---------|:-------|:---------|
| 1.1 | -      | F1       | OK     | 0        |
| 1.2 | claude | F3       | FIXED  | 2        |

## Findings

### F1. Lab 1.2, the Actions banner is not mentioned
What happened, which repository owned it, what was changed (link to the commit), what was re-walked.

## Fixed in this run
## Not fixed, and why
## What this run did not cover
```

Statuses: `OK`, `FIXED` (a defect was found and fixed, then re-walked), `OPEN` (found, not fixed),
`SKIP` (could not run, reason), `NOT COVERED`. "Not covered" always lists the reason.

## 9. What this run can never tell you

State this in every report: an agent is not a beginner, a script is not a person clicking, a single
walk is not a distribution of agent behaviors, and the free tiers of third-party services move.
