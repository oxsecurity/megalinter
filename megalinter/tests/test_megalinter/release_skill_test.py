#!/usr/bin/env python3
# Rules of the release skill (.claude/skills/release): text of the release notes, runs that belong
# to a release, files that carry the version. No network
import importlib
import os
import re
import sys
import unittest

import yaml
from megalinter import utilstest

SCRIPTS_DIR = os.path.join(
    utilstest.get_root_dir(), ".claude", "skills", "release", "scripts"
)
CHANGELOG = """# Changelog

## [Unreleased]

- Fixes

## [v1.2.0] - 2027-01-02

- Breaking changes
  - **Option** removed (#1)
    - Use another one

- Linter versions upgrades (2)
  - [ruff](https://x) from 1 to **2**
  - [black](https://y) from 1 to **2**

## [v1.1.0] - 2026-01-02

- Fixes
  - Old
"""
GENERATED = """## What's Changed
* Fix A by @maintainer in https://github.com/oxsecurity/megalinter/pull/1
* Fix B by @someone in https://github.com/oxsecurity/megalinter/pull/2
* Bump by @renovate[bot] in https://github.com/oxsecurity/megalinter/pull/3
* Typo by @maintainer in https://github.com/oxsecurity/megalinter/pull/4

## New Contributors
* @someone made their first contribution in https://github.com/oxsecurity/megalinter/pull/2

**Full Changelog**: https://github.com/oxsecurity/megalinter/compare/v1.1.0...v1.2.0"""


@unittest.skipUnless(os.path.isdir(SCRIPTS_DIR), "the skill is not in this checkout")
class ReleaseSkillTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, SCRIPTS_DIR)
        cls.addClassCleanup(sys.path.remove, SCRIPTS_DIR)
        cls.release = importlib.import_module("release")

    def test_changelog_entry_stops_at_the_next_version(self):
        entry = self.release.changelog_entry(CHANGELOG, "v1.2.0")
        self.assertIn("**Option** removed", entry)
        self.assertNotIn("Old", entry)
        self.assertIsNone(self.release.changelog_entry(CHANGELOG, "v1.3.0"))

    def test_notes_keep_the_changelog_without_the_linter_versions(self):
        notes = self.release.entry_to_notes(
            self.release.changelog_entry(CHANGELOG, "v1.2.0")
        )
        self.assertIn(
            "### Breaking changes\n\n- **Option** removed (#1)\n  - Use another one\n",
            notes,
        )
        self.assertIn("2 linters are upgraded", notes)
        self.assertNotIn("black", notes)

    def test_notes_name_every_other_contributor(self):
        entry = self.release.changelog_entry(CHANGELOG, "v1.2.0")
        notes = self.release.build_notes(
            entry, GENERATED, ["maintainer"], {"Theme": [1]}
        )
        community, main = notes.split("#### Main changes")
        self.assertIn("Fix B by @someone", community)
        self.assertIn("**Theme**\n\n* Fix A by @maintainer", main)
        self.assertIn("## New Contributors\n* @someone", main)
        self.assertTrue(notes.rstrip().endswith("compare/v1.1.0...v1.2.0"))
        for absent in ("renovate", "Typo by"):
            self.assertNotIn(absent, notes)

    def test_notes_refuse_an_unknown_pull_request(self):
        with self.assertRaises(ValueError):
            self.release.build_notes("- Fixes", GENERATED, ["maintainer"], {"T": [99]})

    def test_packages_of_another_commit_are_not_the_release(self):
        run = {
            "event": "workflow_dispatch",
            "name": self.release.PACKAGE_WORKFLOWS[0],
            "head_branch": "main",
            "head_sha": "abc",
        }
        self.assertTrue(self.release.is_release_run(run, "v1.2.0", "abc"))
        self.assertFalse(self.release.is_release_run(run, "v1.2.0", "def"))
        tagged = {"event": "release", "name": "x", "head_branch": "v1.1.0"}
        self.assertFalse(self.release.is_release_run(tagged, "v1.2.0", "abc"))

    def test_private_lines_finds_folders_and_tokens(self):
        token = "ghp_" + "a" * 36
        folders = ["C:\\Users\\me", "C:/git/megalinter"]
        for line in (
            "C:/Users/me/x",
            "c:\\users\\me\\x",
            '"C:\\\\Users\\\\me"',
            "/c/Users/me/x",
            "/c/git/megalinter/x",
            token,
        ):
            found = self.release.private_lines(f" kept\n-{line}\n+{line}", folders)
            self.assertEqual(1, len(found), line)
        self.assertEqual([], self.release.private_lines("+normal /home/x", folders))

    def test_hook_versions_reads_every_pin(self):
        hooks = (
            "- mega-linter-runner@1.2.0\n- --release\n    - beta\n`--release vx.y.z`"
        )
        self.assertEqual({"1.2.0", "beta"}, self.release.hook_versions(hooks))

    # The files of the repository must still carry the version where the skill looks for it
    def test_version_is_found_in_the_files_of_the_repository(self):
        root = utilstest.get_root_dir()
        about = open(
            os.path.join(root, "megalinter", "__about__.py"), encoding="utf-8"
        ).read()
        version = "v" + re.search(r'__version__ = "([^"]+)"', about)[1]
        # Not the flavors: between two releases, a build writes the major version in them
        marks = self.release.version_marks(version, [])
        for path, mark in marks.items():
            with open(os.path.join(root, path), encoding="utf-8") as file:
                self.assertIn(mark, file.read(), path)

    def test_package_workflows_exist(self):
        folder = os.path.join(utilstest.get_root_dir(), ".github", "workflows")
        names = set()
        for name in os.listdir(folder):
            with open(os.path.join(folder, name), encoding="utf-8") as file:
                names.add((yaml.safe_load(file) or {}).get("name"))
        self.assertLessEqual(
            {*self.release.RELEASE_WORKFLOWS, *self.release.PACKAGE_WORKFLOWS}, names
        )

    def test_smoke_workflow_is_valid(self):
        with open(os.path.join(SCRIPTS_DIR, "smoke.yml"), encoding="utf-8") as file:
            workflow = yaml.safe_load(file.read().replace("{{VERSION}}", "1.2.0"))
        self.assertEqual({"native", "docker"}, set(workflow["jobs"]))
