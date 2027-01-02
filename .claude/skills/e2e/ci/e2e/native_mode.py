# Native mode on the 4 supported platforms, and on the computer of the user (local-native):
# everything is installed in a temporary MEGALINTER_HOME
import json
import os
import re
import shutil
import statistics

from common import FAIL, SKIP, WARN, failing, read_file, read_report, write_files
from demo import (
    CLEAN_FILES,
    DEMO_FILES,
    FILE_LINTERS,
    FIXABLE_PYTHON,
    FIXED_PYTHON,
    UNFIXABLE_PYTHON,
    config,
    misplaced_findings,
    yaml_list,
)

NATIVE_CONFIG = config(yaml_list("NATIVE_LINTERS", FILE_LINTERS))
WARM_RUNS = 4
# git is on every machine: nothing to install for this plugin
PLUGIN_FILE = "mega-linter-plugin-e2e/e2e.megalinter-descriptor.yml"
PLUGIN_DESCRIPTOR = """---
descriptor_id: E2E
descriptor_type: format
file_extensions:
  - .md
linters:
  - linter_name: git
    linter_url: https://git-scm.com
    examples:
      - git --version
    cli_lint_mode: project
    cli_lint_extra_args:
      - --version
    native_install:
      method: runtime_provided
      suggest:
        windows: winget install --id Git.Git -e
        darwin: brew install git
        linux: sudo apt install git
      platforms:
        - linux/amd64
        - linux/arm64
        - darwin/amd64
        - darwin/arm64
        - windows/amd64
"""


class Native:
    def __init__(self, context):
        self.context = context
        # Exact versions are named without v on PyPI
        self.release = context.megalinter.removeprefix("v")
        self.env = {
            "MEGALINTER_HOME": os.path.join(context.work_dir, "home"),
            # As on a computer without Python: uv downloads the version it chooses for the engine
            "UV_PYTHON_PREFERENCE": "only-managed",
            "UV_PYTHON_INSTALL_DIR": os.path.join(context.work_dir, "python"),
        }

    def run(self, name, folder, *args):
        # A run that crashes must not be judged on the report of the previous one
        shutil.rmtree(os.path.join(folder, "megalinter-reports"), ignore_errors=True)
        return self.context.run_runner(
            name, folder, *args, "--release", self.release, env=self.env
        )


# The stable versions before the first one with native mode: their runner does not know its
# options. The beta always has it
def is_unavailable(context, result):
    return context.megalinter != "beta" and bool(
        re.search(
            "No MegaLinter release with native mode|not found on PyPI|Invalid option",
            result.log,
        )
    )


def run(context):
    native = Native(context)
    if not setup(context, native):
        return
    for case in (lint, repository_commands, plugin, linters_management, git_hooks):
        try:
            case(context, native)
        except Exception as error:
            context.record(
                f"{case.__name__.upper().replace('_', '-')}-ERROR", FAIL, repr(error)
            )


def setup(context, native):
    folder = context.workspace("setup", DEMO_FILES)
    result = native.run("doctor", folder, "--doctor")
    if is_unavailable(context, result):
        context.record("NATIVE-VERSION", SKIP, "this version has no native release")
        return False
    context.check("DOCTOR", result.code == 0, result.excerpt(lines=4))
    context.metric("native-core-install", result.seconds, "s")
    result = native.run("prerun", folder, "--native", "--prerun")
    report = read_file(folder, "megalinter-reports/prerun-report.json")
    context.check(
        "PRERUN",
        result.code == 0 and "NATIVE_LINTERS" in report,
        result.excerpt(lines=2),
    )
    result = native.run("setup", folder, "--native-setup", *FILE_LINTERS, "--json")
    _report, linters = read_report(folder)
    context.check(
        "NATIVE-SETUP",
        failing(linters) == FILE_LINTERS,
        f"exit code {result.code}, problems in {failing(linters)}, {result.excerpt(lines=2)}",
    )
    written = read_file(folder, ".mega-linter.yml")
    context.check(
        "NATIVE-SETUP-CONFIG",
        all(linter in written for linter in FILE_LINTERS),
        "NATIVE_LINTERS written in .mega-linter.yml",
    )
    context.metric("native-setup", result.seconds, "s")
    return len(linters) > 0


