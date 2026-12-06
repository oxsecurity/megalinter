#!/usr/bin/env python3
"""
Use zizmor to lint GitHub Actions files
https://zizmor.sh/
"""

import os

import megalinter
from megalinter import config

# Variables zizmor reads its GitHub token from
ZIZMOR_TOKEN_VARIABLES = ("GH_TOKEN", "GITHUB_TOKEN", "ZIZMOR_GITHUB_TOKEN")


class ZizmorLinter(megalinter.Linter):
    def pre_test(self, test_name):
        config.set_value(
            self.request_id, "ACTION_ZIZMOR_UNSECURED_ENV_VARIABLES", "GITHUB_TOKEN"
        )

    # A token hidden by MegaLinter reaches the linter as "HIDDEN_BY_MEGALINTER": zizmor
    # sends it to GitHub, which answers 401, and the ref-confusion audit fails on every
    # workflow. Without a token, zizmor skips its online audits instead
    def native_environment(self, env):
        env = super().native_environment(env)
        return {
            key: value
            for key, value in env.items()
            if not (
                key in ZIZMOR_TOKEN_VARIABLES and value == config.HIDDEN_VALUE
            )
        }

    def execute_lint_command(self, command):
        return_code, return_output = super().execute_lint_command(command)
        # --format=sarif always exits 0 regardless of findings (unless zizmor
        # itself errors), which would otherwise skip MegaLinter's error
        # counting: it's gated on a non-zero return code. Recover a
        # findings-reflecting return code from the SARIF results just written
        if (
            return_code == 0
            and self.can_output_sarif is True
            and self.output_sarif is True
            and self.sarif_output_file is not None
            and os.path.isfile(self.sarif_output_file)
            and (
                self.get_sarif_result_count(return_output, "error") > 0
                or self.get_sarif_result_count(return_output, "warning") > 0
            )
        ):
            return_code = 1
        return return_code, return_output
