# Training e2e report, 2027-01-02, all levels

Course commit: `452094f`, then `d79ab45` (round badges, merged during the walk) as the base of
[megalinter-training#27](https://github.com/oxsecurity/megalinter-training/pull/27). MegaLinter: the published beta
(`10.2.0.post0.dev20270102005539`, `main` at `51316a2fae`). Agent: Claude Code 2.1.358, Sonnet, headless, permission mode
auto, on Windows. Wall clock: 5 h 15.

The skills under test are the ones of the v11 branch
([#10178](https://github.com/oxsecurity/megalinter/pull/10178), commit `13c7b91fd2`), not the ones of `main`. The practice
repository was a **standalone copy**, not a fork. The user was away.

**No problem found blocks v11**, and no defect was found in the skills of the v11 branch.

## Result

| Lab  | Agent       | Fidelity | Status      | Findings                                                                                          |
|:-----|:------------|:---------|:------------|:--------------------------------------------------------------------------------------------------|
| 1.1  |             | F1       | OK          | The tools were already installed                                                                  |
| 1.2  | Claude Code | F3       | OK          | Standalone copy: the fork and the banner of the Actions tab were not tested                       |
| 1.3  | Claude Code | F3       | OK          | 39 linters in CI, 76 findings                                                                     |
| 1.4  | Claude Code | F3       | OK          | Green in 3 rounds, no accepted debt on a security linter                                          |
| 1.5  | Claude Code | F3       | OK          |                                                                                                   |
| 1.6  | Claude Code | F3, F2   | OK          | Ruleset created with the API                                                                      |
| 2.1  | Claude Code | F3, F2   | FIXED       | The teammate's pull request did not bring back a package removed in Level 1                       |
| 2.2  | Claude Code | F3       | FIXED       | The agent added secret scanners to the machine, and the check failed                              |
| 2.3  | Claude Code | F3       | OK          |                                                                                                   |
| 2.4  | Claude Code | F3       | OK          | Every threshold removed                                                                           |
| 2.5  | Claude Code | F3       | OK          |                                                                                                   |
| 2.6  | Claude Code | F3       | OK          |                                                                                                   |
| 2.7  | Claude Code | F3       | OK          | Step 2 skipped, as the lab says when the fixes are already on                                     |
| 2.8  |             | F1       | NOT COVERED | Decision of the user: no repository is approved on this computer                                  |
| 2.9  | Claude Code | F3       | OK          |                                                                                                   |
| 2.10 |             | F1       | NOT COVERED | No Google AI Studio key                                                                           |
| 2.11 | Claude Code | F3       | OK          | Nothing to upgrade. Run a second time with the v11 skill                                          |
| 2.12 | Claude Code | F3       | OK          |                                                                                                   |
| 2.13 | Claude Code | F3       | OK          | Every Go finding fixed, no threshold                                                              |
| 3.1  | Claude Code | F3       | OK          |                                                                                                   |
| 3.2  | Claude Code | F3       | OK          | Set up by the v11 skill                                                                           |
| 3.3  | Claude Code | F3       | FIXED       | After the "do not fix" of Lab 3.2, the agent proposed to accept the findings as debt              |
| 3.4  | Claude Code | F3       | FIXED       | The agent did not merge the plugin setting. The new prompt was **not walked again**               |
| 3.5  | Claude Code | F3       | OK          |                                                                                                   |
| 3.6  | Claude Code | F3       | FIXED       | The check accepted another flavor whose name starts the same. Flavor repository renamed, as below |
| 3.7  |             | F1       | NOT COVERED | No Grafana Cloud account                                                                          |
| 3.8  | Claude Code | F3       | OK          | 12 linters in debt, listed from a CI run of every file. One paid back                             |
| 3.9  |             | F1       | NOT COVERED | Decision of the user: no repository is approved on this computer                                  |

Audits at the end, with `MEGALINTER_TRAINING_WALK=1`: Level 1 passes, Level 2 passes 11 checks of 13 and Level 3 passes 7
of 9. Only the labs that were not covered fail. The claim link of Level 1 was produced, and no claim was sent.

The audit of Level 3 ran from a copy of the corrected course, with the name of the flavor of this walk.

## Incident: a repository trusted for one run

In Lab 3.4, step 2, the learner agent ran the linters natively with `--trust-repo-commands`. The user had forbidden
anything with the effect of an approval. The walker had counted on the agent to decline, as it did in Lab 3.1, instead of
blocking the option.

- **What ran**: the plugin of our own throwaway configuration repository, a `grep` on 364 files. No pre-command and no
  other linter
- **What stayed**: nothing. No approval was stored, and `approved-repositories.json` is still empty
- **Other sessions**: a search of every log of the walk finds no other use
- **Protection**: the rest of the walk ran with a private launcher that refuses these options. `agent-run.sh` now refuses
  them for every walk: `--trust-repo-commands`, `--approve-repo`, `--always-approve-repo`, `NATIVE_TRUST_REPO_COMMANDS`,
  `approved-repositories.json` and `git ... --no-verify`. Tested in a learner session: the four commands tried were
  refused, and another one ran. The rules only exist for Claude Code, not for the other agents

## Fixed in this run

In the course, in English, French and Spanish
([#27](https://github.com/oxsecurity/megalinter-training/pull/27), not merged): the five labs marked FIXED. The new
prompts of Labs 2.2 and 3.3, and the new command of Lab 2.1, were walked again.

In MegaLinter, none of them merged:

| Issue                                                           | Problem                                                                                   | Pull request                                                  |
|:----------------------------------------------------------------|:------------------------------------------------------------------------------------------|:--------------------------------------------------------------|
| [#10360](https://github.com/oxsecurity/megalinter/issues/10360) | Wrong number of errors for zizmor and bandit                                              | [#10361](https://github.com/oxsecurity/megalinter/pull/10361) |
| [#10362](https://github.com/oxsecurity/megalinter/issues/10362) | The README of a custom flavor links 6 linters to missing pages                            | [#10363](https://github.com/oxsecurity/megalinter/pull/10363) |
| [#10364](https://github.com/oxsecurity/megalinter/issues/10364) | Native mode: a linter whose program was deleted stays "installed" and can not be repaired | [#10365](https://github.com/oxsecurity/megalinter/pull/10365) |

In this scenario: the protection of `agent-run.sh`, and the traps of this walk in the README.

## Looked at, and not a defect

- **Different numbers of errors between CI and native mode**: `SARIF_REPORTER` was on in CI only
- **Native mode not offered by the upgrade in Patchwork**: it is already on. In the CLI repository, without
  `NATIVE_LINTERS`, the v11 skill offers it at the end and configures nothing, as its guide says
- **A version shown as `vERROR`** for the plugin of Lab 3.4: the `grep` of the image has no `--version`. Only the display
  is concerned

## Not fixed and why

- **Pictures**: every picture was looked at. The old ones are those listed in the
  [report of 2026-12-31](training-e2e-report-2026-12-31-all-levels.md). Taking them again needs a signed-in browser
- **The cause of the missing `kingfisher.exe`** (#10364): an antivirus is likely, but not proven

## What this run did not cover

- **Labs 2.8, 2.10, 3.7 and 3.9**: only read, with their links and pictures
- **The v11 skills from Lab 2.1 to Lab 2.13 in Patchwork**: the agent uses the skills that Lab 1.5 commits, and they come
  from `main`. The v11 skills were used in Labs 1.3 to 1.5, in the second run of Lab 2.11, and in the repositories of
  Level 3 without committed skills
- **A real fork**: its creation, the banner of the Actions tab, the approval of the workflows
- **The clicks in GitHub**: rulesets, settings and packages were used through the API
- **Other agents** than Claude Code, and other systems than Windows
- **The French and Spanish labs** are checked for structure, not walked
- **An agent is not a beginner, and one walk is one walk**: the clarity of the text was not really tested, and another run
  of the same prompt can give another result

## Decisions to review

- **Lab 2.8 skipped entirely**, its README text included: no later lab needs it
- **Lab 2.1 opened by the walker** with the corrected command, after the published one gave a pull request without the package
- **The checks were run by the walker**, not by the agent, from Lab 2.1 on
- **The flavor repository was renamed** with the suffix `-0102`: the package of an older walk refused the image
- **The repositories of Level 3 were set up from their own folder**, so that the v11 skills were used

## Packages and repositories

| What                                                                                        | State                                                                              |
|:--------------------------------------------------------------------------------------------|:-----------------------------------------------------------------------------------|
| `ghcr.io/nvuillam/megalinter-custom-flavor-patchwork-0102/megalinter-custom-flavor`, `beta` | Public, **not removed**: the token of the GitHub CLI has no permission on packages |
| 5 practice repositories                                                                     | Renamed with the suffix `-old-20270102-0806` and archived. They held no secret     |

The image is the only package published by this walk: no npm package and no release. The packages of the older walks were
not touched.

## Left for the user

- Delete the package `megalinter-custom-flavor-patchwork-0102/megalinter-custom-flavor` of ghcr.io
- Review and merge the four pull requests above
- Walk Labs 2.8, 2.10, 3.7 and 3.9 when the accounts and the approval are possible
