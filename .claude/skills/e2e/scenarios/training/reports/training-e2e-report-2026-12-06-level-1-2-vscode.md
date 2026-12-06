# Training e2e report, 2026-12-06, Levels 1 and 2 with Claude Code in VS Code

Course: oxsecurity/megalinter-training `main`, then branch `e2e/level-1-claim-level-2` (course pull
requests #11, merged, and #12, draft). Agent: Claude Code extension in VS Code, driven by
`scripts/vscode/drive.mjs`, Windows 11 + Git Bash. Skills: the MegaLinter plugin from oxsecurity/megalinter
`main` (#9776 merged: debt baseline offered only during setup). CI image `oxsecurity/megalinter@beta`.
Fork: a fresh `nvuillam/megalinter-training`, learner clone in `C:\megalinter-e2e\projects\` (outside the
home folder, so the learner agent does not read the maintainer's `CLAUDE.md`). Prompts: the short prompts
of the labs, skill questions answered as the labs say.

Goal: every course picture taken for real, with numbered pills cited `(n)` in English, French and
Spanish: the agent panel beside the open file, each MegaLinter configuration change with a pill per
changed key, the MegaLinter pull request comment of every CI run, GitHub pages cropped with pills.

Results page, with every picture: https://claude.ai/artifact/68BMNpMptjpxnAnRmdkFox (private until shared).
Course pull request #12 merged on 2026-12-06.

## Result

| Lab         | Status                                                                                 |
|-------------|----------------------------------------------------------------------------------------|
| 1.1 to 1.5  | PASS, pictures in course #11 (merged), claim pictures in #12                           |
| 2.1 to 2.6  | PASS, pictures and text in #12                                                         |
| 2.7         | PASS once #9784 reached the beta image: the Security tab and reporters pictured         |
| 2.8 to 2.10 | PASS, pictures and text in #12, Level 2 claim (answer and form) pictured               |
| Level 2     | `check --level 2`: all 15 labs pass                                                    |

## Findings

Numbers follow the order they were met in the walk.

### MegaLinter

- **7, 21**: zizmor and `tflint --init` receive the hidden `GITHUB_TOKEN` and fail with 401 on every fresh
  setup. Fix: #9779
- **17, 33**: Claude Code auto mode refuses the skill's amend + `--force-with-lease` push of the bot fix
  commit; the agent pushes an empty commit. Fix: #9780 (megalinter-check re-runs the checks with an empty
  commit, never a force-push). Lab 2.6 teaches the empty commit
- **24, 31**: `FILTER_REGEX_EXCLUDE` forwarding: `(^|/)web/(dist|vendor)/` forwarded the whole `web` folder,
  `[\\/]` classes forwarded nothing, and escaped groups (`\.`) regressed. Fixes: #9781 (skills write a
  plain forwardable regex) and #9782 (a folder is forwarded only when the regex excludes everything below it)
- **27**: MegaLinter's default `.pylintrc` sets `suggestion-mode`, E0015 with pylint 4 (#8419 closed
  without fix). Fix: #9783
- **34**: GitHub code scanning rejects the combined SARIF report (44 runs, at most 25), and with
  `APPLY_FIXES` `sqlfluff fix` is sent `--format sarif` and crashes. Fix: #9784 (one merged **MegaLinter**
  run, `SARIF_REPORTER_MERGE_RUNS: false` keeps one run per linter; no SARIF arguments for `sqlfluff fix`)
- **Lab 2.7**: with `APPLY_FIXES`, `zizmor --fix --format=sarif` prints `No fixes available to apply.` inside
  its SARIF: MegaLinter found no SARIF, so zizmor findings never reached code scanning. Fix: #9786
- **Lab 2.10**: native GO_GOLANGCI_LINT accepted the machine's Go 1.16; golangci-lint 2.15 needs Go 1.26.
  Fixed in #9785 (merged): an older host Go is replaced by a managed one
- **2**: megalinter-setup section 1b said a request that only says "install MegaLinter" means CI only, so
  the agent skipped the "where MegaLinter runs" question. Fixed on #9756 (10f8604445)
- **8 (OPEN, product decision)**: the workflow template skips its fix-commit steps when MegaLinter fails,
  so fixes never reach a red pull request
- **11 (OPEN)**: the native JAVASCRIPT_ES install has no `@typescript-eslint/*` packages, TYPESCRIPT_ES
  has them. In Docker both share one node folder, so one `eslint.config.js` covering both languages fails
  only natively. Lab 2.8 troubleshooting covers it
- **Lab 2.8, 2.10 (OPEN)**: native ty can not import the project's libraries (`yaml`, `requests`), and
  `PRE_COMMANDS` are skipped in native mode unless the repository is trusted. Learners keep it in CI only
- **10, 12, 13, 23 (OPEN, Windows)**: native formatters rewrite line endings (files modified with an
  empty `git diff --ignore-cr-at-eol`, about 15 files per full run), hadolint and shellcheck report on CRLF
  files. Every agent restored the files by hand
- **14 (OPEN)**: hadolint counts one error per file, so a threshold can not stop new findings in a
  Dockerfile. Lab 1.4 fixes hadolint instead
- **15 (OPEN)**: with a working token, zizmor flags `unpinned-uses` and `ref-confusion` on the generated
  workflow; the pinned action's `action.yml` still uses `megalinter:beta`. Lab 1.4 troubleshooting
- **32 (OPEN)**: the native grype vulnerability database was 38 weeks old: the local run misses
  vulnerabilities, the agent used the CI findings. Lab 2.5 note
- **Lab 2.8**: cspell blocks the hooks pull request on `filesonly`, an option of the generated hooks
- **Lab 2.8**: the agent wrote `megalinter.io/latest/install-native/` in the hooks config, a 404 until v11
- **1**: the plugin version does not change on a manual skill change, so `claude plugin update` keeps the
  cached skills (by design: the auto-update workflow bumps it)

### Course

- **18 (FIXED, #11)**: the Lab 1.4 check required the markdownlint seeds fixed although markdownlint does
  not block
- **26 (OPEN)**: the Level 2 checker counts 22 native linters for 23 listed (probably BASH_EXEC)
- **28, 30 (FIXED, #12 text)**: the agent swapped `random.choice` for `secrets.choice` and invented a use
  for an unused variable (the checker caught both); it copied MegaLinter's 330-line `.pylintrc`, flagged by
  cspell. Lab 2.4 "If it goes wrong"
- **Lab 2.8 (FIXED, #12)**: with the original prompt the agent added the commit hook only, and never asked
  when the hooks run: the prompt now says "on commit and on push". The lab said the push hook lints the
  whole repository: it lints the files of the push plus the whole-repository linters
- **Course tooling (FIXED, #12)**: `stamp-source-rev.mjs` wrote `source_rev: 3524079180e4`, a number in
  YAML: the translation looked stale forever. The hash is now quoted
- **4, 9, 16, 19, 20, 22, 29**: observations of the agent's behavior (seed fixed by prettier before it is
  reported, `HEALTHCHECK NONE`, a watcher misreport, a real bug of the practice Dockerfile, skill questions
  asked in prose, DevSkim XML-parse noise), recorded for the next course revision

### Driver and pictures

- **6, Lab 2.8 (FIXED, #9756)**: driver fixes; `open --line` found no dot-file typed as `path:line`
  (6cafae1064: open, then Go to Line)
- **25 (FIXED, #9756)**: the learner clone moved out of the home folder
- **35 (FIXED, #9756)**: Socket Security checks hidden from every picture (`remove` / `setText` capture
  steps), OCR finds none

## Left to do

- Merge MegaLinter #9786 (zizmor SARIF) and #9756 (skills, e2e scenario, this report)
- Reword the Lab 2.7 zizmor troubleshooting once #9786 is released
- Clean up: the fork, `C:\megalinter-e2e`
