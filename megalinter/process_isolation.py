#!/usr/bin/env python3
import os
import signal
import sys

PR_SET_DUMPABLE = 4


# The linters receive an environment without the secrets, but they run as the same user as
# MegaLinter: without this, they can read its own environment in /proc/<pid>/environ. A
# process that is not "dumpable" can only be read with the capability SYS_PTRACE, that
# containers do not have by default. The linters do not inherit it: execve resets it.
# Nothing to do in native mode: the shell that starts MegaLinter has the same variables
def protect_environment() -> None:
    if sys.platform != "linux":
        return
    # Imported on use: loading this library at startup slows down every run
    import ctypes

    unused = ctypes.c_ulong(0)
    # The result is not checked: when a sandbox refuses the call, MegaLinter runs without it
    ctypes.CDLL(None).prctl(
        PR_SET_DUMPABLE, ctypes.c_ulong(0), unused, unused, unused
    )


# The first process of a container receives the processes left by the linters, and must
# collect them when they end: they would remain as zombies, that a program waiting for their
# end sees as still running. Doing it here would take the exit code of the linters away from
# subprocess, so MegaLinter goes on in a child process, and this one only waits
def run_in_child_of_init_process() -> None:
    if os.getpid() != 1:
        return
    child = os.fork()
    if child == 0:
        return
    # Ctrl+C reaches both processes: wait for the exit code of MegaLinter
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    while True:
        pid, status = os.wait()
        if pid == child:
            exit_code = os.waitstatus_to_exitcode(status)
            # Not sys.exit: the child does the cleanup and flushes the outputs
            os._exit(exit_code if exit_code >= 0 else 128 - exit_code)
