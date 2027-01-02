#!/usr/bin/env python3
# An antivirus can delete the binary of an installed linter, and leave its folder
import os
import shutil
import tempfile
import unittest
from unittest import mock

from megalinter import Linter
from megalinter.native.context import current_platform
from megalinter.native.lock import compute_spec_hash
from megalinter.native.state import install_key, update_state
from megalinter.native.toolchain import Toolchain, installed_toolchain


class MissingBinaryTest(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home, True)
        self.folder = os.path.join(self.home, "linters", "X")
        os.makedirs(os.path.join(self.folder, "bin"))

    def write(self, name):
        with open(os.path.join(self.folder, *name.split("/")), "w") as file:
            file.write("")

    def install(self, **native_install):
        spec_hash = compute_spec_hash(native_install)
        entry = {
            "dir": self.folder,
            "spec_hash": spec_hash,
            "platform": current_platform(),
            "version": "1",
        }
        update_state(self.home, "installs", install_key("X", spec_hash), entry)
        return lambda: installed_toolchain(self.home, "X", native_install)

    def test_a_deleted_binary_is_not_installed(self):
        for target, file in (("bin/tool", "bin/tool"), ("bin/tool", "bin/tool.exe")):
            with self.subTest(file=file):
                toolchain = self.install(
                    method="binary", version="1", executables={"tool": target}
                )
                self.assertIsNone(toolchain())
                self.write(file)
                self.assertIsNotNone(toolchain())
                os.remove(os.path.join(self.folder, *file.split("/")))
                self.assertIsNone(toolchain())

    def test_the_binary_of_this_platform_is_checked(self):
        self.write("tool-of-the-platform")
        toolchain = self.install(
            method="binary",
            version="1",
            executables={"tool": "tool"},
            overrides={
                current_platform(): {"executables": {"tool": "tool-of-the-platform"}}
            },
        )
        self.assertIsNotNone(toolchain())

    def test_other_installs_do_not_change(self):
        launcher = {"launcher": "java", "args": ["-jar", "tool.jar"]}
        for native_install in (
            {"method": "binary", "executables": {"tool": launcher}},
            {"method": "binary"},
            {"method": "pip", "executables": {"tool": "tool"}},
        ):
            with self.subTest(native_install=native_install):
                self.assertIsNotNone(self.install(version="1", **native_install)())

    @mock.patch("megalinter.Linter.shutil.which", return_value=None)
    @mock.patch("megalinter.Linter.sys.platform", "win32")
    def test_the_error_names_the_folder_and_the_antivirus(self, _which):
        linter = Linter.__new__(Linter)
        linter.name = "X"
        linter.linter_name = "tool"
        linter.workspace = self.home
        linter.lint_command_env = {}
        linter._cached_subprocess_env = {"PATH": self.folder}
        linter.native_toolchain = Toolchain([self.folder], install_dir=self.folder)
        return_code, output = linter.execute_lint_command(["tool"])
        self.assertNotEqual(return_code, 0)
        self.assertIn("Unable to find command: tool", output)
        self.assertIn(self.folder, output)
        self.assertIn("megalinter install-linters X", output)
        # Without native mode, nothing was installed by MegaLinter
        linter.native_toolchain = None
        self.assertEqual(
            linter.execute_lint_command(["tool"])[1], "Unable to find command: tool"
        )
