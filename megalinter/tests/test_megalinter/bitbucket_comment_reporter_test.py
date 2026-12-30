#!/usr/bin/env python3
import sys
import unittest
import uuid
from unittest import mock

from megalinter import config
from megalinter.reporters.BitbucketCommentReporter import BitbucketCommentReporter

MARKER = "<!-- megalinter: bitbucket-comment-reporter repo='org/repo' -->"
PR_URL = "https://api.bitbucket.org/2.0/repositories/org/repo/pullrequests/5"
COMMENTS_URL = f"{PR_URL}/comments"
FIRST_PAGE = f"{COMMENTS_URL}?pagelen=100"
SECOND_PAGE = f"{FIRST_PAGE}&page=2"


class FakeMaster:
    def __init__(self, request_id):
        self.request_id = request_id
        self.status = "success"
        self.return_code = 0
        self.linters = []


class FakeResponse:
    def __init__(self, payload=None, status_code=200):
        self.payload = payload or {}
        self.status_code = status_code

    def json(self):
        return self.payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"{self.status_code} Client Error")


class FakeRequests:
    def __init__(self, pages, write_status=200):
        self.pages = {PR_URL: FakeResponse({"state": "OPEN"}), **pages}
        self.write_status = write_status
        self.writes = []

    def get(self, url, headers=None, timeout=None):
        return self.pages[url]

    def put(self, url, headers=None, json=None, timeout=None):
        self.writes.append(("PUT", url))
        return FakeResponse(status_code=self.write_status)

    def post(self, url, headers=None, json=None, timeout=None):
        self.writes.append(("POST", url))
        return FakeResponse(status_code=self.write_status)


def comments_page(*bodies, next_url=None):
    page = {
        "values": [
            {"id": index, "content": {"raw": body}}
            for index, body in enumerate(bodies, start=1)
        ]
    }
    if next_url:
        page["next"] = next_url
    return FakeResponse(page)


class BitbucketCommentReporterTest(unittest.TestCase):
    def setUp(self):
        self.request_id = str(uuid.uuid1())
        config.init_config(self.request_id)
        config.set_value(self.request_id, "BITBUCKET_REPO_FULL_NAME", "org/repo")
        config.set_value(self.request_id, "BITBUCKET_REPO_ACCESS_TOKEN", "tok")
        config.set_value(self.request_id, "BITBUCKET_PR_ID", "5")
        config.set_value(self.request_id, "BITBUCKET_BUILD_NUMBER", "42")
        config.set_value(self.request_id, "BITBUCKET_STEP_UUID", "{step}")
        config.set_value(
            self.request_id,
            "BITBUCKET_GIT_HTTP_ORIGIN",
            "https://bitbucket.org/org/repo",
        )
        summary_patch = mock.patch(
            "megalinter.reporters.BitbucketCommentReporter.build_markdown_summary",
            side_effect=lambda reporter, url: "## Summary",
        )
        summary_patch.start()
        self.addCleanup(summary_patch.stop)

    def tearDown(self):
        config.delete(self.request_id)

    def run_report(self, fake_requests):
        reporter = BitbucketCommentReporter(
            {"master": FakeMaster(self.request_id), "report_folder": "."}
        )
        with (
            mock.patch.dict(sys.modules, {"requests": fake_requests}),
            self.assertLogs(level="INFO") as logs,
        ):
            reporter.produce_report()
        return "\n".join(logs.output)

    def test_creates_comment_when_none_exists(self):
        fake_requests = FakeRequests({FIRST_PAGE: comments_page("human comment")})
        logs = self.run_report(fake_requests)
        self.assertEqual([("POST", COMMENTS_URL)], fake_requests.writes)
        self.assertIn("PR comment summary added", logs)

    def test_updates_comment_found_on_the_second_page(self):
        fake_requests = FakeRequests(
            {
                FIRST_PAGE: comments_page("human comment", next_url=SECOND_PAGE),
                SECOND_PAGE: comments_page("human comment", f"old\n{MARKER}"),
            }
        )
        logs = self.run_report(fake_requests)
        self.assertEqual([("PUT", f"{COMMENTS_URL}/2")], fake_requests.writes)
        self.assertIn("Updated existing comment summary", logs)

    def test_posts_nothing_when_comments_can_not_be_listed(self):
        fake_requests = FakeRequests({FIRST_PAGE: FakeResponse(status_code=403)})
        logs = self.run_report(fake_requests)
        self.assertEqual([], fake_requests.writes)
        self.assertIn("Unable to fetch existing comments", logs)

    def test_reports_a_refused_comment(self):
        for body in ("human comment", MARKER):
            with self.subTest(body=body):
                fake_requests = FakeRequests(
                    {FIRST_PAGE: comments_page(body)}, write_status=403
                )
                logs = self.run_report(fake_requests)
                self.assertEqual(1, len(fake_requests.writes))
                self.assertIn("BITBUCKET_REPO_ACCESS_TOKEN", logs)
                self.assertNotIn("PR comment summary added", logs)
                self.assertNotIn("Updated existing comment summary", logs)
