#!/usr/bin/env python3
"""
Unit tests: the files submitted to MegaLinter Server are limited, and do not stay on it
"""

import asyncio
import contextlib
import importlib
import io
import os
import re
import time
import unittest
import uuid
import zipfile
from types import SimpleNamespace
from unittest import mock

from megalinter import config
from megalinter.tests.test_megalinter.server_request_url_test import (
    FakeHTTPException,
    build_request,
    server_modules,
)
from megalinter.tests.test_megalinter.server_uploads_git_test import (
    ServerUploadsGitTestCase,
    list_files,
    write_files,
)
from server import uploads

DAY = 24 * 60 * 60
REDIS_ID_REGEX = re.compile(r"(RQ|SRV|FILE)_[0-9a-f-]{36}")


def make_old(path, seconds):
    date = time.time() - seconds
    os.utime(path, (date, date))


class ServerRetentionTestCase(ServerUploadsGitTestCase):
    def set_variable(self, name, value):
        os.environ[f"MEGALINTER_SERVER_UPLOAD_{name}"] = value
        config.refresh_env_snapshot()

    def add_folder(self, path, age=0):
        write_files(path, {"sub/a.py": "secret"})
        make_old(path, age)
        return path

    # An upload with a folder of someone else, that a link could lead to
    def add_link(self, link, target):
        try:
            os.symlink(target, link, target_is_directory=True)
        except OSError:
            self.skipTest("This user can not create links")


