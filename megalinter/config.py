#!/usr/bin/env python3
import functools
import http.client
import json
import logging
import os
import re
import shlex
import tempfile
import time
from urllib.parse import urljoin, urlsplit

import yaml
from megalinter import remote_fetch
from megalinter.native.host_env import is_machine_env_name


# Wrong configuration or failing command of the user: the message is enough to fix it,
# so it is displayed without the traceback of a crash
class ConfigurationError(ValueError):
    pass


RUN_CONFIGS = {}  # type: ignore[var-annotated]
SKIP_DELETE_CONFIG = False
_ENV_CACHE = None  # Cached copy of os.environ to avoid repeated copies
PRIVATE_HOSTS_VARIABLE = "REMOTE_CONFIG_ALLOW_PRIVATE_HOSTS"
# Variables naming a server MegaLinter sends data or credentials to
# (SYSTEM_COLLECTIONURI of Azure Pipelines has no underscore before URI,
# OPENAI_API_BASE is the legacy name of OPENAI_BASE_URL)
ENDPOINT_VARIABLE_REGEX = re.compile(r"(_URL|URI|_HOST|_SITE|_ENDPOINT|_API_BASE)$")
EXECUTABLE_VARIABLE_REGEX = re.compile(r"_CLI_EXECUTABLE$")
# Variables acting on the machine that runs MegaLinter: where the installed linters are read
# from, which secrets the linters receive, which folders are used
HOST_VARIABLES = frozenset(
    [
        # Branch the updated sources reporter commits and pushes the fixes to
        "BITBUCKET_BRANCH",
        "SYSTEM_PULLREQUEST_SOURCEBRANCH",
        # Commit of this branch the fixes are applied to
        "BITBUCKET_COMMIT",
        "SYSTEM_PULLREQUEST_SOURCECOMMITID",
        # Prevents this push when the pull request comes from a fork
        "SYSTEM_PULLREQUEST_ISFORK",
        "DEFAULT_WORKSPACE",
        "GITHUB_OUTPUT",
        # Where the GitHub reporters publish with the token of the environment
        "GITHUB_REF",
        "GITHUB_REPOSITORY",
        "GITHUB_SHA",
        "GITHUB_STEP_SUMMARY",
        "GITHUB_WORKSPACE",
        # Installed in the certificates of the machine by the GitLab comment reporter
        "GITLAB_CERTIFICATE_PATH",
        "GITLAB_CUSTOM_CERTIFICATE",
        "MEGALINTER_HOME",
        "MEGALINTER_NATIVE",
        "NATIVE_ENV_ALLOWLIST",
        "NATIVE_INSTALL_RUNTIMES",
        "SECURED_ENV_VARIABLES_DEFAULT",
    ]
)
HOST_VARIABLE_REGEX = re.compile(r"(_UNSECURED_ENV_VARIABLES|_SECURED_ENV)$")
# Server mode only. Variables whose value becomes arguments of a linter, or of a command it
# needs: arguments added or removed, rules and databases to download, git revisions
LINTER_ARGUMENTS_VARIABLE_REGEX = re.compile(
    r"(_ARGUMENTS|_RULESETS|_DB_REPOSITORIES|_PR_(SOURCE|TARGET)_SHA)$"
)
# Variables of MegaLinter that are not in the JSON schema of its configuration
UNLISTED_VARIABLE_REGEX = re.compile(
    r"^(VALIDATE_[A-Z0-9_]+|JSON_REPORTER_FILE_NAME|TAP_REPORTER_OUTPUT_DETAIL"
    r"|SARIF_REPORTER_NORMALIZE_LINTERS_OUTPUT)$"
)
# Same thing for the variables of a descriptor or of a linter, whose key is before the suffix
UNLISTED_LINTER_VARIABLE_REGEX = re.compile(
    r"^([A-Z0-9_]+)_(CONFIG_FILE|DISABLE_ERRORS|FILE_EXTENSIONS|FILE_NAME"
    r"|FILE_NAMES_REGEX|IGNORE_FILE|RULES_PATH)$"
)
REPORT_FOLDER_VARIABLES = ("REPORT_OUTPUT_FOLDER", "OUTPUT_FOLDER")
# Files and folders written inside the report folder
REPORT_PATH_VARIABLE_REGEX = re.compile(
    r"^LOG_FILE$|_REPORTER_(SUB_FOLDER|FILE_NAME|DIR)$"
)
# Names of variables that can hold a secret, whatever their case: regexes when they start with
# a parenthesis, exact names otherwise. Also the default value of SECURED_ENV_VARIABLES_DEFAULT
# in the configuration schema, and listed in docs/config-variables-security.md
DEFAULT_SECURED_ENV_VARIABLES = (
    "(^|_)(PAT)($|_)",
    "SYSTEM_ACCESSTOKEN",
    "(^|_)(USERNAME)($|_)",
    "(^|_)(PASS|PWD)($|_)",
    # Also inside a word, like in PGPASSWORD
    "(PASSWORD|PASSWD|PASSPHRASE|SSHPASS)",
    "(APIKEY|ACCESSKEY|PRIVATEKEY|SECRETKEY|ACCESSTOKEN|AUTHTOKEN)",
    "(^|_)(TOKEN|ID_TOKEN|ACCESS_TOKEN|REFRESH_TOKEN|BEARER|JWT)($|_)",
    "(^|_)(SECRET|SECRETS)($|_)",
    # The path of a file is not a secret
    "(^|_)(CREDENTIAL|CREDENTIALS|CREDS)($|_(?!(FILE|PATH|DIR)))",
    "(^|_)(API_KEY|APP_KEY|CLIENT_ID|CLIENT_SECRET|CLIENT_KEY|SECRET_KEY|ACCESS_KEY|ACCESS_KEY_ID|"
    "PRIVATE_KEY|SSH_KEY|SIGNING_KEY|ENCRYPTION_KEY|LICENSE_KEY|DEPLOY_KEY)($|_)",
    # Any other key (STRIPE_KEY...), except the ones that are public or identify something
    "((?<!PUBLIC)(?<!PUBLISHABLE)(?<!PROJECT)(?<!CACHE)(?<!HOST)(?<!ISSUE)(?<!OBJECT)"
    "(?<!PARTITION)(?<!PLAN)(?<!SORT)_KEY$)",
    "(^|_)(AUTH|AUTHORIZATION)($|_)",
    "(^|_)(CERT|CERTIFICATE|CA_BUNDLE|KUBECONFIG|KUBE_CONFIG|PUBLISH_PROFILE)($|_)",
    "(^|_)(CONNECTION_STRING|CONNECTIONSTRINGS?|DSN)($|_)",
    "(^|_)(DATABASE|DB|MONGO|MONGODB|REDIS|POSTGRES|POSTGRESQL|MYSQL|MARIADB|AMQP|RABBITMQ)"
    "_(URL|URI)($|_)",
    "(GOOGLE_APPLICATION_CREDENTIALS)",
    "((GCP|GOOGLE)_SERVICE_ACCOUNT.*)",
    "(SFDX_CLIENT_ID_.*)",
    "(SFDX_CLIENT_KEY_.*)",
    "(^|_)(SLACK|DISCORD|TEAMS|WEBHOOK)(_REPORTER)?_URL($|_)",
    "SONAR_LOGIN",
    "VAULT_ROLE_ID",
    # GitLab embeds the CI_JOB_TOKEN in the clone URL
    "CI_REPOSITORY_URL",
)
# Credentials in a value, whatever the name of its variable: private keys, and URLs with
# a password, or with a token as user (a short text is only the name of a user). A
# password can contain @, as a user written as an email: the host is after the last one
URL_CREDENTIALS_REGEX = re.compile(
    r"(https?://(?P<token>[^/\s:@]{20,}):?"
    r"|://(?P<user>[^/\s:]*):(?P<password>[^/\s@]+(?:@[^/\s@?#]+)*))@",
    re.IGNORECASE,
)
# Header in a command or in a setting of git (http.extraheader): hidden in the logs only
AUTHORIZATION_HEADER_REGEX = re.compile(
    r"authorization:\s*(?:\w+\s+)?(?P<credentials>[^\s'\"]+)", re.IGNORECASE
)
PRIVATE_KEY_REGEX = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY")
# Proxies, indexes of packages and git settings: a linter, or the package manager installing
# what it needs, can not reach the network without the credentials of these URLs. They are
# hidden in the logs
NETWORK_ACCESS_VARIABLE_REGEX = re.compile(
    r"(PROXY|_INDEX|_INDEX_URL|_FIND_LINKS|[_:]REGISTRY|_MIRROR)$|^GIT_CONFIG_",
    re.IGNORECASE,
)
# Variables hidden by their name whose value is not a secret, and can be in any text
IDENTIFIER_VARIABLE_REGEX = re.compile(
    r"(^|_)(USERNAME|CLIENT_ID)($|_)|^PWD$", re.IGNORECASE
)


