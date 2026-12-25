# Generator and builder of the custom flavors. The image is built and used in the job, and
# never published: the packages of the account would stay after the test repository
import os
import re
import shutil

from common import FAIL, IMAGE_ROOT, failing, read_file, read_report
from demo import DEMO_FILES, config

CUSTOM_LINTERS = ["PYTHON_RUFF", "YAML_YAMLLINT"]
REPOSITORY = "megalinter-e2e/megalinter-custom-flavor-e2e"


def run(context):
    folder = context.workspace("generator", {"README.md": "# Custom flavor\n"})
    context.git(
        folder, "remote", "add", "origin", f"https://github.com/{REPOSITORY}.git"
    )
    result = context.run_runner(
        "generator",
        folder,
        *["--custom-flavor-setup", "--no-prompt"],
        *["--custom-flavor-linters", ",".join(CUSTOM_LINTERS)],
    )
    expected = [
        "action.yml",
        "megalinter-custom-flavor.yml",
        ".github/workflows/megalinter-custom-flavor-builder.yml",
        ".github/workflows/check-new-megalinter-version.yml",
    ]
    missing = [name for name in expected if read_file(folder, name) == ""]
    if not context.check(
        "CUSTOM-FLAVOR-GENERATOR",
        result.code == 0 and not missing,
        f"missing: {missing}",
    ):
        return
    workspace = os.path.join(context.work_dir, "builder")
    shutil.copytree(folder, workspace)
    # The docker run command of flavors/custom-builder/action.yml
    result = context.run(
        "builder",
        ["docker", "run", "--rm"]
        + ["-v", "/var/run/docker.sock:/var/run/docker.sock:rw"]
        + ["-v", f"{workspace}:/github/workspace"]
        + ["-e", "CUSTOM_FLAVOR_PLATFORM=linux/amd64"]
        + ["-e", f"CUSTOM_FLAVOR_BUILD_REPO={REPOSITORY}"]
        + ["-e", f"CUSTOM_FLAVOR_BUILD_REPO_URL=https://github.com/{REPOSITORY}"]
        + ["-e", "CUSTOM_FLAVOR_BUILD_USER=megalinter-e2e"]
        + [f"{IMAGE_ROOT}-custom-flavor-builder:{context.megalinter}"],
    )
    image = REPOSITORY.replace("/", "_")
    size = context.run(
        "image-size", ["docker", "image", "inspect", "-f", "{{.Size}}", image]
    )
    digits = re.match(r"\d+", size.log)
    if result.code != 0 or digits is None:
        context.record("CUSTOM-FLAVOR-BUILD", FAIL, result.excerpt("(?i)error"))
        return
    context.check("CUSTOM-FLAVOR-BUILD", True, f"built in {result.seconds:.0f} s")
    context.metric("custom-flavor-build", result.seconds, "s")
    context.metric("custom-flavor-image", int(digits.group()) / 1024 / 1024, "MB")
    folder = context.workspace("lint", DEMO_FILES, config(linters=CUSTOM_LINTERS))
    result = context.run_runner(
        "lint", folder, "--image", image, "--nodockerpull", "--json"
    )
    context.own(folder)
    _report, linters = read_report(folder)
    context.check(
        "CUSTOM-FLAVOR-LINT",
        failing(linters) == CUSTOM_LINTERS,
        f"problems in {failing(linters)}, {result.excerpt(lines=1)}",
    )
