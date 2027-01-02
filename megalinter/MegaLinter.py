#!/usr/bin/env python3
"""
Main MegaLinter class, encapsulating all linters process and reporting

"""

import argparse
import logging
import multiprocessing as mp
import os
import shutil
import sys
import threading
from multiprocessing.pool import ThreadPool
from shutil import copytree
from uuid import uuid1

import git
from megalinter import (
    Linter,
    config,
    flavor_factory,
    linter_factory,
    plugin_factory,
    pre_post_factory,
    utils,
)
from megalinter.alpaca import alpaca
from megalinter.ci_providers import apply_jenkins_ci_vars, get_ci_provider
from megalinter.constants import (
    DEFAULT_DOCKER_WORKSPACE_DIR,
    DEFAULT_REPORT_FOLDER_NAME,
    ML_DOC_URL,
)
from megalinter.logger import display_header, initialize_logger, manage_upgrade_message
from megalinter.native import selection as native_selection
from megalinter.native.context import (
    RUNNER_COMMAND,
    NativeError,
    is_native_mode,
    require_git_bash,
)
from megalinter.native.download import DownloadError
from megalinter.native.installer import NativeInstaller, host_version_matches
from megalinter.native.resolve import spec_from_linter
from megalinter.prerun_report import run_prerun
from megalinter.removed_linters import (
    REMOVED_LINTERS_DOC_URL,
    find_removed_references,
)
from megalinter.utils_reporter import (
    build_native_suggestion,
    log_section_end,
    log_section_start,
    register_user_notification,
)

# Timeout (in seconds) for the "git ls-files" call listing gitignored files.
# The call normally completes in under a second even on large repos, but it can
# hang indefinitely on I/O when the workspace is bind-mounted from Windows into
# a WSL2-backed container (Docker Desktop / podman machine). 120s is generous
# enough to avoid false positives while still bounding the worst case, and is
# in line with other bounded calls in this codebase (30s HTTP timeouts).
GIT_LS_FILES_TIMEOUT_SECONDS = 120
# Total size of the .gitignored directories forwarded to project-mode
# linters: every directory becomes a value in their command lines or generated
# configs, which must stay far below the system argument size limits
MAX_GITIGNORED_DIRECTORIES_BYTES = 32 * 1024

REMOVED_LINTERS_NOTIFICATION_KEY = "removed_linters_references"
REMOVED_LINTERS_NOTIFICATION_TEMPLATE = (
    "⚠️ Your configuration references items that have been removed from "
    "MegaLinter and are ignored: {values}. "
    "See [Removed linters]({doc_url}) to find their replacements."
)


# Runs a group of linters in a thread of the pool
def run_linters_group(linters):
    for linter in linters:
        # Skip console reporter in the threads: output is produced by the main
        # thread to avoid interleaved CI log section markers
        linter.run(
            run_commands_before_linters=False,
            run_commands_after_linters=False,
            skip_console_reporter=True,
        )
        # Pre-cache linter version in parallel, so the console report of the
        # main thread does not need to run the linter executables one by one
        linter.get_linter_version()