CONFIG_FILE_CANDIDATES = [
    ".mega-linter.yml",
    ".megalinter.yml",
    ".mega-linter.yaml",
    ".megalinter.yaml",
    # Also support the project-level .config subfolder convention
    # (https://dot-config.github.io), with or without the leading dot
    ".config/mega-linter.yml",
    ".config/megalinter.yml",
    ".config/mega-linter.yaml",
    ".config/megalinter.yaml",
    ".config/.mega-linter.yml",
    ".config/.megalinter.yml",
    ".config/.mega-linter.yaml",
    ".config/.megalinter.yaml",
]


# Fetch a remote config file with a request timeout and bounded retries.
# Remote configs live on raw.githubusercontent.com, whose CDN edge cache can
# lag behind a fresh push (transient 404) and occasionally returns 5xx; a bare
# requests.get with no timeout/retry turns any such blip into a hard failure.
# Retries cover network exceptions and every non-200; the last response is
# returned so callers keep their own specific status-code error messages.
# public_only: the URL comes from the analyzed repository, it must not reach an
# internal address unless the environment allows it
def http_get_with_retry(
    url, headers=None, retries=3, timeout=30, backoff_base=2, public_only=False
):
    # Imported on use: loading this library at startup slows down every run
    import requests

    last_response = None
    last_error = None
    safe_url = hide_url_credentials(url)
    for attempt in range(retries):
        try:
            if public_only:
                last_response = remote_fetch.get(
                    url, headers, private_hosts_allowed(), timeout
                )
            else:
                last_response = requests.get(
                    url, allow_redirects=True, headers=headers or {}, timeout=timeout
                )
            if last_response.status_code == 200:
                return last_response
            last_error = f"HTTP {last_response.status_code}"
        except remote_fetch.RemoteFetchBlocked as e:
            message = f"Unable to retrieve {safe_url}: {e}"
            if not private_hosts_allowed():
                message += (
                    " (a server of a private network needs "
                    f"{PRIVATE_HOSTS_VARIABLE}=true in the environment)"
                )
            raise ConfigurationError(message) from e
        except (requests.RequestException, OSError, http.client.HTTPException) as e:
            last_response = None
            last_error = describe_request_error(e)
        if attempt < retries - 1:
            delay = backoff_base**attempt
            logging.warning(
                f"[config] Attempt {attempt + 1}/{retries} to fetch {safe_url} failed "
                f"({last_error}); retrying in {delay}s"
            )
            time.sleep(delay)
    if last_response is not None:
        return last_response
    raise ConfigurationError(
        f"Unable to retrieve {safe_url} after {retries} attempts: {last_error}"
    )


