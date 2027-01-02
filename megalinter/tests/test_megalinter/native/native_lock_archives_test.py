import argparse
import json
import os
import tempfile
import unittest
import urllib.error
from unittest import mock

from megalinter.native.context import NativeError
from megalinter.tests.test_megalinter.native.native_lock_script import script

RELEASES = "https://vendor.example/releases"
NAME = "tool-1.0.0.zip"
LOCKED_SHA256 = "ab12" * 16


class ArchivedRuntimeTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.lock_path = os.path.join(self.folder, "tool.json")
        self.provision = {
            "version": "1.0.0",
            "assets": {
                "windows/amd64": {
                    "url": RELEASES + "/tool-{{VERSION}}.zip",
                    "archive": "zip",
                }
            },
            "archives_url": RELEASES + "/archives/{{ASSET_NAME}}",
            "provenance": {"checksums_url": RELEASES + "/sha256sum.txt"},
        }

    def write_lock(self, **altered):
        resolved = script.runtime_provision_resolved({"provision": self.provision})
        asset = {
            "url": f"{RELEASES}/{NAME}",
            "archive": "zip",
            "sha256": LOCKED_SHA256,
            "size": 1,
            "verification": ["checksums_url"],
            **altered,
        }
        content = {
            "@generated": script.native_lock.LOCK_HEADER,
            "format": script.native_lock.LOCK_FORMAT_VERSION,
            "runtime": "tool",
            "spec_hash": script.native_lock.compute_spec_hash(resolved),
            "platforms": {"windows/amd64": {"version": "1.0.0", "assets": [asset]}},
        }
        with open(self.lock_path, "w", encoding="utf-8") as f:
            json.dump(content, f)
        return content

    def lock(self, archived_sha256=LOCKED_SHA256, release_status=404):
        self.urls = []

        def fake_download(url, folder, name=None):
            self.urls.append(url)
            if "/archives/" not in url:
                raise urllib.error.HTTPError(url, release_status, "error", {}, None)
            return os.path.join(folder, NAME), archived_sha256, 1

        with (
            mock.patch.object(script, "download", side_effect=fake_download),
            mock.patch.object(
                script.native_lock, "runtime_lock_path", return_value=self.lock_path
            ),
        ):
            return script.lock_runtime(
                "tool",
                {"provision": self.provision},
                argparse.Namespace(force=True, accept_changes=False, accept_weaker=[]),
                self.folder,
            )

    def test_superseded_build_keeps_its_lock(self):
        content = self.write_lock()
        self.assertTrue(self.lock().startswith("unchanged"))
        self.assertEqual(
            self.urls, [f"{RELEASES}/{NAME}", f"{RELEASES}/archives/{NAME}"]
        )
        with open(self.lock_path, encoding="utf-8") as f:
            self.assertEqual(json.load(f), content)

    def test_changed_archive_is_refused(self):
        self.write_lock()
        with self.assertRaisesRegex(NativeError, "differs from the locked build"):
            self.lock(archived_sha256="b" * 64)

    def test_altered_lock_is_not_kept(self):
        self.write_lock(verification=["gpg:tool"])
        with self.assertRaisesRegex(NativeError, "the lock is altered"):
            self.lock()

    def test_malformed_lock_is_not_kept(self):
        with open(self.lock_path, "w", encoding="utf-8") as f:
            f.write("{")
        with self.assertRaisesRegex(NativeError, "provenance can not be verified"):
            self.lock()

    def test_superseded_build_never_locked_is_refused(self):
        with self.assertRaisesRegex(NativeError, "provenance can not be verified"):
            self.lock()

    def test_lock_of_another_version_is_not_trusted(self):
        self.write_lock()
        self.provision["version"] = "1.0.1"
        with self.assertRaisesRegex(NativeError, "provenance can not be verified"):
            self.lock()

    def test_other_errors_do_not_use_the_archives(self):
        self.write_lock()
        with self.assertRaises(urllib.error.HTTPError):
            self.lock(release_status=503)
        self.assertEqual(self.urls, [f"{RELEASES}/{NAME}"])

    def test_missing_build_fails_without_archives(self):
        self.write_lock()
        del self.provision["archives_url"]
        with self.assertRaises(urllib.error.HTTPError):
            self.lock()
