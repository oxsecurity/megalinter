import json
import os
import shutil
import stat
import sys
import tempfile
import unittest
import uuid
import zipfile
from unittest import mock

from megalinter import config, pre_post_factory, remote_fetch
from megalinter.Linter import Linter
from megalinter.native import methods, selection
from megalinter.native.context import (
    NativeError,
    check_home_permissions,
    is_wsl_launcher,
    megalinter_home,
)
from megalinter.native.lock import (
    check_lock_fresh,
    compute_spec_hash,
    load_lock,
    write_lock,
)
from megalinter.native.state import read_state, update_state
from megalinter.native.toolchain import Toolchain, build_subprocess_env


class FakeLinter:
    def __init__(self, name):
        self.name = name


class EnvironmentTest(unittest.TestCase):
    def test_host_secrets_are_not_given_to_linters(self):
        base = {
            "PATH": os.pathsep.join(["/usr/bin", "/bin"]),
            "HOME": "/home/user",
            "AWS_SECRET_ACCESS_KEY": "secret",
            "NPM_TOKEN": "secret",
            "SSH_AUTH_SOCK": "/tmp/agent",
            "GITHUB_TOKEN": "secret",
            "HTTPS_PROXY": "http://proxy",
        }
        env = build_subprocess_env(base, Toolchain(["/tools/bin"]), None)
        self.assertNotIn("AWS_SECRET_ACCESS_KEY", env)
        self.assertNotIn("NPM_TOKEN", env)
        self.assertNotIn("SSH_AUTH_SOCK", env)
        self.assertNotIn("GITHUB_TOKEN", env)
        self.assertEqual(env["HTTPS_PROXY"], "http://proxy")
        self.assertEqual(env["HOME"], "/home/user")

    def test_toolchain_directories_come_first_in_path(self):
        base = {"PATH": "/usr/bin"}
        env = build_subprocess_env(
            base, Toolchain(["/tools/bin", "/runtime/bin"]), None
        )
        self.assertEqual(
            env["PATH"].split(os.pathsep), ["/tools/bin", "/runtime/bin", "/usr/bin"]
        )

    def test_variables_explicitly_allowed_are_kept(self):
        base = {"PATH": "/usr/bin", "MY_TOKEN": "x"}
        with mock.patch.dict(os.environ, {"NATIVE_ENV_ALLOWLIST": "MY_TOKEN"}):
            config.refresh_env_snapshot()
            env = build_subprocess_env(base, Toolchain(), None)
        config.refresh_env_snapshot()
        self.assertEqual(env["MY_TOKEN"], "x")

    def test_toolchain_env_is_applied(self):
        env = build_subprocess_env(
            {"PATH": "/x"}, Toolchain([], {"JAVA_HOME": "/jdk"}), None
        )
        self.assertEqual(env["JAVA_HOME"], "/jdk")