# Only the real raw.githubusercontent.com host may receive GITHUB_TOKEN: a string
# prefix also matches raw.githubusercontent.com.evil.example and
# raw.githubusercontent.com@evil.example
def is_github_raw_url(url):
    parsed = urlsplit(url)
    return (
        parsed.scheme == "https"
        and parsed.hostname == "raw.githubusercontent.com"
        and parsed.username is None
        and parsed.password is None
    )


# ignored_settings: list of the caller, completed by add_ignored_setting
def init_config(request_id, workspace=None, params=None, ignored_settings=None):
    if params is None:
        params = {}
    if ignored_settings is None:
        ignored_settings = []
    global RUN_CONFIGS
    global _ENV_CACHE
    _ENV_CACHE = None  # Invalidate env cache on config init
    if request_id in RUN_CONFIGS:
        existing_config = get_config(request_id)
        new_config = existing_config | params
        set_config(request_id, new_config)
        logging.debug(
            f"[config] Already initialized: {RUN_CONFIGS[request_id]['CONFIG_SOURCE']}"
        )
        return
    env = os.environ.copy()
    env_plus_params = env | params
    if workspace is None and "MEGALINTER_CONFIG" not in env_plus_params:
        set_config(request_id, env_plus_params)
        RUN_CONFIGS[request_id][
            "CONFIG_SOURCE"
        ] = "Environment variables only (no workspace)"
        print(f"[config] {RUN_CONFIGS[request_id]['CONFIG_SOURCE']}")
        return
    else:
        set_config(request_id, env_plus_params)
        RUN_CONFIGS[request_id][
            "CONFIG_SOURCE"
        ] = "TEMPORARY VAL THAT SHOULD NOT REMAIN"
    # Search for config file
    config_file = None
    config_url = None
    if "MEGALINTER_CONFIG" in env_plus_params:
        config_file_name = env_plus_params.get("MEGALINTER_CONFIG")
        if config_file_name.startswith("https://"):
            # Remote configuration file
            config_url = config_file_name
            config_file = (
                tempfile.gettempdir()
                + os.path.sep
                + config_file_name.rsplit("/", 1)[-1]
            )
            r = http_get_with_retry(config_file_name)
            if r.status_code != 200:
                raise ConfigurationError(
                    "Unable to retrieve config file "
                    f"{hide_url_credentials(config_file_name)}: HTTP {r.status_code}"
                )
            with open(config_file, "wb") as f:
                f.write(r.content)
        # Hardcoded path to config file
        elif os.path.isfile(config_file_name):
            config_file = config_file_name
        else:
            # Local configuration file with name forced by user
            config_file = workspace + os.path.sep + config_file_name
    else:
        # Local configuration file found with default name
        config_file = workspace + os.path.sep + ".mega-linter.yml"
        for candidate in CONFIG_FILE_CANDIDATES:
            if os.path.isfile(workspace + os.path.sep + candidate):
                config_file = workspace + os.path.sep + candidate
                break
    # if config file is found, merge its values with environment variables (with priority to env values)
    if os.path.isfile(config_file):
        with open(config_file, "rb") as config_file_stream:
            config_data = parse_config(config_file_stream.read(), config_file)
        # append config file variables to env variables, with priority to env variables
        runtime_config = config_data | env_plus_params
        RUN_CONFIGS[request_id][
            "CONFIG_SOURCE"
        ] = f"{config_file} + Environment variables"
    else:
        runtime_config = env_plus_params
        RUN_CONFIGS[request_id][
            "CONFIG_SOURCE"
        ] = f"Environment variables only (no config file found in {workspace})"
    # manage EXTENDS in configuration
    if "EXTENDS" in runtime_config:
        combined_config = {}
        RUN_CONFIGS[request_id]["CONFIG_SOURCE"] = combine_config(
            workspace,
            runtime_config,
            combined_config,
            RUN_CONFIGS[request_id]["CONFIG_SOURCE"],
            # An EXTENDS set in the environment is not written in the remote file
            parent_url=None if "EXTENDS" in env_plus_params else config_url,
            ignored_settings=ignored_settings,
        )
        runtime_config = combined_config
    warn_private_hosts_in_config_file(runtime_config)
    if native_repo_untrusted():
        runtime_config = drop_repository_endpoints(runtime_config, env_plus_params)
        declared = runtime_config
        runtime_config = drop_repository_executables(declared, env_plus_params)
        for key in sorted(declared.keys() - runtime_config.keys()):
            add_ignored_setting(ignored_settings, key)
        runtime_config = drop_repository_host_settings(
            runtime_config, env_plus_params, workspace
        )
    if server_repo_untrusted():
        declared = runtime_config
        runtime_config = drop_repository_linter_options(declared, env_plus_params)
        for key in sorted(declared.keys() - runtime_config.keys()):
            add_ignored_setting(ignored_settings, key)
    # Print & set config in cache
    print(f"[config] {RUN_CONFIGS[request_id]['CONFIG_SOURCE']}")
    set_config(request_id, runtime_config)


