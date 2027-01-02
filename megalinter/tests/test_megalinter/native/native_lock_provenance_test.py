import argparse
import copy
import http.client
import json
import os
import tempfile
import unittest
import urllib.error
from unittest import mock

from megalinter.native.context import NativeError
from megalinter.tests.test_megalinter.native import native_lock_fixtures as fixtures
from megalinter.tests.test_megalinter.native.native_lock_script import script

URL = "https://github.com/acme/tool/releases/download/v1.2.0/tool.tar.gz"
BUILD = ["github_attestation:acme/tool"]
RELEASE = ["github_release_attestation:acme/tool@v1.2.0"]


def lock_options(accept_changes=False, accept_weaker=()):
    return argparse.Namespace(
        force=True,
        accept_changes=accept_changes,
        accept_weaker=list(accept_weaker),
        accept_recent=[],
    )


class GithubAttestationTest(unittest.TestCase):
    provenance = {
        "github_attestation": "acme/tool",
        "signer_workflow": "acme/tool/.github/workflows/release.yml",
    }

    def setUp(self):
        for target, name, value in (
            (script, "require_tool", lambda name: name),
            (script.time, "sleep", mock.Mock()),
        ):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def verify(self, *results, attestations=None, provenance=None):
        answer = json.dumps({"attestations": attestations or []}).encode()
        if attestations is None:
            answer = urllib.error.HTTPError("", 404, "Not Found", {}, None)
        with (
            mock.patch.object(script, "run", side_effect=results) as run,
            mock.patch.object(script, "read_url_once", side_effect=[answer]) as read,
        ):
            try:
                return script.verify_github_attestation(
                    provenance or self.provenance, "tool.tar.gz", URL, "ab"
                )
            finally:
                self.commands = [call.args[0] for call in run.call_args_list]
                self.read = read

    def test_signer_workflow_is_checked_when_declared(self):
        self.assertEqual(BUILD[0], self.verify(""))
        self.assertEqual(
            [
                "--signer-workflow",
                "acme/tool/.github/workflows/release.yml",
            ],
            self.commands[0][-2:],
        )
        self.assertEqual(
            BUILD[0], self.verify("", provenance={"github_attestation": "acme/tool"})
        )
        self.assertNotIn("--signer-workflow", self.commands[0])
        self.read.assert_not_called()

    def test_release_attestation_when_no_build_attestation_exists(self):
        for attestations in (None, []):
            with self.assertLogs(level="WARNING") as logs:
                found = self.verify(
                    NativeError("no attestation"), "", attestations=attestations
                )
            self.assertEqual(RELEASE[0], found)
            self.assertIn("no build attestation", logs.output[0])
            self.assertEqual(["gh", "release"], self.commands[1][:2])

    def test_refused_build_attestation_never_falls_back(self):
        with self.assertRaisesRegex(NativeError, "other workflow"):
            self.verify(NativeError("other workflow"), "", attestations=[{}])
        self.assertEqual(1, len(self.commands))

    def test_network_error_never_falls_back(self):
        outage = [NativeError("HTTP 502: Bad Gateway")] * script.SIGSTORE_RETRIES
        with self.assertRaisesRegex(NativeError, "HTTP 502"):
            self.verify(*outage, "", attestations=[{}])
        self.assertEqual(script.SIGSTORE_RETRIES, len(self.commands))
        self.assertEqual(BUILD[0], self.verify(outage[0], ""))

    def test_both_attestations_missing(self):
        with self.assertRaisesRegex(NativeError, "no build\nno release"):
            self.verify(NativeError("no build"), NativeError("no release"))


class DownloadTest(unittest.TestCase):
    def download(self, *bodies):
        responses = []
        for body in bodies:
            response = mock.MagicMock(headers={"Content-Length": "4"})
            response.__enter__.return_value = response
            response.read.side_effect = [body, b""]
            responses.append(response)
        opener = mock.Mock()
        opener.open.side_effect = responses
        with (
            tempfile.TemporaryDirectory() as folder,
            mock.patch.object(script, "build_opener", return_value=opener),
            mock.patch.object(script.time, "sleep"),
        ):
            return script.download(URL, folder)

    def test_partial_file_is_downloaded_again(self):
        _, sha256, size = self.download(b"ab", b"abcd")
        self.assertEqual((fixtures.sha256("abcd"), 4), (sha256, size))

    def test_partial_file_is_never_returned(self):
        with self.assertRaises(http.client.IncompleteRead):
            self.download(*[b"ab"] * script.native_download.ATTEMPTS)


class PreviousLockTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.previous = fixtures.binary_lock()
        self.verification = BUILD
        patcher = mock.patch.object(
            script, "verify_asset", lambda *_: self.verification
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def download(self, url, folder, name=None):
        for entry in self.previous["platforms"].values():
            for asset in entry["assets"]:
                if asset["url"] == url:
                    return "", asset["sha256"], asset["size"]
        return "", fixtures.sha256("other"), 1

    def lock(self, method, resolved, previous, key="X_TOOL", **options):
        with mock.patch.object(script, "download", self.download):
            return script.LOCKERS[method](
                key, resolved, self.folder, previous, lock_options(**options)
            )

    def test_same_verification(self):
        self.assertEqual(
            {"platforms": self.previous["platforms"]},
            self.lock("binary", fixtures.BINARY, self.previous),
        )

    def test_lost_build_attestation_is_refused_unless_accepted(self):
        self.verification = RELEASE
        with self.assertRaisesRegex(NativeError, "--accept-weaker X_TOOL"):
            self.lock("binary", fixtures.BINARY, self.previous)
        with self.assertRaisesRegex(NativeError, "--accept-weaker X_TOOL"):
            self.lock(
                "binary", fixtures.BINARY, self.previous, accept_weaker=["Y_TOOL"]
            )
        lock = self.lock(
            "binary", fixtures.BINARY, self.previous, accept_weaker=["X_TOOL"]
        )
        asset = lock["platforms"]["linux/amd64"]["assets"][0]
        self.assertEqual(RELEASE, asset["verification"])

    def test_new_or_still_release_attestation_is_accepted(self):
        self.verification = RELEASE
        self.lock("binary", fixtures.BINARY, None)
        for entry in self.previous["platforms"].values():
            entry["assets"][0]["verification"] = RELEASE
        self.lock("binary", fixtures.BINARY, self.previous)

    # Accepting another content is not accepting another verification
    def test_accepted_change_is_still_verified(self):
        previous = copy.deepcopy(self.previous)
        for entry in previous["platforms"].values():
            entry["assets"][0]["sha256"] = fixtures.sha256("old")
        with self.assertRaisesRegex(NativeError, "changed upstream"):
            self.lock("binary", fixtures.BINARY, previous)
        self.lock("binary", fixtures.BINARY, previous, accept_changes=True)
        self.verification = RELEASE
        with self.assertRaisesRegex(NativeError, "no build attestation anymore"):
            self.lock("binary", fixtures.BINARY, previous, accept_changes=True)

    def test_registry_packages_changed_upstream(self):
        for resolved, build_lock in (
            (fixtures.DOTNET, fixtures.dotnet_lock),
            (fixtures.POWERSHELL, fixtures.powershell_lock),
        ):
            previous = build_lock()
            method = resolved["method"]
            with (
                mock.patch.object(script, "nuget_package_hash", return_value=""),
                mock.patch.object(script, "file_digest", return_value=""),
            ):
                with self.assertRaisesRegex(NativeError, "changed upstream"):
                    self.lock(method, resolved, previous)
                lock = self.lock(method, resolved, previous, accept_changes=True)
            self.assertEqual(
                previous["platforms"].keys(), lock["platforms"].keys(), method
            )

    def test_runtime_changed_upstream(self):
        definition = {
            "provision": {
                name: fixtures.BINARY[name]
                for name in ("version", "assets", "provenance")
            }
        }
        path = os.path.join(self.folder, "runtime.json")
        previous = copy.deepcopy(self.previous)
        previous["platforms"]["linux/amd64"]["assets"][0]["sha256"] = "old"
        with open(path, "w", encoding="utf-8") as f:
            json.dump(previous, f)
        with (
            mock.patch.object(script, "download", self.download),
            mock.patch.object(
                script.native_lock, "runtime_lock_path", return_value=path
            ),
        ):
            with self.assertRaisesRegex(NativeError, "changed upstream"):
                script.lock_runtime("x", definition, lock_options(), self.folder)
            options = lock_options(accept_changes=True)
            self.assertEqual(
                "locked", script.lock_runtime("x", definition, options, self.folder)
            )
            self.verification = RELEASE
            with self.assertRaisesRegex(NativeError, "--accept-weaker x"):
                script.lock_runtime("x", definition, options, self.folder)
            options = lock_options(accept_weaker=["x"])
            self.assertEqual(
                "locked", script.lock_runtime("x", definition, options, self.folder)
            )


if __name__ == "__main__":
    unittest.main()
