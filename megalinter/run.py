#!/usr/bin/env python3
"""
Run mega-linter

"""

import faulthandler
import logging
import sys
import threading
import uuid

import megalinter
from megalinter import process_isolation
from megalinter.config import ConfigurationError

# musl (Alpine) gives every thread a 128 KiB stack, where glibc gives 8 MiB, and
# CPython below 3.14.7 miscomputed its stack guard there. Deep recursion in a
# thread then crashed the process with SIGSEGV instead of raising RecursionError
# (#8779), and the linters run in the threads of a pool. Ask for a glibc-sized
# stack for the threads we create.
THREAD_STACK_SIZE = 8 * 1024 * 1024


def enable_crash_diagnostics() -> None:
    # Print a traceback when killed by SIGSEGV, SIGBUS, SIGFPE, SIGABRT or SIGILL,
    # instead of dying silently and leaving nothing to report. A stack overflow is
    # the one case this can not report, as the handler has no stack left to run on:
    # that case is what the thread stack size below prevents.
    faulthandler.enable()
    # Only applies to threads started after this call, so it must run before the
    # logging queue listener and the linters pool are created
    threading.stack_size(THREAD_STACK_SIZE)


def main() -> None:
    process_isolation.protect_environment()
    process_isolation.run_in_child_of_init_process()
    enable_crash_diagnostics()

    try:
        linter = megalinter.Megalinter({"cli": True, "request_id": str(uuid.uuid1())})

        # Run MegaLinter
        linter.run()
    except ConfigurationError as e:
        logging.debug("Configuration error", exc_info=True)
        logging.error(f"MegaLinter can not run: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
