# Training e2e report, 2026-12-08 to 2026-12-09, second walk of Levels 1 to 3 with Claude Sonnet

Course: oxsecurity/megalinter-training `main`, after the fixes of the first Sonnet walk
(`training-e2e-report-2026-12-06-sonnet-all-levels.md`). Learner agent: **Claude Sonnet** in the Claude
Code extension of VS Code, driven by `scripts/vscode/drive.mjs` on a hidden desktop, Windows 11 + Git
Bash. Skills: the MegaLinter plugin of branch `feat/training` (#9756, `vscode.ps1 -PluginRef feat/training`).
CI image `oxsecurity/megalinter@beta`, then the learner's custom flavor from Lab 3.6. Fork: a fresh
`nvuillam/megalinter-training`; Level 3 repositories `megalinter-training-config`,
`megalinter-training-cli`, `megalinter-custom-flavor-patchwork`, `megalinter-training-legacy`, all public
and marked "megalinter-training e2e throwaway repository".

Prompts: the short prompts of the labs, verbatim; the capstone prompt written from its five points.
Questions of the agent answered as the labs prepare them. Pictures retaken only when stale or wrong; every
picture of the walked labs looked at on contact sheets, and every picture of `labs/_assets` OCR-scanned
for "Socket" (`scripts/ocr-socket.ps1`): no hit.

Results page, with the retaken pictures: <https://claude.ai/artifact/FMRXJDVSzqaLbK3jrL4QXt> (private until
shared).

## Result

