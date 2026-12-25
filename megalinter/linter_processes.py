#!/usr/bin/env python3
# Linter processes being run, to stop them when MegaLinter is interrupted: they have their own
# session, so Ctrl+C in the terminal does not reach them
import logging
import os
import signal
import subprocess
import threading

LOCK = threading.Lock()
RUNNING: set[subprocess.Popen] = set()
INTERRUPTED = threading.Event()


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


def kill(process):
    if os.name == "posix":
        try:
            os.killpg(process.pid, signal.SIGKILL)
            return
        except OSError:
            pass
    process.kill()
