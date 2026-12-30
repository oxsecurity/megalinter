#!/usr/bin/env python3
"""
Unit tests for utils class

"""

import json
import os
import re
import subprocess
import tempfile
import time
import tomllib
import unittest
import uuid
import warnings
from unittest.mock import MagicMock, patch

import git
from megalinter import config
from megalinter.logger import (
    BETTERLEAKS_RULESET_PATH,
    fetch_betterleaks_rules,
    sanitize_string,
)
from megalinter.utils import (
    check_updated_file,
    fix_regex_pattern,
    get_excluded_directories,
    keep_only_valid_regex_patterns,
    list_updated_files,
)


class utils_test(unittest.TestCase):
    def test_report_folder_excluded_even_when_excluded_directories_overridden(self):
        # MegaLinter writes its reports there while linters run, so analyzing it
        # makes project-mode linters fail on files created or deleted mid-run
        request_id = str(uuid.uuid1())
        config.init_config(
            request_id,
            None,
            {
                "EXCLUDED_DIRECTORIES": "custom_dir",
                "REPORT_OUTPUT_FOLDER": "my-reports",
            },
        )
        try:
            excluded = get_excluded_directories(request_id)
        finally:
            config.delete(request_id)
        self.assertIn("my-reports", excluded)
        self.assertIn("custom_dir", excluded)
        self.assertNotIn("node_modules", excluded)

    def test_sanitize_string(self):
        input_string = "AWS Key: AKIAIOSFODNN7EXAMPLE and GitHub Token: ghp_abcdEFGHijklMNOPqrstUVWXyz1234567890"
        sanitized = sanitize_string(input_string)

        self.assertNotIn("AKIAIOSFODNN7EXAMPLE", sanitized)
        self.assertNotIn("ghp_abcdEFGHijklMNOPqrstUVWXyz1234567890", sanitized)
        self.assertIn("HIDDEN_BY_MEGALINTER", sanitized)

        # Optional: stricter check if needed
        self.assertEqual(
            sanitized.count("HIDDEN_BY_MEGALINTER"),
            2,
            "There should be exactly 2 HIDDEN_BY_MEGALINTER in the output",
        )

    def test_fetch_betterleaks_rules(self):
        # Test loading betterleaks rules from the vendored ruleset
        rules = fetch_betterleaks_rules()
        self.assertIsInstance(rules, list, "Rules should be a list")
        self.assertGreater(len(rules), 0, "Rules list should not be empty")

    # A rule rejected here has its secrets displayed in the logs
    def test_betterleaks_rules_are_accepted(self):
        with open(BETTERLEAKS_RULESET_PATH, "rb") as file:
            rules = tomllib.load(file)["rules"]
        rejected = [
            rule["id"]
            for rule in rules
            if keep_only_valid_regex_patterns([rule["regex"]]) == []
        ]
        # Nested quantifiers that make Python hang
        self.assertEqual(
            ["github-legacy-oauth-client-id", "github-legacy-oauth-client-secret"],
            rejected,
        )

    # Such a regex takes seconds on a long line without spaces, like minified code
    def test_betterleaks_rules_bound_email_local_part(self):
        with open(BETTERLEAKS_RULESET_PATH, "rb") as file:
            rules = tomllib.load(file)["rules"]
        self.assertEqual(
            [], [rule["id"] for rule in rules if "[a-z0-9_+%.-]+@" in rule["regex"]]
        )

    # Regexes that betterleaks v2 changed in a way Python did not accept, or
    # narrowed. The secrets are built at runtime to not be reported by the linters
    def test_sanitize_string_betterleaks_v2_rules(self):
        hex_32 = "0123456789abcdef" * 2
        for prefix, secret in [
            ("asana_client_secret = ", hex_32),
            ('password: "', "Zk4x" + 'Vq9tLm2",'),
            ("url: https://user:", "Zk4x" + "Vq9tLm2@example.com/path"),
            ("gocardless_token = ", "live_" + "aB3dE" * 8),
            ("adobe_id = ", hex_32),
            ("tailscale: ", "tskey-api-" + "aB3dE" * 5),
            ("MailchimpSDK.initialize: ", hex_32 + "-us12"),
        ]:
            sanitized = sanitize_string(f"before {prefix}{secret} after")
            self.assertNotIn(secret, sanitized, prefix)
            self.assertIn("HIDDEN_BY_MEGALINTER", sanitized, prefix)
            self.assertTrue(sanitized.startswith("before "), sanitized)
            self.assertTrue(sanitized.endswith("after"), sanitized)

    # A masked secret must not prevent the next ones from being found
    def test_sanitize_string_consecutive_secrets(self):
        jwt = "eyJhbGciOiJIUzI1NiJ9." + "eyJzdWIiOiIxMjM0NTY3ODkwIn0." + "aB3dE" * 8
        github_token = "ghp_" + "aB3dE6" * 6
        for separator in ["\n", " ", '","', "\\n"]:
            text = separator.join(["", jwt, jwt, github_token, github_token, ""])
            hidden = separator.join([""] + ["HIDDEN_BY_MEGALINTER"] * 4 + [""])
            self.assertEqual(hidden, sanitize_string(text))

    # Another rule finds a password that starts at the end of the private key
    def test_sanitize_string_private_key_followed_by_secret(self):
        key_body = "aB3dE6gH" * 16
        text = (
            "-----BEGIN PRIVATE "
            + f"KEY-----\n{key_body}\n-----END PRIVATE "
            + f"KEY----- = {'0123456789abcdef' * 2}\nend"
        )
        sanitized = sanitize_string(text)
        self.assertNotIn(key_body, sanitized)
        self.assertTrue(sanitized.endswith("\nend"), sanitized)

    def sanitize_results(self, texts):
        results = [
            {"level": "error", "line": index, "text": text}
            for index, text in enumerate(texts)
        ]
        document = json.dumps({"runs": [{"results": results}]})
        sanitized = sanitize_string(f"[23:51:26 ERR] Failed to parse\n{document}\n")
        sanitized_document = json.loads(sanitized.split("\n")[1])
        return sanitized, sanitized_document["runs"][0]["results"]

    # The regex of the private keys goes from a marker to the next one
    def test_sanitize_string_keeps_the_results_between_two_key_markers(self):
        marker = "-----BEGIN PRIVATE " + "KEY-----"
        key_line = "aB3dE6gH" * 8
        _sanitized, results = self.sanitize_results(
            [f'key = "{marker}"', "eval(a)", f"\n{key_line}\n", "eval(b)", marker]
        )
        self.assertEqual(["error"] * 5, [result["level"] for result in results])
        self.assertEqual("eval(a)", results[1]["text"])
        self.assertEqual("eval(b)", results[3]["text"])
        self.assertEqual(marker, results[4]["text"])
        self.assertNotIn(key_line, results[2]["text"])

    # The mask of the first marker must not hide the start of the key only
    def test_sanitize_string_private_key_after_a_lone_marker(self):
        marker = "-----BEGIN PRIVATE " + "KEY-----"
        body = "\n".join(["aB3dE6gH" * 8, "cD4eF7hI" * 8, "eF5gH8iJ" * 4])
        key = f"{marker}\n{body}\n-----END PRIVATE " + "KEY-----"
        outputs = [
            sanitize_string(f"{marker}\n{'eval(a) ' * 20}\n{key}\nend"),
            self.sanitize_results([marker, "eval(a)", key, marker, "eval(b)"])[0],
            self.sanitize_results([marker, "password: 'Zk4x" + f"Vq9tLm2' {key}"])[0],
        ]
        for output in outputs:
            for line in body.split("\n"):
                self.assertNotIn(line, output)

    # Each pass reads the whole output: their number must not grow with the markers
    def test_sanitize_string_many_key_markers_need_one_pass(self):
        marker = "-----BEGIN PRIVATE " + "KEY-----"
        key_line = "aB3dE6gH" * 8
        key = f"{marker}\n{key_line}\n-----END PRIVATE " + "KEY-----"
        for count in range(1, 8):
            with patch("megalinter.logger.MAX_SANITIZE_PASSES", 1):
                sanitized, results = self.sanitize_results(
                    [marker, "eval(a)"] * count + [key]
                )
            self.assertNotIn(key_line, sanitized)
            self.assertNotIn(marker, sanitized)
            self.assertEqual(count * 2 + 1, len(results))

    # Some linters write one JSON document per line
    def test_sanitize_string_keeps_the_json_lines_between_two_key_markers(self):
        marker = "-----BEGIN PRIVATE " + "KEY-----"
        texts = [marker, "eval(a)", marker, "eval(b)"]
        lines = [json.dumps({"line": i, "text": t}) for i, t in enumerate(texts)]
        sanitized = sanitize_string("\n".join(lines))
        results = [json.loads(line) for line in sanitized.split("\n")]
        self.assertEqual([0, 1, 2, 3], [result["line"] for result in results])
        self.assertEqual("eval(a)", results[1]["text"])
        self.assertEqual("eval(b)", results[3]["text"])

    # Some linters write each line of the source code in its own string
    def test_sanitize_string_private_key_with_one_string_per_line(self):
        marker = "-----BEGIN PRIVATE " + "KEY-----"
        end_marker = "-----END PRIVATE " + "KEY-----"
        key_lines = ["aB3dE6g+" * 8, "cD4eF7h/" * 8, "eF5gH8iJ" * 4]
        block = [
            [index, f"{line}\n"]
            for index, line in enumerate([marker, *key_lines, end_marker])
        ]
        output = json.dumps({"code_block": block, "text": "eval(a)"})
        for plus, slash in [("+", "/"), ("\\u002B", "\\/")]:
            escaped = output.replace("+", plus).replace("/", slash)
            sanitized = sanitize_string(escaped)
            document = json.loads(sanitized)
            self.assertEqual("eval(a)", document["text"])
            self.assertEqual(
                [0, 1, 2, 3, 4], [line[0] for line in document["code_block"]]
            )
            for line in key_lines:
                self.assertNotIn(line, json.dumps(document))

    # The JSON output of a linter stays valid, whatever surrounds the secrets
    def test_sanitize_string_keeps_json_valid(self):
        secrets = [
            "ghp_" + "aB3dE6" * 6,
            "AKIA" + "Z7Q2" * 4,
            "-----BEGIN RSA PRIVATE "
            + f"KEY-----\n{'aB3dE6gH' * 16}\n-----END RSA PRIVATE "
            + "KEY-----",
        ]
        for secret in secrets:
            for template in ['a = "{}"', "{}", "\\{}\\", '"{}\\"', "\n{}\n", "'{}',"]:
                text = template.format(secret)
                sanitized, results = self.sanitize_results([text, "eval(a)", text])
                self.assertEqual("eval(a)", results[1]["text"], text)
                for line in secret.split("\n"):
                    self.assertNotIn(line, sanitized, text)

    # The re module only caches 512 regexes: compiling the rules again at each call
    # made it 50 times slower
    def test_sanitize_string_compiles_regexes_once(self):
        text = "password: " + "'Zk4x" + "Vq9tLm2'"
        sanitized = sanitize_string(text)
        with patch("megalinter.utils.keep_only_valid_regex_patterns") as compile_mock:
            self.assertEqual(sanitized, sanitize_string(text))
        compile_mock.assert_not_called()

    # They are searched in the output in lower case: another case would skip the rule
    def test_betterleaks_literals_are_in_lower_case(self):
        rules = fetch_betterleaks_rules()
        with_literals = [rule for rule in rules if rule["literals"]]
        self.assertGreater(len(with_literals), len(rules) * 0.9)
        for rule in with_literals:
            for literal in rule["literals"]:
                self.assertEqual(literal.lower(), literal, rule["id"])
                self.assertGreaterEqual(len(literal), 3, rule["id"])

    # Took minutes when Python tried all the ways to share the spaces
    def test_sanitize_string_password_and_many_spaces(self):
        for text in ["<password>" + " " * 2000 + "\n", "login(" + "\t" * 6000 + "\n"]:
            start = time.perf_counter()
            self.assertEqual(text, sanitize_string(text))
            self.assertLess(time.perf_counter() - start, 5)

    def test_keep_only_valid_regex_patterns_nested_quantifiers(self):
        optional_group = r"a(?:[ \t]+b[^\n]*)?c"
        self.assertEqual(
            [optional_group],
            keep_only_valid_regex_patterns([optional_group, r"(?:a+[_-]+)*b"]),
        )

    def test_fix_regex_pattern_repeated_global_flag(self):
        self.assertEqual("(?i)ab(c)", fix_regex_pattern("(?i)ab((?i)c)"))

    def test_fix_regex_pattern_posix_character_classes(self):
        fixed = fix_regex_pattern(r"\b(pat[[:alnum:]]{14}\.[a-f0-9]{64})\b")
        self.assertEqual(fixed, r"\b(pat[a-zA-Z0-9]{14}\.[a-f0-9]{64})\b")
        # The translated pattern must match a real Airtable personal access token
        token = "patAbCdEf01234567." + "0123456789abcdef" * 4  # betterleaks:allow
        self.assertIsNotNone(re.search(fixed, f"token: {token} used"))

    def test_betterleaks_regexes_compile_without_warnings(self):
        regexes = keep_only_valid_regex_patterns(
            [rule["regex"] for rule in fetch_betterleaks_rules()]
        )
        re.purge()  # Clear the compile cache so warnings are re-emitted
        with warnings.catch_warnings():
            warnings.simplefilter("error", FutureWarning)
            for pattern in regexes:
                re.compile(pattern)

    def test_list_updated_files_lists_modified_files(self):
        # Nominal case: a file modified after the commit is reported.
        # The git configuration is neutralized for the whole test, not only for
        # the setup commands: list_updated_files runs git in this very process,
        # so the caller's global config (a content filter bound by
        # core.attributesFile, for instance) would otherwise apply to the diff
        git_env = {
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_SYSTEM": os.devnull,
            "GIT_AUTHOR_NAME": "megalinter-test",
            "GIT_AUTHOR_EMAIL": "megalinter-test@invalid",
            "GIT_COMMITTER_NAME": "megalinter-test",
            "GIT_COMMITTER_EMAIL": "megalinter-test@invalid",
        }
        with patch.dict(os.environ, git_env), tempfile.TemporaryDirectory() as tmp_dir:

            def run(*args):
                subprocess.run(
                    ["git", *args],
                    cwd=tmp_dir,
                    check=True,
                    timeout=60,
                    capture_output=True,
                )

            run("init", "-q")
            with open(os.path.join(tmp_dir, "README.md"), "w", encoding="utf-8") as f:
                f.write("initial\n")
            run("add", "README.md")
            run("commit", "-q", "-m", "init")
            with open(os.path.join(tmp_dir, "README.md"), "w", encoding="utf-8") as f:
                f.write("updated\n")

            self.assertEqual(list_updated_files(tmp_dir), ["README.md"])

    # git reports "src/app.py" whatever the OS: a fixed file in a subfolder was never
    # counted on Windows, where the linted path is "...\src\app.py"
    def test_check_updated_file_in_subfolder(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            fixed_file = os.path.join(tmp_dir, "src", "app.py")
            self.assertTrue(check_updated_file(fixed_file, tmp_dir, ["src/app.py"]))
            self.assertFalse(check_updated_file(fixed_file, tmp_dir, ["src/other.py"]))

    def mock_repo_with_failing_diff(self, workspace, diff_err):
        # git_dir must stay inside the workspace, otherwise list_updated_files
        # returns on the working-copy-root check before reaching the diff
        mock_repo = MagicMock()
        mock_repo.git_dir = os.path.join(workspace, ".git")
        mock_repo.index.diff.side_effect = diff_err
        return patch("megalinter.utils.git.Repo", return_value=mock_repo)

    def test_list_updated_files_git_command_error_is_not_fatal(self):
        # Regression test for issue #8649: on a read-only workspace, a required
        # git content filter (git-lfs) can not write its temporary files, so the
        # diff exits 128. Listing updated files is best effort: the failure must
        # degrade to an empty list instead of crashing the whole MegaLinter run
        # from UpdatedSourcesReporter.produce_report()
        diff_err = git.GitCommandError(
            ["git", "diff", "--abbrev=40", "--full-index", "-M", "--raw", "-z"],
            128,
            # GitPython drains stderr before raising, so git's own message
            # ("clean filter 'lfs' failed") never reaches the exception
            b"",
        )
        with tempfile.TemporaryDirectory() as tmp_dir:
            with self.mock_repo_with_failing_diff(tmp_dir, diff_err):
                with self.assertLogs(level="WARNING") as log:
                    updated_files = list_updated_files(tmp_dir)

        self.assertEqual(updated_files, [])
        # The empty stderr makes the warning itself the only diagnosis material:
        # it must carry the workspace and the failed command
        message = "\n".join(log.output)
        self.assertIn(tmp_dir, message)
        self.assertIn("git diff", message)
        # Disabling UPDATED_SOURCES_REPORTER is not a remedy: Linter.py calls
        # list_updated_files whatever that variable is set to
        self.assertNotIn("UPDATED_SOURCES_REPORTER", message)

    def test_list_updated_files_git_error_warns_once_per_workspace(self):
        # Linter.update_files_lint_results calls list_updated_files once per
        # linted file in `file` lint mode, so a persistent git failure must not
        # repeat the same warning for every file of the run
        diff_err = git.GitCommandError(["git", "diff"], 128, b"")
        with tempfile.TemporaryDirectory() as tmp_dir:
            with self.mock_repo_with_failing_diff(tmp_dir, diff_err):
                with self.assertLogs(level="DEBUG") as log:
                    list_updated_files(tmp_dir)
                    list_updated_files(tmp_dir)

        warnings_logged = [line for line in log.output if line.startswith("WARNING")]
        self.assertEqual(len(warnings_logged), 1)

    def test_list_updated_files_without_git_repository(self):
        # Neither the workspace nor the default repo home is a git working copy
        with tempfile.TemporaryDirectory() as tmp_dir:
            with patch(
                "megalinter.utils.git.Repo",
                side_effect=git.InvalidGitRepositoryError(tmp_dir),
            ):
                with self.assertLogs(level="WARNING") as log:
                    updated_files = list_updated_files(tmp_dir)

        self.assertEqual(updated_files, [])
        self.assertIn("Unable to find git repository", "\n".join(log.output))

    def test_list_updated_files_when_workspace_is_not_the_working_copy_root(self):
        # The resolved git dir lies outside the workspace (e.g. the workspace is
        # inside a submodule), so the diff would not describe it
        with tempfile.TemporaryDirectory() as tmp_dir:
            mock_repo = MagicMock()
            mock_repo.git_dir = os.path.join(tmp_dir, "..", ".git")

            with patch("megalinter.utils.git.Repo", return_value=mock_repo):
                with self.assertLogs(level="WARNING") as log:
                    updated_files = list_updated_files(tmp_dir)

        self.assertEqual(updated_files, [])
        self.assertIn("not a Git working copy root", "\n".join(log.output))
        mock_repo.index.diff.assert_not_called()
