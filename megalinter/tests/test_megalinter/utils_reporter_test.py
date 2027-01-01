#!/usr/bin/env python3
"""
Unit tests for utils_reporter

"""

import os
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from megalinter import Reporter, config, utilstest
from megalinter.reporters.ConsoleReporter import ConsoleReporter
from megalinter.reporters.JiraReporter import markdown_to_jira
from megalinter.utils_reporter import (
    _build_missing_output_message,
    _build_table_content,
    _sort_linters_by_icon_severity,
    build_custom_flavor_suggestion,
    build_markdown_summary,
    build_markdown_summary_header,
    build_native_suggestion,
    build_star_message,
    get_linter_doc_url,
    get_linter_status_icon,
    get_linter_summary_data,
    linter_display_name,
)


class FakeLinter:
    def __init__(
        self,
        status="success",
        return_code=0,
        number_errors=0,
        total_number_errors=0,
        total_number_warnings=0,
        disable_errors_if_less_than=None,
        linter_name="fake_linter",
        can_output_sarif=False,
        output_sarif=False,
        sarif_output_file=None,
        report_folder="/tmp/lint/megalinter-reports",
    ):
        self.can_output_sarif = can_output_sarif
        self.output_sarif = output_sarif
        self.sarif_output_file = sarif_output_file
        self.report_folder = report_folder
        self.status = status
        self.return_code = return_code
        self.number_errors = number_errors
        self.total_number_errors = total_number_errors
        self.total_number_warnings = total_number_warnings
        self.disable_errors_if_less_than = disable_errors_if_less_than
        self.linter_name = linter_name
        self.descriptor_id = "FAKE"
        self.cli_lint_mode = "list_of_files"
        self.files = []
        self.number_fixed = 0
        self.try_fix = False
        self.elapsed_time_s = 1.0
        self.is_active = True


class FakeMaster:
    show_elapsed_time = False


class FakeReporter:
    master = FakeMaster()


def fake_master(request_id):
    return SimpleNamespace(
        request_id=request_id,
        return_code=0,
        status="success",
        result_message="",
        validate_all_code_base=True,
        flavor_suggestions=None,
        native_suggestion=None,
        linters=[FakeLinter()],
        show_elapsed_time=False,
        user_notifications={},
    )


