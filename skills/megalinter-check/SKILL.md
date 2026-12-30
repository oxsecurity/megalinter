---
name: megalinter-check
description: "Collect MegaLinter lint errors for the current repository. Use when the user wants to know if the code passes linting, why the MegaLinter CI job fails, or before/after fixing lint errors. Two modes - watch a CI job (GitHub Actions, GitLab CI, Azure Pipelines, Bitbucket Pipelines) and parse its logs, or run MegaLinter locally: natively without Docker when the repository lists NATIVE_LINTERS (seconds per run), otherwise with Docker (full run or fast parallel standalone linter runs). Also says when an accepted-debt threshold (DISABLE_ERRORS_IF_LESS_THAN) can be lowered, and relays the advice MegaLinter prints in its log: a smaller image (flavor or custom flavor) for the linters in use, slow linters, folders to exclude. Use it too when the user asks whether MegaLinter can be faster or use a smaller image."
argument-hint: "[mode: watch|local] [PR/job URL or linter keys]"
allowed-tools: Bash, Read, Grep, Glob, Write, Agent, AskUserQuestion
user-invocable: true
license: MegaLinter by OX Security, Copyright 2026 - https://megalinter.io/
---

# MegaLinter check

Collect the current MegaLinter errors and produce a compact error list that the `megalinter-fix` skill can consume.

## Choose a mode

- **Watch mode** — a MegaLinter CI job exists for the current branch/PR (running or completed): parse its logs. No Docker needed.
- **Local mode** — no CI job available, or the user wants a pre-push check. Two flavors:
  - **Native** when `.mega-linter.yml` lists `NATIVE_LINTERS`: the linters run on the machine, no container, a warm run takes seconds. Go straight to "Native mode" below.
  - **Docker** otherwise, via `npx mega-linter-runner`.
- **Targeted re-check** (local, after fixes): re-run only the previously-failing linters — one native run, or parallel standalone Docker images.

## Watch mode

1. Detect the provider from `git remote get-url origin` and the CI config files present.
2. Load the matching provider guide from this skill's directory — **only the one you need**:
   - GitHub Actions → `providers/github.md`
   - GitLab CI → `providers/gitlab.md`
   - Azure Pipelines → `providers/azure.md`
   - Bitbucket Pipelines → `providers/bitbucket.md`
3. Follow the guide: locate the MegaLinter job, wait for completion if running, fetch the logs of the MegaLinter step.
4. Parse the MegaLinter summary (the `❌`/`✅` table) and per-linter error sections.
5. Check whether MegaLinter pushed its own fixes onto the branch (see below).

### MegaLinter auto-fix commits

A repository using `APPLY_FIXES` with `APPLY_FIXES_MODE: commit` lets the MegaLinter job **push its fixes back onto the watched branch**, as a commit whose subject is `[MegaLinter] Apply linters fixes` (the `commit_message` of the CI templates — adapt the pattern below if the repository customized it). This has two consequences:

- Your local branch is behind, so any later work must start by pulling.
- **A green run is not a green pull request.** Before reporting success, compare the head of the branch (`gh pr view --json headRefOid`) with the commit of the run: when an auto-fix commit landed on top, the required check is missing on the new head (on GitHub its run may wait in `action_required`, or not exist at all) and the pull request can not be merged. Apply the steps below, then report on the run of the new head.
- **The checks are not re-run.** CI providers deliberately ignore pushes made with the CI token to prevent workflow loops, so the branch keeps the now-stale results of the run that produced the fixes — commonly leaving the PR stuck on pending or failed checks that the fixes have already resolved.

A push under the user's own credentials is a genuine push event and re-triggers the checks. Pushing an **empty commit** on top of the auto-fix commit does that without rewriting the history: **these skills never force-push**, and coding agents running in an automatic permission mode refuse force-pushes anyway.

Detection is pure git, so it works identically on GitHub, GitLab, Azure and Bitbucket:

```bash
BRANCH="$(git branch --show-current)"
git fetch origin "$BRANCH"

TIP_SUBJECT="$(git log -1 --format='%s' "origin/$BRANCH")"          # tip commit of the remote branch
LOCAL_AHEAD="$(git rev-list --count "origin/$BRANCH..HEAD")"        # local commits not pushed yet
```

