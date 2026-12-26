# Facts helping users to decide whether they trust a community plugin of the catalog: age and
# activity of its repository, and how its install commands get what they install.
# These are facts and points to check, never a proof that a plugin is safe
import datetime
import hashlib
import json
import re
import shlex

from megalinter import config
from megalinter.plugin_factory import (
    COMMIT_REGEX,
    GITHUB_FILE_URL_REGEX,
    is_moving_plugin_url,
)

GITHUB_API_URL = "https://api.github.com/"
SCORECARD_API_URL = "https://api.scorecard.dev/projects/github.com/"
NEW_DAYS = 183
INACTIVE_DAYS = 548

# Categories of .automation/plugins.yml, in the order of the catalog
PLUGIN_CATEGORIES = {
    "security": "Security",
    "code_quality": "Code quality",
    "formats": "Formats and documents",
    "infrastructure": "Infrastructure and CI/CD",
    "ai": "AI",
    "other": "Other",
}

# Points to check of a plugin, in the order of display
TRUST_FLAGS = {
    "archived": {
        "label": "📦 Archived",
        "description": "The repository is archived: it no longer receives fixes",
    },
    "inactive": {
        "label": "💤 Inactive",
        "description": "Nothing was pushed to the repository for more than 18 months",
    },
    "new_repository": {
        "label": "🆕 New repository",
        "description": "The repository was less than 6 months old at the last check",
    },
    "new_owner": {
        "label": "👤 New owner",
        "description": "The GitHub account or organization owning the repository was less than "
        "6 months old at the last check",
    },
    "no_license": {
        "label": "📄 No license",
        "description": "GitHub finds no license in the repository",
    },
    "moving_url": {
        "label": "🔀 Moving URL",
        "description": "The descriptor URL of the catalog is not pinned: the author can change "
        "what the plugin runs at any time, without notice",
    },
    "unverified_install": {
        "label": "🔓 Unverified install",
        "description": "The install commands get software without a pinned version or without "
        "checking what they download",
    },
    "install_unknown": {
        "label": "❔ Install not checked",
        "description": "The descriptor could not be read: its install commands were not checked",
    },
    "repository_unknown": {
        "label": "❔ Repository not checked",
        "description": "The age, activity and license of the repository could not be checked",
    },
}

INSTALL_FINDINGS = {
    "pipe_to_shell": "A downloaded script is run directly",
    "unverified_download": "A file is downloaded without verifying its checksum or signature",
    "unpinned_package": "A package is installed without an exact version",
}
PIPE_TO_SHELL_REGEX = re.compile(
    r"\b(?:curl|wget)\b[^|;&]*\|\s*(?:sudo\s+)?(?:/\S*/)?(?:env\s+)?(?:ba|z|da|a)?sh\b"
    r"|\b(?:ba|z|da|a)?sh\s+(?:-\w+\s+)*[\"']?(?:\$\(|<\(|`)\s*(?:curl|wget)\b"
)
DOWNLOAD_REGEX = re.compile(r"\b(?:curl|wget)\s")
GIT_CLONE_REGEX = re.compile(r"\bgit\s+clone\b")
# curl and wget named there are installed or looked for, not run
TOOL_MENTION_REGEX = re.compile(
    r"\b(?:apk|apt|apt-get|dnf|yum)\s[^;&|\n]*|\b(?:command\s+-v|which)\s+\S+"
)
VERIFICATION_REGEX = re.compile(
    r"\b(?:sha(?:256|384|512)sum|shasum|minisign|cosign\s+verify|gh\s+attestation\s+verify)"
    r"|\bgpg2?\s[^;&|]*--verify"
)
COMMIT_IN_COMMAND_REGEX = re.compile(r"\b[0-9a-f]{40}\b")
EXACT_VERSION_REGEX = re.compile(r"^v?(?:\d[0-9A-Za-z.+-]*$|[0-9.]*\$)")
# npm and go resolve 1, 1.2 or 1.x to the last matching version
FULL_VERSION_REGEX = re.compile(r"^v?(?:\d+\.\d+\.\d+[0-9A-Za-z.+-]*$|[0-9.]*\$)")
REQUIREMENTS_FILE_REGEX = re.compile(r"^(?:-r|--requirement(?:=|$))")
VERSION_OPTION_REGEX = re.compile(r"^(?:--version|--vers|-v)(?:=(.*))?$")
# Options followed by a value, which is not a package
VALUE_OPTIONS = {
    "--index-url",
    "--extra-index-url",
    "--find-links",
    "--target",
    "--prefix",
    "--registry",
    "--python",
    "--root",
    "--source",
    "--constraint",
    "--features",
    "--no-binary",
    "--only-binary",
    "--trusted-host",
    "--progress-bar",
    "--cache-dir",
    "--install-dir",
    "--bindir",
}
# Short options depend on the tool: -f is --find-links for pip, --force for the others
SHORT_VALUE_OPTIONS = {
    "pip": {"-i", "-c", "-f", "-t"},
    "gem": {"-i", "-n"},
    "cargo": {"-F", "-j"},
}


