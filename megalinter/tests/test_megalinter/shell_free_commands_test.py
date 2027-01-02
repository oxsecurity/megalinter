#!/usr/bin/env python3
"""
Unit tests: the names of the files and folders of the analyzed repository reach the
linters as they are, and are never interpreted by a shell.
"""

import ast
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

from megalinter import config, utils, utilstest
from megalinter.linters.DotnetFormatLinter import split_options

EXCLUDED_DIRECTORY = "node_modules"
FOLDER_NAMES = [
    "plain",
    "a b",
    "it's",
    "$(echo x>marker)",
    "`echo x>marker`",
    "a;echo x>marker;",
    "a&echo x>marker&",
    "a&&echo marker",
    "-leading",
    "%USERNAME%",
    "a^b",
    "(group)",
]
if sys.platform == "win32":
    # Characters Windows refuses in a name
    FOLDER_NAMES = [name.replace(">", "+") for name in FOLDER_NAMES]
else:
    FOLDER_NAMES += ['a"b', "a|tee marker", "line\nbreak"]

PRINT_ARGUMENTS = "import json, sys; print(json.dumps(sys.argv[1:]))"
# Commands written by the user or by a plugin, and a constant command (raku)
SHELL_MODULES = {"RakuLinter.py", "plugin_factory.py", "pre_post_factory.py"}
MEGALINTER_EXEC = Path(__file__).resolve().parents[3] / "sh" / "megalinter_exec.sh"


class DotnetFormatCommandTest(unittest.TestCase):
    def setUp(self):
        self.request_id = str(uuid.uuid1())
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.workspace = os.path.realpath(temp_dir.name)
        config.set_config(self.request_id, {"default_workspace": self.workspace})
        self.addCleanup(config.delete, self.request_id)

    def build(self, descriptor_id="CSHARP", **variables):
        for key, value in variables.items():
            config.set_value(self.request_id, key, value)
        linter = utilstest.build_linter(
            self.request_id, self.workspace, descriptor_id, "dotnet-format"
        )
        linter.report_folder = self.workspace
        return linter

    def test_folder_names_are_passed_as_they_are(self):
        for name in FOLDER_NAMES:
            os.makedirs(os.path.join(self.workspace, name, EXCLUDED_DIRECTORY))
        linter = self.build()
        linter.cli_executable = [sys.executable, "-c", PRINT_ARGUMENTS]
        command = linter.build_lint_command()
        self.assertIsInstance(command, list)
        return_code, output = linter.execute_lint_command(list(command))
        self.assertEqual(return_code, 0, output)
        received = json.loads(output)
        self.assertEqual(received, command[3:])
        excluded = [
            received[index + 1]
            for index, argument in enumerate(received)
            if argument == "--exclude"
        ]
        for name in FOLDER_NAMES:
            self.assertIn(f"./{name}/{EXCLUDED_DIRECTORY}/", excluded)
        # Created by a name run as a command
        self.assertFalse(os.path.exists(os.path.join(self.workspace, "marker")))

    def test_included_files_are_a_pattern_read_by_the_tool(self):
        os.makedirs(os.path.join(self.workspace, "sub"))
        Path(self.workspace, "sub", "file.cs").touch()
        for descriptor_id, pattern in (("CSHARP", "**/*.cs"), ("VBDOTNET", "**/*.vb")):
            with self.subTest(descriptor=descriptor_id):
                command = self.build(descriptor_id).build_lint_command()
                self.assertEqual(command[:2], ["dotnet", "format"])
                self.assertEqual(
                    command[-3:], ["--include", pattern, "--verify-no-changes"]
                )

    def test_fix_mode_formats_the_files(self):
        linter = self.build()
        linter.apply_fixes = True
        command = linter.build_lint_command()
        self.assertNotIn("--verify-no-changes", command)
        self.assertEqual(command[-2:], ["--include", "**/*.cs"])

    def test_user_arguments(self):
        for arguments in (
            "'My App.sln' --severity warn",
            ["My App.sln", "--severity warn"],
            ["My App.sln", "--severity", "warn"],
            ["'My App.sln'", "--severity warn"],
            ["'My App.sln' --severity warn"],
        ):
            with self.subTest(arguments=arguments):
                linter = self.build(CSHARP_DOTNET_FORMAT_ARGUMENTS=arguments)
                self.assertEqual(
                    linter.build_lint_command()[2:5],
                    ["My App.sln", "--severity", "warn"],
                )

    def test_removed_user_arguments(self):
        linter = self.build(
            CSHARP_DOTNET_FORMAT_COMMAND_REMOVE_ARGUMENTS=["--include **/*.cs"]
        )
        self.assertNotIn("--include", linter.build_lint_command())

    def test_removed_option_keeps_the_same_option_of_the_user(self):
        linter = self.build(
            CSHARP_DOTNET_FORMAT_ARGUMENTS=["--include src/"],
            CSHARP_DOTNET_FORMAT_COMMAND_REMOVE_ARGUMENTS=["--include **/*.cs"],
        )
        command = linter.build_lint_command()
        self.assertEqual(command[:4], ["dotnet", "format", "--include", "src/"])
        self.assertEqual(command.count("--include"), 1)
        self.assertNotIn("**/*.cs", command)

    def test_split_options_keeps_the_other_arguments(self):
        arguments = ["a b/c.sln", "--property:Name=a b", "--no-restore", "-", "-- a"]
        self.assertEqual(split_options(arguments), arguments)
        self.assertEqual(
            split_options(['--exclude "a b/" c/']), ["--exclude", "a b/", "c/"]
        )
        self.assertEqual(
            split_options(["App.sln --no-restore", '--property:Name="a b"']),
            ["App.sln", "--no-restore", "--property:Name=a b"],
        )