Push the empty commit **only when all of these hold**, otherwise do nothing and simply report what you saw:

- `TIP_SUBJECT` is the auto-fix subject. If other commits landed **after** it, do nothing: those pushes already re-triggered the checks. Once your empty commit is pushed, it is the tip, so a later pass does not push another one.
- `LOCAL_AHEAD` is `0`. If you have local commits, pull with `git pull --rebase origin "$BRANCH"` and push them normally: that re-triggers the checks by itself and no empty commit is needed.
- The working tree is clean (`git status --porcelain` is empty), otherwise the fast-forward below fails: commit or stash first.
- The branch is **not** the default branch. On `main`/`master`, ask the user before pushing.

```bash
git merge --ff-only "origin/$BRANCH"                                  # fast-forward onto the auto-fix commit
git commit --allow-empty -m "Re-run the checks after the MegaLinter fixes"
git push origin "$BRANCH"                                             # a plain push, never forced
```

Name the remote and branch explicitly on the push: a bare `git push` fails on branches that have no upstream tracking configured. If the push is rejected, the remote moved after your fetch: re-run the detection from the start.

Then tell the user the fixes were pulled and the checks re-triggered, and resume watching the new run.

## Local mode

**Native first.** When `.mega-linter.yml` lists `NATIVE_LINTERS`, use "Native mode" below. The rest of this section (resource warning, watch-or-local question, engine preflight, time bounds, orphaned containers) is about Docker and does not apply to it. A native run is cheap, so do not ask the user to choose between it and CI: run it, and mention that CI also runs the linters that are not listed.

**Docker.** Before the first local run, make sure the user is aware that running MegaLinter locally is **resource-consuming**:
it needs a reasonably powerful machine (CPU, RAM, free disk space) and a good internet connection — MegaLinter is
Docker-based and the first run downloads a large image (can be several GB depending on the flavor).
Because of this, **watch mode (CI does the work) is usually the recommended option**.
When both modes are possible (a MegaLinter CI job exists for the repository, or a branch/PR could be pushed to
trigger one) and the user did not explicitly choose, **ask them** which mode to use (use your platform's structured
question mechanism if it has one, with watch mode first/recommended) instead of starting a local run.

### Engine preflight (before every local run)

