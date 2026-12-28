# Create a MegaLinter plugin

Load this guide **only when the user explicitly asks to create or maintain a MegaLinter plugin** (a linter that MegaLinter does not embed, described by a YAML descriptor and loaded with `PLUGINS`). This is not part of a normal MegaLinter installation. To _use_ an existing plugin, add its URL to `PLUGINS`: this guide is not needed.

Do not confuse it with the MegaLinter _agent plugin_, which installs these skills in a coding agent.

Full documentation: <https://megalinter.io/beta/plugins/#create-your-own-plugin>

## Required version: MegaLinter v11 or beta

The plugins created with this guide need **MegaLinter v11 or later, or the beta**: v10 does not know `sarif_text_regex`, `sarif_unified_diff` nor `native_install`. Check the version of the repository using the plugin before anything else (`MEGALINTER_VERSION` in `.mega-linter.yml`, else the version in its CI file):

- **`beta`, `v11` or later**: continue
- **`v10` or older**: do not create the plugin yet. Ask the user to choose between an upgrade to v11 when it is released (`upgrade.md`), and the beta (`MEGALINTER_VERSION: beta`, and the `beta` tag in the CI file)
- **`latest`, or no version** (dedicated repository): continue with `beta` as long as v11 is not released

v11 is released when `npx mega-linter-runner@latest --version` prints `11` or more. In the commands below:

| Repository version               | `<runner>`                      | `<release>`                                  |
|:---------------------------------|:--------------------------------|:---------------------------------------------|
| `beta`, or v11 not released yet  | `npx mega-linter-runner@beta`   | `beta`                                       |
| `v11` or later, `latest` or none | `npx mega-linter-runner@latest` | the version of the repository, else `latest` |

## 1. Check that a plugin is needed

