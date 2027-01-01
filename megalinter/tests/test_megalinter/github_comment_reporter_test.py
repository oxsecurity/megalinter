#!/usr/bin/env python3
import json
import sys
import threading
import time
import unittest
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

import github
from megalinter import config, utils
from megalinter.ci_providers import CiProviderGithubActions
from megalinter.reporters.GithubCommentReporter import GithubCommentReporter

RATE_LIMIT_MESSAGE = "API rate limit exceeded for installation."
MARKER = "<!-- megalinter: github-comment-reporter workflow='CI' jobid='lint' -->"


class FakeMaster:
    def __init__(self, request_id):
        self.request_id = request_id
        self.status = "success"
        self.return_code = 0
        self.linters = []


class FakeComment:
    def __init__(self, comment_id, body):
        self.id = comment_id
        self.body = body
        self.edited_body = None
        self.deleted = False

    def edit(self, body):
        self.body = body
        self.edited_body = body

    def delete(self):
        if self.deleted:
            raise RuntimeError("comment already deleted")
        self.deleted = True


class FakeCommentList(list):
    @property
    def reversed(self):
        return list(reversed(self))


class FakePR:
    def __init__(self, comments=None):
        self.number = 5
        self.comments = comments or []
        self.created = []
        self.next_id = max([c.id for c in self.comments] + [0]) + 1

    def is_merged(self):
        return False

    def get_issue_comments(self):
        return FakeCommentList(self.comments)

    def create_issue_comment(self, body):
        comment = FakeComment(self.next_id, body)
        self.next_id += 1
        self.comments.append(comment)
        self.created.append(comment)
        return comment


class FakeRepo:
    def __init__(self, pr):
        self.pr = pr

    def get_pull(self, number):
        return self.pr


class FakeGithubModule:
    GithubException = type("GithubException", (Exception,), {})

    def __init__(self, repo):
        self.repo = repo

    def Github(self, **kwargs):
        return self

    def get_repo(self, slug):
        return self.repo


