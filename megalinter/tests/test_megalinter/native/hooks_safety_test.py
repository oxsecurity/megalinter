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

from megalinter import Linter, cli, config, linter_processes, utils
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
        arguments = SimpleNamespace(
            input=self.workspace, hooks=[], force=False, runtimes=None
        )
        with (
            mock.patch.object(cli, "command_install_linters"),
            mock.patch.object(cli.sys, "stdin") as stdin,
            mock.patch.object(cli.hooks, "install_hooks", return_value=[]) as install,
        ):
            stdin.isatty.return_value = False
            cli.command_install_hooks(arguments)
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
