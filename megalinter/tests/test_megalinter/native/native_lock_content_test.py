import json
import os
import tempfile
import unittest
from unittest import mock

from megalinter.native.catalog import load_native_specs
from megalinter.tests.test_megalinter.native import native_lock_fixtures as fixtures
from megalinter.tests.test_megalinter.native.native_lock_script import script

ZERO_INTEGRITY = "sha512-" + "A" * 86 + "=="
SHA256 = fixtures.sha256("other")


def problem(resolved, lock):
    generator = script.GENERATOR_VERSIONS.get(resolved["method"], 1)
    return script.linter_lock_problem("X_TOOL", resolved, generator, lock)


class GeneratedLocksTest(unittest.TestCase):
    def test_generated_locks_are_accepted(self):
        for resolved, lock in fixtures.LOCKS:
            self.assertIsNone(problem(resolved, lock()), resolved["method"])

    def test_header_and_unknown_fields(self):
        for resolved, build_lock in fixtures.LOCKS:
            for change in (
                {"extra": True},
                {"linter": "Y_TOOL"},
                {"method": "other"},
                {"format": 2},
                {"generator": 99},
                {"platforms": None, "common": None},
            ):
                self.assertIsNotNone(
                    problem(resolved, {**build_lock(), **change}),
                    (resolved["method"], change),
                )

    # The locks of the repository: a stale one is refreshed by the workflows, an altered one never passes
    def test_locks_of_the_repository(self):
        if not os.path.isdir(script.native_lock.locks_dir()):
            self.skipTest("The Docker images do not contain the native locks")
        specs = load_native_specs()
        check = script.check_locks(specs)
        script.check_runtime_locks(check)
        script.check_unknown_lock_files(specs, check)
        self.assertEqual({}, check.invalid)
        self.assertEqual([], check.unknown)


class AssetLockTest(unittest.TestCase):
    def altered(self, change, platform="linux/amd64"):
        lock = fixtures.binary_lock()
        change(lock["platforms"][platform]["assets"][0])
        return problem(fixtures.BINARY, lock)

    def test_altered_asset(self):
        for change in (
            {"url": "https://github.com/other/tool/releases/download/v1.2.0/tool.tgz"},
            {"url": "http://github.com/acme/tool/releases/download/v1.2.0/tool.exe"},
            {"archive": "zip"},
            {"strip_components": 0},
            {"sha256": ""},
            {"sha256": "0" * 64},
            {"sha256": SHA256.upper()},
            {"sha256": SHA256[:-1]},
            {"size": None},
            {"size": True},
            {"verification": []},
            {"verification": ["checksums_url"]},
            {"verification": ["github_attestation:other/tool"]},
            {"fallback_url": "https://mirror.example/tool.tgz"},
        ):
            self.assertIn("linux/amd64", self.altered(lambda a: a.update(change)) or "")

    def test_missing_fields(self):
        for field in ("url", "archive", "sha256", "size", "verification"):
            self.assertIsNotNone(self.altered(lambda asset: asset.pop(field)), field)

    def test_release_attestation_is_accepted_for_the_same_tag_only(self):
        for tag, accepted in (("v1.2.0", True), ("v1.1.0", False)):
            kind = f"github_release_attestation:acme/tool@{tag}"
            found = self.altered(lambda asset: asset.update(verification=[kind]))
            self.assertEqual(accepted, found is None)

    def test_platforms_versions_and_number_of_assets(self):
        for change in (
            lambda p: p.pop("windows/amd64"),
            lambda p: p.update({"linux/riscv": p["linux/amd64"]}),
            lambda p: p["linux/amd64"].update(version="v1.1.0"),
            lambda p: p["linux/amd64"].update(extra=1),
            lambda p: p["linux/amd64"]["assets"].append(
                p["windows/amd64"]["assets"][0]
            ),
        ):
            lock = fixtures.binary_lock()
            change(lock["platforms"])
            self.assertIsNotNone(problem(fixtures.BINARY, lock))

    def test_registry_assets(self):
        for resolved, build_lock in (
            (fixtures.DOTNET, fixtures.dotnet_lock),
            (fixtures.POWERSHELL, fixtures.powershell_lock),
        ):
            lock = build_lock()
            asset = lock["platforms"]["linux/amd64"]["assets"][0]
            asset["url"] = asset["url"].replace("https://", "https://mirror.example/")
            self.assertIn("url is", problem(resolved, lock))

    def test_go_sums(self):
        for checksum in ("", "h1:" + "A" * 43 + "=", "h1:short="):
            lock = fixtures.go_lock()
            lock["common"]["sums"][fixtures.GO_PACKAGE] = checksum
            self.assertIn("h1 checksum", problem(fixtures.GO, lock))


