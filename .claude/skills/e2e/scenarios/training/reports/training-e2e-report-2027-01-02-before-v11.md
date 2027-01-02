# Training e2e report, 2027-01-02, second walk, before v11

Course commit: `5e5f37b`. MegaLinter: the beta with the security changes of the same morning (`main` at `a8b6d92c68`,
runner `10.2.1-beta202701020853.0`, PyPI `10.2.0.post0.dev20270102085523`, image of 09:39 UTC). Agent: Claude Code
2.1.358, Sonnet, headless, permission mode auto, on Windows. Wall clock: 2 h 40.

The skills under test are the ones of the v11 branch
([#10178](https://github.com/oxsecurity/megalinter/pull/10178), commit `aab17b63b2`). They are the same as the ones merged
in `main` at 12:30 UTC. The practice repository was a **standalone copy**, not a fork. The user was away.

**No problem found blocks v11.** The user reduced the scope during Lab 2.4: after it, only Labs 2.11, 3.1 and 3.2 were
walked.

## Result

| Lab  | Agent       | Fidelity | Status      | Findings                                                                                               |
|:-----|:------------|:---------|:------------|:-------------------------------------------------------------------------------------------------------|
| 1.1  |             | F1       | OK          | The tools were already installed                                                                       |
| 1.2  | Claude Code | F3       | OK          | Standalone copy: the fork and the banner of the Actions tab were not tested                            |
| 1.3  | Claude Code | F3       | FIXED       | The agent opened the setup pull request before its questions. Badge question asked, "No badge" works   |
| 1.4  | Claude Code | F3       | OK          | 7 thresholds, none on a security linter                                                                |
| 1.5  | Claude Code | F3       | OK          | Walked as written, with the skills of `main`                                                           |
| 1.6  | Claude Code | F3, F2   | OK          | Ruleset created with the API                                                                           |
| 2.1  | Claude Code | F3       | OK          | The case corrected by the last walk (package removed in Level 1) did not happen                        |
| 2.2  | Claude Code | F3       | FIXED       | No scanner added anymore. The commit was never pushed, and the check passed on the list of Level 1     |
| 2.3  | Claude Code | F3       | OK          |                                                                                                        |
| 2.4  | Claude Code | F3       | FIXED       | **The check failed**: the heading of the README was left. The corrected prompt was not walked          |
| 2.5  |             |          | NOT COVERED | Scope reduced by the user                                                                              |
| 2.6  |             |          | NOT COVERED | Scope reduced by the user                                                                              |
| 2.7  |             |          | NOT COVERED | Scope reduced by the user                                                                              |
| 2.8  |             | F1       | NOT COVERED | Decision of the user: no repository is approved on this computer                                       |
| 2.9  |             |          | NOT COVERED | Scope reduced by the user                                                                              |
| 2.10 |             | F1       | NOT COVERED | No Google AI Studio key                                                                                |
| 2.11 | Claude Code | F3       | OK          | v11 skills used. Nothing to upgrade, badge question asked, "No badge" works                            |
| 2.12 |             |          | NOT COVERED | Scope reduced by the user                                                                              |
| 2.13 |             |          | NOT COVERED | Scope reduced by the user                                                                              |
| 3.1  | Claude Code | F3       | OK          | The agent left the repository untrusted                                                                |
| 3.2  | Claude Code | F3       | OK          | The badge question was **not** asked, although the page says so                                        |
| 3.3  |             |          | NOT COVERED | Scope reduced by the user: its last correction is still not walked again                               |
| 3.4  |             |          | NOT COVERED | Scope reduced by the user: its last correction is still not walked again                               |
| 3.5  |             |          | NOT COVERED | Scope reduced by the user                                                                              |
| 3.6  |             |          | NOT COVERED | Scope reduced by the user: its last correction is still not walked again                               |
| 3.7  |             | F1       | NOT COVERED | No Grafana Cloud account                                                                               |
| 3.8  |             |          | NOT COVERED | Scope reduced by the user                                                                              |
| 3.9  |             | F1       | NOT COVERED | Decision of the user: no repository is approved on this computer                                       |

The checks of the walked labs pass, except Lab 2.4. The claim link of Level 1 was produced, and no claim was sent.

From Lab 1.6, Patchwork used the v11 skills: after the check of Lab 1.5, the walker replaced the committed skills with the
ones of the branch, in a commit of its own.

## The upgrade, as users will do it

| Repository                                       | Skills                    | Result                                                                                 |
|:-------------------------------------------------|:--------------------------|:---------------------------------------------------------------------------------------|
| Patchwork, on the beta (Lab 2.11)                | Committed in the sources  | Nothing to upgrade. Badge offered. Native mode not offered: it is already on           |
| CLI, on the beta, without `NATIVE_LINTERS`       | Plugin                    | Nothing to upgrade. Native mode and badge offered, nothing configured without a yes    |
| A small repository with the official v10 setup   | Plugin                    | Upgraded to the beta, native mode added, no badge. Green after two accepted proposals  |

For the v10 repository, green with v10 before the upgrade:

- The skill read the breaking changes, removed `-v` from `REPOSITORY_BETTERLEAKS_ARGUMENTS`, and warned that thresholds
  could fail
- CI was red for this reason: JavaScript Standard showed 47 errors, and 1 with v10. The skill proposed the threshold 48
- Native mode, accepted, added 10 linters without any trust nor hook. Its key `JSON_JSONLINT` was one more unknown word for
  cspell, which the skill proposed to add to the dictionary
- **The published beta runner still migrated to v10**, so the agent changed the versions by hand. The runner of the v11
  branch (`3aeb428699`), run on a copy, changed v9 and v10 to v11 in the 3 files of the repository. The upgrade by the
  published v11 runner could not be tested

## The README badge question

| Where                                      | Asked or offered                                     |
|:-------------------------------------------|:-----------------------------------------------------|
| Lab 1.3, first install                     | Yes                                                  |
| 3 upgrades                                 | Yes, 3 times                                         |
| Lab 3.2, first install, 3 clean copies     | **Never as a question**                              |
| The same, with one line added in the skill | Yes, 2 times of 2                                    |

The README was never changed without a yes. The line is in a pull request of its own, to merge after v11.

## Fixed in this run

| What                                                                                                                         | Pull request                                                                  | Blocks v11 |
|:-----------------------------------------------------------------------------------------------------------------------------|:------------------------------------------------------------------------------|:-----------|
| Native mode: a program that the system refuses to start stops the whole run ([#10371](https://github.com/oxsecurity/megalinter/issues/10371)) | [#10372](https://github.com/oxsecurity/megalinter/pull/10372)                 | No         |
| `megalinter-setup` skill: the badge question is skipped on a first install                                                   | [#10373](https://github.com/oxsecurity/megalinter/pull/10373)                                                                      | No         |
| Course: Labs 1.3, 2.2 and 2.4, in English, French and Spanish                                                                | [megalinter-training#29](https://github.com/oxsecurity/megalinter-training/pull/29) | No         |

None of them is merged. In this scenario: `agent-run.sh` also refuses `NATIVE_REPO_APPROVED`, and sends an answer that
starts with `-`.

## Limits of the user

- **No repository approved nor trusted**: `approved-repositories.json` is empty at the end, and a search of every log finds
  no such option. Before the first lab, two learner sessions proved that each one is refused
- **No Docker on this computer**, for the learner either

## Looked at, and not a defect

- **cspell missing from a native run** of scanners and cspell only: it had no file to check in this run
- **The agent pushed before asking in Lab 1.3**, although the skill says not to: the `AGENTS.md` of Patchwork asks for a
  pull request for each change. Seen once in two walks. The page now says it
- **`requests` and `yaml` not found by pylint on the machine**: the pre-commands of a repository only run natively when it
  is trusted. CI runs them

## What this run did not cover

- The labs marked NOT COVERED, and the corrected prompts of Labs 2.2 and 2.4
- **The beta published after the merge of #10178** (12:30 UTC, runner `10.2.1-beta202701021237.0`): the CI runs of the walk
  used the image of 09:39 UTC
- **A real antivirus alert** for #10371: the error was seen once, and the antivirus is a likely cause, not a proven one
- **A real fork**, the clicks in GitHub, other agents than Claude Code, other systems than Windows
- **The French and Spanish labs** are checked for structure, not walked
- **An agent is not a beginner, and one walk is one walk**

## Decisions to review

- **The teammate's pull request stayed open**, with its fake secrets: Lab 2.5 was not walked
- **The checks were run by the walker**, not by the agent, except at the end of Level 1
- **The CLI repository was set up from its own folder**, so that the v11 skills of the plugin were used
- **Native mode was accepted in the v10 repository**, and refused in the CLI one, to test both answers
- **No review by a sub-agent** for the pull requests of #10372 and of the badge question: small changes

## Packages and repositories

| What                    | State                                                            |
|:------------------------|:-----------------------------------------------------------------|
| Packages                | None published by this walk                                      |
| 6 practice repositories | Renamed with the suffix `-old-20270102-1247` and archived        |

## Left for the user

- Review the three pull requests above. The ones of MegaLinter are for after v11
- Delete the package left by the walk of the night, `megalinter-custom-flavor-patchwork-0102/megalinter-custom-flavor`
