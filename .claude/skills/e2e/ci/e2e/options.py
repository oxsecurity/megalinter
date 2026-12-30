# Options of mega-linter-runner and settings of native mode that the other scenarios do not use
import os
import re
import shutil
import threading

from common import FAIL, WARN, read_file, read_report, write_files
from dashboards import upload_dashboards
from demo import CLEAN_FILES, FIXED_PYTHON, UNFIXABLE_PYTHON, config, yaml_list
from edge_cases import crashed
from native_mode import Native

RUFF, YAMLLINT = "PYTHON_RUFF", "YAML_YAMLLINT"
FILES = {**CLEAN_FILES, "src/wrong.py": UNFIXABLE_PYTHON}
# A folder of a real computer: a space, and a letter that is not in ASCII
REAL_NAME = "Ren\u00e9 Dupont"


def run(context):
    native = context.args.get("mode") == "native"
    if not native and context.pull("pull-candidate", context.megalinter).code != 0:
        return
    runner = Native(context) if native else None
    for case in NATIVE_CASES if native else DOCKER_CASES:
        try:
            case(context, runner) if native else case(context)
        except Exception as error:
            context.record(
                f"{case.__name__.upper().replace('_', '-')}-ERROR", FAIL, repr(error)
            )


def files_number(folder, linter=RUFF):
    return read_report(folder)[1].get(linter, {}).get("files_number")


# ---- Docker ----


def ruff_folder(context, name, extra="", files=None):
    return context.workspace(name, files or FILES, config(extra, [RUFF]))


def path_option(context):
    folder = ruff_folder(context, "with space")
    elsewhere = os.path.dirname(folder)
    for name, path in (("RELATIVE", "./with space"), ("ABSOLUTE", folder)):
        shutil.rmtree(os.path.join(folder, "megalinter-reports"), ignore_errors=True)
        result = context.lint(f"path-{name.lower()}", elsewhere, "--path", path)
        context.own(folder)
        context.check(
            f"OPTION-PATH-{name}",
            result.code == 1 and files_number(folder) == 2,
            f"exit code {result.code}, ruff files: {files_number(folder)}",
        )
    result = context.lint("path-missing", elsewhere, "--path", "./missing")
    created = os.path.exists(os.path.join(elsewhere, "missing"))
    context.check(
        "OPTION-PATH-MISSING",
        result.code != 0 and not created,
        f"exit code {result.code}, folder created: {created}, {result.excerpt(lines=2)}",
    )


# One flag with several variables, and values holding a comma or an equal sign
def env_option(context):
    folder = context.workspace("env", FILES)
    several = "JSON_REPORTER=true,LOG_LEVEL=INFO"
    lists = f"ENABLE_LINTERS={RUFF},{YAMLLINT}"
    arguments = "PYTHON_RUFF_ARGUMENTS=--line-length=99"
    result = context.lint("env", folder, "-e", several, "-e", lists, "--env", arguments)
    _report, linters = read_report(folder)
    context.check(
        "OPTION-ENV",
        set(linters) >= {RUFF, YAMLLINT}
        and all(name in (RUFF, YAMLLINT) for name in linters)
        and "--line-length=99" in result.log,
        f"exit code {result.code}, linters {sorted(linters)}",
    )


def debug_option(context):
    folder = ruff_folder(context, "debug")
    result = context.lint("debug", folder, "--debug")
    context.check(
        "OPTION-DEBUG",
        "LOG_LEVEL=DEBUG" in result.log and result.code == 1,
        f"exit code {result.code}",
    )