class NpmLockTest(unittest.TestCase):
    def altered(self, change):
        lock = fixtures.npm_lock()
        change(lock["common"]["package_lock"]["packages"], lock["common"])
        return problem(fixtures.NPM, lock)

    def assert_refused(self, message, change):
        self.assertIn(message, self.altered(change) or "accepted")

    def test_other_sources(self):
        for resolved in (
            "https://registry.example/left/-/left-1.1.0.tgz",
            "http://registry.npmjs.org/left/-/left-1.1.0.tgz",
            "https://registry.npmjs.org/evil/-/evil-1.1.0.tgz",
            "https://registry.npmjs.org/left/-/left-1.0.0.tgz",
            "git+ssh://git@github.com/acme/left.git",
            "file:../left",
            None,
        ):
            self.assert_refused(
                "resolved is",
                lambda p, _: p["node_modules/left"].update(resolved=resolved),
            )

    def test_integrity(self):
        for value in ("", None, ZERO_INTEGRITY, "sha1-" + "a" * 27 + "="):
            self.assert_refused(
                "integrity is not",
                lambda p, _: p["node_modules/left"].update(integrity=value),
            )

    def test_links_are_refused(self):
        self.assert_refused(
            "unexpected fields ['link']",
            lambda p, _: p["node_modules/left"].update(link=True),
        )

    def test_package_that_nothing_requires(self):
        added = fixtures.npm_entry("added", "1.0.0")
        for path in ("node_modules/added", "node_modules/left/node_modules/added"):
            for extra in ({}, {"extraneous": True}):
                self.assert_refused(
                    "no locked package requires it",
                    lambda p, _: p.update({path: {**added, **extra}}),
                )

    def test_package_under_the_name_of_another_one(self):
        other = fixtures.npm_entry("other", "1.1.0", name="other")
        self.assert_refused(
            "node_modules/left is not left",
            lambda p, _: p.update({"node_modules/left": other}),
        )

    def test_bundled_package_is_not_downloaded(self):
        self.assert_refused(
            "a bundled package is not downloaded",
            lambda p, _: p["node_modules/left"].update(inBundle=True),
        )

    def test_folder_outside_of_node_modules(self):
        for path in ("../left", "node_modules/../left", "node_modules/a/b", "left"):
            self.assert_refused(
                "the path is not valid",
                lambda p, _: p.update({path: p["node_modules/left"]}),
            )

    def test_version_of_the_descriptor(self):
        entry = fixtures.npm_entry("@acme/tool", "1.9.0")
        self.assert_refused(
            "locked at 1.9.0",
            lambda p, _: p.update({"node_modules/@acme/tool": entry}),
        )

    def test_root_package(self):
        self.assert_refused(
            "the root of package_lock",
            lambda p, _: p[""]["dependencies"].update(added="1.0.0"),
        )
        self.assert_refused(
            "package_json is not",
            lambda _, common: common["package_json"].update(
                scripts={"postinstall": "true"}
            ),
        )


class PipLockTest(unittest.TestCase):
    def refused(self, requirements, **common):
        lock = fixtures.pip_lock()
        lock["common"] = {"requirements": requirements, **common}
        return problem(fixtures.PIP, lock)

    def test_lines_that_uv_does_not_write(self):
        valid = fixtures.pip_lock()["common"]["requirements"]
        first_line = valid.splitlines()[0]
        for requirements in (
            "--index-url https://pypi.example/simple\n" + valid,
            valid + "-r other.txt\n",
            valid + "added @ https://pypi.example/added.whl\n",
            valid + "added==1.0\n",
            valid + "added==1.0 \\\n",
            valid + "added==1.0 \\\n    --hash=sha256:" + "0" * 64 + "\n",
            valid + "added==1.0 \\\n    --hash=md5:" + "ab" * 16 + "\n",
            valid.replace(
                first_line, "plugin==2.1 ; python_version > '3' --no-binary x \\"
            ),
            "",
        ):
            self.assertIsNotNone(self.refused(requirements), requirements)

    def test_packages_of_the_descriptor(self):
        valid = fixtures.pip_lock()["common"]["requirements"]
        self.assertIn(
            "tool-box is locked at ['0.9']",
            self.refused(valid.replace("[extra]==1.0", "==0.9")),
        )
        self.assertIn("plugin is not", self.refused(valid.replace("plugin", "other")))

    def test_python_requires(self):
        valid = fixtures.pip_lock()["common"]["requirements"]
        self.assertIsNone(self.refused(valid, python_requires=">=3.11"))
        for value in ("3.11", ">=3.11 --pre", None):
            self.assertIsNotNone(self.refused(valid, python_requires=value))