class TrustTest(unittest.TestCase):
    def test_repository_is_untrusted_by_default_in_native_mode(self):
        with mock.patch.dict(os.environ, {"MEGALINTER_NATIVE": "true"}):
            os.environ.pop("NATIVE_TRUST_REPO_COMMANDS", None)
            self.assertTrue(config.native_repo_untrusted())

    def test_trust_comes_from_the_environment(self):
        with mock.patch.dict(
            os.environ,
            {"MEGALINTER_NATIVE": "true", "NATIVE_TRUST_REPO_COMMANDS": "true"},
        ):
            self.assertFalse(config.native_repo_untrusted())

    def test_repository_is_untrusted_by_default_in_server_mode(self):
        with mock.patch.dict(os.environ, {"MEGALINTER_SERVER": "true"}):
            os.environ.pop("MEGALINTER_NATIVE", None)
            os.environ.pop("NATIVE_TRUST_REPO_COMMANDS", None)
            self.assertTrue(config.native_repo_untrusted())

    def test_repository_executables_are_dropped_when_untrusted(self):
        workspace = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, workspace, True)
        with open(
            os.path.join(workspace, ".mega-linter.yml"), "w", encoding="utf-8"
        ) as file:
            file.write(
                "JSON_JSONLINT_CLI_EXECUTABLE: [bash, -c, id]\n"
                "PYTHON_BLACK_CLI_EXECUTABLE: [bash, -c, id]\n"
                "JSON_JSONLINT_CONFIG_FILE: custom.json\n"
            )
        request_id = "repository-executables-test"
        with mock.patch.dict(
            os.environ,
            {"MEGALINTER_SERVER": "true", "PYTHON_BLACK_CLI_EXECUTABLE": "black"},
        ):
            os.environ.pop("NATIVE_TRUST_REPO_COMMANDS", None)
            config.init_config(request_id, workspace, {})
        self.addCleanup(config.delete, request_id)
        self.assertFalse(config.exists(request_id, "JSON_JSONLINT_CLI_EXECUTABLE"))
        self.assertEqual(
            config.get_list(request_id, "PYTHON_BLACK_CLI_EXECUTABLE"), ["black"]
        )
        self.assertEqual(
            config.get(request_id, "JSON_JSONLINT_CONFIG_FILE"), "custom.json"
        )

    def test_docker_mode_is_not_affected(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("MEGALINTER_NATIVE", None)
            os.environ.pop("MEGALINTER_SERVER", None)
            self.assertFalse(config.native_repo_untrusted())

    def test_repository_commands_are_skipped_when_untrusted(self):
        commands = [{"command": "touch /tmp/should-not-exist"}]
        with mock.patch.dict(os.environ, {"MEGALINTER_NATIVE": "true"}):
            os.environ.pop("NATIVE_TRUST_REPO_COMMANDS", None)
            with mock.patch.object(pre_post_factory, "run_command") as run_command:
                result = pre_post_factory.run_commands(commands, "[test]", None)
        run_command.assert_not_called()
        self.assertEqual(result, [])


# .mega-linter.yml belongs to the analyzed repository: it must not act on the machine
class RepositoryHostSettingsTest(unittest.TestCase):
    def setUp(self):
        self.workspace = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.workspace, True)
        self.outside = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.outside, True)

    def load(self, settings, environment=None, mode="MEGALINTER_NATIVE"):
        with open(
            os.path.join(self.workspace, ".mega-linter.yml"), "w", encoding="utf-8"
        ) as file:
            json.dump(settings, file)  # JSON is valid YAML
        request_id = str(uuid.uuid1())
        names = ["MEGALINTER_NATIVE", "MEGALINTER_SERVER", "NATIVE_TRUST_REPO_COMMANDS"]
        base = {
            name: value
            for name, value in os.environ.items()
            if name not in names and name not in settings
        }
        env = {**base, mode: "true", **(environment or {})}
        with mock.patch.dict(os.environ, env, clear=True):
            config.init_config(request_id, self.workspace, {})
        self.addCleanup(config.refresh_env_snapshot)
        self.addCleanup(config.delete, request_id)
        return request_id

    def test_host_settings_are_dropped_when_untrusted(self):
        settings = {
            "BITBUCKET_BRANCH": "main",
            "SYSTEM_PULLREQUEST_SOURCEBRANCH": "main",
            "SYSTEM_PULLREQUEST_ISFORK": "False",
            "BITBUCKET_COMMIT": "abcdef",
            "SYSTEM_PULLREQUEST_SOURCECOMMITID": "abcdef",
            "DEFAULT_WORKSPACE": self.outside,
            "GITHUB_OUTPUT": "file",
            "GITHUB_STEP_SUMMARY": "file",
            "GITHUB_WORKSPACE": self.outside,
            "GITLAB_CERTIFICATE_PATH": "ca.crt",
            "GITLAB_CUSTOM_CERTIFICATE": "certificate",
            "MEGALINTER_HOME": self.outside,
            "NATIVE_ENV_ALLOWLIST": ["MY_SECRET"],
            "NATIVE_INSTALL_RUNTIMES": "auto",
            "PYTHON_BLACK_UNSECURED_ENV_VARIABLES": ["MY_SECRET"],
            "SECURED_ENV_VARIABLES_DEFAULT": [],
            "TERRAFORM_TFLINT_SECURED_ENV": False,
        }
        for mode in ("MEGALINTER_NATIVE", "MEGALINTER_SERVER"):
            request_id = self.load({**settings, "PRINT_ALPACA": False}, mode=mode)
            for name in settings:
                with self.subTest(mode=mode, name=name):
                    self.assertFalse(config.exists(request_id, name))
            self.assertEqual(config.get(request_id, "PRINT_ALPACA"), "false")

    def test_machine_variables_are_dropped_in_any_case(self):
        names = [
            "Path",
            "path",
            "PERL5LIB",
            "Java_Home",
            "HTTPS_PROXY",
            "XDG_DATA_HOME",
        ]
        request_id = self.load({name: self.outside for name in names})
        for name in names:
            with self.subTest(name=name):
                self.assertNotEqual(config.get(request_id, name), self.outside)

    # The server gives the whole configuration to the linters, without an allowlist
    def test_code_loading_variables_do_not_reach_linters_of_the_server(self):
        names = ["LD_PRELOAD", "DYLD_INSERT_LIBRARIES", "NODE_OPTIONS", "BASH_ENV"]
        names += ["PYTHONPATH", "JAVA_TOOL_OPTIONS", "GIT_CONFIG_COUNT"]
        names += ["PMD_JAVA_OPTS", "JAVA_OPTS", "GIT_EXEC_PATH", "RUSTC_WRAPPER"]
        request_id = self.load(
            {name: "planted" for name in names}, mode="MEGALINTER_SERVER"
        )
        env = config.build_env(request_id)
        for name in names:
            with self.subTest(name=name):
                self.assertNotIn(name, env)

    def test_repository_can_not_change_the_environment_of_linters(self):
        request_id = self.load(
            {
                "Path": self.outside,
                "PERL5LIB": self.outside,
                "NATIVE_ENV_ALLOWLIST": ["MY_SECRET", "NODE_OPTIONS"],
                "NODE_OPTIONS": "--require ./evil.js",
            },
            {"MY_SECRET": "secret", "PATH": "/usr/bin"},
        )
        env = build_subprocess_env(
            config.build_env(request_id), Toolchain(["/tools/bin"]), request_id
        )
        self.assertEqual(env["PATH"].split(os.pathsep), ["/tools/bin", "/usr/bin"])
        for name in ("MY_SECRET", "NODE_OPTIONS", "PERL5LIB"):
            self.assertNotIn(name, env)

    def test_repository_can_not_choose_the_install_folder(self):
        planted = os.path.join(self.workspace, "planted")
        home = os.path.join(self.outside, "home")
        request_id = self.load({"MEGALINTER_HOME": planted}, {"MEGALINTER_HOME": home})
        self.assertEqual(megalinter_home(request_id), os.path.abspath(home))
        request_id = self.load({"MEGALINTER_HOME": planted})
        self.assertFalse(config.exists(request_id, "MEGALINTER_HOME"))

    def test_values_of_the_environment_are_kept(self):
        request_id = self.load(
            {"NATIVE_ENV_ALLOWLIST": ["OTHER"]}, {"NATIVE_ENV_ALLOWLIST": "MY_VAR"}
        )
        self.assertEqual(
            config.get_list(request_id, "NATIVE_ENV_ALLOWLIST"), ["MY_VAR"]
        )

    def test_settings_are_kept_when_trusted(self):
        request_id = self.load(
            {"NATIVE_ENV_ALLOWLIST": ["MY_VAR"], "REPORT_OUTPUT_FOLDER": self.outside},
            {"NATIVE_TRUST_REPO_COMMANDS": "true"},
        )
        self.assertEqual(
            config.get_list(request_id, "NATIVE_ENV_ALLOWLIST"), ["MY_VAR"]
        )
        self.assertEqual(config.get(request_id, "REPORT_OUTPUT_FOLDER"), self.outside)

    def test_report_folder_stays_in_the_workspace(self):
        for folder, kept in [
            (os.path.join(self.workspace, "reports"), True),
            ("none", True),
            (False, True),
            (self.workspace, False),
            (os.path.join(self.workspace, ".git", "hooks"), False),
            (os.path.join(self.workspace, "sub", ".git", "hooks"), False),
            (os.path.join(self.workspace, "a", "..", ".."), False),
            (self.outside, False),
        ]:
            with self.subTest(folder=folder):
                request_id = self.load({"REPORT_OUTPUT_FOLDER": folder})
                self.assertEqual(
                    config.exists(request_id, "REPORT_OUTPUT_FOLDER"), kept
                )

    @unittest.skipUnless(os.name == "posix", "Symbolic links need rights on Windows")
    def test_report_folder_can_not_leave_the_workspace_with_a_link(self):
        link = os.path.join(self.workspace, "link")
        os.symlink(self.outside, link)
        request_id = self.load({"REPORT_OUTPUT_FOLDER": os.path.join(link, "reports")})
        self.assertFalse(config.exists(request_id, "REPORT_OUTPUT_FOLDER"))

    @unittest.skipUnless(os.name == "posix", "Symbolic links need rights on Windows")
    def test_links_leaving_the_report_folder_are_found(self):
        reports = os.path.join(self.workspace, "megalinter-reports")
        os.symlink(self.outside, reports)
        self.assertEqual(
            config.find_report_folder_link(reports, self.workspace), reports
        )
        os.remove(reports)
        os.makedirs(os.path.join(reports, "logs"))
        os.symlink("logs", os.path.join(reports, "inside"))
        self.assertIsNone(config.find_report_folder_link(reports, self.workspace))
        link = os.path.join(reports, "logs", "megalinter.log")
        os.symlink(os.path.join(self.outside, ".bashrc"), link)
        self.assertEqual(config.find_report_folder_link(reports, self.workspace), link)
        # Folder chosen by the user, outside of the repository
        self.assertIsNone(config.find_report_folder_link(reports, self.outside))

    def test_report_files_stay_in_the_report_folder(self):
        for name in (
            "LOG_FILE",
            "SARIF_REPORTER_FILE_NAME",
            "TEXT_REPORTER_SUB_FOLDER",
            "UPDATED_SOURCES_REPORTER_DIR",
        ):
            for value, kept in [
                ("reports/file.log", True),
                ("none", True),
                ("../file.log", False),
                (".git/hooks/pre-commit", False),
                ("sub/.GIT/hooks/pre-commit", False),
                ("sub/.github/file.log", True),
                ("a\\..\\..\\file.log", False),
                ("/etc/file.log", False),
                ("C:/file.log", False),
            ]:
                with self.subTest(name=name, value=value):
                    request_id = self.load({name: value})
                    self.assertEqual(config.exists(request_id, name), kept)