def container_options(context):
    folder = ruff_folder(context, "container")
    name = "megalinter-e2e-container"
    result = context.lint(
        "container-kept", folder, "--container-name", name, "--no-remove-container"
    )
    filters = ["docker", "ps", "-a", "--filter", f"name={name}", "--format"]
    kept = context.run("container-list", [*filters, "{{.Names}}"]).log
    context.run("container-remove", ["docker", "rm", "-f", name])
    context.lint("container-removed", folder, "--container-name", name)
    removed = context.run("container-list-again", [*filters, "{{.Names}}"]).log
    context.check(
        "OPTION-CONTAINER",
        result.code == 1 and name in kept and name not in removed,
        f"kept: {name in kept}, still there without the option: {name in removed}",
    )


# The files written by MegaLinter belong to the user with --user-map
def user_map(context):
    owners = {}
    for option in ("--user-map", "--no-user-map"):
        folder = ruff_folder(
            context,
            f"user{option}",
            files={"src/app.py": "import os\n", "README.md": "# Demo\n"},
        )
        result = context.run_runner(
            f"user{option}",
            folder,
            *("--image", f"ghcr.io/oxsecurity/megalinter-python:{context.megalinter}"),
            *("--nodockerpull", option, "--fix"),
        )
        reports = os.path.join(folder, "megalinter-reports")
        owner = os.stat(reports).st_uid if os.path.isdir(reports) else None
        fixed = "import os" not in read_file(folder, "src/app.py")
        owners[option] = (owner, fixed, result.code)
        context.own(folder)
    context.check(
        "OPTION-USER-MAP",
        owners["--user-map"] == (os.getuid(), True, 0)
        and owners["--no-user-map"] == (0, True, 0),
        f"owner of the reports, fixed, exit code: {owners}, user {os.getuid()}",
    )


# The image comes from .mega-linter.yml when no option gives it
def image_properties(context):
    folder = ruff_folder(
        context,
        "properties",
        f"MEGALINTER_FLAVOR: python\nMEGALINTER_VERSION: {context.megalinter}\n",
    )
    result = context.run_runner("properties", folder, "--nodockerpull")
    context.own(folder)
    image = f"ghcr.io/oxsecurity/megalinter-python:{context.megalinter}"
    context.check(
        "OPTION-IMAGE-FROM-CONFIG",
        result.code == 1 and image in result.log,
        f"exit code {result.code}, {result.excerpt('docker run', 1)}",
    )


# Each mistake must be refused with an explanation, before any image is pulled
def wrong_options(context):
    folder = ruff_folder(context, "wrong-options")
    image = f"ghcr.io/oxsecurity/megalinter-python:{context.megalinter}"
    mistakes = {
        "FLAVOR": (["--flavor", "e2e-unknown"], "e2e-unknown"),
        "IMAGE-AND-FLAVOR": (["--image", image, "--flavor", "python"], "flavor"),
        "PLATFORM": (["--platform", "e2e/unknown"], "platform"),
        "TIMEOUT": (["--timeout", "many"], "timeout"),
        "ENV": (["-e", "NO_VALUE"], "NO_VALUE"),
        "ENGINE": (["--container-engine", "e2e-unknown"], "e2e-unknown|engine"),
        "LINTER": (["--linter", "PYTHON_UNKNOWN"], "PYTHON_UNKNOWN"),
    }
    for name, (options, expected) in mistakes.items():
        result = context.run_runner(
            f"wrong-{name.lower()}", folder, *options, timeout=300
        )
        stack = re.search(r"^\s+at .+:\d+:\d+\)?$", result.log, re.MULTILINE)
        context.check(
            f"OPTION-WRONG-{name}",
            result.code not in (0, 124)
            and re.search(expected, result.log, re.IGNORECASE)
            and not stack,
            f"exit code {result.code}, stack trace: {bool(stack)}, {result.excerpt(lines=2)}",
        )


