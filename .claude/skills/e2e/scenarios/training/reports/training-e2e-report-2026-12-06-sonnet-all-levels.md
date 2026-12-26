# Training e2e report, 2026-12-06 to 2026-12-07, Levels 1 to 3 with Claude Sonnet

Course: oxsecurity/megalinter-training `main`, walked on branch `e2e/sonnet-walk` (course pull request
listed below). Learner agent: **Claude Sonnet** in the Claude Code extension of VS Code, driven by
`scripts/vscode/drive.mjs`, Windows 11 + Git Bash. Skills: the MegaLinter plugin of branch
`feat/training` (#9756, `vscode.ps1 -PluginRef feat/training`), so that the skill fixes found on the way
were walked at once. CI image `oxsecurity/megalinter@beta`, then the learner's custom flavor from Lab 3.6.
Fork: a fresh `nvuillam/megalinter-training`, learner clone in `C:\megalinter-e2e\projects\`. Level 3
repositories: `megalinter-training-config`, `megalinter-training-cli`, `megalinter-custom-flavor-patchwork`,
`megalinter-training-legacy`, all public and marked "megalinter-training e2e throwaway repository".

Prompts: the short prompts of the labs, verbatim; skill questions answered as the labs say. When Sonnet
went wrong, the learner answered as a learner would, the finding was logged, and the lab or the skill was
fixed where the defect lives.

Goal: every course picture retaken with Sonnet, with numbered pills cited `(n)` in English, French and
Spanish, and no Socket Security anywhere (cropped, or painted over when it sat between two useful parts).

Results page, with every picture of the course: <https://claude.ai/artifact/Mr1ZzTggfKb3S12QFaht8j> (private
until shared).

## Result

| Lab         | Status                                                                              |
|-------------|-------------------------------------------------------------------------------------|
| 1.1 to 1.5  | PASS, pictures retaken, Lab 1.3, 1.4 and 1.5 prompts fixed                          |
| 2.1 to 2.10 | PASS, pictures retaken, `check --level 2` passes (the claim link was not submitted) |
| 3.1 to 3.6  | PASS, pictures added (Level 3 had none), three course check fixes                   |
| 3.7         | NOT COVERED: needs a Grafana Cloud account (user decision). Read at F1 only         |
| 3.8         | NOT COVERED: needs a Google AI Studio key (user decision). Read at F1 only          |
| 3.9 to 3.12 | PASS, pictures added; the 3.9 check hung on a real workflow and was fixed           |
| 3.13        | PASS after course #16: eight pull requests, every legacy linter fixed or justified  |

## Findings

Numbers are the `S` numbers of the walk, in the order they were met.

### MegaLinter

- **S46, Lab 3.5**: a pre-command with `venv:` is run as `cd /venvs/<venv> && source bin/activate && ...`,
  which overrides `cwd: workspace`: `pip install -r api/requirements.txt` fails. Fix: **#9787**. The lab
  teaches the workaround (`/venvs/mypy/bin/pip`) until it ships
- **S48, Lab 3.6**: `mega-linter-runner --custom-flavor-setup --custom-flavor-linters ...` still prompts for
  the label and the linters, and the agent piped keystrokes into the prompts. Fix: **#9788** (`--no-prompt`)
- **S54, Lab 3.11**: `npx skills add oxsecurity/megalinter/skills` installs 3 skills of 4: the description
  of `megalinter-fix` (from #9776) holds `today: per-linter`, invalid YAML, so the skills CLI drops it.
  Claude Code is lenient and loads it, which hid the problem. Fix: **#9789**, with a front matter check in
  `validate_agent_plugins.py`
- **S33 (OPEN, product)**: `APPLY_FIXES` needed two fix commits on one file: the formatters ran in an order
  where a later one re-dirtied the file
- **S34 (OPEN, product question)**: the fix-commit step of the workflow template runs only on success, so a
  red run commits none of the fixes its formatters made
- **S36 (OPEN, product idea)**: code scanning lists checkov results skipped with a reason as open warnings,
  although the SARIF keeps their suppressions. Leave suppressed results out of the uploaded SARIF?
- **S45 (OPEN, product idea)**: a plugin with `lint_all_files: true` and `cli_lint_mode: list_of_files`
  lints 0 files: files come from `file_extensions`. MegaLinter could warn on this combination
- **S6 (known, Windows)**: native formatters change line endings only on some files

### Agent skills (fixed on #9756, `feat/training`)

- **S2**: a request that only says "install MegaLinter" skipped the "where MegaLinter runs" question
- **S17, S18**: Sonnet raised `.jscpd.json` `threshold` instead of the MegaLinter error threshold, and
  claimed jscpd always reports one error. megalinter-fix: read the log, never raise `.jscpd.json`
- **S20, S29**: devskim's `[ERR]` XML line read as its only error. devskim guide: the findings are in SARIF
- **S21, S23, S24**: Sonnet answered "which linters should run on my machine" and made a one-line
  `.mega-linter.yml` change without loading megalinter-setup. Descriptions widened; Lab 2.3's prompt names
  the skill, as description changes alone did not make Sonnet load it
- **S25**: the megalinter skill ran natively only while the branch's last CI run had failed. The last
  failed CI run is now read first
- **S26, S27, S28**: pylint pre-command without `venv: pylint`; `secrets.choice` replacing a non-security
  `random.choice`; an unused Terraform variable wired into a tag; a native auto-fix discarded with the CRLF
  churn. Guides fixed (pylint E0401, bandit B311, tflint unused declarations, megalinter-check)
- **S31, S32**: "green" reported while a `[MegaLinter] Apply linters fixes` commit had left the head without
  checks. megalinter-check compares the run's commit with the branch head; the watcher tells to pull and
  push an empty commit
- **S37**: "Is there a smaller MegaLinter image" answered from memory. megalinter-check now covers flavor
  and speed questions from the log's advice
- **S38, S50 (OPEN)**: in Level 3, megalinter-setup did not ask "where MegaLinter runs" nor "pull request
  or local run" when the prompt said enough; the labs now say the skill "may ask, or decide from your prompt"
- **S43, S51 (OPEN, observation)**: Sonnet pushed to a branch it believed protected (3.4) and onto the branch
  of an already merged pull request (3.9). The labs list both in "If it goes wrong"
- **S49 (OPEN)**: Sonnet ended its turn "waiting for the watcher" and no wake came; the learner had to nudge

### Course (fixed in the course pull requests)

- **S42**: Lab 3.3 check failed when the learner kept the later value of a duplicate key. Course **#13**
- **Lab 3.5**: the check required a global `PRE_COMMANDS`; a linter's own `PYTHON_MYPY_PRE_COMMANDS` is
  better. Course **#14**
- **S52**: the Lab 3.9 check never finished on the installer's 231-line workflow: its regular expression
  backtracked for minutes. Labs 2.9 and 3.9 now read `VALIDATE_ALL_CODEBASE` line by line. Course **#15**
- **S3, S11, S19**: Level 1 prompts: "do not fix anything yet" made Sonnet disable the fixes; fixes and the
  first pull request now end with "check with MegaLinter on my machine"
- **S40, S44, S47**: Level 3 prompts made explicit for a fresh session: the ruleset's request fields only,
  the plugin named, Patchwork is the open repository
- **S53**: a repaired pull request with no change left can be merged, though Sonnet said it can not
- **S56**: the Lab 3.13 check counted `SPELL_LYCHEE`, kept by the shared configuration of Lab 3.1, as legacy
  debt. Course **#16** applies the Lab 2.10 rule (only lychee may stay)
- **S55 (OPEN)**: since Lab 3.6, "upgrade MegaLinter on Patchwork" finds nothing to change (the flavor
  carries the version); the agent explains the flavor rebuild. The 3.12 check also passes on any earlier
  merged pull request naming MegaLinter (here Lab 3.11's), so it proves little
- **Lab 3.6**: the flavor job ran in 2m33s against 3m34s with the full image on the same commit

### Driver and scripts

- **S13, S22**: the learner's shell found the maintainer's global runner, and the plugin sync ran before
  `CLAUDE_CONFIG_DIR` was set. Fixed in `vscode.ps1`
- **S5**: the session title stays "Untitled" until the second turn: pictures retaken after it appears

## MegaLinter pull requests

| PR    | What                                                                | State          |
|-------|---------------------------------------------------------------------|----------------|
| #9756 | Training, skills and the skill fixes of this walk (`feat/training`) | Open, to merge |
| #9787 | Pre-command with `venv` and `cwd: workspace` runs in the workspace  | Open, to merge |
| #9788 | `--custom-flavor-setup --no-prompt`                                 | Open, to merge |
| #9789 | `megalinter-fix` description valid YAML, front matters validated    | Open, to merge |

## Course pull requests

| PR  | What                                                                                        | State  |
|-----|---------------------------------------------------------------------------------------------|--------|
| #13 | Lab 3.3 check: a duplicate key fixed by keeping the later value                             | Merged |
| #14 | Lab 3.5 check: a linter's own pre and post commands                                         | Merged |
| #15 | Labs 2.9 and 3.9 checks: `VALIDATE_ALL_CODEBASE` read line by line                          | Merged |
| #16 | Lab 3.13 check: the shared `SPELL_LYCHEE` exception is not legacy debt                      | Merged |
| #17 | Every picture retaken, Level 3 pictured, prompts and "If it goes wrong" entries of the walk | Merged |

## Not covered

- Labs 3.7 (Grafana Cloud) and 3.8 (Google AI Studio): no account or key, by decision. Their text was read
  for consistency only
- The Level 1, 2 and 3 claim links were not submitted
- macOS and Linux learners: the walk ran on Windows only

## Cleanup left to the user

The fork `nvuillam/megalinter-training`, the Level 3 repositories and their ghcr package
(`megalinter-custom-flavor-patchwork`), the learner folder `C:\megalinter-e2e`, and the worktrees
`C:/git/megalinter-venv-cwd`, `C:/git/megalinter-flavor-noprompt` and `C:/git/megalinter-skill-yaml`.
