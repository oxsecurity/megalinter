import base64
import copy
import hashlib
import io
import json
import os
import tarfile
import tempfile
import unittest
import urllib.error
from typing import Any
from unittest import mock

from megalinter.tests.test_megalinter.native import native_lock_fixtures as fixtures
from megalinter.tests.test_megalinter.native.native_lock_script import (
    script,
    verify_script,
)

REGISTRY = "https://registry.npmjs.org/"


def npm_archive(files):
    content = io.BytesIO()
    with tarfile.open(fileobj=content, mode="w:gz") as archive:
        for name, value in files.items():
            data = json.dumps(value).encode()
            member = tarfile.TarInfo("package/" + name)
            member.size = len(data)
            archive.addfile(member, io.BytesIO(data))
    return content.getvalue()


def sha512_integrity(content):
    return "sha512-" + base64.b64encode(hashlib.sha512(content).digest()).decode()


class VerifyTestCase(unittest.TestCase):
    resolved: dict[str, Any] = {}

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.head = os.path.join(folder.name, "head")
        self.base = os.path.join(folder.name, "base")
        os.makedirs(self.head)
        os.makedirs(self.base)
        # What the upstream answers: {url: content}, 404 for the other ones
        self.upstream = {}
        self.requests = []
        spec = mock.Mock(key="X_TOOL", linter={})
        for target, name, value in (
            (verify_script, "load_native_specs", mock.Mock(return_value=[spec])),
            (verify_script, "load_runtime_catalog", mock.Mock(return_value={})),
            (
                verify_script,
                "resolve_native_install",
                mock.Mock(side_effect=lambda _: self.resolved),
            ),
            (script.native_lock, "locks_dir", mock.Mock(return_value=self.head)),
            (script, "read_url_once", self.answer),
            (script, "download_once", self.fake_download),
        ):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def answer(self, url):
        self.requests.append(url)
        if url not in self.upstream:
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        content = self.upstream[url]
        if isinstance(content, Exception):
            raise content
        return content if isinstance(content, bytes) else json.dumps(content).encode()

    def fake_download(self, url, folder, name=None):
        content = self.answer(url)
        path = os.path.join(folder, name or "file")
        with open(path, "wb") as f:
            f.write(content)
        return path, hashlib.sha256(content).hexdigest(), len(content)

    def verify(self, lock, base=None):
        self.requests.clear()
        for folder, content in ((self.head, lock), (self.base, base)):
            path = os.path.join(folder, "X_TOOL.json")
            if content is not None:
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(content, f)
            elif os.path.exists(path):
                os.remove(path)
        return verify_script.verify_locks(self.base)

    def assert_verified(self, lock, base=None):
        (report,) = self.verify(lock, base)
        self.assertEqual([], report.errors)
        return report

    def assert_refused(self, message, lock, base=None):
        (report,) = self.verify(lock, base)
        self.assertIn(message, "\n".join(report.errors) or "verified")
        return report