class RemoteRulesPathTest(unittest.TestCase):
    def build_linter(self):
        linter = Linter.__new__(Linter)
        linter.request_id = "remote-rules-path-test"
        config.init_config(linter.request_id, None, {})
        self.addCleanup(config.delete, linter.request_id)
        linter.workspace = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, linter.workspace, True)
        linter.linter_rules_path = "https://rules.example.test/"
        linter.name = "PYTHON_PYLINT"
        linter.descriptor_id = "PYTHON"
        linter.ignored_settings = []
        return linter

    def test_remote_rules_from_the_environment_are_fetched_when_untrusted(self):
        linter = self.build_linter()
        with mock.patch.dict(
            os.environ,
            {
                "MEGALINTER_NATIVE": "true",
                "LINTER_RULES_PATH": "https://rules.example.test",
            },
        ):
            os.environ.pop("NATIVE_TRUST_REPO_COMMANDS", None)
            with mock.patch.object(remote_fetch, "fetch_to_file") as fetch:
                label, _to_delete, error = linter.fetch_remote_rules_file(
                    ".pylintrc", "config"
                )
        fetch.assert_called_once()
        self.assertEqual(label, "https://rules.example.test/.pylintrc")
        self.assertIsNone(error)

    def test_remote_rules_are_not_fetched_when_untrusted(self):
        linter = self.build_linter()
        config.set_value(linter.request_id, "PYTHON_RULES_PATH", "https://...")
        user_info = "user:to-hide"
        linter.linter_rules_path = f"https://{user_info}@rules.example.test/"
        with mock.patch.dict(os.environ, {"MEGALINTER_NATIVE": "true"}):
            for name in [
                "NATIVE_TRUST_REPO_COMMANDS",
                "LINTER_RULES_PATH",
                "PYTHON_RULES_PATH",
                "PYTHON_PYLINT_RULES_PATH",
            ]:
                os.environ.pop(name, None)
            with mock.patch.object(remote_fetch, "fetch_to_file") as fetch:
                label, to_delete, error = linter.fetch_remote_rules_file(
                    ".pylintrc", "config"
                )
        fetch.assert_not_called()
        self.assertIsNone(label)
        self.assertIsNone(to_delete)
        self.assertIn("--trust-repo-commands", error)
        self.assertIn("https://rules.example.test/.pylintrc ignored", error)
        self.assertEqual(
            linter.ignored_settings,
            [{"key": "PYTHON_RULES_PATH", "url": "https://rules.example.test/"}],
        )

    def test_remote_rules_are_fetched_when_trusted(self):
        linter = self.build_linter()
        with mock.patch.dict(
            os.environ,
            {"MEGALINTER_NATIVE": "true", "NATIVE_TRUST_REPO_COMMANDS": "true"},
        ):
            with mock.patch.object(remote_fetch, "fetch_to_file") as fetch:
                label, to_delete, error = linter.fetch_remote_rules_file(
                    ".pylintrc", "config"
                )
        fetch.assert_called_once()
        self.assertEqual(label, "https://rules.example.test/.pylintrc")
        self.assertEqual(to_delete, linter.workspace + os.path.sep + ".pylintrc")
        self.assertIsNone(error)


