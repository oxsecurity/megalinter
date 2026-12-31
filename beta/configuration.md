---
title: Configure MegaLinter
description: Configure MegaLinter with a .mega-linter.yml file or environment variables - activation, filtering, fixes, linter variables, pre and post commands
---
<!-- markdownlint-disable MD013 MD030 MD033 -->

# Configuration

MegaLinter works out of the box. To adapt it to your repository, set its variables in a **`.mega-linter.yml`** file at the root of the repository, or as **environment variables**, which take priority.

```yaml
# .mega-linter.yml
APPLY_FIXES: all                        # Apply the fixes of formatters and linters
DISABLE_LINTERS:                        # Linters you do not want
  - SPELL_CSPELL
FILTER_REGEX_EXCLUDE: (test/fixtures/)  # Files that must not be linted
```

Your IDE completes and checks the variables of `.mega-linter.yml` thanks to its [JSON schema](config-file.md).

<div class="grid cards" markdown>

-   :material-file-cog-outline:{ .lg .middle } **.mega-linter.yml file**{ #configuration-file }

    ---

    Where to put the configuration, how to extend a shared one, and the autocompletion in your IDE.

    [:octicons-arrow-right-24: Configuration file](config-file.md)

-   :material-format-list-bulleted:{ .lg .middle } **Common variables**{ #common-variables }

    ---

    All the variables that apply to the whole run: workspace, reports, excluded directories, errors...

    [:octicons-arrow-right-24: Common variables](config-variables.md)

-   :material-toggle-switch-outline:{ .lg .middle } **Activation and deactivation**{ #activation-and-deactivation }

    ---

    Enable or disable languages and linters, make a linter not blocking, or allow a number of errors.

    [:octicons-arrow-right-24: Activation and deactivation](config-activation.md)

-   :material-filter-outline:{ .lg .middle } **Filter linted files**{ #filter-linted-files }

    ---

    Include or exclude files with regular expressions, for all the linters or for one of them.

    [:octicons-arrow-right-24: Filtering files](config-filtering.md)

-   :material-auto-fix:{ .lg .middle } **Apply fixes**{ #apply-fixes }

    ---

    Let formatters and linters fix your files, then commit the fixes or open a pull request with them.

    [:octicons-arrow-right-24: Apply fixes](config-apply-fixes.md)

-   :material-tune:{ .lg .middle } **Linter specific variables**{ #linter-specific-variables }

    ---

    Arguments, configuration file, rules folder, file extensions and more, for each linter.

    [:octicons-arrow-right-24: Linter scopes variables](config-linters.md)

-   :material-ray-start-arrow:{ .lg .middle } **Pre-commands**{ #pre-commands }

    ---

    Run commands before the linters, to install linter extensions with npm, pip or any other tool.

    [:octicons-arrow-right-24: Pre-commands](config-precommands.md)

-   :material-ray-end:{ .lg .middle } **Post-commands**{ #post-commands }

    ---

    Run commands after the linters, for example to publish the reports.

    [:octicons-arrow-right-24: Post-commands](config-postcommands.md)

-   :material-shield-lock-outline:{ .lg .middle } **Environment variables security**{ #environment-variables-security }

    ---

    Hide from the linters the environment variables that can contain secrets.

    [:octicons-arrow-right-24: ENV variables security](config-variables-security.md)

-   :material-console:{ .lg .middle } **CLI lint mode**{ #cli-lint-mode }

    ---

    Lint file by file, a list of files at once, or the whole project: how each linter is called.

    [:octicons-arrow-right-24: CLI lint mode](config-cli-lint-mode.md)

</div>

## Going further

- [Flavors](flavors.md): smaller Docker images with only the linters of your languages
- [Reporters](reporters.md): pull request comments, SARIF, console and file reports
- [Plugins](plugins.md): add your own linters
- [LLM Advisor](llm-advisor.md): AI suggestions to fix the errors
- [Observability](observability.md): send the results of each run to your dashboards
