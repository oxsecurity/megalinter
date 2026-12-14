---
name: training-impact
description: Decide whether a change in MegaLinter breaks a lab of the MegaLinter training, and name the labs it touches. Load it for any change to a configuration variable, a mega-linter-runner option, an agent skill, a reporter, a CI template, a pre-commit hook, a documentation page slug, a linter or rule a seeded issue depends on, or any behavior a lab walks through. Also use it when the user says "training impact", "does this break the course", "which labs use this", or asks to check the training before merging.
allowed-tools: Bash Read Grep Glob
metadata:
  internal: true
---

# Training impact

Two repositories move together: **megalinter** (this one) and **megalinter-training**, the free
course that teaches how to set MegaLinter up with a coding agent. Every change to this repository
states its **training impact**, even when it is "none".

This skill answers one question: *which labs does this change break, and does it need a course Pull
Request?* It never edits the course: `training-update` does that once this says there is an impact.

## The sibling layout

`megalinter-training` is always a sibling of this repository, at a fixed path, never configurable:

```text
C:/git/                      (or wherever this repository lives)
├── megalinter/              <- the training skills live here, and only here
└── megalinter-training/     <- sibling, cloned if absent
```

Clone it when it is missing: do not fail, and do not work from a temporary directory.

```bash
[ -d ../megalinter-training ] || git clone https://github.com/oxsecurity/megalinter-training.git ../megalinter-training
git -C ../megalinter-training fetch --all --prune
```

Read from the latest `main` of the course unless the user says otherwise.

## What to read

`../megalinter-training/training-manifest.json`, generated from the `depends_on` front matter of
every lab. Per lab, it lists what the lab relies on:

| Key              | Examples                                                          |
|:-----------------|:------------------------------------------------------------------|
| `variables`      | `NATIVE_LINTERS`, `APPLY_FIXES`, `SARIF_REPORTER`, `EXTENDS`      |
| `runner_options` | `--native-setup`, `--install`, `--upload-dashboards`              |
| `skills`         | `megalinter-setup`, `megalinter-setup#native-mode`                |
| `linters`        | `PYTHON_RUFF`, `REPOSITORY_BETTERLEAKS`                           |
| `reporters`      | `Sarif`, `GitHubComment`, `Api`                                   |
| `ci`             | `gitHubActions`, `gitLabCI`                                       |
| `docs`           | documentation page slugs (`install-native`, `config-apply-fixes`) |
| `hooks`          | `megalinter-native-incremental`                                   |

It also holds a `reverseIndex` keyed by each of those, the `seeds` (the seeded issues of the
practice code, with their linter, file, rule and labs), and per lab its translations.

## The procedure

1. **List what the change touches**, literally: variable names, runner options, skill files and
   sections, linter keys and rule ids, reporter names, CI templates, hook ids, doc slugs.
2. **Run the helper**, which does the lookup for what it can see in the diff:

   ```bash
   python .automation/training_impact.py --base main
   python .automation/training_impact.py --base main --json
   ```

   It is a helper, not an oracle: it can not see a behavior that changed under an unchanged name.
   The table below is the part that needs judgement.
3. **Look up what the helper can not see**, with the reverse index:

   ```bash
   node -e "
   const m = require('../megalinter-training/training-manifest.json');
   console.log((m.reverseIndex[process.argv[1]] || {})[process.argv[2]] || 'no lab depends on it');
   " variables NATIVE_LINTERS
   ```

4. **Classify the impact** with the table.
5. **State it in the analysis and in the design**, even when it is "none". Name the labs.

## Classifying

| What changed                                                            | Training impact                                                                                    | What it needs                                      |
|:------------------------------------------------------------------------|:---------------------------------------------------------------------------------------------------|:---------------------------------------------------|
| A variable or runner option is renamed, removed, or changes its default | **Breaking.** Every lab naming it stops working                                                    | A course Pull Request, in the same effort          |
| A skill's behavior, question or output changes                          | **Breaking** if a lab prompt relies on it. The prompts say "use the megalinter-setup skill to ..." | Update the lab prompt and its "You should now see" |
| A skill is renamed, split or removed                                    | **Breaking.** Every lab prompt naming it                                                           | A course Pull Request                              |
| `--json` output or a report file changes shape                          | **Breaking** if `scripts/verify/rules.mjs` reads it                                                | A course Pull Request, and re-run the audit        |
| A documentation page is renamed                                         | **Breaking link**                                                                                  | Update `depends_on.docs` and the lab links         |
| A reporter or a CI template changes                                     | **Text and screenshots**                                                                           | Update the lab, re-run the web captures            |
| A pre-commit hook id or its tag changes                                 | **Breaking** for the pre-commit lab and its audit rule                                             | A course Pull Request                              |
| The pinned MegaLinter version moves (a release)                         | **Every lab**                                                                                      | `prepare-release` step, then the e2e walk          |
| A new feature, nothing existing changed                                 | **None**, unless it replaces a path a lab takes                                                    | Say "none" and move on                             |
| A linter, rule or default a **seeded issue** depends on                 | **Breaking, and silent.** The lab still reads fine and the issue no longer fires                   | A course Pull Request, `seeds-check`, re-walk      |
| A change of the installer prompts or generated files                    | **Breaking** if a lab states what the setup writes                                                 | Update the lab, re-walk Level 1                    |

The silent row is the dangerous one. The course seeds issues on purpose (a fake secret, vulnerable
pins, a minified bundle that must be excluded, false positives that must be justified). A change that
makes one of them stop firing turns a lab into a page describing something that does not happen, and
nothing notices. The course workflow `seeds-check` catches it at the next run, at the pinned version
and at `beta`: run it before merging when the change is near a seed.

## The course is in three languages, and English is the reference

The course ships in English, French and Spanish: `labs/en/`, `labs/fr/`, `labs/es/`, mirrored file for
file. The manifest is generated from the English front matter, so the impact is always computed from
English. **A lab that is affected is affected in every locale**, and the correction goes into
`labs/en/` first, then the translations follow (`training-update` has the procedure). Each manifest
entry carries a `translations` block naming the file of that lab in each other locale: name them.

## What to output

In the analysis and the design, a **Training impact** section:

```markdown
## Training impact

**Affected labs**: lab-2-2 (Lab 2.2), lab-2-8 (Lab 2.8), in `labs/en/`, `labs/fr/`, `labs/es/`

The `NATIVE_LINTERS` default changes. Both labs quote the value in their "Under the hood" block,
and Lab 2.2 tells the learner which linters the proposal contains.
No screenshot changes.

**Needs a course Pull Request**: yes, small. Load `training-update`.
```

When there is none, say so in one line and name what you checked:

```markdown
## Training impact

None. The change touches `PYTHON_PYLINT` internals, which no lab and no seeded issue uses.
```

## The labs are not a reliable record of the product

Do not read a lab and ask "does this still match". Read what the skill, the option or the reporter
does now, and ask whether the lab was ever right. A lab describing a result that depends on the agent
must describe the **outcome**, never the exact output: agents vary from run to run.

## Process

One Pull Request per repository, cross-linked. Order: this repository first, then the course. **A
change that invalidates a lab is not finished until the course Pull Request is open**, and that Pull
Request states which labs it re-verified. The course pins the MegaLinter version it teaches
(`course.megalinterVersion`): a breaking change does not break learners mid-course, because the pin
moves in the course Pull Request together with the labs.

## Related

- `training-update` performs the edits once this says there is an impact
- `e2e` (scenario `training`) walks the labs for real, which finds the impacts nobody predicted
- `training-publish` for the badges, `training-feedback` for what learners report
