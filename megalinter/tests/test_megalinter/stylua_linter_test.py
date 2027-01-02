#!/usr/bin/env python3
"""
Unit tests for StyLuaLinter: with --output-format json, StyLua exits with 0 when its only
problem is a file that it can not parse. The outputs are the ones of StyLua 2.7.0
"""

import json
import os
import tempfile
import unittest
import uuid
from types import SimpleNamespace
from unittest import mock

from megalinter import config, linter_factory, utils

PARSE_ERROR = json.dumps(
    [
        {
            "filename": "a.lua",
            "location": {
                "end": 147,
                "end_column": 26,
                "end_line": 9,
                "start": 125,
                "start_column": 4,
                "start_line": 9,
            },
            "message": "unexpected token ``: expected `end` to close function body block",
            "type": "parse_error",
        }
    ]
)


class StyLuaLinterTest(unittest.TestCase):
    def setUp(self):
        self.request_id = str(uuid.uuid1())
        self.workspace = self.enterContext(tempfile.TemporaryDirectory())
        config.set_config(self.request_id, {"default_workspace": self.workspace})
        self.addCleanup(config.delete, self.request_id)

    def run_linter(self, lint_mode, return_code, output):
        report_folder = os.path.join(self.workspace, "megalinter-reports")
        os.makedirs(os.path.join(report_folder, "sarif"), exist_ok=True)
        no_selection = dict.fromkeys(
            [
                "enable_descriptors",
                "enable_linters",
                "disable_descriptors",
                "disable_linters",
                "disable_errors_linters",
            ],
            [],
        )
        params = {
            **no_selection,
            "request_id": self.request_id,
            "default_linter_activation": True,
            "workspace": self.workspace,
            "github_workspace": self.workspace,
            "default_rules_location": utils.get_default_rules_location(),
            "report_folder": report_folder,
            "output_sarif": True,
            "post_linter_status": False,
        }
        linter = linter_factory.build_linter("LUA", "stylua", params)
        linter.cli_lint_mode = lint_mode
        linter.files = [os.path.join(self.workspace, "a.lua")]
        linter.master = SimpleNamespace(
            active_linters=[linter],
            all_diff_files=[],
            sarif_to_human=False,
            megalinter_flavor="all",
        )
        linter.reporters = []
        linter.linter_version_cache = "2.7.0"
        # The executable is not installed where the unit tests run
        with (
            mock.patch("megalinter.Linter.shutil.which", return_value="stylua"),
            mock.patch.object(
                linter, "_run_lint_subprocess", return_value=(return_code, output)
            ),
            mock.patch.object(
                linter,
                "run_windows_lint_subprocess",
                return_value=(return_code, output),
            ),
        ):
            linter.run()
        return linter

    def test_parse_error_is_an_error_in_each_lint_mode(self):
        for lint_mode in ("file", "list_of_files", "project"):
            with self.subTest(lint_mode=lint_mode):
                linter = self.run_linter(lint_mode, 0, PARSE_ERROR)
                self.assertIn("--output-format json", linter.lint_command_log[0])
                self.assertEqual("error", linter.status)
                self.assertEqual(1, linter.return_code)
                self.assertEqual(1, linter.total_number_errors)

    def test_no_problem_is_a_success(self):
        linter = self.run_linter("list_of_files", 0, "")
        self.assertEqual("success", linter.status)
        self.assertEqual(0, linter.return_code)
        self.assertEqual(0, linter.total_number_errors)


if __name__ == "__main__":
    unittest.main()
