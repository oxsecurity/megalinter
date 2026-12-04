#!/usr/bin/env python3
"""
Unit tests for the config_file_names descriptor property

"""

import os
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

from megalinter import Linter, config, linter_factory, utilstest

# Files shared with other tools: their existence does not prove that they hold
# a configuration for the linter, so they must never be config_file_names
SHARED_CONFIG_FILES = {
    ".editorconfig",
    "Cargo.toml",
    "composer.json",
    "package.json",
    "package.yaml",
    "pyproject.toml",
    "robot.toml",
    "setup.cfg",
    "tox.ini",
}


def activate(linter):
    linter.is_active = True


def list_linters_with_config_file_names():
    linters = []
    for descriptor_file in linter_factory.list_descriptor_files():
        descriptor = linter_factory.build_descriptor_info(descriptor_file)
        for linter_descriptor in descriptor.get("linters", []):
            linter_descriptor = linter_factory.resolve_linter_extends(linter_descriptor)
            if linter_descriptor.get("config_file_names"):
                linters += [(descriptor["descriptor_id"], linter_descriptor)]
    return linters


class ConfigFileNamesTest(unittest.TestCase):
    def build_linter(self, descriptor_id, linter_name, workspace):
        request_id = str(uuid.uuid4())
        config.init_config(request_id, None, {})
        self.addCleanup(config.delete, request_id)
        # Activation depends on files or variables unrelated to the config file
        # search, which only runs for active linters
        with mock.patch.object(
            Linter, "manage_activation", lambda linter, params: activate(linter)
        ):
            return linter_factory.build_linter(
                descriptor_id,
                linter_name,
                {
                    "request_id": request_id,
                    "default_linter_activation": True,
                    "workspace": str(workspace),
                    "linter_rules_path": str(workspace / ".github" / "linters"),
                    "default_rules_location": str(
                        Path(utilstest.get_root_dir()) / "TEMPLATES"
                    ),
                },
            )

    def test_linters_declare_config_file_names(self):
        self.assertGreater(len(list_linters_with_config_file_names()), 1)

    def test_config_file_names_are_consistent(self):
        for descriptor_id, linter in list_linters_with_config_file_names():
            names = linter["config_file_names"]
            with self.subTest(linter=f"{descriptor_id}_{linter['linter_name']}"):
                self.assertIn(linter.get("config_file_name"), names)
                self.assertEqual(len(names), len(set(names)))
                for name in names:
                    self.assertNotIn("/", name)
                    self.assertNotIn(name, SHARED_CONFIG_FILES)

    def test_each_config_file_name_is_used(self):
        for descriptor_id, linter in list_linters_with_config_file_names():
            for name in linter["config_file_names"]:
                with (
                    self.subTest(
                        linter=f"{descriptor_id}_{linter['linter_name']}", name=name
                    ),
                    tempfile.TemporaryDirectory() as workspace_dir,
                ):
                    workspace = Path(workspace_dir)
                    config_file = workspace / name
                    config_file.write_text("", encoding="utf-8")
                    built_linter = self.build_linter(
                        descriptor_id, linter["linter_name"], workspace
                    )
                    self.assertEqual(
                        os.path.normcase(os.path.abspath(built_linter.config_file)),
                        os.path.normcase(str(config_file)),
                    )

    def test_config_file_name_wins_over_other_names(self):
        for descriptor_id, linter in list_linters_with_config_file_names():
            default_name = linter["config_file_name"]
            with (
                self.subTest(linter=f"{descriptor_id}_{linter['linter_name']}"),
                tempfile.TemporaryDirectory() as workspace_dir,
            ):
                workspace = Path(workspace_dir)
                for name in linter["config_file_names"]:
                    (workspace / name).write_text("", encoding="utf-8")
                built_linter = self.build_linter(
                    descriptor_id, linter["linter_name"], workspace
                )
                self.assertEqual(
                    os.path.normcase(os.path.abspath(built_linter.config_file)),
                    os.path.normcase(str(workspace / default_name)),
                )
