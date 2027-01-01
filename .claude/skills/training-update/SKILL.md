---
name: training-update
description: Perform the edits in the sibling megalinter-training repository after training-impact found an impact, or when a lab has to change for its own reasons. Covers the lab text in every locale (labs/en/ is the reference, labs/fr/ and labs/es/ mirror it), training-universe.json, the practice code and its seeded issues, the audit rules, the start branches, the screenshots and the pre-Pull-Request checks. Use it when the user says "update the training", "fix the labs", "translate a lab", "add a lab", "change a seeded issue", "regenerate the training screenshots", or when a course Pull Request has to be opened.
allowed-tools: Bash Read Write Edit Grep Glob
metadata:
  internal: true
---

# Updating the training

Load this once `training-impact` has said there is an impact, or when a lab has to change for its own
reasons. It does the editing; the other skill does the deciding.

## Before anything

```bash
[ -d ../megalinter-training ] || git clone https://github.com/oxsecurity/megalinter-training.git ../megalinter-training
cd ../megalinter-training
git checkout main && git pull
git checkout -b fix/<what-changed>
```

The sibling path is fixed and never configurable. The course is one repository, its default branch is
`main`, and a learner's fork has its own `main` replaced by the practice code (see "The learner's fork").

## What lives where

| What                                          | Where                                                          | Generated?                                     |
|:----------------------------------------------|:---------------------------------------------------------------|:-----------------------------------------------|
| The lab text                                  | `labs/en/level-N-*/N-M-*.md`                                   | No, written by hand                            |
| The translated lab text                       | `labs/<locale>/level-N-*/N-M-*.md`, same file names            | No, translated from `labs/en/` by an agent     |
| The words of the generated pages              | `course-site.yml`, `i18n.<locale>`                             | No                                             |
| The story, levels, labs, agents, repos, seeds | `training-universe.json`                                       | No, the source of truth                        |
| The manifest read by `training_impact.py`     | `training-manifest.json`                                       | **Yes**, `scripts/build/universe.mjs`          |
| The practice code, in layers                  | `scripts/start-states/<repo>/level-N/files/`                   | No, written by hand                            |
| The start branches                            | `practice/*` branches                                          | **Yes**, `scripts/build/start-branches.mjs`    |
| The audit rules                               | `scripts/verify/rules.mjs`                                     | No                                             |
| The seeded issues check                       | `.github/workflows/seeds-check.yml`, `scripts/build/seeds.mjs` | No                                             |
| The site sources and the site                 | `.site-src/`, `site/`                                          | **Yes**, `scripts/build/site.mjs`, git-ignored |
| The site theme                                | `site-theme/`                                                  | No                                             |
| The product-documentation blocks              | `<!-- training-*:start/end -->` in `../megalinter/docs`        | **Yes**, `scripts/build/doc-links.mjs`         |

**Never edit a generated file.** Change its source and re-run the generator. CI fails on drift
(`node scripts/build/universe.mjs --check`).

The site is **Zensical**, configured by `course-site.yml`. It reads most of an mkdocs configuration but
ships none of the plugins: the site build generates the level pages, the levels table, the badge
holders and the language switch (`extra.alternate`), and `site-theme/` holds the giscus comments.

## Editing a lab

Every lab carries front matter that drives the manifest and the checks:

```yaml
---
id: lab-2-5
title: "Lab 2.5 - Secrets and vulnerable dependencies"
description: "Remove the hackathon secret, bump the vulnerable pins and justify the ignores that remain, with your coding agent."
level: 2
lab: 5
lang: en
source_rev: ""
screenshots:
  - web/github-security-tab
depends_on:
  variables: [REPOSITORY_BETTERLEAKS, REPOSITORY_TRIVY]
  runner_options: []
  skills: [megalinter-fix]
  linters: [REPOSITORY_BETTERLEAKS, REPOSITORY_SECRETLINT, REPOSITORY_TRIVY, REPOSITORY_OSV_SCANNER]
  reporters: []
  ci: [gitHubActions]
  docs: [config-variables-security]
  hooks: []
---
```

