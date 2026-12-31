# Unusual repositories and file names, in Docker and in native mode on each platform: the tools and
# git do not agree on quoting, paths, links and line ends, and a skipped file makes a green run
import json
import os
import re
import shutil
import sys

from common import FAIL, SKIP, WARN, failing, read_file, read_report, write_files
from demo import CLEAN_FILES, FIXED_PYTHON, UNFIXABLE_PYTHON, config, yaml_list
from native_mode import Native

LINTERS = ["PYTHON_BLACK", "PYTHON_RUFF", "YAML_YAMLLINT"]
BAD_YAML = "---\nserver:\n    port: 8080\n    port: 8081\n"
# Every file has one error of ruff
FILE_NAMES = {
    "SPACES": "src/with space.py",
    "ACCENTS": "src/caf\u00e9.py",
    "NON-LATIN": "src/\u65e5\u672c\u8a9e.py",
    "EMOJI": "src/\U0001f680.py",
    "BRACKETS": "src/[id]/page(1).py",
    "QUOTE": "src/it's.py",
    "DOLLAR": "src/$HOME.py",
    "AMPERSAND": "src/a&b.py",
    "PERCENT": "src/100%.py",
    "DASH": "-start.py",
    "AT": "@start.py",
    "COMMA": "src/a,b.py",
    "SEMICOLON": "src/a;b.py",
    "HASH": "src/#1.py",
    "UPPERCASE": "src/UPPER.PY",
}


class Runner:
    def __init__(self, context, native):
        self.context = context
        self.native = Native(context) if native else None

    def config(self, extra="", linters=None):
        linters = linters or LINTERS
        return config(yaml_list("NATIVE_LINTERS", linters) + extra, linters)

    def lint(self, name, folder, *args):
        shutil.rmtree(os.path.join(folder, "megalinter-reports"), ignore_errors=True)
        if self.native:
            result = self.native.run(name, folder, "--native", *args)
        else:
            result = self.context.lint(name, folder, *args)
        return result, read_report(folder)[1]


def run(context):
    native = context.args.get("mode") == "native"
    if not native and context.pull("pull-candidate", context.megalinter).code != 0:
        return
    runner = Runner(context, native)
    for case in (
        file_names,
        changed_files,
        shallow_clone,
        branch_without_common_history,
        without_git,
        empty_repository,
        nothing_to_lint,
        workspace_name,
        git_worktree,
        submodule,
        symbolic_links,
        line_ends,
        encodings,
        notebook,
        broken_sources,
        big_file,
        many_files,
        fix_names,
    ):
        try:
            case(context, runner)
        except Exception as error:
            context.record(
                f"{case.__name__.upper().replace('_', '-')}-ERROR", FAIL, repr(error)
            )


# The files where ruff found the planted error, by name. Its output has one "--> file:line:column"
# line for each problem
def files_with_errors(result, _linters, files):
    log = result.log.replace("\\", "/")
    reported = {
        name.strip().removeprefix("./")
        for name in re.findall(r"--> (.+?):\d+:\d+", log)
    }
    return sorted(key for key, name in files.items() if name in reported)


# A traceback of MegaLinter, not the one of a linter in its own output
def crashed(result):
    log = result.log.replace("\\", "/")
    return bool(re.search(r'File "[^"]*/megalinter/[\w/]+\.py", line \d+', log))


# The names Windows can not create, or that the file system of macOS changes, are left out
def writable_names():
    refused = '"<>|?*:' if sys.platform == "win32" else ""
    return {
        key: name
        for key, name in FILE_NAMES.items()
        if not any(character in name for character in refused)
    }


def file_names(context, runner):
    names = writable_names()
    folder = context.workspace(
        "names", {name: UNFIXABLE_PYTHON for name in names.values()}, runner.config()
    )
    for mode in ("list_of_files", "file", "project"):
        write_files(
            folder,
            {".mega-linter.yml": runner.config(f"PYTHON_RUFF_CLI_LINT_MODE: {mode}\n")},
        )
        result, linters = runner.lint(f"names-{mode}", folder)
        found = files_with_errors(result, linters, names)
        expected = sorted(names)
        # The suffix is compared with its case: UPPER.PY is not a Python file for the tools
        expected.remove("UPPERCASE")
        missing = [key for key in expected if key not in found]
        context.check(
            f"EDGE-NAMES-{mode.upper().replace('_', '-')}",
            not missing and not crashed(result),
            f"exit code {result.code}, not reported: {missing}",
        )


