#!/usr/bin/env python3
"""
Use BetterLeaks to check for credentials in repository
"""

import json
import logging
import os
import re
import tomllib

import megalinter.utils as utils
from megalinter import Linter, ci_providers, config
from megalinter.sarif_builder import (
    LEVEL_ERROR,
    SarifBuilder,
    SarifResultBuilder,
    SarifRuleBuilder,
    SarifRunBuilder,
    to_one_based,
    to_sarif_uri,
)

BETTERLEAKS_URL = "https://github.com/betterleaks/betterleaks"
BETTERLEAKS_DOC_URL = "https://megalinter.io/latest/descriptors/repository_betterleaks/"
# betterleaks fails when a configuration extends another one more than twice
MAX_CONFIG_EXTENDS = 2
# Arguments selecting commits, that can not be combined with the Pull Request range
COMMIT_SELECTION_ARGS = ("--revision", "--commit-list-file")


class BetterleaksLinter(Linter):
    def __init__(self, params=None, linter_config=None):
        super().__init__(params, linter_config)
        if self.is_active is False:
            return
        self.pr_commits_scan = config.get(
            self.request_id, "REPOSITORY_BETTERLEAKS_PR_COMMITS_SCAN", "false"
        )
        if self.pr_commits_scan == "true" and utils.is_pr():
            self.pr_source_sha, self.pr_target_sha = self.get_pr_data()

    def get_pr_data(self):
        pr_source_sha = config.get(
            self.request_id, "REPOSITORY_BETTERLEAKS_PR_SOURCE_SHA"
        )
        pr_target_sha = config.get(
            self.request_id, "REPOSITORY_BETTERLEAKS_PR_TARGET_SHA"
        )

        ci_provider = ci_providers.get_pr_ci_provider(self.request_id, self.workspace)
        if pr_source_sha is None or pr_target_sha is None:
            pr_source_sha, pr_target_sha = ci_provider.get_pr_commit_shas()

        if pr_source_sha is None or pr_target_sha is None:
            self.log_pr_commits_scan_fallback(ci_provider)

        return pr_source_sha, pr_target_sha

    # REPOSITORY_BETTERLEAKS_PR_COMMITS_SCAN was requested but the commit range
    # could not be computed: betterleaks scans the whole repository instead, and
    # the user gets the platform specific hint to make the range available
    def log_pr_commits_scan_fallback(self, ci_provider):
        hint = ci_provider.get_pr_commit_shas_hint()
        logging.warning(
            f"[{self.linter_name}] REPOSITORY_BETTERLEAKS_PR_COMMITS_SCAN is enabled but "
            "the Pull Request commit range could not be determined, so the whole "
            f"repository is scanned. To scan only Pull Request commits, {hint}, or set "
            "REPOSITORY_BETTERLEAKS_PR_SOURCE_SHA and REPOSITORY_BETTERLEAKS_PR_TARGET_SHA "
            "yourself. See https://megalinter.io/latest/descriptors/repository_betterleaks/"
        )

    def build_lint_command(self, file=None):
        cmd = super().build_lint_command(file)

        # Handle --redact deduplication if user also passed it in ARGUMENTS
        if "--redact" in self.cli_lint_user_args:
            cmd = list(dict.fromkeys(cmd))

        self.log_v1_migration_notices(cmd)

        if (
            config.get(self.request_id, "VALIDATE_ALL_CODEBASE") == "false"
            and self.pr_commits_scan == "true"
            and utils.is_pr()
        ):
            # Scanning a specific range of PR commits requires git history mode
            if "fs" in cmd:
                cmd[cmd.index("fs")] = "git"

            if (
                self.pr_target_sha is not None
                and self.pr_source_sha is not None
                and self.pr_target_sha != self.pr_source_sha
            ):
                cmd = remove_commit_selection_arguments(cmd)
                self.cli_lint_extra_args = [
                    f"--revision={self.pr_target_sha}..{self.pr_source_sha}",
                ]
                cmd += self.cli_lint_extra_args

        return cmd

    # betterleaks v2 silently ignores what v1 discovered by itself, and -v now
    # sends the secrets it finds to their providers
    def log_v1_migration_notices(self, cmd):
        if "-v" in self.cli_lint_user_args:
            self.log_linter_notice(
                f"[{self.linter_name}] -v does not mean verbose anymore: it sends the "
                "secrets found to their providers to check if they are valid. Remove it "
                "from REPOSITORY_BETTERLEAKS_ARGUMENTS if you do not want that"
            )
        if self.find_cli_argument_value_index(cmd, ("-c", "--config")) is None:
            ignored_configs = [
                variable
                for variable in ("GITLEAKS_CONFIG", "GITLEAKS_CONFIG_TOML")
                if config.get(self.request_id, variable, "") != ""
            ]
            if os.path.isfile(os.path.join(self.workspace, ".gitleaks.toml")):
                ignored_configs += [".gitleaks.toml"]
            if len(ignored_configs) > 0:
                self.log_linter_notice(
                    f"[{self.linter_name}] {', '.join(ignored_configs)} ignored: "
                    "betterleaks v2 does not read gitleaks configuration anymore. "
                    f"Convert it to .betterleaks.toml, see {BETTERLEAKS_DOC_URL}"
                )
        if self.ignore_file is None and os.path.isfile(
            os.path.join(self.workspace, ".gitleaksignore")
        ):
            self.log_linter_notice(
                f"[{self.linter_name}] .gitleaksignore ignored: betterleaks v2 only "
                "reads secret fingerprints from .betterleaksignore, see "
                f"{BETTERLEAKS_DOC_URL}"
            )

    # Forward excluded directories in project mode: betterleaks has no exclusion
    # argument, so generate a config extending the resolved one with a prefilter
    # (the prefilters of both configs apply). When MegaLinter resolved no config,
    # extend the one given through the betterleaks environment variables (that the
    # generated -c overrides), else the default embedded ruleset
    def manage_excluded_directories_config(self, cmd):
        config_index = self.find_cli_argument_value_index(cmd, ("-c", "--config"))
        extend_path = None
        env_config_path = config.get(self.request_id, "BETTERLEAKS_CONFIG", "")
        env_config_toml = config.get(self.request_id, "BETTERLEAKS_CONFIG_TOML", "")
        if config_index is not None:
            extend_path = cmd[config_index].replace("\\", "/")
        elif env_config_path != "":
            # Resolved from the betterleaks working directory, the workspace
            if not os.path.isabs(env_config_path):
                env_config_path = os.path.join(self.workspace, env_config_path)
            extend_path = env_config_path.replace("\\", "/")
        elif env_config_toml != "":
            extend_path = self.write_report_generated_file(
                "betterleaks-env-config.toml", env_config_toml.splitlines()
            ).replace("\\", "/")
        if (
            extend_path is not None
            and 1 + count_config_extends(extend_path, self.workspace)
            > MAX_CONFIG_EXTENDS
        ):
            self.log_project_exclude_forwarding(
                f"EXCLUDED_DIRECTORIES are not forwarded to {self.linter_name}: "
                f"{extend_path} already extends {MAX_CONFIG_EXTENDS} levels of "
                "configuration, the maximum allowed by betterleaks. Exclude them in "
                "its prefilter instead"
            )
            return cmd
        # betterleaks v2 analyzes .git as any other directory: always exclude it
        excluded_dirs = [".git"] + [
            excluded_dir
            for excluded_dir in self.get_project_exclude_directories()
            if excluded_dir != ".git"
        ]
        config_lines = ["prefilter = '''", 'matchesAny(attributes["path"], [']
        for excluded_dir in excluded_dirs:
            # Unanchored regexes matched against the file path: (^|/) keeps them
            # matching the directory at any nesting level while not matching a
            # directory merely ending with the name
            path_regex = "(^|/)" + re.escape(excluded_dir.replace("\\", "/")) + "/"
            # A JSON string is also a valid string of the Expr language
            config_lines += [f"  {json.dumps(path_regex, ensure_ascii=False)},"]
        config_lines += ["])", "'''", "", "[extend]"]
        if extend_path is not None:
            config_lines += [f"path = '{extend_path}'"]
        else:
            config_lines += ["useDefault = true"]
        generated_config = self.write_report_generated_file(
            "betterleaks-config.toml", config_lines
        )
        cmd = self.replace_or_append_cli_argument(
            cmd, config_index, "-c", generated_config
        )
        self.log_project_exclude_forwarding(
            f"Generated {generated_config} extending "
            + (extend_path if extend_path is not None else "the default ruleset")
            + " with EXCLUDED_DIRECTORIES as prefilter "
            f"(disable with {self.name}_FORWARD_EXCLUDED_DIRECTORIES: false)"
        )
        return cmd

    # The findings are read from the JSON lines report written next to the SARIF
    # file (see cli_sarif_args), so stdout keeps the readable output of betterleaks
    def convert_output_to_sarif(self, return_stdout):
        findings_file = self.sarif_output_file + ".jsonl"
        findings_jsonl = ""
        if os.path.isfile(findings_file):
            with open(findings_file, "r", encoding="utf-8") as file:
                findings_jsonl = file.read()
            os.remove(findings_file)
        return betterleaks_jsonl_to_sarif(findings_jsonl, self.workspace)

    def pre_test(self, test_name):
        if test_name.endswith(("file_lint_mode", "list_of_files_lint_mode")):
            config.set_value(
                self.request_id, "REPOSITORY_BETTERLEAKS_FILE_EXTENSIONS", [".txt"]
            )