class WorkerRetentionTest(ServerRetentionTestCase):
    # Answer of the worker, with the files that the linters can see
    def analyze(self, side_effect=None, **fields):
        seen = {}

        def run(analysis):
            seen["workspace"] = analysis.workspace
            seen["files"] = list_files(analysis.workspace)
            seen["age"] = time.time() - os.path.getmtime(analysis.workspace)
            seen["uploads"] = (
                list_files(uploads.UPLOAD_ROOT)
                if os.path.isdir(uploads.UPLOAD_ROOT)
                else []
            )
            write_files(analysis.workspace, {"megalinter-reports/mega-linter.log": ""})
            if side_effect:
                raise side_effect

        with server_modules():
            worker = importlib.import_module("server.server_worker")
            worker.AnalysisRequestInput = SimpleNamespace(
                parse_obj=lambda value: build_request(**value)
            )
            with (
                mock.patch.object(worker, "enable_crash_diagnostics"),
                mock.patch.object(worker, "restrict_git_discovery"),
                mock.patch.object(worker.MegaLinterAnalysis, "process", run),
                mock.patch.object(
                    worker.MegalinterServerException, "send_redis_message"
                ) as send,
            ):
                try:
                    worker.processAnalysisRequest(fields, "RQ_test", "SRV_test")
                except worker.MegalinterServerException as e:
                    send.assert_called_once()
                    seen["error"] = e.error_code
        return seen

    def list_work_folders(self):
        return [name for name in os.listdir(self.temp) if name.startswith("ct-mega")]

    def add_upload(self, members=None):
        file_upload_id, upload_dir = self.build_upload()
        with zipfile.ZipFile(os.path.join(upload_dir, "sources.zip"), "w") as archive:
            for name, content in (members or {"a.py": ""}).items():
                archive.writestr(name, content)
        return file_upload_id, upload_dir

    def test_work_folder_is_deleted_after_the_analysis(self):
        seen = self.analyze(snippet="a = 1", snippetExtension=".py")
        self.assertEqual(seen["files"], ["snippet.py"])
        self.assertFalse(os.path.exists(seen["workspace"]))
        self.assertEqual(self.list_work_folders(), [])

    def test_work_folder_is_deleted_after_a_failure(self):
        with self.assertRaises(InterruptedError):
            self.analyze(InterruptedError(), snippet="a", snippetExtension=".py")
        self.assertEqual(self.list_work_folders(), [])

    def test_clone_is_deleted_after_a_failure(self):
        with server_modules():
            worker = importlib.import_module("server.server_worker")
        with (
            mock.patch.object(worker.git.Repo, "clone_from", side_effect=OSError),
            mock.patch(
                "socket.getaddrinfo", return_value=[(0, 0, 0, "", ("1.1.1.1",))]
            ),
        ):
            seen = self.analyze(repositoryUrl="https://example.test/repo")
        self.assertEqual(seen, {"error": "gitCloneError"})
        self.assertEqual(self.list_work_folders(), [])

    def test_upload_is_deleted_before_the_linters_run(self):
        file_upload_id, upload_dir = self.add_upload()
        _other_id, other_dir = self.add_upload()
        seen = self.analyze(fileUploadId=file_upload_id)
        self.assertEqual(seen["files"], ["a.py"])
        self.assertEqual(
            seen["uploads"], [f"{os.path.basename(other_dir)}/sources.zip"]
        )
        self.assertFalse(os.path.exists(upload_dir))
        self.assertTrue(os.path.exists(other_dir))
        seen = self.analyze(fileUploadId=file_upload_id)
        self.assertEqual(seen, {"error": "uploadedFileNotFound"})

    # Two analyses of the same upload at the same time: never an analysis of no file
    def test_upload_is_taken_by_a_single_analysis(self):
        file_upload_id, upload_dir = self.add_upload()
        taken_dir = uploads.take_upload(file_upload_id)
        self.assertEqual(list_files(taken_dir), ["sources.zip"])
        self.assertFalse(os.path.exists(upload_dir))
        self.assertIsNone(uploads.take_upload(file_upload_id))
        # Left by a killed process
        make_old(taken_dir, 2 * DAY)
        uploads.remove_expired_uploads()
        self.assertFalse(os.path.exists(taken_dir))

    def test_upload_of_a_read_only_volume_is_analyzed(self):
        file_upload_id, upload_dir = self.add_upload()
        with (
            mock.patch("os.rename", side_effect=PermissionError(13, "denied")),
            self.assertLogs(level="WARNING"),
        ):
            self.assertEqual(uploads.take_upload(file_upload_id), upload_dir)

    def test_snippet_is_not_logged(self):
        with self.assertLogs(level="INFO") as logs:
            self.analyze(snippet="secret = 1", snippetExtension=".py")
        self.assertNotIn("secret", "\n".join(logs.output))

    def test_kept_upload_can_be_analyzed_again(self):
        self.set_variable("KEEP_AFTER_ANALYSIS", "true")
        file_upload_id, _upload_dir = self.add_upload()
        for _ in range(2):
            self.assertEqual(
                self.analyze(fileUploadId=file_upload_id)["files"], ["a.py"]
            )
        self.assertEqual(self.list_work_folders(), [])

    def test_archives_over_the_limits_are_refused(self):
        for name, value, members in (
            ("MAX_FILES", "2", {"a": "", "b": "", "c": ""}),
            # Folders that are not listed in the archive
            ("MAX_FILES", "20", {"a/" * 20 + "b": ""}),
            ("MAX_EXTRACTED_SIZE_MB", "1", {"a": "0" * (uploads.MEGABYTE + 1)}),
            ("MAX_EXTRACTED_SIZE_MB", "1", {"a": "0" * 600_000, "b": "0" * 600_000}),
        ):
            with self.subTest(name=name):
                self.set_variable(name, value)
                file_upload_id, upload_dir = self.add_upload(members)
                seen = self.analyze(fileUploadId=file_upload_id)
                self.assertEqual(seen, {"error": "uploadedArchiveRefused"})
                self.assertEqual(self.list_work_folders(), [])
                self.assertFalse(os.path.exists(upload_dir))

    def test_archive_at_the_limits_is_analyzed(self):
        self.set_variable("MAX_FILES", "2")
        self.set_variable("MAX_EXTRACTED_SIZE_MB", "1")
        file_upload_id, _upload_dir = self.add_upload(
            {"a": "0" * (uploads.MEGABYTE - 1), "b": "0"}
        )
        self.assertEqual(self.analyze(fileUploadId=file_upload_id)["files"], ["a", "b"])

    def test_invalid_archive_is_refused(self):
        file_upload_id, upload_dir = self.build_upload()
        write_files(upload_dir, {"sources.zip": "text"})
        seen = self.analyze(fileUploadId=file_upload_id)
        self.assertEqual(seen, {"error": "uploadedArchiveRefused"})

    # Their decompression can use a lot of memory, even if the declared size is small
    def test_other_compression_methods_are_refused(self):
        for method in (zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA):
            with self.subTest(method=method):
                file_upload_id, upload_dir = self.build_upload()
                archive_path = os.path.join(upload_dir, "sources.zip")
                with zipfile.ZipFile(archive_path, "w", method) as archive:
                    archive.writestr("a.py", "a = 1")
                seen = self.analyze(fileUploadId=file_upload_id)
                self.assertEqual(seen, {"error": "uploadedArchiveRefused"})

    # Another job would remove the folder of the running analysis
    def test_work_folder_does_not_have_the_date_of_the_upload(self):
        file_upload_id, upload_dir = self.build_upload()
        write_files(upload_dir, {"a.py": "a = 1"})
        make_old(upload_dir, 2 * DAY)
        seen = self.analyze(fileUploadId=file_upload_id)
        self.assertEqual(seen["files"], ["a.py"])
        self.assertLess(seen["age"], 3600)

    # The limit is checked on the sizes written in the archive
    def test_archive_lying_about_its_size(self):
        content = io.BytesIO()
        with zipfile.ZipFile(content, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("a", b"0" * 5_000_000)
        size = (5_000_000).to_bytes(4, "little")
        self.assertEqual(content.getvalue().count(size), 2)
        archive_path = os.path.join(self.temp, "a.zip")
        with open(archive_path, "wb") as file:
            file.write(content.getvalue().replace(size, (100).to_bytes(4, "little")))
        folder = os.path.join(self.temp, "out")
        with self.assertRaises(uploads.UploadRefused):
            uploads.extract_archive(archive_path, folder)
        self.assertLessEqual(os.path.getsize(os.path.join(folder, "a")), 100)

    def test_folders_left_by_killed_jobs(self):
        prefix = os.path.join(self.temp, "ct-megalinter-x")
        old = self.add_folder(f"{prefix}leftover", 2 * DAY)
        running = self.add_folder(f"{prefix}running1")
        other = self.add_folder(os.path.join(self.temp, "other"), 2 * DAY)
        # The lifetime of the uploads can be shorter than an analysis
        self.set_variable("LIFETIME_SECONDS", "1")
        make_old(running, 3600)
        self.analyze(snippet="a", snippetExtension=".py")
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.exists(running))
        self.assertTrue(os.path.exists(other))


