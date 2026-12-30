import os
import shutil
import subprocess
import tempfile
import unittest
import uuid
from types import SimpleNamespace
from unittest import mock

import megalinter
from megalinter import MegaLinter, cli, config
from megalinter.native import approval, hooks


# Repository of a test, with its own MEGALINTER_HOME
class GitRepositoryTestCase(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        os.chmod(self.home, 0o700)
        self.workspace = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home, True)
        self.addCleanup(shutil.rmtree, self.workspace, True)
        # The git configuration of the machine (hooksPath, signature...) is not used
        self.env = {
            **{
                name: value
                for name, value in os.environ.items()
                if not name.startswith("GIT_")
            },
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "MEGALINTER_HOME": self.home,
        }
        environment = mock.patch.dict(os.environ, self.env, clear=True)
        environment.start()
        self.addCleanup(environment.stop)
        self.addCleanup(config.refresh_env_snapshot)
        self.git("init", "-q")
        for name, value in [("user.name", "Test"), ("user.email", "test@example.com")]:
            self.git("config", name, value)
        self.git("config", "core.autocrlf", "false")

    def git(self, *arguments, check=True):
        result = subprocess.run(
            ["git", *arguments],
            cwd=self.workspace,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )
        if check:
            self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def write(self, name, content):
        path = os.path.join(self.workspace, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as file:
            file.write(content)
        return path

    def read(self, name):
        with open(
            os.path.join(self.workspace, name), "r", encoding="utf-8", newline=""
        ) as file:
            return file.read()

    def staged(self, name):
        return self.git("show", f":{name}").stdout

    def commit_files(self, **files):
        for name, content in files.items():
            self.write(name.replace("_", "."), content)
        self.git("add", ".")
        self.git("commit", "-q", "-m", "init")

    def state(self):
        return hooks.state_folder(self.home, self.workspace)

    # fixable: files checked by a linter applying its fixes, all of them by default
    def lint(self, action=None, fixable=None):
        seen = {}

        def lint(files):
            for name in files:
                seen[name] = self.read(name)
            if action is not None:
                action()
            return 0, set(files if fixable is None else fixable)

        result = hooks.lint_staged_files(self.workspace, self.home, self.env, lint)
        return seen, result

    # The installed hooks, with the linters replaced by a formatter that writes "fixed" in the
    # staged files containing "bad"
    def install(self, code=0, names=("pre-commit",), force=False, before=""):
        hooks.install_hooks(self.workspace, self.home, list(names), force)
        driver = os.path.join(self.home, "driver.py")
        root = os.path.dirname(os.path.dirname(os.path.abspath(cli.__file__)))
        with open(driver, "w", encoding="utf-8") as file:
            file.write(f"""import os, sys
sys.path.insert(0, {root!r})
from megalinter import cli
def lint(files=None):
    assert not [name for name in cli.hooks.GIT_LOCAL_VARIABLES if name in os.environ]
    for name in files or []:
        with open(name, encoding="utf-8") as f:
            content = f.read()
        if "bad" in content:
            with open(name, "w", encoding="utf-8", newline="\\n") as f:
                f.write(content.replace("bad", "fixed"))
    return {code}, set(files or [])
cli.run_hook_linters = lint
{before}
sys.exit(cli.main(sys.argv[1:]))
""")
        for name in names:
            path = os.path.join(self.workspace, ".git", "hooks", name)
            with open(path, "r", encoding="utf-8") as file:
                script = file.read()
            call = "-I -m megalinter.cli"
            self.assertIn(call, script)
            with open(path, "w", encoding="utf-8", newline="\n") as file:
                file.write(script.replace(call, hooks.shell_path(driver)))

    # --install-hooks as a script or a coding agent runs it, without installing the linters
    def install_hooks_without_terminal(self):
        arguments = SimpleNamespace(
            input=self.workspace, hooks=[], force=False, runtimes=None
        )
        with (
            mock.patch.object(cli, "command_install_linters"),
            mock.patch.object(cli.sys, "stdin") as stdin,
        ):
            stdin.isatty.return_value = False
            cli.command_install_hooks(arguments)

    def committed(self, name):
        return self.git("show", f"HEAD:{name}").stdout

    # The linters of a hook, with the ones really installed replaced
    def hook_linters(self, files=None):
        os.environ.update(
            {
                "MEGALINTER_NATIVE": "true",
                "MEGALINTER_GIT_HOOK": "true",
                "DEFAULT_WORKSPACE": self.workspace,
                "REPORT_OUTPUT_FOLDER": os.path.join(self.state(), "reports"),
            }
        )
        approval.apply_approval(self.home, self.workspace)
        with mock.patch.object(MegaLinter, "NativeInstaller") as installer:
            installer.return_value.status.return_value = ("installed", None)
            installer.return_value.pinned_host_version.return_value = None
            mega_linter = megalinter.Megalinter({"request_id": str(uuid.uuid1())})
        self.addCleanup(config.delete, mega_linter.request_id)
        mega_linter.files_to_lint = files
        return mega_linter

    def status(self):
        return approval.approval_status(self.home, self.workspace)

    def approve(self):
        approval.approve(
            self.home, self.workspace, approval.compute_fingerprint(self.workspace)
        )
