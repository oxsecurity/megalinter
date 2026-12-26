# mega-linter-runner generators: --install for every CI system, --upgrade, and the generated
# configuration used as is. The GitHub Actions files are kept: the driver commits them in the
# test repository, and the pull-request scenario runs them
import os
import re
import shutil

from common import FAIL, OK, WARN, failing, read_file, read_report, write_files
from demo import DEMO_FILES

CI_FILES = {
    "gitHubActions": ".github/workflows/mega-linter.yml",
    "gitLabCI": ".gitlab-ci.yml",
    "azure": "azure-pipelines.yml",
    "bitbucket": "bitbucket-pipelines.yml",
    "jenkins": "Jenkinsfile",
    "droneCI": ".drone.yml",
    "concourse": "concourse-task.yml",
    "other": None,
}
OLD_FILES = {
    ".mega-linter.yml": "---\nMEGALINTER_VERSION: v8.4.2\nAPPLY_FIXES: none\n",
    ".github/workflows/mega-linter.yml": (
        "---\nname: MegaLinter\non: [push]\njobs:\n  build:\n    runs-on: ubuntu-latest\n"
        "    steps:\n      - uses: oxsecurity/megalinter/flavors/python@v6\n"
    ),
}


def run(context):
    check_commands(context)
    for ci_system, ci_file in CI_FILES.items():
        check_install(context, ci_system, ci_file)
    check_upgrade(context)
    check_generated_config(context)


def check_commands(context):
    folder = context.workspace("commands", {"README.md": "# Demo\n"})
    result = context.run_runner("runner-version", folder, "--version")
    context.check(
        "RUNNER-VERSION",
        result.code == 0 and context.runner_version in result.log,
        result.excerpt(lines=1),
    )
    result = context.run_runner("runner-help", folder, "--help")
    # The stable versions before the first one with native mode do not have its options
    native = "--native" in result.log or context.megalinter != "beta"
    context.check("RUNNER-HELP", native and "--linter" in result.log, "options")
    result = context.run_runner(
        "runner-list-vars", folder, "--list-vars", "PYTHON_RUFF"
    )
    context.check(
        "RUNNER-LIST-VARS", "PYTHON_RUFF_ARGUMENTS" in result.log, "PYTHON_RUFF filter"
    )
    result = context.run_runner("runner-bad-option", folder, "--not-an-option")
    context.check("RUNNER-BAD-OPTION", result.code != 0, f"exit code {result.code}")


def check_install(context, ci_system, ci_file):
    folder = context.workspace(f"install-{ci_system}", {"src/app.py": "print(1)\n"})
    release = "beta" if context.megalinter == "beta" else "latest"
    args = ["--install", "--no-prompt", "--setup-ci", ci_system, "--release", release]
    args += ["--flavor", "python", "--fix", "--setup-validate-all-code-base", "diff"]
    result = context.run_runner(f"install-{ci_system}", folder, *args)
    expected = [".mega-linter.yml", ".cspell.json", ".jscpd.json", ".gitignore"]
    expected += [ci_file] if ci_file else []
    missing = [name for name in expected if read_file(folder, name) == ""]
    leftovers = [
        name
        for name in expected
        if re.search(r"<%|undefined", read_file(folder, name)) is not None
    ]
    context.check(
        f"INSTALL-{ci_system}",
        result.code == 0 and not missing and not leftovers,
        f"missing: {missing}, unresolved: {leftovers}, {result.excerpt(lines=1)}",
    )
    if ci_system == "gitHubActions":
        generated = os.path.join(context.output_dir, "generated")
        for name in expected:
            write_files(generated, {name: read_file(folder, name)})
        workflow = read_file(folder, ci_file)
        used = re.search(r"uses: (oxsecurity/megalinter\S*)", workflow)
        context.check(
            "INSTALL-ACTION",
            used is not None
            and used.group(1).startswith("oxsecurity/megalinter/flavors/python@"),
            used.group(1) if used else "no MegaLinter action",
        )


def check_upgrade(context):
    folder = context.workspace("upgrade", OLD_FILES)
    result = context.run_runner("upgrade", folder, "--upgrade", "--no-prompt")
    version = re.search(
        r"MEGALINTER_VERSION: (\S+)", read_file(folder, ".mega-linter.yml")
    )
    workflow = read_file(folder, ".github/workflows/mega-linter.yml")
    action = re.search(r"flavors/python@(\S+)", workflow)
    context.check(
        "UPGRADE",
        result.code == 0
        and version is not None
        and action is not None
        and version.group(1) == action.group(1) != "v6",
        f"config: {version and version.group(1)}, action: {action and action.group(1)}",
    )


# The generated configuration enables every linter of the flavor: none may stop on a
# configuration error of its own
def check_generated_config(context):
    if context.pull("pull-candidate", context.megalinter).code != 0:
        return
    generated = os.path.join(context.output_dir, "generated")
    folder = context.workspace("generated-config", DEMO_FILES, commit=False)
    shutil.copytree(generated, folder, dirs_exist_ok=True)
    context.git(folder, "add", ".")
    context.git(folder, "commit", "-q", "-m", "Demo project")
    result = context.lint("generated-config", folder, "-e", "JSON_REPORTER=true")
    _report, linters = read_report(folder)
    context.record(
        "GENERATED-CONFIG-RUN",
        OK if len(linters) > 10 and result.code == 1 else FAIL,
        f"{len(linters)} active linters, exit code {result.code}, problems in {failing(linters)}",
    )
    silent = [
        name
        for name in failing(linters)
        if not linters[name].get("total_number_errors")
        and not linters[name].get("total_number_warnings")
    ]
    context.check(
        "GENERATED-CONFIG-ERRORS",
        not silent,
        f"failing without any error counted: {silent}",
        otherwise=WARN,
    )
