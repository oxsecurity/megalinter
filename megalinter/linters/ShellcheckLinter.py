#!/usr/bin/env python3
"""
Use Shellcheck to analyze shell / bash code
SARIF is built from its JSON output
https://github.com/koalaman/shellcheck
"""

from megalinter import Linter, utils
from megalinter.sarif_builder import (
    LEVEL_ERROR,
    LEVEL_NOTE,
    LEVEL_WARNING,
    SarifBuilder,
    SarifResultBuilder,
    SarifRuleBuilder,
    SarifRunBuilder,
    to_one_based,
    to_sarif_uri,
)

SHELLCHECK_LEVELS = {
    "error": LEVEL_ERROR,
    "warning": LEVEL_WARNING,
    "info": LEVEL_NOTE,
    "style": LEVEL_NOTE,
}


class ShellcheckLinter(Linter):
    def convert_output_to_sarif(self, return_stdout):
        return shellcheck_json_to_sarif(return_stdout, self.workspace)


# The identifiers of the rules have no "SC" prefix: changing them would close and open
# again the alerts of the users of GitHub code scanning
def shellcheck_json_to_sarif(stdout, workspace=None):
    run = SarifRunBuilder().init_simple(
        "shellcheck", url="https://github.com/koalaman/shellcheck"
    )
    for output in utils.find_json_values(stdout, list):
        for comment in output:
            if not isinstance(comment, dict) or comment.get("code") is None:
                continue
            code = str(comment["code"])
            help_uri = f"https://www.shellcheck.net/wiki/SC{code}"
            run.add_rule(
                SarifRuleBuilder().init_simple(
                    code,
                    f"SC{code}",
                    f"For more information: {help_uri}",
                    help_uri=help_uri,
                    name=code,
                )
            )
            run.add_result(
                SarifResultBuilder().init_simple(
                    SHELLCHECK_LEVELS.get(comment.get("level"), LEVEL_ERROR),
                    comment.get("message"),
                    code,
                    file_uri=to_sarif_uri(comment.get("file"), workspace),
                    start_line=to_one_based(comment.get("line")),
                    start_column=to_one_based(comment.get("column")),
                    end_line=to_one_based(comment.get("endLine")),
                    end_column=to_one_based(comment.get("endColumn")),
                )
            )
    return SarifBuilder().add_run(run)
