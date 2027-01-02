import copy
import logging
import os
import re
import shutil
import subprocess
import sys

import yaml
from megalinter import config
from megalinter.constants import DESCRIPTOR_YAML_LOADER
from megalinter.native import extract
from megalinter.native.context import (
    NativeError,
    cache_dir,
    current_libc,
    current_os_family,
    current_platform,
    is_posix,
    runtimes_dir,
)
from megalinter.native.download import fetch_verified
from megalinter.native.lock import load_runtime_lock, platform_lock
from megalinter.native.resolve import render_asset_template
from megalinter.native.state import install_lock, read_state, update_state
from megalinter.utils import get_descriptor_dir

VERSION_TIMEOUT_SECONDS = 30
CONSTRAINT_REGEX = re.compile(r"^\s*(>=|<=|==|>|<|~)?\s*(\d+(?:\.\d+)*)\s*$")
POLICIES = ["ask", "auto", "never"]


class RuntimeInfo:
    def __init__(
        self, name, version, source, executable=None, path_dirs=None, env=None
    ):
        self.name = name
        self.version = version
        self.source = source
        self.executable = executable
        self.path_dirs = path_dirs or []
        self.env = env or {}


# The catalog and the runtimes found on the host do not change during a run: they were
# read again for each native linter (one "--version" process per linter and runtime)
RUNTIME_CATALOG_CACHE: dict[str, dict] = {}
HOST_RUNTIME_CACHE: dict[tuple[str, str], RuntimeInfo] = {}


def load_runtime_catalog():
    catalog_file = os.path.join(get_descriptor_dir(), "native-runtimes.yml")
    if catalog_file not in RUNTIME_CATALOG_CACHE:
        with open(catalog_file, "r", encoding="utf-8") as f:
            RUNTIME_CATALOG_CACHE[catalog_file] = yaml.load(
                f, Loader=DESCRIPTOR_YAML_LOADER
            )["runtimes"]
    return copy.deepcopy(RUNTIME_CATALOG_CACHE[catalog_file])


def version_tuple(version):
    numbers = re.findall(r"\d+", version.split("+")[0])
    return tuple(int(number) for number in numbers)


def compare(current, operator, wanted):
    length = max(len(current), len(wanted))
    current = current + (0,) * (length - len(current))
    padded = wanted + (0,) * (length - len(wanted))
    if operator == ">=":
        return current >= padded
    if operator == ">":
        return current > padded
    if operator == "<=":
        return current <= padded
    if operator == "<":
        return current < padded
    if operator == "~":
        # Compatible release: ~8.3.16 means >=8.3.16 and <8.4, ~8.3 means >=8.3 and <9
        upper = wanted[:-1] if len(wanted) > 1 else wanted
        upper = upper[:-1] + (upper[-1] + 1,)
        return current >= padded and compare(current, "<", upper)
    return current == padded


# "X || Y": alternatives, "X, Y": all clauses of an alternative
def satisfies(version, constraint):
    if not constraint:
        return True
    current = version_tuple(version)
    for alternative in constraint.split("||"):
        clauses = [clause for clause in alternative.split(",") if clause.strip()]
        matches = []
        for clause in clauses:
            match = CONSTRAINT_REGEX.match(clause)
            if match is None:
                raise NativeError(f"Unsupported version constraint: {constraint}")
            matches.append(
                compare(current, match.group(1) or "==", version_tuple(match.group(2)))
            )
        if all(matches):
            return True
    return False


# Only found runtimes are cached: a missing one can be installed during the same process
# (.automation/native_ci.py), and looking for it again is cheap (no process started)
def detect_on_host(name, definition, search_path=None):
    cache_key = (name, search_path or os.environ.get("PATH", ""))
    if cache_key in HOST_RUNTIME_CACHE:
        return HOST_RUNTIME_CACHE[cache_key]
    found_runtime = find_on_host(name, definition, search_path)
    if found_runtime is not None:
        HOST_RUNTIME_CACHE[cache_key] = found_runtime
    return found_runtime


