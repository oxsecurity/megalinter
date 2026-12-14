#!/usr/bin/env python3
"""
Unit tests for the conversion of SARIF into readable text

"""

import json
import os
import tempfile
import unittest
import uuid
from unittest.mock import patch

from megalinter import config, utils_sarif

REPO_ROOT = os.path.abspath(
    os.path.join(os.path.dirname(__file__), os.pardir, os.pardir, os.pardir)
)


def result(
    uri="src/a.py", line=3, column=8, end_column=10, level="error", rule="F401", **extra
):
    region = {"startLine": line}
    if column is not None:
        region["startColumn"] = column
    if end_column is not None:
        region["endColumn"] = end_column
    return {
        "ruleId": rule,
        "level": level,
        "message": {"text": "`os` imported but unused"},
        "locations": [
            {
                "physicalLocation": {
                    "artifactLocation": {"uri": uri},
                    "region": region,
                }
            }
        ],
        **extra,
    }


def sarif_of(results, rules=None):
    return {
        "version": "2.1.0",
        "runs": [
            {
                "tool": {"driver": {"name": "ruff", "rules": rules or []}},
                "results": results,
            }
        ],
    }


class sarif_to_human_test(unittest.TestCase):
    def setUp(self):
        self.request_id = str(uuid.uuid4())
        config.set_config(self.request_id, {})
        self.addCleanup(config.RUN_CONFIGS.pop, self.request_id)
        env_patch = patch.dict(os.environ, {"SKIP_LINTER_OUTPUT_SANITIZATION": "true"})
        env_patch.start()
        self.addCleanup(env_patch.stop)
        workspace_dir = tempfile.TemporaryDirectory()
        self.addCleanup(workspace_dir.cleanup)
        self.workspace = workspace_dir.name

    def write_source(self, relative_path, content, folder=None):
        path = os.path.join(folder or self.workspace, relative_path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as file:
            file.write(content.encode("utf-8"))
        return path

    def convert(self, sarif, style=None):
        if style is not None:
            config.set(self.request_id, "SARIF_TO_HUMAN_STYLE", style)
        text = sarif if isinstance(sarif, str) else json.dumps(sarif)
        return utils_sarif.convert_sarif_to_human(text, self.request_id, self.workspace)

    def test_compact_is_the_default_style(self):
        output = self.convert(sarif_of([result()]))
        self.assertEqual("src/a.py:3:8: error: `os` imported but unused [F401]", output)

    def test_compact_levels_and_locations(self):
        sarif = sarif_of(
            [
                result(),
                result(
                    uri="src/b.py", line=10, column=None, level="warning", rule="E5"
                ),
                result(uri="README.md", line=None, level="note", rule="N1"),
                {"level": "error", "message": {"text": "No license"}},
            ]
        )
        sarif["runs"][0]["results"][2]["locations"][0]["physicalLocation"][
            "region"
        ].clear()
        self.assertEqual(
            "\n".join(
                [
                    "src/a.py:3:8: error: `os` imported but unused [F401]",
                    "src/b.py:10: warning: `os` imported but unused [E5]",
                    "README.md: note: `os` imported but unused [N1]",
                    "error: No license",
                ]
            ),
            self.convert(sarif, "compact"),
        )

    def test_compact_multiline_message_is_indented(self):
        sarif = sarif_of([result(message={"text": "first\nsecond"})])
        self.assertEqual(
            "src/a.py:3:8: error: first\n    second [F401]", self.convert(sarif)
        )

    def test_levels(self):
        cases = [
            ("error", "error"),
            ("warning", "warning"),
            ("note", "note"),
            ("none", "info"),
            (None, "warning"),
            ("unexpected", "warning"),
        ]
        for sarif_level, expected in cases:
            with self.subTest(level=sarif_level):
                item = result(uri=None)
                item["locations"] = []
                if sarif_level is None:
                    del item["level"]
                else:
                    item["level"] = sarif_level
                self.assertEqual(
                    f"{expected}: `os` imported but unused [F401]",
                    self.convert(sarif_of([item])),
                )

    def test_message_comes_from_the_rule_without_message_text(self):
        rules = [{"id": "F401", "shortDescription": {"text": "unused import"}}]
        item = result(message={})
        sarif = sarif_of([item, result(message={}, rule="OTHER")], rules)
        self.assertEqual(
            "src/a.py:3:8: error: unused import [F401]\n"
            "src/a.py:3:8: error: (no message) [OTHER]",
            self.convert(sarif),
        )

    def test_message_arguments_are_substituted(self):
        item = result(message={"text": "{0} is not {1}", "arguments": ["a", "b"]})
        self.assertEqual(
            "src/a.py:3:8: error: a is not b [F401]", self.convert(sarif_of([item]))
        )

    def test_snippet_single_line_span(self):
        self.write_source("src/a.py", "x = 1\ny = 2\nimport os\nprint(y)\n")
        self.assertEqual(
            "\n".join(
                [
                    "error[F401]: `os` imported but unused",
                    " --> src/a.py:3:8",
                    "  |",
                    "3 | import os",
                    "  |        ^^",
                ]
            ),
            self.convert(sarif_of([result()]), "snippet"),
        )

    def test_snippet_separates_findings_and_widens_the_gutter(self):
        self.write_source("src/a.py", "\n" * 9 + "import os\n")
        output = self.convert(
            sarif_of([result(line=10, column=1, end_column=7), result(line=10)]),
            "snippet",
        )
        first, second = output.split("\n\n")
        self.assertEqual(
            "\n".join(
                [
                    "error[F401]: `os` imported but unused",
                    "  --> src/a.py:10:1",
                    "   |",
                    "10 | import os",
                    "   | ^^^^^^",
                ]
            ),
            first,
        )
        self.assertIn("   |        ^^", second)

    def test_snippet_keeps_tabs_in_front_of_the_carets(self):
        self.write_source("src/a.py", "\tfoo(bar)\n")
        output = self.convert(
            sarif_of([result(line=1, column=6, end_column=9)]), "snippet"
        )
        self.assertEqual(["1 | \tfoo(bar)", "  | \t    ^^^"], output.split("\n")[-2:])

    def test_snippet_multiline_span_underlines_to_the_end_of_the_line(self):
        self.write_source("src/a.py", "def f(a,\n  b):\n")
        item = result(line=1, column=5, end_column=5)
        item["locations"][0]["physicalLocation"]["region"]["endLine"] = 2
        self.assertEqual(
            "  |     ^^^^", self.convert(sarif_of([item]), "snippet").split("\n")[-1]
        )

    def test_snippet_without_column_underlines_the_line(self):
        self.write_source("src/a.py", "    return 1  \n")
        output = self.convert(sarif_of([result(line=1, column=None)]), "snippet")
        self.assertEqual("  |     ^^^^^^^^", output.split("\n")[-1])

    def test_snippet_with_windows_line_endings(self):
        self.write_source("src/a.py", "x = 1\r\nimport os\r\n")
        output = self.convert(
            sarif_of([result(line=2, column=8, end_column=10)]), "snippet"
        )
        self.assertEqual("2 | import os", output.split("\n")[3])

    def test_snippet_truncates_long_lines(self):
        self.write_source("src/a.py", "x" * 300 + "\n")
        output = self.convert(
            sarif_of([result(line=1, column=1, end_column=299)]), "snippet"
        )
        source_line, caret_line = output.split("\n")[-2:]
        self.assertEqual("1 | " + "x" * 240 + "...", source_line)
        self.assertEqual("  | " + "^" * 243, caret_line)

    def test_snippet_without_readable_source_prints_the_location_only(self):
        header = "error[F401]: `os` imported but unused"
        self.write_source("src/short.py", "only one line\n")
        for uri, line in [("src/missing.py", 3), ("src/short.py", 5)]:
            with self.subTest(uri=uri):
                self.assertEqual(
                    f"{header}\n--> {uri}:{line}:8",
                    self.convert(sarif_of([result(uri=uri, line=line)]), "snippet"),
                )

    def test_snippet_uses_the_source_embedded_in_the_result(self):
        item = result(uri="src/missing.py", line=1, column=8, end_column=10)
        item["locations"][0]["physicalLocation"]["region"]["snippet"] = {
            "text": "import os\nsecond line"
        }
        self.assertEqual(
            ["1 | import os", "  |        ^^"],
            self.convert(sarif_of([item]), "snippet").split("\n")[-2:],
        )

    def test_snippet_never_reads_outside_the_workspace(self):
        header = "error[F401]: `os` imported but unused"
        with tempfile.TemporaryDirectory() as outside_dir:
            outside = self.write_source("secret.txt", "TOP SECRET\n", outside_dir)
            relative = os.path.relpath(outside, self.workspace)
            for uri in [relative.replace("\\", "/"), outside.replace("\\", "/")]:
                with self.subTest(uri=uri):
                    output = self.convert(
                        sarif_of([result(uri=uri, line=1)]), "snippet"
                    )
                    self.assertNotIn("TOP SECRET", output)
                    self.assertTrue(output.startswith(header))

    def test_absolute_uri_inside_the_workspace_is_printed_relative(self):
        workspace_uri = self.workspace.replace("\\", "/").lstrip("/")
        uri = f"file:///{workspace_uri}/src/a.py"
        self.assertEqual(
            "src/a.py:3:8: error: `os` imported but unused [F401]",
            self.convert(sarif_of([result(uri=uri)])),
        )

    def test_no_result_gives_an_empty_output_without_warning(self):
        # SARIF report of a clean PYTHON_RUFF run (issue #9826)
        report = {
            "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
            "runs": [
                {
                    "properties": {"megalinter": {"linterKey": "PYTHON_RUFF"}},
                    "results": [],
                    "tool": {
                        "driver": {"name": "ruff (MegaLinter PYTHON_RUFF)", "rules": []}
                    },
                }
            ],
            "version": "2.1.0",
        }
        for style in ["compact", "snippet"]:
            with self.subTest(style=style):
                with self.assertNoLogs(level="WARNING"):
                    self.assertEqual("", self.convert(report, style))

    def test_only_suppressed_results_give_an_empty_output_without_warning(self):
        suppressed = result(suppressions=[{"kind": "inSource"}])
        with self.assertNoLogs(level="WARNING"):
            self.assertEqual("", self.convert(sarif_of([suppressed])))

    def test_suppressed_results_are_left_out(self):
        sarif_file = os.path.join(
            REPO_ROOT,
            ".automation",
            "test",
            "sarif_reports",
            "REPOSITORY_SEMGREP.sarif",
        )
        with open(sarif_file, "r", encoding="utf-8") as file:
            output = self.convert(file.read())
        self.assertEqual(1, len(output.splitlines()))
        self.assertTrue(output.startswith("load.py:4:12: warning: Avoid using"))
        self.assertNotIn("stats.py", output)

    def test_invalid_sarif_gives_the_raw_content_with_a_warning(self):
        for text in ["not a sarif", '["a", "list"]']:
            with self.subTest(text=text):
                with self.assertLogs(level="WARNING") as logs:
                    self.assertEqual(text, self.convert(text))
                self.assertEqual(1, len(logs.records))

    def test_unexpected_sarif_structure_gives_the_raw_content_with_a_warning(self):
        self.write_source("src/a.py", "x = 1\ny = 2\nimport os\n")
        cases = [
            (sarif_of([None]), "compact"),
            (sarif_of([result(message="not an object")]), "compact"),
            ({"runs": {"not": "a list"}}, "compact"),
            (sarif_of([result(column="8")]), "snippet"),
        ]
        for sarif, style in cases:
            text = json.dumps(sarif)
            with self.subTest(sarif=text, style=style):
                with self.assertLogs(level="WARNING") as logs:
                    self.assertEqual(text, self.convert(text, style))
                self.assertIn("Unable to read the findings", logs.output[0])

    def test_unknown_style_falls_back_to_compact_with_a_warning(self):
        with self.assertLogs(level="WARNING") as logs:
            output = self.convert(sarif_of([result()]), "fancy")
        self.assertIn("SARIF_TO_HUMAN_STYLE 'fancy'", logs.output[0])
        self.assertEqual("src/a.py:3:8: error: `os` imported but unused [F401]", output)

    def test_output_is_sanitized_only_when_there_is_something_to_hide(self):
        with patch.object(
            utils_sarif.logger, "sanitize_string", side_effect=lambda text: text
        ) as sanitize:
            self.convert(sarif_of([result()]))
            sanitize.assert_called_once_with(
                "src/a.py:3:8: error: `os` imported but unused [F401]"
            )
            sanitize.reset_mock()
            self.convert(sarif_of([]))
            sanitize.assert_not_called()
