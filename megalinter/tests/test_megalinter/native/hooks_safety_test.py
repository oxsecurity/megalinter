import json
import logging
import os
import re
import signal
import stat
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from megalinter import (
    Linter,
    cli,
    config,
    linter_processes,
    plugin_factory,
    pre_post_factory,
    utils,
)
from megalinter.linters.BlackLinter import BlackLinter
from megalinter.native import approval, context, hooks, long_command
from megalinter.native.catalog import load_native_specs
from megalinter.native.context import NativeError, current_platform
from megalinter.native.lock import compute_spec_hash
from megalinter.native.state import install_key, update_state
from megalinter.native.toolchain import Toolchain, installed_toolchain
from megalinter.tests.test_megalinter.native.git_repository import GitRepositoryTestCase

CODE_FILE_REGEX = re.compile(r"\.([cm]?[jt]s|py|php|rb|psd1|ps1|lua|pl|groovy|sh)$")


# What a repository that was never approved must not be able to do in the hooks
class UnapprovedRepositoryTest(GitRepositoryTestCase):
    def test_nothing_is_sent_outside_of_the_machine(self):
        self.write(
            ".mega-linter.yml",
            "NATIVE_LINTERS: [PYTHON_RUFF]\nEMAIL_REPORTER_EMAIL: a@example.com\n"
            + "".join(
                f"{name}_REPORTER: true\n"
                for name in ("API", "EMAIL", "FILEIO", "GITHUB_STATUS", "REDIS")
                + ("GITHUB_COMMENT", "UPDATED_SOURCES", "MARKDOWN_SUMMARY", "SARIF")
            ),
        )
        self.write("a.py", "x = 1\n")
        os.environ["GITHUB_TOKEN"] = "token"
        mega_linter = self.hook_linters()
        reporters = list(mega_linter.reporters)
        for linter in mega_linter.linters:
            reporters += linter.reporters
        self.assertIn("SARIF", [reporter.name for reporter in reporters])
        self.assertEqual([r.name for r in reporters if r.is_local is False], [])
        # A new reporter is not used in the hooks until it is declared local
        self.assertFalse(megalinter_reporter().is_local)

    def test_repository_does_not_enable_the_llm_advisor(self):
        self.write(".mega-linter.yml", "LLM_ADVISOR_ENABLED: true\n")
        cli.prepare_hook_environment("pre-commit")
        config.init_config("advisor-test", self.workspace, {})
        self.addCleanup(config.delete, "advisor-test")
        self.assertEqual(config.get("advisor-test", "LLM_ADVISOR_ENABLED"), "false")

    def ruff_config(self, content):
        self.write(".mega-linter.yml", "NATIVE_LINTERS: [PYTHON_RUFF]\n" + content)
        self.write("a.py", "x = 1\n")
        return os.path.realpath(self.hook_linters().linters[0].config_file)

    def test_configuration_files_of_the_machine_are_not_read(self):
        secret = os.path.join(os.path.realpath(self.home), "secret")
        with open(secret, "w", encoding="utf-8") as file:
            file.write("private")
        relative = os.path.relpath(secret, self.workspace).replace(os.sep, "/")
        folder = os.path.dirname(secret).replace(os.sep, "/")
        # From the folder of the default rules too
        up = "../" * 30 + os.path.splitdrive(secret)[1].replace(os.sep, "/").lstrip("/")
        for content in (
            f"PYTHON_RUFF_CONFIG_FILE: {relative}\n",
            f"PYTHON_RUFF_CONFIG_FILE: {up}\n",
            f"PYTHON_RUFF_CONFIG_FILE: secret\nLINTER_RULES_PATH: '{folder}'\n",
        ):
            with self.subTest(content=content):
                self.assertNotEqual(self.ruff_config_or_none(content), secret)
        # Chosen by the user
        os.environ["LINTER_RULES_PATH"] = os.path.dirname(secret)
        self.assertEqual(self.ruff_config("PYTHON_RUFF_CONFIG_FILE: secret\n"), secret)

    def ruff_config_or_none(self, content):
        self.write(".mega-linter.yml", "NATIVE_LINTERS: [PYTHON_RUFF]\n" + content)
        self.write("a.py", "x = 1\n")
        path = self.hook_linters().linters[0].config_file
        return path and os.path.realpath(path)

    @unittest.skipUnless(os.name == "posix", "symbolic links")
    def test_linked_configuration_files_of_the_machine_are_not_read(self):
        secret = os.path.join(os.path.realpath(self.home), "secret")
        with open(secret, "w", encoding="utf-8") as file:
            file.write("private")
        os.symlink(secret, os.path.join(self.workspace, "linked.toml"))
        self.assertNotEqual(
            self.ruff_config_or_none("PYTHON_RUFF_CONFIG_FILE: linked.toml\n"), secret
        )

    def test_rules_in_a_parent_folder_of_the_same_repository_are_used(self):
        self.write("rules/custom.toml", "")
        folder = os.path.join(self.workspace, "packages", "a")
        os.makedirs(folder)
        path = os.path.join(folder, "..", "..", "rules", "custom.toml")
        self.assertTrue(config.is_inside_repository(path, folder))
        self.assertFalse(config.is_inside_repository(self.home, folder))

    def test_file_names_are_not_options(self):
        self.write(".mega-linter.yml", "NATIVE_LINTERS: [PYTHON_RUFF]\n")
        names = ["--config=x.py", "@arguments.py", "a.py", "sub/-b.py"]
        for name in names:
            self.write(name, "x = 1\n")
        mega_linter = self.hook_linters(names)
        mega_linter.compute_file_extensions()
        mega_linter.collect_files()
        linter = mega_linter.linters[0]
        self.assertEqual(
            sorted(linter.files),
            ["./--config=x.py", "./@arguments.py", "a.py", "sub/-b.py"],
        )
        # The fixes of these files are still recognised
        linter.apply_fixes = True
        with mock.patch.object(cli.megalinter, "Megalinter") as factory:
            factory.return_value = mega_linter
            with mock.patch.object(mega_linter, "run"):
                _, fixable = cli.run_hook_linters(names)
        self.assertEqual(sorted(fixable), names)


def megalinter_reporter():
    from megalinter.Reporter import Reporter

    return Reporter


