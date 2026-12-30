#!/usr/bin/env python3
# Two runs started together (terminals, editor, git hook) install the same linters
import errno
import multiprocessing
import os
import tempfile
import time
import unittest
from unittest import mock

from megalinter.native import installer, runtimes, state
from megalinter.native.catalog import load_native_specs
from megalinter.native.context import NativeError
from megalinter.tests.test_megalinter.native.native_home import NativeHomeTestCase


def hold_lock(home, seconds, log_file):
    with state.install_lock(home):
        with open(log_file, "a", encoding="utf-8") as file:
            file.write("start\n")
        time.sleep(seconds)
        with open(log_file, "a", encoding="utf-8") as file:
            file.write("end\n")


def write_state(home, name, count):
    for number in range(count):
        state.read_state(home)
        with state.install_lock(home):
            state.update_state(home, "linters", name, {"number": number})


def read_state(home, count):
    for _ in range(count):
        state.read_state(home)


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

    # The other run takes the lock again for each linter of its list
    def test_waiting_limit_is_for_one_installation(self):
        with state.install_lock(self.home):
            taken_later = time.time() + 3600
            os.utime(os.path.join(self.home, "install.lock"), (taken_later,) * 2)
            with (
                mock.patch.object(state, "INSTALL_WAIT_SECONDS", 0),
                mock.patch.object(state.time, "sleep", side_effect=InterruptedError),
                self.assertRaises(InterruptedError),
            ):
                with state.install_lock(self.home):
                    pass

    # Another terminal can be waiting for the answer of its user
    def test_runtime_question_is_asked_without_the_lock(self):
        def ask_user(_question):
            with mock.patch.object(state, "INSTALL_WAIT_SECONDS", 0):
                with state.install_lock(self.home):
                    return True

        with (
            mock.patch.object(runtimes, "provisioned_info", return_value=None),
            mock.patch.object(runtimes, "detect_on_host", return_value=None),
            mock.patch.object(runtimes, "can_provision", return_value=True),
            mock.patch.object(runtimes, "platform_provision", return_value={}),
            mock.patch.object(runtimes, "ask_user", side_effect=ask_user),
            mock.patch.object(runtimes, "provision_runtime") as provision,
        ):
            runtimes.find_runtime("java", ">=21", self.home, catalog={"java": {}})
        provision.assert_called_once()

    # Network folders without locks: installing worked there before, and must not wait
    def test_file_system_without_locks(self):
        error = OSError(errno.ENOLCK, "No locks available")
        with (
            mock.patch.object(state, "lock_file", side_effect=error),
            mock.patch.object(state.time, "sleep") as sleep,
            self.assertLogs(level="WARNING"),
        ):
            with state.install_lock(self.home):
                pass
        sleep.assert_not_called()

    # A run starting reads the state while another one records what it installs
    def test_state_is_read_and_written_together(self):
        os.makedirs(self.home)
        processes = [
            self.start(write_state, self.home, "A", 200),
            self.start(read_state, self.home, 5000),
            self.start(read_state, self.home, 5000),
        ]
        for process in processes:
            process.join()
            self.assertEqual(0, process.exitcode)
        self.assertEqual({"A": {"number": 199}}, state.read_state(self.home)["linters"])

    # Installed again (--force): the folder being filled must not be used by the other runs
    def test_linter_is_forgotten_before_it_is_installed_again(self):
        native_installer = installer.NativeInstaller.__new__(installer.NativeInstaller)
        native_installer.home = self.home
        spec = mock.Mock(key="PYTHON_RUFF")
        os.makedirs(self.home)
        for spec_hash in ("old", "new"):
            entry = {"dir": self.home, "spec_hash": spec_hash}
            name = state.install_key(spec.key, spec_hash)
            state.update_state(self.home, "installs", name, entry)
            state.update_state(self.home, "linters", spec.key, entry)
        native_installer.forget_install(spec, "new")
        content = state.read_state(self.home)
        self.assertEqual(["PYTHON_RUFF/old"], list(content["installs"]))
        self.assertEqual({}, content["linters"])

    def install_with(self, toolchains):
        native_installer = installer.NativeInstaller.__new__(installer.NativeInstaller)
        native_installer.home = self.home
        native_installer.policy = "never"
        native_installer.offline = False
        native_installer.prepare = mock.Mock(return_value=({}, {"method": "pip"}))
        spec = mock.Mock(key="PYTHON_RUFF")
        with (
            mock.patch.object(installer, "load_lock"),
            mock.patch.object(installer, "check_lock_fresh"),
            mock.patch.object(installer, "installed_toolchain", side_effect=toolchains),
            mock.patch.object(installer, "resolve_requirements", return_value=[]),
            mock.patch.object(native_installer, "install_locked") as install_locked,
        ):
            native_installer.install(spec)
        install_locked.assert_not_called()

    # Installed by the other run while this one was waiting: not installed again
    def test_linter_installed_while_waiting(self):
        self.install_with([None, object()])

    # A read-only folder can not be locked
    def test_linter_already_installed_needs_no_lock(self):
        self.install_with([object()])
        self.assertFalse(os.path.exists(self.home))


class FailedReinstallTest(NativeHomeTestCase):
    def test_failed_forced_install_keeps_the_previous_one(self):
        spec = next(spec for spec in load_native_specs() if spec.key == "PYTHON_RUFF")
        native_installer = installer.NativeInstaller(self.request_id)
        resolved, effective = native_installer.prepare(spec)
        folder = installer.linter_install_dir(self.home, spec.key, resolved)
        spec_hash = installer.compute_spec_hash(resolved)
        os.makedirs(folder)
        marker = os.path.join(folder, "marker")
        with open(marker, "w", encoding="utf-8") as file:
            file.write("previous install")
        entry = {"dir": folder, "spec_hash": spec_hash}
        name = state.install_key(spec.key, spec_hash)
        state.update_state(self.home, "installs", name, entry)
        state.update_state(self.home, "linters", spec.key, entry)
        during = []

        def fail(_context):
            during.append(state.read_state(self.home))
            raise NativeError("not in the cache")

        with (
            # The Docker images have no native lock
            mock.patch.object(
                installer, "load_lock", return_value={"spec_hash": spec_hash}
            ),
            mock.patch.object(installer, "resolve_requirements", return_value=[]),
            mock.patch.dict(installer.INSTALLERS, {effective["method"]: fail}),
            self.assertRaisesRegex(NativeError, "not in the cache"),
        ):
            native_installer.install(spec, force=True)
        self.assertEqual(({}, {}), (during[0]["installs"], during[0]["linters"]))
        self.assertTrue(os.path.isfile(marker))
        content = state.read_state(self.home)
        self.assertEqual({name: entry}, content["installs"])
        self.assertEqual({spec.key: entry}, content["linters"])
        self.assertEqual(
            [os.path.basename(folder)], os.listdir(os.path.dirname(folder))
        )