# origin is a bare repository, the clone has one commit more than its main branch
def clone_with_changes(context, name, runner, changes, extra="", clone_args=()):
    source = context.workspace(
        f"{name}-source",
        {**CLEAN_FILES, "src/old.py": UNFIXABLE_PYTHON, "src/removed.py": FIXED_PYTHON}
        | {"src/moved.py": UNFIXABLE_PYTHON},
        runner.config(f"VALIDATE_ALL_CODEBASE: false\n{extra}"),
    )
    context.git(source, "commit", "-q", "--allow-empty", "-m", "Second commit")
    origin = os.path.join(context.work_dir, "workspaces", f"{name}-origin.git")
    context.git(source, "clone", "-q", "--bare", source, origin)
    folder = os.path.join(context.work_dir, "workspaces", name)
    url = (
        origin if not clone_args else f"file://{'/' if os.name == 'nt' else ''}{origin}"
    )
    context.git(source, "clone", "-q", *clone_args, url.replace(os.sep, "/"), folder)
    context.git(folder, "config", "user.name", "MegaLinter e2e")
    context.git(folder, "config", "user.email", "e2e@example.com")
    context.git(folder, "checkout", "-q", "-b", "feature")
    write_files(folder, changes)
    context.git(folder, "rm", "-q", "src/removed.py")
    context.git(folder, "mv", "src/moved.py", "src/renamed.py")
    context.git(folder, "add", ".")
    context.git(folder, "commit", "-q", "--no-verify", "-m", "Changes")
    return folder, origin


# Docker has to reach origin at the same path, or MegaLinter only uses what the clone holds
def changed_files(context, runner):
    names = {
        key: name
        for key, name in writable_names().items()
        if key not in ("UPPERCASE", "DASH", "AT")
    }
    names["RENAMED"] = "src/renamed.py"
    changes = {
        name: UNFIXABLE_PYTHON for name in names.values() if "renamed" not in name
    }
    folder, _origin = clone_with_changes(context, "changed", runner, changes)
    result, linters = runner.lint("changed", folder)
    found = files_with_errors(result, linters, names)
    missing = [key for key in sorted(names) if key not in found]
    context.check(
        "EDGE-CHANGED-FILES",
        not missing and not crashed(result),
        f"exit code {result.code}, changed files not linted: {missing}",
    )
    context.check(
        "EDGE-CHANGED-ONLY",
        "src/old.py" not in result.log and "removed.py - ERROR" not in result.log,
        f"ruff files: {linters.get('PYTHON_RUFF', {}).get('files_number')}",
    )


def shallow_clone(context, runner):
    changes = {"src/new.py": UNFIXABLE_PYTHON}
    folder, _origin = clone_with_changes(
        context, "shallow", runner, changes, clone_args=("--depth", "1")
    )
    result, linters = runner.lint("shallow", folder)
    found = files_with_errors(result, linters, {"NEW": "src/new.py"})
    context.check(
        "EDGE-SHALLOW-CLONE",
        found == ["NEW"] and not crashed(result),
        f"exit code {result.code}, found {found}, {result.excerpt('Unable|fallback|Listing', 2)}",
    )


def branch_without_common_history(context, runner):
    folder, _origin = clone_with_changes(
        context, "orphan", runner, {"src/new.py": UNFIXABLE_PYTHON}
    )
    context.git(folder, "checkout", "-q", "--orphan", "unrelated")
    context.git(folder, "commit", "-q", "--no-verify", "-m", "Unrelated history")
    result, linters = runner.lint("orphan", folder)
    found = files_with_errors(result, linters, {"NEW": "src/new.py"})
    context.check(
        "EDGE-NO-MERGE-BASE",
        found == ["NEW"] and not crashed(result),
        f"exit code {result.code}, found {found}, {result.excerpt('Git diff|fallback', 2)}",
    )


def without_git(context, runner):
    for name, extra in (("all", ""), ("changed", "VALIDATE_ALL_CODEBASE: false\n")):
        folder = context.workspace(
            f"no-git-{name}", {"src/new.py": UNFIXABLE_PYTHON}, runner.config(extra)
        )
        shutil.rmtree(os.path.join(folder, ".git"), onerror=make_writable)
        result, linters = runner.lint(f"no-git-{name}", folder)
        context.check(
            f"EDGE-WITHOUT-GIT-{name.upper()}",
            "PYTHON_RUFF" in failing(linters) and not crashed(result),
            f"exit code {result.code}, problems in {failing(linters)}",
        )


def make_writable(function, path, _error):
    os.chmod(path, 0o700)
    function(path)


def empty_repository(context, runner):
    folder = context.workspace("empty", {}, commit=False)
    result, linters = runner.lint(
        "empty", folder, "-e", "ENABLE_LINTERS=PYTHON_RUFF", "-e", "JSON_REPORTER=true"
    )
    context.check(
        "EDGE-EMPTY-REPOSITORY",
        not crashed(result) and not linters,
        f"exit code {result.code}, {result.excerpt(lines=2)}",
    )


