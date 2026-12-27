# The image of single linters, each on the test fixtures of its linter
import json
import os
import re
import shutil

from common import FAIL, IMAGE_ROOT, SKIP, WARN, read_report

# renovate: datasource=pypi depName=pyyaml
PYYAML_VERSION = "6.0.4"
# Applied by mega-linter-runner, which also stops the container
LINT_TIMEOUT = 1200

# The descriptors are read with PyYAML, in an environment of its own
READ_DESCRIPTORS = """
import glob, json, os, sys, yaml
root = sys.argv[1]
shared = {}
for path in glob.glob(os.path.join(root, "shared", "*.megalinter-linter.yml")):
    with open(path, encoding="utf-8") as file:
        shared[os.path.basename(path).split(".")[0]] = yaml.safe_load(file)
linters = {}
for path in glob.glob(os.path.join(root, "*.megalinter-descriptor.yml")):
    with open(path, encoding="utf-8") as file:
        descriptor = yaml.safe_load(file)
    for entry in descriptor["linters"]:
        linter = {**shared.get(entry.get("extends"), {}), **entry}
        key = linter.get("name") or f"{descriptor['descriptor_id']}_{linter['linter_name']}"
        settings = {**descriptor, **linter}
        rules = linter.get("activation_rules") or []
        linters[key.upper().replace("-", "_")] = {
            "folder": settings.get("test_folder") or descriptor["descriptor_id"].lower(),
            "project": linter.get("cli_lint_mode") == "project",
            "directory": settings.get("files_sub_directory"),
            "files": [name.split(":")[0] for name in settings.get("active_only_if_file_found") or []],
            "config": linter.get("config_file_name"),
            "sbom": linter.get("is_sbom") is True,
            "variables": {rule["variable"]: rule["expected_value"] for rule in rules if rule["type"] == "variable"},
            "credentials": [rule["variable"] for rule in rules if rule["type"] == "variable_is_set"],
        }
print("E2E-JSON" + json.dumps(linters))
"""


def run(context):
    sources = context.megalinter_sources(".automation/test", "megalinter/descriptors")
    descriptors = os.path.join(sources, "megalinter", "descriptors")
    result = context.run(
        "descriptors",
        [
            "uv",
            "run",
            "--no-project",
            "--with",
            f"pyyaml=={PYYAML_VERSION}",
            "python",
            "-c",
        ]
        + [READ_DESCRIPTORS, descriptors],
    )
    if "E2E-JSON" not in result.log:
        context.record("DESCRIPTORS", FAIL, result.excerpt())
        return
    settings = json.loads(result.log.split("E2E-JSON")[1])
    if not settings:
        context.record("DESCRIPTORS", FAIL, "descriptors not found: nothing was tested")
        return
    for linter in context.args["linters"]:
        if linter not in settings:
            context.record(linter, WARN, "image without descriptor at this version")
            continue
        check_linter(context, sources, linter, settings[linter])


# Some linters are active, or configured, only in a workspace holding a file or a folder (ex:
# .codespellrc, .github/workflows): when only the bad fixtures hold it, they are the workspace.
# Same rules as find_sarif_test_workspace of megalinter/utilstest.py
def find_workspace(fixtures, settings):
    bad = os.path.join(fixtures, "bad")
    if not os.path.isdir(bad):
        return fixtures
    if settings["project"]:
        return bad

    def only_in_bad(names):
        return not any(
            os.path.exists(os.path.join(fixtures, name)) for name in names
        ) and any(os.path.exists(os.path.join(bad, name)) for name in names)

    groups = ([settings["directory"]], settings["files"], [settings["config"]])
    return (
        bad if any(only_in_bad(filter_names(names)) for names in groups) else fixtures
    )


def filter_names(names):
    return [name for name in names if name]


def check_linter(context, sources, linter, settings):
    fixtures = os.path.join(sources, ".automation", "test", settings["folder"])
    if not os.path.isdir(fixtures):
        context.record(linter, WARN, f"no test folder {settings['folder']}")
        return
    if settings["credentials"]:
        context.record(linter, SKIP, f"needs {', '.join(settings['credentials'])}")
        return
    source = find_workspace(fixtures, settings)
    image = f"{IMAGE_ROOT}-only-{linter.lower()}:{context.megalinter}"
    pull = context.run(f"{linter}-pull", ["docker", "pull", "--quiet", image])
    # A linter added since the last release. The images scenario fails for the other ones
    if pull.code != 0 and re.search("(?i)denied|manifest unknown|not found", pull.log):
        context.record(linter, WARN, f"image not published: {pull.excerpt(lines=1)}")
        return
    folder = context.workspace(linter, {}, commit=False)
    shutil.copytree(source, folder, dirs_exist_ok=True)
    context.git(folder, "add", "-f", ".")
    context.git(folder, "commit", "-q", "-m", "Fixtures")
    result = context.run_runner(
        linter,
        folder,
        *["--linter", linter, "--release", context.megalinter, "--json"],
        *["--timeout", str(LINT_TIMEOUT)],
        *[
            option
            for name, value in settings["variables"].items()
            for option in ("-e", f"{name}={value}")
        ],
        timeout=LINT_TIMEOUT + 600,
    )
    context.own(folder)
    _report, linters = read_report(folder, f"megalinter-reports/{linter.lower()}")
    lint = linters.get(linter)
    if lint is None:
        context.record(linter, FAIL, f"no result, {result.excerpt(lines=3)}")
    else:
        found = lint.get("total_number_errors") or lint.get("total_number_warnings")
        # Nothing to find: the formatter fixes the files, the report lists packages
        can_fail = not settings["sbom"] and not any(
            os.path.isfile(os.path.join(root, "no_test_failure"))
            for root in (fixtures, os.path.join(fixtures, "bad"))
        )
        context.check(
            linter,
            found or not can_fail,
            f"{found or 0} problems in {lint.get('elapsed_time_s')} s, exit code {result.code}",
            otherwise=WARN,
        )
    context.run(f"{linter}-clean", ["docker", "image", "rm", "-f", image])