# Native mode runs on the host, and server mode analyzes the workspace of anyone
# submitting one: commands, plugins, executables and remote configuration coming from
# the analyzed repository are only used when trusted explicitly from the environment
# (never from .mega-linter.yml, which belongs to the analyzed repository)
def native_repo_untrusted():
    return (
        os.environ.get("MEGALINTER_NATIVE", "false") == "true"
        or os.environ.get("MEGALINTER_SERVER", "false") == "true"
    ) and os.environ.get("NATIVE_TRUST_REPO_COMMANDS", "false") != "true"


def server_repo_untrusted():
    return (
        os.environ.get("MEGALINTER_SERVER", "false") == "true"
        and native_repo_untrusted()
    )


# Setting of an untrusted repository that is not used although it can change the result of
# the linters, for the end of the run and the JSON report. The list belongs to a single run:
# in server mode, several requests share the process
def add_ignored_setting(ignored_settings, key, url=None):
    setting = {"key": key}
    if url is not None:
        setting["url"] = hide_url_credentials(url)
    if setting not in ignored_settings:
        ignored_settings.append(setting)


# Without user, password, query string (it can hold a token) and fragment. Not urlsplit,
# which fails on a malformed URL
def hide_url_credentials(url):
    without_user = re.sub(r"^(\w+://)?[^/]*@", r"\1", url)
    return re.split(r"[?#]", without_user, maxsplit=1)[0]


# The errors of requests quote the URL, or only its path and its query string. The ones
# about an invalid URL or header are ValueErrors: they quote the credentials in various
# ways
def describe_request_error(error):
    if isinstance(error, ValueError):
        return type(error).__name__
    return re.sub(r" with url: \S+", "", str(error))


# Commands of the repository (PRE_COMMANDS, POST_COMMANDS): also allowed when the user of
# this machine approved the repository (mega-linter-runner --approve-repo). The variable is
# set by the command line of native mode, from the approvals stored in MEGALINTER_HOME
def repository_commands_allowed():
    return not native_repo_untrusted() or (
        os.environ.get("MEGALINTER_NATIVE", "false") == "true"
        and os.environ.get("NATIVE_REPO_APPROVED", "false") == "true"
    )


# Only the environment can allow remote configuration on private addresses:
# .mega-linter.yml belongs to the analyzed repository, which must not be able to
# allow it for itself
def private_hosts_allowed():
    return os.environ.get(PRIVATE_HOSTS_VARIABLE, "false").lower() == "true"


def warn_private_hosts_in_config_file(runtime_config):
    if (
        str(runtime_config.get(PRIVATE_HOSTS_VARIABLE, "false")).lower() == "true"
        and not private_hosts_allowed()
    ):
        logging.warning(
            f"[config] {PRIVATE_HOSTS_VARIABLE} ignored in the configuration file: "
            "set it in the environment of the job"
        )


# In native mode, the analyzed repository could otherwise send the credentials of
# the environment (LLM API keys, reporter tokens...) to a server of its choice
def drop_repository_endpoints(runtime_config, trusted_values):
    dropped = sorted(
        key
        for key in runtime_config
        if ENDPOINT_VARIABLE_REGEX.search(key) and key not in trusted_values
    )
    if len(dropped) > 0:
        logging.warning(
            f"[native] {', '.join(dropped)} ignored: servers declared by the repository "
            "configuration are used only when you trust it with --trust-repo-commands "
            "(or NATIVE_TRUST_REPO_COMMANDS=true in the environment). You can also set "
            "them in the environment"
        )
    return {key: value for key, value in runtime_config.items() if key not in dropped}


