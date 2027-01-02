---
name: release
description: Guide a maintainer through a whole MegaLinter release, from "can we release?" to the checks of what users download - go / no-go, changelog, beta images, tests, release build, GitHub release, approvals, smoke test, patch release if needed.
disable-model-invocation: true
allowed-tools: Bash Read Grep Glob Edit Write AskUserQuestion Agent Skill
argument-hint: "[vX.Y.Z | status]"
user-invocable: true
model: opus
metadata:
  internal: true
---

Guide the maintainer through a MegaLinter release, one step at a time. It takes about half a day, mostly waiting for builds.

`CHECK` is `python .claude/skills/release/scripts/release.py`, run from the root of the repository. It only reads: nothing is pushed, approved, cancelled or published by it.

## Rules

- **The maintainer decides, you prepare and check.** Only they merge, run the release build, publish the GitHub release and approve deployments. Never do it for them, even when `gh` could
- **Ask before** pushing the commit and the tag, and before cancelling a run of GitHub Actions
- **After each step**, say in a few lines what is done, what they do next with the links, and how long it takes. Give one action at a time when the order matters
- **Until the GitHub release is published, everything can stop.** After it, a version is never replaced: a problem gets a new patch version
- **Never release with a doubt.** A failure that you can not explain is a "no go", whatever the date
- **Long waits**: follow the runs in the background, and say when something needs the maintainer
- Everything written for users follows `.claude/rules/changelog.md`

## Start, or resume

A release often spans several conversations. Always begin with:

```bash
CHECK status
```

It says which step comes next. With `status` as argument, report it and stop. Propose to keep the list of the steps in a page that the maintainer can open anywhere (artifact), and update it at each step.

