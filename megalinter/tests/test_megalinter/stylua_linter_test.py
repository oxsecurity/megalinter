#!/usr/bin/env python3
# Tests of StyLuaLinter: with --output-format json, StyLua exits with 0 when its only problem
# is a file that it can not parse. The outputs are the ones of StyLua 2.7.0
import json
import unittest
from unittest.mock import patch

from megalinter.Linter import Linter
from megalinter.linters.StyLuaLinter import StyLuaLinter

PARSE_ERROR = json.dumps(
    [
        {
            "filename": "a.lua",
            "location": {
                "end": 147,
                "end_column": 26,
                "end_line": 9,
                "start": 125,
                "start_column": 4,
                "start_line": 9,
            },
            "message": "unexpected token ``: expected `end` to close function body block",
            "type": "parse_error",
        }
    ]
)
FILE_TO_FORMAT = '{"file":"b.lua","mismatches":[{"original_start_line":0}]}\n'
CONFIG_ERROR = '{"type":"error","message":"error: failed to parse config"}\n'


class StyLuaLinterTest(unittest.TestCase):
    def assert_return_code(self, expected, return_code, stdout):
        linter = StyLuaLinter.__new__(StyLuaLinter)
        with patch.object(
            Linter, "execute_lint_command", return_value=(return_code, stdout)
        ):
            self.assertEqual(
                linter.execute_lint_command(["stylua"]), (expected, stdout)
            )

    def test_parse_error_only_is_a_failure(self):
        self.assert_return_code(2, 0, PARSE_ERROR)

    def test_other_return_codes_are_kept(self):
        self.assert_return_code(0, 0, "")
        self.assert_return_code(1, 1, FILE_TO_FORMAT + PARSE_ERROR)
        self.assert_return_code(2, 2, CONFIG_ERROR)


if __name__ == "__main__":
    unittest.main()
