---
title: Configure environment variables security with MegaLinter
description: Hide from linter executables the environment variables that can contain secrets
---
<!-- markdownlint-disable MD013 -->

# Environment variables security

## Secured env variables

MegaLinter runs in a Docker image and calls the linters via the command line to gather their results.

If you run it from your **CI/CD pipelines**, the Docker image may have **access to your environment variables, which can contain secrets** defined in CI/CD variables.

As it can be complicated to fully trust the authors of all open-source linters, **MegaLinter removes variables from the environment used to call linters**.

Thanks to this feature, you only need to [trust MegaLinter and its internal Python dependencies](https://github.com/oxsecurity/megalinter/blob/main/pyproject.toml); there is no need to trust all the linters that are used.

You can add secured variables to the default list using the configuration property `SECURED_ENV_VARIABLES` in `.mega-linter.yml` or as an environment variable (priority is given to ENV variables over the `.mega-linter.yml` property).

Values can be:

- String (ex: `MY_SECRET_VAR`)
- Regular Expression (ex: `(MY.*VAR)`), between parentheses

Names are compared **without case**: `MY_SECRET_VAR` also hides `my_secret_var`. To make a regular expression case-sensitive, write it `(?-i:MY.*VAR)`.

Environment variables are secured for each command line called (linters, plugins, SARIF formatter, etc.) except for [PRE_COMMANDS](config-precommands.md), and only if you define `secured_env: false` in the command.

## Secured configuration examples

- Example of adding extra secured variables in `.mega-linter.yml`:

```yaml
SECURED_ENV_VARIABLES:
  - MY_SECRET_TOKEN
  - ANOTHER_VAR_CONTAINING_SENSITIVE_DATA
  - OX_API_KEY
  - (MY.*VAR)  # Regex format
```

- Example of adding extra secured variables in CI variables, so they cannot be overridden in `.mega-linter.yml`:

```shell
SECURED_ENV_VARIABLES=MY_SECRET_TOKEN,ANOTHER_VAR_CONTAINING_SENSITIVE_DATA,OX_API_KEY
```

## Default secured variables

If you override `SECURED_ENV_VARIABLES_DEFAULT`, it replaces the default list, so it's better to only define `SECURED_ENV_VARIABLES` to add items to the default list.

SECURED_ENV_VARIABLES_DEFAULT contains exact names and (regular expressions) matching patterns for commonly used sensitive environment variables:

- `(^|_)(PAT)($|_)`
- `SYSTEM_ACCESSTOKEN`
- `(^|_)(USERNAME)($|_)`
- `(^|_)(PASS|PWD)($|_)`
- `(PASSWORD|PASSWD|PASSPHRASE|SSHPASS)`
- `(APIKEY|ACCESSKEY|PRIVATEKEY|SECRETKEY|ACCESSTOKEN|AUTHTOKEN)`
- `(^|_)(TOKEN|ID_TOKEN|ACCESS_TOKEN|REFRESH_TOKEN|BEARER|JWT)($|_)`
- `(^|_)(SECRET|SECRETS)($|_)`
- `(^|_)(CREDENTIAL|CREDENTIALS|CREDS)($|_(?!(FILE|PATH|DIR)))`
- `(^|_)(API_KEY|APP_KEY|CLIENT_ID|CLIENT_SECRET|CLIENT_KEY|SECRET_KEY|ACCESS_KEY|ACCESS_KEY_ID|PRIVATE_KEY|SSH_KEY|SIGNING_KEY|ENCRYPTION_KEY|LICENSE_KEY|DEPLOY_KEY)($|_)`
- `((?<!PUBLIC)(?<!PUBLISHABLE)(?<!PROJECT)(?<!CACHE)(?<!HOST)(?<!ISSUE)(?<!OBJECT)(?<!PARTITION)(?<!PLAN)(?<!SORT)_KEY$)`
- `(^|_)(AUTH|AUTHORIZATION)($|_)`
- `(^|_)(CERT|CERTIFICATE|CA_BUNDLE|KUBECONFIG|KUBE_CONFIG|PUBLISH_PROFILE)($|_)`
- `(^|_)(CONNECTION_STRING|CONNECTIONSTRINGS?|DSN)($|_)`
- `(^|_)(DATABASE|DB|MONGO|MONGODB|REDIS|POSTGRES|POSTGRESQL|MYSQL|MARIADB|AMQP|RABBITMQ)_(URL|URI)($|_)`
- `(GOOGLE_APPLICATION_CREDENTIALS)`
- `((GCP|GOOGLE)_SERVICE_ACCOUNT.*)`
- `(SFDX_CLIENT_ID_.*)`
- `(SFDX_CLIENT_KEY_.*)`
- `(^|_)(SLACK|DISCORD|TEAMS|WEBHOOK)(_REPORTER)?_URL($|_)`
- `SONAR_LOGIN`
- `VAULT_ROLE_ID`
- `CI_REPOSITORY_URL`

This compact list is intentionally pattern-based: variables such as `GITHUB_TOKEN`, `CI_JOB_TOKEN`, `NPM_TOKEN`, `GIT_AUTHORIZATION_BEARER`, `AWS_SECRET_ACCESS_KEY`, `AZURE_CLIENT_SECRET`, `OPENAI_API_KEY`, `DOCKER_PASSWORD`, `SMTP_PASSWORD`, `AZURE_PAT`, and `PAT_GITHUB_COM` are hidden through these broader matchers.

Names ending with `_KEY` are hidden, except the ones that are public or identify something, such as `GPG_PUBLIC_KEY`, `SONAR_PROJECT_KEY` or `CACHE_KEY`.

### Credentials in values

A variable is also hidden, **whatever its name**, when its value contains:

- A URL with credentials, such as `https://user:<password>@example.com` or `postgres://user:<password>@db/app`
- A private key (`-----BEGIN ... PRIVATE KEY-----`)

Variables giving **access to the network** are still sent to the linters with their credentials, as they can not work without them, but they are hidden in the logs:

- Proxies: names ending with `PROXY`, such as `HTTPS_PROXY` or `GOPROXY`
- Indexes of packages: names ending with `_INDEX`, `_INDEX_URL`, `_FIND_LINKS`, `_REGISTRY` or `_MIRROR`, such as `PIP_INDEX_URL`
- Settings of git: names starting with `GIT_CONFIG_`

If you override `SECURED_ENV_VARIABLES_DEFAULT`, the values are not checked for the linters anymore, only for the logs.

### Logs and reports

The same variables are hidden in the log displayed with `LOG_LEVEL: DEBUG`, and the ones whose value contains an `Authorization:` header, such as `GIT_CONFIG_VALUE_0`.

The [JSON report](reporters/JsonReporter.md) never contains the environment of the linters, nor the settings of the other reporters (URLs, keys). When it is detailed (`JSON_REPORTER_OUTPUT_DETAIL: detailed` or `LOG_LEVEL: DEBUG`), the values of the hidden variables are also replaced in its texts, if they have at least 20 characters, or 8 with a digit.

## Security boundaries and threat model

When a linter or plugin command is executed, MegaLinter builds a child-process environment where matched sensitive variables are replaced with `HIDDEN_BY_MEGALINTER`.

This means:

- The original value of a matched environment variable is not accessible from that environment variable entry in the child process.

This does not mean full sandboxing. A malicious dependency can still attempt to collect secrets from other channels, such as:

- Unmatched variables (for example after custom overrides of `SECURED_ENV_VARIABLES_DEFAULT`)
- Variables explicitly unhidden with `(linter-key)_UNSECURED_ENV_VARIABLES`
- Files mounted in the workspace, command arguments, or generated config files
- External credential sources (cloud metadata services, secret managers, network endpoints)

To maximize protection:

- Keep `SECURED_ENV_VARIABLES_DEFAULT` unchanged when possible
- Add your project-specific patterns with `SECURED_ENV_VARIABLES`
- Minimize extra credentials exposed to the MegaLinter runtime

Example (compromised dependency scenario):

- If a linter dependency (for example `axios`) is compromised and executes malicious code, it can read the environment passed to that linter process.
- In that environment, matched variables are already replaced by `HIDDEN_BY_MEGALINTER`.
- So reading `GITHUB_TOKEN`, `NPM_TOKEN`, `OPENAI_API_KEY`, or `AWS_SECRET_ACCESS_KEY` from the process environment returns `HIDDEN_BY_MEGALINTER`, not the original secret value.
- The same attack could still try to obtain secrets from other channels listed above (files, arguments, external services, etc.).

## Remote configuration fetches

MegaLinter downloads configuration from the URLs given in:

- `LINTER_RULES_PATH` and `<LINTER>_RULES_PATH`: linter configuration and ignore files
- `EXTENDS`: shared MegaLinter configuration
- `PLUGINS`: plugin descriptors

To keep a configuration file from reaching internal services (cloud metadata endpoints, internal admin APIs...), MegaLinter refuses to download from an address that is not public:

- Loopback, private, link-local (`169.254.169.254` included), carrier-grade NAT, multicast and unspecified addresses are refused, in IPv4 and IPv6
- The check applies to the host name, to every redirect, and to the address actually connected to
- A refused linter rules download is reported as a warning, and MegaLinter falls back to the configuration of the repository, then to its default one. A refused `EXTENDS` or `PLUGINS` download stops the run, as any other failed download of them

If this configuration is hosted on an internal server, set `REMOTE_CONFIG_ALLOW_PRIVATE_HOSTS=true` in the **environment** of the job. The variable is ignored in `.mega-linter.yml`, which belongs to the analyzed repository and can not allow it for itself.

In [native mode](install-native.md), the analyzed repository is not trusted unless you pass `--trust-repo-commands` or [`--always-approve-repo`](install-native.md#always-approve-a-repository):

- Its remote `LINTER_RULES_PATH`, `EXTENDS` and `PLUGINS` are ignored (a `LINTER_RULES_PATH` set in the environment is used)
- The linter configuration and ignore files it chooses outside of the repository are ignored
- The servers it declares in its configuration (variables ending with `_URL`, `URI`, `_HOST`, `_SITE`, `_ENDPOINT` or `_API_BASE`, such as `OPENAI_BASE_URL`, `API_REPORTER_URL`, `JIRA_URL` or `SYSTEM_COLLECTIONURI`) are ignored, so that it can not send the credentials of your environment to a server of its choice. Set them in the environment instead
- The `<LINTER>_CLI_EXECUTABLE` it declares are ignored, so that it can not replace a linter by another program. Set them in the environment instead

### Settings acting on your machine

For the same reason, native mode ignores these settings when they come from the configuration of the analyzed repository, and displays a warning naming them. Set them in the environment instead:

- `MEGALINTER_HOME` and `NATIVE_INSTALL_RUNTIMES`: where linters are installed, and whether runtimes are installed without asking
- `NATIVE_ENV_ALLOWLIST`, `<LINTER>_UNSECURED_ENV_VARIABLES`, `TERRAFORM_TFLINT_SECURED_ENV` and `SECURED_ENV_VARIABLES_DEFAULT`: which variables of your environment the linters receive (`SECURED_ENV_VARIABLES`, which only hides more of them, is still used)
- System variables: `PATH`, `HOME`, `JAVA_HOME`, `PERL5LIB`, `HTTPS_PROXY`, `SSL_CERT_FILE`...
- Variables making programs load other code: `LD_PRELOAD`, `NODE_OPTIONS`, `PYTHONPATH`, `BASH_ENV`, `JAVA_TOOL_OPTIONS`...
- `GITLAB_CUSTOM_CERTIFICATE` and `GITLAB_CERTIFICATE_PATH`
- `DEFAULT_WORKSPACE`, `GITHUB_WORKSPACE`, `GITHUB_OUTPUT` and `GITHUB_STEP_SUMMARY`
- `BITBUCKET_BRANCH` and `SYSTEM_PULLREQUEST_SOURCEBRANCH`: the branch where the fixes are pushed
- `BITBUCKET_COMMIT` and `SYSTEM_PULLREQUEST_SOURCECOMMITID`: the commit the pushed fixes are applied to
- `SYSTEM_PULLREQUEST_ISFORK`: fixes are not pushed when the pull request comes from a fork
- `REPORT_OUTPUT_FOLDER`, when it is not a subfolder of the workspace, or is in a `.git` folder
- `LOG_FILE` and the file names and subfolders of the reporters, when they leave the report folder or name a `.git` folder

MegaLinter also stops when the report folder is inside the repository and contains (or is) a symbolic link leading outside of it.

!!! warning

    `.mega-linter.yml` is **trusted input** when MegaLinter runs in Docker: it can run commands (`PRE_COMMANDS`), load plugins and extend remote configurations. If you lint pull requests from untrusted authors, do not give the job secrets or access to an internal network.

## Unhide variables for linters

You can configure exceptions for a specific linter by defining `(linter-key)_UNSECURED_ENV_VARIABLES`.

Variable names in this list won't be hidden from the linter commands.

```yaml
TERRAFORM_TFLINT_UNSECURED_ENV_VARIABLES:
  - GITHUB_TOKEN # Can contain string only, not regex
```

Names are compared without case. Use it too for a variable hidden by mistake, because its name or its value looks like a secret.

In [native mode](install-native.md), define it in the environment: it is [ignored in `.mega-linter.yml`](#settings-acting-on-your-machine) unless you trust the repository.

## MegaLinter Server

MegaLinter Server (folder [`server`](https://github.com/oxsecurity/megalinter/tree/main/server) of the repository) is an API that lints repositories, files and snippets on request. Host it with these rules in mind:

- **The API has no authentication**: anyone who can reach it can start analyses. Keep it behind a reverse proxy, or another component, that authenticates its callers. The `docker-compose.yml` file publishes the API and Redis on `127.0.0.1` only
- `repositoryUrl` and `webHookUrl` must be `http` or `https` URLs of **public hosts**. Other URLs are refused with a `400` error, and checked again by the worker (error `requestUrlRefused`)
- **Redirects are not followed**: use the final URL of the repository (with `.git` at the end on GitLab) and of the webhook
- **Git LFS files are not downloaded**: they stay pointers, as the repository chooses the server they come from
- `WEBHOOK_REPORTER_BEARER_TOKEN` is sent only to the `WEBHOOK_REPORTER_URL` of the environment, never to the `webHookUrl` of a request. To authenticate the calls to your own webhook, use a secret in its URL
- The linters also run on the submitted files, and some of them open the links they contain. **Restrict the outgoing network of the worker** (firewall, network policy) if it can reach internal services

### Isolate the worker

The worker runs linters on files that you did not write. **Linter configuration files can be code**: `eslint.config.js`, for example, is a JavaScript program that ESLint runs, and other linters load plugins or scripts named in their configuration. Run the worker as an isolated component:

- **No secrets** in its environment, its files or its volumes
- **Restricted outgoing network**: only what the linters, the reporters and the repositories to clone need
- **API reachable only by trusted callers**
- No access to the Docker socket, nor to folders of the host other than the uploaded files

### Configuration of the analyzed files

The `.mega-linter.yml` of the analyzed files can choose the linters, the files and the severity of the errors. These settings are ignored when they come from it, and named in the log of the worker:

- **Arguments of the linters**: `<LINTER_KEY>_ARGUMENTS`, `<LINTER_KEY>_COMMAND_REMOVE_ARGUMENTS`, `TERRAFORM_TOFU_VALIDATE_INIT_ARGUMENTS`, `REPOSITORY_SEMGREP_RULESETS`, the `_DB_REPOSITORIES` of trivy, and the `_PR_SOURCE_SHA` and `_PR_TARGET_SHA` of betterleaks
- **Variables that are not in the [configuration of MegaLinter](configuration.md)**, as the linters would receive them as environment variables. The ones of your plugins are among them
- `PRE_COMMANDS`, `POST_COMMANDS`, `PLUGINS`, remote `EXTENDS` and rules files, `<LINTER_KEY>_CLI_EXECUTABLE`, server URLs, and the [settings acting on the machine](#settings-acting-on-your-machine)

To use these settings:

- Set them in the **environment of the worker**: they apply to every analysis
- Or set `NATIVE_TRUST_REPO_COMMANDS=true` in this environment, only if you **fully trust everything that is submitted**: all the settings above are then read from the analyzed files

A configuration file named by `MEGALINTER_CONFIG` follows the same rules as the `.mega-linter.yml` of the analyzed files.

### Uploaded files

Files sent with `/upload-file`, alone or in a `.zip` archive, are analyzed as plain files, not as a git repository:

- The **git folders of the archive are ignored** (`.git`, at any level, and folders laid out as a bare repository)
- **All the files are analyzed**, except the ones excluded by the configuration: `.gitignore` files are not used by MegaLinter to select them, and `VALIDATE_ALL_CODEBASE: false` has no effect. Leave the files you do not want to analyze out of the archive
- Linters that need a git repository, such as `REPOSITORY_GIT_DIFF`, are skipped
- **Files fixed by the linters are not detected**, as git lists them: with `APPLY_FIXES`, they are not counted as fixed nor copied to the reports, and `FAIL_IF_UPDATED_SOURCES: true` has no effect

To analyze only the files tracked by git, use `repositoryUrl`.

### Allow internal hosts

If your Git server or your webhook is on a private network, list its host names in `MEGALINTER_SERVER_ALLOWED_PRIVATE_HOSTS`, in the environment of **both the API and the worker**:

```yaml
environment:
  - MEGALINTER_SERVER_ALLOWED_PRIVATE_HOSTS=git.example.internal,hooks.example.internal
```

- The names are compared exactly, without port nor wildcard. An IP address can be listed too
- Every caller of the API can then use these hosts, on any port: list only the ones you need
- If the server reaches the internet through a proxy and can not resolve public names itself, list the public hosts you use (such as `github.com`) too. With a proxy, the final address is chosen by the proxy: its own rules must block internal services