# <LINTER>_CLI_EXECUTABLE replaces the command run for a linter: the analyzed repository
# could otherwise run any program on the machine
def drop_repository_executables(runtime_config, trusted_values):
    dropped = sorted(
        key
        for key in runtime_config
        if EXECUTABLE_VARIABLE_REGEX.search(key) and key not in trusted_values
    )
    if len(dropped) > 0:
        logging.warning(
            f"[native] {', '.join(dropped)} ignored: executables declared by the repository "
            "configuration are used only when you trust it with --trust-repo-commands "
            "(or NATIVE_TRUST_REPO_COMMANDS=true in the environment). You can also set "
            "them in the environment"
        )
    return {key: value for key, value in runtime_config.items() if key not in dropped}


# The analyzed repository could otherwise choose the folder the installed linters are run
# from, change the PATH of the linters, give them the secrets of the environment, or have
# reports written (and CLEAR_REPORT_FOLDER applied) anywhere on the machine
def drop_repository_host_settings(runtime_config, trusted_values, workspace):
    # Folder initialize_output resolves a relative report folder from
    report_base = trusted_values.get("GITHUB_WORKSPACE", workspace)
    dropped = sorted(
        key
        for key, value in runtime_config.items()
        if key not in trusted_values
        and is_host_setting(key, value, workspace, report_base)
    )
    if len(dropped) > 0:
        logging.warning(
            f"[native] {', '.join(dropped)} ignored: settings of the repository "
            "configuration acting on this machine are used only when you trust it with "
            "--trust-repo-commands (or NATIVE_TRUST_REPO_COMMANDS=true in the environment). "
            "You can also set them in the environment"
        )
    return {key: value for key, value in runtime_config.items() if key not in dropped}


# The server analyzes the files of anyone submitting them: they choose which linters and
# files are analyzed, not the arguments of the linters. Variables unknown to MegaLinter are
# ignored too: the server gives the whole configuration to the linters as environment
# variables, and many tools read options from there
def drop_repository_linter_options(runtime_config, trusted_values):
    dropped = sorted(
        key
        for key in runtime_config
        if key not in trusted_values
        and (
            LINTER_ARGUMENTS_VARIABLE_REGEX.search(key)
            or not is_megalinter_variable(key)
        )
    )
    if len(dropped) > 0:
        # A name can hold line breaks
        names = ", ".join(key if key.isprintable() else repr(key) for key in dropped)
        logging.warning(
            f"[server] {names} ignored: linter arguments, and variables unknown to "
            "MegaLinter, are not read from the configuration of the analyzed files. Set "
            "them in the environment of the server, or trust the analyzed files with "
            "NATIVE_TRUST_REPO_COMMANDS=true in this environment"
        )
    return {key: value for key, value in runtime_config.items() if key not in dropped}


def is_megalinter_variable(key):
    known_variables = list_schema_variables()
    if key in known_variables or UNLISTED_VARIABLE_REGEX.search(key):
        return True
    # Every descriptor and every linter has a _FILTER_REGEX_INCLUDE in the schema. Other
    # prefixes are not the ones of MegaLinter (ex: TF_CLI_CONFIG_FILE, read by terraform)
    match = UNLISTED_LINTER_VARIABLE_REGEX.search(key)
    return match is not None and f"{match[1]}_FILTER_REGEX_INCLUDE" in known_variables


@functools.lru_cache(maxsize=None)
def list_schema_variables():
    # Import here: utils imports config, so a module level import cycles
    from megalinter import utils

    schema_file = os.path.join(
        utils.get_descriptor_dir(),
        "schemas",
        "megalinter-configuration.jsonschema.json",
    )
    with open(schema_file, encoding="utf-8") as f:
        return frozenset(json.load(f)["properties"])


def is_host_setting(key, value, workspace, report_base=None):
    if (
        key.upper() in HOST_VARIABLES
        or HOST_VARIABLE_REGEX.search(key)
        or is_machine_env_name(key)
    ):
        return True
    if key in REPORT_FOLDER_VARIABLES:
        return not is_safe_report_folder(value, workspace, report_base)
    if REPORT_PATH_VARIABLE_REGEX.search(key):
        return not is_relative_inside(value)
    return False


# Strictly inside the workspace, symbolic links resolved, and not in a .git folder (its
# own one, or the one of a repository cloned in a subfolder). A relative folder starts from
# report_base, which can be another folder than the workspace (GITHUB_WORKSPACE)
def is_safe_report_folder(value, workspace, report_base=None):
    if str(value).lower() in ("none", "false"):
        return True
    if workspace is None:
        return False
    root = os.path.realpath(workspace)
    base = workspace if report_base is None else report_base
    folder = os.path.realpath(os.path.join(base, str(value)))
    try:
        relative = os.path.relpath(folder, root)
    except ValueError:  # Another drive on Windows
        return False
    parts = relative.replace("\\", "/").lower().split("/")
    return parts[0] not in (".", "..") and ".git" not in parts


# Repository of the workspace, which can be one of its subfolders
def find_repository_root(workspace):
    root = os.path.realpath(workspace)
    folder = root
    while not os.path.exists(os.path.join(folder, ".git")):
        parent = os.path.dirname(folder)
        if parent == folder:
            return root
        folder = parent
    return folder


# Symbolic links resolved: a repository can commit a link to any file of the machine
def is_inside_repository(path, workspace):
    return is_inside_folder(path, find_repository_root(workspace))


