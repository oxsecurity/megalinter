#!/usr/bin/env python3
"""
Unit tests: in server mode, the arguments of the linters are chosen by the server
"""

import glob
import json
import os
import re
import tempfile
import unittest
import uuid
from unittest import mock

import yaml
from megalinter import config, utils
from megalinter.MegaLinter import Megalinter

MODES = ("MEGALINTER_NATIVE", "MEGALINTER_SERVER", "NATIVE_TRUST_REPO_COMMANDS")
SERVER = {"MEGALINTER_SERVER": "true"}
# Only ignored in server mode
LINTER_OPTIONS = {
    "PYTHON_RUFF_ARGUMENTS": "--preview",
    "PYTHON_RUFF_COMMAND_REMOVE_ARGUMENTS": ["check"],
    "TERRAFORM_TOFU_VALIDATE_INIT_ARGUMENTS": ["-upgrade"],
    "REPOSITORY_SEMGREP_RULESETS": ["p/default"],
    "REPOSITORY_TRIVY_DB_REPOSITORIES": ["example.test/db"],
    "REPOSITORY_BETTERLEAKS_PR_SOURCE_SHA": "abcdef",
    "VARIABLE_OF_A_TOOL": "value",
    # Same suffixes as variables of MegaLinter
    "TOOL_CONFIG_FILE": "tool.toml",
    "TOOL_IGNORE_FILE": ".customignore",
}
ALLOWED_SETTINGS = {
    "DISABLE_LINTERS": ["PYTHON_BLACK"],
    "FILTER_REGEX_EXCLUDE": "docs/",
    "PYTHON_RUFF_CONFIG_FILE": "custom.toml",
    "PYTHON_RUFF_IGNORE_FILE": ".customignore",
    "PYTHON_RUFF_DISABLE_ERRORS": True,
    "PYTHON_RUFF_CLI_LINT_MODE": "project",
    "VALIDATE_PYTHON_BLACK": False,
    # Read by MegaLinter, but not in the JSON schema of its configuration
    "PYTHON_CONFIG_FILE": "custom.toml",
    "PYTHON_DISABLE_ERRORS": True,
    "PYTHON_IGNORE_FILE": ".customignore",
    "PYTHON_RULES_PATH": "rules",
    "JSON_REPORTER_FILE_NAME": "report.json",
    "SARIF_REPORTER_NORMALIZE_LINTERS_OUTPUT": False,
    "TAP_REPORTER_OUTPUT_DETAIL": "detailed",
}
# Every other variable of a linter was read: it chooses files, severities, a mode among the
# ones of the descriptor, durations, or a value checked before it is used
ALLOWED_VARIABLES = re.compile(
    r"_(FILTER_REGEX_(EXCLUDE|INCLUDE)|DISABLE_ERRORS(_IF_LESS_THAN)?|CLI_LINT_MODE"
    r"|TIMEOUT_SECONDS|FILE_EXTENSIONS|FILE_NAMES_REGEX|CONFIG_FILE|FILE_NAME|RULES_PATH"
    r"|FORWARD_EXCLUDED_DIRECTORIES|DIRECTORY|DEFAULT_STYLE|ANALYZE_FILE_NAMES"
    r"|PR_COMMITS_SCAN|DB_RETRY_(ATTEMPTS|INITIAL_DELAY|MAX_DELAY)|OUTPUT_ENCODING"
    r"|AUTOFORMAT|INDENT|RULESETS_TYPE)$|^ERROR_ON_MISSING_EXEC_BIT$"
)
# Kept in the configuration, but never run (pre_post_factory.run_commands)
COMMAND_VARIABLES = re.compile(r"_(PRE|POST)_COMMANDS$")