- Labs are numbered `N.M` from 1: "Lab 2.5", never "Level 2 lab 4". The file is `N-M-<words>.md`,
  which is also the URL. `title` equals the level 1 heading. `description` is one sentence under 160
  characters. Both come from `training-universe.json` (`levels[].labs[]`). Inserting a lab renumbers
  the ones after it, their files, their audit rule ids and every "Lab N.M" in the text, **in every
  locale**.
- **When you change what a lab relies on, change `depends_on` too.** It is what makes the next impact
  check work, and it is the one thing easy to forget.
- House style for the body, in order: `The situation`, `Before you start`, `Steps`,
  `If it goes wrong`, `Check your work`, `Go deeper` (a capstone adds `You finished ...` before
  `If it goes wrong`).

### The step template

Every numbered step (`### N. title`) reads the same way, so a learner can scan it, do it, and read
the reasons only when they need them. `scripts/lib/lab-template.mjs` holds the section names.

````markdown
### 2. Let the agent exclude the generated bundle

Goal: stop MegaLinter from reporting the minified bundle nobody maintains.

#### Do

1. Send this to your coding agent:

   ```text title="Ask your agent"
   Use the megalinter-setup skill to exclude web/dist and vendor from MegaLinter,
   then run a native check and show me what is left.
   ```

2. Read the answer. The agent should propose a `FILTER_REGEX_EXCLUDE` or `ADDITIONAL_EXCLUDED_DIRECTORIES` change.

#### Why

One or two sentences: what the learner just did and why it is the right setup.

<details markdown="1"><summary>Under the hood: what the agent ran</summary>

```text title="What the agent ran"
npx mega-linter-runner --native
```

</details>

#### You should now see

What the learner can verify, always last in the step.
````

`node scripts/verify/check-lab-template.mjs` fails on sections out of order, a step not numbered in order,
a step without `#### Do` or `#### You should now see`, parts out of order, an untitled code fence, a
command (`npx`, `git`, `gh`, `uv`...) in a fence outside "Under the hood" (Lab 1.1 excepted), and a
"Check your work" that does not run the course check.

### Two rules about the reader, and they are hard rules

**Every action is a prompt to the coding agent, or a click in GitHub.** The only exception
is Lab 1.1, which installs the agent and the tools. A command may only appear inside a collapsed
"Under the hood" block, as an explanation of what the agent ran, never as an instruction. There is no
fenced `bash` block outside such a block anywhere after Lab 1.1, and adding one is a regression.

```bash
grep -rniE "open a terminal|in a terminal|run this command" labs/en/
```

**Prompts are as short as possible: the skills guide.** A prompt is the request a learner would really
type ("Set MegaLinter up on my repo", "Fix the MegaLinter errors"), never a specification: no skill
name, flag, option list, version or branch name the skill asks about or decides itself. The lab's Do
steps then say how to **answer each question the skill asks** ("The skill asks where MegaLinter runs:
answer **CI and native**"). Check every answer named in a lab against the questions the skill really
asks in `skills/megalinter*/SKILL.md`: when a skill changes its questions, the labs that answer them
change too. A prompt keeps a detail only when it is the lab's decision (the URL of a shared
configuration, the linter to look at).

**Prompts are agent-neutral.** They are natural language, which works in Claude Code, Codex, Copilot,
Gemini CLI and Cursor. Put an agent-specific instruction in
a `=== "Claude Code"` tab only where it truly differs (plugin install, skill invocation syntax,
sub-agents), and say that sub-agents exist only on Claude Code and Cursor.

**Describe outcomes, never exact agent output.** Agents vary from run to run. A prompt shows what to
ask and what the learner should *see* (a file, a PR, a green check), and any sample of an answer is
labelled `Output` and introduced as "for example".

## Translations, and why English comes first

