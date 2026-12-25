#!/usr/bin/env python3
# Approval of a repository by the user of this machine: its commands (PRE_COMMANDS /
# POST_COMMANDS) can run, and the git hooks can call the linters able to execute its code.
# It is stored in MEGALINTER_HOME, never in the repository, with a fingerprint of the
# configuration that was approved: any change of it needs a new approval
import hashlib
import json
import os
import re
import subprocess
import time
import tomllib

import yaml
from megalinter import config
from megalinter.native.config_writer import find_config_file
from megalinter.native.context import NativeError

APPROVALS_FILE_NAME = "approved-repositories.json"
# Set for this process only, from the approvals of the user: never read from .mega-linter.yml
APPROVED_VARIABLE = "NATIVE_REPO_APPROVED"
COMMAND_VARIABLE_REGEX = re.compile(r"(^|_)(PRE|POST)_COMMANDS$")
# Name of the configuration file of a linter, chosen by the repository
CONFIG_FILE_VARIABLE_REGEX = re.compile(r"_(CONFIG_FILE|FILE_NAME)$")
# Configuration files (any folder of the repository) that can execute code, or load code
# from other files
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
        json.dump(approvals, file, indent=2, sort_keys=True)
    os.replace(temp_path, approvals_path(home))


def approve(home, workspace, fingerprint):
    approvals = read_approvals(home)
    approvals[repository_key(workspace)] = {
        "fingerprint": fingerprint,
        "approved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    write_approvals(home, approvals)


def revoke(home, workspace):
    approvals = read_approvals(home)
    if approvals.pop(repository_key(workspace), None) is None:
        return False
    write_approvals(home, approvals)
    return True


# approved | changed (the configuration is not the approved one anymore) | none
def approval_status(home, workspace):
    entry = read_approvals(home).get(repository_key(workspace))
    if not isinstance(entry, dict):
        return "none"
    try:
        current = compute_fingerprint(workspace)
    except NativeError:
        return "changed"
    return "approved" if entry.get("fingerprint") == current else "changed"


# Tell the rest of MegaLinter whether the repository is approved. Always set, so that a value
# inherited from the environment is never used
def apply_approval(home, workspace):
    status = approval_status(home, workspace)
    os.environ[APPROVED_VARIABLE] = "true" if status == "approved" else "false"
    config.refresh_env_snapshot()
    return status


# Local configuration files of MegaLinter: the main one, and the ones it extends. Their
# paths are built like in megalinter.config: "/base.yml" is a file of the workspace
def list_megalinter_config_files(workspace):
    pending = [find_config_file(workspace)]
    files = []
    while pending:
        path = os.path.normpath(pending.pop())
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


def read_yaml(path):
    try:
        with open(path, "r", encoding="utf-8") as file:
            content = yaml.safe_load(file)
    except (OSError, ValueError, yaml.YAMLError) as e:
        raise NativeError(f"Unable to read {path}: {e}") from e
    return content if isinstance(content, dict) else {}


# Tracked and untracked files, without the ignored ones
def list_repository_files(workspace):
    result = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=workspace,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise NativeError(f"{workspace} is not in a git repository")
    return sorted({os.fsdecode(name) for name in result.stdout.split(b"\0") if name})


def list_watched_files(workspace):
    # Absolute paths: MEGALINTER_CONFIG can name a file outside of the repository
    config_files = list_megalinter_config_files(workspace)
    watched = set(config_files)
    chosen_names = {
        str(value).replace("\\", "/").rsplit("/", 1)[-1].lower()
        for path in config_files
        for name, value in read_yaml(path).items()
        if CONFIG_FILE_VARIABLE_REGEX.search(str(name)) is not None
    }
    for name in list_repository_files(workspace):
        base_name = name.rsplit("/", 1)[-1].lower()
        if (
            base_name in ("package.json", PYPROJECT_NAME)
            or base_name in chosen_names
            or CARGO_CONFIG_REGEX.search(name.lower()) is not None
            or CODE_CONFIG_FILE_REGEX.match(base_name) is not None
        ):
            watched.add(os.path.normpath(os.path.join(workspace, name)))
    return sorted(watched)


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


def compute_fingerprint(workspace):
    digest = hashlib.sha256()
    for path in list_watched_files(workspace):
        content = watched_content(path)
        if content is None:
            continue
        digest.update(os.fsencode(path) + b"\0")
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
