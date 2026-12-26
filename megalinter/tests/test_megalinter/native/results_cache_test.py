import json
import os
import time
import unittest
from unittest import mock

from megalinter import config
from megalinter.native.results_cache import ResultsCache, is_results_cache_enabled
from megalinter.tests.test_megalinter.native.native_home import NativeHomeTestCase


class FakeToolchain:
    install_dir = "/home/user/.megalinter/linters/PYTHON_FAKE/abc"


class FakeLinter:
    def __init__(self, request_id, workspace, files, results_cache=None):
        self.request_id = request_id
        self.name = "PYTHON_FAKE"
        self.descriptor_id = "PYTHON"
        self.workspace = workspace
        self.files = files
        self.native_toolchain = FakeToolchain()
        self.native_results_cache = (
            {
                "config_files": ["setup.cfg"],
                "config_path_properties": ["extends", "extend", "fake", "ignore-from"],
                "failed_files_in_output": True,
            }
            if results_cache is None
            else results_cache
        )
        self.cli_lint_mode = "list_of_files"
        self.output_sarif = False
        self.cli_sarif_args = []
        self.sarif_output_file = None
        self.apply_fixes = False
        self.cli_executable = ["fake"]
        self.cli_lint_extra_args = ["--check"]
        self.cli_lint_user_args = []
        self.cli_config_extra_args = []
        self.cli_lint_extra_args_after = []
        self.cli_lint_mode_file_extra_args_after = []
        self.cli_lint_mode_list_of_files_extra_args_after = []
        self.cli_command_remove_args = []
        self.config_file = None
        self.ignore_file = None
        self.linter_version = "1.0.0"

    def get_linter_version(self):
        return self.linter_version


