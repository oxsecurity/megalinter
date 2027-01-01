# Configuration variables of MegaLinter in Docker: each case checks what the documentation says
import json
import os
import re
import shutil

from common import FAIL, failing, read_file, read_report, write_files
from demo import (
    CLEAN_FILES,
    DEMO_FILES,
    FAILING_LINTERS,
    FIXABLE_PYTHON,
    FIXED_PYTHON,
    LINTERS,
    UNFIXABLE_PYTHON,
    config,
    yaml_list,
)

REPORTS = "megalinter-reports"
RUFF_ONLY = ["PYTHON_RUFF"]
PYTHON_FILES = {"src/app.py": FIXED_PYTHON, "src/totals.py": UNFIXABLE_PYTHON}
IGNORE_UNDEFINED_NAMES = 'lint.ignore = ["F821"]\n'
# Prints what a linter receives in its environment. The names are read by the checks
PRINT_ENV = '#!/usr/bin/env bash\necho "SEEN=[${E2E_VALUE}][${E2E_TOKEN}][${E2E_PLAIN}]"\nexit 1\n'


def run(context):
    if context.pull("pull-candidate", context.megalinter).code != 0:
        return
    for case in (
        report_names,
        report_files_off,
        no_report_folder,
        workspace_folder,
        clear_report_folder,
        console,
        file_filters,
        ignored_files,
        blocking_rules,
        updated_sources,
        activation,
        linter_configuration,
        linter_arguments,
        linter_modes,
        linter_commands,
        timeouts,
        secured_variables,
        parallel,
        extends,
        sarif_options,
        markdown_summary,
        configuration_file,
        wrong_configuration,
    ):
        try:
            case(context)
        except Exception as error:
            context.record(
                f"{case.__name__.upper().replace('_', '-')}-ERROR", FAIL, repr(error)
            )


class Case:
    def __init__(self, folder, result, report, linters):
        self.folder = folder
        self.code = result.code
        self.log = result.log
        self.excerpt = result.excerpt
        self.report = report
        self.linters = linters

    def names(self, folder=REPORTS):
        root_folder = os.path.join(self.folder, folder)
        return sorted(
            os.path.relpath(os.path.join(root, name), root_folder).replace(os.sep, "/")
            for root, _folders, files in os.walk(root_folder)
            for name in files
        )

    def ruff(self, field, default=None):
        return self.linters.get("PYTHON_RUFF", {}).get(field, default)

    def blocking(self):
        return [
            name for name in failing(self.linters) if self.linters[name].get("blocking")
        ]


def lint(context, name, extra="", files=None, linters=None, args=(), **options):
    folder = context.workspace(name, files or DEMO_FILES, config(extra, linters))
    return lint_folder(context, name, folder, args, **options)


def lint_folder(context, name, folder, args=(), reports=REPORTS, **options):
    result = context.lint(name, folder, *args, **options)
    return Case(folder, result, *read_report(folder, reports))


# ---- Reports ----


def report_names(context):
    extra = (
        "REPORT_OUTPUT_FOLDER: quality/reports\nLOG_FILE: lint.txt\n"
        "SARIF_REPORTER: true\nSARIF_REPORTER_FILE_NAME: findings.sarif\n"
        "TEXT_REPORTER_SUB_FOLDER: texts\nCONFIG_REPORTER_SUB_FOLDER: ide\n"
        "UPDATED_SOURCES_REPORTER_DIR: fixed\n"
        "TAP_REPORTER: true\nTAP_REPORTER_SUB_FOLDER: taps\n"
        "MARKDOWN_SUMMARY_REPORTER: true\n"
        "MARKDOWN_SUMMARY_REPORTER_FILE_NAME: summary.md\n"
    )
    case = lint(context, "names", extra, args=["--fix"], reports="quality/reports")
    names = case.names("quality/reports")
    expected = {
        "JSON": r"^mega-linter-report\.json$",
        "LOG_FILE": r"^lint\.txt$",
        "SARIF": r"^findings\.sarif$",
        "TEXT": r"^texts/.+\.log$",
        "CONFIG": r"^ide/",
        "UPDATED_SOURCES": r"^fixed/src/app\.py$",
        "TAP": r"^taps/.+\.tap$",
        "MARKDOWN": r"^summary\.md$",
    }
    missing = [
        kind
        for kind, pattern in expected.items()
        if not any(re.search(pattern, name) for name in names)
    ]
    context.check("CONF-REPORT-NAMES", not missing, f"missing {missing} in {names}")
    context.check(
        "CONF-REPORT-FOLDER",
        not os.path.exists(os.path.join(case.folder, REPORTS)),
        "no default report folder next to REPORT_OUTPUT_FOLDER",
    )


