#!/usr/bin/env python3
# Tests of BlackLinter: the check runs without --diff (black only uses its cache
# without it), and the diff is computed afterwards for the files to reformat only
import json
import os
import shutil
import tempfile
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import patch

from megalinter import config, linter_factory, utilstest
from megalinter.Linter import Linter
from megalinter.linters.BlackLinter import BlackLinter, merge_black_outputs
from megalinter.reporters.JsonReporter import JsonReporter
from megalinter.reporters.TextReporter import TextReporter
from megalinter.tests.test_megalinter import sarif_schema

CHECK_FAILED_OUTPUT = (
    "would reformat /ws/src/b.py\n"
    "error: cannot parse for target version Python 3.15: /ws/src/c.py:1:4\n"
    "\nOh no! 💥 💔 💥\n"
    "1 file would be reformatted, 1 file would be left unchanged, "
    "1 file would fail to reformat.\n"
)
DIFF_OUTPUT = (
    "--- /ws/src/b.py\n+++ /ws/src/b.py\n@@ -1 +1 @@\n-x=1\n+x = 1\n"
    "would reformat /ws/src/b.py\n\nOh no! 💥 💔 💥\n1 file would be reformatted.\n"
)


def build_black_linter(cli_lint_mode="list_of_files", try_fix=False):
    linter = BlackLinter.__new__(BlackLinter)
    linter.cli_lint_mode = cli_lint_mode
    linter.files = ["src/a.py", "src/b.py", "src/c.py"]
    linter.cli_lint_mode_project_extra_args_after = ["."]
    linter.try_fix = try_fix
    return linter


def base_command(linter, file=None):
    options = ["black", "--diff", "--check", "--config", "pyproject.toml"]
    if file is not None:
        return [*options, file]
    if linter.cli_lint_mode == "list_of_files":
        return [*options, *linter.files]
    return [*options, "."]