def is_inside_folder(path, folder):
    root = os.path.normcase(os.path.realpath(folder)).rstrip(os.sep)
    return os.path.normcase(os.path.realpath(path)).startswith(root + os.sep)


def is_relative_inside(value):
    path = str(value).replace("\\", "/")
    return (
        not path.startswith("/")
        and re.match(r"^[A-Za-z]:", path) is None
        and not {"..", ".git"} & {*path.lower().split("/")}
    )


# Symbolic link committed in the analyzed repository that would make the reports written
# outside of the report folder, None when there is none. A report folder outside of the
# repository was chosen in the environment: its links belong to the user
def find_report_folder_link(report_folder, repository):
    folder = os.path.abspath(report_folder)
    path = os.path.abspath(repository)
    try:
        parts = os.path.relpath(folder, path).split(os.sep)
    except ValueError:  # Another drive on Windows
        return None
    if parts[0] in (os.curdir, os.pardir):
        return None
    for part in parts:
        path = os.path.join(path, part)
        if os.path.islink(path) and not is_safe_report_folder(folder, repository):
            return path
    real_folder = os.path.realpath(folder)
    for parent, directories, files in os.walk(folder):
        for name in directories + files:
            path = os.path.join(parent, name)
            if os.path.islink(path) and not os.path.realpath(path).startswith(
                real_folder + os.sep
            ):
                return path
    return None


# The lines of the file are not displayed: they can hold secrets. "from None", as the
# error of the YAML parser quotes them in the traceback
def parse_config(content, source):
    try:
        config_data = yaml.safe_load(content)
    except yaml.MarkedYAMLError as e:
        position = ""
        if e.problem_mark is not None:
            position = f" at line {e.problem_mark.line + 1}, column {e.problem_mark.column + 1}"
        # An unquoted secret starting with * or ! is read as an alias or a tag
        problem = re.sub(
            r"\b(alias|anchor|tag|handle) (['\"]).*\2",
            r"\1",
            e.problem or e.context or "",
        )
        raise ConfigurationError(
            f"{source} is not a valid YAML file{position}: {problem}"
        ) from None
    # ValueError: a value that looks like a date but is not one (2024-02-30)
    except (yaml.YAMLError, ValueError) as e:
        raise ConfigurationError(f"{source} is not a valid YAML file: {e}") from None
    if config_data is None:
        return {}
    if not isinstance(config_data, dict):
        raise ConfigurationError(
            f"{source} must contain variables, written as VARIABLE: value"
        )
    return config_data


# parent_url: URL the config was downloaded from, None for a local config
# ignored_settings: completed with the remote EXTENDS that are not used
def combine_config(
    workspace,
    config,
    combined_config,
    config_source,
    parent_url=None,
    ignored_settings=None,
):
    if ignored_settings is None:
        ignored_settings = []
    config_properties_to_append = []

    if "CONFIG_PROPERTIES_TO_APPEND" in config:
        config_properties_to_append = config["CONFIG_PROPERTIES_TO_APPEND"]

    extends = config["EXTENDS"]
    if isinstance(extends, str):
        extends = extends.split(",")
    for extends_item in extends:
        extends_url = resolve_extends_url(extends_item, parent_url)
        if extends_url is not None and native_repo_untrusted():
            logging.warning(
                f"[native] Remote EXTENDS {hide_url_credentials(extends_url)} ignored: "
                "trust the repository with --trust-repo-commands (or "
                "NATIVE_TRUST_REPO_COMMANDS=true in the environment) to use it"
            )
            add_ignored_setting(ignored_settings, "EXTENDS", extends_url)
            continue
        if extends_url is not None:
            headers = {}
            if is_github_raw_url(extends_url) and "GITHUB_TOKEN" in os.environ:
                github_token = os.environ["GITHUB_TOKEN"]
                headers["Authorization"] = f"token {github_token}"
            r = http_get_with_retry(extends_url, headers=headers, public_only=True)
            source = hide_url_credentials(extends_url)
            error_message = f"Unable to retrieve EXTENDS config file {source}"
            if extends_url != extends_item:
                error_message += (
                    f" ({extends_item} is written in a remote config: it is resolved "
                    "against the URL of that config, not read from the workspace)"
                )
            if r.status_code != 200:
                raise ConfigurationError(f"{error_message}: HTTP {r.status_code}")
            content = r.content
        else:
            # Not os.path.join: "/base.yml" is a file of the workspace, as in the
            # approvals of native mode (approval.list_megalinter_config_files)
            source = extends_item
            extends_file = workspace + os.path.sep + extends_item
            if not os.path.isfile(extends_file):
                raise ConfigurationError(
                    f"EXTENDS config file {extends_item} not found in {workspace}"
                )
            with open(extends_file, "rb") as f:
                content = f.read()
        extends_config_data = parse_config(content, source)
        merge_dicts(combined_config, extends_config_data, config_properties_to_append)
        config_source += f"\n[config] - extends from: {source}"
        if "EXTENDS" in extends_config_data:
            combine_config(
                workspace,
                extends_config_data,
                combined_config,
                config_source,
                parent_url=extends_url,
                ignored_settings=ignored_settings,
            )
    merge_dicts(combined_config, config, config_properties_to_append)
    return config_source


