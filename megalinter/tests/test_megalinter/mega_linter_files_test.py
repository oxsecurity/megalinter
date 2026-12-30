#!/usr/bin/env python3
"""Tests for MegaLinter file listing helpers."""

import os
import subprocess
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import git
from megalinter import config
from megalinter.MegaLinter import (
    GIT_LS_FILES_TIMEOUT_SECONDS,
    Megalinter,
    printable_name,
)


class MegaLinterFilesTest(unittest.TestCase):
    def test_list_files_all_skips_excluded_directories(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            # Root file should always be listed
            with open(os.path.join(tmp_dir, "root.txt"), "w", encoding="utf-8"):
                pass

            # Excluded top-level directory
            os.makedirs(os.path.join(tmp_dir, "excluded"), exist_ok=True)
            with open(
                os.path.join(tmp_dir, "excluded", "should_skip.txt"),
                "w",
                encoding="utf-8",
            ):
                pass

            # Allowed directory with nested excluded child
            os.makedirs(os.path.join(tmp_dir, "keep", "nested_excluded"), exist_ok=True)
            with open(os.path.join(tmp_dir, "keep", "keep.txt"), "w", encoding="utf-8"):
                pass
            with open(
                os.path.join(tmp_dir, "keep", "nested_excluded", "skip_me.txt"),
                "w",
                encoding="utf-8",
            ):
                pass

            # "excluded_backup" shares a prefix with the excluded "excluded"
            # directory but is a distinct name; it must be kept. Guards against
            # regressing exact-segment matching into prefix/substring matching.
            os.makedirs(os.path.join(tmp_dir, "excluded_backup"), exist_ok=True)
            with open(
                os.path.join(tmp_dir, "excluded_backup", "keep.txt"),
                "w",
                encoding="utf-8",
            ):
                pass

            excluded = {"excluded", "keep/nested_excluded"}

            ml = Megalinter.__new__(Megalinter)
            ml.workspace = tmp_dir
            ml.request_id = "test"

            with patch(
                "megalinter.utils.get_excluded_directories", return_value=excluded
            ):
                files = ml.list_files_all()

            self.assertIn("root.txt", files)
            self.assertIn("keep/keep.txt", files)
            self.assertIn("excluded_backup/keep.txt", files)
            self.assertNotIn("excluded/should_skip.txt", files)
            self.assertNotIn("keep/nested_excluded/skip_me.txt", files)

    def test_list_files_all_skips_absolute_excluded_directory_inside_workspace(self):
        # Regression test for issue #7845: an absolute path inside the
        # workspace (e.g. REPORT_OUTPUT_FOLDER=/tmp/lint/megalinter-reports)
        # must be pruned from os.walk() the same as a relative entry.
        with tempfile.TemporaryDirectory() as tmp_dir:
            with open(os.path.join(tmp_dir, "root.txt"), "w", encoding="utf-8"):
                pass

            report_dir = os.path.join(tmp_dir, "megalinter-reports")
            os.makedirs(os.path.join(report_dir, "updated_sources"), exist_ok=True)
            with open(
                os.path.join(report_dir, "updated_sources", "test.sh"),
                "w",
                encoding="utf-8",
            ):
                pass

            excluded = {report_dir}

            ml = Megalinter.__new__(Megalinter)
            ml.workspace = tmp_dir
            ml.request_id = "test"

            with patch(
                "megalinter.utils.get_excluded_directories", return_value=excluded
            ):
                files = ml.list_files_all()

            self.assertIn("root.txt", files)
            self.assertNotIn(
                "megalinter-reports/updated_sources/test.sh",
                [f.replace(os.sep, "/") for f in files],
            )

    def test_list_files_git_diff_skips_excluded_directories(self):
        # Regression test for issue #8360: files inside excluded directories
        # must be pruned in changed-files mode (VALIDATE_ALL_CODEBASE=false),
        # the same way they are in full-codebase mode (list_files_all).
        with tempfile.TemporaryDirectory() as tmp_dir:
            # Files referenced by the mocked git diff must exist on disk
            # because list_files_git_diff() keeps only real, non-symlink files.
            for rel_path in [
                "README.md",
                "src/app.py",
                "excluded_backup/keep.py",
                "excluded/skip.py",
                "pkg/excluded/deep.py",
                "keep/nested_excluded/skip.py",
            ]:
                abs_path = os.path.join(tmp_dir, rel_path)
                os.makedirs(os.path.dirname(abs_path) or tmp_dir, exist_ok=True)
                with open(abs_path, "w", encoding="utf-8"):
                    pass

            # "excluded" matches by basename at any nesting level;
            # "keep/nested_excluded" matches by workspace-relative path.
            excluded = {"excluded", "keep/nested_excluded"}
            diff_output = (
                "README.md\0"
                "src/app.py\0"
                "excluded_backup/keep.py\0"
                "excluded/skip.py\0"
                "pkg/excluded/deep.py\0"
                "keep/nested_excluded/skip.py\0"
            )

            ml = Megalinter.__new__(Megalinter)
            ml.workspace = tmp_dir
            ml.github_workspace = tmp_dir
            ml.request_id = "test"
            ml.has_git_extraheader = False

            config.set_config(ml.request_id, {})
            self.addCleanup(config.delete, ml.request_id)

            head_ref = MagicMock()
            head_ref.name = "origin/HEAD"
            mock_repo = MagicMock()
            mock_repo.refs = [head_ref]
            mock_repo.git.diff.return_value = diff_output

            with (
                patch("megalinter.MegaLinter.git.Repo", return_value=mock_repo),
                patch(
                    "megalinter.utils.get_excluded_directories", return_value=excluded
                ),
            ):
                files = ml.list_files_git_diff()

            # Root-level file has no ancestor directory, so it is never excluded
            self.assertIn("README.md", files)
            self.assertIn("src/app.py", files)
            # Prefix of an excluded name must not be pruned (exact-segment match)
            self.assertIn("excluded_backup/keep.py", files)
            self.assertNotIn("excluded/skip.py", files)
            self.assertNotIn("pkg/excluded/deep.py", files)
            self.assertNotIn("keep/nested_excluded/skip.py", files)

    def test_list_git_ignored_files_collapses_fully_ignored_directories(self):
        # Regression test: a fully-ignored directory (e.g. node_modules) must
        # be reported as a single collapsed entry ("dirname/**"), not as one
        # entry per file. Without `--directory`, git ls-files enumerates every
        # individual file under a large ignored tree, which is what made
        # list_git_ignored_files pathologically slow on real-world repos.
        with tempfile.TemporaryDirectory() as tmp_dir:
            run = lambda *args: subprocess.run(  # noqa: E731
                ["git", *args], cwd=tmp_dir, check=True, capture_output=True
            )
            run("init", "-q")
            run("config", "user.email", "test@example.com")
            run("config", "user.name", "Test")

            with open(os.path.join(tmp_dir, ".gitignore"), "w", encoding="utf-8") as f:
                f.write("node_modules/\nbuild/only_ignored.log\n")

            # Fully-ignored directory: no tracked file anywhere inside it.
            modules_dir = os.path.join(tmp_dir, "node_modules", "pkg")
            os.makedirs(modules_dir, exist_ok=True)
            for i in range(20):
                with open(
                    os.path.join(modules_dir, f"file{i}.js"), "w", encoding="utf-8"
                ):
                    pass

            # Partially-ignored directory: one tracked file, one ignored file.
            build_dir = os.path.join(tmp_dir, "build")
            os.makedirs(build_dir, exist_ok=True)
            with open(os.path.join(build_dir, "keep.txt"), "w", encoding="utf-8"):
                pass
            with open(
                os.path.join(build_dir, "only_ignored.log"), "w", encoding="utf-8"
            ):
                pass

            with open(os.path.join(tmp_dir, "README.md"), "w", encoding="utf-8"):
                pass

            run("add", "README.md", ".gitignore", "build/keep.txt")
            run("commit", "-q", "-m", "init")

            ml = Megalinter.__new__(Megalinter)
            ml.workspace = tmp_dir
            ml.github_workspace = tmp_dir
            ml.request_id = "test"

            config.set_config(ml.request_id, {})
            self.addCleanup(config.delete, ml.request_id)

            with patch("megalinter.utils.get_excluded_directories", return_value=set()):
                ignored_files = ml.list_git_ignored_files()

            # Collapsed into a single directory entry, not one per file.
            self.assertIn("node_modules/**", ignored_files)
            self.assertNotIn("node_modules/pkg/file0.js", ignored_files)

            # A directory that is only partially ignored keeps listing its
            # individual ignored files instead of being collapsed.
            self.assertIn("build/only_ignored.log", ignored_files)
            self.assertNotIn("build/**", ignored_files)
            self.assertNotIn("build/keep.txt", ignored_files)

    def test_list_git_ignored_files_timeout_raises_actionable_error(self):
        # Regression test: the git ls-files call is bounded by kill_after_timeout
        # because it can stall indefinitely on I/O when the workspace is
        # bind-mounted from Windows into a WSL2-backed container. When GitPython
        # kills the stalled process it raises GitCommandError with
        # "did not complete in N secs." in stderr; list_git_ignored_files must
        # convert it into an actionable RuntimeError. The caller in run()
        # catches any Exception and degrades to an empty ignored files list, so
        # raising (instead of returning partial output) is the safe behavior.
        timeout_err = git.GitCommandError(
            ["git", "ls-files"],
            -9,
            'Timeout: the command "git ls-files" did not complete in 120 secs.',
        )
        mock_repo = MagicMock()
        mock_repo.git.execute.side_effect = timeout_err

        ml = Megalinter.__new__(Megalinter)
        ml.workspace = "."
        ml.github_workspace = "."
        ml.request_id = "test"

        with (
            patch("megalinter.MegaLinter.git.Repo", return_value=mock_repo),
            patch("megalinter.utils.get_excluded_directories", return_value=set()),
        ):
            with self.assertRaises(RuntimeError) as raised:
                ml.list_git_ignored_files()

        message = str(raised.exception)
        self.assertIn(str(GIT_LS_FILES_TIMEOUT_SECONDS), message)
        self.assertIn("WSL2", message)
        self.assertIn("ADDITIONAL_EXCLUDED_DIRECTORIES", message)

    def test_list_git_ignored_files_non_timeout_git_error_is_reraised(self):
        # A GitCommandError unrelated to the timeout must keep its original
        # type so existing handling (and error messages) stay unchanged.
        other_err = git.GitCommandError(["git", "ls-files"], 128, "fatal: boom")
        mock_repo = MagicMock()
        mock_repo.git.execute.side_effect = other_err

        ml = Megalinter.__new__(Megalinter)
        ml.workspace = "."
        ml.github_workspace = "."
        ml.request_id = "test"

        with (
            patch("megalinter.MegaLinter.git.Repo", return_value=mock_repo),
            patch("megalinter.utils.get_excluded_directories", return_value=set()),
        ):
            with self.assertRaises(git.GitCommandError):
                ml.list_git_ignored_files()

    def test_list_git_ignored_files_passes_timeout_on_non_windows(self):
        # On non-Windows platforms (i.e. inside the MegaLinter Docker images),
        # the git ls-files call must be invoked with kill_after_timeout so it
        # cannot hang forever. On Windows, GitPython does not support
        # kill_after_timeout, so the kwarg must be omitted there.
        mock_repo = MagicMock()
        mock_repo.git.execute.return_value = ""

        ml = Megalinter.__new__(Megalinter)
        ml.workspace = "."
        ml.github_workspace = "."
        ml.request_id = "test"

        with (
            patch("megalinter.MegaLinter.git.Repo", return_value=mock_repo),
            patch("megalinter.utils.get_excluded_directories", return_value=set()),
            patch("megalinter.MegaLinter.sys.platform", "linux"),
        ):
            ml.list_git_ignored_files()

        kwargs = mock_repo.git.execute.call_args.kwargs
        self.assertEqual(kwargs.get("kill_after_timeout"), GIT_LS_FILES_TIMEOUT_SECONDS)

        mock_repo.git.execute.reset_mock()
        with (
            patch("megalinter.MegaLinter.git.Repo", return_value=mock_repo),
            patch("megalinter.utils.get_excluded_directories", return_value=set()),
            patch("megalinter.MegaLinter.sys.platform", "win32"),
        ):
            ml.list_git_ignored_files()

        kwargs = mock_repo.git.execute.call_args.kwargs
        self.assertNotIn("kill_after_timeout", kwargs)

    def test_broken_symbolic_links_are_not_linted(self):
        with tempfile.TemporaryDirectory() as workspace:
            for name in ("file.py", "deleted.py"):
                with open(os.path.join(workspace, name), "w", encoding="utf-8"):
                    pass
            ml = Megalinter.__new__(Megalinter)
            ml.workspace = workspace
            links = {"link.py": "file.py", "broken.py": "missing.py"}
            try:
                for link, target in links.items():
                    os.symlink(target, os.path.join(workspace, link))
            except OSError as error:
                self.skipTest(f"Links can not be created: {error}")
            os.remove(os.path.join(workspace, "deleted.py"))
            files = ["file.py", "link.py", "broken.py", "deleted.py"]
            self.assertEqual(
                ["file.py", "link.py", "deleted.py"], ml.remove_broken_links(files)
            )


# Real git repositories: git escapes and quotes some file names, unless it is asked not to
class GitFileNamesTest(unittest.TestCase):
    CHANGED = ["with space.py", "caf\u00e9.py", "pkg/new.py", "pkg/\u65e5\u672c.md"]

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        origin = os.path.join(os.path.realpath(folder.name), "origin")
        self.root = os.path.join(os.path.realpath(folder.name), "clone")
        self.write(origin, ".gitignore", "\u00e9t\u00e9.log\nd\u00e9p\u00f4t/\n")
        self.write(origin, "pkg/old.py", "")
        self.git(origin, "init", "-q", "-b", "main")
        self.commit(origin)
        self.git(origin, "clone", "-q", origin, self.root)
        self.git(self.root, "checkout", "-q", "-b", "feature")
        for name in self.CHANGED:
            self.write(self.root, name, "")
        self.commit(self.root)
        self.write(self.root, "pkg/\u00e9t\u00e9.log", "")
        self.write(self.root, "pkg/d\u00e9p\u00f4t/file.py", "")

    @staticmethod
    def write(folder, name, content):
        path = os.path.join(folder, *name.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as file:
            file.write(content)

    @staticmethod
    def git(folder, *args):
        identity = ["-c", "user.name=Test", "-c", "user.email=test@example.com"]
        subprocess.run(
            ["git", *identity, *args], cwd=folder, check=True, capture_output=True
        )

    def commit(self, folder):
        self.git(folder, "add", ".")
        self.git(folder, "commit", "-q", "-m", "Files")

    def build_mega_linter(self, workspace):
        ml = Megalinter.__new__(Megalinter)
        ml.workspace = workspace
        ml.github_workspace = self.root
        ml.request_id = "git-file-names"
        ml.has_git_extraheader = False
        config.set_config(ml.request_id, {})
        self.addCleanup(config.delete, ml.request_id)
        return ml

    def test_changed_files(self):
        ml = self.build_mega_linter(self.root)
        self.assertCountEqual(self.CHANGED, ml.list_files_git_diff())

    def test_changed_files_of_a_workspace_inside_the_repository(self):
        ml = self.build_mega_linter(os.path.join(self.root, "pkg"))
        self.assertCountEqual(["new.py", "\u65e5\u672c.md"], ml.list_files_git_diff())

    def test_ignored_files(self):
        ml = self.build_mega_linter(self.root)
        ignored = ml.list_git_ignored_files()
        self.assertCountEqual(
            ["pkg/\u00e9t\u00e9.log", "pkg/d\u00e9p\u00f4t/**"], ignored
        )
        self.assertEqual(
            ["pkg/d\u00e9p\u00f4t"], ml.get_gitignored_directories(ignored)
        )

    def test_ignored_files_of_a_workspace_inside_the_repository(self):
        ml = self.build_mega_linter(os.path.join(self.root, "pkg"))
        ignored = ml.list_git_ignored_files()
        self.assertCountEqual(["\u00e9t\u00e9.log", "d\u00e9p\u00f4t/**"], ignored)
        self.assertEqual(["d\u00e9p\u00f4t"], ml.get_gitignored_directories(ignored))

    # git defines GIT_DIR for the hooks of a linked worktree, and for "git --git-dir=.git"
    def test_ignored_files_of_a_workspace_inside_the_repository_in_a_git_hook(self):
        ml = self.build_mega_linter(os.path.join(self.root, "pkg"))
        for git_variables in [
            {"GIT_DIR": os.path.join(self.root, ".git")},
            {"GIT_DIR": ".git"},
            {"GIT_DIR": ".git", "GIT_WORK_TREE": "."},
        ]:
            with (
                self.subTest(git_variables),
                patch.dict(os.environ, git_variables),
            ):
                self.assertCountEqual(
                    ["\u00e9t\u00e9.log", "d\u00e9p\u00f4t/**"],
                    ml.list_git_ignored_files(),
                )

    def test_ignored_workspace_is_not_listed(self):
        ml = self.build_mega_linter(self.root)
        for workspace in ["pkg/d\u00e9p\u00f4t", "pkg/d\u00e9p\u00f4t/sub"]:
            self.write(self.root, f"{workspace}/file.py", "")
            ml.workspace = os.path.join(self.root, *workspace.split("/"))
            self.assertEqual([], ml.list_git_ignored_files())

    def test_names_with_control_characters_stay_on_one_line_in_the_log(self):
        self.assertEqual("caf\u00e9 1.py", printable_name("caf\u00e9 1.py"))
        self.assertEqual("'a\\n::error::b.py'", printable_name("a\n::error::b.py"))


if __name__ == "__main__":
    unittest.main()
