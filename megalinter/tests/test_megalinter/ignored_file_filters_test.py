#!/usr/bin/env python3
"""
Unit tests for the notices about the file filters that a linter running in
project mode ignores (issue #10237)
"""

import os
import tempfile
import unittest
import uuid
from unittest import mock

from megalinter import Linter, config, linter_factory
from megalinter.linters.EslintLinter import EslintLinter
from megalinter.linters.JsCpdLinter import JsCpdLinter
from megalinter.linters.LuacheckLinter import LuacheckLinter
from megalinter.linters.StyLuaLinter import StyLuaLinter
from megalinter.linters.SwiftLintLinter import SwiftLintLinter
from megalinter.linters.TruffleHogLinter import TruffleHogLinter


class IgnoredFileFiltersTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.workspace = self.temp_dir.name
        self.request_id = str(uuid.uuid1())

    def tearDown(self):
        config.delete(self.request_id)
        self.temp_dir.cleanup()

    def run_linter(
        self, variables, mode="project", folders=("web/dist",), **attributes
    ):
        config.init_config(
            self.request_id,
            None,
            {
                **{f"PYTHON_RUFF_{name}": value for name, value in variables.items()},
                "PYTHON_RUFF_CLI_LINT_MODE": mode,
            },
        )
        for folder in folders:
            os.makedirs(os.path.join(self.workspace, folder), exist_ok=True)
        linter = linter_factory.build_linter(
            "PYTHON",
            "ruff",
            {
                "request_id": self.request_id,
                "workspace": self.workspace,
                "github_workspace": self.workspace,
                "report_folder": self.workspace,
                "default_linter_activation": True,
            },
        )
        linter.cli_lint_mode_project_exclude_arg_name = "--exclude"
        linter.project_gitignored_directories = []
        linter.project_gitignored_name_directories = []
        linter.files = ["a.py"]
        for key, value in attributes.items():
            setattr(linter, key, value)
        with mock.patch.object(linter, "process_linter", return_value=(0, "")):
            linter.run()
        notices = [line for line in linter.log_lines_pre if "[Filters]" in line]
        self.assertEqual(
            notices, [f"⚠️ [Filters] {tip['message']}" for tip in linter.tips]
        )
        return notices

    def test_file_regex_is_ignored_in_project_mode(self):
        notices = self.run_linter(
            {"FILTER_REGEX_EXCLUDE": r"(^|/)skills-lock\.json$"},
        )
        self.assertEqual(1, len(notices))
        self.assertIn("PYTHON_RUFF_FILTER_REGEX_EXCLUDE is ignored: ruff", notices[0])

    def test_forwarded_folders_give_no_notice(self):
        self.assertEqual(
            [], self.run_linter({"FILTER_REGEX_EXCLUDE": "(web/dist/|web/vendor/)"})
        )

    def test_partly_applied_filter_names_the_folders(self):
        notices = self.run_linter(
            {"FILTER_REGEX_EXCLUDE": ["web/dist/", r".*\.min\.js"]}
        )
        self.assertEqual(1, len(notices))
        self.assertIn("applied only to the folders web/dist: ruff", notices[0])

    def test_folders_are_ignored_without_forwarding(self):
        variables = {"FILTER_REGEX_EXCLUDE": "web/dist/"}
        for attributes, extra in (
            ({"cli_lint_mode_project_exclude_arg_name": None}, {}),
            ({}, {"FORWARD_EXCLUDED_DIRECTORIES": "false"}),
            ({"project_exclude_forwarding_skipped": True}, {}),
            (
                {
                    "cli_lint_mode_project_exclude_conflicting_args": ["--no-ignore"],
                    "cli_lint_user_args": ["--no-ignore"],
                },
                {},
            ),
        ):
            with self.subTest(attributes=attributes, extra=extra):
                notices = self.run_linter({**variables, **extra}, **attributes)
                self.assertEqual(1, len(notices))
                self.assertIn("FILTER_REGEX_EXCLUDE is ignored", notices[0])
                self.assertNotIn("whole folders", notices[0])

    def test_exclusion_arguments_of_the_user_skip_the_forwarding(self):
        config.init_config(self.request_id, None, {})
        for linter_class, user_args in (
            (EslintLinter, ["--ignore-pattern", "x"]),
            (JsCpdLinter, ["--ignore", "x"]),
            (LuacheckLinter, ["--exclude-files", "x"]),
            (StyLuaLinter, ["--glob", "x"]),
            (SwiftLintLinter, ["--config", "x"]),
            (TruffleHogLinter, ["--exclude-paths=x"]),
        ):
            with self.subTest(linter_class=linter_class.__name__):
                linter = linter_class.__new__(linter_class)
                linter.request_id = self.request_id
                linter.name = "TOOL"
                linter.cli_lint_mode = "project"
                linter.project_exclude_directories = ["web/dist"]
                with mock.patch.object(
                    Linter, "build_lint_command", return_value=list(user_args)
                ):
                    if linter_class.adds_project_exclude_arguments:
                        cmd = linter.build_lint_command()
                    else:
                        cmd = linter.manage_excluded_directories_config(list(user_args))
                self.assertEqual(user_args, cmd)
                self.assertTrue(linter.project_exclude_forwarding_skipped)

    def test_include_filter_is_ignored_in_project_mode(self):
        notices = self.run_linter({"FILTER_REGEX_INCLUDE": "(src/)"})
        self.assertEqual(1, len(notices))
        self.assertIn("PYTHON_RUFF_FILTER_REGEX_INCLUDE is ignored", notices[0])

    def test_no_notice_when_the_filter_applies(self):
        variables = {"FILTER_REGEX_EXCLUDE": r"a\.json$", "FILTER_REGEX_INCLUDE": "src"}
        for mode in ("file", "list_of_files"):
            with self.subTest(mode=mode):
                self.assertEqual([], self.run_linter(variables, mode=mode))

    def test_no_notice_without_filter(self):
        self.assertEqual([], self.run_linter({}))


if __name__ == "__main__":
    unittest.main()
