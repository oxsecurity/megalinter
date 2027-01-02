---
name: megalinter-fix
description: Fix the errors reported by MegaLinter. Use after megalinter-check found errors, or when the user pastes MegaLinter/CI lint errors and wants them fixed. Applies safe fixes automatically (auto-fix linters first, then guided manual fixes using per-linter fix guides), asks the user when fixing is ambiguous, and handles false positives with the narrowest exception, with user confirmation. While MegaLinter is being set up (setup phase only, never afterwards) it can also make MegaLinter pass without fixing everything today, with per-linter error thresholds (accepted debt that can not grow, never for security linters), which it then helps pay back. Never pushes to the default branch.
argument-hint: "[linter keys or pasted MegaLinter error list]"
allowed-tools: Bash, Read, Grep, Glob, Edit, Write, Agent, Skill, AskUserQuestion, WebSearch, WebFetch
user-invocable: true
license: MegaLinter by OX Security, Copyright 2026 - https://megalinter.io/
---

# MegaLinter fix

Fix the MegaLinter errors you were given (output contract of `megalinter-check`: linter keys, error counts, files, sample error lines).

## Bypassing errors is a setup decision

Disabling a linter, making a linter non-blocking (`DISABLE_ERRORS_LINTERS`, `<KEY>_DISABLE_ERRORS`, `DISABLE_ERRORS`) and adding or raising a threshold (`<KEY>_DISABLE_ERRORS_IF_LESS_THAN`) are offered **only in a setup phase**. After it, errors are fixed, not bypassed: it would be too easy to silence a linter the day it reports something.

You are in a **setup phase** when either holds:

- `megalinter-setup` installed or upgraded MegaLinter in this conversation (it hands over to you)
- MegaLinter is not on the default branch yet: `.mega-linter.yml` is missing from it, because it only exists on the current branch or its setup pull request. Check with `git ls-tree --name-only "$(git symbolic-ref --short refs/remotes/origin/HEAD)" -- .mega-linter.yml` (it prints nothing when the file is absent from the default branch)

Once the setup pull request is merged, the baseline is frozen. Outside a setup phase, **never offer, and never write**, those keys or a linter disable, even when the user asks: say that the baseline is decided at setup, that new errors are fixed, and that a real false positive gets the narrowest exception (section 5). Do not suggest ways around it. Two things stay possible at any time: false-positive exceptions (section 5) and lowering a threshold (section 4, "Pay it back").

## 1. Prepare

- If the current branch is the default branch (`main`/`master`), create a branch first: `git checkout -b megalinter/fix-<topic>`.
- Group the errors by linter key. Handle **blocking** linters (❌) first; mention non-blocking ones (⚠️) to the user but don't fix them unless asked.

## 2. Load the fix guides — lazily

For **each failing linter only**, read its fix guide from this skill's directory: `linters/<linter_key_lower>.md` (e.g. `linters/python_ruff.md`). The index is in `linters/README.md`.

Each guide contains a generated block (auto-fix support, config/ignore files, rule documentation URLs, tuning variables, known non-lint failure patterns) and researched fix instructions. Never load guides for linters without errors.

**The guides describe the latest MegaLinter.** When the repository uses an older one (`MEGALINTER_VERSION`, else the version of the CI file), the linter can be older too:

- Follow the "With MegaLinter v10" section of the guide when there is one
- Before v11, MegaLinter finds only the **first** configuration file name of the guide: for the other names ("else ..."), set `<KEY>_CONFIG_FILE`
- Read the documentation page of that version: replace `beta` or `latest` in its URL by the version number (`https://megalinter.io/10.2.0/descriptors/...`)
- When an option or a rule of the guide is refused, check the documentation of the version of the linter written in the MegaLinter log

## 3. Fix

In this order:

1. **Auto-fixable linters** (guide says auto-fix supported): if a container engine is available, run `npx mega-linter-runner --linter <KEY> --fix [failing files...]` (add `--container-engine podman` when using podman; use `npx mega-linter-runner@beta` when `.mega-linter.yml` pins `MEGALINTER_VERSION: beta` — see the version rule in `megalinter-check`). Otherwise apply the underlying tool's documented fix behavior manually. If no engine is installed/running, ask the user first, then follow `container-engine.md` in the `megalinter-check` skill directory.
2. **Manual fixes**: fix remaining errors file by file following the guide's instructions. Consult the rule documentation URLs when unsure what a rule means.
3. **Errors not covered by the guide** (unknown rule, missing/outdated guide): browse the web — fetch the rule's official documentation (start from the URLs in the guide's generated block) or search for the exact error message — before deciding on a fix. Never guess a fix or a suppression syntax.
4. **Ambiguous cases** (fix would change behavior, several valid approaches, false positive suspected): ask the user, presenting the options — fix this way, or an exception for the false positive with its justification (section 5). In a setup phase only, "accept as debt" is another option (section 4).

## 4. Accept the remaining errors as debt (setup phase only, always with user confirmation)

