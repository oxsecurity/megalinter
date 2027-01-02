#!/usr/bin/env python3
"""
Use dotnet-format to lint CSharp files
"""

import re
import shlex

from megalinter import Linter

# What an item written for a shell contains: an option next to another word, or a quoted value
SEVERAL_WORDS_REGEX = re.compile(
    r"^--?[A-Za-z][\w-]*\s|\s--?[A-Za-z]|(?:^|[\s=:])([\"']).*\1(?:\s|$)"
)


class DotnetFormatLinter(Linter):
    # Build the CLI command to call to lint the project
    def build_lint_command(self, file=None):
        self.cli_lint_user_args = split_options(self.cli_lint_user_args)
        return super().build_lint_command(file)

    # An option is removed with its own value: the same option can be in the command
    # several times, with other values
    def remove_command_args(self, cmd):
        for argument in self.cli_command_remove_args:
            parts = split_options([argument])
            for start in range(len(cmd)):
                end = start + len(parts)
                if len(parts) > 1 and cmd[start:end] == parts:
                    del cmd[start:end]
                    break
        return super().remove_command_args(cmd)


# Users can write several words in a single item ("--severity warn"): without a shell,
# dotnet must receive them as separate arguments
def split_options(arguments):
    return [
        part
        for argument in arguments
        for part in (
            shlex.split(argument)
            if SEVERAL_WORDS_REGEX.search(argument)
            else [argument]
        )
    ]