def report_files_off(context):
    extra = (
        "LOG_FILE: none\nTEXT_REPORTER: false\nCONFIG_REPORTER: false\n"
        "UPDATED_SOURCES_REPORTER: false\n"
    )
    case = lint(context, "files-off", extra, args=["--fix"])
    context.check(
        "CONF-REPORTS-OFF",
        # Configuration generated for a linter, that has to be in the report folder
        set(case.names()) - {"betterleaks-config.toml"} == {"mega-linter-report.json"},
        f"only the JSON report is expected: {case.names()}",
    )


def no_report_folder(context):
    case = lint(context, "no-reports", "REPORT_OUTPUT_FOLDER: none\n")
    status = context.git(case.folder, "status", "--porcelain", "--ignored")
    # The cache of ruff is written by ruff itself
    created = [line for line in status.splitlines() if ".ruff_cache" not in line]
    context.check(
        "CONF-NO-REPORT-FOLDER",
        case.code == 1 and not created and "missing_name" in case.log,
        f"exit code {case.code}, files created: {created}",
    )


# A folder of the repository, as in a monorepo
def workspace_folder(context):
    files = {f"services/api/{name}": text for name, text in PYTHON_FILES.items()}
    folder = context.workspace(
        "workspace-folder",
        {**files, "other.py": UNFIXABLE_PYTHON},
        config(linters=RUFF_ONLY),
    )
    shutil.copy(
        os.path.join(folder, ".mega-linter.yml"), os.path.join(folder, "services/api")
    )
    args = ["-e", "DEFAULT_WORKSPACE=services/api"]
    result = context.lint("workspace-folder", folder, *args)
    _report, linters = read_report(os.path.join(folder, "services", "api"), REPORTS)
    files_number = linters.get("PYTHON_RUFF", {}).get("files_number")
    context.check(
        "CONF-WORKSPACE-FOLDER",
        result.code == 1 and files_number == len(PYTHON_FILES),
        f"exit code {result.code}, ruff files: {files_number}",
    )


def clear_report_folder(context):
    for value in ("true", "false"):
        folder = context.workspace(
            f"clear-{value}",
            DEMO_FILES,
            config(f"CLEAR_REPORT_FOLDER: {value}\n", RUFF_ONLY),
        )
        write_files(folder, {f"{REPORTS}/old/result.txt": "previous run\n"})
        case = lint_folder(context, f"clear-{value}", folder)
        kept = "old/result.txt" in case.names()
        context.check(
            f"CONF-CLEAR-REPORT-FOLDER-{value.upper()}",
            kept is (value == "false") and case.linters,
            f"file of a previous run kept: {kept}",
        )


def console(context):
    quiet = lint(
        context,
        "console-quiet",
        "PRINT_ALPACA: false\nSHOW_SKIPPED_LINTERS: false\nSHOW_ELAPSED_TIME: false\n",
    )
    leftovers = [
        text
        for text in ("xXXXXXx", "Skipped linters", "Elapsed time")
        if text in quiet.log
    ]
    context.check(
        "CONF-CONSOLE-OPTIONS", not leftovers, f"still displayed: {leftovers}"
    )
    errors = lint(context, "console-errors", "LOG_LEVEL: ERROR\n")
    context.check(
        "CONF-LOG-LEVEL",
        "MATCHING LINTERS" not in errors.log
        and errors.code == 1
        and "MATCHING LINTERS" in read_file(errors.folder, f"{REPORTS}/megalinter.log"),
        "quiet console with LOG_LEVEL ERROR, complete megalinter.log",
    )
    sections = {
        value: "::group::"
        in lint(
            context,
            f"sections-{value}",
            f"CONSOLE_REPORTER_SECTIONS: {value}\n",
            args=["-e", "GITHUB_ACTIONS=true"],
        ).log
        for value in ("true", "false")
    }
    context.check(
        "CONF-CONSOLE-SECTIONS",
        sections == {"true": True, "false": False},
        f"sections of GitHub Actions: {sections}",
    )
    debug = lint(context, "console-debug", "LOG_LEVEL: DEBUG\n")
    context.check(
        "CONF-LOG-LEVEL-DEBUG",
        debug.code == 1 and failing(debug.linters) == FAILING_LINTERS,
        f"exit code {debug.code}, problems in {failing(debug.linters)}",
    )


