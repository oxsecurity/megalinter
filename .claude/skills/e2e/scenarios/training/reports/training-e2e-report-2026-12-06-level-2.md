# Training e2e report, 2026-12-06, Level 2 with Claude Code (interrupted after Lab 2.1)

Course commit: `a4f4139` (oxsecurity/megalinter-training `main`). Fixes on branch `fix/level-2-walk`.
MegaLinter: plugin cloned from oxsecurity/megalinter `main` at `b3774ed` (plugin 1.0.51); runner
`mega-linter-runner@beta` = `10.2.1-beta202612051018.0`; CI image `oxsecurity/megalinter@beta`. Agent:
Claude Code 2.1.337, headless (`claude -p`), Windows 11 + Git Bash, Node 24.11.1. Fork:
`nvuillam/megalinter-training`, continued from the end state of the Level 1 walk (learner clone and plugin
clone of `20261205-level1`). Raw run: `e2e-report/training/20261206-level2/`.

The walk was stopped on purpose after Lab 2.1 step 2: the course owner decided to rewrite every Level 1
and Level 2 prompt as the shortest natural request (the labs say what to answer to the skills' questions),
to make Level 1 accept today's debt with thresholds that Level 2 pays back, and to take the agent
screenshots in VS Code with the Claude Code extension. The rest of Level 2 is to be walked again with the
new prompts and that driver.

## Result

| Lab  | Agent       | Fidelity       | Status       | Findings                                                                                                                                                                                                                                                                        |
|------|-------------|----------------|--------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| 2.1  | Claude Code | F3 (steps 1-2) | FIXED        | The pull request is opened by the learner's account, not by Tomás; the teammate layer reverts the learner's Level 1 dependency pins; 3 findings no seed plans (v8r, flake8, mypy); the markdownlint seed is fixed by APPLY_FIXES before it is reported; two MegaLinter comments |
| 2.2  | -           | F1 (read)      | FIXED (text) | The lab did not say what to answer to the setup skill (lists confirmation, pre-commit question)                                                                                                                                                                                 |
| 2.3  | -           | F1             | NOT COVERED  | Prompts shortened only                                                                                                                                                                                                                                                          |
| 2.4  | -           | F1             | FIXED (text) | pylint `import-error` + `E0015 suggestion-mode` (MegaLinter #9762), 26 checkov hardening checks and the tflint 401 (MegaLinter #2699) were not prepared                                                                                                                         |
| 2.5  | -           | F1             | FIXED (text) | requests/certifi/idna regressions of the teammate branch not mentioned                                                                                                                                                                                                          |
| 2.6  | -           | F1             | FIXED (text) | The lab taught an empty commit; the megalinter-check skill re-pushes the bot commit as "🤖 [MegaLinter] ..." with `--force-with-lease`. APPLY_FIXES is already on after Lab 1.3                                                                                                 |
| 2.7  | -           | F1             | FIXED (text) | "one comment per pull request" is not what the installer workflow gives (MegaLinter #9775)                                                                                                                                                                                      |
| 2.8  | -           | F1             | OPEN         | The lab taught `rev: main`; the setup skill writes local hooks on `mega-linter-runner@beta` until a release ships them. Lab text fixed; **the 2.8 audit rule rejects local hooks** (course, `scripts/verify/rules.mjs`, not fixed here)                                         |
| 2.9  | -           | F1             | FIXED (text) | `concurrency` is already written by the installer; MegaLinter suggests a custom flavor, not an official one                                                                                                                                                                     |
| 2.10 | -           | F1             | NOT COVERED  | Prompts shortened, debt finish line added                                                                                                                                                                                                                                       |

## Findings

### Lab 2.1

- **2.1-a (FIXED)**: "A pull request ... by Tomás": GitHub shows the pull request opened by the learner's
  account (the course CLI uses the learner's token); only the commit is Tomás's. Lab text fixed.
- **2.1-b (FIXED in text, course CLI change proposed)**: the `patchwork/level-2` layer writes whole files over
  the learner's `main`: `api/requirements.txt` goes back to `requests==2.32.4` and drops the `certifi` and
  `idna` pins the agent added in Level 1. The agent noticed ("the PR downgrades requests"). Lab 2.5 now says
  so. Proper fix, in `scripts/training/teammate.mjs` (not touched: another agent owns it): merge
  `requirements.txt` lines instead of replacing the file.
- **2.1-c (FIXED, practice code)**: three findings no seed plans: v8r (`workflow_dispatch` input without
  `type`), flake8 E501 (98-character docstring), mypy `var-annotated` (`_CACHE = {}`). Fixed in the layer.
- **2.1-d (FIXED in text)**: seed `p2-markdownlint-list-marker` never reaches the error list: CI runs with
  `APPLY_FIXES: all`, so markdownlint reports it as Fixed. The native run fixes it in the clone, so the 2.4
  audit still passes. Lab 2.4 explains it instead of asking to fix "the Markdown list".
- **2.1-e (MegaLinter, filed #9775)**: two identical MegaLinter comments: the installer workflow runs on
  `push` and `pull_request`, both runs finish in the same second and both create the comment.
- **2.1-f (observed)**: step 2 sorted 186 errors of 22 linters into the four groups the lab expects
  (exclude 11, configure 39, fix 35, security 101), read from CI by the watcher sub-agent, no change made,
  0 permission denials, 287 s, $0.64. Seeds fired: bandit x4, tflint, checkov (bucket, privileged pod),
  kubeconform, actionlint, zizmor, cspell, eslint/standard on `dist` and `vendor`, betterleaks x2,
  secretlint, trivy, osv-scanner, grype. Not fired as errors: markdownlint (2.1-d).
- **2.1-g (MegaLinter, already filed)**: pylint reports `E0015 Unrecognized option: suggestion-mode` from
  MegaLinter's default `.pylintrc` (#9762) and `import-error` on `yaml`/`requests`; tflint fails `--init`
  with `401 Bad credentials` because MegaLinter replaces `GITHUB_TOKEN` with `HIDDEN_BY_MEGALINTER`
  (diagnosed in #2699, tflint descriptor note). Both are now answers in Lab 2.4.

### Labs 2.2 to 2.10 (read against the skills, not walked)

The new prompts were checked against `skills/megalinter-setup`, `megalinter-check`, `megalinter-fix` and
`megalinter` of the MegaLinter repository. Each answer a lab names matches a question the skill really asks:
where MegaLinter runs (1b), the confirmation of the native lists (native mode step 2), the pre-commit hooks
question with its three options (native mode step 4), the wrap-up "how to see MegaLinter in action", and
the fix skill's confirmation before any disable. Lab 2.6 now follows the check skill's auto-fix commit
handling; Lab 2.8 follows the setup skill's hook rule (latest release tag `v10.2.0` does not ship the native
hooks, so local hooks on the beta runner).

### Level 1 changes requested during the run

Lab 1.4 now reaches green with accepted debt: `<LINTER_KEY>_DISABLE_ERRORS_IF_LESS_THAN` set to the current
count plus one (`errors < threshold` do not fail, `megalinter/Linter.py`), `DISABLE_ERRORS_LINTERS` only for
a linter whose count changes by itself, never `DISABLE_LINTERS`. The 1.4 audit accepts a fix seed left in the
code when its linter carries that debt, except bandit. `unjustifiedDisables` requires a reason on a
threshold above 1 (one comment covers a block). Seeds are unaffected: thresholds do not remove findings from
the report, and `seeds-check` runs on the start states without the learner's configuration.

### Configuration keys explained, pictures to come

Every step whose prompt changes the MegaLinter configuration now explains, in its "You should now see",
each key it changes: name, value, effect. The values are the ones the Level 1 walk produced (installer
of `mega-linter-runner@beta`, setup skill). They carry no **(n)** marker yet: `check-pills.mjs` fails on a
cited pill that no picture of the step carries. The VS Code walk adds one picture of the updated file per
step, one pill per key, in this order:

| Lab, step | File in the picture                                                                 | Pills, in order                                                                                                                                                      |
|-----------|-------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| 1.3, 1    | `.mega-linter.yml`, then the workflow                                               | `MEGALINTER_FLAVOR`, `MEGALINTER_VERSION`, `APPLY_FIXES`, `SHOW_ELAPSED_TIME`; `on`, `APPLY_FIXES_EVENT`, `APPLY_FIXES_MODE`, `VALIDATE_ALL_CODEBASE`, `concurrency` |
| 1.3, 2    | `.mega-linter.yml`                                                                  | `NATIVE_LINTERS`                                                                                                                                                     |
| 1.4, 3    | `.bandit.yml` (`.hadolint.yaml` if present)                                         | `assert_used.skips` (`ignored`)                                                                                                                                      |
| 1.4, 4    | `.mega-linter.yml`                                                                  | each `_DISABLE_ERRORS_IF_LESS_THAN`, `DISABLE_ERRORS_LINTERS`                                                                                                        |
| 2.2, 2    | `.mega-linter.yml` diff                                                             | `NATIVE_LINTERS` additions                                                                                                                                           |
| 2.3, 1    | `.mega-linter.yml`                                                                  | `ADDITIONAL_EXCLUDED_DIRECTORIES` or `FILTER_REGEX_EXCLUDE`                                                                                                          |
| 2.4, 2    | `.cspell.json`, the `nosec` line, `.pylintrc`, a `checkov:skip`, `.mega-linter.yml` | `words`, `# nosec B311`, `disable`, `checkov:skip`, `TERRAFORM_TFLINT_UNSECURED_ENV_VARIABLES`                                                                       |
| 2.4, 3    | `.mega-linter.yml` diff                                                             | thresholds removed or lowered                                                                                                                                        |
| 2.6, 2    | workflow                                                                            | `APPLY_FIXES`, `APPLY_FIXES_EVENT`, `APPLY_FIXES_MODE`, `persist-credentials`, `contents: write`                                                                     |
| 2.6, 4    | `.mega-linter.yml` diff                                                             | formatter thresholds removed                                                                                                                                         |
| 2.7, 1    | workflow                                                                            | `SARIF_REPORTER`, `upload-sarif`, `security-events: write`                                                                                                           |
| 2.8, 1    | `.pre-commit-config.yaml`                                                           | `repo: local`, `entry`, `--filesonly`, `stages`, `require_serial`                                                                                                    |
| 2.9, 1    | workflow                                                                            | `VALIDATE_ALL_CODEBASE` expression                                                                                                                                   |
| 2.10, 2   | `.mega-linter.yml` (and `.golangci.yml`)                                            | Go linters in `NATIVE_LINTERS`, golangci-lint rules, thresholds gone                                                                                                 |

## Not fixed, and why

- **Course audit rules of Level 2** (`scripts/verify/rules.mjs`, owned by the Level 3 agent):
  - 2.8 requires `repo: https://github.com/oxsecurity/megalinter` with a `rev`: it fails on the local hooks
    the setup skill writes until v11. Accept `repo: local` hooks whose ids are `megalinter-native-*` and
    whose `entry` runs `mega-linter-runner` with `--native`
  - 2.6 matches the bot commit with `^\[MegaLinter\] Apply linters`: after the skill's amend it is
    `🤖 [MegaLinter] ...`; it still passes through the `megalinter-bot` author login, but the regex should
    allow the prefix
  - 2.10 (or 2.4) should check the debt thread: no `_DISABLE_ERRORS_IF_LESS_THAN` above 1 left without a
    reason at the end of Level 2, and the Level 1 fix seeds resolved on `main`
- **Course CLI** (`scripts/training/teammate.mjs`): merge `requirements.txt`/`package.json` with the
  learner's `main` (2.1-b); ignore closed pull requests when deciding that a teammate's pull request
  "already exists", or a reset can never reopen it
- **MegaLinter skills**: no skill proposes a `DISABLE_ERRORS_IF_LESS_THAN` baseline. `megalinter-fix`
  section 4 (Disabling) lists inline disable, rule exclusion, `<KEY>_FILTER_REGEX_EXCLUDE`,
  `<KEY>_DISABLE_ERRORS: true`, `DISABLE_LINTERS`; only the per-linter fix guides mention the threshold.
  Proposed: a "first install: accept today's debt" option in `megalinter-fix` section 4 (and offered by
  `megalinter-setup` section 6 after the first red run): for each linter still in error, propose
  `<KEY>_DISABLE_ERRORS_IF_LESS_THAN: <current errors + 1>` with a comment, before `<KEY>_DISABLE_ERRORS`
  and `DISABLE_LINTERS`; never for security linters; and in `megalinter-check`, report the linters whose
  threshold can be lowered (errors now below the threshold minus one)

## What this run did not cover

- Labs 2.1 step 3 to 2.10: NOT COVERED by an agent (stopped on request), read only
- Screenshots: none taken (to be taken in VS Code with the Claude Code extension)
- fr and es: mirrored and restamped, not walked
- The new Level 1 flow (short prompts, accepted debt): not walked

## What this run can never tell you

An agent is not a beginner, a script is not a person clicking, a single walk is not a distribution of
agent behaviors, and the free tiers of third-party services move (the dependency CVEs of 2.1-f will differ
next week).
