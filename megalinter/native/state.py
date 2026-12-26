import contextlib
import json
import logging
import os
import time

from megalinter.native.context import NativeError

LOCK_WAIT_SECONDS = 120
LOCK_POLL_SECONDS = 0.2
STALE_LOCK_SECONDS = 600
INSTALL_WAIT_SECONDS = 1800
INSTALL_POLL_SECONDS = 0.5


def state_path(home):
    return os.path.join(home, "state.json")


@contextlib.contextmanager
def state_lock(home):
    lock_file = os.path.join(home, "state.lock")
    deadline = time.time() + LOCK_WAIT_SECONDS
    while True:
        try:
            handle = os.open(lock_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(handle)
            break
        except FileExistsError:
            if time.time() - os.path.getmtime(lock_file) > STALE_LOCK_SECONDS:
                os.remove(lock_file)
                continue
            if time.time() > deadline:
                raise NativeError(f"Timeout waiting for {lock_file}") from None
            time.sleep(LOCK_POLL_SECONDS)
    try:
        yield
    finally:
        if os.path.exists(lock_file):
            os.remove(lock_file)


def lock_file(file):
    if os.name == "nt":
        # Imported here: these modules exist only on their system
        import msvcrt

        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


# Two runs started together (terminals, editor, git hook) would delete the folder the other
# one is installing into. The system releases this lock when the process stops, even killed
@contextlib.contextmanager
def install_lock(home):
    os.makedirs(home, mode=0o700, exist_ok=True)
    with open(os.path.join(home, "install.lock"), "a+b") as file:
        deadline = time.time() + INSTALL_WAIT_SECONDS
        waiting = False
        while True:
            try:
                lock_file(file)
                break
            except OSError:
                if time.time() > deadline:
                    raise NativeError(
                        "Timeout waiting for the end of another installation of linters"
                    ) from None
                if not waiting:
                    logging.info(
                        "[native] Another MegaLinter is installing linters: waiting for its end"
                    )
                    waiting = True
                time.sleep(INSTALL_POLL_SECONDS)
        yield


def read_state(home):
    path = state_path(home)
    if not os.path.isfile(path):
        return {"linters": {}, "installs": {}, "runtimes": {}}
    with open(path, "r", encoding="utf-8") as f:
        state = json.load(f)
    state.setdefault("linters", {})
    state.setdefault("installs", {})
    state.setdefault("runtimes", {})
    return state


# Several versions of MegaLinter share this folder (a git hook keeps the version it was
# installed with): "installs" has every install, "linters" only the last one of each linter
def install_key(key, spec_hash):
    return f"{key}/{spec_hash}"


def update_state(home, section, key, value):
    with state_lock(home):
        state = read_state(home)
        if value is None:
            state[section].pop(key, None)
        else:
            state[section][key] = value
        temp_path = state_path(home) + ".tmp"
        with open(temp_path, "w", encoding="utf-8", newline="\n") as f:
            json.dump(state, f, indent=2, sort_keys=True)
        os.replace(temp_path, state_path(home))
