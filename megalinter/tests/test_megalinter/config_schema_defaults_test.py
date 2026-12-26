#!/usr/bin/env python3
"""
Unit tests for the default values documented in the configuration schema
"""

import ast
import glob
import json
import os
import unittest

from megalinter import config, linter_factory
from megalinter.constants import (
    DEFAULT_MARKDOWN_SUMMARY_REPORT_FILE_NAME,
    DEFAULT_SARIF_REPORT_FILE_NAME,
)

MEGALINTER_FOLDER = os.path.dirname(linter_factory.__file__)
SCHEMA_FILE = os.path.join(
    MEGALINTER_FOLDER,
    "descriptors",
    "schemas",
    "megalinter-configuration.jsonschema.json",
)
RUNNER_VARS_FILE = os.path.join(
    os.path.dirname(MEGALINTER_FOLDER),
    "mega-linter-runner",
    "lib",
    "megalinter-vars.json",
)
# Fallbacks of secondary reads, that only select a behavior when the variable is not set
NOT_DEFAULTS = {("LOG_LEVEL", "debug"), ("MEGALINTER_FLAVOR", "none")}


class ConfigSchemaDefaultsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(SCHEMA_FILE, "r", encoding="utf-8") as schema_file:
            cls.properties = json.load(schema_file)["properties"]

    def test_report_file_names(self):
        for name, expected in (
            ("LOG_FILE", "megalinter.log"),
            ("SARIF_REPORTER_FILE_NAME", DEFAULT_SARIF_REPORT_FILE_NAME),
            (
                "MARKDOWN_SUMMARY_REPORTER_FILE_NAME",
                DEFAULT_MARKDOWN_SUMMARY_REPORT_FILE_NAME,
            ),
        ):
            with self.subTest(name):
                self.assertEqual(expected, self.properties[name]["default"])

    # Variables whose default value is not in the call reading them
    def test_implicit_defaults(self):
        for name, expected in (
            ("IGNORE_GITIGNORED_FILES", True),
            ("IGNORE_GENERATED_FILES", False),
            ("VALIDATE_ALL_CODEBASE", True),
            ("MULTI_STATUS", False),
        ):
            with self.subTest(name):
                self.assertIs(expected, self.properties[name]["default"])

    def test_defaults_in_code(self):
        checked = set()
        for file, name, value in self.list_defaults_in_code():
            documented = self.properties.get(name, {}).get("default")
            # An empty default means "not set", which is false for a boolean
            if value == "" and isinstance(documented, bool):
                value = "false"
            if documented is None or value == "" or (name, value) in NOT_DEFAULTS:
                continue
            checked.add(name)
            with self.subTest(f"{name} in {file}"):
                self.assertEqual(value, str(documented).lower())
        self.assertIn("GITHUB_STATUS_REPORTER", checked)

    def list_defaults_in_code(self):
        for file in glob.glob(f"{MEGALINTER_FOLDER}/**/*.py", recursive=True):
            relative_file = os.path.relpath(file, MEGALINTER_FOLDER)
            if relative_file.startswith("tests"):
                continue
            with open(file, "r", encoding="utf-8") as source_file:
                tree = ast.parse(source_file.read())
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and ast.unparse(node.func).endswith(("config.get", "get_list"))
                    and len(node.args) == 3
                    and isinstance(node.args[1], ast.Constant)
                    and isinstance(node.args[2], ast.Constant)
                    and node.args[2].value is not None
                ):
                    yield (
                        relative_file,
                        node.args[1].value,
                        str(node.args[2].value).lower(),
                    )

    def test_runner_variables(self):
        if not os.path.isfile(RUNNER_VARS_FILE):
            self.skipTest("mega-linter-runner is not in the Docker image")
        with open(RUNNER_VARS_FILE, "r", encoding="utf-8") as vars_file:
            variables = json.load(vars_file)["variables"]
        for name, definition in self.properties.items():
            with self.subTest(name):
                self.assertEqual(
                    definition.get("default"), variables[name].get("default")
                )

    # A linter variable has its default value in the descriptor and in the schema
    def test_linter_variables(self):
        config.set_config("schema", {})
        self.addCleanup(config.delete, "schema")
        for linter in linter_factory.list_all_linters({"request_id": "schema"}):
            defaults = [
                (variable["name"], variable.get("default_value"))
                for variable in getattr(linter, "variables", None) or []
            ] + [
                (rule["variable"], rule.get("default_value"))
                for rule in linter.activation_rules
            ]
            for name, value in defaults:
                documented = self.properties.get(name, {}).get("default")
                if documented is None or value is None:
                    continue
                # A list is a comma-separated text in the descriptor
                if isinstance(documented, list):
                    documented = ",".join(documented)
                with self.subTest(name):
                    self.assertEqual(str(value).lower(), str(documented).lower())


if __name__ == "__main__":
    unittest.main()
