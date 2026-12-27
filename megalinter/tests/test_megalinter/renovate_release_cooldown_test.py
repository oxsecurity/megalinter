import importlib.util
import os
import unittest
import urllib.error
from unittest import mock

from megalinter import utilstest

LABELS_PATH = "/repos/owner/repo/issues/12/labels"


def load_cooldown_script():
    path = os.path.join(
        utilstest.get_root_dir(), ".automation", "renovate_release_cooldown.py"
    )
    spec = importlib.util.spec_from_file_location("renovate_release_cooldown", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cooldown_script = load_cooldown_script()


class RenovateReleaseCooldownTest(unittest.TestCase):
    def pull_request(self, *labels):
        return {
            "number": 12,
            "title": "Update image",
            "labels": [{"name": label} for label in labels],
            "user": {"login": cooldown_script.RENOVATE_LOGIN},
            "head": {"sha": "abc"},
        }

    def update_label(self, blocked, *labels, error=None):
        github = cooldown_script.GitHub("token", "owner/repo")
        with mock.patch.object(github, "request", side_effect=error) as request:
            cooldown_script.update_waiting_label(
                github, self.pull_request(*labels), blocked
            )
        return [call.args for call in request.call_args_list]

    def test_label_added_while_waiting(self):
        self.assertEqual(
            [("POST", LABELS_PATH, {"labels": ["release-cooldown"]})],
            self.update_label(True, "dependencies"),
        )

    def test_label_removed_when_ready(self):
        self.assertEqual(
            [("DELETE", f"{LABELS_PATH}/release-cooldown")],
            self.update_label(False, "dependencies", "release-cooldown"),
        )

    def test_nothing_sent_when_label_is_right(self):
        self.assertEqual([], self.update_label(True, "release-cooldown"))
        self.assertEqual([], self.update_label(False, "dependencies"))

    def test_label_error_does_not_fail_the_check(self):
        forbidden = urllib.error.HTTPError("url", 403, "Forbidden", {}, None)
        for error in (forbidden, TimeoutError()):
            with self.subTest(error=error):
                self.assertEqual(1, len(self.update_label(True, error=error)))

    def test_payload_is_sent_as_json(self):
        response = mock.MagicMock()
        response.__enter__.return_value.read.return_value = b"[]"
        with mock.patch("urllib.request.urlopen", return_value=response) as urlopen:
            cooldown_script.GitHub("token", "owner/repo").request(
                "POST", LABELS_PATH, {"labels": ["release-cooldown"]}
            )
        self.assertEqual(
            b'{"labels": ["release-cooldown"]}', urlopen.call_args.args[0].data
        )

    def run_command(self, command, blocked, *labels, conclusion="failure"):
        github = mock.Mock(repository="owner/repo")
        run = {"id": 5, "status": "completed", "conclusion": conclusion, "html_url": ""}
        pull_request = self.pull_request(*labels)
        github.get.side_effect = lambda path: (
            {"workflow_runs": [run]} if "/actions/" in path else pull_request
        )
        github.get_paginated.return_value = [pull_request]
        evaluation = cooldown_script.Evaluation(blocked, "reason", [])
        with (
            mock.patch.object(cooldown_script, "evaluate", return_value=evaluation),
            mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": ""}),
        ):
            result = command(github)
        return result, [call.args[:2] for call in github.request.call_args_list]

    def test_check_labels_the_pull_request(self):
        def check(github):
            return cooldown_script.command_check(github, 12)

        self.assertEqual((1, [("POST", LABELS_PATH)]), self.run_command(check, True))
        self.assertEqual(
            (0, [("DELETE", f"{LABELS_PATH}/release-cooldown")]),
            self.run_command(check, False, "release-cooldown"),
        )

    def test_recheck_removes_the_label_left_on_a_green_check(self):
        self.assertEqual(
            (0, [("DELETE", f"{LABELS_PATH}/release-cooldown")]),
            self.run_command(
                cooldown_script.command_recheck,
                False,
                "release-cooldown",
                conclusion="success",
            ),
        )

    def test_recheck_updates_the_label(self):
        rerun = ("POST", "/repos/owner/repo/actions/runs/5/rerun-failed-jobs")
        self.assertEqual(
            (0, [("POST", LABELS_PATH)]),
            self.run_command(cooldown_script.command_recheck, True),
        )
        self.assertEqual(
            (0, [rerun, ("DELETE", f"{LABELS_PATH}/release-cooldown")]),
            self.run_command(
                cooldown_script.command_recheck, False, "release-cooldown"
            ),
        )
