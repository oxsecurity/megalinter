#!/usr/bin/env python3
"""
Unit tests for the relative paths of the workspace and of the report folder
"""

import os
import tempfile
import unittest
import uuid
from unittest import mock

from megalinter import config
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


if __name__ == "__main__":
    unittest.main()