During the setup of MegaLinter, a user does not have to fix everything to get a green run: real errors that are not urgent can be accepted as **technical debt that can not grow**, and paid back later. **Only in a setup phase** (see above), propose it when the user asks for it ("accept the current errors", "make it green without fixing everything today", "baseline"), at the end of a first setup whose run is still red (`megalinter-setup` sends you here), or when errors remain after the 3 fix iterations. Never apply it silently.

**Ask first** (a structured question when your platform has one), with the linters still in error, their counts and the proposed values **in the question itself**, as the text written before it can be hidden. When they are too many for it, end your turn with the list and a plain question. Ask even when the user already asked to accept the errors: they confirm the proposal per linter.

- **Fix now**: continue with section 3. Recommended when few errors are left, or when the linter fixes them itself
- **Accept as debt**: a threshold per linter, `<KEY>_DISABLE_ERRORS_IF_LESS_THAN` (below). Recommended on a first install of an existing codebase, once the security findings are fixed
- **Report without blocking**: `DISABLE_ERRORS_LINTERS` for linter X, only for the cases listed below

The user can mix them per linter. Never propose `DISABLE_LINTERS` or `DISABLE` to reach green: they hide the findings, and nobody pays that debt back.

**How the threshold works.** With `<KEY>_DISABLE_ERRORS_IF_LESS_THAN: N`, the linter still runs and reports every finding, but its errors fail the run only when there are **N or more** (the run passes while the count is strictly lower than N). So set it to **the current count plus one**: today's errors pass, one more fails. `1` is the same as no threshold. The report marks such a linter ☑️ instead of ❌, and the summary table shows N in its `Max errors` column (the console prints `(max N allowed)`: N itself already fails).

- **The count** is the `Errors` column of the summary table, or `total_number_errors` in `mega-linter-report.json` (not `number_errors`, which counts the files in error). Take it from a run that lints every file with the CI configuration, ideally the CI run itself (watch mode of `megalinter-check`): a run limited to the changed files (`VALIDATE_ALL_CODEBASE: false`) or to some linters counts less, and a run with `SARIF_REPORTER` set differently may count differently (from the SARIF results instead of the log). Native runs only cover `NATIVE_LINTERS`: take the count of the other linters from CI.
- **Before counting**, run the auto-fixes (section 3, step 1): the debt only holds what can not be fixed automatically. Then look at what is left: a security rule of a general linter (ruff `S` rules, an eslint security plugin...) is fixed, not accepted.

**Security linters are never accepted as debt.** Do not offer a threshold or `DISABLE_ERRORS_LINTERS` for:

| Risk                           | Linters                                                                                             |
|:-------------------------------|:----------------------------------------------------------------------------------------------------|
| Secrets                        | `REPOSITORY_BETTERLEAKS`, `REPOSITORY_SECRETLINT`, `REPOSITORY_TRUFFLEHOG`, `REPOSITORY_KINGFISHER` |
| Vulnerable dependencies        | `REPOSITORY_TRIVY`, `REPOSITORY_GRYPE`, `REPOSITORY_OSV_SCANNER`                                    |
| Insecure infrastructure (IaC)  | `REPOSITORY_CHECKOV`, `KUBERNETES_KUBESCAPE` (and the misconfigurations of trivy)                   |
| Insecure code and CI workflows | `PYTHON_BANDIT`, `REPOSITORY_SEMGREP`, `REPOSITORY_DEVSKIM`, `ACTION_ZIZMOR`                        |

Tell the user why when they are in error: a secret is leaked as soon as it is pushed (remove it and revoke it), a known vulnerability can be exploited today (upgrade the package), and a threshold would also let the next one pass unnoticed. A false positive gets the narrowest exception, per finding and with its reason (section 5: `.trivyignore` entry, `checkov:skip=<ID>:<reason>`, `# nosec <ID>` with a comment...). If the user still asks to accept the errors of a security linter, explain the risk, get an explicit confirmation naming that linter, and write the reason in the comment.

**`DISABLE_ERRORS_LINTERS`** (the linter runs and reports, but never fails the run, whatever the number of errors) only for a linter:

- whose count changes without any change of the code: `SPELL_LYCHEE` (a website can go down any day)
- whose count is not meaningful: it reports one error whatever the number of findings (the `Errors` column shows 1 while its log lists many, which is common before MegaLinter v11), so a threshold would not stop the debt from growing

Check the log before calling a count not meaningful: an `Errors` of 1 is often one real finding (jscpd counts its clones, `Found 1 clones`). And never accept debt by raising a limit of the linter's own configuration (the `threshold` percentage of `.jscpd.json`, a complexity maximum...): the debt could grow up to that limit unseen, while the MegaLinter threshold stops it at today's count.

When the user explicitly asks for `DISABLE_ERRORS_LINTERS` instead (for example on a legacy codebase whose pull requests lint only their changed files), follow their choice after saying that it never blocks, whatever the number of errors. Never set both for the same linter: the threshold wins, and the linter blocks again above it.

