# Scenarios

Each scenario is a list of checks. `OK`, `FAIL` and `WARN` speak for themselves. `SKIP` means that the check could not run, with the reason: it is never a success.

| Scenario           | Script                                  | Runs on                        |
|--------------------|-----------------------------------------|--------------------------------|
| `images`           | `scripts/registry.py`, `scripts/e2e.py` | This computer, without Docker  |
| `install`          | `ci/e2e/install.py`                     | Linux                          |
| `pull-request`     | `scripts/pull_request.py`               | GitHub Actions, checked by API |
| `features`         | `ci/e2e/features.py`                    | Linux                          |
| `native`           | `ci/e2e/native_mode.py`                 | Linux, ARM, macOS, Windows     |
| `configuration`    | `ci/e2e/configuration.py`               | Linux                          |
| `edge-cases`       | `ci/e2e/edge_cases.py`                  | Linux, macOS, Windows          |
| `options`          | `ci/e2e/options.py`                     | Linux, macOS, Windows          |
| `merge-requests`   | `ci/e2e/merge_requests.py`              | Linux                          |
| `reporters`        | `ci/e2e/reporters.py`                   | Linux                          |
| `performance`      | `ci/e2e/performance.py`                 | Linux                          |
| `hooks`            | `ci/e2e/precommit_hooks.py`             | Linux, Windows                 |
| `custom-flavor`    | `ci/e2e/custom_flavor.py`               | Linux                          |
| `flavors`          | `ci/e2e/flavors.py`                     | Linux, one job by flavor       |
| `standalone`       | `ci/e2e/standalone.py`                  | Linux                          |
| `heavy-repository` | `ci/e2e/heavy_repository.py`            | Linux, Windows                 |
| `local-native`     | `ci/e2e/native_mode.py`                 | This computer                  |
| `claude-plugin`    | `ci/e2e/claude_plugin.py`               | This computer                  |

## What they prove

