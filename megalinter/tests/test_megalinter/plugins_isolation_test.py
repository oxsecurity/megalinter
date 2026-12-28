#!/usr/bin/env python3
"""
The plugins of a run belong to this run: the folder of MegaLinter is shared by all the
repositories of the machine in native mode

"""

import os
import shutil
import tempfile
import threading
import unittest
from unittest import mock

import yaml
from megalinter import (
    MegaLinter,
    config,
    linter_factory,
    plugin_audit,
    plugin_factory,
    utils,
)
from megalinter.native.catalog import load_native_specs

SUFFIX = ".megalinter-descriptor.yml"
BUILT_IN = {
    "descriptor_id": "BUILTIN",
    "descriptor_type": "format",
    "linters": [
        {
            "linter_name": "tool",
            "linter_url": "https://example.test",
            "examples": ["tool a.txt"],
        }
    ],
}


def descriptor(main_id, linter_name="tool", **linter):
    return {
        "descriptor_id": main_id,
        "descriptor_type": "format",
        "linters": [{**BUILT_IN["linters"][0], "linter_name": linter_name, **linter}],
    }


class PluginsIsolationTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.core = os.path.join(self.root, "core")
        self.repository = os.path.join(self.root, "repository")
        self.write(self.core, "builtin", BUILT_IN)
        for module in (linter_factory, utils):
            patch = mock.patch.object(
                module, "get_descriptor_dir", return_value=self.core
            )
            patch.start()
            self.addCleanup(patch.stop)
        plugin_audit.core_inventory.cache_clear()
        self.addCleanup(plugin_audit.core_inventory.cache_clear)
        self.addCleanup(config.delete)
        self.set_environment(native="true", trusted="true")

    def set_environment(self, native, trusted):
        environment = mock.patch.dict(
            os.environ,
            {
                "MEGALINTER_NATIVE": native,
                "MEGALINTER_HOME": os.path.join(self.root, "home"),
                "MEGALINTER_SERVER": "false",
                "NATIVE_TRUST_REPO_COMMANDS": trusted,
            },
        )
        environment.start()
        self.addCleanup(config.refresh_env_snapshot)
        self.addCleanup(environment.stop)
        config.refresh_env_snapshot()

    def write(self, folder, name, content):
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, name + SUFFIX)
        with open(path, "w", encoding="utf-8") as file:
            yaml.dump(content, file)
        return path

    def plugin(self, name, content):
        folder = os.path.join(self.repository, f"mega-linter-plugin-{name}")
        return "file://" + self.write(folder, name, content).replace(os.sep, "/")

    def load(self, request_id, *plugins):
        config.set_config(request_id, {"PLUGINS": list(plugins)})
        return plugin_factory.initialize_plugins(request_id)

    def keys(self, plugins=None):
        config.set_config("keys", {})
        linters = linter_factory.list_all_linters({"request_id": "keys"}, plugins)
        return [linter.name for linter in linters]

    def core_files(self):
        contents = {}
        for name in os.listdir(self.core):
            with open(os.path.join(self.core, name), "rb") as file:
                contents[name] = file.read()
        return contents

    def test_a_plugin_is_known_by_its_run_only(self):
        before = self.core_files()
        plugins = self.load("first", self.plugin("mine", descriptor("MINE")))
        self.assertEqual(self.keys(plugins), ["BUILTIN_TOOL", "MINE_TOOL"])
        self.assertEqual(self.core_files(), before)
        self.assertEqual(self.load("second"), {})
        self.assertEqual(self.keys(), ["BUILTIN_TOOL"])
        self.assertEqual([spec.key for spec in load_native_specs()], ["BUILTIN_TOOL"])

    def test_the_linters_of_a_plugin_are_marked(self):
        plugins = self.load("marked", self.plugin("mine", descriptor("MINE")))
        linters = linter_factory.list_flavor_linters(
            {"request_id": "marked"}, "python", plugins
        )
        self.assertIn(
            ("MINE_TOOL", True),
            [(linter.name, linter.is_plugin) for linter in linters],
        )

    # A git hook during a run, or two requests of the server
    def test_simultaneous_runs_do_not_share_their_plugins(self):
        urls = {
            name: self.plugin(name, descriptor(name.upper())) for name in ("a", "b")
        }
        loaded = threading.Barrier(2, timeout=60)
        results = {}

        def run(name):
            plugins = self.load(name, urls[name])
            loaded.wait()
            results[name] = self.keys(plugins)

        threads = [threading.Thread(target=run, args=[name]) for name in urls]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(
            results,
            {"a": ["A_TOOL", "BUILTIN_TOOL"], "b": ["B_TOOL", "BUILTIN_TOOL"]},
        )

    def test_the_copies_of_the_previous_versions_are_ignored(self):
        copy = {**descriptor("STORED"), "is_plugin": True, "plugin_doc_page": None}
        path = self.write(self.core, "stored", copy)
        self.assertEqual(self.keys(), ["BUILTIN_TOOL"])
        self.assertEqual([spec.key for spec in load_native_specs()], ["BUILTIN_TOOL"])
        # For its author, the names of the plugin are not taken
        inventory = plugin_audit.core_inventory()
        self.assertNotIn("STORED_TOOL", inventory["linter_keys"])
        self.assertNotIn("stored" + SUFFIX, inventory["file_names"])
        self.assertTrue(os.path.isfile(path))

    # The author of a Docker image can add descriptors to it
    def test_the_descriptors_of_a_docker_image_are_all_used(self):
        self.write(self.core, "added", {**descriptor("ADDED"), "is_plugin": True})
        with mock.patch.object(linter_factory, "DOCKER_DESCRIPTOR_DIR", self.core):
            self.assertEqual(self.keys(), ["ADDED_TOOL", "BUILTIN_TOOL"])

    def test_native_mode_refuses_the_names_of_megalinter(self):
        for name, content, conflict in [
            ("builtin", descriptor("OTHER"), "builtin" + SUFFIX),
            ("mine", descriptor("BUILTIN"), "BUILTIN_TOOL"),
            ("mine", descriptor("MINE", name="BUILTIN_TOOL"), "BUILTIN_TOOL"),
            ("mine", descriptor("MINE", descriptor_id="BUILTIN"), "BUILTIN_TOOL"),
            (
                "mine",
                descriptor(
                    "MINE",
                    native_install={"linter_overrides": {"name": "BUILTIN_TOOL"}},
                ),
                "BUILTIN_TOOL",
            ),
        ]:
            with self.subTest(name=name, conflict=conflict):
                url = self.plugin(name, content)
                with self.assertRaises(config.ConfigurationError) as error:
                    self.load("refused", url)
                self.assertIn(conflict, str(error.exception))
                self.assertIn(url, str(error.exception))

    def test_a_plugin_can_add_a_linter_to_a_descriptor_of_megalinter(self):
        plugins = self.load(
            "added", self.plugin("mine", descriptor("BUILTIN", "other-tool"))
        )
        self.assertEqual(self.keys(plugins), ["BUILTIN_TOOL", "BUILTIN_OTHER_TOOL"])

    def test_docker_still_replaces_the_descriptor_with_a_warning(self):
        self.set_environment(native="false", trusted="false")
        url = self.plugin("builtin", descriptor("OTHER"))
        with self.assertLogs(level="WARNING") as logs:
            plugins = self.load("docker", url)
        self.assertIn("uses names of MegaLinter: builtin" + SUFFIX, str(logs.output))
        self.assertEqual(self.keys(plugins), ["OTHER_TOOL"])
        self.assertEqual(self.keys(), ["BUILTIN_TOOL"])

    # As when they were written in the same folder
    def test_the_last_plugin_with_the_same_file_name_is_used(self):
        first = self.plugin("mine", descriptor("FIRST"))
        folder = os.path.join(self.repository, "other", "mega-linter-plugin-mine")
        path = self.write(folder, "mine", descriptor("LAST"))
        plugins = self.load("same", first, "file://" + path.replace(os.sep, "/"))
        self.assertEqual(self.keys(plugins), ["BUILTIN_TOOL", "LAST_TOOL"])

    def test_a_linter_without_linter_name(self):
        for native in ("true", "false"):
            with self.subTest(native=native):
                self.set_environment(native=native, trusted="true")
                named = descriptor("MINE", name="MINE_NAMED")
                del named["linters"][0]["linter_name"]
                self.assertEqual(len(self.load("named", self.plugin("mine", named))), 1)
                del named["linters"][0]["name"]
                with self.assertRaisesRegex(
                    config.ConfigurationError, "linter_name is missing"
                ):
                    self.load("unnamed", self.plugin("mine", named))

    def test_an_untrusted_repository_gets_no_plugin(self):
        url = self.plugin("mine", descriptor("MINE"))
        self.load("trusted", url)
        self.set_environment(native="true", trusted="false")
        self.assertIsNone(self.load("untrusted", url))
        self.assertEqual(self.keys(), ["BUILTIN_TOOL"])

    def test_the_run_gives_its_plugins_to_the_factory(self):
        os.makedirs(self.repository, exist_ok=True)
        self.set_environment(native="false", trusted="false")
        plugins = {"mine" + SUFFIX: descriptor("MINE")}
        with (
            mock.patch.object(
                plugin_factory, "initialize_plugins", return_value=plugins
            ),
            mock.patch.object(
                linter_factory, "list_all_linters", return_value=[]
            ) as list_all_linters,
        ):
            MegaLinter.Megalinter(
                {
                    "request_id": "run",
                    "workspace": self.repository,
                    "REPORT_OUTPUT_FOLDER": "none",
                    "PRINT_ALPACA": "false",
                }
            )
        self.assertEqual(list_all_linters.call_args.args[1], plugins)


if __name__ == "__main__":
    unittest.main()
