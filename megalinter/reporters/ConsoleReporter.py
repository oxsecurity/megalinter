#!/usr/bin/env python3
"""
Output results in console
"""

import logging

from megalinter import Reporter, config
from megalinter.constants import (
    DEFAULT_RELEASE,
    ML_DOC_URL,
    ML_REPO,
    ML_REPO_URL,
)
from megalinter.utils import blue
from megalinter.utils_reporter import (
    build_ascii_table,
    build_custom_flavor_suggestion,
    build_native_suggestion_lines,
    build_star_message,
    build_user_notifications,
    get_linter_status_icon,
    linter_display_name,
    log_section_end,
)


class ConsoleReporter(Reporter):
    name = "CONSOLE"
    scope = "mega-linter"
    is_local = True
    gh_url = ML_DOC_URL
    issues_root = ML_REPO_URL + "/issues"

    def __init__(self, params=None):
        # Activate console output by default
        self.is_active = True
        self.processing_order = -9
        super().__init__(params)

    def manage_activation(self):
        if config.get(self.master.request_id, "CONSOLE_REPORTER", "true") == "false":
            self.is_active = False

    def initialize(self):
        # Display collection summary in log
        table_data = [
            ["Descriptor", "Linter", "Criteria", "Matching files", "Format/Fix"]
        ]
        for linter in self.master.linters:
            if linter.is_active is True:
                all_criteria = linter.file_extensions + linter.file_names_regex
                if linter.cli_lint_mode == "project":
                    files_col = "project"
                else:
                    files_col = str(len(linter.files))
                fixes_col = "yes" if linter.apply_fixes is True else "no"
                table_data += [
                    [
                        linter.descriptor_id,
                        linter_display_name(linter),
                        "|".join(all_criteria),
                        files_col,
                        fixes_col,
                    ]
                ]
        logging.info("")
        for table_line in build_ascii_table(table_data, title="----MATCHING LINTERS"):
            logging.info(table_line)
        logging.info(log_section_end(self.master.request_id, "megalinter-file-listing"))

    def produce_report(self):
        table_header = [
            "Descriptor",
            "Linter",
            "Mode",
            "Files",
            "Fixed",
            "Errors",
            "Max errors",
            "Warnings",
        ]
        if self.master.show_elapsed_time is True:
            table_header += ["Elapsed time"]
        table_data = [table_header]
        for linter in self.master.linters:
            if linter.is_active is True:
                nb_fixed_cell = (
                    str(linter.number_fixed) if linter.try_fix is True else ""
                )
                status = get_linter_status_icon(linter)
                errors = str(linter.total_number_errors)
                max_errors = (
                    str(linter.disable_errors_if_less_than)
                    if linter.disable_errors_if_less_than is not None
                    else ""
                )
                warnings = str(linter.total_number_warnings)
                if linter.cli_lint_mode == "project":
                    found = "n/a"
                    nb_fixed_cell = "yes" if nb_fixed_cell != "" else nb_fixed_cell
                else:
                    found = str(len(linter.files))
                table_line = [
                    status + " " + linter.descriptor_id,
                    linter_display_name(linter),
                    linter.cli_lint_mode,
                    found,
                    nb_fixed_cell,
                    errors,
                    max_errors,
                    warnings,
                ]
                if self.master.show_elapsed_time is True:
                    table_line += [str(round(linter.elapsed_time_s, 2)) + "s"]
                table_data += [table_line]
        # Output table in console
        logging.info("")
        for table_line in build_ascii_table(
            table_data,
            title="----SUMMARY",
            justify_columns={
                0: "left",
                1: "left",
                2: "left",
                3: "right",
                4: "right",
                5: "right",
                6: "right",
                7: "right",
            },
        ):
            logging.info(table_line)
        logging.info("")
        user_notifications = build_user_notifications(self.master)
        if user_notifications:
            for notice in user_notifications:
                logging.warning(blue(notice))
            logging.info("")
        if self.master.flavor_suggestions is not None:
            custom_flavor = build_custom_flavor_suggestion(self.master)
            custom_flavor_message = None
            if custom_flavor is not None:
                missing_linters_notice = custom_flavor["missing_linters_notice"]
                custom_flavor_message = (
                    blue(
                        "Your project could benefit from a custom flavor, "
                        + "which would allow you to run only the linters you need"
                        + (
                            ". "
                            if missing_linters_notice
                            else ", and thus improve runtime performances. "
                        )
                        + "(Skip this info by defining `FLAVOR_SUGGESTIONS: false`)\n"
                    )
                    + (
                        f"- {missing_linters_notice}\n"
                        if missing_linters_notice
                        else ""
                    )
                    + f"- Documentation: {custom_flavor['documentation']}\n"
                    + "- With a coding agent: install the MegaLinter agent plugin "
                    + f"({custom_flavor['agent_plugin_documentation']}), "
                    + f"then ask it: {custom_flavor['agent_prompt']}\n"
                    + "- Without an agent, in a dedicated repository whose name contains "
                    + f"megalinter-custom-flavor: `{custom_flavor['command']}`"
                )
            if len(self.master.flavor_suggestions) > 1:
                build_version = config.get(None, "BUILD_VERSION", DEFAULT_RELEASE)
                action_version = (
                    DEFAULT_RELEASE
                    if DEFAULT_RELEASE in build_version
                    else "beta" if build_version == "latest" else build_version
                )
                logging.warning(
                    blue(
                        "You could have same capabilities but better runtime performances"
                        " if you use a MegaLinter flavor:"
                    )
                )
                for suggestion in self.master.flavor_suggestions:
                    if "new_flavor_linter_names" in suggestion:
                        continue
                    action_path = (
                        f"{ML_REPO}/flavors/{suggestion['flavor']}@{action_version}"
                    )
                    flavor_msg = (
                        f"- [{suggestion['flavor']}] {action_path} ({suggestion['linters_number']} linters) "
                        f"{self.gh_url}/flavors/{suggestion['flavor']}/"
                    )
                    logging.warning(flavor_msg)
            if custom_flavor_message is not None:
                logging.warning(custom_flavor_message)
            logging.info("")
        if self.master.native_suggestion is not None:
            native_lines = build_native_suggestion_lines(self.master.native_suggestion)
            logging.warning(blue(native_lines[0]))
            for line in native_lines[1:]:
                logging.warning(line)
            logging.info("")
        # Info level, so that git hooks, which only display warnings, stay quiet
        star_message = build_star_message(self.master)
        if star_message is not None:
            logging.info(star_message)
            logging.info("")
