import hashlib
import io
import os
import re
import ssl
import stat
import tarfile
import tempfile
import unittest
import urllib.error
import zipfile
from types import SimpleNamespace
from unittest import mock

from megalinter import MegaLinter
from megalinter.native import extract
from megalinter.native.context import NativeError
from megalinter.native.download import (
    ATTEMPTS,
    DownloadError,
    fetch_verified,
    sha256_of_file,
    unreachable_hosts,
)


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


class FakeOpener:
    def __init__(self, content):
        self.content = content
        self.calls = 0

    def open(self, request, timeout=None):
        self.calls += 1
        return FakeResponse(self.content)


# Answers each URL with its content, or with an HTTP error when it is a status code
class FakeSite:
    def __init__(self, answers):
        self.answers = answers
        self.urls = []

    def open(self, request, timeout=None):
        url = request.full_url
        self.urls.append(url)
        answer = self.answers[url]
        if isinstance(answer, int):
            raise urllib.error.HTTPError(url, answer, "error", None, None)
        return FakeResponse(answer)


def tar_bytes(entries, kind="w:gz"):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode=kind) as archive:
        for name, content, entry_type, link in entries:
            info = tarfile.TarInfo(name)
            info.type = entry_type
            if entry_type == tarfile.REGTYPE:
                info.size = len(content)
                info.mode = 0o755
                archive.addfile(info, io.BytesIO(content))
            else:
                info.linkname = link
                archive.addfile(info)
    return buffer.getvalue()


class DownloadTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.content = b"megalinter native"
        self.sha256 = hashlib.sha256(self.content).hexdigest()

    def test_download_verified_and_cached(self):
        opener = FakeOpener(self.content)
        path = fetch_verified(
            "https://example.com/a",
            self.sha256,
            len(self.content),
            self.folder,
            opener=opener,
        )
        self.assertEqual(sha256_of_file(path), self.sha256)
        fetch_verified(
            "https://example.com/a",
            self.sha256,
            len(self.content),
            self.folder,
            opener=opener,
        )
        self.assertEqual(opener.calls, 1)

    def test_sha256_mismatch_is_rejected_and_nothing_is_kept(self):
        with self.assertRaises(NativeError):
            fetch_verified(
                "https://example.com/a",
                "0" * 64,
                len(self.content),
                self.folder,
                opener=FakeOpener(self.content),
            )
        self.assertEqual(os.listdir(self.folder), [])

    def test_http_is_rejected(self):
        with self.assertRaises(NativeError):
            fetch_verified(
                "http://example.com/a",
                self.sha256,
                None,
                self.folder,
                opener=FakeOpener(self.content),
            )

    def test_larger_than_locked_size_is_rejected(self):
        with self.assertRaises(NativeError):
            fetch_verified(
                "https://example.com/a",
                self.sha256,
                3,
                self.folder,
                opener=FakeOpener(self.content),
            )

    def test_offline_requires_cache(self):
        with self.assertRaises(NativeError):
            fetch_verified(
                "https://example.com/a", self.sha256, None, self.folder, offline=True
            )


# windows.php.net moves a PHP build to another folder when the next one is released
class FallbackUrlTest(unittest.TestCase):
    url = "https://example.com/releases/a.zip"
    fallback_url = "https://example.com/releases/archives/a.zip"

    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.content = b"megalinter native"
        self.sha256 = hashlib.sha256(self.content).hexdigest()

    def fetch(self, site, fallback_url=fallback_url):
        return fetch_verified(
            self.url,
            self.sha256,
            len(self.content),
            self.folder,
            opener=site,
            fallback_url=fallback_url,
        )

    def test_fallback_is_used_on_404(self):
        site = FakeSite({self.url: 404, self.fallback_url: self.content})
        self.assertEqual(sha256_of_file(self.fetch(site)), self.sha256)
        self.assertEqual(site.urls, [self.url, self.fallback_url])

    def test_fallback_is_not_called_when_the_url_works(self):
        site = FakeSite({self.url: self.content})
        self.fetch(site)
        self.assertEqual(site.urls, [self.url])

    def test_fallback_content_must_match_the_sha256(self):
        tampered = b"x" * len(self.content)
        site = FakeSite({self.url: 404, self.fallback_url: tampered})
        with self.assertRaisesRegex(NativeError, "sha256 mismatch"):
            self.fetch(site)
        self.assertEqual(os.listdir(self.folder), [])

    def test_sha256_mismatch_does_not_use_the_fallback(self):
        tampered = b"x" * len(self.content)
        site = FakeSite({self.url: tampered, self.fallback_url: self.content})
        with self.assertRaisesRegex(NativeError, "sha256 mismatch"):
            self.fetch(site)
        self.assertEqual(site.urls, [self.url])

    def test_other_http_errors_do_not_use_the_fallback(self):
        site = FakeSite({self.url: 403, self.fallback_url: self.content})
        with self.assertRaisesRegex(NativeError, "Unable to download"):
            self.fetch(site)
        self.assertEqual(site.urls, [self.url])

    def test_404_without_fallback_is_an_error(self):
        with self.assertRaisesRegex(NativeError, "Unable to download"):
            self.fetch(FakeSite({self.url: 404}), fallback_url=None)

    def test_the_error_gives_the_address_of_the_failed_fallback(self):
        site = FakeSite({self.url: 404, self.fallback_url: 403})
        with self.assertRaisesRegex(NativeError, re.escape(self.fallback_url)):
            self.fetch(site)

    def test_http_fallback_is_rejected(self):
        with self.assertRaisesRegex(NativeError, "non-HTTPS"):
            self.fetch(FakeSite({self.url: 404}), fallback_url="http://example.com/a")


