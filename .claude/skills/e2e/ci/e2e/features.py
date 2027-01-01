# Features of MegaLinter and mega-linter-runner in Docker, one small project by feature
import base64
import gzip
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

from common import FAIL, IMAGE_ROOT, SKIP, WARN, failing, read_file, read_report
from demo import (
    CLEAN_FILES,
    DEMO_FILES,
    FAILING_LINTERS,
    FIXED_PYTHON,
    LINTERS,
    config,
    misplaced_findings,
    yaml_list,
)

PLUGIN_URL = (
    "https://raw.githubusercontent.com/oxsecurity/megalinter/main/.automation/test/"
    "mega-linter-plugin-test/test.megalinter-descriptor.yml"
)

# By default, a linter in both lists stays enabled
DISABLE_FIRST = "ENABLE_DISABLE_LINTERS_PRIORITY: DISABLE\n"


def run(context):
    if context.pull("pull-candidate", context.megalinter).code != 0:
        return
    for case in (
        default_run,
        clean_run,
        fixes,
        filters,
        blocking,
        lint_modes,
        commands,
        extends,
        plugin,
        prerun,
        runner_options,
        standalone_linter,
        podman,
    ):
        try:
            case(context)
        except Exception as error:
            context.record(
                f"{case.__name__.upper().replace('_', '-')}-ERROR", FAIL, repr(error)
            )


def lint_demo(context, name, *args, files=None, extra="", **options):
    folder = context.workspace(name, files or DEMO_FILES, config(extra))
    result = context.lint(name, folder, *args, **options)
    report, linters = read_report(folder)
    return folder, result, report, linters


def default_run(context):
    reporters = "".join(
        f"{name}_REPORTER: true\n"
        for name in ("TAP", "TEXT", "MARKDOWN_SUMMARY", "CONFIG", "SARIF")
    )
    folder, result, _report, linters = lint_demo(context, "default", extra=reporters)
    context.check(
        "DEFAULT-FINDINGS",
        result.code == 1 and failing(linters) == FAILING_LINTERS,
        f"exit code {result.code}, problems in {failing(linters)}, expected {FAILING_LINTERS}",
    )
    context.check(
        "DEFAULT-LINTERS", sorted(linters) == LINTERS, f"active: {sorted(linters)}"
    )
    without_findings = [
        name for name in failing(linters) if not linters[name].get("findings")
    ]
    context.check(
        "JSON-FINDINGS", not without_findings, f"no findings: {without_findings}"
    )
    misplaced = misplaced_findings(linters)
    context.check("FINDINGS-FILES", not misplaced, f"wrong files: {misplaced}", WARN)
    reports = os.path.join(folder, "megalinter-reports")
    names = [
        os.path.relpath(os.path.join(root, name), reports).replace(os.sep, "/")
        for root, _folders, files in os.walk(reports)
        for name in files
    ]
    expected = {
        "log": r"^megalinter\.log$",
        "json": r"^mega-linter-report\.json$",
        "sarif": r"^megalinter-report\.sarif$",
        "markdown": r"^megalinter-report\.md$",
        "tap": r"\.tap$",
        "text": r"^linters_logs/.+\.log$",
        "config": r"^IDE-config",
    }
    missing = [
        kind
        for kind, pattern in expected.items()
        if not any(re.search(pattern, name) for name in names)
    ]
    context.check("REPORT-FILES", not missing, f"missing: {missing} in {names[:40]}")
    # WARN: versions older than SHOW_STAR_MESSAGE have no invitation in the log
    invitations = result.log.count("Star it on GitHub")
    context.check(
        "STAR-MESSAGE", invitations == 1, f"{invitations} in the log, expected 1", WARN
    )
    check_sarif(context, read_file(reports, "megalinter-report.sarif"))


