#!/usr/bin/env python3
"""
Unit tests of the directories read from FILTER_REGEX_EXCLUDE and forwarded to the
project-mode linters: a directory is forwarded only when the regex excludes every
file below it
"""

import unittest

from megalinter.utils import (
    extract_dir_candidates_from_regex,
    is_regex_excluding_more_than_directories,
)


class ExcludeRegexCandidatesTest(unittest.TestCase):
    def assert_candidates(self, regex, expected):
        self.assertEqual(extract_dir_candidates_from_regex(regex), expected, regex)

    def test_alternation_of_folders(self):
        self.assert_candidates(
            r"(dist/|build/|vendor/|node_modules/)",
            ["dist", "build", "vendor", "node_modules"],
        )
        self.assert_candidates(r"(web/dist/|web/vendor/)", ["web/dist", "web/vendor"])
        self.assert_candidates(r"(?:a|b)/", ["a", "b"])

    def test_escaped_characters_inside_a_group(self):
        # MegaLinter's own FILTER_REGEX_EXCLUDE escapes the dots of its folders
        self.assert_candidates(
            r"(\.automation/test|megalinter/descriptors/native-locks|\.venv|TEMPLATES)",
            [
                ".automation/test",
                "megalinter/descriptors/native-locks",
                ".venv",
                "TEMPLATES",
            ],
        )
        self.assert_candidates(r"(web\/dist|web\/vendor)/", ["web/dist", "web/vendor"])

    def test_group_inside_a_path_is_expanded(self):
        self.assert_candidates(r"web/(dist|vendor)/", ["web/dist", "web/vendor"])
        self.assert_candidates(r"(^|/)web/(dist|vendor)/", ["web/dist", "web/vendor"])

    def test_separator_classes_read_as_slash(self):
        self.assert_candidates(
            r"(^|[\\/])web[\\/](dist|vendor)[\\/]", ["web/dist", "web/vendor"]
        )
        self.assert_candidates(r"web[/\\]dist[\/]", ["web/dist"])

    def test_prefix_followed_by_a_restriction_is_not_forwarded(self):
        # Forwarding "build" or "web" would hide files the regex keeps
        self.assert_candidates(r"build/.*\.js", [])
        self.assert_candidates(r"web/(dist|vendor)?/", [])
        self.assert_candidates(r"dists?/", [])
        self.assert_candidates(r"(tests)?/x/", [])
        self.assert_candidates(r"docs/[a-z]+\.md", [])

    def test_single_folders(self):
        self.assert_candidates(r"node_modules/", ["node_modules"])
        self.assert_candidates(r"\.venv/", [".venv"])
        self.assert_candidates(r"^docs/", ["docs"])
        self.assert_candidates(r"docs/.*", ["docs"])
        self.assert_candidates(r"vendor", ["vendor"])

    def test_no_literal_folder(self):
        self.assert_candidates(r"(.*_bad_.*|.*\/bad\/.*)", [])
        self.assert_candidates(r"", [])

    def test_regex_excluding_more_than_directories(self):
        for regex, directories, expected in (
            ("(web/dist/|web/vendor/)", ["web/dist"], False),
            ("^docs/.*", [], False),
            ("(test|examples)", ["test", "examples"], False),
            ("(test|examples)", ["test"], True),
            (r"(^|/)skills-lock\.json$", ["web"], True),
            (r"skills-lock\.json", [], True),
            (r"(web/dist/|.*\.min\.js)", ["web/dist"], True),
            (r"test/.*\.js", ["test"], True),
        ):
            with self.subTest(regex=regex, directories=directories):
                self.assertIs(
                    expected,
                    is_regex_excluding_more_than_directories(regex, directories),
                )


if __name__ == "__main__":
    unittest.main()
