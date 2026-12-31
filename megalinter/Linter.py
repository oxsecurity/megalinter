#!/usr/bin/env
# flake8: noqa: E203
"""
Template class for custom linters: any linter class in /linters folder must inherit from this class
The following list of items can/must be overridden on custom linter local class:
- field descriptor_id (required) ex: "JAVASCRIPT"
- field name (optional) ex: "JAVASCRIPT_ES". If not set, language value is used
- field linter_name (required) ex: "eslint"
- field linter_url (required) ex: "https://eslint.org/"
- field test_folder (optional) ex: "docker". If not set, language.lowercase() value is used
- field config_file_name (optional) ex: ".eslintrc.yml". If not set, no default config file will be searched
- field file_extensions (optional) ex: [".js"]. At least file_extension or file_names_regex must be set
- field file_names_regex (optional) ex: ["Dockerfile(-.+)?"]. At least file_extension or file_names_regex must be set
- method build_lint_command (optional) : Return CLI command to lint a file with the related linter
                                         Default: linter_name + (if config_file(-c + config_file)) + config_file
- method build_version_command (optional): Returns CLI command to get the related linter version.
                                           Default: linter_name --version
- method build_extract_version_regex (optional): Returns RegEx to extract version from version command output
                                                 Default: "\\d+(\\.\\d+)+"

"""

import copy
import errno
import hashlib
import itertools
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
from time import perf_counter

import yaml
from megalinter import (
    config,
    linter_processes,
    pre_post_factory,
    remote_fetch,
    sarif_builder,
    utils,
    utils_sarif,
)
from megalinter.constants import DEFAULT_DOCKER_WORKSPACE_DIR
from megalinter.llm_advisor import LLMAdvisor
from megalinter.native import long_command
from megalinter.native import toolchain as native_toolchain
from megalinter.native.context import (
    cache_dir,
    find_git_bash,
    is_native_mode,
    megalinter_home,
)
from megalinter.native.results_cache import ResultsCache, is_results_cache_enabled

# Default maximum duration of a single linter command. Far above any legitimate
# single-linter runtime (the slowest project scanners take minutes), so false
# kills stay rare while a stalled linter (e.g. I/O stall on a bind-mounted
# workspace) fails in bounded time instead of hanging the whole run.
# Override per linter with <LINTER_KEY>_TIMEOUT_SECONDS, globally with
# LINTER_TIMEOUT_SECONDS, and disable with value 0
DEFAULT_LINTER_TIMEOUT_SECONDS = 300


# Linux caps a single argv entry at MAX_ARG_STRLEN (128 KiB). Half of it is
# kept as the budget for generated exclusion values, leaving room for the rest
# of the command line
MAX_PROJECT_EXCLUDE_ARG_BYTES = 64 * 1024

# Variables holding the GitHub token that tools send to the GitHub API
GITHUB_TOKEN_VARIABLES = ("GH_TOKEN", "GITHUB_TOKEN")
# Docker images: folder of the venv of each Python linter, created by .automation/build.py
VENVS_DIR = "/venvs"


