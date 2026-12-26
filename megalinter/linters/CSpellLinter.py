#!/usr/bin/env python3
"""
Use cspell to check spell in files
https://github.com/streetsidesoftware/cspell
"""

import json
import logging
import os
import re
import uuid

from megalinter import Linter, config, utils
from megalinter.constants import DEFAULT_REPORT_FOLDER_NAME
from megalinter.sarif_builder import to_sarif_uri


class CSpellLinter(Linter):
    def __init__(self, params=None, linter_config=None):
        self.temp_file_name = None
        super().__init__(params, linter_config)

    def build_lint_command(self, file=None) -> list:
        self.cli_lint_extra_args += [
            "--show-context",
            "--show-suggestions",
            "--no-must-find-files",
        ]
        # Create temp file with files segments
        if (
            self.cli_lint_mode == "list_of_files"
            and self.files is not None
            and len(self.files) > 0
            and config.get(self.request_id, "SPELL_CSPELL_ANALYZE_FILE_NAMES", "true")
            == "true"
        ):
            file_names_txt = ""
            for file_path in self.files:
                file_path = re.sub("[^0-9a-zA-Z]+", " ", os.path.splitext(file_path)[0])
                file_names_txt += file_path + "\n"
            self.temp_file_name = (
                self.workspace
                + os.path.sep
                + str(uuid.uuid4())
                + "-megalinter_file_names_cspell.txt"
            )
            try:
                with open(self.temp_file_name, "w", encoding="utf-8") as f:
                    f.write(file_names_txt)
                self.files += [self.temp_file_name]
            except Exception as e:
                self.log_linter_notice(
                    "[cspell] Unable to check file names on a readonly workspace: "
                    + str(e)
                )

        return super().build_lint_command(file)

    def convert_output_to_sarif(self, return_stdout):
        sarif_log = super().convert_output_to_sarif(return_stdout)
        if self.temp_file_name is not None:
            # The temp file with the file names is the last of the files
            remap_file_names_results(
                sarif_log,
                os.path.basename(self.temp_file_name),
                self.files[:-1],
                self.workspace,
            )
        return sarif_log

    def execute_lint_command(self, command):
        return_code, return_stdout = super().execute_lint_command(command)
        # Filter out progress lines that don't contain spelling errors
        if return_stdout:
            lines = return_stdout.split("\n")
            filtered_lines = []
            for line in lines:
                # Skip lines that match the pattern "XXX/XXX filename" but don't contain "Unknown word"
                if re.match(r"^\s*\d+/\d+\s+\S+", line) and "Unknown word" not in line:
                    continue
                filtered_lines.append(line)
            return_stdout = "\n".join(filtered_lines)
        # Remove temp file with file names if existing
        if self.temp_file_name is not None:
            os.remove(self.temp_file_name)
        return return_code, return_stdout

    # Provide additional details in text reporter logs
    # noinspection PyMethodMayBeStatic
    def complete_text_reporter_report(self, reporter_self):
        # Collect detected words from logs
        if self.stdout is None or not utils.can_write_report_files(self.master):
            return []
        whitelisted_words = []
        for log_line in self.stdout.split("\n"):
            words = re.findall(r"(?<=Unknown word )\(([^)]+)\)", log_line, re.MULTILINE)
            whitelisted_words += words
        if len(whitelisted_words) == 0:
            return []
        # Sort and make list unique
        whitelisted_words_clean = sorted(set(whitelisted_words))
        # Generate possible .cspell.json file
        cspell_example = {
            "version": "0.2",
            "language": "en",
            "ignorePaths": [
                "**/node_modules/**",
                "**/vscode-extension/**",
                "**/.git/**",
                "**/.pnpm-lock.json",
                ".vscode",
                "package-lock.json",
                DEFAULT_REPORT_FOLDER_NAME,
            ],
            "words": whitelisted_words_clean,
        }
        cspell_example_json = json.dumps(cspell_example, indent=4)
        additional_report = f"""
You can skip this misspellings by defining the following .cspell.json file at the root of your repository
Of course, please correct real typos before :)

{cspell_example_json}

"""
        logging.debug(
            f"Generated additional TextReporter log for CSpellLinter:\n{additional_report}"
        )

        # Generate updated .cspell.json for manual update
        cspell_config_file = self.final_config_file
        if cspell_config_file is not None and os.path.isfile(cspell_config_file):
            try:
                with open(cspell_config_file, "r", encoding="utf-8") as json_file:
                    data = json.loads(utils.strip_jsonc(json_file.read()))
            except ValueError:
                logging.error(
                    f"[cspell] ERROR: Unable to parse {cspell_config_file} JSON data"
                    "please fix it manually before running MegaLinter again"
                )
                return []
            prev_words = data.get("words", [])
            new_words = sorted(set(whitelisted_words_clean + prev_words))
            data["words"] = new_words
        else:
            data = cspell_example
        proposed_cspell_config_file = (
            reporter_self.report_folder
            + os.path.sep
            + reporter_self.master.config_file_name
        )
        os.makedirs(os.path.dirname(proposed_cspell_config_file), exist_ok=True)
        with open(proposed_cspell_config_file, "w", encoding="utf-8") as outfile:
            json.dump(data, outfile, indent=4, sort_keys=True)
        proposed_cspell_config_file = utils.normalize_log_string(
            proposed_cspell_config_file
        )
        additional_report += "\n".join(
            [
                "",
                f"You can also copy-paste {proposed_cspell_config_file} at the root of your repository",
            ]
        )
        return additional_report.splitlines()

    def pre_test(self, test_name):
        config.set_value(
            self.request_id, "SPELL_CSPELL_FILE_EXTENSIONS", [".js", ".md"]
        )


# A misspelling in the temp file of file names (one file per line) is a misspelling
# in the name of the file at the same line
def remap_file_names_results(sarif_log, temp_file_name, files, workspace):
    for run in sarif_log.runs:
        remapped_results = []
        for result in run.results:
            location = (result.get("locations") or [{}])[0].get("physicalLocation", {})
            artifact = location.get("artifactLocation", {})
            if not artifact.get("uri", "").endswith(temp_file_name):
                remapped_results.append(result)
                continue
            index = location.get("region", {}).get("startLine", 0) - 1
            if 0 <= index < len(files):
                artifact["uri"] = to_sarif_uri(files[index], workspace)
                location.pop("region", None)
                result["message"]["text"] += " (in the file name)"
            remapped_results.append(result)
        run.results = remapped_results