# ---- Files ----


def file_filters(context):
    include = lint(context, "include", 'FILTER_REGEX_INCLUDE: "(src/)"\n')
    context.check(
        "CONF-FILTER-INCLUDE",
        include.ruff("files_number") == 2 and "YAML_YAMLLINT" not in include.linters,
        f"active: {sorted(include.linters)}",
    )
    several = lint(
        context,
        "exclude-list",
        yaml_list("FILTER_REGEX_EXCLUDE", ["totals", "config/"]),
    )
    context.check(
        "CONF-FILTER-LIST",
        several.ruff("files_number") == 1
        and several.linters.get("YAML_YAMLLINT", {}).get("files_number") in (None, 1),
        f"ruff files: {several.ruff('files_number')}, active: {sorted(several.linters)}",
    )
    levels = lint(
        context,
        "filter-levels",
        "PYTHON_FILTER_REGEX_EXCLUDE: totals\nPYTHON_BLACK_FILTER_REGEX_INCLUDE: totals\n"
        "PYTHON_BLACK_FILTER_REGEX_EXCLUDE: nothing\n",
    )
    context.check(
        "CONF-FILTER-DESCRIPTOR",
        levels.ruff("files_number") == 1 and "PYTHON_BLACK" not in levels.linters,
        f"ruff: {levels.ruff('files_number')} file, active: {sorted(levels.linters)}",
    )
    extensions = lint(
        context,
        "extensions",
        yaml_list("PYTHON_RUFF_FILE_EXTENSIONS", [".pyx"]),
        files=dict(DEMO_FILES, **{"src/other.pyx": UNFIXABLE_PYTHON}),
        linters=RUFF_ONLY,
    )
    context.check(
        "CONF-FILE-EXTENSIONS",
        extensions.ruff("files_number") == 1,
        f"ruff files: {extensions.ruff('files_number')}",
    )
    names = lint(
        context,
        "file-names",
        yaml_list("PYTHON_RUFF_FILE_EXTENSIONS", ['""'])
        + yaml_list("PYTHON_RUFF_FILE_NAMES_REGEX", ["Buildfile"]),
        files=dict(DEMO_FILES, Buildfile=UNFIXABLE_PYTHON),
        linters=RUFF_ONLY,
    )
    context.check(
        "CONF-FILE-NAMES",
        names.ruff("files_number") == 1,
        f"ruff files: {names.ruff('files_number')}, exit code {names.code}",
    )


def ignored_files(context):
    # Built here: GitHub refuses a push holding a secret, even a fake one
    secret = "ghp" + "_" + "k7Qm2Xv9Lz4Rb8Tn3Wc6Yd1Hf5Js0Pg2Ae4U"
    files = {
        **CLEAN_FILES,
        ".gitignore": "build/\nlocal.py\n",
        "src/generated.py": f"# @generated\n{UNFIXABLE_PYTHON}",
        "src/by-hand.py": f"# @generated @not-generated\n{FIXED_PYTHON}",
    }
    ignored = {
        "local.py": UNFIXABLE_PYTHON,
        "build/settings.py": f'KEY = "{secret}"\n',
    }
    seen = {}
    for value in ("true", "false"):
        folder = context.workspace(
            f"ignored-{value}",
            files,
            config(
                f"IGNORE_GITIGNORED_FILES: {value}\nIGNORE_GENERATED_FILES: {value}\n"
            ),
        )
        write_files(folder, ignored)
        case = lint_folder(context, f"ignored-{value}", folder)
        seen[value] = (
            case.ruff("files_number"),
            "REPOSITORY_BETTERLEAKS" in failing(case.linters),
        )
    context.check(
        "CONF-IGNORED-FILES",
        seen["true"][0] == 2 and seen["false"][0] >= 4,
        f"ruff files with IGNORE_ variables: {seen['true'][0]}, without: {seen['false'][0]}",
    )
    context.check(
        "CONF-IGNORED-DIRECTORIES",
        seen == {"true": (seen["true"][0], False), "false": (seen["false"][0], True)},
        f"secret of a gitignored folder found: {seen['true'][1]}, then {seen['false'][1]}",
    )


