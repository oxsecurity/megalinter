#!/usr/bin/env python3
"""
Unit tests of the linter environment: a GitHub token hidden by MegaLinter must not
reach the tools, which would send "HIDDEN_BY_MEGALINTER" to GitHub and get a 401
"""

import unittest
import uuid

from megalinter import config
from megalinter.linters.TfLintLinter import TfLintLinter
from megalinter.linters.ZizmorLinter import ZizmorLinter


class HiddenTokenEnvTest(unittest.TestCase):
    def setUp(self):
        self.request_id = str(uuid.uuid1())

    def tearDown(self):
        config.delete(self.request_id)

    def _environment(self, linter_class, runtime_config, unsecured=None):
        config.set_config(self.request_id, runtime_config)
        linter = linter_class.__new__(linter_class)
        linter.request_id = self.request_id
        linter.native_toolchain = None
        linter.unsecured_env_variables = unsecured or []
        return linter.native_environment(
            config.build_env(self.request_id, True, linter.unsecured_env_variables)
        )

    def test_zizmor_hidden_tokens_are_not_sent(self):
        env = self._environment(
            ZizmorLinter,
            {
                "GITHUB_TOKEN": "ghs_secret",
                "GH_TOKEN": "ghp_x",
                "ZIZMOR_GITHUB_TOKEN": "ghp_y",
            },
        )
        self.assertNotIn("GITHUB_TOKEN", env)
        self.assertNotIn("GH_TOKEN", env)
        self.assertNotIn("ZIZMOR_GITHUB_TOKEN", env)

    def test_tflint_hidden_token_is_not_sent(self):
        env = self._environment(TfLintLinter, {"GITHUB_TOKEN": "ghs_secret"})
        self.assertNotIn("GITHUB_TOKEN", env)

    def test_allowed_token_is_kept(self):
        env = self._environment(
            TfLintLinter, {"GITHUB_TOKEN": "ghs_secret"}, ["GITHUB_TOKEN"]
        )
        self.assertEqual(env["GITHUB_TOKEN"], "ghs_secret")

    def test_other_hidden_variables_stay_hidden(self):
        env = self._environment(
            ZizmorLinter, {"GITLAB_ACCESS_TOKEN_MEGALINTER": "secret"}
        )
        self.assertEqual(env["GITLAB_ACCESS_TOKEN_MEGALINTER"], config.HIDDEN_VALUE)


if __name__ == "__main__":
    unittest.main()