- **images**: every flavor and linter image is published, and its compressed size against the reference version
- **install**: `--install` for each CI system, `--upgrade`, and a lint with the generated configuration
- **pull-request**: the generated workflow in a real pull request. Only the changed files are linted, one comment is posted then updated, the fixes are committed only when no other error remains, the statuses and the artifact are there, `skip fix` is respected, and the corrected pull request is green
- **features**: report files, SARIF accepted by GitHub code scanning, fixes, filters, blocking rules and thresholds, `PRE_COMMANDS` and `POST_COMMANDS`, masked secrets, local and remote `EXTENDS`, plugins, `--prerun`, options of `mega-linter-runner`, `--linter`, podman
- **native**: `--doctor`, `--prerun`, `--native-setup`, lint, fixes, trusted and untrusted commands, install and uninstall of a linter, and the git hooks of `--install-hooks`
- **configuration**: the documented options that change what is checked, displayed or written, the folders, and the mistakes of a user. A mistake must give a message that names the option, never a Python traceback
- **edge-cases**: names of files with spaces, accents, emoji, quotes or a leading dash, links, empty and very long files, in Docker and in native mode, on all the files and on the changed ones
- **options**: the options of `mega-linter-runner` and the settings of native mode that no other scenario uses. Folders, containers, owner of the files, mistakes refused with a message, and the upload of the dashboards to four fake providers. In native mode: a home folder with a space and an accent, three runs started together, the cache of the results, a computer without any runtime, no network, and the variables given to the linters
- **merge-requests**: the comments of GitLab, Azure Repos and Bitbucket on fake servers that keep them. One comment, on the right merge request, updated by the next run, and no crash when the server refuses. Then the answer of each LLM provider. No token in the logs
- **reporters**: what the API, webhook, Redis, email, File.io and Jira reporters and the LLM Advisor send, received by fake endpoints
- **performance**: the same runs with both versions, alternated on the same machine
- **hooks**: the four hooks of `.pre-commit-hooks.yaml` with the pre-commit framework
- **custom-flavor**: the generator, the builder, and a lint with the image it built
- **flavors**: a flavor on every test fixture of the repository, against the reference version: linters that disappeared, find nothing anymore, or became slower
- **standalone**: the image of single linters, each on the fixtures of its linter
- **heavy-repository**: a real project of 7 500 files, [Apache Superset](https://github.com/apache/superset) at a fixed version. The time MegaLinter itself needs on all the files, then on a few changed files, against the reference version. Native mode on all the files, again with its cache, then on two files. In `full`, every linter of the main image on every file, compared like the flavors
- **claude-plugin**: the MegaLinter plugin of Claude Code, installed from its marketplace. Three sessions with everyday requests: set MegaLinter up, list the errors, fix them. The right skills are used, nothing else is changed, MegaLinter passes at the end, and no rule was disabled to get there

## Thresholds

An increase counts when it exceeds both the percentage and the absolute value (`THRESHOLDS` in `scripts/results.py`):

| Measure  | WARN             | FAIL             |
|----------|------------------|------------------|
| Size     | +5 % and +20 MB  | +10 % and +50 MB |
| Duration | +10 % and +1.5 s | +25 % and +3 s   |

Each measure is compared with the reference version when the same job ran both, and with the median of the last 5 runs. Against past runs, a slower duration is only a warning: the runners are not equally fast every day. The same goes for pulls, installs and single runs.

## Keep the scenarios up to date

A change of MegaLinter that a scenario relies on, or that no scenario covers yet, updates this skill **in the same pull request**. Otherwise the next run reports a false regression, or misses a real one.

| Change                                                        | To update                                                                                                                                |
|---------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------|
| Linter of the demo project (options, rules, errors, removal)  | `ci/e2e/demo.py`, and the expected linters in the scenarios using it                                                                     |
| Linter added or removed                                       | Nothing: read from the descriptors and `megalinter/removed_linters.py`. `MAIN_LINTERS` in `scripts/e2e.py` when it must be in `standard` |
| Flavor added or removed                                       | Nothing in `full`. `MAIN_FLAVORS` in `scripts/e2e.py` when it must be in `standard`                                                      |
| Reporter added or changed                                     | `ci/e2e/reporters.py`: a fake endpoint, and what it must receive                                                                         |
| Comments of a Git platform, provider of the LLM Advisor       | `ci/e2e/merge_requests.py`                                                                                                               |
| Selection or names of the files                               | `ci/e2e/edge_cases.py`                                                                                                                   |
| Option of `.mega-linter.yml`                                  | `ci/e2e/configuration.py`                                                                                                                |
| Variable or behavior of the core                              | `ci/e2e/features.py`                                                                                                                     |
| Option of `mega-linter-runner`                                | `ci/e2e/options.py`, `ci/e2e/features.py`, `ci/e2e/install.py` or `ci/e2e/native_mode.py`                                                |
| Files generated by `--install`, workflow of the pull requests | `ci/e2e/install.py`, `scripts/pull_request.py`                                                                                           |
| Native mode, git hooks, `.pre-commit-hooks.yaml`              | `ci/e2e/native_mode.py`, `ci/e2e/precommit_hooks.py`, `ci/e2e/heavy_repository.py`                                                       |
| Agent skills and sub-agents of `skills/`                      | `ci/e2e/claude_plugin.py`                                                                                                                |
| Generator or builder of custom flavors                        | `ci/e2e/custom_flavor.py`                                                                                                                |
| Names, registries or tags of the images                       | `scripts/registry.py`, `ci/e2e/common.py`                                                                                                |
| Fixed bug listed in the traps below                           | Remove the trap, and make its check fail instead of warn                                                                                 |

The scenarios run on published versions. A check of something that is not released yet must not fail on the reference version.

## Not covered

- CI systems other than GitHub Actions: only their generated files, and their comments on fake servers
- The Hugging Face provider of the LLM Advisor: it needs libraries that are not in the images
- Server mode: its worker image is not published
- Native mode on Intel Macs: not supported
- `--approve-repo`: it needs an interactive terminal
- The plugin in other coding agents than Claude Code, and its CI and Docker modes

## Findings waiting for a published fix

Once the fix is in the tested version, make the check strict and remove the line.

| Finding                                                                                                                   | Fix    | Then                                                                                            |
|---------------------------------------------------------------------------------------------------------------------------|--------|-------------------------------------------------------------------------------------------------|
| Hiding private keys removes results of the linters (devskim: 1 error instead of 189 on Superset)                          | #10107 | Compare `REPOSITORY_DEVSKIM` in the `heavy-full` job: its errors must come back                 |
| A linter that passes keeps the findings of the previous run in the JSON report                                            | #10108 | Add a check: fix a file, run again without deleting `megalinter-reports`, and expect no finding |
| Native ruff lints only the files that fit in a Windows command line                                                       | #10109 | `HEAVY-NATIVE-*-TRUNCATED` fails instead of warning                                             |
| Native shellcheck gives no findings                                                                                       | #10112 | Empty `WITHOUT_FINDINGS` in `ci/e2e/native_mode.py`                                             |
| A refused comment on Azure, or an endpoint without answer, stops or blocks the run. The GitLab token is in the debug logs | #10121 | `AZURE-REFUSED` and `GITLAB-NO-TOKEN-IN-LOG` pass                                               |
| Downloads of plugins and remote rules are not tried again                                                                 | #10122 | Nothing: it can not be provoked here                                                            |
| Changed files with accents, emoji or non-latin names are not linted                                                       | #10125 | The checks of `edge-cases` on changed files pass                                                |
| Native installs stop at the first network error                                                                           | #10129 | Nothing: it can not be provoked here                                                            |
| `SHOW_ELAPSED_TIME`, `CONSOLE_REPORTER_SECTIONS` and `LOG_LEVEL` do not follow the documentation                          | #10133 | Their checks in `configuration` pass                                                            |
| A relative report folder or workspace is not found in Docker                                                              | #10135 | `CONF-WORKSPACE-FOLDER` and the checks on folders of `configuration` pass                       |
| Broken symbolic links are sent to the linters                                                                             | #10137 | The checks on links of `edge-cases` pass                                                        |
| Mistakes in the configuration display a Python traceback                                                                  | #10139 | The checks on mistakes of `configuration` pass                                                  |
| grype reaches its time limit                                                                                              | #10141 | No `REPOSITORY_GRYPE` warning in `flavors` for this reason                                      |
| The summary is posted on the wrong GitLab merge request                                                                   | #10144 | `GITLAB-COMMENT`, `GITLAB-COMMENT-UPDATED` and `GITLAB-FORK` pass                               |
| `--no-remove-container` is ignored, wrong options display a stack trace, a missing `--path` is created                    | #10146 | `OPTION-CONTAINER`, `OPTION-PATH-MISSING` and `OPTION-WRONG-*` pass                             |
| Native runs started together fail during the installation                                                                 | #10148 | `NATIVE-SAME-TIME` passes                                                                       |
| `--upload-dashboards` displays `Uploaded` when Kibana or New Relic refuses                                                | #10150 | `DASHBOARDS-ELASTIC-REFUSED` and `DASHBOARDS-NEWRELIC-REFUSED` pass                             |
| `NATIVE_OFFLINE` does not prevent pip, npm, gem and go from using the network                                             | #10152 | `NATIVE-OFFLINE` passes                                                                         |
| Native mode: a change in an extended configuration file does not lint the files again                                     | #10154 | `NATIVE-EXTENDED-CONFIG` passes                                                                 |
| Secrets in the output of formatters are sent to the provider of the LLM Advisor                                           | #10156 | `LLM-NO-SECRET` passes                                                                          |
| Windows, native mode: a linter stopped after its time limit keeps running                                                 | #10158 | `NATIVE-TIME-LIMIT` passes                                                                      |
| 52 linters always report 1 error, whatever they find                                                                      | #10143 | `FINDINGS-DROPPED` can compare them too                                                         |

## Expected behaviors

They can look like bugs. Never open an issue for them, and add here the ones the user confirms.

- The generated workflow pushes no commit, and opens no pull request, with the fixes as long as MegaLinter finds other errors: they must be fixed first (`PR-NO-FIX-COMMIT-WITH-ERRORS` checks it, #10111 was closed for this reason)

## Traps

- The server of GitLab gives two numbers to a merge request. `merge-requests` uses different ones, with another merge request that has the wrong number: with the same value for both, the bug of #10144 would stay invisible
- With `LLM_ADVISOR_ENABLED: true` and no API key, the LLM Advisor is disabled without any message: every generated workflow defines this variable, most of the repositories have no key
- With read-only sources, ruff fails because it writes its cache there: it is not a bug of MegaLinter
- The report folder holds the configuration generated for some linters, even when every reporter is disabled
- Preparing the database of grype takes 80 to 300 seconds on a runner, whatever the version of MegaLinter: a slower flavor can be grype alone
- The `beta` git tag and branch are from July 2025: only the images are up to date. The lists of flavors and linters, the fixtures and the `pre-commit` hooks of `beta` are read from `main` (`SOURCE_REFS` in `ci/e2e/common.py`)
- The images of single linters are not rebuilt on `beta` when the repository variable `BETA_LINTERS_ENABLED` is `false`: with `--release beta`, `--linter` runs the images of the last release, and a fix is visible there only after the next one
- Native mode has no stable release yet: nothing to compare with in the same job, only with the past runs
- GitHub refuses a push holding a secret, even a fake one: the fixtures are fetched by the jobs from `oxsecurity/megalinter`, and the scripts build fake tokens from parts
- Native shellcheck gives no structured findings: its SARIF converter is not installed in native mode (`WITHOUT_FINDINGS` in `ci/e2e/native_mode.py`)
- A linter in both `ENABLE_LINTERS` and `DISABLE_LINTERS` stays enabled, unless `ENABLE_DISABLE_LINTERS_PRIORITY` is `DISABLE`
- The folder of a `--linter` report is in lowercase: `megalinter-reports/python_ruff`
- The commit of the fixes is pushed with the token of the workflow: GitHub starts no run for it
- On a pull request, `GITHUB_SHA` is the merge commit: MegaLinter posts its statuses there
- On Windows, native ruff lints only the files that fit in a command line, and MegaLinter says so: `heavy-repository` warns, and fails when files are left out silently
- `claude-plugin` depends on a model: the same request can take another path. Read the session in `logs/<name>.log` before calling a failure a bug of a skill
- The plugin is the one of the default branch, what the users install, whatever the tested version
- Docker writes files owned by root: `Context.own` takes them back before the next step
