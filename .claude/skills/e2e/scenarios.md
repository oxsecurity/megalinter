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
| `security`         | `ci/e2e/security.py`                    | Linux, macOS, Windows          |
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
| `training`         | `scenarios/training/README.md`          | This computer, only when named |

## What they prove

- **images**: every flavor and linter image is published, and its compressed size against the reference version
- **install**: `--install` for each CI system, `--upgrade`, and a lint with the generated configuration
- **pull-request**: the generated workflow in a real pull request. Only the changed files are linted, one comment is posted then updated, the fixes are committed only when no other error remains, the statuses and the artifact are there, `skip fix` is respected, and the corrected pull request is green
- **features**: report files, SARIF accepted by GitHub code scanning, fixes, filters, blocking rules and thresholds, `PRE_COMMANDS` and `POST_COMMANDS`, masked secrets, local and remote `EXTENDS`, plugins, `--prerun`, options of `mega-linter-runner`, `--linter`, podman
- **native**: the engine installed as on a computer without Python (`uv` downloads the version it chooses, #10375), `--doctor`, `--prerun`, `--native-setup`, lint, fixes, trusted and untrusted commands, `--native --always-approve-repo`, a plugin that the next runs do not know, install and uninstall of a linter, a linter whose program was deleted, and the git hooks of `--install-hooks`
- **configuration**: the documented options that change what is checked, displayed or written, the folders, and the mistakes of a user. A mistake must give a message that names the option, never a Python traceback
- **edge-cases**: names of files with spaces, accents, emoji, quotes or a leading dash, links, notebooks, empty and very long files, in Docker and in native mode, on all the files and on the changed ones
- **options**: the options of `mega-linter-runner` and the settings of native mode that no other scenario uses. Folders, containers, owner of the files, mistakes refused with a message, and the upload of the dashboards to four fake providers. In native mode: a home folder with a space and an accent, three runs started together, the cache of the results, a computer without any runtime, no network, and the variables given to the linters
- **security**: a hostile repository. In Docker: a linter can not read the secrets in its variables nor in the other processes, no secret is in the log and the reports, the Python files of the repository do not replace the modules of MegaLinter, even when the shell of the job starts in the sources. The output of a linter can not send commands to GitHub Actions or Azure Pipelines, nor leave its code block. In native mode: the settings of package managers and runtimes, and the programs planted in the repository and its `node_modules/.bin`, are not used. Everywhere: the names of files and folders are never run as commands
- **merge-requests**: the comments of GitLab, Azure Repos and Bitbucket on fake servers that keep them. One comment, on the right merge request, updated by the next run, and no crash when the server refuses. Then the answer of each LLM provider. No token in the logs
- **reporters**: what the API, webhook, Redis, email, File.io and Jira reporters and the LLM Advisor send, received by fake endpoints
- **performance**: the same runs with both versions, alternated on the same machine
- **hooks**: the four hooks of `.pre-commit-hooks.yaml` with the pre-commit framework
- **custom-flavor**: the generator, the builder, and a lint with the image it built
- **flavors**: a flavor on every test fixture of the repository, against the reference version: linters that disappeared, find nothing anymore, or became slower
- **standalone**: the image of single linters, each on the fixtures of its linter. SARIF is active there: it must find problems, and MegaLinter must read them in its output (`<LINTER>-FINDINGS`)
- **heavy-repository**: a real project of 7 500 files, [Apache Superset](https://github.com/apache/superset) at a fixed version. The time MegaLinter itself needs on all the files, then on a few changed files, against the reference version. Native mode on all the files, again with its cache, then on two files. In `full`, every linter of the main image on every file, compared like the flavors
- **claude-plugin**: the MegaLinter plugin of Claude Code, installed from its marketplace. Three sessions with everyday requests: set MegaLinter up, list the errors, fix them. The right skills are used, nothing else is changed, MegaLinter passes at the end, and no rule was disabled to get there
- **training**: the free course works for a learner. Every prompt gives what the lab says, every picture shows what the text describes, and the audit of each lab passes on the state the lab produces. Its own traps are in [its README](scenarios/training/README.md)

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
| Protection against the analyzed repository, hidden secrets    | `ci/e2e/security.py`                                                                                                                     |
| Option of `mega-linter-runner`                                | `ci/e2e/options.py`, `ci/e2e/features.py`, `ci/e2e/install.py` or `ci/e2e/native_mode.py`                                                |
| Files generated by `--install`, workflow of the pull requests | `ci/e2e/install.py`, `scripts/pull_request.py`                                                                                           |
| Native mode, git hooks, `.pre-commit-hooks.yaml`              | `ci/e2e/native_mode.py`, `ci/e2e/precommit_hooks.py`, `ci/e2e/heavy_repository.py`                                                       |
| Agent skills and sub-agents of `skills/`                      | `ci/e2e/claude_plugin.py`                                                                                                                |
| Procedure or scripts of the training walk                     | `scenarios/training/README.md` and its `reference/runbook.md`. The labs: `training-impact` skill                                         |
| Generator or builder of custom flavors                        | `ci/e2e/custom_flavor.py`                                                                                                                |
| Names, registries or tags of the images                       | `scripts/registry.py`, `ci/e2e/common.py`                                                                                                |
| Fixed bug listed in the traps below                           | Remove the trap, and make its check fail instead of warn                                                                                 |

The scenarios run on published versions. A check of something that is not released yet must not fail on the reference version.

## Not covered

- CI systems other than GitHub Actions: only their generated files, and their comments on fake servers
- The Hugging Face provider of the LLM Advisor: it needs libraries that are not in the images
- Server mode: its worker image is not published
- Tags published for a custom flavor image: the scenario publishes nothing. `megalinter/tests/test_megalinter/custom_flavor_builder_test.py` runs this step with a fake `docker`
- Native mode on Intel Macs: not supported
- `--approve-repo`, and `--always-approve-repo` without `--native`: they need an interactive terminal
- The plugin in other coding agents than Claude Code, and its CI and Docker modes

## Findings waiting for a published fix

Once the fix is in the tested version, make the check strict and remove the line.

| Finding                                                                                           | Issue | Check to make strict                                                           |
|---------------------------------------------------------------------------------------------------|-------|--------------------------------------------------------------------------------|
| With SARIF, black gives one finding on an unrelated file, instead of one on each file to reformat | #9763 | `FINDINGS-FILES` in `features.py`, `NATIVE-FINDINGS-FILES` in `native_mode.py` |

## Expected behaviors

They can look like bugs. Never open an issue for them, and add here the ones the user confirms.

- The generated workflow pushes no commit, and opens no pull request, with the fixes as long as MegaLinter finds other errors: they must be fixed first (`PR-NO-FIX-COMMIT-WITH-ERRORS` checks it, #10111 was closed for this reason)
- Fixes are never pushed directly to the default branch, nor to `main` or `master`, by the generated workflow or by the Updated Sources reporter (Azure Pipelines, Bitbucket)

## Traps

- The server of GitLab gives two numbers to a merge request. `merge-requests` uses different ones, with another merge request that has the wrong number: with the same value for both, the bug of #10144 would stay invisible
- With `LLM_ADVISOR_ENABLED: true` and no API key, the LLM Advisor is disabled without any message: every generated workflow defines this variable, most of the repositories have no key
- With read-only sources, ruff fails because it writes its cache there: it is not a bug of MegaLinter
- Fewer findings than `v10.2.0` with the same version of the tool, checked on 2026-12-27: osv-scanner skips the excluded `.wireit` folders of the fixtures (#9758), prettier names the same 42 files but `v10.2.0` counted 84 errors (#10165), and pyright resolved `click` and `sqlalchemy` only because MegaLinter installed langchain, which it no longer does
- `heavy-native-*` durations depend on the runner: two runners with the same CPU model gave 40 s and 50 s for the same version. Before calling a slower run a regression, install both versions on **one** runner and alternate them (on 2026-12-27: no difference)
- The unchanged run of the heavy repository stays long: black checks then compares again the files with errors, which are never in the results cache
- "No linter found anything less" is not enough: also compare the number of files the tool says it read in Docker and in native mode, a skipped file is silent
- The report folder holds the configuration generated for some linters, even when every reporter is disabled
- Native installs give `uv` only the variables that MegaLinter allows: `UV_CACHE_DIR` needs `NATIVE_ENV_ALLOWLIST`, otherwise an "offline" install succeeds from the usual cache
- The log names the broken links that MegaLinter leaves out: check what the linters receive, not the whole log
- `edge-big-file` takes 25 to 50 seconds, and `edge-many-files` 4 to 11 seconds on Windows, with the same version. Even a rise over four runs was only the runner (on 2026-12-31: 52 seconds, then 27 half an hour later): run the scenario again before looking for a cause
- kingfisher 2.22 compiles more rules at each run: 25 seconds instead of 9 on the fixtures. Version 2.25 makes it faster
- Preparing the database of grype takes 80 to 300 seconds on a runner, whatever the version of MegaLinter: a slower flavor can be grype alone
- The `beta` git tag and branch are from July 2025: only the images are up to date. The lists of flavors and linters, the fixtures and the `pre-commit` hooks of `beta` are read from `main` (`SOURCE_REFS` in `ci/e2e/common.py`)
- The images of single linters are not rebuilt on `beta` when the repository variable `BETA_LINTERS_ENABLED` is `false`: with `--release beta`, `--linter` runs the images of the last release, and a fix is visible there only after the next one
- Native mode has no stable release yet: nothing to compare with in the same job, only with the past runs
- GitHub refuses a push holding a secret, even a fake one: the fixtures are fetched by the jobs from `oxsecurity/megalinter`, and the scripts build fake tokens from parts
- A linter in both `ENABLE_LINTERS` and `DISABLE_LINTERS` stays enabled, unless `ENABLE_DISABLE_LINTERS_PRIORITY` is `DISABLE`
- The folder of a `--linter` report is in lowercase: `megalinter-reports/python_ruff`
- The commit of the fixes is pushed with the token of the workflow: GitHub starts no run for it
- On a pull request, `GITHUB_SHA` is the merge commit: MegaLinter posts its statuses there
- `claude-plugin` depends on a model: the same request can take another path. Read the session in `logs/<name>.log` before calling a failure a bug of a skill
- The plugin is the one of the default branch, what the users install, whatever the tested version
- "The linter failed on its fixtures" is not enough: until 2027-01-02, vale failed because its styles were outside of the mounted folder, and the check was OK
- After the first build of the images of single linters for a beta, their numbers of problems change: errors are counted, and with SARIF the warnings are apart (pylint, yamllint, powershell)
- A log command is neutralized only on the CI platform that reads it: with `GITHUB_ACTIONS`, a `##vso[` line of Azure Pipelines stays as it is
- `megalinter_exec.sh` is only in the images of single linters: `EXEC-SCRIPT` uses one of them, so they must be built from the tested version
- dotnet-format needs a solution or a project at the root of the workspace: without it, the linter fails before it reads any file, and the fixtures of the flavors have none
- Docker writes files owned by root: `Context.own` takes them back before the next step