# ---- Exit code ----


def blocking_rules(context):
    case = lint(
        context, "enable-errors", yaml_list("ENABLE_ERRORS_LINTERS", ["YAML_YAMLLINT"])
    )
    context.check(
        "CONF-ENABLE-ERRORS-LINTERS",
        case.code == 1 and case.blocking() == ["YAML_YAMLLINT"],
        f"exit code {case.code}, blocking: {case.blocking()}",
    )
    case = lint(
        context,
        "ruff-not-blocking",
        "PYTHON_RUFF_DISABLE_ERRORS: true\n",
        files=PYTHON_FILES,
        linters=RUFF_ONLY,
    )
    context.check(
        "CONF-LINTER-DISABLE-ERRORS",
        case.code == 0 and failing(case.linters) == RUFF_ONLY,
        f"exit code {case.code}, problems in {failing(case.linters)}",
    )
    codes = {
        value: lint(
            context,
            f"formatters-{value}",
            f"FORMATTERS_DISABLE_ERRORS: {value}\n",
            files={"src/app.py": FIXABLE_PYTHON},
            linters=["PYTHON_BLACK"],
        ).code
        for value in ("true", "false")
    }
    context.check(
        "CONF-FORMATTERS-DISABLE-ERRORS",
        codes == {"true": 0, "false": 1},
        f"exit codes: {codes}",
    )
    codes = {}
    for value in ("true", "false"):
        name = f"missing-in-flavor-{value}"
        folder = context.workspace(
            name,
            dict(CLEAN_FILES, **{"index.php": "<?php\necho 1;\n"}),
            "---\nJSON_REPORTER: true\n"
            f"FAIL_IF_MISSING_LINTER_IN_FLAVOR: {value}\n"
            + yaml_list("ENABLE_LINTERS", ["PYTHON_RUFF", "PHP_PHPCS"]),
        )
        codes[value] = lint_folder(context, name, folder).code
    context.check(
        "CONF-MISSING-LINTER-IN-FLAVOR",
        codes["true"] != 0 and codes["false"] == 0,
        f"exit codes: {codes}",
    )


def updated_sources(context):
    codes = {
        value: lint(
            context,
            f"updated-sources-{value}",
            f"FAIL_IF_UPDATED_SOURCES: {value}\n",
            files={"src/app.py": FIXABLE_PYTHON},
            args=["--fix"],
        ).code
        for value in ("true", "false")
    }
    context.check(
        "CONF-FAIL-IF-UPDATED-SOURCES",
        codes == {"true": 1, "false": 0},
        f"exit codes when everything was fixed: {codes}",
    )


# ---- Linters ----


def without_linters(extra):
    return f"---\nJSON_REPORTER: true\nFLAVOR_SUGGESTIONS: false\n{extra}"


def activation(context):
    def active(name, extra):
        folder = context.workspace(name, DEMO_FILES, without_linters(extra))
        return sorted(lint_folder(context, name, folder).linters)

    names = active("enable", yaml_list("ENABLE", ["PYTHON"]))
    context.check(
        "CONF-ENABLE",
        "PYTHON_RUFF" in names and all(name.startswith("PYTHON_") for name in names),
        f"active with ENABLE PYTHON: {names}",
    )
    names = active(
        "disable",
        yaml_list("DISABLE", ["REPOSITORY", "SPELL", "COPYPASTE"])
        + yaml_list("DISABLE_LINTERS", ["PYTHON_MYPY"]),
    )
    context.check(
        "CONF-DISABLE",
        "PYTHON_RUFF" in names
        and "PYTHON_MYPY" not in names
        and not any(
            name.startswith(("REPOSITORY_", "SPELL_", "COPYPASTE_")) for name in names
        ),
        f"active with DISABLE: {names}",
    )
    case = lint(context, "skip-modes", "SKIP_CLI_LINT_MODES: list_of_files\n")
    context.check(
        "CONF-SKIP-MODES",
        sorted(case.linters) == ["REPOSITORY_BETTERLEAKS"],
        f"active without list_of_files: {sorted(case.linters)}",
    )


