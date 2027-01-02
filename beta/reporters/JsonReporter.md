---
title: JSON Reporter for MegaLinter
description: Generates a full execution and SAST results log in JSON format within a file named mega-linter-report.json, located in report folder
---
# JSON Reporter

Generates a full execution log in JSON format within a file named **mega-linter-report.json** , located in report folder

This reporter **is deactivated by default**.

![Screenshot](../assets/images/JsonReporter.jpg)

## Usage

Activate the reporter (`JSON_REPORTER: true`) to generate JSON report file

## Configuration

| Variable                    | Description                           | Default value           |
|-----------------------------|---------------------------------------|-------------------------|
| JSON_REPORTER               | Activates/deactivates reporter        | false                   |
| JSON_REPORTER_OUTPUT_DETAIL | "simple" or "detailed"                | simple                  |
| JSON_REPORTER_FILE_NAME     | File name for JSON report output file | mega-linter-report.json |

With `detailed`, or with `LOG_LEVEL: DEBUG`, the report also contains the configuration and the state of every linter, to investigate a problem. It is much larger.

The report never contains the environment variables of the linters, nor the URLs and keys of the other reporters. In the detailed report, the values of the [secured variables](../config-variables-security.md#logs-and-reports) are replaced by `HIDDEN_BY_MEGALINTER`. A secret written directly in an argument of a linter is not known by MegaLinter, and stays visible: use a variable instead.

## Content for tools and coding agents

The report is read by tools and coding agents, so the fields they need are available without parsing the logs:

- `linters[].blocking`: `false` when the errors of the linter do not fail the run (`DISABLE_ERRORS`, `DISABLE_ERRORS_IF_LESS_THAN`)
- `linters[].findings`: the problems found, as `file`, `line`, `column`, `rule`, `level` and `message`. Present when the SARIF report is also activated (`SARIF_REPORTER: true`), for the linters that produce SARIF
- `skipped_linters`: the linters that did not run, with their `reason` (not listed in `NATIVE_LINTERS`, not installed, disabled, excluded CLI lint mode)
- `ignored_settings`: the settings of the repository that [native mode](../install-native.md#security-model) did not use although they can change the result, so it can differ from CI. Each one has a `key` (ex: `EXTENDS`, `PLUGINS`, `PRE_COMMANDS`), and a `url` without credentials for a remote `EXTENDS` or rules path. Empty when there is none
- `tips`: the advice met during the run, with a `category` (`performance`, `activation`, `deprecation`, `timeout`, `native`) and a `message`
- `linters[].native_first_run`: `true` for the first run of a linter just installed by [native mode](../install-native.md), much slower than the next ones