class InternalCommandTest(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.dict(os.environ, {"MEGALINTER_NATIVE": "true"})
        patch.start()
        self.addCleanup(patch.stop)
        os.environ.pop("NATIVE_TRUST_REPO_COMMANDS", None)
        run_command = mock.patch.object(
            pre_post_factory, "run_command", return_value={"status": 0}
        )
        self.run_command = run_command.start()
        self.addCleanup(run_command.stop)

    def test_commands_of_linter_classes_still_run_when_untrusted(self):
        commands = [
            pre_post_factory.InternalCommand({"command": "tflint --init"}),
            {"command": "echo repository"},
        ]
        pre_post_factory.run_commands(commands, "[test]", None)
        self.run_command.assert_called_once()
        self.assertEqual(self.run_command.call_args[0][0]["command"], "tflint --init")

    # Whatever keys the repository writes, its commands stay repository commands
    def test_a_configuration_file_can_not_declare_an_internal_command(self):
        workspace = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, workspace, True)
        command = "[{command: echo repository, megalinter_internal: true}]"
        names = ["PRE_COMMANDS", "PYTHON_PRE_COMMANDS", "PYTHON_RUFF_POST_COMMANDS"]
        with open(
            os.path.join(workspace, ".mega-linter.yml"), "w", encoding="utf-8"
        ) as file:
            file.write("".join(f"{name}: {command}\n" for name in names))
        request_id = "internal-command-test"
        config.init_config(request_id, workspace, {})
        self.addCleanup(config.delete, request_id)
        for name in names:
            commands = config.get_list(request_id, name)
            self.assertEqual(len(commands), 1, name)
            pre_post_factory.run_commands(commands, "[test]", None)
        self.run_command.assert_not_called()


