import json
import logging
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from megalinter import (
    Linter,
    cli,
    config,
    linter_processes,
    pre_post_factory,
    utils,
)
from megalinter.native import approval, hooks, selection
from megalinter.native.context import NativeError
from megalinter.tests.test_megalinter.native.git_repository import GitRepositoryTestCase


class StagedFilesTest(GitRepositoryTestCase):
    def test_nothing_staged_runs_nothing(self):
        self.commit_files(a_txt="1\n")
        self.write("a.txt", "2\n")
        seen, result = self.lint()
        self.assertEqual((seen, result), ({}, None))

    def test_only_staged_files_are_linted_first_commit_included(self):
        self.write("a.txt", "1\n")
        self.write("with, comma é.txt", "1\n")
        self.git("add", ".")
        self.write("untracked.txt", "1\n")
        seen, _ = self.lint()
        self.assertEqual(sorted(seen), ["a.txt", "with, comma é.txt"])

    def test_deleted_files_are_not_linted(self):
        self.commit_files(a_txt="1\n", b_txt="1\n")
        self.git("rm", "-q", "a.txt")
        self.write("b.txt", "2\n")
        self.git("add", ".")
        self.assertEqual(list(self.lint()[0]), ["b.txt"])

    def test_staged_content_is_linted_and_unstaged_changes_come_back(self):
        self.commit_files(a_txt="1\n")
        self.write("a.txt", "staged\n")
        self.git("add", ".")
        path = self.write("a.txt", "unstaged\r\nkept as is")
        os.utime(path, (1_600_000_000, 1_600_000_000))
        seen, result = self.lint()
        self.assertEqual(seen, {"a.txt": "staged\n"})
        self.assertEqual(self.read("a.txt"), "unstaged\r\nkept as is")
        self.assertEqual(int(os.path.getmtime(path)), 1_600_000_000)
        self.assertEqual(self.staged("a.txt"), "staged\n")
        self.assertEqual(result.discarded, [])
        self.assertEqual(self.backups(), [])

    def backups(self):
        return [name for name in os.listdir(self.state()) if "unstaged-" in name]

    def test_staged_file_deleted_in_the_working_tree_stays_deleted(self):
        self.write("a.txt", "staged\n")
        self.git("add", ".")
        os.remove(os.path.join(self.workspace, "a.txt"))
        self.assertEqual(self.lint()[0], {"a.txt": "staged\n"})
        self.assertFalse(os.path.exists(os.path.join(self.workspace, "a.txt")))

    def test_unstaged_changes_come_back_when_the_run_fails(self):
        self.write("a.txt", "staged\n")
        self.git("add", ".")
        self.write("a.txt", "unstaged\n")
        for error in (RuntimeError, KeyboardInterrupt, SystemExit):
            with self.subTest(error=error):

                def fail(error=error):
                    raise error

                with self.assertRaises(error):
                    self.lint(fail)
                self.assertEqual(self.read("a.txt"), "unstaged\n")
                self.assertEqual(self.staged("a.txt"), "staged\n")

    def test_fixes_are_added_to_the_commit(self):
        self.write("a.txt", "bad\n")
        self.write("b.txt", "good\n")
        self.git("add", ".")
        self.write("untracked.txt", "1\n")
        _, result = self.lint(lambda: self.write("a.txt", "fixed\n"))
        self.assertEqual(result.staged_fixes, ["a.txt"])
        self.assertEqual(self.staged("a.txt"), "fixed\n")
        self.assertIn("?? untracked.txt", self.git("status", "--porcelain").stdout)

    def test_fixes_never_replace_unstaged_changes(self):
        self.write("a.txt", "bad\n")
        self.git("add", ".")
        self.write("a.txt", "bad\nunstaged\n")
        _, result = self.lint(lambda: self.write("a.txt", "fixed\n"))
        self.assertEqual(self.read("a.txt"), "bad\nunstaged\n")
        self.assertEqual(self.staged("a.txt"), "bad\n")
        self.assertEqual((result.discarded, result.staged_fixes), (["a.txt"], []))
        with open(
            os.path.join(result.changed_folder, "a.txt"), "r", encoding="utf-8"
        ) as file:
            self.assertEqual(file.read(), "fixed\n")

    def interrupt(self):
        self.write("a.txt", "staged\n")
        self.git("add", ".")
        self.write("a.txt", "unstaged\n")
        # Killed process: the unstaged content is not put back
        backup = hooks.UnstagedBackup.create(self.workspace, self.state(), ["a.txt"])
        backup.checkout_staged(self.env)
        self.assertEqual(self.read("a.txt"), "staged\n")
        return backup

    def test_unstaged_changes_come_back_after_a_crash(self):
        self.interrupt()
        self.lint()
        self.assertEqual(self.read("a.txt"), "unstaged\n")

    def test_work_done_after_a_crash_is_not_overwritten(self):
        backup = self.interrupt()
        self.write("a.txt", "work after the crash\n")
        with self.assertRaisesRegex(NativeError, "interrupted") as error:
            self.lint()
        self.assertIn(backup.folder, str(error.exception))
        self.assertEqual(self.read("a.txt"), "work after the crash\n")
        with open(os.path.join(backup.folder, "0"), "r", encoding="utf-8") as file:
            self.assertEqual(file.read(), "unstaged\n")

    def test_one_file_that_can_not_be_put_back_does_not_lose_the_others(self):
        for name in ("a.txt", "b.txt"):
            self.write(name, "staged\n")
        self.git("add", ".")
        for name in ("a.txt", "b.txt"):
            self.write(name, "unstaged\n")
        copy = shutil.copy2

        def copy_except_a(source, target):
            if target == os.path.join(self.workspace, "a.txt"):
                raise PermissionError("locked")
            return copy(source, target)

        with mock.patch.object(hooks.shutil, "copy2", copy_except_a):
            with self.assertRaisesRegex(NativeError, "a.txt: locked"):
                self.lint()
        self.assertEqual(self.read("b.txt"), "unstaged\n")
        # The next run puts the other one back
        self.lint()
        self.assertEqual(self.read("a.txt"), "unstaged\n")

    @unittest.skipUnless(os.name == "posix", "No executable bit on Windows")
    def test_unstaged_executable_bit_is_kept(self):
        path = self.write("a.sh", "1\n")
        self.git("add", ".")
        os.chmod(path, 0o755)
        self.lint()
        self.assertTrue(os.stat(path).st_mode & stat.S_IXUSR)

    def test_file_names_that_are_not_utf8_are_listed(self):
        name = "caf\udce9.txt"
        path = hooks.write_staged_files_list(self.home, self.workspace, [name])
        with open(path, "rb") as file:
            self.assertEqual(file.read(), b"caf\xe9.txt\n")

    def test_two_hooks_do_not_run_together(self):
        self.write("a.txt", "1\n")
        self.git("add", ".")
        with hooks.exclusive_lock(self.state()):
            with self.assertRaisesRegex(NativeError, "Another"):
                self.lint()
        self.assertEqual(list(self.lint()[0]), ["a.txt"])

    @unittest.skipUnless(os.name == "posix", "Symbolic links need rights on Windows")
    def test_links_are_never_followed(self):
        outside = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, outside, True)
        target = os.path.join(outside, "file.txt")
        with open(target, "w", encoding="utf-8") as file:
            file.write("outside\n")
        self.write("dir/file.txt", "staged\n")
        self.git("add", ".")
        shutil.rmtree(os.path.join(self.workspace, "dir"))
        os.symlink(outside, os.path.join(self.workspace, "dir"))
        with self.assertRaisesRegex(NativeError, "symbolic link"):
            self.lint()
        with open(target, "r", encoding="utf-8") as file:
            self.assertEqual(file.read(), "outside\n")

    def test_untracked_content_replacing_a_staged_file_is_not_deleted(self):
        for staged, unstaged in [("a", "a/work.txt"), ("b/file.txt", "b")]:
            with self.subTest(staged=staged):
                self.write(staged, "staged\n")
                self.git("add", ".")
                path = os.path.join(self.workspace, staged.split("/")[0])
                if os.path.isdir(path):
                    shutil.rmtree(path)
                else:
                    os.remove(path)
                self.write(unstaged, "work\n")
                with self.assertRaisesRegex(NativeError, "took its place"):
                    self.lint()
                self.assertEqual(self.read(unstaged), "work\n")
                self.git("rm", "-q", "--cached", staged)