def github_api_get(token=None):
    def get(url, retries=3):
        headers = {}
        # The token is sent to the GitHub API only
        if token and url.startswith(GITHUB_API_URL):
            headers["Authorization"] = f"Bearer {token}"
        response = config.http_get_with_retry(url, headers=headers, retries=retries)
        return response.status_code, response.text

    return get


def fetch_json(url, api, retries=3):
    try:
        status, text = api(url, retries)
        return status, json.loads(text) if status == 200 else None
    except (config.ConfigurationError, json.JSONDecodeError):
        return None, None


def days_since(day, date):
    return (datetime.date.fromisoformat(date) - datetime.date.fromisoformat(day)).days


# None when GitHub does not answer. The number of stars or the date of the last push are not
# returned: they would change the audit file and the documentation every day
def fetch_repository_info(repository, api, date):
    _status, repo = fetch_json(f"{GITHUB_API_URL}repos/{repository}", api)
    if repo is None:
        return None
    _status, owner = fetch_json(f"{GITHUB_API_URL}users/{repo['owner']['login']}", api)
    if owner is None:
        return None
    scorecard_status, _scorecard = fetch_json(
        f"{SCORECARD_API_URL}{repo['full_name']}", api, 1
    )
    last_push = (repo.get("pushed_at") or repo["created_at"])[:10]
    inactive = days_since(last_push, date) > INACTIVE_DAYS
    return {
        "name": repo["full_name"],
        "created_at": repo["created_at"][:10],
        "archived": repo.get("archived") is True,
        "license": (repo.get("license") or {}).get("spdx_id"),
        "inactive_since": last_push if inactive else None,
        "owner_type": repo["owner"]["type"],
        "owner_created_at": owner["created_at"][:10],
        "scorecard": {200: True, 404: False}.get(scorecard_status),
    }


# URL of the audited descriptor at the last commit changing it, None when it can not be proven
# that this commit has the audited content
def fetch_pinned_url(raw_url, descriptor_sha256, get, api):
    match = GITHUB_FILE_URL_REGEX.match(raw_url)
    if not match:
        return None
    owner, name, _ref_type, ref, path = match.groups()
    if COMMIT_REGEX.match(ref):
        return raw_url
    _status, commits = fetch_json(
        f"{GITHUB_API_URL}repos/{owner}/{name}/commits?path={path}&sha={ref}&per_page=1",
        api,
    )
    if not commits:
        return None
    pinned_url = (
        f"https://raw.githubusercontent.com/{owner}/{name}/{commits[0]['sha']}/{path}"
    )
    try:
        status, text = get(pinned_url, 2)
    except config.ConfigurationError:
        return None
    if (
        status != 200
        or hashlib.sha256(text.encode("utf-8")).hexdigest() != descriptor_sha256
    ):
        return None
    return pinned_url


def as_list(value):
    return value if isinstance(value, list) else []


# Commands of a plugin descriptor run by MegaLinter, on one line each
def plugin_commands(descriptor):
    if not isinstance(descriptor, dict):
        return []
    commands = []
    for item in [descriptor] + as_list(descriptor.get("linters")):
        if not isinstance(item, dict):
            continue
        install = item.get("install")
        if isinstance(install, dict):
            commands += as_list(install.get("dockerfile"))
        for key in ["pre_commands", "post_commands"]:
            commands += [
                command.get("command")
                for command in as_list(item.get(key))
                if isinstance(command, dict)
            ]
    return [
        re.sub(r"\\+[ \t]*\n", " ", command)
        for command in commands
        if isinstance(command, str)
    ]


def command_words(command):
    try:
        return shlex.split(command)
    except ValueError:
        return command.split()


def is_package_pinned(tool, package):
    # Local path: nothing is downloaded
    if package.startswith((".", "/")):
        return True
    if tool == "pip" and "==" in package:
        return "*" not in package
    if "git+" in package or "://" in package:
        return COMMIT_IN_COMMAND_REGEX.search(package) is not None
    if tool == "gem":
        return EXACT_VERSION_REGEX.match(package.partition(":")[2]) is not None
    # The first character is skipped: scope of a npm package (@scope/name)
    version = package[1:].rpartition("@")[2] if "@" in package[1:] else ""
    version_regex = FULL_VERSION_REGEX if tool in ["npm", "go"] else EXACT_VERSION_REGEX
    return (
        version_regex.match(version) is not None
        or COMMIT_REGEX.match(version) is not None
    )


# True when an option of the command gives the exact version of its packages
def has_exact_version_option(arguments):
    for word, next_word in zip(arguments, arguments[1:] + [""]):
        match = VERSION_OPTION_REGEX.match(word)
        if match:
            version = match.group(1)
            if version is None:
                version = next_word
            return EXACT_VERSION_REGEX.match(version.lstrip("= ")) is not None
    return False