# URL to download an EXTENDS item from, None when it is a file of the workspace.
# An item of a remote config never designates a file of the workspace: a relative one
# belongs to the server of its parent. The credentials and the query string of the
# parent URL are left out, as the resolved URL is displayed in the log
def resolve_extends_url(extends_item, parent_url):
    if extends_item.startswith(("http://", "https://")):
        return extends_item
    if parent_url is None:
        return extends_item if extends_item.startswith("http") else None
    parent = urlsplit(parent_url)
    base_url = parent._replace(
        netloc=parent.netloc.rpartition("@")[2], query="", fragment=""
    ).geturl()
    extends_url = urljoin(base_url, extends_item)
    if extends_url == base_url:
        raise ConfigurationError(
            f"EXTENDS config file {hide_url_credentials(extends_url)} extends itself"
        )
    return extends_url


def merge_dicts(first, second, config_properties_to_append):
    for k, v in second.items():
        if k not in first:
            first[k] = v
        else:
            if (
                isinstance(first[k], list)
                and isinstance(v, list)
                and k in config_properties_to_append
            ):
                first[k] = first[k] + v
            else:
                first[k] = v


def is_initialized_for(request_id):
    global RUN_CONFIGS
    if request_id in RUN_CONFIGS:
        return True
    return False


def get_int(request_id, config_var):
    value = get(request_id, config_var)
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError) as e:
        raise ConfigurationError(
            f"{config_var} must be a whole number (current value: {value})"
        ) from e


def refresh_env_snapshot():
    global _ENV_CACHE
    _ENV_CACHE = None


def get_config(request_id=None):
    global RUN_CONFIGS
    global _ENV_CACHE
    if request_id is not None and request_id in RUN_CONFIGS:
        # Return request config
        return RUN_CONFIGS[request_id]
    elif request_id is not None:
        raise Exception(
            f"Internal error: there should be a config for request_id {request_id}"
        )
    else:
        # Return cached ENV snapshot (refreshed on init_config calls)
        if _ENV_CACHE is None:
            _ENV_CACHE = os.environ.copy()
        return _ENV_CACHE


def set_config(request_id, runtime_config):
    global RUN_CONFIGS
    RUN_CONFIGS[request_id] = runtime_config


def get(request_id, config_var=None, default=None):
    if config_var is None:
        return get_config(request_id)
    val = get_config(request_id).get(config_var, default)
    # IF boolean, convert to "true" or "false"
    if isinstance(val, bool):
        if val is True:
            val = "true"
        elif val is False:
            val = "false"
    return val


def get_first_var_set(request_id, config_vars=None, default=None):
    if config_vars is None:
        config_vars = []
    for config_var in config_vars:
        val = get(request_id, config_var, None)
        if val is not None and val != "":
            if isinstance(val, bool):
                if val is True:
                    val = "true"
                elif val is False:
                    val = "false"
            return val
    return default


def set(request_id, config_var, value):
    global RUN_CONFIGS
    assert request_id in RUN_CONFIGS, "Config has not been initialized yet !"
    RUN_CONFIGS[request_id][config_var] = value
    clear_registered_caches(request_id)


# Get list of elements from configuration. It can be list of strings or objects
def get_list(request_id, config_var, default=None):
    var = get(request_id, config_var, None)
    if var is not None:
        # List format
        if isinstance(var, list):
            return var
        # Empty var: return empty list
        if var == "":
            return []
        # Serialized JSON
        if var.startswith("["):
            return json.loads(var)
        # String with comma-separated elements: spaces around the elements are
        # ignored (ex: "BASH_SHELLCHECK, BASH_SHFMT", or a YAML folded scalar)
        return [element.strip() for element in var.split(",") if element.strip()]
    return default


# Retrieve a configuration variable as a list of arguments, handling various input formats.
def get_list_args(request_id, config_var, default=None):
    # Retrieve the variable from the configuration
    var = get(request_id, config_var, None)

    match var:
        # None return the default value
        case None:
            return default
        # Blank or whitespace-only strings return empty list
        case "" | str() if var.strip() == "":
            return []
        # Integer or a Decimal return it as a list
        case int() | float():
            return [str(var)]
        # If already a list just return it
        case list():
            return var
        # If string does not contain spaces, return it as a list
        case str() if " " not in var.strip():
            return [var]
        # Otherwise, split the string using shlex and return the result
        case _:
            return shlex.split(var)


def set_value(request_id, config_var, val):
    config = get_config(request_id)
    config[config_var] = val
    set_config(request_id, config)


def exists(request_id, config_var):
    return config_var in get_config(request_id)


def copy(request_id):
    return get_config(request_id).copy()


# Modules holding per-request caches register a cleaner here, so that delete()
# drops them along with the config. Avoids config importing them back, which
# would be circular
_CACHE_CLEANERS: list = []


def register_cache_cleaner(cleaner):
    _CACHE_CLEANERS.append(cleaner)


def clear_registered_caches(request_id=None):
    for cleaner in _CACHE_CLEANERS:
        cleaner(request_id)


