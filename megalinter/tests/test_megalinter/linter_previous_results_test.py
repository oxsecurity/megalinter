#!/usr/bin/env python3
"""The results of a previous run, kept in the report folder, must not be taken for
the ones of the current run."""

import json
import os
import tempfile
import unittest
import uuid
from types import SimpleNamespace
from unittest import mock

from megalinter import config, linter_factory, utils

PREVIOUS_SARIF = {
    "runs": [
        {
            "tool": {"driver": {"name": "yamllint"}},
            "results": [{"ruleId": "old", "message": {"text": "old problem"}}],
        }
    ]
}


class LinterPreviousResultsTest(unittest.TestCase):
    def setUp(self):
        self.request_id = str(uuid.uuid1())
        self.addCleanup(config.delete, self.request_id)
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.workspace = temp_dir.name
        self.report_folder = os.path.join(self.workspace, "megalinter-reports")
        self.sarif_file = os.path.join(
            self.report_folder, "sarif", "YAML_YAMLLINT.sarif"
        )
        os.makedirs(os.path.dirname(self.sarif_file))
        with open(self.sarif_file, "w", encoding="utf-8") as file:
            json.dump(PREVIOUS_SARIF, file)

    def run_linter(self, files, output, output_sarif=True):
        config.set_config(self.request_id, {"default_workspace": self.workspace})
        params = {
            "default_linter_activation": True,
            "enable_descriptors": [],
            "enable_linters": [],
            "disable_descriptors": [],
            "disable_linters": [],
            "disable_errors_linters": [],
            "github_workspace": self.workspace,
            "workspace": self.workspace,
            "linter_rules_path": self.workspace,
            "default_rules_location": utils.get_default_rules_location(),
            "report_folder": self.report_folder,
            "output_sarif": output_sarif,
            "post_linter_status": False,
            "request_id": self.request_id,
        }
        linter = linter_factory.build_linter("YAML", "yamllint", params)
        linter.master = SimpleNamespace(
            active_linters=[linter],
            all_diff_files=[],
            sarif_to_human=False,
            megalinter_flavor="all",
        )
        linter.reporters = []
        linter.files = files
        with mock.patch.object(linter, "execute_lint_command") as execute_mock:

            def execute(_command):
                linter.manage_sarif_output(output)
                return 0, output

            execute_mock.side_effect = execute
            linter.run()
        return linter

    def test_linter_without_problem_any_more(self):
        linter = self.run_linter(["a.yml"], "")
        self.assertEqual("success", linter.status)
        self.assertEqual([], linter.sarif_findings)

    def test_linter_without_file_to_lint(self):
        linter = self.run_linter([], "")
        self.assertFalse(linter.sarif_findings)
        self.assertFalse(os.path.isfile(self.sarif_file))

    def test_sarif_disabled_keeps_previous_sarif_file(self):
        linter = self.run_linter(["a.yml"], "", output_sarif=False)
        self.assertEqual("success", linter.status)
        self.assertFalse(linter.sarif_findings)
        self.assertTrue(os.path.isfile(self.sarif_file))


if __name__ == "__main__":
    unittest.main()