# Index of the first word which is not an option nor the value of an option
def subcommand_index(words):
    skip_next = False
    for index, word in enumerate(words):
        if skip_next:
            skip_next = False
        elif word in VALUE_OPTIONS:
            skip_next = True
        elif not word.startswith("-"):
            return index
    return None


# (tool, arguments) of a command installing packages, None for the other commands
def package_install(words):
    names = [word.rsplit("/", 1)[-1].lstrip("(") for word in words]
    for index, name in enumerate(names):
        start = index + 1
        rest = names[start:]
        position = subcommand_index(rest)
        subcommand = None if position is None else rest[position]
        if re.match(r"^pip[\d.]*$|^pipx$", name) and subcommand == "install":
            tool = "pip"
        elif name == "uv" and rest[:2] == ["tool", "install"]:
            return "pip", words[start:][2:]
        elif name == "yarn" and rest[:2] == ["global", "add"]:
            return "npm", words[start:][2:]
        elif name in ["npm", "pnpm", "yarn"] and subcommand in ["install", "i", "add"]:
            tool = "npm"
        elif name in ["gem", "go", "cargo"] and subcommand == "install":
            tool = name
        else:
            continue
        start += position + 1
        return tool, words[start:]
    return None


def has_unpinned_package(command):
    for part in re.split(r"&&|\|\||[;|\n]", command):
        part = re.sub(r"\s(?:\d*|&)>{1,2}\s*\S+", " ", part)
        install = package_install(command_words(part))
        if install is None:
            continue
        tool, arguments = install
        # Hashes of every package are checked
        if "--require-hashes" in arguments:
            continue
        if tool in ["gem", "cargo"] and has_exact_version_option(arguments):
            continue
        value_options = VALUE_OPTIONS | SHORT_VALUE_OPTIONS.get(tool, set())
        skip_next = False
        for word in arguments:
            if skip_next:
                skip_next = False
            elif tool == "pip" and REQUIREMENTS_FILE_REGEX.match(word):
                return True
            elif word in value_options:
                skip_next = True
            elif not word.startswith("-") and not is_package_pinned(tool, word):
                return True
    return False


# A commit pins what git clones, not the files downloaded by the same command
def has_unverified_download(command):
    if VERIFICATION_REGEX.search(command):
        return False
    if DOWNLOAD_REGEX.search(TOOL_MENTION_REGEX.sub(" ", command)):
        return True
    return (
        GIT_CLONE_REGEX.search(command) is not None
        and COMMIT_IN_COMMAND_REGEX.search(command) is None
    )


# Heuristic: a plugin without finding is not proven to be safe
def install_findings(descriptor):
    findings = set()
    for command in plugin_commands(descriptor):
        if PIPE_TO_SHELL_REGEX.search(command):
            findings.add("pipe_to_shell")
        elif has_unverified_download(command):
            findings.add("unverified_download")
        if has_unpinned_package(command):
            findings.add("unpinned_package")
    return [finding for finding in INSTALL_FINDINGS if finding in findings]


def trust_flags(result, date):
    info = result.get("repository_info")
    flags = set()
    if info is None:
        flags.add("repository_unknown")
    else:
        if info["archived"]:
            flags.add("archived")
        if info["inactive_since"]:
            flags.add("inactive")
        if days_since(info["created_at"], date) < NEW_DAYS:
            flags.add("new_repository")
        if days_since(info["owner_created_at"], date) < NEW_DAYS:
            flags.add("new_owner")
        if info["license"] is None:
            flags.add("no_license")
    if is_moving_plugin_url(result["descriptor_url"]):
        flags.add("moving_url")
    if not isinstance(result.get("descriptor"), dict):
        flags.add("install_unknown")
    if result["install_findings"]:
        flags.add("unverified_install")
    return [flag for flag in TRUST_FLAGS if flag in flags]


# Adds the trust facts to the audit of a plugin. The facts that can not be fetched keep their
# previous value: an outage is not a change of the plugin
def add_trust(result, previous, get, api, date):
    previous = previous or {}
    repository = result.get("repository")
    info = fetch_repository_info(repository, api, date) if repository else None
    if previous.get("repository") == repository:
        previous_info = previous.get("repository_info")
        if info is None:
            info = previous_info
        elif info["scorecard"] is None:
            info["scorecard"] = (previous_info or {}).get("scorecard")
    result["repository_info"] = info
    if result["status"] != "unreachable" and result.get("raw_url"):
        pinned_url = fetch_pinned_url(
            result["raw_url"], result["descriptor_sha256"], get, api
        )
        same_descriptor = previous.get("raw_url") == result["raw_url"] and (
            previous.get("descriptor_sha256") == result["descriptor_sha256"]
        )
        if pinned_url is None and same_descriptor:
            pinned_url = previous.get("pinned_url")
        result["pinned_url"] = pinned_url
    result["install_findings"] = install_findings(result.get("descriptor"))
    result["flags"] = trust_flags(result, date)
    return result
