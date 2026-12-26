#!/usr/bin/env python3
# The reporters calling a server: a refused, wrong or missing answer never stops the run
import ast
import glob
import os
import sys
import unittest
import uuid
from unittest import mock

from megalinter import config
from megalinter.constants import NETWORK_TIMEOUT_SECONDS
from megalinter.MegaLinter import Megalinter
from megalinter.reporters.AzureCommentReporter import AzureCommentReporter
from megalinter.reporters.GitlabCommentReporter import GitlabCommentReporter

MEGALINTER_DIR = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
AZURE_CONFIG = {
    "SYSTEM_COLLECTIONURI": "https://azure.example.test/org/",
    "SYSTEM_TEAMPROJECT": "project",
    "SYSTEM_ACCESSTOKEN": "fake",
    "SYSTEM_PULLREQUEST_PULLREQUESTID": "5",
    "BUILD_REPOSITORY_ID": "repository",
}
GITLAB_CONFIG = {
    "CI_JOB_TOKEN": "",
    "GITLAB_ACCESS_TOKEN_MEGALINTER": "fake-gitlab-token",
    "GITLAB_CUSTOM_CERTIFICATE": "",
    "CI_PROJECT_ID": "1",
    "CI_PROJECT_NAME": "project",
    "CI_MERGE_REQUEST_ID": "5",
}
NETWORK_CALLS = {
    *("requests.get", "requests.post", "requests.put", "requests.patch"),
    *("requests.delete", "gitlab.Gitlab", "smtplib.SMTP_SSL"),
}


class FakeMaster:
    def __init__(self, request_id):
        self.request_id = request_id
        self.status = "success"
        self.return_code = 0
        self.linters = []


class NetworkReportersTest(unittest.TestCase):
    def build_reporter(self, reporter_class, values):
        request_id = str(uuid.uuid1())
        config.set_config(request_id, values)
        self.addCleanup(config.delete, request_id)
        module = sys.modules[reporter_class.__module__]
        summary = mock.patch.object(module, "build_markdown_summary", return_value="")
        summary.start()
        self.addCleanup(summary.stop)
        return reporter_class({"master": FakeMaster(request_id), "report_folder": ""})

    def test_azure_refusal_explains_the_permission(self):
        reporter = self.build_reporter(AzureCommentReporter, AZURE_CONFIG)
        response = mock.Mock(status_code=403)
        response.raise_for_status.side_effect = RuntimeError("403 Client Error")
        fake_requests = mock.Mock()
        fake_requests.get.return_value = response
        with (
            mock.patch.dict(sys.modules, {"requests": fake_requests}),
            self.assertLogs(level="WARNING") as logs,
        ):
            reporter.produce_report()
        self.assertIn("Contribute to pull requests", "\n".join(logs.output))
        self.assertIn("403 Client Error", "\n".join(logs.output))
        fake_requests.post.assert_not_called()

    def test_gitlab_token_is_not_logged(self):
        reporter = self.build_reporter(GitlabCommentReporter, GITLAB_CONFIG)
        with (
            mock.patch("gitlab.Gitlab") as connection,
            self.assertLogs(level="DEBUG") as logs,
        ):
            reporter.produce_report()
        self.assertEqual("fake-gitlab-token", connection.call_args[1]["private_token"])
        self.assertNotIn("fake-gitlab-token", "\n".join(logs.output))

    def test_a_failing_reporter_does_not_stop_the_run(self):
        reporter = mock.Mock()
        reporter.name = "FAILING"
        reporter.produce_report.side_effect = RuntimeError("no answer")
        with self.assertLogs(level="ERROR") as logs:
            Megalinter.produce_reporter_report(reporter)
        self.assertIn("FAILING", logs.output[0])

    # A server accepting the connection and never answering would block the job for hours
    def test_every_network_call_has_a_timeout(self):
        without_timeout = []
        pattern = os.path.join(MEGALINTER_DIR, "**", "*.py")
        for path in glob.glob(pattern, recursive=True):
            if f"{os.sep}tests{os.sep}" in path:
                continue
            with open(path, encoding="utf-8") as file:
                tree = ast.parse(file.read())
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and ast.unparse(node.func) in NETWORK_CALLS
                    and "timeout" not in [keyword.arg for keyword in node.keywords]
                ):
                    without_timeout.append(f"{os.path.basename(path)}:{node.lineno}")
        self.assertEqual([], without_timeout)
        self.assertGreater(NETWORK_TIMEOUT_SECONDS, 0)
