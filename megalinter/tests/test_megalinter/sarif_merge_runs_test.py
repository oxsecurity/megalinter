#!/usr/bin/env python3
"""
Unit tests of the combined SARIF report: one run per linter would exceed the 25 runs
GitHub code scanning accepts in one upload, so the runs are merged into one
"""

import unittest

from megalinter.utils_sarif import merge_linter_runs

DRIVER = {
    "name": "MegaLinter",
    "informationUri": "https://megalinter.io",
    "version": "1",
}


def linter_run(name, rules, results, artifacts=None):
    run = {
        "tool": {"driver": {"name": name, "version": "2.0", "rules": rules}},
        "results": results,
    }
    if artifacts is not None:
        run["artifacts"] = artifacts
    return run


class SarifMergeRunsTest(unittest.TestCase):
    def test_runs_of_many_linters_become_one_run(self):
        runs = [
            (f"LINTER_{index}", linter_run(f"tool{index}", [], []))
            for index in range(44)
        ]
        merged = merge_linter_runs(runs, DRIVER)
        self.assertEqual(merged["tool"]["driver"]["name"], "MegaLinter")
        self.assertEqual(len(merged["properties"]["megalinterLinters"]), 44)
        self.assertEqual(merged["results"], [])

    def test_rule_ids_and_indexes_follow_their_linter(self):
        bandit = linter_run(
            "Bandit",
            [{"id": "B311"}, {"id": "B324"}],
            [{"ruleId": "B324", "ruleIndex": 1, "message": {"text": "md5"}}],
        )
        tflint = linter_run(
            "tflint",
            [{"id": "terraform_unused_declarations"}],
            [{"ruleIndex": 0, "message": {"text": "unused"}}],
        )
        merged = merge_linter_runs(
            [("PYTHON_BANDIT", bandit), ("TERRAFORM_TFLINT", tflint)], DRIVER
        )
        rules = merged["tool"]["driver"]["rules"]
        self.assertEqual(
            [rule["id"] for rule in rules],
            [
                "PYTHON_BANDIT/B311",
                "PYTHON_BANDIT/B324",
                "TERRAFORM_TFLINT/terraform_unused_declarations",
            ],
        )
        bandit_result, tflint_result = merged["results"]
        self.assertEqual(bandit_result["ruleId"], "PYTHON_BANDIT/B324")
        self.assertEqual(rules[bandit_result["ruleIndex"]]["id"], "PYTHON_BANDIT/B324")
        self.assertEqual(
            tflint_result["ruleId"], "TERRAFORM_TFLINT/terraform_unused_declarations"
        )
        self.assertEqual(tflint_result["ruleIndex"], 2)

    def test_result_without_rule_is_named_after_its_linter(self):
        merged = merge_linter_runs(
            [("SPELL_CSPELL", linter_run("cspell", [], [{"message": {"text": "x"}}]))],
            DRIVER,
        )
        self.assertEqual(merged["results"][0]["ruleId"], "SPELL_CSPELL")
        self.assertNotIn("ruleIndex", merged["results"][0])

    def test_artifact_indexes_are_replaced_by_their_uri(self):
        run = linter_run(
            "checkov",
            [],
            [
                {
                    "ruleId": "CKV_AWS_20",
                    "locations": [
                        {"physicalLocation": {"artifactLocation": {"index": 1}}}
                    ],
                }
            ],
            artifacts=[
                {"location": {"uri": "a.tf"}},
                {"location": {"uri": "infra/main.tf"}},
            ],
        )
        merged = merge_linter_runs([("REPOSITORY_CHECKOV", run)], DRIVER)
        artifact_location = merged["results"][0]["locations"][0]["physicalLocation"][
            "artifactLocation"
        ]
        self.assertEqual(artifact_location, {"uri": "infra/main.tf"})
        self.assertNotIn("artifacts", merged)
