#!/usr/bin/env python3
# Two runs started together (terminals, editor, git hook) install the same linters
import multiprocessing
import os
import tempfile
import time
import unittest
from unittest import mock

from megalinter.native import installer, state
from megalinter.native.context import NativeError


def hold_lock(home, seconds, log_file):
    with state.install_lock(home):
        with open(log_file, "a", encoding="utf-8") as file:
            file.write("start\n")
        time.sleep(seconds)
        with open(log_file, "a", encoding="utf-8") as file:
            file.write("end\n")


def stop_with_lock(home):
    with state.install_lock(home):
        os._exit(1)


class ParallelInstallTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = os.path.join(folder.name, "home")
        self.log_file = os.path.join(folder.name, "log.txt")

    def start(self, target, *args):
        context = multiprocessing.get_context("spawn")
        process = context.Process(target=target, args=args)
        process.start()
        self.addCleanup(process.join)
        return process

    def test_installations_do_not_overlap(self):
        processes = [
            self.start(hold_lock, self.home, 0.7, self.log_file) for _ in range(3)
        ]
        for process in processes:
            process.join()
            self.assertEqual(0, process.exitcode)
        with open(self.log_file, encoding="utf-8") as file:
            self.assertEqual(["start", "end"] * 3, file.read().split())

    def test_a_stopped_process_keeps_no_lock(self):
        self.start(stop_with_lock, self.home).join()
        with mock.patch.object(state, "INSTALL_WAIT_SECONDS", 0):
            with state.install_lock(self.home):
                pass

    def test_waiting_has_a_limit(self):
        with state.install_lock(self.home):
            with (
                mock.patch.object(state, "INSTALL_WAIT_SECONDS", 0),
                self.assertRaises(NativeError),
            ):
                with state.install_lock(self.home):
                    pass

    # Installed by the other run while this one was waiting: not installed again
    def test_linter_installed_while_waiting(self):
        native_installer = installer.NativeInstaller.__new__(installer.NativeInstaller)
        native_installer.home = self.home
        native_installer.prepare = mock.Mock(return_value=({}, {"method": "pip"}))
        spec = mock.Mock(key="PYTHON_RUFF")
        with (
            mock.patch.object(installer, "load_lock"),
            mock.patch.object(installer, "check_lock_fresh"),
            mock.patch.object(installer, "installed_toolchain", return_value=object()),
            mock.patch.object(installer, "resolve_requirements") as resolve,
        ):
            native_installer.install(spec)
        resolve.assert_not_called()
