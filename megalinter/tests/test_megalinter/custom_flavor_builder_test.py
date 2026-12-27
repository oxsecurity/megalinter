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
BUILDER_IMAGE = "ghcr.io/oxsecurity/megalinter-custom-flavor-builder"
GHCR_IMAGE = "ghcr.io/example/megalinter-custom-flavor-x/megalinter-custom-flavor"
DOCKERHUB_IMAGE = "example/megalinter-custom-flavor-x-megalinter-custom-flavor"
LATEST_DIGEST = "sha256:" + "a" * 64
OTHER_DIGEST = "sha256:" + "b" * 64
# Logs its arguments. BUILT and LATEST: digests of the builder images, or an error
FAKE_DOCKER = """#!/usr/bin/env bash
echo "$*" >> calls.log
if [ "$1" = "inspect" ]; then echo "$VERSION"; fi
if [ "$1" = "buildx" ]; then
  if [[ "${*: -1}" == *":latest" ]]; then digest="$LATEST"; else digest="$BUILT"; fi
  if [[ "$digest" != "sha256:"* ]]; then
    echo "ERROR: $digest" >&2
    exit 1
  fi
  echo "Name:      ${*: -1}"
  echo "Digest:    $digest"
  echo "Manifests:"
  echo "  Name:      ${*: -1}@sha256:0000"
fi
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
    def tag_and_push(self, version, built, latest=LATEST_DIGEST, is_latest="true"):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        for name, content in (
            ("docker", FAKE_DOCKER),
            ("sleep", "#!/usr/bin/env bash\n"),
        ):
            command = os.path.join(folder, name)
            with open(command, "w", encoding="utf-8", newline="\n") as file:
                file.write(content)
            os.chmod(command, 0o755)
        # Same options as "shell: bash" in GitHub Actions
        result = subprocess.run(
            [shutil.which("bash"), "--noprofile", "--norc", "-eo", "pipefail"]
            + ["-c", tag_and_push_script(is_latest)],
            cwd=folder,
            env={
                **os.environ,
                "PATH": folder + os.pathsep + os.environ["PATH"],
                "BUILDER_TAG": version,
                "VERSION": version,
                "BUILT": built,
                "LATEST": latest,
            },
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        # Without latest, the build must still succeed
        self.assertEqual(0, result.returncode, result.stdout)
        with open(os.path.join(folder, "calls.log"), encoding="utf-8") as file:
            calls = file.read().splitlines()
        pushed = [call.split()[1] for call in calls if call.startswith("push ")]
        lookups = [call.split()[-1] for call in calls if call.startswith("buildx ")]
        return pushed, lookups, result.stdout

    def assert_only_version(self, version, pushed):
        self.assertEqual(
            [f"{GHCR_IMAGE}:{version}", f"{DOCKERHUB_IMAGE}:{version}"], pushed
        )

    def test_latest_version_publishes_latest(self):
        pushed, lookups, log = self.tag_and_push("v10.2.0", LATEST_DIGEST)
        self.assertEqual(
            [
                f"{GHCR_IMAGE}:v10.2.0",
                f"{GHCR_IMAGE}:latest",
                f"{DOCKERHUB_IMAGE}:v10.2.0",
                f"{DOCKERHUB_IMAGE}:latest",
            ],
            pushed,
        )
        self.assertEqual(
            [f"{BUILDER_IMAGE}:v10.2.0", f"{BUILDER_IMAGE}:latest"], lookups
        )
        self.assertNotIn("::warning::", log)

    def test_beta_and_older_versions_never_publish_latest(self):
        for version in ("beta", "v10.1.0"):
            with self.subTest(version):
                pushed, _lookups, log = self.tag_and_push(version, OTHER_DIGEST)
                self.assert_only_version(version, pushed)
                self.assertIn(f"{version} is not the latest MegaLinter version", log)

    def test_unknown_digest_never_publishes_latest(self):
        for built, latest, attempts in (
            ("503 Service Unavailable", LATEST_DIGEST, 3),
            (LATEST_DIGEST, "429 Too Many Requests", 4),
            ("dial tcp: no such host", "dial tcp: no such host", 3),
            ("sha256:", "sha256:", 3),
        ):
            with self.subTest(built=built, latest=latest):
                pushed, lookups, log = self.tag_and_push("v10.2.0", built, latest)
                self.assert_only_version("v10.2.0", pushed)
                self.assertEqual(attempts, len(lookups))
                self.assertIn("::warning::The latest tag is not published", log)

    def test_without_is_latest_nothing_is_looked_for(self):
        for version, digest in (("beta", OTHER_DIGEST), ("v10.2.0", LATEST_DIGEST)):
            with self.subTest(version):
                pushed, lookups, _log = self.tag_and_push(
                    version, digest, is_latest="false"
                )
                self.assert_only_version(version, pushed)
                self.assertEqual([], lookups)
