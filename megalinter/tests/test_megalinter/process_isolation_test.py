import os
import subprocess
import sys
import unittest
from unittest import mock

from megalinter import process_isolation, run

CAP_SYS_PTRACE = 19

READ_PARENT_ENVIRONMENT = """
import os, subprocess, sys
from megalinter import process_isolation
READ = "import os; print('fake-value' in open(f'/proc/{os.getppid()}/environ').read())"
def read_from_child():
    command = [sys.executable, "-c", READ]
    result = subprocess.run(command, capture_output=True, text=True, env={})
    return result.stdout.strip() or result.stderr.strip().splitlines()[-1]
print(read_from_child())
process_isolation.protect_environment()
print(read_from_child())
"""

# As the first process of a container: with PR_SET_CHILD_SUBREAPER (36), the process
# receives the orphans of its children. The child leaves an orphan, and waits for its end
RUN_AS_INIT_PROCESS = """
import ctypes, os, signal, sys, time
from unittest import mock
from megalinter import process_isolation
ctypes.CDLL(None).prctl(36, ctypes.c_ulong(1), 0, 0, 0)
with mock.patch("os.getpid", return_value=1):
    process_isolation.run_in_child_of_init_process()
read_end, write_end = os.pipe()
if os.fork() == 0:
    orphan = os.fork()
    if orphan == 0:
        time.sleep(0.3)
    else:
        os.write(write_end, str(orphan).encode())
    os._exit(0)
os.wait()
orphan = os.read(read_end, 20).decode()
deadline = time.monotonic() + 20
while os.path.exists(f"/proc/{orphan}") and time.monotonic() < deadline:
    time.sleep(0.05)
print("zombie" if os.path.exists(f"/proc/{orphan}") else "collected", flush=True)
END
"""


def has_ptrace_capability():
    with open("/proc/self/status", encoding="utf-8") as file:
        capabilities = next(line for line in file if line.startswith("CapEff:"))
    return bool(int(capabilities.split()[1], 16) >> CAP_SYS_PTRACE & 1)


def run_script(script):
    return subprocess.run(
        [sys.executable, "-c", script],
        env={**os.environ, "FAKE_TOKEN": "fake-value"},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


@unittest.skipUnless(sys.platform == "linux", "Linux only")
class ProcessIsolationLinuxTest(unittest.TestCase):
    def test_child_process_can_not_read_the_environment(self):
        if has_ptrace_capability():
            self.skipTest("The capability SYS_PTRACE gives access to every process")
        result = run_script(READ_PARENT_ENVIRONMENT)
        before, after = result.stdout.splitlines()
        self.assertEqual(before, "True", result.stderr)
        self.assertIn("PermissionError", after)

    def test_init_process_collects_orphans_and_returns_the_exit_code(self):
        result = run_script(RUN_AS_INIT_PROCESS.replace("END", "sys.exit(7)"))
        self.assertEqual(result.stdout.strip(), "collected", result.stderr)
        self.assertEqual(result.returncode, 7)

    def test_init_process_returns_the_signal_like_a_shell(self):
        end = "os.kill(os.getpid(), signal.SIGTERM)"
        result = run_script(RUN_AS_INIT_PROCESS.replace("END", end))
        self.assertEqual(result.returncode, 143, result.stderr)


class ProcessIsolationTest(unittest.TestCase):
    def test_no_additional_process_out_of_a_container(self):
        with mock.patch("os.fork", create=True) as fork:
            process_isolation.run_in_child_of_init_process()
        fork.assert_not_called()

    def test_environment_is_protected_before_megalinter_starts(self):
        calls = mock.Mock()
        with (
            mock.patch.object(run, "process_isolation", calls.isolation),
            mock.patch.object(run, "enable_crash_diagnostics"),
            mock.patch.object(run.megalinter, "Megalinter", calls.megalinter),
        ):
            run.main()
        self.assertEqual(
            [call[0] for call in calls.mock_calls[:3]],
            [
                "isolation.protect_environment",
                "isolation.run_in_child_of_init_process",
                "megalinter",
            ],
        )


if __name__ == "__main__":
    unittest.main()
