#!/usr/bin/env python3
# Linter processes being run, to stop them when MegaLinter is interrupted: they have their own
# session, so Ctrl+C in the terminal does not reach them
import contextlib
import logging
import os
import signal
import subprocess
import threading

LOCK = threading.Lock()
RUNNING: set[subprocess.Popen] = set()
INTERRUPTED = threading.Event()
INTERRUPTION_SIGNALS = [
    getattr(signal, name)
    for name in ("SIGINT", "SIGTERM", "SIGHUP")
    if hasattr(signal, name)
]


# None when MegaLinter was interrupted: no other linter must start
def start(launch):
    with LOCK:
        if INTERRUPTED.is_set():
            return None
        process = launch()
        RUNNING.add(process)
        return process


def forget(process):
    with LOCK:
        RUNNING.discard(process)


def stop_all():
    with LOCK:
        INTERRUPTED.set()
        processes = list(RUNNING)
        RUNNING.clear()
    for process in processes:
        kill(process)
    for process in processes:
        try:
            process.wait(timeout=30)
        except subprocess.TimeoutExpired:
            logging.warning(f"Unable to stop the linter process {process.pid}")


# A closed terminal sends several signals: a second one must not stop the work the first one
# started (stop the linters, put the unstaged changes back)
def ignore_interruptions():
    for name in INTERRUPTION_SIGNALS:
        signal.signal(name, signal.SIG_IGN)


@contextlib.contextmanager
def interruptions_ignored():
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    previous = {name: signal.getsignal(name) for name in INTERRUPTION_SIGNALS}
    ignore_interruptions()
    try:
        yield
    finally:
        for name, handler in previous.items():
            signal.signal(name, handler)


# With all its child processes: many linters are launched by a script (.cmd on Windows), or
# start workers. A survivor would keep the output open, and could still write its fixes
def kill(process):
    if os.name == "posix":
        try:
            # The process group id is the pid of the group leader.
            # getattr: signal.SIGKILL is missing on Windows, where the tests also run
            os.killpg(process.pid, getattr(signal, "SIGKILL", 9))
            return
        except OSError:
            pass
    else:
        kill_windows_process_tree(process.pid)
    try:
        process.kill()
    except PermissionError as e:
        # Windows refuses to stop a process that is already ending, as after taskkill
        logging.debug(f"Linter process {process.pid} is already ending: {e}")


def kill_windows_process_tree(pid):
    system_folder = os.path.join(
        os.environ.get("SystemRoot", r"C:\Windows"), "System32"
    )
    try:
        subprocess.run(
            [os.path.join(system_folder, "taskkill.exe"), "/PID", str(pid), "/T", "/F"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=30,
            check=False,
            # Out of the console: a second Ctrl+C would stop taskkill before the linter
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        logging.warning(f"Unable to stop the child processes of {pid}: {e}")