**Write** the keys in `.mega-linter.yml`, grouped, with a comment saying why (every accepted debt carries its reason), and append to an existing `DISABLE_ERRORS_LINTERS` list instead of adding a second one:

```yaml
# Accepted lint debt: today's errors pass, one more fails. Lower each threshold as errors are fixed, remove it at 0
PYTHON_RUFF_DISABLE_ERRORS_IF_LESS_THAN: 3 # 2 errors today
TYPESCRIPT_ES_DISABLE_ERRORS_IF_LESS_THAN: 5 # 4 errors today
# lychee checks external websites: its count changes without any code change, it reports without blocking
DISABLE_ERRORS_LINTERS:
  - SPELL_LYCHEE
```

**Explain each key you add in one line**, with its real numbers:

- `PYTHON_RUFF_DISABLE_ERRORS_IF_LESS_THAN: 3`: ruff still reports its 2 errors, but they do not fail the run; a 3rd error does
- `DISABLE_ERRORS_LINTERS: [SPELL_LYCHEE]`: lychee runs and reports its broken links, but never fails the run

Then say, in two lines: the debt stays visible in every report (☑️), and a threshold counts only the files a run lints, so a pull request linting its changed files only can add an error that the next full run of the default branch reports.

**Pay it back** (at any time, not only in a setup phase). Thresholds only go down: never raise one, nor add one, to let new code pass — new findings are fixed or justified. When the user asks to pay the debt back, fix the errors of the linters that carry a threshold (section 3), then set each threshold to the new count plus one, or remove it when the count is 0, and take a linter out of `DISABLE_ERRORS_LINTERS` once it has no errors left. `megalinter-check` reports the thresholds that can be lowered.

## 5. Exceptions for false positives (always with user confirmation)

When fixing is not relevant (a false positive, a rule that conflicts with the project style):

- Narrowest first: inline-disable comment on the line → rule exclusion in the linter's config file → `<KEY>_FILTER_REGEX_EXCLUDE` for generated or vendored files that are not the project's own (a plain alternation of paths with `/`, e.g. `(web/dist/|web/vendor/)`, on every OS; files too, except with a linter in project mode, see below). Every exception carries its reason. Real errors that are only postponed are not false positives: in a setup phase accept them as debt (section 4), afterwards fix them.
- **Linters in `project` mode** (by default as their guide says, or with `<KEY>_CLI_LINT_MODE: project` in `.mega-linter.yml`) find the files by themselves. `<KEY>_FILTER_REGEX_EXCLUDE` can only exclude whole folders, written with a final `/`, and nothing at all when the guide says that it is ignored. **Never use it for a file**: exclude the file in the linter's own configuration. From v11, a `[Filters]` line in the log of the linter tells when the variable is ignored; older versions say nothing.
- **Setup phase only**: when the linter does not apply to the project at all, `<KEY>_DISABLE_ERRORS: true` (non-blocking) then `DISABLE_LINTERS` (last resort). Never outside a setup phase.
- The guide gives the exact syntax for each level. **Never** disable anything without explicit user confirmation.
- If a project-mode linter reports unexpected results tied to its exclusions or config resolution, check its console log for `[Excluded directories]` lines: MegaLinter automatically forwards excluded directories through extra CLI arguments or generated ignore/config files. Disabling that forwarding for the linter (`<LINTER_KEY>_FORWARD_EXCLUDED_DIRECTORIES: false`) restores the tool's native behavior — useful when the repository's own ignore/config files are already complete.

## 6. Verify and finish

1. Re-check with the `megalinter-check` skill (targeted re-check mode: only the fixed linters/files). Iterate at most 3 times in total.
2. Show the user a summary: fixed / excepted as false positives (with justification) / accepted as debt (with each threshold, setup phase only) / remaining.
3. Commit on the working branch with a clear message. **Ask before pushing**; never push to the default branch.
4. If the push triggers a CI run and the repository auto-applies fixes (`APPLY_FIXES_MODE: commit`), MegaLinter may push a `[MegaLinter] Apply linters fixes` commit on top of yours: watch the run with `megalinter-check`, which handles that commit (see its "MegaLinter auto-fix commits" section) — always pull before making further edits.

## Optimization: sub-agents (Claude Code and compatible agents)

If sub-agents are available and `megalinter-fixer` is installed (see `megalinter-setup`), fan out **one `megalinter-fixer` per failing linter in parallel**, giving each: the linter key, its error list, and the content of its fix guide. Each fixer returns its fixed count, modified files, and an `unresolved` list (possibly containing `proposed_disable` suppressions — fixers never apply disables themselves). Consolidate, ask the user about every unresolved item and proposed disable, apply the confirmed ones yourself, then run the targeted re-check (via `megalinter-runner` agents when available).

When MegaLinter is installed as an agent plugin the definitions are namespaced (`megalinter:megalinter-watcher`, `megalinter:megalinter-runner`, `megalinter:megalinter-fixer`); installed as skills they keep their bare names. Use whichever form your platform lists.

Without sub-agents, fix linters sequentially inline.
