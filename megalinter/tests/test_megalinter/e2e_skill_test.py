#!/usr/bin/env python3
# Rules of the e2e skill (.claude/skills/e2e) that decide what is a regression, and which
# GitHub repositories the driver can rename and archive. No network, no linter
import importlib
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime
from unittest import mock

from megalinter import utilstest

SKILL_DIR = os.path.join(utilstest.get_root_dir(), ".claude", "skills", "e2e")
SCRIPTS_DIR = os.path.join(SKILL_DIR, "scripts")


@unittest.skipUnless(os.path.isdir(SCRIPTS_DIR), "the skill is not in this checkout")
class E2eSkillTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, SCRIPTS_DIR)
        cls.addClassCleanup(sys.path.remove, SCRIPTS_DIR)
        cls.e2e = importlib.import_module("e2e")
        cls.results = importlib.import_module("results")

    def test_regression_needs_relative_and_absolute_increase(self):
        compare = self.results.compare
        self.assertEqual("OK", compare(110, 100, "MB"))
        self.assertEqual("WARN", compare(1080, 1000, "MB"))
        self.assertEqual("FAIL", compare(1200, 1000, "MB"))
        self.assertEqual("OK", compare(2, 1, "s"))
        self.assertEqual("FAIL", compare(20, 10, "s"))
        self.assertEqual("OK", compare(5, 10, "s"))

    def test_durations_against_past_runs_only_warn(self):
        metric = {"value": 20, "unit": "s"}
        self.assertEqual("WARN", self.results.metric_status("docker-run", metric, 10))
        metric["reference"] = 10
        self.assertEqual("FAIL", self.results.metric_status("docker-run", metric, None))
        self.assertEqual("WARN", self.results.metric_status("pull", metric, None))

    def test_image_size_regression_fails(self):
        metric = {"value": 1200, "reference": 1000, "unit": "MB"}
        status = self.results.metric_status("megalinter-python", metric, None)
        self.assertEqual("FAIL", status)

    def test_attempt_without_result_is_not_a_success(self):
        _findings, _measures, counts = self.results.analyze(
            {"local-native": [[]]}, [], "beta"
        )
        self.assertEqual("SKIP", self.results.worst_status(counts))

    def test_report_has_no_local_path(self):
        home = os.path.expanduser("~")
        for path in (home, home.replace("\\", "\\\\"), home.replace("\\", "/")):
            self.assertEqual(
                "File ~/x", self.results.hide_local_paths(f"File {path}/x")
            )
        self.assertEqual(
            "(repository)/x",
            self.results.hide_local_paths(f"{self.results.REPOSITORY_ROOT}/x"),
        )

    def test_report_has_no_git_bash_path(self):
        with mock.patch.object(
            self.results.os.path, "splitdrive", return_value=("C:", "\\Users\\me")
        ):
            regex = self.results.path_regex("C:\\Users\\me")
        for path in ("C:\\Users\\me", "C:\\\\\\\\Users\\\\\\\\me", "/c/Users/me"):
            self.assertRegex(path, f"(?i)^{regex}$")

    def test_a_job_stopped_without_failure_is_not_a_success(self):
        with tempfile.TemporaryDirectory() as folder:
            for status, expected in (("OK", False), ("FAIL", True)):
                checks = [{"id": "FIRST", "status": status, "detail": ""}]
                self.e2e.write_results(folder, "features", checks, {})
                self.assertEqual(expected, self.e2e.has_failure(folder))

    def test_a_run_already_seen_is_still_awaited_after_a_failed_call(self):
        gh_cli = self.e2e.gh_cli
        answers = [
            {"workflow_runs": [{"id": 1, "status": "in_progress"}]},
            None,
            {"workflow_runs": [{"id": 1, "status": "completed"}]},
        ]
        clock = mock.Mock(time=mock.Mock(side_effect=range(0, 10000, 400)))
        with (
            mock.patch.object(gh_cli, "api", side_effect=answers),
            mock.patch.object(gh_cli, "time", clock),
        ):
            run = gh_cli.wait_run("owner/name", "", lambda _item: True, 9000)
        self.assertEqual("completed", run["status"])

    # gh never overwrites a file: what the first download left made the second one fail
    def test_a_download_is_tried_again_in_an_empty_folder(self):
        gh_cli = self.e2e.gh_cli
        found = []
        with tempfile.TemporaryDirectory() as root:
            folder = os.path.join(root, "artifacts")

            def download(_command, **_options):
                found.append(os.path.isdir(folder))
                os.makedirs(folder)
                failed = len(found) == 1
                return mock.Mock(
                    returncode=int(failed), stdout="", stderr="unexpected EOF"
                )

            with (
                mock.patch.object(gh_cli.subprocess, "run", side_effect=download),
                mock.patch.object(gh_cli.time, "sleep"),
            ):
                gh_cli.download_artifacts("owner/name", 1, folder)
        self.assertEqual([False, False], found)

    def test_findings_given_to_an_unrelated_file_are_seen(self):
        demo = importlib.import_module("demo")
        linters = {
            name: {"findings": [{"file": file} for file in files]}
            for name, files in demo.PROBLEM_FILES.items()
        }
        self.assertEqual({}, demo.misplaced_findings(linters))
        linters["PYTHON_BLACK"] = {"findings": [{"file": ".mega-linter.yml"}]}
        self.assertEqual(
            {"PYTHON_BLACK": [".mega-linter.yml"]}, demo.misplaced_findings(linters)
        )

    def test_a_short_secret_does_not_reveal_a_longer_one(self):
        context = mock.Mock(secrets=["1", "tok1en-secret"])
        redact = self.e2e.common.Context.redact
        self.assertEqual("key ***", redact(context, "key tok1en-secret"))

    def test_scripts_do_not_replace_pygithub(self):
        self.assertFalse(os.path.exists(os.path.join(SCRIPTS_DIR, "github.py")))

    def test_past_value_is_the_median_of_the_same_version(self):
        history = [
            {"megalinter": version, "metrics": {"size": value}}
            for version, value in [("beta", 10), ("v10.2.0", 99), ("beta", 30)]
        ]
        self.assertEqual(20, self.results.past_value(history, "beta", "size"))
        self.assertIsNone(self.results.past_value(history, "beta", "other"))

    def write_attempt(self, folder, number, status):
        job_dir = os.path.join(folder, "results", "features", str(number), "job")
        os.makedirs(job_dir)
        checks = [{"id": "FIX", "status": status, "detail": "a | b"}]
        metrics = {"docker-run": {"value": 20, "reference": 10, "unit": "s"}}
        result = {
            "scenario": "features",
            "job": "features",
            "checks": checks,
            "metrics": metrics,
        }
        with open(os.path.join(job_dir, "results.json"), "w", encoding="utf-8") as file:
            json.dump(result, file)

    def test_report_counts_failed_attempts(self):
        with tempfile.TemporaryDirectory() as folder:
            self.write_attempt(folder, 1, "FAIL")
            self.write_attempt(folder, 2, "FAIL")
            collected = self.results.collect(folder, ["features", "native"])
        findings, measures, counts = self.results.analyze(collected, [], "beta")
        self.assertEqual((2, 2), (findings[0]["failed"], findings[0]["attempts"]))
        self.assertEqual(2, counts["features"]["FAIL"])
        # A scenario without result is not a success
        self.assertEqual(1, counts["native"]["SKIP"])
        self.assertEqual("FAIL", self.results.worst_status(counts))
        state = {
            "run": "20261225-2235",
            "level": "quick",
            "megalinter": "beta",
            "runner": "10.2.1",
            "reference": "latest",
            "repository": "owner/megalinter-e2e-20261225-2235",
        }
        report = self.results.build_report(state, findings, measures, counts)
        self.assertIn("a \\| b", report)
        self.assertIn("10 (+100%)", report)

    def test_reporting_a_run_again_replaces_its_history_line(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "runs.jsonl")
            self.results.save_history(path, {"run": "2", "metrics": {}})
            self.results.save_history(path, {"run": "1", "metrics": {}})
            self.results.save_history(path, {"run": "2", "metrics": {"a": 1}})
            history = self.results.read_history(path)
        self.assertEqual(["1", "2"], [run["run"] for run in history])
        self.assertEqual({"a": 1}, history[1]["metrics"])

    def test_history_tells_which_scenarios_ran(self):
        state = dict.fromkeys(("run", "megalinter", "runner", "reference", "level"), "")
        counts = {"hooks": dict.fromkeys(self.results.ORDER, 0)}
        entry = self.results.history_entry(state, [], counts)
        self.assertEqual(["hooks"], entry["scenarios"])

    def test_native_mode_is_missing_only_in_stable_versions(self):
        native_mode = importlib.import_module("native_mode")
        for log in (
            "Invalid option '--doctor'",
            "No MegaLinter release with native mode has been published yet",
            "MegaLinter 10.2.0 not found on PyPI",
        ):
            result = self.e2e.common.CommandResult(1, 1, log)
            for version, expected in (("v10.2.0", True), ("beta", False)):
                context = mock.Mock(megalinter=version)
                self.assertEqual(expected, native_mode.is_unavailable(context, result))

    # Otherwise the Markdown linters rewrite each report, in a commit which stops the CI
    def test_report_tables_are_already_formatted(self):
        link = "see https://megalinter.io/beta/."
        rows = [["\u274c", link], ["a|b", "<https://a.io>"]]
        expected = [
            "| A    | B                                  |",
            "|------|------------------------------------|",
            "| \u274c   | see <https://megalinter.io/beta/>. |",
            "| a\\|b | <https://a.io>                     |",
        ]
        table = self.results.table(["A", "B"], rows)
        self.assertEqual(expected, table.split("\n"))
        quoted = self.results.table_cell("unable to access 'https://a.io/b.git/': no")
        self.assertEqual("unable to access '<https://a.io/b.git/>': no", quoted)

    def test_skip_fix_needs_a_successful_run(self):
        pull_request = self.e2e.PullRequest({"repository": ""}, "", "", "")
        for conclusion, expected in (("success", True), ("failure", False)):
            pull_request.check = mock.Mock()
            with (
                mock.patch.object(pull_request, "commit", return_value="sha"),
                mock.patch.object(pull_request, "head", return_value="sha"),
                mock.patch.object(pull_request, "comments", return_value=[]),
                mock.patch.object(
                    pull_request, "wait", return_value={"conclusion": conclusion}
                ),
            ):
                pull_request.skip_fix_run()
            self.assertEqual(expected, pull_request.check.call_args_list[0].args[1])

    def test_scenarios_come_with_the_ones_they_need(self):
        select = self.e2e.select_scenarios
        self.assertEqual(
            ["install", "pull-request", "reporters"],
            select("standard", ["reporters"], True),
        )
        for scenario in self.e2e.LOCAL_SCENARIOS:
            self.assertIn(scenario, select("full", None, True))
            self.assertNotIn(scenario, select("full", None, False))
        with self.assertRaises(SystemExit):
            select("quick", ["unknown"], True)

    def test_every_scenario_has_a_script(self):
        run_file = os.path.join(SKILL_DIR, "ci", "e2e", "run.py")
        with open(run_file, encoding="utf-8") as file:
            content = file.read()
        for scenario in self.e2e.STANDARD:
            if scenario not in self.e2e.DRIVER_SCENARIOS:
                self.assertIn(f'"{scenario}"', content)

    # The fake GitLab must answer for both numbers, or the wrong one would go unnoticed
    def test_the_fake_servers_keep_the_comments_of_each_merge_request(self):
        forge = importlib.import_module("merge_requests")
        for path in ("/gitlab/api/v4/projects/12/merge_requests/{}/notes",):
            for number in (forge.NUMBER, forge.OTHER_NUMBER):
                code, _ = forge.route("POST", path.format(number), {"body": number})
                self.assertEqual(201, code)
                code, notes = forge.route("GET", path.format(number), {})
                self.assertEqual([number], [note["body"] for note in notes])
        self.assertEqual(404, forge.route("GET", "/unknown", {})[0])
        threads = "/azure/My Project/_apis/git/repositories/e2e-repository/pullRequests/7/threads"
        thread = {"comments": [{"content": "summary"}]}
        _, created = forge.route("POST", threads, thread)
        self.assertEqual(
            "summary",
            forge.route("GET", threads, {})[1]["value"][-1]["comments"][0]["content"],
        )
        forge.route("DELETE", f"{threads}/{created['id']}/comments/1", {})
        self.assertNotIn(created["id"], forge.FORGE.comments)
        comments = "/2.0/repositories/org/repo/pullrequests/7/comments"
        _, comment = forge.route("POST", comments, {"content": {"raw": "a"}})
        forge.route("PUT", f"{comments}/{comment['id']}", {"content": {"raw": "b"}})
        self.assertEqual("b", forge.FORGE.comments[comment["id"]]["body"])

    def test_a_linter_that_finds_nothing_anymore_fails(self):
        flavors = importlib.import_module("flavors")
        context = self.e2e.common.Context.__new__(self.e2e.common.Context)
        statuses = {}
        context.metric = mock.Mock()
        context.record = lambda name, status, _detail="": statuses.update(
            {name: status}
        )
        found = {"total_number_errors": 3}
        many = {"total_number_errors": 189}
        one = {"total_number_errors": 1}
        reference = {"A": found, "B": found, "OLD": found, "MANY": many}
        candidate = {"A": found, "B": {"total_number_errors": 0}, "MANY": one}

        def versions(linters):
            return {"seconds": 1, "pull": 1, "linters": linters}

        flavors.compare(context, versions(candidate), versions(reference), '"OLD": 1')
        self.assertEqual("OK", statuses["LINTERS-MISSING"])
        self.assertEqual("FAIL", statuses["FINDINGS-LOST"])
        self.assertEqual("WARN", statuses["FINDINGS-DROPPED"])
        # The replacement of a removed linter is not removed itself
        for removed in ("", '"replacement": "OLD",'):
            flavors.compare(context, versions(candidate), versions(reference), removed)
            self.assertEqual("FAIL", statuses["LINTERS-MISSING"])

    def test_claude_session_is_read_from_its_events(self):
        plugin = importlib.import_module("claude_plugin")

        def tool(name, **values):
            block = {"type": "tool_use", "name": name, "input": values}
            return {"type": "assistant", "message": {"content": [block]}}

        events = [
            {"type": "system", "subtype": "init", "skills": ["megalinter:megalinter"]},
            tool("Skill", skill="megalinter:megalinter-fix"),
            tool("Bash", command="npx mega-linter-runner@beta --native"),
            {"type": "result", "subtype": "success", "result": "done"},
        ]
        log = "a warning\n" + "\n".join(json.dumps(event) for event in events)
        session = plugin.Session(self.e2e.common.CommandResult(0, 12, log))
        self.assertEqual(["megalinter-fix"], session.skills)
        self.assertEqual(1, len(session.commands))
        self.assertEqual("done", session.answer)
        # Killed before its end
        killed = plugin.Session(self.e2e.common.CommandResult(124, 12, "E2E: timeout"))
        self.assertIsNone(killed.end.get("subtype"))

    def test_images_of_disabled_linters_are_ignored(self):
        release = {"age_days": 55}
        self.assertTrue(self.e2e.is_abandoned({"age_days": 500}, release))
        self.assertFalse(self.e2e.is_abandoned({"age_days": 56}, release))
        self.assertFalse(self.e2e.is_abandoned(None, release))

    def test_only_test_repositories_are_archived(self):
        today = datetime(2026, 12, 25)
        self.assertEqual(
            "megalinter-e2e-20261224-1010-old-1225",
            self.e2e.archived_name("owner/megalinter-e2e-20261224-1010", today),
        )
        # Renamed by a close that failed before the archive
        renamed = "megalinter-e2e-20261224-1010-old-1224"
        self.assertEqual(renamed, self.e2e.archived_name(f"owner/{renamed}", today))
        for name in ("megalinter", "sfdx-hardis-promo-e2e-1", "megalinter-e2e-old"):
            with self.assertRaises(SystemExit):
                self.e2e.archived_name(f"owner/{name}", today)


if __name__ == "__main__":
    unittest.main()
