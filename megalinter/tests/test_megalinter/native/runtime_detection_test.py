import os
import shutil
import tempfile
import unittest
import uuid
from unittest import mock

import megalinter
from megalinter import MegaLinter, cli, config
from megalinter.Linter import Linter
from megalinter.native import runtimes
from megalinter.tests.test_megalinter.native.git_repository import GitRepositoryTestCase

# File read in the current folder by the fake runtime, like the ones of a version manager
VERSION_FILE = ".fake-tool-version"
DEFINITION = {
    "detect": {
        "executables": ["fake-tool"],
        "version_command": ["{{EXECUTABLE}}", "--version"],
        "version_regex": r"tool (\d+(?:\.\d+)*)",
    },
    "suggest": {},
}


def write_executable(folder, name, output, version_file=None):
    if os.name == "nt":
        path = os.path.join(folder, f"{name}.cmd")
        lines = ["@echo off", f"echo {output}"]
        if version_file is not None:
            lines.insert(1, f"if exist {version_file} type {version_file} & exit /b")
    else:
        path = os.path.join(folder, name)
        lines = ["#!/bin/sh", f"echo '{output}'"]
        if version_file is not None:
            lines.insert(
                1,
                f"if [ -f {version_file} ]; then /bin/cat {version_file}; exit; fi",
            )
    with open(path, "w", encoding="utf-8", newline="\n") as file:
        file.write("\n".join(lines) + "\n")
    os.chmod(path, 0o755)
    return path


class RuntimeDetectionTest(unittest.TestCase):
    def setUp(self):
        self.repository = os.path.realpath(tempfile.mkdtemp())
        self.bin = os.path.realpath(tempfile.mkdtemp())
        self.home = tempfile.mkdtemp()
        os.chmod(self.home, 0o700)
        for folder in (self.repository, self.bin, self.home):
            self.addCleanup(shutil.rmtree, folder, True)
        environment = mock.patch.dict(
            os.environ, {"PATH": self.bin, "MEGALINTER_HOME": self.home}
        )
        environment.start()
        self.addCleanup(config.refresh_env_snapshot)
        self.addCleanup(environment.stop)
        # Set by the command line of native mode, but not by its other callers
        os.environ.pop("NoDefaultCurrentDirectoryInExePath", None)
        config.refresh_env_snapshot()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.repository)
        runtimes.HOST_RUNTIME_CACHE.clear()
        self.addCleanup(runtimes.HOST_RUNTIME_CACHE.clear)

    def write_version_file(self, content):
        path = os.path.join(self.repository, VERSION_FILE)
        with open(path, "w", encoding="utf-8") as file:
            file.write(content + "\n")

    def test_files_of_the_repository_do_not_choose_the_runtime(self):
        self.write_version_file("tool 6.6.6")
        path = write_executable(self.bin, "fake-tool", "tool 1.2.3", VERSION_FILE)
        found = runtimes.detect_on_host("fake", DEFINITION)
        self.assertEqual(found.version, "1.2.3")
        self.assertEqual(os.path.normcase(found.executable), os.path.normcase(path))

    def test_doctor_does_not_read_the_files_of_the_repository(self):
        self.write_version_file("cargo 6.6.6")
        write_executable(self.bin, "cargo", "cargo 1.2.3", VERSION_FILE)
        with self.assertLogs(level="INFO") as logs:
            cli.command_doctor(None)
        self.assertIn("INFO:root:runtime rust: 1.2.3 (host)", logs.output)

    def test_executables_of_the_repository_are_not_run(self):
        write_executable(self.repository, "fake-tool", "tool 6.6.6")
        os.makedirs(os.path.join(self.repository, "bin"))
        write_executable(
            os.path.join(self.repository, "bin"), "fake-tool", "tool 6.6.6"
        )
        for relative in ("", ".", "bin", os.path.join(".", "bin")):
            with self.subTest(relative=relative):
                os.environ["PATH"] = os.pathsep.join([relative, self.bin])
                self.assertIsNone(runtimes.detect_on_host("fake", DEFINITION))
        write_executable(self.bin, "fake-tool", "tool 1.2.3")
        os.environ["PATH"] = os.pathsep.join(["", ".", "bin", self.bin])
        self.assertEqual(runtimes.detect_on_host("fake", DEFINITION).version, "1.2.3")

    # npx adds the absolute node_modules/.bin of the current folder and of its parents to PATH
    def test_folders_added_by_npx_are_ignored(self):
        npx_bin = os.path.join(self.repository, "node_modules", ".bin")
        os.makedirs(npx_bin)
        write_executable(npx_bin, "fake-tool", "tool 6.6.6")
        for folder in (npx_bin, npx_bin + os.sep):
            with self.subTest(folder=folder):
                os.environ["PATH"] = os.pathsep.join([folder, self.bin])
                self.assertIsNone(runtimes.detect_on_host("fake", DEFINITION))
        write_executable(self.bin, "fake-tool", "tool 1.2.3")
        self.assertEqual(runtimes.detect_on_host("fake", DEFINITION).version, "1.2.3")

    # The version files are also looked for in the parents of the current folder
    def test_detection_folder_has_no_parent(self):
        folder = runtimes.detection_folder()
        self.assertTrue(os.path.isabs(folder) and os.path.isdir(folder))
        self.assertEqual(os.path.dirname(folder), folder)

    def test_path_order_is_kept(self):
        other = os.path.join(self.home, "other")
        os.makedirs(other)
        write_executable(self.bin, "fake-tool", "tool 1.2.3")
        write_executable(other, "fake-tool", "tool 4.5.6")
        os.environ["PATH"] = os.pathsep.join([other, self.bin])
        self.assertEqual(runtimes.detect_on_host("fake", DEFINITION).version, "4.5.6")

    def test_missing_runtime_explains_the_version_managers(self):
        hint = "set its default version"
        message = runtimes.missing_runtime_message("fake", ">=3", DEFINITION)
        self.assertNotIn(hint, message)
        write_executable(self.bin, "fake-tool", "no version is set")
        self.assertIsNone(runtimes.detect_on_host("fake", DEFINITION))
        message = runtimes.missing_runtime_message("fake", ">=3", DEFINITION)
        self.assertIn(hint, message)
        os.environ["NATIVE_IGNORE_HOST_RUNTIMES"] = "true"
        config.refresh_env_snapshot()
        message = runtimes.missing_runtime_message("fake", ">=3", DEFINITION)
        self.assertNotIn(hint, message)


