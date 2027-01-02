---
name: megalinter-setup
description: Install or upgrade MegaLinter on a repository, in CI, natively on the machine, or both. Use when the user wants to add MegaLinter to a project, set up linting CI, set up fast local checks or pre-commit hooks without Docker (native mode), choose again which linters run on their machine (NATIVE_LINTERS), update MegaLinter configuration or version, change .mega-linter.yml, even one line (exclude files or folders, configure a linter, know what MegaLinter forwards to each linter), or says "install megalinter", "setup linting", "add code quality checks", "which linters should run on my machine", "exclude this folder from megalinter", "update megalinter skills". Always goes through mega-linter-runner (--install, --upgrade, --native-setup), then refines .mega-linter.yml. In upgrade mode it also refreshes the installed MegaLinter skills and sub-agents. Also sets up a custom flavor repository, or creates a MegaLinter plugin (own linter), when the user explicitly asks for one.
argument-hint: "[install|upgrade|native|custom-flavor|plugin] [flavor, e.g. python|javascript|all]"
allowed-tools: Bash, Read, Grep, Glob, Edit, Write, WebFetch, Skill, AskUserQuestion
user-invocable: true
license: MegaLinter by OX Security, Copyright 2026 - https://megalinter.io/
---

# MegaLinter setup

Install or upgrade MegaLinter on the current repository. **Always use `npx mega-linter-runner` to scaffold or upgrade the configuration — never write `.mega-linter.yml` or CI workflow files from scratch.** Only refine the generated files afterwards.

**Custom flavor repositories**: if — and only if — the user explicitly asks to create or maintain a **custom MegaLinter flavor** (their own image with just the linters they need, published from a dedicated `megalinter-custom-flavor-*` repository), this is a different job from the install flow below: load `custom-flavor.md` from this skill's directory and follow it instead. Everything else on this page targets a project that *consumes* MegaLinter.

**Plugins**: if — and only if — the user explicitly asks to create or maintain a **MegaLinter plugin** (their own linter, or a tool MegaLinter does not embed, loaded with `PLUGINS`), load `plugin.md` from this skill's directory and follow it instead of the install flow below.

## 1. Analyze the repository

Gather what you need to answer the installer's options:

- **Flavor**: detect the main technology and pick a [flavor](https://megalinter.io/beta/flavors/) (`python`, `javascript`, `java`, `go`, `php`, `ruby`, `rust`, `salesforce`, `swift`, `terraform`, `dotnet`, `dotnetweb`, `c_cpp`, `documentation`, `formatters`, `security`, ...). Mixed or unclear → `all`.
- **CI system**: from existing config (`.github/` → `gitHubActions`, `.gitlab-ci.yml` → `gitLabCI`, `azure-pipelines.yml` → `azure`, `bitbucket-pipelines.yml` → `bitbucket`, `Jenkinsfile` → `jenkins`, `.drone.yml` → `droneCI`) or the git remote host. None → `other`.
- **Default branch**: `git remote show origin` or the current repository default.

## 1b. Choose where MegaLinter runs

MegaLinter can run in CI (Docker, every active linter), natively on the user's machine (a fast subset of the linters, no Docker), or both. Ask the user (a structured question when your platform has one), unless the request already says it:

| Choice                               | Commands                                 | What runs where                                                                                                    |
|:-------------------------------------|:-----------------------------------------|:-------------------------------------------------------------------------------------------------------------------|
| **CI and native (recommended)**      | step 2 (`--install`), then "Native mode" | CI checks every active linter in Docker. The user's machine runs the `NATIVE_LINTERS` subset in seconds            |
| **CI only**                          | step 2 (`--install`)                     | CI checks every active linter. Local runs use Docker                                                               |
| **Native only** (no CI, or CI later) | "Native mode" alone, skip `--install`    | The user's machine runs the `NATIVE_LINTERS` subset. `--native-setup` creates `.mega-linter.yml` when it is absent |

- **Upgrade**: do not ask this question, the repository already runs MegaLinter somewhere. Section 4 of `upgrade.md` offers to add native mode.
- A request that only says "install MegaLinter" does not answer this question: ask it, before step 2. Only when nobody can answer (non-interactive run), do **CI only**.
- Always run `--install` **before** `--native-setup`: the installer backs up and overwrites `.mega-linter.yml`. When adding CI to a native-only repository, re-apply `NATIVE_LINTERS` from the `.megalinter-setup.bak` file.
- `NATIVE_LINTERS` is a subset of what CI runs: never copy the CI list into it.
- Native mode is the fast local path, not a replacement for Docker: it works next to CI and Docker, so do not offer it only to users without a container engine.
- Docker commands follow `MEGALINTER_VERSION`. Native commands follow the "Runner command" rule of the Native mode section, whatever `MEGALINTER_VERSION` says.

## 2. Install or upgrade

Skip this step for a **native-only** setup (go to the Native mode section), and for the other choices run it first. To upgrade a native-only repository, load `upgrade.md` and start at its section 3.

**No MegaLinter configuration yet** — run the installer non-interactively:

```bash
npx mega-linter-runner --install --no-prompt \
  --flavor <flavor> \
  --setup-ci <ci> \
  --setup-default-branch <branch> \
  --fix
```

If the runner rejects one of the options above ("Invalid option" error), the resolved mega-linter-runner version is outdated: re-run with `npx mega-linter-runner@latest` (the `--setup-*` and `--linter` options need a recent version).

Notes:

- The whole codebase is validated on each run (default). Pass `--setup-validate-all-code-base diff` only if the user explicitly asks to lint updated files only.
- Add `--release beta` only if the user asks for the beta version (the installer then writes `MEGALINTER_VERSION: beta` in `.mega-linter.yml`).
- **Version rule (all skills)**: runner and Docker image versions always follow `MEGALINTER_VERSION` from `.mega-linter.yml` — invoke `npx mega-linter-runner@beta` when it is `beta`, plain `npx mega-linter-runner` in every other case, and do not pass `--release` outside of this install step. Two exceptions: `--upgrade` needs `@latest` (see `upgrade.md`), and a repository without `MEGALINTER_VERSION` uses the version of its CI file (see "Version rule" in `megalinter-check`). These skills support MegaLinter `10.2.0` and every later version, betas included.
- `--fix` enables auto-fixes (`APPLY_FIXES: all`); omit it if the user doesn't want automatic formatting.
- If the user is present and wants to choose interactively, run plain `npx mega-linter-runner --install` instead and let them answer.

**Preserve existing customizations.** In non-interactive mode the installer overwrites conflicting files, but it first backs up every pre-existing target as `<file>.megalinter-setup.bak` (config files and the CI workflow file). After the install:

1. Diff each `.megalinter-setup.bak` file against its regenerated version.
2. Re-apply the user's customizations that are still relevant (extra workflow steps, env vars, custom triggers, added config entries...). When a customization conflicts with the new template or its intent is unclear, **ask the user** what to keep.
3. Delete the `.megalinter-setup.bak` files once merged.

**Configuration already exists** — load `upgrade.md` from this skill's directory and follow it, then continue with step 3. Do it whenever the repository references an older MegaLinter major version (e.g. `v8` image tags), even if the user only asked for a "check", and when the user asks to update the MegaLinter skills.

## 3. Refine `.mega-linter.yml` (only AFTER install/upgrade)

Once the runner has generated/upgraded the files, you may adjust `.mega-linter.yml`:

- Ensure `MEGALINTER_FLAVOR` and `MEGALINTER_VERSION` are set (the installer writes them; add them if upgrading an older config) — they drive which Docker image `mega-linter-runner` and these skills use.
- Add `DISABLE` / `DISABLE_LINTERS` entries the user asks for.
- When the user chose native mode in step 1b (alone or with CI), follow "Native mode" below. Docker runs of a repository without `NATIVE_LINTERS` print a suggestion to try native mode, which points users to this skill; `NATIVE_SUGGESTIONS: false` hides it if they do not want native mode.
- Exclude generated or vendored folders. A folder name, at any depth: `ADDITIONAL_EXCLUDED_DIRECTORIES: [dist, vendor]` (added to the default list, that `EXCLUDED_DIRECTORIES` would replace). A given path: `FILTER_REGEX_EXCLUDE` written as a plain alternation of folder paths, e.g. `(web/dist/|web/vendor/)`:
  - MegaLinter matches it against workspace-relative paths written with `/` on every OS, Windows native mode included: never add `\` or `[\/]` alternatives
  - Keep it literal, without character classes or nested groups: MegaLinter reads the folders from it to forward them (below). From a regex it can not read, nothing is forwarded, and the scanners keep reading those folders
  - Do not repeat the folders in a linter's own ignore file (such as `ignore` in `.jscpd.json`): the forwarding does it

  Excluded directories (and folders identified from these regexes) are also automatically forwarded to project-mode linters through their native exclusion arguments or generated ignore/config files; if the repository already maintains its own up-to-date ignore/config files for a linter, that forwarding can be turned off with `FORWARD_EXCLUDED_DIRECTORIES: false` (global) or `<LINTER_KEY>_FORWARD_EXCLUDED_DIRECTORIES: false` (per linter).

Validate the file against its JSON schema: <https://raw.githubusercontent.com/oxsecurity/megalinter/main/megalinter/descriptors/schemas/megalinter-configuration.jsonschema.json>

### GitHub Security tab

Only when the user wants the findings in the **Security** tab of GitHub (code scanning). Set `SARIF_REPORTER: true` in `.mega-linter.yml`, add `security-events: write` to the permissions of the MegaLinter job (and `actions: read` in a private repository, where GitHub Code Security must be enabled: ask the user), and add this step right after the MegaLinter one:

```yaml
- name: Upload MegaLinter scan results to GitHub Security tab
  if: success() || failure()
  uses: github/codeql-action/upload-sarif@<commit SHA> # v4
  with:
    sarif_file: megalinter-reports/megalinter-report.sarif
```

- **Pin the action**, or `ACTION_ZIZMOR` reports it: `gh api repos/github/codeql-action/commits/v4 --jq .sha` gives the commit SHA
- **Never upload the `megalinter-reports/sarif` folder**: it has one report per linter, and GitHub refuses an upload with more than 25 runs. A pull request that lints only its changed files can be green, then the run of `main` fails
- **The merged report must have one run**, named `MegaLinter`: MegaLinter v11 or later writes it this way. When the workflow uses an older version (after `@` in its `uses:` line), or when `runs` has one entry per linter in `megalinter-report.sarif`, the same limit applies to this file: set `SARIF_REPORTER_LINTERS` to at most 20 linter keys, security linters first, and tell the user which ones are left out

See <https://megalinter.io/beta/reporters/SarifReporter/>.

### Native mode

Native mode lints on the user's machine without Docker, and a run takes seconds. Recommend it next to CI (step 1b), and propose it when the user wants fast local checks, has no container engine, or asks for pre-commit hooks. For a **native-only** setup, run this section without `--install`.

**`NATIVE_LINTERS` is a subset of what CI runs.** CI keeps running every active linter: the variable only scopes local runs. Slow linters (spell checkers, type checkers, link checkers) and the ones scanning the whole repository (`REPOSITORY_*`, copy-paste detection) are better left to CI, so never copy the CI list into it, and say so to the user.

**Only the linters of the CI flavor are proposed.** A linter missing from the `MEGALINTER_FLAVOR` image (a Python linter with the `javascript` flavor, for example) is never proposed: CI does not run it, so a native run would report errors or apply fixes on files that CI never checks. Tell the user which ones were left out and why. They can still add any of them on purpose: it then runs only on their machine.

**Runner command**: `npx mega-linter-runner@latest` when `MEGALINTER_VERSION` is not `beta` and its `--help` lists `--native`, else `npx mega-linter-runner@beta`. Do not use a `mega-linter-runner` found on the `PATH`: that one can be older than this skill, or linked to a development checkout. `<runner>` below stands for this command. Never pass `--release` for native commands: the runner uses `NATIVE_VERSION` of `.mega-linter.yml`, else its own default.

**Same version as CI**: when `MEGALINTER_VERSION` is `v11` or later, propose to add `NATIVE_VERSION` to `.mega-linter.yml`, with the same version between quotes (`"11.0.0"` for `v11.0.0`, the latest version of that major on PyPI for `v11`), so that local runs do not use another MegaLinter than CI. MegaLinter v10 has no native mode: with it, native runs use a newer MegaLinter than CI, tell the user that both can report different errors.

1. **Analyze** (no linter is run, nothing is installed):

   ```bash
   <runner> --native --prerun
   ```

   Read `megalinter-reports/prerun-report.json`. The suggestion whose `variable` is `NATIVE_LINTERS` has the recommended keys in `values` and one row per active linter in `details`: `recommended`, `reason`, `in_flavor` (`false` when the `MEGALINTER_FLAVOR` image, so CI, does not run it), `cli_lint_mode`, `linter_speed`, `measured_seconds` (from the previous run), `native_status`.

2. **Confirm with the user.** Show the lists, each linter with its `reason`: the ones proposed for native runs, the ones left to CI, and the ones CI does not run (`in_flavor: false`), which run only on the machine if the user adds them. **End your turn with these lists** (a table or one line per linter) and a plain question, in the same message: "Apply these lists, or change something?". Do not use a structured question here: some platforms hide or summarize the text written before one, and the user would confirm linters that they never saw. Let the user move linters between them. Never use `all` without their explicit, informed consent: it installs and trusts every matching linter.
3. **Apply** with the confirmed keys. This writes `NATIVE_LINTERS` in `.mega-linter.yml`, installs the linters and runs a first lint:

   ```bash
   <runner> --native-setup PYTHON_BLACK MARKDOWN_MARKDOWNLINT --json
   ```

   The first lint **applies the fixes** allowed by `APPLY_FIXES`, so it can rewrite files of the user. Check `git status --porcelain` before the command: when files are already modified, offer to commit or stash them first. After the command, tell the user:

   - which linters applied fixes: the ones with `number_fixed` above 0 in `linters[]` of `megalinter-reports/mega-linter-report.json`
   - which files changed: show `git diff --stat`
   - on Windows, that the files listed by `git status` but not by `git diff --stat` only had their line endings rewritten (CRLF to LF): there is nothing to review or commit in them. When there are some, offer to add the `.gitattributes` described in <https://megalinter.io/beta/install-native/#line-endings-on-windows>

   Without the runner option (`--help` does not list it) or when the prerun fails because the installed core does not know it, add `NATIVE_LINTERS` to `.mega-linter.yml` yourself, choosing the linters from the technologies of the repository, then run `<runner> --install-linters`.

   When the setup fails on a prerequisite (`uv`, Git Bash, a language runtime) and `--help` lists `--doctor`, run `<runner> --doctor` and relay its findings. Use `<runner>` for every native command: never call the `megalinter` engine or install it yourself, the runner is the only entry that verifies it.

4. **Offer pre-commit hooks.** Native mode does not run on commits by itself. Unless the user already answered, ask (a structured question when your platform has one):

   - **On commit only (recommended)**: `megalinter-native-incremental` lints the files of each commit
   - **On commit and push**: `megalinter-native-incremental`, plus `megalinter-native-full` on push
   - **No hooks**: skip the rest of this step

   Say **in the question itself**, as the text written before it can be hidden, that the hooks run `NATIVE_LINTERS`, **apply fixes** to the committed files, block the commit or push on an error, and that each teammate has to install them once.

   When the repository has no `.pre-commit-config.yaml` and `<runner> --help` lists `--install-hooks`, use the git hooks of MegaLinter, without the pre-commit framework, then stop here:

   - Run `<runner> --install-hooks` (`<runner> --install-hooks pre-commit pre-push` for the commit and push choice). Each teammate runs it once. When it says that a hook already exists, ask the user before adding `--force`
   - The hooks skip the linters able to run code of the repository until the user approves it. **Never approve it yourself**: ask the user to review the configuration, then to run `<runner> --approve-repo` in their own terminal. Until then, tell them which linters each hook names after `Not run:`

   With an existing `.pre-commit-config.yaml` (or an older runner), use pre-commit:

   1. Take the newest `vX.Y.Z` tag, and check that it ships the native hooks:

      ```bash
      git ls-remote --tags --refs --sort=-v:refname https://github.com/oxsecurity/megalinter 'v*'
      curl -fsSL https://raw.githubusercontent.com/oxsecurity/megalinter/<tag>/.pre-commit-hooks.yaml | grep megalinter-native-incremental
      ```

   2. Add the hooks to `.pre-commit-config.yaml`. **Merge them into an existing file**, never replace it, and keep `megalinter-native-full` only for the commit and push choice. When the tag ships the hooks:

      ```yaml
      repos:
        - repo: https://github.com/oxsecurity/megalinter
          rev: vX.Y.Z
          hooks:
            - id: megalinter-native-incremental
              stages:
                - pre-commit
            - id: megalinter-native-full
              stages:
                - pre-push
      ```

      Then install the linters with the same version, as a hook can not ask questions: `npx mega-linter-runner@X.Y.Z --install-linters --release X.Y.Z`.

      When no release ships them yet, use local hooks on the beta runner instead (never `rev: main`, a moving reference):

      ```yaml
      repos:
        - repo: local
          hooks:
            - id: megalinter-native-incremental
              name: MegaLinter native (files of the commit)
              entry: npx --yes mega-linter-runner@beta --native --fix --env CLEAR_REPORT_FOLDER=true --env LOG_LEVEL=warning --filesonly
              language: system
              require_serial: true
              stages:
                - pre-commit
            - id: megalinter-native-full
              name: MegaLinter native
              entry: npx --yes mega-linter-runner@beta --native --fix --env CLEAR_REPORT_FOLDER=true --env LOG_LEVEL=warning
              language: system
              require_serial: true
              stages:
                - pre-push
      ```

   3. Make sure `megalinter-reports/` is in `.gitignore`.
   4. Activate the hooks, adding `--hook-type pre-push` for the commit and push choice. When `pre-commit` is missing, install it first with `uv tool install pre-commit`:

      ```bash
      pre-commit validate-config
      pre-commit install --hook-type pre-commit
      ```

   See <https://megalinter.io/beta/install-native/#pre-commit-hook>.

Requirements: `uv` and Node.js, plus Git Bash on Windows. Linters run with the user's privileges: native mode is for repositories the user trusts, and `--trust-repo-commands` and `--always-approve-repo` are never passed on your own initiative.

## 4. Install or refresh the MegaLinter sub-agents (if your platform supports them)

This skill ships three sub-agent definitions in its `agents/` folder (`megalinter-watcher`, `megalinter-runner`, `megalinter-fixer`) that make the other MegaLinter skills faster and cheaper by keeping CI logs and linter output out of the main context.

**Skip this whole step if MegaLinter was installed as an agent plugin**: the plugin already ships the three
definitions (declared for Claude Code and Cursor, and carried as `com.github.copilot/agents/*.agent.md` for the
Copilot clients). Copying them again would install a second set that drifts on the next plugin update.

Confirm before skipping: check that the three agents are actually listed among the agents available to you, under
either their namespaced (`megalinter:megalinter-watcher`) or bare (`megalinter-watcher`) name. If they are not — the
platform may not load the plugin's agents — tell the user, and install them from `agents/` as described below.

If the coding agent you are running on supports custom sub-agent definitions (Claude Code, OpenCode, GitHub Copilot, Codex... — you know whether you do), read `agents/INSTALL.md` in this skill's directory and follow the instructions for your platform: copy the three `agents/*.md` files to your platform's agents folder, adapting the file name and the frontmatter when needed. Copilot in particular requires a `.agent.md` suffix in `.github/agents/`, and rejects the `model: haiku` override.

If a target file already exists, ask the user before overwriting it. In upgrade mode the existing files are precisely
what needs replacing: show the user what changed, and preserve any customization they made (a model override, an
adapted `tools` list) when re-applying the new version. If your platform has no sub-agent support, skip this step —
the skills degrade gracefully to inline execution.

## 5. Observability dashboards (optional)

MegaLinter can send its results to observability platforms (Grafana, Datadog, Elastic, New Relic) and ships ready-to-use dashboards: quality gate, error trends, top rules and files across repositories. Documentation: <https://megalinter.io/beta/observability/>

Offer this to the user only if they seem interested in monitoring or already use one of these platforms. If accepted:

1. Ask which provider they use, and make sure the provider auth environment variables are available (never write secrets in committed files):
   - grafana: `GRAFANA_URL` + `GRAFANA_TOKEN` (service account token)
   - datadog: `DD_SITE` + `DD_API_KEY` + `DD_APP_KEY` (or `DD_BEARER_TOKEN`)
   - elastic: `KIBANA_URL` + `ELASTIC_API_KEY`
   - newrelic: `NEW_RELIC_API_KEY` + `NEW_RELIC_ACCOUNT_ID` + `NEW_RELIC_REGION`
2. Provision the dashboards: `npx mega-linter-runner --upload-dashboards <provider>` (idempotent, re-run anytime to refresh).
3. Add to `.mega-linter.yml`: `API_REPORTER: true`, `API_REPORTER_PROVIDER: <provider>`, and the provider's non-secret variables (endpoints, site, region — see the documentation page of the provider). Point the user to the CI secrets to define for the auth variables (`API_REPORTER_*` tokens/keys).

## 5b. README badge (optional)

On install and upgrade alike, offer to show the MegaLinter status with a badge in the README of the repository. **Ask the user** (a structured question when your platform has one: **Add the badge** / **No badge**), before the pull request of step 6 so that it is part of it. Never edit the README without their yes: no answer, or a non-interactive run, means no badge.

Do not ask when:

- The request is neither an install nor an upgrade (a change of `.mega-linter.yml`, the native linters, the skills alone)
- MegaLinter does not run with **GitHub Actions** (native only, or another CI system): the badge shows the status of a GitHub workflow
- The repository has no README: do not create one for the badge
- The README already has a MegaLinter badge: leave it as it is. Only when its image URL has the older format `/workflows/<NAME>/badge.svg`, which can show `no status`, offer to replace it with the one below instead

If the user accepts:

1. Get `<OWNER>/<REPOSITORY>` from the git remote (the repository that the pull request targets, such as `upstream`, when `origin` is a fork), `<BRANCH>` from the default branch, and `<FILE>` from the file name of the MegaLinter workflow in `.github/workflows/` (`mega-linter.yml` when it comes from the installer). When the remote is a GitHub Enterprise host, use this host instead of `github.com` in the URLs below.
2. Add the badge next to the existing ones, in their style, otherwise on its own line under the main title:

   ```markdown
   [![MegaLinter](https://github.com/<OWNER>/<REPOSITORY>/actions/workflows/<FILE>/badge.svg?branch=<BRANCH>)](https://github.com/<OWNER>/<REPOSITORY>/actions/workflows/<FILE>?query=branch%3A<BRANCH>)
   ```

   - Always use the file name of the workflow, never its name (`/workflows/MegaLinter/badge.svg`): that older format shows `no status` or a broken image
   - For a reStructuredText README, use the same two URLs in an image directive. Not a substitution (`.. |name| image::`), which shows nothing until `|name|` is written in the text, unless the existing badges are written this way: then add both

     ```rst
     .. image:: <image URL>
        :target: <link URL>
        :alt: MegaLinter
     ```

   - When the repository is not public and `SPELL_LYCHEE` is active, tell the user that this linter checks links without credentials, so the badge URLs are broken links for it, and propose to add `^https://github\.com/<OWNER>/<REPOSITORY>/actions/workflows/` to `.lycheeignore`
   - On a first install, the badge URLs can also be broken links in a local run, until GitHub has run the workflow once: when `SPELL_LYCHEE` reports them there, tell the user, and neither remove the badge nor ignore its URLs for that
3. Tell the user that the badge shows the last run **on the default branch**: it has no status before the first one, and is red while this branch has errors. When the workflow does not run on pushes to this branch (no `push` trigger), say that the badge needs it, and let them decide.

## 6. Wrap up

- Show the user the generated/updated files.
- Ask the README badge question of step 5b now, in the same message as the pull request question below, unless it was already asked or one of its exceptions applies. A setup that ends without this question is not complete.
- Propose the two ways to see MegaLinter in action (first install and upgrade alike), and offer to do it for them. A local run is **resource-consuming** (Docker-based, downloads an image of several GB on first run, then loads CPU/RAM/disk), so **running in CI is usually the recommended option** — ask the user which one they want (use your platform's structured question mechanism if it has one, with the CI option first/recommended) instead of picking silently:
  - **Create a pull request** (recommended) with the generated/updated files (commit on the current branch if it is already a feature branch, otherwise on a new branch — never on the default branch —, push, open the PR), then run the `megalinter-check` skill (watch mode) on the created PR to watch the CI job results and fix the errors.
  - **Run MegaLinter locally** through the `megalinter-check` skill (local mode) to preview and fix errors before pushing anything. Its first run starts with a prerun analysis (`--prerun`, MegaLinter v10 or later) that suggests `.mega-linter.yml` performance tuning (directories to exclude, flavor) before the real lint.
- **When the first run is red**, which is normal on an existing codebase, the setup does not have to wait for a clean repository. This is **the moment to accept today's errors**: the skills offer it only while MegaLinter is being set up (install or upgrade) and never afterwards, so tell the user that once the setup pull request is merged, new errors are fixed and not bypassed. Ask the user (a structured question when your platform has one):
  - **Fix the security findings now, accept the rest as debt** (recommended): `megalinter-fix` fixes the secrets, vulnerable dependencies and insecure code, then proposes a threshold per remaining linter, `<LINTER_KEY>_DISABLE_ERRORS_IF_LESS_THAN` set to its current error count plus one: the linter keeps reporting, today's errors pass, one more fails
  - **Fix everything now**: the `megalinter-fix` loop
  - **Leave it red**: the user handles the findings later

  When you hand over to `megalinter-fix`, tell it this is a **setup phase** (it needs that to offer the thresholds). Follow section 4 of `megalinter-fix` for the thresholds: never for security linters, `DISABLE_ERRORS_LINTERS` only for a linter whose count is not meaningful (such as `SPELL_LYCHEE`, which checks external websites), each key explained to the user in one line, and never `DISABLE_LINTERS` to get green.
- Do not commit or push without user confirmation, and never on the default branch.