class FolderRemovalTest(ServerRetentionTestCase):
    def add_upload_folder(self, age):
        file_upload_id = f"FILE_{uuid.uuid4()}"
        return self.add_folder(uploads.get_upload_dir(file_upload_id), age)

    def test_expired_uploads(self):
        uploads.remove_expired_uploads()
        old = self.add_upload_folder(DAY + 60)
        recent = self.add_upload_folder(DAY - 60)
        other = self.add_folder(os.path.join(uploads.UPLOAD_ROOT, "other"), 2 * DAY)
        uploads.remove_expired_uploads()
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.exists(recent))
        self.assertTrue(os.path.exists(other))
        self.set_variable("LIFETIME_SECONDS", "3600")
        uploads.remove_expired_uploads()
        self.assertFalse(os.path.exists(recent))

    def test_no_lifetime(self):
        old = self.add_upload_folder(365 * DAY)
        self.set_variable("LIFETIME_SECONDS", "0")
        uploads.remove_expired_uploads()
        self.assertTrue(os.path.exists(old))

    def test_links_are_not_followed(self):
        outside = self.add_folder(os.path.join(self.temp, "outside"), 2 * DAY)
        folder = self.add_upload_folder(0)
        self.add_link(os.path.join(folder, "link"), outside)
        uploads.remove_folder(folder)
        self.assertFalse(os.path.exists(folder))
        self.assertEqual(list_files(outside), ["sub/a.py"])

    def test_folder_replaced_by_a_link(self):
        outside = self.add_folder(os.path.join(self.temp, "outside"), 2 * DAY)
        os.makedirs(uploads.UPLOAD_ROOT)
        link = uploads.get_upload_dir(f"FILE_{uuid.uuid4()}")
        self.add_link(link, outside)
        with self.assertLogs(level="WARNING"):
            uploads.remove_folder(link)
        uploads.remove_expired_uploads()
        self.assertEqual(list_files(outside), ["sub/a.py"])

    def test_failure_is_only_logged(self):
        folder = self.add_upload_folder(0)
        with (
            mock.patch("os.rmdir", side_effect=PermissionError(13, "denied")),
            self.assertLogs(level="WARNING") as logs,
        ):
            uploads.remove_folder(folder)
        self.assertIn("denied", logs.output[0])
        # The sources themselves are deleted
        self.assertEqual(list_files(folder), [])