def nothing_to_lint(context, runner):
    folder = context.workspace("nothing", {"notes.txt": "Nothing\n"}, runner.config())
    result, linters = runner.lint("nothing", folder)
    active = [name for name in linters if name.startswith("PYTHON_")]
    context.check(
        "EDGE-NOTHING-TO-LINT",
        result.code == 0 and not active and not crashed(result),
        f"exit code {result.code}, active: {active}",
    )


def workspace_name(context, runner):
    for key, name in (
        ("SPACES", "my project (1)"),
        ("ACCENTS", "projet \u00e9t\u00e9"),
        ("QUOTE", "it's & co"),
    ):
        folder = context.workspace(
            name, {**CLEAN_FILES, "src/new.py": UNFIXABLE_PYTHON}, runner.config()
        )
        result, linters = runner.lint(f"workspace-{key.lower()}", folder)
        found = files_with_errors(result, linters, {"NEW": "src/new.py"})
        context.check(
            f"EDGE-WORKSPACE-{key}",
            found == ["NEW"] and not crashed(result),
            f"exit code {result.code}, found {found}, {result.excerpt(lines=2)}",
        )


def git_worktree(context, runner):
    source = context.workspace("worktree-source", CLEAN_FILES, runner.config())
    folder = os.path.join(context.work_dir, "workspaces", "worktree")
    context.git(source, "worktree", "add", "-q", "-b", "other", folder)
    write_files(folder, {"src/new.py": UNFIXABLE_PYTHON})
    result, linters = runner.lint("worktree", folder)
    found = files_with_errors(result, linters, {"NEW": "src/new.py"})
    context.check(
        "EDGE-GIT-WORKTREE",
        found == ["NEW"] and not crashed(result),
        f"exit code {result.code}, found {found}, {result.excerpt(lines=2)}",
    )


def submodule(context, runner):
    library = context.workspace("library", {"lib.py": UNFIXABLE_PYTHON})
    folder = context.workspace("submodule", CLEAN_FILES, runner.config())
    context.git(
        folder,
        *["-c", "protocol.file.allow=always", "submodule", "add", "-q"],
        *[library, "vendor-lib"],
    )
    context.git(folder, "commit", "-q", "--no-verify", "-m", "Submodule")
    result, linters = runner.lint("submodule", folder)
    context.check(
        "EDGE-SUBMODULE",
        "PYTHON_RUFF" in linters and not crashed(result),
        f"exit code {result.code}, ruff files: {linters['PYTHON_RUFF'].get('files_number')}",
    )


def symbolic_links(context, runner):
    folder = context.workspace(
        "links", {**CLEAN_FILES, "src/new.py": UNFIXABLE_PYTHON}, runner.config()
    )
    try:
        os.symlink("new.py", os.path.join(folder, "src", "link.py"))
        os.symlink("missing.py", os.path.join(folder, "src", "broken.py"))
        os.symlink(".", os.path.join(folder, "loop"), target_is_directory=True)
    except OSError as error:
        context.record("EDGE-SYMBOLIC-LINKS", SKIP, error)
        return
    result, linters = runner.lint("links", folder)
    found = files_with_errors(result, linters, {"NEW": "src/new.py"})
    # MegaLinter names the broken links it leaves out, and no linter receives them
    broken = [line for line in result.log.splitlines() if "broken.py" in line]
    context.check(
        "EDGE-SYMBOLIC-LINKS",
        found == ["NEW"]
        and not crashed(result)
        and len(broken) == 1
        and "Excluding broken symbolic links" in broken[0]
        and "PYTHON_BLACK" not in failing(linters),
        f"exit code {result.code}, problems in {failing(linters)}, "
        f"ruff files: {linters['PYTHON_RUFF'].get('files_number')}",
    )


def write_bytes(folder, files):
    for name, content in files.items():
        with open(os.path.join(folder, name), "wb") as file:
            file.write(content)


def line_ends(context, runner):
    folder = context.workspace("crlf", {}, runner.config())
    write_bytes(folder, {"windows.py": FIXED_PYTHON.replace("\n", "\r\n").encode()})
    result, linters = runner.lint("crlf", folder)
    context.check(
        "EDGE-CRLF",
        not crashed(result) and "PYTHON_RUFF" not in failing(linters),
        f"exit code {result.code}, problems in {failing(linters)}",
    )