# Version managers (asdf, mise, rustup...) and some runtimes (.NET, Go) choose the program to
# run from files of the current folder and of its parents. In the analyzed repository, a
# committed file would choose what runs, before the user approved anything. The root of the
# system drive has no parent, and only an administrator can create files in it
def detection_folder():
    if is_posix():
        return "/"
    system_root = os.environ.get("SystemRoot", r"C:\Windows")
    return os.path.splitdrive(system_root)[0] + "\\"


# Only in the absolute folders of PATH: the relative ones (".", "node_modules/.bin") and the
# current folder, where Windows looks first, are in the analyzed repository. npx adds the
# absolute node_modules/.bin of the repository and of its parents by itself, before the others
def is_trusted_folder(folder):
    if not os.path.isabs(folder):
        return False
    parent, name = os.path.split(os.path.normcase(os.path.normpath(folder)))
    return name != ".bin" or os.path.basename(parent) != "node_modules"


def find_host_executable(name, search_path=None):
    search_path = search_path or os.environ.get("PATH", os.defpath)
    for folder in dict.fromkeys(search_path.split(os.pathsep)):
        if is_trusted_folder(folder):
            found = shutil.which(os.path.join(folder, name))
            if found is not None:
                return found
    return None


def find_on_host(name, definition, search_path=None):
    detect = definition["detect"]
    for executable in detect["executables"]:
        found = find_host_executable(executable, search_path)
        if found is None:
            continue
        command = [
            found if part == "{{EXECUTABLE}}" else part
            for part in detect["version_command"]
        ]
        try:
            process = subprocess.run(
                command,
                cwd=detection_folder(),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=VERSION_TIMEOUT_SECONDS,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        output = process.stdout.decode("utf-8", errors="replace")
        match = re.search(detect["version_regex"], output)
        if match:
            version = match.group(1)
            # Java 8 and older report 1.x
            if name == "java" and version.startswith("1."):
                version = version[2:]
            executable_dir = os.path.dirname(os.path.realpath(found))
            env = {
                key: value.replace("{{EXECUTABLE_DIR}}", executable_dir)
                for key, value in (detect.get("env") or {}).items()
            }
            return RuntimeInfo(name, version, "host", executable=found, env=env)
    return None


def provisioned_runtime_dir(home, name, version):
    return os.path.join(runtimes_dir(home), name, version)


def platform_provision(definition):
    provision = definition.get("provision") or {}
    overrides = (provision.get("overrides") or {}).get(current_platform(), {})
    return {
        key: value for key, value in provision.items() if key != "overrides"
    } | overrides


def provisioned_info(home, name, definition):
    provision = platform_provision(definition)
    state_entry = read_state(home)["runtimes"].get(name)
    if not state_entry or state_entry.get("platform") != current_platform():
        return None
    install_dir = state_entry["dir"]
    if not os.path.isdir(install_dir):
        return None
    path_dirs = [os.path.join(install_dir, p) for p in provision.get("path", ["."])]
    env = {
        key: value.replace("{{NATIVE_INSTALL_DIR}}", install_dir)
        for key, value in (provision.get("env") or {}).items()
    }
    return RuntimeInfo(
        name, state_entry["version"], "provisioned", path_dirs=path_dirs, env=env
    )


def can_provision(definition):
    provision = platform_provision(definition)
    if not provision:
        return False
    if provision.get("via") == "uv":
        return shutil.which("uv") is not None
    if provision.get("libc") == "glibc" and current_libc() == "musl":
        return False
    return current_platform() in (provision.get("assets") or {}) or "any" in (
        provision.get("assets") or {}
    )


def suggest_command(definition):
    return (definition.get("suggest") or {}).get(current_os_family())


def provision_runtime(name, definition, home, offline=False):
    lock = load_runtime_lock(name)
    entry = platform_lock(lock, current_platform())
    version = entry["version"]
    install_dir = provisioned_runtime_dir(home, name, version)
    if os.path.isdir(install_dir):
        shutil.rmtree(install_dir)
    temp_dir = install_dir + ".tmp"
    if os.path.isdir(temp_dir):
        shutil.rmtree(temp_dir)
    archives_url = platform_provision(definition).get("archives_url")
    for asset in entry["assets"]:
        fallback_url = None
        if archives_url:
            asset_name = os.path.basename(asset["url"])
            fallback_url = render_asset_template(archives_url, version, asset_name)
        archive = fetch_verified(
            asset["url"],
            asset["sha256"],
            asset.get("size"),
            cache_dir(home),
            offline,
            fallback_url=fallback_url,
        )
        extract.extract_archive(
            archive,
            asset.get("archive", "none"),
            temp_dir,
            asset.get("strip_components", 0),
            asset.get("name"),
        )
    os.makedirs(os.path.dirname(install_dir), exist_ok=True)
    os.replace(temp_dir, install_dir)
    update_state(
        home,
        "runtimes",
        name,
        {"version": version, "dir": install_dir, "platform": current_platform()},
    )
    logging.info(f"[native] Installed runtime {name} {version} in {install_dir}")
    return provisioned_info(home, name, definition)


def ask_user(question):
    if not sys.stdin.isatty():
        return False
    try:
        answer = input(f"{question} [y/N] ")
    except EOFError:
        # Windows reports the NUL device (no input at all) as a terminal
        logging.info("")
        return False
    return answer.strip().lower() in ("y", "yes")


def is_host_ignored():
    return config.get(None, "NATIVE_IGNORE_HOST_RUNTIMES", "false") == "true"


def find_runtime(name, constraint, home, policy="ask", offline=False, catalog=None):
    catalog = catalog or load_runtime_catalog()
    definition = catalog[name]
    provisioned = provisioned_info(home, name, definition)
    if provisioned and satisfies(provisioned.version, constraint):
        return provisioned
    ignore_host = is_host_ignored()
    host = None if ignore_host else detect_on_host(name, definition)
    if host and satisfies(host.version, constraint):
        return host
    if (
        ignore_host is False
        and name == "python"
        and satisfies(".".join(str(part) for part in sys.version_info[:3]), constraint)
    ):
        return RuntimeInfo(
            name,
            ".".join(str(part) for part in sys.version_info[:3]),
            "host",
            executable=sys.executable,
        )
    if can_provision(definition) and platform_provision(definition).get("via") != "uv":
        wanted = f"{name} {constraint or ''}".strip()
        if policy == "auto" or (
            policy == "ask"
            and ask_user(f"{wanted} is required. Install it in {runtimes_dir(home)}?")
        ):
            with install_lock(home):
                # Installed by another run while this one was waiting
                provisioned = provisioned_info(home, name, definition)
                if provisioned and satisfies(provisioned.version, constraint):
                    return provisioned
                return provision_runtime(name, definition, home, offline)
    return None


def missing_runtime_message(name, constraint, definition):
    message = f"Runtime {name}{(' ' + constraint) if constraint else ''} not found."
    command = suggest_command(definition)
    if command:
        message += f" Install it with: {command}."
    if can_provision(definition):
        message += (
            " Or allow MegaLinter to install it with NATIVE_INSTALL_RUNTIMES=auto."
        )
    # The version manager can give a suitable version in the repository only
    if not is_host_ignored() and any(
        find_host_executable(executable)
        for executable in definition["detect"]["executables"]
    ):
        message += (
            " If you use a version manager, set its default version: the version files of "
            "the repository are not used to look for a runtime."
        )
    return message


def resolve_requirements(requirements, home, policy="ask", offline=False):
    catalog = load_runtime_catalog()
    infos = []
    for requirement in requirements or []:
        name = requirement["runtime"]
        info = find_runtime(
            name, requirement.get("version"), home, policy, offline, catalog
        )
        if info is None:
            raise NativeError(
                missing_runtime_message(name, requirement.get("version"), catalog[name])
            )
        infos.append(info)
    return infos
