---
name: prepare-release
description: Content of a MegaLinter release, called by /release - bump the references to the major version, then turn the Unreleased section of CHANGELOG.md into the release entry (prune empty sections, collapse linter versions, backfill PR numbers, rewrite for end users).
allowed-tools: Bash Read Grep Glob Edit Write AskUserQuestion
argument-hint: "[vX.Y.Z]"
user-invocable: true
model: opus
metadata:
  internal: true
---

Prepare the content of a MegaLinter release: references to the version, and `CHANGELOG.md`. It is step 2 of the `/release` skill, which guides the whole release: beta images, tests, build, publication, checks. When `/prepare-release` is called alone, say it, and go on with `/release` once the changelog is ready.

## Step 1 — Resolve the version

Parse `$ARGUMENTS`. Validate against `^v[0-9]+\.[0-9]+\.[0-9]+$`. If absent or invalid:

```
AskUserQuestion: "What semver version should this release have? (format: vX.Y.Z)"
```

Call the resolved value `RELEASE_VERSION` (e.g. `v9.6.0`).

## Step 1b — Major release only: bump the default major version

Skip this step unless `RELEASE_VERSION` is a **new major** (`vN.0.0` with `N` greater than the major of the latest existing tag). For a major release, the moving major tag (`vN`) and every "current version" reference must be bumped from the previous major (`vP`) to `vN` **before** the release build, in a pull request of its own, merged last (see step 2 of `/release`). Example: [#10178](https://github.com/oxsecurity/megalinter/pull/10178) for v11.

The authoritative checklist is the **`MAJOR-RELEASE-IMPACTED` markers** left in the sources:

```bash
grep -rn "MAJOR-RELEASE-IMPACTED" . --include='*.py' --include='*.js' --include='*.yml' --include='*.md'
```

Fix every marked spot, then sweep for leftovers: many files, above all in `docs/`, have no marker. Replace `11` with the previous major, and read each line, as some must stay (history, other tools, behavior of older versions):

```bash
git grep -nE "\bv11\b" -- . ':!CHANGELOG.md' ':!docs/descriptors' ':!docs/json-schemas' ':!linters' ':!flavors' ':!.automation/generated' ':!*linter-helps*' ':!*lock*'
```

Known spots (as of v11):

- **Core defaults**: `megalinter/constants.py` (`DEFAULT_RELEASE`), `mega-linter-runner/lib/config.js` (`DEFAULT_RELEASE`).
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

Ask whether it is correct. When the maintainer wants to change it, wait for their edits, then read it again.

Leave the change **uncommitted**: the release build commits it with the version files. Then go on with `/release`.