| Lab         | Status                                                                                    |
|-------------|-------------------------------------------------------------------------------------------|
| 1.1 to 1.5  | PASS; Lab 1.4 check fixed (course #18); `1-4-debt` and `fork-after-init` retaken          |
| 2.1 to 2.10 | PASS; `check --level 2` PASS after course #19; `2-4-exceptions` retaken                   |
| 3.1 to 3.6  | PASS; old repository names redirected (T31); flavor push refused by a stale package (T38) |
| 3.7, 3.8    | NOT COVERED: no Grafana Cloud stack, no Google AI Studio key (user decision)              |
| 3.9 to 3.12 | PASS; `3-10-why` retaken; 3.12 check fixed                                                |
| 3.13        | PASS: five pull requests in the resumed session, every legacy linter fixed or justified   |
| Level 3     | `check --level 3` PASS except 3.7 and 3.8, after the Lab 2.4 audit fix (T45)              |

The claim links of Levels 2 and 3 were produced, not submitted.

## Findings

`T` numbers of the walk, in the order they were met.

### MegaLinter (all merged by the user during the walk)

- **T15**: `JAVASCRIPT_ES` failed natively on Patchwork: its `eslint.config.js` needs
  `@typescript-eslint/parser`, installed natively for `TYPESCRIPT_ES` only. **#9790**
- **T22, Lab 2.6**: `skip fix` was read from `head_commit.message`, empty on `pull_request` events, the only
  ones fixes are committed on. **#9792**
- **T25, Lab 2.7**: code scanning rejected the whole SARIF upload: the result made for a failed linter
  without findings had no location. **#9791**
- **T41, Lab 3.10**: an explicit `<LINTER>_CONFIG_FILE` that does not exist was ignored silently, the
  linter running with its own defaults. **#9793** warns
- **T26**: the BETA, flavors, PyPI and runner deployments waited for approval from 2026-12-07 to
  2026-12-08 23:24, so Labs 2.7, 3.5 and 3.6 met bugs already fixed on main (#9786, #9787, #9788). Approved
  during the walk
- **T24, T36 (OPEN, user decision)**: `tflint --init` downloads its plugins anonymously and hit the GitHub
  rate limit twice (Labs 2.7 and 3.5). Options: give `GITHUB_TOKEN` to `tflint --init` only, or bake the
  default plugins in the image
- **T27 (OPEN)**: native `ty` reports `yaml` and `requests` unresolved while CI passes: in Docker ty sees
  MegaLinter's own Python packages. Native and Docker parity gap
- **T37 (OPEN)**: a custom flavor of a past release is unbuildable once Alpine drops the pinned apk version
  (`go=1.26.10-r0` for v10.2.0)
- **T39 (OPEN)**: the generated flavor `action.yml` points to `:latest`, which does not exist while only
  `beta` was built
- **T42 (OPEN)**: DevSkim DS173237 flags the hashes of `skills-lock.json`, written by `npx skills add` as
  the agent skills documentation recommends. Ignore that file by default, or warn in the documentation
- **T46 (by design, now taught)**: native runs and hooks ignore a remote `EXTENDS` until the repository is
  trusted (`config.py`, `--trust-repo-commands`). From Lab 3.1 on, the learner's machine lints without the
  shared rules
- **T11 (observation)**: pinning `oxsecurity/megalinter@beta` to a commit still runs the moving `:beta` image

### Agent skills (fixed on #9756, `feat/training`)

- **T1**: the `megalinter-setup` description held invalid YAML (`npx skills add` would drop the skill)
- **T6**: the native list question hid the CI-only list and the reasons: they are now written before asking
- **T40 (OPEN)**: the learner agent started Docker Desktop by itself and ran MegaLinter containers (Labs
  3.4, 3.5, 3.9) to see which linters fail. Docker is now denied in the learner configuration; the skills
  could say to read CI instead of starting Docker

### Course (course pull requests #18, #19, #20)

- **T12, Lab 1.4**: `deploy.sh` made safe by `set -e` kept its `cd` (shellcheck no longer reports it): the
  seed accepts it
- **T4, T8, T10, T13, Level 1 text**: four skills named; the auto-fix question prepared; inline `# nosec`
  accepted, disabling a linter refused; the jscpd threshold shown done right
- **T18, T19, T23, T28, T29, T30, Level 2**: a true reason for the image tag skips; one reason comment
  heading a block of identical suppressions; formatters report warnings; the shorter `github.ref` form;
  the Level 1 debt a formatter leaves as warnings now caught at Lab 2.4; pylint `import-error` in diff mode
- **F2 merges**: Claude Code's auto mode refused `gh pr merge` in most labs: the help says to click Merge
- **T32, Lab 3.3**: the ruleset step is an explicit prompt; any ruleset name accepted
- **T38, Lab 3.6**: `permission_denied: write_package` when the package outlived a deleted flavor repository
- **T41, Lab 3.10**: only `EXTENDS` stops the run; the empty repair may be closed instead of merged
- **T43, Lab 3.12**: the check took the Lab 3.6 pull request for the MegaLinter upgrade; an upgrade is now
  cited only when merged after the update configuration
- **T44, Lab 3.13**: pill 2 of `3-13-plan` frames how the agent checks each merge, not the decisions the
  text named (the planning session of this walk was lost with a reboot, so the text follows the picture)
- **T45, Level 3 check**: the Lab 2.4 audit read the skills committed in Lab 3.11, whose documentation
  examples carry `# noqa` and `eslint-disable`: every learner committing the skills failed Level 3

### Walk environment and scripts

- **T2, T31**: a renamed repository answers on its old name, so the agent "found" the old Level 3
  repositories. Delete them before a walk, or tell the agent in the lab's first message
- **T3**: `review-lab.mjs` counts pills per step and per section, as pills are numbered through the lab
- **T9, T14, T16 (OPEN, course start state)**: on a Windows CRLF checkout, native shellcheck and formatters
  report extra problems and zizmor points one line off. A `.gitattributes` (`eol=lf`) in the Patchwork start
  state would remove it for every Windows learner
- **Reboot**: `E2E_PLUGIN_REF` is lost (start with `-PluginRef`), and a pending VS Code background update
  makes every new VS Code instance quit until VS Code is restarted

## MegaLinter pull requests

| PR    | What                                                                   | State          |
|-------|------------------------------------------------------------------------|----------------|
| #9756 | Training, skills, skill fixes and this report (`feat/training`)        | Open, to merge |
| #9790 | Native `JAVASCRIPT_ES` installs typescript-eslint                      | Merged         |
| #9791 | SARIF results always located                                           | Merged         |
| #9792 | `skip fix` stops the fixes on pull requests                            | Merged         |
| #9793 | Warn when `<LINTER_KEY>_CONFIG_FILE` is not found                      | Merged         |

## Course pull requests

| PR  | What                                                                     | State  |
|-----|--------------------------------------------------------------------------|--------|
| #18 | Lab 1.4 check: `deploy.sh` made safe by `set -e`                         | Merged |
| #19 | Level 1 and Level 2 fixes of the walk                                    | Merged |
| #20 | Level 3 fixes, the Lab 2.4 audit, the help on refused merges             | Merged |

## Not covered

- Labs 3.7 and 3.8: no account or key, by decision
- macOS and Linux learners: Windows only

## Cleanup left to the user

The fork `nvuillam/megalinter-training`, the four Level 3 repositories, the `-old-1206` repositories of the
first walk, the ghcr package `megalinter-custom-flavor-patchwork/megalinter-custom-flavor`, the learner
folder `C:\megalinter-e2e`, and the worktrees `../megalinter-native-js-ts`, `../megalinter-sarif-location`,
`../megalinter-skip-fix`, `C:/git/megalinter-config-file-warning`, `C:/git/megalinter-training-seedfix`.
