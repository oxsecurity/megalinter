#!/usr/bin/env python3
"""
Unit tests for the relative paths of the workspace and of the report folder
"""

import os
import subprocess
import sys
import tempfile
import unittest
import uuid
from unittest import mock

from megalinter import config, utils
from megalinter.MegaLinter import Megalinter


class WorkspacePathsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = os.path.realpath(folder.name)
        self.request_id = str(uuid.uuid1())

    def build(self, values, workspace=None):
        config.set_config(self.request_id, values)
        self.addCleanup(config.delete)
        mega_linter = Megalinter.__new__(Megalinter)
        mega_linter.request_id = self.request_id
        mega_linter.arg_input = None
        mega_linter.arg_output = None
        mega_linter.workspace = workspace or self.root
        mega_linter.github_workspace = self.root
        return mega_linter

    def test_relative_report_folder_is_in_the_workspace(self):
        for name in ("REPORT_OUTPUT_FOLDER", "OUTPUT_FOLDER"):
            with self.subTest(name):
                mega_linter = self.build({name: "quality/reports"})
                mega_linter.initialize_output()
                expected = os.path.join(self.root, "quality", "reports")
                self.assertEqual(expected, os.path.normpath(mega_linter.report_folder))
                self.assertTrue(os.path.isdir(expected))

    def test_other_report_folders_are_kept(self):
        absolute = os.path.join(self.root, "elsewhere")
        for value in (absolute, "none", "false"):
            with self.subTest(value):
                mega_linter = self.build({"REPORT_OUTPUT_FOLDER": value})
                mega_linter.initialize_output()
                self.assertEqual(value, mega_linter.report_folder)

    def test_empty_report_folder_is_the_default_one(self):
        source = os.path.join(self.root, "source.py")
        with open(source, "w", encoding="utf-8") as file:
            file.write("")
        for name in ("REPORT_OUTPUT_FOLDER", "OUTPUT_FOLDER"):
            with self.subTest(name):
                mega_linter = self.build({name: "", "CLEAR_REPORT_FOLDER": "true"})
                mega_linter.initialize_output()
                self.assertEqual(
                    os.path.join(self.root, "megalinter-reports"),
                    mega_linter.report_folder,
                )
                self.assertTrue(os.path.isfile(source))

    def test_report_folder_is_not_linted(self):
        for values in (
            {"REPORT_OUTPUT_FOLDER": "./quality/reports"},
            {"OUTPUT_FOLDER": "quality/reports/"},
        ):
            with self.subTest(values):
                mega_linter = self.build(values)
                utils.clear_excluded_directories_caches()
                mega_linter.initialize_output()
                report = os.path.join(mega_linter.report_folder, "report.json")
                with open(report, "w", encoding="utf-8") as file:
                    file.write("{}")
                self.assertEqual([], mega_linter.list_files_all())

    def test_untrusted_report_folder_starts_from_github_workspace(self):
        workspace = os.path.join(self.root, "untrusted")
        for value, kept in (("trusted", False), ("untrusted/reports", True)):
            with self.subTest(value):
                settings = config.drop_repository_host_settings(
                    {"REPORT_OUTPUT_FOLDER": value},
                    {"GITHUB_WORKSPACE": self.root},
                    workspace,
                )
                self.assertIs(kept, "REPORT_OUTPUT_FOLDER" in settings)

    def test_untrusted_relative_report_folder_is_compared_with_the_workspace(self):
        for value, expected in (
            ("reports", True),
            ("../reports", False),
            (".", False),
            (".git/reports", False),
        ):
            with self.subTest(value):
                self.assertIs(expected, config.is_safe_report_folder(value, self.root))

    def test_default_workspace_can_be_a_folder_of_the_mounted_one(self):
        os.makedirs(os.path.join(self.root, "services", "api"))
        mega_linter = self.build({"DEFAULT_WORKSPACE": "services/api"})
        with mock.patch(
            "megalinter.MegaLinter.DEFAULT_DOCKER_WORKSPACE_DIR", self.root
        ):
            workspace = mega_linter.get_workspace({})
        self.assertEqual(self.root + os.path.sep + "services/api", workspace)

    def test_relative_default_workspace_is_removed_from_the_start_of_paths_only(self):
        paths = {
            "/tmp/lint/api/x.py": "x.py",
            "file:///tmp/lint/api/x.py": "file://x.py",
            "/github/workspace/api/x.py": "x.py",
            "api/x.py": "x.py",
            "lib/api/x.py": "lib/api/x.py",
            "my-api/x.py": "my-api/x.py",
        }
        # The replacements are computed when the module is loaded
        script = (
            "import sys; from megalinter import utils; "
            "print(*map(utils.normalize_log_string, sys.argv[1:]), sep=chr(10))"
        )
        result = subprocess.run(
            [sys.executable, "-c", script, *paths],
            env={**os.environ, "DEFAULT_WORKSPACE": "api"},
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(list(paths.values()), result.stdout.splitlines())


if __name__ == "__main__":
    unittest.main()
