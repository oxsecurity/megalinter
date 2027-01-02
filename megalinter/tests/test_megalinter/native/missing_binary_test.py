#!/usr/bin/env python3
# An antivirus can delete the binary of an installed linter, and leave its folder
import os
import zipfile
from unittest import mock

from megalinter import Linter
from megalinter.native import installer, methods
from megalinter.native.context import current_platform
from megalinter.native.state import install_key, read_state, update_state
from megalinter.native.toolchain import Toolchain, installed_toolchain
from megalinter.tests.test_megalinter.native.native_home import NativeHomeTestCase

SUFFIX = ".exe" if os.name == "nt" else ""
TOOL = "tool" + SUFFIX


class MissingBinaryTest(NativeHomeTestCase):
    # Real installer, with a local file instead of the download
    def install(self, archive="none", file=TOOL, **native_install):
        definition = {"method": "binary", "version": "1", **native_install}
        spec = mock.Mock(key="X")
        native_installer = installer.NativeInstaller(self.request_id)
        native_installer.prepare = mock.Mock(return_value=(definition, definition))
        asset = os.path.join(self.workspace, "asset")
        if archive == "zip":
            with zipfile.ZipFile(asset, "w") as content:
                info = zipfile.ZipInfo(file)
                info.create_system = 3
                info.external_attr = 0o100755 << 16
                content.writestr(info, "program")
        else:
            with open(asset, "w", encoding="utf-8") as content:
                content.write("program")
        locked = {"url": "", "sha256": "", "archive": archive, "name": file}
        lock = {"platforms": {current_platform(): {"assets": [locked]}}}
        with (
            mock.patch.object(installer, "load_lock", return_value=lock),
            mock.patch.object(installer, "check_lock_fresh"),
            mock.patch.object(installer, "resolve_requirements", return_value=[]),
            mock.patch.object(
                installer,
                "native_linter_properties",
                return_value={"linter_name": "tool"},
            ),
            mock.patch.object(methods, "fetch_verified", return_value=asset) as fetch,
        ):
            native_installer.install(spec)
        folder = installer.linter_install_dir(self.home, "X", definition)
        return definition, os.path.join(folder, *file.split("/")), fetch.call_count

    def check(self, **native_install):
        definition, program, downloads = self.install(**native_install)
        self.assertEqual(downloads, 1)
        self.assertIsNotNone(installed_toolchain(self.home, "X", definition))
        # A healthy install is not installed again
        self.assertEqual(self.install(**native_install)[2], 0)
        os.remove(program)
        self.assertIsNone(installed_toolchain(self.home, "X", definition))
        self.assertEqual(self.install(**native_install)[2], 1)
        self.assertTrue(os.path.isfile(program))
        self.assertEqual(self.install(**native_install)[2], 0)

    def test_binary_without_executables(self):
        self.check()

    def test_binary_of_an_archive_without_executables(self):
        self.check(archive="zip")

    def test_binary_with_executables(self):
        self.check(file="bin/" + TOOL, archive="zip", executables={"tool": "bin/tool"})

    # The shim stays when the renamed binary is deleted
    def test_renamed_binary(self):
        self.check(file="tool-1.0" + SUFFIX, executables={"tool": "tool-1.0" + SUFFIX})

    def test_launcher_has_no_binary_to_check(self):
        launcher = {"launcher": "java", "args": ["-jar", "tool.jar"]}
        options = {"file": "tool.jar", "executables": {"tool": launcher}}
        self.assertEqual(self.install(**options)[2], 1)
        self.assertEqual(self.install(**options)[2], 0)

    # Installed by a version of MegaLinter that did not write "programs"
    def test_older_install_is_kept(self):
        definition, _, _ = self.install()
        entry = read_state(self.home)["linters"]["X"]
        del entry["programs"]
        name = install_key("X", entry["spec_hash"])
        update_state(self.home, "installs", name, entry)
        self.assertIsNotNone(installed_toolchain(self.home, "X", definition))

    @mock.patch("megalinter.Linter.shutil.which", return_value=None)
    @mock.patch("megalinter.Linter.sys.platform", "win32")
    def test_the_error_says_to_check_the_antivirus_first(self, _which):
        linter = Linter.__new__(Linter)
        linter.name = "X"
        linter.linter_name = "tool"
        linter.workspace = self.home
        linter.lint_command_env = {}
        linter._cached_subprocess_env = {"PATH": self.home}
        linter.native_toolchain = Toolchain([self.home], install_dir=self.home)
        return_code, output = linter.execute_lint_command(["tool"])
        self.assertNotEqual(return_code, 0)
        self.assertIn("Unable to find command: tool", output)
        self.assertIn(self.home, output)
        self.assertIn("check its quarantine or its alert before", output)
        self.assertIn("megalinter install-linters X", output)
        # Without native mode, nothing was installed by MegaLinter
        linter.native_toolchain = None
        self.assertEqual(
            linter.execute_lint_command(["tool"])[1], "Unable to find command: tool"
        )