class VerifyBinaryTest(VerifyTestCase):
    resolved = fixtures.BINARY

    def setUp(self):
        super().setUp()
        self.attested = True
        patcher = mock.patch.object(script, "verify_asset", self.verify_asset)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.base_lock = self.lock()

    def verify_asset(self, _provenance, version, *_args):
        if self.attested:
            return ["github_attestation:acme/tool"]
        return [f"github_release_attestation:acme/tool@{version}"]

    def lock(self):
        lock = fixtures.binary_lock()
        for platform, entry in lock["platforms"].items():
            content = f"content of {platform}".encode()
            asset = entry["assets"][0]
            asset["sha256"] = hashlib.sha256(content).hexdigest()
            asset["size"] = len(content)
            self.upstream[asset["url"]] = content
        return lock

    def altered(self, **change):
        lock = copy.deepcopy(self.base_lock)
        lock["platforms"]["linux/amd64"]["assets"][0].update(change)
        return lock

    def test_unchanged_lock_costs_nothing(self):
        self.assertEqual([], self.verify(self.base_lock, self.base_lock))
        self.assertEqual([], self.requests)

    def test_new_lock(self):
        report = self.assert_verified(self.base_lock)
        self.assertEqual(2, len(self.requests))
        self.assertEqual(
            ["v1.2.0, github.com (github_attestation), 2 asset(s)"], report.changes
        )

    def test_altered_hash_is_refused_and_only_the_changed_asset_is_read(self):
        lock = self.altered(sha256=fixtures.sha256("tampered"))
        report = self.assert_refused("the sha256 of https://github.com/acme", lock)
        self.assertEqual(1, len(report.errors))
        self.assert_refused("the sha256 of", lock, self.base_lock)
        self.assertEqual(1, len(self.requests))

    def test_altered_size_url_or_field(self):
        self.assert_refused("the size of", self.altered(size=3), self.base_lock)
        self.assert_refused(
            "not the generated one",
            self.altered(url="https://mirror.example/tool.tar.gz"),
            self.base_lock,
        )
        self.assertEqual([], self.requests)

    def test_lock_prepared_for_another_version_is_refused(self):
        lock = {**self.base_lock, "spec_hash": fixtures.sha256("next version")}
        self.assert_refused("is not the one of its descriptor", lock, self.base_lock)
        self.assertEqual([], self.verify(lock, lock))

    def test_provenance_is_the_recorded_one(self):
        self.attested = False
        self.assert_refused("has no build attestation", self.base_lock)
        release = ["github_release_attestation:acme/tool@v1.2.0"]
        report = self.assert_verified(
            self.altered(verification=release), self.base_lock
        )
        self.assertIn("no build attestation anymore", report.warnings[0])

    def test_asset_published_again(self):
        old = self.altered(sha256=fixtures.sha256("old"))
        report = self.assert_verified(self.base_lock, old)
        self.assertIn("published again", report.warnings[0])

    def test_refused_provenance(self):
        refused = mock.Mock(side_effect=script.NativeError("bad signature"))
        with mock.patch.object(script, "verify_asset", refused):
            self.assert_refused("bad signature", self.base_lock)

    def test_network_errors_are_tried_again(self):
        url = self.base_lock["platforms"]["linux/amd64"]["assets"][0]["url"]
        answers = [ConnectionResetError(), TimeoutError(), self.upstream[url]]
        fake_download = script.download_once

        def unstable(asked, folder, name):
            if asked == url:
                self.upstream[url] = answers.pop(0)
            return fake_download(asked, folder, name)

        with (
            mock.patch.object(script, "download_once", unstable),
            mock.patch.object(script.time, "sleep") as sleep,
        ):
            self.assert_verified(self.base_lock)
        self.assertEqual(2, sleep.call_count)

    def test_unreachable_upstream_asks_for_another_run(self):
        self.upstream.clear()
        self.assert_refused("run this job again", self.base_lock)

    def test_unknown_lock(self):
        for folder in (self.head, self.base):
            with open(os.path.join(folder, "OTHER.json"), "w") as f:
                f.write("{}")
        self.assertEqual([], self.verify(self.base_lock, self.base_lock))
        # A new lock, and a changed one (disabled linter)
        os.remove(os.path.join(self.base, "OTHER.json"))
        for _ in range(2):
            (report,) = self.verify(self.base_lock, self.base_lock)
            self.assertEqual("OTHER.json", report.name)
            self.assertTrue(report.errors)
            with open(os.path.join(self.base, "OTHER.json"), "w") as f:
                f.write('{"linter": "OTHER"}')


class VerifyRuntimeTest(VerifyBinaryTest):
    def setUp(self):
        super().setUp()
        self.provision = {
            "version": "v1.2.0",
            "assets": fixtures.BINARY["assets"],
            "provenance": fixtures.BINARY["provenance"],
        }
        verify_script.load_native_specs.return_value = []
        verify_script.load_runtime_catalog.return_value = {
            "x": {"provision": self.provision}
        }
        for folder in (self.head, self.base):
            os.makedirs(os.path.join(folder, "runtimes"))

    def verify(self, lock, base=None):
        resolved = script.runtime_provision_resolved({"provision": self.provision})
        for folder, content in ((self.head, lock), (self.base, base)):
            path = os.path.join(folder, "runtimes", "x.json")
            if content is None:
                if os.path.exists(path):
                    os.remove(path)
                continue
            header = {k: content[k] for k in ("@generated", "format", "platforms")}
            spec_hash = content["spec_hash"]
            if spec_hash == self.base_lock["spec_hash"]:
                spec_hash = script.native_lock.compute_spec_hash(resolved)
            with open(path, "w", encoding="utf-8") as f:
                json.dump({**header, "runtime": "x", "spec_hash": spec_hash}, f)
        self.requests.clear()
        return verify_script.verify_locks(self.base)

    def test_build_moved_to_the_archives(self):
        self.provision["archives_url"] = "https://vendor.example/old/{{ASSET_NAME}}"
        url = self.base_lock["platforms"]["windows/amd64"]["assets"][0]["url"]
        archived = "https://vendor.example/old/tool.exe"
        self.upstream[archived] = self.upstream.pop(url)
        report = self.assert_verified(self.base_lock)
        self.assertIn("is superseded", report.warnings[0])
        self.upstream[archived] = b"other"
        self.assert_refused("the sha256 of", self.base_lock)


