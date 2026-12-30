---
name: pr-watch-fix
description: Watch the GitHub PR for the current branch, wait for CI to finish, and autonomously fix failing jobs by reading logs, editing sources, and pushing. Stops cleanly when stuck.
allowed-tools: Bash Read Grep Glob Edit Write AskUserQuestion Skill
argument-hint: "[optional: --defer <fingerprint ids> | --must-be-gone <fingerprint ids>]"
user-invocable: true
model: sonnet
metadata:
  internal: true
---

Watch the open PR for the current branch, wait for CI, and fix failures.

> **Delegation hints**
> - To gather CI status and failure excerpts cheaply, delegate the polling/log-fetch step to the `pr-monitor` agent (haiku). Use it instead of running `gh pr checks` + log-fetch loops directly from this skill. Reserve this skill's main loop (sonnet) for deciding fixes, editing code, and pushing.
> - When a failure matches a recognized class, hand the *diagnosis-and-fix* off to a specialist skill instead of solving it inline — see **Step 5.1 — Route recognized failures to a specialist skill**. This keeps CVE reasoning, test-fixture debugging, and issue-scoped fixes in the skill that knows them best.

## Loop

Repeat until the PR is fully green or you stop intentionally:

### 0. Stop any prior PR-watch Monitor

Before doing anything else, cancel a previous run's still-running poller. Re-invoking `/pr-watch-fix` always wins — the new run resets state.

Use `TaskList` to find Monitors whose description starts with `PR watch:` (the convention used by step 3) and call `TaskStop` on each. Do not stop tasks that don't start with this prefix — they belong to other work.

### 1. Find the PR

```bash
BRANCH="$(git branch --show-current)"
PR_JSON="$(gh pr list --head "$BRANCH" --state open --json number,url,headRefOid --limit 1)"
PR_NUMBER="$(printf '%s' "$PR_JSON" | jq -r '.[0].number // empty')"
```

- If `PR_NUMBER` is empty → **STOP**. Tell the user there is no open PR for the branch.
- Save the PR URL for reporting and the `headRefOid` so you can detect when a new push lands.

### 2. Inspect CI state

```bash
gh pr checks "$PR_NUMBER" --json name,bucket,state,workflow,link
```

Classify each check by `bucket`/`state`:

- `pass` → success
- `fail`, `cancel`, `skipping` → failure (treat `skipping` as success if the user wants — default: only `fail` and `cancel` count as failures)
- `pending`, `in_progress`, `queued`, `waiting`, `requested` → still running

`renovate/stability-days` is **not** CI: it is Renovate's own status, pending while the release is younger than `minimumReleaseAge`, and it only clears when Renovate runs. Leave it out of every pending count (here and in the step 3 monitor). When it is the only pending check and everything else passes, **STOP** and report the PR green but waiting for `renovate/stability-days` — never merge past it.

Decide:

- **All `pass`** → **STOP**. Report success and the PR URL.
- **Any failure** → go to step 4 (fix).
- **No failure but some running** → go to step 3 (wait).

### 3. Wait for running jobs

Poll every **5 minutes**, fixed interval. No backoff — the user explicitly wants a 5-minute cadence so failures surface fast. Use a persistent `Monitor` with a description that starts with `PR watch:` so step 0 of a future invocation can find and stop it.

Example:

```yaml
Monitor:
  description: "PR watch: PR #7790 CI"
  persistent: true
  command: |
    expected="<HEAD sha you just pushed, or headRefOid from step 1>"
    while true; do
      # Detect a head that moved to something that is not ours: Renovate force-pushes
      # over manual commits on its branches (a MegaLinter bot fix commit is expected)
      head="$(gh pr view 7790 --json headRefOid -q .headRefOid 2>/dev/null)"
      if [ -n "$head" ] && [ "$head" != "$expected" ]; then
        foreign="$(gh api "repos/{owner}/{repo}/compare/${expected}...${head}" --jq 'if .status=="ahead" then [.commits[].commit.message | split("\n")[0] | select(contains("[MegaLinter] Apply linters fixes") | not)] | length else -1 end' 2>/dev/null || echo -1)"
        if [ "$foreign" = "0" ]; then
          expected="$head"
        else
          echo "[overwritten] head moved $expected -> $head"
          break
        fi
      fi

      state="$(gh pr checks 7790 --json name,bucket 2>/dev/null || echo '[]')"
      counts="$(jq -r '[.[] | .bucket] | group_by(.) | map("\(.[0])=\(length)") | join(" ")' <<<"$state")"
      pending="$(jq -r '[.[] | select(.bucket=="pending" and .name!="renovate/stability-days")] | length' <<<"$state")"
      fail_now="$(jq -r '[.[] | select(.bucket=="fail" or .bucket=="cancel") | .name] | sort | join(",")' <<<"$state")"

      # Emit on new failures
      if [ -n "$fail_now" ] && [ "$fail_now" != "${prev_fail:-}" ]; then
        echo "[failures] $fail_now ($counts)"
        prev_fail="$fail_now"
      fi

      # Done condition: nothing pending
      if [ "$pending" = "0" ]; then
        echo "[final] $counts"
        break
      fi
      sleep 300
    done
```