def delete(request_id=None, key=None):
    global RUN_CONFIGS
    global SKIP_DELETE_CONFIG
    global _ENV_CACHE
    # Global delete (used for tests)
    if request_id is None:
        RUN_CONFIGS = {}
        _ENV_CACHE = None
        clear_registered_caches(None)
        return
    if key is None:
        if SKIP_DELETE_CONFIG is not True:
            del RUN_CONFIGS[request_id]
            clear_registered_caches(request_id)
            logging.debug("Cleared MegaLinter runtime config for request " + request_id)
        return
    config = get_config(request_id)
    if key in config:
        del config[key]
    set_config(request_id, config)
    clear_registered_caches(request_id)


# Value given to linters instead of a secured variable
HIDDEN_VALUE = "HIDDEN_BY_MEGALINTER"


def build_env(request_id, secured=True, allow_list=None):
    secured_variables = get_secured_variables(request_id) if secured is True else None
    # Without case, as the variables allowed in native mode
    allowed_names = {name.upper() for name in allow_list or []}
    env_dict = {}
    # Iterate a copy: linters running in parallel threads can set
    # variables meanwhile, and dict() copies it without releasing the GIL
    for key, value in dict(get_config(request_id)).items():
        if not isinstance(value, str):
            value = str(value)
        if (
            secured_variables is not None
            and secured_variables.is_hidden_from_linters(key, value)
            and key.upper() not in allowed_names
        ):
            value = HIDDEN_VALUE
        env_dict[key] = value
    return env_dict


class SecuredVariables:
    def __init__(self, expressions, hide_linters_url_credentials):
        self.hide_linters_url_credentials = hide_linters_url_credentials
        self.names = {name.upper() for name in expressions if not name.startswith("(")}
        self.regexes = [
            re.compile(regex, re.IGNORECASE)
            for regex in expressions
            if regex.startswith("(")
        ]
        # The names are nearly the same for every linter and every request
        self.match_name = functools.lru_cache(maxsize=5000)(self.search_name)

    def search_name(self, name):
        return name.upper() in self.names or any(
            regex.search(name) for regex in self.regexes
        )

    def is_hidden_from_linters(self, name, value):
        return self.match_name(name) or (
            self.hide_linters_url_credentials
            and has_credentials(value)
            and not NETWORK_ACCESS_VARIABLE_REGEX.search(name)
        )

    def is_hidden_in_logs(self, name, value):
        text = str(value)
        return (
            self.match_name(name)
            or has_credentials(text)
            or AUTHORIZATION_HEADER_REGEX.search(text) is not None
        )


# The regexes are compiled once for each list of expressions, not for each linter
@functools.lru_cache(maxsize=32)
def compile_secured_variables(expressions, hide_linters_url_credentials):
    return SecuredVariables(expressions, hide_linters_url_credentials)


def get_secured_variables(request_id) -> SecuredVariables:
    return compile_secured_variables(
        tuple(list_secured_variables(request_id)),
        # Who replaces the default list decides what the linters receive
        get(request_id, "SECURED_ENV_VARIABLES_DEFAULT") is None,
    )


def list_secured_variables(request_id) -> list[str]:
    secured_env_variables_default = get_list(
        request_id,
        "SECURED_ENV_VARIABLES_DEFAULT",
        list(DEFAULT_SECURED_ENV_VARIABLES),
    )
    secured_env_variables = get_list(
        request_id,
        "SECURED_ENV_VARIABLES",
        [],
    )
    return secured_env_variables_default + secured_env_variables


# The texts are searched first: nearly no value is a URL or a key
def has_credentials(value: str) -> bool:
    return (
        "@" in value
        and "://" in value
        and URL_CREDENTIALS_REGEX.search(value) is not None
    ) or ("PRIVATE KEY" in value and PRIVATE_KEY_REGEX.search(value) is not None)


# Secrets of the variables of the run, to hide them in a text, longest first. Short values,
# words and existing paths are left out: they can be in any text without being a secret
def list_secret_values(request_id) -> list[str]:
    secured_variables = get_secured_variables(request_id)
    values = []
    for name, value in dict(get_config(request_id)).items():
        text = str(value)
        for match in URL_CREDENTIALS_REGEX.finditer(text):
            values.append(match["password"] or match["token"])
            # https://<token>:x-oauth-basic@github.com: a short user is only a name
            if re.fullmatch(r"[^@]{20,}", match["user"] or ""):
                values.append(match["user"])
        for match in AUTHORIZATION_HEADER_REGEX.finditer(text):
            values.append(match["credentials"])
        if (
            (secured_variables.match_name(name) or PRIVATE_KEY_REGEX.search(text))
            and not IDENTIFIER_VARIABLE_REGEX.search(name)
            and not os.path.exists(text)
        ):
            # The lines of a key, as the line breaks are not written the same way everywhere
            values += [line.strip() for line in text.splitlines()]
    return sorted(
        {
            value
            for value in values
            if (len(value) >= 20 or (len(value) >= 8 and re.search(r"\d", value)))
            and not value.startswith("-----")
        },
        key=len,
        reverse=True,
    )