def check_sarif(context, content):
    if content == "":
        context.record("SARIF-CONTENT", FAIL, "no SARIF report")
        return
    sarif = json.loads(content)
    results = sum(len(sarif_run.get("results", [])) for sarif_run in sarif["runs"])
    context.check(
        "SARIF-CONTENT",
        sarif.get("version") == "2.1.0" and results > 0,
        f"{len(sarif['runs'])} runs, {results} results",
    )
    token = os.environ.get("E2E_GITHUB_TOKEN")
    if not token:
        context.record("SARIF-CODE-SCANNING", SKIP, "no GitHub token")
        return
    repository = os.environ["GITHUB_REPOSITORY"]

    def call(path, data=None):
        request = urllib.request.Request(
            f"https://api.github.com/repos/{repository}/code-scanning/{path}",
            data=json.dumps(data).encode() if data else None,
            headers={"Authorization": f"Bearer {token}"},
        )
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.load(response)

    try:
        sent = call(
            "sarifs",
            {
                "commit_sha": os.environ["GITHUB_SHA"],
                "ref": os.environ["GITHUB_REF"],
                "sarif": base64.b64encode(gzip.compress(content.encode())).decode(),
            },
        )
        state = {}
        for _attempt in range(20):
            time.sleep(6)
            state = call(f"sarifs/{sent['id']}")
            if state.get("processing_status") != "pending":
                break
        context.check(
            "SARIF-CODE-SCANNING",
            state.get("processing_status") == "complete",
            f"{state.get('processing_status')} {state.get('errors') or ''}",
        )
    except urllib.error.HTTPError as error:
        body = error.read().decode("utf-8", "replace")
        context.record("SARIF-CODE-SCANNING", FAIL, f"{error.code} {body}")


def clean_run(context):
    _folder, result, _report, linters = lint_demo(
        context, "clean", files=CLEAN_FILES, extra="SHOW_STAR_MESSAGE: false\n"
    )
    context.check(
        "STAR-MESSAGE-OFF",
        "Star it on GitHub" not in result.log,
        "no invitation with SHOW_STAR_MESSAGE: false",
    )
    context.check(
        "CLEAN-RUN",
        result.code == 0 and len(linters) == len(LINTERS) and not failing(linters),
        f"exit code {result.code}, problems in {failing(linters)}",
    )


def fixes(context):
    folder, result, _report, linters = lint_demo(context, "fix", "--fix")
    context.check(
        "FIX-SOURCES",
        read_file(folder, "src/app.py") == FIXED_PYTHON,
        "src/app.py formatted, unused import removed",
    )
    updated = os.path.join(folder, "megalinter-reports", "updated_sources")
    context.check(
        "FIX-UPDATED-SOURCES",
        read_file(updated, "src/app.py") == FIXED_PYTHON,
        "copy of the fixed file in updated_sources",
    )
    context.check(
        "FIX-KEEPS-ERRORS",
        result.code == 1 and "PYTHON_RUFF" in failing(linters),
        f"the undefined name of src/totals.py is still reported, exit code {result.code}",
    )
    folder, _result, _report, _linters = lint_demo(
        context, "fix-one", "-e", "APPLY_FIXES=PYTHON_BLACK"
    )
    context.check(
        "FIX-ONE-LINTER",
        "import os" in read_file(folder, "src/app.py")
        and "def first(values)" in read_file(folder, "src/app.py"),
        "black fixed the file, ruff did not",
    )


def filters(context):
    files = dict(DEMO_FILES, **{"generated/app.py": DEMO_FILES["src/totals.py"]})
    extra = 'FILTER_REGEX_EXCLUDE: "(src/totals)"\n'
    extra += yaml_list("ADDITIONAL_EXCLUDED_DIRECTORIES", ["generated"])
    extra += yaml_list("DISABLE_LINTERS", ["YAML_YAMLLINT"]) + DISABLE_FIRST
    _folder, _result, _report, linters = lint_demo(
        context, "filters", files=files, extra=extra
    )
    ruff = linters.get("PYTHON_RUFF", {})
    context.check(
        "FILTERS",
        ruff.get("files_number") == 1 and "YAML_YAMLLINT" not in linters,
        f"ruff files: {ruff.get('files_number')}, active: {sorted(linters)}",
    )