The course ships in English, French and Spanish, mirrored file for file. **`labs/en/` is the
reference. Every change starts there.**

- **Never fix a lab in one other language only.** Fix `labs/en/`, then carry the fix into every locale
- **Never rename a file, an `id` or a slug in one locale.** Same file names, folders, `id`, `level`,
  `lab`, `screenshots`, `depends_on` and URLs everywhere. Only the prose, `title` and `description`
  are translated
- **Translation is done by an agent, locally**, with this skill. CI never translates and holds no model
  key: it only checks drift and structure
- **A translation may lag.** `source_rev` names the content hash of the English file it came from
  (the first 12 characters of its sha256, not a commit: a squash merge renames every commit and leaves
  the content alone). The site shows a notice on a lagging page, linking to the English one.
  `node scripts/i18n/check-translations.mjs` lists the ones the source has moved past
- **A translation may not lose things.** `node scripts/i18n/check-structure.mjs` compares headings,
  code fences, `<details>` blocks, list items, table rows, HTML comments and the non-text front matter
- **Names of buttons, variables and skills stay English** inside a translated sentence. Translate the
  prose around the label, never the label

The order when a change touches a lab:

```bash
# 1. English first
$EDITOR labs/en/level-2-tune-the-setup/2-5-*.md
# 2. the same edit in each other locale (an agent translates, then you read it)
# 3. the stamp of the translated pages
node scripts/i18n/stamp-source-rev.mjs labs/fr/level-2-tune-the-setup/2-5-*.md labs/es/level-2-tune-the-setup/2-5-*.md
# 4. what always runs
node scripts/build/universe.mjs
```

Adding a locale is additive; `TRANSLATION.md` in the course is the procedure.

## The learner's fork

A learner forks `oxsecurity/megalinter-training`. `npx -y github:oxsecurity/megalinter-training init`,
run by their agent,
renames the fork's `main` to `course`, creates a new `main` from `practice/start-level-1` (the Patchwork
app alone, no course content, no `.mega-linter.yml`, no MegaLinter workflow) and makes it the default
branch. MegaLinter is then set up on a clean tree. Consequences to keep in mind when editing:

- Every workflow of the course that must not run in a fork carries
  `if: github.repository == 'oxsecurity/megalinter-training'`. A fork's Actions are off until the
  learner clicks the banner in the Actions tab (no API), which Lab 1.2 shows and `init` waits for.
- The audit rules read the fork's `main`, its merged Pull Requests and their check suites. Rules assert
  **outcomes, never procedures**: a learner who rebased, squashed or edited on the web did the work and
  must pass. A failure message names the lab, what was looked for, and where.
- `init` also runs `gh repo set-default` on the fork: in a fork clone, `gh pr create` targets the parent
  repository by default, and `fork-pull-requests.yml` closes the learner pull requests that land here.
- Check a rule against a real fork with `node scripts/verify/audit.mjs --login <account> --lab N.M`.

## Changing the practice code or the seeded issues

Practice code lives in `scripts/start-states/<repo>/level-N/files/`, cumulative per level, and the
`practice/*` branches are built from it by `scripts/build/start-branches.mjs` (published by
`start-branches.yml` on every push to `main`).

- Every seed is declared in `training-universe.json` (`seededIssues[]`: id, start state, linter key,
  file, rule regex, kind `fix|exclude|justify`, the lab that resolves it). A seed nobody declared
  is a seed `seeds-check` can not protect.
- **A seed must keep firing.** `seeds-check.yml` writes each start state (`seeds.mjs write`), runs the
  MegaLinter image on it with the JSON and SARIF reporters, and asserts every declared seed
  (`seeds.mjs assert`). It runs on every pull request touching the practice code, and weekly, where a
  failure opens an issue. It runs `beta` until v11 is released, then the pinned version too.
