# A big real project instead of a few files: Apache Superset, about 7 500 files of Python,
# TypeScript, YAML, JSON, Markdown and shell. Its sources never enter the test repository
import os
import re
import shutil
import statistics

from common import FAIL, WARN, failing, read_file, read_report, write_files
from demo import FILE_LINTERS, FIXABLE_PYTHON, UNFIXABLE_PYTHON, config, yaml_list
from flavors import compare_versions
from native_mode import Native, is_unavailable

REPOSITORY = "https://github.com/apache/superset.git"
# Not updated by Renovate: the measures of the runs are compared with each other
VERSION = "6.1.0"
# Fast linters: what remains is the work of MegaLinter itself (listing, filters, reports)
CORE_LINTERS = ["BASH_SHELLCHECK", "PYTHON_RUFF", "REPOSITORY_GIT_DIFF"]
CORE_RUNS = 3
PYTHON_EXTENSIONS = (".py", ".pyi", ".ipynb")
LINT_TIMEOUT = 4500
CHANGED_FILES = {
    "superset/e2e_app.py": FIXABLE_PYTHON,
    "superset/e2e_totals.py": UNFIXABLE_PYTHON,
}


def run(context):
    sources = os.path.join(context.work_dir, "heavy-sources")
    result = context.run(
        "heavy-clone",
        ["git", "-c", "core.longpaths=true", "-c", "core.autocrlf=false"]
        + ["-c", "advice.detachedHead=false", "clone", "-q", "--depth", "1"]
        + ["--branch", VERSION, REPOSITORY, sources],
    )
    if result.code != 0:
        context.record("HEAVY-SOURCES", FAIL, result.excerpt())
        return
    for case in context.args["cases"]:
        CASES[case](context, sources)


def heavy_workspace(context, name, sources, content):
    folder = context.workspace(name, {}, commit=False)
    context.git(folder, "config", "core.longpaths", "true")
    shutil.copytree(
        sources,
        folder,
        dirs_exist_ok=True,
        symlinks=True,
        ignore=lambda path, _names: [".git"] if path == sources else [],
    )
    write_files(folder, {".mega-linter.yml": content})
    context.git(folder, "add", "-A")
    context.git(folder, "commit", "-q", "--no-verify", "-m", "Heavy project")
    return folder


def python_files(linters):
    return linters.get("PYTHON_RUFF", {}).get("files_number") or 0


# The files ignored by git are not linted, and not committed in the workspace either
def count_python_files(context, folder):
    files = context.git(folder, "ls-files").splitlines()
    return sum(name.strip('"').endswith(PYTHON_EXTENSIONS) for name in files)


# The same folders are used for all the runs of a version: copying them is slow
def alternate(context, name, sources, content, runs, prepare=None):
    versions = {"candidate": context.megalinter, "reference": context.reference}
    folders, seconds, reports = {}, {"candidate": [], "reference": []}, {}
    for version, tag in versions.items():
        if context.pull(f"pull-{name}-{version}", tag).code != 0:
            return None
        folders[version] = heavy_workspace(
            context, f"{name}-{version}", sources, content
        )
        if prepare:
            prepare(context, folders[version])
    for index in range(runs + 1):
        for version, tag in versions.items():
            reports_dir = os.path.join(folders[version], "megalinter-reports")
            shutil.rmtree(reports_dir, ignore_errors=True)
            result = context.lint(
                f"{name}-{version}-{index}", folders[version], version=tag
            )
            reports[version] = (result, read_report(folders[version])[1])
            # The first run loads the image from the disk
            if index > 0:
                seconds[version].append(result.seconds)
    context.metric(
        name,
        statistics.median(seconds["candidate"]),
        "s",
        statistics.median(seconds["reference"]),
    )
    reports["expected"] = count_python_files(context, folders["candidate"])
    return reports


