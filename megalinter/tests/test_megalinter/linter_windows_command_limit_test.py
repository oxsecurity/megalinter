#!/usr/bin/env python3
import json
import locale
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from megalinter import linter_processes
from megalinter.Linter import Linter
from megalinter.native import long_command


def build_linter(files):
    linter = Linter.__new__(Linter)
    linter.name = "MARKDOWN_MARKDOWNLINT"
    linter.linter_name = "markdownlint"
    linter.cli_lint_mode = "list_of_files"
    linter.files = files
    linter.native_toolchain = None
    linter.cli_arguments_file_prefix = None
    linter.tips = []
    linter.disable_errors = True
    linter.disable_errors_if_less_than = 5
    return linter


def many_files(count):
    return [f"docs/some/long/folder/name/file-number-{i}.md" for i in range(count)]


def write_file(path, content):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as file:
        file.write(content)


NPM_LAUNCHER = b'#!/bin/sh\nif [ -x "$basedir/node" ]; then\n  exec "$basedir/node" "x.js" "$@"\nfi\n'


class LongCommandRouteTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.folder = self.temp_dir.name

    def python_tool(self, name, entry_point=True):
        venv = os.path.join(self.folder, "venv")
        write_file(os.path.join(venv, "pyvenv.cfg"), b"home = x\n")
        executable = os.path.join(venv, "Scripts", f"{name}.exe")
        write_file(executable, b"MZ")
        if entry_point:
            write_file(
                os.path.join(
                    venv, "Lib", "site-packages", "tool.dist-info", "entry_points.txt"
                ),
                f"[console_scripts]\n{name} = tool:main\n".encode(),
            )
        return executable

    def test_short_commands_are_direct(self):
        for executable in ("tool.cmd", "tool.exe"):
            self.assertEqual(
                long_command.find_route([executable, *many_files(2)]),
                long_command.ROUTE_DIRECT,
            )

    def test_executable_below_the_process_limit_is_direct(self):
        self.assertEqual(
            long_command.find_route(["tool.exe", *many_files(500)]),
            long_command.ROUTE_DIRECT,
        )

    def test_node_launcher_has_no_limit(self):
        executable = os.path.join(self.folder, "tool.cmd")
        write_file(os.path.join(self.folder, "tool"), NPM_LAUNCHER)
        self.assertEqual(
            long_command.find_route([executable, *many_files(5000)]),
            long_command.ROUTE_NODE,
        )

    def test_python_console_script_has_no_limit(self):
        executable = self.python_tool("black")
        self.assertEqual(
            long_command.find_route([executable, *many_files(5000)]),
            long_command.ROUTE_PYTHON,
        )

    def test_native_binary_in_a_venv_is_too_long(self):
        executable = self.python_tool("native-tool", entry_point=False)
        self.assertEqual(
            long_command.find_route([executable, *many_files(5000)]),
            long_command.ROUTE_TOO_LONG,
        )

    def test_tool_reads_its_arguments_in_a_response_file(self):
        executable = os.path.join(self.folder, "venv", "Scripts", "tool.EXE")
        files = [*many_files(2000), "caf\u00e9/a b.py"]
        command = [executable, "check", "--config", "C:\\cfg\\tool.toml", *files]
        route = long_command.find_route(command, "@")
        self.assertEqual(route, long_command.ROUTE_RESPONSE_FILE)
        self.assertEqual(long_command.find_route(command), long_command.ROUTE_TOO_LONG)
        launch, env = long_command.build_launch(
            route, command, {"PATH": "x"}, self.folder, files, "@"
        )
        self.assertEqual(launch[0], executable)
        self.assertEqual(len(launch), 2)
        self.assertTrue(launch[1].startswith("@"))
        with open(launch[1][1:], encoding="utf-8") as file:
            self.assertEqual(file.read().splitlines(), command[1:])
        self.assertEqual(env, {"PATH": "x"})
        self.assertEqual(
            long_command.find_route([*command, "two\nlines"], "@"),
            long_command.ROUTE_TOO_LONG,
        )

    def test_other_script_uses_git_bash_up_to_the_process_limit(self):
        executable = os.path.join(self.folder, "tool.cmd")
        write_file(
            os.path.join(self.folder, "tool"), b'#!/bin/sh\nexec dart run x "$@"\n'
        )
        with patch.object(long_command, "find_git_bash", return_value="bash"):
            self.assertEqual(
                long_command.find_route([executable, *many_files(500)]),
                long_command.ROUTE_GIT_BASH,
            )
            self.assertEqual(
                long_command.find_route([executable, *many_files(2000)]),
                long_command.ROUTE_TOO_LONG,
            )
        with patch.object(long_command, "find_git_bash", return_value=None):
            self.assertEqual(
                long_command.find_route([executable, *many_files(500)]),
                long_command.ROUTE_TOO_LONG,
            )

    def test_unreadable_launcher_is_ignored(self):
        with patch("builtins.open", side_effect=PermissionError):
            self.assertEqual(long_command.read_posix_launcher("tool.cmd"), (None, None))

    def test_node_launch_keeps_existing_node_options(self):
        launch, env = long_command.build_launch(
            long_command.ROUTE_NODE,
            ["tool.cmd", "--fix", "a b.md"],
            {"NODE_OPTIONS": "--max-old-space-size=4096"},
            self.folder,
        )
        self.assertEqual(launch, ["tool.cmd"])
        self.assertTrue(env["NODE_OPTIONS"].startswith('--require "'))
        self.assertTrue(env["NODE_OPTIONS"].endswith("--max-old-space-size=4096"))
        self.assertEqual(env["MEGALINTER_NODE_OPTIONS"], "--max-old-space-size=4096")
        with open(
            env["MEGALINTER_ARGUMENTS_FILE"], encoding="utf-8", newline=""
        ) as file:
            self.assertEqual(file.read(), "--fix\0a b.md\0")

    def test_python_launch_reads_the_arguments_file(self):
        executable = self.python_tool("black")
        launch, _env = long_command.build_launch(
            long_command.ROUTE_PYTHON, [executable, "--check", "a.py"], {}, self.folder
        )
        self.assertEqual(os.path.basename(launch[0]), "python.exe")
        self.assertEqual(launch[1], "-c")
        self.assertEqual(launch[3:5], ["black", executable])
        with open(launch[5], encoding="utf-8", newline="") as file:
            self.assertEqual(file.read(), "--check\0a.py\0")

    def test_python_bootstrap_runs_the_entry_point(self):
        site_packages = os.path.join(self.folder, "site")
        write_file(
            os.path.join(site_packages, "demo_tool.py"),
            b"import sys\ndef main():\n    print(len(sys.argv) - 1, sys.argv[-1])\n",
        )
        write_file(
            os.path.join(site_packages, "demo_tool-1.0.dist-info", "METADATA"),
            b"Metadata-Version: 2.1\nName: demo-tool\nVersion: 1.0\n",
        )
        write_file(
            os.path.join(site_packages, "demo_tool-1.0.dist-info", "entry_points.txt"),
            b"[console_scripts]\ndemo-tool = demo_tool:main\n",
        )
        arguments_file = os.path.join(self.folder, "arguments")
        write_file(arguments_file, "a b.py\0é.py\0".encode())
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                long_command.PYTHON_BOOTSTRAP,
                "demo-tool",
                "demo-tool",
                arguments_file,
            ],
            env={**os.environ, "PYTHONPATH": site_packages, "PYTHONUTF8": "1"},
            capture_output=True,
            encoding="utf-8",
            check=True,
        )
        self.assertEqual(result.stdout.strip(), "2 é.py")

    def test_git_bash_launch_stops_when_the_file_can_not_be_read(self):
        executable = os.path.join(self.folder, "tool.cmd")
        write_file(os.path.join(self.folder, "tool"), b"#!/bin/sh\n")
        with patch.object(long_command, "find_git_bash", return_value="bash"):
            launch, env = long_command.build_launch(
                long_command.ROUTE_GIT_BASH, [executable, "a.md"], {}, self.folder
            )
        self.assertIn('< "$1" && exec "$2"', launch[2])
        self.assertEqual(env["MSYS_NO_PATHCONV"], "1")


class LongCommandRuntimeRouteTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.folder = self.temp_dir.name

    def shim(self, line):
        executable = os.path.join(self.folder, "tool.cmd")
        write_file(executable, b"@echo off\r\n")
        write_file(os.path.join(self.folder, "tool"), f"#!/bin/sh\n{line}\n".encode())
        return executable

    def test_routes_are_detected_from_the_launcher(self):
        for line, route in (
            ("exec php 'C:/x/phpcs.phar' \"$@\"", long_command.ROUTE_PHP),
            ("exec java -jar 'C:/x/tool.jar' \"$@\"", long_command.ROUTE_JAVA),
            (
                "exec 'C:/ruby/bin/bundle.bat' exec rubocop \"$@\"",
                long_command.ROUTE_RUBY,
            ),
        ):
            executable = self.shim(line)
            self.assertEqual(
                long_command.find_route([executable, *many_files(5000)]), route
            )

    def test_php_launch_prepends_a_file_reading_the_arguments(self):
        executable = self.shim("exec php 'C:/x/phpcs.phar' \"$@\"")
        launch, env = long_command.build_launch(
            long_command.ROUTE_PHP,
            [executable, "-q", "a.php"],
            {"PHP_INI_SCAN_DIR": "C:/ini"},
            self.folder,
            ["a.php"],
        )
        self.assertEqual(launch, [executable, "-q"])
        with open(
            env["MEGALINTER_ARGUMENTS_FILE"], encoding="utf-8", newline=""
        ) as file:
            self.assertEqual(file.read(), "a.php\0")
        self.assertEqual(env["PHP_INI_SCAN_DIR"], f"C:/ini;{self.folder}")
        self.assertEqual(env["MEGALINTER_PHP_INI_SCAN_DIR"], "C:/ini")
        with open(
            os.path.join(self.folder, "megalinter-arguments.ini"), encoding="utf-8"
        ) as file:
            self.assertIn("auto_prepend_file=", file.read())

    def test_ruby_launch_loads_a_file_reading_the_arguments(self):
        executable = self.shim("exec 'C:/r/bundle.bat' exec rubocop \"$@\"")
        launch, env = long_command.build_launch(
            long_command.ROUTE_RUBY,
            [executable, "a.rb"],
            {"RUBYOPT": "-W0"},
            self.folder,
        )
        self.assertEqual(launch[1:3], ["-rbundler/setup", "-e"])
        self.assertEqual(env["MEGALINTER_RUBY_TOOL"], "rubocop")
        self.assertEqual(env["RUBYOPT"], "-rmegalinter_arguments -W0")
        self.assertEqual(env["RUBYLIB"], self.folder)
        self.assertEqual(env["MEGALINTER_RUBYOPT"], "-W0")

    def test_java_launch_uses_an_argument_file(self):
        executable = self.shim("exec java -jar 'C:/x/tool.jar' \"$@\"")
        with patch.object(long_command.shutil, "which", return_value="C:/j/java.exe"):
            launch, _env = long_command.build_launch(
                long_command.ROUTE_JAVA,
                [executable, "-c", "C:\\cfg\\a b.xml", "a.java"],
                {"PATH": "x"},
                self.folder,
            )
        self.assertEqual(launch[0], "C:/j/java.exe")
        self.assertTrue(launch[1].startswith("@"))
        with open(launch[1][1:], encoding=locale.getencoding()) as file:
            self.assertEqual(
                file.read().splitlines(),
                [
                    '"-jar"',
                    '"C:/x/tool.jar"',
                    '"-c"',
                    '"C:\\\\cfg\\\\a b.xml"',
                    '"a.java"',
                ],
            )

    def test_java_executable_uses_an_argument_file(self):
        java = os.path.join(self.folder, "java.EXE")
        command = [java, "-jar", "tool.jar", *many_files(2000)]
        self.assertEqual(long_command.find_route(command), long_command.ROUTE_JAVA)
        launch, _env = long_command.build_launch(
            long_command.ROUTE_JAVA, command, {}, self.folder
        )
        self.assertEqual(launch[0], java)
        with open(launch[1][1:], encoding=locale.getencoding()) as file:
            self.assertEqual(file.read().splitlines()[:2], ['"-jar"', '"tool.jar"'])

    def test_java_path_the_system_can_not_encode_keeps_another_route(self):
        executable = self.shim("exec java -jar 'C:/x/tool.jar' \"$@\"")
        with patch.object(long_command.locale, "getencoding", return_value="ascii"):
            self.assertIsNone(
                long_command.find_runtime_route([executable, "caf\u00e9.java"])
            )


