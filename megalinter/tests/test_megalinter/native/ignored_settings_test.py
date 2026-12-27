#!/usr/bin/env python3
"""
Unit tests for the settings of the repository that native mode ignores although they can
change the result: end of the run and JSON report

"""

import contextlib
import io
import json
import logging
import os
import shutil
import tempfile
import unittest
import uuid
from types import SimpleNamespace
from unittest import mock

from megalinter import MegaLinter, config, plugin_factory, pre_post_factory

HIDDEN = "to-hide"
USER_INFO = "user:" + HIDDEN
BASE_URL = f"https://{USER_INFO}@example.test/org/base.yml?token={HIDDEN}#{HIDDEN}"
SHOWN_URL = "https://example.test/org/base.yml"
# The variables of the CI job must change neither the configuration nor the reporters
VARIABLE_PREFIXES = (
    "DEFAULT_WORKSPACE",
    "GITHUB_",
    "MEGALINTER_",
    "NATIVE_",
    "OUTPUT_",
    "REPORT_OUTPUT_FOLDER",
)


class IgnoredSettingsTestCase(unittest.TestCase):
    def setUp(self):
        self.workspace = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.workspace, True)
        kept = {
            name: value
            for name, value in os.environ.items()
            if not name.startswith(VARIABLE_PREFIXES)
        }
        environment = mock.patch.dict(
            os.environ, {**kept, "MEGALINTER_NATIVE": "true"}, clear=True
        )
        environment.start()
        self.addCleanup(config.refresh_env_snapshot)
        self.addCleanup(environment.stop)
        config.refresh_env_snapshot()

    # JSON is valid YAML
    def write(self, settings, name=".mega-linter.yml"):
        with open(os.path.join(self.workspace, name), "w", encoding="utf-8") as file:
            json.dump(settings, file)

    def load(self, settings):
        self.write(settings)
        request_id = str(uuid.uuid1())
        ignored_settings = []
        config.init_config(request_id, self.workspace, {}, ignored_settings)
        self.addCleanup(config.delete, request_id)
        return request_id, ignored_settings


class IgnoredConfigurationTest(IgnoredSettingsTestCase):
    def test_url_credentials_are_removed(self):
        for url, expected in [
            (SHOWN_URL, SHOWN_URL),
            (BASE_URL, SHOWN_URL),
            (f"https://{HIDDEN}@example.test/a.yml", "https://example.test/a.yml"),
            (f"https://{USER_INFO}?#@example.test/a.yml", "https://example.test/a.yml"),
            ("https://example.test/pkg@1.2.3/a.yml", None),
            ("https://[malformed", None),
        ]:
            with self.subTest(url=url):
                self.assertEqual(config.hide_url_credentials(url), expected or url)

    def test_remote_extends_is_recorded_without_its_credentials(self):
        with self.assertLogs(level=logging.WARNING) as logs:
            _, ignored = self.load({"EXTENDS": [BASE_URL]})
        self.assertEqual(ignored, [{"key": "EXTENDS", "url": SHOWN_URL}])
        self.assertIn(f"{SHOWN_URL} ignored", logs.output[0])
        self.assertNotIn(HIDDEN, "\n".join(logs.output))

    def test_remote_extends_of_a_local_extends_is_recorded(self):
        self.write({"EXTENDS": SHOWN_URL, "A": "local"}, "local.yml")
        request_id, ignored = self.load({"EXTENDS": "local.yml"})
        self.assertEqual(ignored, [{"key": "EXTENDS", "url": SHOWN_URL}])
        self.assertEqual(config.get(request_id, "A"), "local")

    def test_only_the_settings_changing_the_result_are_recorded(self):
        os.environ["PYTHON_BLACK_CLI_EXECUTABLE"] = "black"
        _, ignored = self.load(
            {
                "JSON_JSONLINT_CLI_EXECUTABLE": "other",
                "PYTHON_BLACK_CLI_EXECUTABLE": "other",
                "OPENAI_BASE_URL": "https://example.test",
                "NATIVE_ENV_ALLOWLIST": "MY_SECRET",
                "PRINT_ALPACA": False,
            }
        )
        self.assertEqual(ignored, [{"key": "JSON_JSONLINT_CLI_EXECUTABLE"}])

    def test_nothing_is_recorded_when_trusted(self):
        os.environ["NATIVE_TRUST_REPO_COMMANDS"] = "true"
        response = mock.Mock(status_code=200, content=b"A: remote")
        with mock.patch.object(config, "http_get_with_retry", return_value=response):
            request_id, ignored = self.load(
                {"EXTENDS": SHOWN_URL, "JSON_JSONLINT_CLI_EXECUTABLE": "other"}
            )
        self.assertEqual(ignored, [])
        self.assertEqual(config.get(request_id, "A"), "remote")

    # Several requests share the process of the server
    def test_requests_of_the_server_do_not_share_anything(self):
        os.environ.pop("MEGALINTER_NATIVE")
        os.environ["MEGALINTER_SERVER"] = "true"
        first_id, first = self.load({"EXTENDS": BASE_URL})
        second_id, second = self.load({"PRINT_ALPACA": False})
        self.assertEqual(first, [{"key": "EXTENDS", "url": SHOWN_URL}])
        self.assertEqual(second, [])
        self.assertNotIn("example.test", str(config.get_config(second_id)))
        self.assertNotIn("ignored_settings", config.get_config(first_id))

    def test_commands_are_recorded_until_the_repository_is_approved(self):
        request_id, _ = self.load({"PRE_COMMANDS": [{"command": f"echo {HIDDEN}"}]})
        mega_linter = SimpleNamespace(request_id=request_id, ignored_settings=[])
        linter = SimpleNamespace(
            name="PYTHON_RUFF", pre_commands=None, post_commands=[{"command": "id"}]
        )
        with mock.patch.object(pre_post_factory, "run_command"):
            for approved, expected in [
                ("true", []),
                (
                    "false",
                    [{"key": "PRE_COMMANDS"}, {"key": "PYTHON_RUFF_POST_COMMANDS"}],
                ),
            ]:
                os.environ["NATIVE_REPO_APPROVED"] = approved
                pre_post_factory.run_pre_commands(mega_linter)
                pre_post_factory.run_post_commands(mega_linter)
                pre_post_factory.run_linter_post_commands(mega_linter, linter)
                self.assertEqual(mega_linter.ignored_settings, expected)

    def test_plugins(self):
        request_id, _ = self.load({"PLUGINS": ["https://example.test/a.yml"]})
        self.assertIs(plugin_factory.initialize_plugins(request_id), False)
        request_id, _ = self.load({})
        self.assertIs(plugin_factory.initialize_plugins(request_id), True)

    def test_settings_of_linters_that_did_not_run_are_left_out(self):
        rules = {"key": "LINTER_RULES_PATH", "url": "https://example.test/"}
        mega_linter = object.__new__(MegaLinter.Megalinter)
        mega_linter.ignored_settings = [
            {"key": "PYTHON_RUFF_CLI_EXECUTABLE"},
            {"key": "PYTHON_BLACK_CLI_EXECUTABLE"},
        ]
        mega_linter.active_linters = [
            SimpleNamespace(name="PYTHON_RUFF", ignored_settings=[rules]),
            SimpleNamespace(name="PYTHON_MYPY", ignored_settings=[rules]),
        ]
        mega_linter.collect_ignored_settings()
        self.assertEqual(
            mega_linter.ignored_settings, [{"key": "PYTHON_RUFF_CLI_EXECUTABLE"}, rules]
        )