def remove_commit_selection_arguments(cmd):
    result = []
    skip_value = False
    for arg in cmd:
        if skip_value:
            skip_value = False
        elif arg in COMMIT_SELECTION_ARGS:
            skip_value = True
        elif not arg.startswith(tuple(f"{name}=" for name in COMMIT_SELECTION_ARGS)):
            result += [arg]
    return result


# Number of successive [extend] of a betterleaks configuration. An unreadable or
# invalid configuration counts for 0: betterleaks reports the error itself
def count_config_extends(config_path, workspace, max_count=MAX_CONFIG_EXTENDS):
    if not os.path.isabs(config_path):
        config_path = os.path.join(workspace, config_path)
    try:
        with open(config_path, "rb") as file:
            extend = tomllib.load(file).get("extend", {})
    except (OSError, ValueError):
        return 0
    if extend.get("useDefault") is True:
        return 1
    if extend.get("path") and max_count > 0:
        return 1 + count_config_extends(extend["path"], workspace, max_count - 1)
    return 0


# betterleaks writes one JSON object per finding, then one for the scan summary
def betterleaks_jsonl_to_sarif(findings_jsonl, workspace=None):
    run = SarifRunBuilder().init_simple("betterleaks", url=BETTERLEAKS_URL)
    for line in findings_jsonl.splitlines():
        try:
            finding = json.loads(line).get("finding")
        except ValueError:
            # Last line of an interrupted scan
            continue
        if finding is None:
            continue
        rule_id = finding["rule_id"]
        description = finding.get("description") or f"Secret detected by {rule_id}"
        run.add_rule(
            SarifRuleBuilder().init_simple(
                rule_id, short_description_text=description, help_uri=BETTERLEAKS_URL
            )
        )
        message = description
        commit = (finding.get("attributes") or {}).get("git.sha")
        if commit:
            message += f" (commit {commit})"
        position = finding.get("location") or {}
        # betterleaks end column is inclusive, the one of SARIF is exclusive
        run.add_result(
            SarifResultBuilder().init_simple(
                LEVEL_ERROR,
                message,
                rule_id,
                file_uri=to_sarif_uri(position.get("path"), workspace),
                start_line=to_one_based(position.get("start_line")),
                start_column=to_one_based(position.get("start_column")),
                end_line=to_one_based(position.get("end_line")),
                end_column=to_one_based(position.get("end_column"), zero_based=True),
            )
        )
    return SarifBuilder().add_run(run)
