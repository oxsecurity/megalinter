#!/usr/bin/env python3
import bisect
import functools
import json
import logging
import os
import re
import sys
import tomllib

from megalinter import ci_providers, config, utils
from megalinter.__about__ import __version__
from megalinter.constants import BETTERLEAKS_RULESET_FILE_NAME, ML_DOC_URL
from megalinter.flavor_factory import is_custom_flavor
from megalinter.native.context import current_platform
from megalinter.utils_reporter import log_section_start


# Everything displayed in the console goes through it, whatever wrote it (output of a linter,
# name of a file, exception...): the log file keeps the original text
class ConsoleFormatter(logging.Formatter):
    def __init__(self):
        super().__init__("%(message)s")
        self.ci_provider = ci_providers.get_ci_provider(None)

    def format(self, record):
        message = super().format(record)
        if getattr(record, "keep_ci_commands", False) is True:
            return message
        return self.ci_provider.neutralize_log_commands(message)


def initialize_logger(mega_linter):
    logging_level_key = str(
        config.get(mega_linter.request_id, "LOG_LEVEL", "INFO")
    ).upper()
    logging_level_list = {
        "INFO": logging.INFO,
        "DEBUG": logging.DEBUG,
        "WARNING": logging.WARNING,
        "ERROR": logging.ERROR,
        # Previous values for v3 ascending compatibility
        "TRACE": logging.WARNING,
        "VERBOSE": logging.INFO,
    }
    logging_level = (
        logging_level_list[logging_level_key]
        if logging_level_key in logging_level_list
        else logging.INFO
    )

    # The log file is complete whatever the level: LOG_LEVEL only makes the console quieter
    file_level = min(logging_level, logging.INFO)
    handler_stream = logging.StreamHandler(sys.stdout)
    handler_stream.setLevel(logging_level)
    handler_stream.setFormatter(ConsoleFormatter())
    if config.get(
        mega_linter.request_id, "LOG_FILE", ""
    ) == "none" or not utils.can_write_report_files(mega_linter):
        # Don't log console output in a file
        logging.basicConfig(
            force=True,
            level=logging_level,
            format="%(message)s",
            handlers=[
                handler_stream,
            ],
        )
    else:
        log_file = (
            mega_linter.report_folder
            + os.path.sep
            + config.get(mega_linter.request_id, "LOG_FILE", "megalinter.log")
        )
        # Log console output in a file
        if not os.path.isdir(os.path.dirname(log_file)):
            os.makedirs(os.path.dirname(log_file), exist_ok=True)
        handler_file = logging.FileHandler(log_file, "w", "utf-8")
        logging.basicConfig(
            force=True,
            level=file_level,
            format="%(message)s",
            handlers=[
                handler_file,
                handler_stream,
            ],
        )


# Propose legacy versions users to upgrade
def manage_upgrade_message():
    mega_linter_version = config.get(None, "BUILD_VERSION", "No docker image")
    if (
        "insiders" in mega_linter_version
        or "v4" in mega_linter_version
        or "v5" in mega_linter_version
    ):
        logging.warning(
            utils.yellow(
                "#######################################################################"
            )
        )
        logging.warning(
            utils.yellow(
                "MEGA-LINTER HAS A NEW V7 VERSION at https://github.com/oxsecurity/megalinter .\n"
                + "Please upgrade your configuration by running the following command at the "
                + "root of your repository (requires node.js): \n"
                + utils.green("npx mega-linter-runner --upgrade")
            )
        )
        logging.warning(
            utils.yellow(
                "#######################################################################"
            )
        )


