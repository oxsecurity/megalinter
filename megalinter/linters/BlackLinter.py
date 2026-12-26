#!/usr/bin/env python3
"""
Use black to check Python files formatting
black ignores its cache when --diff is set, so the check runs without --diff (served
from black's cache for the unchanged files), and the diff is only computed for the files
black would reformat
"""

import re

from megalinter import Linter
from megalinter.sarif_builder import (
    LEVEL_ERROR,
    SarifResultBuilder,
    strip_ansi,
    to_sarif_uri,
)

BLACK_WOULD_REFORMAT_REGEX = re.compile(r"^would reformat (.+)$", re.MULTILINE)
BLACK_PARSE_ERROR_REGEX = re.compile(
    r"^error: (?P<context>cannot parse(?: for target version [^:\n]+)?): "
    r"(?P<path>.+?):(?P<line>\d+):(?P<column>\d+)"
    r"(?:\n(?:    [^\n]*\n){1,4}(?P<detail>(?:ParseError|TokenError): [^\n]+))?",
    re.MULTILINE,
)
BLACK_SUMMARY_REGEX = re.compile(
    r"^(Oh no!|All done!|\d+ files? (would be|would fail|reformatted|left unchanged))"
)


class BlackLinter(Linter):
    _defer_sarif_output = False

    def build_lint_command(self, file=None) -> list:
        cmd = super().build_lint_command(file)
        self.black_diff_on_failure = False
        self.black_lint_targets = None
        if self.try_fix is not True and "--check" in cmd and "--diff" in cmd:
            cmd.remove("--diff")
            self.black_diff_on_failure = True
            self.black_lint_targets = self.get_black_lint_targets(cmd, file)
        return cmd

    # The arguments ending the command line that designate what black analyzes
    def get_black_lint_targets(self, cmd, file):
        if file is not None:
            targets = [file]
        elif self.cli_lint_mode == "list_of_files":
            targets = list(self.files)
        else:
            targets = list(self.cli_lint_mode_project_extra_args_after)
        targets_count = len(targets)
        if targets_count > 0 and cmd[-targets_count:] == targets:
            return targets
        return None

    def convert_output_to_sarif(self, return_stdout):
        sarif_log = super().convert_output_to_sarif(return_stdout)
        if sarif_log is not None and len(sarif_log.runs) > 0:
            add_black_parse_errors(
                sarif_log.runs[0],
                return_stdout,
                self.workspace,
                self.get_sarif_rule_id(),
            )
        return sarif_log

    def manage_sarif_output(self, return_stdout):
        if (
            not self._defer_sarif_output
            and getattr(self, "can_output_sarif", False) is True
            and getattr(self, "output_sarif", False) is True
        ):
            super().manage_sarif_output(return_stdout)

    def execute_lint_command(self, command):
        if getattr(self, "black_diff_on_failure", False) is not True:
            return super().execute_lint_command(command)
        self._defer_sarif_output = True
        try:
            return_code, return_stdout = super().execute_lint_command(command)
            if return_code == 0 or getattr(self, "windows_launch_failed", False):
                output = return_stdout
            else:
                diff_command = self.build_black_diff_command(
                    command, return_code, return_stdout
                )
                if diff_command is None:
                    output = return_stdout
                else:
                    check_incomplete = getattr(self, "output_incomplete", False)
                    _diff_return_code, diff_stdout = super().execute_lint_command(
                        diff_command
                    )
                    # A complete diff does not complete a check stopped before its end:
                    # the results cache would record the files it did not reach as
                    # successful
                    if check_incomplete:
                        self.output_incomplete = True
                    output = merge_black_outputs(diff_stdout, return_stdout)
        finally:
            self._defer_sarif_output = False
        self.last_return_code = return_code
        self.manage_sarif_output(output)
        return return_code, output

    def build_black_diff_command(self, command, check_return_code, check_stdout):
        after_check = command.index("--check") + 1
        with_diff = [*command[:after_check], "--diff", *command[after_check:]]
        if self.black_lint_targets is None:
            # Unknown layout of the command line: compute the diff of the whole command
            return with_diff
        to_reformat = BLACK_WOULD_REFORMAT_REGEX.findall(check_stdout)
        if len(to_reformat) == 0:
            # --quiet hides the files to reformat (exit code 1), but not their diff
            if check_return_code == 1 or any(
                arg in ("-q", "--quiet") for arg in command
            ):
                return with_diff
            # Only parse errors: there is no diff to show
            return None
        return [
            *with_diff[: len(with_diff) - len(self.black_lint_targets)],
            *[path.strip() for path in to_reformat],
        ]