class GemLockTest(unittest.TestCase):
    def refused(self, old, new):
        lock = fixtures.gem_lock()
        content = lock["common"]["gemfile_lock"]
        self.assertIn(old, content)
        lock["common"]["gemfile_lock"] = content.replace(old, new, 1)
        return problem(fixtures.GEM, lock)

    def test_altered_lock(self):
        checksum = f"  json (3.0.0) sha256={fixtures.sha256('json')}\n"
        for old, new in (
            ("https://rubygems.org/", "https://gems.example/"),
            (
                "GEM\n",
                "GIT\n  remote: https://github.com/acme/x\n  specs:\n    x (1.0)\n\nGEM\n",
            ),
            (checksum, ""),
            (checksum, checksum.replace(fixtures.sha256("json"), "0" * 64)),
            ("  tool (= 1.0.0)", "  tool (= 1.0.0)!"),
            ("  tool (= 1.0.0)", "  tool (= 0.9.0)"),
            ("    tool (1.0.0)\n", "    tool (0.9.0)\n"),
            ("      json (>= 2.3, < 4)\n", ""),
            (
                "  ruby\n",
                "  ruby\nGEM\n  remote: https://gems.example/\n  specs:\n    json (3.0.1)\n",
            ),
            ("   2.6.9\n", "   2.6.9\nGIT\n  remote: https://github.com/acme/x\n"),
            ("   2.6.9\n", "   latest\n"),
        ):
            self.assertIsNotNone(self.refused(old, new), (old, new))


class CheckCommandTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        spec = mock.Mock(key="X_TOOL", linter={})
        for patcher in (
            mock.patch.object(script, "load_native_specs", return_value=[spec]),
            mock.patch.object(script, "load_runtime_catalog", return_value={}),
            mock.patch.object(
                script, "resolve_native_install", return_value=fixtures.BINARY
            ),
            mock.patch.object(
                script.native_lock, "locks_dir", return_value=folder.name
            ),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def check(self, lock, name="X_TOOL.json"):
        with open(os.path.join(self.folder, name), "w", encoding="utf-8") as f:
            f.write(lock if isinstance(lock, str) else json.dumps(lock))
        return script.main(["--check"])

    def test_exit_codes(self):
        lock = fixtures.binary_lock()
        self.assertEqual(script.STALE_EXIT_CODE, script.main(["--check"]))
        self.assertEqual(
            script.STALE_EXIT_CODE, self.check({**lock, "spec_hash": SHA256})
        )
        self.assertEqual(0, self.check(lock))
        self.assertEqual(1, self.check({**lock, "platforms": {}}))
        self.assertEqual(1, self.check("[]"))
        self.assertEqual(1, self.check("{"))

    def test_lock_of_an_unknown_linter(self):
        self.assertEqual(0, self.check(fixtures.binary_lock()))
        with self.assertLogs(level="ERROR") as logs:
            self.assertEqual(1, self.check(fixtures.binary_lock(), "Y_TOOL.json"))
        self.assertIn("Delete this file", logs.output[0])

    def test_altered_lock_is_generated_again(self):
        lock = fixtures.binary_lock()
        good = lock["platforms"]
        lock["platforms"] = {"linux/amd64": good["linux/amd64"]}
        self.check(lock)
        options = script.argparse.Namespace(force=False, accept_recent=[])
        spec = script.load_native_specs()[0]
        with mock.patch.dict(
            script.LOCKERS, {"binary": lambda *_args: {"platforms": good}}
        ):
            self.assertEqual("locked", script.lock_linter(spec, options, ""))
            self.assertEqual("unchanged", script.lock_linter(spec, options, ""))
            for malformed in ("{", "[]"):
                self.check(malformed)
                self.assertEqual("locked", script.lock_linter(spec, options, ""))
        with mock.patch.dict(
            script.LOCKERS, {"binary": lambda *_args: {"platforms": {}}}
        ):
            options.force = True
            with self.assertRaisesRegex(script.NativeError, "lock is refused"):
                script.lock_linter(spec, options, "")
        self.assertEqual(0, script.main(["--check"]))


if __name__ == "__main__":
    unittest.main()