def display_header(mega_linter):
    # Header prints
    logging.info(utils.format_hyphens(""))
    logging.info(utils.format_hyphens("MegaLinter, by OX Security"))
    logging.info(utils.format_hyphens(""))
    if is_custom_flavor():
        logging.warning("YOU ARE USING A MEGALINTER CUSTOM FLAVOR")
        logging.warning(
            " - Custom flavor build repository URL: "
            + config.get(None, "CUSTOM_FLAVOR_BUILD_REPO_URL", "SHOULD BE SET")
        )
        logging.warning(
            " - Custom flavor build user: "
            + config.get(None, "CUSTOM_FLAVOR_BUILD_USER", "SHOULD BE SET")
        )
        logging.warning(
            " - Custom flavor build date: "
            + config.get(None, "CUSTOM_FLAVOR_BUILD_DATE", "SHOULD BE SET")
        )
        logging.info(
            " - Flavor Builder Image Creation Date: "
            + config.get(None, "BUILD_DATE", "No docker image")
        )
        logging.info(
            " - Flavor Builder Image Revision: "
            + config.get(None, "BUILD_REVISION", "No docker image")
        )
        logging.info(
            " - Flavor Builder Image Version: "
            + config.get(None, "BUILD_VERSION", "No docker image")
        )
    elif mega_linter.native_mode is True:
        logging.info(
            f" - Native mode (without Docker): MegaLinter {__version__} on {current_platform()}"
        )
    else:
        logging.info(
            " - Image Creation Date: "
            + config.get(None, "BUILD_DATE", "No docker image")
        )
        logging.info(
            " - Image Revision: "
            + config.get(None, "BUILD_REVISION", "No docker image")
        )
        logging.info(
            " - Image Version: " + config.get(None, "BUILD_VERSION", "No docker image")
        )
    logging.info(utils.format_hyphens(""))
    logging.info("The MegaLinter documentation can be found at:")
    logging.info(" - " + ML_DOC_URL)
    logging.info(utils.format_hyphens(""))
    logging.info(
        log_section_start(
            mega_linter.request_id, "megalinter-init", "MegaLinter initialization"
        )
    )
    logging.info(f"MegaLinter will analyze workspace [{mega_linter.workspace}]")
    if config.get(None, "GITHUB_REPOSITORY", "") != "":
        logging.info("GITHUB_REPOSITORY: " + config.get(None, "GITHUB_REPOSITORY", ""))
        # logging.info("GITHUB_SHA: " + os.environ.get("GITHUB_SHA", ""))
        logging.info("GITHUB_REF: " + config.get(None, "GITHUB_REF", ""))
        # logging.info("GITHUB_TOKEN: " + os.environ.get("GITHUB_TOKEN", ""))
        logging.info("GITHUB_RUN_ID: " + config.get(None, "GITHUB_RUN_ID", ""))
        logging.info(
            "PAT: " + ("set" if config.get(None, "PAT", "") != "" else "not set")
        )
        if config.exists(None, "PAT"):
            logging.warning(
                "You should not use PAT anymore, please use Github Permissions in your Github Actions job"
            )
            logging.warning(
                "Add permissions contents:write, issues: write and pull-requests: write"
            )
            logging.warning(
                "More details: https://docs.github.com/en/actions/using-jobs/assigning-permissions-to-jobs"
            )
    # Display config variables for debug mode
    secured_env_variables = config.list_secured_variables(mega_linter.request_id)
    secured_env_variables_regex = config.list_secured_variables_regexes(
        secured_env_variables
    )
    for name, value in sorted(config.get_config(mega_linter.request_id).items()):
        if name not in secured_env_variables and not config.match_variable_regexes(
            name, secured_env_variables_regex
        ):
            logging.debug("" + name + "=" + str(value))
        else:
            logging.debug("" + name + "=HIDDEN_BY_MEGALINTER")
    logging.debug(utils.format_hyphens(""))
    logging.info("")


BETTERLEAKS_RULES = None

# Resolved from the package directory, not from get_descriptor_dir(): the
# ruleset ships with the python code, while get_descriptor_dir() returns the
# descriptors baked in the docker image, which can come from another version.
BETTERLEAKS_RULESET_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "descriptors",
    "additional",
    BETTERLEAKS_RULESET_FILE_NAME,
)


# Separators around a secret that its regex can include in the match
SECRET_SEPARATORS_REGEX = re.compile(
    r"""([\s'"`;,()]?).*?((?:\\[nr]|[\s'"`;,()])?)""", re.DOTALL
)

# Escaped newlines and tabs, in the JSON output of a linter. The last character glued to
# a secret prevents the regexes starting with a word boundary from finding it
ESCAPED_SPACES_REGEX = re.compile(r"\\[nrt]")

