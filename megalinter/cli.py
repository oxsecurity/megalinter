import argparse
import json
import logging
import os
import shutil
import signal
import sys
import uuid

import megalinter
from megalinter import config, linter_processes
from megalinter.__about__ import __version__
from megalinter.native import approval, config_writer, hooks
from megalinter.native import selection as native_selection
from megalinter.native import suggest as native_suggest
from megalinter.native.catalog import load_native_specs
from megalinter.native.context import (
    NativeError,
    cache_dir,
    current_libc,
    current_platform,
    find_git_bash,
    is_root,
    megalinter_home,
    require_git_bash,
)
from megalinter.native.installer import NativeInstaller
from megalinter.native.lock import check_lock_fresh, lock_path
from megalinter.native.resolve import resolve_native_install
from megalinter.native.runtimes import (
    POLICIES,
    detect_on_host,
    load_runtime_catalog,
    provisioned_info,
)
from megalinter.native.state import install_lock
from megalinter.run import enable_crash_diagnostics

EXIT_ERROR = 2
ALWAYS_APPROVE_WARNING = """DANGER: always approve {workspace} on this machine?

Everything the MegaLinter configuration of this repository asks for will be used, without any
question, by the git hooks and by --native: commands, plugins, executables, remote
configuration, servers, and the variables of your environment given to the linters.

This does not end when the configuration changes. ANY future commit in this folder, including
one from the branch or the pull request of somebody else that you check out, can run code on
this machine with your rights, and read your files and your secrets.

--approve-repo is safer: it asks again when the configuration changes.
"""


