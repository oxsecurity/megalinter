#!/usr/bin/env python3
"""
Unit tests for the default values documented in the configuration schema
"""

import json
import os
import unittest

from megalinter import config, linter_factory
from megalinter.constants import (
    DEFAULT_MARKDOWN_SUMMARY_REPORT_FILE_NAME,
    DEFAULT_SARIF_REPORT_FILE_NAME,
)

SCHEMA_FILE = os.path.join(
    os.path.dirname(linter_factory.__file__),
    "descriptors",
    "schemas",
    "megalinter-configuration.jsonschema.json",
)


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

    # A linter variable has its default value in the descriptor and in the schema
    def test_linter_variables(self):
        config.set_config("schema", {})
        self.addCleanup(config.delete, "schema")
        for linter in linter_factory.list_all_linters({"request_id": "schema"}):
            for variable in getattr(linter, "variables", None) or []:
                documented = self.properties.get(variable["name"], {}).get("default")
                if documented in (None, "") or "default_value" not in variable:
                    continue
                with self.subTest(variable["name"]):
                    self.assertEqual(
                        str(variable["default_value"]).lower(), str(documented).lower()
                    )


if __name__ == "__main__":
    unittest.main()
