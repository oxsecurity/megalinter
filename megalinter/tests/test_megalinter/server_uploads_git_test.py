#!/usr/bin/env python3
"""
Unit tests: the files uploaded to MegaLinter Server are not analyzed as a git repository
"""

import importlib
import os
import subprocess
import tempfile
import unittest
import uuid
import zipfile
from unittest import mock

from megalinter import config
from megalinter.MegaLinter import Megalinter
from megalinter.tests.test_megalinter.server_request_url_test import (
    build_request,
    server_modules,
)
from server import uploads

BARE_REPOSITORY_FILES = {
    "HEAD": "ref: refs/heads/main\n",
    "config": "[core]\n\tbare = true\n",
    "objects/info/packs": "",
    "refs/heads/.keep": "",
}


def write_files(folder, files):
    for name, content in files.items():
        path = os.path.join(folder, *name.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="") as file:
            file.write(content)


def in_folder(folder, files):
    return {f"{folder}/{name}": content for name, content in files.items()}


def list_files(root):
    return sorted(
        os.path.relpath(os.path.join(folder, name), root).replace(os.sep, "/")
        for folder, _folders, names in os.walk(root)
        for name in names
    )


# The answer of git itself, whatever the names of the files are
def list_repositories(root):
    return [
        os.path.relpath(folder, root)
        for folder, _folders, _names in os.walk(root)
        if is_repository(folder)
    ]


def is_repository(folder):
    process = subprocess.run(
        ["git", "rev-parse", "--git-dir"], cwd=folder, capture_output=True
    )
    return process.returncode == 0


class ServerUploadsGitTestCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = os.path.realpath(temp.name)
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env["GIT_CEILING_DIRECTORIES"] = self.temp
        patches = [
            mock.patch.dict(os.environ, env, clear=True),
            mock.patch.object(tempfile, "tempdir", self.temp),
            mock.patch.object(uploads, "UPLOAD_ROOT", os.path.join(self.temp, "up")),
        ]
        self.addCleanup(config.refresh_env_snapshot)
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        config.refresh_env_snapshot()

    def build_upload(self):
        file_upload_id = f"FILE_{uuid.uuid1()}"
        upload_dir = uploads.get_upload_dir(file_upload_id)
        os.makedirs(upload_dir)
        return file_upload_id, upload_dir

    # Workspace prepared by the worker for an archive with these members
    def extract(self, members):
        file_upload_id, upload_dir = self.build_upload()
        with zipfile.ZipFile(os.path.join(upload_dir, "sources.zip"), "w") as archive:
            for name, content in members.items():
                archive.writestr(name, content)
        return self.initialize_workspace(file_upload_id)

    def initialize_workspace(self, file_upload_id):
        with server_modules():
            worker = importlib.import_module("server.server_worker")
            analysis = worker.MegaLinterAnalysis()
            analysis.initialize(
                build_request(fileUploadId=file_upload_id), "RQ_test", "SRV_test"
            )
            analysis.initialize_files()
        return analysis.workspace


class UploadedRepositoryTest(ServerUploadsGitTestCase):
    def assert_no_repository(self, members, kept):
        workspace = self.extract({**members, "a.py": "", "sub/b.py": ""})
        self.assertEqual(list_repositories(workspace), [])
        self.assertEqual(list_files(workspace), sorted([*kept, "a.py", "sub/b.py"]))

    def test_git_folder_at_any_depth(self):
        for folder in (".git", "sub/.git", "sub/deep/er/.git", "a/../sub/.git"):
            with self.subTest(folder=folder):
                self.assert_no_repository(in_folder(folder, BARE_REPOSITORY_FILES), [])

    def test_git_file_naming_another_folder(self):
        self.assert_no_repository(
            {
                ".git": "gitdir: data\n",
                "sub/.git": "gitdir: ../data\n",
                **in_folder("data", BARE_REPOSITORY_FILES),
            },
            ["data/config", "data/objects/info/packs", "data/refs/heads/.keep"],
        )

    def test_folder_laid_out_as_a_repository(self):
        kept = ["config", "objects/info/packs", "refs/heads/.keep"]
        self.assert_no_repository(BARE_REPOSITORY_FILES, kept)
        self.assert_no_repository(
            in_folder("sub", BARE_REPOSITORY_FILES), [f"sub/{name}" for name in kept]
        )

    def test_linked_worktree_layout(self):
        self.assert_no_repository(
            {
                "tree/HEAD": "ref: refs/heads/main\n",
                "tree/commondir": "../common\n",
                **in_folder("common", BARE_REPOSITORY_FILES),
            },
            [
                "tree/commondir",
                "common/config",
                "common/objects/info/packs",
                "common/refs/heads/.keep",
            ],
        )

    # The same folder as .git, depending on the file system
    def test_other_spellings_of_the_git_folder(self):
        for name in (".GIT", ".Git", ".git.", ".git "):
            with self.subTest(name=name):
                workspace = self.extract(
                    {**in_folder(name, BARE_REPOSITORY_FILES), "a.py": ""}
                )
                self.assertFalse(is_repository(workspace))
                self.assertFalse(os.path.exists(os.path.join(workspace, ".git")))
                self.assertEqual(list_repositories(workspace), [])

    def test_files_named_head_are_kept(self):
        self.assert_no_repository(
            {"HEAD": "text", "docs/HEAD": "text"}, ["HEAD", "docs/HEAD"]
        )

    def test_git_file_uploaded_without_archive(self):
        file_upload_id, upload_dir = self.build_upload()
        write_files(self.temp, in_folder("other", BARE_REPOSITORY_FILES))
        write_files(upload_dir, {".git": f"gitdir: {self.temp}/other\n"})
        workspace = self.initialize_workspace(file_upload_id)
        self.assertEqual(list_repositories(workspace), [])
        self.assertEqual(list_files(workspace), [])
        self.assertTrue(is_repository(os.path.join(self.temp, "other")))

    def test_members_stay_in_the_workspace(self):
        link = zipfile.ZipInfo("link")
        link.create_system = 3
        link.external_attr = 0o120777 << 16
        workspace = self.extract(
            {link: self.temp, "../../outside.py": "", "/absolute.py": ""}
        )
        self.assertEqual(list_files(workspace), ["absolute.py", "link", "outside.py"])
        self.assertFalse(os.path.islink(os.path.join(workspace, "link")))


