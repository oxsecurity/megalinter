---
title: SARIF Reporter for MegaLinter
description: Generates SAST results in SARIF format within a file named mega-linter-report.sarif, located in report folder
---

# SARIF Reporter (beta)

Generates a full execution log in SARIF format within a file named **mega-linter-report.sarif** , located in report folder.

Note: Only linters able to handle SARIF will provide output in the aggregated SARIF file.

Results that a linter marks as suppressed in its SARIF output (for example a finding silenced with `# nosemgrep`) are not counted as errors or warnings, and are not listed in the console and text reports. They are kept in the SARIF files, so tools reading them still see the suppression.

This reporter **is deactivated by default**.

![Screenshot](../assets/images/SarifReporter_1.jpg)

![Screenshot](../assets/images/SarifReporter_2.jpg)

## Usage

Activate the reporter (`SARIF_REPORTER: true`) to generate JSON report file.

If you want GitHub to handle the SARIF file to display it in its UI, add the following step in your GitHub Action Workflow.

```yaml
- name: Upload MegaLinter scan results to GitHub Security tab
  if: success() || failure()
  uses: github/codeql-action/upload-sarif@v4
  with:
    sarif_file: megalinter-reports/megalinter-report.sarif
```

The job needs the `security-events: write` permission.

The report holds one SARIF run, named **MegaLinter**, with the findings of every linter: each rule id starts with the linter key (`PYTHON_BANDIT/B311`). GitHub code scanning accepts at most 25 runs in one upload, fewer than the linters of most MegaLinter runs. Set `SARIF_REPORTER_MERGE_RUNS: false` to get one run per linter, for tools that need it: the report of each linter is also in `megalinter-reports/sarif/`.

## Readable output in the logs

When a linter writes SARIF, MegaLinter prints its findings as readable text in the console and in the text reports, in two styles chosen with `SARIF_TO_HUMAN_STYLE`.

`compact` (default) prints one line per finding:

```text
src/app.py:3:8: error: `os` imported but unused [F401]
src/app.py:10:1: warning: Line too long [E501]
```

`snippet` adds the source line, with carets under the finding:

```text
error[F401]: `os` imported but unused
 --> src/app.py:3:8
  |
3 | import os
  |        ^^
```

A linter that finds nothing prints nothing. Set `SARIF_TO_HUMAN: false` to print the raw output of the linters instead.

## Configuration

| Variable                                | Description                                                                                                       | Default value             |
|-----------------------------------------|-------------------------------------------------------------------------------------------------------------------|---------------------------|
| SARIF_REPORTER                          | Activates/deactivates reporter                                                                                    | `false`                   |
| SARIF_REPORTER_NORMALIZE_LINTERS_OUTPUT | Remove DEFAULT_WORKSPACE prefix in SARIF-files, for example 'DEFAULT_WORKSPACE/src/main' would be 'src/main' etc. | `true`                    |
| SARIF_REPORTER_FILE_NAME                | File name for SARIF report output file                                                                            | `megalinter-report.sarif` |
| SARIF_REPORTER_LINTERS                  | List of linter keys that will output SARIF (if not set, all SARIF compliant linters will output SARIF)            | `[]`                      |
| SARIF_REPORTER_MERGE_RUNS               | Merge the findings of every linter into one SARIF run named MegaLinter (GitHub accepts at most 25 runs)           | `true`                    |
| SARIF_TO_HUMAN                          | Convert the SARIF output of the linters into readable text in the console and text reports                        | `true`                    |
| SARIF_TO_HUMAN_STYLE                    | Readable output style: `compact` (one line per finding) or `snippet` (adds the source line with carets)           | `compact`                 |