def blocking(context):
    _folder, result, _report, linters = lint_demo(
        context, "disable-errors", extra="DISABLE_ERRORS: true\n"
    )
    context.check(
        "DISABLE-ERRORS",
        result.code == 0 and len(linters) == len(LINTERS),
        f"exit code {result.code}",
    )
    extra = yaml_list("DISABLE_ERRORS_LINTERS", FAILING_LINTERS[:-2])
    extra += "PYTHON_RUFF_DISABLE_ERRORS_IF_LESS_THAN: 100\n"
    _folder, result, _report, linters = lint_demo(context, "thresholds", extra=extra)
    still_blocking = [
        name for name in failing(linters) if linters[name].get("blocking")
    ]
    context.check(
        "ERROR-THRESHOLD",
        result.code == 1 and still_blocking == ["YAML_YAMLLINT"],
        f"exit code {result.code}, blocking: {still_blocking}",
    )


def lint_modes(context):
    _folder, _result, _report, linters = lint_demo(context, "filesonly", "--filesonly")
    context.check(
        "FILES-ONLY",
        "REPOSITORY_BETTERLEAKS" not in linters and "PYTHON_RUFF" in linters,
        f"active: {sorted(linters)}",
    )
    _folder, _result, _report, linters = lint_demo(
        context, "one-file", "--filesonly", "src/totals.py"
    )
    context.check(
        "FILE-ARGUMENT",
        sorted(linters) == ["PYTHON_BLACK", "PYTHON_RUFF"],
        f"active: {sorted(linters)}",
    )


def commands(context):
    # The secret is built by the command: GitHub refuses its text in a push
    secret = "ghp" + "_" + "k7Qm2Xv9Lz4Rb8Tn3Wc6Yd1Hf5Js0Pg2Ae4U"
    extra = (
        "PRE_COMMANDS:\n"
        "  - command: echo pre > pre-command.txt\n    cwd: workspace\n"
        f'  - command: printf "%s%s" "{secret[:4]}" "{secret[4:]}"\n    cwd: workspace\n'
        "POST_COMMANDS:\n"
        "  - command: test -f pre-command.txt && echo post > post-command.txt\n"
        "    cwd: workspace\n"
    )
    folder, result, _report, _linters = lint_demo(context, "commands", extra=extra)
    context.check(
        "PRE-POST-COMMANDS",
        read_file(folder, "pre-command.txt").strip() == "pre"
        and read_file(folder, "post-command.txt").strip() == "post",
        "files written by both commands",
    )
    log = read_file(folder, "megalinter-reports/megalinter.log")
    context.check(
        "SECRET-MASKING",
        secret not in result.log and secret not in log,
        "a token printed by a command is masked in the console and in megalinter.log",
    )


def extends(context):
    files = dict(
        DEMO_FILES, **{"base.yml": "DISABLE_LINTERS: [YAML_YAMLLINT]\n" + DISABLE_FIRST}
    )
    _folder, _result, _report, linters = lint_demo(
        context, "extends-local", files=files, extra="EXTENDS: base.yml\n"
    )
    context.check(
        "EXTENDS-LOCAL", linters and "YAML_YAMLLINT" not in linters, sorted(linters)
    )
    repository = os.environ.get("GITHUB_REPOSITORY")
    if not repository:
        context.record("EXTENDS-REMOTE", SKIP, "not in GitHub Actions")
        return
    url = f"https://raw.githubusercontent.com/{repository}/main/e2e/extends-remote.yml"
    _folder, _result, _report, linters = lint_demo(
        context, "extends-remote", extra=f"EXTENDS: {url}\n"
    )
    context.check(
        "EXTENDS-REMOTE",
        linters and "MARKDOWN_MARKDOWNLINT" not in linters,
        sorted(linters),
    )


