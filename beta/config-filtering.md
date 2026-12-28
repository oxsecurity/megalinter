---
title: Configure filtering of files analyzed by MegaLinter
description: Exclude files from linting
---
<!-- markdownlint-disable MD013 -->

# Filter linted files

If you need to lint only a folder or exclude some files from linting, you can use the optional environment parameters `FILTER_REGEX_INCLUDE` and `FILTER_REGEX_EXCLUDE`.
You can apply filters to a single linter by defining the variables `<LINTER_KEY>_FILTER_REGEX_INCLUDE` and `<LINTER_KEY>_FILTER_REGEX_EXCLUDE`.

Examples:

- Lint only src folder: `FILTER_REGEX_INCLUDE: (src/)`
- Don't lint files inside test and example folders: `FILTER_REGEX_EXCLUDE: (test/|examples/)`
- Don't lint javascript files inside test folder: `FILTER_REGEX_EXCLUDE: (test/.*\.js)`

## Linters running in project mode

Linters using the CLI lint mode `project` ([see details](config-cli-lint-mode.md)) find the files to lint by themselves, so these filters do not select their files:

- `FILTER_REGEX_INCLUDE` is ignored
- `FILTER_REGEX_EXCLUDE` only excludes **whole folders**, written with a final `/` (ex: `(web/dist/|web/vendor/)`), when MegaLinter can forward them to the linter. A regular expression matching files is ignored
- To exclude a file, use the configuration of the linter itself: see its documentation page

When `<LINTER_KEY>_FILTER_REGEX_INCLUDE` or `<LINTER_KEY>_FILTER_REGEX_EXCLUDE` is ignored, a `[Filters]` line in the log of the linter says so.

## Exclude folders by name

You can also use variable **ADDITIONAL_EXCLUDED_DIRECTORIES** to add more excluded directories

Example:

```yaml
ADDITIONAL_EXCLUDED_DIRECTORIES:
  - .wireit
  - dist
  - build
  - vendor
```


