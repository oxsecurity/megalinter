#!/usr/bin/env python3
# Approval of a repository by the user of this machine: its commands (PRE_COMMANDS /
# POST_COMMANDS) can run, and the git hooks can call the linters able to execute its code.
# It is stored in MEGALINTER_HOME, never in the repository, with a fingerprint of the
# configuration that was approved: any change of it needs a new approval, unless the user chose
# to always approve the repository
import hashlib
import json
import logging
import os
import re
import subprocess
import time
import tomllib

import yaml
from megalinter import config
from megalinter.constants import DEFAULT_REPORT_FOLDER_NAME
from megalinter.native.catalog import load_native_specs
from megalinter.native.config_writer import find_config_file
from megalinter.native.context import NativeError

MAX_APPROVALS_BY_REPOSITORY = 20
APPROVALS_FILE_NAME = "approved-repositories.json"
# Set for this process only, from the approvals of the user: never read from .mega-linter.yml
APPROVED_VARIABLE = "NATIVE_REPO_APPROVED"
TRUSTED_VARIABLE = "NATIVE_TRUST_REPO_COMMANDS"
# In the place of a fingerprint. A version of MegaLinter that does not know it finds no
# fingerprint equal to the current one: the repository is then not approved
ALWAYS_KEY = "always"
COMMAND_VARIABLE_REGEX = re.compile(r"(^|_)(PRE|POST)_COMMANDS$")
# Name of the configuration file of a linter, chosen by the repository
CONFIG_FILE_VARIABLE_REGEX = re.compile(r"_(CONFIG_FILE|FILE_NAME)$")
# Names only selecting files or indentation, declared by linters able to run code
DATA_ONLY_NAME_REGEX = re.compile(r"^\.(editorconfig|[a-z]+ignore)$")
# Configuration files that can execute code, or load code from other files, and that no
# descriptor declares. The declared ones are read from the descriptors: see
# list_declared_config_names
CODE_CONFIG_FILE_REGEX = re.compile(
    r"^("
    r"\.?(eslint|prettier|stylelint|markdownlint|markdownlint-cli2|jsonlint|textlint"
    r"|secretlint|cspell|npmpackagejsonlint)(rc|\.config)?(\.[a-z0-9]+)?"
    r"|.+\.config\.[cm]?[jt]s"
    r"|\.?(pylintrc(\.toml)?|flake8|mypy\.ini|bandit|isort\.cfg|sqlfluff|lintr|luacheckrc)"
    r"|setup\.cfg|tox\.ini|ansible\.cfg|\.perlcriticrc|\.tflint\.hcl|\.npmrc"
    r"|\.?ansible-lint(\.ya?ml)?|\.rubocop(.*\.yml)?|\.checkov\.ya?ml|\.golangci\..+"
    r"|\.?(phpcs|psalm)\.xml(\.dist)?|\.?phpstan\..*neon(\.dist)?|\.?phpstan\.neon"
    r"|\.php-cs-fixer.*\.php|directory\.build\.(props|targets)|nuget\.config"
    r"|build\.rs|\.?rumdl\.toml|\.cfnlintrc(\.ya?ml)?|\.?robocop(\.toml)?|\.rprofile"
    r"|\.spectral\.[a-z]+|\.scalafix\.conf|.*(analyzer|formatter).*\.psd1|code-analyzer.*\.ya?ml"
    r"|analysis_options\.yaml|terragrunt\.hcl"
    r")$"
)
CARGO_CONFIG_REGEX = re.compile(r"(^|/)\.cargo/config(\.toml)?$")
# Files also holding many settings unrelated to the linters: only these keys are watched
PACKAGE_JSON_KEYS = (
    "eslintConfig",
    "prettier",
    "stylelint",
    "cspell",
    "secretlint",
    "npmPackageJsonLintConfig",
)
PYPROJECT_NAME = "pyproject.toml"
PACKAGE_MANAGER_TOOLS = ("hatch", "pdm", "poetry", "setuptools", "uv")


# Values of the MegaLinter settings that can change without a new approval. They are checked
# too: the commands of the repository receive every setting in their environment
def is_boolean_value(value):
    return isinstance(value, bool) or value in ("true", "false")


def is_number_value(value):
    return re.fullmatch(r"[0-9]{1,9}", str(value)) is not None


