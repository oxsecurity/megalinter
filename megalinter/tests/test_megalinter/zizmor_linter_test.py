#!/usr/bin/env python3
"""
Unit tests for ZizmorLinter: a GitHub token hidden by MegaLinter must not reach
zizmor, which would send "HIDDEN_BY_MEGALINTER" to GitHub and fail with a 401
"""

import unittest
import uuid

from megalinter import config
from megalinter.linters.ZizmorLinter import ZizmorLinter


class ZizmorLinterTest(unittest.TestCase):
    def setUp(self):
        self.request_id = str(uuid.uuid1())

    def tearDown(self):
        config.delete(self.request_id)

    def _environment(self, runtime_config, unsecured=None):
        config.set_config(self.request_id, runtime_config)
        zizmor = ZizmorLinter.__new__(ZizmorLinter)
        zizmor.request_id = self.request_id
        zizmor.native_toolchain = None
        zizmor.unsecured_env_variables = unsecured or []
        return zizmor.native_environment(
            config.build_env(self.request_id, True, zizmor.unsecured_env_variables)
        )

    def test_hidden_token_is_not_sent(self):
        env = self._environment({"GITHUB_TOKEN": "ghs_secret", "GH_TOKEN": "ghp_x"})
        self.assertNotIn("GITHUB_TOKEN", env)
        self.assertNotIn("GH_TOKEN", env)

    def test_allowed_token_is_kept(self):
        env = self._environment({"GITHUB_TOKEN": "ghs_secret"}, ["GITHUB_TOKEN"])
        self.assertEqual(env["GITHUB_TOKEN"], "ghs_secret")

    def test_other_hidden_variables_stay_hidden(self):
        env = self._environment({"GITLAB_ACCESS_TOKEN_MEGALINTER": "secret"})
        self.assertEqual(env["GITLAB_ACCESS_TOKEN_MEGALINTER"], config.HIDDEN_VALUE)


if __name__ == "__main__":
    unittest.main()