def lint(context, native):
    folder = context.workspace("lint", DEMO_FILES, NATIVE_CONFIG)
    seconds, codes = [], []
    for index in range(WARM_RUNS + 1):
        result = native.run(f"lint-{index}", folder, "--native", "--sarif")
        seconds.append(result.seconds)
        codes.append(result.code)
    _report, linters = read_report(folder)
    context.check(
        "NATIVE-LINT",
        set(codes) == {1} and failing(linters) == FILE_LINTERS,
        f"exit codes {codes}, problems in {failing(linters)}",
    )
    without_findings = [
        name for name in failing(linters) if not linters[name].get("findings")
    ]
    context.check("NATIVE-FINDINGS", not without_findings, without_findings)
    misplaced = misplaced_findings(linters)
    context.check(
        "NATIVE-FINDINGS-FILES", not misplaced, f"wrong files: {misplaced}", WARN
    )
    context.metric("native-run", statistics.median(seconds[1:]), "s")
    result = native.run("fix", folder, "--native", "--fix")
    context.check(
        "NATIVE-FIX",
        read_file(folder, "src/app.py") == FIXED_PYTHON,
        result.excerpt(lines=1),
    )
    result = native.run("one-file", folder, "--native", "src/totals.py")
    _report, linters = read_report(folder)
    context.check(
        "NATIVE-FILE",
        failing(linters) == ["PYTHON_RUFF"] and "YAML_YAMLLINT" not in linters,
        f"active: {sorted(linters)}",
    )
    folder = context.workspace("clean", CLEAN_FILES, NATIVE_CONFIG)
    result = native.run("clean", folder, "--native")
    context.check("NATIVE-CLEAN", result.code == 0, result.excerpt(lines=2))


# The commands of a repository run on the machine only when the user trusts it
def repository_commands(context, native):
    extra = (
        "PRE_COMMANDS:\n  - command: echo pre > pre-command.txt\n    cwd: workspace\n"
    )
    folder = context.workspace("commands", CLEAN_FILES, NATIVE_CONFIG + extra)
    result = native.run("commands-untrusted", folder, "--native", "--json")
    context.check(
        "UNTRUSTED-COMMANDS",
        read_file(folder, "pre-command.txt") == "",
        "PRE_COMMANDS ignored",
    )
    report, _linters = read_report(folder)
    context.check(
        "UNTRUSTED-COMMANDS-REPORTED",
        {"key": "PRE_COMMANDS"} in report.get("ignored_settings", [])
        and "ignored in native mode: PRE_COMMANDS" in result.log,
        "PRE_COMMANDS named at the end of the run and in the JSON report",
    )
    native.run("commands-trusted", folder, "--native", "--trust-repo-commands")
    context.check(
        "TRUSTED-COMMANDS",
        read_file(folder, "pre-command.txt").strip() == "pre",
        "PRE_COMMANDS run with --trust-repo-commands",
    )
    os.remove(os.path.join(folder, "pre-command.txt"))
    result = native.run("commands-always", folder, "--native", "--always-approve-repo")
    if re.search("Invalid option", result.log):
        context.record("ALWAYS-APPROVED-RUN", SKIP, "this version has no such option")
        return
    context.check(
        "ALWAYS-APPROVED-RUN",
        read_file(folder, "pre-command.txt").strip() == "pre",
        "PRE_COMMANDS run with --native --always-approve-repo",
    )
    os.remove(os.path.join(folder, "pre-command.txt"))
    native.run("commands-always-ended", folder, "--native")
    context.check(
        "ALWAYS-APPROVED-NOT-STORED",
        read_file(folder, "pre-command.txt") == "",
        "PRE_COMMANDS ignored again by the next run",
    )


# The plugin of a repository stays unknown to the other ones of the machine
def plugin(context, native):
    linters = config(yaml_list("NATIVE_LINTERS", ["E2E_GIT"]), linters=["E2E_GIT"])
    folder = context.workspace(
        "native-plugin",
        {**CLEAN_FILES, PLUGIN_FILE: PLUGIN_DESCRIPTOR},
        linters + f"PLUGINS:\n  - file://{PLUGIN_FILE}\n",
    )
    result = native.run("plugin-trusted", folder, "--native", "--trust-repo-commands")
    _report, active = read_report(folder)
    context.check(
        "NATIVE-PLUGIN",
        result.code == 0 and "E2E_GIT" in active,
        f"active: {sorted(active)}, {result.excerpt(lines=2)}",
    )
    folder = context.workspace("native-plugin-other", CLEAN_FILES, linters)
    result = native.run("plugin-other", folder, "--native")
    context.check(
        "NATIVE-PLUGIN-ISOLATED",
        result.code != 0 and "Unknown linter(s) in NATIVE_LINTERS" in result.log,
        f"in another repository: {result.excerpt(lines=2)}",
    )


def linters_management(context, native):
    folder = context.workspace("manage", CLEAN_FILES, NATIVE_CONFIG)

    # Every linter is listed, installed or not: only its status tells
    def black_status(name):
        result = native.run(name, folder, "--list-linters", "--json")
        listing = re.search(r"\[\s*\{.*\}\s*\]", result.log, re.DOTALL)
        rows = json.loads(listing.group()) if listing else []
        return {row["linter"]: row["status"] for row in rows}.get("PYTHON_BLACK")

    status = black_status("list-before")
    context.check("LIST-LINTERS", status == "installed", f"PYTHON_BLACK: {status}")
    result = native.run("uninstall", folder, "--uninstall-linters", "PYTHON_BLACK")
    status = black_status("list-uninstalled")
    context.check(
        "UNINSTALL-LINTER",
        result.code == 0 and status == "not installed",
        f"PYTHON_BLACK: {status}, {result.excerpt(lines=1)}",
    )
    result = native.run("install", folder, "--install-linters", "PYTHON_BLACK")
    status = black_status("list-installed")
    context.check(
        "INSTALL-LINTER",
        result.code == 0 and status == "installed",
        f"PYTHON_BLACK: {status}, {result.excerpt(lines=1)}",
    )
    deleted_program(context, native)
    result = native.run("prune", folder, "--prune-cache")
    context.check("PRUNE-CACHE", result.code == 0, result.excerpt(lines=1))
    total = sum(
        os.lstat(os.path.join(root, name)).st_size
        for root, _folders, names in os.walk(native.env["MEGALINTER_HOME"])
        for name in names
    )
    context.metric("native-disk", total / 1024 / 1024, "MB")
    marker = json.dumps({"home": native.env["MEGALINTER_HOME"]})
    context.record("NATIVE-HOME", "OK" if total else WARN, marker)


