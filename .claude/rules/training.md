---
description: Training impact rules — every change states which labs of the MegaLinter training it touches
globs: ["skills/**", "mega-linter-runner/**", "megalinter/reporters/**", ".pre-commit-hooks.yaml", "docs/*.md", ".claude/skills/training-*/**", ".claude/skills/e2e/**"]
---

# Training Impact Rules

MegaLinter has a free hands-on course, **megalinter-training** (sibling repository `../megalinter-training`,
site `oxsecurity.github.io/megalinter-training`). It teaches how to set MegaLinter v11 up with a coding
agent, in native mode and CI. Its labs quote variables, runner options, skills, reporters, CI templates and
hooks of this repository, and its practice code seeds issues that specific linters must keep reporting.

## Every change states its training impact

In the analysis, the design and the Pull Request description, add a **Training impact** section, even when it
is "None". Load `training-impact`, run `python .automation/training_impact.py --base main`, and name the labs.

A change needs a course Pull Request when it touches any of:

- a configuration variable or a `mega-linter-runner` option a lab uses (rename, removal, new default)
- an agent skill or sub-agent (`skills/`): its questions, its behavior, its output
- a documentation page slug a lab links, a reporter, a CI template, a pre-commit hook id
- the installer's prompts or the files it generates
- a linter, a rule or a default that a **seeded issue** of the practice code depends on (the silent case:
  the lab reads fine and the issue no longer fires)
- the MegaLinter version the course teaches (a release)

When the answer is "yes", load `training-update` and open the course Pull Request, cross-linked, in the same
effort. A change that invalidates a lab is not finished until that Pull Request is open.

## Where the course lives

- The training skills (`training-impact`, `training-update`, `training-publish`, `training-feedback`) and the
  `e2e` skill with its `training` scenario live **here**, and only here, so that every future MegaLinter
  evolution handles its training impact. The course repository holds content and its own checks, not these skills
- The `docs/training.md` page and the "Learn by doing" blocks of the documentation are written between
  `<!-- training-showcase:start/end -->` and `<!-- training-links:start/end -->` by the course's
  `scripts/build/doc-links.mjs`. Never edit those blocks by hand, and never run `make megalinter-build-with-doc`
- Never put a lab prompt or course content in this repository

## Release

`prepare-release` runs `training-impact` over the release diff. On a major or minor release, the
`e2e` skill (scenario `training`) walks Level 1 at least, then the course's `course.megalinterVersion` is bumped
in a course Pull Request together with the labs the walk fixed.

## The story

The course is set at OX Security with a fictional prototype. It uses only public facts from ox.security and
**no OX product name** (OX.Radar, OX VibeSec, OX Code, OX Cloud, OX AINAPP and OX Agentic Pentester are real
products). Do not add any in a lab, a seed or a badge.
