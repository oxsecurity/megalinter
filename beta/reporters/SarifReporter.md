---
title: SARIF Reporter for MegaLinter
description: Generates SAST results in SARIF format within a file named megalinter-report.sarif, located in report folder
---

# SARIF Reporter (beta)

Generates a full execution log in SARIF format within a file named **megalinter-report.sarif** , located in report folder.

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
    # Not the megalinter-reports/sarif folder: it has one report per linter,
    # and GitHub refuses an upload with more than 25 runs
    sarif_file: megalinter-reports/megalinter-report.sarif
```

The job needs the `security-events: write` permission, and `actions: read` in a private repository, where GitHub Code Security must be enabled. Pull requests from forks need nothing more: GitHub [always accepts the upload](https://docs.github.com/en/code-security/reference/code-scanning/troubleshoot-analysis-errors/resource-not-accessible) of a run triggered by `pull_request`.

The report holds one SARIF run, named **MegaLinter**, with the findings of every linter: each rule id starts with the linter key (`PYTHON_BANDIT/B311`). GitHub code scanning accepts at most 25 runs in one upload, fewer than the linters of most MegaLinter runs. Set `SARIF_REPORTER_MERGE_RUNS: false` to get one run per linter, for tools that need it: the report of each linter is also in `megalinter-reports/sarif/`.

### GitLab security reports

GitLab can read the SARIF report directly and show its findings in the pipeline **Security** tab, the merge request security widget and the vulnerability report. This needs **GitLab 19.2 or later** and the **Ultimate** tier, see the [GitLab documentation](https://docs.gitlab.com/user/application_security/detect/sarif/).

GitLab reads the findings only when the job succeeds, so use a separate job for this report. Your main MegaLinter job can then still fail on errors. Add this job to `.gitlab-ci.yml`, next to the [main one](../install-gitlab.md):

```yaml
mega-linter-security-report:
  stage: test
  image: ghcr.io/oxsecurity/megalinter:v10
  script: [ "true" ]
  variables:
    DEFAULT_WORKSPACE: $CI_PROJECT_DIR
    # Run only security linters in this job
    ENABLE_LINTERS: REPOSITORY_TRIVY,REPOSITORY_OSV_SCANNER,REPOSITORY_SEMGREP,PYTHON_BANDIT
    # Semgrep runs in the full image only when rulesets are defined
    REPOSITORY_SEMGREP_RULESETS: p/security-audit,p/owasp-top-ten
    SARIF_REPORTER: "true"
    # Send only the findings of security linters to GitLab
    SARIF_REPORTER_LINTERS: REPOSITORY_TRIVY,REPOSITORY_OSV_SCANNER,REPOSITORY_SEMGREP,PYTHON_BANDIT
    # Keep the original rule ids, so GitLab recognizes the CVE ones
    SARIF_REPORTER_MERGE_RUNS: "false"
    # GitLab ignores the findings of a failed job
    DISABLE_ERRORS: "true"
    # The main job already comments on merge requests
    GITLAB_COMMENT_REPORTER: "false"
  artifacts:
    when: always
    paths:
      - megalinter-reports
    reports:
      sarif: megalinter-reports/megalinter-report.sarif
```

- **`DISABLE_ERRORS: "true"`**: GitLab reads the findings only when the job succeeds, and `allow_failure: true` is not enough. With this setting, linter errors no longer fail this job, so do not set it in `.mega-linter.yml`, which the main job also reads.
- **`ENABLE_LINTERS`** and **`SARIF_REPORTER_LINTERS`**: use the same list in both, adapted to the linters you use. The second one is needed if your `.mega-linter.yml` defines `ENABLE`, because the linters of these descriptors also run in this job: without it, their findings, including code style ones, are reported as vulnerabilities.
- **`REPOSITORY_SEMGREP_RULESETS`**: without it, Semgrep does not run in the full image. Choose the [rulesets](https://semgrep.dev/r) that match your project, or remove Semgrep from both lists.
- **`SARIF_REPORTER_MERGE_RUNS: "false"`**: GitLab classifies a finding as dependency scanning when its rule id is a CVE. In the merged report, rule ids start with the linter key (`REPOSITORY_TRIVY/CVE-2026-0001`), so GitLab may show these findings as SAST. GitLab reads at most 20 runs per file: if you list more than 20 linters, keep the default value.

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
