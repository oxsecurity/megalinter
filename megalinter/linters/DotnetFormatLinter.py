#!/usr/bin/env python3
"""
Use dotnet-format to lint CSharp files
"""

import re
import shlex

from megalinter import Linter

OPTION_WITH_VALUE_REGEX = re.compile(r"--?[A-Za-z][\w-]*\s")


class DotnetFormatLinter(Linter):
    # Build the CLI command to call to lint the project
    def build_lint_command(self, file=None):
        self.cli_lint_user_args = split_options(self.cli_lint_user_args)
        self.cli_command_remove_args = split_options(self.cli_command_remove_args)
        return super().build_lint_command(file)


# Users can write an option and its value in a single item ("--severity warn"): without a
# shell, dotnet must receive them as two arguments
def split_options(arguments):
    return [
        part
        for argument in arguments
        for part in (
            shlex.split(argument)
            if OPTION_WITH_VALUE_REGEX.match(argument)
            else [argument]
        )
    ]
