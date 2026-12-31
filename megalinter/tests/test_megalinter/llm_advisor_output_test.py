#!/usr/bin/env python3
"""The LLM Advisor must receive the errors displayed by MegaLinter, with and without SARIF"""

import json
import os
import tempfile
import unittest
import uuid
from types import SimpleNamespace
from unittest import mock

from megalinter import config, linter_factory, utils
from megalinter.llm_advisor import clear_run_providers

TEXT_OUTPUT = "{file}:3:1: E1 Undefined name in {file}"


def build_sarif(files):
    return json.dumps(
        {
            "version": "2.1.0",
            "runs": [
                {
                    "tool": {"driver": {"name": "tool", "rules": [{"id": "E1"}]}},
                    "results": [
                        {
                            "ruleId": "E1",
                            "level": "error",
                            "message": {"text": f"Undefined name in {file}"},
                            "locations": [
                                {
                                    "physicalLocation": {
                                        "artifactLocation": {"uri": file},
                                        "region": {"startLine": 3, "startColumn": 1},
                                    }
                                }
                            ],
                        }
                        for file in files
                    ],
                }
            ],
        }
    )


class LlmAdvisorOutputTest(unittest.TestCase):
    def setUp(self):
        self.request_id = str(uuid.uuid1())
        self.addCleanup(config.delete, self.request_id)
        clear_run_providers()
        self.addCleanup(clear_run_providers)
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.workspace = temp_dir.name
        self.report_folder = os.path.join(self.workspace, "megalinter-reports")
        os.makedirs(os.path.join(self.report_folder, "sarif"))
        self.provider = mock.Mock()
        self.provider.get_config_value.return_value = "model"
        self.provider.is_available.return_value = True
        self.provider.invoke.return_value = "Define the name"
        provider_patch = mock.patch(
            "megalinter.llm_provider.llm_provider_factory.LLMProviderFactory.create_provider",
            return_value=self.provider,
        )
        provider_patch.start()
        self.addCleanup(provider_patch.stop)

    # sarif: None (SARIF_REPORTER disabled), "stdout" or "file" (where the linter writes it)
    def run_linter(self, cli_lint_mode, sarif, clean_files=(), warning_files=()):
        config.set_config(
            self.request_id,
            {
                "default_workspace": self.workspace,
                "LLM_ADVISOR_ENABLED": "true",
                "LLM_ADVISOR_LEVEL": "WARNING",
                "LLM_PROVIDER": "openai",
                "LLM_TEST_API_KEY_PRESENT": "true",
            },
        )
        params = {
            "default_linter_activation": True,
            "enable_descriptors": [],
            "enable_linters": [],
            "disable_descriptors": [],
            "disable_linters": [],
            "disable_errors_linters": [],
            "github_workspace": self.workspace,
            "workspace": self.workspace,
            "linter_rules_path": self.workspace,
            "default_rules_location": utils.get_default_rules_location(),
            "report_folder": self.report_folder,
            "output_sarif": sarif is not None,
            "post_linter_status": False,
            "request_id": self.request_id,
        }
        linter = linter_factory.build_linter("PYTHON", "ruff", params)
        linter.master = SimpleNamespace(
            active_linters=[linter],
            all_diff_files=[],
            sarif_to_human=True,
            megalinter_flavor="all",
        )
        linter.reporters = []
        linter.cli_lint_mode = cli_lint_mode
        linter.files = ["a.py", "b.py", "c.py"]
        linter.get_total_number_warnings = lambda output: sum(
            f"name in {file}" in (output or "") for file in warning_files
        )
        remaining_files = list(linter.files)

        def execute(_command):
            files = (
                [remaining_files.pop(0)] if cli_lint_mode == "file" else linter.files
            )
            found = [file for file in files if file not in clean_files]
            output = "\n".join(TEXT_OUTPUT.format(file=file) for file in found)
            if sarif == "stdout":
                output = build_sarif(found)
            elif sarif == "file":
                output = ""
                with open(linter.sarif_output_file, "w", encoding="utf-8") as file:
                    file.write(build_sarif(found))
            linter.manage_sarif_output(output)
            failed = [file for file in found if file not in warning_files]
            return (1 if failed else 0), output

        with mock.patch.object(linter, "execute_lint_command", side_effect=execute):
            linter.run()
        return linter

    def get_prompt(self):
        self.provider.invoke.assert_called_once()
        return self.provider.invoke.call_args[0][0]

    def check_readable_errors(self, linter, files):
        self.assertEqual("Define the name", (linter.llm_suggestion or {}).get("text"))
        prompt = self.get_prompt()
        for file in files:
            self.assertIn(f"Undefined name in {file}", prompt)
        self.assertNotIn('"runs"', prompt)

    def test_whole_run_without_sarif(self):
        for mode in ("project", "list_of_files"):
            with self.subTest(mode=mode):
                self.provider.invoke.reset_mock()
                linter = self.run_linter(mode, None)
                self.check_readable_errors(linter, ["a.py", "b.py", "c.py"])

    def test_whole_run_with_sarif_in_stdout(self):
        for mode in ("project", "list_of_files"):
            with self.subTest(mode=mode):
                self.provider.invoke.reset_mock()
                linter = self.run_linter(mode, "stdout")
                self.check_readable_errors(linter, ["a.py", "b.py", "c.py"])

    def test_whole_run_with_sarif_in_file(self):
        for mode in ("project", "list_of_files"):
            with self.subTest(mode=mode):
                self.provider.invoke.reset_mock()
                linter = self.run_linter(mode, "file")
                self.check_readable_errors(linter, ["a.py", "b.py", "c.py"])

    # The last file has no error: its empty output must not hide the other ones
    def test_file_by_file(self):
        for sarif in (None, "stdout", "file"):
            with self.subTest(sarif=sarif):
                self.provider.invoke.reset_mock()
                linter = self.run_linter("file", sarif, clean_files=["c.py"])
                self.check_readable_errors(linter, ["a.py", "b.py"])
                self.assertNotIn("name in c.py", self.get_prompt())

    def test_file_by_file_with_only_warnings(self):
        for sarif in (None, "stdout", "file"):
            with self.subTest(sarif=sarif):
                self.provider.invoke.reset_mock()
                linter = self.run_linter(
                    "file", sarif, clean_files=["a.py", "c.py"], warning_files=["b.py"]
                )
                self.assertEqual(0, linter.return_code)
                self.check_readable_errors(linter, ["b.py"])

    # The log kept in the report folder is the one of a previous run
    def test_file_by_file_ignores_the_log_of_a_previous_run(self):
        logs_folder = os.path.join(self.report_folder, "linters_logs")
        os.makedirs(logs_folder)
        log_file = os.path.join(logs_folder, "PYTHON_RUFF-ERROR.log")
        with open(log_file, "w", encoding="utf-8") as file:
            file.write("Undefined name in old.py")
        linter = self.run_linter("file", None)
        self.check_readable_errors(linter, ["a.py", "b.py", "c.py"])
        self.assertNotIn("old.py", self.get_prompt())


if __name__ == "__main__":
    unittest.main()