class BlackLinterTest(unittest.TestCase):
    def build_command(self, linter, file=None):
        with patch.object(
            Linter, "build_lint_command", return_value=base_command(linter, file)
        ):
            return linter.build_lint_command(file)

    # Runs the check (failing with check_output) then the diff: returns the result
    # and the command line of the diff
    def run_check_then_diff(self, linter, command, check_output):
        with patch.object(
            Linter,
            "execute_lint_command",
            side_effect=[(1, check_output), (1, DIFF_OUTPUT)],
        ) as execute:
            result = linter.execute_lint_command(command)
        return result, execute.call_args_list[1].args[0]

    def test_check_runs_without_diff(self):
        linter = build_black_linter()
        command = self.build_command(linter)
        self.assertNotIn("--diff", command)
        self.assertIn("--check", command)
        self.assertEqual(linter.black_lint_targets, linter.files)

    def test_fix_mode_is_untouched(self):
        linter = build_black_linter(try_fix=True)
        with patch.object(
            Linter, "build_lint_command", return_value=["black", "--config", "x"]
        ):
            command = linter.build_lint_command()
        self.assertEqual(command, ["black", "--config", "x"])
        self.assertFalse(linter.black_diff_on_failure)

    def test_success_runs_once(self):
        linter = build_black_linter()
        command = self.build_command(linter)
        with patch.object(
            Linter, "execute_lint_command", return_value=(0, "All done!")
        ) as execute:
            self.assertEqual(linter.execute_lint_command(command), (0, "All done!"))
        execute.assert_called_once()

    def test_diff_only_for_files_to_reformat(self):
        linter = build_black_linter()
        command = self.build_command(linter)
        (return_code, stdout), diff_command = self.run_check_then_diff(
            linter, command, CHECK_FAILED_OUTPUT
        )
        self.assertEqual(
            diff_command,
            [
                "black",
                "--check",
                "--diff",
                "--config",
                "pyproject.toml",
                "/ws/src/b.py",
            ],
        )
        self.assertEqual(return_code, 1)
        self.assertIn("+x = 1", stdout)
        self.assertIn("error: cannot parse", stdout)
        self.assertIn("1 file would be left unchanged", stdout)
        self.assertNotIn("1 file would be reformatted.\n", stdout)
        self.assertEqual(stdout.count("would reformat /ws/src/b.py"), 1)

    def test_file_mode_target_is_replaced(self):
        linter = build_black_linter(cli_lint_mode="file")
        command = self.build_command(linter, "src/b.py")
        _result, diff_command = self.run_check_then_diff(
            linter, command, "would reformat /ws/src/b.py\n"
        )
        self.assertEqual(diff_command[-1], "/ws/src/b.py")
        self.assertNotIn("src/b.py", diff_command)

    def test_project_mode_target_is_replaced(self):
        linter = build_black_linter(cli_lint_mode="project")
        command = self.build_command(linter)
        self.assertEqual(linter.black_lint_targets, ["."])
        _result, diff_command = self.run_check_then_diff(
            linter, command, "would reformat /ws/src/b.py\n"
        )
        self.assertEqual(diff_command[-2:], ["pyproject.toml", "/ws/src/b.py"])
        self.assertNotIn(".", diff_command)

    def test_unknown_layout_reruns_whole_command_with_diff(self):
        linter = build_black_linter()
        with patch.object(
            Linter,
            "build_lint_command",
            return_value=["black", "--diff", "--check", "--config", "x", "extra"],
        ):
            command = linter.build_lint_command()
        self.assertIsNone(linter.black_lint_targets)
        _result, diff_command = self.run_check_then_diff(
            linter, command, CHECK_FAILED_OUTPUT
        )
        self.assertEqual(
            diff_command, ["black", "--check", "--diff", "--config", "x", "extra"]
        )

    def test_quiet_check_computes_the_diff_of_every_file(self):
        # black --quiet does not print the files to reformat, only exits with 1
        linter = build_black_linter()
        command = self.build_command(linter)
        command.insert(1, "--quiet")
        _result, diff_command = self.run_check_then_diff(linter, command, "")
        self.assertIn("--diff", diff_command)
        files_count = len(linter.files)
        self.assertEqual(diff_command[-files_count:], linter.files)

    def test_parse_errors_only_need_no_diff(self):
        linter = build_black_linter()
        command = self.build_command(linter)
        parse_error = "error: cannot parse for target version: /ws/src/c.py:1:4\n"
        with patch.object(
            Linter, "execute_lint_command", return_value=(123, parse_error)
        ) as execute:
            self.assertEqual(linter.execute_lint_command(command), (123, parse_error))
        execute.assert_called_once()

    def test_merge_keeps_check_summary(self):
        merged = merge_black_outputs(DIFF_OUTPUT, CHECK_FAILED_OUTPUT)
        self.assertTrue(merged.startswith("--- /ws/src/b.py"))
        self.assertTrue(merged.rstrip().endswith("1 file would fail to reformat."))

    def test_merge_drops_errors_printed_again_by_the_diff_run(self):
        parse_error = (
            "error: cannot parse for target version Python 3.15: /ws/src/c.py:1:4\n"
            "    x(\n"
            "      ^\n"
            "ParseError: bad input\n"
        )
        diff_output = "--- /ws/src/b.py\n+++ /ws/src/b.py\n@@ -1 +1 @@\n-x=1\n+x = 1\n"
        merged = merge_black_outputs(diff_output + parse_error, parse_error)
        self.assertEqual(merged.count("error: cannot parse"), 1)
        self.assertEqual(merged.count("ParseError: bad input"), 1)
        self.assertTrue(merged.startswith(diff_output))

    def test_windows_launch_failure_skips_diff(self):
        linter = build_black_linter()
        command = self.build_command(linter)

        def fail_launch(_cmd):
            linter.windows_launch_failed = True
            return 1, "command line too long"

        with patch.object(
            Linter, "execute_lint_command", side_effect=fail_launch
        ) as execute:
            result = linter.execute_lint_command(command)
        self.assertEqual(result, (1, "command line too long"))
        execute.assert_called_once()


class BlackLinterSarifTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.workspace = os.path.join(self.temp_dir.name, "ws")
        self.report_folder = os.path.join(self.temp_dir.name, "reports")
        os.makedirs(self.workspace)
        os.makedirs(os.path.join(self.report_folder, "sarif"))

    def write_workspace_file(self, rel_path, content):
        full_path = os.path.join(self.workspace, *rel_path.split("/"))
        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        with open(full_path, "w", encoding="utf-8") as file:
            file.write(content)
        return full_path

    def build_real_black_linter(
        self,
        files,
        extra_config=None,
        apply_fixes="none",
        output_sarif=True,
        sarif_to_human=False,
    ):
        request_id = str(uuid.uuid1())
        cfg = {
            "SARIF_REPORTER": "true" if output_sarif else "false",
            "JSON_REPORTER": "true",
            "TEXT_REPORTER": "true",
            "GITHUB_COMMENT_REPORTER": "false",
            "GITHUB_STATUS_REPORTER": "false",
            "NATIVE_RESULTS_CACHE": "false",
            **(extra_config or {}),
        }
        config.init_config(request_id, self.workspace, cfg)
        self.addCleanup(config.delete, request_id)
        master = SimpleNamespace(
            request_id=request_id,
            megalinter_flavor="python",
            report_folder=self.report_folder,
            sarif_to_human=sarif_to_human,
            linters=[],
            reporters=[],
            status="success",
            tips=[],
            skipped_linters_details=[],
            flavor_suggestions=None,
            flavor="python",
        )
        linter = linter_factory.build_linter(
            "PYTHON",
            "black",
            {
                "request_id": request_id,
                "master": master,
                "workspace": self.workspace,
                "github_workspace": self.workspace,
                "report_folder": self.report_folder,
                "default_linter_activation": True,
                "apply_fixes": apply_fixes,
                "output_sarif": output_sarif,
                "default_rules_location": os.path.join(
                    utilstest.get_root_dir(), "TEMPLATES"
                ),
            },
        )
        linter.master = master
        linter.files = list(files)
        linter.files_number = len(linter.files)
        linter.get_linter_version = lambda: "26.10.1"
        if output_sarif:
            linter.sarif_output_file = os.path.join(
                self.report_folder, "sarif", "PYTHON_BLACK.sarif"
            )
        master.linters = [linter]
        return master, linter

    @staticmethod
    def sarif_locations(sarif_content):
        locations = []
        for result in sarif_content["runs"][0]["results"]:
            loc = (result.get("locations") or [{}])[0].get("physicalLocation", {})
            locations.append(
                (
                    loc.get("artifactLocation", {}).get("uri"),
                    loc.get("region", {}).get("startLine"),
                )
            )
        return locations

    def read_sarif(self, linter):
        with open(linter.sarif_output_file, encoding="utf-8") as file:
            return json.load(file)

    def read_report_sarif(self):
        sarif_path = os.path.join(self.report_folder, "sarif", "PYTHON_BLACK.sarif")
        with open(sarif_path, encoding="utf-8") as file:
            return json.load(file)

    def read_report_json_findings(self):
        json_path = os.path.join(self.report_folder, "mega-linter-report.json")
        with open(json_path, encoding="utf-8") as file:
            return json.load(file)["linters"][0]["findings"]

    def read_linter_text_log(self, linter):
        log_path = os.path.join(
            self.report_folder,
            "linters_logs",
            f"{linter.name}-{linter.status.upper()}.log",
        )
        with open(log_path, encoding="utf-8") as file:
            return file.read()

    def produce_json_findings(self, master, linter):
        reporter = JsonReporter({"master": master, "report_folder": self.report_folder})
        reporter.produce_report()
        return self.read_report_json_findings()

    def produce_text_log(self, linter):
        reporter = TextReporter({"master": linter, "report_folder": self.report_folder})
        reporter.produce_report()
        return self.read_linter_text_log(linter)

    def assert_sarif_and_json_reports(
        self,
        linter_name,
        sarif_content,
        findings,
        expected_locations,
        expected_levels=None,
        driver_name=None,
    ):
        sarif_schema.assert_sarif_follows_schema(linter_name, sarif_content)
        if driver_name is not None:
            self.assertEqual(
                sarif_content["runs"][0]["tool"]["driver"]["name"], driver_name
            )
        self.assertEqual(self.sarif_locations(sarif_content), expected_locations)
        if expected_levels is not None:
            expected_entries = [
                (loc[0], loc[1], lvl)
                for loc, lvl in zip(expected_locations, expected_levels)
            ]
            actual_entries = [
                (f.get("file"), f.get("line"), f.get("level")) for f in findings
            ]
            self.assertEqual(actual_entries, expected_entries)
        else:
            self.assertEqual(
                [(f.get("file"), f.get("line")) for f in findings],
                expected_locations,
            )

    # The text log shows the findings of the SARIF converted to readable text
    def assert_black_text_log(
        self,
        text_log,
        expected_substrings,
        expected_always=(),
        forbid_substrings=(),
    ):
        self.assertIn("note: The file is not formatted as black expects", text_log)
        for item in [*expected_substrings, *expected_always]:
            self.assertIn(item, text_log)
        for item in forbid_substrings:
            self.assertNotIn(item, text_log)

    def run_real_black_integration(self, workspace_files, text_reporter=True):
        for rel_path, content in workspace_files.items():
            self.write_workspace_file(rel_path, content)
        request_id = str(uuid.uuid1())
        utilstest.linter_test_setup({"request_id": request_id, "report_type": "SARIF"})
        self.addCleanup(
            lambda: (
                config.delete(request_id) if request_id in config.RUN_CONFIGS else None
            )
        )
        mega_linter, _output = utilstest.call_mega_linter(
            {
                "request_id": request_id,
                "DEFAULT_WORKSPACE": self.workspace,
                "REPORT_OUTPUT_FOLDER": self.report_folder,
                "ENABLE_LINTERS": "PYTHON_BLACK",
                "SARIF_REPORTER": "true",
                "JSON_REPORTER": "true",
                "TEXT_REPORTER": "true" if text_reporter else "false",
                "GITHUB_COMMENT_REPORTER": "false",
                "GITHUB_STATUS_REPORTER": "false",
                "APPLY_FIXES": "none",
            }
        )
        return mega_linter.linters[0]

    def test_two_file_sarif_and_json_findings_with_stub(self):
        self.write_workspace_file("first_bad.py", "x=1\n")
        self.write_workspace_file(
            "second_bad.py", "a = 1\nb = 2\nc = 3\nd = 4\ne = 5\nf=6\n"
        )
        self.write_workspace_file("good.py", "ok = 1\n")
        master, linter = self.build_real_black_linter(
            ["first_bad.py", "good.py", "second_bad.py"]
        )
        check_stdout = (
            "would reformat first_bad.py\n"
            "would reformat second_bad.py\n\n"
            "Oh no! \U0001f4a5 \U0001f494 \U0001f4a5\n"
            "2 files would be reformatted, 1 file would be left unchanged.\n"
        )
        diff_stdout = (
            "--- first_bad.py\n+++ first_bad.py\n@@ -1 +1 @@\n-x=1\n+x = 1\n"
            "--- second_bad.py\n+++ second_bad.py\n"
            "@@ -4,3 +4,3 @@\n d = 4\n e = 5\n-f=6\n+f = 6\n"
            "would reformat first_bad.py\nwould reformat second_bad.py\n\n"
            "Oh no! \U0001f4a5 \U0001f494 \U0001f4a5\n2 files would be reformatted.\n"
        )
        commands = []

        def fake_subprocess(cmd, _kwargs):
            commands.append(list(cmd))
            if "--diff" in cmd:
                return 1, diff_stdout
            return 1, check_stdout

        with patch.object(linter, "_run_lint_subprocess", side_effect=fake_subprocess):
            linter.run()

        self.assertEqual(len(commands), 2)
        self.assertIn("--check", commands[0])
        self.assertNotIn("--diff", commands[0])
        self.assertIn("--diff", commands[1])
        self.assertEqual(commands[1][-2:], ["first_bad.py", "second_bad.py"])
        self.assertNotIn("good.py", commands[1])
        self.assertEqual(linter.return_code, 0)
        self.assertEqual(linter.status, "warning")
        self.assertIn(
            "2 files would be reformatted, 1 file would be left unchanged.",
            linter.stdout,
        )

        sarif_content = self.read_sarif(linter)
        findings = self.produce_json_findings(master, linter)
        self.assert_sarif_and_json_reports(
            linter.name,
            sarif_content,
            findings,
            [("first_bad.py", 1), ("second_bad.py", 4)],
            driver_name="black (MegaLinter PYTHON_BLACK)",
        )

    def test_mixed_reformat_and_parse_error_preserves_return_code(self):
        self.write_workspace_file("first_bad.py", "x=1\n")
        self.write_workspace_file("broken.py", "def broken(:\n")
        master, linter = self.build_real_black_linter(
            ["first_bad.py", "broken.py"], sarif_to_human=True
        )
        check_stdout = (
            "error: cannot parse: broken.py:1:11\n"
            "    def broken(:\n"
            "              ^\n"
            "ParseError: bad input\n"
            "would reformat first_bad.py\n\n"
            "Oh no! \U0001f4a5 \U0001f494 \U0001f4a5\n"
            "1 file would be reformatted, 1 file would fail to reformat.\n"
        )
        diff_stdout = (
            "--- first_bad.py\n+++ first_bad.py\n@@ -1 +1 @@\n-x=1\n+x = 1\n"
            "would reformat first_bad.py\n\nOh no! \U0001f4a5 \U0001f494 \U0001f4a5\n"
            "1 file would be reformatted.\n"
        )

        with patch.object(
            linter,
            "_run_lint_subprocess",
            side_effect=[(123, check_stdout), (1, diff_stdout)],
        ):
            linter.run()

        self.assertEqual(linter.last_return_code, 123)
        self.assertEqual(linter.total_number_errors, 2)
        self.assertIn("error: cannot parse: broken.py:1:11", linter.stdout)
        sarif_content = self.read_sarif(linter)
        findings = self.produce_json_findings(master, linter)
        self.assert_sarif_and_json_reports(
            linter.name,
            sarif_content,
            findings,
            [("first_bad.py", 1), ("broken.py", 1)],
            expected_levels=("note", "error"),
        )
        parse_result = sarif_content["runs"][0]["results"][1]
        self.assertEqual(parse_result["level"], "error")
        self.assertEqual(
            parse_result["locations"][0]["physicalLocation"]["region"]["startColumn"],
            11,
        )
        self.assertIn(
            "cannot parse: broken.py:1:11 (ParseError: bad input)",
            parse_result["message"]["text"],
        )
        self.assertIn("cannot parse: broken.py:1:11", findings[1]["message"])
        text_log = self.produce_text_log(linter)
        self.assert_black_text_log(
            text_log,
            ["first_bad.py"],
            expected_always=["cannot parse: broken.py:1:11"],
        )

    # The diff completes the SARIF, not the check: the results cache must still know that
    # some files were not checked
    def test_stopped_check_stays_incomplete_and_locates_its_findings(self):
        self.write_workspace_file("first_bad.py", "x=1\n")
        self.write_workspace_file("not_reached.py", "y=1\n")
        _master, linter = self.build_real_black_linter(
            ["first_bad.py", "not_reached.py"]
        )
        diff_stdout = "--- first_bad.py\n+++ first_bad.py\n@@ -1 +1 @@\n-x=1\n+x = 1\n"

        def fake_subprocess(cmd, _kwargs):
            linter.output_incomplete = "--diff" not in cmd
            if linter.output_incomplete:
                return 124, "would reformat first_bad.py\n\nTimed out after 1 seconds"
            return 1, diff_stdout

        with patch.object(
            linter, "_run_lint_subprocess", side_effect=fake_subprocess
        ) as run_sub:
            linter.run()

        self.assertEqual(run_sub.call_count, 2)
        self.assertTrue(linter.output_incomplete)
        self.assertEqual(linter.last_return_code, 124)
        self.assertEqual(
            self.sarif_locations(self.read_sarif(linter)), [("first_bad.py", 1)]
        )

    def test_mixed_reformat_and_internal_error_keeps_error_diagnostic(self):
        self.write_workspace_file("first_bad.py", "x=1\n")
        master, linter = self.build_real_black_linter(
            ["first_bad.py", "other.py"], sarif_to_human=True
        )
        check_stdout = (
            "error: INTERNAL ERROR: Black produced invalid code\n"
            "would reformat first_bad.py\n"
        )
        diff_stdout = "--- first_bad.py\n+++ first_bad.py\n@@ -1 +1 @@\n-x=1\n+x = 1\n"

        with patch.object(
            linter,
            "_run_lint_subprocess",
            side_effect=[(123, check_stdout), (1, diff_stdout)],
        ):
            linter.run()

        sarif_content = self.read_sarif(linter)
        results = sarif_content["runs"][0]["results"]
        self.assertEqual(len(results), 2)
        self.assertEqual(results[1]["level"], "error")
        self.assertIn("INTERNAL ERROR", results[1]["message"]["text"])
        text_log = self.produce_text_log(linter)
        self.assertIn("INTERNAL ERROR", text_log)

    def test_failure_without_usable_diff_keeps_plain_diagnostic_fallback(self):
        self.write_workspace_file("broken.py", "def broken(:\n")
        _master, linter = self.build_real_black_linter(
            ["broken.py"], sarif_to_human=True
        )
        parse_stdout = (
            "error: cannot parse: broken.py:1:11\n"
            "    def broken(:\n"
            "              ^\n"
            "ParseError: bad input\n"
            "\nOh no! \U0001f4a5 \U0001f494 \U0001f4a5\n"
            "1 file would fail to reformat.\n"
        )

        with patch.object(
            linter, "_run_lint_subprocess", return_value=(123, parse_stdout)
        ) as run_sub:
            linter.run()

        run_sub.assert_called_once()
        self.assertEqual(linter.last_return_code, 123)
        self.assertEqual(linter.return_code, 0)
        self.assertEqual(linter.status, "warning")
        sarif_content = self.read_sarif(linter)
        results = sarif_content["runs"][0]["results"]
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["level"], "error")
        self.assertIn("cannot parse: broken.py:1:11", results[0]["message"]["text"])
        self.assertIn("cannot parse: broken.py:1:11", self.produce_text_log(linter))

    def test_exit_one_without_diff_keeps_plain_diagnostic_fallback(self):
        self.write_workspace_file("a.py", "x = 1\n")
        _master, linter = self.build_real_black_linter(["a.py"])
        err_stdout = "Error: Invalid configuration\n"

        with patch.object(
            linter,
            "_run_lint_subprocess",
            side_effect=[(1, err_stdout), (1, err_stdout)],
        ):
            linter.run()

        sarif_content = self.read_sarif(linter)
        results = sarif_content["runs"][0]["results"]
        self.assertEqual(len(results), 1)
        self.assertIn("Error: Invalid configuration", results[0]["message"]["text"])

    def test_clean_run_produces_empty_sarif_results(self):
        self.write_workspace_file("good.py", "ok = 1\n")
        _master, linter = self.build_real_black_linter(["good.py"])

        with patch.object(
            linter, "_run_lint_subprocess", return_value=(0, "All done!\n")
        ) as run_sub:
            linter.run()

        run_sub.assert_called_once()
        self.assertEqual(linter.return_code, 0)
        sarif_content = self.read_sarif(linter)
        self.assertEqual(sarif_content["runs"][0]["results"], [])

    def test_sarif_disabled_skips_sarif_file(self):
        self.write_workspace_file("first_bad.py", "x=1\n")
        _master, linter = self.build_real_black_linter(
            ["first_bad.py"], output_sarif=False
        )
        diff_stdout = "--- first_bad.py\n+++ first_bad.py\n@@ -1 +1 @@\n-x=1\n+x = 1\n"

        with patch.object(
            linter,
            "_run_lint_subprocess",
            side_effect=[(1, "would reformat first_bad.py\n"), (1, diff_stdout)],
        ):
            linter.run()

        sarif_path = os.path.join(self.report_folder, "sarif", "PYTHON_BLACK.sarif")
        self.assertFalse(os.path.exists(sarif_path))
        self.assertIn("+x = 1", linter.stdout)

    def test_fix_mode_runs_single_command_with_sarif_enabled(self):
        self.write_workspace_file("first_bad.py", "x=1\n")
        _master, linter = self.build_real_black_linter(
            ["first_bad.py"], apply_fixes="all"
        )

        with patch.object(
            linter,
            "_run_lint_subprocess",
            return_value=(0, "reformatted first_bad.py\n"),
        ) as run_sub:
            linter.run()

        run_sub.assert_called_once()
        self.assertFalse(linter.black_diff_on_failure)
        self.assertEqual(self.read_sarif(linter)["runs"][0]["results"], [])

    def test_file_mode_sarif_merges_per_file_results(self):
        self.write_workspace_file("first_bad.py", "x=1\n")
        self.write_workspace_file("good.py", "ok = 1\n")
        self.write_workspace_file(
            "second_bad.py", "a = 1\nb = 2\nc = 3\nd = 4\ne = 5\nf=6\n"
        )
        _master, linter = self.build_real_black_linter(
            ["first_bad.py", "good.py", "second_bad.py"],
            extra_config={"PYTHON_BLACK_CLI_LINT_MODE": "file"},
        )

        def fake_subprocess(cmd, _kwargs):
            target = cmd[-1]
            if target == "good.py":
                return 0, "All done!\n"
            if "--diff" in cmd:
                if target == "first_bad.py":
                    return (
                        1,
                        "--- first_bad.py\n+++ first_bad.py\n"
                        "@@ -1 +1 @@\n-x=1\n+x = 1\n",
                    )
                return (
                    1,
                    "--- second_bad.py\n+++ second_bad.py\n"
                    "@@ -4,3 +4,3 @@\n d = 4\n e = 5\n-f=6\n+f = 6\n",
                )
            return 1, f"would reformat {target}\n"

        with patch.object(linter, "_run_lint_subprocess", side_effect=fake_subprocess):
            linter.run()

        sarif_content = self.read_sarif(linter)
        self.assertEqual(
            self.sarif_locations(sarif_content),
            [("first_bad.py", 1), ("second_bad.py", 4)],
        )

    @unittest.skipIf(shutil.which("black") is None, "black executable not available")
    def test_real_black_two_files_and_json_reporter(self):
        black_linter = self.run_real_black_integration(
            {
                "first_bad.py": "x=1\n",
                "second_bad.py": (
                    "a = 1\nb = 2\nc = 3\nd = 4\ne = 5\nf = 6\ng = 7\nh=8\n"
                ),
                "good.py": "ok = 1\n",
            },
            text_reporter=False,
        )
        self.assertEqual(len(black_linter.lint_command_log), 2)
        self.assertNotIn("--diff", black_linter.lint_command_log[0])
        self.assertIn("--diff", black_linter.lint_command_log[1])
        self.assertIn("first_bad.py", black_linter.lint_command_log[1])
        self.assertIn("second_bad.py", black_linter.lint_command_log[1])
        self.assertNotIn("good.py", black_linter.lint_command_log[1])
        self.assertEqual(black_linter.status, "warning")
        self.assertIn(
            "2 files would be reformatted, 1 file would be left unchanged.",
            black_linter.stdout,
        )
        self.assert_sarif_and_json_reports(
            black_linter.name,
            self.read_report_sarif(),
            self.read_report_json_findings(),
            [("first_bad.py", 1), ("second_bad.py", 3)],
            driver_name="black (MegaLinter PYTHON_BLACK)",
        )

    @unittest.skipIf(shutil.which("black") is None, "black executable not available")
    def test_real_black_mixed_reformat_and_syntax_error(self):
        black_linter = self.run_real_black_integration(
            {"first_bad.py": "x=1\n", "broken.py": "def broken(:\n"}
        )
        self.assertEqual(black_linter.last_return_code, 123)
        self.assertEqual(black_linter.total_number_errors, 2)
        self.assertEqual(len(black_linter.lint_command_log), 2)
        self.assertIn("first_bad.py", black_linter.lint_command_log[1])
        self.assertNotIn("broken.py", black_linter.lint_command_log[1])

        sarif_content = self.read_report_sarif()
        findings = self.read_report_json_findings()
        self.assert_sarif_and_json_reports(
            black_linter.name,
            sarif_content,
            findings,
            [("first_bad.py", 1), ("broken.py", 1)],
            expected_levels=("note", "error"),
        )
        self.assertIn(
            "cannot parse: broken.py:1:11",
            sarif_content["runs"][0]["results"][1]["message"]["text"],
        )
        self.assertIn("cannot parse: broken.py:1:11", findings[1]["message"])
        self.assert_black_text_log(
            self.read_linter_text_log(black_linter),
            ["first_bad.py"],
            expected_always=["cannot parse: broken.py:1:11"],
        )

    def test_mixed_text_log_shows_readable_findings(self):
        self.write_workspace_file("first_bad.py", "x=1\n")
        self.write_workspace_file("broken.py", "def broken(:\n")
        check_stdout = (
            "error: cannot parse: broken.py:1:11\n"
            "ParseError: bad input\n"
            "would reformat first_bad.py\n"
        )
        diff_stdout = "--- first_bad.py\n+++ first_bad.py\n@@ -1 +1 @@\n-x=1\n+x = 1\n"
        _master, linter = self.build_real_black_linter(
            ["first_bad.py", "broken.py"], sarif_to_human=True
        )
        with patch.object(
            linter,
            "_run_lint_subprocess",
            side_effect=[(123, check_stdout), (1, diff_stdout)],
        ):
            linter.run()
        self.assert_black_text_log(
            self.produce_text_log(linter),
            ["first_bad.py:1", "broken.py:1:11: error: cannot parse: broken.py:1:11"],
        )

    def test_quiet_diff_run_errors_are_reported_once(self):
        # With --quiet the diff run covers every file and prints the parse errors
        # the check run already printed
        self.write_workspace_file("first_bad.py", "x=1\n")
        self.write_workspace_file("broken.py", "def broken(:\n")
        master, linter = self.build_real_black_linter(
            ["first_bad.py", "broken.py"],
            extra_config={"PYTHON_BLACK_ARGUMENTS": "--quiet"},
        )
        parse_error = (
            "error: cannot parse: broken.py:1:11\n"
            "    def broken(:\n"
            "              ^\n"
            "ParseError: bad input\n"
        )
        diff_stdout = (
            "--- first_bad.py\n+++ first_bad.py\n@@ -1 +1 @@\n-x=1\n+x = 1\n"
            + parse_error
        )

        with patch.object(
            linter,
            "_run_lint_subprocess",
            side_effect=[(123, parse_error), (123, diff_stdout)],
        ) as run_sub:
            linter.run()

        self.assertIn("--quiet", run_sub.call_args_list[1].args[0])
        self.assertEqual(linter.stdout.count("error: cannot parse"), 1)
        self.assert_sarif_and_json_reports(
            linter.name,
            self.read_sarif(linter),
            self.produce_json_findings(master, linter),
            [("first_bad.py", 1), ("broken.py", 1)],
            expected_levels=("note", "error"),
        )

    def test_diff_context_error_line_is_not_promoted_to_diagnostic(self):
        self.write_workspace_file(
            "sample.py",
            'message = """\nerror: sample message\n"""\nx=1\n',
        )
        master, linter = self.build_real_black_linter(
            ["sample.py"], sarif_to_human=True
        )
        check_stdout = (
            "would reformat sample.py\n\n"
            "Oh no! \U0001f4a5 \U0001f494 \U0001f4a5\n"
            "1 file would be reformatted.\n"
        )
        diff_stdout = (
            "--- sample.py\n+++ sample.py\n@@ -1,4 +1,4 @@\n"
            ' message = """\n'
            " error: sample message\n"
            ' """\n'
            "-x=1\n"
            "+x = 1\n"
        )

        with patch.object(
            linter,
            "_run_lint_subprocess",
            side_effect=[(1, check_stdout), (1, diff_stdout)],
        ):
            linter.run()

        self.assert_sarif_and_json_reports(
            linter.name,
            self.read_sarif(linter),
            self.produce_json_findings(master, linter),
            [("sample.py", 1)],
            expected_levels=("note",),
        )
        self.assert_black_text_log(
            self.produce_text_log(linter),
            ["sample.py"],
            forbid_substrings=["error: sample message"],
        )

    @unittest.skipIf(shutil.which("black") is None, "black executable not available")
    def test_real_black_diff_context_error_line_reports_single_note(self):
        black_linter = self.run_real_black_integration(
            {"sample.py": 'message = """\nerror: sample message\n"""\nx=1\n'}
        )
        self.assertEqual(black_linter.last_return_code, 1)
        self.assert_sarif_and_json_reports(
            black_linter.name,
            self.read_report_sarif(),
            self.read_report_json_findings(),
            [("sample.py", 1)],
            expected_levels=("note",),
        )
        self.assert_black_text_log(
            self.read_linter_text_log(black_linter),
            ["sample.py"],
            forbid_substrings=["error: sample message"],
        )


if __name__ == "__main__":
    unittest.main()