def check_plugin(context):
    source = context.megalinter_sources(".automation/test/mega-linter-plugin-test")
    found = os.path.join(source, ".automation", "test", "mega-linter-plugin-test")
    descriptor = os.path.join(found, "test.megalinter-descriptor.yml")
    folder = ruff_folder(context, "plugin")
    without_files = "mega-linter-plugin-e2e/files.megalinter-descriptor.yml"
    write_files(
        folder,
        {
            "empty.megalinter-descriptor.yml": "---\ndescriptor_id: E2E\n",
            without_files: "---\ndescriptor_id: E2E\ndescriptor_type: other\n"
            "lint_all_files: true\nlinters:\n  - linter_name: grep\n"
            "    linter_url: https://example.com\n    examples: [grep TODO file.txt]\n"
            "    cli_lint_mode: list_of_files\n",
        },
    )
    results = {}
    for name, path in (
        ("KNOWN", descriptor),
        ("INVALID", "empty.megalinter-descriptor.yml"),
        ("MISSING", "missing.megalinter-descriptor.yml"),
        ("FILES", without_files),
    ):
        results[name] = context.run_runner(
            f"plugin-{name.lower()}", folder, "--check-plugin", path
        )
    context.check(
        "OPTION-CHECK-PLUGIN",
        results["INVALID"].code != 0
        and results["MISSING"].code != 0
        and not any(crashed(result) for result in results.values()),
        "; ".join(
            f"{name}: exit code {result.code}, {result.excerpt(lines=1)}"
            for name, result in results.items()
        ),
    )
    context.check(
        "OPTION-CHECK-PLUGIN-FILES",
        results["FILES"].code != 0 and "Selection of the files" in results["FILES"].log,
        "a linter that never receives a file is refused: "
        + results["FILES"].excerpt(lines=2),
        WARN,
    )


# ---- Native mode ----


def native_config(extra="", linters=(RUFF,)):
    return config(yaml_list("NATIVE_LINTERS", linters) + extra, list(linters))


# The home folder of the user is in the path of every tool and of every temporary file
def home_with_real_name(context, native):
    folder = context.workspace(REAL_NAME, FILES, native_config())
    env = {"MEGALINTER_HOME": os.path.join(context.work_dir, REAL_NAME, "home")}
    linters = (RUFF, "YAML_PRETTIER", "BASH_SHELLCHECK")
    write_files(folder, {".mega-linter.yml": native_config(linters=linters)})
    result = context.run_runner(
        "home-name", folder, "--native", "--release", native.release, env=env
    )
    _report, found = read_report(folder)
    statuses = {name: found.get(name, {}).get("status") for name in linters}
    context.check(
        "NATIVE-HOME-WITH-SPACE",
        statuses
        == {RUFF: "error", "YAML_PRETTIER": "success"} | {"BASH_SHELLCHECK": "success"},
        f"exit code {result.code}, {statuses}, {result.excerpt(lines=2)}",
    )