class UploadedFilesAnalysisTest(ServerUploadsGitTestCase):
    def test_all_the_files_are_analyzed(self):
        source = os.path.join(self.temp, "source")
        os.makedirs(source)
        subprocess.run(["git", "init", "-q"], cwd=source, check=True)
        write_files(
            source, {".gitignore": "ignored.py\n", "a.py": "", "ignored.py": ""}
        )
        members = {}
        for name in list_files(source):
            with open(os.path.join(source, *name.split("/")), "rb") as file:
                members[name] = file.read()
        workspace = self.extract(members)
        for validate_all in ("true", "false"):
            with (
                self.subTest(validate_all=validate_all),
                # It replaces the handler of assertLogs
                mock.patch("megalinter.MegaLinter.initialize_logger"),
                self.assertLogs(level="INFO") as logs,
            ):
                mega_linter = Megalinter(
                    {
                        "request_id": str(uuid.uuid1()),
                        "workspace": workspace,
                        "ENABLE_LINTERS": "PYTHON_RUFF,REPOSITORY_GIT_DIFF",
                        "VALIDATE_ALL_CODEBASE": validate_all,
                        "REPORT_OUTPUT_FOLDER": "none",
                    }
                )
                self.addCleanup(config.delete, mega_linter.request_id)
                mega_linter.collect_files()
                # git diff would only fail
                self.assertEqual(
                    [linter.name for linter in mega_linter.linters], ["PYTHON_RUFF"]
                )
                self.assertCountEqual(
                    [os.path.basename(file) for file in mega_linter.linters[0].files],
                    ["a.py", "ignored.py"],
                )
                output = "\n".join(logs.output)
                self.assertIn("is not a git repository", output)
                self.assertIn("REPOSITORY_GIT_DIFF has been set inactive", output)

    def test_git_linter_stays_active_in_a_repository(self):
        source = os.path.join(self.temp, "source")
        write_files(source, {"sub/a.py": ""})
        subprocess.run(["git", "init", "-q"], cwd=source, check=True)
        for workspace in (source, os.path.join(source, "sub")):
            with self.subTest(workspace=workspace):
                mega_linter = Megalinter(
                    {
                        "request_id": str(uuid.uuid1()),
                        "workspace": workspace,
                        "ENABLE_LINTERS": "REPOSITORY_GIT_DIFF",
                        "REPORT_OUTPUT_FOLDER": "none",
                    }
                )
                self.addCleanup(config.delete, mega_linter.request_id)
                self.assertEqual(len(mega_linter.linters), 1)


class GitDiscoveryTest(ServerUploadsGitTestCase):
    def restrict_git_discovery(self):
        with server_modules():
            worker = importlib.import_module("server.server_worker")
            worker.restrict_git_discovery()
            worker.restrict_git_discovery()

    def test_only_a_git_folder_of_the_workspace_is_a_repository(self):
        del os.environ["GIT_CEILING_DIRECTORIES"]
        subprocess.run(["git", "init", "-q"], cwd=self.temp, check=True)
        workspace = os.path.join(self.temp, "workspace")
        clone = os.path.join(self.temp, "clone")
        write_files(workspace, in_folder("bare", BARE_REPOSITORY_FILES))
        write_files(clone, {"sub/a.py": ""})
        subprocess.run(["git", "init", "-q"], cwd=clone, check=True)
        self.restrict_git_discovery()
        self.assertEqual(list_repositories(workspace), [])
        self.assertTrue(is_repository(clone))
        self.assertTrue(is_repository(os.path.join(clone, "sub")))

    def test_git_settings_of_the_server_are_kept(self):
        os.environ.update(
            GIT_CONFIG_COUNT="1",
            GIT_CONFIG_KEY_0="user.name",
            GIT_CONFIG_VALUE_0="Server",
        )
        self.restrict_git_discovery()
        self.assertEqual(os.environ["GIT_CONFIG_COUNT"], "2")
        for key, value in (
            ("user.name", "Server"),
            ("safe.bareRepository", "explicit"),
        ):
            output = subprocess.run(
                ["git", "config", "--get", key], cwd=self.temp, capture_output=True
            ).stdout
            self.assertEqual(output.decode().strip(), value)


if __name__ == "__main__":
    unittest.main()