class ResultsCacheTest(NativeHomeTestCase):
    request_id = "test-native-results-cache"

    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.workspace, "src"))
        self.files = ["a.py", "src/b.py", "src/c.py"]
        for file in self.files:
            self.write(file, f"# {file}\n")

    def write(self, file, content):
        with open(os.path.join(self.workspace, file), "w", encoding="utf-8") as f:
            f.write(content)

    def linter(self, **kwargs):
        return FakeLinter(self.request_id, self.workspace, list(self.files), **kwargs)

    # Simulates a successful run of the linter on the files it selects
    def run_success(self, linter):
        cache = ResultsCache(linter)
        files_to_lint = cache.select_files_to_lint(linter.files)
        cache.record_success(files_to_lint)
        cache.save()
        return files_to_lint

    def files_to_lint(self, linter):
        return ResultsCache(linter).select_files_to_lint(linter.files)

    def test_unchanged_files_are_not_linted_again(self):
        self.assertEqual(self.run_success(self.linter()), self.files)
        self.assertEqual(self.files_to_lint(self.linter()), [])

    def test_modified_file_is_linted_again(self):
        self.run_success(self.linter())
        self.write("src/b.py", "x = 1  # longer content\n")
        self.assertEqual(self.files_to_lint(self.linter()), ["src/b.py"])

    def test_same_content_with_new_modification_time_is_unchanged(self):
        self.run_success(self.linter())
        path = os.path.join(self.workspace, "a.py")
        later = time.time() + 100
        os.utime(path, (later, later))
        self.assertEqual(self.files_to_lint(self.linter()), [])

    def test_same_size_and_new_content_is_linted_again(self):
        self.run_success(self.linter())
        self.write("a.py", "# A.PY\n")
        self.assertEqual(self.files_to_lint(self.linter()), ["a.py"])

    def test_recent_modification_is_checked_by_content(self):
        # Coarse file system timestamps: same size and same modification time
        path = os.path.join(self.workspace, "a.py")
        self.run_success(self.linter())
        stat = os.stat(path)
        self.write("a.py", "# A.PY\n")
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        self.assertEqual(self.files_to_lint(self.linter()), ["a.py"])

    def test_old_files_are_trusted_by_size_and_modification_time(self):
        path = os.path.join(self.workspace, "a.py")
        past = time.time() - 3600
        os.utime(path, (past, past))
        self.run_success(self.linter())
        cache = ResultsCache(self.linter())
        self.assertEqual(cache.entries["a.py"][1], os.stat(path).st_mtime_ns)

    def test_linter_version_invalidates(self):
        self.run_success(self.linter())
        linter = self.linter()
        linter.linter_version = "2.0.0"
        self.assertEqual(self.files_to_lint(linter), self.files)

    def test_arguments_invalidate(self):
        self.run_success(self.linter())
        linter = self.linter()
        linter.cli_lint_user_args = ["--strict"]
        self.assertEqual(self.files_to_lint(linter), self.files)

    def test_linter_variables_invalidate(self):
        self.run_success(self.linter())
        config.set(self.request_id, "PYTHON_FAKE_FILTER_REGEX_EXCLUDE", "x")
        self.assertEqual(self.files_to_lint(self.linter()), self.files)

    def test_other_linters_variables_do_not_invalidate(self):
        self.run_success(self.linter())
        config.set(self.request_id, "MARKDOWN_MARKDOWNLINT_ARGUMENTS", "--fix")
        self.assertEqual(self.files_to_lint(self.linter()), [])

    def test_config_file_content_invalidates(self):
        self.write("config.toml", "a = 1\n")
        linter = self.linter()
        linter.config_file = "config.toml"
        self.run_success(linter)
        self.write("config.toml", "a = 2\n")
        linter = self.linter()
        linter.config_file = "config.toml"
        self.assertEqual(self.files_to_lint(linter), self.files)

    def test_discovered_config_file_in_parent_folder_invalidates(self):
        self.run_success(self.linter())
        self.write("src/setup.cfg", "[flake8]\n")
        self.assertEqual(self.files_to_lint(self.linter()), self.files)

    # A stricter rule in the extended file can find a problem in an unchanged file
    def test_extended_config_file_invalidates(self):
        os.makedirs(os.path.join(self.workspace, "rules"), exist_ok=True)
        for name, content in {
            "YAML": "extends: rules/base.yml\n",
            "YAML with a comment": "# rules\nextends: ./rules/base.yml  # shared\n",
            "YAML list": "extends:\n  - default\n  - rules/base.yml\nrules: {}\n",
            "JSON": '{"default": true, "extends": "./rules/base.yml"}',
            "JSON list": '{"extends": [\n  "default",\n  "rules/base.yml"\n]}',
            "TOML": '[tool.fake]\nextend = "rules/base.yml"\n',
            "JavaScript": 'const base = require("./rules/base");\n',
            "JavaScript module": 'import base from "./rules/base.js";\n',
        }.items():
            with self.subTest(name):
                self.write("setup.cfg", content)
                extended = "rules/base.js" if "Java" in name else "rules/base.yml"
                self.write(extended, "a: 1\n")
                self.run_success(self.linter())
                self.assertEqual([], self.files_to_lint(self.linter()))
                self.write(extended, "a: 2\n")
                self.assertEqual(self.files, self.files_to_lint(self.linter()))

    def test_extended_config_file_forms_invalidate(self):
        os.makedirs(os.path.join(self.workspace, "my rules"), exist_ok=True)
        yaml_file = "my rules/base.yml"
        for name, content, extended in [
            ("YAML path with a space", f"extends: {yaml_file}  # shared\n", yaml_file),
            ("YAML value on the next line", f"extends:\n  {yaml_file}\n", yaml_file),
            ("YAML list", f"extends:\n\n  # shared\n  - {yaml_file}\n", yaml_file),
            ("JSON next line", f'{{"extends":\n  "./{yaml_file}"}}', yaml_file),
            ("Byte order mark", chr(0xFEFF) + f"extends: {yaml_file}\n", yaml_file),
            ("Path only", f'"./{yaml_file}"\n', yaml_file),
            ("Linter property", f'{{"fake": "./{yaml_file}"}}', yaml_file),
            ("Nested", f'{{"fake": {{"extends": ["./{yaml_file}"]}}}}', yaml_file),
            ("Nested YAML", f"fake:\n  extends:\n    - {yaml_file}\n", yaml_file),
            ("Hyphens", "ignore-from: [.other-ignored, other]\n", ".other-ignored"),
            ("Resolved", 'require.resolve("./my rules/a.js");\n', "my rules/a.js"),
            ("Folder", 'require("./my rules");\n', "my rules/index.js"),
            ("No extension", '{"extends": "./my rules/base"}', "my rules/base.json"),
            ("Current folder", 'import base from ".";\n', "index.js"),
        ]:
            with self.subTest(name):
                self.write("setup.cfg", content)
                self.write(extended, "a: 1\n")
                self.run_success(self.linter())
                self.assertEqual([], self.files_to_lint(self.linter()))
                self.write(extended, "a: 2\n")
                self.assertEqual(self.files, self.files_to_lint(self.linter()))

    def test_extended_config_file_in_the_home_folder_invalidates(self):
        self.write("setup.cfg", '{"extends": "~/base.json"}')
        self.write("base.json", "{}")
        home = {"HOME": self.workspace, "USERPROFILE": self.workspace}
        with mock.patch.dict(os.environ, home):
            self.run_success(self.linter())
            self.assertEqual([], self.files_to_lint(self.linter()))
            self.write("base.json", '{"a": 1}')
            self.assertEqual(self.files, self.files_to_lint(self.linter()))

    # Node.js resolves the imports from the real folder of a linked configuration file
    def test_import_of_a_linked_config_file_invalidates(self):
        self.write("setup.cfg", 'require("./base");\n')
        os.makedirs(os.path.join(self.workspace, "shared"), exist_ok=True)
        self.write("shared/base.js", "a\n")
        config_file = os.path.join(self.workspace, "setup.cfg")
        real_file = os.path.join(self.workspace, "shared", "setup.cfg")
        realpath = os.path.realpath
        with mock.patch(
            "megalinter.native.results_cache.os.path.realpath",
            side_effect=lambda path: (
                real_file if path == config_file else realpath(path)
            ),
        ):
            self.run_success(self.linter())
            self.assertEqual([], self.files_to_lint(self.linter()))
            self.write("shared/base.js", "b\n")
            self.assertEqual(self.files, self.files_to_lint(self.linter()))

    def test_unreadable_extended_config_file_does_not_stop_the_run(self):
        self.write("setup.cfg", "extends: base.yml\n")
        self.write("base.yml", "a: 1\n")
        open_file = open

        def deny_base(path, *args, **kwargs):
            if str(path).endswith("base.yml"):
                raise PermissionError(13, "Permission denied", path)
            return open_file(path, *args, **kwargs)

        with mock.patch("builtins.open", side_effect=deny_base):
            self.assertEqual(self.files, self.files_to_lint(self.linter()))

    def test_extended_config_files_are_followed(self):
        self.write("config.yml", "extends: base.yml\n")
        self.write("base.yml", "extends: [common.yml, config.yml, missing.yml]\n")
        self.write("common.yml", "a: 1\n")
        linter = self.linter()
        linter.config_file = "config.yml"
        self.run_success(linter)
        self.assertEqual([], self.files_to_lint(linter))
        self.write("common.yml", "a: 2\n")
        self.assertEqual(self.files, self.files_to_lint(linter))

    # package.json names sources: their changes are not changes of the configuration
    def test_other_paths_in_a_config_file_do_not_invalidate(self):
        self.write("setup.cfg", '{"main": "src/index.js", "files": ["src/index.js"]}')
        self.write("src/index.js", "a\n")
        self.run_success(self.linter())
        self.write("src/index.js", "b\n")
        self.assertEqual([], self.files_to_lint(self.linter()))

    # Only the properties the descriptor declares are paths of other files
    def test_undeclared_property_does_not_invalidate(self):
        self.write("setup.cfg", "other: base.yml\nextends-from: base.yml\n")
        self.write("base.yml", "a: 1\n")
        self.run_success(self.linter())
        self.write("base.yml", "a: 2\n")
        self.assertEqual([], self.files_to_lint(self.linter()))

    def test_extended_config_file_created_later_invalidates(self):
        self.write("setup.cfg", "extends: later.yml\n")
        self.run_success(self.linter())
        self.assertEqual([], self.files_to_lint(self.linter()))
        self.write("later.yml", "a: 1\n")
        self.assertEqual(self.files, self.files_to_lint(self.linter()))

    # A slow regular expression would take minutes on these contents
    def test_big_config_files_are_read_quickly(self):
        cache = ResultsCache(self.linter())
        path = os.path.join(self.workspace, "big.cfg")
        for name, content in {
            "brackets": "extends: [\n" * 50_000,
            "empty values": "extends:\n" * 50_000,
            "list": "extends:\n" + "- extends:\n" * 50_000,
            "import": "from" + " " * 500_000,
            "path": "./" + " " * 500_000 + "\nx",
            "value": "extends: a" + " " * 500_000 + "b",
            "null characters": "extends: \0" * 50_000,
            "long line": '"extends": "a", ' * 30_000,
        }.items():
            with self.subTest(name):
                self.write("big.cfg", content)
                start = time.monotonic()
                self.assertEqual([], cache.extended_paths(path))
                self.assertLess(time.monotonic() - start, 20)

    def test_files_modified_during_the_run_are_not_recorded(self):
        linter = self.linter()
        cache = ResultsCache(linter)
        files_to_lint = cache.select_files_to_lint(linter.files)
        self.write("a.py", "fixed = True  # by a formatter\n")
        cache.record_success(files_to_lint)
        cache.save()
        self.assertEqual(self.files_to_lint(self.linter()), ["a.py"])

    def test_files_absent_from_output_of_a_failed_run_are_recorded(self):
        linter = self.linter()
        cache = ResultsCache(linter)
        files_to_lint = cache.select_files_to_lint(linter.files)
        cache.record_files_absent_from_output(
            files_to_lint, "src/b.py:1:1: E999 problem\n"
        )
        cache.save()
        self.assertEqual(self.files_to_lint(self.linter()), ["src/b.py"])

    def test_absolute_paths_in_output_are_found(self):
        linter = self.linter()
        cache = ResultsCache(linter)
        files_to_lint = cache.select_files_to_lint(linter.files)
        output = f"would reformat {os.path.join(self.workspace, 'src', 'c.py')}\n"
        cache.record_files_absent_from_output(files_to_lint, output)
        cache.save()
        self.assertEqual(self.files_to_lint(self.linter()), ["src/c.py"])

    def test_successful_run_does_not_record_files_named_in_output(self):
        # yamllint exits 0 when it only finds warnings
        linter = self.linter()
        cache = ResultsCache(linter)
        files_to_lint = cache.select_files_to_lint(linter.files)
        cache.record_successful_run(
            files_to_lint, "src/b.py\n  1:1  warning  missing document start\n"
        )
        cache.save()
        self.assertEqual(self.files_to_lint(self.linter()), ["src/b.py"])

    def test_malformed_entries_are_ignored(self):
        cache = ResultsCache(self.linter())
        os.makedirs(os.path.dirname(cache.cache_file))
        with open(cache.cache_file, "w", encoding="utf-8") as file:
            json.dump(
                {
                    "key": cache.key,
                    "files": {"a.py": [12, 34], "src/b.py": "x", "src/c.py": None},
                },
                file,
            )
        self.assertEqual(self.files_to_lint(self.linter()), self.files)

    def test_config_file_above_the_workspace_invalidates(self):
        # MegaLinter run on a sub-folder of a repository holding the configuration
        sub_workspace = os.path.join(self.workspace, "packages", "app")
        os.makedirs(sub_workspace)
        with open(os.path.join(sub_workspace, "a.py"), "w", encoding="utf-8") as f:
            f.write("x = 1\n")

        def sub_linter():
            return FakeLinter(self.request_id, sub_workspace, ["a.py"])

        self.run_success(sub_linter())
        self.assertEqual(self.files_to_lint(sub_linter()), [])
        self.write("setup.cfg", "[flake8]\nmax-line-length = 120\n")
        self.assertEqual(self.files_to_lint(sub_linter()), ["a.py"])

    def test_output_naming_no_file_records_nothing(self):
        linter = self.linter()
        cache = ResultsCache(linter)
        files_to_lint = cache.select_files_to_lint(linter.files)
        cache.record_files_absent_from_output(files_to_lint, "Invalid configuration")
        cache.save()
        self.assertEqual(self.files_to_lint(self.linter()), self.files)

    def test_failed_run_records_nothing_without_failed_files_in_output(self):
        linter = self.linter(results_cache={})
        cache = ResultsCache(linter)
        files_to_lint = cache.select_files_to_lint(linter.files)
        cache.record_files_absent_from_output(files_to_lint, "src/b.py: problem")
        cache.save()
        self.assertEqual(self.files_to_lint(self.linter(results_cache={})), self.files)

    def sarif_linter(self, files_with_findings, cli_lint_mode="list_of_files"):
        linter = self.linter()
        linter.output_sarif = True
        linter.cli_sarif_args = ["--sarif"]
        linter.cli_lint_mode = cli_lint_mode
        linter.sarif_output_file = os.path.join(self.workspace, "out.sarif")
        results = [
            (
                {"ruleId": "R1", "message": {"text": "problem"}}
                if file is None
                else {
                    "ruleId": "R1",
                    "message": {"text": "problem"},
                    "locations": [
                        {"physicalLocation": {"artifactLocation": {"uri": file}}}
                    ],
                }
            )
            for file in files_with_findings
        ]
        with open(linter.sarif_output_file, "w", encoding="utf-8") as sarif_file:
            json.dump({"runs": [{"results": results}]}, sarif_file)
        return linter

    def test_sarif_and_text_runs_have_separate_caches(self):
        self.run_success(self.linter())
        self.assertEqual(self.files_to_lint(self.sarif_linter([])), self.files)

    def test_sarif_findings_name_the_files_of_a_failed_run(self):
        linter = self.sarif_linter(["src/b.py"])
        cache = ResultsCache(linter)
        files_to_lint = cache.select_files_to_lint(linter.files)
        cache.record_files_absent_from_output(files_to_lint, "")
        cache.save()
        self.assertEqual(self.files_to_lint(self.sarif_linter([])), ["src/b.py"])

    def test_sarif_findings_of_a_successful_run_are_not_recorded(self):
        linter = self.sarif_linter(["src\\c.py"])
        cache = ResultsCache(linter)
        files_to_lint = cache.select_files_to_lint(linter.files)
        cache.record_successful_run(files_to_lint, "")
        cache.save()
        self.assertEqual(self.files_to_lint(self.sarif_linter([])), ["src/c.py"])

    def test_sarif_finding_without_file_records_nothing(self):
        linter = self.sarif_linter([None])
        cache = ResultsCache(linter)
        files_to_lint = cache.select_files_to_lint(linter.files)
        cache.record_files_absent_from_output(files_to_lint, "")
        cache.save()
        self.assertEqual(self.files_to_lint(self.sarif_linter([])), self.files)

    def test_sarif_of_a_file_mode_run_with_findings_records_nothing(self):
        linter = self.sarif_linter(["a.py"], cli_lint_mode="file")
        cache = ResultsCache(linter)
        files_to_lint = cache.select_files_to_lint(linter.files)
        cache.record_successful_run(["src/b.py"], "")
        cache.save()
        self.assertEqual(files_to_lint, self.files)
        self.assertEqual(
            self.files_to_lint(self.sarif_linter([], cli_lint_mode="file")), self.files
        )

    def test_sarif_without_findings_records_the_files(self):
        linter = self.sarif_linter([])
        self.assertEqual(self.run_success(linter), self.files)
        self.assertEqual(self.files_to_lint(self.sarif_linter([])), [])

    def test_cache_is_stored_outside_the_workspace(self):
        cache = ResultsCache(self.linter())
        self.assertTrue(cache.cache_file.startswith(self.home))

    def test_activation(self):
        self.assertTrue(is_results_cache_enabled(self.linter()))
        self.assertTrue(is_results_cache_enabled(self.linter(results_cache={})))
        linter = self.linter()
        linter.native_results_cache = None
        self.assertFalse(is_results_cache_enabled(linter))
        linter = self.linter()
        linter.native_toolchain = None
        self.assertFalse(is_results_cache_enabled(linter), "Docker")
        linter = self.linter()
        linter.cli_lint_mode = "project"
        self.assertFalse(is_results_cache_enabled(linter))
        linter = self.linter()
        linter.output_sarif = True
        self.assertTrue(is_results_cache_enabled(linter), "SARIF output")
        config.set(self.request_id, "NATIVE_RESULTS_CACHE", "false")
        self.assertFalse(is_results_cache_enabled(self.linter()))
        config.set(self.request_id, "PYTHON_FAKE_NATIVE_RESULTS_CACHE", "true")
        self.assertTrue(is_results_cache_enabled(self.linter()))


if __name__ == "__main__":
    unittest.main()