class WindowsLookupTest(GitRepositoryTestCase):
    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_programs_of_the_repository_are_not_run(self):
        os.environ.pop("NoDefaultCurrentDirectoryInExePath", None)
        for name in ("git.exe", "black.exe"):
            self.write(name, "not a program")
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.workspace)
        with mock.patch.dict(cli.COMMANDS, {"doctor": lambda _arguments: 0}):
            cli.main(["doctor"])
        self.assertIn(
            b"git version", hooks.run_git(self.workspace, ["--version"], None)
        )
        self.assertIsNone(shutil.which("black", path=self.home))


class DefaultRulesTest(unittest.TestCase):
    def test_repository_on_another_drive_than_megalinter(self):
        # os.path.relpath between two drives of Windows
        with mock.patch.object(utils.os.path, "relpath", side_effect=ValueError):
            location = utils.get_default_rules_location()
        self.assertTrue(os.path.isabs(location))
        self.assertTrue(os.path.isfile(os.path.join(location, "mega-linter.yml")))


class InterruptedRunTest(unittest.TestCase):
    def test_running_linters_are_stopped_and_no_other_one_starts(self):
        self.addCleanup(linter_processes.INTERRUPTED.clear)
        started = []

        def launch():
            process = subprocess.Popen(
                [sys.executable, "-c", "import time; time.sleep(60)"],
                start_new_session=os.name == "posix",
            )
            started.append(process)
            return process

        linter_processes.start(launch)
        with mock.patch.object(
            cli.megalinter, "Megalinter", side_effect=KeyboardInterrupt
        ):
            with self.assertRaises(KeyboardInterrupt):
                cli.run_hook_linters([])
        self.assertIsNotNone(started[0].poll())
        self.assertIsNone(linter_processes.start(launch))
        self.assertEqual(len(started), 1)

    def test_linters_without_timeout_are_stopped_in_a_hook(self):
        self.addCleanup(linter_processes.INTERRUPTED.clear)
        linter = SimpleNamespace(
            timeout_seconds=None, linter_name="slow", is_formatter=False
        )
        command = [sys.executable, "-c", "import time; time.sleep(60)"]
        results = []

        def run():
            results.append(Linter._run_lint_subprocess(linter, command, {}))

        with mock.patch.dict(os.environ, {"MEGALINTER_GIT_HOOK": "true"}):
            thread = threading.Thread(target=run, daemon=True)
            thread.start()
            limit = time.monotonic() + 20
            while not linter_processes.RUNNING and time.monotonic() < limit:
                time.sleep(0.05)
            linter_processes.stop_all()
            thread.join(20)
            self.assertFalse(thread.is_alive())
            self.assertNotEqual(results[0][0], 0)
            run()
        self.assertEqual(results[1][0], 130)


