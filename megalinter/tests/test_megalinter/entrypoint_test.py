import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from megalinter.native.context import find_git_bash

ENTRYPOINT = Path(__file__).resolve().parents[3] / "entrypoint.sh"
# Variables choosing another mode than the normal run, or another user
OTHER_MODES = (
    "BUILD_CUSTOM_FLAVOR",
    "MEGALINTER_GID",
    "MEGALINTER_SERVER",
    "MEGALINTER_SSH",
    "MEGALINTER_UID",
    "TEST_CASE_RUN",
    "UPGRADE_LINTERS_VERSION",
)
FAKE_PYTHON = """#!/usr/bin/env bash
printf '%s\\n' "$$" "${PYTHONPATH}" "$@" > "${CAPTURE_FILE}"
exit 7
"""


class EntrypointTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        self.workspace = self.folder / "workspace"
        self.workspace.mkdir()

    def run_entrypoint(self):
        commands = self.folder / "bin"
        commands.mkdir()
        for name, content in {"python": FAKE_PYTHON, "git": "#!/bin/sh\n"}.items():
            (commands / name).write_text(content, encoding="utf-8", newline="\n")
            (commands / name).chmod(0o755)
        capture_file = self.folder / "capture.txt"
        env = {k: v for k, v in os.environ.items() if k not in OTHER_MODES}
        env.update(
            {
                "PATH": os.pathsep.join([str(commands), env["PATH"]]),
                "PYTHONPATH": "",
                "CAPTURE_FILE": capture_file.as_posix(),
                # Git Bash finds the real git before the fake one: without this, the
                # entrypoint would change the git configuration of the developer
                "GIT_CONFIG_GLOBAL": str(self.folder / "gitconfig"),
            }
        )
        bash = find_git_bash() if sys.platform == "win32" else shutil.which("bash")
        with subprocess.Popen(
            [bash, ENTRYPOINT.as_posix()],
            cwd=self.workspace,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        ) as process:
            output, _ = process.communicate(timeout=60)
        self.assertTrue(capture_file.exists(), output)
        pid, python_path, *arguments = capture_file.read_text("utf-8").splitlines()
        return process, int(pid), python_path, arguments

    def test_megalinter_replaces_the_shell(self):
        process, pid, _, arguments = self.run_entrypoint()
        self.assertEqual(arguments[-2:], ["-m", "megalinter.run"])
        self.assertEqual(process.returncode, 7)
        if sys.platform != "win32":
            self.assertEqual(pid, process.pid)

    def test_linters_still_receive_the_python_path(self):
        _, _, python_path, _ = self.run_entrypoint()
        self.assertTrue(python_path.startswith(":"), python_path)
        self.assertTrue(python_path.endswith("/workspace"), python_path)

    def test_repository_modules_do_not_replace_the_ones_of_megalinter(self):
        _, _, _, arguments = self.run_entrypoint()
        options = arguments[: arguments.index("-m")]
        (self.workspace / "yaml.py").write_text("", encoding="utf-8")
        (self.workspace / "megalinter").mkdir()
        (self.workspace / "megalinter" / "__init__.py").write_text("", "utf-8")
        script = "import megalinter, yaml; print(megalinter.__file__, yaml.__file__)"

        def import_modules(python_options):
            return subprocess.run(
                [sys.executable, *python_options, "-c", script],
                cwd=self.workspace,
                env={**os.environ, "PYTHONPATH": f"{os.pathsep}{self.workspace}"},
                capture_output=True,
                text=True,
                check=True,
            ).stdout

        # Not "workspace": MegaLinter itself can be in such a folder (dev container)
        self.assertIn(self.folder.name, import_modules([]))
        self.assertNotIn(self.folder.name, import_modules(options))


if __name__ == "__main__":
    unittest.main()