def linter_configuration(context):
    def problems(name, files, extra=""):
        case = lint(
            context, name, extra, files={**PYTHON_FILES, **files}, linters=RUFF_ONLY
        )
        return case.ruff("total_number_errors")

    rules = IGNORE_UNDEFINED_NAMES
    remote = f"https://raw.githubusercontent.com/{os.environ.get('GITHUB_REPOSITORY')}"
    counts = {
        "default": problems("rules-default", {}),
        "root file": problems("rules-root", {".ruff.toml": rules}),
        ".github/linters": problems(
            "rules-github", {".github/linters/.ruff.toml": rules}
        ),
        "LINTER_RULES_PATH": problems(
            "rules-path", {"quality/.ruff.toml": rules}, "LINTER_RULES_PATH: quality\n"
        ),
        "remote LINTER_RULES_PATH": problems(
            "rules-remote", {}, f"LINTER_RULES_PATH: {remote}/main/e2e/rules\n"
        ),
        "CONFIG_FILE": problems(
            "config-file", {"my.toml": rules}, "PYTHON_RUFF_CONFIG_FILE: my.toml\n"
        ),
        "RULES_PATH": problems(
            "linter-rules-path",
            {"other/.ruff.toml": rules},
            "PYTHON_RUFF_RULES_PATH: other\n",
        ),
        "LINTER_DEFAULT": problems(
            "config-default",
            {".ruff.toml": rules},
            "PYTHON_RUFF_CONFIG_FILE: LINTER_DEFAULT\n",
        ),
    }
    # LINTER_DEFAULT lets ruff find its configuration by itself: it is the root file too
    expected = {name: 1 if name == "default" else 0 for name in counts}
    context.check("CONF-LINTER-RULES", counts == expected, f"errors of ruff: {counts}")


def linter_arguments(context):
    def problems(name, extra):
        case = lint(context, name, extra, files=PYTHON_FILES, linters=RUFF_ONLY)
        return case.ruff("total_number_errors")

    counts = {
        "string": problems(
            "arguments-string", 'PYTHON_RUFF_ARGUMENTS: "--ignore F821"\n'
        ),
        "list": problems(
            "arguments-list", 'PYTHON_RUFF_ARGUMENTS: ["--ignore", "F821"]\n'
        ),
        "one item": problems(
            "arguments-item", 'PYTHON_RUFF_ARGUMENTS: ["--ignore=F821"]\n'
        ),
        "quotes": problems(
            "arguments-quotes",
            'PYTHON_RUFF_ARGUMENTS: "--config \\"lint.ignore = [\'F821\']\\""\n',
        ),
    }
    context.check(
        "CONF-LINTER-ARGUMENTS",
        set(counts.values()) == {0},
        f"errors of ruff: {counts}",
    )
    case = lint(
        context,
        "remove-arguments",
        "BASH_SHELLCHECK_COMMAND_REMOVE_ARGUMENTS: --external-sources\n",
        linters=["BASH_SHELLCHECK"],
    )
    context.check(
        "CONF-REMOVE-ARGUMENTS",
        case.linters and "--external-sources" not in case.log,
        case.excerpt("shellcheck --", 1),
    )


def linter_modes(context):
    counts = {}
    for mode in ("file", "list_of_files", "project"):
        case = lint(
            context,
            f"mode-{mode}",
            f"PYTHON_RUFF_CLI_LINT_MODE: {mode}\n",
            linters=RUFF_ONLY,
        )
        counts[mode] = (case.code, case.ruff("total_number_errors"))
    context.check(
        "CONF-LINT-MODES",
        set(counts.values()) == {(1, 2)},
        f"exit code and errors by mode: {counts}",
    )
    ignored = lint(
        context,
        "filter-project-mode",
        "PYTHON_RUFF_CLI_LINT_MODE: project\n"
        "PYTHON_RUFF_FILTER_REGEX_EXCLUDE: 'totals\\.py$'\n",
        linters=RUFF_ONLY,
    )
    context.check(
        "CONF-FILTER-IGNORED",
        "PYTHON_RUFF_FILTER_REGEX_EXCLUDE is ignored" in ignored.log,
        "a filter of files with a linter in project mode is reported",
    )