- The fake secret is `PATCHWORK_API_KEY`, a generic high-entropy value with **no partner token
  pattern**, so GitHub push protection never blocks a learner's push. Verify the push on a scratch
  repository after any change to it.
- Some seeds are false positives on purpose (`kind: justify`): a justified disable is a correct setup.
- Every start state carries the notice that the story and the code are fictional.

## Changing the story

Edit `training-universe.json`, never a lab, when the change is about a character, a repository or the
fiction. Then `node scripts/build/universe.mjs`: it regenerates the manifest and **fails on a lab whose
title, description or numbering differs from the universe, on a seed pointing to a missing file, and
on any OX product name** in the labs, the practice code or the universe.

The story is set at OX Security and uses only **public facts from ox.security**. It uses no OX product
name (OX.Radar, OX VibeSec, OX Code, OX Cloud, OX AINAPP and OX Agentic Pentester are real products),
invents no customer, acquisition or claim, and goes through OX marketing review before a release.

## Screenshots

**Every action of a lab has a screenshot**, placed in the step where it happens, with **numbered pills**
on what to look at or click, and the text citing them: "click **Fork** **(1)**". The tooling is in the
course repository:

- `scripts/build/capture-web.mjs` (`labs/_assets/web-captures.json`): GitHub pages, taken signed in, by a
  Chrome on a hidden Windows desktop (`CDP_URL`)
- `scripts/build/annotate.mjs` (`labs/_assets/annotations.json`): the pills, positioned in percent of the
  image, written to `labs/_assets/annotated/`, which is what the labs reference. `--check` needs no browser
- `scripts/verify/check-pills.mjs`, in `npm run check`: each step of each locale cites exactly the pills
  its pictures carry. The `screenshots:` front matter lists them, identical in every locale; the images
  are shared, only the alt text and the sentence are translated

What the pictures show:

- **Agent actions: VS Code with the Claude Code extension**, the real session of the walk in the
  extension's panel, and the file the step is about open in the editor beside it (`.mega-linter.yml`,
  the workflow, a report). Never a rendered transcript or a drawn terminal. The e2e walk drives that
  VS Code (see `e2e`, scenario `training`): a learner profile with only the Claude Code and YAML
  extensions, a Claude configuration with only the MegaLinter plugin, on a hidden desktop
