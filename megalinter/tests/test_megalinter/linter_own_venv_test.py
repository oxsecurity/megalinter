#!/usr/bin/env python3
# In the Docker images, the PATH holds the venv of every Python linter, and some of them
# also contain the executable of another linter: each linter must run from its own venv
import os
import sys
import tempfile
import unittest
from unittest import mock

from megalinter.Linter import Linter


class LinterOwnVenvTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.venvs = folder.name
        patcher = mock.patch.object(
            sys.modules[Linter.__module__], "VENVS_DIR", self.venvs
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.linter = Linter.__new__(Linter)
        self.linter.linter_name = "tool"
        self.linter.native_toolchain = None
        self.linter.hidden_token_variables = []
        self.own = self.venv_bin("tool")
        self.path = ["/usr/local/bin", self.venv_bin("other"), self.own, "/opt/bin"]

    def venv_bin(self, name):
        return f"{self.venvs}/{name}/bin"

    def linter_path(self, folders):
        source = {"PATH": os.pathsep.join(folders), "OTHER": "kept"}
        env = self.linter.linter_environment(source)
        self.assertEqual(os.pathsep.join(folders), source["PATH"])
        self.assertEqual("kept", env["OTHER"])
        return env["PATH"].split(os.pathsep)

    # python, and what the users install with pip, are before the venvs: still the case
    def test_own_venv_comes_before_the_other_ones(self):
        os.makedirs(self.own)
        self.assertEqual(
            ["/usr/local/bin", self.own, self.venv_bin("other"), "/opt/bin"],
            self.linter_path(self.path),
        )

    def test_own_venv_is_added_to_a_path_without_venv(self):
        os.makedirs(self.own)
        self.assertEqual(["/usr/bin", self.own], self.linter_path(["/usr/bin"]))

    def test_path_is_unchanged_without_own_venv(self):
        self.assertEqual(self.path, self.linter_path(self.path))

    def test_version_command_calls_the_executable_of_the_own_venv(self):
        other_bin = self.venv_bin("other")
        for folder in (other_bin, self.own):
            os.makedirs(folder)
            executable = os.path.join(folder, "tool.exe")
            with open(executable, "w", encoding="utf-8"):
                pass
            os.chmod(executable, 0o755)
        self.linter.cli_executable_version = ["tool.exe"]
        self.linter.cli_version_extra_args = []
        self.linter.cli_version_arg_name = "--version"
        path = os.pathsep.join([other_bin, self.own])
        with mock.patch.dict(os.environ, {"PATH": path}):
            command = self.linter.build_version_command()
        self.assertEqual([os.path.join(self.own, "tool.exe"), "--version"], command)

    def test_native_mode_only_uses_its_toolchain(self):
        os.makedirs(self.own)
        self.linter.native_toolchain = mock.Mock()
        env = {"PATH": "/home/user/.megalinter/tool/bin"}
        with mock.patch.object(self.linter, "native_environment", return_value=env):
            self.assertEqual(env, self.linter.linter_environment({}))


if __name__ == "__main__":
    unittest.main()
