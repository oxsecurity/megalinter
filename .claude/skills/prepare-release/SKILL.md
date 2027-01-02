---
name: prepare-release
description: Prepare a MegaLinter release — update CHANGELOG (prune empty sections, collapse linter versions, backfill PR numbers), run the release build, push commit and tag, and guide GitHub release creation.
allowed-tools: Bash Read Grep Glob Edit Write AskUserQuestion
argument-hint: "[vX.Y.Z]"
user-invocable: true
model: opus
metadata:
  internal: true
---

Prepare a MegaLinter release.

## Step 1 — Resolve the version

Parse `$ARGUMENTS`. Validate against `^v[0-9]+\.[0-9]+\.[0-9]+$`. If absent or invalid:

```
AskUserQuestion: "What semver version should this release have? (format: vX.Y.Z)"
```

Call the resolved value `RELEASE_VERSION` (e.g. `v9.6.0`).

## Step 1b — Major release only: bump the default major version

Skip this step unless `RELEASE_VERSION` is a **new major** (`vN.0.0` with `N` greater than the major of the latest existing tag). For a major release, the moving major tag (`vN`) and every "current version" reference must be bumped from the previous major (`vP`) to `vN` **before** the release build. This was done for v9 in PRs #6144/#6197 and for v10 in the v10.0.0 release commit.

The authoritative checklist is the **`MAJOR-RELEASE-IMPACTED` markers** left in the sources:

```bash
grep -rn "MAJOR-RELEASE-IMPACTED" . --include='*.py' --include='*.js' --include='*.yml' --include='*.md'
```

Fix every marked spot, then sweep for leftovers: many files, above all in `docs/`, have no marker. Replace `10` with the previous major, and read each line, as some must stay (history, other tools, behavior of older versions):

```bash
git grep -nE "\bv10\b" -- . ':!CHANGELOG.md' ':!docs/descriptors' ':!docs/json-schemas' ':!linters' ':!flavors' ':!.automation/generated' ':!*linter-helps*' ':!*lock*'
```

Known spots (as of v11):