# The diff, then the messages of the check run (reformat list, parse errors and summary
# of every analyzed file), without the summary of the diff run that only knows the
# files to reformat. The errors printed again by the diff run (it covers every file
# with --quiet or an unknown command layout) are dropped: the check run already
# printed them, and keeping both would report each error twice
def merge_black_outputs(diff_stdout, check_stdout):
    error_spans = [
        match.span() for match in BLACK_PARSE_ERROR_REGEX.finditer(diff_stdout)
    ]
    diff_lines = []
    offset = 0
    for line in diff_stdout.splitlines(keepends=True):
        start = offset
        offset += len(line)
        text = line.rstrip("\r\n")
        if (
            BLACK_SUMMARY_REGEX.match(text) is None
            and BLACK_WOULD_REFORMAT_REGEX.match(text) is None
            and not strip_ansi(text).startswith("error: ")
            and not any(
                start < end and span_start < offset for span_start, end in error_spans
            )
        ):
            diff_lines.append(text)
    return "\n".join([*diff_lines, check_stdout.strip()]).strip() + "\n"


def add_black_parse_errors(run, stdout, workspace, rule_id):
    clean_stdout = strip_ansi(stdout or "").replace("\r\n", "\n")
    matches = list(BLACK_PARSE_ERROR_REGEX.finditer(clean_stdout))
    matched_spans = [match.span() for match in matches]
    # sarif_text_regex locates some of these errors too: report each of them once
    locations = {
        (
            to_sarif_uri(match.group("path").strip(), workspace),
            int(match.group("line")),
            int(match.group("column")),
        )
        for match in matches
    }
    run.results = [
        result
        for result in run.results
        if result["level"] != LEVEL_ERROR
        or get_result_location(result) not in locations
    ]
    for match in matches:
        path = match.group("path").strip()
        file_uri = to_sarif_uri(path, workspace)
        line = int(match.group("line"))
        column = int(match.group("column"))
        message_text = f"{match.group('context')}: {file_uri or path}:{line}:{column}"
        if match.group("detail"):
            message_text = f"{message_text} ({match.group('detail').strip()})"
        run.add_result(
            SarifResultBuilder().init_simple(
                LEVEL_ERROR,
                message_text,
                rule_id,
                file_uri=file_uri,
                start_line=line,
                start_column=column,
            )
        )
    if len(run.results) > 0:
        for line_match in re.finditer(r"[^\n]+", clean_stdout):
            offset = line_match.start()
            # Keep leading diff prefixes (" ", "+", "-") so unified-diff context
            # lines starting with "error: " are not promoted to Black diagnostics
            diagnostic = line_match.group(0).rstrip("\r")
            if (
                diagnostic.startswith("error: ")
                and not diagnostic.startswith("error: cannot format ")
                and not any(start <= offset < end for start, end in matched_spans)
            ):
                run.add_result(
                    SarifResultBuilder().init_simple(LEVEL_ERROR, diagnostic, rule_id)
                )


def get_result_location(result):
    location = (result.get("locations") or [{}])[0].get("physicalLocation", {})
    region = location.get("region", {})
    return (
        location.get("artifactLocation", {}).get("uri"),
        region.get("startLine"),
        region.get("startColumn"),
    )