class ServerLinterOptionsTest(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.workspace = os.path.realpath(workspace.name)
        self.ignored_settings = []

    def environment(self, variables):
        env = {k: v for k, v in os.environ.items() if k not in MODES}
        self.addCleanup(config.refresh_env_snapshot)
        return mock.patch.dict(os.environ, {**env, **variables}, clear=True)

    def write(self, settings, name=".mega-linter.yml"):
        with open(os.path.join(self.workspace, name), "w", encoding="utf-8") as file:
            json.dump(settings, file)  # JSON is valid YAML

    def load(self, settings, environment, params=None):
        self.write(settings)
        request_id = str(uuid.uuid1())
        with self.environment(environment):
            config.init_config(
                request_id, self.workspace, params or {}, self.ignored_settings
            )
        self.addCleanup(config.delete, request_id)
        return request_id

    def list_kept(self, settings, environment):
        loaded = config.get_config(self.load(settings, environment))
        return {key: loaded[key] for key in settings if key in loaded}

    def test_only_allowed_settings_are_used(self):
        with self.assertLogs() as logs:
            kept = self.list_kept({**LINTER_OPTIONS, **ALLOWED_SETTINGS}, SERVER)
        self.assertEqual(kept, ALLOWED_SETTINGS)
        names = sorted(LINTER_OPTIONS)
        self.assertEqual(self.ignored_settings, [{"key": name} for name in names])
        self.assertIn(f"[server] {', '.join(names)} ignored", logs.output[-1])
        self.assertIn("NATIVE_TRUST_REPO_COMMANDS=true", logs.output[-1])

    def test_settings_of_an_extended_file_are_ignored_too(self):
        self.write(LINTER_OPTIONS, "base.yml")
        request_id = self.load({"EXTENDS": "base.yml"}, SERVER)
        for name in LINTER_OPTIONS:
            self.assertFalse(config.exists(request_id, name))

    def test_linters_do_not_receive_unknown_variables(self):
        request_id = self.load({"VARIABLE_OF_A_TOOL": "value"}, SERVER)
        self.assertNotIn("VARIABLE_OF_A_TOOL", config.build_env(request_id))

    def test_settings_of_the_server_are_used(self):
        request_id = self.load(
            {"PYTHON_RUFF_ARGUMENTS": "--other", "PYTHON_BLACK_ARGUMENTS": "--other"},
            {**SERVER, "PYTHON_RUFF_ARGUMENTS": "--preview", "TOOL_OPTION": "a"},
            {"PYTHON_BLACK_ARGUMENTS": "--fast"},
        )
        self.assertEqual(config.get(request_id, "PYTHON_RUFF_ARGUMENTS"), "--preview")
        self.assertEqual(config.get(request_id, "PYTHON_BLACK_ARGUMENTS"), "--fast")
        self.assertEqual(config.build_env(request_id)["TOOL_OPTION"], "a")
        self.assertEqual(self.ignored_settings, [])

    # CI, local runs with Docker, native mode, and a server that trusts the analyzed files
    def test_other_runs_use_every_setting(self):
        settings = {**LINTER_OPTIONS, **ALLOWED_SETTINGS}
        for environment in (
            {},
            {"MEGALINTER_NATIVE": "true"},
            {**SERVER, "NATIVE_TRUST_REPO_COMMANDS": "true"},
        ):
            with self.subTest(environment=environment), self.assertNoLogs():
                self.assertEqual(self.list_kept(settings, environment), settings)
        self.assertEqual(self.ignored_settings, [])

    # A new variable of a linter must be ignored by the server, or added here once checked
    def test_every_linter_variable_was_reviewed(self):
        names = set()
        for file in glob.glob(f"{utils.get_descriptor_dir()}/**/*.yml", recursive=True):
            with open(file, encoding="utf-8") as stream:
                descriptor = yaml.safe_load(stream)
            for linter in descriptor.get("linters", [descriptor]):
                names |= {item["name"] for item in linter.get("variables", [])}
                key = linter.get("linter_name", "").upper().replace("-", "_")
                key = linter.get("name", f"{descriptor.get('descriptor_id')}_{key}")
                names |= {
                    name
                    for name in config.list_schema_variables()
                    if name.startswith(f"{key}_")
                }
        settings = dict.fromkeys(names, "value")
        kept = self.list_kept(settings, SERVER)
        self.assertGreater(len(kept), 1000)
        self.assertEqual(
            [
                name
                for name in sorted(kept)
                if not ALLOWED_VARIABLES.search(name)
                and not COMMAND_VARIABLES.search(name)
            ],
            [],
        )
        self.assertEqual([name for name in kept if name.endswith("_ARGUMENTS")], [])

    def test_command_line_of_a_linter(self):
        with open(os.path.join(self.workspace, "a.py"), "w", encoding="utf-8"):
            pass
        self.write({"PYTHON_RUFF_ARGUMENTS": "--preview"})
        commands = {}
        for mode, environment in (("ci", {}), ("server", SERVER)):
            with self.environment(environment):
                mega_linter = Megalinter(
                    {
                        "request_id": str(uuid.uuid1()),
                        "workspace": self.workspace,
                        "ENABLE_LINTERS": "PYTHON_RUFF",
                        "REPORT_OUTPUT_FOLDER": "none",
                    }
                )
                self.addCleanup(config.delete, mega_linter.request_id)
                mega_linter.collect_files()
                commands[mode] = mega_linter.linters[0].build_lint_command()
        self.assertIn("--preview", commands["ci"])
        self.assertEqual(
            commands["server"], [arg for arg in commands["ci"] if arg != "--preview"]
        )


if __name__ == "__main__":
    unittest.main()