1. Look for the tool in the [linters list](https://megalinter.io/beta/all_linters/): when it is embedded, enable it instead.
2. Look for it in the [plugins catalog](https://megalinter.io/beta/plugins/): when a plugin exists, propose to use it, after the user read the risks listed on that page.
3. A rule that an embedded linter can check with its own configuration (custom rules of semgrep, eslint, pylint...) needs no plugin.

## 2. Choose the source and the hosting

Ask the user what the request does not say (a structured question when your platform has one).

**Source of the linter:**

- **Existing tool**: a published CLI. Read its official documentation, never guess: install command and latest exact version, lint command, configuration file and argument, fix argument, output format, SARIF support, exit codes, license, supported platforms.
- **Custom script**: rules of the user's own project. Write it in Python or Bash: both are in every MegaLinter image. It takes the files as arguments, prints one finding per line (`path:line: [rule] message`), and exits with `1` when it found something, `0` otherwise.

**Hosting:**

| Hosting       | `PLUGINS` value                                                          | Use it for                                                                                                      |
|:--------------|:-------------------------------------------------------------------------|:----------------------------------------------------------------------------------------------------------------|
| **Local**     | `file://mega-linter-plugin-<name>/<name>.megalinter-descriptor.yml`      | One repository. The natural choice for a custom script                                                          |
| **Published** | `https://.../mega-linter-plugin-<name>/<name>.megalinter-descriptor.yml` | Several repositories, or the public. Use the repository of the tool when the user owns it, else a dedicated one |

Always start local: a published plugin is the same files, pushed once they work.

## 3. Create the files

```text
mega-linter-plugin-<name>/
├── <name>.megalinter-descriptor.yml
├── <script>.py                          # custom script only
├── test.mega-linter.yml                 # configuration of the test runs
└── tests/
    ├── good/                            # files without any problem
    └── bad/                             # files with at least one problem
```

MegaLinter refuses a folder whose name does not start with `mega-linter-plugin-`, and a file whose name does not end with `.megalinter-descriptor.yml`.

The format is the one of the [embedded descriptors](https://github.com/oxsecurity/megalinter/tree/main/megalinter/descriptors), described by the [JSON schema](https://megalinter.io/beta/json-schemas/descriptor.html): read the one of a similar linter for the less common properties.

### Existing tool

```yaml
descriptor_id: RST_STYLE
descriptor_type: format # language, format, tooling_format or other
file_extensions:
  - ".rst"
linters:
  - linter_name: doc8
    linter_url: https://github.com/PyCQA/doc8
    linter_spdx_license: Apache-2.0
    linter_speed: 4 # 1 (slow) to 5 (fast)
    config_file_name: doc8.ini
    cli_config_arg_name: "--config"
    cli_lint_mode: list_of_files # file, list_of_files or project
    supported_cli_lint_modes:
      - file
      - list_of_files
    cli_lint_errors_count: regex_count
    cli_lint_errors_regex: "^.+?:[0-9]+: D[0-9]+ "
    can_output_sarif: true
    sarif_text_regex: "^(?P<path>.+?):(?P<line>[0-9]+): (?P<rule>D[0-9]+) (?P<message>.+)$"
    examples:
      - "doc8 myfile.rst"
      - "doc8 --config doc8.ini myfile.rst"
    install:
      dockerfile:
        - RUN python3 -m venv /venvs/doc8 && /venvs/doc8/bin/pip install --no-cache-dir doc8==1.1.2 && ln -sf /venvs/doc8/bin/doc8 /usr/local/bin/doc8
    native_install:
      method: pip
      packages:
        - doc8==1.1.2
      requires:
        - runtime: python
          version: ">=3.10"
      platforms:
        - linux/amd64
        - linux/arm64
        - darwin/amd64
        - darwin/arm64
        - windows/amd64
```

### Custom script

Same descriptor, with these differences: no `install`, and the script is an argument of its interpreter.

```yaml
descriptor_id: HOUSE
descriptor_type: other
file_extensions:
  - ".sql"
linters:
  - linter_name: house-rules
    name: HOUSE_RULES
    linter_url: https://github.com/my-org/my-repo
    cli_lint_mode: list_of_files
    cli_executable: python3
    cli_lint_extra_args:
      - mega-linter-plugin-house-rules/house_rules.py
    cli_lint_errors_count: regex_count
    cli_lint_errors_regex: "^.+?:[0-9]+: \\[[a-z-]+\\] "
    can_output_sarif: true
    sarif_text_regex: "^(?P<path>.+?):(?P<line>[0-9]+): \\[(?P<rule>[a-z-]+)\\] (?P<message>.+)$"
    examples:
      - "python3 mega-linter-plugin-house-rules/house_rules.py myfile.sql"
    native_install:
      method: runtime_provided
      requires:
        - runtime: python
          version: ">=3.10"
      platforms:
        - linux/amd64
        - linux/arm64
        - darwin/amd64
        - darwin/arm64
        - windows/amd64
```

The script path is relative to the linted repository, so this works for a local plugin only. A published plugin must download its script in `install`, at a fixed commit and with a checked `sha256sum`, or publish it as a package.

### Traps

- **To check every file, write `file_extensions: ["*"]`**. In `file` and `list_of_files` modes, the files come only from `file_extensions`, `file_names_regex` or `lint_all_other_linters_files`. `lint_all_files: true` gives **no file** to the linter, and the run is green without checking anything: use it only in `project` mode, where the tool finds the files itself. A `project` linter with neither `lint_all_files: true` nor one of these properties never runs. `lint_all_other_linters_files: true` gives the files of the other active linters, so none in the test runs of section 5, where the plugin is alone.
- **Only `install.dockerfile` is run**, each entry as a shell command, at every MegaLinter start. `install.pip`, `install.npm`, `install.apk`... are ignored.
- **No `ARG`, `FROM`, `COPY` or `ENV`**: only `RUN`. An `ARG` entry, common in the embedded descriptors, stops the whole MegaLinter run with `ARG: command not found`. Write the version in the command.
- **Pin exact versions** and verify downloads (`sha256sum -c`). Never pipe `curl` into a shell: the catalog reports it to the users as _Unverified install_.
- **Install Python tools in their own virtualenv**, as above: a plain `pip install` can change the packages MegaLinter itself runs on.
- **Flavors**: `python3` and `bash` are in every image, other runtimes (Node.js, Java, Go...) only in some flavors. Test with the flavor of the user.
- **Linter key**: `name`, or `<descriptor_id>_<linter_name>` in upper case. It must not exist in MegaLinter, and neither must the descriptor file name. Adding a linter to an existing `descriptor_id`, like `PYTHON`, is allowed.
- **Native mode never runs the install commands of plugins**, and ignores `PLUGINS` unless the user trusts the repository, with `--trust-repo-commands` or an approval stored by `--always-approve-repo` (`--approve-repo` does not load them). The user decides: never pass these options on your own initiative. `native_install` is still a requirement: list each of the 5 platforms in `platforms`, or in `unsupported` with the reason.

### SARIF

Use the first one that fits:

1. The tool outputs SARIF: `can_output_sarif: true` with `cli_sarif_args` (`{{SARIF_OUTPUT_FILE}}` is replaced by the output file), and `cli_lint_errors_count: sarif`.
2. One finding per line of text: `can_output_sarif: true` with `sarif_text_regex`, named groups `path` (required), `line`, `column`, `rule`, `severity`, `message`.
3. A formatter printing a diff: `can_output_sarif: true` with `sarif_unified_diff: true`.

## 4. Validate the descriptor

```bash
<runner> --check-plugin mega-linter-plugin-<name>/<name>.megalinter-descriptor.yml
```

It runs the checks of the plugins catalog on the local file (or on an `https://` URL), without Docker. It needs `uv`. Add `--json` for a machine-readable result.

- `[error]` and `[required]`: fix all of them, each message says how. The command exits with `1` until the plugin is `ok`
- `[install]`: pin the version or verify the download
- `[recommended]`: fill the properties that exist for the tool, and never invent a URL

If the command is not available (Intel Mac, no `uv`), check the descriptor against the JSON schema with `pipx run check-jsonschema --schemafile https://raw.githubusercontent.com/oxsecurity/megalinter/main/megalinter/descriptors/schemas/megalinter-descriptor.jsonschema.json <descriptor>`, then go through the [requirements checked by MegaLinter](https://megalinter.io/beta/plugins/#requirements-checked-by-megalinter) yourself.

## 5. Test it with MegaLinter

A valid descriptor is not a working plugin: always run it. It needs a container engine (see `container-engine.md` of the `megalinter-check` skill). Without one, tell the user that the plugin is **not tested**, and do not publish it.

`mega-linter-plugin-<name>/test.mega-linter.yml` runs only the plugin, without the configuration of the repository:

```yaml
PLUGINS:
  - file://mega-linter-plugin-<name>/<name>.megalinter-descriptor.yml
ENABLE_LINTERS:
  - <LINTER_KEY>
SARIF_REPORTER: true
FLAVOR_SUGGESTIONS: false
```

From the root of the repository, run it on the good files, then on the bad files (replace both `good` by `bad`):

```bash
<runner> --release <release> --flavor ci_light --remove-container \
  -e "MEGALINTER_CONFIG=mega-linter-plugin-<name>/test.mega-linter.yml" \
  -e "FILTER_REGEX_INCLUDE=mega-linter-plugin-<name>/tests/good/" \
  -e "REPORT_OUTPUT_FOLDER=/tmp/lint/megalinter-reports/good"
```

`ci_light` is the smallest image: use another flavor when the tool needs a runtime it does not have. The plugin works when all of these are true:

- **Good files**: exit code `0`, and the linter is in the summary with at least 1 file. A linter missing from the summary, or `has no file to lint` in the log, means that nothing was checked: check `file_extensions` and the linter key
- **Bad files**: exit code `1`, with the **expected number of errors**. Any other number means that `cli_lint_errors_regex` is wrong
- `megalinter-reports/bad/megalinter-report.sarif` has one result per finding, with its file, line and rule
- No `Unable to get version` in the log: set `cli_version_arg_name` when the tool does not know `--version`

When an install command fails, its output is in the log. Add `-e LOG_LEVEL=DEBUG` to display each command.

## 6. Enable it in the repository

```yaml
PLUGINS:
  - file://mega-linter-plugin-<name>/<name>.megalinter-descriptor.yml
# The bad test files of the plugin contain errors on purpose
<LINTER_KEY>_FILTER_REGEX_EXCLUDE: "/tests/bad/"
```

- **Leave `ENABLE_LINTERS` as it is**: when it is not set, do not add it, since listing only the plugin turns all the other linters off. When it is already set, add the key of the plugin to it.
- When other linters report the bad test files, exclude the folder with `FILTER_REGEX_EXCLUDE` instead.

A local plugin is finished here.

## 7. Publish it

Ask the user before creating a repository and before each push.

1. Push the `mega-linter-plugin-<name>/` folder to a **public** repository with a license. For a dedicated repository, confirm its owner and name (`mega-linter-plugin-<name>`) first.
2. Add to its README what the linter checks, the `PLUGINS` example, and that it needs MegaLinter v11 or the beta.
3. Give the user the URL **pinned to a commit**. A branch URL lets the plugin change without its users knowing, and MegaLinter logs a warning:

   ```yaml
   PLUGINS:
     - https://raw.githubusercontent.com/<owner>/<repo>/<commit sha>/mega-linter-plugin-<name>/<name>.megalinter-descriptor.yml
   ```

4. Run `--check-plugin` on this URL, then the bad files test of section 5 again with it in `test.mega-linter.yml`.

## 8. Propose it for the catalog

Optional, for a published plugin useful to others. Ask the user first: the pull request is public, in their name.

Fork [oxsecurity/megalinter](https://github.com/oxsecurity/megalinter), and add an entry at the end of `.automation/plugins.yml`:

```yaml
  # <name>
  - name: <name>
    category: code_quality # security, code_quality, formats, infrastructure, ai or other
    description: <one sentence: what it checks, on which files> (<LINTER_KEY>)
    docUrl: https://github.com/<owner>/<repo>
    pluginUrl: https://raw.githubusercontent.com/<owner>/<repo>/<ref>/mega-linter-plugin-<name>/<name>.megalinter-descriptor.yml
    author: "[<Author name>](https://github.com/<owner>)"
```

- `<ref>`: a commit or a version tag needs a new pull request at each update. A branch follows the updates, and the page of the plugin then shows _Moving URL_ to its users.
- Change only this file: the documentation pages are generated.
- In the pull request, say what was tested, and what was not (native mode, for example).
- The **Check plugins catalog** job fails when the descriptor is unreachable or its URL breaks the rules, and lists the missing properties as annotations: fix them in the plugin.

## 9. Maintenance

To update the tool, change its version in both `install` and `native_install`, run sections 4 and 5 again, push, then give the users the new pinned URL.
