# Training e2e report, 2027-01-02, third walk, pictures of v11

Course commit: `0faa318`, then the branches of the pull requests below. MegaLinter: **v11.0.1**, the released version.
Agent: Claude Code 2.1.358, Sonnet, in the VS Code extension, on Windows. The user was away.

Scope given by the user: Labs 1.3, 2.11 and 3.6, and their pictures, which still showed the beta. **The three labs work
with v11.0.1.** Each one needed a correction of its text.

## Result

| Lab        | Agent       | Fidelity | Status      | Findings                                                                                                 |
|:-----------|:------------|:---------|:------------|:---------------------------------------------------------------------------------------------------------|
| 1.3        | Claude Code | F3       | FIXED       | The lists of linters were not visible before the question: defect of the setup skill                     |
| 2.11       | Claude Code | F3       | FIXED       | The prompt made the agent tell Dependabot to ignore v12. The corrected prompt was walked                 |
| 3.6        | Claude Code | F3       | FIXED       | The agent proposed the 23 linters of the local run, out of 42. The corrected text was not walked as such |
| All others |             |          | NOT COVERED | Out of the scope of this walk                                                                            |

- **Lab 1.3**: the setup pull request has 5 files, and MegaLinter v11.0.1 is red on it, as the lab says. No commit of fixes
  was pushed. After the correction of the skill, steps 1 and 2 were walked again in a clean repository
- **Lab 2.11**: the check passes. Nothing to upgrade, as the repository was already on v11
- **Lab 3.6**: release `v11.0.1` of the flavor, image built in 5 minutes, public package with the tag `latest`. Patchwork is
  green with it, in 1 min 27 instead of about 2 min 35. Its first run failed on cspell, which did not know the login in the
  `uses:` line, as the lab says

## How the state of each lab was reached

- **Lab 1.3**: new standalone copy of the course, not a fork
- **Labs 2.11 and 3.6**: the repository of an archived walk, moved to v11 with its skills refreshed. The shared
  configuration was created again. **The labs before them were not walked**
- **The flavor repository has the suffix `-ci`**, as the package of an older walk owns the name of the lab. The check of
  Lab 3.6 fails with the name of the lab, and passes in a copy of the course that has this name

## Pictures

| Lab  | Replaced                                                                                        | Left |
|:-----|:------------------------------------------------------------------------------------------------|:-----|
| 1.3  | All 12. `1-3-native-questions` is new                                                           | None |
| 2.11 | Both                                                                                            | None |
| 3.6  | All 3, the package page included. `beta` in `3-6-flavor` is the tag of the branches of a flavor | None |

Pictures of Labs 1.4, 1.5, 2.6, 2.9, 3.2, 3.4, 3.8 and 3.9 still show the beta. The home page of the course keeps its note
about them.

## Fixed in this run

| What                                                                                                                                                 | Pull request                                                                                |
|:-----------------------------------------------------------------------------------------------------------------------------------------------------|:--------------------------------------------------------------------------------------------|
| `megalinter-setup` skill: the lists of linters are not visible before the question ([#10390](https://github.com/oxsecurity/megalinter/issues/10390)) | [#10391](https://github.com/oxsecurity/megalinter/pull/10391), merged                       |
| Course: Lab 1.3 and its pictures                                                                                                                     | [megalinter-training#31](https://github.com/oxsecurity/megalinter-training/pull/31), merged |
| Course: Labs 2.11 and 3.6, their pictures, and step 2 of Lab 1.3 with the corrected skill                                                            | [megalinter-training#32](https://github.com/oxsecurity/megalinter-training/pull/32)         |

In this scenario, `vscode.ps1` runs the plugin commands out of any project, and gives the learner the refusals of
`agent-run.sh`. `drive.mjs` opens the trust dialog again after it was closed, and hides the folder of a second walk.

**A mistake of this walk**: `vscode.ps1`, started from the MegaLinter clone, changed its `.claude/settings.json`. The file
was restored, and the script corrected.

## Limits of the user

- **No repository approved nor trusted in MegaLinter**: `approved-repositories.json` is empty at the end
- **The trust dialog of Claude Code was accepted**, with the agreement of the user, for the 2 practice folders of this
  walk, in the learner profile. Both entries were removed at the end, and the list is the same as before the walk
- **No Docker on this computer**, for the learner either. GitHub built the image of the flavor

## What this run did not cover

- **The refresh of the git hooks by the upgrade** (Lab 2.11): they were not installed, as they need an approval
- **A major upgrade** in Lab 2.11: the repository was already on v11
- **A real fork**, the clicks in GitHub, other agents than Claude Code, other systems than Windows
- **The French and Spanish labs** are checked for structure, not walked
- **An agent is not a beginner, and one walk is one walk**

## Packages and repositories

| What                    | State                                                                                                         |
|:------------------------|:--------------------------------------------------------------------------------------------------------------|
| Package of the flavor   | `megalinter-custom-flavor-patchwork-ci/megalinter-custom-flavor`, **still there**: no permission to delete it |
| 4 practice repositories | Renamed with the suffix `-old-20270102-1848` and archived                                                     |

## Left for the user

- Review megalinter-training#32
- Delete the package of the flavor
