---
name: e2e
description: End to end tests of MegaLinter that unit tests and linter container tests can not cover, one scenario per feature. Today there is one scenario - the MegaLinter training course walked as a learner (a fork of megalinter-training, each lab's prompts sent to a real headless coding agent, GitHub and GitLab driven for real, every screenshot looked at, defects fixed in the repository that owns them). Use when the user asks for an end to end / e2e test, to walk the labs, to test the training, to validate the course before a release, or when a MegaLinter change is too broad for training-impact to settle by reading.
argument-hint: "<training> [scenario arguments]"
allowed-tools: Bash Read Write Edit Grep Glob
metadata:
  internal: true
---

# End to end tests

Unit tests prove a function, linter tests prove a linter in its image. Neither proves that a person
following written instructions, with a coding agent, on real GitHub and GitLab, ends where the
instructions say. A scenario here does the whole thing for real and reports what broke.

## Pick the scenario

| Scenario                                 | Use when                                                                                                                                                                                           | Cost                    |
|:-----------------------------------------|:---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|:------------------------|
| [training](scenarios/training/README.md) | The user asks to test the training, walk the labs, run the course or a level end to end, validate the course before a release, or a MegaLinter change is too broad for `training-impact` to settle | One level to a full day |

## Rules for every scenario

- **The branch under test is pushed first.** CI jobs clone it from GitHub: an unpushed fix is not tested
- **Run long scenarios in the background** and watch their `[FAIL]` lines. Never edit a script while it
  runs (bash reads it as it goes): fix it after the run, then replay the steps the scenario documents
- **A check that cannot run says SKIP with the reason, never OK.** A wrong expectation found during a
  run is fixed in the script and written in the scenario `README.md` traps, not only in the report
- **Each run writes its report.** A text report (Markdown, no image) may be committed in the `reports/`
  folder of its scenario. Screenshots, videos and full run outputs are never committed: they go to
  `e2e-report/<scenario>/<run>/` of the working copy, which git ignores
- **Show the results in a claude.ai artifact** when the run captured screens: one page for the batch of
  runs, with each step, its captures and every check, published with the claude-artifacts server and
  private to the user until they share it. Give the user the link and put it in the Pull Request
- **Clean up** what the run created (throwaway forks, GitLab projects, ghcr packages) once the report is
  written, unless the user wants to look at them
- **Use throwaway accounts and repositories only.** No customer name or private repository in a report,
  a commit or a Pull Request. Secrets go in repository secrets, never in a file
- **Throwaway GitHub repositories are public**: GitHub-hosted runners are free there, and the course
  itself asks learners for public forks
- **Never automate a sign-in** and never send keystrokes to a window found by its title: the user
  signs in to the browser, the run reuses the session

## Add a scenario

Create `scenarios/<name>/` with a `README.md` (what it proves, prerequisites, process, traps), a
`reference/runbook.md` for the long procedure, `scripts/` and `reports/`, then add a row to the table
above and to the `description` and `argument-hint` of this file.

$ARGUMENTS