Requires a container engine (docker or podman) that actually **responds** - an installed binary proves nothing: with a stopped backend (e.g. Docker Desktop's Windows service), the `docker` CLI can hang indefinitely instead of failing fast. Probe with a bound before starting any run:

```bash
timeout 10 docker info --format '{{.ServerVersion}}'    # exit 124 = installed but not answering
timeout 10 podman info --format '{{.Version.Version}}'
```

- Chosen engine answers → proceed (pass `--container-engine podman` when using podman).
- Chosen engine errors or times out → probe the other engine the same way; if it answers, use it instead.
- Neither answers → do **not** start a run (it would hang the same way). Tell the user what you found ("Docker Desktop appears installed but is not responding - is it running?") and **ask** whether you should install or start an engine — then (and only then) load `container-engine.md` from this skill's directory for the setup instructions (prefer podman: free of charge even in enterprise contexts). If the user declines, offer **native mode** (see "Native mode" below). If the user also declines, fall back to watch mode.

### Native mode (beta)

Native mode runs the linters directly on the user's machine, without Docker: no image to pull, and a warm run takes seconds. It is the local mode when `.mega-linter.yml` lists `NATIVE_LINTERS`, and the alternative to offer when no container engine answers (see the engine preflight): in that case the repository has no `NATIVE_LINTERS` yet, so run the "Native mode" setup of `megalinter-setup` first.

- Only the linters listed in `NATIVE_LINTERS` run. CI still runs every active linter, so a green native run is **not** a green CI: the linters it skipped are returned in `skipped_linters` (below), and you tell the user they are left to CI. Never use `all` without explicit, informed consent: it installs every matching linter and trusts all of them.
- **Runner command**: use `mega-linter-runner` from `PATH` when its `--help` lists `--native`. Otherwise use `npx mega-linter-runner@latest` when `MEGALINTER_VERSION` is not `beta` and its `--help` lists `--native`, else `npx mega-linter-runner@beta`. Always check `--help`: a runner released before native mode (`10.2.0` and older) does not know it. Never pass `--release` for native commands: the runner uses `NATIVE_VERSION` of `.mega-linter.yml`, else its own default. Keep the same runner across fix and re-check loops.
- Run it, with both reports enabled through `-e` (it works with every runner version that knows `--native`):

  ```bash
  <runner> --native -e JSON_REPORTER=true -e SARIF_REPORTER=true
  ```

  A missing linter is installed on the way. When the installs have not been done yet, `--install-linters` does only that.
- Read `megalinter-reports/mega-linter-report.json`, not the console:
  - `linters[]`: `name`, `status`, `blocking`, `total_number_errors` (the error count; `number_errors` counts the files in error), `elapsed_time_s`, and `findings` (`file`, `line`, `column`, `rule`, `level`, `message`). `findings` is present when SARIF output was on; without it (a core older than the field, or a linter that did not produce SARIF) read `megalinter-reports/linters_logs/ERROR-*.log`.
  - `skipped_linters[]`: `key` and `reason` of the linters that did not run (not in `NATIVE_LINTERS`, not installed, disabled, excluded CLI lint mode).
  - `ignored_settings[]`: `key`, and `url` when remote, of the repository settings that were not used because the repository is not trusted (remote `EXTENDS`, `PLUGINS`, `PRE_COMMANDS`...). When it is not empty, tell the user which ones, that the result can differ from CI in both ways, and that `--trust-repo-commands` applies them: the user decides, you never add it. When the field is absent (older version), look for `[native] ... ignored` and `Skipped ... command(s)` in the console output (not in the log file, which misses some of them), except the lines about servers or settings acting on the machine: they do not change the result. A remote `EXTENDS`, `PLUGINS` or command that is neither in this field, nor in these lines when the field is absent, was used: never conclude from the missing option that it was ignored.
  - `tips[]`: `category` and `message` of the advice met during the run (performance, activation, deprecation, timeout, host tool version).
- Requirements: `uv` and Node.js, plus Git Bash on Windows. A missing `uv` is reported with the command that installs it.
- **Diagnose with the runner, never with the engine**: always go through `<runner>`, and never call `megalinter` or install it (`uv tool install megalinter`) yourself: the runner is the only entry that verifies it. When a native run fails before linting (missing `uv`, Git Bash or language runtime, broken install), and `--help` lists `--doctor`:
  - `<runner> --doctor` checks the prerequisites: relay what it reports.
  - `<runner> --list-linters --json` gives the native status of every linter (installed, unsupported on this platform, host tool missing).
  - A linter whose install is broken: ask the user, then `<runner> --uninstall-linters KEY` and run again. `<runner> --prune-cache` empties the download caches.
- Linters run with the user's privileges: use native mode only on a repository the user trusts, and never pass `--trust-repo-commands` on your own. Without it, the `PRE_COMMANDS`, `POST_COMMANDS`, `PLUGINS` and remote `EXTENDS` of the repository are ignored, unless the user stored an approval on this machine: `--always-approve-repo` allows all of them, `--approve-repo` only the commands, and only until the configuration changes.
- **Linters skipped by the git hooks**: the output of `git commit` or `git push` can say that the repository is `not approved on this machine`, followed by `Not run:` and the names of the linters. These linters checked nothing, even when the commit succeeds.
  - Tell the user which linters did not run, and why: they can run code of the repository, and its current configuration is not approved. The user can review it and approve it in their own terminal, see <https://megalinter.io/beta/install-native/#approve-a-repository>.
  - The approval is the user's decision: never run `--approve-repo`, and never work around it. Older versions word this message as a command to run: it is meant for the user too.
- Installs failing with `invalid peer certificate: UnknownIssuer` mean the network inspects HTTPS: re-run with `UV_NATIVE_TLS=1` (and `NODE_USE_SYSTEM_CA=1` for Node.js linters) in the environment of the command. Never write these to `.mega-linter.yml`.
- `Unknown linter(s) in NATIVE_LINTERS: X (removed in ..., use Y instead)`: replace the key in `.mega-linter.yml` after telling the user.
- The first run of a freshly installed linter can be far slower than the next ones (tens of seconds on Windows): do not report it as slow, and re-run before drawing a performance conclusion.
- Never run `--always-approve-repo` nor propose it by yourself: any future commit of the repository could then run code on the user's machine. When the console says `--always-approve-repo is active`, the user chose it: mention it at most once, not at each run, and do not ask to revoke it.
- `PARALLEL_PROCESS_NUMBER` and the time bound apply too. For a hung run, wrap the command with `timeout <seconds>`, or pass `--timeout <seconds>` when `--help` lists it.

**Docker commands.** Flavor and version are resolved automatically from `MEGALINTER_FLAVOR` / `MEGALINTER_VERSION` in `.mega-linter.yml` — do not pass `--flavor` or `--release` yourself, unless `MEGALINTER_VERSION` is missing (see "Version rule" below).

```bash
npx mega-linter-runner                            # docker
npx mega-linter-runner --container-engine podman  # podman
```

Tip: for repeated local runs (e.g. fix → re-check loops), install the runner once with `npm install -g mega-linter-runner` and call `mega-linter-runner` directly — it avoids the `npx` package resolution overhead on every invocation.

- Add `--fix` if `.mega-linter.yml` defines `APPLY_FIXES` other than `none` (the repository has opted into auto-fixing).
  The fixes stay in the working tree: **keep them**. Restore only a file whose change is line endings alone
  (`git diff --ignore-cr-at-eol --quiet -- <file>` succeeds); a file with a real change is an auto-fix that CI
  reports in its **Fixed** column, to commit with the other fixes.
- **Cap parallelism on local machines**: MegaLinter defaults to one parallel linter process per CPU core, which can saturate a dev machine where Docker shares resources with everything else. When running on a local computer — not in CI (no `CI`/`GITHUB_ACTIONS`/`GITLAB_CI`-style environment variable set) — add `-e PARALLEL_PROCESS_NUMBER=4` to full runs (use the machine's core count instead if it has fewer than 4). Skip this when the repository configuration already sets `PARALLEL_PROCESS_NUMBER`; never write it into `.mega-linter.yml`, where it would also slow down CI.
- **Always add `-e JSON_REPORTER=true`** to full runs: the JSON report is **not generated by default** (`JSON_REPORTER` defaults to `false`), and this env variable overrides the repository configuration, guaranteeing `megalinter-reports/mega-linter-report.json`.
- Then read `megalinter-reports/mega-linter-report.json` and `megalinter-reports/linters_logs/ERROR-*.log` instead of parsing the console output, and extract the console tips from the persisted log file (see "Console tips" below) - do not re-read the whole console stream for them.
- **MegaLinter v10 reports hold less**: `blocking`, `findings`, `skipped_linters` and `tips` exist only from v11 (and in the beta). When they are absent, a linter is blocking when its `return_code` is not `0`, and the files, lines and rules are in `linters_logs/ERROR-*.log`. Many v10 linters also count **1 error** whatever they found: read their log before giving a number.
- **A missing report file never means "wait"**: the runner is synchronous — once the command has exited, no report
  file will ever appear afterwards. Do not poll, sleep, or re-run for it. If the expected files are absent (the
  repository may set `REPORT_OUTPUT_FOLDER` to a custom folder or `none`, `TEXT_REPORTER: false`, or a different
  `TEXT_REPORTER_SUB_FOLDER`), fall back in order: check `REPORT_OUTPUT_FOLDER` in `.mega-linter.yml` and glob
  `**/mega-linter-report.json` / `**/linters_logs/` under it, then parse the console output — the `❌`/`✅` summary
  table and per-linter error sections are always printed there.

### Run with a time bound - never wait unbounded

Local runs can hang for environmental reasons (engine backend down, Windows bind-mount stalls - see below), so give **every** local invocation (prerun, full run, targeted re-check) an explicit bound:

1. Prefer the runner's own flag when available: check `npx mega-linter-runner --help` for `--timeout`, and pass `--timeout <seconds>` if listed - on expiry it also stops and removes the container. Do not assume it exists (older runner versions).
2. Fallback: wrap with the shell coreutils command - `timeout <seconds> npx mega-linter-runner ...`. This kills the wrapper only, **not** the container: after it fires, do the orphan cleanup below.
3. Launch in the background with output going to a log file and check it every 1-2 minutes; never sit in a single indefinite blocking call.

Suggested bounds: **full run 30 min**, **prerun or targeted single-linter run 10 min** - a full flavor run on a mid-size repo normally takes minutes, not hours. First run on a machine: pre-pull the image separately (`docker pull <image>` / `podman pull <image>`) so the multi-GB download does not eat the bound.

### Stalled or just slow? Diagnose, don't keep waiting

No new log output for ~5 minutes is a possible stall, not proof of work. Diagnose actively (`<engine>` = docker or podman):

1. `<engine> ps -a` - is the container still there, and how long has it been "Up"?
2. `<engine> logs --tail 30 <name>` - what was the last line? A phase boundary that never advances (e.g. "...collects the files to analyse", "Processing linters on [N] parallel cores") shows where it is stuck.
3. `<engine> exec <name> ps aux` - what is running inside, and how much cumulative CPU TIME do those processes show vs the container's wall-clock uptime? **Seconds of CPU over hours of uptime = I/O stall** (filesystem or network), not real computation: stop waiting, kill the run, clean up (below), and report the diagnosis instead of polling further. On Windows the usual culprit is the WSL2 bind-mount penalty - see "Windows bind-mount slowness" in `performance.md`.

### Orphaned containers after a forced kill

Killing the wrapping command (shell `timeout` expiring, Ctrl-C, killing the npx process) does **not** reliably stop the container - especially on Windows, where signal forwarding is unreliable. Only the runner's own `--timeout` guarantees cleanup. After any forced interrupt:

1. `<engine> ps -a` - look for a still-"Up" container running a megalinter image.
2. `<engine> stop <name>`, then `<engine> rm <name>`, for each match.

### First local run: prerun analysis

Before the **first** local full run on a repository (fresh `megalinter-setup`, or no `megalinter-reports/mega-linter-report.json` from a previous run), start with a prerun analysis so the real run is not wasted on a badly tuned configuration. Also use it later whenever the user asks to tune MegaLinter performances.

Prerun works with MegaLinter v10 and every later version, betas included. Skip this step (go straight to the full run) only when `MEGALINTER_VERSION` in `.mega-linter.yml` is older than v10.

1. Run MegaLinter in analysis-only mode (fast: no linter is run, and the image pull is reused by the real run right after):

   ```bash
   npx mega-linter-runner --prerun
   ```

2. Read `megalinter-reports/prerun-report.json`. Each entry of `suggestions` describes a `.mega-linter.yml` change: `variable`, `operation` (`append` to a list / `set`), `values`, `safe`, `reason`, `details`.
3. Review the suggestions with the user:
   - `safe: true` suggestions (directories containing only gitignored files) do not change the linting scope - present them grouped, recommend applying them.
   - `safe: false` suggestions (well-known generated folder names still containing lintable files, flavor change) need an explicit user decision - ask about each one, with the file counts from `details`. A flavor change also requires updating the image reference in the CI workflow files.
4. Apply the accepted changes to `.mega-linter.yml`, then continue with the normal full run.

If the report file is missing after the run (image older than v10 that ignored `MEGALINTER_PRERUN` and linted everything), treat the output as a normal full run instead of re-running.

## Targeted re-check (after fixes)

**Native** (`NATIVE_LINTERS` is listed): one call re-runs the linters that failed, on the files that were fixed. It replaces the parallel Docker runs below, and costs a couple of seconds:

```bash
<runner> --native -e NATIVE_LINTERS=PYTHON_RUFF,MARKDOWN_MARKDOWNLINT -e JSON_REPORTER=true -e SARIF_REPORTER=true src/a.py src/b.py README.md
```

The linters that did not fail are not re-run, and the files given as arguments scope the file-based linters (project-scoped ones scan the repository anyway). Unchanged files that a linter found clean before are skipped by its results cache, so a re-check of a whole run is cheap too.

**Docker**: re-run only what previously failed, in parallel (max 4 concurrent containers):

```bash
npx mega-linter-runner --linter PYTHON_RUFF -e JSON_REPORTER=true src/a.py src/b.py &
npx mega-linter-runner --linter MARKDOWN_MARKDOWNLINT -e JSON_REPORTER=true README.md &
wait
```

(`-e JSON_REPORTER=true` for the same reason as in full runs: the JSON report is not generated by default.)

**Version rule (all skills)**: these skills work with MegaLinter `10.2.0` and every later version, betas included. With an older version, propose an upgrade (`megalinter-setup`) first. Runner and Docker image versions follow `MEGALINTER_VERSION` from `.mega-linter.yml` — invoke `npx mega-linter-runner@beta` when it is `beta`, plain `npx mega-linter-runner` otherwise, and do not pass `--release` yourself.

**Exception, no `MEGALINTER_VERSION`**: the runner does not read the CI files, and uses `latest`, which can be another major version than the CI. When the CI file pins a version (`uses: oxsecurity/megalinter/flavors/python@v10`, `image: ghcr.io/oxsecurity/megalinter-python:v10`, or the comment next to a commit SHA), pass it with its flavor to every Docker command (`--release v10 --flavor python`, without `--flavor` for `--linter` runs), and propose to add `MEGALINTER_VERSION` and `MEGALINTER_FLAVOR` to `.mega-linter.yml`.

- Pass the fixed files as arguments for file-scoped linters; omit the file list for project-scoped linters (e.g. `REPOSITORY_*`, `COPYPASTE_JSCPD`).
- Each run writes its reports to `megalinter-reports/<linter_key_lower>/` — no conflict between parallel runs.
- Local-mode guardrails apply here too: engine preflight first, bound each run (~10 min per standalone linter), and check for orphaned containers after any forced kill.

## Output contract

Whatever the mode, summarize the result in this shape (this is what `megalinter-fix` consumes):

```json
{
  "status": "success|errors|failure",
  "linters": [
    {
      "key": "PYTHON_RUFF",
      "errors": 12,
      "fixable": true,
      "blocking": true,
      "files": ["src/a.py"],
      "samples": ["src/a.py:10:5 E501 line too long"]
    }
  ],
  "skipped_linters": [{"key": "SPELL_CSPELL", "reason": "not listed in NATIVE_LINTERS"}],
  "ignored_settings": [{"key": "EXTENDS", "url": "https://example.com/base.yml"}]
}
```

- `samples`: at most 10 lines per linter. In native mode, build them from the report `findings` as `file:line:column rule message`.
- `skipped_linters`: native mode only. These linters did not run, and CI still runs them: tell the user the result is not a full equivalent of the CI job.
- `ignored_settings`: native mode only, omitted when empty (the remote `EXTENDS`, `PLUGINS` and commands were then used, unless `status` is `failure`). Relay it even when the run is green.

Distinguish **blocking** linters (❌, fail the job) from non-blocking ones (⚠️, `DISABLE_ERRORS: true`, and ☑️, errors accepted as debt below their threshold). `errors` is the error count (`Errors` column, `total_number_errors` of the JSON report). A `failure` status means the job/run itself broke (container engine, network, configuration): include a `"failure_reason"` field with a short cause excerpt instead of linter errors. In watch mode, a `"job_url"` field may be added for reference. Add the optional `"tips"` field when console tips were found (see below).

In watch mode, add the optional `"auto_fix_commit"` field when MegaLinter pushed its own fixes onto the branch, so the caller knows the working copy is behind and whether the checks were re-triggered:

```json
"auto_fix_commit": {
  "sha": "94873de",
  "subject": "[MegaLinter] Apply linters fixes",
  "is_branch_tip": true,
  "checks_retriggered": true
}
```

## Accepted debt: thresholds that can go down (even when the run is green)

A repository can accept errors as debt with `<LINTER_KEY>_DISABLE_ERRORS_IF_LESS_THAN: N` (set at setup time by `megalinter-fix`, section 4; this skill only ever proposes lowering a threshold, never adding or raising one, nor disabling a linter): the linter's errors fail the run only when there are N or more. Debt is meant to be paid back, so after every **full** run, compare each threshold with the linter's current error count:

- The thresholds are the `*_DISABLE_ERRORS_IF_LESS_THAN` keys of `.mega-linter.yml`, and the `Max errors` column of the summary table (which also shows the ones coming from `EXTENDS`). The JSON report does not hold them
- **Count + 1 < N**: errors were fixed, the threshold can go down. Propose lowering it to the count plus one, or removing the key when the count is 0 (`1` is the same as no threshold)
- **Count ≥ N**: the linter is ❌, the debt grew. The new errors are fixed or justified: never propose raising the threshold
- Only compare after a run that lints every file: a run limited to changed files, to some linters (targeted re-check), or to `NATIVE_LINTERS` (for the other linters) counts less than the real debt

Add the thresholds to the output (every linter with one, even at 0 errors):

```json
"thresholds": [
  {"key": "PYTHON_RUFF", "max_errors": 5, "errors": 2, "can_lower_to": 3},
  {"key": "TYPESCRIPT_ES", "max_errors": 3, "errors": 0, "can_lower_to": null}
]
```

`can_lower_to` is the proposed new value, `null` when the key can be removed (0 errors), and absent when the threshold is already at its lowest. Tell the user, in one line per linter ("ruff has 2 errors left, its threshold can go from 5 to 3"), and **ask before editing `.mega-linter.yml`**. When they accept, explain the new value in one line ("a 3rd ruff error now fails the run").

## Console tips (even when the run is green)

MegaLinter's console output is full of actionable advice for agents that never reaches the JSON report: performance warnings (">300 .gitignored files... consider ADDITIONAL_EXCLUDED_DIRECTORIES", "Heavy folders detected"), flavor suggestions, `[Activation]` notices explaining why a linter did not run, deprecation and removed-linter notices, timeout kills, forwarded-exclusion traces. Always collect them:

- **Native mode**: the JSON report already holds them in `tips` (curated at the source: each entry has a `category` and a `message`). Use it, and skip the console grep below.
- **Docker local mode**: the full console stream is persisted in the report folder - glob `megalinter-reports/mega*linter.log` (file name from `LOG_FILE`, default `megalinter.log`; `LOG_FILE: none` disables it, then use the captured console output). Grep it instead of re-reading the console: `grep -E "⚠|WARNING|\[Activation\]|Heavy folders|To improve|[Ff]lavor|deprecat|Timed out|[Cc]onsider" <log-file>`.
- **Watch mode**: the CI job log IS the console output - apply the same grep to the downloaded log.

Curate the matches into at most 10 one-line entries: keep lines that suggest a configuration, performance, or upgrade action; drop per-file lint errors, banners, and progress lines; dedupe repeats. Add them to the output as:

```json
"tips": [
  "More than 300 .gitignored files detected (612): consider adding directories to ADDITIONAL_EXCLUDED_DIRECTORIES (heaviest: site, coverage)",
  "[Activation] MARKDOWN_RUMDL inactive: set MARKDOWN_DEFAULT_STYLE=rumdl to activate"
]
```

Relay the tips to the user after the error summary, and feed the configuration-related ones into the `megalinter-setup` refinement step or the prerun suggestions review when one is in progress. Like performance suggestions, never apply a tip without the user's agreement.

## Performance check (even when the run is green)

MegaLinter's summary table includes an `Elapsed time` column per linter — always collect it. Add a `"slow_linters"` field to the output when any linter took **more than 30 seconds** or more than **25% of the total lint time**:

```json
"slow_linters": [{"key": "REPOSITORY_GRYPE", "elapsed_seconds": 116.6}]
```

When `slow_linters` is non-empty, load `performance.md` from this skill's directory and report the matching improvement suggestions to the user — explicitly noting that nothing is failing and these are pure speed wins. Never apply a performance change (exclusions, caching, disabling a linter) without the user's agreement.

## Optimization: sub-agents (Claude Code and compatible agents)

If sub-agents are available and the agent definitions are installed (see `megalinter-setup`):

When MegaLinter is installed as an agent plugin the definitions are namespaced (`megalinter:megalinter-watcher`, `megalinter:megalinter-runner`, `megalinter:megalinter-fixer`); installed as skills they keep their bare names. Use whichever form your platform lists.

- Watch mode → spawn `megalinter-watcher` with the branch/PR reference; it polls, fetches and parses, and returns the output contract (with the `thresholds`).
- Local mode → spawn `megalinter-runner` with the command to run; it executes and digests the reports.
- Targeted re-check → native: spawn a single `megalinter-runner` for the one native call. Docker: spawn one per standalone linter run, in parallel (max 4).

This keeps multi-megabyte CI logs and linter output out of your context. Without sub-agents, do everything inline.
