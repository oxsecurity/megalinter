import argparse
import datetime
import importlib.util
import json
import os
import re
import tempfile
import unittest
from unittest import mock

from megalinter import utilstest
from megalinter.native.context import NativeError

CUTOFF = datetime.datetime(2026, 12, 12, tzinfo=datetime.UTC)
OLD = "2026-11-01T10:00:00Z"
RECENT = "2026-12-22T10:11:21Z"


def load_native_lock_script():
    path = os.path.join(utilstest.get_root_dir(), ".automation", "native_lock.py")
    spec = importlib.util.spec_from_file_location("native_lock_script", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


script = load_native_lock_script()


def lock_options(accept_recent=(), force=False):
    return argparse.Namespace(
        accept_recent=list(accept_recent),
        cooldown_cutoff=CUTOFF,
        verify_signatures=False,
        force=force,
        accept_changes=False,
    )


def option_values(command, option):
    return [
        command[index + 1] for index, value in enumerate(command) if value == option
    ]


class LockTestCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        patcher = mock.patch.object(script, "require_tool", side_effect=lambda x: x)
        patcher.start()
        self.addCleanup(patcher.stop)


class NpmCooldownTest(LockTestCase):
    def lock(self, packages, package_lock, accept_recent=()):
        def fake_run(command, cwd=None, **_kwargs):
            with open(os.path.join(cwd, "package-lock.json"), "w") as f:
                json.dump({"packages": package_lock}, f)

        with mock.patch.object(script, "run", side_effect=fake_run) as run:
            script.lock_npm(
                "X", {"packages": packages}, self.folder, lock_options(accept_recent)
            )
        return run.call_args_list[0].args[0]

    def test_cutoff_applies_to_everything_but_the_pinned_and_accepted_packages(self):
        command = self.lock(
            ["eslint@10.0.0", "@eslint/js@10.0.1"], {}, ["@biomejs/*", "semver"]
        )
        self.assertEqual(["2026-12-12T00:00:00Z"], option_values(command, "--before"))
        self.assertEqual(
            ["eslint", "@eslint/js", "@biomejs/*", "semver"],
            option_values(command, "--min-release-age-exclude"),
        )

    def test_optional_package_left_out_by_npm_is_an_error(self):
        biome = {"optionalDependencies": {"@biomejs/cli-linux-x64": "2.0.0"}}
        with self.assertRaises(script.CooldownError) as raised:
            self.lock(["@biomejs/biome@2.0.0"], {"node_modules/@biomejs/biome": biome})
        self.assertEqual(["@biomejs/cli-linux-x64"], raised.exception.packages)

    def test_optional_package_found_at_any_level(self):
        parent = {"optionalDependencies": {"nested": "1", "hoisted": "1"}}
        script.check_npm_optional_packages(
            {
                "packages": {
                    "": {},
                    "node_modules/a": {},
                    "node_modules/a/node_modules/@s/b": parent,
                    "node_modules/a/node_modules/@s/b/node_modules/nested": {},
                    "node_modules/hoisted": {},
                }
            }
        )


class PipCooldownTest(LockTestCase):
    def test_cutoff_applies_to_everything_but_the_pinned_and_accepted_packages(self):
        def fake_run(command, **_kwargs):
            with open(command[command.index("-o") + 1], "w") as f:
                f.write("tool==1.0\n")

        with (
            mock.patch.object(script, "run", side_effect=fake_run) as run,
            mock.patch.object(
                script.native_lock, "pip_python_floor", return_value=None
            ),
        ):
            script.lock_pip(
                "X",
                {"packages": ["tool[extra]==1.0", "plugin>=2"]},
                self.folder,
                lock_options(["PyYAML", "@npm/*"]),
            )
        command = run.call_args.args[0]
        self.assertEqual(
            ["2026-12-12T00:00:00Z"], option_values(command, "--exclude-newer")
        )
        self.assertEqual(
            ["tool=false", "PyYAML=false"],
            option_values(command, "--exclude-newer-package"),
        )


class GemCooldownTest(LockTestCase):
    index = {
        "json": ["3.2.0 |created_at:" + OLD, "3.3.0 |created_at:" + RECENT],
        # Same version, with the files of one platform added later
        "prism": [
            "1.0.0 |ruby:>= 3,created_at:" + OLD,
            "1.1.0 |ruby:>= 3,created_at:" + OLD,
            "1.1.0-java |ruby:>= 3,created_at:" + RECENT,
        ],
        "rubocop": ["1.93.0 json:>= 2|created_at:" + RECENT],
    }

    # Takes the newest version the Gemfile accepts
    def fake_bundle(self, command, cwd=None, **_kwargs):
        with open(os.path.join(cwd, "Gemfile")) as f:
            gemfile = f.read()
        self.gemfiles.append(gemfile)
        lines = []
        for name, info in self.index.items():
            versions = [line.split(" ")[0] for line in info]
            allowed = [
                version
                for version in versions
                if f'"!= {version.partition("-")[0]}"' not in gemfile
            ]
            if not allowed:
                raise NativeError(f"Could not find compatible versions of {name}")
            lines.append(f"    {name} ({allowed[-1].partition('-')[0]})")
        lines.append("DEPENDENCIES")
        for name, requirements in re.findall(r'^gem "(\S+)", (.*)$', gemfile, re.M):
            requirements = requirements.replace('"', "").replace("1.93.0", "= 1.93.0")
            lines.append(f"  {name} ({requirements})")
        lines += ["CHECKSUMS", "  json (3.2.0) sha256=0", ""]
        with open(os.path.join(cwd, "Gemfile.lock"), "w") as f:
            f.write("\n".join(lines))

    def lock(self, accept_recent=()):
        self.gemfiles = []

        def read_url(url):
            return "\n".join(["---", *self.index[url.rpartition("/")[2]]]).encode()

        with (
            mock.patch.object(script, "run", side_effect=self.fake_bundle),
            mock.patch.object(script, "read_url", side_effect=read_url),
        ):
            return script.lock_gem(
                "X",
                {"packages": ["rubocop:1.93.0"]},
                self.folder,
                lock_options(accept_recent),
            )["common"]

    def test_recent_indirect_gems_are_excluded_during_the_resolution_only(self):
        common = self.lock()
        self.assertEqual(
            {"json": {"3.2.0"}, "prism": {"1.0.0"}, "rubocop": {"1.93.0"}},
            script.locked_gem_versions(common["gemfile_lock"]),
        )
        self.assertIn('gem "json", "!= 3.3.0"', self.gemfiles[1])
        self.assertTrue(
            common["gemfile_lock"].endswith(
                "DEPENDENCIES\n  rubocop (= 1.93.0)\n"
                "CHECKSUMS\n  json (3.2.0) sha256=0\n"
            )
        )
        self.assertEqual(
            'source "https://rubygems.org"\ngem "rubocop", "1.93.0"\n',
            common["gemfile"],
        )

    def test_accepted_gem_is_locked_at_its_recent_version(self):
        locked = script.locked_gem_versions(self.lock(["json"])["gemfile_lock"])
        self.assertEqual({"3.3.0"}, locked["json"])

    def test_gem_without_date_is_refused(self):
        with mock.patch.dict(self.index, {"json": ["3.2.0 |ruby:>= 3"]}):
            with self.assertRaises(script.CooldownError) as raised:
                self.lock()
        self.assertEqual(["json"], raised.exception.packages)


class CooldownFailureTest(unittest.TestCase):
    def resolution_error(self, output):
        with mock.patch.object(script, "run", side_effect=NativeError(output)):
            with self.assertRaises(NativeError) as raised:
                script.run_resolution(["tool"])
        return raised.exception

    def test_blocked_packages_are_named(self):
        for output, packages in (
            (
                "npm error notarget No matching version found for @types/node@^25.1.0 "
                "with a date before 01/10/2026 02:00:00.",
                ["@types/node"],
            ),
            ("npm error No versions available for semver", ["semver"]),
            (
                "hint: `pyyaml` was filtered by `exclude-newer` to only include "
                "packages uploaded before 2026-09-01T00:00:00Z.",
                ["pyyaml"],
            ),
        ):
            error = self.resolution_error(output)
            self.assertIsInstance(error, script.CooldownError)
            self.assertEqual(packages, error.packages)
            action = script.linter_failure_action("X", error)
            self.assertIn(f'--accept-recent "{packages[0]}"', action)

    def test_other_failures_are_not_blamed_on_the_cooldown(self):
        error = self.resolution_error("npm error code E503")
        self.assertNotIsInstance(error, script.CooldownError)
        self.assertIn("native_install", script.linter_failure_action("X", error))


class LockRegenerationTest(unittest.TestCase):
    common = {
        "package_lock": {
            "packages": {"": {}, "node_modules/a/node_modules/@scope/b": {}}
        },
        "requirements": "pyyaml==6.0.3 \\\n    --hash=sha256:0\nnetworkx==3 ; x == '1'\n",
        "gemfile_lock": "GEM\n  specs:\n    json (3.3.0)\n      racc (>= 1)\n",
    }

    def lock(self, **options):
        spec = mock.Mock(key="X", linter={})
        resolved = {"method": "npm", "packages": ["a@1.0.0"]}
        previous = {
            "spec_hash": script.native_lock.compute_spec_hash(resolved),
            "generator": script.GENERATOR_VERSIONS["npm"],
            "common": self.common,
        }
        with (
            mock.patch.object(script, "resolve_native_install", return_value=resolved),
            mock.patch.object(script, "read_previous", return_value=previous),
            mock.patch.object(script, "lock_npm", return_value={}),
            mock.patch.object(script.native_lock, "write_lock"),
        ):
            return script.lock_linter(spec, lock_options(**options), "")

    def test_unchanged_descriptor_keeps_its_lock(self):
        self.assertEqual("unchanged", self.lock())
        self.assertEqual("unchanged", self.lock(accept_recent=["racc", "other"]))

    def test_accepting_a_package_regenerates_the_locks_containing_it(self):
        for name in ("@scope/b", "@scope/*", "PyYAML", "networkx", "json"):
            self.assertEqual("locked", self.lock(accept_recent=[name]), name)


if __name__ == "__main__":
    unittest.main()
