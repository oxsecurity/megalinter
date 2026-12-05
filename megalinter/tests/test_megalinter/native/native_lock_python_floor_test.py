import tempfile
import unittest
from unittest import mock

from megalinter.native import lock, methods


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
    def install(self, lock_common):
        destination = tempfile.mkdtemp()
        context = methods.InstallContext(
            "X",
            {"requires": [{"runtime": "python", "version": ">=3.10"}]},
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
        self.assertEqual(self.install({"python_requires": ">=3.11"}), ">=3.11")

    def test_descriptor_floor_used_without_lock_floor(self):
        self.assertEqual(self.install({}), ">=3.10")
