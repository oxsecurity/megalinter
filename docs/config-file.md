---
title: MegaLinter configuration file
description: Use config file with auto-completion to customize MegaLinter behaviour
---
<!-- markdownlint-disable MD013 -->

# .mega-linter.yml file

MegaLinter configuration variables are defined in a **.mega-linter.yml** file at the root of the repository or with **environment variables**.
You can see an example config file in this repo: [**.mega-linter.yml**](https://github.com/oxsecurity/megalinter/blob/main/.mega-linter.yml).

Configuration is assisted with autocompletion and validation in most commonly used IDEs, thanks to the [JSON schema](https://megalinter.io/json-schemas/configuration.html) stored on [schemastore.org](https://www.schemastore.org/).

- VS Code: You need an extension like [Red Hat YAML](https://marketplace.visualstudio.com/items?itemName=redhat.vscode-yaml).
- IntelliJ IDEA family: Autocompletion is supported natively.

You can also define variables as environment variables.
- If a variable exists in both ENV and the `.mega-linter.yml` file, priority is given to the ENV variable.

![Assisted configuration](https://github.com/oxsecurity/megalinter/raw/main/docs/assets/images/assisted-configuration.gif)

## Extend another configuration file

Use `EXTENDS` to share one configuration between repositories, with a single value or a list:

```yaml
EXTENDS:
  - https://example.com/shared/.mega-linter.yml
  - .config/local.mega-linter.yml
```

Where MegaLinter reads an item of `EXTENDS` depends on the file that contains it:

| Item                                 | In a local config, or in an environment variable | In a remote config                                            |
|--------------------------------------|--------------------------------------------------|---------------------------------------------------------------|
| URL (`https://...`)                  | Downloaded from this URL                         | Downloaded from this URL                                      |
| Relative path (`base/common.yml`...) | Read from the root of the workspace              | Downloaded from the same server, next to the file that has it |

For example, if `https://example.com/shared/.mega-linter.yml` contains `EXTENDS: base/common.yml`, MegaLinter downloads `https://example.com/shared/base/common.yml`. It works the same way when the remote config is the one set in `MEGALINTER_CONFIG`, and at any level of nesting.

- The query string of the parent URL is not kept (`?ref=main`, `?token=...`): if your server needs one, write the full URL in `EXTENDS`
- A remote config can not read a file of the workspace. To add a file of the analyzed repository to a remote configuration, list both in the `EXTENDS` of its `.mega-linter.yml`, or if you use a remote `MEGALINTER_CONFIG`, set `EXTENDS` in the environment of the job: it replaces the `EXTENDS` of the remote config
- Resolved URLs follow the same rules as the others, see [Remote configuration fetches](config-variables-security.md#remote-configuration-fetches)