# An antivirus can delete a program, and leave the folder of its install
def deleted_program(context, native):
    deleted = []
    for root, _folders, names in os.walk(native.env["MEGALINTER_HOME"]):
        for name in names:
            path = os.path.join(root, name)
            # The program itself, not the small script that starts it
            if name in ("shellcheck", "shellcheck.exe") and os.path.getsize(path) > 1e6:
                os.remove(path)
                deleted.append(path)
    folder = context.workspace(
        "deleted-program",
        DEMO_FILES,
        config(
            yaml_list("NATIVE_LINTERS", ["BASH_SHELLCHECK"]),
            linters=["BASH_SHELLCHECK"],
        ),
    )
    result = native.run("deleted-program", folder, "--native")
    context.check(
        "DELETED-PROGRAM",
        # Installed again: the host can have its own shellcheck
        deleted and all(map(os.path.isfile, deleted)) and "SC2086" in result.log,
        f"{len(deleted)} deleted, now there: {[*map(os.path.isfile, deleted)]}, {result.excerpt(lines=2)}",
    )


def git_hooks(context, native):
    folder = context.workspace("hooks", CLEAN_FILES, NATIVE_CONFIG)
    result = native.run(
        "hooks-install", folder, "--install-hooks", "pre-commit", "pre-push"
    )
    hook = os.path.join(folder, ".git", "hooks", "pre-commit")
    if not context.check(
        "HOOKS-INSTALL", os.path.isfile(hook), result.excerpt(lines=3)
    ):
        return

    def commit(name, files, message, stage=None):
        write_files(folder, files)
        context.git(folder, "add", *(stage or files))
        return context.run(name, ["git", "commit", "-m", message], cwd=folder)

    result = commit("hook-fix", {"src/new.py": FIXABLE_PYTHON}, "Fixable file")
    committed = context.git(folder, "show", "HEAD:src/new.py", check=False)
    context.check(
        "HOOK-FIXES-COMMIT",
        result.code == 0 and committed == FIXED_PYTHON,
        f"exit code {result.code}, {result.excerpt(lines=2)}",
    )
    result = commit("hook-block", {"src/totals.py": UNFIXABLE_PYTHON}, "Broken file")
    context.check(
        "HOOK-BLOCKS-COMMIT",
        result.code != 0
        and "Broken file" not in context.git(folder, "log", "--format=%s"),
        f"exit code {result.code}, {result.excerpt('F821|totals', 2)}",
    )
    context.git(folder, "reset", "-q", "HEAD", "--", "src/totals.py")
    os.remove(os.path.join(folder, "src", "totals.py"))
    # The staged content is committed, the changes made after it stay in the working tree
    write_files(folder, {"src/app.py": FIXED_PYTHON + "# staged\n"})
    context.git(folder, "add", "src/app.py")
    write_files(folder, {"src/app.py": FIXED_PYTHON + "# staged\n# not staged\n"})
    result = context.run("hook-unstaged", ["git", "commit", "-m", "Staged"], cwd=folder)
    context.check(
        "HOOK-KEEPS-UNSTAGED",
        result.code == 0
        and context.git(folder, "show", "HEAD:src/app.py").endswith("# staged\n")
        and read_file(folder, "src/app.py").endswith("# not staged\n"),
        result.excerpt(lines=2),
    )
    remote = os.path.join(context.work_dir, "remote.git")
    context.git(folder, "init", "-q", "--bare", remote)
    context.git(folder, "remote", "add", "origin", remote)
    context.git(folder, "checkout", "-q", "--", ".")
    result = context.run("hook-push", ["git", "push", "origin", "main"], cwd=folder)
    context.check("HOOK-PUSH-CLEAN", result.code == 0, result.excerpt(lines=2))
    write_files(folder, {"src/totals.py": UNFIXABLE_PYTHON})
    context.git(folder, "add", "src/totals.py")
    context.git(folder, "commit", "-q", "--no-verify", "-m", "Broken file")
    result = context.run(
        "hook-push-broken", ["git", "push", "origin", "main"], cwd=folder
    )
    context.check("HOOK-PUSH-BLOCKED", result.code != 0, f"exit code {result.code}")
    result = native.run("hooks-uninstall", folder, "--uninstall-hooks")
    context.check(
        "HOOKS-UNINSTALL",
        result.code == 0 and not os.path.exists(hook),
        result.excerpt(lines=1),
    )
