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
| `scripts/prflow.sh`           | Waits for a GitHub Pull Request's checks, merges it when green, and shows the failing jobs when red                                  |
| `scripts/glflow.sh`           | The same for a GitLab.com merge request and its pipeline                                                                             |
| `scripts/review-lab.mjs`      | Per lab, every image with its pills, the text around it, and the file to open                                                        |
| `scripts/showcase.py`         | Builds the HTML page of a batch of runs from `run.json`, to publish as an artifact                                                   |
| `reports/`                    | One Markdown report per run                                                                                                          |

The scripts in `scripts/` were written before the course repository existed. Their first real run is
the first thing this scenario tests: expect to fix them, and write what you fixed in the "Traps"
section below.

## Before starting

```bash
bash .claude/skills/e2e/scenarios/training/scripts/preflight.sh
```

It prints OK, WARN or MISSING per item. A MISSING is something to **ask the user for**, because the run
can not do it itself:

- a **throwaway GitHub account** (or the user's own, with a clearly named throwaway fork), `gh` signed
  in with the `repo`, `workflow` and `delete_repo` scopes
- a **throwaway GitLab.com account** for Level 3, with a personal access token in `GITLAB_E2E_TOKEN`
  (`api` scope), and its identity verification done: new accounts may not run shared-runner pipelines
  until then, which no script can do
- the **coding agents** to walk with, installed and signed in. Claude Code walks every level; the
  others (`codex`, `gemini`, `copilot`) walk Level 1. Preflight reports which are present
- a **Chrome signed in to GitHub and GitLab**, started with `--remote-debugging-port=9222`, for the
  captures and the clicks with no API (the Actions banner of a new fork, the GitLab merge request page)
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
3. **Reset the fork**: `bash scripts/reset-fork.sh`. It deletes and re-forks the throwaway fork, so a
   learner's very first state is tested. It only deletes a fork it created itself (marked by its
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
9. **Clean up**: delete the throwaway fork, GitLab projects and ghcr packages, unless the user wants to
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

None recorded yet: this scenario has not been run. Add each one as it is found, with the date.

## Known gaps to state in every report, unless you close them

- **An agent is not a beginner.** It reads past ambiguities a first-timer stops at, because it knows the
  product. Treat every sentence you had to re-read as a finding, and say that prose clarity was not
  really tested
- **The browser is driven by script**, so the GitHub and GitLab pages are checked for what they show, not
  for how obvious the next click is
- **Agent output varies.** A single green walk does not prove a prompt works every time: Level 1 should
  be walked at least twice with Claude Code before a release
- **French and Spanish** are checked for structure and completeness, not walked. `labs/en/` is the
  reference and gets the walk
- Lab 1.1 installs tools that are already installed: it is read and its screenshots are checked, never
  performed
- Labs that depend on a free service quota (GitLab minutes, the Grafana and Google AI Studio free tiers)
  may be skipped when the account has none left: say so

$ARGUMENTS
