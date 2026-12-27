---
title: Configure custom commands to run after linters
description: Customize your MegaLinter run by running commands after linters are run
---
<!-- markdownlint-disable MD013 -->

# Post-commands

MegaLinter can run custom commands after running linters (for example, running additional tests).

Example in `.mega-linter.yml` config file

```yaml
POST_COMMANDS:
  - command: npm run test
    cwd: "workspace"   # Will be run at the root of the workspace (usually your repository root)
    continue_if_failed: False  # Will stop the process if the command fails (return code > 0)
```

## Reports are not ready yet

Post-commands run after the linters, but **before** MegaLinter writes the reports of the whole run. The files that they modify are part of the [updated sources](reporters/UpdatedSourcesReporter.md) and of the [applied fixes](config-apply-fixes.md), so MegaLinter needs their result first.

State of the report folder when post-commands run:

- **Available**: the files written linter by linter, such as the logs in `linters_logs/` ([Text reporter](reporters/TextReporter.md))
- **Not written yet**: the [JSON report](reporters/JsonReporter.md), the merged [SARIF report](reporters/SarifReporter.md), the [Markdown summary](reporters/MarkdownSummaryReporter.md) and the [updated sources](reporters/UpdatedSourcesReporter.md). Comments on pull requests are not posted yet either

If the report folder is kept between two runs, a post-command can read the report **of the previous run** without any error. Set `CLEAR_REPORT_FOLDER: true` to empty the folder at the start of each run.

To use the reports, for example to send `mega-linter-report.json` somewhere or to count the errors, add a step **after** MegaLinter in your CI job. Example with GitHub Actions:

```yaml
      - name: MegaLinter
        uses: oxsecurity/megalinter@v10
        env:
          JSON_REPORTER: true

      - name: Use the JSON report
        if: success() || failure() # Also when MegaLinter found errors
        run: jq '.linters[] | {name, total_number_errors}' megalinter-reports/mega-linter-report.json
```
