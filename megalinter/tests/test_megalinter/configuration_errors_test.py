#!/usr/bin/env python3
"""
Unit tests for the messages displayed when the configuration of the user is wrong
"""

import os
import tempfile
import traceback
import unittest
import uuid
from unittest import mock

from megalinter import (
    MegaLinter,
    cli,
    config,
    plugin_audit,
    plugin_trust,
    pre_post_factory,
    run,
    utils,
)


class ConfigurationErrorsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.workspace = folder.name
        self.request_id = str(uuid.uuid1())
        self.addCleanup(config.delete)

    def write(self, name, content):
        with open(os.path.join(self.workspace, name), "wb") as f:
            f.write(content.encode("utf-8") if isinstance(content, str) else content)

    def load_error(self):
        with self.assertRaises(config.ConfigurationError) as raised:
            config.init_config(self.request_id, self.workspace)
        config.delete()
        # Also displayed: by the server, and with LOG_LEVEL: DEBUG
        self.assertNotIn(
            "my-secret", "".join(traceback.format_exception(raised.exception))
        )
        return str(raised.exception)

    def test_wrong_yaml_gives_the_position_but_not_the_content(self):
        for content, position in (
            ("ENABLE: [YAML\nAPI_KEY: my-secret\n", "line 2"),
            ("ENABLE:\n\t- YAML # my-secret\n", "line 2, column 1"),
            ("API_KEY: *my-secret\n", "line 1, column 10"),
            ("API_KEY: !my-secret\n", "line 1, column 10"),
            ("API_KEY: my-secret: x\n", "line 1, column 19"),
        ):
            with self.subTest(content):
                self.write(".mega-linter.yml", content)
                message = self.load_error()
                self.assertIn(".mega-linter.yml is not a valid YAML file", message)
                self.assertIn(position, message)
                self.assertNotIn("my-secret", message)

    def test_a_file_without_variables(self):
        for content in ("- YAML\n- PYTHON\n", "just a text\n"):
            with self.subTest(content):
                self.write(".mega-linter.yml", content)
                self.assertIn("must contain variables", self.load_error())

    def test_wrong_encoding(self):
        self.write(".mega-linter.yml", b"TITLE: g\xe9n\xe9ral\n")
        self.assertIn("is not a valid YAML file", self.load_error())

    def test_impossible_date(self):
        self.write(".mega-linter.yml", "TITLE: 2024-02-30\n")
        self.assertIn("is not a valid YAML file", self.load_error())

    def test_extends_on_a_private_server(self):
        self.write(".mega-linter.yml", "EXTENDS: ['http://127.0.0.1/base.yml']\n")
        with mock.patch.dict(os.environ, {config.PRIVATE_HOSTS_VARIABLE: "false"}):
            message = self.load_error()
        self.assertIn("http://127.0.0.1/base.yml", message)
        self.assertIn(config.PRIVATE_HOSTS_VARIABLE, message)

    def test_extends(self):
        self.write(".mega-linter.yml", "EXTENDS: [base.yml]\n")
        self.assertIn("EXTENDS config file base.yml not found", self.load_error())
        self.write("base.yml", "ENABLE: [YAML\n")
        self.assertIn("base.yml is not a valid YAML file", self.load_error())

    def test_extends_starting_with_a_slash_is_a_file_of_the_workspace(self):
        self.write(".mega-linter.yml", "EXTENDS: [/base.yml]\n")
        self.write("base.yml", "TITLE: ok\n")
        config.init_config(self.request_id, self.workspace)
        self.assertEqual("ok", config.get(self.request_id, "TITLE"))

    def test_empty_files_are_accepted(self):
        self.write(".mega-linter.yml", "EXTENDS: [base.yml]\nTITLE: ok\n")
        self.write("base.yml", "")
        config.init_config(self.request_id, self.workspace)
        self.assertEqual("ok", config.get(self.request_id, "TITLE"))

    def test_wrong_values_name_their_variable(self):
        values = {
            "FILTER_REGEX_EXCLUDE": ["(docs)", "(vendor"],
            "PYTHON_RUFF_DISABLE_ERRORS_IF_LESS_THAN": "many",
        }
        config.set_config(self.request_id, values)
        with self.assertRaisesRegex(
            config.ConfigurationError, r"FILTER_REGEX_EXCLUDE.*\(in \(vendor\)"
        ):
            utils.get_regex_filter(self.request_id, "FILTER_REGEX_EXCLUDE")
        name = "PYTHON_RUFF_DISABLE_ERRORS_IF_LESS_THAN"
        with self.assertRaisesRegex(config.ConfigurationError, f"{name}.*many"):
            config.get_int(self.request_id, name)

    def test_numbers(self):
        for value in (4, 4.0, "4", " 4 "):
            with self.subTest(value):
                config.set_config(self.request_id, {"NUMBER": value})
                self.assertEqual(4, config.get_int(self.request_id, "NUMBER"))
        for value in ("", None, "4.0", True, [4], float("inf")):
            with self.subTest(value):
                config.set_config(self.request_id, {"NUMBER": value})
                with self.assertRaisesRegex(config.ConfigurationError, "NUMBER"):
                    config.get_int(self.request_id, "NUMBER")

    def test_policy_of_missing_native_linters(self):
        mega_linter = mock.Mock(request_id=self.request_id, active_linters=[])
        config.set_config(self.request_id, {"NATIVE_MISSING_LINTERS": "never"})
        with (
            mock.patch.object(MegaLinter, "NativeInstaller"),
            mock.patch.object(MegaLinter, "native_selection") as selection,
            self.assertRaisesRegex(config.ConfigurationError, "install, skip or fail"),
        ):
            selection.select_native_linters.return_value = mock.MagicMock()
            MegaLinter.Megalinter.apply_native_selection(mega_linter, [])

    def test_parallel_process_number(self):
        mega_linter = mock.Mock(request_id=self.request_id)
        for value in (0, "-1"):
            with self.subTest(value):
                config.set_config(self.request_id, {"PARALLEL_PROCESS_NUMBER": value})
                with self.assertRaisesRegex(
                    config.ConfigurationError, "PARALLEL_PROCESS_NUMBER.*at least 1"
                ):
                    MegaLinter.Megalinter.get_parallel_process_number(mega_linter)

    def test_a_number_is_not_a_regular_expression(self):
        for value in (2024, ["(docs)", 2024]):
            with self.subTest(value):
                config.set_config(self.request_id, {"FILTER_REGEX_EXCLUDE": value})
                with self.assertRaisesRegex(
                    config.ConfigurationError, "FILTER_REGEX_EXCLUDE.*2024"
                ):
                    utils.get_regex_filter(self.request_id, "FILTER_REGEX_EXCLUDE")

    def test_an_unreachable_server_does_not_stop_the_audit_of_the_plugins(self):
        raw_url = (
            "https://raw.githubusercontent.com/o/mega-linter-plugin-x/main/"
            "x.megalinter-descriptor.yml"
        )
        error = config.ConfigurationError("Unable to retrieve")
        with mock.patch.object(config, "http_get_with_retry", side_effect=error):
            get = plugin_audit.http_get
            api = plugin_trust.github_api_get()
            self.assertEqual(
                "unreachable",
                plugin_audit.audit_plugin({"name": "x", "pluginUrl": raw_url})[
                    "status"
                ],
            )
            self.assertEqual(
                (None, False), plugin_audit.fetch_plugin_lock(raw_url, get)
            )
            self.assertEqual(
                (None, None), plugin_trust.fetch_json("https://api.github.com/", api)
            )
            pinned_api = mock.Mock(return_value=(200, '[{"sha": "abc"}]'))
            self.assertIsNone(
                plugin_trust.fetch_pinned_url(raw_url, "", get, pinned_api)
            )

    def test_right_values(self):
        values = {"ONE": "(docs)", "SEVERAL": ["(docs)", "(vendor)"]}
        config.set_config(self.request_id, values)
        for name in ("ONE", "SEVERAL"):
            value = utils.get_regex_filter(self.request_id, name)
            self.assertEqual(values[name], value)
        self.assertIsNone(utils.get_regex_filter(self.request_id, "MISSING"))

    def test_failing_command_stops_the_run(self):
        config.set_config(self.request_id, {})
        result = mock.Mock(returncode=3, stdout=b"command output")
        with (
            mock.patch.object(pre_post_factory.subprocess, "run", return_value=result),
            self.assertRaisesRegex(config.ConfigurationError, "command output"),
        ):
            pre_post_factory.run_command(
                {"command": "exit 3", "continue_if_failed": False},
                "[pre]",
                mock.Mock(request_id=self.request_id, workspace=self.workspace),
            )

    def test_the_run_ends_with_the_message_only(self):
        error = config.ConfigurationError("the variable is wrong")
        with (
            mock.patch.object(run, "enable_crash_diagnostics"),
            mock.patch.object(MegaLinter.Megalinter, "__init__", side_effect=error),
        ):
            with self.assertLogs(level="ERROR") as logs, self.assertRaises(SystemExit):
                run.main()
            self.assertEqual(
                ["ERROR:root:MegaLinter can not run: the variable is wrong"],
                logs.output,
            )
        with (
            mock.patch.dict(cli.COMMANDS, {"list": mock.Mock(side_effect=error)}),
            mock.patch.object(cli, "build_parser") as parser,
            self.assertLogs(level="ERROR") as logs,
        ):
            parser.return_value.parse_args.return_value.command = "list"
            self.assertEqual(cli.EXIT_ERROR, cli.main([]))
        self.assertIn("the variable is wrong", logs.output[0])


if __name__ == "__main__":
    unittest.main()
