import logging
import os

from megalinter import config
from megalinter.native.context import NativeError
from megalinter.removed_linters import REMOVED_LINTERS, REMOVED_LINTERS_DOC_URL

ALL_KEYWORD = "all"
ALL_WARNING = (
    "NATIVE_LINTERS contains 'all': every linter matching your configuration will be "
    "installed on this machine. This is discouraged: it is slower (many linters to "
    "download and install), and you must fully trust the security of every matching "
    "linter, as linters (and the configuration files they load) can execute the code "
    "of the analyzed repository. Prefer listing only the linters you need, "
    "for example NATIVE_LINTERS: [PYTHON_BLACK, JAVASCRIPT_ES]."
)
EMPTY_MESSAGE = (
    "No linter is enabled for native mode: list the linters to run without Docker in "
    "NATIVE_LINTERS (example: NATIVE_LINTERS: [PYTHON_BLACK, JAVASCRIPT_ES]), "
    "or use NATIVE_LINTERS: [all] if you fully trust every linter matching your configuration."
)
APPROVAL_NEEDED_MESSAGE = (
    "This repository is not approved on this machine: the hooks skip the linters able to run "
    "its code. Review its configuration, then run, in a terminal: "
    "npx mega-linter-runner@beta --approve-repo"
)
NOT_APPROVED_MESSAGE = (
    "[hook] This repository, or its current linter configuration, is not approved on this "
    "machine: the linters able to run its code were NOT run. Review the configuration, then "
    "run: npx mega-linter-runner@beta --approve-repo\nNot run: "
)


class NativeSelection:
    def __init__(self, selected, not_listed, listed_not_active, wants_all):
        self.selected = selected
        self.not_listed = not_listed
        self.listed_not_active = listed_not_active
        self.wants_all = wants_all


# Removed linters are named with their replacement, as in the rest of MegaLinter
def unknown_linters_message(unknown):
    descriptions = []
    for key in unknown:
        removed = REMOVED_LINTERS.get(key)
        if removed is None:
            descriptions.append(key)
            continue
        replacement = removed.get("replacement")
        descriptions.append(
            f"{key} (removed in {removed['removed_in']}"
            + (f", use {replacement} instead" if replacement else "")
            + ")"
        )
    message = "Unknown linter(s) in NATIVE_LINTERS: " + ", ".join(descriptions)
    if any(key in REMOVED_LINTERS for key in unknown):
        message += f". See {REMOVED_LINTERS_DOC_URL}"
    return message


def configured_native_linters(request_id):
    return [
        str(item).strip()
        for item in config.get_list(request_id, "NATIVE_LINTERS", [])
        if str(item).strip() != ""
    ]


def select_native_linters(
    request_id, active_linters, known_linter_keys, configured=None
):
    configured = (
        configured_native_linters(request_id) if configured is None else configured
    )
    wants_all = any(item.lower() == ALL_KEYWORD for item in configured)
    listed = [item for item in configured if item.lower() != ALL_KEYWORD]
    unknown = sorted(set(listed) - set(known_linter_keys))
    if unknown:
        raise NativeError(unknown_linters_message(unknown))
    if wants_all:
        logging.warning(ALL_WARNING)
        return NativeSelection(list(active_linters), [], [], True)
    active_by_key = {linter.name: linter for linter in active_linters}
    selected = [active_by_key[key] for key in listed if key in active_by_key]
    listed_not_active = [key for key in listed if key not in active_by_key]
    not_listed = [linter for linter in active_linters if linter.name not in listed]
    return NativeSelection(selected, not_listed, listed_not_active, False)


# A linter whose configuration is only data can still be given dangerous arguments (write the
# output in any file...) by the repository
def can_run_repository_code(request_id, linter):
    if linter.can_run_repository_code is not False:
        return True
    return any(
        config.exists(request_id, name) and name not in os.environ
        for name in (
            f"{linter.name}_ARGUMENTS",
            f"{linter.name}_COMMAND_REMOVE_ARGUMENTS",
        )
    )