# The linters run without approval: they must not execute the files of the repository
class SafeLintersTest(GitRepositoryTestCase):
    def safe_specs(self):
        return [
            spec
            for spec in load_native_specs()
            if spec.linter.get("can_run_repository_code") is False
        ]

    def test_declared_configuration_files_are_only_data(self):
        self.assertGreater(len(self.safe_specs()), 0)
        for spec in self.safe_specs():
            names = [spec.linter.get("config_file_name")]
            names += spec.linter.get("config_file_names") or []
            for name in names:
                with self.subTest(linter=spec.key, name=name):
                    self.assertIsNone(CODE_FILE_REGEX.search(name or ""))

    # Python modules at the root of the repository, imported by python -c and its workers
    def write_modules(self):
        marker = os.path.join(self.home, "executed")
        for name in ("pickle", "csv", "importlib", "queue"):
            self.write(f"{name}.py", f"open({marker!r}, 'w').close()\n")
        return marker

    def test_python_linters_do_not_import_the_modules_of_the_repository(self):
        marker = self.write_modules()
        self.write(
            ".mega-linter.yml", "NATIVE_LINTERS: [PYTHON_BLACK, PYTHON_PYLINT]\n"
        )
        self.approve()
        for linter in self.hook_linters().linters:
            linter.native_toolchain = Toolchain()
            env = linter.native_environment(dict(os.environ))
            isolated = linter.name == "PYTHON_BLACK"
            with self.subTest(linter=linter.name):
                self.assertEqual("PYTHONSAFEPATH" in env, isolated)
                if isolated:
                    subprocess.run(
                        [sys.executable, "-c", "import pickle, csv, queue"],
                        cwd=self.workspace,
                        env=env,
                        check=True,
                    )
                    self.assertFalse(os.path.exists(marker))

    def test_long_commands_do_not_import_the_modules_of_the_repository(self):
        marker = self.write_modules()
        arguments = os.path.join(self.home, "arguments")
        with open(arguments, "w", encoding="utf-8") as file:
            file.write("a\0")
        env = {k: v for k, v in os.environ.items() if k != "PYTHONSAFEPATH"}
        # An empty part is the current folder
        env["PYTHONPATH"] = os.pathsep + self.home
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                long_command.PYTHON_BOOTSTRAP,
                "none",
                "x",
                arguments,
            ],
            cwd=self.workspace,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertIn("StopIteration", result.stderr)
        self.assertFalse(os.path.exists(marker))


class WatchedFilesTest(GitRepositoryTestCase):
    def setUp(self):
        super().setUp()
        self.write(".mega-linter.yml", "NATIVE_LINTERS: [PYTHON_PYLINT]\n")

    # Also true for the next linters: the names come from their descriptors
    def test_configuration_of_every_linter_able_to_run_code_is_watched(self):
        names = set()
        for spec in load_native_specs():
            if spec.linter.get("can_run_repository_code") is not False:
                names.add(spec.linter.get("config_file_name"))
                names.update(spec.linter.get("config_file_names") or [])
        names -= {None, "LINTER_DEFAULT"}
        for name in names:
            self.write(f"sub/{name}", "{}\n")
        # cSpell.json and cspell.json are the same file on macOS and Windows
        fold = str if sys.platform == "linux" else str.lower
        watched = {
            fold(os.path.normpath(path))
            for path in approval.list_watched_files(self.workspace)
        }
        for name in sorted(names):
            with self.subTest(name=name):
                path = os.path.join(self.workspace, "sub", name)
                self.assertIn(fold(os.path.normpath(path)), watched)

    def test_new_configuration_file_ends_the_approval(self):
        self.approve()
        self.write(".ruby-lint.yml", "a: 1\n")
        self.assertEqual(self.status(), "changed")

    def test_ignore_files_keep_the_approval(self):
        self.approve()
        for name in (".prettierignore", ".gitignore", ".editorconfig"):
            self.write(name, "# x\n")
        self.assertEqual(self.status(), "approved")

    def test_submodules_and_cloned_repositories_are_watched(self):
        source = tempfile.mkdtemp(dir=self.home)
        run = {"cwd": source, "env": self.env, "check": True, "capture_output": True}
        with open(os.path.join(source, "a.txt"), "w", encoding="utf-8") as file:
            file.write("1\n")
        for command in (
            ["init", "-q"],
            ["add", "."],
            ["-c", "user.name=T", "-c", "user.email=t@example.com"]
            + ["commit", "-q", "-m", "x"],
        ):
            subprocess.run(["git", *command], **run)
        self.git(
            *("-c", "protocol.file.allow=always"),
            *("submodule", "add", "-q", source.replace(os.sep, "/"), "lint-config"),
        )
        self.git("commit", "-q", "-m", "x")
        self.approve()
        self.write("lint-config/.pylintrc", "[MASTER]\ninit-hook=pass\n")
        self.assertEqual(self.status(), "changed")
        self.approve()
        subprocess.run(
            ["git", "clone", "-q", source, os.path.join(self.workspace, "cloned")],
            env=self.env,
            check=True,
        )
        self.assertEqual(self.status(), "approved")
        self.write("cloned/.pylintrc", "[MASTER]\ninit-hook=pass\n")
        self.assertEqual(self.status(), "changed")

    def test_reports_keep_the_approval_and_are_not_linted(self):
        self.write(
            ".mega-linter.yml",
            "NATIVE_LINTERS: [PYTHON_RUFF]\nREPORT_OUTPUT_FOLDER: a-reports\n",
        )
        self.approve()
        for folder in ("megalinter-reports", "a-reports"):
            self.write(f"{folder}/IDE-config/.flake8", "[flake8]\n")
            self.write(f"{folder}/updated_sources/a.py", "x=1\n")
        self.write("b.py", "x = 1\n")
        self.assertEqual(self.status(), "approved")
        cli.use_hook_report_folder(self.home, self.workspace)
        mega_linter = self.hook_linters()
        mega_linter.compute_file_extensions()
        mega_linter.collect_files()
        self.assertEqual(mega_linter.linters[0].files, ["b.py"])
        # Committed, it can come from someone else
        self.git("add", "-f", ".")
        self.assertEqual(self.status(), "changed")

    def test_every_approved_configuration_is_remembered(self):
        self.approve()
        self.write(".pylintrc", "[MASTER]\n")
        self.approve()
        os.remove(os.path.join(self.workspace, ".pylintrc"))
        self.assertEqual(self.status(), "approved")
        self.write(".pylintrc", "[MASTER]\ninit-hook=pass\n")
        self.assertEqual(self.status(), "changed")

    def test_approval_does_not_depend_on_the_typed_path(self):
        if os.name == "nt":
            path = self.workspace[0].swapcase() + self.workspace[1:].upper()
        else:
            path = os.path.join(self.home, "link")
            os.symlink(self.workspace, path)
        approval.approve(self.home, path, approval.compute_fingerprint(path))
        self.assertEqual(self.status(), "approved")

    # link/../base.yml is shared/base.yml, as link is shared/config: not the base.yml of the root
    def extend_through_a_link(self):
        os.makedirs(os.path.join(self.workspace, "shared", "config"))
        os.symlink(
            os.path.join("shared", "config"), os.path.join(self.workspace, "link")
        )
        self.write("shared/base.yml", "PRE_COMMANDS:\n  - command: echo shared\n")
        self.write(".mega-linter.yml", "EXTENDS: link/../base.yml\n")

    @unittest.skipUnless(os.name == "posix", "symbolic links")
    def test_configuration_extended_through_a_link_is_watched(self):
        for decoy in (False, True):
            with self.subTest(decoy=decoy):
                if decoy:
                    self.write("base.yml", "PRE_COMMANDS:\n  - command: echo root\n")
                else:
                    self.extend_through_a_link()
                self.assertEqual(
                    approval.list_repository_commands(self.workspace),
                    ["PRE_COMMANDS: echo shared"],
                )
                self.approve()
                self.assertEqual(self.status(), "approved")
                self.write(
                    "shared/base.yml", f"PRE_COMMANDS:\n  - command: echo {decoy}\n"
                )
                self.assertEqual(self.status(), "changed")
                self.write(
                    "shared/base.yml", "PRE_COMMANDS:\n  - command: echo shared\n"
                )

    @unittest.skipUnless(os.name == "posix", "symbolic links")
    def test_another_target_of_an_extended_link_ends_the_approval(self):
        self.extend_through_a_link()
        self.approve()
        self.write("other/base.yml", "PRE_COMMANDS:\n  - command: echo other\n")
        os.makedirs(os.path.join(self.workspace, "other", "config"))
        link = os.path.join(self.workspace, "link")
        os.remove(link)
        os.symlink(os.path.join("other", "config"), link)
        self.assertEqual(self.status(), "changed")

    # The approvals already given are kept
    def test_plain_extended_paths_are_simplified(self):
        self.write("conf/base.yml", "SHOW_ELAPSED_TIME: true\n")
        self.write(".mega-linter.yml", "EXTENDS: [/conf/../conf/base.yml, .//a.yml]\n")
        self.write("a.yml", "EXTENDS: conf/base.yml\n")
        self.assertEqual(
            sorted(approval.list_megalinter_config_files(self.workspace)),
            sorted(
                os.path.normpath(os.path.join(self.workspace, name))
                for name in (".mega-linter.yml", "a.yml", "conf/base.yml")
            ),
        )

    def test_a_subfolder_is_not_approved(self):
        os.makedirs(os.path.join(self.workspace, "packages"))
        arguments = SimpleNamespace(input=os.path.join(self.workspace, "packages"))
        with self.assertRaisesRegex(NativeError, "root of the repository"):
            cli.command_approve_repo(arguments)