class MarkdownSummaryTest(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        self.request_id = str(uuid.uuid4())
        config.set_config(self.request_id, {"REPORTERS_MARKDOWN_TYPE": "simple"})
        self.addCleanup(config.RUN_CONFIGS.pop, self.request_id)
        self.enterContext(
            patch.multiple(
                "megalinter.utils_reporter",
                ML_DOC_URL="https://megalinter.io/latest",
                ML_DOC_URL_DESCRIPTORS_ROOT="https://megalinter.io/latest/descriptors",
            )
        )
        self.master = fake_master(self.request_id)
        self.reporter = Reporter({"master": self.master, "report_folder": ""})

    def test_heading(self):
        for status, return_code, heading in (
            ("success", 0, "✅ MegaLinter analysis: Success"),
            ("warning", 0, "✅⚠️ MegaLinter analysis: Success with warnings"),
            ("error", 1, "❌ MegaLinter analysis: Error"),
        ):
            with self.subTest(status=status):
                self.master.status = status
                self.master.return_code = return_code
                self.assertEqual(
                    f"## {heading}",
                    build_markdown_summary_header(self.reporter).strip(),
                )

    def test_summary(self):
        snapshots = Path(utilstest.get_root_dir()) / ".automation/test/markdown_summary"
        self.master.result_message = "One file was updated."
        self.master.validate_all_code_base = False
        config.set(
            self.request_id, "REPORTERS_ACTION_RUN_URL", "https://ci.example/run/1"
        )
        config.set(
            self.request_id,
            "JOB_SUMMARY_ADDITIONAL_MARKDOWN",
            "<!-- Project-specific notes -->",
        )
        for markdown_type in ("simple", "advanced"):
            with self.subTest(markdown_type=markdown_type):
                config.set(self.request_id, "REPORTERS_MARKDOWN_TYPE", markdown_type)
                summary = build_markdown_summary(self.reporter)
                expected = (snapshots / f"expected-{markdown_type}.md").read_text(
                    encoding="utf-8"
                )
                self.assertMultiLineEqual(
                    expected.strip(), "\n".join(summary.splitlines()).strip()
                )

    def test_native_suggestion(self):
        self.assertNotIn("NATIVE_SUGGESTIONS", build_markdown_summary(self.reporter))
        self.master.native_suggestion = build_native_suggestion(self.request_id, False)
        summary = build_markdown_summary(self.reporter)
        self.assertIn("`NATIVE_SUGGESTIONS: false`", summary)
        self.assertIn(
            "[Native mode](https://megalinter.io/latest/install-native/)", summary
        )
        self.assertIn(
            "[MegaLinter agent plugin](https://megalinter.io/latest/agent-plugins/)",
            summary,
        )
        self.assertIn("`megalinter-setup` skill", summary)

    def set_suggestions(self):
        self.master.active_linters = [
            SimpleNamespace(name="PYTHON_RUFF", is_plugin=False),
            SimpleNamespace(name="PLUGIN_TOOL", is_plugin=True),
        ]
        self.master.missing_flavor_linters = []
        self.master.flavor_suggestions = [
            {"new_flavor_linter_names": ["PYTHON_RUFF"]},
            {"flavor": "python", "linters_number": 12},
        ]
        self.master.native_suggestion = build_native_suggestion(self.request_id, False)
        self.master.user_notifications = {
            "removed": {"template": "Removed items are ignored", "values": []}
        }

    def test_collapsed_advice(self):
        self.set_suggestions()
        summary = build_markdown_summary(self.reporter)
        self.assertEqual(3, summary.count("<details>"))
        self.assertEqual(3, summary.count("</summary>" + os.linesep * 2))
        # Notifications stay visible
        self.assertLess(
            summary.index("Removed items are ignored"), summary.index("<details>")
        )
        self.assertIn(
            "Create a MegaLinter custom flavor with these linters: PYTHON_RUFF", summary
        )
        self.assertIn("--custom-flavor-linters PYTHON_RUFF" + os.linesep, summary)
        self.assertNotIn("PLUGIN_TOOL", summary)

    def test_custom_flavor_advice_lists_missing_linters(self):
        self.set_suggestions()
        self.master.missing_flavor_linters = [
            SimpleNamespace(name="JAVASCRIPT_ES", is_plugin=False)
        ]
        suggestion = build_custom_flavor_suggestion(self.master)
        for field in ("agent_prompt", "command"):
            with self.subTest(field=field):
                self.assertTrue(
                    suggestion[field].endswith(" PYTHON_RUFF,JAVASCRIPT_ES")
                )
        # More linters than in the current image: named, and no promise of a faster run
        notice = "missing from your current flavor: `JAVASCRIPT_ES`."
        summary = build_markdown_summary(self.reporter)
        self.assertIn(notice, summary)
        self.assertNotIn("Run faster with a custom flavor", summary)
        self.master.reporters = []
        reporter = ConsoleReporter({"master": self.master, "report_folder": ""})
        with self.assertLogs(level="INFO") as logs:
            reporter.produce_report()
        output = "\n".join(logs.output)
        self.assertIn(notice, output)
        self.assertNotIn("improve runtime performances", output)

    def test_advice_without_html_details(self):
        self.set_suggestions()
        self.reporter.markdown_supports_html_details = False
        summary = build_markdown_summary(self.reporter)
        self.assertNotIn("<details>", summary)
        self.assertIn("**Run faster with a custom flavor**", summary)
        jira = markdown_to_jira(summary)
        self.assertIn("*Run faster with a custom flavor*", jira)
        self.assertIn("{code}" + "\n" + "Create a MegaLinter custom flavor", jira)

    def test_no_custom_flavor_advice_on_a_custom_flavor(self):
        self.set_suggestions()
        with patch("megalinter.utils_reporter.is_custom_flavor", return_value=True):
            summary = build_markdown_summary(self.reporter)
        self.assertNotIn("custom flavor", summary)
        self.assertIn("smaller MegaLinter flavor", summary)

    def test_console_custom_flavor_advice(self):
        self.set_suggestions()
        self.master.reporters = []
        reporter = ConsoleReporter({"master": self.master, "report_folder": ""})
        with self.assertLogs(level="INFO") as logs:
            reporter.produce_report()
        output = "\n".join(logs.output)
        self.assertIn(
            "then ask it: Create a MegaLinter custom flavor with these linters: PYTHON_RUFF",
            output,
        )
        self.assertIn("--custom-flavor-linters PYTHON_RUFF`", output)
        self.assertNotIn("PLUGIN_TOOL", output)

    def test_native_suggestion_conditions(self):
        self.assertIsNotNone(build_native_suggestion(self.request_id, False))
        # Already running natively
        self.assertIsNone(build_native_suggestion(self.request_id, True))
        # Native mode already set up for this repository
        config.set(self.request_id, "NATIVE_LINTERS", "PYTHON_BLACK")
        self.assertIsNone(build_native_suggestion(self.request_id, False))
        config.set(self.request_id, "NATIVE_LINTERS", "")
        self.assertIsNotNone(build_native_suggestion(self.request_id, False))
        config.set(self.request_id, "NATIVE_SUGGESTIONS", "false")
        self.assertIsNone(build_native_suggestion(self.request_id, False))


class StarMessageTest(unittest.TestCase):
    def setUp(self):
        self.request_id = str(uuid.uuid4())
        config.set_config(self.request_id, {})
        self.addCleanup(config.RUN_CONFIGS.pop, self.request_id)
        self.master = SimpleNamespace(request_id=self.request_id, linters=[])

    def message(self, *linters):
        self.master.linters = list(linters)
        return build_star_message(self.master, markdown=True)

    def test_errors_caught(self):
        failed = FakeLinter(number_errors=1, total_number_errors=1)
        self.assertIn("**MegaLinter caught 1 error for you.**", self.message(failed))
        self.assertIn(
            "**MegaLinter caught 2 errors for you.**", self.message(failed, failed)
        )

    def test_files_fixed(self):
        self.master.updated_sources_files = ["a.py"]
        # Without any linter applying fixes, MegaLinter fixed nothing
        self.assertIn(
            "**1 linter just checked your code.**", self.message(FakeLinter())
        )
        # A project mode linter has no result by file
        fixer = FakeLinter()
        fixer.cli_lint_mode = "project"
        fixer.try_fix = True
        self.assertIn(
            "**MegaLinter fixed 1 file for you.**", self.message(fixer, fixer)
        )
        # Files reported as fixed, but that did not change during the run
        self.master.updated_sources_files = []
        fixer.number_fixed = 3
        self.assertIn("**1 linter just checked your code.**", self.message(fixer))

    def test_nothing_found(self):
        self.assertIn(
            "**1 linter just checked your code.**", self.message(FakeLinter())
        )
        self.assertIn(
            "**2 linters just checked your code.**",
            self.message(FakeLinter(), FakeLinter()),
        )
        self.assertIsNone(self.message())

    def test_disabled(self):
        config.set(self.request_id, "SHOW_STAR_MESSAGE", "false")
        self.assertIsNone(self.message(FakeLinter()))

    def test_one_invitation_by_summary(self):
        master = fake_master(self.request_id)
        reporter = Reporter({"master": master, "report_folder": ""})
        link = "(https://github.com/oxsecurity/megalinter)"
        for summary_type in ("table", "sections", "table-sections", "sections-table"):
            config.set(self.request_id, "REPORTERS_MARKDOWN_SUMMARY_TYPE", summary_type)
            for enabled, expected in (("true", 1), ("false", 0)):
                with self.subTest(summary_type=summary_type, enabled=enabled):
                    config.set(self.request_id, "SHOW_STAR_MESSAGE", enabled)
                    summary = build_markdown_summary(reporter)
                    self.assertEqual(expected, summary.count(link))
                    self.assertIn("ox.security", summary)

    def test_console(self):
        master = SimpleNamespace(
            request_id=self.request_id,
            linters=[FakeLinter()],
            reporters=[],
            flavor_suggestions=None,
            native_suggestion=None,
            show_elapsed_time=False,
            user_notifications={},
        )
        reporter = ConsoleReporter({"master": master, "report_folder": ""})
        for enabled, expected in (("true", 1), ("false", 0)):
            with self.subTest(enabled=enabled):
                config.set(self.request_id, "SHOW_STAR_MESSAGE", enabled)
                with self.assertLogs(level="INFO") as logs:
                    reporter.produce_report()
                self.assertEqual(
                    expected, sum("Star it on GitHub" in line for line in logs.output)
                )
        # Git hooks only display warnings
        config.set(self.request_id, "SHOW_STAR_MESSAGE", "true")
        with self.assertLogs(level="INFO") as logs:
            reporter.produce_report()
        self.assertEqual(
            ["INFO"],
            [r.levelname for r in logs.records if "Star it" in r.getMessage()],
        )


class utils_reporter_test(unittest.TestCase):
    def test_status_icon_success(self):
        linter = FakeLinter(status="success", return_code=0)
        self.assertEqual("✅", get_linter_status_icon(linter))

    def test_status_icon_success_with_max_errors(self):
        linter = FakeLinter(
            status="success", return_code=0, disable_errors_if_less_than=10
        )
        self.assertEqual("✅", get_linter_status_icon(linter))

    def test_status_icon_warnings_only(self):
        linter = FakeLinter(status="warning", return_code=0, total_number_warnings=3)
        self.assertEqual("⚠️", get_linter_status_icon(linter))

    def test_status_icon_disable_errors(self):
        linter = FakeLinter(
            status="warning", return_code=0, number_errors=1, total_number_errors=3
        )
        self.assertEqual("⚠️", get_linter_status_icon(linter))

    def test_status_icon_warnings_only_with_max_errors(self):
        # Max errors is configured but no error has been found:
        # the threshold played no part, so this stays a plain warning
        linter = FakeLinter(
            status="warning",
            return_code=0,
            total_number_warnings=3,
            disable_errors_if_less_than=10,
        )
        self.assertEqual("⚠️", get_linter_status_icon(linter))

    def test_status_icon_under_max_errors(self):
        linter = FakeLinter(
            status="error",
            return_code=0,
            number_errors=1,
            total_number_errors=3,
            disable_errors_if_less_than=10,
        )
        self.assertEqual("☑️", get_linter_status_icon(linter))

    def test_status_icon_over_max_errors(self):
        linter = FakeLinter(
            status="error",
            return_code=1,
            number_errors=1,
            total_number_errors=14,
            disable_errors_if_less_than=10,
        )
        self.assertEqual("❌", get_linter_status_icon(linter))

    def test_status_icon_error(self):
        linter = FakeLinter(
            status="error", return_code=1, number_errors=1, total_number_errors=5
        )
        self.assertEqual("❌", get_linter_status_icon(linter))

    def test_sort_linters_by_icon_severity(self):
        error = FakeLinter(status="error", return_code=1, number_errors=1)
        warning = FakeLinter(status="warning", return_code=0, total_number_warnings=1)
        under_max = FakeLinter(
            status="error",
            return_code=0,
            number_errors=1,
            total_number_errors=3,
            disable_errors_if_less_than=10,
        )
        success = FakeLinter()
        linters = [success, under_max, warning, error]
        linters.sort(key=_sort_linters_by_icon_severity)
        self.assertEqual([error, warning, under_max, success], linters)

    def test_summary_data_max_errors_cell(self):
        linter = FakeLinter(
            status="error",
            return_code=0,
            number_errors=1,
            total_number_errors=3,
            disable_errors_if_less_than=10,
        )
        self.assertEqual("10", get_linter_summary_data(linter)["max_errors_cell"])

    def test_summary_data_max_errors_cell_empty(self):
        self.assertEqual("", get_linter_summary_data(FakeLinter())["max_errors_cell"])

    def test_markdown_table_max_errors_column(self):
        under_max = FakeLinter(
            status="error",
            return_code=0,
            number_errors=1,
            total_number_errors=3,
            disable_errors_if_less_than=10,
        )
        table = _build_table_content([under_max, FakeLinter()], FakeReporter(), "")
        self.assertIn("Max errors", table)
        self.assertIn("☑️", table)
        self.assertIn("10", table)

    @staticmethod
    def sarif_linter():
        return FakeLinter(
            linter_name="ruff",
            can_output_sarif=True,
            output_sarif=True,
            sarif_output_file="/tmp/lint/megalinter-reports/sarif/PYTHON_RUFF.sarif",
        )

    # A SARIF linter writes nothing to stdout: instead of a dead end, the
    # details section names the report and links the artifacts
    def test_missing_output_sarif_linter_with_run_url(self):
        message = _build_missing_output_message(
            self.sarif_linter(), "https://ci.example/run/1", "No output available"
        )
        self.assertIn("reports in SARIF format", message)
        self.assertIn("[MegaLinter artifacts](https://ci.example/run/1)", message)
        self.assertIn("`sarif/PYTHON_RUFF.sarif`", message)
        # The absolute container path must never be shown to the user
        self.assertNotIn("/tmp/lint", message)

    def test_missing_output_sarif_linter_without_run_url(self):
        message = _build_missing_output_message(
            self.sarif_linter(), "", "No output available"
        )
        self.assertIn("reports in SARIF format", message)
        self.assertIn("`sarif/PYTHON_RUFF.sarif`", message)
        self.assertNotIn("](", message)

    # The hint keys on the linter's SARIF intent, not on the file still being
    # on disk: SarifReporter runs first and removes it when LOG_FILE is "none"
    def test_missing_output_sarif_hint_does_not_need_the_file(self):
        linter = self.sarif_linter()
        self.assertIn(
            "sarif/PYTHON_RUFF.sarif",
            _build_missing_output_message(linter, "", "No output available"),
        )

    def test_missing_output_applies_to_the_file_not_found_case(self):
        message = _build_missing_output_message(
            self.sarif_linter(), "", "Linter output file not found"
        )
        self.assertIn("reports in SARIF format", message)

    # Non-SARIF linters keep the previous wording untouched
    def test_missing_output_non_sarif_linter_unchanged(self):
        for default_message in ("No output available", "Linter output file not found"):
            self.assertEqual(
                default_message,
                _build_missing_output_message(FakeLinter(), "", default_message),
            )

    def test_missing_output_sarif_capable_but_not_enabled_unchanged(self):
        linter = FakeLinter(
            can_output_sarif=True,
            output_sarif=False,
            sarif_output_file="/tmp/lint/megalinter-reports/sarif/PYTHON_RUFF.sarif",
        )
        self.assertEqual(
            "No output available",
            _build_missing_output_message(linter, "", "No output available"),
        )

    # report_folder is "" when the linter got no report_folder param: the
    # message must stay a clean path, not walk out of the reports folder
    def test_missing_output_sarif_without_report_folder(self):
        linter = FakeLinter(
            can_output_sarif=True,
            output_sarif=True,
            sarif_output_file="/sarif/PYTHON_RUFF.sarif",
            report_folder="",
        )
        message = _build_missing_output_message(linter, "", "No output available")
        self.assertIn("`sarif/PYTHON_RUFF.sarif`", message)
        self.assertNotIn("..", message)

    def test_missing_output_sarif_enabled_without_output_file_unchanged(self):
        linter = FakeLinter(can_output_sarif=True, output_sarif=True)
        self.assertEqual(
            "No output available",
            _build_missing_output_message(linter, "", "No output available"),
        )

    def test_catalog_plugin_linter_link(self):
        linter = FakeLinter(linter_name="plugin-lint")
        linter.is_plugin = True
        linter.linter_url = "https://example.com/plugin-lint"
        linter.plugin_doc_page = "plugin-lint"
        self.assertTrue(get_linter_doc_url(linter).endswith("/plugins/plugin-lint"))
        linter.plugin_doc_page = "../evil"
        self.assertEqual("https://example.com/plugin-lint", get_linter_doc_url(linter))

    # A plugin out of the catalog has no page in the MegaLinter documentation
    def test_plugin_linter_link(self):
        linter = FakeLinter(linter_name="plugin-lint")
        linter.is_plugin = True
        linter.linter_url = "https://example.com/plugin-lint"
        self.assertEqual("plugin-lint (plugin)", linter_display_name(linter))
        self.assertEqual("https://example.com/plugin-lint", get_linter_doc_url(linter))
        self.assertEqual(
            "[plugin-lint (plugin)](https://example.com/plugin-lint)",
            get_linter_summary_data(linter)["linter_link"],
        )

    def test_core_linter_link(self):
        linter = FakeLinter(linter_name="core-lint")
        self.assertEqual("core-lint", linter_display_name(linter))
        self.assertTrue(
            get_linter_doc_url(linter).endswith("/descriptors/fake_core_lint")
        )