# The output of the tools quotes the source: it must not break the reports
def encodings(context, runner):
    folder = context.workspace("encodings", {}, runner.config())
    text = "# \u00e9t\u00e9\n" + UNFIXABLE_PYTHON
    write_bytes(
        folder,
        {
            "latin.py": b"# -*- coding: latin-1 -*-\n" + text.encode("latin-1"),
            "invalid.py": text.encode("latin-1"),
            "bom.py": b"\xef\xbb\xbf" + text.encode(),
            "utf16.py": text.encode("utf-16"),
            "null.py": b"a = 1\x00\n",
            "bad.yml": "---\ntitle: \u00e9t\u00e9   \n".encode("latin-1"),
        },
    )
    result, linters = runner.lint("encodings", folder)
    context.check(
        "EDGE-ENCODINGS",
        not crashed(result) and result.code == 1 and "PYTHON_RUFF" in failing(linters),
        f"exit code {result.code}, problems in {failing(linters)}, {result.excerpt(lines=2)}",
    )


# black prints one diff by cell, and leaves the notebooks out when its Jupyter extra is missing
def notebook(context, runner):
    cells = [
        {
            "cell_type": "code",
            "execution_count": None,
            "id": f"cell{index}",
            "metadata": {},
            "outputs": [],
            "source": [f"value_{index}=1"],
        }
        for index in range(3)
    ]
    content = {"cells": cells, "metadata": {}, "nbformat": 4, "nbformat_minor": 5}
    folder = context.workspace(
        "notebook",
        {"src/demo.ipynb": json.dumps(content, indent=1) + "\n"},
        runner.config(linters=["PYTHON_BLACK"]),
    )
    result, linters = runner.lint("notebook", folder)
    found = linters.get("PYTHON_BLACK", {}).get("total_number_errors")
    context.check(
        "EDGE-NOTEBOOK",
        found == 1,
        f"exit code {result.code}, {found} errors for 1 notebook of 3 cells",
        WARN,
    )


def broken_sources(context, runner):
    folder = context.workspace(
        "broken",
        {"broken.py": "def broken(:\n", "empty.py": "", "bad.yml": "a: [1\n"},
        runner.config(),
    )
    result, linters = runner.lint("broken", folder)
    context.check(
        "EDGE-SYNTAX-ERRORS",
        failing(linters) == LINTERS and not crashed(result),
        f"exit code {result.code}, problems in {failing(linters)}",
    )


# 2 MB in one line in the output of the tool, and thousands of findings
def big_file(context, runner):
    lines = "".join(f"value_{index} = missing_{index}\n" for index in range(20000))
    folder = context.workspace(
        "big",
        {"big.py": lines, "long.py": f'TEXT = "{"x" * 2_000_000}" + missing_name\n'},
        runner.config(linters=["PYTHON_RUFF"], extra="SARIF_REPORTER: true\n"),
    )
    result, linters = runner.lint("big", folder)
    found = linters.get("PYTHON_RUFF", {}).get("total_number_errors")
    context.check(
        "EDGE-BIG-FILE",
        found == 20001 and not crashed(result),
        f"exit code {result.code}, {found} errors in {result.seconds:.0f} s",
    )
    context.metric("edge-big-file", result.seconds, "s")


# More names than a command line holds, with an error in the first and in the last file
def many_files(context, runner):
    name = "a_long_folder_name_to_fill_the_command_line"
    files = {f"{name}/{name}/module_{index:05}.py": "" for index in range(4000)}
    first, last = min(files), max(files)
    files |= {first: UNFIXABLE_PYTHON, last: UNFIXABLE_PYTHON}
    folder = context.workspace("many", files, runner.config())
    result, linters = runner.lint("many", folder)
    found = files_with_errors(result, linters, {"FIRST": first, "LAST": last})
    context.check(
        "EDGE-MANY-FILES",
        found == ["FIRST", "LAST"] and not crashed(result),
        f"exit code {result.code}, found {found}, "
        f"ruff files: {linters.get('PYTHON_RUFF', {}).get('files_number')}",
    )
    context.metric("edge-many-files", result.seconds, "s")


def fix_names(context, runner):
    source = "import os\nimport sys\n\nprint(sys.argv)\n"
    names = {
        key: name
        for key, name in writable_names().items()
        if key not in ("UPPERCASE", "DASH", "AT")
    }
    folder = context.workspace(
        "fix", {name: source for name in names.values()}, runner.config()
    )
    result, _linters = runner.lint("fix", folder, "--fix")
    not_fixed = [
        key for key, name in names.items() if "import os" in read_file(folder, name)
    ]
    copied = [
        key
        for key, name in names.items()
        if read_file(folder, f"megalinter-reports/updated_sources/{name}") != ""
    ]
    context.check(
        "EDGE-FIX-NAMES",
        not not_fixed and not crashed(result),
        f"exit code {result.code}, not fixed: {not_fixed}",
    )
    context.check(
        "EDGE-UPDATED-SOURCES-NAMES",
        sorted(copied) == sorted(names),
        f"missing in updated_sources: {sorted(set(names) - set(copied))}",
    )
