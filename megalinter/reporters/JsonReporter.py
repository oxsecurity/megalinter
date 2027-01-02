#!/usr/bin/env python3
"""
Output results in console
"""

import json
import logging
import os
import re

from megalinter import Reporter, config, utils

# Attributes of the run and of the linters that are not in the detailed report: internal ones,
# environments of the commands, clients of external services and credentials
PRIVATE_FIELD_REGEX = re.compile(
    r"^_|(^|_)(env|environ|environment|headers?|hook_url|providers?|session|client"
    r"|password|tokens?|secrets?|api_key|auth|credentials?)$"
)


class JsonReporter(Reporter):
    name = "JSON"
    scope = "mega-linter"
    is_local = True
    report_type = "simple"
    max_depth = 5
    megalinter_fields = [
        "request_id",
        "linters",
        "reporters",
        "report_folder",
        "file_extensions",
        "file_names_regex",
        "status",
        "return_code",
        "has_updated_sources",
        "flavor_suggestions",
        "native_suggestion",
        "skipped_linters",
        "ignored_settings",
        "tips",
        "pre_commands_results",
        "post_commands_results",
    ]
    linter_fields = [
        "descriptor_id",
        "name",
        "linter_name",
        "descriptor_type",
        "is_active",
        "files",
        "files_number",
        "status",
        "return_code",
        "number_errors",
        "total_number_errors",
        "total_number_warnings",
        "number_fixed",
        "files_lint_results",
        "elapsed_time_s",
        "blocking",
        "findings",
        "native_first_run",
    ]
    # For both simple and detailed reports: the reporters hold the URLs, headers and keys of the
    # services they send data to
    reporter_fields = [
        "name",
        "is_active",
        "init_time",
        "print_all_files",
        "processing_order",
        "report_folder",
        "report_items",
        "report_type",
    ]
    toolchain_fields = ["host_tool", "install_dir", "path_dirs", "version"]

    def __init__(self, params=None):
        # Deactivate JSON output by default
        self.is_active = False
        self.processing_order = (
            9999  # Run at last so the output is on the last console line
        )
        super().__init__(params)

    def manage_activation(self):
        if not utils.can_write_report_files(self.master):
            self.is_active = False
        elif config.get(self.master.request_id, "JSON_REPORTER", "false") == "true":
            self.is_active = True
            if (
                config.get(
                    self.master.request_id, "JSON_REPORTER_OUTPUT_DETAIL", "simple"
                )
                == "detailed"
            ):
                self.report_type = "detailed"

    def produce_report(self):
        # Imported on use: loading this library at startup slows down every run
        import jsonpickle

        # Simple result, except if we are in debug mode
        is_detailed = (
            self.report_type != "simple"
            or config.get(self.master.request_id, "LOG_LEVEL", "") == "DEBUG"
        )
        result = (
            self.build_detailed_result() if is_detailed else self.build_simple_result()
        )
        result_json_obj = jsonpickle.Pickler(
            unpicklable=False, max_depth=self.max_depth
        ).flatten(result)
        result_json = json.dumps(result_json_obj, sort_keys=True, indent=4)
        # Attributes as free texts (commands, outputs...) can hold any variable of the run
        if is_detailed:
            secrets = [
                secret
                for secret in config.list_secret_values(self.master.request_id)
                if json.dumps(secret)[1:-1] in result_json
            ]
            if len(secrets) > 0:
                result_json = json.dumps(
                    hide_secrets(result_json_obj, secrets), sort_keys=True, indent=4
                )
        # Write output file
        json_file_name = f"{self.report_folder}{os.path.sep}" + config.get(
            self.master.request_id, "JSON_REPORTER_FILE_NAME", "mega-linter-report.json"
        )
        with open(json_file_name, "w", encoding="utf-8") as json_file:
            json_file.write(result_json)
            logging.info(
                f"[JSON Reporter] Generated {self.name} report: {json_file_name}"
            )

    # New dictionaries are built: the run is neither modified nor copied
    def build_simple_result(self):
        return {
            **select_fields(self.master, self.megalinter_fields),
            **remove_empty_fields(self.build_computed_fields()),
            "linters": [
                select_fields(linter, self.linter_fields)
                | remove_empty_fields(self.build_linter_computed_fields(linter))
                for linter in self.master.linters
                if linter.is_active is True
            ],
            "reporters": self.build_reporters(self.master.reporters),
        }

    def build_detailed_result(self):
        return {
            **self.build_detailed_fields(self.master),
            **self.build_computed_fields(),
            "reporters": self.build_reporters(self.master.reporters),
        }

    def build_detailed_linter(self, linter):
        toolchain = getattr(linter, "native_toolchain", None)
        return {
            **self.build_detailed_fields(linter),
            **self.build_linter_computed_fields(linter),
            "native_toolchain": (
                select_fields(toolchain, self.toolchain_fields) if toolchain else None
            ),
            "reporters": self.build_reporters(getattr(linter, "reporters", [])),
        }

    def build_detailed_fields(self, obj):
        return {
            field: self.build_detailed_value(value)
            for field, value in vars(obj).items()
            if field != "master" and not PRIVATE_FIELD_REGEX.search(field)
        }

    # Objects other than the linters are not detailed: nobody checks what they will hold
    def build_detailed_value(self, value, depth=1):
        if value is None or isinstance(value, (str, int, float)):
            return value
        if isinstance(value, os.PathLike):
            return str(value)
        if depth > self.max_depth:
            return type(value).__name__
        if isinstance(value, dict):
            return {
                key: self.build_detailed_value(item, depth + 1)
                for key, item in value.items()
            }
        if isinstance(value, (list, tuple, set, frozenset)):
            return [self.build_detailed_value(item, depth + 1) for item in value]
        if hasattr(value, "descriptor_id"):
            return self.build_detailed_linter(value)
        return type(value).__name__

    def build_reporters(self, reporters):
        return [
            {
                **select_fields(reporter, self.reporter_fields),
                "name": reporter.name,
            }
            for reporter in reporters
        ]

    # Fields built from several attributes of the run, for both simple and detailed reports
    def build_computed_fields(self):
        tips = list(self.master.tips)
        for linter in self.master.linters:
            for tip in linter.tips:
                linter_tip = {**tip, "linter": linter.name}
                if linter_tip not in tips:
                    tips.append(linter_tip)
        return {"skipped_linters": self.master.skipped_linters_details, "tips": tips}

    def build_linter_computed_fields(self, linter):
        return {
            # A linter with errors is blocking when it fails the run (not with DISABLE_ERRORS,
            # nor under <LINTER>_DISABLE_ERRORS_IF_LESS_THAN). Without errors, as configured
            "blocking": (
                linter.return_code != 0
                if linter.number_errors > 0
                else linter.disable_errors is not True
            ),
            "findings": linter.sarif_findings,
        }


def select_fields(obj, fields):
    return remove_empty_fields(
        {field: value for field, value in vars(obj).items() if field in fields}
    )


def remove_empty_fields(fields):
    return {field: value for field, value in fields.items() if value is not None}


def hide_secrets(value, secrets):
    if isinstance(value, str):
        for secret in secrets:
            value = value.replace(secret, config.HIDDEN_VALUE)
        return value
    if isinstance(value, dict):
        return {
            hide_secrets(key, secrets): hide_secrets(item, secrets)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [hide_secrets(item, secrets) for item in value]
    return value
