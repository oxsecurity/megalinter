#!/usr/bin/env python3
"""
Unit tests of the SARIF read from the output of a linter that prints it on stdout
"""

import json
import unittest

from megalinter.utils import find_json_in_stdout

SARIF = json.dumps(
    {
        "$schema": "https://docs.oasis-open.org/sarif/sarif/v2.1.0/os/schemas/sarif-schema-2.1.0.json",
        "runs": [{"results": [], "tool": {"driver": {"name": "zizmor"}}}],
        "version": "2.1.0",
    },
    indent=2,
)


class FindJsonInStdoutTest(unittest.TestCase):
    def test_sarif_after_log_lines(self):
        stdout = "\x1b[32m INFO\x1b[0m zizmor v1.33.1\n" + SARIF + "\n"
        self.assertEqual(json.loads(find_json_in_stdout(stdout))["version"], "2.1.0")

    def test_sarif_interleaved_with_a_stderr_line(self):
        # zizmor --fix --format=sarif: the fix message lands before the closing brace
        lines = SARIF.splitlines()
        stdout = "\n".join(
            ["\x1b[32m INFO\x1b[0m zizmor v1.33.1"]
            + lines[:-1]
            + ["No fixes available to apply."]
            + lines[-1:]
        )
        sarif = json.loads(find_json_in_stdout(stdout))
        self.assertEqual(sarif["runs"][0]["tool"]["driver"]["name"], "zizmor")

    def test_no_sarif(self):
        self.assertEqual(find_json_in_stdout("No fixes available to apply.\n"), "")


if __name__ == "__main__":
    unittest.main()
