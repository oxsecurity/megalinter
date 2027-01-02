#!/usr/bin/env python3
"""
Unit tests for the options of the console log
"""

import io
import logging
import os
import tempfile
import unittest
import uuid
from unittest import mock

from megalinter import cli, config, logger, pre_post_factory
from megalinter.MegaLinter import Megalinter
from megalinter.reporters.ConsoleLinterReporter import ConsoleLinterReporter
from megalinter.utils_reporter import log_section_end, log_section_start


class ConsoleOptionsTest(unittest.TestCase):
    def setUp(self):
        self.request_id = str(uuid.uuid1())
        config.set_config(self.request_id, {})
        self.addCleanup(config.delete, self.request_id)
        root = logging.getLogger()
        handlers, level = list(root.handlers), root.level
        self.addCleanup(self.restore_logger, handlers, level)

    @staticmethod
    def restore_logger(handlers, level):
        root = logging.getLogger()
        for handler in list(root.handlers):
            if handler not in handlers:
                root.removeHandler(handler)
                handler.close()
        root.handlers[:] = handlers
        root.setLevel(level)

    def initialize_logger(self, folder, log_level):
        config.set_config(self.request_id, {"LOG_LEVEL": log_level})
        logging.getLogger().handlers[:] = []
        logger.initialize_logger(
            mock.Mock(request_id=self.request_id, report_folder=folder)
        )
        file_handler, console_handler = logging.getLogger().handlers
        self.addCleanup(file_handler.close)
        return file_handler, console_handler

    def test_sections_follow_the_configuration_file(self):
        env = {"GITHUB_ACTIONS": "true"}
        for value, expected in ((True, "::group::"), (False, "Title")):
            config.set_config(self.request_id, {"CONSOLE_REPORTER_SECTIONS": value})
            with mock.patch.dict(os.environ, env):
                config.refresh_env_snapshot()
                start = log_section_start(self.request_id, "key", "Title")
                end = log_section_end(self.request_id, "key")
            config.refresh_env_snapshot()
            with self.subTest(value):
                self.assertTrue(start.startswith(expected))
                self.assertEqual("::endgroup::" if value else "", end)

    def test_log_file_is_complete_when_the_console_is_quiet(self):
        with tempfile.TemporaryDirectory() as folder:
            file_handler, console_handler = self.initialize_logger(folder, "ERROR")
            with mock.patch.object(console_handler, "emit") as console:
                logging.info("Only in the file")
                logging.error("Everywhere")
            file_handler.close()
            with open(os.path.join(folder, "megalinter.log"), encoding="utf-8") as log:
                self.assertEqual("Only in the file\nEverywhere\n", log.read())
            self.assertEqual(1, console.call_count)

    def log_with(self, env):
        with (
            tempfile.TemporaryDirectory() as folder,
            mock.patch.dict(os.environ, env, clear=True),
        ):
            config.refresh_env_snapshot()
            file_handler, console_handler = self.initialize_logger(folder, "INFO")
            console_handler.setStream(io.StringIO())
            logging.error("--Error detail:\n::set-output name=a::b\n::error::c")
            logging.info("d ##vso[task.setvariable variable=a]b")
            logging.info(log_section_start(self.request_id, "key", "Title"))
            pre_post_factory.add_in_logs(None, "[Pre]", ["::add-mask::e"])
            file_handler.close()
            with open(os.path.join(folder, "megalinter.log"), encoding="utf-8") as log:
                file_text = log.read()
        config.refresh_env_snapshot()
        return console_handler.stream.getvalue(), file_text

    def test_linters_can_not_send_commands_to_the_ci_platform(self):
        console, log_file = self.log_with({"GITHUB_ACTIONS": "true"})
        self.assertIn("\n\\::set-output name=a::b\n::error::c\n", console)
        self.assertIn("\n::group::Title", console)
        # Commands of the user
        self.assertIn("\n::add-mask::e\n", console)
        self.assertIn("\n::set-output name=a::b\n", log_file)
        console, _ = self.log_with({"TF_BUILD": "True"})
        self.assertIn(
            "d ##\\vso[task.setvariable variable=a]b\n##[group]Title", console
        )
        console, log_file = self.log_with({})
        self.assertEqual(log_file, console)

    # The approval of a repository must stay readable whatever its LOG_LEVEL
    def test_a_repository_can_not_hide_what_the_user_approves(self):
        with tempfile.TemporaryDirectory() as folder:
            file_handler, console_handler = self.initialize_logger(folder, "ERROR")
            cli.show_all_messages()
            with mock.patch.object(console_handler, "emit") as console:
                logging.info("Commands to approve")
            file_handler.close()
            console.assert_called_once()

    def test_elapsed_time(self):
        for value, expected in ((None, True), ("true", True), ("false", False)):
            values = {} if value is None else {"SHOW_ELAPSED_TIME": value}
            request_id = str(uuid.uuid1())
            self.addCleanup(config.delete, request_id)
            with tempfile.TemporaryDirectory() as folder, self.subTest(value):
                env = {**values, "REPORT_OUTPUT_FOLDER": "none", "ENABLE": "YAML"}
                with mock.patch.dict(os.environ, env):
                    config.refresh_env_snapshot()
                    mega_linter = Megalinter(
                        {"workspace": folder, "request_id": request_id}
                    )
                config.refresh_env_snapshot()
                self.assertIs(expected, mega_linter.show_elapsed_time)

    def test_elapsed_time_of_each_linter(self):
        statuses = (("success", 0, 0), ("error", 0, 1), ("error", 1, 1))
        for show in (True, False):
            for status, return_code, errors in statuses:
                linter = mock.MagicMock(
                    request_id=self.request_id,
                    status=status,
                    return_code=return_code,
                    total_number_errors=errors,
                    total_number_warnings=0,
                    disable_errors_if_less_than=None,
                    elapsed_time_s=1.234,
                    show_elapsed_time=show,
                    log_lines_pre=[],
                    log_lines_post=[],
                )
                reporter = ConsoleLinterReporter(
                    {"master": linter, "report_folder": ""}
                )
                with self.subTest(show=show, status=status, return_code=return_code):
                    with self.assertLogs(level="INFO") as logs:
                        reporter.produce_report()
                    self.assertIs(show, "(1.23s)" in "\n".join(logs.output))


if __name__ == "__main__":
    unittest.main()
