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

## Environment of the MegaLinter process

MegaLinter and the linters run as the same user. In the Docker image, MegaLinter also prevents the linters from reading the variables **of its own process**, which keeps the original values:

- The entrypoint is replaced by MegaLinter, so no shell of the image keeps them during the run
- MegaLinter declares its process as not readable by the other processes (`PR_SET_DUMPABLE` of Linux). Only a process with the `SYS_PTRACE` capability can still read it: containers do not have it by default

This protection has limits. The original values remain readable from:

- **A container with more rights**: `--privileged`, or `--cap-add SYS_PTRACE`
- **The Docker socket**: with `-v /var/run/docker.sock:/var/run/docker.sock`, a linter can ask Docker for the variables of the container. **GitHub Actions always mounts it** in Docker actions, such as the one of MegaLinter. Elsewhere, mount it only if a linter you use needs it
- **The shell that starts MegaLinter in the container**: when a job runs `/entrypoint.sh` in its script (Jenkins, Bitbucket Pipelines, Concourse, some GitLab CI setups), the shell of the job has its variables. `docker run --init` also adds a process that has them
- **The commands that receive them**, while they run: `git` commands of MegaLinter, `PRE_COMMANDS` or `POST_COMMANDS` with `secured_env: false`, and linters with `(linter-key)_UNSECURED_ENV_VARIABLES`, as the other linters run at the same time
- **The files that the linters can change**: a malicious linter can change a file that MegaLinter loads or runs later with the original values, such as its Python modules in the container (when it runs as `root`, the default) or the git configuration of the repository
- **The SSH mode** (`MEGALINTER_SSH=true`): the entrypoint keeps running with its variables, and also writes them in `/tmp/ml-env-vars`, which the linters can read
- **[Native mode](install-native.md)**: your shell and `mega-linter-runner` run as the same user as the linters
- **[MegaLinter Server](#isolate-the-worker)**: the worker must not have secrets in its environment

In these cases, give the job only the secrets it needs, with the smallest permissions and lifetime.

### Python modules of the repository

In the Docker image, the Python process of MegaLinter loads **only its own modules**: a file of the repository named like one of them (`yaml.py`, for example) is not loaded by MegaLinter, even when the job starts in the folder of the repository. For this reason, this process ignores `PYTHONPATH`, the other `PYTHON*` variables, and the packages installed with `pip install --user`. The linters still use them.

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

### Names and web sites allowed to call the API

A web page opened on a machine that can reach the API must not be able to use it. The API refuses:

- With a `400` error, the requests sent to **another name than `localhost`**. IP addresses are accepted
- With a `403` error, the requests that start an analysis or send a file **from a page of another web site**. Requests that do not come from a browser (`curl`, a backend...) are not concerned

If you call the API by another name (reverse proxy, service name of Docker Compose or Kubernetes), or from your own web application, set these variables in the environment of the **API**:

| Variable                            | Value                                                                                                                                                                                    |
|-------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `MEGALINTER_SERVER_ALLOWED_HOSTS`   | Names received in the `Host` header, without port nor wildcard, separated by commas. Ex: `lint.example.com,megalinter_server_api`                                                        |
| `MEGALINTER_SERVER_ALLOWED_ORIGINS` | Origins of the web applications that can call the API and read its answers (CORS), with their scheme and port, separated by commas. Ex: `https://lint.example.com,http://localhost:3000` |

- A reverse proxy can send the name of the API service instead of the public name (`proxy_pass` of nginx does, for example): list the one that the API receives. It is written in the log when a request is refused
- `*` allows every name or every web site: use it only if the API can not be reached without authentication

### Isolate the worker

The worker runs linters on files that you did not write. **Linter configuration files can be code**: `eslint.config.js`, for example, is a JavaScript program that ESLint runs, and other linters load plugins or scripts named in their configuration. Run the worker as an isolated component:

- **No secrets** in its environment, its files or its volumes
- **Restricted outgoing network**: only what the linters, the reporters and the repositories to clone need
- **API reachable only by trusted callers**
- No access to the Docker socket, nor to folders of the host other than the uploaded files

The analyses handled by the same worker share its files: the code run by one of them can read what the others are analyzing (`MEGALINTER_SERVER_WORKER_POOL`), and leave files for the next ones. If you receive sources from **users who do not trust each other**, use **one disposable container for each analysis**: a worker that stops after one job, in a container that is removed then created again by your orchestrator (ex: a Kubernetes `Job`):

```bash
docker run --rm --network <network-of-redis> -e MEGALINTER_SERVER=true --entrypoint rq \
  ghcr.io/oxsecurity/megalinter-worker-security:latest \
  worker --max-jobs 1 --url redis://megalinter_server_redis:6379 megalinter:queue:requests
```

- Add the other variables of your worker, and a limit of memory, CPU and disk
- Mount the folder of the uploaded files only if you use `/upload-file`: the uploads that wait for their analysis are in it, so the running analysis can read them. Prefer `repositoryUrl`, or one server for each customer

### Files kept on the server

- **Sources and reports are deleted** at the end of each analysis, even when it fails. To keep the reports, receive them with a webhook or Redis, or set `REPORT_OUTPUT_FOLDER` in the environment of the worker to a folder outside of the sources (shared by all the analyses)
- **An upload is deleted when its analysis starts**: upload the files again to analyze them again
- An upload that is never analyzed is deleted after 24 hours. So are the sources left by an analysis whose process was killed, when the worker starts another one
- **Redis keeps the requests**, with their `snippet`: a few minutes after a successful analysis, 24 hours after a failed one
- `.zip` archives must use the standard compression (deflate): the other ones are refused (error `uploadedArchiveRefused`)

These variables change it. Set them in the environment of **both the API and the worker**:

| Variable                                         | Default  | Description                                                                                                                              |
|--------------------------------------------------|----------|------------------------------------------------------------------------------------------------------------------------------------------|
| `MEGALINTER_SERVER_UPLOAD_KEEP_AFTER_ANALYSIS`   | `false`  | `true` to analyze the same upload several times, until the end of its lifetime. The other analyses can read it in the meantime           |
| `MEGALINTER_SERVER_UPLOAD_LIFETIME_SECONDS`      | `86400`  | Lifetime of an upload. It must be longer than the time an analysis can wait in the queue. `0` to never delete the ones that are not used |
| `MEGALINTER_SERVER_UPLOAD_MAX_SIZE_MB`           | `1024`   | Maximum size of a request, file included: larger ones get a `413` error                                                                  |
| `MEGALINTER_SERVER_UPLOAD_MAX_EXTRACTED_SIZE_MB` | `4096`   | Maximum size of the content of a `.zip` archive (error `uploadedArchiveRefused`)                                                         |
| `MEGALINTER_SERVER_UPLOAD_MAX_FILES`             | `200000` | Maximum number of files and folders in a `.zip` archive (error `uploadedArchiveRefused`)                                                 |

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
