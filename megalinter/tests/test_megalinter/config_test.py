#!/usr/bin/env python3
"""
Unit tests for Megalinter class

"""

import contextlib
import glob
import io
import os
import re
import tempfile
import unittest
import uuid
from unittest.mock import patch

from git import Repo
from megalinter import config, remote_fetch, utilstest
from megalinter.constants import ML_REPO
from megalinter.MegaLinter import Megalinter
from megalinter.utils import REPO_HOME_DEFAULT


class config_test(unittest.TestCase):
    repository = None
    branch = None
    test_folder = None

    def __init__(self, *args, **kwargs):
        super(config_test, self).__init__(*args, **kwargs)

        self.repository = self.get_repository()
        self.branch = self.get_branch()

        self.test_folder = (
            f"https://raw.githubusercontent.com/{self.repository}/"
            f"{self.branch}/.automation/test/mega-linter-config-test/"
        )

    def setUp(self):
        for key in [
            "MEGALINTER_CONFIG",
            "EXTENDS",
            "FILTER_REGEX_INCLUDE",
            "FILTER_REGEX_EXCLUDE",
            "SHOW_ELAPSED_TIME",
            "PRE_COMMANDS",
        ]:
            if key in os.environ:
                del os.environ[key]

    def tearDown(self):
        config.delete()

    def test_remote_config_success(self):
        changed_files = self.replace_branch_in_input_files()
        remote_config = self.test_folder + "remote/custom.mega-linter.yml"
        request_id = str(uuid.uuid1())
        config.init_config(request_id, None, {"MEGALINTER_CONFIG": remote_config})
        self.assertEqual("(custom)", config.get(request_id, "FILTER_REGEX_INCLUDE"))
        self.restore_branch_in_input_files(changed_files)

    def test_remote_config_error(self):
        changed_files = self.replace_branch_in_input_files()
        remote_config = self.test_folder + "custom.mega-linter-not-existing.yml"
        request_id = str(uuid.uuid1())
        try:
            config.init_config(request_id, None, {"MEGALINTER_CONFIG": remote_config})
        except Exception as e:
            self.assertRegex(
                str(e),
                (
                    "Unable to retrieve config file "
                    r"https://.*/\.automation/test/mega-linter-config-test/"
                    r"custom\.mega-linter-not-existing\.yml"
                ),
            )
        finally:
            self.restore_branch_in_input_files(changed_files)

    def test_local_config_dot_config_folder_success(self):
        # A .mega-linter.yml-style config file placed under the project-level
        # .config subfolder (https://dot-config.github.io) must be picked up
        # when no config file is present at the workspace root.
        with tempfile.TemporaryDirectory() as tmp_workspace:
            dot_config_dir = tmp_workspace + os.path.sep + ".config"
            os.makedirs(dot_config_dir, exist_ok=True)
            with open(
                dot_config_dir + os.path.sep + "megalinter.yaml",
                "w",
                encoding="utf-8",
            ) as f:
                f.write('FILTER_REGEX_INCLUDE: "(dot-config)"\n')
            request_id = str(uuid.uuid1())
            config.init_config(request_id, tmp_workspace, {})
            self.assertEqual(
                "(dot-config)", config.get(request_id, "FILTER_REGEX_INCLUDE")
            )
            config.delete(request_id)

    def test_local_config_dot_config_folder_dotted_filename_success(self):
        # Some dot-config adopters keep the leading dot on the filename
        # (e.g. .config/.megalinter.yaml): that variant must be supported too.
        with tempfile.TemporaryDirectory() as tmp_workspace:
            dot_config_dir = tmp_workspace + os.path.sep + ".config"
            os.makedirs(dot_config_dir, exist_ok=True)
            with open(
                dot_config_dir + os.path.sep + ".megalinter.yaml",
                "w",
                encoding="utf-8",
            ) as f:
                f.write('FILTER_REGEX_INCLUDE: "(dotted-dot-config)"\n')
            request_id = str(uuid.uuid1())
            config.init_config(request_id, tmp_workspace, {})
            self.assertEqual(
                "(dotted-dot-config)", config.get(request_id, "FILTER_REGEX_INCLUDE")
            )
            config.delete(request_id)

    def test_local_config_extends_success(self):
        changed_files = self.replace_branch_in_input_files()
        local_config = "local.mega-linter.yml"
        request_id = str(uuid.uuid1())
        config.init_config(
            request_id,
            REPO_HOME_DEFAULT
            + os.path.sep
            + ".automation"
            + os.path.sep
            + "test"
            + os.path.sep
            + "mega-linter-config-test"
            + os.path.sep
            + "local_extends",
            {"MEGALINTER_CONFIG": local_config},
        )
        self.assertEqual("(local)", config.get(request_id, "FILTER_REGEX_INCLUDE"))
        self.assertEqual("false", config.get(request_id, "SHOW_ELAPSED_TIME"))
        self.restore_branch_in_input_files(changed_files)

    def test_local_config_extends_list_merge_replace_success(self):
        changed_files = self.replace_branch_in_input_files()
        local_config = "local.mega-linter.yml"
        request_id = str(uuid.uuid1())
        config.init_config(
            request_id,
            REPO_HOME_DEFAULT
            + os.path.sep
            + ".automation"
            + os.path.sep
            + "test"
            + os.path.sep
            + "mega-linter-config-test"
            + os.path.sep
            + "local_extends_list_merge_replace",
            {"MEGALINTER_CONFIG": local_config},
        )
        self.assertEqual(
            ["LINTER_2"],
            config.get(request_id, "ENABLE_LINTERS"),
        )
        self.assertEqual("(local)", config.get(request_id, "FILTER_REGEX_INCLUDE"))
        self.restore_branch_in_input_files(changed_files)

    def test_local_config_extends_list_merge_append_success(self):
        changed_files = self.replace_branch_in_input_files()
        local_config = "local.mega-linter.yml"
        request_id = str(uuid.uuid1())
        config.init_config(
            request_id,
            REPO_HOME_DEFAULT
            + os.path.sep
            + ".automation"
            + os.path.sep
            + "test"
            + os.path.sep
            + "mega-linter-config-test"
            + os.path.sep
            + "local_extends_list_merge_append",
            {"MEGALINTER_CONFIG": local_config},
        )
        self.assertEqual(
            ["LINTER_1", "LINTER_3", "LINTER_2"],
            config.get(request_id, "ENABLE_LINTERS"),
        )
        self.assertEqual("(local)", config.get(request_id, "FILTER_REGEX_INCLUDE"))
        self.restore_branch_in_input_files(changed_files)

    def test_local_config_extends_filter_regex_append_success(self):
        local_config = "local.mega-linter.yml"
        request_id = str(uuid.uuid1())
        config.init_config(
            request_id,
            REPO_HOME_DEFAULT
            + os.path.sep
            + ".automation"
            + os.path.sep
            + "test"
            + os.path.sep
            + "mega-linter-config-test"
            + os.path.sep
            + "local_extends_filter_regex_append",
            {"MEGALINTER_CONFIG": local_config},
        )
        self.assertEqual(
            ["(src)", "(lib)"],
            config.get(request_id, "FILTER_REGEX_INCLUDE"),
        )
        self.assertEqual(
            ["(base_excluded)", "(local_excluded)"],
            config.get(request_id, "FILTER_REGEX_EXCLUDE"),
        )

    def test_local_config_extends_recurse_success(self):
        changed_files = self.replace_branch_in_input_files()
        local_config = "recurse.mega-linter.yml"
        request_id = str(uuid.uuid1())
        config.init_config(
            request_id,
            REPO_HOME_DEFAULT
            + os.path.sep
            + ".automation"
            + os.path.sep
            + "test"
            + os.path.sep
            + "mega-linter-config-test"
            + os.path.sep
            + "local_extends_recurse",
            {"MEGALINTER_CONFIG": local_config},
        )
        self.assertEqual("(local)", config.get(request_id, "FILTER_REGEX_INCLUDE"))
        self.assertEqual("false", config.get(request_id, "SHOW_ELAPSED_TIME"))
        self.assertEqual("dev", config.get(request_id, "DEFAULT_BRANCH"))
        self.assertEqual("DEBUG", config.get(request_id, "LOG_LEVEL"))
        self.restore_branch_in_input_files(changed_files)

    def test_local_config_extends_error(self):
        changed_files = self.replace_branch_in_input_files()
        local_config = "local-error.mega-linter.yml"
        request_id = str(uuid.uuid1())
        try:
            config.init_config(
                request_id,
                REPO_HOME_DEFAULT
                + os.path.sep
                + ".automation"
                + os.path.sep
                + "test"
                + os.path.sep
                + "mega-linter-config-test",
                {"MEGALINTER_CONFIG": local_config},
            )
        except Exception as e:
            self.assertIn("No such file or directory", str(e))
        finally:
            self.restore_branch_in_input_files(changed_files)

    def test_is_github_raw_url(self):
        for url in [
            "https://raw.githubusercontent.com/o/r/main/x.yml",
            "https://RAW.githubusercontent.com/o/r/main/x.yml",
            "https://raw.githubusercontent.com:443/o/r/main/x.yml",
        ]:
            self.assertTrue(config.is_github_raw_url(url), url)
        for url in [
            "https://raw.githubusercontent.com.evil.example/x.yml",
            "https://raw.githubusercontent.com@evil.example/x.yml",
            "https://user@raw.githubusercontent.com/x.yml",
            "http://raw.githubusercontent.com/o/r/main/x.yml",
            "https://evil.example/raw.githubusercontent.com/x.yml",
        ]:
            self.assertFalse(config.is_github_raw_url(url), url)

    def test_extends_github_token_sent_only_to_github_raw(self):
        response = type("Response", (), {"status_code": 200, "content": b"A: b"})()
        urls = {
            "https://raw.githubusercontent.com/o/r/main/x.yml": True,
            "https://raw.githubusercontent.com.evil.example/x.yml": False,
            "https://raw.githubusercontent.com@evil.example/x.yml": False,
            "https://evil.example/x.yml": False,
        }
        for url, token_expected in urls.items():
            with (
                patch.dict(os.environ, {"GITHUB_TOKEN": "fake-token"}),
                patch(
                    "megalinter.config.http_get_with_retry", return_value=response
                ) as http_get,
            ):
                config.combine_config(None, {"EXTENDS": url}, {}, "")
                headers = http_get.call_args.kwargs["headers"]
                if token_expected:
                    self.assertEqual("token fake-token", headers["Authorization"], url)
                else:
                    self.assertNotIn("Authorization", headers, url)
        with (
            patch.dict(os.environ),
            patch(
                "megalinter.config.http_get_with_retry", return_value=response
            ) as http_get,
        ):
            os.environ.pop("GITHUB_TOKEN", None)
            config.combine_config(
                None,
                {"EXTENDS": "https://raw.githubusercontent.com/o/r/main/x.yml"},
                {},
                "",
            )
            self.assertNotIn("Authorization", http_get.call_args.kwargs["headers"])

    def test_extends_relative_in_remote_config_is_resolved_against_its_url(self):
        remote_files = {
            "https://example.test/org/main/shared.yml": "EXTENDS: conf/base.yml\nA: shared\nB: shared",
            "https://example.test/org/main/conf/base.yml": "EXTENDS: [../root.yml]\nB: base\nC: base",
            "https://example.test/org/main/root.yml": "C: root\nD: root",
        }
        with tempfile.TemporaryDirectory() as workspace:
            # Same names in the workspace: they must not be read
            self.write_files(
                workspace, {"conf/base.yml": "C: local", "root.yml": "D: local"}
            )
            combined, http_get = self.combine_with_remote_files(
                workspace,
                {"EXTENDS": "https://example.test/org/main/shared.yml"},
                remote_files,
            )
        self.assertEqual(list(remote_files), self.fetched_urls(http_get))
        for call in http_get.call_args_list:
            self.assertTrue(call.kwargs["public_only"])
        values = {key: combined[key] for key in "ABCD"}
        self.assertEqual(
            {"A": "shared", "B": "shared", "C": "base", "D": "root"}, values
        )

    def test_extends_relative_in_local_config_reads_the_workspace(self):
        with tempfile.TemporaryDirectory() as workspace:
            self.write_files(
                workspace,
                {"conf/base.yml": "EXTENDS: conf/root.yml", "conf/root.yml": "A: root"},
            )
            combined, http_get = self.combine_with_remote_files(
                workspace, {"EXTENDS": "conf/base.yml"}, {}
            )
        http_get.assert_not_called()
        self.assertEqual("root", combined["A"])

    def test_extends_list_mixing_local_and_remote_items(self):
        remote_files = {
            "https://one.example.test/a/one.yml": "EXTENDS: base.yml",
            "https://one.example.test/a/base.yml": "A: one",
            "https://two.example.test/b/two.yml": "EXTENDS: [base.yml, https://three.example.test/c/three.yml]",
            "https://two.example.test/b/base.yml": "B: two",
            "https://three.example.test/c/three.yml": "C: three",
        }
        with tempfile.TemporaryDirectory() as workspace:
            self.write_files(
                workspace,
                {"local.yml": "EXTENDS: base.yml", "base.yml": "D: local"},
            )
            combined, http_get = self.combine_with_remote_files(
                workspace,
                {
                    "EXTENDS": [
                        "https://one.example.test/a/one.yml",
                        "local.yml",
                        "https://two.example.test/b/two.yml",
                        "base.yml",
                    ]
                },
                remote_files,
            )
        self.assertEqual(list(remote_files), self.fetched_urls(http_get))
        values = {key: combined[key] for key in "ABCD"}
        self.assertEqual({"A": "one", "B": "two", "C": "three", "D": "local"}, values)

    def test_remote_megalinter_config_with_relative_extends(self):
        remote_files = {
            "https://example.test/org/main/.mega-linter.yml": "EXTENDS: base.yml\nA: main",
            "https://example.test/org/main/base.yml": "A: base\nB: base",
        }
        with tempfile.TemporaryDirectory() as workspace:
            self.write_files(workspace, {"base.yml": "B: local"})
            request_id, http_get = self.init_with_remote_files(
                workspace,
                {"MEGALINTER_CONFIG": "https://example.test/org/main/.mega-linter.yml"},
                remote_files,
            )
        self.assertEqual(list(remote_files), self.fetched_urls(http_get))
        self.assertEqual("main", config.get(request_id, "A"))
        self.assertEqual("base", config.get(request_id, "B"))

    def test_relative_extends_of_the_environment_reads_the_workspace(self):
        config_url = "https://example.test/org/main/.mega-linter.yml"
        with tempfile.TemporaryDirectory() as workspace:
            self.write_files(workspace, {"base.yml": "B: local"})
            request_id, http_get = self.init_with_remote_files(
                workspace,
                {"MEGALINTER_CONFIG": config_url, "EXTENDS": "base.yml"},
                {config_url: "EXTENDS: other.yml\nA: main"},
            )
        self.assertEqual([config_url], self.fetched_urls(http_get))
        self.assertEqual("main", config.get(request_id, "A"))
        self.assertEqual("local", config.get(request_id, "B"))

    def test_resolve_extends_url(self):
        parent_url = "https://example.test/org/main/conf/shared.yml"
        for extends_item, expected in {
            "base.yml": "https://example.test/org/main/conf/base.yml",
            "../base.yml": "https://example.test/org/main/base.yml",
            "/base.yml": "https://example.test/base.yml",
            "../../../../../base.yml": "https://example.test/base.yml",
            "httpd.yml": "https://example.test/org/main/conf/httpd.yml",
            "https://other.example.test/a/../x.yml?ref=1": "https://other.example.test/a/../x.yml?ref=1",
            "http://other.example.test/x.yml": "http://other.example.test/x.yml",
            "//other.example.test/x.yml": "https://other.example.test/x.yml",
        }.items():
            self.assertEqual(
                expected, config.resolve_extends_url(extends_item, parent_url)
            )
        for extends_item in ["base.yml", "/base.yml", "../base.yml"]:
            self.assertIsNone(config.resolve_extends_url(extends_item, None))
        self.assertEqual(parent_url, config.resolve_extends_url(parent_url, None))

    def test_resolve_extends_url_drops_the_secrets_of_the_parent_url(self):
        self.assertEqual(
            "https://example.test:8443/a/base.yml",
            config.resolve_extends_url(
                "base.yml",
                "https://user:secret"
                + "@example.test:8443/a/x.yml?token=secret#secret",
            ),
        )

    def test_remote_config_extending_itself_is_refused(self):
        for extends_item in ["shared.yml", "./shared.yml", ""]:
            with self.assertRaisesRegex(config.ConfigurationError, "extends itself"):
                config.resolve_extends_url(
                    extends_item, "https://example.test/a/shared.yml?ref=main"
                )

    def test_relative_extends_of_a_remote_config_not_found(self):
        with tempfile.TemporaryDirectory() as workspace:
            self.write_files(workspace, {"local-only.yml": "A: local"})
            with self.assertRaisesRegex(
                config.ConfigurationError,
                r"https://example\.test/a/local-only\.yml .*not read from the workspace",
            ):
                self.combine_with_remote_files(
                    workspace,
                    {"EXTENDS": "https://example.test/a/shared.yml"},
                    {"https://example.test/a/shared.yml": "EXTENDS: local-only.yml"},
                )

    def test_relative_extends_github_token_sent_only_to_github_raw(self):
        raw_url = "https://raw.githubusercontent.com/o/r/main/"
        remote_files = {
            raw_url
            + "x.yml": "EXTENDS: [base.yml, //evil.example.test/x.yml, https://evil.example.test/y.yml]",
            raw_url + "base.yml": "A: b",
            "https://evil.example.test/x.yml": "EXTENDS: base.yml",
            "https://evil.example.test/base.yml": "A: b",
            "https://evil.example.test/y.yml": "A: b",
        }
        with patch.dict(os.environ, {"GITHUB_TOKEN": "fake-token"}):
            _, http_get = self.combine_with_remote_files(
                None, {"EXTENDS": raw_url + "x.yml"}, remote_files
            )
        self.assertEqual(list(remote_files), self.fetched_urls(http_get))
        for call in http_get.call_args_list:
            url, headers = call.args[0], call.kwargs["headers"]
            self.assertEqual(url.startswith(raw_url), "Authorization" in headers, url)

    def test_relative_extends_of_a_remote_config_ignored_in_untrusted_native_mode(self):
        config_url = "https://example.test/org/main/.mega-linter.yml"
        with (
            tempfile.TemporaryDirectory() as workspace,
            patch.dict(os.environ, {"MEGALINTER_NATIVE": "true"}),
            self.assertLogs(level="WARNING") as logs,
        ):
            os.environ.pop("NATIVE_TRUST_REPO_COMMANDS", None)
            self.write_files(workspace, {"base.yml": "B: local"})
            request_id, http_get = self.init_with_remote_files(
                workspace,
                {"MEGALINTER_CONFIG": config_url},
                {config_url: "EXTENDS: base.yml\nA: main"},
            )
        self.assertEqual([config_url], self.fetched_urls(http_get))
        self.assertEqual("main", config.get(request_id, "A"))
        self.assertIsNone(config.get(request_id, "B"))
        self.assertIn("https://example.test/org/main/base.yml ignored", logs.output[0])

    def test_remote_config_extends_success(self):
        changed_files = self.replace_branch_in_input_files()
        remote_config = self.test_folder + "remote_extends/base.mega-linter.yml"
        request_id = str(uuid.uuid1())
        config.init_config(request_id, None, {"MEGALINTER_CONFIG": remote_config})
        self.assertEqual("(base)", config.get(request_id, "FILTER_REGEX_INCLUDE"))
        self.assertEqual("(extension2)", config.get(request_id, "FILTER_REGEX_EXCLUDE"))
        self.assertEqual("true", config.get(request_id, "SHOW_ELAPSED_TIME"))
        self.restore_branch_in_input_files(changed_files)

    def test_remote_config_extends_success_2(self):
        changed_files = self.replace_branch_in_input_files()
        remote_config = self.test_folder + "remote_extends_2/base2.mega-linter.yml"
        request_id = str(uuid.uuid1())
        config.init_config(request_id, None, {"MEGALINTER_CONFIG": remote_config})
        self.assertEqual("(base)", config.get(request_id, "FILTER_REGEX_INCLUDE"))
        self.assertEqual("(extension2)", config.get(request_id, "FILTER_REGEX_EXCLUDE"))
        self.assertEqual("true", config.get(request_id, "SHOW_ELAPSED_TIME"))
        self.restore_branch_in_input_files(changed_files)

    def test_remote_config_extends_error(self):
        changed_files = self.replace_branch_in_input_files()
        remote_config = (
            self.test_folder + "remote_extends_error/base-error.mega-linter.yml"
        )
        request_id = str(uuid.uuid1())
        try:
            config.init_config(request_id, None, {"MEGALINTER_CONFIG": remote_config})
        except Exception as e:
            self.assertRegex(
                str(e),
                (
                    "Unable to retrieve EXTENDS config file "
                    r"https://.*/\.automation/test/mega-linter-config-test/"
                    r"extension3\.mega-linter\.yml"
                ),
            )
        finally:
            self.restore_branch_in_input_files(changed_files)

    def test_local_remote_config_extends_recurse_success(self):
        changed_files = self.replace_branch_in_input_files()
        local_config = "local.remote.mega-linter.yml"
        request_id = str(uuid.uuid1())
        config.init_config(
            request_id,
            REPO_HOME_DEFAULT
            + os.path.sep
            + ".automation"
            + os.path.sep
            + "test"
            + os.path.sep
            + "mega-linter-config-test"
            + os.path.sep
            + "local_remote_extends_recurse",
            {"MEGALINTER_CONFIG": local_config},
        )
        self.assertEqual("(base)", config.get(request_id, "FILTER_REGEX_INCLUDE"))
        self.assertEqual("(extension2)", config.get(request_id, "FILTER_REGEX_EXCLUDE"))
        self.assertEqual("true", config.get(request_id, "SHOW_ELAPSED_TIME"))
        self.assertEqual("dev", config.get(request_id, "DEFAULT_BRANCH"))
        self.assertEqual("DEBUG", config.get(request_id, "LOG_LEVEL"))
        self.restore_branch_in_input_files(changed_files)

    def test_list_of_obj_as_env_var(self):
        request_id = str(uuid.uuid1())
        config.init_config(
            request_id,
            None,
            {
                "PRE_COMMANDS": '[{"cwd": "workspace", "command:": "echo \\"hello world\\""}]'
            },
        )
        pre_commands = config.get_list(request_id, "PRE_COMMANDS", [])
        self.assertTrue(len(pre_commands) > 0, "PRE_COMMANDS not loaded from ENV var")

    def test_config_secure_env_vars_default(self):
        request_id = str(uuid.uuid1())
        config.init_config(
            request_id,
            None,
            {
                "VISIBLE_VAR": "VALUE",
                "GITHUB_TOKEN": "GITHUB_TOKEN_VALUE",
                "GITLAB_ACCESS_TOKEN_MEGALINTER": "GITLAB_ACCESS_TOKEN_MEGALINTER_VALUE",
                "NPM_TOKEN": "NPM_TOKEN_VALUE",
                "GITLAB_CUSTOM_CERTIFICATE": "CERT_VALUE",
                "SYSTEM_ACCESSTOKEN": "SYSTEM_ACCESSTOKEN_VALUE",
                "AWS_ACCESS_KEY_ID": "AWS_ACCESS_KEY_ID_VALUE",
                "AWS_SECRET_ACCESS_KEY": "AWS_SECRET_ACCESS_KEY_VALUE",
                "OPENAI_API_KEY": "OPENAI_API_KEY_VALUE",
                "DATABASE_URL": "postgres://user:pass@example.invalid:5432/db",
                "CI_REPOSITORY_URL": "https://gitlab-ci-token:"
                + "JOB_TOKEN_VALUE"
                + "@gitlab.example.invalid/group/project.git",
                "CI_JOB_JWT": "CI_JOB_JWT_VALUE",
                "CI_JOB_JWT_V2": "CI_JOB_JWT_V2_VALUE",
                "WEBHOOK_REPORTER_URL": "https://hooks.example.invalid/WEBHOOK_SECRET_VALUE",
                "CI_PROJECT_URL": "https://gitlab.example.invalid/group/project",
                "LOG_LEVEL": "DEBUG",
            },
        )
        hidden_gitlab_and_webhook_variables = [
            "CI_REPOSITORY_URL",
            "CI_JOB_JWT",
            "CI_JOB_JWT_V2",
            "WEBHOOK_REPORTER_URL",
        ]
        cli_env = config.build_env(request_id)
        for name in hidden_gitlab_and_webhook_variables:
            self.assertEqual(cli_env[name], "HIDDEN_BY_MEGALINTER", name)
        self.assertEqual(
            cli_env["CI_PROJECT_URL"], "https://gitlab.example.invalid/group/project"
        )
        self.assertTrue(cli_env["VISIBLE_VAR"] == "VALUE", "VISIBLE_VAR is visible")
        self.assertTrue(
            cli_env["GITHUB_TOKEN"] == "HIDDEN_BY_MEGALINTER",
            "GITHUB_TOKEN is not visible",
        )
        self.assertTrue(
            cli_env["GITLAB_ACCESS_TOKEN_MEGALINTER"] == "HIDDEN_BY_MEGALINTER",
            "GITLAB_ACCESS_TOKEN_MEGALINTER is not visible",
        )
        self.assertTrue(
            cli_env["NPM_TOKEN"] == "HIDDEN_BY_MEGALINTER",
            "NPM_TOKEN is not visible",
        )
        self.assertTrue(
            cli_env["GITLAB_CUSTOM_CERTIFICATE"] == "HIDDEN_BY_MEGALINTER",
            "GITLAB_CUSTOM_CERTIFICATE is not visible",
        )
        self.assertTrue(
            cli_env["SYSTEM_ACCESSTOKEN"] == "HIDDEN_BY_MEGALINTER",
            "SYSTEM_ACCESSTOKEN is not visible",
        )
        self.assertTrue(
            cli_env["AWS_ACCESS_KEY_ID"] == "HIDDEN_BY_MEGALINTER",
            "AWS_ACCESS_KEY_ID is not visible",
        )
        self.assertTrue(
            cli_env["AWS_SECRET_ACCESS_KEY"] == "HIDDEN_BY_MEGALINTER",
            "AWS_SECRET_ACCESS_KEY is not visible",
        )
        self.assertTrue(
            cli_env["OPENAI_API_KEY"] == "HIDDEN_BY_MEGALINTER",
            "OPENAI_API_KEY is not visible",
        )
        self.assertTrue(
            cli_env["DATABASE_URL"] == "HIDDEN_BY_MEGALINTER",
            "DATABASE_URL is not visible",
        )
        usage_stdout = io.StringIO()
        with contextlib.redirect_stdout(usage_stdout):
            Megalinter(
                {
                    "cli": True,
                    "request_id": request_id,
                    "workspace": ".",
                    "LOG_LEVEL": "DEBUG",
                }
            )
        output = usage_stdout.getvalue().strip()
        self.assertTrue("VISIBLE_VAR=VALUE" in output, "VISIBLE_VAR is visible")
        self.assertTrue(
            "GITHUB_TOKEN=HIDDEN_BY_MEGALINTER" in output, "GITHUB_TOKEN is not visible"
        )
        self.assertTrue(
            "GITLAB_ACCESS_TOKEN_MEGALINTER=HIDDEN_BY_MEGALINTER" in output,
            "GITLAB_ACCESS_TOKEN_MEGALINTER is not visible",
        )
        self.assertTrue(
            "NPM_TOKEN=HIDDEN_BY_MEGALINTER" in output,
            "NPM_TOKEN is not visible",
        )
        self.assertTrue(
            "GITLAB_CUSTOM_CERTIFICATE=HIDDEN_BY_MEGALINTER" in output,
            "GITLAB_CUSTOM_CERTIFICATE is not visible",
        )
        self.assertTrue(
            "SYSTEM_ACCESSTOKEN=HIDDEN_BY_MEGALINTER" in output,
            "SYSTEM_ACCESSTOKEN is not visible",
        )
        self.assertTrue(
            "AWS_ACCESS_KEY_ID=HIDDEN_BY_MEGALINTER" in output,
            "AWS_ACCESS_KEY_ID is not visible",
        )
        self.assertTrue(
            "AWS_SECRET_ACCESS_KEY=HIDDEN_BY_MEGALINTER" in output,
            "AWS_SECRET_ACCESS_KEY is not visible",
        )
        self.assertTrue(
            "OPENAI_API_KEY=HIDDEN_BY_MEGALINTER" in output,
            "OPENAI_API_KEY is not visible",
        )
        self.assertTrue(
            "DATABASE_URL=HIDDEN_BY_MEGALINTER" in output,
            "DATABASE_URL is not visible",
        )
        for name in hidden_gitlab_and_webhook_variables:
            self.assertIn(f"{name}=HIDDEN_BY_MEGALINTER", output)
        for secret_value in [
            "JOB_TOKEN_VALUE",
            "CI_JOB_JWT_VALUE",
            "CI_JOB_JWT_V2_VALUE",
            "WEBHOOK_SECRET_VALUE",
        ]:
            self.assertNotIn(secret_value, output)
        self.assertIn(
            "CI_PROJECT_URL=https://gitlab.example.invalid/group/project", output
        )

    def test_config_secure_env_vars_custom(self):
        request_id = str(uuid.uuid1())
        config.init_config(
            request_id,
            None,
            {
                "VISIBLE_VAR": "VALUE",
                "GITHUB_TOKEN": "GITHUB_TOKEN_VALUE",
                "GITLAB_ACCESS_TOKEN_MEGALINTER": "GITLAB_ACCESS_TOKEN_MEGALINTER_VALUE",
                "SECRET_VAR": "SECRET_VALUE",
                "OX_API_KEY": "1234",
                "SECURED_ENV_VARIABLES": "SECRET_VAR,OX_API_KEY,(VAR_.*_REGEX),UNSECURED_VAR",
                "workspace": ".",
                "LOG_LEVEL": "DEBUG",
                "VAR_WITH_REGEX": "aXw32",
                "UNSECURED_VAR": "visible",
            },
        )
        cli_env = config.build_env(request_id, True, ["UNSECURED_VAR"])
        self.assertTrue(cli_env["VISIBLE_VAR"] == "VALUE", "VISIBLE_VAR is visible")
        self.assertTrue(
            cli_env["GITHUB_TOKEN"] == "HIDDEN_BY_MEGALINTER",
            "GITHUB_TOKEN is not visible",
        )
        self.assertTrue(
            cli_env["SECRET_VAR"] == "HIDDEN_BY_MEGALINTER", "SECRET_VAR is not visible"
        )
        self.assertTrue(
            cli_env["OX_API_KEY"] == "HIDDEN_BY_MEGALINTER", "OX_API_KEY is not visible"
        )
        self.assertTrue(
            cli_env["VAR_WITH_REGEX"] == "HIDDEN_BY_MEGALINTER",
            "VAR_WITH_REGEX is not visible",
        )
        self.assertTrue(
            cli_env["GITLAB_ACCESS_TOKEN_MEGALINTER"] == "HIDDEN_BY_MEGALINTER",
            "GITLAB_ACCESS_TOKEN_MEGALINTER is not visible",
        )
        self.assertTrue(
            cli_env["UNSECURED_VAR"] == "visible", "UNSECURED_VAR is visible"
        )
        usage_stdout = io.StringIO()
        with contextlib.redirect_stdout(usage_stdout):
            Megalinter(
                {
                    "cli": True,
                    "request_id": request_id,
                    "workspace": ".",
                    "LOG_LEVEL": "DEBUG",
                }
            )
        output = usage_stdout.getvalue().strip()
        self.assertTrue("VISIBLE_VAR=VALUE" in output, "VISIBLE_VAR is visible")
        self.assertTrue(
            "GITHUB_TOKEN=HIDDEN_BY_MEGALINTER" in output, "GITHUB_TOKEN is not visible"
        )
        self.assertTrue(
            "SECRET_VAR=HIDDEN_BY_MEGALINTER" in output,
            "SECRET_VAR is not visible",
        )
        self.assertTrue(
            "OX_API_KEY=HIDDEN_BY_MEGALINTER" in output,
            "OX_API_KEY is not visible",
        )

    def test_config_secure_env_vars_personal_access_tokens(self):
        request_id = str(uuid.uuid1())
        config.init_config(
            request_id,
            None,
            {
                "PAT": "PAT_VALUE",
                "PAT_GITHUB_COM": "PAT_GITHUB_COM_VALUE",
                "AZURE_PAT": "AZURE_PAT_VALUE",
                "MY_PAT_FOR_CI": "MY_PAT_FOR_CI_VALUE",
                "PATH_TO_SOMETHING": "PATH_TO_SOMETHING_VALUE",
                "COMPATIBILITY_MODE": "COMPATIBILITY_MODE_VALUE",
                "LOG_LEVEL": "DEBUG",
            },
        )
        cli_env = config.build_env(request_id)
        for hidden_var in ["PAT", "PAT_GITHUB_COM", "AZURE_PAT", "MY_PAT_FOR_CI"]:
            self.assertTrue(
                cli_env[hidden_var] == "HIDDEN_BY_MEGALINTER",
                f"{hidden_var} is not visible",
            )
        for visible_var in ["PATH", "PATH_TO_SOMETHING", "COMPATIBILITY_MODE"]:
            self.assertTrue(
                cli_env[visible_var] != "HIDDEN_BY_MEGALINTER",
                f"{visible_var} is visible",
            )

    def test_config_secure_env_vars_override_default(self):
        request_id = str(uuid.uuid1())
        config.init_config(
            request_id,
            None,
            {
                "VISIBLE_VAR": "VALUE",
                "GITHUB_TOKEN": "GITHUB_TOKEN_VALUE",
                "SECRET_VAR": "SECRET_VALUE",
                "OX_API_KEY": "1234",
                "SECURED_ENV_VARIABLES_DEFAULT": "SECRET_VAR,(VAR_.*_REGEX)",
                "SECURED_ENV_VARIABLES": "OX_API_KEY",
                "workspace": ".",
                "LOG_LEVEL": "DEBUG",
                "VAR_WITH_REGEX": "aXw32",
            },
        )
        cli_env = config.build_env(request_id)
        self.assertTrue(cli_env["VISIBLE_VAR"] == "VALUE", "VISIBLE_VAR is visible")
        self.assertTrue(
            cli_env["GITHUB_TOKEN"] == "GITHUB_TOKEN_VALUE", "GITHUB_TOKEN is visible"
        )
        self.assertTrue(
            cli_env["SECRET_VAR"] == "HIDDEN_BY_MEGALINTER", "SECRET_VAR is not visible"
        )
        self.assertTrue(
            cli_env["VAR_WITH_REGEX"] == "HIDDEN_BY_MEGALINTER",
            "VAR_WITH_REGEX is not visible",
        )
        self.assertTrue(
            cli_env["OX_API_KEY"] == "HIDDEN_BY_MEGALINTER", "OX_API_KEY is not visible"
        )
        usage_stdout = io.StringIO()
        with contextlib.redirect_stdout(usage_stdout):
            Megalinter(
                {
                    "cli": True,
                    "request_id": request_id,
                    "workspace": ".",
                    "LOG_LEVEL": "DEBUG",
                }
            )
        output = usage_stdout.getvalue().strip()
        self.assertTrue("VISIBLE_VAR=VALUE" in output, "VISIBLE_VAR is visible")
        self.assertTrue(
            "GITHUB_TOKEN=GITHUB_TOKEN_VALUE" in output, "GITHUB_TOKEN is visible"
        )
        self.assertTrue(
            "SECRET_VAR=HIDDEN_BY_MEGALINTER" in output,
            "SECRET_VAR is not visible",
        )
        self.assertTrue(
            "OX_API_KEY=HIDDEN_BY_MEGALINTER" in output,
            "OX_API_KEY is not visible",
        )

    def test_get_first_var_set(self):
        request_id = str(uuid.uuid1())
        config.init_config(
            request_id,
            None,
            {"NOTIF_API_REPORTER_URL": "test", "TEST_VAR": "test2"},
        )
        res = config.get_first_var_set(
            request_id, ["API_REPORTER_URL", "NOTIF_API_REPORTER_URL"], None
        )
        self.assertTrue(
            res == "test",
            "get_first_var_set is failing",
        )
        res2 = config.get_first_var_set(
            request_id, ["NOPE", "NOT_HERE"], "default_value"
        )
        self.assertTrue(
            res2 == "default_value",
            "get_first_var_set is failing with default value",
        )
        res3 = config.get_first_var_set(request_id, ["TEST_VAR", "TEST_VAR_2"], None)
        self.assertTrue(
            res3 == "test2",
            "get_first_var_set is failing",
        )

    def write_files(self, folder, files):
        for name, content in files.items():
            path = os.path.join(folder, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(content)

    def mock_remote_files(self, remote_files):
        def http_get(url, headers=None, public_only=False):
            found = url in remote_files
            return remote_fetch.FetchResponse(
                200 if found else 404, remote_files.get(url, "").encode()
            )

        return patch("megalinter.config.http_get_with_retry", side_effect=http_get)

    def fetched_urls(self, http_get):
        return [call.args[0] for call in http_get.call_args_list]

    def combine_with_remote_files(self, workspace, local_config, remote_files):
        combined = {}
        with self.mock_remote_files(remote_files) as http_get:
            config.combine_config(workspace, local_config, combined, "")
        return combined, http_get

    def init_with_remote_files(self, workspace, params, remote_files):
        request_id = str(uuid.uuid1())
        with (
            tempfile.TemporaryDirectory() as temp_dir,
            patch("tempfile.gettempdir", return_value=temp_dir),
            self.mock_remote_files(remote_files) as http_get,
        ):
            config.init_config(request_id, workspace, params)
        return request_id, http_get

    def replace_branch_in_input_files(self):
        root = (
            ".automation"
            + os.path.sep
            + "test"
            + os.path.sep
            + "mega-linter-config-test"
        )

        search_glob_pattern = root.replace("\\", "/") + "/**/*"

        regex = r"(/oxsecurity/megalinter/main)(/\.automation)"

        list = []

        for file in glob.iglob(search_glob_pattern, recursive=True):
            file_name = os.path.basename(file)

            if ".yml" not in file_name:
                continue

            match = False

            with open(file, "r", encoding="utf-8") as f:
                file_content = f.read()

                if re.search(regex, file_content):
                    file_content = re.sub(
                        regex, rf"/{self.repository}/{self.branch}\2", file_content
                    )

                    match = True

            if match:
                with open(file, "w") as f:
                    f.write(file_content)

                list.append(file)

        return list

    def restore_branch_in_input_files(self, files):
        repo = Repo(os.path.realpath(utilstest.REPO_HOME))

        for file in files:
            repo.index.checkout(
                [os.path.join(os.path.realpath(utilstest.REPO_HOME), file)], force=True
            )

    def get_repository(self):
        return os.environ.get("GITHUB_REPOSITORY", ML_REPO)

    def get_branch(self):
        return os.environ.get("GITHUB_BRANCH", "main")

    def test_get_list_strips_spaces_around_comma_separated_elements(self):
        scenarios = [
            ("BASH_SHELLCHECK,BASH_SHFMT", ["BASH_SHELLCHECK", "BASH_SHFMT"]),
            ("BASH_SHELLCHECK, BASH_SHFMT", ["BASH_SHELLCHECK", "BASH_SHFMT"]),
            (" BASH_SHELLCHECK , BASH_SHFMT ", ["BASH_SHELLCHECK", "BASH_SHFMT"]),
            ("BASH_SHELLCHECK,\n BASH_SHFMT", ["BASH_SHELLCHECK", "BASH_SHFMT"]),
            ("BASH_SHELLCHECK,,BASH_SHFMT,", ["BASH_SHELLCHECK", "BASH_SHFMT"]),
            ("BASH_SHELLCHECK", ["BASH_SHELLCHECK"]),
            ("  ", []),
            ("", []),
            ('["A", " B"]', ["A", " B"]),
            (["A", "B"], ["A", "B"]),
        ]
        for value, expected in scenarios:
            with self.subTest(value=value):
                with patch.object(config, "get", return_value=value):
                    self.assertEqual(config.get_list("dummy_request_id", "X"), expected)

    def test_unknown_linters_references_are_reported(self):
        megalinter = Megalinter.__new__(Megalinter)
        megalinter.tips = []
        megalinter.enable_linters = ["BASH_SHELLCHECK", "BASH_UNKNOWN"]
        megalinter.disable_linters = [
            "PYTHON_RUFF",
            " BASH_SHFMT",
            "REPOSITORY_GITLEAKS",
        ]
        known = {"BASH_SHELLCHECK", "BASH_SHFMT", "PYTHON_RUFF"}
        with self.assertLogs(level="WARNING") as logs:
            megalinter.check_unknown_linters_references(known)
        self.assertEqual(len(megalinter.tips), 1)
        message = megalinter.tips[0]["message"]
        self.assertIn("BASH_UNKNOWN", message)
        self.assertIn(" BASH_SHFMT", message)
        # Known and removed linters are not reported as unknown
        self.assertNotIn("BASH_SHELLCHECK,", message)
        self.assertNotIn("REPOSITORY_GITLEAKS", message)
        self.assertIn("BASH_UNKNOWN", logs.output[0])

    def test_known_linters_references_are_not_reported(self):
        megalinter = Megalinter.__new__(Megalinter)
        megalinter.tips = []
        megalinter.enable_linters = ["BASH_SHELLCHECK"]
        megalinter.disable_linters = ["PYTHON_RUFF"]
        megalinter.check_unknown_linters_references({"BASH_SHELLCHECK", "PYTHON_RUFF"})
        self.assertEqual(megalinter.tips, [])

    def test_get_list_args(self):
        # This is a test to check the functionality of the get_list_args method.
        # It mocks the behavior of the get method within this method and asserts the expected output.
        scenarios = [
            ("01", "none_value", None, None),
            ("02", "single_boolean_true", True, ["True"]),
            ("03", "single_boolean_false", False, ["False"]),
            ("04", "integer_value", 42, ["42"]),
            ("05", "float_value", 3.14, ["3.14"]),
            ("06", "empty_list", [], []),
            ("07", "empty_string", "", []),
            ("08", "single_space", " ", []),
            ("09", "double_space", "  ", []),
            ("10", "empty_quoted_string", '""', ['""']),
            ("11", "non_empty_list", ["item1", "item2"], ["item1", "item2"]),
            (
                "12",
                "single_quoted_string",
                "'single_quoted_string'",
                ["'single_quoted_string'"],
            ),
            ("13", "space_separated_items", "item1 item2", ["item1", "item2"]),
            (
                "14",
                "multiple_single_quoted_strings",
                "'string1' 'string2' 'string3'",
                ["string1", "string2", "string3"],
            ),
            (
                "15",
                "mixed_single_and_double_quotes",
                "\"double quoted\" 'single quoted'",
                ["double quoted", "single quoted"],
            ),
            (
                "16",
                "three_space_separated_items",
                "item1 item2 item3",
                ["item1", "item2", "item3"],
            ),
            (
                "17",
                "four_space_separated_items",
                "item1 item2 item3 item4",
                ["item1", "item2", "item3", "item4"],
            ),
            (
                "18",
                "five_space_separated_items",
                "item1 item2 item3 item4 item5",
                ["item1", "item2", "item3", "item4", "item5"],
            ),
            (
                "19",
                "single_quoted_with_spaces",
                "' single quoted with spaces '",
                [" single quoted with spaces "],
            ),
            (
                "20",
                " quoted_with_leading_space",
                '" leading space"',
                [" leading space"],
            ),
            (
                "21",
                "quoted_with_trailing_space",
                '"trailing space "',
                ["trailing space "],
            ),
            (
                "22",
                "quoted_with_leading_and_trailing_spaces",
                '" leading and trailing spaces "',
                [" leading and trailing spaces "],
            ),
            (
                "23",
                "multiple_quoted_strings_with_spaces",
                '" string1 " "string2 " " string3 "',
                [" string1 ", "string2 ", " string3 "],
            ),
            (
                "24",
                "paths_with_nested_folders",
                "./nested/folder/file.txt",
                ["./nested/folder/file.txt"],
            ),
            (
                "25",
                "paths_with_parent_directory",
                "../parent/file.txt",
                ["../parent/file.txt"],
            ),
            (
                "26",
                "paths_with_tilde_home",
                "~/home/user/file.txt",
                ["~/home/user/file.txt"],
            ),
            (
                "27",
                "paths_with_url_files",
                "http://example.com/file.txt",
                ["http://example.com/file.txt"],
            ),
            ("28", "multiple_spaces_between_paths", "path1  path2", ["path1", "path2"]),
            (
                "29",
                "relative_paths",
                "./relative/path ./another/relative/path",
                ["./relative/path", "./another/relative/path"],
            ),
            (
                "30",
                "paths_with_file_extensions",
                "./file.txt ./folder/file.py",
                ["./file.txt", "./folder/file.py"],
            ),
            (
                "31",
                "paths_with_hidden_files",
                "./folder/.file.sln ./folder/.hidden",
                ["./folder/.file.sln", "./folder/.hidden"],
            ),
            (
                "32",
                "absolute_unix_paths",
                "/root/path /another/root/path",
                ["/root/path", "/another/root/path"],
            ),
            (
                "33",
                "quoted_paths_with_spaces",
                '"quoted path/with spaces" "another/quoted path"',
                ["quoted path/with spaces", "another/quoted path"],
            ),
            (
                "34",
                "paths_with_url_and_local_files",
                "http://example.com/file.txt ./local/file.txt",
                ["http://example.com/file.txt", "./local/file.txt"],
            ),
            (
                "35",
                "mixed_quotes_and_spaces",
                "\"quoted item1\" item2 'quoted item3' item4",
                ["quoted item1", "item2", "quoted item3", "item4"],
            ),
            (
                "36",
                "command_with_options",
                'command --option="value with spaces" --flag',
                ["command", "--option=value with spaces", "--flag"],
            ),
            (
                "37",
                "list_with_spaces_in_elements",
                ["item 1", "item 2"],
                ["item 1", "item 2"],
            ),
            ("38", "list_with_single_element", ["single_item"], ["single_item"]),
            (
                "39",
                "list_with_single_element_with_spaces",
                ["single item"],
                ["single item"],
            ),
            (
                "40",
                "list_with_spaces_and_quotes",
                ['"item 1"', "'item 2'"],
                ['"item 1"', "'item 2'"],
            ),
            (
                "41",
                "list_with_single_quoted_element_with_spaces",
                ['"single item"'],
                ['"single item"'],
            ),
            (
                "42",
                "list_with_single_element_and_spaces",
                [" single item "],
                [" single item "],
            ),
            (
                "43",
                "list_with_single_quoted_element_and_spaces",
                [' "single item" '],
                [' "single item" '],
            ),
            (
                "44",
                "list_with_comma_separated_items",
                "item1,item2,item3",
                ["item1,item2,item3"],
            ),
            (
                "45",
                "list_with_comma_and_space_separated_items",
                "item1, item2, item3",
                ["item1,", "item2,", "item3"],
            ),
            (
                "46",
                "list_with_semicolon_separated_items",
                "item1;item2;item3",
                ["item1;item2;item3"],
            ),
            (
                "47",
                "list_with_semicolon_and_space_separated_items",
                "item1; item2; item3",
                ["item1;", "item2;", "item3"],
            ),
            (
                "48",
                "list_with_multiple_elements",
                ["item1", "item2", "item3", "item4"],
                ["item1", "item2", "item3", "item4"],
            ),
            (
                "49",
                "list_with_multiple_elements_with_spaces",
                ["item 1", "item 2", "item 3", "item 4"],
                ["item 1", "item 2", "item 3", "item 4"],
            ),
            (
                "50",
                "list_with_multiple_quoted_elements_with_spaces",
                ['"item 1"', '"item 2"', '"item 3"', '"item 4"'],
                ['"item 1"', '"item 2"', '"item 3"', '"item 4"'],
            ),
            (
                "51",
                "list_with_multiple_elements_and_spaces",
                [" item1 ", " item2 ", " item3 ", " item4 "],
                [" item1 ", " item2 ", " item3 ", " item4 "],
            ),
            (
                "52",
                "list_with_multiple_quoted_elements_and_spaces",
                [' "item1" ', ' "item2" ', ' "item3" ', ' "item4" '],
                [' "item1" ', ' "item2" ', ' "item3" ', ' "item4" '],
            ),
            (
                "53",
                "list_with_comma_separated_multiple_items",
                "item1,item2;item3,item4",
                ["item1,item2;item3,item4"],
            ),
            (
                "54",
                "list_with_comma_and_space_separated_multiple_items",
                "item1, item2, item3, item4",
                ["item1,", "item2,", "item3,", "item4"],
            ),
            (
                "55",
                "list_with_semicolon_separated_multiple_items",
                "item1;item2,item3;item4",
                ["item1;item2,item3;item4"],
            ),
            (
                "56",
                "list_with_semicolon_and_space_separated_multiple_items",
                "item1; item2; item3; item4",
                ["item1;", "item2;", "item3;", "item4"],
            ),
            (
                "57",
                "single_windows_path",
                "C:\\path\\to\\file.txt",
                ["C:\\path\\to\\file.txt"],
            ),
            (
                "58",
                "windows_path_with_spaces",
                '"C:\\path to\\file.txt"',
                ["C:\\path to\\file.txt"],
            ),
            (
                "59",
                "list_of_two_windows_paths",
                ["C:\\path\\to\\file1.txt", "C:\\path\\to\\file2.txt"],
                ["C:\\path\\to\\file1.txt", "C:\\path\\to\\file2.txt"],
            ),
            (
                "60",
                "list_of_two_windows_paths_with_spaces",
                ['"C:\\path to\\file1.txt"', '"C:\\path to\\file2.txt"'],
                ['"C:\\path to\\file1.txt"', '"C:\\path to\\file2.txt"'],
            ),
            ("61", "network_share", "\\\\server\\share", ["\\\\server\\share"]),
            (
                "62",
                "network_share_with_spaces",
                "'\\\\server\\share\\path with spaces\\file.txt'",
                ["\\\\server\\share\\path with spaces\\file.txt"],
            ),
            ("63", "relative_path", ".\\path\\to\\file.txt", [".\\path\\to\\file.txt"]),
            (
                "64",
                "relative_path_with_spaces",
                '".\\path to\\file.txt"',
                [".\\path to\\file.txt"],
            ),
            (
                "65",
                "list_of_two_network_shares",
                ["\\\\server1\\share\\file1.txt", "\\\\server2\\share\\file2.txt"],
                ["\\\\server1\\share\\file1.txt", "\\\\server2\\share\\file2.txt"],
            ),
            (
                "66",
                "list_of_two_relative_paths",
                [".\\path1\\file1.txt", ".\\path2\\file2.txt"],
                [".\\path1\\file1.txt", ".\\path2\\file2.txt"],
            ),
            # Commented out cases due to shlex.split removing the /
            # ("67", "absolute_windows_paths", "C:\\absolute\\path C:\\another\\absolute\\path",
            #   ['C:\\absolute\\path', 'C:\\another\\absolute\\path']),
            # ("68", "paths_with_environment_variables", "$HOME/file.txt $USERPROFILE\\file1.txt",
            #   ['$HOME/file.txt', '$USERPROFILE\\file1.txt']),
            # ("69", "path_with_mixed_separators", "path/to/file path\\to\\another\\file",
            #   ['path/to/file', 'path\\to\\another\\file']),
            # ("70", "complex_paths_and_files", 'file1 "complex path/file2" file3\\with\\backslashes',
            #   ['file1', 'complex path/file2', 'file3\\with\\backslashes'])
        ]

        for scenario_number, scenario_name, return_value, expected_result in scenarios:
            with self.subTest(
                scenario_number=scenario_number, scenario_name=scenario_name
            ):
                with patch.object(config, "get", return_value=return_value):
                    result = config.get_list_args("dummy_request_id", scenario_name)
                    self.assertEqual(
                        result,
                        expected_result,
                        f"Failed on result scenario {scenario_number}: {scenario_name}",
                    )