| Step                                                           | Who        | Measured on v11.0.0 and v11.0.1          |
|----------------------------------------------------------------|------------|------------------------------------------|
| [1. Go / no-go](#1-go--no-go)                                  | Both       |                                          |
| [2. Prepare the content](#2-prepare-the-content)               | You        |                                          |
| [3. Build the final beta](#3-build-the-final-beta)             | Maintainer | 30 to 50 min, linter images 1 h          |
| [4. Test the final beta](#4-test-the-final-beta)               | Maintainer | `/e2e quick`: about 15 min               |
| [5. Release build](#5-release-build)                           | Maintainer | 13 min                                   |
| [6. Check, then push](#6-check-then-push)                      | You        | A few minutes                            |
| [7. Publish the GitHub release](#7-publish-the-github-release) | Maintainer | A few minutes                            |
| [8. Approve the deployments](#8-approve-the-deployments)       | Maintainer | 10 min, linter images 25 min             |
| [9. Check what users get](#9-check-what-users-get)             | You        | 1 min, then a smoke test of about 10 min |
| [10. After the release](#10-after-the-release)                 | Both       |                                          |

## 1. Go / no-go

1. **Version**: propose it from the **Unreleased** section of `CHANGELOG.md`. Breaking changes: major. New features: minor. Fixes only: patch
2. **Open pull requests and issues**: list what must be in, what can wait, and what must not be merged. A version of Python or Node without packages for every dependency waits
3. **State of `main`**: last runs of the tests, native mode included. Explain each red job
4. **End to end tests**: last line of `.claude/skills/e2e/history/runs.jsonl`. Before a major or a minor release, a `standard` run at least, after the last change that users see: compare its `scenarios` with the **Levels** table of `.claude/skills/e2e/SKILL.md`. A `FAIL` without a merged fix is a "no go". Only the maintainer can call `/e2e`
5. **Training**: `python .automation/training_impact.py --base <last tag>`. When labs are named, follow `training-impact`. On a major or a minor version, ask for `/e2e training` on Level 1 at least. Never block a patch for it
6. **Security**: every fix waiting for the release is merged. A problem that can be exploited in a published version is never described in a public place before the release
7. **Accesses of the maintainer**: approver of the environments `beta`, `release`, `release-runner` and `release-tag`, and npm account with 2FA, allowed to approve the staged versions of `mega-linter-runner`

Give a clear answer: go, or what is missing.

## 2. Prepare the content

Follow `/prepare-release vX.Y.Z` (`.claude/skills/prepare-release/SKILL.md`): references to the major version, then changelog.

- **Major version**: the references go in a pull request of their own, **the last one merged before the release**. Its banner invites the users of older versions to upgrade as soon as it is on `main`: merge it only when the release follows within hours
- **Changelog**: it stays a local change of `CHANGELOG.md`, on an up to date `main`. The release build commits it. Write it once everything is merged

**Release notes**, for step 7. List the pull requests, choose the main ones by theme, and write them in a JSON file (`{"Native mode": [9499, 10080]}`). Both files go **outside of the repository**: the release build would commit them.

```bash
CHECK notes vX.Y.Z
CHECK notes vX.Y.Z --picks <folder>/picks.json --out <folder>/release-notes.md
```

The file holds the whole changelog entry without the list of linter versions, **every pull request of the other contributors**, the chosen ones of the maintainers (`--maintainers a,b`), the new contributors and the links. The `@name` of the contributors makes GitHub show their pictures. Never use the **Generate release notes** button: v11.0.0 had 802 pull requests, over the limit of GitHub.

- **Patch version**: `{}` for `--picks` when two or three pull requests tell everything. Add a first sentence saying what is fixed and for whom, and a link to the notes of the last major or minor version, as most readers discover it there
- When an issue announces the release, add its link as the first line under `## What's Changed`
- Show the text to the maintainer before step 5

## 3. Build the final beta

**The Docker images of a release are copies of the `beta` images**: what is not in them is not in the release. npm and PyPI packages are built from `main`.

1. Everything for the release is merged. From now on, **nothing else is merged into `main`** until the end of step 8, automatic pull requests included
2. Each merge starts its own builds. Give the links of the **last** ones only, to approve: main image, flavors
3. **One PyPI publication runs at a time**: an old beta waiting for its approval blocks the next ones, the release included. Ask to cancel it
4. **Standalone linter images**: started by hand (`gh workflow run deploy-BETA-linters.yml`), then approved. Needed when a linter or the core changed since their last build. A small fix of native mode or of the runner can do without: say what these images would miss, and let the maintainer choose
5. PyPI and npm betas: approve them too, to test the runner, and as a rehearsal of step 8

GitHub runs 20 jobs at a time for the organization. When the queue is long, `CHECK runs` (or `gh run list`) shows what else runs: Dependabot updates, checks of other pull requests, linter updates. Cancel them **with the maintainer's agreement**, and write down the pull requests whose checks must run again after the release.

Then:

```bash
CHECK beta             # or: beta --linters
```

`LOOK` lists the commits that are not in the images. They are fine only when each one changes nothing in an image (documentation, skills, tests).

## 4. Test the final beta

Ask the maintainer to type `/e2e quick`, on these images. Not before: a test of older images proves nothing.

When a fix needs it, go back to step 3, then redo the changelog: save its text outside of the repository, run `git restore CHANGELOG.md`, pull `main`, run step 2 again and put your texts back. A problem that is rare, old or without consequence can wait for a patch version: say it, and let the maintainer choose.

## 5. Release build

Check first:

- `CHECK beta` has no `FAIL`, and you judged each `LOOK`: `main` is up to date, and the only local change is `CHANGELOG.md`. **The build commits every modified file**: nothing else may be there
- `python .automation/native_lock.py --check` exits with 0. A release checks the locks of its **tagged** commit: a stale lock found later needs a new version. Exit code 3: merge the automatic update, or run the **Native locks** workflow, then step 3 again. Exit code 1: the content of a lock is wrong, look at its last commits before anything else
- `git tag --list vX.Y.Z` is empty
- The tools are up to date: `uv pip install --requirement .config/python/dev/requirements.txt`. An old zensical builds the documentation without its pages

Then the maintainer runs this in **their own terminal** (Git Bash on Windows). Never run it yourself:

```bash
export GITHUB_TOKEN="$(gh auth token)"
make megalinter-release RELEASE_VERSION=vX.Y.Z
```

- Without `GITHUB_TOKEN`, GitHub allows 60 requests an hour, and the license pages of new linters are missing
- Behind HTTPS inspection (company proxy, antivirus), add `export REQUESTS_CA_BUNDLE=<file>` with the public certificates and the one of the proxy. Without it, the build only prints warnings
- **Touch nothing in the repository until it ends**, you included
- It creates a local commit and a local tag. It publishes nothing

Ask them to answer "done", or to paste the last lines. After a failure, look for a commit or a tag already created before starting again.

For a first release, or after a change of the build, rehearse in a separate clone whose `origin` can not be pushed.

## 6. Check, then push

```bash
CHECK commit vX.Y.Z
```

It checks the parent commit, the tag, the version in each file, and that no personal folder or token is in the commit. Look also at the list of files: documentation, versions and changelog, nothing else. Run the unit tests that need no linter.

Show the result, and ask: "Push the release commit and the tag?". After a yes:

```bash
git push origin main
git push origin vX.Y.Z
```

> This push to `main` is the only exception of `CLAUDE.md`, and only after this yes.

Pushing publishes nothing and starts no beta build, but it makes the tag public.

## 7. Publish the GitHub release

Put the notes in the clipboard of the maintainer, and say where the file is. Then they:

1. Open `https://github.com/oxsecurity/megalinter/releases/new?tag=vX.Y.Z&title=vX.Y.Z`, and check the tag and the title
2. Paste the notes, without **Generate release notes**
3. Tick **Set as the latest release**, and leave pre-release unticked
4. Look at the preview, then click **Publish release**. A draft starts nothing

**This is the step that can not be undone.**

## 8. Approve the deployments

`CHECK runs vX.Y.Z` lists the deployments, with the links to approve. In this order:

| Order | Deployment                                               | Note                                                                                       |
|:-----:|----------------------------------------------------------|--------------------------------------------------------------------------------------------|
|   1   | Docker: **main image**, **flavors**, **release linters** | Right away, in any order. The first one also deploys the documentation                     |
|   2   | **PyPI**                                                 | Look at the wheel first (artifact `megalinter-wheel`): its version, and the last fixes     |
|   3   | **npm**, once PyPI is green                              | The runner installs the package of PyPI. See below                                         |
|   4   | **Keep GitHub tag versions up-to-date**                  | Once the images are online: it moves `vN` and `latest`, used by the workflows of the users |

**npm needs two approvals**: the one of GitHub, then "Staged Packages" on npmjs.com with 2FA, **within 30 minutes**. After that the job fails, and must run again.

- PyPI and npm only end once the package can be downloaded with its attestation: a red job means that the package is missing, never a flaky check
- A failed job of the matrix: read its log, then run only the failed jobs again
- `main` must stay at the release commit until the end: the packages are built from it

## 9. Check what users get

```bash
CHECK published vX.Y.Z
```

It checks the GitHub release, the tags, the main, flavor and linter images, npm, PyPI, and every page of the documentation. PyPI and the documentation can be late by some minutes: try again before looking for a problem.

Then the **smoke test**, which installs the published version as a user does. Do not skip it: it found that native mode could not be installed with Python 3.15, one hour after v11.0.0, when every other check was green. With the agreement of the maintainer, in a new public repository of their account:

```bash
CHECK smoke vX.Y.Z <empty folder>
cd <empty folder> && git init -b main && git add . && git commit -m "Test of a released version"
gh repo create megalinter-smoke-X-Y-Z --public --source . --push
gh run list -R <account>/megalinter-smoke-X-Y-Z --json databaseId,status
gh run watch <databaseId> --exit-status -R <account>/megalinter-smoke-X-Y-Z
```

Once it is green, and only then: `gh repo archive <account>/megalinter-smoke-X-Y-Z --yes`.

It covers native mode on Linux, Windows and macOS, with the Python of the machine and without any, the GitHub Action, and the runner with Docker. On a major version, also try `--upgrade` on files of the previous one.

**When something is broken**:

1. Say who is affected, who is not, and the workaround
2. Hold the announcement. Open an issue with the workaround, unless it is a security problem
3. Fix it in a pull request, with a test that fails without the fix, then release a patch version from step 2. v11.0.1 took two hours and a half

## 10. After the release

1. Tell the maintainer that `main` is open again, and list the pull requests that waited: what can be merged, in which order, and what must run its checks again
2. **Training**: pull request of the course for the new version (`training-update`)
3. **Announcement**, once step 9 is green: propose a calendar, one place at a time. Hacker News refuses generated text: give facts and an outline, never a text to paste. Read the rules of each place first
4. **Clean up**, with their agreement: test repositories, packages and worktrees of the release
5. **This skill**: add what this release taught, and the durations that changed
