#!/usr/bin/env python3
"""
Unit tests for the command line, the generated configuration and the SARIF
conversion of betterleaks v2, without calling betterleaks

"""

import json
import os
import re
import tempfile
import tomllib
import unittest
import uuid
from unittest import mock

from megalinter import config, utils
from megalinter.Linter import Linter
from megalinter.linters.BetterleaksLinter import (
    BetterleaksLinter,
    betterleaks_jsonl_to_sarif,
)
from megalinter.tests.test_megalinter import sarif_schema


class BetterleaksLinterTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.workspace = self.temp_dir.name
        self.request_id = str(uuid.uuid1())
        config.init_config(self.request_id, None, {})
        linter = BetterleaksLinter.__new__(BetterleaksLinter)
        linter.name = "REPOSITORY_BETTERLEAKS"
        linter.linter_name = "betterleaks"
        linter.request_id = self.request_id
        linter.workspace = self.workspace
        linter.report_folder = os.path.join(self.workspace, "megalinter-reports")
        linter.log_lines_pre = []
        linter.cli_lint_user_args = []
        linter.ignore_file = None
        linter.config_file = None
        linter.cli_lint_mode = "project"
        linter.pr_commits_scan = "false"
        self.linter = linter

    def tearDown(self):
        config.delete(self.request_id)
        self.temp_dir.cleanup()

    def write_workspace_file(self, file_name, content):
        file_path = os.path.join(self.workspace, file_name)
        with open(file_path, "w", encoding="utf-8") as file:
            file.write(content)
        return file_path

    def build_command(self, base_cmd):
        with mock.patch.object(
            Linter, "build_lint_command", return_value=list(base_cmd)
        ):
            return self.linter.build_lint_command()

    def forward_exclusions(self, cmd, excluded=("node_modules", "infra/cdk.out")):
        with mock.patch.object(
            Linter, "get_project_exclude_directories", return_value=list(excluded)
        ):
            return self.linter.manage_excluded_directories_config(list(cmd))

    def read_generated_config(self, cmd):
        with open(cmd[cmd.index("-c") + 1], "rb") as file:
            return tomllib.load(file)

    # Pull Request commits

    def build_pr_command(self, base_cmd):
        config.set_value(self.request_id, "VALIDATE_ALL_CODEBASE", "false")
        self.linter.pr_commits_scan = "true"
        self.linter.pr_target_sha = "aaa"
        self.linter.pr_source_sha = "bbb"
        with mock.patch.object(utils, "is_pr", return_value=True):
            return self.build_command(base_cmd)

    def test_pr_commits_scan_uses_a_git_revision_range(self):
        self.assertEqual(
            ["betterleaks", "--redact", "git", ".", "--revision=aaa..bbb"],
            self.build_pr_command(["betterleaks", "--redact", "fs", "."]),
        )

    def test_pr_commits_scan_overrides_user_commit_selection(self):
        self.assertEqual(
            ["betterleaks", "git", ".", "--revision=aaa..bbb"],
            self.build_pr_command(
                [
                    "betterleaks",
                    "--revision",
                    "x..y",
                    "--commit-list-file=commits.txt",
                    "fs",
                    ".",
                ]
            ),
        )

    def test_default_scan_stays_in_filesystem_mode(self):
        self.linter.cli_lint_mode = "list_of_files"
        cmd = ["betterleaks", "--redact", "fs", "a.txt"]
        self.assertEqual(cmd, self.build_command(cmd))

    # betterleaks v2 analyzes .git/config, that can contain the token of the CI job
    def test_git_directory_is_excluded_without_forwarding(self):
        cmd = self.build_command(["betterleaks", "--redact", "fs", "."])
        generated = self.read_generated_config(cmd)
        self.assertEqual({"useDefault": True}, generated["extend"])
        self.assertIn("git/", generated["prefilter"])
        self.assertNotIn("EXCLUDED_DIRECTORIES", "\n".join(self.linter.log_lines_pre))

    # Notices about what betterleaks v2 does not read anymore

    def test_ignored_gitleaks_files_are_notified(self):
        self.write_workspace_file(".gitleaks.toml", "")
        self.write_workspace_file(".gitleaksignore", "")
        self.build_command(["betterleaks", "fs", "."])
        notices = "\n".join(self.linter.log_lines_pre)
        self.assertIn(".gitleaks.toml ignored", notices)
        self.assertIn(".gitleaksignore ignored", notices)

    # Linter.build_lint_command adds the generated configuration to the command
    def test_ignored_gitleaks_files_are_notified_with_a_generated_config(self):
        self.write_workspace_file(".gitleaks.toml", "")
        self.build_command(["betterleaks", "fs", "-c", "generated.toml", "."])
        self.assertIn(".gitleaks.toml ignored", "\n".join(self.linter.log_lines_pre))

    def test_ignored_betterleaks_config_is_notified(self):
        self.write_workspace_file(".betterleaks.toml", "")
        self.build_command(["betterleaks", "fs", "."])
        self.assertIn(".betterleaks.toml ignored", "\n".join(self.linter.log_lines_pre))

    def test_no_notice_with_a_betterleaks_configuration(self):
        self.write_workspace_file(".gitleaks.toml", "")
        self.linter.config_file = ".betterleaks.toml"
        self.build_command(["betterleaks", "-c", ".betterleaks.toml", "fs", "."])
        self.assertNotIn("ignored", "\n".join(self.linter.log_lines_pre))

    def test_user_validation_shorthand_is_notified(self):
        self.linter.cli_lint_user_args = ["-v"]
        self.build_command(["betterleaks", "-v", "fs", "."])
        self.assertIn("sends the secrets", "\n".join(self.linter.log_lines_pre))

    # Excluded directories forwarding

    def test_exclusions_extend_the_default_ruleset(self):
        self.write_workspace_file(".gitleaks.toml", "[allowlist]\n")
        generated = self.read_generated_config(
            self.forward_exclusions(["betterleaks", "fs", "."])
        )
        self.assertEqual({"useDefault": True}, generated["extend"])
        self.assertNotIn("allowlist", generated)
        patterns = [
            json.loads(line.strip().rstrip(","))
            for line in generated["prefilter"].splitlines()
            if line.startswith("  ")
        ]

        def is_excluded(path):
            return any(re.search(pattern, path) for pattern in patterns)

        for path in [
            ".git/config",
            "node_modules/a.js",
            "packages/b/node_modules/a.js",
            "infra/cdk.out/template.json",
        ]:
            self.assertTrue(is_excluded(path), path)
        for path in ["src/a.js", "my_node_modules/a.js", ".github/a.yml", "src/_git/a"]:
            self.assertFalse(is_excluded(path), path)

    def test_exclusions_extend_the_resolved_config(self):
        user_config = self.write_workspace_file(
            ".betterleaks.toml", "[extend]\nuseDefault = true\n"
        )
        cmd = self.forward_exclusions(["betterleaks", "-c", user_config, "fs", "."])
        self.assertEqual(1, cmd.count("-c"))
        self.assertEqual(
            {"path": user_config.replace("\\", "/")},
            self.read_generated_config(cmd)["extend"],
        )

    def test_exclusions_extend_the_user_config_argument(self):
        self.write_workspace_file("my.toml", "")
        cmd = self.forward_exclusions(["betterleaks", "--config=my.toml", "fs", "."])
        self.assertEqual(1, len([arg for arg in cmd if arg.startswith("--config")]))
        self.assertNotIn("-c", cmd)
        with open(cmd[cmd.index("--config") + 1], "rb") as file:
            self.assertEqual({"path": "my.toml"}, tomllib.load(file)["extend"])

    def test_exclusions_extend_the_environment_config(self):
        self.write_workspace_file("env.toml", "")
        config.set_value(self.request_id, "BETTERLEAKS_CONFIG", "env.toml")
        cmd = self.forward_exclusions(["betterleaks", "fs", "."])
        self.assertTrue(
            self.read_generated_config(cmd)["extend"]["path"].endswith("/env.toml")
        )

    def test_exclusions_not_forwarded_when_config_extends_too_much(self):
        self.write_workspace_file("base.toml", "[extend]\nuseDefault = true\n")
        user_config = self.write_workspace_file(
            ".betterleaks.toml", '[extend]\npath = "base.toml"\n'
        )
        cmd = ["betterleaks", "-c", user_config, "fs", "."]
        self.assertEqual(cmd, self.forward_exclusions(cmd))
        self.assertIn("not forwarded", "\n".join(self.linter.log_lines_pre))

    # SARIF

    def test_jsonl_report_is_converted_to_sarif(self):
        finding = {
            "rule_id": "private-key",
            "description": "Identified a Private Key",
            "confidence": "high",
            "match": {"value": "SECRET_VALUE", "full": "SECRET_VALUE"},
            "attributes": {"git.sha": "abc123"},
            "location": {
                "path": "./src/key.txt",
                "start_line": 3,
                "end_line": 3,
                "start_column": 5,
                "end_column": 16,
            },
        }
        self.linter.sarif_output_file = os.path.join(self.workspace, "out.sarif")
        report = self.write_workspace_file(
            "out.sarif.jsonl",
            json.dumps({"schema_version": "1", "finding": finding})
            + "\n"
            + json.dumps({"schema_version": "1", "scan": {"state": "complete"}})
            + '\n{"schema_ver',
        )
        sarif = self.linter.convert_output_to_sarif("").build_sarif_output()
        self.assertEqual([], sarif_schema.list_sarif_schema_errors(sarif))
        self.assertFalse(os.path.isfile(report))
        self.assertNotIn("SECRET_VALUE", json.dumps(sarif))
        results = sarif["runs"][0]["results"]
        self.assertEqual(1, len(results))
        self.assertEqual("error", results[0]["level"])
        self.assertEqual("private-key", results[0]["ruleId"])
        self.assertIn("abc123", results[0]["message"]["text"])
        physical_location = results[0]["locations"][0]["physicalLocation"]
        self.assertEqual("src/key.txt", physical_location["artifactLocation"]["uri"])
        self.assertEqual(
            {"startLine": 3, "startColumn": 5, "endLine": 3, "endColumn": 17},
            physical_location["region"],
        )

    # Go does not escape U+0085, that str.splitlines() takes for the end of a line
    def test_unicode_line_separator_does_not_hide_a_finding(self):
        finding = {"rule_id": "r", "match": {"full": "key\u0085=REDACTED"}}
        sarif = betterleaks_jsonl_to_sarif(
            json.dumps({"finding": finding}, ensure_ascii=False) + "\n"
        )
        self.assertEqual(1, len(sarif.build_sarif_output()["runs"][0]["results"]))

    def test_report_without_finding_gives_no_result(self):
        sarif = betterleaks_jsonl_to_sarif('{"scan": {"num_findings": 0}}\n')
        self.assertEqual([], sarif.build_sarif_output()["runs"][0]["results"])
