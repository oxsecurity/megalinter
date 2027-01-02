import os
import shutil

from megalinter import config
from megalinter.native.context import NativeError, current_platform
from megalinter.native.host_env import (
    ALLOWED_ENV_NAMES,
    ALLOWED_ENV_PREFIXES,
    PATH_NAME,
)
from megalinter.native.lock import compute_spec_hash
from megalinter.native.resolve import platform_native_install
from megalinter.native.runtimes import resolve_requirements
from megalinter.native.state import install_key, read_state


class Toolchain:
    def __init__(
        self, path_dirs=None, env=None, install_dir=None, version=None, host_tool=False
    ):
        self.path_dirs = path_dirs or []
        self.env = env or {}
        self.install_dir = install_dir
        self.version = version
        # The tool comes from the host (runtime_provided): it can be upgraded at any time
        self.host_tool = host_tool


def is_allowed_env_name(name, extra_allowed):
    upper = name.upper()
    return (
        upper in ALLOWED_ENV_NAMES
        or upper.startswith(ALLOWED_ENV_PREFIXES)
        or upper in extra_allowed
    )


def filter_environment(env, request_id, unsecured_variables=None):
    extra_allowed = {
        item.upper()
        for item in config.get_list(request_id, "NATIVE_ENV_ALLOWLIST", [])
        + list(unsecured_variables or [])
    }
    return {
        name: value
        for name, value in env.items()
        if is_allowed_env_name(name, extra_allowed) or name.upper() == PATH_NAME
    }


# Programs of an install, found as the run will find them. The ones of the host are left out
def find_installed_programs(install_dir, path_dirs, names):
    search_path = os.pathsep.join(path_dirs)
    root = os.path.join(os.path.abspath(install_dir), "")
    found = [shutil.which(name, path=search_path) for name in names]
    return [path for path in found if path and os.path.abspath(path).startswith(root)]


# The folder of an install can outlive its binary: an antivirus can delete it at any time
def is_binary_missing(entry, native_install):
    if native_install.get("method") != "binary":
        return False
    install_dir = entry["dir"]
    # Recorded by the installer. Absent from the installs of an older version of MegaLinter
    if not all(os.path.isfile(path) for path in entry.get("programs", [])):
        return True
    # The shim of a renamed binary stays when the binary is deleted
    for target in (native_install.get("executables") or {}).values():
        if isinstance(target, str):
            path = os.path.join(install_dir, *target.split("/"))
            if not (os.path.isfile(path) or os.path.isfile(path + ".exe")):
                return True
    return False


def installed_toolchain(home, key, resolved_native_install, policy="never"):
    state = read_state(home)
    spec_hash = compute_spec_hash(resolved_native_install)
    entry = state["installs"].get(install_key(key, spec_hash)) or state["linters"].get(
        key
    )
    if (
        not entry
        or entry.get("spec_hash") != spec_hash
        or entry.get("platform") != current_platform()
        or not os.path.isdir(entry["dir"])
        or is_binary_missing(
            entry,
            platform_native_install(resolved_native_install, current_platform()),
        )
    ):
        return None
    path_dirs = list(entry.get("path_dirs", []))
    env = dict(entry.get("env", {}))
    try:
        # An installed Python linter runs from its own virtual environment
        runtimes = resolve_requirements(
            [
                requirement
                for requirement in resolved_native_install.get("requires", [])
                if requirement["runtime"] != "python"
            ],
            home,
            policy,
        )
    except NativeError:
        return None
    for runtime in runtimes:
        if runtime.executable:
            path_dirs.append(os.path.dirname(runtime.executable))
        path_dirs.extend(runtime.path_dirs)
        env.update(runtime.env)
    return Toolchain(
        path_dirs,
        env,
        entry["dir"],
        entry.get("version"),
        host_tool="runtime_provided"
        in (
            resolved_native_install.get("method"),
            platform_native_install(resolved_native_install, current_platform()).get(
                "method"
            ),
        ),
    )


# isolated: the linter runs in the git hooks of a repository that is not approved
def build_subprocess_env(
    base_env, toolchain, request_id, unsecured_variables=None, isolated=False
):
    env = filter_environment(base_env, request_id, unsecured_variables)
    host_path = next(
        (value for name, value in base_env.items() if name.upper() == PATH_NAME), ""
    )
    env = {name: value for name, value in env.items() if name.upper() != PATH_NAME}
    env[PATH_NAME] = os.pathsep.join(
        [*toolchain.path_dirs, *([host_path] if host_path else [])]
    )
    # Linter outputs are read as UTF-8, like in the Docker image: Python tools must not
    # write with the Windows code page, which fails on the first non-latin character
    if os.name == "nt":
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
    env.update(toolchain.env)
    if isolated is True:
        # Python would otherwise import modules from the current folder (python -c, worker
        # processes): the analyzed repository could provide them
        env["PYTHONSAFEPATH"] = "1"
    return env