def is_linter_keys_value(value):
    keys = value.split(",") if isinstance(value, str) else value
    return isinstance(keys, list) and all(
        isinstance(key, str) and re.fullmatch(r" *[A-Z0-9_]+ *", key) is not None
        for key in keys
    )


# Harmless settings: they only change how long a linter can run, whether its errors block, or
# what is displayed. Never add one without reading all the code that uses it: it must not
# choose what is run, with which arguments, on which files, nor what is watched here.
# Any setting that is not listed ends the approval
HARMLESS_SETTINGS = {
    "DISABLE_ERRORS": is_boolean_value,
    "DISABLE_ERRORS_LINTERS": is_linter_keys_value,
    "FORMATTERS_DISABLE_ERRORS": is_boolean_value,
    "LINTER_TIMEOUT_SECONDS": is_number_value,
    "PRINT_ALPACA": is_boolean_value,
    "SHOW_ELAPSED_TIME": is_boolean_value,
    "SHOW_STAR_MESSAGE": is_boolean_value,
}
# After the key of a linter
HARMLESS_LINTER_SUFFIXES = {
    "_DISABLE_ERRORS": is_boolean_value,
    "_DISABLE_ERRORS_IF_LESS_THAN": is_number_value,
    "_TIMEOUT_SECONDS": is_number_value,
}
# After the identifier of a descriptor
HARMLESS_DESCRIPTOR_SUFFIXES = {"_DISABLE_ERRORS": is_boolean_value}


def approvals_path(home):
    return os.path.join(home, APPROVALS_FILE_NAME)


def repository_key(workspace):
    return os.path.normcase(os.path.realpath(workspace))


def read_approvals(home):
    path = approvals_path(home)
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as file:
            approvals = json.load(file)
    except (OSError, ValueError):
        return {}
    return approvals if isinstance(approvals, dict) else {}