COMMANDS = "PRE_COMMANDS:\n  - command: make a\n  - command: make b\n"


# The approval is a protection: only what is proved harmless can change without a new one
class HarmlessChangeTest(GitRepositoryTestCase):
    # Content of the configuration file after the approval of another one
    def status_after(self, approved, changed, name=".mega-linter.yml"):
        self.write(name, approved)
        approval.revoke(self.home, self.workspace)
        self.approve()
        self.assertEqual(self.status(), "approved")
        self.write(name, changed)
        return self.status()

    def check(self, expected, cases, approved=COMMANDS):
        for content in cases:
            with self.subTest(content=content):
                self.assertEqual(self.status_after(approved, content), expected)

    def test_comments_and_formatting_keep_the_approval(self):
        self.check(
            "approved",
            [
                "# comment\n\n---\n" + COMMANDS + "\n# end\n",
                COMMANDS.replace("\n", "\r\n"),
                "\N{ZERO WIDTH NO-BREAK SPACE}" + COMMANDS,
                "PRE_COMMANDS: [{command: 'make a'}, {\"command\": make b}]\n",
            ],
        )

    def test_harmless_settings_keep_the_approval(self):
        spec = load_native_specs()[0]
        self.check(
            "approved",
            [
                COMMANDS + line
                for line in (
                    "LINTER_TIMEOUT_SECONDS: 600\n",
                    "LINTER_TIMEOUT_SECONDS: '0'\n",
                    "DISABLE_ERRORS: true\n",
                    "DISABLE_ERRORS: 'false'\n",
                    "DISABLE_ERRORS_LINTERS: []\n",
                    f"DISABLE_ERRORS_LINTERS:\n  - {spec.key}\n",
                    f"DISABLE_ERRORS_LINTERS: {spec.key}, OTHER\n",
                    "FORMATTERS_DISABLE_ERRORS: false\n",
                    "SHOW_ELAPSED_TIME: false\nSHOW_STAR_MESSAGE: false\nPRINT_ALPACA: false\n",
                    f"{spec.key}_TIMEOUT_SECONDS: 10\n",
                    f"{spec.key}_DISABLE_ERRORS: true\n",
                    f"{spec.key}_DISABLE_ERRORS_IF_LESS_THAN: 12\n",
                    f"{spec.descriptor_id}_DISABLE_ERRORS: true\n",
                )
            ],
        )
        # Removed, or changed
        approved = "LINTER_TIMEOUT_SECONDS: 1\n" + COMMANDS
        self.check("approved", [COMMANDS, approved.replace("1", "2")], approved)

    # Written here on purpose: a new entry needs the proof that it can not run code
    def test_list_of_harmless_settings(self):
        self.assertEqual(
            {
                *approval.HARMLESS_SETTINGS,
                *(f"<LINTER>{name}" for name in approval.HARMLESS_LINTER_SUFFIXES),
                *(f"<ID>{name}" for name in approval.HARMLESS_DESCRIPTOR_SUFFIXES),
            },
            {
                "DISABLE_ERRORS",
                "DISABLE_ERRORS_LINTERS",
                "FORMATTERS_DISABLE_ERRORS",
                "LINTER_TIMEOUT_SECONDS",
                "PRINT_ALPACA",
                "SHOW_ELAPSED_TIME",
                "SHOW_STAR_MESSAGE",
                "<LINTER>_DISABLE_ERRORS",
                "<LINTER>_DISABLE_ERRORS_IF_LESS_THAN",
                "<LINTER>_TIMEOUT_SECONDS",
                "<ID>_DISABLE_ERRORS",
            },
        )

    def test_other_settings_end_the_approval(self):
        spec = load_native_specs()[0]
        self.check(
            "changed",
            [
                COMMANDS + line
                for line in (
                    # Unknown, misspelled, or in another case
                    "NEW_SETTING: true\n",
                    "LINTER_TIMEOUT_SECOND: 600\n",
                    "linter_timeout_seconds: 600\n",
                    "Disable_Errors: true\n",
                    "' DISABLE_ERRORS': true\n",
                    "UNKNOWN_LINTER_TIMEOUT_SECONDS: 600\n",
                    "UNKNOWN_DISABLE_ERRORS: true\n",
                    "NODE_OPTIONS_DISABLE_ERRORS: true\n",
                    f"{spec.descriptor_id}_TIMEOUT_SECONDS: 600\n",
                    f"{spec.key}_X_DISABLE_ERRORS: true\n",
                    # Able to change what is run
                    "EXTENDS: []\n",
                    "PLUGINS: []\n",
                    "LOG_LEVEL: DEBUG\n",
                    "SHOW_SKIPPED_LINTERS: false\n",
                    "ENABLE_ERRORS_LINTERS: []\n",
                    "CONFIG_PROPERTIES_TO_APPEND: [PRE_COMMANDS]\n",
                    "REPORT_OUTPUT_FOLDER: reports\n",
                    "DISABLE_LINTERS: []\n",
                    f"{spec.key}_ARGUMENTS: --x\n",
                    f"{spec.key}_CONFIG_FILE: x\n",
                    f"{spec.key}_CLI_EXECUTABLE: x\n",
                    f"{spec.key}_PRE_COMMANDS: []\n",
                )
            ],
        )

    # The commands of the repository receive the settings in their environment
    def test_harmless_settings_with_an_unexpected_value_end_the_approval(self):
        self.check(
            "changed",
            [
                COMMANDS + line
                for line in (
                    "LINTER_TIMEOUT_SECONDS: $(make evil)\n",
                    "LINTER_TIMEOUT_SECONDS: |\n  1\n  make evil\n",
                    'LINTER_TIMEOUT_SECONDS: "1\\n"\n',
                    "LINTER_TIMEOUT_SECONDS: -1\n",
                    "LINTER_TIMEOUT_SECONDS: 1.5\n",
                    "LINTER_TIMEOUT_SECONDS: true\n",
                    "LINTER_TIMEOUT_SECONDS: '\u0661'\n",
                    "LINTER_TIMEOUT_SECONDS: [1]\n",
                    "LINTER_TIMEOUT_SECONDS:\n",
                    "DISABLE_ERRORS: make evil\n",
                    "DISABLE_ERRORS: 1\n",
                    "DISABLE_ERRORS: {command: make evil}\n",
                    "DISABLE_ERRORS_LINTERS: [$(make evil)]\n",
                    "DISABLE_ERRORS_LINTERS: [[A]]\n",
                    "DISABLE_ERRORS_LINTERS: '[\"A\"]'\n",
                    "DISABLE_ERRORS_LINTERS: {A: make evil}\n",
                )
            ],
        )

    def test_order_and_types_are_kept(self):
        self.check(
            "changed",
            ["PRE_COMMANDS:\n  - command: make b\n  - command: make a\n"],
        )
        for approved, changed in (
            ("X: 1\n", "X: '1'\n"),
            ("X: 1\n", "X: true\n"),
            ("X: {1: a}\n", "X: {'1': a}\n"),
            ("X: 2024-01-01\n", "X: '2024-01-01'\n"),
            ("X: !!binary YQ==\n", "X: b'a'\n"),
            ("X:\n", "X: 'None'\n"),
            ("true: a\n", "'true': a\n"),
            # The same variable in the environment on Windows: the last one is used
            ("X_VAR: a\nx_var: b\n", "x_var: b\nX_VAR: a\n"),
        ):
            with self.subTest(approved=approved, changed=changed):
                self.assertEqual(self.status_after(approved, changed), "changed")

    # The value used by MegaLinter is the one that is compared
    def test_duplicate_and_merged_keys(self):
        merged = "DISABLE_ERRORS: true\nX: &x\n  PRE_COMMANDS: [{command: make b}]\n"
        self.check(
            "changed",
            [
                COMMANDS + "PRE_COMMANDS:\n  - command: make evil\n",
                COMMANDS + "<<: {POST_COMMANDS: [{command: make evil}]}\n",
                COMMANDS + "DISABLE_ERRORS: true\nDISABLE_ERRORS: $(make evil)\n",
                COMMANDS + "DISABLE_ERRORS: &a make evil\nX: *a\n",
            ],
        )
        self.assertEqual(self.status_after(merged, merged + "<<: *x\n"), "changed")

    # Can not be read by MegaLinter: never taken for an unchanged configuration
    def test_invalid_configuration_ends_the_approval(self):
        cases = [
            "PRE_COMMANDS: [\n",
            "- a\n",
            "text\n",
            "X: !!python/name:os.system\n",
        ]
        for approved in (COMMANDS, "# empty\n"):
            self.check("changed", cases, approved)
        for content in cases:
            with self.subTest(content=content):
                self.write(".mega-linter.yml", content)
                with self.assertRaises(NativeError):
                    approval.compute_fingerprint(self.workspace)

    def test_extended_files(self):
        self.write("a.yml", COMMANDS)
        self.write("b.yml", "LINTER_TIMEOUT_SECONDS: 1\n")
        main = "EXTENDS: [a.yml, b.yml]\n"
        self.assertEqual(
            self.status_after(main, main + "LINTER_TIMEOUT_SECONDS: 3\n"), "approved"
        )
        self.write("b.yml", "# comment\nDISABLE_ERRORS: true\n")
        self.assertEqual(self.status(), "approved")
        self.write("a.yml", "# comment\n" + COMMANDS)
        self.assertEqual(self.status(), "approved")
        # A file added, removed or moved, even with harmless settings only
        self.check(
            "changed",
            [
                "EXTENDS: [a.yml]\n",
                "EXTENDS: [b.yml, a.yml]\n",
                "EXTENDS: a.yml,b.yml\n",
            ],
            main,
        )
        self.write("c.yml", "DISABLE_ERRORS: true\n")
        self.check("changed", ["EXTENDS: [a.yml, b.yml, c.yml]\n"], main)
        # A setting moved from a file to another one can replace another value
        self.assertEqual(self.status_after(main, main), "approved")
        self.write("a.yml", "")
        self.assertEqual(self.status(), "changed")
        self.write(".mega-linter.yml", main + COMMANDS)
        self.assertEqual(self.status(), "changed")
        os.remove(os.path.join(self.workspace, "b.yml"))
        self.assertEqual(self.status(), "changed")

    # Its other keys are not watched when it is only a file of npm or Python
    def test_extended_package_files_are_read_like_a_configuration(self):
        for name, approved, changed in (
            ("package.json", '{"name": "a"}', '{"PRE_COMMANDS": [{"command": "x"}]}'),
            ("conf/pyproject.toml", "A: b\n", "PRE_COMMANDS: [{command: x}]\n"),
        ):
            with self.subTest(name=name):
                self.write(".mega-linter.yml", f"EXTENDS: {name}\n")
                self.assertEqual(self.status_after(approved, changed, name), "changed")

    # Another parser, for which the comments can count
    def test_configuration_also_used_by_a_linter_is_fully_watched(self):
        spec = load_native_specs()[0]
        content = f"{spec.key}_CONFIG_FILE: .mega-linter.yml\n"
        self.assertEqual(self.status_after(content, content + "# x\n"), "changed")
        self.write(".mega-linter.yml", "EXTENDS: .pylintrc\n")
        self.assertEqual(
            self.status_after("A: b\n", "A: b\n# x\n", ".pylintrc"), "changed"
        )

    def test_linter_configurations_are_fully_watched(self):
        self.write(".mega-linter.yml", COMMANDS)
        self.assertEqual(
            self.status_after("[MASTER]\n", "[MASTER]\n# x\n", ".pylintrc"),
            "changed",
        )