class VerifyNpmTest(VerifyTestCase):
    resolved = fixtures.NPM

    def setUp(self):
        super().setUp()
        self.base_lock = fixtures.npm_lock()
        packages = self.packages(self.base_lock)
        shrinkwrap = {
            path.removeprefix("node_modules/pack/"): {
                key: value for key, value in entry.items() if key != "extraneous"
            }
            for path, entry in packages.items()
            if path.startswith("node_modules/pack/")
        }
        archive = npm_archive(
            {"npm-shrinkwrap.json": {"packages": {"": {}, **shrinkwrap}}}
        )
        packages["node_modules/pack"]["integrity"] = sha512_integrity(archive)
        self.upstream[packages["node_modules/pack"]["resolved"]] = archive
        for path, entry in packages.items():
            if path:
                name = entry.get("name") or path.split("node_modules/")[-1]
                self.publish(name, entry)

    def packages(self, lock):
        return lock["common"]["package_lock"]["packages"]

    def publish(self, name, entry):
        quoted = name.replace("/", "%2F")
        self.upstream[f"{REGISTRY}{quoted}/{entry['version']}"] = {
            "dist": {"tarball": entry["resolved"], "integrity": entry["integrity"]},
            "_hasShrinkwrap": entry.get("hasShrinkwrap", False),
            "dependencies": entry.get("dependencies", {}),
        }

    def altered(self, path, **change):
        lock = copy.deepcopy(self.base_lock)
        self.packages(lock).setdefault(path, {}).update(change)
        return lock

    def test_new_lock(self):
        report = self.assert_verified(self.base_lock)
        self.assertIn("new left 0.9.1, 1.1.0", report.changes)

    def test_only_the_changed_packages_are_read(self):
        entry = fixtures.npm_entry("left", "1.2.0")
        self.publish("left", entry)
        report = self.assert_verified(
            self.altered("node_modules/left", **entry), self.base_lock
        )
        self.assertEqual([f"{REGISTRY}left/1.2.0"], self.requests)
        self.assertEqual(["1 updated"], report.changes)
        self.assertEqual([], report.warnings)

    def test_older_version_is_shown(self):
        entry = fixtures.npm_entry("left", "1.0.9")
        self.publish("left", entry)
        report = self.assert_verified(
            self.altered("node_modules/left", **entry), self.base_lock
        )
        self.assertEqual(["left goes back from 1.1.0 to 1.0.9"], report.warnings)

    def test_altered_integrity(self):
        lock = self.altered(
            "node_modules/left", integrity=fixtures.integrity("tampered")
        )
        self.assert_refused("the npm registry has", lock, self.base_lock)

    def test_added_package_needs_a_published_dependency(self):
        added = fixtures.npm_entry("added", "1.0.0")
        self.publish("added", added)
        lock = self.altered("node_modules/added", **added)
        self.packages(lock)["node_modules/left"]["dependencies"] = {"added": "^1.0.0"}
        self.assert_refused("left 1.1.0 does not require added", lock, self.base_lock)

    def test_package_that_is_not_in_the_shrinkwrap(self):
        added = fixtures.npm_entry("added", "1.0.0", extraneous=True)
        self.publish("added", added)
        path = "node_modules/pack/node_modules/added"
        self.assert_refused(
            "not the one of the shrinkwrap", self.altered(path, **added), self.base_lock
        )

    def test_false_shrinkwrap(self):
        self.assert_refused(
            "hasShrinkwrap is not",
            self.altered("node_modules/left", hasShrinkwrap=True),
            self.base_lock,
        )

    def test_bundled_packages_are_in_the_archive(self):
        bundled = {"version": "1.0.0", "inBundle": True}
        path = "node_modules/left/node_modules/in"
        archive = npm_archive(
            {"node_modules/in/package.json": {"name": "in", "version": "1.0.0"}}
        )
        entry = {
            **fixtures.npm_entry("left", "1.1.0", dependencies={"in": "^1.0.0"}),
            "integrity": sha512_integrity(archive),
        }
        self.publish("left", entry)
        self.upstream[entry["resolved"]] = archive
        lock = self.altered("node_modules/left", **entry)
        self.packages(lock)[path] = bundled
        self.assert_verified(lock, self.base_lock)
        self.packages(lock)[path] = {**bundled, "version": "1.0.1"}
        self.assert_refused("does not contain this version", lock, self.base_lock)
        added = fixtures.npm_entry("added", "1.0.0")
        self.publish("added", added)
        self.packages(lock)[path] = {**bundled, "dependencies": {"added": "^1.0.0"}}
        self.packages(lock)["node_modules/added"] = added
        self.assert_refused("in 1.0.0 does not require added", lock, self.base_lock)