# Main MegaLinter class, orchestrating files collection, linter processes and reporters
class Megalinter:
    # Constructor: Load global config, linters & compute file extensions
    def __init__(self, params=None):
        if params is None:
            params = {}

        # Actionable advice and skipped linters, for the JSON report
        self.tips = []
        self.skipped_linters_details = []
        # Settings of an untrusted repository that can change the result, but were not used
        self.ignored_settings = []

        # Files of the commit, given by the native git hooks
        self.files_to_lint: list | None = None

        # megalinter_exec cli variables
        self.cli = params["cli"] if "cli" in params else False
        self.arg_input = None
        self.arg_output = None
        self.linter_version_only = None
        self.load_cli_vars()

        if "request_id" in params:
            self.request_id = params["request_id"]
        else:
            self.request_id = str(uuid1())

        # Initialization for lint request cases
        self.workspace = self.get_workspace(params)
        self.native_mode = is_native_mode()
        if self.native_mode is True:
            utils.add_workspace_replacements(self.workspace)
            if sys.platform == "win32":
                require_git_bash()
        # Do not send secrets to linter executables
        config.init_config(
            self.request_id, self.workspace, params, self.ignored_settings
        )

        # Map Jenkins CI env vars to native platform vars for comment reporters
        apply_jenkins_ci_vars(self.request_id)

        # Guess who's there ? :)
        if self.cli is True:
            alpaca(self.request_id)

        # Initialize runtime config
        self.github_workspace = config.get(
            self.request_id, "GITHUB_WORKSPACE", self.workspace
        )
        self.megalinter_flavor = flavor_factory.get_image_flavor()
        self.initialize_output()
        # Initialize logger + init logs
        if self.cli is True or os.environ.get("PYTEST_CURRENT_TEST", None) is not None:
            initialize_logger(self)
            manage_upgrade_message()
            display_header(self)
        # MegaLinter default rules location
        self.default_rules_location = utils.get_default_rules_location()
        # User-defined rules location
        self.linter_rules_path = self.github_workspace + os.path.sep + ".github/linters"

        self.ignore_gitignore_files = True
        self.ignore_generated_files = False
        self.validate_all_code_base = True
        self.prerun = False
        self.prerun_report = None
        self.filter_regex_include = None
        self.filter_regex_exclude = None
        self.default_linter_activation = True
        self.output_sarif = False
        self.result_message = ""
        # Generic user notifications raised during the run. Each entry is
        # keyed by a stable id and holds a template, a list of collected
        # values, and optional extra placeholders. Rendered once per id by
        # console and PR comment reporters via `build_user_notifications()`.
        self.user_notifications: dict = {}

        # Get enable / disable vars
        self.enable_descriptors = config.get_list(self.request_id, "ENABLE", [])
        self.enable_linters = config.get_list(self.request_id, "ENABLE_LINTERS", [])
        self.disable_descriptors = config.get_list(self.request_id, "DISABLE", [])
        self.disable_linters = config.get_list(self.request_id, "DISABLE_LINTERS", [])
        self.enable_disable_linters_priority = config.get(
            self.request_id, "ENABLE_DISABLE_LINTERS_PRIORITY", "ENABLE"
        ).upper()
        self.enable_errors_linters = config.get_list(
            self.request_id, "ENABLE_ERRORS_LINTERS", []
        )
        self.disable_errors_linters = config.get_list(
            self.request_id, "DISABLE_ERRORS_LINTERS", []
        )
        self.manage_default_linter_activation()
        self.check_removed_linters_references()
        self.apply_fixes = config.get_list(self.request_id, "APPLY_FIXES", "none")
        self.show_elapsed_time = (
            config.get(self.request_id, "SHOW_ELAPSED_TIME", "true") == "true"
        )
        # In case SARIF is active, convert results into human readable text for logs
        self.sarif_to_human = (
            config.get(self.request_id, "SARIF_TO_HUMAN", "true") == "true"
        )
        # Load optional configuration
        self.load_config_vars()
        # Runtime properties
        self.reporters = []
        self.linters: list[Linter] = []
        self.active_linters: list[Linter] = []
        self.missing_flavor_linters: list[Linter] = []
        self.all_diff_files = []
        self.found_files_count = 0
        self.kept_files = []
        self.ignored_files = []
        self.file_extensions = []
        self.file_names_regex = []
        self.status = "success"
        self.return_code = 0
        self.has_git_extraheader = False
        self.has_updated_sources = 0
        self.updated_sources_baseline = None
        self.updated_sources_files = []
        self.updated_sources_failure = False
        self.fail_if_updated_sources = self.read_fail_if_updated_sources()
        self.flavor_suggestions = None
        self.native_suggestion = None

        # Initialize plugins. Their descriptors belong to this run: in native mode, the folder of
        # MegaLinter is shared by all the repositories of the machine
        self.plugin_descriptors = {}
        self.pre_commands_results = pre_post_factory.run_pre_commands(
            self, "before_plugins"
        )
        # Standalone single-linter images embed only their built-in linter, that a
        # plugin can not provide: skip plugin descriptors download and install commands
        if config.get(self.request_id, "SINGLE_LINTER", "") == "":
            plugin_descriptors = plugin_factory.initialize_plugins(self.request_id)
            if plugin_descriptors is None:
                config.add_ignored_setting(self.ignored_settings, "PLUGINS")
            else:
                self.plugin_descriptors = plugin_descriptors
        else:
            logging.debug(
                "[Plugins] Skipped plugins initialization (single linter image)"
            )

        # Copy node_modules in current folder if necessary
        internal_node_modules = "/node-deps/node_modules"
        if (
            os.path.isdir(internal_node_modules)
            and len(os.listdir(internal_node_modules)) > 0
            and pre_post_factory.has_npm_or_yarn_commands(self.request_id)
            and config.get(self.request_id, "COPY_NODE_MODULES_IN_WORKSPACE", "")
            == "true"
        ):
            workspace_node_modules = os.path.join(self.workspace, "node_modules")
            copytree(internal_node_modules, workspace_node_modules, dirs_exist_ok=True)
            # Update PATH & NODE_PATH so node_modules of the currently analyzed workspace is used
            # swapped_path = config.get(self.request_id, "PATH").replace(
            #     f"{internal_node_modules}/.bin", f"{workspace_node_modules}/.bin"
            # )
            # config.set(self.request_id, "PATH", swapped_path)
            # config.set(self.request_id, "NODE_PATH", workspace_node_modules)
            logging.info(
                "[pre] node.js related PRE_COMMANDS found: copy MegaLinter "
                f"internal node_modules ({internal_node_modules}) into "
                f"workspace node_modules ({workspace_node_modules})"
                # f"swap PATH to {swapped_path} and "
                # f"swap NODE_PATH to {workspace_node_modules}."
            )

        # Run user-defined commands
        self.pre_commands_results += pre_post_factory.run_pre_commands(self)
        self.post_commands_results = []
        # Initialize linters and gather criteria to browse files
        self.load_linters()
        self.compute_file_extensions()
        # Load MegaLinter reporters
        self.load_reporters()
        logging.info(log_section_end(self.request_id, "megalinter-init"))

    # Collect files, run linters on them and write reports
    def run(self):
        # Manage case where we only want to return standalone linter version
        if self.linter_version_only is True:
            standalone_linter = self.linters[0]
            linter_version = standalone_linter.get_linter_version()
            logging.info(f"{standalone_linter.name}: {linter_version}")
            return

        # Collect files for each identified linter
        logging.info(
            log_section_start(
                self.request_id,
                "megalinter-file-listing",
                "MegaLinter now collects the files to analyse",
            )
        )
        self.collect_files()

        # Process linters serial or parallel according to configuration
        self.active_linters = []
        linters_do_fixes = False
        for linter in self.linters:
            if linter.is_active is True:
                self.active_linters += [linter]
                if linter.apply_fixes is True:
                    linters_do_fixes = True

        if linters_do_fixes is True or self.fail_if_updated_sources is True:
            logging.info(
                "FAIL_IF_UPDATED_SOURCES is "
                + (
                    "active: MegaLinter will fail if sources are updated by linters or POST_COMMANDS"
                    if self.fail_if_updated_sources is True
                    else "not active: sources updated by linters will not fail the run"
                )
            )

        # Display warning if selected flavors doesn't match all linters
        if (
            flavor_factory.check_active_linters_match_flavor(
                self.active_linters, self.request_id
            )
            is False
        ):
            # Remove linters that are not existing in the flavor, but remember them:
            # a custom flavor for this project must contain them. Repository linters are
            # left out of flavors on purpose, and missing them gives no warning either
            self.missing_flavor_linters = [
                linter
                for linter in self.active_linters
                if linter.is_active is False
                and not flavor_factory.are_all_repository_linters([linter.name])
            ]
            self.active_linters = [
                linter for linter in self.active_linters if linter.is_active is True
            ]

        # Prerun analysis mode: display the matching linters, output the
        # configuration suggestions and stop before running any linter
        if self.prerun is True:
            for reporter in self.reporters:
                # Only the console reporter: other reporters (webhooks, Redis...)
                # must not be notified by an analysis-only run
                if reporter.name == "CONSOLE" and reporter.is_active:
                    reporter.initialize()
            self.prerun_report = run_prerun(self)
            self.before_exit()
            config.delete(self.request_id)
            return

        # Not when the linters are loaded: --install-linters would also run the host tools
        if self.native_mode is True:
            for linter in self.active_linters:
                self.check_host_linter_version(linter, linter.native_pinned_version)

        # Initialize reports
        for reporter in self.reporters:
            reporter.initialize()

        active_descriptor_ids = []

        for active_linter in self.active_linters:
            if active_linter.descriptor_id not in active_descriptor_ids:
                active_descriptor_ids += [active_linter.descriptor_id]

        for active_descriptor_id in active_descriptor_ids:
            pre_post_factory.run_descriptor_pre_commands(self, active_descriptor_id)

        # The push of the fixes needs the baseline even when no linter applies fixes.
        # Not on GitHub, where the workflows commit when has_updated_sources is 1
        if (
            linters_do_fixes is True
            or self.fail_if_updated_sources is True
            or (
                self.are_fixes_requested()
                and not config.exists(self.request_id, "GITHUB_REPOSITORY")
            )
        ):
            self.updated_sources_baseline = utils.snapshot_updated_files(
                self.github_workspace
            )

        ran_parallel = (
            config.get(self.request_id, "PARALLEL", "true") == "true"
            and len(self.active_linters) > 1
        )
        if ran_parallel:
            for active_linter in self.active_linters:
                pre_post_factory.run_linter_pre_commands(
                    active_linter.master, active_linter, run_before_linters=True
                )

            # Locate the excluded directories to forward once, before the linter
            # threads start: otherwise several of them could walk the workspace at
            # the same time, before the first walk fills the cache. Done after the
            # linter pre-commands so the directories they create are taken into
            # account
            self.prepare_project_exclude_directories()

            self.process_linters_parallel(self.active_linters, linters_do_fixes)

            for active_linter in self.active_linters:
                pre_post_factory.run_linter_post_commands(
                    active_linter.master, active_linter, run_after_linters=True
                )
        else:
            self.process_linters_serial(self.active_linters)

        for active_descriptor_id in active_descriptor_ids:
            pre_post_factory.run_descriptor_post_commands(self, active_descriptor_id)

        # Update main MegaLinter status according to results of linters run
        for linter in self.linters:
            if linter.status != "success":
                # Not blocking linter error
                if linter.return_code == 0:
                    if self.status == "success":
                        self.status = "warning"
                # Blocking error
                else:
                    self.status = "error"
            # Blocking linter error
            if linter.return_code > 0:
                self.return_code = linter.return_code

        # Sort linters before reports production
        self.linters = sorted(
            self.linters, key=lambda lamb: (lamb.descriptor_id, lamb.name)
        )

        # Produce console linter reports in main process for parallel runs.
        # When linters run in parallel workers, console output (including CI
        # log section markers like ::group::/::endgroup::) would be interleaved
        # across linters, breaking CI log sections. By deferring to the main
        # process, output is sequential and sections are properly nested.
        if ran_parallel:
            for linter in self.linters:
                if linter.is_active is True:
                    for reporter in linter.reporters:
                        if reporter.name == "CONSOLE" and reporter.is_active:
                            try:
                                reporter.produce_report()
                            except Exception as e:
                                logging.error(
                                    "Unable to process reporter "
                                    + reporter.name
                                    + str(e)
                                )

        # Check if a MegaLinter flavor can be used for this repo, except if:
        # - FLAVOR_SUGGESTIONS: false is defined
        # - VALIDATE_ALL_CODE_BASE is false, or diff failed (we don't have all the files to calculate the suggestion)
        # - native mode, where flavors (Docker images) do not apply
        if (
            self.validate_all_code_base is True
            and config.get(self.request_id, "FLAVOR_SUGGESTIONS", "true") == "true"
            and not flavor_factory.is_custom_flavor()
            and self.native_mode is not True
        ):
            self.flavor_suggestions = flavor_factory.get_megalinter_flavor_suggestions(
                self.active_linters, self.missing_flavor_linters
            )

        self.native_suggestion = build_native_suggestion(
            self.request_id, self.native_mode
        )

        # Run user-defined commands
        self.post_commands_results = pre_post_factory.run_post_commands(self)

        self.manage_updated_sources()
        self.collect_ignored_settings()

        # Generate reports
        for reporter in self.reporters:
            self.produce_reporter_report(reporter)
        # Process commands before closing MegaLinter
        self.before_exit()
        # Manage return code
        self.check_results()

    # The result of the linters is known: a report that can not be sent changes neither the exit
    # code, nor the other reports
    @staticmethod
    def produce_reporter_report(reporter):
        try:
            reporter.produce_report()
        except Exception as e:
            logging.error(f"[{reporter.name}] Unable to produce the report: {e}")
            logging.debug(f"[{reporter.name}] Error detail:", exc_info=True)

    # noinspection PyMethodMayBeStatic
    def prepare_project_exclude_directories(self):
        forwarding_linters = [
            active_linter
            for active_linter in self.active_linters
            if active_linter.cli_lint_mode == "project"
            and active_linter.has_project_exclude_forwarding()
            and active_linter.is_project_exclude_forwarding_active()
        ]
        if len(forwarding_linters) == 0:
            return
        # Prime the cache with the union of what every linter looks for: linters
        # only differ by the candidates extracted from their FILTER_REGEX_EXCLUDE,
        # so a single walk then serves all of them from the cache
        searched = set()
        for linter in forwarding_linters:
            searched |= linter.get_project_exclude_search_entries()[0]
        utils.find_workspace_excluded_directories(
            self.request_id, self.workspace, searched
        )
        for linter in forwarding_linters:
            linter.compute_project_exclude_directories()

    def process_linters_serial(self, active_linters):
        for linter in active_linters:
            linter.run()

    # All cores are used in CI, where the runner is dedicated to the job. On a
    # developer machine one core is kept free, so it stays responsive while
    # MegaLinter runs
    def get_parallel_process_number(self):
        if config.exists(self.request_id, "PARALLEL_PROCESS_NUMBER"):
            process_number = config.get_int(self.request_id, "PARALLEL_PROCESS_NUMBER")
            if process_number < 1:
                raise config.ConfigurationError(
                    "PARALLEL_PROCESS_NUMBER must be at least 1 "
                    f"(current value: {process_number})"
                )
            logging.info(
                f"Processing linters on [{str(process_number)}] parallel cores… "
                "(according to variable PARALLEL_PROCESS_NUMBER)"
            )
            return process_number
        cpu_count = mp.cpu_count()
        if utils.is_ci():
            process_number = cpu_count
            free_core_info = ""
        else:
            process_number = max(1, cpu_count - 1)
            free_core_info = (
                f" of [{str(cpu_count)}], one core is kept free outside CI"
                if process_number < cpu_count
                else ""
            )
        logging.info(
            f"Processing linters on [{str(process_number)}] parallel cores"
            f"{free_core_info}… "
            "(can be changed with variable PARALLEL_PROCESS_NUMBER)"
        )
        return process_number

    def process_linters_parallel(self, active_linters, linters_do_fixes):
        initial_groups = []
        follower_groups = {}
        if linters_do_fixes is True:
            # Fixer linters of a descriptor run first, serially in a single
            # group (they modify files), then the descriptor's check-only
            # linters are submitted as parallel single-linter groups once the
            # fixers are done, so they lint the fixed sources without being
            # needlessly serialized behind each other
            linters_by_descriptor = {}
            for linter in active_linters:
                descriptor_active_linters = linters_by_descriptor.get(
                    linter.descriptor_id, []
                )
                descriptor_active_linters += [linter]
                linters_by_descriptor[linter.descriptor_id] = descriptor_active_linters
            for descriptor_id, linters in linters_by_descriptor.items():
                fixers = [linter1 for linter1 in linters if linter1.apply_fixes is True]
                checkers = [
                    linter1 for linter1 in linters if linter1.apply_fixes is not True
                ]
                if len(fixers) > 0:
                    initial_groups += [fixers]
                    if len(checkers) > 0:
                        follower_groups[descriptor_id] = [
                            [linter1] for linter1 in checkers
                        ]
                else:
                    initial_groups += [[linter1] for linter1 in checkers]
        else:
            # If no fixes are applied, we don't care to run same languages linters at the same time
            for linter in active_linters:
                initial_groups += [[linter]]
        initial_groups = linter_factory.sort_linters_groups_by_speed(initial_groups)
        group_count = len(initial_groups) + sum(
            len(groups) for groups in follower_groups.values()
        )
        # Linters are sub-processes: a thread of the pool only waits for them, so all
        # the cores are used, and it starts instantly, where a worker process loaded
        # MegaLinter again. The linters, the configuration and the log handlers of
        # this process are shared with the threads. Never more threads than groups
        process_number = min(self.get_parallel_process_number(), group_count)
        pool = ThreadPool(process_number)
        pool_results = []
        lock = threading.RLock()
        pending_groups = {"count": 0}
        all_groups_processed = threading.Event()

        def on_group_processed(descriptor_id):
            # Runs in the pool result-handler thread: schedule the check-only
            # linters of a descriptor once its fixers group is done (or failed)
            with lock:
                for follower_group in follower_groups.pop(descriptor_id, []):
                    submit_group(follower_group)
                pending_groups["count"] -= 1
                if pending_groups["count"] == 0:
                    all_groups_processed.set()

        def submit_group(linter_group):
            with lock:
                pending_groups["count"] += 1
                descriptor_id = linter_group[0].descriptor_id
                result = pool.apply_async(
                    run_linters_group,
                    args=[linter_group],
                    callback=lambda res, d=descriptor_id: on_group_processed(d),
                    error_callback=lambda exc, d=descriptor_id: on_group_processed(d),
                )
                pool_results.append(result)

        # Display linter groups to be processed in parallel if logging is in DEBUG mode
        if logging.getLogger().isEnabledFor(logging.DEBUG):
            logging.debug("[MegaLinter] Linter groups to be processed in parallel:")
            for linter_group in initial_groups:
                logging.debug(
                    f"- {linter_group[0].descriptor_id}: "
                    + str([linter2.name for linter2 in linter_group])
                )
            for descriptor_id, groups in follower_groups.items():
                logging.debug(
                    f"- {descriptor_id} (after fixers): "
                    + str([group[0].name for group in groups])
                )
        # Add linter groups to pool
        for linter_group in initial_groups:
            submit_group(linter_group)
        if len(pool_results) > 0:
            all_groups_processed.wait()
        pool.close()
        pool.join()
        # The threads ran the linters in place: only raise the error of a failed group
        for pool_result in pool_results:
            pool_result.get()

    # noinspection PyMethodMayBeStatic
    def get_workspace(self, params):
        if "workspace" in params:
            self.arg_input = params["workspace"]
        if config.is_initialized_for(self.request_id):
            # Use stored config vars
            default_workspace = config.get(self.request_id, "DEFAULT_WORKSPACE", "")
            github_workspace = config.get(self.request_id, "GITHUB_WORKSPACE", "")
        else:
            # Use ENV vars
            default_workspace = config.get(None, "DEFAULT_WORKSPACE", "")
            github_workspace = config.get(None, "GITHUB_WORKSPACE", "")
        # Use CLI input argument
        if self.arg_input is not None:
            if os.path.isdir(self.arg_input):
                # Absolute directory
                return self.arg_input
            else:
                # Relative directory
                logging.debug(
                    f"[Context] workspace sent as input argument: {self.arg_input}"
                )
                assert os.path.isdir(
                    DEFAULT_DOCKER_WORKSPACE_DIR + "/" + self.arg_input
                ), (
                    f"--input directory not found at {DEFAULT_DOCKER_WORKSPACE_DIR}/"
                    + self.arg_input
                )
                return DEFAULT_DOCKER_WORKSPACE_DIR + "/" + self.arg_input
        # Github action run without override of DEFAULT_WORKSPACE and using DEFAULT_DOCKER_WORKSPACE_DIR
        elif (
            default_workspace == ""
            and github_workspace != ""
            and os.path.isdir(github_workspace + DEFAULT_DOCKER_WORKSPACE_DIR)
        ):
            logging.debug(
                "[Context] Github action run without override of DEFAULT_WORKSPACE - "
                + DEFAULT_DOCKER_WORKSPACE_DIR
            )
            return github_workspace + DEFAULT_DOCKER_WORKSPACE_DIR
        # Docker run with DEFAULT_WORKSPACE relative to the mounted folder
        elif default_workspace != "" and os.path.isdir(
            DEFAULT_DOCKER_WORKSPACE_DIR + os.path.sep + default_workspace
        ):
            logging.debug(
                "[Context] Docker run with DEFAULT_WORKSPACE in the mounted folder"
                f" - {DEFAULT_DOCKER_WORKSPACE_DIR}{os.path.sep + default_workspace}"
            )
            return DEFAULT_DOCKER_WORKSPACE_DIR + os.path.sep + default_workspace
        # Docker run with override of DEFAULT_WORKSPACE for test cases
        elif default_workspace != "" and os.path.isdir(default_workspace):
            logging.debug(
                f"[Context] Docker run test classes with override of DEFAULT_WORKSPACE - {default_workspace}"
            )
            return default_workspace
        # Docker run test classes without override of DEFAULT_WORKSPACE
        elif os.path.isdir(DEFAULT_DOCKER_WORKSPACE_DIR):
            logging.debug(
                "[Context] Docker run test classes without override of DEFAULT_WORKSPACE - "
                + DEFAULT_DOCKER_WORKSPACE_DIR
            )
            return DEFAULT_DOCKER_WORKSPACE_DIR
        # Github action with override of DEFAULT_WORKSPACE
        elif (
            default_workspace != ""
            and github_workspace != ""
            and os.path.isdir(github_workspace + os.path.sep + default_workspace)
        ):
            logging.debug(
                "[Context] Github action with override of DEFAULT_WORKSPACE"
                f" - {github_workspace + os.path.sep + default_workspace}"
            )
            return github_workspace + os.path.sep + default_workspace
        # Github action without override of DEFAULT_WORKSPACE and NOT using DEFAULT_DOCKER_WORKSPACE_DIR
        elif (
            default_workspace == ""
            and github_workspace != ""
            and github_workspace != "/"
            and os.path.isdir(github_workspace)
        ):
            logging.debug(
                "[Context] Github action without override of DEFAULT_WORKSPACE"
                f" and NOT using {DEFAULT_DOCKER_WORKSPACE_DIR}"
                f" - {github_workspace}"
            )
            return github_workspace
        # Unable to identify workspace
        else:
            raise FileNotFoundError(
                f"[Context] Unable to find a workspace to lint \n"
                f"DEFAULT_WORKSPACE: {default_workspace}\n"
                f"GITHUB_WORKSPACE: {github_workspace}"
            )

    # Manage CLI variables
    def load_cli_vars(self):
        if self.cli is False:
            return
        parser = argparse.ArgumentParser()
        parser.add_argument("--input", type=str, help="Input folder to lint")
        parser.add_argument("--output", type=str, help="Output file or directory")
        parser.add_argument(
            "--linterversion",
            nargs="?",
            const="yes",
            default=None,
            help="Collect version of standalone linter",
        )
        args, _unknown = parser.parse_known_args()
        # Input folder to lint
        if args.input:
            self.arg_input = args.input
        # Report folder or file
        if args.output:
            self.arg_output = args.output
        # Linter version
        if args.linterversion == "yes":
            self.linter_version_only = True

    @staticmethod
    def resolve_linter_rules_path(github_workspace, linter_rules_path_val):
        if linter_rules_path_val.startswith("http"):
            return linter_rules_path_val
        # A leading slash always means an absolute path, whatever the platform (#9606)
        is_absolute = os.path.isabs(
            linter_rules_path_val
        ) or linter_rules_path_val.startswith(("/", os.path.sep))
        workspace_path = github_workspace + os.path.sep + linter_rules_path_val
        if not is_absolute and os.path.isdir(workspace_path):
            return workspace_path
        if os.path.isdir(linter_rules_path_val):
            return linter_rules_path_val
        raise config.ConfigurationError(
            f"LINTER_RULES_PATH should be a valid directory ({linter_rules_path_val})"
        )

    # Manage configuration variables
    def load_config_vars(self):
        _sentinel = object()
        # Linter rules root path
        linter_rules_path_val = config.get(
            self.request_id, "LINTER_RULES_PATH", _sentinel
        )
        if linter_rules_path_val is not _sentinel:
            self.linter_rules_path = self.resolve_linter_rules_path(
                self.github_workspace, linter_rules_path_val
            )
        # Filtering regex (inclusion)
        if config.exists(self.request_id, "FILTER_REGEX_INCLUDE"):
            self.filter_regex_include = utils.get_regex_filter(
                self.request_id, "FILTER_REGEX_INCLUDE"
            )
        # Filtering regex (exclusion)
        if config.exists(self.request_id, "FILTER_REGEX_EXCLUDE"):
            self.filter_regex_exclude = utils.get_regex_filter(
                self.request_id, "FILTER_REGEX_EXCLUDE"
            )
        # Disable all fields validation if VALIDATE_ALL_CODEBASE is 'false'
        if config.get(self.request_id, "VALIDATE_ALL_CODEBASE") == "false":
            self.validate_all_code_base = False
        # Manage IGNORE_GITIGNORED_FILES
        _val = config.get(self.request_id, "IGNORE_GITIGNORED_FILES", _sentinel)
        if _val is not _sentinel:
            self.ignore_gitignore_files = _val == "true"
        # Manage IGNORE_GENERATED_FILES
        _val = config.get(self.request_id, "IGNORE_GENERATED_FILES", _sentinel)
        if _val is not _sentinel:
            self.ignore_generated_files = _val == "true"
        # Manage SARIF output
        if config.get(self.request_id, "SARIF_REPORTER", "") == "true":
            self.output_sarif = True
        # Prerun analysis mode: stop before running linters and output
        # configuration suggestions (see megalinter/prerun_report.py).
        # Not a .mega-linter.yml property (absent from the JSON schema): it
        # describes how a single run is launched, not the repo configuration
        if config.get(self.request_id, "MEGALINTER_PRERUN", "false") == "true":
            self.prerun = True

    # Calculate default linter activation according to env variables
    def manage_default_linter_activation(self):
        # If at least one language/linter is activated with VALIDATE_XXX , all others are deactivated by default
        if len(self.enable_descriptors) > 0 or len(self.enable_linters) > 0:
            self.default_linter_activation = False
        # V3 legacy variables
        for env_var in config.get(self.request_id):
            if env_var.startswith("VALIDATE_") and env_var != "VALIDATE_ALL_CODEBASE":
                if config.get(self.request_id, env_var) == "true":
                    self.default_linter_activation = False

    def add_tip(self, category, message):
        self.tips.append({"category": category, "message": message})

    # Warn once about linters and descriptors removed from previous major versions
    def check_removed_linters_references(self):
        removed_references = find_removed_references(
            config.get(self.request_id),
            self.enable_linters + self.disable_linters,
            self.enable_descriptors + self.disable_descriptors,
        )
        for removed_reference in removed_references:
            register_user_notification(
                self,
                key=REMOVED_LINTERS_NOTIFICATION_KEY,
                template=REMOVED_LINTERS_NOTIFICATION_TEMPLATE,
                value=removed_reference,
                extras={"doc_url": REMOVED_LINTERS_DOC_URL},
            )
            self.add_tip(
                "deprecation",
                f"{removed_reference} has been removed from MegaLinter: "
                f"remove it from your configuration. See {REMOVED_LINTERS_DOC_URL}",
            )

    # Warn about names of ENABLE_LINTERS / DISABLE_LINTERS matching no linter (typo...)
    def check_unknown_linters_references(self, known_linter_names):
        removed_references = find_removed_references(
            {}, self.enable_linters + self.disable_linters, []
        )
        unknown_references = sorted(
            {
                name
                for name in self.enable_linters + self.disable_linters
                if isinstance(name, str)
                and name not in known_linter_names
                and name not in removed_references
            }
        )
        if len(unknown_references) == 0:
            return
        message = (
            "ENABLE_LINTERS / DISABLE_LINTERS reference no linter available in "
            f"this MegaLinter image: {', '.join(unknown_references)}. Check their "
            "spelling in your configuration, see the "
            "[linters list](https://megalinter.io/latest/supported-linters/)"
        )
        logging.warning(message)
        self.add_tip("configuration", message)

    # Load and initialize all linters
    def load_linters(self):
        # Linters init params
        linter_init_params = {
            "master": self,
            "linter_rules_path": self.linter_rules_path,
            "default_rules_location": self.default_rules_location,
            "default_linter_activation": self.default_linter_activation,
            "enable_descriptors": self.enable_descriptors,
            "enable_linters": self.enable_linters,
            "disable_descriptors": self.disable_descriptors,
            "disable_linters": self.disable_linters,
            "enable_disable_linters_priority": self.enable_disable_linters_priority,
            "enable_errors_linters": self.enable_errors_linters,
            "disable_errors_linters": self.disable_errors_linters,
            "workspace": self.workspace,
            "github_workspace": self.github_workspace,
            "report_folder": self.report_folder,
            "apply_fixes": self.apply_fixes,
            "show_elapsed_time": self.show_elapsed_time,
            "output_sarif": self.output_sarif,
        }

        # Build linters from descriptor files
        # if flavor selected and no flavor suggestion, ignore linters that aren't in current flavor)
        if self.megalinter_flavor == "none":
            # Single linter docker image
            unique_linter = config.get(self.request_id, "SINGLE_LINTER")
            all_linters = linter_factory.list_linters_by_name(
                linter_init_params, [unique_linter]
            )
        elif (
            # Flavored MegaLinter
            self.megalinter_flavor != "all"
            and config.get(self.request_id, "FLAVOR_SUGGESTIONS", "true") != "true"
        ):
            all_linters = linter_factory.list_flavor_linters(
                linter_init_params, self.megalinter_flavor, self.plugin_descriptors
            )
        else:
            # main flavor
            all_linters = linter_factory.list_all_linters(
                linter_init_params, self.plugin_descriptors
            )

        # A single linter image only knows its own linter
        if self.megalinter_flavor != "none":
            self.check_unknown_linters_references(
                {linter.name for linter in all_linters}
            )

        skipped_linters = []
        activation_skip_reasons = {}
        # Remove inactive, disabled or skipped linters
        skip_cli_lint_modes = config.get_list(
            self.request_id, "SKIP_CLI_LINT_MODES", []
        )
        for linter in all_linters:
            linter.master = self
            # When only fetching standalone linter version (build-time call),
            # bypass activation filtering — the per-linter Docker image always
            # wants its single linter even if activation files are absent.
            if self.linter_version_only is True:
                self.linters += [linter]
                continue
            if (
                linter.is_active is False
                or linter.disabled is True
                or linter.cli_lint_mode in skip_cli_lint_modes
            ):
                skipped_linters += [linter.name]
                if linter.activation_skip_reason is not None:
                    activation_skip_reasons[linter.name] = linter.activation_skip_reason
                    self.add_tip(
                        "activation",
                        f"[Activation] {linter.name}: {linter.activation_skip_reason}",
                    )
                if linter.disabled is True:
                    disabled_reason = (
                        linter.disabled_reason
                        if linter.disabled_reason is not None
                        else "Undefined"
                    )
                    self.skipped_linters_details.append(
                        {
                            "key": linter.name,
                            "reason": f"disabled in MegaLinter: {disabled_reason}",
                        }
                    )
                    logging.warning(
                        f"{linter.name} has been disabled in MegaLinter for the following reason: "
                        + disabled_reason
                    )
                if linter.cli_lint_mode in skip_cli_lint_modes:
                    self.skipped_linters_details.append(
                        {
                            "key": linter.name,
                            "reason": f"CLI lint mode {linter.cli_lint_mode} is in SKIP_CLI_LINT_MODES",
                        }
                    )
                    logging.info(
                        f"{linter.name} has been skipped because its CLI lint mode"
                        f" {linter.cli_lint_mode} is in SKIP_CLI_LINT_MODES variable."
                    )
                continue
            self.linters += [linter]
            if hasattr(linter, "deprecated") and linter.deprecated is True:
                deprecated_description = (
                    linter.deprecated_description
                    if hasattr(linter, "deprecated_description")
                    and linter.deprecated_description
                    else "This linter is deprecated."
                )
                deprecation_message = (
                    f"{linter.name} is deprecated and will be removed in a future major release. "
                    + deprecated_description
                    + " Add "
                    + linter.name
                    + " to DISABLE_LINTERS in your .mega-linter.yml to disable it."
                )
                logging.warning(deprecation_message)
                self.add_tip("deprecation", deprecation_message)
        # Display skipped linters in log
        show_skipped_linters = (
            config.get(self.request_id, "SHOW_SKIPPED_LINTERS", "true") == "true"
        )
        if len(skipped_linters) > 0 and show_skipped_linters:
            skipped_linters.sort()
            logging.info("Skipped linters: " + ", ".join(skipped_linters))
            if len(activation_skip_reasons) > 0:
                reasons_lines = "\n".join(
                    f"- {name}: {activation_skip_reasons[name]}"
                    for name in sorted(activation_skip_reasons.keys())
                )
                logging.info(
                    "Some linters were skipped due to activation rules:\n"
                    + reasons_lines
                )
        # The prerun analysis suggests the linters to run natively: nothing is selected or installed
        if self.native_mode is True and self.prerun is not True:
            self.apply_native_selection(
                {linter.name for linter in all_linters}, self.linter_version_only
            )
        # Sort linters by language and linter_name
        self.linters = sorted(
            self.linters, key=lambda lamb: (lamb.processing_order, lamb.descriptor_id)
        )

    # Keep only the linters explicitly enabled for native mode, install the missing ones
    def apply_native_selection(self, known_linter_keys, versions_only=False):
        if versions_only is True:
            return
        selection = native_selection.select_native_linters(
            self.request_id, self.linters, known_linter_keys
        )
        if len(selection.selected) == 0 and selection.wants_all is False:
            logging.warning(native_selection.EMPTY_MESSAGE)
        if len(selection.listed_not_active) > 0:
            logging.info(
                "Listed in NATIVE_LINTERS but not active for this repository "
                "(activation rules, ENABLE/DISABLE...): "
                + ", ".join(selection.listed_not_active)
            )
        for linter in selection.not_listed:
            self.skipped_linters_details.append(
                {"key": linter.name, "reason": "not listed in NATIVE_LINTERS"}
            )
        if len(selection.not_listed) > 0 and self.show_skipped_native_linters():
            logging.info(
                "Skipped linters (not listed in NATIVE_LINTERS): "
                + ", ".join(sorted(linter.name for linter in selection.not_listed))
            )
        self.skip_unapproved_linters(selection)
        installer = NativeInstaller(self.request_id)
        missing_policy = config.get(
            self.request_id, "NATIVE_MISSING_LINTERS", "install"
        )
        if missing_policy not in ("install", "skip", "fail"):
            raise config.ConfigurationError(
                "NATIVE_MISSING_LINTERS must be install, skip or fail "
                f"(current value: {missing_policy})"
            )
        ready_linters = []
        errors = []
        for linter in selection.selected:
            spec = spec_from_linter(linter)
            try:
                status, reason = installer.status(spec)
                if status == "unsupported":
                    raise NativeError(reason)
                if status == "not installed":
                    if missing_policy == "skip":
                        logging.warning(f"{linter.name} is not installed: skipped")
                        self.skipped_linters_details.append(
                            {
                                "key": linter.name,
                                "reason": "not installed (NATIVE_MISSING_LINTERS: skip)",
                            }
                        )
                        continue
                    if missing_policy == "fail":
                        target = "hooks" if utils.is_git_hook() else "linters"
                        command = f"{RUNNER_COMMAND} --install-{target}"
                        raise NativeError(
                            f"{linter.name} is not installed: run {command}"
                        )
                    installer.install(spec)
                linter.native_toolchain = installer.toolchain(spec)
                linter.native_pinned_version = installer.pinned_host_version(spec)
                ready_linters.append(linter)
            except NativeError as e:
                # Without its linter, a run after a network error would succeed
                if selection.wants_all is True and not isinstance(e, DownloadError):
                    logging.warning(f"{linter.name} skipped in native mode: {e}")
                    self.skipped_linters_details.append(
                        {"key": linter.name, "reason": str(e)}
                    )
                else:
                    errors.append(f"{linter.name}: {e}")
        if len(errors) > 0:
            raise NativeError("\n".join(errors))
        self.linters = ready_linters

    # The git hooks run by themselves, also after checking out the branch of someone else: the
    # linters able to run code of the repository wait for the approval of the user
    def skip_unapproved_linters(self, selection):
        if utils.is_git_hook() is False or config.repository_commands_allowed():
            return
        skipped = [
            linter
            for linter in selection.selected
            if native_selection.can_run_repository_code(self.request_id, linter)
        ]
        if len(skipped) == 0:
            return
        selection.selected = [
            linter for linter in selection.selected if linter not in skipped
        ]
        for linter in skipped:
            self.skipped_linters_details.append(
                {"key": linter.name, "reason": "repository not approved"}
            )
        logging.warning(
            native_selection.not_approved_message([linter.name for linter in skipped])
        )

    # A tool taken from the host can differ from the one of the Docker image used in CI
    def check_host_linter_version(self, linter, pinned_version):
        if pinned_version is None:
            return
        host_version = linter.get_linter_version()
        if host_version == "ERROR" or host_version_matches(
            host_version, pinned_version
        ):
            return
        host_message = (
            f"{linter.name}: {linter.linter_name} {host_version} found on this machine, "
            f"but the MegaLinter Docker image uses {pinned_version}: results may differ from CI. "
            f"Install {linter.linter_name} {pinned_version} to get the same results"
        )
        logging.warning(host_message)
        self.add_tip("native", host_message)

    def show_skipped_native_linters(self):
        return config.get(self.request_id, "SHOW_SKIPPED_LINTERS", "true") == "true"

    # List all reporters, then instantiate each of them
    def load_reporters(self):
        reporter_init_params = {"master": self, "report_folder": self.report_folder}
        self.reporters = utils.list_active_reporters_for_scope(
            "mega-linter", reporter_init_params
        )

    # Define all file extensions to browse
    def compute_file_extensions(self):
        file_extensions = []
        file_names_regex = []
        for linter in self.linters:
            file_extensions += linter.file_extensions
            file_names_regex += linter.file_names_regex

        # Remove duplicates
        self.file_extensions = list(dict.fromkeys(file_extensions))
        self.file_names_regex = list(dict.fromkeys(file_names_regex))

    # Collect list of files matching extensions and regex
    def collect_files(self):
        # Collect not filtered list of files
        files_to_lint = config.get_list(self.request_id, "MEGALINTER_FILES_TO_LINT", [])
        if self.files_to_lint is not None:
            excluded_directories = self._normalize_excluded_directories(
                utils.get_excluded_directories(self.request_id)
            )
            files_to_lint = all_files = [
                file_to_lint
                for file_to_lint in self.files_to_lint
                if not self._is_in_excluded_directory(
                    file_to_lint, excluded_directories
                )
            ]
        elif len(files_to_lint) > 0:
            # Files sent as input parameter
            all_files = list()
            for file_to_lint in files_to_lint:
                if os.path.isfile(self.workspace + os.path.sep + file_to_lint):
                    all_files += [file_to_lint]
                else:
                    logging.warning(
                        "[File listing] Input file "
                        + self.workspace
                        + os.path.sep
                        + file_to_lint
                        + " not found"
                    )
        elif self.validate_all_code_base is False:
            # List files using git diff
            try:
                all_files = self.list_files_git_diff()
                self.all_diff_files = all_files
            except (git.InvalidGitRepositoryError, git.GitCommandError) as git_err:
                logging.warning(
                    "Unable to list updated files from git diff. Switch to VALIDATE_ALL_CODE_BASE=true"
                )
                logging.debug(f"git error: {str(git_err)}")
                all_files = self.list_files_all()
                self.validate_all_code_base = True
        else:
            # List all files
            all_files = self.list_files_all()
        all_files = sorted(set(all_files))

        logging.debug(
            "All found files before filtering:" + utils.format_bullet_list(all_files)
        )
        # Filter files according to file_extensions, file_names_regex,
        # filter_regex_include, and filter_regex_exclude
        if self.file_extensions:
            logging.info(
                "- File extensions: " + ", ".join(sorted(self.file_extensions))
            )
        if self.file_names_regex:
            logging.info(
                "- File names (regex): " + ", ".join(sorted(self.file_names_regex))
            )
        if self.filter_regex_include is not None:
            logging.info(
                "- Including regex: "
                + ", ".join(utils.normalize_regex_filter(self.filter_regex_include))
            )
        if self.filter_regex_exclude is not None:
            logging.info(
                "- Excluding regex: "
                + ", ".join(utils.normalize_regex_filter(self.filter_regex_exclude))
            )

        # List git ignored files if necessary (skipped when an explicit list of files
        # is provided: the caller already chose the files, and the repo-wide
        # enumeration of gitignored files can be expensive)
        ignored_files = []
        if self.ignore_gitignore_files is True and len(files_to_lint) == 0:
            try:
                ignored_files = self.list_git_ignored_files()
                if logging.getLogger().isEnabledFor(logging.DEBUG):
                    logging.debug(
                        "- Excluding .gitignored files ["
                        + str(len(ignored_files))
                        + "]: "
                        + ", ".join(map(printable_name, ignored_files))
                    )
                else:
                    logging.info(
                        "- Excluding .gitignored files ["
                        + str(len(ignored_files))
                        + "]: "
                        + ", ".join(map(printable_name, ignored_files[0:10]))
                        + (",…(full list in DEBUG)" if len(ignored_files) > 10 else "")
                    )
            except git.InvalidGitRepositoryError as git_err:
                logging.warning(
                    f"Unable to list git ignored files: {str(git_err)} is not a git "
                    "repository, its .gitignore files are not used"
                )
                ignored_files = []
            except Exception as git_err:
                logging.warning(f"Unable to list git ignored files ({str(git_err)})")
                ignored_files = []

        # Apply all filters on file list
        filtered_files = utils.filter_files(
            all_files=all_files,
            filter_regex_include=self.filter_regex_include,
            filter_regex_exclude=[self.filter_regex_exclude],
            file_names_regex=self.file_names_regex,
            file_extensions=self.file_extensions,
            ignored_files=ignored_files,
            ignore_generated_files=self.ignore_generated_files,
            workspace=self.workspace,
        )
        filtered_files = self.remove_broken_links(filtered_files)

        logging.info(
            "Kept ["
            + str(len(filtered_files))
            + "] files on ["
            + str(len(all_files))
            + "] found files"
        )
        # Store collection results for the prerun report only: in normal runs
        # these lists must not stay referenced on the instance, so their memory
        # is freed once linters have collected their own files
        if self.prerun is True:
            self.found_files_count = len(all_files)
            self.kept_files = filtered_files
            self.ignored_files = ignored_files
        logging.debug(
            "Kept files before applying linter filters:\n- %s",
            "\n- ".join(filtered_files),
        )

        # Collect matching files for each linter. Project-mode linters analyze
        # the whole workspace, so .gitignored directories are forwarded to them
        # with the excluded directories
        gitignored_directories = []
        gitignored_name_directories = []
        if (
            len(ignored_files) > 0
            and config.get(self.request_id, "FORWARD_GITIGNORED_DIRECTORIES", "true")
            == "true"
        ):
            gitignored_directories = self.get_gitignored_directories(ignored_files)
            gitignored_name_directories = self.get_unambiguous_gitignored_directories(
                gitignored_directories,
                all_files if self.validate_all_code_base else None,
            )
        for linter in self.linters:
            linter.collect_files(filtered_files)
            linter.project_gitignored_directories = gitignored_directories
            linter.project_gitignored_name_directories = gitignored_name_directories
            if len(linter.files) == 0 and linter.lint_all_files is False:
                linter.is_active = False

    def list_files_git_diff(self):
        # List all updated files from git
        logging.info(
            "Listing updated files in [" + self.github_workspace + "] using git diff."
        )
        repo = git.Repo(os.path.realpath(self.github_workspace))
        # Add auth header if necessary
        if config.get(self.request_id, "GIT_AUTHORIZATION_BEARER", "") != "":
            auth_bearer = "Authorization: Bearer " + config.get(
                self.request_id, "GIT_AUTHORIZATION_BEARER"
            )
            repo.config_writer().set_value("http", "extraheader", auth_bearer).release()
            self.has_git_extraheader = True
        # Fetch base branch content
        default_branch = config.get(self.request_id, "DEFAULT_BRANCH", "HEAD")
        default_branch_remote = f"origin/{default_branch}"
        if default_branch_remote not in [ref.name for ref in repo.refs]:
            remote_ref = (
                "HEAD" if default_branch == "HEAD" else f"refs/heads/{default_branch}"
            )
            local_ref = f"refs/remotes/{default_branch_remote}"
            # Try to fetch default_branch from origin, because it isn't cached locally.
            try:
                repo.git.fetch("origin", f"{remote_ref}:{local_ref}")
            except git.GitCommandError:
                logging.warning(
                    f"Unable to fetch {remote_ref} from origin to list the updated files. "
                    "In a private repository, use persist-credentials: true in "
                    "actions/checkout, or define GIT_AUTHORIZATION_BEARER, to make the "
                    "git diff mode available"
                )
                raise
        diff_options = ["--name-only", "-z"]
        repo_root = os.path.realpath(self.github_workspace)
        if self.git_directory() != repo_root:
            sub_directory = os.path.relpath(self.git_directory(), repo_root)
            diff_options += [f"--relative={sub_directory.replace(os.sep, '/')}/"]
        # Make git diff to list files (and exclude symlinks)
        try:
            # Use optimized way from https://github.com/oxsecurity/megalinter/pull/3472
            diff = repo.git.diff(f"{default_branch_remote}...", *diff_options)
        except Exception as e7:
            # Use previous way as fallback
            logging.warning("Git diff error: " + str(e7))
            logging.warning(
                "You might need to add check-depth: 0 or equivalent to access merge-base"
            )
            logging.warning("See https://github.com/oxsecurity/megalinter/pull/3472")
            logging.warning("Using fallback without merge-base...")
            diff = repo.git.diff(default_branch_remote, *diff_options)
        diff_files = split_git_names(diff)
        logging.info("Modified files:\n" + "\n".join(map(printable_name, diff_files)))
        # Prune files located inside excluded directories so that
        # EXCLUDED_DIRECTORIES / ADDITIONAL_EXCLUDED_DIRECTORIES behave the
        # same in changed-files mode as in full-codebase mode (see #8360).
        excluded_directories = self._normalize_excluded_directories(
            utils.get_excluded_directories(self.request_id)
        )
        all_files = list()
        for diff_line in diff_files:
            if self._is_in_excluded_directory(diff_line, excluded_directories):
                continue
            if os.path.isfile(
                self.workspace + os.path.sep + diff_line
            ) and not os.path.islink(self.workspace + os.path.sep + diff_line):
                all_files += [diff_line]
        return all_files

    def _is_excluded_dir(self, rel_dir_path, excluded_directories):
        # Directory-exclusion matching (basename at any nesting level, or
        # workspace-relative path) is shared with the project lint mode
        # exclusions forwarding: it lives in utils
        return utils.is_excluded_dir(rel_dir_path, excluded_directories)

    # A link to a file that does not exist: linters fail on it, and some of them then do not
    # check the other files
    def remove_broken_links(self, files):
        broken_links = [
            file
            for file in files
            if os.path.islink(os.path.join(self.workspace, file))
            and not os.path.exists(os.path.join(self.workspace, file))
        ]
        if not broken_links:
            return files
        logging.info(
            f"- Excluding broken symbolic links [{len(broken_links)}]: "
            + ", ".join(broken_links[0:10])
            + (",…(full list in DEBUG)" if len(broken_links) > 10 else "")
        )
        logging.debug("Broken symbolic links:" + utils.format_bullet_list(broken_links))
        # A repository can hold thousands of them (git-annex)
        broken_links_set = frozenset(broken_links)
        return [file for file in files if file not in broken_links_set]

    def _is_in_excluded_directory(self, rel_file, excluded_directories):
        # Return True when any ancestor directory of rel_file is excluded.
        parts = rel_file.replace("\\", "/").split("/")[:-1]
        progressive = ""
        for part in parts:
            progressive = f"{progressive}/{part}" if progressive else part
            if self._is_excluded_dir(progressive, excluded_directories):
                return True
        return False

    # Workspace-relative directories reported as ignored by git ls-files
    # --directory ("dir/**" entries). The ones inside an excluded directory
    # (ex: packages/a/node_modules) are already forwarded through its name.
    # Capped, shallowest first, as every directory becomes a value in the
    # linters command lines or generated configs
    def get_gitignored_directories(self, ignored_files):
        excluded_directories = utils.get_excluded_directories(self.request_id)
        gitignored_directories = sorted(
            (
                gitignored_dir
                for gitignored_dir in utils.normalize_excluded_directories(
                    os.path.realpath(self.workspace),
                    [
                        os.path.join(self.git_directory(), ignored_file[: -len("/**")])
                        for ignored_file in ignored_files
                        if ignored_file.endswith("/**")
                    ],
                )
                if not utils.is_in_excluded_dir(gitignored_dir, excluded_directories)
            ),
            key=lambda gitignored_dir: (gitignored_dir.count("/"), gitignored_dir),
        )
        kept = []
        total = 0
        for gitignored_dir in gitignored_directories:
            total += len(gitignored_dir.encode("utf-8")) + 1
            if total > MAX_GITIGNORED_DIRECTORIES_BYTES:
                logging.info(
                    f"- Only {len(kept)} of the {len(gitignored_directories)} "
                    ".gitignored directories are forwarded to project lint mode "
                    "linters: add the deepest ones to ADDITIONAL_EXCLUDED_DIRECTORIES"
                )
                break
            kept += [gitignored_dir]
        return sorted(kept)

    # Tools matching a forwarded directory at any nesting level (ex: **/lib/**)
    # would also skip the directories sharing its path suffix (ex: tracked
    # src/lib sources for a gitignored /lib/ build output): such directories
    # are only forwarded to the tools receiving workspace-relative paths.
    # Without the workspace file list (changed files mode), the tracked files
    # are listed with git, and nothing is considered safe if that fails
    def get_unambiguous_gitignored_directories(
        self, gitignored_directories, workspace_files
    ):
        if workspace_files is None:
            workspace_files = self.list_git_tracked_files()
            if workspace_files is None:
                return []
        gitignored = set(gitignored_directories)
        gitignored_by_name: dict[str, set[str]] = {}
        for gitignored_dir in gitignored_directories:
            gitignored_by_name.setdefault(gitignored_dir.rsplit("/", 1)[-1], set()).add(
                gitignored_dir
            )
        ambiguous = set()
        seen_dirs = set()
        for workspace_file in workspace_files:
            parts = workspace_file.replace("\\", "/").split("/")[:-1]
            for index, part in enumerate(parts):
                dir_path = "/".join(parts[: index + 1])
                if dir_path in gitignored:
                    break
                if dir_path in seen_dirs:
                    continue
                seen_dirs.add(dir_path)
                for gitignored_dir in gitignored_by_name.get(part, ()):
                    if dir_path.endswith("/" + gitignored_dir):
                        ambiguous.add(gitignored_dir)
        return [
            gitignored_dir
            for gitignored_dir in gitignored_directories
            if gitignored_dir not in ambiguous
        ]

    # Workspace-relative tracked files, or None when git can not list them
    def list_git_tracked_files(self):
        repo_root = os.path.realpath(self.github_workspace)
        workspace = os.path.realpath(self.workspace)
        execute_kwargs = {}
        if sys.platform != "win32":
            execute_kwargs["kill_after_timeout"] = GIT_LS_FILES_TIMEOUT_SECONDS
        try:
            tracked_files = split_git_names(
                git.Repo(repo_root).git.execute(
                    ["git", "ls-files", "-z"], **execute_kwargs
                )
            )
        except Exception as git_err:
            logging.warning(f"Unable to list git tracked files ({str(git_err)})")
            return None
        workspace_files = []
        for tracked_file in tracked_files:
            try:
                rel_file = os.path.relpath(
                    os.path.join(repo_root, tracked_file), workspace
                )
            except ValueError:
                continue
            if not rel_file.startswith(".."):
                workspace_files += [rel_file]
        return workspace_files

    def _normalize_excluded_directories(self, excluded_directories):
        return utils.normalize_excluded_directories(
            self.workspace, excluded_directories
        )

    def list_files_all(self):
        # List all files under workspace root directory
        logging.info(
            "Listing all files in directory [" + self.workspace + "], then filter with:"
        )
        excluded_directories = self._normalize_excluded_directories(
            utils.get_excluded_directories(self.request_id)
        )
        all_files = []
        # Excluded directories pruned below, recorded so that the project lint
        # mode forwarding does not have to walk the workspace a second time
        found_excluded_directories: dict[str, list[str]] = {}
        for dirpath, dirnames, filenames in os.walk(
            self.workspace, topdown=True, followlinks=False
        ):
            rel_dirpath = os.path.relpath(dirpath, self.workspace)
            # Always prune excluded directories to prevent os.walk from
            # descending into them (e.g. node_modules, .git, .venv, …).
            # This must happen before any `continue` to avoid walking
            # thousands of entries inside excluded trees.
            kept_dirnames = []
            for dirname in dirnames:
                rel_dirname = (
                    os.path.join(rel_dirpath, dirname)
                    .replace(".\\", "")
                    .replace("./", "")
                    .replace("\\", "/")
                )
                matched_entries = utils.match_excluded_dir_entries(
                    rel_dirname, excluded_directories
                )
                if len(matched_entries) == 0:
                    kept_dirnames += [dirname]
                    continue
                for matched in matched_entries:
                    found_excluded_directories.setdefault(matched, []).append(
                        rel_dirname
                    )
            dirnames[:] = kept_dirnames
            if rel_dirpath != "." and self._is_excluded_dir(
                rel_dirpath, excluded_directories
            ):
                continue
            all_files += [
                os.path.relpath(os.path.join(dirpath, file), self.workspace)
                for file in sorted(filenames)
            ]
        utils.prime_workspace_excluded_directories(
            self.request_id,
            self.workspace,
            excluded_directories,
            found_excluded_directories,
        )
        return all_files

    # Folder where git lists files: the workspace when it is in the repository, so that the names
    # are relative to it, as the ones of list_files_all()
    def git_directory(self):
        repo_root = os.path.realpath(self.github_workspace)
        workspace = os.path.realpath(self.workspace)
        return workspace if config.is_inside_folder(workspace, repo_root) else repo_root

    def list_git_ignored_files(self):
        repo_root = os.path.realpath(self.github_workspace)
        repo_git = git.Repo(repo_root).git
        execute_kwargs = {}
        if self.git_directory() != repo_root:
            repo_git = git.Git(self.git_directory())
            # Run by a git hook: GIT_DIR can be relative to the root of the repository, and with
            # GIT_DIR alone (linked worktree), git takes the current folder for this root, and
            # misses its .gitignore
            if "GIT_DIR" in os.environ:
                execute_kwargs["env"] = {
                    name: os.path.join(repo_root, os.environ.get(name, ""))
                    for name in ("GIT_DIR", "GIT_WORK_TREE")
                }
        # Convert workspace-absolute paths to relative ones and drop paths
        # outside the workspace: git rejects pathspecs outside the repository
        excluded_dirs = self._normalize_excluded_directories(
            utils.get_excluded_directories(self.request_id)
        )
        normalized_excluded_dirs = set()
        for excluded_dir in excluded_dirs:
            normalized = os.path.normpath(excluded_dir).replace("\\", "/")
            if normalized.startswith("./"):
                normalized = normalized[2:]
            normalized_excluded_dirs.add(normalized)
        pathspec_excludes = [
            f":(exclude){excluded_dir}/**"
            for excluded_dir in normalized_excluded_dirs
            if excluded_dir
        ]
        # Bound the git call: on some host/filesystem combinations (typically a
        # workspace bind-mounted from Windows into a Docker/podman container
        # backed by WSL2), this single invocation has been observed stalling on
        # I/O for hours with near-zero CPU. On a healthy filesystem it completes
        # in well under a second, so 120 seconds is generous enough to avoid
        # false positives on huge repos while still bounding the worst case.
        # GitPython does not support kill_after_timeout on Windows, and the
        # hang only occurs inside Linux containers anyway, so the timeout is
        # only applied on non-Windows platforms.
        if sys.platform != "win32":
            execute_kwargs["kill_after_timeout"] = GIT_LS_FILES_TIMEOUT_SECONDS
        try:
            ignored_files = split_git_names(
                repo_git.execute(
                    [
                        "git",
                        "ls-files",
                        "-z",
                        "--exclude-standard",
                        "--ignored",
                        "--others",
                        "--cached",
                        "--directory",
                        *pathspec_excludes,
                    ],
                    **execute_kwargs,
                )
            )
        except git.GitCommandError as git_err:
            # On timeout, GitPython kills the process and raises GitCommandError
            # with "Timeout: the command ... did not complete in N secs." in
            # stderr. Re-raise with an actionable message: the caller in run()
            # catches it, logs it, and degrades to an empty ignored files list.
            if "did not complete in" in str(git_err):
                raise RuntimeError(
                    f"git ls-files did not complete within {GIT_LS_FILES_TIMEOUT_SECONDS} seconds. "
                    "This can happen when the workspace is bind-mounted from Windows into a "
                    "container with a WSL2 backend (Docker Desktop / podman machine). "
                    "Adding heavy folders to ADDITIONAL_EXCLUDED_DIRECTORIES can help avoid it."
                ) from git_err
            raise
        # "./" or "../": the workspace itself is ignored, but it is the folder to lint
        ignored_files = [
            name + "**" if name.endswith("/") else name
            for name in ignored_files
            if not name.startswith(("./", "../"))
        ]
        ignored_files = sorted(ignored_files)
        # If there are more than 300 ignored files, advise to add more excluded
        # directories using variable ADDITIONAL_EXCLUDED_DIRECTORIES, to improve performances
        if len(ignored_files) > 300:
            # Name the top-level directories containing the most gitignored
            # files, as they are the best candidates for exclusion
            ignored_files_by_dir: dict[str, int] = {}
            for ignored_file in ignored_files:
                ignored_file = ignored_file.replace("\\", "/")
                if "/" in ignored_file:
                    top_level_dir = ignored_file.split("/")[0]
                    ignored_files_by_dir[top_level_dir] = (
                        ignored_files_by_dir.get(top_level_dir, 0) + 1
                    )
            heavy_dirs = [
                f"{printable_name(directory)} ({count} files)"
                for directory, count in sorted(
                    ignored_files_by_dir.items(), key=lambda item: item[1], reverse=True
                )[0:5]
                if count >= 20
            ]
            heavy_dirs_info = (
                " Directories with the most ignored files: "
                + ", ".join(heavy_dirs)
                + "."
                if len(heavy_dirs) > 0
                else ""
            )
            gitignored_message = (
                f"⚠️ More than 300 .gitignored files have been detected ({len(ignored_files)}). "
                "To improve MegaLinter performances, consider adding more excluded directories "
                "using the ADDITIONAL_EXCLUDED_DIRECTORIES variable. "
                "Excluded directories are also forwarded to project lint mode linters "
                "(like REPOSITORY_TRIVY or REPOSITORY_GRYPE) when they provide a native "
                "exclusion argument; linters without one still scan the whole workspace."
                f"{heavy_dirs_info} "
                f"See {ML_DOC_URL}/config-filtering/"
            )
            logging.warning(gitignored_message)
            self.add_tip("performance", gitignored_message)
        return ignored_files

    def initialize_output(self):
        # An empty value (unset CI variable) is ignored: joined to the workspace, it would be the
        # workspace itself, and CLEAR_REPORT_FOLDER would delete the sources
        self.report_folder = config.get_first_var_set(
            self.request_id,
            ["REPORT_OUTPUT_FOLDER", "OUTPUT_FOLDER"],
            self.github_workspace + os.path.sep + DEFAULT_REPORT_FOLDER_NAME,
        )
        # A relative folder is in the workspace: the current folder is / in Docker images, and the
        # reports would be lost with the container
        if utils.can_write_report_files(self):
            self.report_folder = os.path.join(self.github_workspace, self.report_folder)
        # Manage case when output is sent as argument.
        if self.arg_output is not None:
            if ".sarif" in self.arg_output:
                if "/" in self.arg_output:
                    # --output /logs/megalinter/myoutputfile.sarif
                    self.report_folder = os.path.dirname(self.arg_output)
                    config.set(
                        self.request_id,
                        "SARIF_REPORTER_FILE_NAME",
                        os.path.basename(self.arg_output),
                    )
                else:
                    # --output myoutputfile.sarif
                    config.set(
                        self.request_id, "SARIF_REPORTER_FILE_NAME", self.arg_output
                    )
            elif os.path.isdir(self.arg_output):
                # --output /logs/megalinter
                self.report_folder = self.arg_output
        # Don't initialize reports if report folder is none or false
        if not utils.can_write_report_files(self):
            return
        self.check_report_folder_links()
        # Initialize output dir
        os.makedirs(self.report_folder, exist_ok=True)
        # Clear report folder if requested
        if config.get(self.request_id, "CLEAR_REPORT_FOLDER", "false") == "true":
            logging.info(
                f"CLEAR_REPORT_FOLDER found: empty folder {self.report_folder}"
            )
            shutil.rmtree(self.report_folder, ignore_errors=True)
            os.makedirs(self.report_folder, exist_ok=True)

    # A link of an untrusted repository must not make reports overwrite files of the machine
    def check_report_folder_links(self):
        if not config.native_repo_untrusted():
            return
        for repository in (self.workspace, self.github_workspace):
            link = config.find_report_folder_link(self.report_folder, repository)
            if link is not None:
                raise NativeError(
                    f"{link} is a symbolic link leaving the report folder: refusing to "
                    "write reports through it. Remove it, or set REPORT_OUTPUT_FOLDER in "
                    "the environment to a folder outside of the repository"
                )

    # A setting of a linter that did not run has no effect on the result
    def collect_ignored_settings(self):
        executables = {
            linter.name + "_CLI_EXECUTABLE" for linter in self.active_linters
        }
        self.ignored_settings = [
            setting
            for setting in self.ignored_settings
            if not config.EXECUTABLE_VARIABLE_REGEX.search(setting["key"])
            or setting["key"] in executables
        ]
        for linter in self.active_linters:
            for setting in linter.ignored_settings:
                if setting not in self.ignored_settings:
                    self.ignored_settings.append(setting)

    # Next to the last message, the only one that many users and coding agents read. Not in
    # server mode, where the user can not choose to trust the repository
    def show_ignored_settings(self):
        if self.native_mode is not True or len(self.ignored_settings) == 0:
            return
        names = dict.fromkeys(
            f"remote {setting['key']}" if "url" in setting else setting["key"]
            for setting in self.ignored_settings
        )
        logging.warning(
            utils.yellow(
                f"⚠️ Repository settings ignored in native mode: {', '.join(names)}. "
                "This result can differ from CI. They are used with --trust-repo-commands "
                "(or NATIVE_TRUST_REPO_COMMANDS=true in the environment), for a repository "
                "that you fully trust"
            )
        )

    def check_results(self):
        get_ci_provider(self.request_id).set_output(
            "has_updated_sources", str(self.has_updated_sources)
        )
        self.show_ignored_settings()
        if self.status == "success":
            logging.info(utils.green("✅ Successfully linted all files without errors"))
            config.delete(self.request_id)
        elif self.status == "warning":
            logging.warning(
                utils.yellow(
                    "⚠️ Successfully linted all files, but with ignored errors"
                )
            )
            config.delete(self.request_id)
        else:
            logging.error(utils.red("❌ Error(s) have been found during linting"))
            logging.warning(
                "To disable linters or customize their checks, you can use a .mega-linter.yml file "
                "at the root of your repository"
            )
            logging.warning(f"More info at {ML_DOC_URL}/configuration/")
            if self.cli is True:
                if (
                    config.get(self.request_id, "DISABLE_ERRORS", "false") == "true"
                    and self.updated_sources_failure is True
                ):
                    logging.error(
                        "FAIL_IF_UPDATED_SOURCES=true takes precedence over "
                        "DISABLE_ERRORS=true"
                    )
                    config.delete(self.request_id)
                    sys.exit(1)
                elif config.get(self.request_id, "DISABLE_ERRORS", "false") == "true":
                    config.delete(self.request_id)
                    sys.exit(0)
                else:
                    config.delete(self.request_id)
                    sys.exit(self.return_code)
            config.delete(self.request_id)

    def read_fail_if_updated_sources(self):
        value = config.get(self.request_id, "FAIL_IF_UPDATED_SOURCES", "false")
        if value not in ["true", "false"]:
            logging.warning(
                f"FAIL_IF_UPDATED_SOURCES value [{value}] is not recognized: "
                "the option is disabled. Accepted values are true or false "
                "(an empty CI variable overrides the value of .mega-linter.yml)"
            )
        return value == "true"

    def are_fixes_requested(self):
        # Each linter has already read APPLY_FIXES, whatever its format
        if any(linter.apply_fixes is True for linter in self.active_linters):
            return True
        # With "all" or a list, files updated by something else than a fixer
        # (ex: POST_COMMANDS) are pushed too
        apply_fixes = config.get(self.request_id, "APPLY_FIXES", "none")
        return isinstance(apply_fixes, list) or str(apply_fixes).lower() == "all"

    def manage_updated_sources(self):
        fixing_linters = [
            linter.name for linter in self.linters if linter.number_fixed > 0
        ]
        if self.updated_sources_baseline is not None:
            self.updated_sources_files = utils.diff_updated_files_snapshots(
                self.updated_sources_baseline,
                utils.snapshot_updated_files(self.github_workspace),
            )
        if len(fixing_linters) > 0 or len(self.updated_sources_files) > 0:
            self.has_updated_sources = 1
        if self.has_updated_sources == 0 or self.fail_if_updated_sources is False:
            return
        self.status = "error"
        if self.return_code == 0:
            self.return_code = 1
        self.updated_sources_failure = True
        message = (
            "MegaLinter failed because of FAIL_IF_UPDATED_SOURCES=true: "
            "sources have been updated by "
            + (
                ", ".join(sorted(fixing_linters))
                if len(fixing_linters) > 0
                else "project mode linters or POST_COMMANDS"
            )
        )
        if config.get(self.request_id, "UPDATED_SOURCES_REPORTER", "true") == "true":
            updated_dir = config.get(
                self.request_id, "UPDATED_SOURCES_REPORTER_DIR", "updated_sources"
            )
            message += (
                ". Commit the fixed files, available in the "
                f"{updated_dir} folder of the reports"
            )
        if self.result_message != "":
            self.result_message += os.linesep
        self.result_message += message
        logging.error(utils.red("❌ " + message))

    def before_exit(self):
        # Clean git repository
        self.manage_clean_git_repo()
        # Display upgrade recommendation if necessary
        manage_upgrade_message()

    def manage_clean_git_repo(self):
        # Add auth header if necessary
        if self.has_git_extraheader is True:
            repo = git.Repo(os.path.realpath(self.github_workspace))
            repo.config_writer().set_value("http", "extraheader", "").release()


# Names printed by git with -z. Without it, git escapes and quotes the names holding other
# characters than ASCII ones, and these files would not be found
def split_git_names(output):
    return [name for name in output.split("\0") if name]


# A file name can hold line breaks: written as is in the log, the next line could be a command
# for the CI platform (ex: ::error::)
def printable_name(name):
    return name if name.isprintable() else repr(name)
