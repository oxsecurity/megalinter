# The image of single linters, each on the test fixtures of its linter
import json
import os
import re
import shutil

from common import FAIL, IMAGE_ROOT, WARN, read_report

# renovate: datasource=pypi depName=pyyaml
PYYAML_VERSION = "6.0.3"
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
folders = {}
for path in glob.glob(os.path.join(root, "*.megalinter-descriptor.yml")):
    with open(path, encoding="utf-8") as file:
        descriptor = yaml.safe_load(file)
    for entry in descriptor["linters"]:
        linter = {**shared.get(entry.get("extends"), {}), **entry}
        key = linter.get("name") or f"{descriptor['descriptor_id']}_{linter['linter_name']}"
        folder = linter.get("test_folder") or descriptor.get("test_folder") or descriptor["descriptor_id"].lower()
        folders[key.upper().replace("-", "_")] = folder
print("E2E-JSON" + json.dumps(folders))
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
    folders = json.loads(result.log.split("E2E-JSON")[1])
    if not folders:
        context.record("DESCRIPTORS", FAIL, "descriptors not found: nothing was tested")
        return
    for linter in context.args["linters"]:
        check_linter(context, sources, linter, folders.get(linter))


def check_linter(context, sources, linter, test_folder):
    fixtures = os.path.join(sources, ".automation", "test", test_folder or "missing")
    if not os.path.isdir(fixtures):
        context.record(linter, WARN, f"no test folder {test_folder}")
        return
    image = f"{IMAGE_ROOT}-only-{linter.lower()}:{context.megalinter}"
    pull = context.run(f"{linter}-pull", ["docker", "pull", "--quiet", image])
    # A linter added since the last release. The images scenario fails for the other ones
    if pull.code != 0 and re.search("(?i)denied|manifest unknown|not found", pull.log):
        context.record(linter, WARN, f"image not published: {pull.excerpt(lines=1)}")
        return
    folder = context.workspace(linter, {}, commit=False)
    shutil.copytree(fixtures, folder, dirs_exist_ok=True)
    context.git(folder, "add", "-f", ".")
    context.git(folder, "commit", "-q", "-m", "Fixtures")
    result = context.run_runner(
        linter,
        folder,
        *["--linter", linter, "--release", context.megalinter, "--json"],
        *["--timeout", str(LINT_TIMEOUT)],
        timeout=LINT_TIMEOUT + 600,
    )
    context.own(folder)
    _report, linters = read_report(folder, f"megalinter-reports/{linter.lower()}")
    lint = linters.get(linter)
    if lint is None:
        context.record(linter, FAIL, f"no result, {result.excerpt(lines=3)}")
    else:
        found = lint.get("total_number_errors") or lint.get("total_number_warnings")
        context.check(
            linter,
            found,
            f"{found or 0} problems in {lint.get('elapsed_time_s')} s, exit code {result.code}",
            otherwise=WARN,
        )
    context.run(f"{linter}-clean", ["docker", "image", "rm", "-f", image])
