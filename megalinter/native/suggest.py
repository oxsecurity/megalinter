#!/usr/bin/env python3
# Native mode: which of the linters activated by the repository to run on this machine.
# CI keeps running every active linter: NATIVE_LINTERS only scopes the local runs, where
# the slow linters and the ones scanning the whole repository are better left to CI
import json
import os
import shutil

from megalinter import config, flavor_factory
from megalinter.native import selection as native_selection
from megalinter.native.installer import NativeInstaller
from megalinter.native.resolve import spec_from_linter

# A linter taking longer than this on the last run is left to CI
MAX_NATIVE_SECONDS = 10
# Descriptor linter_speed (1 very slow, 5 very fast) up to which a linter is left to CI
MAX_CI_ONLY_SPEED = 2
JSON_REPORT_FILE_NAME = "mega-linter-report.json"


def build_native_linters_suggestion(mega_linter):
    measured = read_measured_seconds(mega_linter.report_folder)
    installer = NativeInstaller(mega_linter.request_id)
    listed = {
        key
        for key in native_selection.configured_native_linters(mega_linter.request_id)
        if key.lower() != native_selection.ALL_KEYWORD
    }
    flavor, flavor_linters = read_flavor_linters(mega_linter.request_id)
    rows = [
        build_row(
            linter,
            installer,
            measured.get(linter.name),
            listed,
            outside_flavor_reason(linter, flavor, flavor_linters, listed),
        )
        for linter in mega_linter.active_linters
    ]
    recommended = sorted(row["key"] for row in rows if row["recommended"])
    if len(recommended) == 0 or recommended == sorted(listed):
        return None
    return {
        "variable": "NATIVE_LINTERS",
        "operation": "set",
        "values": recommended,
        "safe": False,
        "reason": (
            "Only the linters listed in NATIVE_LINTERS run without Docker. The fast linters "
            "are proposed for your machine, and the slow ones or the ones scanning the whole "
            "repository stay in CI, which still runs every active linter. Linters missing "
            "from the MEGALINTER_FLAVOR image are not proposed, as CI does not run them, "
            "but you can still add them"
        ),
        "details": rows,
    }


# The linters of the MEGALINTER_FLAVOR image that CI runs, or None when CI runs them all
# (all, a custom flavor or a single linter image)
def read_flavor_linters(request_id):
    flavor = config.get(request_id, "MEGALINTER_FLAVOR", "all")
    all_flavors = flavor_factory.get_all_flavors()
    if flavor not in all_flavors:
        return flavor, None
    return flavor, set(all_flavors[flavor]["linters"])


# A linter missing from the flavor is not proposed: CI does not run it, so a native run
# would report or fix files that CI never checks. Listing it in NATIVE_LINTERS still runs it
def outside_flavor_reason(linter, flavor, flavor_linters, listed):
    if flavor_linters is None or linter.name in flavor_linters:
        return None
    if getattr(linter, "is_plugin", False) is True or linter.name in listed:
        return None
    return (
        f"the {flavor} flavor does not include it "
        "(add it to NATIVE_LINTERS to run it anyway)"
    )


def build_row(linter, installer, measured_seconds, listed, outside_flavor=None):
    status, status_reason = installer.status(spec_from_linter(linter))
    if outside_flavor is not None:
        recommended, reason = False, outside_flavor
    else:
        recommended, reason = recommend(linter, status, status_reason, measured_seconds)
    row = {
        "key": linter.name,
        "recommended": recommended,
        "reason": reason,
        "listed": linter.name in listed,
        "in_flavor": outside_flavor is None,
        "cli_lint_mode": linter.cli_lint_mode,
        "linter_speed": linter.linter_speed,
        "is_formatter": linter.is_formatter,
        "native_status": status,
    }
    if measured_seconds is not None:
        row["measured_seconds"] = measured_seconds
    return row


def recommend(linter, status, status_reason, measured_seconds):
    if status == "unsupported":
        return False, status_reason
    if status == "host-provided" and shutil.which(linter.cli_executable[0]) is None:
        return False, f"{linter.cli_executable[0]} is not installed on this machine"
    if linter.cli_lint_mode == "project":
        return False, "scans the whole repository: better left to CI"
    if measured_seconds is not None:
        if measured_seconds >= MAX_NATIVE_SECONDS:
            return False, f"slow (measured {measured_seconds} s on the last run)"
        return True, f"fast (measured {measured_seconds} s on the last run)"
    if linter.linter_speed <= MAX_CI_ONLY_SPEED:
        return False, f"slow linter (speed {linter.linter_speed}/5)"
    return True, f"not a slow linter (speed {linter.linter_speed}/5)"


# Slowest time of each linter in the reports of the previous runs (full run, standalone runs)
def read_measured_seconds(report_folder):
    measured = {}
    if report_folder is None or not os.path.isdir(report_folder):
        return measured
    candidates = [os.path.join(report_folder, JSON_REPORT_FILE_NAME)] + [
        os.path.join(report_folder, entry, JSON_REPORT_FILE_NAME)
        for entry in sorted(os.listdir(report_folder))
    ]
    for candidate in candidates:
        if not os.path.isfile(candidate):
            continue
        try:
            with open(candidate, "r", encoding="utf-8") as report_file:
                report = json.load(report_file)
        except (OSError, ValueError):
            continue
        for linter in report.get("linters", []):
            key = linter.get("name")
            seconds = linter.get("elapsed_time_s")
            if (
                key is None
                or not isinstance(seconds, (int, float))
                # The first run of an installed linter is far slower than the next ones
                or linter.get("native_first_run") is True
            ):
                continue
            measured[key] = max(measured.get(key, 0), round(seconds, 1))
    return measured


def format_native_rows(details):
    lines = []
    for row in sorted(
        details,
        key=lambda item: (
            not item["recommended"],
            not item.get("in_flavor", True),
            item["key"],
        ),
    ):
        if row["recommended"]:
            mark = "run natively"
        elif row.get("in_flavor", True):
            mark = "CI only"
        else:
            mark = "not in CI"
        lines.append(f"  {row['key']:<40} {mark}: {row['reason']}")
    return lines


def is_native_suggestion(suggestion):
    return suggestion["variable"] == "NATIVE_LINTERS"