- **Core defaults**: `megalinter/constants.py` (`DEFAULT_RELEASE`), `mega-linter-runner/lib/config.js` (`DEFAULT_RELEASE`).
- **v11.0.0 only**: this step is done by [#10178](https://github.com/oxsecurity/megalinter/pull/10178), to merge just before the release build. Merge it only when the release follows within hours: its banner invites the users of older versions to upgrade as soon as it is on `main`. Then only check that nothing was missed.
- **Runner upgrade rules**: add a new "VP to VN migration rules" block at the end of `getUpgradeItems()` in `mega-linter-runner/lib/upgrade.js`, mirroring the previous major's 8 rules (flavors `@vP`/`@vP.x`, docker flavors `:vP`/`:vP.x`, main action `@vP`/`@vP.x`, main image `:vP`/`:vP.x`). The bare `oxsecurity/...` regexes also match `ghcr.io/`-prefixed references and keep the prefix. Verify with `npx mocha test/megalinter-upgrade.test.js` (each rule has `test`/`testRes` self-checks).
- **Release workflows**: `deploy-RELEASE.yml`, `deploy-RELEASE-flavors.yml`, `deploy-RELEASE-linters.yml` (moving `:vP` image tags, `type=raw,value=vP`, including the commented Docker-Hub mirror blocks), `mirror-docker-image.yml` (the `contains(...,'vP')` guard). Do **not** touch `actions/github-script@... # v9`-style pin comments — that's the github-script action's own version.
- **Docs**: the pages of `docs/` are the source of truth (`docs/install-*.md`, `docs/quick-start.md`, `docs/reporters/AzureCommentReporter.md`...): edit all their `@vP` / `:vP` / `tag: vP` current-version references directly. Keep **historical** version mentions as-is (e.g. the Docker-Hub registry-freeze note's "since v9.5.0" / "frozen at v9.4.0"), but reword sentences that would become nonsensical with the new tag. `README.md` is a short introduction: check it too.
- **Other standalone files**: `SECURITY.md` (supported versions), `TEMPLATES/mega-linter.yml` and the workflow of `docs/install-github.md` (never by hand: bump `DEFAULT_RELEASE` in `mega-linter-runner/lib/config.js`, then `npm run update-samples` in `mega-linter-runner`), `.automation/test/yaml_schema/good/action_good_*.yml` fixtures, the example tags of `skills/megalinter-setup/upgrade.md` and `skills/megalinter-setup/agents/megalinter-runner.md` (then `python .automation/agent_plugin_manifests.py`), the `linter_text` examples of the descriptors (`repository.megalinter-descriptor.yml`), `mega-linter-runner/lib/options.js` help-text examples.
- **Home page banner**: the version is drawn in `docs/assets/images/megalinter-banner.png`. Once `DEFAULT_RELEASE` is bumped in `megalinter/constants.py`, run `python .automation/home-banner/render_banner.py`, and look at the image
- **Config schema**: `megalinter/descriptors/schemas/megalinter-configuration.jsonschema.json` — the `MEGALINTER_VERSION` property's `description` example and `examples` array. Then regenerate the runner copy: `python .automation/generate_runner_vars.py` (also re-run automatically by the build).
- **Runner tests**: tests must reference `DEFAULT_RELEASE` imported from `../lib/config.js`, never a hardcoded major (fix any that regressed). Run `cd mega-linter-runner && npx mocha "test/**/*.test.js"` — the Docker-based `(Module) run on own code base` test may fail locally on Windows (MSYS mount mangling), rely on CI for it.

**Auto-handled by the release build — never edit manually**: root `action.yml` and `flavors/*/action.yml` (stamped with the exact `RELEASE_TAG` by `build.py` when `--release` is used), `mega-linter-runner/lib/megalinter-vars.json`.

When touching a new file that carries the moving major version, add a `MAJOR-RELEASE-IMPACTED` comment marker next to it so the next major release finds it.

Finally, add a CHANGELOG entry for the switch itself (mirroring past majors), e.g. under `mega-linter-runner`: `--upgrade` now migrates vP references to vN, and `--install` defaults to vN.

## Step 2 — Rewrite CHANGELOG.md

The mechanical transformation is done by the bundled helper script
`.claude/skills/prepare-release/prepare_changelog.py` (stdlib only, no venv needed). It:

- converts the `## [Unreleased]` block into a dated `## [RELEASE_VERSION] - YYYY-MM-DD` entry;
- prunes empty sections from the release entry;
- collapses the linter-version bumps to **one line per linter**, alphabetically sorted, using the **chronological first-seen `from` → last-seen `to`** range with no date (this is intentional: it stays correct across renumberings, e.g. cfn-lint `3.14 → 1.52.0`, where a naive semver-min/max would print a backwards range);
- strips `<!-- linter-versions-end -->` from the release entry;
- prepends a fresh empty `## [Unreleased]` block that holds the **sole** marker and keeps the repo's `(N)` placeholder on the linter-versions header.

PR-number backfill is the one **judgment** part, so the script splits it into `analyze` (lists the lines that need a PR) and `apply` (consumes your decisions).

### 2a — List the lines that need a PR number

```bash
python .claude/skills/prepare-release/prepare_changelog.py analyze
```

This prints a JSON array of candidates `{id, section, text}` — every content line (`- …`) in a non-version section that does **not** already carry a MegaLinter reference. A line counts as already-referenced only if it has `(#N)`, a bare `#N` after a space/paren, or an `oxsecurity/megalinter` URL. A line that merely links an external repo/issue (e.g. the linter's own GitHub page) is **not** considered referenced and will appear as a candidate.

### 2b — Decide the PR(s) for each candidate

Build the commit map for the release window:

```bash
PREV_TAG="$(git tag --sort=-creatordate | grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' | head -1)"
git log "$PREV_TAG"..HEAD --oneline --no-merges
```

For each candidate, extract distinctive keywords (linter name, descriptor ID, quoted identifier) and find the PR:

- `grep -i "KEYWORD"` against the commit map (squash-merge subjects end in `(#NNNN)`);
- for terms not in commit subjects, `gh pr list --state merged --search "KEYWORD in:title" --json number,title --limit 5`.

Write the **confident** matches to a JSON file, keyed by candidate `id`, value = PR number(s) (comma-separated for multiple):

```json
{ "0": "8216", "1": "8216", "5": "7907", "12": "8133,8134" }
```

Leave a candidate **out** of the JSON when no PR is found, the match is ambiguous, or the matching commit has no PR number. Unmatched lines are simply left as-is — do **not** report them or ask the user about them.

### 2c — Apply the transformation

```bash
python .claude/skills/prepare-release/prepare_changelog.py apply \
  --version RELEASE_VERSION --date "$(date +%F)" --prs /path/to/prs.json
```

This rewrites `CHANGELOG.md` in place. (For a dry run, add `--out /some/tmp/path` to write elsewhere and leave `CHANGELOG.md` untouched.)

### 2d — Editorial pass for end users

**The release entry must be easy to read by people who use MegaLinter, and mostly about what changes for them.** The entries were written one by one by each pull request: this pass turns them into release notes. Reread the whole release entry against `.claude/rules/changelog.md`, in this order:

1. **Compare with the last release, not with the beta.** Remove the fixes of features that are new in this release, and the instructions for beta users. Check each doubtful fix against the last tag (`git grep <text> <PREV_TAG>`): a bug that was in the last release stays
2. **Merge the entries on the same subject** into one, with all their pull request numbers, and move the details to the documentation page it links
3. **Rewrite what leads with implementation details**, so that it leads with the user benefit or the required action
4. **Put what needs an action under `Breaking changes`**: agents upgrading a repository read only this section and `Removed linters`. Start it with what concerns the most users
5. **Keep `Dev` and `CI` last, grouped by theme** (architecture, security, contributing, builds...). Users read there how MegaLinter works and how its security is enforced: keep these entries, in plain words. Remove only the internals that say nothing about it
6. **Group `Agent Skills` by skill**, and on a major version, make the highlights invite to **upgrade with a coding agent** and the MegaLinter skills, before the `--upgrade` command
7. **MegaLinter server**: one short line at most
8. **Check readability**: key words in **bold**, long entries split into a short lead line and sub-bullets, an empty line before and after each table

Compare the number of words with the previous releases (without the linter versions). The rewrites will appear in the Step 3 diff review: tell the user what was removed, and why.

## Step 3 — Confirm the CHANGELOG

Show the diff:

```bash
git diff CHANGELOG.md
```

Ask:

> **AskUserQuestion**: "Is the updated CHANGELOG correct? Proceed to create the release?"
>
> Options: **Yes, proceed** / **No, let me edit it first**

If **No**: stop. The user edits `CHANGELOG.md` manually, then re-invokes `/prepare-release RELEASE_VERSION`.

## Step 4 — Confirm deploy-BETA-linters was run

Ask:

> **AskUserQuestion**: "Did you manually run the **deploy-BETA-linters** GitHub Actions workflow and confirm it completed successfully? The release workflow reuses the BETA linter images — the release will be incomplete if those images have not been built."
>
> Options: **Yes, it completed successfully** / **No / not sure**

If **No / not sure**: stop. Guide the user:

1. Trigger: `gh workflow run deploy-BETA-linters.yml` (or GitHub UI → Actions → **Deploy BETA linters** → Run workflow).
2. Wait for it to finish green.
3. Re-invoke `/prepare-release RELEASE_VERSION`.

## Step 4a — Check the last end to end run

The last line of `.claude/skills/e2e/history/runs.jsonl` and its report in `.claude/skills/e2e/reports/` tell when `beta` was last tested, and its result. A run can cover only some scenarios: compare its `scenarios` with the **Levels** table of `.claude/skills/e2e/SKILL.md`. When the run is older than the last user-facing changes of `CHANGELOG.md`, does not cover the `standard` level, or has a `FAIL` without a merged fix, tell the user and propose to stop here to call `/e2e` first. Only the user can call it: never run it from here.

## Step 4b — Check the native locks

Every release deploy (Docker images, flavors, linters, mega-linter-runner, PyPI) needs the `check-native-locks.yml` job, which checks the **tagged commit**. A stale lock found after tagging can only be fixed with a new tag, so check before tagging:

```bash
python .automation/native_lock.py --check
```

- Exit 0: continue.
- Any `native lock missing or stale` line: **stop**. Tell the user to merge the open "[automation] Auto-update linters version, help, documentation and native locks" pull request (or run the **Native locks** workflow manually from main), then re-invoke `/prepare-release RELEASE_VERSION`.
- Any `native lock altered` line: **stop**. The content of a lock is not the one of its descriptor: show the user the last commits of this file (`git log -p -- <lock>`) before running the **Native locks** workflow, which generates it again.

## Step 4c — Check the training

The MegaLinter training teaches one released version (`course.megalinterVersion` in the `megalinter-training` repository). Before tagging, make sure the labs still match what ships:

```bash
python .automation/training_impact.py --base <previous release tag>
```

- No lab named: continue.
- Labs named: load `training-impact`, classify each, and open the course Pull Request with `training-update` before the release is published. The course Pull Request bumps `course.megalinterVersion` to the new release and states which labs it re-verified.
- On a **major or minor** release, ask the user to run the `e2e` skill (scenario `training`) on Level 1 at least, and put the report link in the release notes work. Never block a patch release on it.

## Step 5 — Run the release build (manual, in a separate terminal)

**Do not run this build yourself.** It regenerates all documentation and Dockerfiles and can take several minutes — run it in a dedicated terminal so its output stays visible and interruptible.

Tell the user to open another command line at the repo root and run:

```bash
make megalinter-release RELEASE_VERSION=RELEASE_VERSION
```

The Makefile activates the venv automatically. Before running it:

- **Update the tools**: `uv pip install --requirement .config/python/dev/requirements.txt`. An old zensical builds the documentation without its pages
- **Set `GITHUB_TOKEN`** (Git Bash: `export GITHUB_TOKEN="$(gh auth token)"`): without it, GitHub allows 60 requests an hour, and the license pages of the new linters are not created
- **Behind HTTPS inspection** (company proxy, antivirus), set `REQUESTS_CA_BUNDLE` to a file with the public certificates and the one of the proxy. Without it, the build only prints warnings, and skips the licenses and the download counters

It takes a few minutes (each build ends its log with the duration of its steps), and runs:

- `build.sh --doc --version RELEASE_VERSION` — regenerates docs/Dockerfiles stamped with the release version.
- `build.sh --release RELEASE_VERSION` — stages all changed files, creates commit `"Release MegaLinter RELEASE_VERSION"`, and creates a git tag `RELEASE_VERSION`.

Do not run `make megalinter-build-with-doc` separately.

Then ask:

> **AskUserQuestion**: "Has `make megalinter-release RELEASE_VERSION=RELEASE_VERSION` finished successfully in your other terminal?"
>
> Options: **Yes, it completed** / **No, it failed**

If **No, it failed**: ask the user to paste the error output, then help diagnose and stop until it succeeds. Once it succeeds, continue to Step 6.

## Step 6 — Confirm before pushing

Show what will be pushed:

```bash
git log -1 --oneline
git tag --sort=-creatordate | head -1
```

Ask:

> **AskUserQuestion**: "Release commit and tag are ready. Push to origin now?"
>
> Options: **Yes, push** / **No, I'll push manually**

If **Yes**:

```bash
BRANCH="$(git branch --show-current)"
git push origin "$BRANCH"
git push origin RELEASE_VERSION
```

> **Main-push exception**: pushing to `main` is the one authorized exception to the global "never push to main" rule in CLAUDE.md. MegaLinter releases are always cut from `main`, and the release commit must land there. This skill explicitly owns this exception.

## Step 7 — Guide GitHub release creation

Walk the user through the GitHub UI. Match the structure of the previous releases (look at `gh release view <PREV_TAG> --repo oxsecurity/megalinter --json body` if unsure):

1. Open: `https://github.com/oxsecurity/megalinter/releases/new?tag=RELEASE_VERSION`
2. Set the release **title** to `RELEASE_VERSION`.
3. Tick **"Set as the latest release"**.
4. Click **"Generate release notes"**. GitHub fills the body with `## What's Changed` (an auto list of every merged PR), `## New Contributors`, and a `**Full Changelog**` compare link. **Keep all of this** — then make the manual edits below.

### Manual edits after "Generate release notes"

**a. Curated summary at the top.** Directly under the `## What's Changed` heading (above the auto-generated PR bullet list), paste the **release entry** the skill just wrote to `CHANGELOG.md` (the `## [RELEASE_VERSION] - DATE` block — its section bullets and the collapsed linter-versions list), dropping the `## [RELEASE_VERSION]` header line itself. This puts the human-readable highlights above the raw PR dump.

**b. Announcement call-to-action line.** If an announcement issue exists for this release, add it as the first line under `## What's Changed`, matching previous releases:

```markdown
[**Take 2 mn to read MegaLinter RELEASE_VERSION announcements**](https://github.com/oxsecurity/megalinter/issues/<ANNOUNCEMENT_ISSUE>)
```

**c. OX Security banner + GitHub-star call to action.** Just **above** the `**Full Changelog**:` line at the very bottom, add the OX Security banner (present on every release) followed by a star CTA:

```markdown
[![MegaLinter is provided by OX Security](https://raw.githubusercontent.com/oxsecurity/megalinter/main/docs/assets/images/ox-banner-light.png)](https://www.ox.security/?ref=megalinter)

⭐ If MegaLinter is useful to you, please [give it a star on GitHub](https://github.com/oxsecurity/megalinter/stargazers) — it helps the project a lot!
```

**d. (Optional) Social share.** Some past releases add a `[**Share the news on LinkedIn :)**](<post-url>)` line near the bottom. Add one only if the user has a post URL to link.

5. Review the rendered preview, then click **"Publish release"**. Saving a draft first is fine: the deploy workflows start when the release is published. Between the release commit and this click, **merge nothing to `main` and approve no newer beta build**: the npm and PyPI packages are built from `main`, and the Docker images from `:beta`, as they are when the release is published.

## Step 8 — Remind about pending workflows

Tell the user:

- Publishing the GitHub release triggers the **deploy-RELEASE**, **deploy-RELEASE-linters**, and **deploy-RELEASE-flavors** workflows. Pushing the commit and the tag does not.
- Go to **GitHub → Actions** and approve any runs awaiting manual approval: one approval for each of these three workflows, in their `Approve the deployment` job.
- Monitor those three workflows until they all complete green before announcing the release publicly.
- Publishing the GitHub release also dispatches **Deploy mega-linter-runner** (npm) and **Deploy MegaLinter to PyPI** (`channel: stable`, the `megalinter` package of native mode). Each publish job waits for an approval in the `release-runner` environment, then only ends once the version is downloadable from the registry (with its provenance attestation): a red job there means the package is not available, not a flaky check.
- The release build pins the native pre-commit hooks (`.pre-commit-hooks.yaml`, `megalinter-native-*`) to `mega-linter-runner@RELEASE_VERSION` and `--release RELEASE_VERSION` (without the `v`): check the release commit contains that change. Users with `rev: RELEASE_VERSION` then run that exact version.
- Once both packages are published, smoke-test native mode in a throwaway repository: `npx mega-linter-runner@<version> --install-linters --release <version>` with one or two linters in `NATIVE_LINTERS`, then `--native`.
- **v11.0.0 only**: check that `https://megalinter.io/latest/install-native/` is online: the banner shown to the users of older versions gives this address.