class FakeUpload(io.BytesIO):
    filename = "a.py"
    reads = 0

    async def read(self, size):
        self.reads += 1
        return super().read(size)


class FakeAsyncFile:
    def __init__(self, path, mode):
        self.file = open(path, mode)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        self.file.close()

    async def write(self, content):
        self.file.write(content)


class ApiRetentionTest(ServerRetentionTestCase):
    @contextlib.contextmanager
    def server(self):
        with server_modules():
            server = importlib.import_module("server.server")
            server.aiofiles.open = FakeAsyncFile
            yield server

    def test_upload_is_written_by_parts(self):
        content = b"0123456789" * 300_000
        upload = FakeUpload(content)
        with self.server() as server:
            answer = asyncio.run(server.create_upload_file(upload))
        upload_dir = uploads.get_upload_dir(answer["fileUploadId"])
        with open(os.path.join(upload_dir, "a.py"), "rb") as file:
            self.assertEqual(file.read(), content)
        self.assertEqual(upload.reads, 4)

    def test_ids_can_not_be_guessed_from_another_one(self):
        with self.server() as server:
            ids = [
                server.server_id,
                asyncio.run(server.create_upload_file(FakeUpload()))["fileUploadId"],
                asyncio.run(
                    server.request_analysis(build_request(snippet="a"))
                ).request_id,
            ]
        for identifier in ids:
            self.assertRegex(identifier, REDIS_ID_REGEX)
            self.assertEqual(uuid.UUID(identifier.partition("_")[2]).version, 4)

    def test_size_limit_of_the_requests(self):
        with self.server() as server:
            self.assertEqual(server.app.options["max_body_size"], 1024 * 1024 * 1024)
        self.set_variable("MAX_SIZE_MB", "5")
        with self.server() as server:
            self.assertEqual(server.app.options["max_body_size"], 5 * 1024 * 1024)

    def test_upload_no_longer_on_the_server(self):
        with self.server() as server:
            with self.assertRaises(FakeHTTPException) as raised:
                request = build_request(fileUploadId=f"FILE_{uuid.uuid4()}")
                asyncio.run(server.request_analysis(request))
        self.assertEqual(raised.exception.status_code, 404)

    def test_expired_uploads_are_deleted_while_the_api_runs(self):
        old = self.add_folder(uploads.get_upload_dir(f"FILE_{uuid.uuid4()}"), 2 * DAY)

        async def run(server):
            async with server.app.options["lifespan"](server.app):
                await asyncio.sleep(0)
                await asyncio.sleep(0)

        with self.server() as server:
            asyncio.run(run(server))
        self.assertFalse(os.path.exists(old))

    def test_invalid_lifetime_stops_the_api(self):
        self.set_variable("LIFETIME_SECONDS", "24h")

        async def run(server):
            async with server.app.options["lifespan"](server.app):
                pass

        with self.server() as server:
            with self.assertRaises(ValueError):
                asyncio.run(run(server))

    def test_failed_requests_do_not_stay_in_redis(self):
        with self.server() as server:
            asyncio.run(server.request_analysis(build_request(snippet="a")))
        self.assertEqual(server.q.enqueue.call_args.kwargs, {"failure_ttl": DAY})


if __name__ == "__main__":
    unittest.main()