def core(context, sources):
    content = config(linters=CORE_LINTERS)
    reports = alternate(context, "core-run", sources, content, CORE_RUNS)
    if reports is None:
        return
    result, linters = reports["candidate"]
    expected = reports["expected"]
    context.check(
        "HEAVY-CORE",
        result.code in (0, 1)
        and sorted(linters) == CORE_LINTERS
        and python_files(linters) == expected,
        f"exit code {result.code}, {python_files(linters)} of {expected} Python files, "
        f"active: {sorted(linters)}",
    )
    old = python_files(reports["reference"][1])
    context.check(
        "HEAVY-SAME-FILES",
        python_files(linters) == old,
        f"{old} -> {python_files(linters)} Python files",
        WARN,
    )


# The usual run of a pull request: a few changed files in a big repository
def commit_changes(context, folder):
    base = context.git(folder, "rev-parse", "HEAD").strip()
    context.git(folder, "update-ref", "refs/remotes/origin/HEAD", base)
    context.git(folder, "checkout", "-q", "-b", "change")
    write_files(folder, CHANGED_FILES)
    context.git(folder, "add", "-f", *CHANGED_FILES)
    context.git(folder, "commit", "-q", "--no-verify", "-m", "Small change")


def changed(context, sources):
    content = config("VALIDATE_ALL_CODEBASE: false\n", linters=CORE_LINTERS)
    reports = alternate(
        context, "changed-files-run", sources, content, CORE_RUNS, commit_changes
    )
    if reports is None:
        return
    result, linters = reports["candidate"]
    context.check(
        "HEAVY-CHANGED-FILES",
        python_files(linters) == len(CHANGED_FILES)
        and "PYTHON_RUFF" in failing(linters)
        and "BASH_SHELLCHECK" not in linters,
        f"exit code {result.code}, {python_files(linters)} Python files, "
        f"active: {sorted(linters)}",
    )


# Every linter of a flavor on every file, as in the first run of a new user
def full(context, sources):
    def prepare(name, content):
        return heavy_workspace(context, name, sources, content)

    removed = read_file(
        context.megalinter_sources("megalinter/descriptors"),
        "megalinter/removed_linters.py",
    )
    compare_versions(context, context.args["flavor"], prepare, removed, LINT_TIMEOUT)


def native(context, sources):
    mode = Native(context)
    extra = yaml_list("NATIVE_LINTERS", FILE_LINTERS)
    folder = heavy_workspace(context, "native", sources, config(extra))
    result = mode.run("install", folder, "--install-linters")
    if is_unavailable(context, result):
        context.record("NATIVE-VERSION", "SKIP", "this version has no native release")
        return
    expected = count_python_files(context, folder)
    runs = []
    for name in ("first-run", "unchanged-run"):
        result = mode.run(name, folder, "--native")
        linters = read_report(folder)[1]
        runs.append(linters)
        context.metric(name, result.seconds, "s")
        count = python_files(linters)
        # Windows limits the length of a command: MegaLinter must say what it left out
        truncated = count < expected and f"linted {count} of {expected}" in result.log
        context.check(
            f"HEAVY-NATIVE-{name.upper()}",
            result.code in (0, 1)
            and sorted(linters) == FILE_LINTERS
            and (count == expected or truncated)
            and not re.search(r"Traceback \(most recent call last\)", result.log),
            f"exit code {result.code}, {count} of {expected} Python files, "
            f"active: {sorted(linters)}, {result.excerpt(lines=1)}",
        )
        if truncated:
            context.record(
                f"HEAVY-NATIVE-{name.upper()}-TRUNCATED",
                WARN,
                f"command too long: PYTHON_RUFF linted {count} of {expected} files",
            )
    errors = [
        {name: linter.get("total_number_errors") for name, linter in run.items()}
        for run in runs
    ]
    # The second run skips the unchanged files that had no problem
    context.check("HEAVY-NATIVE-CACHE", errors[0] == errors[1], errors)
    write_files(folder, CHANGED_FILES)
    result = mode.run("two-files-run", folder, "--native", *CHANGED_FILES)
    linters = read_report(folder)[1]
    context.metric("two-files-run", result.seconds, "s")
    context.check(
        "HEAVY-NATIVE-TWO-FILES",
        python_files(linters) == len(CHANGED_FILES)
        and "PYTHON_RUFF" in failing(linters),
        f"exit code {result.code}, {python_files(linters)} Python files",
    )


CASES = {"core": core, "changed": changed, "full": full, "native": native}