# Possessive quantifiers: without them, a long string needs gigabytes of memory
JSON_STRING_REGEX = re.compile(r'"((?:[^"\\]++|\\.)*+)"', re.DOTALL)

# Lines of a private key: 64 characters, or more, then the last one that can be shorter,
# in the same string or in the next item of an array. JSON can escape + and /
KEY_CHARACTER = r"(?:[A-Za-z0-9+/]|\\/|\\u002[BbFf])"
KEY_LINE_REGEX = re.compile(
    rf"(?:\\[nrt])?({KEY_CHARACTER}{{60,}}={{0,2}})"
    r'(?:(?:\\[nrt]|[\s",\[\]]|\b\d+,)+'
    rf'({KEY_CHARACTER}{{4,59}}={{0,2}})(?=\\[nr]|"(?!\s*:)))?'
)
PRIVATE_KEY_START = "-----BEGIN"
DIGIT_REGEX = re.compile(r"\d")

# A replacement can only reveal a few more matches: safety net against endless loops
MAX_SANITIZE_PASSES = 10


def fetch_betterleaks_rules():
    global BETTERLEAKS_RULES
    if BETTERLEAKS_RULES is None:
        with open(BETTERLEAKS_RULESET_PATH, "r", encoding="utf-8") as file:
            rules = tomllib.loads(file.read()).get("rules", [])
        BETTERLEAKS_RULES = [
            rule
            for rule in rules
            if rule.get("regex") and rule.get("id") != "generic-api-key"
        ]
    return BETTERLEAKS_RULES


# There are more rules than entries in the cache of the re module (512): without this
# one, each call of sanitize_string would compile all of them again
@functools.cache
def compile_betterleaks_regex(pattern):
    valid_patterns = utils.keep_only_valid_regex_patterns([pattern])
    return re.compile(valid_patterns[0]) if len(valid_patterns) > 0 else None


# Returns the positions of the secrets, and the rules that found them
def find_secrets(text, rules):
    lower_text = text.lower()
    secrets = []
    matching_rules = []
    for rule in rules:
        # Texts without which the regex can not match (see vendor_betterleaks_ruleset.py)
        literals = rule.get("literals", [])
        if literals and not any(literal in lower_text for literal in literals):
            continue
        regex = compile_betterleaks_regex(rule["regex"])
        if regex is None:
            continue
        count = len(secrets)
        match = regex.search(text)
        while match is not None:
            # The separators stay displayed: gluing HIDDEN_BY_MEGALINTER to the next
            # secret would prevent the regexes starting with a word boundary from finding it
            before, after = SECRET_SEPARATORS_REGEX.fullmatch(match.group()).groups()
            start, end = match.start() + len(before), match.end() - len(after)
            # Two markers without a key between them: the second one must stay to find
            # the key that can follow it
            if text.startswith(PRIVATE_KEY_START, start):
                next_marker = text.rfind(PRIVATE_KEY_START, start, end)
                end = next_marker if next_marker > start else end
            # A secret followed by a marker must not hide the first characters of it
            cut_marker = text.find(
                PRIVATE_KEY_START,
                max(start + 1, end - len(PRIVATE_KEY_START) + 1),
                end + len(PRIVATE_KEY_START) - 1,
            )
            if start < cut_marker < end:
                end = cut_marker
            if start < end:
                secrets.append((start, end))
            # Continue from the marker that stays: a lone one would otherwise need
            # another pass on the whole text for each half of the markers
            is_marker_kept = start < end and text.startswith(PRIVATE_KEY_START, end)
            position = end if is_marker_kept else match.end()
            match = regex.search(text, max(position, match.start() + 1))
        if len(secrets) > count:
            matching_rules.append(rule)
    return secrets, matching_rules


# Positions of the JSON documents of an output: a report that can follow some lines of
# log, or one document per line. Documents that follow each other are grouped, as a match
# can start in one of them and end in another one
def find_json_documents(text):
    decoder = json.JSONDecoder()
    documents = []
    position = 0
    for match in re.finditer(r"^(?=[{\[])", text, re.MULTILINE):
        if match.start() < position:
            continue
        try:
            _document, end = decoder.raw_decode(text, match.start())
        except (ValueError, RecursionError):
            continue
        start = match.start()
        if documents and not text[position:start].strip():
            start = documents.pop()[0]
        position = end
        documents.append((start, end))
    return documents