- **Every prompt that changes the MegaLinter configuration: the updated file**, `.mega-linter.yml` (or
  the shared configuration, a linter's own configuration file, the workflow) open in VS Code, scrolled to
  what changed, with a numbered pill on each key the step added or changed, and the text explaining each
  pilled key: its name, its value, what it does. Show the diff view when the change is a few lines
  inside a long file. Learners finish the course able to read and write the configuration themselves,
  so no configuration change goes by without its picture
- **Every MegaLinter run in CI: its comment on the GitHub pull request**, the table of linters with the
  ones that matter pilled, and the check in the merge box when the lab is about blocking a merge
- **GitHub clicks**: the page, cropped to what the step needs, pills on the controls

Look at every picture after a capture, at full size, and at the built page in light and dark: a pill
that sits on the wrong element passes every check. Never show an e-mail, a token, a local path or an
AI attribution line, and recheck the third-party pictures at every release: they rot fastest.

Never show **Socket Security**, in a lab, an alt text or a picture: it is an app of the maintainer's
account, not part of the course, and its checks run on the maintainer's fork. GitHub pictures drop its
rows with the `remove` and `setText` steps of `capture-web.mjs` (with the check count they inflate);
an agent picture that quotes it is cropped or painted over. After a walk, OCR every picture
(`Windows.Media.Ocr` on Windows) for `Socket`.

## What each level is for

The course teaches first how to embed MegaLinter in the **agentic delivery of an existing repository**: the
CI job and the native mode, set up then tuned. Before adding or moving a lab, check where it belongs:

- **Level 1**: the basic setup that suits every repository, in CI and natively, with the result read in the
  comment of the pull request, and agents that check their own work
- **Level 2**: the advanced setup of one repository (native list, exclusions, configuration, secrets, fixes,
  git hooks, reports, AI suggestions, upgrades)
- **Level 3**: the features a team may never need (shared configuration, plugins, custom flavor, Grafana,
  legacy rollout). The **features** are optional, never the **labs**: learners do them all, and each lab says
  "When you need this"
- **One repository**: the learner's fork of the course, never "your own repository". Its start state is an
  existing repository, with tests in CI and an `AGENTS.md` that `CLAUDE.md` and `GEMINI.md` point to

**No random friction.** A lab must not depend on a download that can fail or take minutes at each run. The
linters that do (grype, tflint, kubeconform, v8r) are left out in Lab 1.3, with their reason. Measure the time
of a lab again after a change of its linters: the announced time follows.

## Technical debt in the labs

Level 1 reaches a green baseline **without fixing everything**: the setup accepts today's debt with
`<LINTER_KEY>_DISABLE_ERRORS_IF_LESS_THAN` (the current count passes, one more error fails, so the debt
can not grow) or `DISABLE_ERRORS_LINTERS` (the linter still reports, it does not block). Never
`DISABLE_LINTERS` for that: it hides the debt instead of accepting it. Level 2 pays it back: each lab
says which threshold it lowers or which linter it takes out of `DISABLE_ERRORS_LINTERS`.
The skills offer that baseline **only while MegaLinter is being set up** (setup pull request not merged yet,
`megalinter-fix` "setup phase"): a lab that accepts debt must do it before its setup pull request is merged,
and a later lab never asks the agent to add or raise a threshold or to disable a linter, it fixes or justifies.

## The lab links in the product documentation

`docs/training.md` holds the levels table between `<!-- training-showcase:start -->` and
`<!-- training-showcase:end -->`. A documentation page that a lab teaches may hold a **Learn by doing**
block between `<!-- training-links:start -->` and `<!-- training-links:end -->`: pages opt in by holding
the markers, and the block lists the labs whose `depends_on.docs` names the page.

```bash
node scripts/build/universe.mjs
node scripts/build/doc-links.mjs
node scripts/build/doc-links.mjs --check
```

So changing a lab's `depends_on` can change the MegaLinter documentation, and the two repositories are
committed together. Never edit a block by hand.

## Times

Estimates live in `training-universe.json` (`time` per lab, `duration` per level, `minMinutes` per
level for the claim), measured by the e2e walk. The level pages and the levels table are generated
from them; the localized level durations are in `course-site.yml`. Never write a lab time in prose.

## Before opening the Pull Request

```bash
cd ../megalinter-training
node scripts/build/universe.mjs
npm run check     # manifest drift, lab template, links, translation structure and lag
npm test
node scripts/build/doc-links.mjs --check
node scripts/build/site.mjs   # needs zensical (pip install -r requirements.txt)
```

## The Pull Request

- **Add a `CHANGELOG.md` entry** under the heading `## YYYY-MM-DD` (today's date, added at the top when
  it does not exist) at the root of the course, in the same Pull Request: one short line per change a
  learner would notice. Write it for them: no script names, no file paths. The course has no versions.
- **One Pull Request for the course at a time.** When one is already open for the work in progress, add
  to its branch and update its description.
- **State which labs were re-verified, and how.** "Re-read" is not re-verified: a lab is re-verified
  when the `e2e` skill walked it (scenario `training`), or when its audit rule was run against a
  repository in that state.
- Cross-link it with the MegaLinter Pull Request of the same change, and keep the running **Found while
  training** list in the description: anything the exercise turned up in MegaLinter, with where it was
  fixed. A finding that is neither fixed nor written down is the only unacceptable outcome.
- No AI attribution in commits, trailers or Pull Request bodies (see `CLAUDE.md`).

## Related

- `training-impact` decides; this skill edits
- `e2e` (scenario `training`) walks the labs for real
- `training-publish` for badges, `training-feedback` for learner reports