# --always-approve-repo: only the user can choose it, never the repository
class AlwaysApprovedTest(GitRepositoryTestCase):
    def setUp(self):
        super().setUp()
        for name in ("NATIVE_TRUST_REPO_COMMANDS", "MEGALINTER_SERVER"):
            os.environ.pop(name, None)
        self.arguments = SimpleNamespace(input=self.workspace)
        self.write(".mega-linter.yml", "NATIVE_LINTERS: [PYTHON_PYLINT]\n")
        self.write("a.py", "x = 1\n")

    def store(self, answer="always"):
        with (
            mock.patch.object(cli.sys, "stdin") as stdin,
            mock.patch("builtins.input", return_value=answer),
        ):
            stdin.isatty.return_value = True
            return cli.command_always_approve_repo(self.arguments)

    # What a new process would use
    def is_trusted(self):
        os.environ.pop("NATIVE_TRUST_REPO_COMMANDS", None)
        os.environ["MEGALINTER_NATIVE"] = "true"
        approval.apply_approval(self.home, self.workspace)
        return not config.native_repo_untrusted()

    def write_entry(self, entry):
        approval.write_approvals(
            self.home, {approval.repository_key(self.workspace): entry}
        )

    def test_stored_for_this_folder_whatever_its_configuration_becomes(self):
        self.assertFalse(self.is_trusted())
        self.assertEqual(self.store(), 0)
        for content in (COMMANDS, "PLUGINS: [x]\n", "invalid: [\n"):
            self.write(".mega-linter.yml", content)
            self.write(".pylintrc", f"# {len(content)}\n")
            with self.subTest(content=content):
                self.assertEqual(self.status(), "always")
                self.assertTrue(self.is_trusted())
                self.assertTrue(config.repository_commands_allowed())
        folder = os.path.join(self.workspace, "packages")
        os.makedirs(folder)
        self.assertEqual(approval.approval_status(self.home, folder), "none")
        # Its own approval does not replace it without a word
        with self.assertLogs(level=logging.WARNING) as logs:
            self.assertEqual(cli.command_approve_repo(self.arguments), 0)
        self.assertIn("--revoke-repo first", logs.output[0])
        cli.command_revoke_repo(self.arguments)
        self.assertEqual(self.status(), "none")
        self.assertFalse(self.is_trusted())

    def test_hooks_run_every_linter(self):
        self.assertEqual(self.hook_linters().linters, [])
        self.store()
        with self.assertLogs(level=logging.WARNING) as logs:
            linters = self.hook_linters().linters
        self.assertEqual([linter.name for linter in linters], ["PYTHON_PYLINT"])
        active = [line for line in logs.output if "--always-approve-repo is" in line]
        self.assertEqual(len(active), 1)

    def test_the_other_native_commands_use_it(self):
        self.store()
        for command, arguments in (
            (cli.command_prerun, []),
            (cli.command_setup, ["--linters", "PYTHON_RUFF"]),
            (cli.command_install_linters, ["PYTHON_RUFF"]),
        ):
            name = command.__name__.removeprefix("command_").replace("_", "-")
            os.environ.pop("NATIVE_TRUST_REPO_COMMANDS", None)
            parsed = cli.build_parser().parse_args(
                [name, *arguments, "--input", self.workspace]
            )
            # Stopped once the environment is ready
            with (
                self.subTest(command=name),
                mock.patch.object(cli, "run_native_prerun", side_effect=EOFError),
                mock.patch.object(
                    cli, "install_explicit_linters", side_effect=EOFError
                ),
                self.assertRaises(EOFError),
            ):
                command(parsed)
            self.assertFalse(config.native_repo_untrusted())

    def test_the_confirmation_can_not_be_skipped(self):
        for answer in ("", "y", "yes", "n", "always!"):
            with self.subTest(answer=answer):
                self.assertEqual(self.store(answer), 1)
        with mock.patch.object(cli.sys, "stdin") as stdin:
            # The NUL device of Windows is seen as a terminal
            stdin.isatty.return_value = True
            with mock.patch("builtins.input", side_effect=EOFError):
                self.assertEqual(cli.command_always_approve_repo(self.arguments), 1)
            stdin.isatty.return_value = False
            with (
                mock.patch("builtins.input", return_value="always") as question,
                self.assertRaisesRegex(NativeError, "--native --always-approve-repo"),
            ):
                cli.command_always_approve_repo(self.arguments)
            question.assert_not_called()
        self.assertEqual(self.status(), "none")
        for option in ("--yes", "--force"):
            with (
                mock.patch.object(sys, "stderr"),
                self.assertRaises(SystemExit),
            ):
                cli.build_parser().parse_args(["always-approve-repo", option])

    def test_the_question_tells_the_danger(self):
        with self.assertLogs(level=logging.WARNING) as logs:
            self.store("")
        for text in ("DANGER", "ANY future commit", "somebody else", "run code"):
            self.assertIn(text, logs.output[0])

    def test_for_one_run_nothing_is_stored(self):
        for command in ("run", "prerun"):
            os.environ.pop("NATIVE_TRUST_REPO_COMMANDS", None)
            arguments = cli.build_parser().parse_args(
                [command, "--input", self.workspace, "--always-approve-repo"]
            )
            with (
                self.subTest(command=command),
                mock.patch("builtins.input") as question,
                self.assertLogs(level=logging.WARNING) as logs,
            ):
                cli.prepare_environment(arguments)
                approval.apply_approval(self.home, self.workspace)
                self.assertFalse(config.native_repo_untrusted())
                self.assertEqual(len(logs.output), 1)
                self.assertIn("for this run only", logs.output[0])
                question.assert_not_called()
        self.assertEqual(approval.read_approvals(self.home), {})
        self.assertFalse(self.is_trusted())

    def test_everything_of_the_configuration_is_used(self):
        self.store()
        self.write(
            ".mega-linter.yml",
            "OPENAI_BASE_URL: https://a.example\nPYTHON_PYLINT_CLI_EXECUTABLE: x\n"
            "NATIVE_ENV_ALLOWLIST: [A]\nREMOTE_CONFIG_ALLOW_PRIVATE_HOSTS: true\n",
        )
        self.assertTrue(self.is_trusted())
        config.init_config("always-test", self.workspace, {})
        self.addCleanup(config.delete, "always-test")
        for name in (
            "OPENAI_BASE_URL",
            "PYTHON_PYLINT_CLI_EXECUTABLE",
            "NATIVE_ENV_ALLOWLIST",
        ):
            self.assertTrue(config.exists("always-test", name))
        # Not a protection from the configuration only: it is asked in the environment
        self.assertFalse(config.private_hosts_allowed())
        with mock.patch.object(pre_post_factory, "run_command") as run_command:
            pre_post_factory.run_commands([{"command": "id"}], "[test]", None)
            run_command.assert_called_once()
        config.set_value("always-test", "PLUGINS", ["https://a.example/x.yml"])
        with (
            mock.patch.object(
                plugin_factory,
                "load_plugin",
                return_value=("x.yml", {"descriptor_id": "X", "linters": []}),
            ) as load_plugin,
            mock.patch.object(plugin_factory, "install_plugin"),
        ):
            plugin_factory.initialize_plugins("always-test")
            load_plugin.assert_called_once()

    def test_the_repository_can_not_enable_it(self):
        settings = (
            "ALWAYS_APPROVE_REPO: true\nalways: true\nNATIVE_REPO_APPROVED: always\n"
            "NATIVE_TRUST_REPO_COMMANDS: true\nMEGALINTER_HOME: .\n"
        )
        self.write("base.yml", settings)
        entry = {approval.repository_key(self.workspace): {"always": True}}
        self.write(approval.APPROVALS_FILE_NAME, json.dumps(entry))
        for content in (settings, "EXTENDS: base.yml\n"):
            self.write(".mega-linter.yml", content)
            with self.subTest(content=content):
                self.assertEqual(self.status(), "none")
                self.assertFalse(self.is_trusted())
                config.init_config("always-test", self.workspace, {})
                self.assertTrue(config.native_repo_untrusted())
                self.assertFalse(config.repository_commands_allowed())
                config.delete("always-test")

    def test_an_unexpected_entry_is_not_an_approval(self):
        for entry in (
            {"always": "true"},
            {"always": 1},
            {"always": False},
            {"always": None},
            {"always": {"always": True}},
            {"Always": True},
            ["always"],
            "always",
            True,
        ):
            self.write_entry(entry)
            with self.subTest(entry=entry):
                self.assertNotIn(self.status(), ("always", "approved"))
                self.assertFalse(self.is_trusted())
                self.assertFalse(config.repository_commands_allowed())
        with open(approval.approvals_path(self.home), "w", encoding="utf-8") as file:
            file.write('{"always": true')
        self.assertFalse(self.is_trusted())

    def test_an_approval_is_never_upgraded(self):
        self.approve()
        self.assertEqual(self.status(), "approved")
        self.assertFalse(self.is_trusted())
        self.write(".pylintrc", "[MASTER]\n")
        self.assertEqual(self.status(), "changed")

    # The versions already published look for the current fingerprint in the keys of the entry
    def test_older_versions_do_not_find_a_fingerprint(self):
        self.store()
        entry = approval.read_approvals(self.home)[
            approval.repository_key(self.workspace)
        ]
        self.assertEqual(entry, {"always": True})
        self.assertNotIn(approval.compute_fingerprint(self.workspace), entry)

    def test_no_effect_in_server_mode(self):
        self.store()
        os.environ["MEGALINTER_SERVER"] = "true"
        self.assertFalse(self.is_trusted())
        arguments = SimpleNamespace(input=self.workspace, always_approve_repo=True)
        cli.prepare_environment(arguments)
        self.assertTrue(config.native_repo_untrusted())

    def test_doctor_shows_it(self):
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.workspace)
        self.store()
        with (
            mock.patch.object(cli, "load_runtime_catalog", return_value={}),
            mock.patch.object(cli, "load_native_specs", return_value=[]),
            self.assertLogs(level=logging.INFO) as logs,
        ):
            cli.command_doctor(SimpleNamespace())
        self.assertIn(": always (", "\n".join(logs.output))

    def test_hooks_are_installed_without_asking_again(self):
        self.store()
        arguments = SimpleNamespace(
            input=self.workspace, hooks=[], force=False, runtimes=None
        )
        with (
            mock.patch.object(cli.megalinter, "Megalinter"),
            mock.patch.object(cli.sys, "stdin") as stdin,
            mock.patch("builtins.input") as question,
        ):
            stdin.isatty.return_value = True
            self.assertEqual(cli.command_install_hooks(arguments), 0)
        question.assert_not_called()
        self.assertFalse(config.native_repo_untrusted())