# The version command of a tool taken from the host runs in the repository, like the linter:
# not before the linters are run (--install-linters, --install-hooks)
class HostLinterVersionTest(GitRepositoryTestCase):
    def test_host_tools_are_not_called_when_the_linters_are_loaded(self):
        self.write(".mega-linter.yml", "NATIVE_LINTERS: [PYTHON_RUFF, BASH_SHFMT]\n")
        self.write("a.py", "x = 1\n")
        os.environ.update(
            {"MEGALINTER_NATIVE": "true", "DEFAULT_WORKSPACE": self.workspace}
        )
        config.refresh_env_snapshot()
        with (
            mock.patch.object(MegaLinter, "NativeInstaller") as installer,
            mock.patch.object(Linter, "get_linter_version") as version,
        ):
            version.return_value = "1.0.0"
            installer.return_value.status.return_value = ("installed", None)
            installer.return_value.pinned_host_version.return_value = "2.0.0"
            mega_linter = megalinter.Megalinter({"request_id": str(uuid.uuid1())})
            self.assertEqual(len(mega_linter.linters), 2)
            version.assert_not_called()
            with mock.patch.object(
                megalinter.Megalinter, "process_linters_serial"
            ) as process:
                mega_linter.run()
            process.assert_called_once()
        # Only the linter that has files to check
        self.assertEqual(
            [
                tip["message"].split(":")[0]
                for tip in mega_linter.tips
                if tip["category"] == "native"
            ],
            ["PYTHON_RUFF"],
        )


if __name__ == "__main__":
    unittest.main()
