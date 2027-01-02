#!/usr/bin/env python3
"""
Unit tests of the JSON report: no secret of the run must be written in it, whatever its level
of detail
"""

import json
import os
import tempfile
import unittest
import uuid
from types import SimpleNamespace
from unittest import mock

from megalinter import MegaLinter, config
from megalinter.reporters.JsonReporter import JsonReporter

# The secret scanners of this repository would report the whole URLs
USER = "user:"
KEY_START = "-----BEGIN " + "PRIVATE KEY-----"
# Every value contains "canary", and nothing else of the run does
SECRETS = {
    "API_REPORTER_URL": f"https://{USER}canary-url-pass-1@api.test/loki/api/v1/push",
    "API_REPORTER_BASIC_AUTH_USERNAME": "canary-user",
    "API_REPORTER_BASIC_AUTH_PASSWORD": "canary-basic-pass-2",
    "API_REPORTER_BEARER_TOKEN": "canary-bearer-3",
    "API_REPORTER_METRICS_URL": f"https://{USER}canary-metrics-pass-4@api.test/metrics",
    "API_REPORTER_DATADOG_API_KEY": "canary-datadog-5",
    "API_REPORTER_ELASTIC_URL": f"https://{USER}canary-elastic-pass-6@elastic.test",
    "API_REPORTER_ELASTIC_API_KEY": "canary-elastic-7",
    "API_REPORTER_NEWRELIC_LICENSE_KEY": "canary-newrelic-8",
    "WEBHOOK_REPORTER_URL": "https://hooks.test/services/canary-webhook-9",
    "WEBHOOK_REPORTER_BEARER_TOKEN": "canary-webhook-bearer-10",
    "REDIS_REPORTER_HOST": "canary-redis.test",
    "GITHUB_TOKEN": "canary-github-11",
    "npm_token": "canary-npm-12",
    "HTTPS_PROXY": f"http://{USER}canary-proxy-pass-13@proxy.test:3128",
    "MY_DEPLOYMENT": "\n".join(
        [KEY_START, "canary-line-of-the-private-key", "-----END"]
    ),
}
REPORTERS = {
    "API_REPORTER": "true",
    "API_REPORTER_PROVIDER": "grafana,datadog,elastic,newrelic",
    "WEBHOOK_REPORTER": "true",
    "REDIS_REPORTER": "true",
    "JSON_REPORTER": "true",
}


class JsonReporterSecretsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.report_folder = folder.name

    def build_run(self, **variables):
        request_id = str(uuid.uuid1())
        environment = mock.patch.dict(
            os.environ, {**SECRETS, **REPORTERS, "ENABLE_LINTERS": "PYTHON_RUFF"}
        )
        environment.start()
        self.addCleanup(environment.stop)
        mega_linter = MegaLinter.Megalinter(
            {
                "cli": False,
                "request_id": request_id,
                "workspace": self.report_folder,
                "REPORT_OUTPUT_FOLDER": self.report_folder,
                "LOG_FILE": "none",
                **variables,
            }
        )
        self.addCleanup(config.delete, request_id)
        linter = mega_linter.linters[0]
        linter.is_active = True
        # What a run adds, and what somebody could add later
        linter.unsecured_env_variables = ["GITHUB_TOKEN"]
        linter._cached_subprocess_env = linter.linter_environment(
            config.build_env(request_id, True, ["GITHUB_TOKEN"])
        )
        linter.lint_command_env = {"TOKEN": "canary-command-env"}
        linter.native_toolchain = SimpleNamespace(
            path_dirs=["/tools"],
            install_dir="/tools",
            version="1.0",
            host_tool=False,
            env={"KEY": "canary-toolchain"},
        )
        linter.new_client = SimpleNamespace(password="canary-client")
        linter.new_object = {"nested": [SimpleNamespace(key="canary-object")]}
        for reporter in mega_linter.reporters + linter.reporters:
            reporter.new_attribute = "canary-reporter"
        return mega_linter, linter

    def produce(self, mega_linter):
        reporter = next(
            reporter
            for reporter in mega_linter.reporters
            if isinstance(reporter, JsonReporter)
        )
        reporter.produce_report()
        with open(
            os.path.join(self.report_folder, "mega-linter-report.json"),
            encoding="utf-8",
        ) as report_file:
            return report_file.read()

    def check_secrets(self, **variables):
        mega_linter, linter = self.build_run(**variables)
        reporter_names = {reporter.name for reporter in mega_linter.reporters}
        self.assertIn("API_REPORTER", reporter_names)
        self.assertIn("WEBHOOK_REPORTER", reporter_names)
        report = self.produce(mega_linter)
        lines = [line for line in report.splitlines() if "canary" in line]
        self.assertEqual([], lines)
        result = json.loads(report)
        self.assertEqual(
            reporter_names, {reporter["name"] for reporter in result["reporters"]}
        )
        self.assertEqual("PYTHON_RUFF", result["linters"][0]["name"])
        return mega_linter, linter, result

    def test_simple_report(self):
        self.check_secrets()

    def test_detailed_report(self):
        _, linter, result = self.check_secrets(JSON_REPORTER_OUTPUT_DETAIL="detailed")
        # Still useful to investigate
        details = result["linters"][0]
        self.assertEqual(linter.cli_lint_extra_args, details["cli_lint_extra_args"])
        self.assertEqual(linter.timeout_seconds, details["timeout_seconds"])
        self.assertEqual("1.0", details["native_toolchain"]["version"])
        self.assertEqual(["GITHUB_TOKEN"], details["unsecured_env_variables"])
        self.assertEqual(
            {reporter.name for reporter in linter.reporters},
            {reporter["name"] for reporter in details["reporters"]},
        )
        self.assertEqual(self.report_folder, result["workspace"])

    def test_debug_report(self):
        _, _, result = self.check_secrets(LOG_LEVEL="DEBUG")
        self.assertIn("timeout_seconds", result["linters"][0])

    def test_secrets_in_texts(self):
        mega_linter, linter = self.build_run(JSON_REPORTER_OUTPUT_DETAIL="detailed")
        linter.lint_command_log = ["ruff --key canary-github-11 a.py"]
        linter.files_lint_results = [
            {
                "file": "a.py",
                "stdout": "connecting to " + SECRETS["API_REPORTER_URL"],
            }
        ]
        mega_linter.pre_commands_results = [
            {"command_info": {}, "status": 0, "stdout": SECRETS["MY_DEPLOYMENT"]}
        ]
        report = self.produce(mega_linter)
        self.assertNotIn("canary", report)
        self.assertIn("ruff --key HIDDEN_BY_MEGALINTER a.py", report)

    # Nothing is copied any more: the reporters that run next use the same objects
    def test_run_is_not_modified(self):
        for detail in ("simple", "detailed"):
            mega_linter, linter = self.build_run(JSON_REPORTER_OUTPUT_DETAIL=detail)
            tips = [{"category": "timeout", "message": "Timed out"}]
            linter.tips = tips
            run_attributes = dict(vars(mega_linter))
            linter_attributes = dict(vars(linter))
            result = json.loads(self.produce(mega_linter))
            self.assertEqual("PYTHON_RUFF", result["tips"][0]["linter"])
            self.assertEqual(run_attributes, vars(mega_linter))
            self.assertEqual(linter_attributes, vars(linter))
            self.assertEqual([], mega_linter.tips)


if __name__ == "__main__":
    unittest.main()