class FakeGithubApi(BaseHTTPRequestHandler):
    def answer(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.server.requests_count += 1
        status, message = self.server.answers.pop(0)
        body = json.dumps({"message": message}).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        if status == 403:
            self.send_header("X-RateLimit-Remaining", "0")
            self.send_header("X-RateLimit-Reset", str(int(time.time()) + 3600))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = do_PATCH = answer

    def log_message(self, format, *args):
        pass


class GithubCommentReporterTest(unittest.TestCase):
    def setUp(self):
        self.request_id = str(uuid.uuid1())
        config.init_config(self.request_id)
        stale_keys = [
            key
            for key in config.copy(self.request_id)
            if key.startswith("GITHUB_") or key in ("PAT", "CI_ACTION_RUN_URL")
        ]
        for key in stale_keys:
            config.delete(self.request_id, key)
        config.set_value(self.request_id, "GITHUB_REPOSITORY", "org/repo")
        config.set_value(self.request_id, "GITHUB_TOKEN", "tok")
        config.set_value(self.request_id, "GITHUB_SHA", "abcdef")
        config.set_value(self.request_id, "GITHUB_REF", "refs/pull/5/merge")
        config.set_value(self.request_id, "GITHUB_RUN_ID", "42")
        config.set_value(self.request_id, "GITHUB_WORKFLOW", "CI")
        config.set_value(self.request_id, "GITHUB_JOB", "lint")
        summary_patch = mock.patch(
            "megalinter.reporters.GithubCommentReporter.build_markdown_summary",
            side_effect=lambda reporter, url: "## Summary",
        )
        summary_patch.start()
        self.addCleanup(summary_patch.stop)

    def tearDown(self):
        config.delete(self.request_id)

    def build_reporter(self):
        return GithubCommentReporter(
            {"master": FakeMaster(self.request_id), "report_folder": "."}
        )

    def run_report(self, pr):
        fake_github = FakeGithubModule(FakeRepo(pr))
        with mock.patch.dict(sys.modules, {"github": fake_github}):
            self.build_reporter().produce_report()

    def test_creates_comment_when_none_exists(self):
        pr = FakePR()
        self.run_report(pr)
        self.assertEqual(1, len(pr.created))
        self.assertEqual(1, len(pr.comments))
        self.assertIn(MARKER, pr.comments[0].body)
        self.assertIn("## Summary", pr.comments[0].body)

    def test_edits_oldest_comment_and_deletes_duplicates(self):
        old = FakeComment(1, f"old summary\n{MARKER}")
        dup = FakeComment(2, f"newer summary\n{MARKER}")
        other = FakeComment(3, "human comment")
        pr = FakePR(comments=[old, dup, other])
        self.run_report(pr)
        self.assertEqual([], pr.created)
        self.assertIsNotNone(old.edited_body)
        self.assertTrue(dup.deleted)
        self.assertFalse(other.deleted)
        self.assertIn("## Summary", old.body)

    def test_deletes_duplicate_created_by_concurrent_run(self):
        older = FakeComment(0, f"other run\n{MARKER}")
        pr = FakePR()
        original_create = pr.create_issue_comment

        def create_then_insert(body):
            comment = original_create(body)
            # Simulate another run that created its comment just before ours
            pr.comments.insert(0, older)
            return comment

        pr.create_issue_comment = create_then_insert
        self.run_report(pr)
        self.assertEqual(1, len(pr.created))
        self.assertTrue(pr.created[0].deleted)
        self.assertFalse(older.deleted)
        self.assertEqual([older], [c for c in pr.comments if not c.deleted])

    def test_duplicate_delete_failure_is_ignored(self):
        old = FakeComment(1, f"old\n{MARKER}")
        dup = FakeComment(2, f"dup\n{MARKER}")

        def fail():
            raise RuntimeError("not found")

        dup.delete = fail
        pr = FakePR(comments=[old, dup])
        self.run_report(pr)
        self.assertIsNotNone(old.edited_body)
        self.assertFalse(old.deleted)

    def start_github_api(self, answers):
        server = HTTPServer(("127.0.0.1", 0), FakeGithubApi)
        server.answers = answers
        server.requests_count = 0
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        api_url = f"http://127.0.0.1:{server.server_port}"
        config.set_value(self.request_id, "GITHUB_API_URL", api_url)
        sleep_patch = mock.patch("urllib3.util.retry.time.sleep")
        self.sleep = sleep_patch.start()
        self.addCleanup(sleep_patch.stop)
        return server

    def assert_rate_limit_not_awaited(self, server, logs):
        self.assertEqual(1, server.requests_count)
        self.sleep.assert_not_called()
        self.assertIn("API rate limit exceeded", "\n".join(logs.output))

    def test_rate_limit_does_not_block_the_run(self):
        server = self.start_github_api([(403, RATE_LIMIT_MESSAGE)] * 2)
        with self.assertLogs(level="WARNING") as logs:
            self.build_reporter().produce_report()
        self.assert_rate_limit_not_awaited(server, logs)

    def test_rate_limit_does_not_block_the_labels(self):
        server = self.start_github_api([(403, RATE_LIMIT_MESSAGE)] * 2)
        provider = CiProviderGithubActions(self.request_id)
        with self.assertLogs(level="WARNING") as logs:
            self.assertIsNone(provider.get_pr_labels())
        self.assert_rate_limit_not_awaited(server, logs)

    def test_server_error_is_retried(self):
        for method in ["GET", "POST", "PATCH"]:
            with self.subTest(method=method):
                server = self.start_github_api([(502, "Bad Gateway"), (200, "ok")])
                api = github.Github(
                    base_url=config.get(self.request_id, "GITHUB_API_URL"),
                    retry=utils.build_github_retry(),
                )
                api.requester.requestJsonAndCheck(method, "/comments", input={})
                self.assertEqual(2, server.requests_count)

    def test_permissions_are_suggested_only_when_they_can_help(self):
        for error, suggested in [
            ("Resource not accessible by integration", True),
            ("You have exceeded a secondary rate limit", False),
        ]:
            with self.subTest(error=error):
                pr = FakePR()
                pr.create_issue_comment = mock.Mock(
                    side_effect=FakeGithubModule.GithubException(error)
                )
                with self.assertLogs(level="WARNING") as logs:
                    self.run_report(pr)
                output = "\n".join(logs.output)
                self.assertIn(error, output)
                self.assertEqual(suggested, "pull-requests: write" in output)
