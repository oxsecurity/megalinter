# Training e2e report, 2026-12-28, two walks after the latest MegaLinter changes

Course branches: [megalinter-training#23](https://github.com/oxsecurity/megalinter-training/pull/23) (merged between
the walks), then [megalinter-training#24](https://github.com/oxsecurity/megalinter-training/pull/24). MegaLinter version
taught: beta. Agent: Claude Code, Sonnet, permission mode auto, on Windows. The practice repositories are throwaway public repositories.

The labs were first updated for the pull requests merged since the last walk, then walked twice. These pull requests
are #10204, #10213, #10216, #10217, #10219, #10220, #10222 and #10225.

| Walk | Agent                 | Practice repository | Purpose                                                      |
|:-----|:----------------------|:--------------------|:-------------------------------------------------------------|
| 1    | Headless, by a script | Standalone copy     | Find what the changes of MegaLinter broke                    |
| 2    | VS Code window        | Real new fork       | Do what a trainee does, and take the outdated pictures again |

## Result

| Lab          | Walk 1      | Walk 2      | Notes                                                                              |
|:-------------|:------------|:------------|:-----------------------------------------------------------------------------------|
| 1.1          | READ        | READ        | The tools were already installed                                                   |
| 1.2 to 1.6   | OK or FIXED | OK or FIXED | Walk 2 creates the fork. Level 1 audit passes                                      |
| 2.1 to 2.9   | OK or FIXED | OK or FIXED | Each audit passes                                                                  |
| 2.10         | NOT COVERED | NOT COVERED | No Google AI Studio key                                                            |
| 2.11 to 2.13 | OK or FIXED | OK or FIXED | Each audit passes                                                                  |
| 3.1 to 3.6   | OK or FIXED | OK or FIXED | Lab 3.4 replayed from its start with the corrected prompt                          |
| 3.7          | NOT COVERED | NOT COVERED | No Grafana Cloud account made for tests                                            |
| 3.8, 3.9     | OK or FIXED | OK or FIXED | Legacy repository made green in 8 pull requests, about 45 minutes for the capstone |

At the end of walk 2, 26 checks of Level 3 out of 28 pass: all but Labs 2.10 and 3.7.

## Impacts of the merged pull requests

- **`--always-approve-repo`** (#10219): Lab 2.8 approves once with `--approve-repo` to read what it lists, then
  proposes `--always-approve-repo` for the fork of the learner, and says why a shared repository keeps the first one.
  Lab 3.9 removes both approvals
- **Approval kept after harmless changes** (#10219) and **new message of the hooks** (#10216): Lab 2.8
- **`latest` tag of a custom flavor** (#10217): Lab 3.6 uses the `beta` image
- **Ignored settings listed at the end of a native run** (#10220): Lab 3.1
- **`--native-setup` replaces the list** (#10213): Labs 2.2 and 2.13
- **Reports not ready in `POST_COMMANDS`** (#10211): Lab 3.5
- No impact: #10204, #10222 and #10225

## Fixed in the course

Between the walks (#23):

- **Checks**: one comment can justify several disabled linters, and the committed MegaLinter sub-agents are not read
  as code of the learner
- **Labs 1.4, 2.8, 3.3**: the prompts say in which pull request, or on which branch, the work goes
- **Lab 2.11**: the prompt keeps MegaLinter on the beta, some agents pinned a released version
- **Lab 3.4**: the hackathon page holds two notes. An agent could remove the only one in Lab 2.5
- **Lab 3.9**: the hooks of the legacy clone need an approval too

After walk 2 (#24):

- **Lab 1.6, check**: it passed before the merge of the feature, with the pull requests of the previous labs
- **Labs 1.4 and 2.2**: what to do with the files that the first native run rewrites
- **Labs 2.4 and 2.5**: pre-commands for pylint and ty only. In CI, pyright finds the packages by itself
- **Labs 2.7 and 3.3**: the checks of a fix commit of MegaLinter wait for an approval (`action_required`). The fork
  of walk 2 showed it
- **Lab 2.9**: the prompt asks for the single merged SARIF report. The agent uploaded one report per linter: the pull
  request was green, then `main` failed, as GitHub accepts at most 25
- **Lab 2.13**: only the Go linters run natively. The agent added osv-scanner too, which breaks the check of Lab 2.2
- **Lab 3.4**: the prompt asks for `file_extensions: ["*"]`. The linter of the first try checked no file and stayed green
- **Lab 3.8**: how to find the failing linters without Docker
- **Pictures** taken again: Labs 1.4, 2.8, 2.11, 3.4 and 3.6. The one of Lab 2.13 is cropped

## Problems of MegaLinter

| Issue                                                           | Problem                                                                   | Pull request                                                                          |
|:----------------------------------------------------------------|:--------------------------------------------------------------------------|:--------------------------------------------------------------------------------------|
| [#10231](https://github.com/oxsecurity/megalinter/issues/10231) | Dead links in the agent skills                                            | [#10242](https://github.com/oxsecurity/megalinter/pull/10242), merged                 |
| [#10232](https://github.com/oxsecurity/megalinter/issues/10232) | osv-scanner prints an error when there is no lock file                    | [#10241](https://github.com/oxsecurity/megalinter/pull/10241), merged                 |
| [#10233](https://github.com/oxsecurity/megalinter/issues/10233) | A plugin loaded by a native run stays for every repository of the machine | [#10243](https://github.com/oxsecurity/megalinter/pull/10243), merged                 |
| [#10234](https://github.com/oxsecurity/megalinter/issues/10234) | Capital letters kept in the image name of a custom flavor                 | [#10236](https://github.com/oxsecurity/megalinter/pull/10236), open, by a contributor |
| [#10237](https://github.com/oxsecurity/megalinter/issues/10237) | File filters ignored without a word in project mode                       | [#10244](https://github.com/oxsecurity/megalinter/pull/10244), merged                 |
| [#10247](https://github.com/oxsecurity/megalinter/issues/10247) | Dead links to the installation page and to images                         | [#10249](https://github.com/oxsecurity/megalinter/pull/10249), merged                 |
| [#10254](https://github.com/oxsecurity/megalinter/issues/10254) | The setup skill says nothing of the Security tab                          | [#10255](https://github.com/oxsecurity/megalinter/pull/10255), merged                 |
| [#10256](https://github.com/oxsecurity/megalinter/issues/10256) | The skills ignore the approval stored by the user                         | [#10258](https://github.com/oxsecurity/megalinter/pull/10258), open                   |
| [#10259](https://github.com/oxsecurity/megalinter/issues/10259) | A plugin can be valid and check no file                                   | [#10260](https://github.com/oxsecurity/megalinter/pull/10260), open                   |

## Deviations from the labs

- Labs 2.10 (Google AI Studio key) and 3.7 (Grafana Cloud account) are read, not walked
- The ruleset of Lab 1.6 is created with the API (F2). In walk 2, the form was filled by clicks and matched the lab,
  but GitHub asked to confirm the access, which only the user can do
- Docker is forbidden in the profile of the learner agent. Some native runs were refused because of it, and
  allowed by an answer of the learner
- In Level 3, the agent is told to create new repositories, because the old names redirect to archived ones
- Lab 3.6 publishes in a package that exists from a previous walk: the new repository first needs the Write role in the
  settings of the package. A learner does not see this, as their package is new

## Not fixed, and why

- **The workflow of the course that greets the pull requests of forks fails at startup**: a policy of the repository
  settings
- `skills update` tells of a new skill, `sync-dashboards`: it also reads the contributor skills of the repository. The
  agent did not install it

## What these walks did not cover

- Labs 2.10 and 3.7, and the other coding agents
- French and Spanish: checked for structure, markers and content against the English page, not walked
