---
description: Behavior of the CI workflows that MegaLinter generates or documents
globs:
  - "mega-linter-runner/generators/**"
  - "TEMPLATES/**"
  - "docs/install-*.md"
  - "docs/config-apply-fixes.md"
---

# Generated Workflows

## No Fix Commit While Errors Remain

When MegaLinter still finds errors that it can not fix, the workflow must **not** push a commit with the fixes, nor open a pull request with them: the errors must be fixed first. This is **by design**.

- The steps that commit the fixes, or create a pull request, have no `success() || failure()` in their `if`: GitHub then adds `success()`, and skips them when MegaLinter fails
- Do not add `success() || failure()`, `!cancelled()` or `always()` to these steps, and do not report it as a bug
- The `e2e` skill checks it (`PR-NO-FIX-COMMIT-WITH-ERRORS`)