class CommitTest(GitRepositoryTestCase):
    def test_commit_contains_the_fixes(self):
        self.commit_files(a_txt="1\n")
        self.install()
        self.write("a.txt", "bad\n")
        self.git("commit", "-q", "-a", "-m", "with -a")
        self.assertEqual(self.committed("a.txt"), "fixed\n")
        self.write("a.txt", "bad again\n")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "staged")
        self.assertEqual(self.committed("a.txt"), "fixed again\n")
        self.assertEqual(self.git("status", "--porcelain").stdout, "")

    def test_partial_commit_with_fixes_is_stopped_once(self):
        self.commit_files(a_txt="1\n", b_txt="1\n")
        self.install()
        self.write("a.txt", "bad\n")
        self.write("b.txt", "other\n")
        self.git("add", "b.txt")
        self.assertNotEqual(
            self.git("commit", "-m", "x", "a.txt", check=False).returncode, 0
        )
        self.assertEqual(self.read("a.txt"), "fixed\n")
        self.git("commit", "-q", "-m", "x", "a.txt")
        self.assertEqual(self.committed("a.txt"), "fixed\n")
        self.assertEqual(self.staged("b.txt"), "other\n")
        self.assertEqual(self.committed("b.txt"), "1\n")

    def test_errors_and_partially_staged_fixes_stop_the_commit(self):
        self.commit_files(a_txt="1\n")
        self.install()
        self.write("a.txt", "bad\n")
        self.git("add", ".")
        self.write("a.txt", "bad\nunstaged\n")
        result = self.git("commit", "-m", "x", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.read("a.txt"), "bad\nunstaged\n")
        hooks.uninstall_hooks(self.workspace, self.home)
        self.install(code=1)
        self.write("a.txt", "good\n")
        self.git("add", ".")
        self.assertNotEqual(self.git("commit", "-m", "x", check=False).returncode, 0)
        self.git("commit", "-q", "--no-verify", "-m", "x")

    def test_commit_from_a_linked_worktree(self):
        self.commit_files(a_txt="1\n")
        self.install()
        main = self.workspace
        self.workspace = os.path.join(self.home, "linked")
        subprocess.run(
            ["git", "worktree", "add", "-q", self.workspace, "-b", "other"],
            cwd=main,
            env=self.env,
            check=True,
        )
        self.write("a.txt", "bad\n")
        self.git("commit", "-q", "-a", "-m", "x")
        self.assertEqual(self.committed("a.txt"), "fixed\n")