def write_approvals(home, approvals):
    temp_path = approvals_path(home) + ".tmp"
    handle = os.open(temp_path, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
    with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as file:
        json.dump(approvals, file, indent=2)
    os.replace(temp_path, approvals_path(home))


# Each approved configuration is remembered: going back to another branch does not ask again
def approve(home, workspace, fingerprint):
    approvals = read_approvals(home)
    fingerprints = approved_fingerprints(approvals, workspace)
    fingerprints.pop(fingerprint, None)
    fingerprints[fingerprint] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    approvals[repository_key(workspace)] = dict(
        list(fingerprints.items())[-MAX_APPROVALS_BY_REPOSITORY:]
    )
    write_approvals(home, approvals)


def approved_fingerprints(approvals, workspace):
    entry = approvals.get(repository_key(workspace))
    if not isinstance(entry, dict):
        return {}
    return {key: value for key, value in entry.items() if key != ALWAYS_KEY}


# Whatever its configuration becomes, until it is revoked
def approve_always(home, workspace):
    approvals = read_approvals(home)
    approvals[repository_key(workspace)] = {ALWAYS_KEY: True}
    write_approvals(home, approvals)


def is_always_approved(home, workspace):
    entry = read_approvals(home).get(repository_key(workspace))
    return isinstance(entry, dict) and entry.get(ALWAYS_KEY) is True


# Everything the configuration of the repository asks for is used, by this process only. The
# server analyzes the repositories of anyone: its administrator decides, in its environment
def trust_repository(reason):
    if os.environ.get("MEGALINTER_SERVER", "false") == "true":
        logging.warning("[native] --always-approve-repo has no effect in server mode")
        return
    os.environ[TRUSTED_VARIABLE] = "true"
    config.refresh_env_snapshot()
    logging.warning(
        f"[native] --always-approve-repo is active ({reason}): the configuration of this "
        "repository can run any code on this machine"
    )


def revoke(home, workspace):
    approvals = read_approvals(home)
    if approvals.pop(repository_key(workspace), None) is None:
        return False
    write_approvals(home, approvals)
    return True


def trust_always_approved(home, workspace):
    if (
        is_always_approved(home, workspace)
        and os.environ.get(TRUSTED_VARIABLE, "false") != "true"
    ):
        trust_repository("stored on this machine until --revoke-repo")


# always | approved | changed (the configuration is not the approved one anymore) | none
def approval_status(home, workspace):
    if is_always_approved(home, workspace):
        return "always"
    fingerprints = approved_fingerprints(read_approvals(home), workspace)
    if len(fingerprints) == 0:
        return "none"
    try:
        current = compute_fingerprint(workspace)
    except NativeError:
        return "changed"
    return "approved" if current in fingerprints else "changed"


# Tell the rest of MegaLinter whether the repository is approved. Always set, so that a value
# inherited from the environment is never used
def apply_approval(home, workspace):
    status = approval_status(home, workspace)
    trust_always_approved(home, workspace)
    os.environ[APPROVED_VARIABLE] = "true" if status == "approved" else "false"
    config.refresh_env_snapshot()
    return status


# Local configuration files of MegaLinter: the main one, and the ones it extends. Their
# paths are built like in megalinter.config: "/base.yml" is a file of the workspace
def list_megalinter_config_files(workspace):
    pending = [find_config_file(workspace)]
    files = []
    while pending:
        path = simplify_path(pending.pop())
        if path in files or not os.path.isfile(path):
            continue
        files.append(path)
        extends = read_yaml(path).get("EXTENDS", [])
        if isinstance(extends, str):
            extends = extends.split(",")
        pending += [
            workspace + os.path.sep + str(item)
            for item in extends or []
            if not str(item).startswith("http")
        ]
    return files


# When link is a symbolic link, "link/../base.yml" is not "base.yml": the path is then kept as
# it is written, so that the watched file is the one MegaLinter opens
def simplify_path(path):
    simplified = os.path.normpath(path)
    return (
        simplified if os.path.realpath(simplified) == os.path.realpath(path) else path
    )


def read_yaml(path):
    try:
        with open(path, "r", encoding="utf-8") as file:
            content = yaml.safe_load(file)
    except (OSError, ValueError, yaml.YAMLError) as e:
        raise NativeError(f"Unable to read {path}: {e}") from e
    return content if isinstance(content, dict) else {}


# Default report folder, and the one chosen by the repository
def list_report_folders(workspace):
    chosen = [
        str(read_yaml(path).get("REPORT_OUTPUT_FOLDER", ""))
        for path in list_megalinter_config_files(workspace)
    ]
    names = {name.replace("\\", "/").removeprefix("./").strip("/") for name in chosen}
    return sorted(
        {DEFAULT_REPORT_FOLDER_NAME}
        | {
            name
            for name in names
            if re.match(r"^\w[\w./-]*$", name) and ".." not in name
        }
    )


# Tracked and untracked files, without the ignored ones, nor the untracked reports. The files
# of the submodules, and of the repositories cloned inside this one, are included
def list_repository_files(workspace, excluded=()):
    result = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"]
        + [f"--exclude=/{folder}/" for folder in excluded],
        cwd=workspace,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise NativeError(f"{workspace} is not in a git repository")
    files = set()
    for name in {os.fsdecode(name) for name in result.stdout.split(b"\0") if name}:
        folder = os.path.join(workspace, name)
        if not os.path.isdir(folder) or os.path.islink(folder.rstrip("/")):
            files.add(name)
        elif os.path.lexists(os.path.join(folder, ".git")):
            nested = list_repository_files(folder)
            files.update(f"{name.rstrip('/')}/{nested_name}" for nested_name in nested)
    return sorted(files)


# Configuration files of the linters able to run code: a new linter is watched as soon as it
# has a descriptor
def list_declared_config_names(specs):
    names = set()
    for spec in specs:
        linter = spec.linter
        if linter.get("can_run_repository_code") is False:
            continue
        names.add(linter.get("config_file_name"))
        names.update(linter.get("config_file_names") or [])
        cache = linter.get("native_results_cache") or {}
        names.update(cache.get("config_files") or [])
    return {
        str(name).lower()
        for name in names - {None, "LINTER_DEFAULT"}
        if DATA_ONLY_NAME_REGEX.match(name) is None
    }


def list_watched_files(workspace):
    # Absolute paths: MEGALINTER_CONFIG can name a file outside of the repository
    config_files = list_megalinter_config_files(workspace)
    specs = load_native_specs()
    return sorted(
        {*config_files, *list_linter_config_files(workspace, config_files, specs)}
    )


def list_linter_config_files(workspace, config_files, specs):
    watched = set()
    declared_names = list_declared_config_names(specs)
    # Some names have a folder: .clj-kondo/config.edn
    declared_paths = tuple(f"/{name}" for name in declared_names if "/" in name)
    chosen_names = {
        str(value).replace("\\", "/").rsplit("/", 1)[-1].lower()
        for path in config_files
        for name, value in read_yaml(path).items()
        if CONFIG_FILE_VARIABLE_REGEX.search(str(name)) is not None
    }
    for name in list_repository_files(workspace, list_report_folders(workspace)):
        base_name = name.rsplit("/", 1)[-1].lower()
        if (
            base_name in ("package.json", PYPROJECT_NAME)
            or base_name in chosen_names
            or base_name in declared_names
            or f"/{name.lower()}".endswith(declared_paths)
            or CARGO_CONFIG_REGEX.search(name.lower()) is not None
            or CODE_CONFIG_FILE_REGEX.match(base_name) is not None
        ):
            watched.add(os.path.normpath(os.path.join(workspace, name)))
    return watched


def watched_content(path):
    try:
        with open(path, "rb") as file:
            content = file.read()
    except OSError:
        return None
    base_name = os.path.basename(path).lower()
    if base_name == "package.json":
        try:
            package = json.loads(content)
            settings = {
                key: package[key] for key in PACKAGE_JSON_KEYS if key in package
            }
        except (ValueError, TypeError):
            return content
        return json.dumps(settings, sort_keys=True).encode() if settings else None
    if base_name == PYPROJECT_NAME:
        try:
            tools = tomllib.loads(content.decode("utf-8")).get("tool", {})
            settings = {
                key: value
                for key, value in tools.items()
                if key not in PACKAGE_MANAGER_TOOLS
            }
        except (ValueError, AttributeError):
            return content
        return (
            json.dumps(settings, sort_keys=True, default=str).encode()
            if settings
            else None
        )
    return content


def list_harmless_settings(specs):
    settings = dict(HARMLESS_SETTINGS)
    for spec in specs:
        for suffix, is_harmless_value in HARMLESS_LINTER_SUFFIXES.items():
            settings[spec.key + suffix] = is_harmless_value
        for suffix, is_harmless_value in HARMLESS_DESCRIPTOR_SUFFIXES.items():
            settings[spec.descriptor_id + suffix] = is_harmless_value
    return settings


# Settings of a MegaLinter configuration file, without the comments, the formatting and the
# harmless settings. Read by the same parser as when MegaLinter runs, on the same bytes. The
# order is kept: names differing only by their case are the same variable on Windows
def watched_settings(path, harmless_settings):
    try:
        with open(path, "rb") as file:
            settings = config.parse_config(file.read(), path)
    except (OSError, config.ConfigurationError) as e:
        raise NativeError(f"Unable to read {path}: {e}") from e
    watched = [
        (name, value)
        for name, value in settings.items()
        if name not in harmless_settings or not harmless_settings[name](value)
    ]
    # Not JSON, which writes a date like a text, and the number 1 like the text "1" in a key
    return repr(watched).encode("utf-8")


def compute_fingerprint(workspace):
    # Git starts the hooks in the real folder, whatever the path the user typed
    workspace = os.path.realpath(workspace)
    specs = load_native_specs()
    harmless_settings = list_harmless_settings(specs)
    config_files = list_megalinter_config_files(workspace)
    contents = [
        (b"megalinter", path, watched_settings(path, harmless_settings))
        for path in sorted(config_files)
    ]
    # Also when it is one of the files above: a linter does not read it like MegaLinter
    contents += [
        (b"linter", path, watched_content(path))
        for path in sorted(list_linter_config_files(workspace, config_files, specs))
    ]
    digest = hashlib.sha256()
    for role, path, content in contents:
        if content is None:
            continue
        digest.update(role + b"\0" + os.fsencode(os.path.normcase(path)) + b"\0")
        digest.update(hashlib.sha256(content).digest())
    return digest.hexdigest()


# Commands of the repository the approval allows, to show them before it is given
def list_repository_commands(workspace):
    commands = []
    for path in list_megalinter_config_files(workspace):
        for name, value in read_yaml(path).items():
            if COMMAND_VARIABLE_REGEX.search(str(name)) is None:
                continue
            for item in value if isinstance(value, list) else [value]:
                command = item.get("command") if isinstance(item, dict) else item
                commands.append(f"{name}: {command}")
    return commands


# Text of the repository shown before the approval: terminal control sequences could hide a
# part of it, or display something else
def printable(text):
    return "".join(
        (
            char
            if char.isprintable() or char in "\n\t"
            else char.encode("unicode_escape").decode("ascii")
        )
        for char in str(text)
    )
