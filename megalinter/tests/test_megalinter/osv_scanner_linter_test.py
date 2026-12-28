#!/usr/bin/env python3
"""
Unit tests for OsvScannerLinter: a repository without any package source has nothing
to scan, which is a success. The outputs are the ones of osv-scanner 2.3.8 (Docker)
and 2.7.1 (native mode), called with --allow-no-lockfiles.
"""

import json
import os
import tempfile
import unittest
import uuid
from types import SimpleNamespace
from unittest import mock

from megalinter import config, linter_factory, utils

NOTICE = "[osv-scanner] No package sources found: nothing to scan"
EMPTY_SARIF = json.dumps(
    {
        "version": "2.1.0",
        "runs": [
            {
                "tool": {"driver": {"name": "osv-scanner", "rules": []}},
                "results": [],
            }
        ],
    },
    indent=2,
)
NO_PACKAGE_LOG = "Scanning dir .\nNo package sources found\n"
UNREADABLE_LOCK_FILE_LOG = (
    "Scanning dir .\n"
    "Error during extraction: (extracting as javascript/packagelockjson) "
    "package-lock.json: could not extract: invalid character\n"
    "No package sources found\n"
)


class OsvScannerLinterTest(unittest.TestCase):
    def setUp(self):
        self.request_id = str(uuid.uuid1())
        self.addCleanup(config.delete, self.request_id)
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.workspace = temp_dir.name

    def run_linter(self, return_code, output, output_sarif):
        config.set_config(self.request_id, {"default_workspace": self.workspace})
        report_folder = os.path.join(self.workspace, "megalinter-reports")
        os.makedirs(os.path.join(report_folder, "sarif"))
        linter = linter_factory.build_linter(
            "REPOSITORY",
            "osv-scanner",
            {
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
                "report_folder": report_folder,
                "output_sarif": output_sarif,
                "post_linter_status": False,
                "request_id": self.request_id,
            },
        )
        linter.master = SimpleNamespace(
            active_linters=[linter],
            all_diff_files=[],
            sarif_to_human=False,
            megalinter_flavor="all",
        )
        linter.reporters = []
        linter.linter_version_cache = "2.3.8"
        # The executable is not installed where the unit tests run
        with (
            mock.patch("megalinter.Linter.shutil.which", return_value="osv-scanner"),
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

    def assert_nothing_to_scan(self, linter):
        self.assertIn("--allow-no-lockfiles", linter.lint_command_log[0])
        self.assertEqual("success", linter.status)
        self.assertEqual(0, linter.return_code)
        self.assertEqual(0, linter.total_number_errors)
        self.assertEqual(0, linter.total_number_warnings)
        self.assertIn(NOTICE, linter.log_lines_pre)

    def test_no_package_source(self):
        linter = self.run_linter(
            0, NO_PACKAGE_LOG + "\nNo issues found\n", output_sarif=False
        )
        self.assert_nothing_to_scan(linter)

    def test_no_package_source_with_sarif(self):
        with self.assertNoLogs(level="ERROR"):
            linter = self.run_linter(0, NO_PACKAGE_LOG + EMPTY_SARIF, output_sarif=True)
        self.assert_nothing_to_scan(linter)
        with open(linter.sarif_output_file, encoding="utf-8") as sarif_file:
            self.assertEqual([], json.load(sarif_file)["runs"][0]["results"])

    def test_unreadable_lock_file_is_an_error(self):
        for output_sarif, output in (
            (False, UNREADABLE_LOCK_FILE_LOG + "\nNo issues found\n"),
            (True, UNREADABLE_LOCK_FILE_LOG + EMPTY_SARIF),
        ):
            with self.subTest(output_sarif=output_sarif):
                self.workspace = tempfile.mkdtemp(dir=self.workspace)
                linter = self.run_linter(127, output, output_sarif)
                self.assertEqual("error", linter.status)
                self.assertEqual(1, linter.total_number_errors)
                self.assertNotIn(NOTICE, linter.log_lines_pre)


if __name__ == "__main__":
    unittest.main()