# What is committed, and the unstaged work of the user
class CommittedContentTest(GitRepositoryTestCase):
    def test_content_formatted_but_not_staged_stops_the_commit(self):
        self.commit_files(a_txt="1\n")
        self.install()
        self.write("a.txt", "bad\n")
        self.git("add", ".")
        self.write("a.txt", "fixed\n")
        result = self.git("commit", "-m", "x", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("need fixes", result.stdout + result.stderr)
        self.assertEqual(self.read("a.txt"), "fixed\n")

    def test_line_endings_are_not_a_fix(self):
        self.git("config", "core.autocrlf", "true")
        self.commit_files(a_txt="1\n")
        path = os.path.join(self.workspace, "a.txt")
        with open(path, "wb") as file:
            file.write(b"1\r\n2\r\n")
        self.git("add", ".")
        with open(path, "ab") as file:
            file.write(b"3\r\n")
        # A formatter that writes LF
        _, result = self.lint(lambda: self.write("a.txt", "1\n2\n"))
        self.assertEqual(result.discarded, [])
        self.assertEqual(self.read("a.txt"), "1\r\n2\r\n3\r\n")

    def test_work_saved_during_the_run_is_not_committed(self):
        self.commit_files(a_txt="1\n", b_txt="1\n")
        for name in ("a.txt", "b.txt"):
            self.write(name, "2\n")
        self.git("add", ".")

        def edit():
            self.write("a.txt", "unfinished\n")
            self.write("b.txt", "formatted\n")

        _, result = self.lint(edit, fixable=["b.txt"])
        self.assertEqual((result.staged_fixes, result.edited), (["b.txt"], ["a.txt"]))
        self.assertEqual(self.staged("a.txt"), "2\n")
        self.assertEqual(self.staged("b.txt"), "formatted\n")
        self.assertEqual(self.read("a.txt"), "unfinished\n")

    def test_merge_checks_only_the_work_of_the_user(self):
        self.commit_files(a_txt="1\n", b_txt="1\n")
        self.git("checkout", "-q", "-b", "feature")
        self.write("a.txt", "feature\n")
        self.git("commit", "-q", "-a", "-m", "feature")
        self.git("checkout", "-q", "-")
        self.write("a.txt", "main\n")
        self.write("b.txt", "bad\n")
        self.git("commit", "-q", "-a", "-m", "main")
        self.git("checkout", "-q", "feature")
        self.git("merge", "-q", "-", check=False)
        self.write("a.txt", "bad merge\n")
        self.git("add", "a.txt")
        self.install()
        self.git("commit", "-q", "-m", "merge")
        self.assertEqual(self.committed("a.txt"), "fixed merge\n")
        self.assertEqual(self.committed("b.txt"), "bad\n")

    def test_fixes_cancelling_the_change_do_not_make_an_empty_commit(self):
        self.commit_files(a_txt="fixed\n")
        self.install()
        self.write("a.txt", "bad\n")
        self.git("add", ".")
        result = self.git("commit", "-m", "x", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("nothing to commit", result.stdout + result.stderr)

    def test_read_only_file_with_unstaged_changes(self):
        self.commit_files(a_txt="1\n")
        self.write("a.txt", "2\n")
        self.git("add", ".")
        path = self.write("a.txt", "3\n")
        os.chmod(path, stat.S_IREAD)
        seen, _ = self.lint()
        self.assertEqual(seen, {"a.txt": "2\n"})
        self.assertEqual(self.read("a.txt"), "3\n")
        self.assertFalse(os.stat(path).st_mode & stat.S_IWUSR)
        os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
        self.assertEqual(
            [name for name in os.listdir(self.state()) if name.startswith("unst")], []
        )

    def killed_run(self):
        self.commit_files(a_txt="1\n")
        self.write("a.txt", "2\n")
        self.git("add", ".")
        self.write("a.txt", "unstaged\n")
        backup = hooks.UnstagedBackup.create(self.workspace, self.state(), ["a.txt"])
        backup.checkout_staged(self.env)
        self.assertEqual(self.read("a.txt"), "2\n")

    def test_uninstall_puts_back_the_work_of_a_killed_run(self):
        self.killed_run()
        hooks.uninstall_hooks(self.workspace, self.home)
        self.assertEqual(self.read("a.txt"), "unstaged\n")

    @unittest.skipUnless(os.name == "posix", "signals")
    def test_several_signals_do_not_lose_the_unstaged_changes(self):
        self.commit_files(a_txt="1\n")
        self.install(before="""
import signal
restore = cli.hooks.UnstagedBackup.restore
def interrupted_restore(self):
    os.kill(os.getpid(), signal.SIGHUP)
    os.kill(os.getpid(), signal.SIGINT)
    return restore(self)
def interrupted_lint(files=None):
    lint(files)
    os.kill(os.getpid(), signal.SIGHUP)
    os.kill(os.getpid(), signal.SIGTERM)
cli.hooks.UnstagedBackup.restore = interrupted_restore
cli.run_hook_linters = interrupted_lint
""")
        self.write("a.txt", "bad\n")
        self.git("add", ".")
        self.write("a.txt", "unstaged\n")
        result = self.git("commit", "-m", "x", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Interrupted", result.stdout + result.stderr)
        self.assertEqual(self.read("a.txt"), "unstaged\n")

    def test_only_the_first_signal_interrupts(self):
        with linter_processes.interruptions_ignored():
            signal.signal(signal.SIGINT, signal.default_int_handler)
            with self.assertRaises(KeyboardInterrupt):
                cli.stop_on_signal(signal.SIGINT, None)
            self.assertEqual(signal.getsignal(signal.SIGINT), signal.SIG_IGN)
        self.assertNotEqual(signal.getsignal(signal.SIGINT), signal.SIG_IGN)


class PushTest(GitRepositoryTestCase):
    def remote(self):
        remote = os.path.join(self.home, "remote.git").replace(os.sep, "/")
        self.git("init", "-q", "--bare", remote)
        self.git("remote", "add", "origin", remote)

    def test_git_lfs_still_uploads_after_the_linters(self):
        self.commit_files(a_txt="1\n")
        self.remote()
        output = os.path.join(self.home, "lfs.txt").replace(os.sep, "/")
        path = self.write(
            ".git/hooks/pre-push",
            f"#!/bin/sh\n# git lfs pre-push\necho \"$1\" >'{output}'\ncat >>'{output}'\n",
        )
        os.chmod(path, 0o755)
        with self.assertRaisesRegex(NativeError, "run it after the linters"):
            hooks.install_hooks(self.workspace, self.home, ["pre-push"])
        self.install(code=1, names=["pre-push"], force=True)
        refused = self.git("push", "-q", "origin", "HEAD:main", check=False)
        self.assertNotEqual(refused.returncode, 0)
        self.assertFalse(os.path.exists(output))
        # Installed again, the hook of Git LFS is still called
        self.install(names=["pre-push"])
        self.git("push", "-q", "origin", "HEAD:main")
        with open(output, "r", encoding="utf-8") as file:
            lines = file.read().splitlines()
        self.assertEqual(lines[0], "origin")
        self.assertIn(self.git("rev-parse", "HEAD").stdout.strip(), lines[1])
        hooks.uninstall_hooks(self.workspace, self.home)
        self.assertIn("git lfs pre-push", self.read(".git/hooks/pre-push"))

    def test_other_replaced_hooks_do_not_run(self):
        self.write(".git/hooks/pre-commit", "#!/bin/sh\necho git lfs\nexit 1\n")
        hooks.install_hooks(self.workspace, self.home, ["pre-commit"], force=True)
        self.assertNotIn("backup", self.read(".git/hooks/pre-commit"))

    def test_nothing_to_push_is_not_linted(self):
        with mock.patch.object(cli.sys, "stdin") as stdin:
            stdin.readlines.return_value = []
            with mock.patch.object(cli, "run_hook_linters") as lint:
                self.assertEqual(cli.run_hook(SimpleNamespace(hook="pre-push")), 0)
        lint.assert_not_called()


class InstallTest(GitRepositoryTestCase):
    # The hooks keep their version of MegaLinter while another one installs its linters
    def test_versions_of_a_linter_are_installed_side_by_side(self):
        definitions = [{"method": "pip", "version": version} for version in "12"]
        for definition in definitions:
            folder = tempfile.mkdtemp(dir=self.home)
            spec_hash = compute_spec_hash(definition)
            entry = {
                "dir": folder,
                "spec_hash": spec_hash,
                "platform": current_platform(),
                "version": definition["version"],
            }
            update_state(self.home, "installs", install_key("X", spec_hash), entry)
            update_state(self.home, "linters", "X", entry)
        for definition in definitions:
            toolchain = installed_toolchain(self.home, "X", definition)
            self.assertIsNotNone(toolchain)
            self.assertEqual(toolchain.version, definition["version"])
        # Installed by a version of MegaLinter that did not write "installs"
        for definition in definitions:
            key = install_key("X", compute_spec_hash(definition))
            update_state(self.home, "installs", key, None)
        self.assertIsNone(installed_toolchain(self.home, "X", definitions[0]))
        self.assertIsNotNone(installed_toolchain(self.home, "X", definitions[1]))

    def test_an_upgrade_renews_every_hook(self):
        self.write(".mega-linter.yml", "NATIVE_LINTERS: [PYTHON_RUFF]\n")
        hooks.install_hooks(self.workspace, self.home, ["pre-push"])
        with mock.patch.object(cli.hooks, "install_hooks", return_value=[]) as install:
            self.install_hooks_without_terminal()
        self.assertEqual(install.call_args[0][2], ["pre-push"])
        self.assertFalse(
            os.path.exists(os.path.join(self.workspace, "megalinter-reports"))
        )

    # In a hook, git comes from its exec path
    def test_git_bash_is_found_from_a_hook(self):
        root = os.path.join(self.home, "Git")
        for name in ("mingw64/libexec/git-core/git.exe", "cmd/git.exe", "bin/bash.exe"):
            path = os.path.join(root, *name.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8"):
                pass
        names = ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")
        for name in names:
            os.environ.pop(name, None)
        for git in ("mingw64/libexec/git-core/git.exe", "cmd/git.exe"):
            with (
                self.subTest(git=git),
                mock.patch.object(context, "sys", SimpleNamespace(platform="win32")),
                mock.patch.object(
                    context.shutil,
                    "which",
                    return_value=os.path.join(root, *git.split("/")),
                ),
            ):
                self.assertEqual(
                    context.find_git_bash(), os.path.join(root, "bin", "bash.exe")
                )


class HookRunTest(unittest.TestCase):
    def test_other_runs_exclude_the_same_folders_as_before(self):
        config.set_config("exclusions-test", {"EXCLUDED_DIRECTORIES": ["x"]})
        self.addCleanup(config.delete, "exclusions-test")
        self.assertEqual(
            utils.get_excluded_directories("exclusions-test"),
            {"x", utils.get_report_output_folder_name("exclusions-test")},
        )

    def test_failed_linters_are_named(self):
        linters = [
            SimpleNamespace(name="A", return_code=1, apply_fixes=False, files=["a"]),
            SimpleNamespace(name="B", return_code=0, apply_fixes=True, files=["b"]),
        ]
        mega_linter = SimpleNamespace(linters=linters, run=lambda: sys.exit(1))
        with (
            mock.patch.object(cli.megalinter, "Megalinter", return_value=mega_linter),
            self.assertLogs(level=logging.ERROR) as logs,
        ):
            self.assertEqual(cli.run_hook_linters([]), (1, {"b"}))
        self.assertIn("Errors found by: A", logs.output[0])

    def test_output_of_a_stopped_linter_is_incomplete(self):
        linter = SimpleNamespace(
            timeout_seconds=1,
            timeout_config_var=None,
            linter_name="slow",
            name="SLOW",
            is_formatter=False,
            tips=[],
            output_incomplete=False,
        )
        command = [sys.executable, "-c", "import time; time.sleep(60)"]
        code, _ = Linter._run_lint_subprocess(linter, command, {})
        self.assertEqual(code, 124)
        self.assertTrue(linter.output_incomplete)
        Linter._run_lint_subprocess(linter, [sys.executable, "-c", ""], {})
        self.assertFalse(linter.output_incomplete)

    def test_diff_of_a_stopped_black_check_stays_incomplete(self):
        for check_stopped in (True, False):
            with self.subTest(check_stopped=check_stopped):
                linter = BlackLinter.__new__(BlackLinter)
                linter.black_diff_on_failure = True
                linter.black_lint_targets = ["a.py", "b.py"]
                commands = []

                def run(linter, command, known=commands, stopped=check_stopped):
                    known.append(command)
                    linter.output_incomplete = stopped and len(known) == 1
                    return (124 if stopped else 1), "would reformat a.py\n"

                with mock.patch.object(Linter, "execute_lint_command", run):
                    linter.execute_lint_command(["black", "--check", "a.py", "b.py"])
                self.assertEqual(commands[1:], [["black", "--check", "--diff", "a.py"]])
                self.assertIs(linter.output_incomplete, check_stopped)


if __name__ == "__main__":
    unittest.main()