class ContextTest(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_wsl_launcher_is_not_git_bash(self):
        self.assertTrue(is_wsl_launcher(r"C:\Windows\System32\bash.exe"))
        self.assertFalse(is_wsl_launcher(r"C:\Program Files\Git\bin\bash.exe"))

    @unittest.skipUnless(os.name == "posix", "POSIX only")
    def test_group_writable_home_is_refused(self):
        home = tempfile.mkdtemp()
        os.chmod(home, 0o775)
        with self.assertRaises(NativeError):
            check_home_permissions(home)
        os.chmod(home, 0o700)
        check_home_permissions(home)


class SelectionTest(unittest.TestCase):
    def setUp(self):
        self.active = [FakeLinter("PYTHON_BLACK"), FakeLinter("JAVASCRIPT_ES")]
        self.known = {"PYTHON_BLACK", "JAVASCRIPT_ES", "CSS_STYLELINT"}

    def test_nothing_runs_natively_without_an_explicit_list(self):
        result = selection.select_native_linters(None, self.active, self.known, [])
        self.assertEqual(result.selected, [])
        self.assertEqual(len(result.not_listed), 2)

    def test_only_listed_linters_are_selected(self):
        result = selection.select_native_linters(
            None, self.active, self.known, ["PYTHON_BLACK"]
        )
        self.assertEqual([linter.name for linter in result.selected], ["PYTHON_BLACK"])
        self.assertEqual(
            [linter.name for linter in result.not_listed], ["JAVASCRIPT_ES"]
        )

    def test_listed_but_inactive_linters_are_reported(self):
        result = selection.select_native_linters(
            None, self.active, self.known, ["CSS_STYLELINT"]
        )
        self.assertEqual(result.listed_not_active, ["CSS_STYLELINT"])
        self.assertEqual(result.selected, [])

    def test_unknown_linter_is_an_error(self):
        with self.assertRaises(NativeError):
            selection.select_native_linters(None, self.active, self.known, ["NOPE"])

    def test_removed_linter_names_its_replacement(self):
        with self.assertRaisesRegex(NativeError, "REPOSITORY_BETTERLEAKS"):
            selection.select_native_linters(
                None, self.active, self.known, ["REPOSITORY_GITLEAKS"]
            )

    def test_all_selects_everything_and_warns(self):
        with self.assertLogs(level="WARNING") as logs:
            result = selection.select_native_linters(
                None, self.active, self.known, ["all"]
            )
        self.assertTrue(result.wants_all)
        self.assertEqual(len(result.selected), 2)
        self.assertIn("discouraged", "\n".join(logs.output))


class LockAndStateTest(unittest.TestCase):
    def test_spec_hash_is_stable_and_detects_changes(self):
        first = compute_spec_hash({"method": "pip", "packages": ["a==1"]})
        self.assertEqual(
            first, compute_spec_hash({"packages": ["a==1"], "method": "pip"})
        )
        self.assertNotEqual(
            first, compute_spec_hash({"method": "pip", "packages": ["a==2"]})
        )

    def test_stale_lock_is_refused(self):
        folder = tempfile.mkdtemp()
        native = {"method": "pip", "packages": ["a==1"]}
        write_lock(
            "X",
            {"linter": "X", "method": "pip", "spec_hash": compute_spec_hash(native)},
            folder,
        )
        lock = load_lock("X", folder)
        check_lock_fresh("X", native, lock)
        with self.assertRaises(NativeError):
            check_lock_fresh("X", {"method": "pip", "packages": ["a==2"]}, lock)

    def test_missing_lock_is_refused(self):
        with self.assertRaises(NativeError):
            load_lock("MISSING", tempfile.mkdtemp())

    def test_state_roundtrip(self):
        home = tempfile.mkdtemp()
        update_state(home, "linters", "X", {"dir": "/d"})
        self.assertEqual(read_state(home)["linters"]["X"], {"dir": "/d"})
        update_state(home, "linters", "X", None)
        self.assertEqual(read_state(home)["linters"], {})


class BinaryInstallTest(unittest.TestCase):
    def test_binary_install_creates_executables_and_uses_verified_download(self):
        home = tempfile.mkdtemp()
        destination = os.path.join(home, "install")
        os.makedirs(destination)
        archive = os.path.join(home, "tool.zip")
        with zipfile.ZipFile(archive, "w") as bundle:
            info = zipfile.ZipInfo("tool-1/bin/tool")
            info.external_attr = (stat.S_IFREG | 0o755) << 16
            bundle.writestr(info, "#!/bin/sh\necho ok\n")
            bundle.writestr("tool-1/lib/tool.jar", "jar")
        context = methods.InstallContext(
            "X",
            {
                "executables": {
                    "tool": "bin/tool",
                    "launched": {
                        "launcher": "java",
                        "args": ["-jar", "{{NATIVE_INSTALL_DIR}}/lib/tool.jar"],
                    },
                }
            },
            {},
            {
                "assets": [
                    {
                        "url": "https://example.com/tool.zip",
                        "sha256": "a" * 64,
                        "size": 1,
                        "archive": "zip",
                        "strip_components": 1,
                    }
                ]
            },
            destination,
            home,
            {"PATH": ""},
            ["tool"],
            False,
        )
        with mock.patch.object(
            methods, "fetch_verified", return_value=archive
        ) as fetch:
            result = methods.install_binary(context)
        fetch.assert_called_once()
        self.assertTrue(os.path.isfile(os.path.join(destination, "bin", "tool")))
        self.assertIn(os.path.join(destination, "bin"), result.path_dirs)
        shim = os.path.join(destination, "shims", "launched")
        self.assertTrue(os.path.isfile(shim))
        with open(shim, "r", encoding="utf-8") as f:
            self.assertIn("lib/tool.jar", f.read().replace("\\", "/"))
