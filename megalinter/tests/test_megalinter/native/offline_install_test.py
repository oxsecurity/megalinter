#!/usr/bin/env python3
# NATIVE_OFFLINE: the package managers do not use the network either
import os
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET
from unittest import mock

from megalinter.native import methods
from megalinter.native.context import NativeError

COMMON = {
    "requirements": "ruff==1.0.0\n",
    "package_json": {},
    "package_lock": {},
    "gemfile": "",
    "gemfile_lock": "",
    "packages": ["example.com/tool@v1.0.0"],
    "sums": {},
}


class OfflineInstallTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def context(self, offline, assets=()):
        return methods.InstallContext(
            "PYTHON_RUFF",
            {},
            {"common": COMMON},
            {"assets": list(assets), "package": "tool", "version": "1.0.0"},
            self.folder,
            self.folder,
            {"PATH": os.environ["PATH"]},
            [],
            offline,
        )

    # Nothing is run: the first command is recorded, and fails like a missing package
    def install(self, method, offline, **kwargs):
        failed = subprocess.CompletedProcess([], 1, stdout=b"not in the cache")
        with (
            mock.patch.object(methods, "find_tool", side_effect=lambda name, _: name),
            mock.patch.object(methods.shutil, "which", side_effect=lambda name: name),
            mock.patch.object(methods.subprocess, "run", return_value=failed) as run,
            self.assertRaises(NativeError) as error,
        ):
            methods.INSTALLERS[method](self.context(offline, **kwargs))
        return run, str(error.exception)

    def test_package_managers_are_offline(self):
        for method, name in (
            ("pip", "UV_OFFLINE"),
            ("pip", "PIP_NO_INDEX"),
            ("npm", "npm_config_offline"),
        ):
            with self.subTest(method=method, name=name):
                run, message = self.install(method, True)
                self.assertIn(name, run.call_args.kwargs["env"])
                self.assertIn("NATIVE_OFFLINE is true", message)
                run, message = self.install(method, False)
                self.assertNotIn(name, run.call_args.kwargs["env"])
                self.assertNotIn("NATIVE_OFFLINE", message)

    def test_gems_are_local(self):
        run, message = self.install("gem", True)
        self.assertIn("--local", run.call_args.args[0])
        self.assertIn("NATIVE_OFFLINE is true", message)
        run, _ = self.install("gem", False)
        self.assertNotIn("--local", run.call_args.args[0])

    def test_go_has_no_cache(self):
        run, message = self.install("go", True)
        run.assert_not_called()
        self.assertIn("NATIVE_OFFLINE is true", message)

    def test_dotnet_only_uses_the_downloaded_packages(self):
        run, _ = self.install("dotnet_tool", True)
        command = run.call_args.args[0]
        self.assertNotIn("--add-source", command)
        config_file = command[command.index("--configfile") + 1]
        sources = ET.parse(config_file).getroot().find("packageSources")
        self.assertEqual(["clear", "add"], [source.tag for source in sources])
        self.assertEqual(os.path.join(self.folder, "packages"), sources[1].get("value"))
        revocation = "NUGET_CERT_REVOCATION_MODE"
        self.assertEqual("offline", run.call_args.kwargs["env"][revocation])
        run, _ = self.install("dotnet_tool", False)
        self.assertIn("--add-source", run.call_args.args[0])
        self.assertNotIn(revocation, run.call_args.kwargs["env"])