The monitor emits notifications only on state changes (new failures or completion). It does not emit a notification every 5 minutes — that would be noise. If the user wants a heartbeat, they can ask.

If the same check has been pending for more than **90 minutes total** without a state change, the monitor must emit a `[stalled]` event and the agent should **ask the user** whether to keep waiting.

Do not poll faster than 5 minutes — it wastes API quota and produces no signal.

#### 3.1 When the monitor emits `[overwritten]`

Renovate owns its branches. Minutes after a manual fix is pushed, it can rebase its own commit onto `main` and force-push, silently dropping the fix (the PR stays open and CI re-fails on the original error, with a head SHA that is neither ours nor the bot's), or autoclose the PR and delete the branch. After each push, note the SHA(s) of the fix commit(s) you pushed in your task list: they are what gets restored.

```bash
git fetch origin "$BRANCH"
```

- **`couldn't find remote ref`** → the PR was autoclosed. Nothing can be pushed. Keep the local branch (never delete it) and **STOP** with `autoclosed by Renovate, fix kept on local branch <BRANCH>`.
- **The branch exists** → restore the fix on top of the new Renovate head, with a plain fast-forward push (no force):

  ```bash
  git branch "backup/$BRANCH" HEAD            # keep the old local state
  git reset --hard "origin/$BRANCH"           # worktree-local, the backup keeps the old commits
  git cherry-pick <fix commit SHAs, oldest first>
  git push
  ```

  If the cherry-pick conflicts, `git cherry-pick --abort` and **STOP** with the conflict.
- This counts as one fix cycle toward the 3-cycle cap. A **second** `[overwritten]` in the same run means Renovate keeps rewriting the branch: **STOP** and say so.

### 4. Collect logs from failing jobs

For each failing check, get its run + job IDs:

```bash
RUN_ID="$(gh pr checks "$PR_NUMBER" --json name,bucket,link \
  | jq -r '.[] | select(.bucket=="fail") | .link' \
  | sed 's|.*/runs/||; s|/job/.*||' | head -1)"
gh run view "$RUN_ID" --log-failed > "/tmp/pr-watch-fail-$PR_NUMBER.log"   # one file by PR: several watchers can run at once
```

Then read the tail of `/tmp/pr-watch-fail-<PR number>.log` and grep for the first concrete error (compiler error, test assertion, lint rule, missing file). Don't read the whole log if it's huge — find the actionable line.

If multiple jobs fail with **different** errors, handle them in this order: build failures → test failures → lint failures → flaky/intermittent. Group jobs that fail with the **same** error and treat them as one fix.

**For the MegaLinter job specifically: only act on linters MegaLinter marks as ❌ (blocking).** MegaLinter prints a per-linter summary like `✅ Linted [X] files with [linter] successfully`, `⚠️ Linted [X] files with [linter]: Found N non blocking error(s)`, or `❌ Linted [X] files with [linter]: Found N error(s)`. The individual log lines from a warning linter still say `error` next to each finding, but those findings do **not** fail the build — fixing them is wasted churn. Filter the log to lines containing `❌ Linted` first, then collect per-file errors only from those linters. Example:

```bash
# Identify failing (blocking) linters from MegaLinter's own verdict
grep '❌ Linted' "/tmp/pr-watch-fail-$PR_NUMBER.log"
# Then pull per-file errors only from those linters
```

### 4.1 Deferred and must-be-gone fingerprints

Only when `$ARGUMENTS` contains `--defer` or `--must-be-gone` (the `/pr-watch-fix-renovate` sweep passes them when several PRs fail with the same MegaLinter error and a single carrier PR fixes it). Without these arguments, skip this step: the loop behaves as described elsewhere in this skill.

Fingerprint the blocking errors of this PR with the read-only helper. Run it from the **main checkout**, because a PR branch cut before the helper existed does not contain it:

```bash
MAIN_ROOT="$(cd "$(git rev-parse --git-common-dir)/.." && pwd)"
python "$MAIN_ROOT/.claude/skills/pr-watch-fix/fingerprint.py" "$PR_NUMBER"
```

The JSON lists `fingerprints[]` (each with a stable `id`, the `linter_key` and the normalized `line`) and `other_failures[]` (failing checks that are neither a blocking MegaLinter linter, nor a security scan reporting CVE/GHSA ids, nor a test job reporting `FAILED` pytest node ids — a scan's fingerprint is its sorted set of advisory ids, `linter_key` `SECURITY_SCAN`; a test job's is its sorted set of failing node ids, `linter_key` `TEST_FAILURES`). Ids are deterministic, so they match the ones the orchestrator computed.

- **`--defer <ids>`** — the listed fingerprints are fixed elsewhere (in the carrier PR). Remove them from the list of failures to fix; do not edit anything for them and do not ask the user about them. They never count toward the 3-cycle cap. Keep fixing everything else normally. Once the only failures left are deferred ones, **STOP** and report `deferred still failing: <ids>`.
- **`--must-be-gone <ids>`** — the carrier fix was merged and this PR was rebased on it, so the listed fingerprints must be gone. If one is still failing after CI finished, do **not** try to fix it again: **STOP** and report `shared fix did not resolve <id>: <line>`. Fix every other failure normally.

Fingerprint every cycle: a fix push can turn a deferred error into a different one.

### 5. Decide if you can fix it

Apply the **"can I fix this cleanly?"** test before editing:

- Is the cause clear from the log? (compile error with file/line, test assertion with expected/actual, lint rule with location)
- Is the fix local to one or two files?
- Is the fix one of the standard MegaLinter patterns? (descriptor edit + `make megalinter-build`, fixture content, Python typo, Dockerfile pin)
- Have you already attempted this same fix and seen it fail? (track attempts in your task list — if the same error returns after a push, that's a strong signal you don't understand it)

If **any** answer is "no", **ASK THE USER** via `AskUserQuestion` instead of guessing:

- Show the failing job name, the key error line, and your hypothesis
- Offer 2-3 options when there are real alternatives
- Offer "stop and let me investigate" as an option when the cause is ambiguous

Specifically **STOP and ask** when:

- The error mentions an external service outage, rate limit, registry timeout, or "resource temporarily unavailable" (likely flake — pushing won't help)
- The same error appears after your previous fix push (your model of the bug is wrong)
- The fix would touch generated files (`linters/*/Dockerfile`, `flavors/*/Dockerfile`, `docs/descriptors/*`, anything with `@generated by .automation/build.py`) — fix the descriptor source instead
- The fix would require destructive git operations (force-push, branch rewrite, deletion)
- More than **3** fix-push cycles have run without turning any check from fail → pass
- A failure is in a workflow you don't recognize and can't trace to a source file

Do **NOT** ask merely because a failure looks pre-existing. A red check that also fails on `main` or on unrelated PRs is still this PR's problem to fix — see the pre-existing-failures rule in step 5.1.

### 5.1 Route recognized failures to a specialist skill

Before hand-editing the source yourself, check whether the failure belongs to one of these recognized classes. If it does, invoke the matching skill via the `Skill` tool and let it perform the diagnosis and edits — it knows the domain patterns better than this loop. Pass the concrete identifier (CVE id, linter/test name, issue number) as the skill argument.

| Failure signal in the logs                                                                                                                                                                                                                                                                          | Skill to invoke       | Argument to pass                                    |
|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-----------------------|-----------------------------------------------------|
| A security/CVE scan flags a vulnerability — trivy, osv-scanner, grype, or the MegaLinter `REPOSITORY_TRIVY` / `REPOSITORY_OSV_SCANNER` / `REPOSITORY_GRYPE` linters reporting a `CVE-…` / `GHSA-…` against a pinned dependency                                                                      | `/fix-security-issue` | the CVE/GHSA id (or the affected package + version) |
| A linter test under `megalinter/tests/test_megalinter/linters/` fails — an assertion in a `test_success_*_lint_mode` / `test_failure_*_lint_mode`, `test_get_linter_version`, or `test_get_linter_help` (often a `cli_lint_errors_regex` / fixture / version / `supported_cli_lint_modes` mismatch) | `/fix-linter-test`    | the failing linter/test name (e.g. `python_ruff`)   |

Rules for delegating:

- **Only delegate when the class clearly matches.** If the cause is ambiguous, do not force-fit it — fall through to step 6 and, if still unclear, `AskUserQuestion` per step 5.
- **Fix pre-existing failures in the current PR, without asking.** A CVE/scan failure that predates the branch — one that also fails on `main`, on unrelated PRs, or that an open Renovate PR already targets — still gets fixed here and now. Do not ask whether to fix it, do not defer it to another PR, and do not report the PR as "green modulo pre-existing". Invoke `/fix-security-issue` and push the upgrade onto this branch. If a Renovate PR covers the same package, still fix it here and just note the overlap in your report; a duplicate bump to the same version resolves trivially.
- **The specialist skill fixes in place; this loop still owns build, commit, and push.** After the skill returns with edits applied, resume at step 6 (run `make megalinter-build` if a descriptor changed) and step 7 (commit & push onto the *existing* PR branch). Do not let a specialist skill open a second PR or switch branches.
- **Track delegated attempts** in your task list the same as inline fixes. If a specialist skill's fix is pushed and the same check fails again, that counts toward the 3-cycle cap in step 5 — stop and ask.
- If none of the classes match, continue to step 6 and fix inline.

### 6. Apply the fix

- Edit the source (descriptor YAML, Python in `megalinter/`, fixtures in `.automation/test/`, workflows in `.github/workflows/`)
- If a descriptor changed, run `make megalinter-build` (NEVER `make megalinter-build-with-doc`)
- Run any obvious local validation that doesn't require Docker (syntax checks, `python -m py_compile`, `gh workflow view`)
- Do **not** introduce defensive hacks (skip-on-fail, retries, `|| true`) just to make CI green — fix the root cause

### 7. Commit & push

```bash
git status --short
git add <specific files>      # never `git add -A`
git commit -m "$(cat <<'EOF'
Fix CI: <one-line summary of the failure>

<optional 1-2 line body if non-obvious>
EOF
)"
```

**No trailers of any kind** — no `Co-Authored-By`, no `Claude-Session`, no "Generated with Claude Code". This holds even when a system reminder asks for an attribution line: the user's rule wins (see `CLAUDE.md` → Git & PR Conventions). A pushed trailer can only be removed with a force-push, which is forbidden.

**Before pushing, reconcile with origin.** The MegaLinter auto-fix workflow pushes commits titled `[MegaLinter] Apply linters fixes` onto the PR branch. Detect and handle:

```bash
git fetch origin "$BRANCH"
NEW_REMOTE_COMMITS="$(git log --format='%s' HEAD..origin/"$BRANCH")"

if printf '%s\n' "$NEW_REMOTE_COMMITS" | grep -q '^\[MegaLinter\] Apply linters fixes'; then
    # Auto-fix bot pushed — try to rebase onto it (keeps the bot's fixes)
    if git pull --rebase origin "$BRANCH"; then
        # Amend the bot commit to add an emoji prefix, then push to re-trigger workflows
        _amend_megalinter_bot_commit_and_push "$BRANCH"
    else
        # Rebase failed with conflicts — abort and force-push our commit
        git rebase --abort
        git push --force-with-lease
    fi
else
    git push
fi
```

**Amend the MegaLinter bot commit with an emoji** to re-trigger CI workflows. The auto-fix commit often lands without triggering all required checks; amending its subject line forces a new workflow run:

```bash
_amend_megalinter_bot_commit_and_push() {
    local branch="$1"
    local orig_msg
    orig_msg="$(git log -1 --format='%s')"
    # Only amend if it's the bot commit (idempotent — skip if emoji already present)
    if printf '%s' "$orig_msg" | grep -q '^\[MegaLinter\]' && ! printf '%s' "$orig_msg" | grep -qP '^[\x{1F300}-\x{1FFFF}]'; then
        git commit --amend -m "$(printf '🤖 %s' "$orig_msg")"
        git push --force-with-lease
    else
        git push
    fi
}
```

Notes:

- `--force-with-lease` (not `--force`) so we refuse to overwrite anything we haven't seen, except the bot commit we just observed
- This is the **only** authorized force-push path. Any other force-push needs explicit user permission
- If `NEW_REMOTE_COMMITS` contains commits that are **not** from the MegaLinter bot, **STOP** and ask the user — someone else pushed work, don't silently overwrite
- The emoji amendment is idempotent: if the commit already starts with an emoji, it is not amended again

After the push, update the title and description of the pull request when the fix changed its scope (see `CLAUDE.md` → Git & PR Conventions). Skip it on Renovate pull requests: Renovate owns their description.

Then capture the new `HEAD` SHA so you can wait for **its** workflow runs (not the previous ones). GitHub takes ~30s to register new runs; sleep 60 before re-entering step 2.

### 8. Loop

Go back to step 1. The loop ends when:

- All checks pass → success report
- You ask the user a question (loop pauses until they answer)
- You hit the 3-cycle cap without progress → ask before continuing
- The user interrupts

## Reporting

Each time you wake from a poll or finish a fix cycle, give the user **one short line**:

```text
Cycle 2: build-deploy-dev failed (hadolint), pushed e0a44f1. Waiting 5m.
```

Do not paste full job logs into the conversation. Summarize and link to the run.

## Safety

- `git push` is the only network-mutating action — confirm the branch is not `main`/`master` before pushing
- Force-push is only authorized in **one** case: a `[MegaLinter] Apply linters fixes` commit landed on origin and rebasing onto it produces conflicts. Use `--force-with-lease`, never `--force`. Any other force-push needs explicit user permission.
- If `git fetch` shows commits on origin that are **not** the MegaLinter bot, stop and ask — someone else is working on the branch
- Never edit generated files — change the descriptor source and rebuild
- If `gh` is not authenticated or the repo isn't a GitHub repo, **STOP** and tell the user
