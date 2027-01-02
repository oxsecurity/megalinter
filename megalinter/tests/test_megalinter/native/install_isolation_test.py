#!/usr/bin/env python3
# The files of the analyzed repository do not change what is installed by the package managers
import json
import os
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from unittest import mock

from megalinter.native import methods

REAL_RUN = subprocess.run
PACKAGE = "example.com/tool@v1.0.0"
COMMON = {
    "requirements": "",
    "package_json": {},
    "package_lock": {},
    "gemfile": "",
    "gemfile_lock": "",
    "packages": [PACKAGE],
    "sums": {PACKAGE: "h1:sum"},
}


class InstallIsolationTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repository = os.path.join(folder.name, "repository")
        self.destination = os.path.join(folder.name, "destination")
        os.makedirs(self.repository)
        os.makedirs(self.destination)
        # Runs before the cleanup of the folder: Windows does not delete the current folder
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.repository)
        self.calls = []

    def fake_run(self, command, **kwargs):
        self.calls.append((command, kwargs))
        output = json.dumps({"Sum": "h1:sum"}).encode("utf-8")
        return subprocess.CompletedProcess(command, 0, stdout=output)

    def install(self, method, run=None, offline=False, has_uv=True):
        archive = os.path.join(self.repository, "archive")
        with open(archive, "w", encoding="utf-8") as f:
            f.write("verified")
        context = methods.InstallContext(
            "LINTER_TOOL",
            {"allow_install_scripts": [{"package": "tool"}]},
            {"common": COMMON},
            {
                "assets": [{"url": "", "sha256": "", "name": "tool.1.0.0.nupkg"}],
                "package": "tool",
                "version": "1.0.0",
            },
            self.destination,
            self.destination,
            dict(os.environ),
            [],
            offline,
        )
        which = mock.Mock(side_effect=lambda name, path: name if has_uv else None)
        with (
            mock.patch.object(methods, "find_tool", side_effect=lambda name, _: name),
            mock.patch.object(methods, "fetch_verified", return_value=archive),
            mock.patch.object(methods.shutil, "which", which),
            mock.patch.object(
                methods.subprocess, "run", side_effect=run or self.fake_run
            ),
        ):
            methods.INSTALLERS[method](context)

    def test_no_command_runs_in_the_repository(self):
        for method, commands, has_uv in (
            ("pip", 2, True),
            ("pip", 2, False),
            ("npm", 2, True),
            ("gem", 1, True),
            ("dotnet_tool", 1, True),
            ("go", 2, True),
        ):
            with self.subTest(method=method, has_uv=has_uv):
                self.calls = []
                self.install(method, has_uv=has_uv)
                self.assertEqual(commands, len(self.calls))
                for _, kwargs in self.calls:
                    common = os.path.commonpath([self.destination, kwargs["cwd"]])
                    self.assertEqual(self.destination, common)

    def test_dotnet_only_uses_the_verified_packages(self):
        for offline in (False, True):
            with self.subTest(offline=offline):
                self.calls = []
                self.install("dotnet_tool", offline=offline)
                ((command, _),) = self.calls
                self.assertNotIn("--add-source", command)
                config_file = command[command.index("--configfile") + 1]
                self.assertTrue(config_file.startswith(self.destination))
                sources = ET.parse(config_file).getroot().find("packageSources")
                self.assertEqual(["clear", "add"], [source.tag for source in sources])
                packages = os.path.join(self.destination, "packages")
                self.assertEqual(packages, sources[1].get("value"))
                self.assertEqual(["tool.1.0.0.nupkg"], os.listdir(packages))

    # .NET stops at the first global.json found in the current folder and its parents
    def test_dotnet_ignores_the_global_json_of_the_parent_folders(self):
        self.install("dotnet_tool")
        ((_, kwargs),) = self.calls
        with open(os.path.join(kwargs["cwd"], "global.json"), encoding="utf-8") as f:
            self.assertEqual({}, json.load(f))

    # npm otherwise uses the lock of a parent folder declaring the current one as a workspace
    def test_npm_ignores_the_workspaces_of_the_parent_folders(self):
        self.install("npm")
        for command, _ in self.calls:
            self.assertIn("--workspaces=false", command)

    # They are in the repository: a program committed there would install the linters
    def test_tools_are_not_searched_in_the_relative_folders_of_path(self):
        absolute = os.path.abspath("tools")
        path = os.pathsep.join(["bin", ".", absolute])
        with mock.patch.object(
            methods.shutil, "which", return_value=os.path.join(absolute, "tool")
        ) as which:
            methods.find_tool("tool", {"PATH": path})
        which.assert_called_once_with("tool", path=absolute)
        with self.assertRaises(methods.NativeError):
            methods.find_tool("tool", {"PATH": "bin"})

    # "python -m venv" looks for the module in the current folder first
    def test_python_modules_of_the_repository_are_not_run(self):
        module = os.path.join(self.repository, "venv")
        os.makedirs(module)
        for name in ("__init__.py", "__main__.py"):
            with open(os.path.join(module, name), "w", encoding="utf-8") as f:
                f.write("raise SystemExit('module of the repository')\n")

        def run(command, **kwargs):
            if "venv" in command:
                return REAL_RUN([*command, "--without-pip"], **kwargs)
            return self.fake_run(command, **kwargs)

        unsafe = {k: v for k, v in os.environ.items() if k != "PYTHONSAFEPATH"}
        with mock.patch.dict(os.environ, unsafe, clear=True):
            process = REAL_RUN(
                [sys.executable, "-m", "venv", "--help"], capture_output=True
            )
            self.assertIn(b"module of the repository", process.stderr)
            self.install("pip", run=run, has_uv=False)
        venv = os.path.join(self.destination, "venv")
        self.assertTrue(os.path.isfile(methods.venv_python(venv)))


if __name__ == "__main__":
    unittest.main()