def linter_commands(context):
    extra = (
        "PYTHON_RUFF_PRE_COMMANDS:\n"
        "  - command: echo before > before.txt\n    cwd: workspace\n"
        "PYTHON_RUFF_POST_COMMANDS:\n"
        "  - command: test -f before.txt && echo after > after.txt\n"
        "    cwd: workspace\n"
        "PRE_COMMANDS:\n"
        '  - command: export E2E_OUTPUT="from-command"\n    cwd: workspace\n'
        '    output_variables: ["E2E_OUTPUT"]\n'
        '  - command: echo "value ${E2E_OUTPUT}" > output.txt\n    cwd: workspace\n'
        "  - command: exit 3\n    cwd: workspace\n    continue_if_failed: true\n"
    )
    case = lint(context, "linter-commands", extra, linters=RUFF_ONLY)
    context.check(
        "CONF-LINTER-COMMANDS",
        read_file(case.folder, "after.txt").strip() == "after",
        "files written by the commands of the linter",
    )
    context.check(
        "CONF-OUTPUT-VARIABLES",
        read_file(case.folder, "output.txt").strip() == "value from-command",
        read_file(case.folder, "output.txt"),
    )
    case = lint(
        context,
        "command-fails",
        "PRE_COMMANDS:\n  - command: exit 3\n    cwd: workspace\n"
        "    continue_if_failed: false\n",
        files=CLEAN_FILES,
    )
    context.check(
        "CONF-COMMAND-FAILS",
        case.code != 0 and not case.linters and "Traceback" not in case.log,
        f"exit code {case.code}, {len(case.linters)} linters, {case.excerpt(lines=2)}",
    )


def timeouts(context):
    extra = (
        "PYTHON_RUFF_CLI_EXECUTABLE: /tmp/lint/slow.sh\n"
        "PYTHON_RUFF_TIMEOUT_SECONDS: 3\n"
    )
    folder = context.workspace(
        "linter-timeout",
        dict(DEMO_FILES, **{"slow.sh": "#!/usr/bin/env bash\nsleep 120 &\nwait\n"}),
        config(extra, ["PYTHON_RUFF", "YAML_YAMLLINT"]),
    )
    os.chmod(os.path.join(folder, "slow.sh"), 0o755)
    case = lint_folder(context, "linter-timeout", folder)
    elapsed = case.ruff("elapsed_time_s", 999)
    context.check(
        "CONF-LINTER-TIMEOUT",
        "Timed out after 3 seconds" in case.log
        and elapsed < 30
        and failing(case.linters) == ["PYTHON_RUFF", "YAML_YAMLLINT"],
        f"ruff stopped after {elapsed} s, problems in {failing(case.linters)}",
    )


# A linter must not see the secrets of the job. The fake values are never real ones
def secured_variables(context):
    def seen(name, extra):
        folder = context.workspace(
            name,
            {"src/app.py": FIXED_PYTHON, "print-env.sh": PRINT_ENV},
            config(
                "PYTHON_RUFF_CLI_EXECUTABLE: /tmp/lint/print-env.sh\n" + extra,
                RUFF_ONLY,
            ),
        )
        os.chmod(os.path.join(folder, "print-env.sh"), 0o755)
        arguments = []
        for variable in ("E2E_VALUE", "E2E_TOKEN", "E2E_PLAIN"):
            arguments += ["-e", f"{variable}=visible"]
        case = lint_folder(context, name, folder, arguments)
        found = re.search(r"SEEN=\[(.*?)\]\[(.*?)\]\[(.*?)\]", case.log)
        return tuple(value == "visible" for value in found.groups()) if found else None

    results = {
        "default": seen("env-default", ""),
        "SECURED_ENV_VARIABLES": seen(
            "env-secured", yaml_list("SECURED_ENV_VARIABLES", ["E2E_VALUE"])
        ),
        "regex": seen(
            "env-regex", yaml_list("SECURED_ENV_VARIABLES", ['"(E2E_VAL.*)"'])
        ),
        "UNSECURED_ENV_VARIABLES": seen(
            "env-unsecured",
            yaml_list("PYTHON_RUFF_UNSECURED_ENV_VARIABLES", ["E2E_TOKEN"]),
        ),
    }
    expected = {
        "default": (True, False, True),
        "SECURED_ENV_VARIABLES": (False, False, True),
        "regex": (False, False, True),
        "UNSECURED_ENV_VARIABLES": (True, True, True),
    }
    context.check(
        "CONF-SECURED-VARIABLES",
        results == expected,
        f"visible to the linter (value, token, plain): {results}",
    )