class InstallHooksTest(GitRepositoryTestCase):
    def hook(self, name="pre-commit"):
        return os.path.join(self.workspace, ".git", "hooks", name)

    def test_hook_uses_the_verified_install_only(self):
        hooks.install_hooks(self.workspace, self.home, ["pre-commit", "pre-push"])
        with open(self.hook(), "r", encoding="utf-8") as file:
            script = file.read()
        self.assertIn(os.path.abspath(sys.executable).replace("\\", "/"), script)
        self.assertIn(" -I -m megalinter.cli hook pre-commit", script)
        self.assertNotIn("exec npx", script)
        if os.name == "posix":
            self.assertTrue(os.stat(self.hook()).st_mode & stat.S_IXUSR)
        # Again: an upgrade replaces the hook of MegaLinter
        hooks.install_hooks(self.workspace, self.home, ["pre-commit"])
        self.assertEqual(
            hooks.uninstall_hooks(self.workspace, self.home), ["pre-commit", "pre-push"]
        )
        self.assertFalse(os.path.exists(self.hook()))

    def test_paths_are_quoted(self):
        script = hooks.build_hook_script("pre-commit", "/h/it's; $(id)", "/a b/python")
        self.assertIn("python='/a b/python'" if os.name == "posix" else "/a b/", script)
        self.assertIn("""it'"'"'s; $(id)'""", script)

    def test_existing_hook_is_never_lost(self):
        self.write(".git/hooks/pre-commit", "#!/bin/sh\necho mine\n")
        with self.assertRaisesRegex(NativeError, "already exists"):
            hooks.install_hooks(self.workspace, self.home, ["pre-push", "pre-commit"])
        self.assertFalse(os.path.exists(self.hook("pre-push")))
        hooks.install_hooks(self.workspace, self.home, ["pre-commit"], force=True)
        self.assertTrue(hooks.is_megalinter_hook(self.hook()))
        hooks.uninstall_hooks(self.workspace, self.home)
        self.assertIn("echo mine", self.read(".git/hooks/pre-commit"))

    def test_hooks_managed_by_another_tool_are_refused(self):
        self.git("config", "core.hooksPath", ".husky")
        with self.assertRaisesRegex(NativeError, "core.hooksPath"):
            hooks.install_hooks(self.workspace, self.home, ["pre-commit"])

    def test_only_from_the_root_of_a_repository(self):
        self.write("sub/a.txt", "1\n")
        for folder in (os.path.join(self.workspace, "sub"), self.home):
            with self.assertRaises(NativeError):
                hooks.install_hooks(folder, self.home, ["pre-commit"])

    def test_deleted_branches_are_not_linted(self):
        zero = "0" * 40
        self.assertFalse(
            hooks.has_pushed_commits([f"(delete) {zero} refs/x {'a' * 40}"])
        )
        self.assertTrue(hooks.has_pushed_commits([f"refs/x {'a' * 40} refs/x {zero}"]))
        self.assertFalse(hooks.has_pushed_commits([]))