def build_parser():
    parser = argparse.ArgumentParser(
        prog="megalinter",
        description="Run MegaLinter natively (without Docker), install and manage native linters",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser(
        "run", help="Lint a folder with the linters listed in NATIVE_LINTERS"
    )
    run.add_argument(
        "--input", default=None, help="Folder to lint (default: current folder)"
    )
    run.add_argument(
        "--trust-repo-commands",
        action="store_true",
        help=(
            "Run PRE_COMMANDS / POST_COMMANDS, load PLUGINS and fetch remote EXTENDS declared by the "
            "analyzed repository. Only for repositories you fully trust"
        ),
    )
    add_always_approve_argument(run)
    run.add_argument(
        "--runtimes",
        choices=POLICIES,
        default=None,
        help="Policy to install missing language runtimes (default: ask)",
    )
    add_report_arguments(run)

    prerun = commands.add_parser(
        "prerun",
        help=(
            "Analyze the repository without running any linter: suggest the linters "
            "to run natively and the configuration improvements"
        ),
    )
    prerun.add_argument(
        "--input", default=None, help="Folder to analyze (default: current folder)"
    )
    add_always_approve_argument(prerun)
    prerun.add_argument(
        "--runtimes",
        choices=POLICIES,
        default=None,
        help="Policy to install missing language runtimes (default: ask)",
    )

    setup = commands.add_parser(
        "setup",
        help=(
            "Choose the linters to run natively, write them in NATIVE_LINTERS, "
            "install them and run a first lint"
        ),
    )
    setup.add_argument(
        "--linters",
        default=None,
        help=(
            "Comma separated linter keys to use (example: PYTHON_BLACK,JAVASCRIPT_ES). "
            "They are added to the NATIVE_LINTERS already configured (use --replace to "
            "replace the list). Without it, the suggestion is shown and asked in a terminal"
        ),
    )
    setup.add_argument(
        "--replace",
        action="store_true",
        help="With --linters: replace the NATIVE_LINTERS already configured instead of adding to them",
    )
    setup.add_argument(
        "--input",
        default=None,
        help="Folder holding the configuration (default: current folder)",
    )
    setup.add_argument(
        "--runtimes",
        choices=POLICIES,
        default=None,
        help="Policy to install missing language runtimes (default: ask)",
    )
    setup.add_argument(
        "--no-run",
        action="store_true",
        help="Only write the configuration and install the linters",
    )
    add_report_arguments(setup)

    install = commands.add_parser(
        "install-linters",
        help="Install the linters listed in NATIVE_LINTERS (or the ones given as arguments)",
    )
    install.add_argument(
        "linters", nargs="*", help="Linter keys, example: PYTHON_BLACK"
    )
    install.add_argument(
        "--all",
        action="store_true",
        help=(
            "Install every linter matching the configuration. Discouraged: slower, and you must "
            "fully trust the security of all of them"
        ),
    )
    install.add_argument(
        "--input",
        default=None,
        help="Folder holding the configuration (default: current folder)",
    )
    install.add_argument(
        "--runtimes",
        choices=POLICIES,
        default=None,
        help="Policy to install missing language runtimes (default: ask)",
    )
    install.add_argument(
        "--force", action="store_true", help="Reinstall even when already installed"
    )

    uninstall = commands.add_parser(
        "uninstall-linters", help="Remove installed linters"
    )
    uninstall.add_argument("linters", nargs="+")

    listing = commands.add_parser(
        "list-linters", help="Show the native status of every linter"
    )
    listing.add_argument("--json", action="store_true")

    install_hooks = commands.add_parser(
        "install-hooks",
        help=(
            "Install git hooks running the linters of NATIVE_LINTERS on each commit "
            "(without the pre-commit framework)"
        ),
    )
    install_hooks.add_argument(
        "hooks",
        nargs="*",
        help="pre-commit (default: staged files), pre-push (whole repository)",
    )
    install_hooks.add_argument(
        "--force",
        action="store_true",
        help="Replace existing hooks, kept to be put back by uninstall-hooks",
    )
    add_folder_argument(install_hooks)
    install_hooks.add_argument("--runtimes", choices=POLICIES, default=None)

    add_folder_argument(
        commands.add_parser(
            "uninstall-hooks", help="Remove the git hooks installed by MegaLinter"
        )
    )
    add_folder_argument(
        commands.add_parser(
            "approve-repo",
            help=(
                "Allow, on this machine, the commands of this repository and the linters "
                "able to run its code, until its configuration changes"
            ),
        )
    )
    add_folder_argument(
        commands.add_parser(
            "always-approve-repo",
            help=(
                "DANGEROUS: allow, on this machine, everything the configuration of this "
                "repository asks for, whatever it becomes. Any future commit, also from "
                "somebody else, can then run code on this machine"
            ),
        )
    )
    add_folder_argument(
        commands.add_parser(
            "revoke-repo",
            help="Remove the approval given with approve-repo or always-approve-repo",
        )
    )
    hook = commands.add_parser("hook", help="Called by the installed git hooks")
    hook.add_argument("hook", choices=hooks.HOOK_NAMES)

    commands.add_parser("doctor", help="Check the native mode prerequisites")

    check_plugin = commands.add_parser(
        "check-plugin",
        help="Check plugin descriptors against the requirements of the plugins catalog",
    )
    check_plugin.add_argument(
        "descriptors",
        nargs="+",
        help="Path or https URL of a <name>.megalinter-descriptor.yml file",
    )
    check_plugin.add_argument("--json", action="store_true")

    cache = commands.add_parser("cache", help="Manage the download and linter caches")
    cache.add_argument("action", choices=["prune"])
    return parser


def add_folder_argument(parser):
    parser.add_argument(
        "--input", default=None, help="Root of the repository (default: current folder)"
    )


def add_always_approve_argument(parser):
    parser.add_argument(
        "--always-approve-repo",
        action="store_true",
        help=(
            "DANGEROUS: use everything the configuration of the repository asks for, for this "
            "run only. Never for the pull request of somebody that you do not trust"
        ),
    )


def add_report_arguments(parser):
    parser.add_argument(
        "--json",
        action="store_true",
        help="Generate the JSON report (JSON_REPORTER=true)",
    )
    parser.add_argument(
        "--sarif",
        action="store_true",
        help="Generate the SARIF report (SARIF_REPORTER=true)",
    )


def prepare_environment(arguments):
    os.environ["MEGALINTER_NATIVE"] = "true"
    if getattr(arguments, "json", False):
        os.environ["JSON_REPORTER"] = "true"
    if getattr(arguments, "sarif", False):
        os.environ["SARIF_REPORTER"] = "true"
    workspace = os.path.abspath(getattr(arguments, "input", None) or os.getcwd())
    if not os.path.isdir(workspace):
        raise NativeError(f"Folder not found: {workspace}")
    os.environ["DEFAULT_WORKSPACE"] = workspace
    if getattr(arguments, "trust_repo_commands", False):
        os.environ["NATIVE_TRUST_REPO_COMMANDS"] = "true"
    if getattr(arguments, "always_approve_repo", False):
        approval.trust_repository("for this run only")
    if getattr(arguments, "runtimes", None):
        os.environ["NATIVE_INSTALL_RUNTIMES"] = arguments.runtimes
    config.refresh_env_snapshot()
    return workspace


def command_run(arguments):
    workspace = prepare_environment(arguments)
    approval.apply_approval(megalinter_home(), workspace)
    logging.info(
        "MegaLinter native mode is in beta: please report problems at "
        "https://github.com/oxsecurity/megalinter/issues"
    )
    enable_crash_diagnostics()
    linter = megalinter.Megalinter({"cli": True, "request_id": str(uuid.uuid1())})
    linter.run()
    return 0


def run_native_prerun():
    os.environ["MEGALINTER_PRERUN"] = "true"
    config.refresh_env_snapshot()
    try:
        mega_linter = megalinter.Megalinter(
            {"cli": True, "request_id": str(uuid.uuid1())}
        )
        mega_linter.run()
    finally:
        del os.environ["MEGALINTER_PRERUN"]
        config.refresh_env_snapshot()
    return mega_linter


def command_prerun(arguments):
    workspace = prepare_environment(arguments)
    approval.trust_always_approved(megalinter_home(), workspace)
    run_native_prerun()
    return 0


def parse_linter_keys(value):
    keys = [key.strip().upper() for key in value.split(",") if key.strip() != ""]
    if len(keys) == 0:
        raise NativeError("No linter chosen")
    known = {spec.key for spec in load_native_specs()}
    unknown = sorted(set(keys) - known)
    if len(unknown) > 0:
        raise NativeError(native_selection.unknown_linters_message(unknown))
    return keys


def read_answer(question):
    try:
        return input(question).strip().lower()
    except EOFError:
        # Windows reports the NUL device (no input at all) as a terminal
        raise NativeError("Setup cancelled: no answer was given") from None


def ask_native_linters(suggestion):
    recommended = suggestion["values"]
    logging.info(
        "Linters proposed for native mode (CI keeps running every active linter):"
    )
    logging.info("\n".join(native_suggest.format_native_rows(suggestion["details"])))
    if not sys.stdin.isatty():
        raise NativeError(
            "Choose the linters to run natively, for example: megalinter setup --linters "
            + ",".join(recommended)
        )
    answer = read_answer(
        f"Run these {len(recommended)} linters natively? [Y/n/e (edit the list)] "
    )
    if answer in ("", "y", "yes"):
        return recommended
    if answer in ("e", "edit"):
        return parse_linter_keys(
            read_answer("Linters to run natively (comma separated keys): ")
        )
    raise NativeError("Setup cancelled")


def choose_native_linters(arguments, prerun_report, configured):
    if arguments.linters:
        return parse_linter_keys(arguments.linters)
    suggestion = next(
        (
            item
            for item in prerun_report["suggestions"]
            if native_suggest.is_native_suggestion(item)
        ),
        None,
    )
    if suggestion is not None:
        return ask_native_linters(suggestion)
    if len(configured) > 0:
        return configured
    raise NativeError(
        "No linter of this repository can run without Docker: use Docker "
        "(npx mega-linter-runner without --native)"
    )


def command_setup(arguments):
    workspace = prepare_environment(arguments)
    approval.trust_always_approved(megalinter_home(), workspace)
    mega_linter = run_native_prerun()
    # LOG_LEVEL of the repository must not hide the linters proposed below
    show_all_messages()
    config_file = config_writer.find_config_file(workspace)
    configured = config_writer.read_configured_linters(config_file)
    keys = choose_native_linters(arguments, mega_linter.prerun_report, configured)
    if arguments.linters and not arguments.replace:
        # Linters given as arguments are added to the ones already listed
        keys = configured + [key for key in keys if key not in configured]
    if keys != configured:
        config_writer.write_native_linters(config_file, keys)
        logging.info(f"NATIVE_LINTERS written in {config_file}: {', '.join(keys)}")
        removed = [key for key in configured if key not in keys]
        if removed:
            logging.warning(
                f"NATIVE_LINTERS replaced the linters already listed: {', '.join(removed)} "
                "are no longer run natively (CI is not affected). "
                "To keep them, list them again with the new ones"
            )
    install_explicit_linters(argparse.Namespace(linters=keys, force=False))
    if arguments.no_run:
        return 0
    return command_run(arguments)


def command_install_linters(arguments):
    workspace = prepare_environment(arguments)
    home = megalinter_home()
    # The linters its remote configuration and its plugins add are installed too
    approval.trust_always_approved(home, workspace)
    if arguments.linters:
        return install_explicit_linters(arguments)
    if arguments.all:
        os.environ["NATIVE_LINTERS"] = native_selection.ALL_KEYWORD
    os.environ["NATIVE_MISSING_LINTERS"] = "install"
    megalinter.Megalinter({"cli": True, "request_id": str(uuid.uuid1())})
    return 0


def install_explicit_linters(arguments):
    specs = load_native_specs()
    by_key = {spec.key: spec for spec in specs}
    unknown = [key for key in arguments.linters if key not in by_key]
    if unknown:
        raise NativeError("Unknown linter(s): " + ", ".join(unknown))
    installer = NativeInstaller()
    errors = []
    for key in arguments.linters:
        try:
            installer.install(by_key[key], force=arguments.force)
            logging.info(f"{key}: installed")
        except NativeError as e:
            logging.error(f"{key}: {e}")
            errors.append(key)
    if errors:
        raise NativeError("Not installed: " + ", ".join(errors))
    return 0


def command_uninstall_linters(arguments):
    by_key = {spec.key: spec for spec in load_native_specs()}
    installer = NativeInstaller()
    for key in arguments.linters:
        if key not in by_key:
            raise NativeError(f"Unknown linter: {key}")
        removed = installer.uninstall(by_key[key])
        logging.info(f"{key}: {'removed' if removed else 'was not installed'}")
    return 0


def command_list_linters(arguments):
    installer = NativeInstaller()
    rows = []
    for spec in load_native_specs():
        if spec.linter.get("disabled") is True:
            reason = spec.linter.get("disabled_reason", "disabled in MegaLinter")
            rows.append({"linter": spec.key, "status": "disabled", "reason": reason})
            continue
        status, reason = installer.status(spec)
        row = {"linter": spec.key, "status": status, "reason": reason}
        if resolve_native_install(spec)["method"] == "runtime_provided":
            # The tool comes from the host: MegaLinter only knows the version of its Docker image
            row["host_tool"] = True
            row["docker_version"] = installer.pinned_host_version(spec)
        rows.append(row)
    if arguments.json:
        logging.info(json.dumps(rows, indent=2))
        return 0
    for row in rows:
        suffix = f" - {row['reason']}" if row["reason"] else ""
        if row.get("host_tool") and row["status"] != "unsupported":
            suffix += " - uses the version installed on this machine"
            if row["docker_version"]:
                suffix += f" (Docker image: {row['docker_version']})"
        logging.info(f"{row['linter']:<40} {row['status']}{suffix}")
    return 0


def command_doctor(arguments):
    problems = 0
    home = megalinter_home()
    logging.info(f"Platform: {current_platform()} ({current_libc()})")
    logging.info(f"MEGALINTER_HOME: {home}")
    folder = os.getcwd()
    logging.info(
        f"Approval of {folder}: {approval.approval_status(home, folder)} "
        "(none, approved, changed since its approval, or always)"
    )
    if is_root():
        logging.warning("Running as root: native mode is meant to run as a normal user")
    if sys.platform == "win32":
        try:
            logging.info(f"Git Bash: {require_git_bash()}")
        except NativeError as e:
            logging.error(str(e))
            problems += 1
    elif find_git_bash() is None:
        logging.error("bash not found")
        problems += 1
    uv = shutil.which("uv")
    logging.info(
        f"uv: {uv or 'not found (python linters then need a matching host python)'}"
    )
    catalog = load_runtime_catalog()
    for name, definition in catalog.items():
        host = detect_on_host(name, definition)
        provisioned = provisioned_info(home, name, definition)
        found = provisioned or host
        logging.info(
            f"runtime {name}: {found.version + ' (' + found.source + ')' if found else 'not found'}"
        )
    stale = 0
    for spec in load_native_specs():
        # Disabled linters have no lock: they can not be installed at all
        if spec.linter.get("disabled") is True:
            continue
        try:
            from_lock = os.path.isfile(lock_path(spec.key))
            if not from_lock:
                stale += 1
                continue
            with open(lock_path(spec.key), "r", encoding="utf-8") as f:
                check_lock_fresh(spec.key, resolve_native_install(spec), json.load(f))
        except NativeError:
            stale += 1
    if stale > 0:
        logging.warning(
            f"{stale} linter lock(s) missing or stale: those linters are temporarily unavailable natively"
        )
    return 1 if problems else 0


def command_install_hooks(arguments):
    names = list(dict.fromkeys(arguments.hooks))
    unknown = [name for name in names if name not in hooks.HOOK_NAMES]
    if len(unknown) > 0:
        raise NativeError(
            f"Unknown hook(s): {', '.join(unknown)}. "
            f"Available: {', '.join(hooks.HOOK_NAMES)}"
        )
    workspace = prepare_environment(arguments)
    home = megalinter_home()
    hooks.check_repository_root(workspace)
    # A hook keeps its version of MegaLinter: installing one again renews all of them
    present = hooks.installed_hooks(workspace)
    names += [name for name in present if name not in names]
    names = names or list(hooks.DEFAULT_HOOKS)
    # Not in the repository, where the hooks would lint them
    use_hook_report_folder(home, workspace)
    if len(native_selection.configured_native_linters(None)) == 0 and not any(
        approval.read_yaml(path).get("NATIVE_LINTERS")
        for path in approval.list_megalinter_config_files(workspace)
    ):
        raise NativeError(
            "NATIVE_LINTERS is not defined: choose the linters first with "
            "npx mega-linter-runner@beta --native-setup"
        )
    # The hooks never download anything: the linters are installed now
    command_install_linters(
        argparse.Namespace(
            linters=[], all=False, input=workspace, runtimes=arguments.runtimes
        )
    )
    show_all_messages()
    for path in hooks.install_hooks(workspace, home, names, arguments.force):
        logging.info(f"Git hook installed: {path}")
    status = approval.approval_status(home, workspace)
    if status not in ("approved", "always"):
        if sys.stdin.isatty():
            return command_approve_repo(arguments, optional=True)
        logging.warning(native_selection.APPROVAL_NEEDED_MESSAGE)
    return 0


def command_uninstall_hooks(arguments):
    workspace = prepare_environment(arguments)
    removed = hooks.uninstall_hooks(workspace, megalinter_home())
    logging.info(
        f"Git hooks removed: {', '.join(removed)}"
        if removed
        else "No git hook of MegaLinter in this repository"
    )
    return 0


# Loading MegaLinter applies the LOG_LEVEL of the repository, which must not hide what the
# user is asked to approve
def show_all_messages():
    logger = logging.getLogger()
    logger.setLevel(logging.INFO)
    for handler in logger.handlers:
        handler.setLevel(logging.NOTSET)


def command_approve_repo(arguments, optional=False):
    show_all_messages()
    workspace = prepare_environment(arguments)
    # The hooks and --native look for the approval of the repository, not of a subfolder
    hooks.check_repository_root(workspace)
    home = megalinter_home()
    if approval.is_always_approved(home, workspace):
        logging.warning(
            "This repository is always approved on this machine, whatever its configuration "
            "becomes. To be asked again after a change, use --revoke-repo first"
        )
        return 0
    # Computed before the question: a change made meanwhile is not approved
    fingerprint = approval.compute_fingerprint(workspace)
    logging.info(f"Approve {workspace} on this machine?")
    logging.info(
        "The linters able to run its code (eslint, pylint...) will run in the git hooks, "
        "with your rights. An approval is asked again when one of these files changes, "
        "except the comments and the timeout, error blocking and display settings of the "
        "MegaLinter configuration:"
    )
    logging.info(
        "\n".join(
            f"- {approval.printable(path)}"
            for path in approval.list_watched_files(workspace)
        )
    )
    commands = approval.list_repository_commands(workspace)
    if len(commands) > 0:
        logging.info("These commands will also run, in the hooks and with --native:")
        logging.info(
            "\n".join(f"- {approval.printable(command)}" for command in commands)
        )
    logging.info(
        "The other files these commands and configurations call are not watched: approve "
        "only a repository whose contributors you trust."
    )
    # Never from a script or a coding agent: the decision belongs to the user
    if not sys.stdin.isatty():
        raise NativeError("Run this command in an interactive terminal to approve")
    try:
        answer = input("Approve? [y/N] ").strip().lower()
    except EOFError:
        answer = ""
    if answer not in ("y", "yes"):
        logging.info("Not approved")
        return 0 if optional else 1
    approval.approve(home, workspace, fingerprint)
    logging.info("Approved. Remove the approval with --revoke-repo")
    return 0


# No option skips the question: a script or a coding agent must not store it
def command_always_approve_repo(arguments):
    show_all_messages()
    workspace = prepare_environment(arguments)
    hooks.check_repository_root(workspace)
    if not sys.stdin.isatty():
        raise NativeError(
            "--always-approve-repo is stored only after a confirmation in an interactive "
            "terminal. --native --always-approve-repo applies to one run, and stores nothing. "
            "Docker does not need it"
        )
    logging.warning(
        ALWAYS_APPROVE_WARNING.format(workspace=approval.printable(workspace))
    )
    # A whole word: "y" is typed without reading
    try:
        answer = input('Type "always" to accept this risk: ').strip().lower()
    except EOFError:
        answer = ""
    if answer != approval.ALWAYS_KEY:
        logging.info("Not approved")
        return 1
    approval.approve_always(megalinter_home(), workspace)
    logging.info("Always approved. Remove the approval with --revoke-repo")
    return 0


def command_revoke_repo(arguments):
    workspace = prepare_environment(arguments)
    revoked = approval.revoke(megalinter_home(), workspace)
    logging.info("Approval removed" if revoked else "This repository was not approved")
    return 0


def prepare_hook_environment(hook):
    os.environ["MEGALINTER_GIT_HOOK"] = "true"
    # A commit never waits for a download or a question
    os.environ["NATIVE_MISSING_LINTERS"] = "fail"
    os.environ["NATIVE_INSTALL_RUNTIMES"] = "never"
    os.environ["NATIVE_OFFLINE"] = "true"
    # The fixes are added to the commit: they are not a reason to refuse it
    os.environ["FAIL_IF_UPDATED_SOURCES"] = "false"
    os.environ["LLM_ADVISOR_ENABLED"] = "false"
    os.environ.setdefault("LOG_LEVEL", "WARNING")
    os.environ.setdefault("PRINT_ALPACA", "false")
    if hook == "pre-commit":
        # Linters in project mode do not check the files of the commit only
        os.environ["SKIP_CLI_LINT_MODES"] = "project"
    else:
        # Commits are already made: their files must not change
        os.environ["APPLY_FIXES"] = "none"


# The reports of the hooks stay in MEGALINTER_HOME: they would otherwise be files to commit
def use_hook_report_folder(home, workspace):
    # The ones of the other runs are not linted either
    os.environ["MEGALINTER_REPOSITORY_REPORT_FOLDERS"] = ",".join(
        approval.list_report_folders(workspace)
    )
    os.environ["REPORT_OUTPUT_FOLDER"] = os.path.join(
        hooks.state_folder(home, workspace), "reports"
    )


def warn_version_mismatch(config_file):
    pinned = (
        approval.read_yaml(config_file).get("NATIVE_VERSION")
        if os.path.isfile(config_file)
        else None
    )
    if pinned is not None and str(pinned) != __version__:
        logging.warning(
            f"[hook] This hook runs MegaLinter {__version__}, but NATIVE_VERSION is {pinned}: "
            f"run {hooks.REINSTALL_COMMAND}"
        )


# Lint, and return the exit code instead of leaving: the unstaged changes must be put back.
# Also returns the files checked by the linters that apply their fixes
def run_hook_linters(files=None):
    mega_linter = None
    return_code = 0
    try:
        mega_linter = megalinter.Megalinter(
            {"cli": True, "request_id": str(uuid.uuid1())}
        )
        mega_linter.files_to_lint = files
        mega_linter.run()
    except SystemExit as e:
        return_code = e.code if isinstance(e.code, int) else 1
    except KeyboardInterrupt:
        # They run in their own session: still running, they would write their fixes over the
        # unstaged changes put back after this
        linter_processes.stop_all()
        raise
    linters = mega_linter.linters if mega_linter is not None else []
    failed = sorted(linter.name for linter in linters if linter.return_code != 0)
    if len(failed) > 0:
        logging.error(f"[hook] Errors found by: {', '.join(failed)}")
    return return_code, {
        os.path.normpath(file).replace(os.sep, "/")
        for linter in linters
        if linter.apply_fixes is True
        for file in linter.files
    }


# Only once: another signal must not stop the clean up
def stop_on_signal(_signal_number, _frame):
    linter_processes.ignore_interruptions()
    raise KeyboardInterrupt


def command_hook(arguments):
    try:
        return run_hook(arguments)
    except KeyboardInterrupt:
        logging.error("[hook] Interrupted")
        return 130


def run_hook(arguments):
    git_env = dict(os.environ)
    if arguments.hook == "pre-push" and not hooks.has_pushed_commits(
        sys.stdin.readlines()
    ):
        return 0
    for name in hooks.GIT_LOCAL_VARIABLES:
        os.environ.pop(name, None)
    prepare_hook_environment(arguments.hook)
    workspace = prepare_environment(arguments)
    home = megalinter_home()
    use_hook_report_folder(home, workspace)
    warn_version_mismatch(config_writer.find_config_file(workspace))
    for name in linter_processes.INTERRUPTION_SIGNALS:
        signal.signal(name, stop_on_signal)
    if arguments.hook == "pre-push":
        hooks.recover(workspace, home)
        approval.apply_approval(home, workspace)
        return run_hook_linters()[0]
    if "APPLY_FIXES" not in os.environ and not has_fixes_setting(workspace):
        os.environ["APPLY_FIXES"] = "all"

    def lint(files):
        # On the staged configuration: the one that is used by the linters
        approval.apply_approval(home, workspace)
        os.environ["MEGALINTER_STAGED_FILES"] = hooks.write_staged_files_list(
            home, workspace, files
        )
        config.refresh_env_snapshot()
        return run_hook_linters(files)

    return report_staged_run(hooks.lint_staged_files(workspace, home, git_env, lint))


def has_fixes_setting(workspace):
    return any(
        "APPLY_FIXES" in approval.read_yaml(path)
        for path in approval.list_megalinter_config_files(workspace)
    )


def report_staged_run(result):
    if result is None:
        return 0
    if len(result.staged_fixes) > 0:
        logging.warning(
            "[hook] Fixed by the linters, and added to the commit:\n"
            + "\n".join(f"- {name}" for name in result.staged_fixes)
        )
    return_code = result.return_code
    if len(result.not_staged_fixes) > 0:
        logging.error(
            "[hook] Fixed by the linters: check these files, then commit again:\n"
            + "\n".join(f"- {name}" for name in result.not_staged_fixes)
        )
        return_code = return_code or 1
    if len(result.edited) > 0:
        logging.warning(
            "[hook] Changed while the hook was running, and not by a linter: these changes are "
            "not in the commit:\n" + "\n".join(f"- {name}" for name in result.edited)
        )
    if len(result.discarded) > 0:
        logging.error(
            "[hook] These files need fixes, but they also have unstaged changes, that were "
            "kept as they are. Stage these files completely (or stash the changes), then "
            "commit again:\n" + "\n".join(f"- {name}" for name in result.discarded)
        )
        if result.changed_folder is not None:
            logging.error(f"Their fixed version is in {result.changed_folder}")
        return_code = return_code or 1
    if result.is_empty:
        logging.error("[hook] The fixes cancel the staged changes: nothing to commit")
        return_code = return_code or 1
    return return_code


def command_check_plugin(arguments):
    # Imported on use: loading this library at startup slows down every run
    from megalinter import plugin_audit, plugin_trust

    results = []
    for descriptor in arguments.descriptors:
        if descriptor.startswith("https://"):
            result = plugin_audit.audit_plugin(
                {"name": descriptor, "pluginUrl": descriptor}
            )
        else:
            result = plugin_audit.audit_local_plugin(descriptor)
        plugin_descriptor = result.get("descriptor") or {}
        result["install_findings"] = plugin_trust.install_findings(plugin_descriptor)
        result["install_errors"] = plugin_audit.docker_install_errors(plugin_descriptor)
        if result["install_errors"]:
            result["status"] = "invalid"
        results.append(result)
    if arguments.json:
        logging.info(json.dumps(results, indent=2))
    else:
        for result in results:
            log_plugin_check(result)
    return 0 if all(result["status"] == "ok" for result in results) else 1


def log_plugin_check(result):
    from megalinter import plugin_audit, plugin_trust

    logging.info(f"{result['name']}: {result['status']}")
    if result.get("fetch_error"):
        logging.error(f"  [error] {result['fetch_error']}")
    for error in result["errors"] + result["install_errors"]:
        logging.error(f"  [error] {error}")
    for scope, item in plugin_audit.missing_requirements(result):
        prefix = f"{scope}: " if scope else ""
        check = plugin_audit.REQUIRED_CHECKS[item]
        logging.error(f"  [required] {prefix}{check['label']}. {check['fix']}")
    for key, linter in result["linters"].items():
        for error in linter["native"]["errors"]:
            logging.error(f"  [error] {key}: {error.removeprefix(key + ': ')}")
    for finding in result["install_findings"]:
        logging.warning(f"  [install] {plugin_trust.INSTALL_FINDINGS[finding]}")
    for scope, item in plugin_audit.missing_recommendations(result):
        prefix = f"{scope}: " if scope else ""
        logging.info(f"  [recommended] {prefix}{plugin_audit.requirement_label(item)}")


def command_cache(arguments):
    folder = cache_dir(megalinter_home())
    if os.path.isdir(folder):
        # Another run can be installing a linter from a file of this folder
        with install_lock(megalinter_home()):
            shutil.rmtree(folder)
    logging.info(f"Cache cleared: {folder}")
    return 0


COMMANDS = {
    "run": command_run,
    "prerun": command_prerun,
    "setup": command_setup,
    "install-linters": command_install_linters,
    "uninstall-linters": command_uninstall_linters,
    "list-linters": command_list_linters,
    "install-hooks": command_install_hooks,
    "uninstall-hooks": command_uninstall_hooks,
    "approve-repo": command_approve_repo,
    "always-approve-repo": command_always_approve_repo,
    "revoke-repo": command_revoke_repo,
    "hook": command_hook,
    "doctor": command_doctor,
    "check-plugin": command_check_plugin,
    "cache": command_cache,
}


def main(argv=None):
    # Redirected output (pre-commit, CI logs) uses the legacy code page on Windows: messages of
    # tools with other characters (uv errors...) made logging fail instead of showing them
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure") and not stream.isatty():
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    # Windows searches a command in the current folder before PATH: a git.exe or black.exe
    # committed in the analyzed repository would be run
    if os.name == "nt":
        os.environ["NoDefaultCurrentDirectoryInExePath"] = "1"
    arguments = build_parser().parse_args(argv)
    try:
        return COMMANDS[arguments.command](arguments)
    except NativeError as e:
        logging.error(str(e))
        return EXIT_ERROR
    except config.ConfigurationError as e:
        logging.debug("Configuration error", exc_info=True)
        logging.error(f"MegaLinter can not run: {e}")
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