# Two terminals, or an editor and a git hook: both install the same linters at the same time
def runs_at_the_same_time(context, native):
    env = {"MEGALINTER_HOME": os.path.join(context.work_dir, "shared-home")}
    folders = [
        context.workspace(
            f"parallel-{index}", FILES, native_config(linters=(RUFF, "YAML_PRETTIER"))
        )
        for index in range(3)
    ]
    results = {}

    def lint(index):
        results[index] = context.run_runner(
            f"parallel-{index}",
            folders[index],
            *("--native", "--release", native.release),
            env=env,
        )

    context.install_runner()
    threads = [threading.Thread(target=lint, args=(index,)) for index in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    statuses = [
        {
            name: linter.get("status")
            for name, linter in read_report(folder)[1].items()
            if name in (RUFF, "YAML_PRETTIER")
        }
        for folder in folders
    ]
    expected = {RUFF: "error", "YAML_PRETTIER": "success"}
    failed = [index for index, status in enumerate(statuses) if status != expected]
    context.check(
        "NATIVE-SAME-TIME",
        not failed,
        f"{statuses}"
        + "".join(
            f"; {results[index].excerpt('(?i)error|denied|exist', 3)}"
            for index in failed[:1]
        ),
    )


# An unchanged file is not linted again: a stale result would hide a problem
def results_cache(context, native):
    folder = context.workspace("cache", CLEAN_FILES, native_config())
    codes = {}

    def lint(name):
        codes[name] = native.run(f"cache-{name}", folder, "--native").code

    lint("clean")
    lint("clean-again")
    write_files(folder, {"src/app.py": FIXED_PYTHON + "\nprint(missing_name)\n"})
    lint("error")
    lint("error-again")
    write_files(folder, {"src/app.py": FIXED_PYTHON})
    lint("fixed")
    # The same file, with another rule
    write_files(folder, {".ruff.toml": 'lint.select = ["D100"]\n'})
    lint("new-rule")
    lint("new-rule-again")
    os.remove(os.path.join(folder, ".ruff.toml"))
    write_files(
        folder,
        {".mega-linter.yml": native_config('PYTHON_RUFF_ARGUMENTS: "--select=D100"\n')},
    )
    lint("new-argument")
    expected = {"clean": 0, "clean-again": 0, "error": 1, "error-again": 1}
    expected |= {"fixed": 0, "new-rule": 1, "new-rule-again": 1, "new-argument": 1}
    wrong = {name: code for name, code in codes.items() if code != expected[name]}
    context.check("NATIVE-RESULTS-CACHE", not wrong, f"wrong exit codes: {wrong}")


# The report folder is kept between the runs, unlike in the other checks
def previous_findings(context, native):
    folder = context.workspace("previous", FILES, native_config())
    findings = []
    for name in ("problem", "corrected"):
        context.run_runner(
            f"previous-{name}",
            folder,
            *("--native", "--sarif", "--release", native.release),
            env=native.env,
        )
        linter = read_report(folder)[1].get(RUFF, {})
        findings.append(len(linter.get("findings") or []))
        write_files(folder, {"src/wrong.py": FIXED_PYTHON})
    context.check(
        "NATIVE-PREVIOUS-FINDINGS", findings == [1, 0], f"findings {findings}"
    )


# The configuration of the linter does not change, the one it extends does
def extended_configuration(context, native):
    rules = "extends: default\nrules:\n  document-start: disable\n  line-length: {max: %d}\n"
    files = {
        "data.yml": f"name: {'long' * 20}\n",
        ".yamllint.yml": "extends: rules/base.yml\n",
        "rules/base.yml": rules % 200,
    }
    folder = context.workspace("extended", files, native_config("", (YAMLLINT,)))
    wide = native.run("extended-wide", folder, "--native")
    write_files(folder, {"rules/base.yml": rules % 40})
    narrow = native.run("extended-narrow", folder, "--native")
    context.check(
        "NATIVE-EXTENDED-CONFIG",
        wide.code == 0 and narrow.code == 1 and "line too long" in narrow.log,
        f"exit code {wide.code}, then {narrow.code} with a stricter extended file, "
        f"{narrow.excerpt('unchanged|too long', 2)}",
    )


# prettier needs much more than 3 seconds for this file: it must not go on after MegaLinter.
# On Windows, it is launched by a .cmd file. The .exe files of the Python linters stop their
# child process with them: yamllint would not show the problem
def time_limit(context, native):
    name = "e2e-long-document.yml"
    files = {name: "".join(f"key_{index}: value\n" for index in range(900_000))}
    folder = context.workspace(
        "time-limit",
        files,
        native_config("YAML_PRETTIER_TIMEOUT_SECONDS: 3\n", ("YAML_PRETTIER",)),
    )
    native.run("time-limit-installation", folder, "--install-linters", "YAML_PRETTIER")
    result = native.run("time-limit", folder, "--native")
    if os.name == "nt":
        script = (
            "Get-CimInstance Win32_Process | Where-Object "
            f"{{ $_.ProcessId -ne $PID -and $_.CommandLine -like '*{name}*' }} | "
            "ForEach-Object { $_.ProcessId }"
        )
        command = ["powershell", "-NoProfile", "-Command", script]
    else:
        command = ["pgrep", "-f", name]
    survivors = context.run("time-limit-survivors", command).log.split()
    context.check(
        "NATIVE-TIME-LIMIT",
        "Timed out after 3 seconds" in result.log
        and not survivors
        and result.seconds < 15,
        f"exit code {result.code} after {result.seconds:.0f} s, "
        f"processes still running: {len(survivors)}, {result.excerpt('Timed out', 1)}",
    )


def missing_linters(context, native):
    folder = context.workspace("missing", FILES, native_config())
    home = os.path.join(context.work_dir, "empty-home")
    codes = {}
    for policy, extra in (
        ("skip", {}),
        ("fail", {}),
        ("wrong", {}),
        ("install", {"NATIVE_OFFLINE": "true"}),
    ):
        # An unknown value can install the linters: the next case needs an empty home again,
        # and an empty cache of packages
        if policy == "install":
            extra["UV_CACHE_DIR"] = os.path.join(context.work_dir, "empty-uv-cache")
            # Without it, uv does not receive the variable and installs from its usual cache
            extra["NATIVE_ENV_ALLOWLIST"] = "UV_CACHE_DIR"
            shutil.rmtree(os.path.join(home, "linters"), ignore_errors=True)
            shutil.rmtree(os.path.join(home, "cache"), ignore_errors=True)
        shutil.rmtree(os.path.join(folder, "megalinter-reports"), ignore_errors=True)
        result = context.run_runner(
            f"missing-{policy}",
            folder,
            *("--native", "--release", native.release),
            env={"MEGALINTER_HOME": home, "NATIVE_MISSING_LINTERS": policy} | extra,
        )
        codes[policy] = result
    context.check(
        "NATIVE-MISSING-SKIP",
        codes["skip"].code == 0 and "not installed" in codes["skip"].log,
        f"exit code {codes['skip'].code}, {codes['skip'].excerpt('not installed', 1)}",
    )
    context.check(
        "NATIVE-MISSING-FAIL",
        codes["fail"].code != 0
        and RUFF in codes["fail"].log
        and not crashed(codes["fail"]),
        f"exit code {codes['fail'].code}, {codes['fail'].excerpt(lines=2)}",
    )
    context.check(
        "NATIVE-MISSING-WRONG-VALUE",
        "NATIVE_MISSING_LINTERS" in codes["wrong"].log and codes["wrong"].code != 0,
        f"exit code {codes['wrong'].code} with the value wrong, {codes['wrong'].excerpt(lines=2)}",
    )
    context.check(
        "NATIVE-OFFLINE",
        codes["install"].code != 0
        and "NATIVE_OFFLINE" in codes["install"].log
        and not crashed(codes["install"]),
        f"exit code {codes['install'].code}, {codes['install'].excerpt(lines=2)}",
    )


# Without the runtimes of the runner: a computer where nothing is installed
def missing_runtime(context, native):
    folder = context.workspace(
        "runtime", CLEAN_FILES, native_config(linters=("YAML_PRETTIER",))
    )
    env = native.env | {"NATIVE_IGNORE_HOST_RUNTIMES": "true"}
    env["MEGALINTER_HOME"] = os.path.join(context.work_dir, "runtime-home")
    refused = context.run_runner(
        "runtime-never",
        folder,
        *("--native", "--runtimes", "never", "--release", native.release),
        env=env,
    )
    context.check(
        "NATIVE-RUNTIME-NEVER",
        refused.code != 0
        and re.search("(?i)node", refused.log)
        and not crashed(refused),
        f"exit code {refused.code}, {refused.excerpt('(?i)node', 2)}",
    )
    installed = context.run_runner(
        "runtime-auto",
        folder,
        *("--native", "--runtimes", "auto", "--release", native.release),
        env=env,
    )
    status = read_report(folder)[1].get("YAML_PRETTIER", {}).get("status")
    context.check(
        "NATIVE-RUNTIME-AUTO",
        installed.code == 0 and status == "success",
        f"exit code {installed.code}, prettier: {status}, {installed.excerpt(lines=2)}",
    )


def native_options(context, native):
    folder = context.workspace("native-options", FILES, native_config())
    both = config(yaml_list("NATIVE_LINTERS", [RUFF]), [RUFF, YAMLLINT])
    elsewhere = os.path.dirname(folder)
    result = native.run(
        "native-path", elsewhere, "--native", "--path", "./native-options"
    )
    context.check(
        "NATIVE-PATH",
        result.code == 1 and files_number(folder) == 2,
        f"exit code {result.code}, ruff files: {files_number(folder)}",
    )
    result = native.run("native-files", folder, "--native", "src/app.py")
    context.check(
        "NATIVE-FILES",
        result.code == 0 and files_number(folder) == 1,
        f"exit code {result.code}, ruff files: {files_number(folder)}",
    )
    # Not in NATIVE_LINTERS: the option replaces the list
    write_files(folder, {".mega-linter.yml": both})
    result = native.run("native-linter", folder, "--native", "--linter", YAMLLINT)
    linters = sorted(read_report(folder)[1])
    context.check(
        "NATIVE-LINTER",
        linters == [YAMLLINT] and not crashed(result),
        f"exit code {result.code}, linters {linters}",
    )
    result = native.run(
        "native-platform", folder, "--native", "--platform", "linux/amd64"
    )
    context.check(
        "NATIVE-DOCKER-OPTION",
        result.code != 0 and "--platform" in result.log,
        f"exit code {result.code}, {result.excerpt(lines=1)}",
    )
    write_files(folder, {".mega-linter.yml": native_config(linters=("PYTHON_RUF",))})
    result = native.run("native-unknown", folder, "--native")
    context.check(
        "NATIVE-UNKNOWN-LINTER",
        "PYTHON_RUF" in result.log and result.code != 0 and not crashed(result),
        f"exit code {result.code}, {result.excerpt('PYTHON_RUF', 2)}",
    )
    result = native.run("native-revoke", folder, "--revoke-repo")
    context.check(
        "NATIVE-REVOKE",
        result.code == 0 and not crashed(result),
        f"exit code {result.code}, {result.excerpt(lines=1)}",
    )


# Only the listed variables of the computer reach the linters
def linters_environment(context, native):
    command = "echo secret=$E2E_PRIVATE allowed=$E2E_ALLOWED"
    folder = context.workspace(
        "environment",
        FILES,
        native_config(
            "PYTHON_RUFF_PRE_COMMANDS:\n"
            f"  - command: {command}\n    cwd: workspace\n    continue_if_failed: true\n"
        ),
    )
    result = context.run_runner(
        "environment",
        folder,
        *("--native", "--trust-repo-commands", "--release", native.release),
        env=native.env
        | {"E2E_PRIVATE": "private", "E2E_ALLOWED": "given"}
        | {"NATIVE_ENV_ALLOWLIST": "E2E_ALLOWED", "LOG_LEVEL": "DEBUG"},
    )
    context.check(
        "NATIVE-ENV-ALLOWLIST",
        "allowed=given" in result.log and "secret=private" not in result.log,
        f"exit code {result.code}, {result.excerpt('secret=|allowed=', 2)}",
    )


DOCKER_CASES = (
    path_option,
    env_option,
    debug_option,
    container_options,
    user_map,
    image_properties,
    wrong_options,
    check_plugin,
    upload_dashboards,
)
NATIVE_CASES = (
    native_options,
    results_cache,
    previous_findings,
    extended_configuration,
    time_limit,
    missing_linters,
    linters_environment,
    home_with_real_name,
    runs_at_the_same_time,
    missing_runtime,
)