class Linter:
    TEMPLATES_DIR = "/action/lib/.automation/"
    # Native mode (MegaLinter without Docker): toolchain of the installed linter
    native_toolchain = None
    # Prefix of a file holding arguments, one per line, that the tool reads (ex: @)
    cli_arguments_file_prefix = None
    # Windows: state of a list of files too long for the command line
    windows_launch_failed = False
    windows_batches: tuple[tuple[int, str], ...] = ()
    # Token variables removed from the linter environment when MegaLinter hides them
    hidden_token_variables: tuple[str, ...] = GITHUB_TOKEN_VARIABLES
    # Linter classes adding the excluded directories to the command by themselves,
    # without a descriptor property nor manage_excluded_directories_config
    adds_project_exclude_arguments = False
    # Set when a command is built without the excluded directories, as an argument or
    # a configuration of the user can not be combined with them
    project_exclude_forwarding_skipped = False
    # SARIF levels counted as errors when the linter fails
    cli_lint_errors_levels: tuple[str, ...] | list[str] = (sarif_builder.LEVEL_ERROR,)

    # Constructor: Initialize Linter instance with name and config variables
    def __init__(self, params=None, linter_config=None):
        self.linter_version_cache = None
        self.linter_help_cache = None
        self.processing_order = 0
        self.master = None
        self.request_id = None
        # Definition fields & default values: can be overridden at custom linter class level or in YML descriptors
        # Ex: JAVASCRIPT
        self.descriptor_id = (
            "Field 'descriptor_id' must be overridden at custom linter class level"
        )
        # If you have several linters for the same language,override with a different name.Ex: JAVASCRIPT_ES
        self.name = None
        self.disabled = False
        self.disabled_reason = None
        self.is_formatter = False
        self.is_sbom = False
        self.linter_name = "Field 'linter_name' must be overridden at custom linter class level"  # Ex: eslint
        self.linter_speed = 3
        self.can_output_sarif = False
        self.output_sarif = False
        # ex: https://eslint.org/
        self.linter_url = (
            "Field 'linter_url' must be overridden at custom linter class level"
        )
        self.linter_icon_png_url = None
        self.test_folder = None  # Override only if different from language.lowercase()
        self.test_format_fix_file_extensions = []
        self.test_format_fix_regex_exclude = None
        self.activation_rules = []
        self.activation_skip_reason = None
        self.test_variables = {}
        # Array of strings defining file extensions. Ex: ['.js','.cjs', '']
        self.file_extensions = []
        # Array of file name regular expressions. Ex: [Dockerfile(-.+)?]
        self.file_names_regex = []
        # Default name of the configuration file to use with the linter. Ex: '.eslintrc.js'
        self.config_file_name = None
        self.config_file_names = []
        self.final_config_file = None
        # Ignore file name and arg
        self.ignore_file_name = None
        self.cli_lint_ignore_arg_name = None
        self.final_ignore_file = None
        # Other
        self.files_separator = None
        self.files_sub_directory = None
        self.file_contains_regex = []
        self.file_contains_regex_extensions = []
        self.file_names_not_ends_with = []
        self.active_only_if_file_found = []
        self.active_only_in_git_repository = False
        self.lint_all_files = False
        self.lint_all_other_linters_files = False
        self.is_plugin = False
        self.pre_commands = None
        self.post_commands = None
        self.unsecured_env_variables = []
        self.ignore_for_flavor_suggestions = False
        # Maximum lint command duration in seconds, from <LINTER_KEY>_TIMEOUT_SECONDS
        # or LINTER_TIMEOUT_SECONDS config variables. None = no timeout (default)
        self.timeout_seconds = None
        self.timeout_config_var = None

        self.cli_lint_mode = "file"
        self.supported_cli_lint_modes = ["file"]
        self.cli_executable = []
        self.cli_executable_fix = []
        self.cli_executable_version = []
        self.cli_executable_help = []
        # Default arg name for configurations to use in linter CLI call
        self.cli_config_arg_name = "-c"
        self.cli_config_default_value = None
        self.cli_config_extra_args = (
            []
        )  # Extra arguments to send to cli when a config file is used
        self.cli_sarif_args = []
        self.sarif_output_file = None
        self.sarif_default_output_file = None
        # Findings read from the SARIF output (JSON report), None without SARIF
        self.sarif_findings = None
        # Actionable advice met while linting: [{"category": ..., "message": ...}]
        self.tips = []
        # Remote rules path of an untrusted repository, not used
        self.ignored_settings = []
        self.merged_sarif = None
        self.sarif_text_regex = None
        self.sarif_text_levels = {}
        self.sarif_text_default_level = sarif_builder.LEVEL_ERROR
        self.sarif_text_rule_id = None
        self.sarif_text_default_message = None
        self.sarif_unified_diff = False
        self.sarif_whole_output = False
        self.last_return_code = None
        self.no_config_if_fix = False
        self.cli_lint_extra_args = []  # Extra arguments to send to cli every time
        # Replaces DEFAULT_LINTER_TIMEOUT_SECONDS for a linter that needs more time
        self.cli_lint_timeout_seconds = DEFAULT_LINTER_TIMEOUT_SECONDS
        # Native mode: arguments enabling the linter's own cache ({{LINTER_CACHE_DIR}})
        self.cli_lint_cache_args = []
        # Native mode: the files linted without any problem are not linted again while
        # unchanged ({config_files: [...]}: files the linter finds by itself)
        self.native_results_cache = None
        # False only when no configuration of the repository can make the linter run code
        self.can_run_repository_code = True
        # Native mode: True when this run is the first one of the installed linter, which
        # is much slower than the next ones (fresh install being scanned and compiled)
        self.native_first_run = None
        self.cli_command_remove_args = (
            []
        )  # Arguments to remove in case fix argument is sent
        # Name of the cli argument to send in case of APPLY_FIXES required by user
        self.cli_lint_fix_arg_name = None
        self.cli_lint_fix_remove_args = (
            []
        )  # Arguments to remove in case fix argument is sent
        self.cli_lint_user_args = (
            []
        )  # Arguments from config, defined in <LINTER_KEY>_ARGUMENTS variable
        # Extra arguments to send to cli every time, just before file argument
        self.cli_lint_extra_args_after = []
        self.cli_lint_mode_file_extra_args_after = []
        self.cli_lint_mode_list_of_files_extra_args_after = []
        self.cli_lint_mode_project_extra_args_after = []
        # Regex matched against the linter config file: when found, the config
        # defines the paths to analyze and cli_lint_mode_project_extra_args_after
        # is not added, as it would override them (ex: phpcs <file>)
        self.cli_lint_mode_project_config_paths_regex = None
        # Workspace-relative .gitignored directories, set by MegaLinter when
        # IGNORE_GITIGNORED_FILES is active, forwarded with excluded directories.
        # The name ones can also be sent to tools matching them at any nesting
        # level, as no tracked directory shares their path suffix
        self.project_gitignored_directories = []
        self.project_gitignored_name_directories = []
        # Native CLI argument used to forward EXCLUDED_DIRECTORIES /
        # ADDITIONAL_EXCLUDED_DIRECTORIES to linters running in project mode
        self.cli_lint_mode_project_exclude_arg_name = None
        self.cli_lint_mode_project_exclude_arg_value = "{{DIR}}"
        self.cli_lint_mode_project_exclude_separator = None
        # Default values re-included when the linter's exclusion argument
        # replaces its built-in defaults (ex: bandit -x, devskim -g)
        self.cli_lint_mode_project_exclude_seed_values = []
        # Dotted key path (or list of alternative ones) of the user config file
        # setting that the exclusion argument REPLACES: its entries are
        # re-emitted first so they are preserved (ex: checkov skip-path, trivy
        # scan.skip-dirs, phplint exclude). TOML, JSON, INI and YAML configs are
        # read, and a * segment matches any key (ex: pylint "*.ignore")
        self.cli_lint_mode_project_exclude_config_key = None
        # Workspace config files also searched for the config key, for linters
        # discovering their configuration themselves (ex: djlint pyproject.toml)
        self.cli_lint_mode_project_exclude_config_files = []
        # User arguments that can not be combined with the forwarding: nothing
        # is forwarded when one of them is found (ex: v8r --no-ignore)
        self.cli_lint_mode_project_exclude_conflicting_args = []
        # Generated ignore file forwarding: argument receiving the generated
        # file, workspace files merged into it (first existing wins, or all of
        # them with merge_all_seeds), and workspace files re-passed through the
        # same argument (when the argument replaces their default discovery)
        self.cli_lint_mode_project_exclude_ignore_file_arg_name = None
        self.cli_lint_mode_project_exclude_ignore_file_seed_files = []
        self.cli_lint_mode_project_exclude_ignore_file_merge_all_seeds = False
        self.cli_lint_mode_project_exclude_ignore_file_pass_existing = []
        self.cli_lint_errors_count = None
        self.cli_lint_errors_regex = None
        self.cli_lint_warnings_count = None
        self.cli_lint_warnings_regex = None
        self.common_linter_errors = []
        # Default arg name for configurations to use in linter version call
        self.cli_version_arg_name = "--version"
        self.cli_version_extra_args = []  # Extra arguments to send to cli every time
        self.cli_help_arg_name = "-h"
        self.cli_help_extra_args = []  # Extra arguments to send to cli every time
        self.cli_help_extra_commands = []
        # If linter --help doesn't return 0 when it's in success, override. ex: 1
        self.help_command_return_code = 0
        self.version_extract_regex = r"\d+(\.\d+)+"
        # If linter --version doesn't return 0 when it's in success, override. ex: 1
        self.version_command_return_code = 0

        self.log_lines_pre: list[str] = []
        self.log_lines_post: list[str] = []

        self.report_folder = ""
        self.reporters = []
        self.lint_command_log: list[str] = []
        self.lint_command_env: dict[str, str] | None = None
        self.lint_cwd_log = ""
        self.native_toolchain = None

        # Initialize parameters
        default_params = {
            "default_linter_activation": False,
            "enable_descriptors": [],
            "enable_linters": [],
            "disable_descriptors": [],
            "disable_linters": [],
            "enable_errors_linters": [],
            "disable_errors_linters": [],
            "post_linter_status": True,
        }
        if params is None:
            params = default_params
        else:
            params = {**default_params, **params}

        # Initialize with configuration data. Lists and dicts are copied: the
        # definition of a shared linter (extends) is the same object for all the
        # linters extending it, and linter classes can extend them in place
        for key, value in linter_config.items():
            if isinstance(value, (list, dict)):
                value = copy.copy(value)
            self.__setattr__(key, value)
        self.descriptor_cli_lint_mode = self.cli_lint_mode
        if "request_id" in params:
            self.request_id = params["request_id"]
        elif self.master is not None:
            self.request_id: str = self.master.request_id
        elif "master" in params:
            self.request_id: str = params["master"].request_id
        else:
            raise Exception("Missing megalinter request_id")

        self.is_active = (
            False
            if "default_linter_activation" not in params
            else params["default_linter_activation"]
        )
        # Disable errors
        self.disable_errors_if_less_than = None
        self.disable_errors = (
            True
            if self.is_formatter is True
            and not config.get(self.request_id, "FORMATTERS_DISABLE_ERRORS", "true")
            == "false"
            else (
                True
                if config.get(self.request_id, "DISABLE_ERRORS", "false") == "true"
                else False
            )
        )
        # Name
        if self.name is None:
            self.name = (
                self.descriptor_id + "_" + self.linter_name.upper().replace("-", "_")
            )
        # Sarif enablement
        self.output_sarif = (
            params["output_sarif"]
            if "output_sarif" in params and self.can_output_sarif is True
            else self.output_sarif
        )
        if self.output_sarif is True:
            # Disable SARIF if linter not in specified linter list
            sarif_enabled_linters = config.get_list(
                self.request_id, "SARIF_REPORTER_LINTERS", None
            )
            if (
                sarif_enabled_linters is not None
                and self.name not in sarif_enabled_linters
            ):
                self.output_sarif = False
        # Use linter_name if the descriptor does not force another executable
        if len(self.cli_executable) == 0:
            self.cli_executable = [self.linter_name]
        else:
            self.cli_executable = [self.cli_executable]
        # Override default executable
        if config.exists(self.request_id, self.name + "_CLI_EXECUTABLE"):
            self.cli_executable = config.get_list(
                self.request_id, self.name + "_CLI_EXECUTABLE"
            )
        if len(self.cli_executable_fix) == 0:
            self.cli_executable_fix = [*self.cli_executable]
        else:
            self.cli_executable_fix = [self.cli_executable_fix]
        if len(self.cli_executable_version) == 0:
            self.cli_executable_version = [*self.cli_executable]
        else:
            self.cli_executable_version = [self.cli_executable_version]
        if len(self.cli_executable_help) == 0:
            self.cli_executable_help = [*self.cli_executable]
        else:
            self.cli_executable_help = [self.cli_executable_help]
        if self.test_folder is None:
            self.test_folder = self.descriptor_id.lower()

        # Apply linter customization via config settings:
        self.file_extensions = config.get_list(
            self.request_id, self.name + "_FILE_EXTENSIONS", self.file_extensions
        )
        self.file_names_regex = config.get_list(
            self.request_id, self.name + "_FILE_NAMES_REGEX", self.file_names_regex
        )

        self.manage_activation(params)

        if self.is_active is True:
            self.show_elapsed_time = params.get("show_elapsed_time", False)

            self.manage_apply_fixes(params)

            # Disable lint_all_other_linters_files=true if we are in a standalone linter docker image,
            # because there are no other linters. Lint all files instead of none when the
            # descriptor defines no file_extensions (e.g. SPELL_CSPELL)
            if (
                self.lint_all_other_linters_files is True
                and config.get(self.request_id, "SINGLE_LINTER", "") != ""
            ):
                self.lint_all_other_linters_files = False
                if len(self.file_extensions) == 0:
                    self.file_extensions = ["*"]

            # Config items
            self.linter_rules_path = (
                params["linter_rules_path"] if "linter_rules_path" in params else "."
            )
            self.default_rules_location = (
                params["default_rules_location"]
                if "default_rules_location" in params
                else "."
            )
            self.workspace = params["workspace"] if "workspace" in params else "."
            self.github_workspace = (
                params["github_workspace"] if "github_workspace" in params else "."
            )
            self.config_file = None
            self.config_file_label = None
            self.config_file_error = None
            self.ignore_file = None
            self.ignore_file_label = None
            self.ignore_file_error = None
            self.filter_regex_include = None
            self.filter_regex_exclude_descriptor = None
            self.filter_regex_exclude_linter = None
            self.post_linter_status = (
                params["post_linter_status"]
                if "post_linter_status" in params
                else False
            )
            self.github_api_url = (
                params["github_api_url"] if "github_api_url" in params else None
            )

            self.report_types = (
                params["report_types"] if "report_types" in params else []
            )
            self.report_folder = (
                params["report_folder"] if "report_folder" in params else ""
            )

            self.load_config_vars(params)

            # Manage sub-directory filter if defined
            if self.files_sub_directory is not None:
                self.files_sub_directory = config.get(
                    self.request_id,
                    f"{self.descriptor_id}_DIRECTORY",
                    self.files_sub_directory,
                )
                if self.files_sub_directory == "any":
                    logging.info(
                        f'[Activation] {self.name} skip check of directory as value set to "any"'
                    )
                elif not os.path.isdir(
                    self.workspace + os.path.sep + self.files_sub_directory
                ):
                    self.is_active = False
                    logging.info(
                        f"[Activation] {self.name} has been set inactive, as subdirectory has not been found:"
                        f' {self.files_sub_directory} (set value "any" to always activate)'
                    )

            # Some linters require a file to be existing, else they're deactivated ( ex: .editorconfig )
            if len(self.active_only_if_file_found) > 0:
                is_found = False
                for file_to_check in self.active_only_if_file_found:
                    found_file = None
                    prop = None
                    if ":" in file_to_check:
                        file_to_check, prop = file_to_check.split(":")
                    if os.path.isfile(f"{self.workspace}{os.path.sep}{file_to_check}"):
                        found_file = f"{self.workspace}{os.path.sep}{file_to_check}"
                    elif os.path.isfile(
                        self.linter_rules_path + os.path.sep + file_to_check
                    ):
                        found_file = (
                            self.linter_rules_path + os.path.sep + file_to_check
                        )
                    elif os.path.isfile(
                        f"{self.workspace}{os.path.sep}{self.linter_rules_path}{os.path.sep}{file_to_check}"
                    ):
                        found_file = (
                            f"{self.workspace}{os.path.sep}{self.linter_rules_path}"
                            + f"{os.path.sep}{file_to_check}"
                        )
                    # in user repo ./config folder (https://dot-config.github.io)
                    elif os.path.isfile(
                        f"{self.workspace}{os.path.sep}.config{os.path.sep}{file_to_check}"
                    ):
                        found_file = (
                            f"{self.workspace}{os.path.sep}.config"
                            + f"{os.path.sep}{file_to_check}"
                        )
                    elif os.path.isfile(
                        f"{self.workspace}{os.path.sep}{self.files_sub_directory}{os.path.sep}{file_to_check}"
                    ):
                        found_file = (
                            f"{self.workspace}{os.path.sep}{self.files_sub_directory}"
                            + f"{os.path.sep}{file_to_check}"
                        )
                    # filename case
                    if found_file is not None and prop is None:
                        is_found = True
                        break
                    # filename + prop case
                    if found_file is not None and prop is not None:
                        if self.is_property_in_json_file(found_file, prop):
                            is_found = True
                            break
                if is_found is False:
                    self.is_active = False
                    logging.info(
                        f"[Activation] {self.name} has been set inactive, as none of these files has been found:"
                        f" {str(self.active_only_if_file_found)}"
                    )

            # Some linters read the git index: without a repository, they only fail
            if (
                self.active_only_in_git_repository is True
                and self.is_active is True
                and not utils.is_in_git_repository(self.workspace)
            ):
                self.is_active = False
                logging.info(
                    f"[Activation] {self.name} has been set inactive, as the workspace "
                    "is not in a git repository"
                )

            # Load MegaLinter reporters
            self.load_reporters()

            # Runtime items
            self.files = []
            self.try_fix = False
            self.output_incomplete = False
            self.status = "success"
            self.stdout = None
            self.stdout_human = None
            self.return_code = 0
            self.number_errors = 0
            self.total_number_errors = 0
            self.total_number_warnings = 0
            self.number_fixed = 0
            self.files_lint_results = []
            self.start_perf = None
            self.elapsed_time_s = 0
            self.remote_config_file_to_delete = None
            self.remote_ignore_file_to_delete = None
            self.llm_suggestion = None  # Store LLM advisor suggestions

    # Enable or disable linter
    def manage_activation(self, params):
        strategies = {
            "ENABLE": False,
            "ENABLE_LINTERS": False,
            "DISABLE": False,
            "DISABLE_LINTERS": False,
            "VALIDATE": False,
            "VALIDATE_LINTERS": False,
        }

        # Default value is false in case ENABLE variables are used
        # See megalinter/MegaLinter.py, manage_default_linter_activation() function
        # for params["default_linter_activation"]
        self.is_active = params["default_linter_activation"]
        # When a linter is listed in both ENABLE_LINTERS and DISABLE_LINTERS,
        # ENABLE_LINTERS wins by default. Setting ENABLE_DISABLE_LINTERS_PRIORITY
        # to DISABLE lets DISABLE_LINTERS override ENABLE_LINTERS instead, so an
        # inherited (e.g. EXTENDS) ENABLE_LINTERS list can be trimmed locally.
        disable_priority = (
            params.get("enable_disable_linters_priority", "ENABLE") == "DISABLE"
        )
        in_enable_linters = self.name in params["enable_linters"]
        in_disable_linters = self.name in params["disable_linters"]
        # Activate or not the linter
        if in_enable_linters and not (in_disable_linters and disable_priority):
            self.is_active = True
            strategies["ENABLE_LINTERS"] = True
        elif in_disable_linters:
            self.is_active = False
            strategies["DISABLE_LINTERS"] = True
        elif self.descriptor_id in params["disable_descriptors"]:
            self.is_active = False
            strategies["DISABLE"] = True
        elif self.descriptor_id in params["enable_descriptors"]:
            self.is_active = True
            strategies["ENABLE"] = True
        elif (
            config.exists(self.request_id, "VALIDATE_" + self.name)
            and config.get(self.request_id, "VALIDATE_" + self.name) == "false"
        ):
            self.is_active = False
            strategies["VALIDATE_LINTERS"] = True
        elif (
            config.exists(self.request_id, "VALIDATE_" + self.descriptor_id)
            and config.get(self.request_id, "VALIDATE_" + self.descriptor_id) == "false"
        ):
            self.is_active = False
            strategies["VALIDATE"] = True
        elif (
            config.exists(self.request_id, "VALIDATE_" + self.name)
            and config.get(self.request_id, "VALIDATE_" + self.name) == "true"
        ):
            self.is_active = True
            strategies["VALIDATE_LINTERS"] = True
        elif (
            config.exists(self.request_id, "VALIDATE_" + self.descriptor_id)
            and config.get(self.request_id, "VALIDATE_" + self.descriptor_id) == "true"
        ):
            self.is_active = True
            strategies["VALIDATE"] = True
        # check activation rules
        if self.is_active is True and len(self.activation_rules) > 0:
            self.is_active, self.activation_skip_reason = utils.check_activation_rules(
                self.activation_rules, self
            )

        strategiesUsed = format(
            ", ".join("{0}".format(k) for k, v in strategies.items() if v)
        )

        if not strategiesUsed:
            strategiesUsed = "default"

        if self.is_active:
            logging.debug(
                f"[Activation] + {self.name} ({self.descriptor_id}) was activated by {strategiesUsed} strategies"
            )
        else:
            logging.debug(
                f"[Activation] - {self.name} ({self.descriptor_id}) was not activated by {strategiesUsed} strategies"
            )

    # Manage apply fixes flag on linter
    def manage_apply_fixes(self, params):
        self.apply_fixes = False

        param_apply_fixes = params.get("apply_fixes", "none")

        # APPLY_FIXES is "all"
        if param_apply_fixes == "all" or (
            isinstance(param_apply_fixes, bool) and param_apply_fixes is True
        ):
            self.apply_fixes = True
        # APPLY_FIXES is a comma-separated list in a single string
        elif (
            param_apply_fixes != "none"
            and isinstance(param_apply_fixes, str)
            and self.name in param_apply_fixes.split(",")
        ):
            self.apply_fixes = True
        # APPLY_FIXES is a list of strings
        elif (
            param_apply_fixes != "none"
            and isinstance(param_apply_fixes, list)
            and (self.name in param_apply_fixes or param_apply_fixes[0] == "all")
        ):
            self.apply_fixes = True
        else:
            self.apply_fixes = False

        # Check that the linter is configured to be able to apply fixes
        if self.apply_fixes is True and (
            self.cli_lint_fix_arg_name is not None
            or len(self.cli_lint_fix_remove_args) > 0
            or str(self.cli_executable_fix) != str(self.cli_executable)
        ):
            logging.debug(
                f"[Apply Fixes] is enabled for + {self.name} ({self.descriptor_id})"
            )
        elif self.apply_fixes is True:
            self.apply_fixes = False
            logging.debug(
                f"[Apply Fixes] cannot be enabled for {self.name} (descriptor has no fix options configured)"
            )
        else:
            logging.debug(
                f"[Apply Fixes] is disabled for + {self.name} ({self.descriptor_id})"
            )

    # Manage configuration variables
    # Return True if the given cli_lint_mode is supported by this linter.
    # When supported_cli_lint_modes is declared in the descriptor, it is the
    # source of truth; otherwise fall back to the single descriptor lint mode.
    def is_cli_lint_mode_supported(self, mode):
        if len(self.supported_cli_lint_modes) > 0:
            return mode in self.supported_cli_lint_modes
        return self.descriptor_cli_lint_mode == mode

    def fetch_remote_rules_file(self, file_name, file_kind):
        remote_file = self.linter_rules_path + file_name
        local_file = self.workspace + os.path.sep + file_name
        fallback = f" fallback to repository config or MegaLinter default {file_kind}"
        if config.native_repo_untrusted() and not self.rules_path_from_environment():
            config.add_ignored_setting(
                self.ignored_settings,
                next(
                    (
                        variable
                        for variable in self.rules_path_variables()
                        if config.exists(self.request_id, variable)
                    ),
                    "LINTER_RULES_PATH",
                ),
                self.linter_rules_path,
            )
            return (
                None,
                None,
                "[native] Remote rules path "
                f"{config.hide_url_credentials(remote_file)} ignored: trust the "
                "repository with --trust-repo-commands (or "
                f"NATIVE_TRUST_REPO_COMMANDS=true in the environment) to use it\n{fallback}",
            )
        existing_before = os.path.isfile(local_file)
        try:
            remote_fetch.fetch_to_file(
                remote_file,
                local_file,
                config.private_hosts_allowed(),
            )
        except Exception as e:
            return None, None, f"Unable to fetch {remote_file}\n{str(e)}\n{fallback}"
        return remote_file, None if existing_before else local_file, None

    # In untrusted native mode, only a remote rules path declared by the analyzed
    # repository is ignored: the environment of the user is trusted
    def rules_path_from_environment(self):
        rules_path = self.linter_rules_path.rstrip("/")
        return any(
            os.environ.get(variable, "").rstrip("/") == rules_path
            for variable in self.rules_path_variables()
        )

    # By priority
    def rules_path_variables(self):
        return (
            self.name + "_RULES_PATH",
            self.descriptor_id + "_RULES_PATH",
            "LINTER_RULES_PATH",
        )

    # An analyzed repository that is not trusted chooses only its own files: a linter shows, and
    # the reports contain, a part of the configuration file it reads
    def can_use_repository_file(self, path, option):
        if (
            config.repository_commands_allowed()
            or config.is_inside_repository(path, self.workspace)
            # Files of MegaLinter
            or config.is_inside_folder(path, self.default_rules_location)
            or (option is not None and option in os.environ)
            or (
                self.rules_path_from_environment()
                and os.path.abspath(path).startswith(
                    os.path.abspath(self.linter_rules_path) + os.path.sep
                )
            )
        ):
            return True
        logging.warning(
            f"[native] {self.name}: {path} ignored, as it is outside of the repository. Set "
            "LINTER_RULES_PATH in the environment, or trust the repository with "
            "--trust-repo-commands, to use it"
        )
        return False

    # Rules path as the user wrote it: relative to the repository when inside it
    def describe_rules_path(self):
        rules_path = os.path.abspath(self.linter_rules_path)
        workspace = os.path.abspath(self.workspace)
        if os.path.normcase(rules_path).startswith(
            os.path.normcase(workspace + os.path.sep)
        ):
            return rules_path[len(workspace) + 1 :].replace(os.path.sep, "/")
        return self.linter_rules_path

    def load_config_vars(self, params):
        _sentinel = object()
        # Prefer linter settings to descriptor settings within each option name.
        # The legacy _FILE_NAME options remain available after _CONFIG_FILE.
        config_name_overridden = False
        config_name_option = None
        for option in (
            self.name + "_CONFIG_FILE",
            self.descriptor_id + "_CONFIG_FILE",
            self.name + "_FILE_NAME",
            self.descriptor_id + "_FILE_NAME",
        ):
            value = config.get(self.request_id, option, _sentinel)
            if value is not _sentinel:
                self.config_file_name = value
                self.update_active_if_file_found()
                config_name_overridden = True
                config_name_option = option
                break
        # Ignore file name: try first NAME + _FILE_NAME, then LANGUAGE + _FILE_NAME
        if self.cli_lint_ignore_arg_name is not None:
            _val = config.get(self.request_id, self.name + "_IGNORE_FILE", _sentinel)
            if _val is not _sentinel:
                self.ignore_file_name = _val
            else:
                _val = config.get(
                    self.request_id, self.descriptor_id + "_IGNORE_FILE", _sentinel
                )
                if _val is not _sentinel:
                    self.ignore_file_name = _val
        # Linter rules path: try first NAME + _RULE_PATH, then LANGUAGE + _RULE_PATH
        _val = config.get(self.request_id, self.name + "_RULES_PATH", _sentinel)
        if _val is not _sentinel:
            self.linter_rules_path = _val
        else:
            _val = config.get(
                self.request_id, self.descriptor_id + "_RULES_PATH", _sentinel
            )
            if _val is not _sentinel:
                self.linter_rules_path = _val
        # Linter config file:
        # 0: LINTER_DEFAULT set in user config: let the linter find it, don't reference it in cli arguments
        # 1: http rules path: fetch remove file and copy it locally (then delete it after linting)
        # 2: repo + config_file_name
        # 3: linter_rules_path + config_file_name
        # 4: workspace root + linter_rules_path + config_file_name
        # 5: workspace root + .config + config_file_name (https://dot-config.github.io)
        # 6: directories 2 to 5 + the other config_file_names of the descriptor
        # 7: mega-linter default rules path + config_file_name
        if (
            self.config_file_name is not None
            and self.config_file_name != "LINTER_DEFAULT"
        ):
            if self.linter_rules_path.startswith("http"):
                if not self.linter_rules_path.endswith("/"):
                    self.linter_rules_path += "/"
                (
                    fetched_label,
                    self.remote_config_file_to_delete,
                    self.config_file_error,
                ) = self.fetch_remote_rules_file(self.config_file_name, "config")
                if fetched_label is not None:
                    self.config_file_label = fetched_label
            local_directories = (
                self.workspace,
                self.linter_rules_path,
                self.workspace + os.path.sep + self.linter_rules_path,
                self.workspace + os.path.sep + ".config",
            )
            # config_file_name is searched in every directory first, so that
            # adding config_file_names never changes the file of a repository
            # where it was found before. A fetched remote config wins over them.
            other_names = []
            if (
                self.config_file_names
                and not config_name_overridden
                and self.config_file_label is None
            ):
                other_names = [
                    name
                    for name in self.config_file_names
                    if name != self.config_file_name
                ]
            config_candidates = itertools.chain(
                (
                    directory + os.path.sep + self.config_file_name
                    for directory in local_directories
                ),
                (
                    directory + os.path.sep + name
                    for directory in local_directories
                    for name in other_names
                ),
            )
            self.config_file = next(
                (
                    path
                    for path in config_candidates
                    if os.path.isfile(path)
                    and self.can_use_repository_file(path, config_name_option)
                ),
                None,
            )
            if self.config_file is None:
                # The bundled configuration has a single name, with an
                # optional variant for native installs.
                native_path = os.path.join(
                    self.default_rules_location, "native", self.config_file_name
                )
                default_path = (
                    self.default_rules_location + os.path.sep + self.config_file_name
                )
                if is_native_mode(self.request_id) and os.path.isfile(native_path):
                    self.config_file = native_path
                elif os.path.isfile(default_path):
                    self.config_file = default_path
                # The name is chosen by the repository: it can contain "../"
                if self.config_file is not None and not self.can_use_repository_file(
                    self.config_file, config_name_option
                ):
                    self.config_file = None
            # A configuration file named by the user but found nowhere would be
            # silently ignored: the linter would run with its own defaults
            if (
                self.config_file is None
                and config_name_overridden
                and not self.linter_rules_path.startswith("http")
            ):
                self.config_file_error = (
                    f"{config_name_option} is set to {self.config_file_name}, but this "
                    "file was found neither at the root of the repository, nor in "
                    f"{self.describe_rules_path()}, nor in .config: "
                    f"{self.linter_name} runs with its own default configuration. "
                    f"Commit the file or fix the value of {config_name_option}."
                )
            # Make config file path absolute if not located in workspace
            if self.config_file is not None and not os.path.isfile(
                self.workspace + os.path.sep + self.config_file
            ):
                self.config_file = os.path.abspath(self.config_file)
            # Set config file label if not set by remote rule
            if self.config_file is not None and self.config_file_label is None:
                self.config_file_label = self.config_file.replace(
                    DEFAULT_DOCKER_WORKSPACE_DIR, ""
                ).replace(self.TEMPLATES_DIR, "")

        # Linter ignore file:
        # 0: LINTER_DEFAULT set in user config: let the linter find it, don't reference it in cli arguments
        # 1: http rules path: fetch remove file and copy it locally (then delete it after linting)
        # 2: repo + ignore_file_name
        # 3: linter_rules_path + ignore_file_name
        # 4: workspace root + linter_rules_path + ignore_file_name
        # 5: workspace root + .config + ignore_file_name (https://dot-config.github.io)
        # 6: mega-linter default rules path + ignore_file_name
        if (
            self.ignore_file_name is not None
            and self.ignore_file_name != "LINTER_DEFAULT"
        ):
            if self.linter_rules_path.startswith("http"):
                if not self.linter_rules_path.endswith("/"):
                    self.linter_rules_path += "/"
                (
                    fetched_label,
                    self.remote_ignore_file_to_delete,
                    self.ignore_file_error,
                ) = self.fetch_remote_rules_file(self.ignore_file_name, "ignore file")
                if fetched_label is not None:
                    self.ignore_file_label = fetched_label
            # in repo root (already here or fetched by code above)
            if os.path.isfile(self.workspace + os.path.sep + self.ignore_file_name):
                self.ignore_file = self.workspace + os.path.sep + self.ignore_file_name
            # in user repo ./github/linters folder
            elif os.path.isfile(
                self.linter_rules_path + os.path.sep + self.ignore_file_name
            ):
                self.ignore_file = (
                    self.linter_rules_path + os.path.sep + self.ignore_file_name
                )
            # in workspace root
            elif os.path.isfile(
                self.workspace
                + os.path.sep
                + self.linter_rules_path
                + os.path.sep
                + self.ignore_file_name
            ):
                self.ignore_file = (
                    self.workspace
                    + os.path.sep
                    + self.linter_rules_path
                    + os.path.sep
                    + self.ignore_file_name
                )
            # in user repo ./config folder (https://dot-config.github.io)
            elif os.path.isfile(
                self.workspace
                + os.path.sep
                + ".config"
                + os.path.sep
                + self.ignore_file_name
            ):
                self.ignore_file = (
                    self.workspace
                    + os.path.sep
                    + ".config"
                    + os.path.sep
                    + self.ignore_file_name
                )
            # in user repo directory provided in <Linter>RULES_PATH or LINTER_RULES_PATH
            elif os.path.isfile(
                self.default_rules_location + os.path.sep + self.ignore_file_name
            ):
                self.ignore_file = (
                    self.default_rules_location + os.path.sep + self.ignore_file_name
                )
            if self.ignore_file is not None and not self.can_use_repository_file(
                self.ignore_file, self.name + "_IGNORE_FILE"
            ):
                self.ignore_file = None
            # Set ignore file label if not set by remote rule
            if self.ignore_file is not None and self.ignore_file_label is None:
                self.ignore_file_label = self.ignore_file.replace(
                    DEFAULT_DOCKER_WORKSPACE_DIR, ""
                ).replace(self.TEMPLATES_DIR, "")

        # User override of cli_lint_mode: only accept a mode the linter declares
        # as supported (supported_cli_lint_modes), otherwise fail fast with an
        # actionable error listing the modes that are actually available.
        if config.exists(self.request_id, self.name + "_CLI_LINT_MODE"):
            cli_lint_mode_config = config.get(
                self.request_id, self.name + "_CLI_LINT_MODE"
            )
            if not self.is_cli_lint_mode_supported(cli_lint_mode_config):
                supported_modes = (
                    self.supported_cli_lint_modes
                    if len(self.supported_cli_lint_modes) > 0
                    else [self.descriptor_cli_lint_mode]
                )
                raise config.ConfigurationError(
                    f"[Configuration] {self.name}_CLI_LINT_MODE is set to "
                    f"'{cli_lint_mode_config}', which is not supported by {self.name}. "
                    f"Supported lint mode(s): {', '.join(supported_modes)}"
                )
            self.cli_lint_mode = cli_lint_mode_config

        # Include regex :try first NAME + _FILTER_REGEX_INCLUDE, then LANGUAGE + _FILTER_REGEX_INCLUDE
        if config.exists(self.request_id, self.name + "_FILTER_REGEX_INCLUDE"):
            self.filter_regex_include = utils.get_regex_filter(
                self.request_id, self.name + "_FILTER_REGEX_INCLUDE"
            )
        elif config.exists(
            self.request_id, self.descriptor_id + "_FILTER_REGEX_INCLUDE"
        ):
            self.filter_regex_include = utils.get_regex_filter(
                self.request_id, self.descriptor_id + "_FILTER_REGEX_INCLUDE"
            )

        # User arguments from config
        if (
            config.get(self.request_id, self.name + "_COMMAND_REMOVE_ARGUMENTS", "")
            != ""
        ):
            self.cli_command_remove_args = config.get_list_args(
                self.request_id, self.name + "_COMMAND_REMOVE_ARGUMENTS"
            )

        # User remove arguments from config
        if config.get(self.request_id, self.name + "_ARGUMENTS", "") != "":
            self.cli_lint_user_args = config.get_list_args(
                self.request_id, self.name + "_ARGUMENTS"
            )
        # Get PRE_COMMANDS overridden by user
        if config.get(self.request_id, self.name + "_PRE_COMMANDS", "") != "":
            self.pre_commands = config.get_list(
                self.request_id, self.name + "_PRE_COMMANDS"
            )

        # Get POST_COMMANDS overridden by user
        if config.get(self.request_id, self.name + "_POST_COMMANDS", "") != "":
            self.post_commands = config.get_list(
                self.request_id, self.name + "_POST_COMMANDS"
            )

        # Get secured variables allow list
        if config.exists(self.request_id, self.name + "_UNSECURED_ENV_VARIABLES"):
            self.unsecured_env_variables = config.get_list(
                self.request_id, self.name + "_UNSECURED_ENV_VARIABLES"
            )

        # Lint command timeout: NAME + _TIMEOUT_SECONDS, then LINTER_TIMEOUT_SECONDS
        self.load_timeout_config()

        # Disable errors for this linter NAME + _DISABLE_ERRORS, then LANGUAGE + _DISABLE_ERRORS
        if config.get(self.request_id, self.name + "_DISABLE_ERRORS_IF_LESS_THAN"):
            self.disable_errors_if_less_than = config.get_int(
                self.request_id, self.name + "_DISABLE_ERRORS_IF_LESS_THAN"
            )
        if self.disable_errors_if_less_than is not None:
            self.disable_errors = False
        elif self.name in params["disable_errors_linters"]:
            self.disable_errors = True
        elif (
            "enable_errors_linters" in params
            and len(params["enable_errors_linters"]) > 0
            and self.name in params["enable_errors_linters"]
        ):
            self.disable_errors = False
        elif (
            "enable_errors_linters" in params
            and len(params["enable_errors_linters"]) > 0
            and self.name not in params["enable_errors_linters"]
        ):
            self.disable_errors = True
        elif config.get(self.request_id, self.name + "_DISABLE_ERRORS", "") == "false":
            self.disable_errors = False
        elif config.get(self.request_id, self.name + "_DISABLE_ERRORS", "") == "true":
            self.disable_errors = True
        elif (
            config.get(self.request_id, self.descriptor_id + "_DISABLE_ERRORS", "")
            == "false"
        ):
            self.disable_errors = False
        elif (
            config.get(self.request_id, self.descriptor_id + "_DISABLE_ERRORS", "")
            == "true"
        ):
            self.disable_errors = True
        # Exclude regex: descriptor level
        if config.exists(self.request_id, self.descriptor_id + "_FILTER_REGEX_EXCLUDE"):
            self.filter_regex_exclude_descriptor = utils.get_regex_filter(
                self.request_id, self.descriptor_id + "_FILTER_REGEX_EXCLUDE"
            )
        # Exclude regex: linter level
        if config.exists(self.request_id, self.name + "_FILTER_REGEX_EXCLUDE"):
            self.filter_regex_exclude_linter = utils.get_regex_filter(
                self.request_id, self.name + "_FILTER_REGEX_EXCLUDE"
            )

    # Resolve the maximum lint command duration from <LINTER_KEY>_TIMEOUT_SECONDS,
    # falling back to the global LINTER_TIMEOUT_SECONDS, then to
    # cli_lint_timeout_seconds of the descriptor (300 when not declared). An explicit 0 disables the timeout
    # entirely (for repositories that legitimately need very long linter runs).
    # An invalid value (not a positive integer or 0) is ignored with a warning,
    # and the next variable in the list is tried
    def load_timeout_config(self):
        for timeout_var in [self.name + "_TIMEOUT_SECONDS", "LINTER_TIMEOUT_SECONDS"]:
            if not config.exists(self.request_id, timeout_var):
                continue
            timeout_raw = config.get(self.request_id, timeout_var)
            try:
                timeout_value = int(str(timeout_raw).strip())
            except (TypeError, ValueError):
                timeout_value = None
            if timeout_value is None or timeout_value < 0:
                logging.warning(
                    f"[Config] Invalid {timeout_var} value [{timeout_raw}]:"
                    " it must be a positive integer number of seconds,"
                    " or 0 to disable the timeout. Value ignored."
                )
                continue
            if timeout_value == 0:
                # Explicit opt-out: no timeout for this linter
                self.timeout_seconds = None
            else:
                self.timeout_seconds = timeout_value
            self.timeout_config_var = timeout_var
            return
        self.timeout_seconds = self.cli_lint_timeout_seconds
        self.timeout_config_var = (
            "LINTER_TIMEOUT_SECONDS (default)"
            if self.timeout_seconds == DEFAULT_LINTER_TIMEOUT_SECONDS
            else f"{self.name}_TIMEOUT_SECONDS (default)"
        )

    # If linter is activated only if some file is found, and config file has been overridden
    # ->  add it to the files to check
    def update_active_if_file_found(self):
        if (
            len(self.active_only_if_file_found) > 0
            and self.config_file_name not in self.active_only_if_file_found
        ):
            self.active_only_if_file_found.append(self.config_file_name)

    # Check if a JSON file contains a property at its root. Comments and trailing
    # commas are accepted. A file that can not be read must not stop the whole run:
    # the property is considered as not found
    def is_property_in_json_file(self, json_file: str, prop: str) -> bool:
        try:
            with open(json_file, "r", encoding="utf-8") as file:
                content = utils.parse_jsonc(file.read())
        except (OSError, ValueError) as e:
            logging.warning(
                f"[Activation] {self.name}: unable to read {json_file},"
                f" property {prop} is considered as not found: {e}"
            )
            return False
        return isinstance(content, dict) and prop in content

    # Processes the linter
    def run(
        self,
        run_commands_before_linters=None,
        run_commands_after_linters=None,
        skip_console_reporter=False,
    ):
        self.start_perf = perf_counter()

        # Pre-compute subprocess environment once per linter run to avoid
        # rebuilding secured-variable regexes on every file
        self._cached_subprocess_env = self.linter_environment(
            {
                **config.build_env(self.request_id, True, self.unsecured_env_variables),
                "FORCE_COLOR": "0",
            }
        )

        # Initialize linter reports
        for reporter in self.reporters:
            reporter.initialize()

        # Apply actions defined on Linter class if defined
        self.before_lint_files()

        # Run commands defined in descriptor, or overridden by user in configuration
        pre_post_factory.run_linter_pre_commands(
            self.master, self, run_commands_before_linters
        )

        first_run_marker = self.native_first_run_marker()
        if first_run_marker is not None:
            self.native_first_run = not os.path.isfile(first_run_marker)

        # Native mode: the files unchanged since they were linted without any problem
        # are not linted again
        results_cache = None
        all_files = self.files
        if is_results_cache_enabled(self):
            results_cache = ResultsCache(self)
            self.files = results_cache.select_files_to_lint(all_files)

        # Results of the previous run: they would be taken for the ones of this run when the
        # linter has nothing to lint, or writes no SARIF by itself
        if self.output_sarif is True:
            self.remove_file(self.get_sarif_output_file())

        # Lint each file one by one
        if self.cli_lint_mode == "file":
            index = 0
            for file in self.files:
                file_status = "success"
                index = index + 1
                return_code, stdout = self.process_linter(file)
                file_errors_number = 0
                file_warnings_number = 0
                file_warnings_number = self.get_total_number_warnings(stdout)
                self.total_number_warnings += file_warnings_number
                if (
                    results_cache is not None
                    and return_code == 0
                    and file_warnings_number == 0
                ):
                    results_cache.record_successful_run([file], stdout)
                if return_code != 0:
                    file_status = "error"
                    self.status = "warning" if self.disable_errors is True else "error"
                    self.return_code = (
                        self.return_code if self.disable_errors is True else 1
                    )
                    self.number_errors += 1
                    # Calls external functions to count the number of warnings and errors
                    file_errors_number = self.get_total_number_errors(stdout)

                    self.total_number_errors += file_errors_number
                self.update_files_lint_results(
                    [file],
                    return_code,
                    file_status,
                    stdout,
                    file_errors_number,
                    file_warnings_number,
                )
        elif self.cli_lint_mode == "list_of_files" and len(self.files) == 0:
            # Nothing to lint: appending an empty list of files to the command
            # line builds an invalid command (ex: "checkov --file" with no value
            # after it), and the linter would fail on its own arguments instead
            # of reporting a lint result
            if results_cache is None or len(results_cache.unchanged_files) == 0:
                logging.info(
                    f"{self.name} has no file to lint, so its command has not been run"
                )
        else:
            # Lint all workspace in one command
            return_code, stdout = self.process_linter()
            self.stdout = stdout
            if self.cli_lint_mode == "project":
                self.log_ignored_file_filters()
            # Count warnings regardless of return code
            self.total_number_warnings += sum(
                self.get_total_number_warnings(output)
                for output in self.outputs_to_count(stdout)
            )
            if return_code != 0:
                self.status = "warning" if self.disable_errors is True else "error"
                self.return_code = 0 if self.disable_errors is True else 1
                self.number_errors += 1
                self.total_number_errors += sum(
                    self.get_total_number_errors(output)
                    for output in self.outputs_to_count(stdout, only_failed=True)
                )
            elif self.total_number_warnings > 0:
                self.status = "warning"
            if results_cache is not None:
                if (
                    return_code == 0
                    and self.total_number_warnings == 0
                    and self.output_incomplete is False
                ):
                    results_cache.record_successful_run(self.files, stdout)
                # A stopped linter did not check the files its output does not name
                elif self.output_incomplete is False:
                    results_cache.record_files_absent_from_output(self.files, stdout)
            # Build result for list of files
            if self.cli_lint_mode == "list_of_files":
                self.update_files_lint_results(self.files, None, None, None, None, None)

        if results_cache is not None:
            self.update_files_lint_results(
                results_cache.unchanged_files, 0, "success", "", 0, 0
            )
            self.files = all_files
            try:
                results_cache.save()
            except OSError as e:
                logging.warning(f"[Results cache] Unable to save {self.name}: {e}")

        self.after_lint_files()
        if self.native_first_run is True:
            try:
                with open(first_run_marker, "w", encoding="utf-8") as marker_file:
                    marker_file.write("")
            except OSError as e:
                logging.warning(f"Unable to write {first_run_marker}: {e}")
        if self.output_sarif is True:
            self.sarif_findings = utils_sarif.extract_findings(
                self.sarif_output_file, self.workspace
            )

        # Set return code to 0 if failures in this linter must not make the MegaLinter run fail
        if self.return_code != 0:
            # Disable errors: no failure, just warning
            if self.disable_errors is True:
                self.return_code = 0
            elif (
                self.disable_errors_if_less_than is not None
                and self.total_number_errors < self.disable_errors_if_less_than
            ):
                self.return_code = 0

        # Set LLM Advisor suggestions if available
        try:
            llm_advisor = LLMAdvisor(self.request_id)
            if llm_advisor.should_analyze_linter(self):
                # Get raw linter output for AI analysis
                raw_linter_output = ""
                if self.stdout is not None:
                    raw_linter_output = self.stdout
                else:
                    # Try to read from the linter output file
                    text_report_sub_folder = config.get(
                        self.request_id, "TEXT_REPORTER_SUB_FOLDER", "linters_logs"
                    )
                    text_file_name = (
                        f"{self.report_folder}{os.path.sep}"
                        f"{text_report_sub_folder}{os.path.sep}"
                        f"{self.name}-{self.status.upper()}.log"
                    )
                    if os.path.isfile(text_file_name):
                        try:
                            with open(
                                text_file_name, "r", encoding="utf-8"
                            ) as text_file:
                                full_output = text_file.read()
                                # Extract raw linter output (after "Linter raw log:" separator if present)
                                separator_pos = full_output.find("Linter raw log:")
                                if separator_pos != -1:
                                    next_newline = full_output.find("\n", separator_pos)
                                    if next_newline != -1:
                                        raw_linter_output = full_output[
                                            next_newline + 1 :
                                        ].strip()
                                else:
                                    raw_linter_output = full_output.strip()
                        except Exception as e:
                            logging.warning(
                                f"Error reading linter output for LLM analysis: {str(e)}"
                            )

                # Get AI suggestions if we have output to analyze
                if raw_linter_output.strip():
                    self.llm_suggestion = llm_advisor.get_fix_suggestions(
                        self, raw_linter_output
                    )
                else:
                    logging.debug(
                        f"[LLM Advisor] No linter output available for LLM analysis for {self.name}"
                    )
            else:
                logging.debug(
                    f"[LLM Advisor] LLM advisor not enabled or not analyzing {self.name}"
                )
        except Exception as e:
            logging.warning(
                f"[LLM Advisor] Error initializing LLM advisor for {self.name}: {str(e)}"
            )
            self.llm_suggestion = None

        # Delete locally copied remote config file if necessary
        if self.remote_config_file_to_delete is not None:
            os.remove(self.remote_config_file_to_delete)

        # Delete locally copied remote ignore file if necessary
        if self.remote_ignore_file_to_delete is not None:
            os.remove(self.remote_ignore_file_to_delete)

        # Run commands defined in descriptor, or overridden by user in configuration
        pre_post_factory.run_linter_post_commands(
            self.master, self, run_commands_after_linters
        )

        # Generate linter reports
        self.elapsed_time_s = perf_counter() - self.start_perf
        for reporter in self.reporters:
            try:
                # Skip console reporter when running in parallel workers;
                # it will be produced in the main process to avoid interleaved
                # CI log section markers (::group::/::endgroup::)
                if skip_console_reporter and reporter.name == "CONSOLE":
                    continue
                reporter.produce_report()
            except Exception as e:
                logging.error("Unable to process reporter " + reporter.name + str(e))

        return self

    def replace_vars(self, args, additional_variables=None):
        default_variables = {
            "{{SARIF_OUTPUT_FILE}}": self.sarif_output_file,
            "{{REPORT_FOLDER}}": self.report_folder,
            "{{WORKSPACE}}": self.workspace,
        }
        if any("{{DEFAULT_RULES_LOCATION}}" in txt for txt in args):
            default_variables["{{DEFAULT_RULES_LOCATION}}"] = os.path.abspath(
                utils.get_default_rules_location()
            )
        merged_map = default_variables
        if additional_variables is not None:
            merged_map.update(additional_variables)
        args_with_replacements = []
        for txt in args:
            for key in merged_map:
                if key in txt:
                    txt = txt.replace(key, merged_map[key])
            args_with_replacements += [txt]

        return args_with_replacements

    def update_files_lint_results(
        self,
        linted_files,
        return_code,
        file_status,
        stdout,
        file_errors_number,
        file_warnings_number,
    ):
        if self.try_fix is True:
            updated_files = utils.list_updated_files(self.github_workspace)
        else:
            updated_files = []
        for file in linted_files:
            if self.try_fix is True:
                fixed = utils.check_updated_file(
                    file, self.github_workspace, updated_files
                )
            else:
                fixed = False
            if fixed is True:
                self.number_fixed = self.number_fixed + 1
            # store result
            self.files_lint_results += [
                {
                    "file": file,
                    "status_code": return_code,
                    "status": file_status,
                    "stdout": stdout,
                    "fixed": fixed,
                    "errors_number": file_errors_number,
                    "warnings_number": file_warnings_number,
                }
            ]

    # List all reporters, then instantiate each of them
    def load_reporters(self):
        reporter_init_params = {"master": self, "report_folder": self.report_folder}
        self.reporters = utils.list_active_reporters_for_scope(
            "linter", reporter_init_params
        )

    def log_file_filters(self):
        log_object = {
            "name": self.name,
            "filter_regex_include": self.filter_regex_include,
            "filter_regex_exclude_descriptor": self.filter_regex_exclude_descriptor,
            "filter_regex_exclude_linter": self.filter_regex_exclude_linter,
            "files_sub_directory": self.files_sub_directory,
            "lint_all_files": self.lint_all_files,
            "lint_all_other_linters_files": self.lint_all_other_linters_files,
            "file_extensions": self.file_extensions,
            "file_names_regex": self.file_names_regex,
            "file_names_not_ends_with": self.file_names_not_ends_with,
            "file_contains_regex": self.file_contains_regex,
            "file_contains_regex_extensions": self.file_contains_regex_extensions,
        }
        logging.debug("[Filters] " + str(log_object))

    # Collect all files that will be analyzed by the current linter
    def collect_files(self, all_files):
        self.log_file_filters()
        # Filter all files to keep only the ones matching with the current linter
        self.files = utils.filter_files(
            all_files=all_files,
            filter_regex_include=self.filter_regex_include,
            filter_regex_exclude=[
                self.filter_regex_exclude_descriptor,
                self.filter_regex_exclude_linter,
            ],
            file_names_regex=self.file_names_regex,
            file_extensions=self.file_extensions,
            ignored_files=[],
            ignore_generated_files=False,  # This filter is applied at MegaLinter level
            file_names_not_ends_with=self.file_names_not_ends_with,
            file_contains_regex=self.file_contains_regex,
            file_contains_regex_extensions=self.file_contains_regex_extensions,
            files_sub_directory=self.files_sub_directory,
            lint_all_other_linters_files=self.lint_all_other_linters_files,
            workspace=self.workspace,
        )
        # A file name must not be read as an option, or as a file of arguments
        self.files = [
            f"./{file}" if file.startswith(("-", "@")) else file for file in self.files
        ]
        self.files_number = len(self.files)
        logging.debug(
            f"{self.name} linter kept {self.files_number} files after applying linter filters:"
            + utils.format_bullet_list(self.files)
        )

    # Drop files whose name can not be carried safely to an interpreter
    # through an environment variable (line breaks, NUL...)
    def drop_files_unsafe_for_interpreter(self):
        safe_files = []
        for file in self.files:
            if re.search(r"[\x00-\x1f\x7f]", file):
                logging.warning(
                    f"[{self.linter_name}] Skipped {file!r}: its name contains "
                    "control characters that can not be passed safely to the linter"
                )
            else:
                safe_files.append(file)
        self.files = safe_files
        self.files_number = len(self.files)

    def remove_file(self, file):
        if file is not None and os.path.isfile(file):
            os.remove(file)

    # lint a single file or whole project
    def process_linter(self, file=None):
        self.remove_file(self.sarif_output_file)
        # Build command using method locally defined on Linter class
        command = self.build_lint_command(file)
        if file is None and self.is_too_long_for_windows(command):
            return self.process_linter_in_batches(command)
        # Output command if debug mode
        logging.debug(f"[{self.linter_name}] command: {str(command)}")
        # Run command via CLI
        self.stdout_human = None
        return_code, return_output = self.execute_lint_command(command)
        if self.windows_launch_failed:
            self.lint_command_log.pop()
            return self.process_linter_in_batches(command)
        logging.debug(
            f"[{self.linter_name}] result: {str(return_code)} {return_output}"
        )
        if self.cli_lint_mode == "file" and self.output_sarif is True:
            # Each file overwrites the SARIF of the previous one: gather them
            self.merge_file_sarif()
            # The log of the file is the readable version of its SARIF
            if self.stdout_human:
                return_output = self.stdout_human
        # Some linter classes compute their own return code
        self.last_return_code = return_code
        return return_code, return_output

    # Windows: no route can pass all the files to the tool in one command
    def is_too_long_for_windows(self, command):
        if (
            sys.platform != "win32"
            or self.cli_lint_mode != "list_of_files"
            or not isinstance(command, list)
            or len(subprocess.list2cmdline(command))
            <= long_command.WINDOWS_SCRIPT_COMMAND_LINE_MAX_CHARS
        ):
            return False
        executable = self.find_windows_executable(command)
        return (
            executable is not None
            and long_command.find_route(
                [executable, *command[1:]], self.cli_arguments_file_prefix
            )
            == long_command.ROUTE_TOO_LONG
        )

    def find_windows_executable(self, command):
        return shutil.which(
            command[0],
            path=self.native_search_path(getattr(self, "_cached_subprocess_env", None)),
        )

    # Windows: lints all the files with as many commands as needed, one after the other,
    # and gathers their results as if there was a single one
    def process_linter_in_batches(self, command):
        executable = self.find_windows_executable(command) or command[0]
        max_chars = long_command.max_chars_for(executable)
        all_files = self.files
        remaining = list(all_files)
        batches = []
        human_outputs = []
        incomplete = False
        while len(remaining) > 0 and not incomplete:
            batch_command, batch_size = self.build_batch_command(
                remaining, executable, max_chars
            )
            if batch_command is None:
                self.files = all_files
                batches.append((1, self.report_windows_command_limit()))
                human_outputs.append(None)
                break
            self.remove_file(self.sarif_output_file)
            self.stdout_human = None
            self.windows_launch_failed = False
            return_code, output = self.execute_lint_command(batch_command)
            if self.windows_launch_failed:
                # The tool started, but not the program it wraps, which can receive a
                # longer command (ex: nbqa adds temporary paths)
                self.lint_command_log.pop()
                max_chars //= 2
                if max_chars < long_command.WINDOWS_MIN_RETRY_CHARS:
                    max_chars = 0
                continue
            if self.output_sarif is True:
                self.merge_file_sarif()
            batches.append((return_code, output))
            human_outputs.append(self.stdout_human)
            remaining = remaining[batch_size:]
            # Timeout or interruption: the other batches would have the same one
            incomplete = self.output_incomplete or linter_processes.INTERRUPTED.is_set()
        # Interrupted between two commands: files are not linted, that is not a success
        if len(remaining) > 0 and all(code == 0 for code, _output in batches):
            batches.append((130, f"[{self.linter_name}] Not run: interrupted"))
            human_outputs.append(None)
        self.files = all_files
        self.windows_launch_failed = False
        self.output_incomplete = incomplete or len(remaining) > 0
        self.windows_batches = tuple(batches)
        self.write_merged_sarif()
        if len(remaining) == 0:
            self.log_linter_notice(
                f"[{self.linter_name}] Windows command line limit: {len(all_files)} "
                f"files linted with {len(batches)} commands"
            )
        outputs = [output for _return_code, output in batches]
        # "" is the human output of a command that found nothing
        texts = [
            output if human is None else human
            for human, output in zip(human_outputs, outputs)
        ]
        self.stdout_human = (
            "\n".join(text for text in texts if text)
            if any(human is not None for human in human_outputs)
            else None
        )
        # The most severe one: 1 is often lint errors, and above a failure of the tool
        self.last_return_code = max((code for code, _output in batches), key=abs)
        return self.last_return_code, "\n".join(outputs)

    # Command linting the first files, as many as max_chars allows: self.files are the
    # ones it contains. The command is None when even a single file does not fit
    def build_batch_command(self, files, executable, max_chars):
        kept = []
        chars = 0
        for file in files:
            chars += len(subprocess.list2cmdline([file])) + 1
            if len(kept) > 0 and chars > max_chars:
                break
            kept.append(file)
        while True:
            self.files = list(kept)
            command = self.build_lint_command()
            overflow = (
                len(subprocess.list2cmdline([executable, *command[1:]])) - max_chars
            )
            if overflow <= 0:
                return command, len(kept)
            if len(kept) == 1:
                return None, 0
            removed_chars = 0
            while len(kept) > 1 and removed_chars < overflow:
                removed_chars += len(subprocess.list2cmdline([kept.pop()])) + 1

    # Outputs whose errors and warnings are added up. The SARIF file already holds the
    # results of all the commands
    def outputs_to_count(self, stdout, only_failed=False):
        if len(self.windows_batches) == 0 or self.output_sarif is True:
            return [stdout]
        return [
            output
            for return_code, output in self.windows_batches
            if return_code != 0 or only_failed is False
        ]

    # No file could be linted: that must fail the run, even for a non-blocking linter
    def report_windows_command_limit(self):
        message = (
            f"[{self.linter_name}] The {len(self.files)} files to lint exceed the "
            "Windows command line limit, and MegaLinter can not pass them to this tool. "
            "Lint fewer files with FILTER_REGEX_EXCLUDE, or use Docker"
        )
        logging.error(message)
        self.tips.append({"category": "windows_command_line", "message": message})
        self.disable_errors = False
        self.disable_errors_if_less_than = None
        return message

    def run_windows_lint_subprocess(self, command, subprocess_env, cwd):
        route = long_command.find_route(command, self.cli_arguments_file_prefix)
        if route in (long_command.ROUTE_DIRECT, long_command.ROUTE_TOO_LONG):
            return_code, return_stdout = self._run_lint_subprocess(
                command, {"env": subprocess_env, "cwd": cwd}
            )
            self.detect_windows_launch_failure(command, return_code, return_stdout)
            return return_code, return_stdout
        logging.info(
            f"[{self.linter_name}] Command line too long for Windows: "
            f"passing its arguments through a file ({route})"
        )
        # A background process of the tool can keep the folder open after the run
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            launch_command, launch_env = long_command.build_launch(
                route,
                command,
                subprocess_env,
                folder,
                self.files,
                self.cli_arguments_file_prefix,
            )
            return_code, return_stdout = self._run_lint_subprocess(
                launch_command, {"env": launch_env, "cwd": cwd}
            )
        self.detect_windows_launch_failure(command, return_code, return_stdout)
        return return_code, return_stdout

    # A tool can start, then fail to start the program it wraps with its arguments
    def detect_windows_launch_failure(self, command, return_code, return_stdout):
        if (
            return_code != 0
            and long_command.is_launch_failure(return_stdout)
            and self.cli_lint_mode == "list_of_files"
            and len(subprocess.list2cmdline(command))
            > long_command.WINDOWS_MIN_RETRY_CHARS
        ):
            self.windows_launch_failed = True

    def merge_file_sarif(self):
        if self.sarif_output_file is None or not os.path.isfile(self.sarif_output_file):
            return
        try:
            # utf-8-sig: some linters (ex: .NET ones) write a BOM
            with open(self.sarif_output_file, "r", encoding="utf-8-sig") as file:
                file_sarif = json.load(file)
        except ValueError as e:
            logging.warning(f"[SARIF] Unable to merge {self.sarif_output_file}: {e}")
            return
        if self.merged_sarif is None:
            self.merged_sarif = file_sarif
        else:
            utils_sarif.merge_sarif_logs(self.merged_sarif, file_sarif)

    # Docker images: every Python linter has its own venv, and all of them are in the PATH.
    # Some also contain the executable of another linter (ansible-lint depends on black and
    # yamllint, pylint on isort): the venv of the linter must come before the other ones.
    # What precedes the venvs keeps its priority: python, and what users install with pip
    def linter_environment(self, env):
        env = self.native_environment(env)
        venv_bin = f"{VENVS_DIR}/{self.linter_name}/bin"
        if self.native_toolchain is not None or not os.path.isdir(venv_bin):
            return env
        folders = [
            folder
            for folder in env.get("PATH", "").split(os.pathsep)
            if folder != venv_bin
        ]
        venvs = [
            index
            for index, folder in enumerate(folders)
            if folder.startswith(VENVS_DIR + "/")
        ]
        folders.insert(venvs[0] if venvs else len(folders), venv_bin)
        return {**env, "PATH": os.pathsep.join(folders)}

    def native_environment(self, env):
        if self.native_toolchain is not None:
            env = native_toolchain.build_subprocess_env(
                env,
                self.native_toolchain,
                self.request_id,
                self.unsecured_env_variables,
                isolated=self.can_run_repository_code is False,
            )
        # A token hidden by MegaLinter reaches the tool as "HIDDEN_BY_MEGALINTER": sent to
        # GitHub, it gets a 401 (zizmor online audits, tflint --init plugin downloads).
        # Without a token, the tool calls GitHub anonymously or skips its online checks
        return {
            key: value
            for key, value in env.items()
            if not (key in self.hidden_token_variables and value == config.HIDDEN_VALUE)
        }

    def native_search_path(self, env=None):
        if self.native_toolchain is None:
            return None
        if env is not None:
            return env.get("PATH")
        return os.pathsep.join(
            [*self.native_toolchain.path_dirs, os.environ.get("PATH", "")]
        )

    # Execute a linting command . Can be overridden for special cases, like use of PowerShell script
    # noinspection PyMethodMayBeStatic
    def execute_lint_command(self, command):
        cwd = os.path.abspath(self.workspace)
        self.lint_cwd_log = cwd
        logging.debug(f"[{self.linter_name}] CWD: {cwd}")
        # Use pre-computed env from run(), fall back to building it if called standalone
        subprocess_env = getattr(self, "_cached_subprocess_env", None)
        if subprocess_env is None:
            subprocess_env = self.linter_environment(
                {
                    **config.build_env(
                        self.request_id, True, self.unsecured_env_variables
                    ),
                    "FORCE_COLOR": "0",
                }
            )
        if self.lint_command_env:
            subprocess_env = {**subprocess_env, **self.lint_command_env}
            logging.debug(f"[{self.linter_name}] Command env: {self.lint_command_env}")
        if isinstance(command, str) and sys.platform == "win32":
            self.lint_command_log.append(command)
            # Windows: shell=True would wrap the command for cmd.exe, so call Git Bash
            # directly with the command as a single argument
            return_code, return_stdout = self._run_lint_subprocess(
                [find_git_bash() or shutil.which("bash"), "-c", command],
                {"cwd": cwd, "env": subprocess_env},
            )
        elif isinstance(command, str):
            self.lint_command_log.append(command)
            # Call linter with a sub-process
            return_code, return_stdout = self._run_lint_subprocess(
                command,
                {
                    "shell": True,
                    "cwd": cwd,
                    "env": subprocess_env,
                    "executable": "/bin/bash",
                },
            )
        else:
            # Use full executable path if we are on Windows
            if sys.platform == "win32":
                cli_absolute = shutil.which(
                    command[0], path=self.native_search_path(subprocess_env)
                )
                if cli_absolute is not None:
                    command[0] = cli_absolute
                else:
                    msg = "Unable to find command: " + command[0]
                    logging.error(msg)
                    return errno.ESRCH, msg
            self.lint_command_log.append(" ".join(command))
            # Call linter with a sub-process (RECOMMENDED: with a list of strings corresponding to the command)
            try:
                if sys.platform == "win32":
                    return_code, return_stdout = self.run_windows_lint_subprocess(
                        command, subprocess_env, cwd
                    )
                else:
                    return_code, return_stdout = self._run_lint_subprocess(
                        command,
                        {
                            "env": subprocess_env,
                            "cwd": cwd,
                        },
                    )
            except FileNotFoundError as err:
                return_code = 999
                return_stdout = (
                    f"Fatal error while calling {self.linter_name}: {str(err)}"
                )
            except Exception as err:
                return_code = 99
                return_stdout = (
                    f"Fatal error while calling {self.linter_name}: {str(err)}"
                )
        return_code, return_stdout = self.apply_common_linter_errors(
            return_code, return_stdout
        )
        self.last_return_code = return_code
        self.manage_sarif_output(return_stdout)
        # Return linter result
        return return_code, return_stdout

    # Run the linter sub-process, enforcing timeout_seconds when set
    # (from <LINTER_KEY>_TIMEOUT_SECONDS or LINTER_TIMEOUT_SECONDS).
    # A plain subprocess timeout only kills the direct child: linters like
    # checkov spawn worker sub-processes (and git cat-file children) that
    # would survive the kill and keep the stall alive inside the container.
    # On POSIX, the child is started in its own process group
    # (start_new_session=True) and the whole group is killed with SIGKILL when
    # the timeout fires. On Windows (native mode), taskkill stops the whole tree.
    # Returns (return_code, cleaned stdout); return code 124 (GNU timeout
    # convention) on timeout, with whatever partial output is available
    def _run_lint_subprocess(self, command, subprocess_kwargs):
        timeout_seconds = self.timeout_seconds
        # The git hooks must be able to stop every linter, also without timeout: an
        # interrupted run puts the unstaged changes of the user back
        if timeout_seconds is None and not utils.is_git_hook():
            # No timeout configured (default): keep the historical
            # subprocess.run call, with no behavior change
            process = subprocess.run(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                **subprocess_kwargs,
            )
            return process.returncode, utils.clean_string(
                process.stdout, not self.is_formatter
            )
        use_process_group = os.name == "posix"
        if use_process_group:
            subprocess_kwargs = {**subprocess_kwargs, "start_new_session": True}
        process = linter_processes.start(
            lambda: subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                **subprocess_kwargs,
            )
        )
        if process is None:
            return 130, f"[{self.linter_name}] Not run: MegaLinter was interrupted"
        try:
            stdout, _ = process.communicate(timeout=timeout_seconds)
            linter_processes.forget(process)
            self.output_incomplete = linter_processes.INTERRUPTED.is_set()
            return process.returncode, utils.clean_string(stdout, not self.is_formatter)
        except subprocess.TimeoutExpired:
            self.output_incomplete = True
            # Forgotten only once killed: an interruption meanwhile must wait for its end
            linter_processes.kill(process)
            linter_processes.forget(process)
            # Collect whatever the linter wrote before being killed. All
            # writers are dead so the pipe closes quickly; keep a bound anyway
            try:
                partial_stdout, _ = process.communicate(timeout=30)
            except Exception:
                partial_stdout = None
            partial_output = (
                utils.clean_string(partial_stdout, not self.is_formatter)
                if partial_stdout
                else ""
            )
            timeout_config_var = self.timeout_config_var or "LINTER_TIMEOUT_SECONDS"
            timeout_message = (
                f"[{self.linter_name}] Timed out after {timeout_seconds} seconds "
                f"and was killed ({timeout_config_var}={timeout_seconds}). "
                "Partial output above if any. "
                "If this repository legitimately needs more time, increase the "
                f"value with {self.name}_TIMEOUT_SECONDS or LINTER_TIMEOUT_SECONDS "
                "(0 disables the timeout); a timeout with very low CPU usage "
                "usually means an I/O stall (e.g. workspace bind-mounted from "
                "Windows into a WSL2-backed container engine)."
            )
            logging.error(timeout_message)
            self.tips.append({"category": "timeout", "message": timeout_message})
            if partial_output.strip() != "":
                return 124, partial_output + "\n\n" + timeout_message
            return 124, timeout_message

    def apply_common_linter_errors(self, return_code, return_stdout):
        if return_code == 0 or not self.common_linter_errors:
            return return_code, return_stdout
        for entry in self.common_linter_errors:
            identifier = entry.get("identifier", "")
            pattern = entry.get("regex")
            message = entry.get("message", "")
            if not pattern or not message:
                continue
            if re.search(pattern, return_stdout or ""):
                block = f"[{identifier}] {message}" if identifier else message
                return_stdout = (return_stdout or "") + "\n\n" + block
        return return_code, return_stdout

    def manage_sarif_output(self, return_stdout):
        sarif_confirmed = False
        keep_raw_output = False
        # Build the SARIF file from the output of the linters that can not output SARIF
        if (
            self.can_output_sarif is True
            and self.output_sarif is True
            and self.sarif_output_file is not None
            and not os.path.isfile(self.sarif_output_file)
        ):
            # pylint: disable=assignment-from-none
            sarif_log = self.convert_output_to_sarif(return_stdout)
            # pylint: enable=assignment-from-none
            if sarif_log is not None:
                if self.sarif_whole_output is True:
                    sarif_builder.add_whole_output_result(
                        sarif_log,
                        return_stdout,
                        self.last_return_code,
                        self.get_sarif_rule_id(),
                        self.sarif_text_default_level,
                    )
                with open(self.sarif_output_file, "w", encoding="utf-8") as file:
                    file.write(sarif_log.build_sarif_json_string())
                # Without any result, the linter output may be an error message
                # (ex: invalid configuration) that must stay visible in the logs
                keep_raw_output = not any(
                    len(run.results) > 0 for run in sarif_log.runs
                )
        # Move SARIF file if necessary if generated in a fixed place by the linter
        if (
            self.can_output_sarif is True
            and self.output_sarif is True
            and self.sarif_output_file is not None
            and self.sarif_default_output_file is not None
            and not os.path.isfile(self.sarif_output_file)
        ):
            linter_sarif_report = (
                self.sarif_default_output_file
                if os.path.isfile(self.sarif_default_output_file)
                else os.path.join(self.workspace, self.sarif_default_output_file)
            )
            if not os.path.isfile(linter_sarif_report):
                linter_sarif_report = os.path.join(
                    self.report_folder, self.sarif_default_output_file
                )

            # Check that a sarif report really exists before moving it etc)
            if os.path.isfile(linter_sarif_report):
                shutil.move(linter_sarif_report, self.sarif_output_file)
                sarif_confirmed = True
                logging.debug(
                    f"Moved {linter_sarif_report} to {self.sarif_output_file}"
                )
            else:
                logging.debug(
                    f"Could not find {linter_sarif_report} (linter sarif output error?)"
                )
                sarif_confirmed = False
        # Manage case when SARIF output is in stdout (and not generated by the linter)
        elif (
            self.can_output_sarif is True
            and self.output_sarif is True
            and not os.path.isfile(self.sarif_output_file)
        ):
            sarif_stdout = utils.find_json_in_stdout(return_stdout)
            if sarif_stdout != "":
                with open(self.sarif_output_file, "w", encoding="utf-8") as file:
                    file.write(sarif_stdout)
                sarif_confirmed = True
            else:
                logging.error(
                    "[Sarif] ERROR: there is no SARIF output file found, and stdout doesn't contain SARIF"
                )
                logging.error("[Sarif] stdout: " + return_stdout)
        elif (
            self.can_output_sarif is True
            and self.output_sarif is True
            and os.path.isfile(self.sarif_output_file)
        ):
            sarif_confirmed = True

        if sarif_confirmed is True:
            utils_sarif.normalize_sarif_files(self)

        # Convert SARIF into human readable text for Console & Text reporters
        if (
            sarif_confirmed is True
            and keep_raw_output is False
            and self.master.sarif_to_human is True
        ):
            with open(self.sarif_output_file, "r", encoding="utf-8") as file:
                sarif_text = file.read()
            self.stdout_human = utils_sarif.convert_sarif_to_human(
                sarif_text, self.request_id, self.workspace
            )

    # Returns linter version (can be overridden in special cases, like version has special format)
    def get_linter_version(self):
        if self.linter_version_cache is not None:
            return self.linter_version_cache
        # Use the version collected at Docker build time when available, to
        # avoid spawning one "--version" process per linter at runtime.
        # VERSION_GET_AT_RUNTIME=true forces calling the linter executable
        # (used by test cases and the linters auto-update job)
        if config.get(self.request_id, "VERSION_GET_AT_RUNTIME", "false") != "true":
            prebuilt_version = utils.get_prebuilt_linter_version(self.linter_name)
            if prebuilt_version is not None:
                self.linter_version_cache = prebuilt_version
                return self.linter_version_cache
            native_version = self.read_native_version_cache()
            if native_version is not None:
                self.linter_version_cache = native_version
                return self.linter_version_cache
        version_output = self.get_linter_version_output()
        reg = self.version_extract_regex
        if isinstance(reg, str):
            reg = re.compile(reg)
        m = reg.search(version_output)
        if m:
            self.linter_version_cache = ".".join(m.group().split())
            self.write_native_version_cache(self.linter_version_cache)
        elif self.native_toolchain is not None and self.native_toolchain.version:
            # Native mode: some release builds report no version (phplint: dev-main)
            self.linter_version_cache = self.native_toolchain.version
        else:
            logging.error(
                f"Unable to extract version with regex {str(reg)} from {version_output}"
            )
            self.linter_version_cache = "ERROR"
        return self.linter_version_cache

    def native_first_run_marker(self):
        toolchain = self.native_toolchain
        if toolchain is None or toolchain.install_dir is None or toolchain.host_tool:
            return None
        return os.path.join(toolchain.install_dir, ".megalinter-first-run")

    # Native mode: a linter installed by MegaLinter never changes inside its install folder
    # (one folder per resolved install), so its version is read once and kept there, like
    # the versions collected when Docker images are built. Tools provided by the host can be
    # upgraded at any time: never cached. The version command and regex are part of the key
    def native_version_cache_file(self):
        toolchain = self.native_toolchain
        if toolchain is None or toolchain.install_dir is None or toolchain.host_tool:
            return None
        return os.path.join(toolchain.install_dir, ".megalinter-version.json")

    def native_version_cache_key(self):
        reg = self.version_extract_regex
        command = self.build_version_command()
        # The program actually called (pwsh reports its own version for PSScriptAnalyzer):
        # replacing or upgrading it invalidates the cache
        executable = shutil.which(command[0], path=self.native_search_path())
        return {
            "command": command,
            "regex": reg if isinstance(reg, str) else reg.pattern,
            "executable": executable,
            "executable_mtime": (
                os.path.getmtime(executable) if executable is not None else None
            ),
        }

    def read_native_version_cache(self):
        cache_file = self.native_version_cache_file()
        if cache_file is None or not os.path.isfile(cache_file):
            return None
        try:
            with open(cache_file, "r", encoding="utf-8") as f:
                cached = json.load(f)
        except (OSError, ValueError):
            return None
        key = self.native_version_cache_key()
        if key["executable"] is None or cached.get("key") != key:
            return None
        return cached.get("version")

    def write_native_version_cache(self, version):
        cache_file = self.native_version_cache_file()
        if cache_file is None:
            return
        # Written then renamed: linters of a run can be processed by several workers
        temp_file = f"{cache_file}.{os.getpid()}.tmp"
        try:
            with open(temp_file, "w", encoding="utf-8") as f:
                json.dump(
                    {"key": self.native_version_cache_key(), "version": version}, f
                )
            os.replace(temp_file, cache_file)
        except OSError as e:
            logging.debug(f"[native] Unable to cache the version of {self.name}: {e}")

    # Returns the version of the associated linter (can be overridden in special cases, like version has special format)
    def get_linter_version_output(self):
        command = self.build_version_command()
        logging.debug("Linter version command: " + str(command))
        cwd = os.getcwd() if command[0] != "npm" else "~/"
        subprocess_env = self.linter_environment(
            {
                **config.build_env(self.request_id, True, self.unsecured_env_variables),
                "FORCE_COLOR": "0",
                "NO_COLOR": "true",
            }
        )
        try:
            process = subprocess.run(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                cwd=cwd,
                env=subprocess_env,
            )
            return_code = process.returncode
            output = utils.clean_string(process.stdout)
            logging.debug("Linter version result: " + str(return_code) + " " + output)
        except FileNotFoundError:
            logging.warning("Unable to call command [" + " ".join(command) + "]")
            return_code = 666
            output = "ERROR"

        if return_code != self.version_command_return_code:
            logging.warning(
                "Unable to get version for linter [" + self.linter_name + "]"
            )
            logging.warning(
                " ".join(command) + f" returned output: ({str(return_code)}) " + output
            )
            return "ERROR"
        else:
            return output

    # Returns linter help (can be overridden in special cases, like version has special format)
    def get_linter_help(self):
        if self.linter_help_cache is not None:
            return self.linter_help_cache
        help_command = self.build_help_command()
        return_code = 666
        output = ""
        command = ""
        for command in [help_command] + self.cli_help_extra_commands:
            try:
                if isinstance(command, str):
                    command = command.split(" ")
                subprocess_env = self.linter_environment(
                    {
                        **config.build_env(
                            self.request_id, True, self.unsecured_env_variables
                        ),
                        "FORCE_COLOR": "0",
                    }
                )
                if sys.platform == "win32":
                    cli_absolute = shutil.which(
                        command[0], path=self.native_search_path(subprocess_env)
                    )
                    if cli_absolute is not None:
                        command[0] = cli_absolute
                logging.debug("Linter help command: " + str(command))
                process = subprocess.run(
                    command,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    env=subprocess_env,
                )
                return_code = process.returncode
                output += utils.clean_string(process.stdout)
                logging.debug("Linter help result: " + str(return_code) + " " + output)
            except FileNotFoundError:
                logging.warning("Unable to call command [" + " ".join(command) + "]")
                return_code = 666
                output += "ERROR"
                break

        if return_code != self.help_command_return_code or output.strip() == "":
            logging.warning("Unable to get help for linter [" + self.linter_name + "]")
            logging.warning(f"{str(command)} returned output: ({return_code}) {output}")
            return "ERROR"
        else:
            return output

    # noinspection PyMethodMayBeStatic
    def get_regex(self, reg):
        if reg is None:
            raise Exception("You must define a regex !")
        if isinstance(reg, str):
            reg = re.compile(reg)
        return reg

    ########################################
    # Methods that can be overridden below #
    ########################################

    def before_lint_files(self):
        pass

    def after_lint_files(self):
        self.write_merged_sarif()

    # Writes the SARIF merged from the results of each file (linter in file lint mode),
    # or of each command
    def write_merged_sarif(self):
        if self.merged_sarif is not None:
            with open(self.sarif_output_file, "w", encoding="utf-8") as sarif_file:
                json.dump(self.merged_sarif, sarif_file, sort_keys=True, indent=2)

    # To override in the linters that can not output SARIF: returns a
    # sarif_builder.SarifBuilder built from the output of the linter, or None.
    # By default, the findings are the matches of the descriptor sarif_text_regex,
    # and the files of the unified diff printed by the linter (sarif_unified_diff)
    def convert_output_to_sarif(self, return_stdout):
        if (
            self.sarif_text_regex is None
            and self.sarif_unified_diff is not True
            and self.sarif_whole_output is not True
        ):
            return None
        return sarif_builder.regex_output_to_sarif(
            return_stdout,
            self.workspace,
            self.linter_name,
            self.sarif_text_regex,
            self.get_sarif_rule_id(),
            self.sarif_text_default_level,
            self.sarif_text_levels,
            self.linter_url,
            self.sarif_text_default_message,
            self.sarif_unified_diff,
        )

    def get_sarif_rule_id(self):
        return self.sarif_text_rule_id or self.linter_name

    # Build the CLI command to call to lint a file (can be overridden)
    def build_lint_command(self, file=None) -> list:
        cmd = [*self.cli_executable]

        additional_replace_variables = {
            "{{FILE}}": file,
        }

        # Add other lint cli arguments if defined
        self.cli_lint_extra_args = self.replace_vars(
            self.cli_lint_extra_args, additional_replace_variables
        )
        cmd += self.cli_lint_extra_args

        # Native mode: let the linter keep its cache of results between runs
        cmd += self.get_native_cache_arguments()

        # Add fix argument if defined
        if self.apply_fixes is True and (
            self.cli_lint_fix_arg_name is not None
            or len(self.cli_lint_fix_remove_args) > 0
            or str(self.cli_executable_fix) != str(self.cli_executable)
        ):
            args_pos = len(self.cli_executable)
            cmd = cmd[args_pos:]  # Remove executable elements
            cmd = self.cli_executable_fix + cmd
            if self.cli_lint_fix_arg_name is not None:
                cmd += [self.cli_lint_fix_arg_name]
            self.try_fix = True

        # Add user-defined extra arguments if defined
        self.cli_lint_user_args = self.replace_vars(
            self.cli_lint_user_args, additional_replace_variables
        )
        cmd += self.cli_lint_user_args

        # Add config arguments if defined (except for case when no_config_if_fix is True)
        if (
            self.cli_config_arg_name in cmd
            or self.cli_config_arg_name in self.cli_config_extra_args
        ):
            # User overridden config within LINTER_NAME_ARGUMENTS
            cmd += self.cli_config_extra_args
        elif self.config_file is not None:
            # Config file
            self.final_config_file = self.config_file
            if self.cli_config_arg_name.endswith(
                "="
            ) or self.cli_config_arg_name.endswith(":"):
                cmd += [self.cli_config_arg_name + self.final_config_file]
            elif self.cli_config_arg_name != "":
                cmd += [self.cli_config_arg_name, self.final_config_file]
            cmd += self.cli_config_extra_args
        elif self.cli_config_default_value is not None:
            # Default config value
            cmd += [self.cli_config_arg_name, self.cli_config_default_value]
            cmd += self.cli_config_extra_args

        # Manage ignore arguments if necessary
        cmd += self.get_ignore_arguments(cmd)

        # Manage SARIF arguments if necessary
        cmd += self.get_sarif_arguments()

        # Add other lint cli arguments after other arguments if defined
        self.cli_lint_extra_args_after = self.replace_vars(
            self.cli_lint_extra_args_after, additional_replace_variables
        )
        cmd += self.cli_lint_extra_args_after

        if self.cli_lint_mode == "file":
            self.cli_lint_mode_file_extra_args_after = self.replace_vars(
                self.cli_lint_mode_file_extra_args_after, additional_replace_variables
            )

            cmd += self.cli_lint_mode_file_extra_args_after
        elif self.cli_lint_mode == "list_of_files":
            # Arguments introducing the list of files (ex: --file) are added
            # only when there is at least one file to lint, otherwise they would
            # be left without value and make the linter command invalid
            if len(self.files) > 0:
                self.cli_lint_mode_list_of_files_extra_args_after = self.replace_vars(
                    self.cli_lint_mode_list_of_files_extra_args_after,
                    additional_replace_variables,
                )

                cmd += self.cli_lint_mode_list_of_files_extra_args_after
        elif self.cli_lint_mode == "project":
            # Single gate for every excluded-directories forwarding mechanism:
            # native CLI arguments, generated ignore files (report folder or
            # workspace) and generated configurations. Nothing is forwarded
            # when no excluded directory exists in the workspace
            forward_exclusions = (
                self.has_project_exclude_forwarding()
                and self.is_project_exclude_forwarding_active()
                and len(self.get_project_exclude_directories()) > 0
                and not self.has_project_exclude_conflicting_args(cmd)
            )
            if forward_exclusions:
                cmd += self.build_project_exclude_arguments(cmd)
                cmd = self.manage_excluded_directories_config(cmd)
                self.log_project_gitignored_directories_forwarding()
            # The paths to analyze (ex: ".") would override the ones defined in
            # the linter's own configuration (phpcs <file>, phpstan paths...),
            # making it analyze folders the user deliberately left out
            if self.is_project_paths_defined_in_config():
                self.log_lines_pre += [
                    f"[Project paths] {self.config_file_label} defines the paths to "
                    f"analyze, so {' '.join(self.cli_lint_mode_project_extra_args_after)} "
                    "is not added to the command line"
                ]
            else:
                self.cli_lint_mode_project_extra_args_after = self.replace_vars(
                    self.cli_lint_mode_project_extra_args_after,
                    additional_replace_variables,
                )

                cmd += self.cli_lint_mode_project_extra_args_after
            # Ignore file arguments come after the positional arguments: array
            # options (ex: v8r --ignore-pattern-files) greedily consume every
            # following non-option argument
            if forward_exclusions:
                cmd += self.build_project_exclude_ignore_file_arguments(cmd)

        # Some linters/formatters update files by default.
        # To avoid that, declare -megalinter-fix-flag as cli_lint_fix_arg_name
        if self.try_fix is True:
            for arg in self.cli_lint_fix_remove_args:
                cmd.remove(arg)
            if "--megalinter-fix-flag" in cmd:
                cmd.remove("--megalinter-fix-flag")

        # Remove arguments at user request
        cmd = self.remove_command_args(cmd)

        # Append file in command arguments
        if file is not None:
            cmd += [file]

        # If mode is "list of files", append all files as cli arguments
        elif self.cli_lint_mode == "list_of_files":
            if self.files_separator is not None:
                cmd += [self.files_separator.join(self.files)]
            else:
                cmd += self.files
        return cmd

    # Native mode keeps the linters caches between runs, outside the analyzed sources:
    # one folder per linter and workspace, under MEGALINTER_HOME/cache/linters
    def get_native_cache_arguments(self) -> list:
        if (
            len(self.cli_lint_cache_args) == 0
            or not is_native_mode(self.request_id)
            or not self.is_native_cache_enabled()
            or any(
                arg.split("=")[0] in ("--cache", "--no-cache", "--cache-location")
                for arg in self.cli_lint_user_args
            )
        ):
            return []
        linter_cache_dir = self.get_native_cache_dir()
        os.makedirs(linter_cache_dir, mode=0o700, exist_ok=True)
        return [
            arg.replace("{{LINTER_CACHE_DIR}}", linter_cache_dir)
            for arg in self.cli_lint_cache_args
        ]

    def is_native_cache_enabled(self) -> bool:
        linter_value = config.get(self.request_id, f"{self.name}_NATIVE_CACHE", "")
        if linter_value != "":
            return linter_value == "true"
        return config.get(self.request_id, "NATIVE_LINTER_CACHE", "true") == "true"

    def get_native_cache_dir(self) -> str:
        workspace_key = hashlib.sha256(
            os.path.abspath(self.workspace).encode("utf-8")
        ).hexdigest()[:16]
        return os.path.join(
            cache_dir(megalinter_home(self.request_id)),
            "linters",
            self.name,
            workspace_key,
        )

    # Remove arguments listed in <LINTER_NAME>_COMMAND_REMOVE_ARGUMENTS.
    # Arguments that are not in the command line are just ignored, as they can be
    # conditionally added (or not) by linter subclasses
    def remove_command_args(self, cmd: list) -> list:
        for arg in self.cli_command_remove_args:
            if arg in cmd:
                cmd.remove(arg)
            else:
                logging.debug(
                    f"[{self.name}] Argument {arg} listed in "
                    f"{self.name}_COMMAND_REMOVE_ARGUMENTS is not in the command line, "
                    "so it has not been removed"
                )
        return cmd

    # Manage ignore arguments
    def get_ignore_arguments(self, cmd):
        ignore_args = []
        if (
            self.ignore_file is not None
            and self.cli_lint_ignore_arg_name is not None
            and self.cli_lint_ignore_arg_name not in cmd
            and self.cli_lint_ignore_arg_name not in self.cli_lint_extra_args_after
        ):
            self.final_ignore_file = self.ignore_file
            if self.cli_lint_ignore_arg_name.endswith("="):
                ignore_args += [self.cli_lint_ignore_arg_name + self.final_ignore_file]
            elif self.cli_lint_ignore_arg_name != "":
                ignore_args += [self.cli_lint_ignore_arg_name, self.final_ignore_file]
        return ignore_args

    # Excluded directories forwarding can be disabled globally with
    # FORWARD_EXCLUDED_DIRECTORIES or per-linter with
    # <LINTER_KEY>_FORWARD_EXCLUDED_DIRECTORIES
    def is_project_exclude_forwarding_active(self):
        return (
            config.get(
                self.request_id,
                self.name + "_FORWARD_EXCLUDED_DIRECTORIES",
                config.get(self.request_id, "FORWARD_EXCLUDED_DIRECTORIES", "true"),
            )
            == "true"
        )

    # Notices raised while a linter builds or runs its command are displayed
    # within the linter section of the console log (not at the moment they are
    # raised, where they would appear out of context), and only once each
    def log_linter_notice(self, message):
        if message not in self.log_lines_pre:
            self.log_lines_pre += [message]

    def is_project_paths_defined_in_config(self):
        if (
            self.cli_lint_mode_project_config_paths_regex is None
            or len(self.cli_lint_mode_project_extra_args_after) == 0
            or self.config_file is None
            or not os.path.isfile(self.config_file)
        ):
            return False
        with open(self.config_file, encoding="utf-8", errors="ignore") as file:
            config_content = file.read()
        # A commented-out XML entry (ex: <!-- <file>src</file> -->) defines nothing
        config_content = re.sub(r"<!--.*?-->", "", config_content, flags=re.DOTALL)
        return (
            re.search(self.cli_lint_mode_project_config_paths_regex, config_content)
            is not None
        )

    def log_project_gitignored_directories_forwarding(self):
        gitignored_dirs = self.project_gitignored_directories
        if len(gitignored_dirs) == 0:
            return
        path_only_dirs = sorted(
            set(gitignored_dirs) - set(self.project_gitignored_name_directories)
        )
        path_only_info = (
            f", {len(path_only_dirs)} of them ({', '.join(path_only_dirs[0:5])}) "
            "only as workspace-relative paths, as tracked directories share their "
            "name"
            if len(path_only_dirs) > 0
            else ""
        )
        self.log_project_exclude_forwarding(
            f"Forwarded {len(gitignored_dirs)} .gitignored directories "
            f"({', '.join(gitignored_dirs[0:10])}"
            f"{',…' if len(gitignored_dirs) > 10 else ''}) with the excluded "
            f"directories{path_only_info} "
            "(disable with FORWARD_GITIGNORED_DIRECTORIES: false)"
        )

    def log_project_exclude_forwarding(self, message):
        self.log_linter_notice(f"[Excluded directories] {message}")

    # Directories forwarded to project-mode linters: EXCLUDED_DIRECTORIES +
    # ADDITIONAL_EXCLUDED_DIRECTORIES + directories identified from
    # FILTER_REGEX_EXCLUDE (global, descriptor or linter scoped) literal
    # prefixes. Only entries actually found in the workspace are kept, so
    # linter arguments and generated ignore/config files stay minimal, and
    # nothing is forwarded when none exists. The lookup follows MegaLinter's
    # own file filtering: excluded entries are directory basenames matched at
    # any nesting level, so infrastructure/cdk.out is found for "cdk.out".
    # REPORT_OUTPUT_FOLDER is the exception: MegaLinter writes into it while
    # linters run, so it is always forwarded, even when it does not exist yet
    # when the command line is built
    def get_project_exclude_directories(self):
        if getattr(self, "project_exclude_directories", None) is None:
            self.compute_project_exclude_directories()
        return self.project_exclude_directories

    # Workspace-relative paths of every directory matching an excluded entry,
    # for exclusion arguments requiring a real path instead of a directory
    # name (ex: pmd --exclude, whose value template holds {{WORKSPACE}})
    def get_project_exclude_directory_paths(self):
        if getattr(self, "project_exclude_directory_paths", None) is None:
            self.compute_project_exclude_directories()
        return self.project_exclude_directory_paths

    # Entries looked up in the workspace, as a couple: the ones matched at any
    # nesting level (EXCLUDED_DIRECTORIES semantics) and the ones matched at
    # the workspace root only. Exposed apart from the lookup itself so the main
    # process can walk the workspace once for the union of every linter
    def get_project_exclude_search_entries(self):
        excluded = set(utils.get_excluded_directories(self.request_id))
        exclude_regexes = (
            utils.normalize_regex_filter(
                config.get(self.request_id, "FILTER_REGEX_EXCLUDE", None)
            )
            + utils.normalize_regex_filter(self.filter_regex_exclude_descriptor)
            + utils.normalize_regex_filter(self.filter_regex_exclude_linter)
        )
        # A ^-anchored regex excludes root-level directories only: matching its
        # candidates at any nesting level would exclude files the user's own
        # regex keeps (ex: "^docs/" must not exclude packages/a/docs)
        root_only = set()
        for exclude_regex in exclude_regexes:
            candidates = utils.extract_dir_candidates_from_regex(exclude_regex)
            if utils.is_root_anchored_regex(exclude_regex):
                root_only.update(candidates)
            else:
                excluded.update(candidates)
        return excluded, root_only

    def compute_project_exclude_directories(self):
        excluded, root_only = self.get_project_exclude_search_entries()
        found = utils.find_workspace_excluded_directories(
            self.request_id, self.workspace, excluded
        )
        names = set(found.keys())
        paths = {path for dir_paths in found.values() for path in dir_paths}
        for candidate in utils.normalize_excluded_directories(
            self.workspace, root_only
        ):
            if candidate not in names and os.path.isdir(
                os.path.join(self.workspace, candidate)
            ):
                names.add(candidate)
                paths.add(candidate)
        # .gitignored directories are located by git itself: they exist, and
        # their workspace-relative path designates exactly the ignored location
        names |= set(self.project_gitignored_name_directories)
        paths |= set(self.project_gitignored_directories)
        always_forwarded = utils.normalize_excluded_directories(
            self.workspace, [utils.get_report_output_folder_name(self.request_id)]
        )
        names |= always_forwarded
        paths |= always_forwarded
        self.project_exclude_directories = sorted(names)
        self.project_exclude_directory_paths = sorted(paths)

    # True when the linter has a way to receive excluded directories: a
    # descriptor-declared argument or ignore file, or a custom class hooking
    # into the forwarding. A linter with neither can not forward anything, so
    # the workspace lookup is not even computed for it
    def has_project_exclude_forwarding(self):
        return (
            self.cli_lint_mode_project_exclude_arg_name is not None
            or self.cli_lint_mode_project_exclude_ignore_file_arg_name is not None
            or self.adds_project_exclude_arguments
            or type(self).manage_excluded_directories_config
            is not Linter.manage_excluded_directories_config
        )

    # A project-mode linter finds the files to lint by itself: its include filter
    # is never applied, and its exclude filter only through the whole folders that
    # are forwarded. The filters of the descriptor and of the whole run are not
    # checked, as they also apply to other linters
    def log_ignored_file_filters(self):
        include_var = f"{self.name}_FILTER_REGEX_INCLUDE"
        if utils.normalize_regex_filter(config.get(self.request_id, include_var, None)):
            self.log_ignored_file_filter(
                f"{include_var} is ignored",
                f"Select the files in the configuration of {self.linter_name}",
            )
        exclude_regexes = utils.normalize_regex_filter(self.filter_regex_exclude_linter)
        if len(exclude_regexes) == 0:
            return
        exclude_var = f"{self.name}_FILTER_REGEX_EXCLUDE"
        advice = f"Exclude the files in the configuration of {self.linter_name}"
        if (
            not self.has_project_exclude_forwarding()
            or not self.is_project_exclude_forwarding_active()
            or self.has_project_exclude_conflicting_args(self.cli_lint_user_args)
            or self.project_exclude_forwarding_skipped
        ):
            self.log_ignored_file_filter(f"{exclude_var} is ignored", advice)
            return
        directories = self.get_project_exclude_directories()
        if not any(
            utils.is_regex_excluding_more_than_directories(regex, directories)
            for regex in exclude_regexes
        ):
            return
        applied = {
            candidate: None
            for regex in exclude_regexes
            for candidate in utils.extract_dir_candidates_from_regex(regex)
            if candidate in directories
        }
        self.log_ignored_file_filter(
            (
                f"{exclude_var} is applied only to the folders {', '.join(applied)}"
                if len(applied) > 0
                else f"{exclude_var} is ignored"
            ),
            f"{advice}. Only whole folders can be excluded with this variable "
            "(ex: web/dist/)",
        )

    def log_ignored_file_filter(self, problem, advice):
        message = (
            f"{problem}: {self.linter_name} runs in project mode and finds the files "
            f"to lint by itself. {advice}"
        )
        self.log_linter_notice(f"⚠️ [Filters] {message}")
        self.tips.append({"category": "configuration", "message": message})

    # {{DIR}} is a bare directory name, matched by the tool at any nesting
    # level. A template that can not do that receives workspace-relative paths
    # instead: {{WORKSPACE}} because it builds an absolute path, {{DIR_PATH}}
    # because the tool anchors its patterns on the workspace root
    def project_exclude_template_uses_paths(self, template):
        return "{{WORKSPACE}}" in template or "{{DIR_PATH}}" in template

    def build_project_exclude_values(self, template):
        excluded_dirs = (
            self.get_project_exclude_directory_paths()
            if self.project_exclude_template_uses_paths(template)
            else self.get_project_exclude_directories()
        )
        return [
            template.replace("{{DIR_PATH}}", excluded_dir).replace(
                "{{DIR}}", excluded_dir
            )
            for excluded_dir in (
                excluded_dir.replace("\\", "/") for excluded_dir in excluded_dirs
            )
        ]

    # A path template emits one value per located directory, so a repository
    # with thousands of nested node_modules or __pycache__ can build a command
    # line argument above the Linux MAX_ARG_STRLEN limit (128 KiB for a single
    # argv entry), which makes execve fail with E2BIG and kills the linter.
    # Keep the shallowest paths, which cover the most files, and say how many
    # were dropped: the excess directories are simply analyzed, as before
    def limit_project_exclude_values(self, values):
        total = 0
        kept = []
        for value in sorted(values, key=lambda value: (value.count("/"), value)):
            total += len(value.encode("utf-8")) + 1
            if total > MAX_PROJECT_EXCLUDE_ARG_BYTES:
                break
            kept += [value]
        if len(kept) == len(values):
            return values
        self.log_project_exclude_forwarding(
            f"Only {len(kept)} of the {len(values)} excluded directory paths were "
            f"sent to {self.linter_name}: the command line argument would have "
            f"exceeded the {MAX_PROJECT_EXCLUDE_ARG_BYTES} bytes system limit. "
            f"The deepest ones are analyzed: exclude their parent directory to "
            f"skip them"
        )
        return sorted(kept)

    def read_workspace_file_lines(self, file_name):
        file_path = os.path.join(self.workspace, file_name)
        if not os.path.isfile(file_path):
            return []
        with open(file_path, encoding="utf-8") as file_handler:
            return [line.strip() for line in file_handler if line.strip() != ""]

    # Forward excluded directories to project-mode linters through their
    # native exclusion argument, when the descriptor declares one
    def build_project_exclude_arguments(self, cmd=None):
        if self.cli_lint_mode_project_exclude_arg_name is None:
            return []
        if len(self.get_project_exclude_directories()) == 0:
            return []
        arg_name = self.cli_lint_mode_project_exclude_arg_name
        # The config values come first: a regex starting with global inline
        # flags (ex: "(?x)") must stay at the start of the joined value
        seed_values = self.get_config_list_seed_values(cmd)
        seed_values += list(self.cli_lint_mode_project_exclude_seed_values)
        seed_values += self.pop_user_project_exclude_values(cmd)
        arg_value = self.cli_lint_mode_project_exclude_arg_value
        generated_values = self.build_project_exclude_values(arg_value)
        # .gitignored directories can be numerous (ex: one build folder per
        # package of a monorepo), so they are capped like path templates
        if (
            self.project_exclude_template_uses_paths(arg_value)
            or len(self.project_gitignored_name_directories) > 0
        ):
            generated_values = self.limit_project_exclude_values(generated_values)
        values = list(dict.fromkeys(seed_values + generated_values))
        values = self.replace_vars(values)
        if len(values) == 0:
            return []
        if self.cli_lint_mode_project_exclude_separator is not None:
            # Single occurrence with joined values (ex: --skip dir1,dir2)
            values = [self.cli_lint_mode_project_exclude_separator.join(values)]
        exclude_args = []
        for value in values:
            if arg_name == "":
                # Empty arg name: positional value (ex: ktlint '!**/node_modules/**')
                exclude_args += [value]
            elif arg_name.endswith("=") or arg_name.endswith(":"):
                exclude_args += [arg_name + value]
            else:
                exclude_args += [arg_name, value]
        arg_label = arg_name if arg_name != "" else "negated patterns"
        self.log_project_exclude_forwarding(
            f"Forwarded EXCLUDED_DIRECTORIES to {self.linter_name} through {arg_label} "
            f"(disable with {self.name}_FORWARD_EXCLUDED_DIRECTORIES: false)"
        )
        return exclude_args

    # Generic forwarding of excluded directories through an ignore file, driven
    # by the cli_lint_mode_project_exclude_ignore_file_* descriptor properties.
    # The generated file always lands in the report folder: MegaLinter never
    # writes inside the analyzed sources, as a file appearing then disappearing
    # there crashes the project-mode linters walking the tree at the same time
    def build_project_exclude_ignore_file_arguments(self, cmd):
        arg_name = self.cli_lint_mode_project_exclude_ignore_file_arg_name
        if arg_name is None:
            return []
        if len(self.get_project_exclude_directories()) == 0:
            return []
        if arg_name in cmd:
            self.project_exclude_forwarding_skipped = True
            return []
        seed_lines = []
        for seed_file in self.cli_lint_mode_project_exclude_ignore_file_seed_files:
            # Not deduplicated: in ignore files, the order of a repeated pattern
            # and a negation decides what is ignored
            seed_lines += self.read_workspace_file_lines(seed_file)
            if (
                len(seed_lines) > 0
                and not self.cli_lint_mode_project_exclude_ignore_file_merge_all_seeds
            ):
                break
        # Ignore files listed in the user config replace the default ones that
        # the generated file argument would make the tool forget (ex: v8r
        # ignorePatternFiles)
        pass_existing = (
            self.get_config_list_seed_values(cmd)
            or self.cli_lint_mode_project_exclude_ignore_file_pass_existing
        )
        ignore_args = []
        for existing_file in pass_existing:
            existing_path = os.path.join(self.workspace, existing_file)
            if os.path.isfile(existing_path):
                ignore_args += self.build_ignore_file_argument(arg_name, existing_path)
        ignore_args += self.build_ignore_file_argument(
            arg_name,
            self.build_project_exclude_ignore_file(
                f"{self.linter_name}-ignore-paths.txt",
                line_template=self.cli_lint_mode_project_exclude_arg_value,
                seed_lines=seed_lines,
            ),
        )
        return ignore_args

    # Argument names ending with = are concatenated with their value: required
    # for array options that would greedily consume following positionals
    # (ex: v8r --ignore-pattern-files=). Paths are passed relative to the
    # workspace (the linter CWD): some tools silently drop the patterns of an
    # ignore file referenced by absolute path (ex: v8r)
    def build_ignore_file_argument(self, arg_name, value):
        if os.path.isabs(value):
            try:
                value = os.path.relpath(value, self.workspace).replace("\\", "/")
            except ValueError:
                # Windows: the report folder can be on another drive than the workspace
                value = value.replace("\\", "/")
        if arg_name.endswith("=") or arg_name.endswith(":"):
            return [arg_name + value]
        return [arg_name, value]

    # Hook for linter classes forwarding excluded directories through a
    # generated configuration, called in project lint mode when forwarding
    # is active
    def manage_excluded_directories_config(self, cmd):
        return cmd

    def has_project_exclude_conflicting_args(self, cmd):
        conflicting_args = [
            arg
            for arg in self.cli_lint_mode_project_exclude_conflicting_args
            if arg in cmd
        ]
        if len(conflicting_args) == 0:
            return False
        self.log_project_exclude_forwarding(
            f"EXCLUDED_DIRECTORIES are not forwarded to {self.linter_name}: "
            f"{', '.join(conflicting_args)} can not be combined with the forwarding"
        )
        return True

    # A single-occurrence exclusion argument (joined values) already set by the
    # user in ARGUMENTS would be overridden by the generated one, or override
    # it (phpcs --ignore= keeps the first one): remove it from the command
    # line and return its value, merged first in the generated occurrence
    def pop_user_project_exclude_values(self, cmd):
        arg_name = self.cli_lint_mode_project_exclude_arg_name
        if cmd is None or self.cli_lint_mode_project_exclude_separator is None:
            return []
        if arg_name == "":
            return []
        bare_arg_name = arg_name.rstrip("=:")
        value_prefixes = self.get_cli_argument_value_prefixes(arg_name)
        values = []
        index = 0
        while index < len(cmd):
            arg = cmd[index]
            if (
                arg == bare_arg_name
                and index + 1 < len(cmd)
                and not cmd[index + 1].startswith("-")
            ):
                values += [cmd[index + 1]]
                del cmd[index : index + 2]
            elif arg.startswith(value_prefixes):
                prefix = next(p for p in value_prefixes if arg.startswith(p))
                values += [arg[len(prefix) :]]
                del cmd[index]
            else:
                index += 1
        return [value for value in values if value != ""]

    # Config files where the user may define the setting that the exclusion
    # argument replaces: the one MegaLinter resolved, else the one passed by the
    # user in ARGUMENTS, then the files the linter discovers itself. Reading a
    # file the linter does not use can only exclude more, never less
    def get_project_exclude_config_files(self, cmd=None):
        config_files = []
        if self.final_config_file is not None:
            config_files += [self.final_config_file]
        elif cmd is not None and self.cli_config_arg_name != "":
            user_config_file = self.find_cli_argument_value(
                cmd, self.cli_config_arg_name
            )
            if user_config_file is not None:
                config_files += [user_config_file]
        config_files += self.cli_lint_mode_project_exclude_config_files
        config_paths = []
        for config_file in config_files:
            config_path = (
                config_file
                if os.path.isabs(config_file)
                else os.path.join(self.workspace, config_file)
            )
            if os.path.isfile(config_path) and config_path not in config_paths:
                config_paths += [config_path]
        return config_paths

    # Entries of the user config setting that the exclusion argument would
    # replace, located by the cli_lint_mode_project_exclude_config_key dotted
    # key path(s): the first config file defining one of them wins
    def get_config_list_seed_values(self, cmd=None):
        if self.cli_lint_mode_project_exclude_config_key is None:
            return []
        key_paths = self.cli_lint_mode_project_exclude_config_key
        if isinstance(key_paths, str):
            key_paths = [key_paths]
        for config_path in self.get_project_exclude_config_files(cmd):
            config_content = utils.load_config_file_content(config_path)
            for key_path in key_paths:
                values = self.normalize_config_seed_values(
                    utils.find_config_key_value(config_content, key_path.split("."))
                )
                if len(values) > 0:
                    return values
        return []

    def normalize_config_seed_values(self, value):
        if isinstance(value, list):
            return [str(item) for item in value if str(item).strip() != ""]
        if not isinstance(value, str) or value.strip() == "":
            return []
        if self.cli_lint_mode_project_exclude_separator == "|":
            # A regex is kept whole. A multi-line one is a verbose regex (black
            # compiles it with re.VERBOSE): closed on a new line so that a
            # trailing comment does not swallow the joined alternatives, and
            # grouped unless it starts with global inline flags, which must
            # stay at the start of the joined regex
            value = value.strip()
            if "\n" not in value:
                return [value]
            if re.match(r"\(\?[aiLmsux]+\)", value):
                return [value + "\n"]
            return [f"(?:{value}\n)"]
        # Comma or newline separated lists (ex: flake8 extend-exclude, pylint ignore)
        return [item.strip() for item in re.split(r"[,\n]", value) if item.strip()]

    # Value of a CLI argument in a command line, given as "name value",
    # "name=value", or concatenated when the argument name ends with = or :
    def find_cli_argument_value(self, cmd, arg_name):
        bare_arg_name = arg_name.rstrip("=:")
        value_prefixes = self.get_cli_argument_value_prefixes(arg_name)
        for index, arg in enumerate(cmd):
            if arg == bare_arg_name and index + 1 < len(cmd):
                return cmd[index + 1]
            if arg.startswith(value_prefixes):
                prefix = next(p for p in value_prefixes if arg.startswith(p))
                return arg[len(prefix) :]
        return None

    # Prefixes of an argument holding its value: "--name=", plus the argument
    # name itself when it ends with = or : (ex: "--ignore=", "-config:")
    def get_cli_argument_value_prefixes(self, arg_name):
        bare_arg_name = arg_name.rstrip("=:")
        prefixes = [bare_arg_name + "="]
        if arg_name != bare_arg_name:
            prefixes += [arg_name]
        return tuple(dict.fromkeys(prefixes))

    # Locate the value of a CLI argument in a command line
    def find_cli_argument_value_index(self, cmd, arg_names):
        for index, arg in enumerate(cmd):
            if arg in arg_names and index + 1 < len(cmd):
                return index + 1
        return None

    def replace_or_append_cli_argument(self, cmd, value_index, arg_name, value):
        if value_index is not None:
            cmd[value_index] = value
        else:
            cmd += [arg_name, value]
        return cmd

    def write_report_generated_file(self, file_name, content_lines):
        file_path = os.path.join(self.report_folder, file_name)
        os.makedirs(self.report_folder, exist_ok=True)
        with open(file_path, "w", encoding="utf-8") as file_handler:
            file_handler.write("\n".join(content_lines) + "\n")
        return file_path

    # Write a generated ignore file merging seed lines with excluded
    # directories, for linters whose exclusions can only come from a file
    def build_project_exclude_ignore_file(
        self, file_name, line_template="{{DIR}}/", seed_lines=None, seed_file_name=None
    ):
        lines = list(seed_lines or [])
        if seed_file_name is not None:
            lines += self.read_workspace_file_lines(seed_file_name)
        # Same {{DIR}} / {{DIR_PATH}} contract as build_project_exclude_arguments.
        # replace_vars is applied to the generated lines only, so that a
        # {{WORKSPACE}} template resolves without touching the seeded user lines
        for line in self.replace_vars(self.build_project_exclude_values(line_template)):
            if line not in lines:
                lines.append(line)
        exclude_file = os.path.join(self.report_folder, file_name)
        os.makedirs(self.report_folder, exist_ok=True)
        with open(exclude_file, "w", encoding="utf-8") as file_handler:
            file_handler.write("\n".join(lines) + "\n")
        self.log_project_exclude_forwarding(
            f"Generated {exclude_file} to forward EXCLUDED_DIRECTORIES to "
            f"{self.linter_name} "
            f"(disable with {self.name}_FORWARD_EXCLUDED_DIRECTORIES: false)"
        )
        return exclude_file

    def get_sarif_output_file(self):
        return self.report_folder + os.sep + "sarif" + os.sep + self.name + ".sarif"

    # Manage SARIF arguments
    def get_sarif_arguments(self):
        if self.can_output_sarif is True and self.output_sarif is True:
            self.sarif_output_file = self.get_sarif_output_file()
            os.makedirs(os.path.dirname(self.sarif_output_file), exist_ok=True)
            self.cli_sarif_args = self.replace_vars(self.cli_sarif_args)
            return self.cli_sarif_args
        return []

    # Mandatory for the active linters of MegaLinter: a linter that finds nothing to count
    # says so with single_error
    def can_count_errors(self) -> bool:
        linter_class = type(self)
        if linter_class.get_total_number_errors is not Linter.get_total_number_errors:
            return True
        if self.cli_lint_errors_count in ("regex_number", "regex_count", "regex_sum"):
            return self.cli_lint_errors_regex is not None
        if self.cli_lint_errors_count == "sarif_conversion":
            return (
                self.sarif_text_regex is not None
                or self.sarif_unified_diff is True
                or linter_class.convert_output_to_sarif
                is not Linter.convert_output_to_sarif
            )
        return self.cli_lint_errors_count is not None

    # Find number of errors in linter stdout log
    def get_total_number_errors(self, stdout: str):
        # Nothing to count in the log nor in the SARIF: a failure is one error
        if self.cli_lint_errors_count == "single_error":
            return 0 if self.status == "success" else 1
        total_errors = self.get_result_count(
            stdout, "error", "cli_lint_errors_count", "cli_lint_errors_regex"
        )

        # Return result if found, else default value according to status
        if total_errors > 0:
            return total_errors
        if self.cli_lint_errors_count is not None and self.output_sarif is False:
            logging.warning(
                f"Unable to get number of errors with {self.cli_lint_errors_count} "
                f"and {str(self.cli_lint_errors_regex)}"
            )

        # If no regex is defined, return 0 errors if there is a success or 1 error if there are any
        if self.status == "success":
            return 0
        else:
            return 1

    # Find number of warnings in linter stdout log
    def get_total_number_warnings(self, stdout: str):
        total_warnings = self.get_result_count(
            stdout, "warning", "cli_lint_warnings_count", "cli_lint_warnings_regex"
        )

        if self.cli_lint_warnings_count is not None and total_warnings is None:
            logging.warning(
                f"Unable to get number of warnings with {self.cli_lint_warnings_count} "
                f"and {str(self.cli_lint_warnings_regex)}"
            )

        if total_warnings is None:
            total_warnings = 0

        return total_warnings

    # Find number of results by level in linter stdout log
    def get_result_count(
        self, stdout: str, level: str, count_property: str, regex_property: str
    ):
        total_result = 0

        # Count using SARIF output file
        if self.output_sarif is True:
            return self.get_sarif_result_count(stdout, level)
        # Count the results of the conversion of the linter log to SARIF
        elif self.cli_lint_errors_count == "sarif_conversion":
            return self.get_converted_result_count(stdout, level)
        # Get number with a single regex. Used when linter prints out Found _ errors/warnings
        elif getattr(self, count_property) == "regex_number":
            reg = self.get_regex(getattr(self, regex_property))
            m = re.search(reg, utils.normalize_log_string(stdout))
            if m:
                total_result = int(m.group(1))
        # Count the number of occurrences of a regex corresponding to
        # an error or warning in linter log (parses linter log)
        elif getattr(self, count_property) == "regex_count":
            reg = self.get_regex(getattr(self, regex_property))
            total_result = len(re.findall(reg, utils.normalize_log_string(stdout)))
        # Sum of all numbers found in linter logs with a regex.
        # Found when each file prints out total number of errors or warnings
        elif getattr(self, count_property) == "regex_sum":
            # A plugin may count its warnings with its errors regex only
            reg = self.get_regex(
                getattr(self, regex_property) or self.cli_lint_errors_regex
            )
            matches = re.findall(reg, utils.normalize_log_string(stdout))
            total_result = sum(int(m) for m in matches)
        # Count all lines of the linter log
        elif getattr(self, count_property) == "total_lines":
            total_result = sum(
                not line.isspace() and line != "" for line in stdout.splitlines()
            )
        # Count number of results in sarif format
        elif getattr(self, count_property) == "sarif":
            sarif = None
            sarif_stdout = utils.find_json_in_stdout(stdout)
            try:
                sarif = json.loads(sarif_stdout)
            except ValueError as e:
                logging.warning(f"Unable to parse sarif ({str(e)}):" + stdout)
            if sarif and sarif["runs"]:
                for run in sarif["runs"]:
                    for result in run["results"]:
                        if result["level"] == level and not utils_sarif.is_suppressed(
                            result
                        ):
                            total_result += 1
            else:
                logging.warning("Unable to find results in:" + stdout)
        return total_result

    # The warnings of a successful run are only counted with SARIF_REPORTER: most of the
    # converted linters report them on every run, which would never be a success anymore
    def get_converted_result_count(self, stdout: str, level: str):
        if level == sarif_builder.LEVEL_WARNING and self.last_return_code in (0, None):
            return 0
        sarif_log = self.convert_output_to_sarif(stdout)
        if sarif_log is None:
            return 0
        return sum(
            self.get_counted_level(result["level"]) == level
            for run in sarif_log.runs
            for result in run.results
        )

    # Level under which a SARIF result is counted. When a linter fails because of its
    # warnings or notes too (cli_lint_errors_levels), they are errors
    def get_counted_level(self, result_level: str) -> str:
        if result_level == sarif_builder.LEVEL_ERROR or (
            result_level in self.cli_lint_errors_levels
            and self.last_return_code not in (0, None)
        ):
            return sarif_builder.LEVEL_ERROR
        # "note" and "none" levels are counted as warnings
        # https://docs.oasis-open.org/sarif/sarif/v2.1.0/errata01/os/sarif-v2.1.0-errata01-os-complete.html#_Toc141790898
        return sarif_builder.LEVEL_WARNING

    def get_sarif_result_count(self, stdout: str, level: str):
        total_result = 0

        try:
            # SARIF is in MegaLinter named file
            if self.sarif_output_file is not None and os.path.isfile(
                self.sarif_output_file
            ):
                with open(self.sarif_output_file, "r", encoding="utf-8") as sarif_file:
                    sarif_output = yaml.safe_load(sarif_file)
                    # SARIF is in default output file
            elif self.sarif_default_output_file is not None and os.path.isfile(
                self.sarif_default_output_file
            ):
                with open(
                    self.sarif_default_output_file, "r", encoding="utf-8"
                ) as sarif_file:
                    sarif_output = yaml.safe_load(sarif_file)
                    # SARIF is in stdout
            else:
                # SARIF is in stdout
                sarif_output = yaml.safe_load(stdout)

            for run in sarif_output["runs"]:
                rule_default_level_map = {}

                if "rules" in run["tool"]["driver"]:
                    for rule in run["tool"]["driver"]["rules"]:
                        if (
                            "defaultConfiguration" in rule
                            and "level" in rule["defaultConfiguration"]
                        ):
                            rule_default_level_map[rule["id"]] = rule[
                                "defaultConfiguration"
                            ]["level"]

                for result in run["results"]:
                    if utils_sarif.is_suppressed(result):
                        continue
                    # If the level property does not exist, the default value is the one
                    # of the rule, then warning
                    # https://json.schemastore.org/sarif-2.1.0.json
                    result_level = result.get("level") or rule_default_level_map.get(
                        result.get("ruleId"), sarif_builder.LEVEL_WARNING
                    )
                    if self.get_counted_level(result_level) == level:
                        # A result may have no location (ex: roslynator compiler diagnostics)
                        total_result += (
                            len(result["locations"]) if "locations" in result else 1
                        )

            return total_result
        except Exception as e:
            total_result = 1
            logging.error(
                f"Error while getting total {level}s from SARIF output.\nError:"
                + str(e)
                + "\nstdout: "
                + stdout
            )
            return total_result

    # Build the CLI command to get linter version (can be overridden if --version is not the way to get the version)
    def build_version_command(self):
        cmd = [*self.cli_executable_version]
        if self.native_toolchain is not None:
            search_path = self.native_search_path()
        else:
            search_path = self.linter_environment(os.environ).get("PATH")
        cli_absolute = shutil.which(cmd[0], path=search_path)
        if cli_absolute is not None:
            cmd[0] = cli_absolute
        cmd += self.cli_version_extra_args
        if self.cli_version_arg_name != "":
            cmd += [self.cli_version_arg_name]
        return cmd

    # Build the CLI command to get linter version (can be overridden if --version is not the way to get the version)
    def build_help_command(self):
        cmd = [*self.cli_executable_help]
        cmd += self.cli_help_extra_args
        cmd += [self.cli_help_arg_name]
        return cmd

    # Provide additional details in text reporter logs
    # noinspection PyMethodMayBeStatic
    def complete_text_reporter_report(self, _reporter_self):
        return []

    def pre_test(self, test_name):
        pass

    def post_test(self, test_name):
        pass