def plugin(context):
    folder = context.workspace(
        "plugin",
        {"data.jsonc": '{"name": "demo",}\n'},
        config(f"PLUGINS: [{PLUGIN_URL}]\n", linters=["TEST_JSONLINT"]),
    )
    result = context.lint("plugin", folder)
    _report, linters = read_report(folder)
    context.check(
        "PLUGIN",
        failing(linters) == ["TEST_JSONLINT"],
        f"active: {sorted(linters)}, {result.excerpt(lines=2)}",
    )


def prerun(context):
    folder, result, _report, linters = lint_demo(context, "prerun", "--prerun")
    report = read_file(folder, "megalinter-reports/prerun-report.json")
    context.check(
        "PRERUN",
        result.code == 0 and report != "" and not linters,
        f"exit code {result.code}, report: {report[:200]}",
    )


def runner_options(context):
    # Version and flavor of the configuration file, instead of the options
    extra = f"MEGALINTER_VERSION: {context.megalinter}\nMEGALINTER_FLAVOR: python\n"
    folder = context.workspace("config-version", DEMO_FILES, config(extra))
    result = context.run_runner(
        "config-version", folder, "--nodockerpull", "-e", "ENABLE_LINTERS=PYTHON_RUFF"
    )
    context.own(folder)
    _report, linters = read_report(folder)
    context.check(
        "CONFIG-VERSION",
        sorted(linters) == ["PYTHON_RUFF"]
        and f"megalinter-python:{context.megalinter}" in result.log,
        f"active: {sorted(linters)}",
    )
    folder = context.workspace("user-map", DEMO_FILES, config())
    context.run_runner(
        "user-map",
        folder,
        *["--image", f"{IMAGE_ROOT}-python:{context.megalinter}"],
        *["--nodockerpull", "--user-map", "--fix"],
    )
    owners = {
        os.stat(os.path.join(root, name)).st_uid
        for root, _folders, names in os.walk(folder)
        for name in names
    }
    context.own(folder)
    _report, linters = read_report(folder)
    context.check(
        "USER-MAP",
        linters and owners == {os.getuid()},
        f"owners of the files: {owners}, {len(linters)} linters",
    )
    _folder, result, _report, _linters = lint_demo(context, "timeout", "--timeout", "1")
    context.check("TIMEOUT", result.code == 124, f"exit code {result.code}")
    folder = context.workspace(
        "dotenv", dict(DEMO_FILES, **{".env": "ENABLE_LINTERS=PYTHON_RUFF\n"}), config()
    )
    context.lint("dotenv", folder)
    _report, linters = read_report(folder)
    context.check(
        "DOTENV", sorted(linters) == ["PYTHON_RUFF"], f"active: {sorted(linters)}"
    )


def standalone_linter(context):
    folder = context.workspace("standalone", DEMO_FILES, config())
    context.run_runner(
        "standalone",
        folder,
        *["--linter", "PYTHON_RUFF", "--release", context.megalinter],
        *["--json", "src/totals.py"],
    )
    context.own(folder)
    _report, linters = read_report(folder, "megalinter-reports/python_ruff")
    context.check(
        "STANDALONE-LINTER",
        failing(linters) == ["PYTHON_RUFF"]
        and linters["PYTHON_RUFF"].get("files_number") == 1,
        f"active: {sorted(linters)}",
    )


def podman(context):
    if sys.platform != "linux":
        context.record("PODMAN", SKIP, "Linux only")
        return
    folder = context.workspace("podman", DEMO_FILES, config())
    result = context.run_runner(
        "podman",
        folder,
        *["--container-engine", "podman", "--linter", "PYTHON_RUFF"],
        *["--release", context.megalinter, "--json"],
    )
    context.own(folder)
    _report, linters = read_report(folder, "megalinter-reports/python_ruff")
    context.check(
        "PODMAN",
        failing(linters) == ["PYTHON_RUFF"],
        f"active: {sorted(linters)}, {result.excerpt(lines=2)}",
        otherwise=FAIL if linters else WARN,
    )