class ShellUsageTest(unittest.TestCase):
    def test_no_other_module_runs_a_shell(self):
        package = Path(utils.__file__).resolve().parent
        found = set()
        for path in package.rglob("*.py"):
            if "tests" in path.relative_to(package).parts:
                continue
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Call) and (
                    any(keyword.arg == "shell" for keyword in node.keywords)
                    or ast.unparse(node.func) in ("os.system", "os.popen")
                ):
                    found.add(path.name)
        self.assertEqual(found, SHELL_MODULES)


@unittest.skipUnless(
    sys.platform != "win32" and MEGALINTER_EXEC.is_file() and shutil.which("bash"),
    "Script of the Docker images",
)
class MegalinterExecTest(unittest.TestCase):
    def test_paths_are_quoted_in_the_command(self):
        with tempfile.TemporaryDirectory() as folder:
            # Replaces the bash called by the script: shows the command it receives
            for name, content in (
                ("bash", '#!/bin/sh\nprintf "%s" "$3"\n'),
                ("git", "#!/bin/sh\n"),
            ):
                path = os.path.join(folder, name)
                with open(path, "w", encoding="utf-8") as file:
                    file.write(content)
                os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
            marker = os.path.join(folder, "marker")
            paths = [f"/a b/it's;$(touch {marker})", "/out `id`.sarif", "/log & x.txt"]
            bash = shutil.which("bash")
            result = subprocess.run(
                [bash, str(MEGALINTER_EXEC)]
                + ["--input", paths[0], "--output", paths[1]]
                + ["--capture-std", paths[2]],
                env={**os.environ, "PATH": folder + os.pathsep + os.environ["PATH"]},
                capture_output=True,
                encoding="utf-8",
                check=True,
            )
            scan_command = result.stdout.splitlines()[-1].split("; set +a; ", 1)[1]
            # Each path is a single word for the bash that runs the command
            replaced = scan_command.replace("&> ", "")
            show = subprocess.run(
                [bash, "-c", "printf '%s\\n' " + replaced],
                capture_output=True,
                encoding="utf-8",
                check=True,
            )
            words = show.stdout.splitlines()
            self.assertEqual(words[0], f"DEFAULT_WORKSPACE={paths[0]}")
            self.assertEqual(words[-3:], ["--output", *paths[1:]])
            self.assertFalse(os.path.exists(marker))


if __name__ == "__main__":
    unittest.main()
