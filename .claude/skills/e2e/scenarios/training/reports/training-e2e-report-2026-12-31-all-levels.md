# Training e2e report, 2026-12-31, all levels

Course branch: [megalinter-training#25](https://github.com/oxsecurity/megalinter-training/pull/25), walked with the prompts of
its first commit, then corrected during the walk. MegaLinter version taught: beta. Agent: Claude Code, Sonnet, headless,
permission mode auto, on Windows. The practice repositories are throwaway public repositories, archived at the end.

The user was away, and their browser profile was signed out of GitHub: the walk used a **standalone copy**, not a
fork, and no picture of a GitHub page was taken. A read of the 28 labs against the beta came first.

## Result

| Lab  | Agent       | Fidelity | Status      | Findings                                                                                    |
|:-----|:------------|:---------|:------------|:--------------------------------------------------------------------------------------------|
| 1.1  |             | F1       | OK          | The tools were already installed                                                            |
| 1.2  | Claude Code | F3       | OK          | Standalone copy: the fork and the banner of the Actions tab were not tested                 |
| 1.3  | Claude Code | F3       | FIXED       | The linters to leave out are chosen before the findings are read                            |
| 1.4  | Claude Code | F3       | OK          | 18 linters of 39 in error, 74 errors, then green                                            |
| 1.5  | Claude Code | F3       | OK          |                                                                                             |
| 1.6  | Claude Code | F3, F2   | FIXED       | Ruleset created with the API. The lab did not tell the agent about the merge                |
| 2.1  | Claude Code | F3       | OK          |                                                                                             |
| 2.2  | Claude Code | F3       | OK          |                                                                                             |
| 2.3  | Claude Code | F3       | OK          |                                                                                             |
| 2.4  | Claude Code | F3       | FIXED       | The prompts of steps 3 and 4 sent the agent to new branches and pull requests               |
| 2.5  | Claude Code | F3       | OK          |                                                                                             |
| 2.6  | Claude Code | F3       | OK          |                                                                                             |
| 2.7  | Claude Code | F3       | FIXED       | Step 2, sent while the fixes were on, made the agent remove a guard of the workflow         |
| 2.8  | Claude Code | F3       | OK          | Approvals given in a pseudo terminal, after the agreement of the user                       |
| 2.9  | Claude Code | F3       | OK          | 8 alerts in the Security tab                                                                |
| 2.10 |             | F1       | NOT COVERED | No Google AI Studio key. Steps and check corrected by reading                               |
| 2.11 | Claude Code | F3       | FIXED       | Nothing to upgrade. The check cited a pull request of a later lab as the upgrade            |
| 2.12 | Claude Code | F3       | OK          |                                                                                             |
| 2.13 | Claude Code | F3       | OK          |                                                                                             |
| 3.1  | Claude Code | F3       | OK          |                                                                                             |
| 3.2  | Claude Code | F3       | OK          |                                                                                             |
| 3.3  | Claude Code | F3       | OK          |                                                                                             |
| 3.4  | Claude Code | F3       | FIXED       | cspell fails when the plugin is added, as it checks the files of every other linter         |
| 3.5  | Claude Code | F3       | FIXED       | A passage described a path that the beta no longer needs                                    |
| 3.6  | Claude Code | F3       | OK          | Flavor repository renamed: the package of an older walk refused the image                   |
| 3.7  |             | F1       | NOT COVERED | No Grafana Cloud account made for tests. The addresses to enter are corrected by reading    |
| 3.8  | Claude Code | F3       | FIXED       | The check of code scanning is red while both runs are green                                 |
| 3.9  | Claude Code | F3       | OK          | 11 linters in debt paid back in 5 pull requests, 32 minutes, each merged green by the agent |

Audits at the end: Level 1 passes, 18 checks of 19 for Level 2 (Lab 2.10), and every check of Level 3 but Lab 3.7.
The audits were run with `MEGALINTER_TRAINING_WALK=1`, as the repository is not a fork. The claim links of the three
levels were produced, and no claim was sent.

## Fixed in this run

In the course, in English, French and Spanish ([#25](https://github.com/oxsecurity/megalinter-training/pull/25)):

- The labs of the table marked FIXED, and the findings of the first read: links, labels and texts that no longer match
  the beta. Labs 2.1 to 3.9 tell the agent when its pull request is merged
- The new prompts of Lab 2.4 were tested in a separate copy: the agent stays on the branch, and no threshold is left
- **Checks**: Lab 2.10 accepts what the installer writes and finds the suggestions that a later run replaced. Lab 2.11 only
  looks at the pull requests of its period. `check-pills.mjs` fails when a number is outside of its picture

In MegaLinter:

| Issue                                                           | Problem                                                                 | Pull request                                                          |
|:----------------------------------------------------------------|:------------------------------------------------------------------------|:----------------------------------------------------------------------|
| [#10308](https://github.com/oxsecurity/megalinter/issues/10308) | The LLM Advisor gets raw SARIF or nothing with `SARIF_REPORTER: true`   | [#10311](https://github.com/oxsecurity/megalinter/pull/10311)         |
| [#10309](https://github.com/oxsecurity/megalinter/issues/10309) | The default Google model is deprecated                                  | [#10312](https://github.com/oxsecurity/megalinter/pull/10312), merged |
| [#10310](https://github.com/oxsecurity/megalinter/issues/10310) | Outdated documentation of the Grafana dashboards and the Copilot agents | [#10313](https://github.com/oxsecurity/megalinter/pull/10313), merged |

In this scenario: `agent-run.sh` uses the learner profile, and the README has the traps of this walk. `docs/plugins.md`
says what a plugin taking every file changes for cspell.

## Looked at, and not a defect

- **bash-exec reports errors without blocking**: by design, `ERROR_ON_MISSING_EXEC_BIT: true` makes it block
- **18 log files counted for 19 linters** in Lab 3.5: the command of the agent compared dates. The 19 files are there
- **The hooks leave the shared configuration out after `--approve-repo`**: by design, only `--always-approve-repo` applies it
- **7 native linters took 29 and 73 seconds in two runs**, and 1 second in the next ones. The antivirus is suspected. It
  could not be reproduced on demand, so nothing was reported

## Not fixed and why

Pictures that show an older prompt or answer. Taking them again needs a signed-in browser or the VS Code walk:

- **Level 1**: `web/fork-after-init`, `web/pr-setup-error`, `1-3-setup`, `web/pr-mergebox-green`, `1-4-justify`, `1-4-debt`,
  `1-5-agents`, and the cut badge of `pr-feature-merged` and `pr-setup-merged`
- **Level 2**: `2-3-list`, `2-4-fixes`, `2-6-diff`, `2-6-flavor`, `2-7-check`, `2-9-reporters`, `web/pr-go-errors`
- **Level 3**: `3-1-extends`, `3-2-setup`, `3-2-where`, `3-5-pre`, `3-5-post`, `3-6-flavor`, `3-8-pay`, `3-9-plan`,
  `3-9-done`, `web/legacy-debt`

The workflow "Pull requests from learners' forks" of the course still fails at startup: it depends on the settings of the
organization.

## What this run did not cover

- **Labs 2.10 and 3.7**, which need accounts of third-party services. The fix of #10308 was tested by unit tests only
- **A real fork**: the approval of the workflows, the checks waiting for an approval after a fix commit, the issues turned off
- **The clicks in GitHub**: rulesets, settings, Security tab and packages were used through the API
- **Other agents** than Claude Code, and other systems than Windows
- **The French and Spanish labs** are checked for structure, not walked
- **An agent is not a beginner**: it reads past what a first-timer stops at. The clarity of the text was not really tested

## Left for the user

- Delete the package `megalinter-custom-flavor-patchwork-0101/megalinter-custom-flavor` of ghcr.io: the token of the GitHub CLI
  can not manage packages