def parallel(context):
    results = {}
    for name, extra in (
        ("parallel", ""),
        ("sequential", "PARALLEL: false\n"),
        ("one-process", "PARALLEL_PROCESS_NUMBER: 1\n"),
    ):
        case = lint(context, name, extra)
        results[name] = {
            key: (linter["status"], linter["total_number_errors"])
            for key, linter in case.linters.items()
        }
    context.check(
        "CONF-PARALLEL",
        len(results["parallel"]) == len(LINTERS)
        and results["parallel"] == results["sequential"] == results["one-process"],
        f"{results}",
    )


# ---- Configuration files ----


def extends(context):
    base = yaml_list("DISABLE_LINTERS", ["YAML_YAMLLINT"]) + (
        "ENABLE_DISABLE_LINTERS_PRIORITY: DISABLE\n"
    )
    own = "EXTENDS: base.yml\n" + yaml_list("DISABLE_LINTERS", ["PYTHON_BLACK"])
    files = dict(DEMO_FILES, **{"base.yml": base})
    replaced = lint(context, "extends-replace", own, files=files)
    appended = lint(
        context,
        "extends-append",
        own + yaml_list("CONFIG_PROPERTIES_TO_APPEND", ["DISABLE_LINTERS"]),
        files=files,
    )
    context.check(
        "CONF-EXTENDS-APPEND",
        "YAML_YAMLLINT" in replaced.linters
        and "PYTHON_BLACK" not in replaced.linters
        and "YAML_YAMLLINT" not in appended.linters
        and "PYTHON_BLACK" not in appended.linters,
        f"replaced: {sorted(replaced.linters)}, appended: {sorted(appended.linters)}",
    )


def configuration_file(context):
    text = config("", RUFF_ONLY)
    found = {}
    for name in (".mega-linter.yaml", ".megalinter.yml", ".config/.mega-linter.yml"):
        key = name.replace("/", "-").strip(".")
        folder = context.workspace(key, {**DEMO_FILES, name: text})
        found[name] = sorted(lint_folder(context, key, folder).linters)
    folder = context.workspace("config-variable", {**DEMO_FILES, "ci/lint.yml": text})
    case = lint_folder(
        context, "config-variable", folder, ["-e", "MEGALINTER_CONFIG=ci/lint.yml"]
    )
    found["MEGALINTER_CONFIG"] = sorted(case.linters)
    context.check(
        "CONF-FILE-NAMES-YAML",
        all(linters == RUFF_ONLY for linters in found.values()),
        str({name: len(linters) for name, linters in found.items()}),
    )


