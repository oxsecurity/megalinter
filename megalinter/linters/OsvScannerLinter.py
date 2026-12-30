#!/usr/bin/env python3
"""
Use OsvScanner to check for dependency vulnerabilities.
A repository without any package source is a success: the descriptor calls
osv-scanner with --allow-no-lockfiles, and this class tells the user about it.
"""

from megalinter import Linter, config


class OsvScannerLinter(Linter):

    def execute_lint_command(self, command):
        return_code, return_output = super().execute_lint_command(command)
        if return_code == 0 and "no package sources found" in return_output.lower():
            self.log_linter_notice(
                "[osv-scanner] No package sources found: nothing to scan"
            )
        return return_code, return_output

    def pre_test(self, test_name):
        if test_name.endswith(("file_lint_mode", "list_of_files_lint_mode")):
            config.set_value(
                self.request_id,
                "REPOSITORY_OSV_SCANNER_FILE_NAMES_REGEX",
                ["package.*json"],
            )