# Names and arguments that cmd.exe, which runs the .cmd launchers, would interpret
SCRIPT_ARGUMENTS = [
    "a&echo marker&b.js",
    "a|b",
    "a>marker",
    "a^b",
    "^docs/",
    "app/(group)/page.js",
    "%USERNAME%.js",
    "%PATH:~0,1%&echo marker",
    "100%",
    "a b&c.js",
    "x;y,z=1",
    "$(id)`id`",
    "-x&y.js",
    '{"key": "a b&c"}',
    "C:\\a b&c\\",
    "caf\u00e9&.js",
    "",
]


class WindowsScriptCommandTest(unittest.TestCase):
    def test_commands_without_special_character_are_unchanged(self):
        for command in (
            ["tool.cmd", "--fix", "a b.js", '{"key": "value"}'],
            ["tool.exe", "a&b.js", "%USERNAME%"],
        ):
            self.assertIs(long_command.build_windows_command(command), command)

    def test_special_characters_are_quoted(self):
        for argument, quoted in (
            ("a&b.js", '"a&b.js"'),
            ("%A%", '"%%cd:~,%A%%cd:~,%"'),
            ('a"b&c', '"a""b&c"'),
            ("C:\\a&b\\", '"C:\\a&b\\\\"'),
        ):
            self.assertEqual(
                long_command.build_windows_command(["C:\\R D\\tool.cmd", argument]),
                f'"C:\\R D\\tool.cmd" {quoted}',
            )

    def test_length_is_the_one_of_the_quoted_command(self):
        files = [f"a&{i}.js" for i in range(700)]
        command = ["tool.cmd", *files]
        self.assertLess(
            len(subprocess.list2cmdline(command)),
            long_command.WINDOWS_SCRIPT_COMMAND_LINE_MAX_CHARS,
        )
        self.assertNotEqual(
            long_command.find_route(command), long_command.ROUTE_DIRECT
        )

    def test_every_windows_launch_is_protected(self):
        linter = build_linter([])
        with patch.object(
            linter, "_run_lint_subprocess", return_value=(0, "")
        ) as run:
            linter.run_windows_lint_subprocess(["tool.cmd", "a&b.js"], {}, ".")
            self.assertEqual(run.call_args[0][0], '"tool.cmd" "a&b.js"')
            with (
                patch.object(
                    long_command, "find_route", return_value=long_command.ROUTE_PHP
                ),
                patch.object(
                    long_command,
                    "build_launch",
                    return_value=(["tool.cmd", "--config", "a&b"], {}),
                ),
            ):
                linter.run_windows_lint_subprocess(["tool.cmd", "a.php"], {}, ".")
            self.assertEqual(run.call_args[0][0], '"tool.cmd" "--config" "a&b"')

    @unittest.skipUnless(sys.platform == "win32", "cmd.exe")
    def test_a_script_receives_the_arguments_as_they_are(self):
        with tempfile.TemporaryDirectory() as folder:
            show = os.path.join(folder, "show.py")
            write_file(show, b"import json, sys; print(json.dumps(sys.argv[1:]))")
            # Folder of a user named R&D
            executable = os.path.join(folder, "R&D", "tool.cmd")
            write_file(
                executable,
                f'@echo off\r\n"{sys.executable}" "{show}" %*\r\n'.encode(),
            )
            linter = build_linter([])
            linter.timeout_seconds = None
            linter.is_formatter = False
            command = [executable, "--check", *SCRIPT_ARGUMENTS]
            return_code, output = linter.run_windows_lint_subprocess(
                command, {**os.environ}, folder
            )
            self.assertEqual(return_code, 0, output)
            self.assertEqual(json.loads(output), command[1:])
            self.assertFalse(os.path.exists(os.path.join(folder, "marker")))


class LinterWindowsCommandLimitTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)

    def linter(self, count):
        linter = build_linter(many_files(count))
        linter.request_id = "windows-limit-test"
        linter.report_folder = self.temp_dir.name
        linter.log_lines_pre = []
        linter.lint_command_log = []
        linter.sarif_output_file = None
        linter.output_sarif = False
        linter.output_incomplete = False
        linter.merged_sarif = None
        linter.files_number = count
        linter.status = "error"
        linter.cli_lint_errors_count = "regex_number"
        linter.cli_lint_errors_regex = r"Found (\d+) error"
        linter.build_lint_command = lambda _file=None: [
            "tool.exe",
            "--check",
            *linter.files,
        ]
        return linter

    # Runs process_linter with a fake tool, that receives the files of each command
    def process(self, linter, execute, platform="win32"):
        commands = []

        def execute_lint_command(command):
            commands.append(command)
            linter.lint_command_log.append("command")
            return execute(command[2:])

        with (
            patch("megalinter.Linter.sys.platform", platform),
            patch("megalinter.Linter.shutil.which", return_value="C:\\tool.exe"),
            patch.object(
                linter, "execute_lint_command", side_effect=execute_lint_command
            ),
        ):
            result = linter.process_linter()
        return result, commands

    def test_all_the_files_are_linted_with_several_commands(self):
        linter = self.linter(2000)
        all_files = list(linter.files)
        (return_code, output), commands = self.process(
            linter,
            lambda files: (
                1 if all_files[0] in files else 0,
                f"Found {len(files)} error",
            ),
        )
        self.assertGreater(len(commands), 1)
        for command in commands:
            self.assertLessEqual(
                len(subprocess.list2cmdline(["C:\\tool.exe", *command[1:]])),
                long_command.WINDOWS_COMMAND_LINE_MAX_CHARS,
            )
        self.assertEqual([f for c in commands for f in c[2:]], all_files)
        self.assertEqual(linter.files, all_files)
        self.assertEqual(return_code, 1)
        self.assertEqual(len(output.splitlines()), len(commands))
        self.assertEqual(linter.tips, [])
        self.assertIn(f"with {len(commands)} commands", linter.log_lines_pre[0])
        # The errors of the failed commands are added up, the warnings of all of them
        failed = linter.outputs_to_count(output, only_failed=True)
        self.assertEqual(failed, [f"Found {len(commands[0]) - 2} error"])
        self.assertEqual(
            sum(linter.get_total_number_errors(o) for o in linter.outputs_to_count("")),
            2000,
        )

    def test_the_sarif_of_each_command_is_gathered(self):
        linter = self.linter(2000)
        all_files = list(linter.files)
        linter.output_sarif = True
        linter.sarif_output_file = os.path.join(self.temp_dir.name, "tool.sarif")

        def execute(files):
            self.assertFalse(os.path.isfile(linter.sarif_output_file))
            results = [{"ruleId": "R1", "message": {"text": f}} for f in files]
            run = {"tool": {"driver": {"name": "tool"}}, "results": results}
            with open(linter.sarif_output_file, "w", encoding="utf-8") as file:
                json.dump({"runs": [run]}, file)
            linter.stdout_human = f"{len(files)} problems"
            return 1, "raw sarif"

        (_return_code, output), commands = self.process(linter, execute)
        with open(linter.sarif_output_file, encoding="utf-8") as file:
            runs = json.load(file)["runs"]
        self.assertEqual(len(runs), 1)
        self.assertEqual([r["message"]["text"] for r in runs[0]["results"]], all_files)
        self.assertEqual(len(linter.stdout_human.splitlines()), len(commands))
        self.assertEqual(linter.outputs_to_count(output), [output])

    def test_command_that_fits_is_unchanged(self):
        linter = self.linter(500)
        all_files = list(linter.files)
        result, commands = self.process(linter, lambda files: (0, "ok"))
        self.assertEqual(result, (0, "ok"))
        self.assertEqual(commands, [["tool.exe", "--check", *all_files]])
        self.assertEqual(linter.log_lines_pre, [])
        self.assertEqual(linter.outputs_to_count("ok"), ["ok"])

    def test_other_platforms_are_unchanged(self):
        linter = self.linter(2000)
        _result, commands = self.process(linter, lambda files: (0, ""), "linux")
        self.assertEqual(len(commands), 1)
        self.assertEqual(linter.tips, [])

    def test_command_that_ignores_the_files_fails_the_run(self):
        linter = self.linter(2000)
        all_files = list(linter.files)
        linter.build_lint_command = lambda _file=None: ["tool.exe", *all_files]
        (return_code, output), commands = self.process(linter, lambda files: (0, ""))
        self.assertEqual(commands, [])
        self.assertEqual(return_code, 1)
        self.assertIn("exceed the Windows command line limit", output)
        self.assertEqual(linter.files, all_files)
        self.assertEqual(linter.tips[0]["category"], "windows_command_line")
        self.assertFalse(linter.disable_errors)

    # The next commands would last as long as the one that was stopped
    def test_timeout_stops_the_next_commands(self):
        linter = self.linter(2000)

        def execute(_files):
            linter.output_incomplete = True
            return 124, "Timed out"

        (return_code, _output), commands = self.process(linter, execute)
        self.assertEqual(return_code, 124)
        self.assertEqual(len(commands), 1)
        self.assertTrue(linter.output_incomplete)
        self.assertEqual(linter.log_lines_pre, [])

    def test_interruption_between_two_commands_is_not_a_success(self):
        linter = self.linter(2000)
        self.addCleanup(linter_processes.INTERRUPTED.clear)

        def execute(_files):
            linter_processes.INTERRUPTED.set()
            return 0, "ok"

        (return_code, output), commands = self.process(linter, execute)
        self.assertEqual(len(commands), 1)
        self.assertEqual(return_code, 130)
        self.assertIn("interrupted", output)
        self.assertTrue(linter.output_incomplete)

    def test_the_most_severe_return_code_is_kept(self):
        linter = self.linter(2000)
        first_file = linter.files[0]
        (return_code, _output), _commands = self.process(
            linter, lambda files: (1 if first_file in files else 2, "")
        )
        self.assertEqual(return_code, 2)

    def test_the_raw_output_of_a_clean_command_is_not_added(self):
        linter = self.linter(2000)
        first_file = linter.files[0]

        def execute(files):
            linter.stdout_human = "a.md: error" if first_file in files else ""
            return 0, '{"runs": []}'

        self.process(linter, execute)
        self.assertEqual(linter.stdout_human, "a.md: error")

    # The tool starts, but not the program it wraps, which receives a longer command
    def test_wrapped_program_that_can_not_start_gets_shorter_commands(self):
        linter = self.linter(2000)
        all_files = list(linter.files)
        linted = []

        def execute(files):
            linter.windows_launch_failed = len(files) > 200
            if linter.windows_launch_failed:
                return 1, "ENAMETOOLONG"
            linted.extend(files)
            return 0, "ok"

        (return_code, output), _commands = self.process(linter, execute)
        self.assertEqual(return_code, 0)
        self.assertEqual(linted, all_files)
        self.assertNotIn("ENAMETOOLONG", output)
        self.assertEqual(len(linter.lint_command_log), len(output.splitlines()))
        self.assertFalse(linter.windows_launch_failed)

    def test_wrapped_program_that_never_starts_fails_the_run(self):
        linter = self.linter(2000)
        all_files = list(linter.files)

        def execute(_files):
            linter.windows_launch_failed = True
            return 1, "ENAMETOOLONG"

        (return_code, _output), _commands = self.process(linter, execute)
        self.assertEqual(return_code, 1)
        self.assertEqual(linter.files, all_files)
        self.assertFalse(linter.disable_errors)

    def run_long_command(self, return_code, output):
        linter = self.linter(2000)
        with (
            patch.object(
                long_command, "find_route", return_value=long_command.ROUTE_NODE
            ),
            patch.object(long_command, "build_launch", return_value=(["tool.cmd"], {})),
            patch.object(
                linter, "_run_lint_subprocess", return_value=(return_code, output)
            ),
        ):
            result = linter.run_windows_lint_subprocess(
                ["tool.cmd", *linter.files], {}, "workspace"
            )
        self.assertEqual(result, (return_code, output))
        return linter

    def test_wrapped_program_that_can_not_start_is_detected(self):
        for output in (
            "Error: spawnSync biome.exe ENAMETOOLONG",
            "CreateProcess error=206, The filename or extension is too long",
            "OSError: [WinError 206] Nom de fichier trop long",
            "bash: /c/tool: Argument list too long",
            "Unable to launch: proc_open(): CreateProcess failed: Nom trop long",
            "Errno::ENAMETOOLONG: File name too long",
            "The command line is too long.",
            "La ligne de commande est trop longue.",
        ):
            self.assertTrue(self.run_long_command(1, output).windows_launch_failed)

    def test_lint_errors_are_not_a_launch_failure(self):
        linter = self.run_long_command(1, "a.md:1 error MD025 Multiple headings")
        self.assertFalse(linter.windows_launch_failed)

    def test_direct_launch_failure_is_detected(self):
        linter = self.linter(2000)
        with (
            patch.object(
                long_command, "find_route", return_value=long_command.ROUTE_DIRECT
            ),
            patch.object(
                linter,
                "_run_lint_subprocess",
                return_value=(1, "FileNotFoundError: [WinError 206] too long"),
            ),
        ):
            linter.run_windows_lint_subprocess(
                ["tool.exe", *linter.files], {}, "workspace"
            )
        self.assertTrue(linter.windows_launch_failed)

    def test_short_command_is_never_a_launch_failure(self):
        linter = self.linter(2)
        with (
            patch.object(
                long_command, "find_route", return_value=long_command.ROUTE_DIRECT
            ),
            patch.object(
                linter,
                "_run_lint_subprocess",
                return_value=(1, "a.py:1 message quoting [WinError 206]"),
            ),
        ):
            linter.run_windows_lint_subprocess(
                ["tool.exe", *linter.files], {}, "workspace"
            )
        self.assertFalse(linter.windows_launch_failed)