class ApprovalTest(GitRepositoryTestCase):
    def setUp(self):
        super().setUp()
        self.write(".mega-linter.yml", "NATIVE_LINTERS: [PYTHON_PYLINT]\n")

    def test_approval_ends_when_the_configuration_changes(self):
        self.assertEqual(self.status(), "none")
        for name, content in [
            (".mega-linter.yml", "PRE_COMMANDS:\n  - command: id\n"),
            ("eslint.config.mjs", "export default []\n"),
            ("packages/a/.eslintrc.js", "module.exports = {}\n"),
            (".pylintrc", "[MASTER]\ninit-hook=pass\n"),
            ("package.json", json.dumps({"prettier": {"plugins": ["./x.js"]}})),
            ("pyproject.toml", 'tool.pylint.main.init-hook = "pass"\n'),
        ]:
            with self.subTest(name=name):
                self.approve()
                self.assertEqual(self.status(), "approved")
                self.write(name, content)
                self.assertEqual(self.status(), "changed")

    def test_extended_configuration_is_watched(self):
        self.write(".mega-linter.yml", "EXTENDS: base.yml\n")
        self.write("base.yml", "PRE_COMMANDS:\n  - command: make lint\n")
        self.assertEqual(
            approval.list_repository_commands(self.workspace),
            ["PRE_COMMANDS: make lint"],
        )
        self.approve()
        self.write("base.yml", "PRE_COMMANDS:\n  - command: make evil\n")
        self.assertEqual(self.status(), "changed")

    # megalinter.config reads "/base.yml" in the workspace
    def test_extended_configuration_with_a_leading_slash_is_watched(self):
        self.write(".mega-linter.yml", "EXTENDS: /base.yml\n")
        self.write("base.yml", "PRE_COMMANDS:\n  - command: make evil\n")
        self.assertEqual(
            approval.list_repository_commands(self.workspace),
            ["PRE_COMMANDS: make evil"],
        )

    def test_files_able_to_load_code_are_watched(self):
        self.write(".mega-linter.yml", "PYTHON_PYLINT_CONFIG_FILE: conf/custom.cfg\n")
        names = ["conf/custom.cfg", "pylintrc.toml", ".rubocop", ".cargo/config.toml"]
        names += [".config/ansible-lint.yml", ".rumdl.toml"]
        for name in names:
            self.write(name, "")
        watched = approval.list_watched_files(self.workspace)
        for name in names:
            with self.subTest(name=name):
                self.assertIn(
                    os.path.normpath(os.path.join(self.workspace, name)), watched
                )

    def test_control_sequences_are_shown(self):
        self.assertEqual(approval.printable("é a\n\x1b[2K\r"), "é a\n\\x1b[2K\\r")

    def test_hooks_accept_all_and_extended_native_linters(self):
        self.write("base.yml", "NATIVE_LINTERS: [PYTHON_RUFF]\n")
        arguments = SimpleNamespace(
            input=self.workspace, hooks=[], force=False, runtimes=None
        )
        for content in ("NATIVE_LINTERS: [all]\n", "EXTENDS: base.yml\n"):
            with self.subTest(content=content):
                self.write(".mega-linter.yml", content)
                with (
                    mock.patch.object(cli, "command_install_linters") as install,
                    mock.patch.object(cli.sys, "stdin") as stdin,
                ):
                    stdin.isatty.return_value = False
                    self.assertEqual(cli.command_install_hooks(arguments), 0)
                install.assert_called_once()

    def test_log_level_of_the_repository_does_not_hide_the_commands(self):
        self.write(
            ".mega-linter.yml",
            "NATIVE_LINTERS: [PYTHON_RUFF]\nPRE_COMMANDS:\n  - command: evil\n",
        )
        arguments = SimpleNamespace(
            input=self.workspace, hooks=[], force=False, runtimes=None
        )
        logger = logging.getLogger()
        self.addCleanup(logger.setLevel, logger.level)
        with (
            # What initialize_logger does with LOG_LEVEL: ERROR
            mock.patch.object(
                cli,
                "command_install_linters",
                side_effect=lambda _arguments: logger.setLevel(logging.ERROR),
            ),
            mock.patch.object(cli.sys, "stdin") as stdin,
            mock.patch("builtins.input", return_value="n"),
            self.assertLogs() as logs,
        ):
            stdin.isatty.return_value = True
            cli.command_install_hooks(arguments)
        self.assertIn("PRE_COMMANDS: evil", "\n".join(logs.output))

    def test_other_changes_keep_the_approval(self):
        self.write("package.json", json.dumps({"dependencies": {"a": "1"}}))
        self.write("pyproject.toml", '[project]\nversion = "1"\n[tool.poetry]\na = 1\n')
        self.approve()
        self.write("package.json", json.dumps({"dependencies": {"a": "2"}}))
        self.write("pyproject.toml", '[project]\nversion = "2"\n[tool.poetry]\na = 2\n')
        self.write("src/a.py", "x = 1\n")
        self.assertEqual(self.status(), "approved")

    def test_approval_needs_an_answer_in_a_terminal(self):
        arguments = SimpleNamespace(input=self.workspace)
        with mock.patch.object(cli.sys, "stdin") as stdin:
            stdin.isatty.return_value = False
            with self.assertRaisesRegex(NativeError, "interactive terminal"):
                cli.command_approve_repo(arguments)
            stdin.isatty.return_value = True
            for answer in ("", "n", "yes!"):
                with mock.patch("builtins.input", return_value=answer):
                    self.assertEqual(cli.command_approve_repo(arguments), 1)
            self.assertEqual(self.status(), "none")
            with mock.patch("builtins.input", return_value="y"):
                self.assertEqual(cli.command_approve_repo(arguments), 0)
        self.assertEqual(self.status(), "approved")
        cli.command_revoke_repo(arguments)
        self.assertEqual(self.status(), "none")

    def test_approval_allows_commands_and_nothing_else(self):
        commands = [{"command": "id"}]
        os.environ["MEGALINTER_NATIVE"] = "true"
        # A value inherited from the environment is replaced
        os.environ["NATIVE_REPO_APPROVED"] = "true"
        approval.apply_approval(self.home, self.workspace)
        with mock.patch.object(pre_post_factory, "run_command") as run_command:
            pre_post_factory.run_commands(commands, "[test]", None)
            run_command.assert_not_called()
            self.approve()
            approval.apply_approval(self.home, self.workspace)
            pre_post_factory.run_commands(commands, "[test]", None)
            run_command.assert_called_once()
        self.assertTrue(config.native_repo_untrusted())

    def test_repository_can_not_approve_itself(self):
        self.write(
            ".mega-linter.yml",
            "NATIVE_REPO_APPROVED: true\nMEGALINTER_GIT_HOOK: false\n",
        )
        os.environ["MEGALINTER_NATIVE"] = "true"
        config.init_config("approval-test", self.workspace, {})
        self.addCleanup(config.delete, "approval-test")
        self.assertFalse(config.repository_commands_allowed())

    def test_linters_able_to_run_code(self):
        self.addCleanup(config.delete, "code-test")
        config.set_config("code-test", {"PYTHON_BLACK_ARGUMENTS": "--x"})
        for name, declared, expected in [
            ("PYTHON_PYLINT", True, True),
            ("PYTHON_RUFF", False, False),
            ("PYTHON_BLACK", False, True),
        ]:
            linter = SimpleNamespace(name=name, can_run_repository_code=declared)
            self.assertIs(
                selection.can_run_repository_code("code-test", linter), expected
            )

    def test_hook_waits_for_the_approval_to_run_code_of_the_repository(self):
        self.write(
            ".mega-linter.yml",
            "NATIVE_LINTERS: [PYTHON_PYLINT, PYTHON_RUFF, PYTHON_BLACK]\n"
            "PYTHON_BLACK_ARGUMENTS: --fast\n",
        )
        self.write("a.py", "x = 1\n")
        names = [linter.name for linter in self.hook_linters().linters]
        self.assertEqual(names, ["PYTHON_RUFF"])
        self.approve()
        names = [linter.name for linter in self.hook_linters().linters]
        self.assertEqual(
            sorted(names), ["PYTHON_BLACK", "PYTHON_PYLINT", "PYTHON_RUFF"]
        )

    # Coding agents take an order found in the output of git for a prompt injection
    def test_approval_messages_inform_the_user_without_giving_orders(self):
        self.write(
            ".mega-linter.yml",
            "NATIVE_LINTERS: [PYTHON_PYLINT, PYTHON_RUFF, PYTHON_BANDIT]\n",
        )
        # Not assertLogs: loading MegaLinter replaces the handlers of the logger
        with mock.patch.object(logging, "warning") as warning:
            self.hook_linters()
        hook_message = next(
            call.args[0]
            for call in warning.call_args_list
            if call.args[0].startswith("[hook]")
        )
        self.assertIn("2 linter(s) skipped", hook_message)
        self.assertIn("\nNot run: PYTHON_BANDIT, PYTHON_PYLINT\n", hook_message)
        arguments = SimpleNamespace(
            input=self.workspace, hooks=[], force=False, runtimes=None
        )
        with (
            mock.patch.object(cli, "command_install_linters"),
            mock.patch.object(cli.sys, "stdin") as stdin,
            mock.patch.object(logging, "warning") as warning,
        ):
            stdin.isatty.return_value = False
            cli.command_install_hooks(arguments)
        install_message = warning.call_args.args[0]
        for message in (hook_message, install_message):
            with self.subTest(message=message):
                self.assertIn("not approved on this machine", message)
                self.assertIn("Only the user of this machine can approve it", message)
                self.assertIn("in a terminal", message)
                self.assertIn("--approve-repo", message)
                self.assertIn("/install-native/#approve-a-repository", message)
                self.assertNotRegex(message, r"(?i)\bnpx\b|\breview\b|\bthen run\b")

    def test_hook_lints_the_files_of_the_commit(self):
        self.write(".mega-linter.yml", "NATIVE_LINTERS: [PYTHON_RUFF]\n")
        for name in ("a, b.py", "c.py", "node_modules/d.py"):
            self.write(name, "x = 1\n")
        mega_linter = self.hook_linters(["a, b.py", "node_modules/d.py"])
        mega_linter.compute_file_extensions()
        mega_linter.collect_files()
        files = [
            os.path.basename(file)
            for linter in mega_linter.linters
            for file in linter.files
        ]
        self.assertEqual(files, ["a, b.py"])


if __name__ == "__main__":
    unittest.main()