class EndOfRunTest(IgnoredSettingsTestCase):
    def check_results(self, status, native_mode=True, ignored_settings=None):
        mega_linter = object.__new__(MegaLinter.Megalinter)
        mega_linter.request_id = str(uuid.uuid1())
        config.set_config(mega_linter.request_id, {})
        mega_linter.status = status
        mega_linter.return_code = 1 if status == "error" else 0
        mega_linter.cli = True
        mega_linter.has_updated_sources = 0
        mega_linter.updated_sources_failure = False
        mega_linter.native_mode = native_mode
        mega_linter.ignored_settings = ignored_settings or []
        exit_code = 0
        with (
            mock.patch.object(MegaLinter, "get_ci_provider"),
            self.assertLogs(level=logging.INFO) as logs,
        ):
            try:
                mega_linter.check_results()
            except SystemExit as e:
                exit_code = e.code
        return exit_code, [record.getMessage() for record in logs.records]

    def test_warning_comes_just_before_the_last_message(self):
        ignored = [
            {"key": "EXTENDS", "url": SHOWN_URL},
            {"key": "EXTENDS", "url": "https://example.test/other.yml"},
            {"key": "PRE_COMMANDS"},
        ]
        for status, expected_code in [("success", 0), ("warning", 0), ("error", 1)]:
            with self.subTest(status=status):
                _, without = self.check_results(status)
                exit_code, messages = self.check_results(
                    status, ignored_settings=ignored
                )
                self.assertEqual(exit_code, expected_code)
                self.assertIn(
                    "Repository settings ignored in native mode: remote EXTENDS, "
                    "PRE_COMMANDS. This result can differ from CI.",
                    messages[0],
                )
                self.assertIn("--trust-repo-commands", messages[0])
                self.assertEqual(messages[1:], without)
                self.assertNotIn("ignored in native mode", "\n".join(without))

    def test_nothing_is_displayed_in_server_mode(self):
        ignored = [{"key": "PRE_COMMANDS"}]
        self.assertEqual(
            self.check_results("success", native_mode=False, ignored_settings=ignored),
            self.check_results("success", native_mode=False),
        )

    # Whole run without any linter, so that nothing is installed
    def run_native(self, settings):
        self.write({"NATIVE_LINTERS": [], "JSON_REPORTER": True, **settings})
        home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, home, True)
        os.chmod(home, 0o700)
        os.environ["MEGALINTER_HOME"] = home
        os.environ["DEFAULT_WORKSPACE"] = self.workspace
        config.refresh_env_snapshot()
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            mega_linter = MegaLinter.Megalinter({"request_id": str(uuid.uuid1())})
            mega_linter.run()
        with open(
            os.path.join(
                self.workspace, "megalinter-reports", "mega-linter-report.json"
            ),
            encoding="utf-8",
        ) as file:
            return json.load(file), output.getvalue()

    def test_native_run(self):
        settings = {
            "EXTENDS": BASE_URL,
            "PLUGINS": ["https://example.test/a.yml"],
            "PRE_COMMANDS": [{"command": "echo pre"}],
        }
        report, output = self.run_native(settings)
        self.assertEqual(
            report["ignored_settings"],
            [
                {"key": "EXTENDS", "url": SHOWN_URL},
                {"key": "PLUGINS"},
                {"key": "PRE_COMMANDS"},
            ],
        )
        lines = output.strip().splitlines()
        self.assertIn(
            "ignored in native mode: remote EXTENDS, PLUGINS, PRE_COMMANDS.", lines[-2]
        )
        self.assertIn("✅ Successfully linted all files without errors", lines[-1])

    def test_native_run_without_ignored_setting(self):
        report, output = self.run_native({})
        self.assertEqual(report["ignored_settings"], [])
        self.assertNotIn("ignored in native mode", output)


if __name__ == "__main__":
    unittest.main()
