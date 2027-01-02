import os
import tempfile
import unittest
from unittest import mock

from megalinter.native import lock, methods

REPOSITORY = os.path.abspath(os.path.join(os.path.dirname(__file__), *[os.pardir] * 4))
PYTHON_VERSION_FILE = os.path.join(REPOSITORY, ".python-version")
RUNNER_NATIVE_FILE = os.path.join(REPOSITORY, "mega-linter-runner", "lib", "native.js")


def pypi_answer(requires_python_by_url):
    def read_json_url(url):
        return {"info": {"requires_python": requires_python_by_url[url]}}

    return read_json_url


class PipPythonFloorTest(unittest.TestCase):
    def floor(self, resolved, requires_python_by_url):
        read_json_url = mock.Mock(side_effect=pypi_answer(requires_python_by_url))
        return lock.pip_python_floor(resolved, read_json_url), read_json_url

    def test_floor_raised_to_requires_python_of_pinned_package(self):
        floor, _ = self.floor(
            {
                "packages": ["cfn-lint[sarif]==1.61.0"],
                "requires": [{"runtime": "python", "version": ">=3.10"}],
            },
            {"https://pypi.org/pypi/cfn-lint/1.61.0/json": ">=3.11,<3.16"},
        )
        self.assertEqual(floor, "3.11")

    def test_declared_floor_kept_when_higher(self):
        floor, _ = self.floor(
            {
                "packages": ["checkov==3.4.6"],
                "requires": [{"runtime": "python", "version": ">=3.11"}],
            },
            {"https://pypi.org/pypi/checkov/3.4.6/json": ">=3.10"},
        )
        self.assertEqual(floor, "3.11")

    def test_versions_compared_numerically(self):
        floor, _ = self.floor(
            {
                "packages": ["tool==1.0"],
                "requires": [{"runtime": "python", "version": ">=3.9"}],
            },
            {"https://pypi.org/pypi/tool/1.0/json": ">=3.10"},
        )
        self.assertEqual(floor, "3.10")

    def test_unpinned_packages_and_missing_requires_python_are_ignored(self):
        floor, read_json_url = self.floor(
            {
                "packages": ["setuptools", "plugin>=1.0", "tool==2.0"],
                "requires": [{"runtime": "python", "version": ">=3.9"}],
            },
            {"https://pypi.org/pypi/tool/2.0/json": None},
        )
        self.assertEqual(floor, "3.9")
        read_json_url.assert_called_once_with("https://pypi.org/pypi/tool/2.0/json")


class InstallPipPythonConstraintTest(unittest.TestCase):
    def install(self, lock_common, python_version=">=3.10"):
        requires = (
            [{"runtime": "python", "version": python_version}] if python_version else []
        )
        destination = tempfile.mkdtemp()
        context = methods.InstallContext(
            "X",
            {"requires": requires},
            {"common": {"requirements": "tool==1.0 \\\n", **lock_common}},
            {},
            destination,
            destination,
            {"PATH": ""},
            ["tool"],
            False,
        )
        with (
            mock.patch.object(methods.shutil, "which", return_value="uv"),
            mock.patch.object(methods, "run_command") as run_command,
        ):
            methods.install_pip(context)
        venv_command = run_command.call_args_list[0].args[0]
        return venv_command[venv_command.index("--python") + 1]

    def test_lock_floor_overrides_descriptor_floor(self):
        self.assertEqual(
            self.install({"python_requires": ">=3.11"}),
            f">=3.11,{methods.PYTHON_MAXIMUM}",
        )

    def test_descriptor_floor_used_without_lock_floor(self):
        self.assertEqual(self.install({}), f">=3.10,{methods.PYTHON_MAXIMUM}")

    def test_maximum_used_without_any_floor(self):
        self.assertEqual(self.install({}, python_version=None), methods.PYTHON_MAXIMUM)


class PythonMaximumTest(unittest.TestCase):
    # These files are not in the Docker images, where the native tests also run
    @unittest.skipUnless(
        os.path.isfile(PYTHON_VERSION_FILE) and os.path.isfile(RUNNER_NATIVE_FILE),
        "sources of the repository not available",
    )
    def test_maximum_follows_the_python_version_of_megalinter(self):
        with open(PYTHON_VERSION_FILE, encoding="utf-8") as f:
            major, minor = f.read().strip().split(".")[:2]
        self.assertEqual(methods.PYTHON_MAXIMUM, f"<{major}.{int(minor) + 1}")
        with open(RUNNER_NATIVE_FILE, encoding="utf-8") as f:
            self.assertIn(f'PYTHON_MAXIMUM = "{methods.PYTHON_MAXIMUM}";', f.read())