class VerifyPipTest(VerifyTestCase):
    resolved = fixtures.PIP

    def setUp(self):
        super().setUp()
        self.publish("plugin", "2.1", ["tool-box"], "plugin.whl")
        self.publish(
            "tool-box",
            "1.0",
            ["typing_extensions>=4; python_version < '3.12'"],
            "tool.whl",
            "tool.tar.gz",
            "later.whl",
        )
        self.upstream["https://pypi.org/pypi/Tool_Box/1.0/json"] = self.upstream[
            "https://pypi.org/pypi/tool-box/1.0/json"
        ]
        self.publish("typing-extensions", "4.0", None, "typing.whl")

    def publish(self, name, version, requires_dist, *files):
        self.upstream[f"https://pypi.org/pypi/{name}/{version}/json"] = {
            "info": {"requires_dist": requires_dist, "requires_python": ">=3.9"},
            "urls": [
                {
                    "digests": {"sha256": fixtures.sha256(file)},
                    "packagetype": "bdist_wheel",
                    "url": f"https://files.pythonhosted.org/{file}",
                }
                for file in files
            ],
        }

    def lock_with(self, requirement):
        lock = fixtures.pip_lock()
        lock["common"]["requirements"] += requirement
        return lock

    def test_new_and_unchanged_lock(self):
        report = self.assert_verified(fixtures.pip_lock())
        self.assertIn("new typing-extensions 4.0", report.changes)
        self.assertEqual([], self.verify(fixtures.pip_lock(), fixtures.pip_lock()))

    def test_file_that_is_not_on_pypi(self):
        lock = fixtures.pip_lock()
        common = lock["common"]
        common["requirements"] = common["requirements"].replace(
            fixtures.sha256("tool.whl"), fixtures.sha256("tampered")
        )
        self.assert_refused("PyPI has no file", lock, fixtures.pip_lock())

    def test_added_package_that_nothing_requires(self):
        self.publish("added", "1.0", None, "added.whl")
        lock = self.lock_with(fixtures.pip_requirement("added", "1.0", "added.whl"))
        self.upstream["https://files.pythonhosted.org/typing.whl.metadata"] = (
            b"Name: typing-extensions\nVersion: 4.0\n"
        )
        self.upstream["https://files.pythonhosted.org/added.whl.metadata"] = b"\n"
        self.assert_refused(
            "no locked package requires ['added']", lock, fixtures.pip_lock()
        )
        # Dependencies that PyPI only gives in the wheel
        self.upstream["https://files.pythonhosted.org/typing.whl.metadata"] = (
            b"Name: typing-extensions\nRequires-Dist: added (>=1)\n"
        )
        self.assert_verified(lock, fixtures.pip_lock())

    def test_python_requires(self):
        lock = fixtures.pip_lock()
        lock["common"]["python_requires"] = ">=3.13"
        self.assert_refused("python_requires must be", lock, fixtures.pip_lock())


