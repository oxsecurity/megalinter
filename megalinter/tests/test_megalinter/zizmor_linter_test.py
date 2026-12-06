#!/usr/bin/env python3
"""
Unit tests for ZizmorLinter: a GitHub token hidden by MegaLinter must not reach
zizmor, which would send "HIDDEN_BY_MEGALINTER" to GitHub and fail with a 401
"""

import tempfile
import unittest
import uuid

from megalinter import config, linter_factory, utils


def _build_zizmor_linter(request_id, workspace, extra_config=None):
    runtime_config = {"default_workspace": workspace}
    if extra_config is not None:
        runtime_config.update(extra_config)
    config.set_config(request_id, runtime_config)
    base_params = {
        "default_linter_activation": True,
        "enable_descriptors": [],
        "enable_linters": [],
        "disable_descriptors": [],
        "disable_linters": [],
        "disable_errors_linters": [],
        "github_workspace": workspace,
        "workspace": workspace,
        "linter_rules_path": workspace,
        "default_rules_location": utils.get_default_rules_location(),
        "post_linter_status": False,
        "request_id": request_id,
    }
    return linter_factory.build_linter("ACTION", "zizmor", base_params)


class ZizmorLinterTest(unittest.TestCase):
    def setUp(self):
        self.request_id = str(uuid.uuid1())

    def tearDown(self):
        config.delete(self.request_id)

    def _environment(self, extra_config=None):
        with tempfile.TemporaryDirectory() as workspace:
            zizmor = _build_zizmor_linter(self.request_id, workspace, extra_config)
            return zizmor.native_environment(
                config.build_env(self.request_id, True, zizmor.unsecured_env_variables)
            )

    def test_hidden_token_is_not_sent(self):
        env = self._environment({"GITHUB_TOKEN": "ghs_secret", "GH_TOKEN": "ghp_x"})
        self.assertNotIn("GITHUB_TOKEN", env)
        self.assertNotIn("GH_TOKEN", env)

    def test_allowed_token_is_kept(self):
        env = self._environment(
            {
                "GITHUB_TOKEN": "ghs_secret",
                "ACTION_ZIZMOR_UNSECURED_ENV_VARIABLES": "GITHUB_TOKEN",
            }
        )
        self.assertEqual(env["GITHUB_TOKEN"], "ghs_secret")

    def test_other_hidden_variables_stay_hidden(self):
        env = self._environment({"GITLAB_ACCESS_TOKEN_MEGALINTER": "glpat_x"})
        self.assertEqual(env["GITLAB_ACCESS_TOKEN_MEGALINTER"], config.HIDDEN_VALUE)


if __name__ == "__main__":
    unittest.main()
