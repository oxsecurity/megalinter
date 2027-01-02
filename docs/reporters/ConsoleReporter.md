---
title: Console Reporter for MegaLinter
description: Posts MegaLinter SAST results execution logs in the terminal console
---
# Console Reporter

Posts MegaLinter results execution logs in the console

## Usage

Open GitHub action (or other CI tool) logs and look in MegaLinter step

If [LLM Advisor](../llm-advisor.md) is activated, it will also show its suggestions to fix linter errors.

![Screenshot](../assets/images/ConsoleReporter.jpg)

## Configuration

| Variable                  | Description                                             | Default value |
|---------------------------|---------------------------------------------------------|---------------|
| CONSOLE_REPORTER          | Activates/deactivates reporter                          | true          |
| CONSOLE_REPORTER_SECTIONS | Activates/deactivates sections for console logs         | true          |
| OUTPUT_DETAIL             | `simple` for only error files, `detailed` for all files | `simple`      |

## Commands of the CI platform

GitHub Actions and Azure Pipelines run the commands that they find in the console log. As linters display lines of your sources, MegaLinter disables the commands that change the job, by adding a `\` to them: `\::set-output name=a::b` or `##\vso[task.setvariable variable=a]b`.

These ones are not changed:

- The annotations of linters: `::error`, `::warning`, `::notice`, `::debug` and `::group` on GitHub Actions, `##vso[task.logissue]` on Azure Pipelines
- The output of your own `PRE_COMMANDS` and `POST_COMMANDS`, but not the one of `<LINTER_KEY>_PRE_COMMANDS` and `<LINTER_KEY>_POST_COMMANDS`
- The log file `megalinter.log` of the reports

The platform is detected from the variables `GITHUB_ACTIONS` and `TF_BUILD`: send them to the container if you call `docker run` or `mega-linter-runner` yourself in a job.