class VerifyGemTest(VerifyTestCase):
    resolved = fixtures.GEM

    def setUp(self):
        super().setUp()
        self.publish(json_checksum=fixtures.sha256("json"))

    def publish(self, json_checksum, tool_dependencies="json:< 4&>= 2.3"):
        info = "https://rubygems.org/info/"
        self.upstream[info + "bundler"] = (
            f"---\n2.6.9 |checksum:{fixtures.sha256('bundler')}\n"
        ).encode()
        self.upstream[info + "json"] = (
            f"---\n2.0.0 |checksum:{fixtures.sha256('old')},ruby:>= 2\n"
            f"3.0.0 |checksum:{json_checksum},ruby:>= 2.7,created_at:2026-01-01T00:00:00Z\n"
            f"3.0.0-x86_64-linux |checksum:{fixtures.sha256('json linux')}\n"
        ).encode()
        self.upstream[info + "tool"] = (
            f"---\n1.0.0 {tool_dependencies}|checksum:{fixtures.sha256('tool')}\n"
        ).encode()

    def test_new_lock(self):
        report = self.assert_verified(fixtures.gem_lock())
        self.assertEqual(
            ["new bundler 2.6.9", "new json 3.0.0", "new tool 1.0.0"], report.changes
        )

    def test_bundler_version(self):
        lock = fixtures.gem_lock()
        common = lock["common"]
        common["gemfile_lock"] = common["gemfile_lock"].replace("2.6.9", "2.6.1")
        self.assert_refused("bundler 2.6.1 is not on", lock, fixtures.gem_lock())
        self.upstream["https://rubygems.org/info/bundler"] += (
            f"2.6.1 |checksum:{fixtures.sha256('old bundler')}\n"
        ).encode()
        report = self.assert_verified(lock, fixtures.gem_lock())
        self.assertEqual(["bundler goes back from 2.6.9 to 2.6.1"], report.warnings)

    def test_other_checksum(self):
        self.publish(json_checksum=fixtures.sha256("other"))
        self.assert_refused("json 3.0.0 has the sha256", fixtures.gem_lock())

    def test_dependency_that_is_not_published(self):
        self.publish(fixtures.sha256("json"), tool_dependencies="racc:>= 1")
        self.assert_refused("does not require ['json']", fixtures.gem_lock())


class VerifyOtherRegistriesTest(VerifyTestCase):
    def lock_with_content(self, lock, content):
        asset = lock["platforms"]["linux/amd64"]["assets"][0]
        asset["sha256"] = hashlib.sha256(content).hexdigest()
        asset["size"] = len(content)
        self.upstream[asset["url"]] = content
        return asset

    def test_nuget(self):
        self.resolved = fixtures.DOTNET
        lock = fixtures.dotnet_lock()
        asset = self.lock_with_content(lock, b"nupkg")
        registered = mock.Mock(
            return_value=base64.b64encode(hashlib.sha512(b"nupkg").digest()).decode()
        )
        with mock.patch.object(script, "nuget_package_hash", registered):
            self.assert_verified(lock)
            self.upstream[asset["url"]] = b"other"
            self.assert_refused("differs from the hash of the NuGet registry", lock)

    def test_powershell_gallery(self):
        self.resolved = fixtures.POWERSHELL
        lock = fixtures.powershell_lock()
        asset = self.lock_with_content(lock, b"module")
        self.assert_verified(lock)
        asset["sha256"] = fixtures.sha256("tampered")
        self.assert_refused("has the sha256", lock)

    def test_go(self):
        self.resolved = fixtures.GO
        url = "https://sum.golang.org/lookup/github.com/!acme/tool/cmd@v1.0.0"
        for checksum, accepted in (("go", True), ("other", False)):
            line = f"github.com/Acme/tool/cmd v1.0.0 {fixtures.go_sum(checksum)}"
            self.upstream[url] = f"1\n{line}\n\ngo.sum database tree\n".encode()
            (report,) = self.verify(fixtures.go_lock())
            self.assertEqual(accepted, not report.errors)


class SummaryTest(unittest.TestCase):
    def test_summary(self):
        report = verify_script.LockReport("X_TOOL")
        report.changes = ["new a|`b`\n# title 1.0.0", "2 updated"]
        report.errors = ["refused <b>"]
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "summary.md")
            verify_script.write_summary([report], path)
            with open(path, encoding="utf-8") as f:
                summary = f.read()
        self.assertIn(
            "| X_TOOL | 1 new package(s); 2 updated | refused: refused b |", summary
        )
        self.assertIn("- `new ab # title 1.0.0`", summary)


if __name__ == "__main__":
    unittest.main()
