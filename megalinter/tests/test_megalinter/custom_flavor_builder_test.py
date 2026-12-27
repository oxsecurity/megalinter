import os
import re
import shutil
import subprocess
import tempfile
import unittest

import yaml
from megalinter import utilstest

ACTION_FILE = os.path.join(
    utilstest.get_root_dir(), "flavors", "custom-builder", "action.yml"
)
GHCR_IMAGE = "ghcr.io/example/megalinter-custom-flavor-x/megalinter-custom-flavor"
DOCKERHUB_IMAGE = "example/megalinter-custom-flavor-x-megalinter-custom-flavor"
ONLY_BETA = [f"{GHCR_IMAGE}:beta", f"{DOCKERHUB_IMAGE}:beta"]
BETA_AND_LATEST = [
    f"{GHCR_IMAGE}:beta",
    f"{GHCR_IMAGE}:latest",
    f"{DOCKERHUB_IMAGE}:beta",
    f"{DOCKERHUB_IMAGE}:latest",
]
# Logs its arguments, and fails to find latest with the text of LOOKUP_ERROR (REF = image)
FAKE_DOCKER = """#!/usr/bin/env bash
echo "$*" >> calls.log
case "$1" in
  inspect) echo "beta" ;;
  buildx)
    if [ -n "$LOOKUP_ERROR" ]; then
      echo "ERROR: ${LOOKUP_ERROR/REF/${*: -1}}" >&2
      exit 1
    fi ;;
  push) if [[ "$2" == *":latest" && -n "$PUSH_LATEST_FAILS" ]]; then exit 1; fi ;;
esac
"""


def tag_and_push_script(is_latest):
    with open(ACTION_FILE, encoding="utf-8") as file:
        steps = yaml.safe_load(file)["runs"]["steps"]
    script = next(
        step["run"] for step in steps if step["name"] == "Tag and Push Docker Image"
    )
    values = {
        "github.repository_owner": "Example",
        "github.event.repository.name": "megalinter-custom-flavor-x",
        "github.repository": "Example/megalinter-custom-flavor-x",
        "inputs.upload-to-ghcr": "true",
        "inputs.upload-to-dockerhub": "true",
        "inputs.is-latest": is_latest,
    }
    return re.sub(r"\$\{\{ (\S+) \}\}", lambda match: values[match[1]], script)


@unittest.skipUnless(
    os.path.isfile(ACTION_FILE), "the action is not in the Docker image"
)
class CustomFlavorBuilderTest(unittest.TestCase):
    def tag_and_push(self, is_latest="false", **variables):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        docker = os.path.join(folder, "docker")
        with open(docker, "w", encoding="utf-8", newline="\n") as file:
            file.write(FAKE_DOCKER)
        os.chmod(docker, 0o755)
        # Same options as "shell: bash" in GitHub Actions
        result = subprocess.run(
            [shutil.which("bash"), "--noprofile", "--norc", "-eo", "pipefail"]
            + ["-c", tag_and_push_script(is_latest)],
            cwd=folder,
            env={
                **os.environ,
                "PATH": folder + os.pathsep + os.environ["PATH"],
                **variables,
            },
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        # Whatever the registry answers, the build must not fail
        self.assertEqual(0, result.returncode, result.stdout)
        with open(os.path.join(folder, "calls.log"), encoding="utf-8") as file:
            calls = file.read().splitlines()
        pushed = [call.removeprefix("push ") for call in calls if call.startswith("push ")]
        lookups = [call for call in calls if call.startswith("buildx ")]
        return pushed, lookups, result.stdout

    def test_first_image_is_also_latest(self):
        for error in ("REF: not found", "docker.io/REF: not found"):
            with self.subTest(error):
                pushed, _lookups, _log = self.tag_and_push(LOOKUP_ERROR=error)
                self.assertEqual(BETA_AND_LATEST, pushed)

    def test_existing_latest_is_never_replaced(self):
        pushed, lookups, _log = self.tag_and_push()
        self.assertEqual(ONLY_BETA, pushed)
        self.assertEqual(2, len(lookups))

    def test_lookup_error_leaves_latest_as_it_is(self):
        url = "https://ghcr.io/v2/x/manifests/latest"
        for error in (
            f"unexpected status from HEAD request to {url}: 503 Service Unavailable",
            f"unexpected status from HEAD request to {url}: 429 Too Many Requests",
            "failed to authorize: unexpected status: 404 Not Found",
            "REF: pull access denied, repository does not exist",
            "dial tcp: lookup ghcr.io: no such host",
            "no such manifest: REF",
            "docker: 'buildx' is not a docker command",
        ):
            with self.subTest(error):
                pushed, _lookups, log = self.tag_and_push(LOOKUP_ERROR=error)
                self.assertEqual(ONLY_BETA, pushed)
                self.assertIn("Unable to know if", log)

    def test_failed_push_of_the_first_latest_is_a_warning(self):
        _pushed, _lookups, log = self.tag_and_push(
            LOOKUP_ERROR="REF: not found", PUSH_LATEST_FAILS="true"
        )
        self.assertIn("::warning::Unable to push", log)

    def test_release_always_updates_latest(self):
        pushed, lookups, _log = self.tag_and_push(is_latest="true")
        self.assertEqual(BETA_AND_LATEST, pushed)
        self.assertEqual([], lookups)