# The regexes do not know JSON: a match can start in a value and end in another one, far
# from it. Replacing all of it would make the document invalid, or remove the results of
# a linter located in between. The texts of the strings are replaced instead
def fit_secrets_in_json(text, secrets):
    documents = find_json_documents(text) if secrets and '"' in text else []
    document_ends = [end for _start, end in documents]
    strings = {}
    fitted_secrets = []
    for start, end in secrets:
        index = bisect.bisect_right(document_ends, start)
        if index == len(documents) or not (
            documents[index][0] <= start and end <= documents[index][1]
        ):
            fitted_secrets.append((start, end))
            continue
        if index not in strings:
            strings[index] = [
                match.span(1)
                for match in JSON_STRING_REGEX.finditer(text, *documents[index])
            ]
        fitted_secrets += fit_secret_in_strings(text, start, end, strings[index])
    return fitted_secrets


def fit_secret_in_strings(text, start, end, strings):
    first = bisect.bisect_left(strings, start, key=lambda string: string[1])
    last = bisect.bisect_left(strings, end, lo=first, key=lambda string: string[0])
    crossed = strings[first:last]
    if len(crossed) == 0:
        return [(start, end)]
    if end > crossed[0][1] and text.startswith(PRIVATE_KEY_START, start):
        # Between two markers, only the lines of a key are secrets
        is_next_marker = text.startswith(PRIVATE_KEY_START, end)
        lines_end = end if is_next_marker else crossed[-1][0]
        parts = [
            (start, crossed[0][1]),
            *[
                match.span(group)
                for match in KEY_LINE_REGEX.finditer(text, crossed[0][1], lines_end)
                for group in (1, 2)
                if match[group]
            ],
        ]
        if not is_next_marker:
            parts.append((crossed[-1][0], min(end, crossed[-1][1])))
    else:
        parts = [(max(start, string[0]), min(end, string[1])) for string in crossed]
        # A number can be the secret, and can not be replaced by a text
        starts = [part[0] for part in parts] + [end]
        ends = [start] + [part[1] for part in parts]
        if any(DIGIT_REGEX.search(text, *gap) for gap in zip(ends, starts)):
            return [(start, end)]
    return [part for part in (keep_escapes(text, *part) for part in parts) if part]


# Half of an escaped character would make the string invalid, or end it too early
def keep_escapes(text, start, end):
    if is_after_backslash(text, start):
        start += 1
    if is_after_backslash(text, end):
        end -= 1
    return (start, end) if start < end else None


def is_after_backslash(text, position):
    count = 0
    while count < position and text[position - count - 1] == "\\":
        count += 1
    return count % 2 == 1


# All the rules search the same text before anything is replaced: a rule must not hide
# the context that another one needs, like the end of a private key.
# force: for texts sent to a third party, SKIP_LINTER_OUTPUT_SANITIZATION is about the logs
def sanitize_string(input_string, force=False):
    if not force and os.environ.get("SKIP_LINTER_OUTPUT_SANITIZATION", "") == "true":
        # Don't sanitize in test mode
        return input_string
    sanitized_string = input_string
    rules = fetch_betterleaks_rules()
    for _ in range(MAX_SANITIZE_PASSES):
        secrets, matching_rules = find_secrets(sanitized_string, rules)
        # Same length, so that the positions of the secrets are the same
        unescaped_string = ESCAPED_SPACES_REGEX.sub("  ", sanitized_string)
        if unescaped_string != sanitized_string:
            more_secrets, more_rules = find_secrets(unescaped_string, rules)
            secrets += more_secrets
            matching_rules += [r for r in more_rules if r not in matching_rules]
        secrets = fit_secrets_in_json(sanitized_string, secrets)
        if len(secrets) == 0:
            break
        parts = []
        position = 0
        for start, end in sorted(secrets):
            if start >= position:
                parts += [sanitized_string[position:start], "HIDDEN_BY_MEGALINTER"]
            position = max(position, end)
        sanitized_string = "".join(parts) + sanitized_string[position:]
        # Overlapping secrets of a rule need another pass, the other rules do not
        rules = matching_rules
    return sanitized_string