# Gives its answers one after the other: an exception is raised, anything else is the content
class FlakySite:
    def __init__(self, *answers):
        self.answers = list(answers)

    def open(self, request, timeout=None):
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return FakeResponse(answer)


class RetryTest(unittest.TestCase):
    url = "https://example.com/releases/a.zip"
    content = b"megalinter native"

    def setUp(self):
        self.folder = tempfile.mkdtemp()
        patcher = mock.patch("megalinter.native.download.time.sleep")
        self.sleep = patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(unreachable_hosts.clear)

    def fetch(self, site):
        sha256 = hashlib.sha256(self.content).hexdigest()
        return fetch_verified(
            self.url, sha256, len(self.content), self.folder, opener=site
        )

    def http_error(self, code, headers=None):
        return urllib.error.HTTPError(self.url, code, "error", headers, None)

    def test_transient_errors_are_retried(self):
        for error in (
            self.http_error(429),
            self.http_error(503),
            urllib.error.URLError("unreachable"),
            ConnectionResetError(),
            TimeoutError(),
            b"trunc",
        ):
            with self.subTest(repr(error)):
                self.folder = tempfile.mkdtemp()
                cached = self.fetch(FlakySite(error, self.content))
                self.assertTrue(os.path.isfile(cached))

    def test_permanent_errors_are_not_retried(self):
        certificate = ssl.SSLCertVerificationError("self-signed certificate")
        for error, message in (
            (self.http_error(404), "Unable to download"),
            (urllib.error.URLError(certificate), "self-signed certificate"),
            (PermissionError(), "Unable to download"),
            (b"x" * len(self.content), "sha256 mismatch"),
        ):
            with self.subTest(repr(error)):
                with self.assertRaisesRegex(NativeError, message):
                    self.fetch(FlakySite(error, self.content))
        self.sleep.assert_not_called()

    def test_the_error_is_raised_after_the_last_attempt(self):
        site = FlakySite(*[self.http_error(503) for _ in range(ATTEMPTS)])
        with self.assertRaisesRegex(NativeError, "Unable to download"):
            self.fetch(site)
        self.assertEqual(site.answers, [])
        self.assertEqual([call.args[0] for call in self.sleep.mock_calls], [2, 4, 8])
        self.assertEqual(os.listdir(self.folder), [])

    def test_the_delay_asked_by_the_server_is_used(self):
        for asked, expected in (
            ("7", 7),
            ("0", 2),
            ("3600", 60),
            ("Wed, 21 Oct 2026", 2),
        ):
            with self.subTest(asked):
                self.folder = tempfile.mkdtemp()
                error = self.http_error(429, {"Retry-After": asked})
                self.fetch(FlakySite(error, self.content))
                self.sleep.assert_called_with(expected)

    def test_an_unreachable_host_is_tried_once_for_the_next_files(self):
        error = urllib.error.URLError("unreachable")
        with self.assertRaises(DownloadError):
            self.fetch(FlakySite(*[error] * ATTEMPTS))
        self.sleep.reset_mock()
        with self.assertRaises(DownloadError):
            self.fetch(FlakySite(error))
        self.sleep.assert_not_called()
        self.fetch(FlakySite(self.content))
        self.folder = tempfile.mkdtemp()
        self.fetch(FlakySite(error, self.content))

    def test_a_failed_download_is_an_error_when_all_linters_are_wanted(self):
        linters = [SimpleNamespace(name=name) for name in ("A", "B", "C")]
        selection = SimpleNamespace(
            selected=linters, not_listed=[], listed_not_active=[], wants_all=True
        )
        run = mock.Mock(request_id=None, skipped_linters_details=[])
        with (
            mock.patch.object(
                MegaLinter.native_selection,
                "select_native_linters",
                return_value=selection,
            ),
            mock.patch.object(MegaLinter, "spec_from_linter"),
            mock.patch.object(MegaLinter, "NativeInstaller") as installer,
        ):
            installer.return_value.status.return_value = ("not installed", None)
            installer.return_value.install.side_effect = [
                NativeError("runtime not found"),
                DownloadError("Unable to download"),
                None,
            ]
            with self.assertRaisesRegex(NativeError, "^B: Unable to download$"):
                MegaLinter.Megalinter.apply_native_selection(run, set())
        self.assertEqual(installer.return_value.install.call_count, 3)
        self.assertEqual([d["key"] for d in run.skipped_linters_details], ["A"])


class ExtractTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.archive = os.path.join(tempfile.mkdtemp(), "archive")
        self.destination = os.path.join(self.folder, "dest")

    def write_tar(self, entries):
        with open(self.archive, "wb") as f:
            f.write(tar_bytes(entries))

    def test_tar_with_strip_components(self):
        self.write_tar([("tool-1.0/bin/tool", b"x", tarfile.REGTYPE, None)])
        extract.extract_archive(self.archive, "tar.gz", self.destination, 1)
        self.assertTrue(os.path.isfile(os.path.join(self.destination, "bin", "tool")))

    def test_tar_path_traversal_is_rejected(self):
        self.write_tar([("../evil", b"x", tarfile.REGTYPE, None)])
        with self.assertRaises(NativeError):
            extract.extract_archive(self.archive, "tar.gz", self.destination)
        self.assertFalse(os.path.exists(os.path.join(self.folder, "evil")))

    def test_tar_absolute_path_is_rejected(self):
        self.write_tar([("/tmp/evil", b"x", tarfile.REGTYPE, None)])
        with self.assertRaises(NativeError):
            extract.extract_archive(self.archive, "tar.gz", self.destination)

    def test_tar_symlink_escaping_is_rejected(self):
        self.write_tar([("link", b"", tarfile.SYMTYPE, "../../etc/passwd")])
        with self.assertRaises(NativeError):
            extract.extract_archive(self.archive, "tar.gz", self.destination)

    def test_tar_relative_symlink_inside_archive_is_allowed(self):
        self.write_tar(
            [
                ("node/lib/npm-cli.js", b"x", tarfile.REGTYPE, None),
                ("node/bin/npm", b"", tarfile.SYMTYPE, "../lib/npm-cli.js"),
            ]
        )
        extract.extract_archive(self.archive, "tar.gz", self.destination, 1)
        self.assertTrue(os.path.lexists(os.path.join(self.destination, "bin", "npm")))

    def test_tar_relative_symlink_escaping_after_strip_is_rejected(self):
        self.write_tar([("node/bin/npm", b"", tarfile.SYMTYPE, "../../../outside")])
        with self.assertRaises(NativeError):
            extract.extract_archive(self.archive, "tar.gz", self.destination, 1)

    def test_tar_device_file_is_rejected(self):
        self.write_tar([("dev", b"", tarfile.CHRTYPE, "")])
        with self.assertRaises(NativeError):
            extract.extract_archive(self.archive, "tar.gz", self.destination)

    def test_tar_setuid_bit_is_dropped(self):
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
            info = tarfile.TarInfo("tool")
            info.size = 1
            info.mode = 0o4755
            archive.addfile(info, io.BytesIO(b"x"))
        with open(self.archive, "wb") as f:
            f.write(buffer.getvalue())
        extract.extract_archive(self.archive, "tar.gz", self.destination)
        if os.name == "posix":
            mode = os.stat(os.path.join(self.destination, "tool")).st_mode
            self.assertFalse(mode & stat.S_ISUID)

    def test_zip_path_traversal_is_rejected(self):
        with zipfile.ZipFile(self.archive, "w") as archive:
            archive.writestr("../evil", "x")
        with self.assertRaises(NativeError):
            extract.extract_archive(self.archive, "zip", self.destination)

    def test_zip_symlink_is_rejected(self):
        with zipfile.ZipFile(self.archive, "w") as archive:
            info = zipfile.ZipInfo("link")
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(info, "target")
        with self.assertRaises(NativeError):
            extract.extract_archive(self.archive, "zip", self.destination)

    def test_zip_extracts_files(self):
        with zipfile.ZipFile(self.archive, "w") as archive:
            archive.writestr("top/a.txt", "a")
        extract.extract_archive(self.archive, "zip", self.destination, 1)
        self.assertTrue(os.path.isfile(os.path.join(self.destination, "a.txt")))

    def test_single_file_keeps_given_name(self):
        with open(self.archive, "wb") as f:
            f.write(b"binary")
        extract.extract_archive(self.archive, "none", self.destination, name="tool")
        self.assertTrue(os.path.isfile(os.path.join(self.destination, "tool")))

    def test_single_file_name_cannot_escape(self):
        with open(self.archive, "wb") as f:
            f.write(b"binary")
        with self.assertRaises(NativeError):
            extract.extract_archive(self.archive, "none", self.destination, name="../x")
