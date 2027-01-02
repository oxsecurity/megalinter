#!/usr/bin/env python3
# The system can refuse to start the program of a linter: the other linters must still run
import errno
import os
import subprocess
from unittest import mock

from megalinter.native.toolchain import Toolchain
from megalinter.tests.test_megalinter.linter_timeout_test import build_linter
from megalinter.tests.test_megalinter.native.native_home import NativeHomeTestCase

REINSTALL = "megalinter install-linters X_TOOL --force"


class BlockedProgramTest(NativeHomeTestCase):
    def setUp(self):
        super().setUp()
        self.program = os.path.join(self.home, "tool.exe")
        with open(self.program, "w", encoding="utf-8") as file:
            file.write("not a program")
        os.chmod(self.program, 0o755)

    # Same order as in a run: the version is read after the lint
    def lint(self):
        linter = build_linter(self.request_id, self.workspace)
        linter.name = "X_TOOL"
        linter.linter_name = "tool"
        linter.version_command_return_code = 0
        linter.version_extract_regex = r"\d+(\.\d+)+"
        linter.linter_version_cache = None
        linter.hidden_token_variables = []
        linter.can_run_repository_code = None
        linter.disable_errors_if_less_than = 5
        linter.native_toolchain = Toolchain(
            [self.home], install_dir=self.home, version="1.2.3"
        )
        linter.build_version_command = lambda: [self.program, "--version"]
        return_code, output = linter.execute_lint_command([self.program])
        self.assertNotEqual(return_code, 0)
        # The accepted errors must not hide a linter that did not run
        self.assertIsNone(linter.disable_errors_if_less_than)
        self.assertEqual(linter.get_linter_version(), "1.2.3")
        return output

    def lint_blocked(self, platform, error):
        with (
            mock.patch("megalinter.Linter.sys.platform", platform),
            mock.patch("megalinter.Linter.shutil.which", return_value=self.program),
            mock.patch.object(subprocess, "run", side_effect=error) as run,
        ):
            output = self.lint()
        self.assertEqual(run.call_count, 2)
        self.assertIn(f"the system refused to start {self.program} ({error})", output)
        return output

    # Really started, to get the real error of each system
    def test_damaged_program(self):
        output = self.lint()
        self.assertIn(f"the system refused to start {self.program}", output)
        self.assertIn(REINSTALL, output)

    def test_blocked_program_on_windows(self):
        # An infected file is not a PermissionError
        for error in (PermissionError(13, "denied"), OSError(22, "virus")):
            with self.subTest(error=error):
                output = self.lint_blocked("win32", error)
                self.assertIn("an antivirus is a likely cause", output)
                self.assertIn(REINSTALL, output)

    def test_program_without_permission(self):
        output = self.lint_blocked("linux", PermissionError(13, "denied"))
        self.assertIn("the permission to execute it", output)
        self.assertIn(REINSTALL, output)

    # Installing the program again would not help
    def test_too_many_arguments(self):
        output = self.lint_blocked("linux", OSError(errno.E2BIG, "too long"))
        self.assertNotIn("the permission to execute it", output)
        self.assertNotIn(REINSTALL, output)
