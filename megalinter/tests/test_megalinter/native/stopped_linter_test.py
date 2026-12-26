#!/usr/bin/env python3
# In this folder to run on Windows, macOS and Linux in CI
import os
import shutil
import sys
import tempfile
import time
import unittest

from megalinter import config
from megalinter.tests.test_megalinter.linter_timeout_test import build_linter


class StoppedLinterTest(unittest.TestCase):
    def setUp(self):
        config.set_config("stopped-linter", {})
        self.addCleanup(config.delete, "stopped-linter")

    # As a linter launched by the .cmd or shell script that native mode generates
    def test_child_processes_do_not_survive(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        alive_file = os.path.join(folder, "alive.txt")
        child = (
            "import sys, time\n"
            "print('partial-marker', flush=True)\n"
            "for i in range(100):\n"
            f"    open({alive_file!r}, 'w').write(str(i))\n"
            "    time.sleep(0.2)\n"
        )
        parent = (
            "import subprocess, sys; "
            f"sys.exit(subprocess.run([sys.executable, '-c', {child!r}]).returncode)"
        )
        linter = build_linter("stopped-linter")
        linter.timeout_seconds = 5
        start = time.monotonic()
        return_code, return_stdout = linter.execute_lint_command(
            [sys.executable, "-c", parent]
        )
        self.assertEqual(124, return_code)
        self.assertLess(time.monotonic() - start, 15)
        self.assertIn("partial-marker", return_stdout)
        with open(alive_file, encoding="utf-8") as file:
            last_sign_of_life = file.read()
        time.sleep(1)
        with open(alive_file, encoding="utf-8") as file:
            self.assertEqual(last_sign_of_life, file.read())
