---
title: Run MegaLinter without Docker (native mode)
description: Run MegaLinter directly on your machine, without Docker, with the linters you choose
---
<!-- markdownlint-disable MD013 -->

# Native mode (without Docker)

> [Docker](install-docker.md) remains the recommended way to run MegaLinter in CI, and on code you do not fully trust: linters (and the configuration files they load) can execute the code of the analyzed repository, and in Docker this happens inside a container.

MegaLinter can run directly on your machine, without a container engine and without downloading a multi-GB image. Only the linters you list are installed, so a run starts in seconds.

It is made for fast feedback loops: your coding agent checks each of its changes in seconds, then fixes what MegaLinter finds ([MegaLinter for coding agents](agentic-engineering.md)). Pre-commit hooks and local checks benefit from it too.

Supported platforms: Linux (x86-64 and ARM64), macOS (Apple Silicon), Windows with Git Bash, and WSL (Linux). Intel Macs are not supported: `cryptography`, needed to verify the MegaLinter package, no longer publishes builds for them. Use Docker there.

## Quick start

Requirements:

- [uv](https://docs.astral.sh/uv/getting-started/installation/) (Windows: `winget install --id astral-sh.uv -e`, macOS: `brew install uv`). Python is not required: uv downloads a version between 3.12 and 3.14 when your computer has none of them
- Node.js, to run `mega-linter-runner`, the launcher that downloads, verifies and calls the MegaLinter engine (see [how the pieces fit](#how-the-runner-and-megalinter-fit-together))
- Windows only: [Git for Windows](https://git-scm.com/download/win) (Git Bash), `winget install --id Git.Git -e`

Set up native mode in one command:

```shell
npx mega-linter-runner@latest --native-setup
```

It analyzes your repository, proposes the linters to run on your machine, writes them in `NATIVE_LINTERS` (your comments and the rest of `.mega-linter.yml` are kept), installs them and runs a first lint. In a terminal, it asks you to confirm or edit the proposed list. Give the linter keys as arguments to skip the question (`--native-setup PYTHON_BLACK MARKDOWN_MARKDOWNLINT`). The keys you give are **added** to the `NATIVE_LINTERS` already in `.mega-linter.yml` (no duplicates). Add `--native-setup-replace` to replace the list with the given keys instead: the log then names the linters that were removed from it.

Then lint whenever you want:

```shell
npx mega-linter-runner@latest --native
```

To do it by hand instead:

1. List the linters allowed to run natively in your `.mega-linter.yml`:

    ```yaml
    NATIVE_LINTERS:
      - PYTHON_BLACK
      - JAVASCRIPT_ES
      - MARKDOWN_MARKDOWNLINT
    ```

2. Install them, then run:

    ```shell
    npx mega-linter-runner@latest --install-linters
    npx mega-linter-runner@latest --native
    ```

Native mode needs `mega-linter-runner` v11 or later: `@latest` avoids an older version installed on your machine. It runs the latest release of MegaLinter by default (the latest beta with `mega-linter-runner@beta`): define `NATIVE_VERSION` in `.mega-linter.yml` to [pin an exact version](#pin-the-version), or pass `--release <version>`.

The linter keys are the ones used everywhere else in MegaLinter (`ENABLE_LINTERS`, `DISABLE_LINTERS`...). Each [linter page](supported-linters.md) has a "native mode" section with its key and the platforms it supports.

## How the runner and megalinter fit together

Two programs, one job each:

- `mega-linter-runner` (npm, JavaScript) is the launcher you type. It also sets up your repository (`--install`, `--upgrade`).
- `megalinter` (PyPI, Python) is the engine that lints. In native mode, the runner downloads it, verifies it (sha256 and PyPI attestation), installs it in `~/.megalinter/core/<version>/venv`, then calls it for you.

Node.js is needed only for the launcher. In Docker mode, the engine runs inside the image, so nothing else is installed on your machine.

```mermaid
flowchart LR
    U(["You, agent skills,<br/>pre-commit, CI wrappers"]) --> R["<b>mega-linter-runner</b><br/>npm, JavaScript<br/>parses the options"]
    R -->|"default"| D["docker run<br/>MegaLinter image"]
    D --> E1[["megalinter engine<br/>Python, in the container"]]
    R -->|"--native, --native-setup,<br/>--install-linters, --doctor..."| N["uv + verification<br/>sha256 and PyPI attestation"]
    N --> E2[["megalinter engine<br/>Python, in ~/.megalinter"]]
    R -->|"--install, --upgrade,<br/>--custom-flavor-setup"| G["Configuration generators<br/>JavaScript only"]
```

You never need to call `megalinter` yourself: the runner translates its options into the engine's arguments and environment variables (`--fix` sets `APPLY_FIXES`, `--linter` sets `NATIVE_LINTERS`...).

### Which "install" do I need?

| Option              | What it does                                                                    | Mode   |
|:--------------------|:--------------------------------------------------------------------------------|:-------|
| `--install`         | Creates `.mega-linter.yml` and CI workflow files                                | any    |
| `--upgrade`         | Upgrades those files to the latest version                                      | any    |
| `--native-setup`    | Picks the linters, writes `NATIVE_LINTERS`, installs them and runs a first lint | native |
| `--install-linters` | Installs the linter tools on this machine                                       | native |

## Native mode next to CI

Native mode does not replace your CI job: the recommended setup is **both**. CI keeps running every active linter in Docker, and your machine runs the `NATIVE_LINTERS` subset in seconds (agent fix loops, pre-commit hooks, local checks). A green native run is therefore not a green CI: the linters it skips are left to CI.

Without a CI job, native mode works alone: `--native-setup` creates `.mega-linter.yml` when it does not exist. To add CI later, run `npx mega-linter-runner --install`: it backs up `.mega-linter.yml` as `.megalinter-setup.bak`, so copy your `NATIVE_LINTERS` back from it.

The [agent skills](install-agent-skills.md) ask which of the three you want (CI, native, or both) when they set MegaLinter up.

## NATIVE_LINTERS: explicit opt-in

Nothing runs natively unless it is listed in `NATIVE_LINTERS`. A linter that is activated by your configuration but not listed is skipped, so you can keep running a larger set of linters in Docker or in CI.

The special value `all` means every linter matching your configuration:

```yaml
NATIVE_LINTERS:
  - all
```

**Using `all` is discouraged.** It installs many linters, which is slow, and you must fully trust the security of every one of them. Prefer listing the linters you need.

## Which linters to run natively

`NATIVE_LINTERS` is usually a subset of what your CI runs. CI keeps running every active linter: the variable only scopes the runs on your machine, where you want fast feedback. The slow linters (spell checkers, type checkers, link checkers) and the ones scanning the whole repository (secret and vulnerability scanners, copy-paste detection) are better left to CI.

`npx mega-linter-runner@latest --native --prerun` shows the proposal without running or installing anything, and `--native-setup` applies it. A linter is proposed for your machine unless:

- it is not available natively on your platform, or the tool it needs from your machine is missing
- it runs in project mode (it scans the whole repository)
- it took 10 seconds or more on your last run (the report of the previous run is read), or, when it has not run yet, its `linter_speed` is 2 or less (out of 5). The first run after a linter is installed is slower than the next ones, so it is not counted
- it is not in the flavor set by `MEGALINTER_FLAVOR`, so your CI does not run it: a Python linter with the `javascript` flavor would report errors, or fix files, that CI never checks. You can still add it to `NATIVE_LINTERS` to run it on your machine

The linters left to CI are listed with their reason, and in the console of each run (`Skipped linters (not listed in NATIVE_LINTERS)`). A green native run is not a green CI: the skipped linters still run there.

## What is installed, and how

Linters are installed in `~/.megalinter` (change it with `MEGALINTER_HOME`), without administrator rights and without touching your system:

| Kind of linter             | Installation                                                                           |
|:---------------------------|:---------------------------------------------------------------------------------------|
| Python tools               | A virtual environment per linter, from pinned packages with hashes                     |
| Node.js tools              | A folder per linter, from a pinned lock file, without running install scripts          |
| Binaries and jars          | The official release asset, checked against a pinned sha256                            |
| Tools provided by the host | Not downloaded: MegaLinter looks for them on your `PATH` and shows how to install them |

Every download is verified. Upstream signatures and checksums (GitHub attestations, cosign, GPG, release checksum files) are checked when the pinned versions are generated in CI, and the installer only downloads files whose sha256 is pinned in the lock files shipped with MegaLinter. A file that does not match is refused.

## Language runtimes

Some linters need a runtime (Node.js, Java, .NET, Go, PowerShell, Dart, PHP...). MegaLinter uses the one installed on your machine when its version is suitable. Otherwise, `NATIVE_INSTALL_RUNTIMES` decides:

| Value           | Behavior                                                                                 |
|:----------------|:-----------------------------------------------------------------------------------------|
| `ask` (default) | Proposes to install the runtime in `~/.megalinter/runtimes` (interactive terminals only) |
| `auto`          | Installs it without asking                                                               |
| `never`         | Prints how to install it yourself                                                        |

Ruby, R and Rust have no portable, verifiable download: install them with your package manager.

MegaLinter looks for the runtimes **outside of the repository**, so that a file of the repository can not choose a program to run (see [Security model](#security-model)). With a version manager (rustup, asdf, mise, Volta, pyenv...), it finds your **default version**, not the one of `.tool-versions`, `rust-toolchain.toml` or `global.json`:

- If a runtime is not found, set its default version in your version manager, or let MegaLinter install it with `NATIVE_INSTALL_RUNTIMES=auto`
- If the repository asks for a version too old for a linter, which then fails, define `NATIVE_IGNORE_HOST_RUNTIMES=true` and `NATIVE_INSTALL_RUNTIMES=auto` in the environment: the linters use the runtimes installed by MegaLinter

## Corporate proxies

Downloads go through `HTTP_PROXY` / `HTTPS_PROXY`. When your network or antivirus inspects HTTPS connections (uv fails with `invalid peer certificate: UnknownIssuer`), tell the installers to trust the certificates of your system:

```shell
export UV_NATIVE_TLS=1             # uv (MegaLinter itself and Python linters)
export NODE_USE_SYSTEM_CA=1        # Node.js linters
```

`SSL_CERT_FILE`, `REQUESTS_CA_BUNDLE`, `NODE_EXTRA_CA_CERTS`, `PIP_CERT` and `NPM_CONFIG_CAFILE` are given to the installers too: set them to absolute paths.

## Line endings on Windows

By default, Git for Windows checks out text files with CRLF line endings. Several linters write LF when they fix a file, so after a native run `git status` can list files whose content did not change.

To avoid it, check out the files with LF on every platform, with a `.gitattributes` file at the root of your repository:

```gitattributes
* text=auto eol=lf
*.bat text eol=crlf
*.cmd text eol=crlf
```

Commit it, together with the files whose line endings Git normalizes:

```shell
git add .gitattributes
git add --renormalize .
git commit -m "Use LF line endings"
```

The files already on your disk keep their CRLF until Git writes them again. Clone the repository again, or run these commands **once everything is committed**, because the second one discards uncommitted changes:

```shell
git rm -rq --cached .
git reset --hard
```

Each teammate on Windows does the same once, after pulling the commit. `git ls-files --eol` shows the line endings of each file: `w/lf` is what you want.

## Security model

- Commands declared by the analyzed repository (`PRE_COMMANDS`, `POST_COMMANDS`), `PLUGINS`, remote `EXTENDS`, remote `LINTER_RULES_PATH` / `<LINTER>_RULES_PATH`, `<LINTER>_CLI_EXECUTABLE` and the servers it declares (`OPENAI_BASE_URL`, `API_REPORTER_URL`, `JIRA_URL`... see [remote configuration fetches](config-variables-security.md#remote-configuration-fetches)) are **ignored** in native mode, because they would run on your machine with your privileges. Use `--trust-repo-commands` (or `NATIVE_TRUST_REPO_COMMANDS=true` in the environment, never in `.mega-linter.yml`) only for a repository you fully trust. To allow only its commands, until its configuration changes, [approve it](#approve-a-repository). It is not available with `--native-setup`: set up native mode first, then run `--native --trust-repo-commands`.
- A plugin is known only by the run that loads it: the other repositories of your machine, and the next runs that do not trust the repository, do not see it. If `NATIVE_LINTERS` lists a linter of a plugin, these runs fail with `Unknown linter(s) in NATIVE_LINTERS`. The git hooks have no `--trust-repo-commands` option, and `--approve-repo` does not load the plugins: they need `NATIVE_TRUST_REPO_COMMANDS=true` in the environment, or [`--always-approve-repo`](#always-approve-a-repository). A plugin using the descriptor file name or a linter key of MegaLinter is refused.
- When one of these settings can change the result (all of them except the servers), the end of the run names it, as the result can differ from CI. The JSON report lists them in `ignored_settings`.
- Linter configuration and ignore files **outside of the repository** are ignored when the repository chooses them (`<LINTER>_CONFIG_FILE`, `LINTER_RULES_PATH`, symbolic links). Set `LINTER_RULES_PATH` in the environment to use yours.
- Linters only receive an allowlist of system environment variables, so the secrets of your machine (cloud credentials, tokens...) do not leak to them. Add more with `NATIVE_ENV_ALLOWLIST`, in the environment.
- The settings of `.mega-linter.yml` acting on your machine are **ignored** too, with a warning: set them in the environment (`export NATIVE_ENV_ALLOWLIST=MY_VAR`, or `--env` of `mega-linter-runner`), or trust the repository. See [the complete list](config-variables-security.md#settings-acting-on-your-machine).
- The language runtimes are looked for outside of the repository, and only in the absolute folders of `PATH`, without the `node_modules/.bin` folders that `npx` adds to it. `--doctor`, `--native-setup`, `--install-linters` and `--install-hooks` therefore do not run a toolchain that the repository chooses (`rust-toolchain.toml`, `global.json`, `.tool-versions`...) to find them. A linter itself runs in the repository: a runtime managed by a version manager then follows these files.
- Package managers (uv, pip, npm, Bundler, .NET) run outside of the repository when they install a linter: its `nuget.config`, `global.json`, `.npmrc`... do not change what is installed.
- Native mode refuses to run when `MEGALINTER_HOME` belongs to another user or is writable by others.
- The `megalinter` Python package is installed by `mega-linter-runner` after checking its PyPI attestation: it must have been published by the release workflow of the MegaLinter repository.
- `mega-linter-runner` starts Python in isolated mode, so it ignores the `PYTHONPATH` of your environment. The folders that `npx` and `npm` add to `PATH` (`node_modules/.bin`) are ignored, for `uv`, the tools of your machine and the `PRE_COMMANDS`: call a program of your project with `npx`, or by its path.

## Commands

Run everything through `mega-linter-runner`, which calls the `megalinter` engine for you:

| From the runner                                 | What it does                                                                                    |
|:------------------------------------------------|:------------------------------------------------------------------------------------------------|
| `mega-linter-runner --native-setup [KEY...]`    | Choose the linters to run natively, write `NATIVE_LINTERS`, install them and run a first lint   |
| `mega-linter-runner --native --prerun`          | Suggest the linters to run natively, and configuration improvements, without running any linter |
| `mega-linter-runner --native`                   | Lint the current folder with the linters of `NATIVE_LINTERS`                                    |
| `mega-linter-runner --install-linters [KEY...]` | Install the given linters, or the ones of `NATIVE_LINTERS`                                      |
| `mega-linter-runner --uninstall-linters KEY...` | Remove installed linters                                                                        |
| `mega-linter-runner --list-linters [--json]`    | Show the native status of every linter                                                          |
| `mega-linter-runner --install-hooks [HOOK...]`  | Install the [git hooks](#git-hooks) (`--uninstall-hooks` removes them)                          |
| `mega-linter-runner --approve-repo`             | [Approve the repository](#approve-a-repository) (`--revoke-repo` removes the approval)          |
| `mega-linter-runner --always-approve-repo`      | **Dangerous**: [always approve the repository](#always-approve-a-repository), whatever changes  |
| `mega-linter-runner --doctor`                   | Check Git Bash, uv, runtimes and the install folder                                             |
| `mega-linter-runner --prune-cache`              | Empty the download and linter caches                                                            |

The engine installed by the runner is not on your `PATH`. As a shortcut, you can install your own copy with `uv tool install megalinter --pre` and call the same commands directly (`megalinter setup [--linters KEY,KEY] [--no-run]`, `megalinter prerun`, `megalinter run`, `megalinter install-linters`, `megalinter uninstall-linters`, `megalinter list-linters`, `megalinter doctor`, `megalinter cache prune`). The runner does not verify this copy, and it has none of the runner's conveniences: `--fix`, `--filesonly`, `--debug` and `--linter` are runner options that become environment variables (`APPLY_FIXES`, `SKIP_CLI_LINT_MODES`, `LOG_LEVEL`, `NATIVE_LINTERS`).

### Reports for tools and coding agents

`run` and `setup` accept `--json` (equivalent to `JSON_REPORTER=true`) and `--sarif` (equivalent to `SARIF_REPORTER=true`); `mega-linter-runner` has the same options. With both, `megalinter-reports/mega-linter-report.json` gives each linter's findings (`file`, `line`, `column`, `rule`, `level`, `message`) next to its status, whether it is blocking, and its time. It also lists the `skipped_linters` with their reason, the [`ignored_settings`](#security-model) of the repository, and the `tips` met during the run (performance advice, deprecations, timeouts). The linters that did not produce SARIF have no `findings`.

### Faster commands

`npx` checks its copy of `mega-linter-runner` and of its dependencies on each call, which adds several seconds to every run. When you run MegaLinter often, install the runner once:

```shell
npm install -g mega-linter-runner@latest
mega-linter-runner --native
```

Upgrade it with the same `npm install -g` command.

The runner looks for a new release on PyPI at most once an hour: the runs in between start the installed one without downloading the list of releases. Pass an exact version to `--release` to never contact PyPI once it is installed.

MegaLinter runs the linters in parallel **threads**: they start instantly, where a worker process loaded MegaLinter again (about a second on Windows and macOS). Each linter still runs in its own process, so the linters use all your cores.

## Git hooks

Native mode is fast enough to check each commit. MegaLinter installs its git hooks itself, so you do not need another tool:

```shell
npx mega-linter-runner@latest --native-setup    # once by repository: choose the linters
npx mega-linter-runner@latest --install-hooks   # once by clone
```

| Hook                   | What it checks                                                                                                                           |
|:-----------------------|:-----------------------------------------------------------------------------------------------------------------------------------------|
| `pre-commit` (default) | The **staged files**, with the linters of `NATIVE_LINTERS`, except the ones running in project mode. Their fixes are added to the commit |
| `pre-push`             | The whole repository, with all the linters of `NATIVE_LINTERS`. Nothing is fixed                                                         |

Choose them with `--install-hooks pre-commit pre-push`.

- **What you commit is what is checked**: when a file has other changes that are not staged, its staged content is linted, then your changes are put back. If the hook is killed, the next one (or `--uninstall-hooks`) puts them back
- In a merge, only the files that differ from the merged branch are checked
- **Your unstaged changes are never fixed**: when such a file needs a fix, the commit stops, and the fixed version is kept next to it in `~/.megalinter`
- Fixes follow `APPLY_FIXES` of your configuration (`all` when it is not defined). Only the files fixed by a linter are added to the commit, not what you save in your editor meanwhile
- `git commit <files>` stops when a file is fixed: check it, then commit again
- Skip a linter once with `DISABLE_LINTERS=PYTHON_BLACK git commit`, or the hook with `git commit --no-verify`
- Run the hook without committing with `git hook run pre-commit`
- Upgrade: run `--install-hooks` again, it renews all the MegaLinter hooks of the repository. A hook keeps the version it was installed with, and tells when `NATIVE_VERSION` is different
- An existing hook is never replaced, unless you add `--force`: it is then kept, and `--uninstall-hooks` puts it back. The `pre-push` hook of Git LFS still runs, after the linters. When `core.hooksPath` is defined (husky...), nothing is installed

### Security of the hooks

A hook runs by itself, also on the branch of someone else that you just checked out. So:

- It calls the verified MegaLinter install by its absolute path: nothing is resolved from the repository, and `npx` is not used
- Nothing is sent outside of your machine by MegaLinter: only the console and the report files are used, not the other reporters (API, email, pull request comments...) nor the LLM advisor
- It never installs a linter or a runtime: the commit stops when one is missing. `--install-hooks` installs them
- Until you **approve the repository**, it only runs the linters that no configuration can make run code (black, ruff, yamllint, hadolint, shellcheck, shfmt, editorconfig-checker, typos, dotenv-linter), when the repository does not define their `ARGUMENTS`. The other ones (eslint, prettier, pylint...) are skipped, and named in a warning

### Approve a repository

```shell
npx mega-linter-runner@latest --approve-repo
```

It shows what you allow, then asks for a confirmation, in a terminal only. On this machine, for this folder:

- The git hooks run all the linters of `NATIVE_LINTERS`
- The `PRE_COMMANDS` and `POST_COMMANDS` of the repository run, in the hooks and with `--native`. In the `pre-commit` hook, `MEGALINTER_STAGED_FILES` is the path of a text file listing the staged files, one by line. Set `continue_if_failed: false` to stop the commit when a command fails

```yaml
PRE_COMMANDS:
  - command: ./scripts/check-licenses.sh
    cwd: workspace
    continue_if_failed: false
```

The approval ends when the MegaLinter configuration, or a linter configuration able to load code (`eslint.config.js`, `.pylintrc`, `[tool]` tables of `pyproject.toml`...), changes, also in a submodule. The hooks then name the linters they skip, until you review the change and approve the repository again. Going back to a configuration that you already approved does not ask again. Remove it with `--revoke-repo`.

In the MegaLinter configuration (`.mega-linter.yml` and the local files it `EXTENDS`), these changes keep the approval, because they can not run anything:

- Comments, blank lines and formatting
- Timeouts: `LINTER_TIMEOUT_SECONDS`, `<LINTER>_TIMEOUT_SECONDS`
- Errors that block or not: `DISABLE_ERRORS`, `DISABLE_ERRORS_LINTERS`, `FORMATTERS_DISABLE_ERRORS`, `<LINTER>_DISABLE_ERRORS`, `<DESCRIPTOR>_DISABLE_ERRORS`, `<LINTER>_DISABLE_ERRORS_IF_LESS_THAN`
- Display: `SHOW_ELAPSED_TIME`, `SHOW_STAR_MESSAGE`, `PRINT_ALPACA`

Any other setting ends it, also an unknown or misspelled one, one of these with an unexpected value (such as a text instead of a number), or settings written in another order. In the linter configurations, comments count too.

The approval does not watch the scripts and plugins these files call: approve only a repository whose contributors you trust. The other protections of the [security model](#security-model) stay active (servers, executables, remote configuration, plugins).

### Always approve a repository

!!! danger "Any future commit can run code on your machine"

    With `--always-approve-repo`, MegaLinter uses **everything** the configuration of the repository asks for, and never asks again, whatever the configuration becomes. A commit from the branch or the pull request of somebody else, that you only check out, can then run code with your rights, and read your files and your secrets. Prefer `--approve-repo`.

It allows what `--approve-repo` and `--trust-repo-commands` allow: the commands, the linters able to run code in the git hooks, `PLUGINS`, remote `EXTENDS` and rules, `<LINTER>_CLI_EXECUTABLE`, the servers, and the [settings acting on your machine](config-variables-security.md#settings-acting-on-your-machine), which choose the variables of your environment given to the linters.

| Command                                                        | Effect                                                                                                    |
|:---------------------------------------------------------------|:----------------------------------------------------------------------------------------------------------|
| `npx mega-linter-runner@latest --always-approve-repo`          | Stored on this machine, for this folder, until `--revoke-repo`. Asks to type `always`, in a terminal only |
| `npx mega-linter-runner@latest --native --always-approve-repo` | For this run only: nothing is asked or stored. For native mode in CI                                      |

- **In CI, never use it on pull requests from forks**: their configuration is written by strangers, who could take the secrets of the job. Keep it for the branches that only your team can push to
- It is stored for the **folder**, whatever repository you put in it later
- It is never read from the repository: no file, `.mega-linter.yml` included, can enable it. It has no effect in server mode
- Each run using it displays a warning, and `--doctor` shows the approval of the current folder
- With Docker, it changes nothing: the container already uses the whole configuration of the repository
- Downloads are still verified, and [private addresses](config-variables-security.md#remote-configuration-fetches) still refused. Secrets are still hidden from the linters, but the configuration of the repository can now change which ones

## Pin the version

Define `NATIVE_VERSION` in `.mega-linter.yml`, so that all the contributors run the same version of MegaLinter and of its linters:

```yaml
NATIVE_VERSION: "X.Y.Z"
```

Only an exact version is accepted. The versions older than the protections described in the [security model](#security-model) are refused. `--release` has priority over it.

## Pre-commit hook

MegaLinter also works as a hook of [pre-commit](https://pre-commit.com/), if you already use this framework. Use it instead of `--install-hooks`, not with it:

```yaml
repos:
  - repo: https://github.com/oxsecurity/megalinter
    rev: vX.Y.Z # Git tag of a MegaLinter version that includes native mode
    hooks:
      - id: megalinter-native-incremental # Changed files only, skips the linters that run in project mode
        stages:
          - pre-commit
      - id: megalinter-native-full # Also runs the linters that run in project mode
        stages:
          - pre-push
```

- Only the linters of `NATIVE_LINTERS` run, on the files of the commit, and their fixes are applied
- The hooks of `rev: vX.Y.Z` run version X.Y.Z of `mega-linter-runner` and of MegaLinter. pre-commit installs the runner once (Node.js is required), instead of resolving it with npx on each commit
- Install the linters once with the same version: `npx mega-linter-runner@X.Y.Z --install-linters --release X.Y.Z`, as a hook can not ask whether to install a missing language runtime
- `megalinter-incremental` and `megalinter-full` are the same hooks with Docker

## Configuration

`MEGALINTER_HOME`, `NATIVE_ENV_ALLOWLIST` and `NATIVE_INSTALL_RUNTIMES` are read only from the environment: they are ignored in `.mega-linter.yml`, unless you [trust the repository](#security-model). `NATIVE_IGNORE_HOST_RUNTIMES` is always read from the environment.

| Variable                      | Default         | Description                                                                 |
|:------------------------------|:----------------|:----------------------------------------------------------------------------|
| `NATIVE_LINTERS`              | empty           | Linters allowed to run natively (keys, or `all`)                            |
| `NATIVE_VERSION`              | latest release  | Exact version of MegaLinter to run, see [Pin the version](#pin-the-version) |
| `NATIVE_INSTALL_RUNTIMES`     | `ask`           | `ask`, `auto` or `never`                                                    |
| `NATIVE_MISSING_LINTERS`      | `install`       | `install`, `skip` or `fail` for a listed linter that is not installed       |
| `NATIVE_ENV_ALLOWLIST`        | empty           | Extra environment variables given to the linters                            |
| `NATIVE_IGNORE_HOST_RUNTIMES` | `false`         | Ignore the runtimes installed on the host                                   |
| `NATIVE_OFFLINE`              | `false`         | Install only from the local download cache                                  |
| `NATIVE_LINTER_CACHE`         | `true`          | Let eslint, prettier, stylelint and cspell keep their cache between runs    |
| `NATIVE_RESULTS_CACHE`        | `true`          | Do not lint again the unchanged files linted without any problem            |
| `MEGALINTER_HOME`             | `~/.megalinter` | Where linters, runtimes and downloads are stored                            |

With `NATIVE_OFFLINE: true`, Python linters can be installed only if `uv` is available and has them in its cache, and Ruby linters can not be installed: install them once with `NATIVE_OFFLINE: false`. The linters already installed run as usual.

When MegaLinter runs in Docker and your `.mega-linter.yml` has no `NATIVE_LINTERS`, its reports suggest trying native mode. Define `NATIVE_SUGGESTIONS: false` to hide this suggestion.

## Faster repeated runs

Native mode keeps data between runs that a Docker container loses, so the next runs are faster:

- **Results cache**: the files a linter found without any problem are not linted again while they, the linter, its arguments and its configuration files stay the same. Only for linters whose result on a file depends on nothing else than its content and its configuration: black, flake8, yamllint, markdownlint, jsonlint, prettier and typos. A run that finds problems still caches the files the linter did not report, and files with warnings are always linted again. The configuration files the linters find by themselves are watched in the folders of the linted files and in all their parents, above the workspace too. The files they refer to with a path are watched too: extended or imported configurations, `ignore-from-file` of yamllint, `plugins` of prettier and `validate` schemas of jsonlint. Some files are not watched: shared configurations and plugins installed as packages, local plugins of flake8, files named in `<LINTER_KEY>_ARGUMENTS`, and user-level configuration (for example `~/.config/black`). Run `megalinter cache prune` after changing them. Disable the cache with `NATIVE_RESULTS_CACHE: false`, or for one linter with `<LINTER_KEY>_NATIVE_RESULTS_CACHE: false`
- **Linter caches**: eslint, prettier, stylelint and cspell keep their own cache of results, in `~/.megalinter/cache/linters` (never in your repository), and analyze again only the files that changed. Disable it with `NATIVE_LINTER_CACHE: false`, or for one linter with `<LINTER_KEY>_NATIVE_CACHE: false` (example: `JAVASCRIPT_ES_NATIVE_CACHE: false`). The eslint cache is off for TypeScript (`TYPESCRIPT_ES`, `TSX_ES`), and for any eslint configuration enabling type-aware rules (`projectService`, `parserOptions.project`, `*TypeChecked` configs), whose results depend on other files. If your type-aware rules come from a shared configuration package, disable it with `JAVASCRIPT_ES_NATIVE_CACHE: false`
- black uses its own cache too (in your user cache folder)
- `megalinter cache prune` empties the caches kept in `~/.megalinter`

## Differences with Docker

- Results can differ from Docker: operating system, tool versions provided by the host, file system case sensitivity and path separators.
- Linters installed by MegaLinter always run the version pinned for your MegaLinter version, as in its Docker image. After a MegaLinter upgrade, they are reinstalled at their new version on the next run.
- Tools provided by the host (SwiftLint, Raku, scalafix, xmllint, cppcheck...) run the version installed on your machine. When MegaLinter's Docker image pins a different version, a warning shows both versions. `megalinter list-linters` shows which linters use the version installed on your machine.
- Some linters are not available natively on every platform, with the reason shown in their documentation page and by `megalinter list-linters`. Use Docker for those.
- Flavors do not apply: you choose the linters one by one.
