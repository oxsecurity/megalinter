#!/usr/bin/env python3
# In the Docker images, the PATH holds the venv of every Python linter, and some of them
# also contain the executable of another linter: each linter must run from its own venv
import os
import sys
import tempfile
import unittest
from unittest import mock

from megalinter.Linter import Linter

PATH_OF_THE_IMAGE = os.pathsep.join(["/usr/bin", "/venvs/other/bin", "/venvs/tool/bin"])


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

    def create_venv(self):
        venv_bin = os.path.join(self.venvs, "tool", "bin")
        os.makedirs(venv_bin)
        return venv_bin

    def test_own_venv_comes_first(self):
        venv_bin = self.create_venv()
        source = {"PATH": PATH_OF_THE_IMAGE, "OTHER": "kept"}
        env = self.linter.linter_environment(source)
        self.assertEqual(
            {
                "PATH": os.pathsep.join([venv_bin, PATH_OF_THE_IMAGE]),
                "OTHER": "kept",
            },
            env,
        )
        self.assertEqual(PATH_OF_THE_IMAGE, source["PATH"])

    def test_path_is_unchanged_without_venv(self):
        env = self.linter.linter_environment({"PATH": PATH_OF_THE_IMAGE})
        self.assertEqual({"PATH": PATH_OF_THE_IMAGE}, env)

    def test_native_mode_only_uses_its_toolchain(self):
        self.create_venv()
        self.linter.native_toolchain = mock.Mock()
        env = {"PATH": "/home/user/.megalinter/tool/bin"}
        with mock.patch.object(self.linter, "native_environment", return_value=env):
            self.assertEqual(env, self.linter.linter_environment({}))


if __name__ == "__main__":
    unittest.main()