# The user must understand the mistake: a message naming it, and no Python traceback
def wrong_configuration(context):
    cases = {
        "INVALID-YAML": ("---\nENABLE_LINTERS: [PYTHON_RUFF\n", ".mega-linter.yml"),
        "UNKNOWN-LINTER": (config("", ["PYTHON_RUFF", "PYTHON_RUF"]), "PYTHON_RUF"),
        "WRONG-REGEX": (
            config('FILTER_REGEX_EXCLUDE: "(src"\n'),
            "FILTER_REGEX_EXCLUDE",
        ),
        "MISSING-EXTENDS": (config("EXTENDS: missing.yml\n"), "missing.yml"),
        "WRONG-NUMBER": (
            config("PYTHON_RUFF_DISABLE_ERRORS_IF_LESS_THAN: many\n"),
            "DISABLE_ERRORS_IF_LESS_THAN",
        ),
    }
    for name, (text, expected) in cases.items():
        folder = context.workspace(name.lower(), DEMO_FILES, text)
        case = lint_folder(context, name.lower(), folder)
        lines = [line for line in case.log.splitlines() if expected in line]
        named = re.search(rf"{re.escape(expected)}\b(?!F)", "\n".join(lines))
        context.check(
            f"CONF-{name}",
            case.code != 0 and named and "Traceback" not in case.log,
            f"exit code {case.code}, traceback: {'Traceback' in case.log}, "
            f"{case.excerpt(lines=3)}",
        )


# ---- SARIF and Markdown ----


def sarif_options(context):
    def sarif(name, extra):
        case = lint(context, name, "SARIF_REPORTER: true\n" + extra)
        content = read_file(case.folder, f"{REPORTS}/megalinter-report.sarif")
        return case, json.loads(content)["runs"] if content else []

    _case, merged = sarif("sarif-merged", "")
    _case, separate = sarif("sarif-separate", "SARIF_REPORTER_MERGE_RUNS: false\n")

    def rules(runs):
        return sorted(
            result.get("ruleId", "").removeprefix("PYTHON_RUFF.").split("/")[-1]
            for run in runs
            for result in run.get("results", [])
        )

    context.check(
        "CONF-SARIF-MERGE",
        len(merged) == 1
        and len(separate) == len(LINTERS)
        and len(rules(merged)) == len(rules(separate)),
        f"{len(merged)} run with {len(rules(merged))} results, "
        f"{len(separate)} runs with {len(rules(separate))} results",
    )
    _case, only = sarif(
        "sarif-linters", yaml_list("SARIF_REPORTER_LINTERS", ["PYTHON_RUFF"])
    )
    results = [result for run in only for result in run.get("results", [])]
    context.check(
        "CONF-SARIF-LINTERS",
        len(results) == 2,
        f"{len(results)} results with SARIF_REPORTER_LINTERS PYTHON_RUFF",
    )
    case, _runs = sarif("sarif-snippet", "SARIF_TO_HUMAN_STYLE: snippet\n")
    context.check(
        "CONF-SARIF-SNIPPET",
        re.search(r"return sum\(values\) \+ missing_name", case.log)
        and "^" in case.log,
        case.excerpt("missing_name", 2),
    )


def markdown_summary(context):
    # The advice of the footer is collapsed too: only linter sections must be counted
    base = (
        "MARKDOWN_SUMMARY_REPORTER: true\nJOB_SUMMARY_ADDITIONAL_MARKDOWN: E2E-ADDED\n"
        "NATIVE_SUGGESTIONS: false\n"
    )
    texts = {}
    for kind in ("sections", "table", "sections-table", "table-sections"):
        case = lint(
            context,
            f"markdown-{kind}",
            f"{base}REPORTERS_MARKDOWN_SUMMARY_TYPE: {kind}\n",
        )
        texts[kind] = read_file(case.folder, f"{REPORTS}/megalinter-report.md")
    found = {
        kind: ("<details>" in text, "|:" in text.replace(" ", "") or "|--" in text)
        for kind, text in texts.items()
    }
    context.check(
        "CONF-MARKDOWN-TYPES",
        found
        == {
            "sections": (True, False),
            "table": (False, True),
            "sections-table": (True, True),
            "table-sections": (True, True),
        },
        f"sections and table by type: {found}",
    )
    context.check(
        "CONF-MARKDOWN-ADDITIONAL",
        all("E2E-ADDED" in text for text in texts.values()),
        "text of JOB_SUMMARY_ADDITIONAL_MARKDOWN",
    )
    case = lint(context, "markdown-simple", f"{base}REPORTERS_MARKDOWN_TYPE: simple\n")
    text = read_file(case.folder, f"{REPORTS}/megalinter-report.md")
    context.check(
        "CONF-MARKDOWN-SIMPLE",
        text != "" and "<img" not in text and "![" not in text,
        "no external image with REPORTERS_MARKDOWN_TYPE simple",
    )
