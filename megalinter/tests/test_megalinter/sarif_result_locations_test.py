#!/usr/bin/env python3
"""
Unit tests of the location given to the SARIF results that have none: GitHub code
scanning rejects the whole upload as soon as one result has no location
"""

import os
import tempfile
import unittest
import uuid
from types import SimpleNamespace

from megalinter import config
from megalinter.utils_sarif import add_missing_result_locations, fix_sarif


def write_file(folder, relative_path):
    path = os.path.join(folder, *relative_path.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as file:
        file.write("x\n")
    return path


def whole_output_result(**extra):
    return {
        "level": "error",
        "message": {"text": "Failed to install plugins: API rate limit exceeded"},
        "ruleId": "tflint",
        **extra,
    }


def located_result(uri="main.tf"):
    return {
        "message": {"text": "finding"},
        "locations": [
            {
                "physicalLocation": {
                    "artifactLocation": {"uri": uri},
                    "region": {"startLine": 4},
                }
            }
        ],
    }


def first_uri(result):
    return result["locations"][0]["physicalLocation"]["artifactLocation"]["uri"]


class SarifResultLocationsTest(unittest.TestCase):
    def setUp(self):
        self.request_id = str(uuid.uuid1())
        config.set_config(self.request_id, {})
        self.temp_dir = tempfile.TemporaryDirectory()
        self.workspace = self.temp_dir.name

    def tearDown(self):
        config.delete(self.request_id)
        self.temp_dir.cleanup()

    def linter(self, config_file=None, files=None):
        return SimpleNamespace(
            name="TERRAFORM_TFLINT",
            request_id=self.request_id,
            workspace=self.workspace,
            config_file=config_file,
            files=files or [],
        )

    def test_located_at_the_linter_config_file_of_the_workspace(self):
        config_file = write_file(self.workspace, "config/.tflint.hcl")
        write_file(self.workspace, ".mega-linter.yml")
        run = {"results": [whole_output_result()]}
        add_missing_result_locations(run, self.linter(config_file=config_file))
        location = run["results"][0]["locations"][0]["physicalLocation"]
        self.assertEqual(location["artifactLocation"]["uri"], "config/.tflint.hcl")
        self.assertEqual(location["region"], {"startLine": 1})
        self.assertEqual(
            run["results"][0]["message"]["text"],
            "Failed to install plugins: API rate limit exceeded",
        )

    def test_config_file_outside_the_workspace_falls_back_to_megalinter_config(self):
        with tempfile.TemporaryDirectory() as other_folder:
            default_config = write_file(other_folder, ".tflint.hcl")
            write_file(self.workspace, ".config/.mega-linter.yml")
            run = {"results": [whole_output_result(locations=[])]}
            add_missing_result_locations(run, self.linter(config_file=default_config))
        self.assertEqual(first_uri(run["results"][0]), ".config/.mega-linter.yml")

    def test_megalinter_config_variable(self):
        write_file(self.workspace, ".mega-linter.yml")
        write_file(self.workspace, "ci/megalinter-ci.yml")
        config.set_value(self.request_id, "MEGALINTER_CONFIG", "ci/megalinter-ci.yml")
        run = {"results": [whole_output_result()]}
        add_missing_result_locations(run, self.linter())
        self.assertEqual(first_uri(run["results"][0]), "ci/megalinter-ci.yml")

    def test_first_analyzed_file_when_there_is_no_config(self):
        analyzed_file = write_file(self.workspace, "modules/net/main.tf")
        run = {"results": [whole_output_result()]}
        add_missing_result_locations(
            run, self.linter(files=[analyzed_file, "other.tf"])
        )
        self.assertEqual(first_uri(run["results"][0]), "modules/net/main.tf")

    def test_relative_analyzed_file(self):
        write_file(self.workspace, "main.tf")
        run = {"results": [whole_output_result()]}
        add_missing_result_locations(run, self.linter(files=["main.tf"]))
        self.assertEqual(first_uri(run["results"][0]), "main.tf")

    def test_dropped_with_a_warning_when_no_file_can_hold_it(self):
        run = {"results": [located_result(), whole_output_result()]}
        with self.assertLogs(level="WARNING") as logs:
            add_missing_result_locations(
                run, self.linter(config_file="/nowhere/.tflint.hcl")
            )
        self.assertEqual(run["results"], [located_result()])
        self.assertIn("TERRAFORM_TFLINT", logs.output[0])

    def test_logical_location_only_gets_a_physical_location_first(self):
        write_file(self.workspace, ".mega-linter.yml")
        logical = {"logicalLocations": [{"name": "module"}]}
        run = {"results": [whole_output_result(locations=[logical])]}
        add_missing_result_locations(run, self.linter())
        locations = run["results"][0]["locations"]
        self.assertEqual(first_uri(run["results"][0]), ".mega-linter.yml")
        self.assertEqual(locations[1], logical)

    def test_located_results_are_unchanged(self):
        run = {"results": [located_result()]}
        add_missing_result_locations(run, self.linter())
        self.assertEqual(run["results"], [located_result()])

    def test_fix_sarif_locates_the_whole_output_result(self):
        write_file(self.workspace, ".mega-linter.yml")
        linter = self.linter()
        linter.descriptor_id = "TERRAFORM"
        linter.linter_name = "tflint"
        linter.master = SimpleNamespace(megalinter_flavor="none")
        linter.get_linter_version = lambda: "0.55.0"
        sarif = {
            "runs": [
                {
                    "tool": {"driver": {"name": "tflint"}},
                    "results": [whole_output_result()],
                }
            ]
        }
        fixed = fix_sarif(sarif, linter)
        self.assertEqual(first_uri(fixed["runs"][0]["results"][0]), ".mega-linter.yml")


if __name__ == "__main__":
    unittest.main()
